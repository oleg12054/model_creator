#!/usr/bin/env python3
"""Play an animation and look at it, without a mod and without a client.

Authoring motion you cannot see is how a creature ends up vibrating instead of
breathing. The survey made this cheap: the entire library's looping animation is
a function of one variable through three maths functions, so evaluating it here
costs fifty lines and gives back the one thing that actually matters - a
contact sheet and a moving picture of our own rig.

Two channel kinds have to be handled and they are genuinely different things:

  PROCEDURAL - `[expr, expr, expr]`, evaluated at time t. This is every loop in
  the library: idles, walks, sways.

  KEYFRAMED - `{"0.0": [...], "0.35": {"pre": [...], "post": [...]}}`, used for
  everything one-shot: faint, cry, recoil. `pre` and `post` exist so a value can
  jump at a keyframe rather than ease into it - an eyelid closing is not a ramp.
"""

import argparse
import glob
import json
import os
import sys

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mcmodel import Model, flatten, bounds, rest_pose_for        # noqa: E402
from molang import Molang                                        # noqa: E402
from preview import render, frame                                # noqa: E402

CHANNELS = ('rotation', 'position', 'scale')


class Channel:
    """One bone's one channel, however it was written."""

    @staticmethod
    def _triple(value):
        """Three components, from three or from one.

        Bedrock lets a channel be written as a single value meaning "the same on
        all three axes", and the library uses it: Venusaur's `run_test` clips
        scale him with a bare `1.2`. Read as three components that is a crash,
        and read as one it is a creature two axes flat.
        """
        if isinstance(value, (list, tuple)):
            return [Molang(v) for v in value]
        return [Molang(value)] * 3

    @staticmethod
    def _plain(value):
        """True when the value holds no molang string: plain numbers only.

        A channel written as `[-10, 0, 0]` is a POSE, not motion, and
        counting it beside `q.anim_time*90*2` hid 385 motionless clips in
        109 species until 086 Seel made it obvious - its whole `ground_idle`
        is 22 such channels and the creature never moves.
        """
        if isinstance(value, (list, tuple)):
            return not any(isinstance(v, str) for v in value)
        return not isinstance(value, str)

    def __init__(self, raw):
        self.keys = None
        self.exprs = None
        self.constant = False
        if not isinstance(raw, dict):
            self.constant = self._plain(raw)
        if isinstance(raw, dict):
            self.keys = []
            for stamp, value in sorted(raw.items(), key=lambda kv: float(kv[0])):
                pre = post = value
                if isinstance(value, dict):
                    pre = value.get('pre', value.get('post'))
                    post = value.get('post', value.get('pre'))
                self.keys.append((float(stamp),
                                  self._triple(pre),
                                  self._triple(post)))
        else:
            self.exprs = self._triple(raw)

    def at(self, t):
        if self.exprs is not None:
            return [m(t) for m in self.exprs]
        if not self.keys:
            return None
        if t <= self.keys[0][0]:
            return [m(t) for m in self.keys[0][2]]
        if t >= self.keys[-1][0]:
            return [m(t) for m in self.keys[-1][1]]
        for i in range(len(self.keys) - 1):
            t0, _, post0 = self.keys[i]
            t1, pre1, _ = self.keys[i + 1]
            if t0 <= t <= t1:
                f = 0.0 if t1 == t0 else (t - t0) / (t1 - t0)
                a = [m(t) for m in post0]
                b = [m(t) for m in pre1]
                return [a[k] + (b[k] - a[k]) * f for k in range(3)]
        return None


class Animation:
    def __init__(self, body):
        self.length = float(body.get('animation_length', 0) or 0)
        self.loop = bool(body.get('loop'))
        self.bones = {}
        for bone, channels in body.get('bones', {}).items():
            self.bones[bone] = {c: Channel(channels[c])
                                for c in CHANNELS if c in channels}

    def pose(self, t, rest=None):
        """The clip at time t, added on top of the baked rest pose.

        Added, not replacing. Our rest pose is geometry as far as the shipped
        model is concerned, but here it is still a set of bone rotations, and an
        animation that ignored it would play a Charmander with its arms out and
        its tail straight - which is not the creature anyone will see.
        """
        out = {bone: dict(ch) for bone, ch in (rest or {}).items()}
        for bone, channels in self.bones.items():
            entry = out.setdefault(bone, {})
            for name, channel in channels.items():
                value = channel.at(t)
                if value is None:
                    continue
                base = entry.get(name)
                entry[name] = ([base[i] + value[i] for i in range(3)]
                               if base else value)
        return {b: c for b, c in out.items() if c}


def load_animations(path):
    """Клипы файла по короткому имени, с УЧЁТОМ пространства имён.

    `raticate_alolan.animation.json` несёт ДВА набора сразу:

        animation.raticate_alolan.ground_idle   первым
        animation.raticate.ground_idle          следом

    Пять коротких имён совпадают, и словарь по `split('.')[-1]` оставлял то,
    что позже в файле, — то есть БАЗОВЫЙ клип. Форма измерялась базовыми
    движениями даже после того, как её собственный файл нашёлся.

    Побеждает пространство, совпадающее с именем ФАЙЛА: файл назван по тому
    позеру, которому служит, а позер зовёт `q.bedrock('raticate_alolan', …)`.
    """
    with open(path, 'r', encoding='utf-8-sig') as f:
        raw = json.load(f)
    stem = os.path.basename(path).replace('.animation.json', '')
    out = {}
    for full, body in raw.get('animations', {}).items():
        short = full.split('.')[-1]
        space = full.rsplit('.', 1)[0].split('.', 1)[-1]
        if short in out and space != stem:
            continue
        out[short] = Animation(body)
    return out


def animation_for(geo):
    """The animation file that drives `geo`, or None.

    Forms do not keep the stem: `venusaurmega.geo.json` is animated by
    `venusaur_mega.animation.json`, and `gmaxblastoise.geo.json` by
    `blastoisegmax.animation.json` - same letters, different word order. Plain
    string replacement finds neither, and the caller then silently draws the
    authored pose instead: mega Venusaur read 41.5% against his art that way,
    and 73.3% once actually posed.
    """
    direct = geo.replace('.geo.json', '.animation.json')
    if os.path.exists(direct):
        return direct
    stem = os.path.basename(geo).replace('.geo.json', '')
    folder = os.path.dirname(geo) or '.'
    cands = glob.glob(os.path.join(folder, '*.animation.json'))
    flat = stem.replace('_', '').lower()
    # ДОГАДКИ ЗДЕСЬ БОЛЬШЕ НЕТ. Раньше третьим правилом стояло «если файл в
    # папке один - он и есть ответ», с объяснением, что у региональных форм
    # своего файла не бывает. Объяснение было ложным: файлы есть, просто
    # `extract.py` их не вытаскивал - семнадцать штук остались в jar. Правило
    # молча подсовывало базовые клипы, и четыре комплекта документов о формах
    # были написаны по чужой анимации: у алольского Ратикейта РАЗНЫ ВСЕ ШЕСТЬ
    # клипов, у Найнтейлса `ground_idle` трогает 125 костей против 90.
    # Лучше вернуть None и услышать «анимации нет», чем получить уверенный
    # ответ про чужие клипы.
    for want in (lambda s: s == flat,
                 lambda s: sorted(s) == sorted(flat)):
        hit = [c for c in cands
               if want(os.path.basename(c).replace('.animation.json', '')
                       .replace('_', '').lower())]
        if len(hit) == 1:
            return hit[0]
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument('geo')
    ap.add_argument('texture')
    ap.add_argument('--anim', required=True, help='path to a .animation.json')
    ap.add_argument('--name', required=True, help='which animation to play')
    ap.add_argument('--frames', type=int, default=8)
    ap.add_argument('--length', type=float, default=0.0,
                    help='seconds; defaults to the clip length, or 1.0 for loops')
    ap.add_argument('--yaw', type=float, default=-35)
    ap.add_argument('--pitch', type=float, default=-12)
    ap.add_argument('--size', type=int, default=960)
    ap.add_argument('-o', '--out', default=os.path.join(root, 'build', 'anim.png'))
    ap.add_argument('--gif', default=os.path.join(root, 'build', 'anim.gif'))
    args = ap.parse_args()

    model = Model(args.geo)
    clips = load_animations(args.anim)
    if args.name not in clips:
        raise SystemExit(f'no animation "{args.name}". '
                         f'Have: {", ".join(sorted(clips))}')
    clip = clips[args.name]
    length = args.length or clip.length or 1.0

    # One framing for every frame, taken from the rest pose and made generous, so
    # motion reads as motion instead of as the camera chasing the creature.
    rest_pose = rest_pose_for(args.geo)
    rest = flatten(model, yaw180=True, exact=True, pose=rest_pose)
    centre, span = frame(rest)
    fit = (centre, span * 1.12)

    tiles = []
    for i in range(args.frames):
        t = length * i / args.frames
        posed = flatten(model, yaw180=True, exact=True,
                        pose=clip.pose(t, rest_pose))
        tiles.append(render(posed, args.texture, args.yaw, args.pitch,
                            args.size, floor=False, fit=fit))
        lo, hi = bounds(posed)
        print(f'  t={t:5.2f}s   y {lo[1]:6.2f}..{hi[1]:6.2f}   '
              f'z {lo[2]:6.2f}..{hi[2]:6.2f}')

    strip = Image.new('RGBA', (args.size * len(tiles), args.size))
    for i, tile in enumerate(tiles):
        strip.paste(tile, (i * args.size, 0))
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    strip.save(args.out)
    print(f'wrote {args.out}  ({len(tiles)} frames over {length:.2f}s)')

    if args.gif:
        delay = max(20, int(1000 * length / max(1, args.frames)))
        tiles[0].convert('P', palette=Image.ADAPTIVE).save(
            args.gif, save_all=True, loop=0, duration=delay,
            append_images=[f.convert('P', palette=Image.ADAPTIVE)
                           for f in tiles[1:]])
        print(f'wrote {args.gif}  ({delay} ms per frame)')


if __name__ == '__main__':
    main()
