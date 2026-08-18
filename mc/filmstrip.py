"""Draw a clip as a strip of frames, so a model can be judged moving.

Every instrument in this project until now judged a model standing still, and a
model standing still hides most of what a model can get wrong. Bulbasaur is the
plainest possible case: at rest his vines are two straight ribbons reaching
thirty-four units to each side, which is nothing like the creature and nothing
anyone ever sees. Only a clip folds them in. A copy judged at rest can therefore
be perfect and still be wrong the moment it breathes.

The strip is a strip on purpose rather than an animation: frames side by side can
be compared to each other and to the same frames of the original, and a single
frame that steps out of line is visible immediately. A moving picture hides
exactly the frame you need.
"""

import argparse
import os
import re
import sys

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mcmodel import (Model, flatten, bounds, hinge_for,   # noqa: E402
                     rest_pose_for, hidden_for)
from preview import render, VIEWS  # noqa: E402
from animate import load_animations, animation_for  # noqa: E402
from layers import composite, describe  # noqa: E402


def pick(clips, wanted):
    """A clip by exact name, else by name suffix - files namespace their clips."""
    if wanted in clips:
        return wanted
    for name in sorted(clips):
        if name.endswith(wanted):
            return name
    raise SystemExit(f'no clip named or ending in {wanted!r}\n'
                     f'  have: {", ".join(sorted(clips))}')


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('geo')
    ap.add_argument('texture')
    ap.add_argument('--clip', required=True)
    ap.add_argument('-o', '--out', default='strip.png')
    ap.add_argument('--size', type=int, default=960)
    ap.add_argument('--view', default='three-quarter',
                    help=','.join(v[0] for v in VIEWS))
    ap.add_argument('--frames', type=int, default=6)
    ap.add_argument('--span', type=float, default=None,
                    help='seconds covered by the strip; defaults to the clip '
                         'length, or one second for a clip that declares none')
    ap.add_argument('--exact', action='store_true')
    ap.add_argument('--no-yaw180', action='store_true')
    ap.add_argument('--gif', action='store_true',
                    help='write a looping animation instead of a strip. The '
                         'strip is for finding the frame that is wrong; this '
                         'is for judging whether the motion reads as the '
                         'creature at all, which no still can answer.')
    ap.add_argument('--fps', type=int, default=20)
    args = ap.parse_args()
    if args.gif and args.frames == 6:
        args.frames = args.fps

    model = Model(args.geo)
    # Четвёртый прибор, споткнувшийся на том же: у формы нет файла со
    # своим именем, её двигают клипы базового вида.
    anim_path = animation_for(args.geo)
    clips = load_animations(anim_path)
    name = pick(clips, args.clip)
    clip = clips[name]

    # A looping clip driven by Molang declares no length: its period lives in
    # the expressions, not in the file. One second covers the common case of a
    # cycle written as q.anim_time*90*4.
    span = args.span or (clip.length if clip.length > 0 else 1.0)
    rest = rest_pose_for(args.geo)
    hinge = hinge_for(args.geo)
    view = next(v for v in VIEWS if v[0] == args.view)

    # One framing for the whole strip. Re-fitting each frame would hide exactly
    # what the strip is for: a foot that sinks or a head that drifts would be
    # silently re-centred out of sight.
    boxes = []
    poses = []
    # Кости, которых мод в этом состоянии не рисует. Без этого фильма
    # получалась четырёхкрылая птица — и такой фильм учит четырём крыльям
    # всякого, кто его потом откроет.
    gone = hidden_for(args.geo, name.split('.')[-1])
    # Текстура со склеенными слоями резолвера: без неё линия
    # Чармандера машет хвостом без огня.
    tex = composite(args.geo, args.texture)
    for line in describe(args.geo):
        print(f'  слой поверх базовой текстуры — {line}')
    if gone:
        print(f'  мод прячет {len(gone)}: {", ".join(sorted(gone))}')

    def shown(pose):
        els = flatten(model, yaw180=not args.no_yaw180, exact=args.exact,
                      pivot_for=hinge, pose=pose)
        return [e for e in els if e.cube.bone.name not in gone] if gone else els

    for i in range(args.frames):
        t = span * i / args.frames
        pose = clip.pose(t, rest)
        poses.append((t, pose))
        boxes.append(bounds(shown(pose)))
    lo = [min(b[0][i] for b in boxes) for i in range(3)]
    hi = [max(b[1][i] for b in boxes) for i in range(3)]
    fit = ([(lo[i] + hi[i]) / 2.0 for i in range(3)],
           max(hi[i] - lo[i] for i in range(3)))

    tiles = []
    for t, pose in poses:
        els = shown(pose)
        tiles.append(render(els, tex, view[1], view[2], args.size,
                            fit=fit))
        floor = bounds(els)[0][1]
        print(f'  t={t:5.3f}s  lowest point y={floor:7.3f}'
              f'{"   ! below the floor" if floor < -1e-3 else ""}')

    if args.gif:
        # One palette for the whole clip. Quantising each frame on its own lets
        # the palette drift between frames, and the creature shimmers - which
        # looks exactly like a texture bug and is not one.
        flat = Image.new('RGB', (args.size, args.size * len(tiles)))
        for i, tile in enumerate(tiles):
            flat.paste(tile.convert('RGB'), (0, i * args.size))
        palette = flat.quantize(colors=255, method=Image.MEDIANCUT)
        frames = [t.convert('RGB').quantize(palette=palette) for t in tiles]
        frames[0].save(args.out, save_all=True, append_images=frames[1:],
                       duration=int(round(1000 * span / len(frames))), loop=0,
                       optimize=False)
        print(f'  wrote {args.out}  ({name}, {len(frames)} frames, '
              f'{span:.2f}s loop, {args.view})')
        return

    strip = Image.new('RGBA', (args.size * len(tiles), args.size))
    for i, tile in enumerate(tiles):
        strip.paste(tile, (i * args.size, 0))
    strip.save(args.out)
    print(f'  wrote {args.out}  ({name}, {args.frames} frames over {span:.2f}s,'
          f' {args.view})')


if __name__ == '__main__':
    main()
