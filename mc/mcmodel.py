#!/usr/bin/env python3
"""Geometry core: read an authored Bedrock model, flatten it to Java elements.

Two formats meet here and they do NOT overlap cleanly, which is the whole reason
this module exists rather than a dict copy at the call site.

The AUTHORED side is Bedrock geometry (`.geo.json`, format 1.12.0) - the same
shape Blockbench writes and the same shape the reference library is in. It has
what an artist needs: a bone tree, pivots, free rotation on three axes, per-cube
inflate, per-face UV.

The EMITTED side is a Java item model. It has none of that. An element is an
axis-aligned box; it may carry ONE rotation, about ONE axis, and the angle must
be one of five values. There is no bone tree at all - the client draws the
element list and nothing else.

So the flatten is not a format conversion, it is a proof: every cube's total
orientation, once the bone chain is composed onto it, has to land inside Java's
tiny legal set. When it does not, that is a modelling mistake and this module
says which cube and by how much instead of rounding it off quietly. A snapped
angle is a limb that no longer meets its socket, and it is invisible in JSON.
"""

import json
import math
import os
import re

# Java's entire vocabulary of element rotation. Not a style choice on our side -
# the client rejects anything else, and a model carrying an illegal angle fails
# to load with a parse error rather than drawing wrong.
LEGAL_ANGLES = (-45.0, -22.5, 0.0, 22.5, 45.0)
AXES = ('x', 'y', 'z')

FACES = ('north', 'south', 'east', 'west', 'up', 'down')

# What a face becomes when the model is spun half a turn about Y. Needed because
# the creature is authored facing north - the way every Blockbench rig and every
# vanilla entity model is - while a display entity at yaw 0 looks south.
YAW180_FACE = {
    'north': 'south', 'south': 'north',
    'east': 'west', 'west': 'east',
    'up': 'up', 'down': 'down',
}


# --------------------------------------------------------------------------
# small linear algebra - no numpy on this machine, and 3x3 does not need it
# --------------------------------------------------------------------------

def mat_ident():
    return [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]


def mat_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)]
            for i in range(3)]


def mat_apply(m, v):
    return [sum(m[i][k] * v[k] for k in range(3)) for i in range(3)]


def rot_x(deg):
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return [[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]]


def rot_y(deg):
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return [[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]]


def rot_z(deg):
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return [[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]


ROT_MAKER = {'x': rot_x, 'y': rot_y, 'z': rot_z}


def euler(rx, ry, rz):
    """Bedrock's rotation order - Z then Y then X - and Bedrock's HANDEDNESS.

    Rotations about x and z run the opposite way to the ordinary right-handed
    convention; rotations about y run the same way. That combination is not two
    unrelated corrections, it is one: mirroring the y axis sends a rotation
    R(n, t) to R(Mn, -t), which negates x and z while leaving y alone. Bedrock's
    space is left-handed with y up, and this line is where that is paid for.

    Each half was found separately, and neither was visible without the other's
    test case:

      z   `battle_idle` flings the vines DOWN through the floor with the plain
          sign and arcs them UP over the back with this one. Nothing in a stand
          or a walk shows it: those turn about one axis at a time.
      x   the walk pitches the body the wrong way. Invisible by eye - it was
          called correct twice from screenshots - and unmistakable once the
          silhouette's long axis was measured against a recording of the real
          thing: the reference leans -16.99 degrees on average, the plain sign
          gives +7.03, this one gives -13.56, and the per-frame error drops from
          24.02 degrees to 3.50.

    The measurement matters more than the conclusion. A side view cannot tell a
    mirrored image from an inverted pitch, so the facing had to be pinned first
    (the bulb sits at 0.66 of the width in the reference and 0.71 here) before
    the angle meant anything at all.

    Written out because guessing it is a silent quarter turn on any part that
    uses two axes at once, and the reference models do use two at once.

    All six orderings of the axes were tried too, and rejected: every one of
    them leaves the vine tip twenty units below the creature, so the order was
    never the problem.
    """
    return mat_mul(rot_z(-rz), mat_mul(rot_y(ry), rot_x(-rx)))


def vec_add(a, b):
    return [a[0] + b[0], a[1] + b[1], a[2] + b[2]]


def vec_sub(a, b):
    return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]


def vec_neg(a):
    return [-a[0], -a[1], -a[2]]


# --------------------------------------------------------------------------
# authored model
# --------------------------------------------------------------------------

class Cube:
    """One box as authored, still in its bone's local space."""

    def __init__(self, bone, raw, index):
        self.bone = bone
        self.index = index
        self.name = raw.get('name') or f'{bone.name}[{index}]'
        self.origin = [float(v) for v in raw['origin']]
        self.size = [float(v) for v in raw['size']]
        self.inflate = float(raw.get('inflate', 0.0))
        self.rotation = [float(v) for v in raw.get('rotation', (0, 0, 0))]
        self.pivot = [float(v) for v in raw.get('pivot', bone.pivot)]
        self.uv = raw.get('uv')
        self.mirror = bool(raw.get('mirror', False))
        # How many axis-aligned slabs to approximate an illegal tilt with. Zero
        # means "this cube must be legal on its own".
        self.slices = int(raw.get('slices', 0))
        self.slice_axis = raw.get('slice_axis', 'auto')
        self.raw = raw
        # Carried by the rig, drawn by nothing. The vines are the reason this
        # exists: Bulbasaur HAS them, every animation that uses them needs the
        # bone chain to be there, and no official render shows them at rest -
        # they are coiled inside the bulb at angles a vanilla client cannot
        # draw anyway. Deleting them would make the model wrong the day someone
        # animates Vine Whip; drawing them would make it wrong today.
        self.hidden = bool(raw.get('hidden', False))
        # Faces the model deliberately leaves out. A face buried inside another
        # cube costs texture area and draws for nothing, and on a 64x64 sheet
        # that area IS the budget.
        self.skip = set(raw.get('skip_faces', ()))

    def box(self):
        """Min and max corner with inflate applied, in bone-local space."""
        lo = [self.origin[i] - self.inflate for i in range(3)]
        hi = [self.origin[i] + self.size[i] + self.inflate for i in range(3)]
        return lo, hi

    def net_size(self):
        """Width and height of this cube's six-face net, in texture pixels.

        A zero-thickness cube is a single quad, not a box: it has two faces that
        coincide and four that have no area at all. Giving it a full net would
        reserve an empty cross on the sheet, and on 64x64 that is real money.
        """
        w, h, d = (max(1, int(math.ceil(abs(s)))) for s in self.size)
        if self._flat_axis() is not None:
            fw, fh = self._flat_face_size()
            return fw, fh
        return 2 * d + 2 * w, d + h

    def _flat_axis(self):
        for i in range(3):
            if abs(self.size[i]) < 1e-9:
                return i
        return None

    def _flat_face_size(self):
        i = self._flat_axis()
        dims = [max(1, int(math.ceil(abs(s)))) for s in self.size]
        if i == 0:      # flat across X: the quad is Z by Y
            return dims[2], dims[1]
        if i == 1:      # flat across Y: the quad is X by Z
            return dims[0], dims[2]
        return dims[0], dims[1]     # flat across Z: the quad is X by Y


class Bone:
    def __init__(self, raw):
        self.name = raw['name']
        self.parent_name = raw.get('parent')
        self.parent = None
        self.children = []
        self.pivot = [float(v) for v in raw.get('pivot', (0, 0, 0))]
        self.rotation = [float(v) for v in raw.get('rotation', (0, 0, 0))]
        self.cubes = [Cube(self, c, i) for i, c in enumerate(raw.get('cubes', ()))]

    def chain(self):
        """This bone and every ancestor, root first."""
        out = []
        node = self
        while node is not None:
            out.append(node)
            node = node.parent
        out.reverse()
        return out


_ORPHAN_WARNED = set()


class Model:
    def __init__(self, path):
        # utf-8-sig, not utf-8: Blockbench and every Windows tool that has ever
        # touched one of these files may leave a byte-order mark on the front,
        # and a BOM makes the JSON parser fail on character zero with a message
        # that says nothing about what actually happened.
        with open(path, 'r', encoding='utf-8-sig') as f:
            raw = json.load(f)
        geo = raw['minecraft:geometry'][0]
        desc = geo['description']
        self.path = path
        self.raw = raw
        self.geo = geo
        self.identifier = desc['identifier']
        self.texture_width = int(desc.get('texture_width', 64))
        self.texture_height = int(desc.get('texture_height', 64))
        self.bones = []
        by_name = {}
        for b in geo['bones']:
            bone = Bone(b)
            if bone.name in by_name:
                raise ValueError(f'{self.identifier}: two bones named "{bone.name}"')
            self.bones.append(bone)
            by_name[bone.name] = bone
        for bone in self.bones:
            if bone.parent_name:
                if bone.parent_name not in by_name:
                    # A dangling parent is Cobblemon's own bookkeeping, not our
                    # problem to refuse over: Arcanine points a tail locator at
                    # `tail_fluff5`, which is not in the file. Refusing to load
                    # stopped the whole pack on species 59 of 151. The orphan
                    # becomes a root instead, which is where a bone with no
                    # parent belongs, and the name is reported once.
                    if self.identifier not in _ORPHAN_WARNED:
                        _ORPHAN_WARNED.add(self.identifier)
                        print(f'{self.identifier}: bone "{bone.name}" points at '
                              f'a parent that is not in the file '
                              f'("{bone.parent_name}") - treated as a root')
                    bone.parent_name = None
                    continue
                bone.parent = by_name[bone.parent_name]
                bone.parent.children.append(bone)
        self.by_name = by_name

    def cubes(self):
        for bone in self.bones:
            for cube in bone.cubes:
                yield cube

    def rest_transform(self, bone, pose=None):
        """Where this bone's chain puts a point, at rest or in a given pose.

        One link is R.(v - p) + p, which is R.v + (p - R.p). The chain composes
        ROOT FIRST and OUTWARD: root(child(...(leaf(v)))). Getting that order
        backwards is invisible for as long as at most one bone in any chain has
        a non-zero rotation - which is true of every rest pose we have written so
        far, and false of every animation frame we are about to write. It was
        wrong here for a day and cost nothing until the moment it would have cost
        everything.

        `pose` is {bone name: {rotation, position, scale}} in Bedrock's terms:
        the animated rotation ADDS to the bone's rest rotation, the animated
        position shifts the bone and everything under it, and the animated scale
        squeezes the bone ABOUT ITS OWN PIVOT - not about the model origin. This
        function ignored scale entirely until Bulbasaur's vines were compared
        against a second implementation: `ground_idle` squeezes the whole vine
        group to 0.8 in x, and drawing them unsqueezed is a quiet lie in every
        reference picture the project has ever measured against.

        The returned matrix is therefore a rotation only while no scale is in
        play, which is every rest pose - so nothing downstream that asks whether
        an angle is legal sees anything new.
        """
        rot = mat_ident()
        trans = [0.0, 0.0, 0.0]
        for node in bone.chain():
            rx, ry, rz = node.rotation
            shift = [0.0, 0.0, 0.0]
            scale = None
            if pose and node.name in pose:
                channel = pose[node.name]
                arot = channel.get('rotation')
                if arot:
                    rx, ry, rz = rx + arot[0], ry + arot[1], rz + arot[2]
                apos = channel.get('position')
                if apos:
                    shift = list(apos)
                ascale = channel.get('scale')
                if ascale:
                    scale = list(ascale)
            r = euler(rx, ry, rz)
            if scale:
                r = mat_mul(r, [[scale[0], 0.0, 0.0],
                                [0.0, scale[1], 0.0],
                                [0.0, 0.0, scale[2]]])
            p = node.pivot
            link = vec_add(vec_sub(p, mat_apply(r, p)), shift)
            trans = vec_add(mat_apply(rot, link), trans)
            rot = mat_mul(rot, r)
        return rot, trans


# --------------------------------------------------------------------------
# legality
# --------------------------------------------------------------------------

def _matrix_close(a, b, eps):
    return all(abs(a[i][j] - b[i][j]) < eps for i in range(3) for j in range(3))


def is_axis_swap(rot, eps=1e-9):
    """Is this rotation a multiple of a quarter turn about some axis?

    Such a rotation sends every axis onto another axis, so it turns an
    axis-aligned box into another axis-aligned box - which means it can be baked
    into coordinates exactly and costs nothing, the same way the model's half
    turn already is.

    Worth having because it is not rare: the flame on Charmander's tail is two
    quads crossed at ninety degrees, and wings, fins and crests are built the
    same way all over the library. Refusing those as "illegal angles" would send
    a whole class of shapes to the slicer for no reason.
    """
    for i in range(3):
        for j in range(3):
            v = rot[i][j]
            if abs(v) > eps and abs(abs(v) - 1.0) > eps:
                return False
    return True


def bake_axis_swap(el, rot, trans):
    """Fold a quarter-turn rotation into the box and the face names."""
    pts = []
    for x in (el.raw_lo[0], el.raw_hi[0]):
        for y in (el.raw_lo[1], el.raw_hi[1]):
            for z in (el.raw_lo[2], el.raw_hi[2]):
                pts.append(vec_add(mat_apply(rot, [x, y, z]), trans))
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    el.raw_lo, el.raw_hi = lo, hi
    el.lo, el.hi = lo, hi
    el.xform = (mat_ident(), [0.0, 0.0, 0.0])
    el.java = None
    moved = {}
    for face, uv in el.faces.items():
        n = mat_apply(rot, list(FACE_NORMAL[face]))
        for other, on in FACE_NORMAL.items():
            if all(abs(n[i] - on[i]) < 1e-6 for i in range(3)):
                moved[other] = uv
                break
    el.faces = moved


FACE_NORMAL = {
    'north': (0.0, 0.0, -1.0), 'south': (0.0, 0.0, 1.0),
    'east': (1.0, 0.0, 0.0), 'west': (-1.0, 0.0, 0.0),
    'up': (0.0, 1.0, 0.0), 'down': (0.0, -1.0, 0.0),
}


def classify_rotation(rot):
    """Name the single-axis Java rotation this matrix is, or return None.

    Returning None is not a failure to be papered over: it means the part sits at
    an angle the client cannot draw, and the caller has to say so out loud.
    """
    if _matrix_close(rot, mat_ident(), 1e-7):
        return 'x', 0.0
    for axis in AXES:
        for angle in LEGAL_ANGLES:
            if angle == 0.0:
                continue
            if _matrix_close(rot, ROT_MAKER[axis](angle), 1e-7):
                return axis, angle
    return None


def nearest_legal(rot):
    """Closest legal rotation and how far off it is, in degrees, for the error.

    A number turns "this cube is illegal" into "this cube is 7.5 degrees off",
    which is the difference between a puzzle and a fix.
    """
    best = None
    for axis in AXES:
        for angle in LEGAL_ANGLES:
            cand = ROT_MAKER[axis](angle)
            # Frobenius distance is monotone in the geodesic angle, which is all
            # the ranking needs.
            err = math.sqrt(sum((cand[i][j] - rot[i][j]) ** 2
                                for i in range(3) for j in range(3)))
            if best is None or err < best[2]:
                best = (axis, angle, err)
    axis, angle, err = best
    # ||A - B||_F for rotations is 2*sqrt(2)*sin(theta/2).
    ratio = min(1.0, err / (2.0 * math.sqrt(2.0)))
    return axis, angle, math.degrees(2.0 * math.asin(ratio))


def solve_pivot(rot, trans, axis):
    """A point P and a leftover shift S with  R.(v - P) + P + S == R.v + trans.

    Java states an element's rotation as an axis, an angle and an ORIGIN, so the
    composed transform has to be re-expressed around a point. (I - R) is singular
    along the rotation axis - every point on that axis is an equally correct
    answer - so the system is solved in the plane across it, and whatever motion
    was left along the axis comes back as S and is added to the box instead.
    Nothing is dropped: S is usually zero, and when it is not, silently losing it
    would slide the part along its own hinge.
    """
    i = AXES.index(axis)
    j, k = [n for n in range(3) if n != i]
    a = 1.0 - rot[j][j]
    b = -rot[j][k]
    c = -rot[k][j]
    d = 1.0 - rot[k][k]
    det = a * d - b * c
    p = [0.0, 0.0, 0.0]
    if abs(det) > 1e-12:
        tj, tk = trans[j], trans[k]
        p[j] = (d * tj - b * tk) / det
        p[k] = (a * tk - c * tj) / det
    produced = vec_sub(p, mat_apply(rot, p))
    return p, vec_sub(trans, produced)


# --------------------------------------------------------------------------
# flatten
# --------------------------------------------------------------------------

class Element:
    """One flattened box, in two forms that are not the same thing.

    `xform` is the EXACT placement - a rotation matrix and a translation, however
    the model was authored. The previewer draws from this, so a preview never
    lies about what the artist built.

    `java` is what a vanilla client can be told: one axis, one of five angles,
    about a point, or None for an axis-aligned box. It is only filled in when the
    exact rotation happens to be expressible, and the emitter refuses to ship a
    model where it is not.

    Keeping them apart is what lets us hold our model against a reference whose
    angles Java cannot draw, and see OUR error rather than the error the snapping
    introduced. Measuring against a distorted target was quietly costing about
    fifteen points of match on the side view.
    """

    def __init__(self, cube, raw_lo, raw_hi):
        self.cube = cube
        self.name = cube.name
        self.raw_lo = raw_lo          # the authored box, before placement
        self.raw_hi = raw_hi
        self.xform = (mat_ident(), [0.0, 0.0, 0.0])
        self.java = None              # None, or (axis, angle, origin)
        self.lo = raw_lo              # Java element box
        self.hi = raw_hi
        self.faces = {}               # AUTHORED face name -> (u0,v0,u1,v1) px
        self.yawed = False            # has the half turn been baked in?
        self.rig_only = False         # exists for animation, never drawn
        self.sliced_from = None       # set when this is one slab of a tilt

    def emitted_face(self, face):
        """What an authored face is called once the half turn is baked."""
        return YAW180_FACE[face] if self.yawed else face

    @property
    def rotation(self):
        """Back-compatible name for the Java form."""
        return self.java


def flatten(model, yaw180=True, snap=False, exact=False, include_hidden=False,
            pose=None, pivot_for=None):
    """Every cube in model space, with its rotation proved legal.

    `yaw180` bakes the half turn that puts the creature's face along +Z, which is
    where a display entity at yaw 0 looks. It is baked rather than emitted
    because 180 degrees is not in Java's legal set at all - but on an
    axis-aligned box that same turn is exactly a sign flip on x and z plus a swap
    of the faces looking along them, which costs nothing and stays exact.
    """
    out = []
    problems = []
    snapped = []
    for cube in model.cubes():
        if cube.hidden and not include_hidden:
            continue
        bone_rot, bone_trans = model.rest_transform(cube.bone, pose)
        own = euler(*cube.rotation)

        # The cube turns about its own pivot inside the bone; the bone chain then
        # carries the result.  own:  R.v + (p - R.p)      bone: B.v + t
        # composed:  (B.R).v + B.(p - R.p) + t
        rot = mat_mul(bone_rot, own)
        own_trans = vec_sub(cube.pivot, mat_apply(own, cube.pivot))
        trans = vec_add(mat_apply(bone_rot, own_trans), bone_trans)

        raw_lo, raw_hi = cube.box()
        el = Element(cube, raw_lo, raw_hi)
        el.xform = (rot, trans)
        if cube.hidden:
            # Carried for the rig and drawn by nothing. It still gets placed, so
            # a structural view can show that the bones ARE there - a vine chain
            # that exists only in the file and cannot be seen anywhere is
            # indistinguishable from one that was never written.
            el.rig_only = True
            el.lo, el.hi = raw_lo, raw_hi
            if yaw180:
                bake_yaw180(el)
            out.append(el)
            continue

        named = classify_rotation(rot)
        if named is None and is_axis_swap(rot):
            # A quarter turn is not an angle a Java element can carry, but on an
            # axis-aligned box it is only a relabelling of coordinates and faces.
            assign_faces(el, model)
            bake_axis_swap(el, rot, trans)
            if yaw180:
                bake_yaw180(el)
            out.append(el)
            continue

        if named is None and cube.slices and not exact:
            probe = Element(cube, *cube.box())
            probe.faces = {}
            assign_faces(probe, model)
            for slab, index in slice_tilted(cube, rot, trans, model, cube.slices):
                slice_faces(slab, index, cube.slices, probe.faces, cube.skip)
                if yaw180:
                    bake_yaw180(slab)
                out.append(slab)
            continue

        if named is None:
            axis, angle, off = nearest_legal(rot)
            if exact:
                # Drawn exactly as authored; simply not shippable. The previewer
                # wants the truth, the emitter will refuse it later.
                el.lo, el.hi = raw_lo, raw_hi
                assign_faces(el, model)
                if yaw180:
                    bake_yaw180(el)
                out.append(el)
                continue
            # A cube may opt into snapping on its own. Slicing is the better
            # approximation and is preferred wherever it works, but it needs
            # depth to cut along, and a zero-thickness quad has none - so a flat
            # decorative card at an impossible angle has exactly two options,
            # snap or disappear, and snapping is the one that leaves a creature
            # with both its ears.
            if not snap and not cube.raw.get('snap'):
                problems.append(
                    f'  {cube.name}: rotation {cube.rotation} under bone '
                    f'"{cube.bone.name}" lands {off:.2f} deg from the nearest '
                    f'angle a vanilla client can draw ({angle:+g} about {axis}). '
                    f'Add "slices": 5 to approximate the tilt with axis-aligned '
                    f'slabs, or re-author the cube.')
                continue
            # Snapping is for LOOKING at somebody else's model, not for shipping
            # ours. It moves the part, and how far it moved is printed so the
            # damage is on screen rather than discovered later.
            snapped.append(f'  {cube.name}: {off:.1f} deg -> {angle:+g} {axis}')
            named = (axis, angle)
            # THE PIVOT IS PART OF THE ROTATION, NOT SEPARATE FROM IT.
            # Replacing `rot` and keeping `trans` looks harmless and is not:
            # `trans` was derived so that the cube's pivot lands where the
            # authored rotation puts it, so reusing it under a different
            # rotation slides the whole box. Squirtle's arms measured 7.1 units
            # tall against the reference's 5.5 and sat 0.83 out of place from
            # this alone - the boxes were the right size, turned by the right
            # amount, about the wrong centre.
            #
            # So: pin the pivot's image first, then solve for the translation
            # that keeps it there. The angle changes; the joint does not move.
            # THE PIVOT HAS TO BE SHARED, NOT JUST THE ANGLE. Pinning each
            # cube's own pivot keeps that cube's joint still, which is right for
            # a limb and wrong for a decal: Pikachu's smile is five quads lying
            # three hundredths of a unit on the muzzle, and when the muzzle and
            # the quads each turned the same 10 degrees about their own pivots,
            # the clearance did not survive - it became MINUS 0.18, and the
            # smile ended up inside the face it is drawn on. The model measured
            # fine and rendered a Pikachu with no mouth.
            #
            # `pivot_for` lets a species name a group that must turn about ONE
            # point. Relative offsets inside such a group are then preserved
            # exactly, because every member undergoes the same rigid motion.
            hinge = pivot_for(cube) if pivot_for else cube.pivot
            anchor = vec_add(mat_apply(rot, hinge), trans)
            rot = ROT_MAKER[axis](angle)
            trans = vec_sub(anchor, mat_apply(rot, hinge))
            el.xform = (rot, trans)

        axis, angle = named
        if angle == 0.0:
            el.lo = vec_add(raw_lo, trans)
            el.hi = vec_add(raw_hi, trans)
            el.java = None
        else:
            origin, leftover = solve_pivot(rot, trans, axis)
            el.lo = vec_add(raw_lo, leftover)
            el.hi = vec_add(raw_hi, leftover)
            el.java = (axis, angle, origin)

        assign_faces(el, model)
        if yaw180:
            bake_yaw180(el)
        out.append(el)

    if problems:
        raise ValueError(
            f'{model.identifier}: {len(problems)} cube(s) cannot be drawn by a '
            f'vanilla client:\n' + '\n'.join(problems))
    if snapped:
        print(f'{model.identifier}: {len(snapped)} cube(s) SNAPPED to the '
              f'nearest angle a vanilla client can draw:')
        for line in snapped:
            print(line)
    return out


def box_uv(cube):
    """Unfold Bedrock's box-uv shorthand into explicit per-face rectangles.

    Our own models never use this - they carry per-face UV, because an implied
    face order is exactly the kind of thing that is wrong for a week before
    anybody notices a creature's left flank on its chest. It is supported anyway
    because the REFERENCE library is written this way, and being able to load a
    real production model and put it through the same pipeline is the only honest
    way to find out whether the pipeline or the art is at fault.

    The net, left to right along the middle row, is: WEST, north, EAST, south -
    with up and down sitting above the middle two.

    West first, not east. That order was wrong here for the whole project and
    it was proved wrong by counting: of the 42 cubes in the reference library
    that stand clearly off the centre line and paint exactly one of their two
    lateral faces, 39 painted the face this function called INWARD. Charmeleon's
    eyes are the visible case - his blue and white texels sat on the face we
    turned into the skull, so every picture of him showed two black specks
    where the game shows eyes.

    This never touched what ships. The mod hands Cobblemon's geometry to
    GeckoLib, which does its own unwrapping; this reader exists to draw study
    pictures and to measure them. What it broke was my own evidence.
    """
    u, v = (float(n) for n in cube.uv)
    w, h, d = (abs(s) for s in cube.size)
    rects = {
        'up':    (u + d,         v,     w, d),
        'down':  (u + d + w,     v,     w, d),
        'west':  (u,             v + d, d, h),
        'north': (u + d,         v + d, w, h),
        'east':  (u + d + w,     v + d, d, h),
        'south': (u + d + w + d, v + d, w, h),
    }
    # A NEGATIVE size lays the net out the other way, and the uv marks the
    # opposite corner of it. Taking abs() and always unfolding down-and-right
    # sent the only four such cubes in the reference library off their art:
    # Paras's right eye read 0 opaque texels of 42, Venomoth's eyes ran off the
    # bottom of a 64-tall texture entirely (v 64..70). Mirroring both axes puts
    # all four on paint exactly - 42/42, 42/42, 54/54, 54/54, no misses. That
    # is the same way the west/east order above was settled: by counting texels,
    # not by reasoning about what Bedrock ought to mean.
    #
    # All four cubes are negative on all three axes, so a size negative on only
    # some axes is UNPROVEN - there is no such cube to check against.
    flip_u = cube.size[0] < 0
    flip_v = cube.size[1] < 0
    if flip_u or flip_v:
        rects = {f: (u - (x - u) - fw if flip_u else x,
                     v - (y - v) - fh if flip_v else y,
                     fw, fh)
                 for f, (x, y, fw, fh) in rects.items()}
    return {f: (x, y, x + fw, y + fh) for f, (x, y, fw, fh) in rects.items()}


# For each face, which UV axis runs along Z and which way. Used when a tilted
# box is sliced across Z: every face that spans the slice direction has to hand
# each slab its own strip of the original texture.
#
# Read off `preview.face_quad`, not guessed - the two have to agree or the art
# slides along the creature by one slab per step, which reads as a texture bug.
Z_UV = {
    'west':  ('u', +1),
    'east':  ('u', -1),
    'up':    ('v', +1),
    'down':  ('v', -1),
}
Z_CAP = {'north': 0, 'south': -1}      # end faces: first slab, last slab

# The same two tables for the other two axes. Written out per axis rather than
# derived, for the reason face_quad is: every "obvious" derivation of a UV
# direction is off by a mirror on two faces of six, and the symptom is a stripe
# of a creature's flank on its wing at one angle only.
X_UV = {'north': ('u', -1), 'south': ('u', +1),
        'up': ('u', +1), 'down': ('u', +1)}
X_CAP = {'west': 0, 'east': -1}

Y_UV = {'north': ('v', -1), 'south': ('v', -1),
        'east': ('v', -1), 'west': ('v', -1)}
Y_CAP = {'down': 0, 'up': -1}

AXIS_TABLES = {'x': (X_UV, X_CAP, 0), 'y': (Y_UV, Y_CAP, 1),
               'z': (Z_UV, Z_CAP, 2)}


def slicing_axis(cube, rot=None):
    """Which way to cut, decided by the ROTATION - not by the longest side.

    A rotation about an axis sweeps the plane of the other two, and the steps
    have to run across that sweep. Choosing the longest side instead was tried
    and it shredded Charizard: his wing membranes are flat in x with a long
    reach in z, so "longest side" cut them along z - the direction they were
    already thin in once turned - and every slab came out a splinter. The
    picture was unmistakable, a creature made of vertical streaks.

    So: find which axis the rotation actually turns about, take the two it
    sweeps, and cut along whichever of those the cube has room in. A cube with
    no rotation of its own, or one turning about all three, falls back to z,
    which is what every measurement in this project was tuned against.
    """
    if cube.slice_axis != 'auto':
        return cube.slice_axis
    size = [abs(v) for v in cube.size]
    turn = None
    if rot is not None:
        # The axis a rotation leaves alone is the one it turns about: its own
        # column of the matrix is unchanged.
        for i in range(3):
            col = [rot[0][i], rot[1][i], rot[2][i]]
            if abs(col[i] - 1.0) < 1e-6 and abs(col[(i + 1) % 3]) < 1e-6                     and abs(col[(i + 2) % 3]) < 1e-6:
                turn = i
                break
    if turn is None:
        return 'z' if size[2] > 1e-9 else ('x' if size[0] >= size[1] else 'y')
    swept = [i for i in range(3) if i != turn and size[i] > 1e-9]
    if not swept:
        return 'z'
    return 'xyz'[max(swept, key=lambda i: size[i])]


def slice_tilted(cube, el_rot, el_trans, model, slices):
    """Approximate a tilted box with N axis-aligned slabs across Z.

    Java has no way to say "this box is at fifteen degrees" - one axis, five
    angles, and no groups at all. A tilt therefore has to become geometry, and
    the honest way to do that is to cut the real, correctly rotated volume into
    thin slabs and take each slab's own bounding box.

    TWO BETTER-SOUNDING IDEAS, BOTH MEASURED AND BOTH WORSE. Recorded here so
    they are not tried a third time:

      Fitting each slab to its own cross-section, centred where the rotation
      puts it, instead of the box around the rotated corners. The surplus at
      the corners is real - 1480 extra pixels against 314 missing - but pulling
      the slabs in opens a bigger gap along the edges: 96.7% against 97.4%.

      Handing the nearest legal angle to the element and stepping only the
      residual, so the staircase never exceeds 11.25 degrees. Sound in
      principle and 95.9% in practice: the slab stepping axis stops being a
      world axis once the element itself is turned, so the per-slab UV strips
      no longer line up with the strips of the box they came from.

      Taking the cross-section at each slab's MIDDLE plane, so the steps
      straddle the true surface instead of wrapping it. 96.7%.

    Three attempts, all worse than the plain bounding box of the rotated
    corners. The surplus this leaves - a wedge of extra silhouette down
    Bulbasaur's back - is the price of the vanilla format, not a bug in the
    slicer, and 15 slabs is where it stops improving: 3 gives 96.5, 5 gives
    97.0, 9 gives 97.2, 15 gives 97.4, and 40 gives 97.5 for 235 elements
    instead of 110.

    Thin is the whole point. A tilt of fifteen degrees across nine units of depth
    rises 2.4 units end to end; cut into five, each step is under half a pixel of
    texture, which is invisible past a couple of blocks. Cut into one - which is
    what "just leave it axis aligned" means - it is 2.4 units of missing lean,
    and that is the difference between a bulb growing out of a back and a box
    sitting on one.
    """
    axis = slicing_axis(cube, el_rot)
    ai = AXIS_TABLES[axis][2]
    lo, hi = cube.box()
    span = hi[ai] - lo[ai]
    if span <= 0:
        raise ValueError(
            f'{model.identifier}: cube "{cube.name}" has no depth to slice.')

    out = []
    for i in range(slices):
        a = lo[ai] + span * i / slices
        b = lo[ai] + span * (i + 1) / slices
        slab_lo = list(lo)
        slab_hi = list(hi)
        slab_lo[ai], slab_hi[ai] = a, b
        # The slab's true corners, then the axis-aligned box around them.
        pts = []
        for x in (slab_lo[0], slab_hi[0]):
            for y in (slab_lo[1], slab_hi[1]):
                for z in (slab_lo[2], slab_hi[2]):
                    pts.append(vec_add(mat_apply(el_rot, [x, y, z]), el_trans))
        blo = [min(p[k] for p in pts) for k in range(3)]
        bhi = [max(p[k] for p in pts) for k in range(3)]

        el = Element(cube, blo, bhi)
        el.name = f'{cube.name}~{i + 1}/{slices}'
        el.xform = (mat_ident(), [0.0, 0.0, 0.0])
        el.raw_lo, el.raw_hi = blo, bhi
        el.lo, el.hi = blo, bhi
        el.java = None
        el.sliced_from = cube.name
        el.slice_axis = axis
        out.append((el, i))
    return out


def slice_faces(el, index, slices, source_faces, skip):
    """Give one slab its strip of the original cube's texture."""
    uv_table, cap_table, _ = AXIS_TABLES[getattr(el, 'slice_axis', 'z')]
    for face, rect in source_faces.items():
        if face in skip:
            continue
        if face in cap_table:
            want = 0 if cap_table[face] == 0 else slices - 1
            if index == want:
                el.faces[face] = rect
            continue
        if face not in uv_table:
            continue
        which, direction = uv_table[face]
        u0, v0, u1, v1 = rect
        k = index if direction > 0 else slices - 1 - index
        if which == 'u':
            a, b = _strip(u0, u1, k, slices)
            el.faces[face] = (a, v0, b, v1)
        else:
            a, b = _strip(v0, v1, k, slices)
            el.faces[face] = (u0, a, u1, b)


def _strip(lo, hi, index, count):
    """Slab `index` of `count`, snapped to whole texels.

    The number of slabs and the subdivision of the texture are two different
    decisions, and tying them together loses either way. Cutting the strip
    proportionally gives sub-texel strips as soon as there are more slabs than
    texels - the client then samples between texels and the part goes soft, dark
    and speckled, which reads as a texture bug. Cutting the SLABS down until
    every strip is a whole texel fixes that and creates the opposite fault: a
    tilted card sliced coarsely has long slabs, and a long slab of a tilted card
    has a tall bounding box. Measured on Ivysaur: the median element became 0.868
    units thick - most of a texel - on a creature made almost entirely of
    zero-thickness cards, and in game his leaves went from shimmering to slabbed.

    So the strip is snapped outward to texel boundaries and slabs are free to be
    as many and as thin as the geometry wants. Neighbouring slabs may then repeat
    a row of pixels, which is what a staircase of a drawn surface should do
    anyway, and no face ever samples a fraction of a texel.
    """
    span = hi - lo
    if span == 0 or count <= 0:
        return lo, hi
    a = lo + span * index / count
    b = lo + span * (index + 1) / count
    sign = 1.0 if span > 0 else -1.0
    a = math.floor(a * sign) * sign
    b = math.ceil(b * sign) * sign
    # Never empty, never past the source rectangle.
    if a == b:
        b = a + sign
    if sign > 0:
        a, b = max(a, lo), min(b, hi)
    else:
        a, b = min(a, lo), max(b, hi)
    if a == b:
        return lo, hi
    return a, b


def assign_faces(el, model):
    """Put the authored UV rectangles onto the element, in texture pixels."""
    cube = el.cube
    if isinstance(cube.uv, dict):
        rects = {}
        for face in FACES:
            spec = cube.uv.get(face)
            if spec is None:
                continue
            u, v = spec['uv']
            fw, fh = spec['uv_size']
            rects[face] = (float(u), float(v), float(u) + float(fw),
                           float(v) + float(fh))
    elif isinstance(cube.uv, (list, tuple)) and len(cube.uv) == 2:
        rects = box_uv(cube)
    else:
        raise ValueError(
            f'{model.identifier}: cube "{cube.name}" has no usable uv. '
            f'Run the UV packer before building.')

    for face, rect in rects.items():
        if face in cube.skip:
            continue
        u0, v0, u1, v1 = rect
        if cube.mirror:
            # Mirroring a cube swaps which way its texture runs, and swaps the
            # two side faces with each other. Both halves matter: doing only the
            # flip puts the art on the wrong side of the animal.
            u0, u1 = u1, u0
        el.faces[face] = (u0, v0, u1, v1)
    if cube.mirror:
        east, west = el.faces.get('east'), el.faces.get('west')
        if east is not None and west is not None:
            el.faces['east'], el.faces['west'] = west, east


HALF_TURN = [[-1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, -1.0]]


def bake_yaw180(el):
    """Spin one element half a turn about the model's vertical centre line."""
    lo, hi = el.lo, el.hi
    el.lo = [-hi[0], lo[1], -hi[2]]
    el.hi = [-lo[0], hi[1], -lo[2]]
    rot, trans = el.xform
    el.xform = (mat_mul(HALF_TURN, rot), mat_apply(HALF_TURN, trans))
    if el.java is not None:
        axis, angle, origin = el.java
        # The half turn negates x and z. A hinge on x or z therefore keeps its
        # axis and flips its sign; a hinge on y is untouched.
        new_angle = angle if axis == 'y' else -angle
        el.java = (axis, new_angle, [-origin[0], origin[1], -origin[2]])
    # Faces stay keyed by the name they were AUTHORED under, and only the
    # emitter renames them on the way out.
    #
    # Renaming them here is the obvious thing and it is wrong, expensively:
    # the geometry of a face still has to be looked up on the authored box, so
    # after a rename the two disagree and every model renders its own back.
    # It cost an afternoon, it looked exactly like a texture problem, and it is
    # invisible on anything symmetrical - which is most of a first draft.
    el.yawed = not el.yawed


_HIDE_CACHE = {}


def hidden_for(geo_path, state, manifest=None):
    """Bones the SHIPPED mod does not draw in this state.

    Same law as `rest_pose_for` and `hinge_for`: anything the build applies,
    every tool that draws the model has to apply too. This one was missing for
    a long time and it cost a whole day.

    `models.json` carries a per-state hide list, and the mod honours it. The
    study tools did not read it at all, so every picture they drew showed bones
    the game does not: Pidgey came out with FOUR wings, because the mod hides
    the folded set in the air and the open set on the ground while the previewer
    drew both. Zubat's open mouth and its teeth are hidden in all eleven of his
    states; drawn, they sit exactly on the closed pair and gave a coplanar
    conflict that does not exist in play.

    The customer put it plainly - "the mod does everything fine, it is your eyes
    that are broken" - and he was right: five separate defects I reported that
    day were this one omission wearing different hats.

    Returns a set, empty when the species or the state is not listed.
    """
    import json
    if manifest is None:
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        manifest = os.path.join(here, 'addon', 'assets', 'assets',
                                'pixelmon', 'models.json')
    if not os.path.exists(manifest) or not state:
        return set()
    data = _HIDE_CACHE.get(manifest)
    if data is None:
        try:
            with open(manifest, 'r', encoding='utf-8') as f:
                data = json.load(f).get('species', {})
        except Exception:
            data = {}
        _HIDE_CACHE[manifest] = data
    folder = os.path.basename(os.path.dirname(os.path.abspath(geo_path)))
    m = re.match(r'0*(\d+)', folder)
    if not m:
        return set()
    dex = m.group(1).zfill(3)
    entry = data.get(dex) or {}
    hide = entry.get('hide') or {}
    short = state.split('.')[-1]
    out = set(hide.get(short, ()))

    # ВТОРОЙ ИСТОЧНИК: видимость, заданную КОДОМ Cobblemon, а не данными.
    # Часть поз прячет кости вызовом withVisibility в скомпилированном
    # классе, и по манифесту этого не видно. У Зубата это стоило целого
    # разбора: восемь костей сложенного крыла и восемь раскрытого, манифест
    # не прячет ни одной, и на каждом листе рисовались все шестнадцать -
    # рваная бахрома вместо крыльев. Картинка была верна по отношению к
    # НАШЕМУ моду и неверна по отношению к игре, а лист называется
    # "КАК В ИГРЕ".
    out |= _code_hidden(dex, short)
    return out


_CODE_CACHE = {}


def _code_hidden(dex, short):
    """Bones hidden by Cobblemon CODE. See pokemon/code_visibility.json."""
    import json
    if 'data' not in _CODE_CACHE:
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        path = os.path.join(here, 'pokemon', 'code_visibility.json')
        try:
            with open(path, 'r', encoding='utf-8') as f:
                _CODE_CACHE['data'] = json.load(f)
        except Exception:
            _CODE_CACHE['data'] = {}
    entry = _CODE_CACHE['data'].get(dex)
    if not isinstance(entry, dict):
        return set()
    if short in entry:
        return set(entry[short])
    return set(entry.get('*', ()))


def rest_pose_for(geo_path):
    """The baked rest pose that ships with this model, if there is one.

    Picked up automatically by every viewer, because the alternative was worse
    than it sounds: the builder bakes the pose and the previewer did not, so for
    one build I was looking at a Charmander standing with its arms straight out
    while the file being shipped had them down. Every tool has to show the thing
    that ships, or it is not a tool, it is a second opinion.

    Where no pose is written down, a CLONED species is posed as it stands. That
    is not a default chosen for convenience: Cobblemon's own poser file says
    `standing` is `ground_idle`, and the authored file is not the creature.
    Bulbasaur at rest is 69 units wide and 15 tall, because his vines are two
    straight ribbons reaching 34.65 units to each side that no clip ever
    unfolds. Flattening that and then shrinking the result to fit Java's box
    costs the whole creature a third of its size to accommodate two parts nobody
    can see. Ivysaur is the same, plus four leaf chains.
    """
    folder = os.path.dirname(os.path.abspath(geo_path))
    spec = os.path.join(folder, 'species.json')
    if not os.path.exists(spec):
        return None
    try:
        with open(spec, 'r', encoding='utf-8-sig') as f:
            meta = json.load(f)
    except Exception:
        return None
    written = meta.get('rest_pose')
    if written:
        return written
    return standing_pose(meta, os.path.dirname(os.path.dirname(folder))
                         if os.path.basename(folder) != 'species' else folder)


def standing_pose(meta, root=None):
    """The pose the poser calls `standing`, evaluated at t=0.

    Returns None when the species has no clips to stand in - our own models,
    which are authored in the pose they ship in and have nothing to resolve.
    """
    source = meta.get('source') or {}
    where = meta.get('pose_from') or ({'clip': 'ground_idle', 'time': 0.0}
                                      if source.get('animation') else None)
    if not where:
        return None
    path = source.get('animation')
    if not path:
        return None
    if root and not os.path.isabs(path):
        path = os.path.join(root, path)
    if not os.path.exists(path):
        return None
    try:
        import animate                                  # noqa: PLC0415
        clips = animate.load_animations(path)
    except Exception:
        return None
    want = where.get('clip', 'ground_idle')
    name = next((k for k in sorted(clips) if k == want), None) \
        or next((k for k in sorted(clips) if k.endswith(want)), None)
    if name is None:
        return None
    return clips[name].pose(float(where.get('time', 0.0)), None)


def bounds(elements):
    """Axis-aligned extent of the whole flattened model, rotations included."""
    lo = [float('inf')] * 3
    hi = [float('-inf')] * 3
    for el in elements:
        for corner in corners(el):
            for i in range(3):
                lo[i] = min(lo[i], corner[i])
                hi[i] = max(hi[i], corner[i])
    return lo, hi


def place(el, p):
    """One point of the authored box, moved to where it actually sits."""
    rot, trans = el.xform
    return vec_add(mat_apply(rot, list(p)), trans)


def corners(el):
    """The eight world-space corners of an element, exactly as authored."""
    pts = []
    for x in (el.raw_lo[0], el.raw_hi[0]):
        for y in (el.raw_lo[1], el.raw_hi[1]):
            for z in (el.raw_lo[2], el.raw_hi[2]):
                pts.append(place(el, [x, y, z]))
    return pts


def inv_place(el, p):
    """A world point brought back into the element's own box coordinates.

    The transform is rigid, so the inverse is the transpose of the rotation -
    no general inversion, and no chance of it quietly going wrong on a near
    singular matrix.
    """
    rot, trans = el.xform
    d = vec_sub(list(p), trans)
    return [sum(rot[k][i] * d[k] for k in range(3)) for i in range(3)]


def contains(el, p, margin=1e-6):
    """Is this world point inside the element's solid?"""
    q = inv_place(el, p)
    for i in range(3):
        if q[i] < el.raw_lo[i] - margin or q[i] > el.raw_hi[i] + margin:
            return False
    return True


def hinge_for(geo_path):
    """The shared turning point a species asks for, or None.

    Lives next to `rest_pose_for` and for the same reason: anything the build
    applies, every tool that draws the model has to apply too, or the picture
    being judged is not the thing being shipped.
    """
    import json
    spec = os.path.join(os.path.dirname(os.path.abspath(geo_path)),
                        'species.json')
    if not os.path.exists(spec):
        return None
    with open(spec, 'r', encoding='utf-8-sig') as f:
        groups = tuple(json.load(f).get('source', {}).get('snap_together', ()))
    if not groups:
        return None
    model = Model(geo_path)
    host = None
    for cube in model.cubes():
        if cube.bone.name.startswith(groups[0]) or                 cube.name.startswith(groups[0]):
            host = list(cube.pivot)
            break
    if host is None:
        return None

    def hinge(cube):
        for bone in cube.bone.chain():
            if any(bone.name.startswith(g) for g in groups):
                return host
        if any(cube.name.startswith(g) for g in groups):
            return host
        return cube.pivot
    return hinge
