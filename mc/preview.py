#!/usr/bin/env python3
"""Draw the model the way the client will, so it can be judged before it ships.

This is the most important tool in the set and the first one written, because
the alternative is authoring blind: edit JSON, rebuild the pack, restart the
client, walk to the spawn point, squint. At three minutes a look, nobody iterates
on a silhouette, and the models come out looking like what they are - boxes
nobody ever actually looked at.

It is deliberately NOT a pretty renderer. It copies the two things the game
actually does and nothing else:

  * flat per-face shading by the face's dominant world axis - up 1.0, sides 0.8
    and 0.6, bottom 0.5. That fixed lighting is most of why Minecraft models read
    the way they do, and a model tuned under soft studio light looks wrong in
    game.
  * nearest-neighbour texture sampling, so a texel is a texel and misaligned UV
    shows up as the hard edge it will be, not a blur.

The floor grid is not decoration either: the contract with the plugin is that a
model stands with its feet on y=0, and a model floating a pixel above its own
grid line is the bug that contract exists to prevent.
"""

import argparse
import math
import os
import re
import sys

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mcmodel import (Model, flatten, bounds, place, mat_apply,   # noqa: E402
                     hidden_for,
                     rest_pose_for, hinge_for)

# Minecraft's fixed directional shading. Copied, not invented: a model lit any
# other way is being judged under light the player will never see.
SHADE = {'up': 1.0, 'down': 0.5, 'north': 0.8, 'south': 0.8,
         'east': 0.6, 'west': 0.6}

FACE_NORMAL = {
    'north': (0.0, 0.0, -1.0), 'south': (0.0, 0.0, 1.0),
    'east': (1.0, 0.0, 0.0), 'west': (-1.0, 0.0, 0.0),
    'up': (0.0, 1.0, 0.0), 'down': (0.0, -1.0, 0.0),
}


def face_quad(lo, hi, face):
    """Four corners of a face, in the order (u0,v0) (u1,v0) (u1,v1) (u0,v1).

    The mapping from texture axes to world axes is written out per face instead
    of derived, because every "obvious" derivation of it is off by a mirror on
    two of the six and the symptom - a creature whose left cheek marking is on
    the right - reads as an art mistake rather than a maths one.

    Each face is described as seen from OUTSIDE the box: u runs to the viewer's
    right, v runs down.
    """
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    if face == 'north':     # looking at -Z from outside: right is -X
        return [(x1, y1, z0), (x0, y1, z0), (x0, y0, z0), (x1, y0, z0)]
    if face == 'south':     # right is +X
        return [(x0, y1, z1), (x1, y1, z1), (x1, y0, z1), (x0, y0, z1)]
    if face == 'west':      # looking at -X from outside: right is +Z
        return [(x0, y1, z0), (x0, y1, z1), (x0, y0, z1), (x0, y0, z0)]
    if face == 'east':      # right is -Z
        return [(x1, y1, z1), (x1, y1, z0), (x1, y0, z0), (x1, y0, z1)]
    if face == 'up':        # from above: right is +X, down the texture is +Z
        return [(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)]
    if face == 'down':      # from below: right is +X, down the texture is -Z
        return [(x0, y0, z1), (x1, y0, z1), (x1, y0, z0), (x0, y0, z0)]
    raise ValueError(face)


class Camera:
    def __init__(self, yaw, pitch, scale, cx, cy, centre):
        self.yaw = math.radians(yaw)
        self.pitch = math.radians(pitch)
        self.scale = scale
        self.cx = cx
        self.cy = cy
        self.centre = centre

    def project(self, p):
        x = p[0] - self.centre[0]
        y = p[1] - self.centre[1]
        z = p[2] - self.centre[2]
        cy_, sy = math.cos(self.yaw), math.sin(self.yaw)
        x, z = x * cy_ + z * sy, -x * sy + z * cy_
        cp, sp = math.cos(self.pitch), math.sin(self.pitch)
        y, z = y * cp - z * sp, y * sp + z * cp
        # Depth is negated because the camera stands on +Z looking toward -Z -
        # that is, in front of a creature that faces +Z, which is where a display
        # entity at yaw 0 points. Getting this backwards is not subtle but it is
        # easy: every view still renders, they are just all of the animal's rear.
        return (self.cx + x * self.scale, self.cy - y * self.scale, -z)


ALL_FACES = ('north', 'south', 'east', 'west', 'up', 'down')


def fill_tri(buf, size, p0, p1, p2):
    """Mark a triangle in a flat byte buffer. Coverage only, no depth."""
    minx = max(0, int(min(p0[0], p1[0], p2[0])))
    maxx = min(size - 1, int(max(p0[0], p1[0], p2[0])) + 1)
    miny = max(0, int(min(p0[1], p1[1], p2[1])))
    maxy = min(size - 1, int(max(p0[1], p1[1], p2[1])) + 1)
    det = (p1[1] - p2[1]) * (p0[0] - p2[0]) + (p2[0] - p1[0]) * (p0[1] - p2[1])
    if abs(det) < 1e-9:
        return
    inv = 1.0 / det
    for y in range(miny, maxy + 1):
        for x in range(minx, maxx + 1):
            a = ((p1[1] - p2[1]) * (x + .5 - p2[0])
                 + (p2[0] - p1[0]) * (y + .5 - p2[1])) * inv
            if a < 0:
                continue
            b = ((p2[1] - p0[1]) * (x + .5 - p2[0])
                 + (p0[0] - p2[0]) * (y + .5 - p2[1])) * inv
            if b < 0:
                continue
            if 1.0 - a - b < 0:
                continue
            buf[y * size + x] = 1


def _face_has_ink(px, tw, th, uv):
    """Does any texel under this face actually get drawn?"""
    u0, v0, u1, v1 = uv
    x0, x1 = sorted((u0, u1))
    y0, y1 = sorted((v0, v1))
    xa, xb = int(math.floor(x0)), max(int(math.ceil(x1)), int(math.floor(x0)) + 1)
    ya, yb = int(math.floor(y0)), max(int(math.ceil(y1)), int(math.floor(y0)) + 1)
    for y in range(max(0, ya), min(th, yb)):
        for x in range(max(0, xa), min(tw, xb)):
            if px[x, y][3] >= 8:
                return True
    return False


def drop_invisible(elements, texture):
    """Throw away boxes whose texture is transparent everywhere.

    Cobblemon builds cosmetic parts straight into the base geometry and turns
    them on with nothing but texture alpha - Squirtle carries a 12x5 quad across
    his face that is only sunglasses on the variants that paint them, and is
    empty on the base form. `draw_quad` already skips those texels, but the
    silhouette masks never look at the texture at all, so they counted that quad
    as a solid slab: the reference head measured 12 wide against our 8, and the
    honest score of 98.6 on the side view read as 74.3 in front. I was one step
    from "fixing" our model by adding a phantom cube nobody can see.

    Per BOX, never per face - a face is routinely left untextured because a
    neighbour covers it, and dropping those is the bug that scored the bulb 47%.
    A box with no ink anywhere is a different animal: it is not hidden, it is
    not drawn.
    """
    # Either a path or an already-composited image. The second form exists
    # because the game's texture is not always one file: Charmander's flame
    # lives in a separate layer, and a tool that can only open a path draws
    # him without it. See tools/layers.py.
    tex = (texture if hasattr(texture, 'convert')
           else Image.open(texture)).convert('RGBA')
    tw, th = tex.size
    px = tex.load()

    # SLABS OF ONE CUBE STAND OR FALL TOGETHER. Slicing splits a cube's UV into
    # strips, and a strip that lands on a transparent part of the sheet has no
    # ink of its own - so a wing membrane painted with alpha kept its whole cube
    # on the reference side and lost half its slabs on ours. Aerodactyl measured
    # 14.1 deep against the reference's 103, and the difference was not geometry
    # at all: it was this test running once per slab instead of once per cube.
    inked = {}
    for el in elements:
        key = el.sliced_from or el.name
        if inked.get(key):
            continue
        inked[key] = any(_face_has_ink(px, tw, th, uv)
                         for uv in el.faces.values())
    return [el for el in elements if inked.get(el.sliced_from or el.name)]


def solid_mask(elements, yaw, pitch, size, fit, margin=0.12):
    """The outline the SOLID cuts out, ignoring which faces carry texture.

    Masking a textured render instead was wrong in a way that only showed up
    once parts were compared one at a time: a face legitimately skipped because
    a neighbouring part covers it simply vanishes when that neighbour is not in
    the picture, and the part reads as half missing. The bulb scored 47% that
    way and was very nearly rebuilt over it.
    """
    centre, span = fit
    scale = size * (1.0 - 2 * margin) / span
    cam = Camera(yaw, pitch, scale, size / 2.0, size / 2.0, centre)
    buf = bytearray(size * size)
    for el in elements:
        for face in ALL_FACES:
            quad = [cam.project(place(el, p))
                    for p in face_quad(el.raw_lo, el.raw_hi, face)]
            fill_tri(buf, size, quad[0], quad[1], quad[2])
            fill_tri(buf, size, quad[0], quad[2], quad[3])
    return [[bool(buf[y * size + x]) for x in range(size)] for y in range(size)]


def visible_map(elements, yaw, pitch, size, fit, margin=0.12):
    """Which box the viewer actually sees at each pixel; -1 for background.

    The reason this exists rather than a plain per-part silhouette: a part
    compared on its own counts the half of itself that is buried inside the
    body. The reference's bulb sinks a third of its height into the torso and
    ours does not, which is a real difference and a completely invisible one -
    scoring it punished a model that looks right for a reason nobody can see.

    What the player can see is the frontmost surface, so that is what gets
    compared: for each pixel, which part won.
    """
    centre, span = fit
    scale = size * (1.0 - 2 * margin) / span
    cam = Camera(yaw, pitch, scale, size / 2.0, size / 2.0, centre)
    zbuf = [1e30] * (size * size)
    ids = [-1] * (size * size)
    for index, el in enumerate(elements):
        for face in ALL_FACES:
            quad = [cam.project(place(el, p))
                    for p in face_quad(el.raw_lo, el.raw_hi, face)]
            _depth_id_tri(zbuf, ids, size, quad[0], quad[1], quad[2], index)
            _depth_id_tri(zbuf, ids, size, quad[0], quad[2], quad[3], index)
    return ids


def _depth_id_tri(zbuf, ids, size, p0, p1, p2, index):
    minx = max(0, int(min(p0[0], p1[0], p2[0])))
    maxx = min(size - 1, int(max(p0[0], p1[0], p2[0])) + 1)
    miny = max(0, int(min(p0[1], p1[1], p2[1])))
    maxy = min(size - 1, int(max(p0[1], p1[1], p2[1])) + 1)
    det = (p1[1] - p2[1]) * (p0[0] - p2[0]) + (p2[0] - p1[0]) * (p0[1] - p2[1])
    if abs(det) < 1e-9:
        return
    inv = 1.0 / det
    for y in range(miny, maxy + 1):
        for x in range(minx, maxx + 1):
            a = ((p1[1] - p2[1]) * (x + .5 - p2[0])
                 + (p2[0] - p1[0]) * (y + .5 - p2[1])) * inv
            if a < 0:
                continue
            b = ((p2[1] - p0[1]) * (x + .5 - p2[0])
                 + (p0[0] - p2[0]) * (y + .5 - p2[1])) * inv
            if b < 0:
                continue
            c = 1.0 - a - b
            if c < 0:
                continue
            z = a * p0[2] + b * p1[2] + c * p2[2]
            i = y * size + x
            if z < zbuf[i]:
                zbuf[i] = z
                ids[i] = index


def _sample(tex_px, tw, th, u, v):
    iu = int(u)
    iv = int(v)
    if iu < 0:
        iu = 0
    elif iu >= tw:
        iu = tw - 1
    if iv < 0:
        iv = 0
    elif iv >= th:
        iv = th - 1
    return tex_px[iu, iv]


def draw_quad(px, zbuf, w, h, pts, uvs, tex_px, tw, th, shade):
    """Rasterise one textured quad as two triangles, with a depth buffer."""
    for tri in ((0, 1, 2), (0, 2, 3)):
        p = [pts[i] for i in tri]
        t = [uvs[i] for i in tri]
        minx = max(0, int(math.floor(min(q[0] for q in p))))
        maxx = min(w - 1, int(math.ceil(max(q[0] for q in p))))
        miny = max(0, int(math.floor(min(q[1] for q in p))))
        maxy = min(h - 1, int(math.ceil(max(q[1] for q in p))))
        if minx > maxx or miny > maxy:
            continue
        x0, y0 = p[0][0], p[0][1]
        x1, y1 = p[1][0], p[1][1]
        x2, y2 = p[2][0], p[2][1]
        det = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(det) < 1e-9:
            continue
        inv = 1.0 / det
        for y in range(miny, maxy + 1):
            fy = y + 0.5
            for x in range(minx, maxx + 1):
                fx = x + 0.5
                a = ((y1 - y2) * (fx - x2) + (x2 - x1) * (fy - y2)) * inv
                if a < -1e-6:
                    continue
                b = ((y2 - y0) * (fx - x2) + (x0 - x2) * (fy - y2)) * inv
                if b < -1e-6:
                    continue
                c = 1.0 - a - b
                if c < -1e-6:
                    continue
                z = a * p[0][2] + b * p[1][2] + c * p[2][2]
                # STRICTLY less, so on an EXACT tie the fragment drawn FIRST
                # keeps the pixel. Minecraft draws with GL_LEQUAL and the LAST
                # one keeps it - the opposite. That is not a rounding detail:
                # rendering all 49 species under both rules moves 3565 pixels
                # across 13 of them (Zubat 2064, where the folded wing and the
                # open wing share a plane; Charmeleon 1129, flame on tail tip).
                # Which rule the real client follows is UNVERIFIED - see
                # docs/kanto/SUMMARY-001-049.md XI. Until it is checked, treat
                # any figure taken off coplanar surfaces as a statement about
                # this renderer rather than about the model.
                if z >= zbuf[y * w + x]:
                    continue
                u = a * t[0][0] + b * t[1][0] + c * t[2][0]
                v = a * t[0][1] + b * t[1][1] + c * t[2][1]
                r, g, bl, al = _sample(tex_px, tw, th, u, v)
                if al < 8:
                    continue
                zbuf[y * w + x] = z
                px[x, y] = (int(r * shade), int(g * shade), int(bl * shade), 255)


def draw_floor(px, zbuf, w, h, cam, extent, step=4):
    """A grid on y=0, so "the feet are on the floor" is a thing you can see.

    Drawn AFTER the model and only onto pixels the model never touched. Depth
    testing it against the model was the obvious way and it was wrong: a floor
    line that passes the depth test by a hair still overwrites the creature, and
    the result looks like the model is transparent - which is a far more alarming
    bug than the one actually present, and costs an hour before anybody thinks to
    turn the grid off.
    """
    lines = []
    n = int(extent // step) + 1
    for i in range(-n, n + 1):
        lines.append(((i * step, 0.0, -n * step), (i * step, 0.0, n * step)))
        lines.append(((-n * step, 0.0, i * step), (n * step, 0.0, i * step)))
    for a, b in lines:
        pa = cam.project(a)
        pb = cam.project(b)
        steps = max(2, int(max(abs(pb[0] - pa[0]), abs(pb[1] - pa[1]))))
        for s in range(steps + 1):
            f = s / steps
            x = int(pa[0] + (pb[0] - pa[0]) * f)
            y = int(pa[1] + (pb[1] - pa[1]) * f)
            z = pa[2] + (pb[2] - pa[2]) * f
            if 0 <= x < w and 0 <= y < h and zbuf[y * w + x] > 1e29:
                px[x, y] = (58, 62, 70, 255)


BACKGROUND = (24, 26, 31, 255)


def frame(elements):
    """The centre and span a model would be drawn at if it were alone.

    Split out so two different models can be forced to share one framing.
    Auto-fitting each separately is what makes a comparison lie: the smaller
    model is quietly enlarged until they look the same size, and the one
    difference you most needed to see - proportion - is the one that gets
    normalised away.
    """
    lo, hi = bounds(elements)
    centre = [(lo[0] + hi[0]) / 2.0, (lo[1] + hi[1]) / 2.0, (lo[2] + hi[2]) / 2.0]
    span = max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], 1.0)
    return centre, span


def render(elements, texture, yaw, pitch, size, margin=0.12, floor=True,
           fit=None):
    # Either a path or an already-composited image. The second form exists
    # because the game's texture is not always one file: Charmander's flame
    # lives in a separate layer, and a tool that can only open a path draws
    # him without it. See tools/layers.py.
    tex = (texture if hasattr(texture, 'convert')
           else Image.open(texture)).convert('RGBA')
    tw, th = tex.size
    tex_px = tex.load()

    centre, span = fit if fit is not None else frame(elements)
    scale = size * (1.0 - 2 * margin) / span

    img = Image.new('RGBA', (size, size), BACKGROUND)
    px = img.load()
    zbuf = [1e30] * (size * size)
    cam = Camera(yaw, pitch, scale, size / 2.0, size / 2.0, centre)

    for el in elements:
        rot, _ = el.xform
        for face, (u0, v0, u1, v1) in el.faces.items():
            if face in ('north', 'south', 'east', 'west'):
                # u runs the OTHER way from the order face_quad walks the
                # corners, on all four faces that go round the box.
                #
                # Settled by counting, after five wrong guesses in one evening.
                # The test: for each of the four vertical edges of a cube, work
                # out from face_quad which texture column of each neighbouring
                # face lands on that edge, and measure how far apart those two
                # columns are in colour. Artists paint skin that continues round
                # a box, so the true layout is the one whose seams match.
                #
                # Over 412 cubes from all 49 species the eight candidate layouts
                # split hard into two groups: 51.6 average mismatch, and 290.8.
                # This file was in the 290.8 group. The margin is 5.6x, which is
                # not something a coincidence produces.
                #
                # It has to be done on the uv. Reordering the quad corners also
                # reverses the winding, the back-face test then drops the face,
                # and the model appears to fall apart - that misreading cost two
                # "fixes" that had to be retracted.
                u0, u1 = u1, u0
            # Drawn from the AUTHORED box through the exact transform, not from
            # the Java element - so a preview shows what was built even when what
            # was built cannot be shipped.
            quad = [place(el, p) for p in face_quad(el.raw_lo, el.raw_hi, face)]
            normal = mat_apply(rot, list(FACE_NORMAL[face]))
            pts = [cam.project(p) for p in quad]
            # Winding tells us whether we are looking at the outside of the face.
            area = 0.0
            for i in range(4):
                ax, ay = pts[i][0], pts[i][1]
                bx, by = pts[(i + 1) % 4][0], pts[(i + 1) % 4][1]
                area += ax * by - bx * ay
            if area <= 0:
                continue
            shade = SHADE[_dominant(normal)]
            uvs = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
            draw_quad(px, zbuf, size, size, pts, uvs, tex_px, tw, th, shade)

    if floor:
        draw_floor(px, zbuf, size, size, cam, span)
    return img


def _dominant(normal):
    ax, ay, az = abs(normal[0]), abs(normal[1]), abs(normal[2])
    if ay >= ax and ay >= az:
        return 'up' if normal[1] > 0 else 'down'
    if az >= ax:
        return 'south' if normal[2] > 0 else 'north'
    return 'east' if normal[0] > 0 else 'west'


# Negative pitch puts the camera BELOW. The view direction is the inverse
# rotation applied to (0, 0, -1), which for pitch -70 comes out (0, +0.940,
# -0.342) - pointing up. The entry below was called 'top' for months and every
# "from above" number in the docs was really a number from underneath. It was
# caught by drawing Ivysaur's bulb alone: the panel showed three nested squares,
# the 8x8 bud with the 6x6 collar and the 4x4 stalk inside it, which is what the
# UNDERSIDE of that stack looks like. From above it is one solid pink lid.
#
# Both views are kept. Reading a creature from below is worth doing - it is the
# only angle that shows what the belly hides - it just must not be labelled top.
VIEWS = [
    ('front', 0, 0),
    ('three-quarter', -35, -18),
    ('side', -90, 0),
    ('back', 180, 0),
    ('top', 0, 70),
    ('bottom', 0, -70),
]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('geo')
    ap.add_argument('texture')
    ap.add_argument('-o', '--out', default='preview.png')
    ap.add_argument('--size', type=int, default=960)
    ap.add_argument('--views', default='front,three-quarter,side,back',
                    help='comma-separated: ' + ','.join(v[0] for v in VIEWS))
    ap.add_argument('--no-yaw180', action='store_true',
                    help='skip the half turn the compiler bakes in')
    ap.add_argument('--hide', default='',
                    help='comma-separated cube-name prefixes to leave out')
    ap.add_argument('--exact', action='store_true',
                    help='draw the model AS AUTHORED, tilts and all, whether '
                         'or not a vanilla client could ship it. Required to '
                         'look at a reference at all, and therefore required '
                         'to compare a copy against its original by eye.')
    ap.add_argument('--snap', action='store_true',
                    help='force illegal angles onto the nearest legal one and '
                         'report each, instead of refusing to draw')
    ap.add_argument('--clip',
                    help='name (or name suffix) of a clip in the animation '
                         'file beside the geometry, drawn instead of the rest '
                         'pose. A model can only be judged standing still for '
                         'so long: half of what is wrong with a copy is wrong '
                         'only while it moves.')
    ap.add_argument('--time', type=float, default=0.0,
                    help='seconds into the clip')
    ap.add_argument('--raw', action='store_true',
                    help='draw every bone, including the ones the shipped mod '
                         'hides in this state. For looking at the file rather '
                         'than at the creature a player sees.')
    args = ap.parse_args()

    model = Model(args.geo)
    pose = rest_pose_for(args.geo)
    if pose:
        print(f'  rest pose: {len(pose)} bone(s) posed at build time')
    if args.clip:
        from animate import load_animations
        anim_path = re.sub(r'\.geo\.json$', '.animation.json', args.geo)
        clips = load_animations(anim_path)
        name = next((k for k in clips if k == args.clip), None) \
            or next((k for k in sorted(clips) if k.endswith(args.clip)), None)
        if name is None:
            raise SystemExit(f'no clip ending in {args.clip!r} in {anim_path}\n'
                             f'  have: {", ".join(sorted(clips))}')
        clip = clips[name]
        pose = clip.pose(args.time, pose)
        print(f'  clip {name} at t={args.time:.3f}s '
              f'({len(pose)} bone(s) moved)')
    # The same shared hinge the build uses. Without it the preview flattens the
    # model one way and the pack ships it another, which is how a Pikachu whose
    # smile was already fixed kept rendering without one.
    elements = flatten(model, yaw180=not args.no_yaw180, snap=args.snap,
                       exact=args.exact, pivot_for=hinge_for(args.geo),
                       pose=pose)
    # What the SHIPPED mod hides in this state. Reading it is not optional: the
    # previewer that ignores it draws Pidgey with four wings and Zubat with two
    # mouths, and then a day goes into "fixing" a model that was never wrong.
    if args.clip and not args.raw:
        gone = hidden_for(args.geo, args.clip)
        if gone:
            before = len(elements)
            elements = [e for e in elements
                        if e.cube.bone.name not in gone]
            print(f'  mod hides {before - len(elements)} element(s) in state '
                  f'{args.clip!r}: {", ".join(sorted(gone))}')
    if args.hide:
        drop = tuple(p for p in args.hide.split(',') if p)
        before = len(elements)
        elements = [e for e in elements if not e.name.startswith(drop)]
        print(f'  hid {before - len(elements)} element(s) matching {drop}')
    lo, hi = bounds(elements)
    print(f'{model.identifier}: {len(elements)} elements, '
          f'extent x[{lo[0]:.2f},{hi[0]:.2f}] y[{lo[1]:.2f},{hi[1]:.2f}] '
          f'z[{lo[2]:.2f},{hi[2]:.2f}]')
    if abs(lo[1]) > 1e-6:
        print(f'  ! feet sit at y={lo[1]:.3f}, not 0 - seating will be off by '
              f'{lo[1] / 16.0:.4f} blocks')

    wanted = [v for v in VIEWS if v[0] in args.views.split(',')]
    tiles = [render(elements, args.texture, yaw, pitch, args.size)
             for _, yaw, pitch in wanted]
    strip = Image.new('RGBA', (args.size * len(tiles), args.size))
    for i, tile in enumerate(tiles):
        strip.paste(tile, (i * args.size, 0))
    strip.save(args.out)
    print(f'  wrote {args.out}  ({", ".join(v[0] for v in wanted)})')


if __name__ == '__main__':
    main()
