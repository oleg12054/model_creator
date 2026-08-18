# -*- coding: utf-8 -*-
"""СВЕРИТЬ свою модель с эталоном — по числам, а не по впечатлению.

    python check.py моя.geo.json --against эталон.geo.json

Печатает разницу по тем осям, на которых модель ломается незаметно:
габарит, состав семей, симметрия, доля плоских карт, повороты, движение.

Смысл в слове НЕЗАМЕТНО. Пока смотришь на модель целиком, она похожа;
расходится она в том, что видно только числом: доля силуэта у части,
глубина цепи, число коробок на семью, посадка относительно нуля.
"""

import argparse
import collections
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "mc"))

from mcmodel import Model, flatten, bounds, euler, mat_mul     # noqa: E402
from mcmodel import classify_rotation                           # noqa: E402

from inputs import open_model, guard                            # noqa: E402
from learn import family_of, channel_kind                       # noqa: E402


def facts(geo):
    m = open_model(geo, Model)
    els = flatten(m, yaw180=False, exact=True)
    lo, hi = bounds(els)
    fam = collections.Counter()
    flat = total = own_rot = 0
    for b in m.bones:
        f = family_of(b.name)
        fam[f] += len(b.cubes)
        for c in b.cubes:
            total += 1
            if min(c.size) == 0:
                flat += 1
            if c.rotation and any(abs(v) > 1e-9 for v in c.rotation):
                own_rot += 1
    bad = 0
    for b in m.bones:
        brot, _ = m.rest_transform(b)
        for c in b.cubes:
            comp = mat_mul(brot, euler(*(c.rotation or (0.0, 0.0, 0.0))))
            if classify_rotation(comp) is None:
                bad += 1
    anim = geo.replace(".geo.json", ".animation.json")
    clips = kinds = None
    if os.path.exists(anim):
        with open(anim, "r", encoding="utf-8-sig") as f:
            raw = json.load(f)
        kinds = {"const": 0, "molang": 0, "keys": 0}
        clips = 0
        for k, body in (raw.get("animations") or {}).items():
            if not isinstance(body, dict):
                continue
            clips += 1
            for bn, ch in (body.get("bones") or {}).items():
                if isinstance(ch, dict):
                    for cn, v in ch.items():
                        kinds[channel_kind(v)] += 1
    return {
        "model": m, "name": os.path.basename(geo),
        "bones": len(m.bones), "cubes": total,
        "families": fam,
        "w": hi[0] - lo[0], "h": hi[1] - lo[1], "d": hi[2] - lo[2],
        "bottom": lo[1], "flat": flat, "own_rot": own_rot, "illegal": bad,
        "tex": (m.texture_width, m.texture_height),
        "clips": clips, "kinds": kinds,
    }


def row(label, a, b, fmt="%s", note=""):
    sa = fmt % a
    sb = fmt % b
    same = (sa == sb)
    mark = "  " if same else "->"
    print("   %-22s %14s %s %-14s %s" % (label, sa, mark, sb, note))


@guard
def main():
    ap = argparse.ArgumentParser(description="Сверить свою модель с эталоном")
    ap.add_argument("mine")
    ap.add_argument("--against", required=True)
    args = ap.parse_args()

    A = facts(args.against)
    B = facts(args.mine)

    print("ЭТАЛОН: %s" % A["name"])
    print("МОЯ:    %s" % B["name"])
    print()
    print("   %-22s %14s    %-14s" % ("", "эталон", "моя"))
    row("костей", A["bones"], B["bones"], "%d")
    row("коробок", A["cubes"], B["cubes"], "%d")
    row("ширина", A["w"], B["w"], "%.2f")
    row("высота", A["h"], B["h"], "%.2f")
    row("глубина", A["d"], B["d"], "%.2f")
    row("низ модели", A["bottom"], B["bottom"], "%.2f",
        "" if abs(A["bottom"] - B["bottom"]) < 0.05 else "ПОСАДКА РАЗНАЯ")
    row("плоских карт", A["flat"], B["flat"], "%d")
    row("поворот на коробке", A["own_rot"], B["own_rot"], "%d")
    row("не пишется ванилью", A["illegal"], B["illegal"], "%d")
    row("лист", "%dx%d" % A["tex"], "%dx%d" % B["tex"], "%s")

    print()
    print("ПРОПОРЦИИ (их ломают чаще всего, и незаметно):")
    for lab, k1, k2 in (("ширина/высота", "w", "h"),
                        ("глубина/высота", "d", "h"),
                        ("глубина/ширина", "d", "w")):
        ra = A[k1] / A[k2] if A[k2] else 0
        rb = B[k1] / B[k2] if B[k2] else 0
        diff = abs(ra - rb)
        note = "" if diff < 0.05 else ("расхождение %.2f" % diff)
        print("   %-22s %14.2f %s %-14.2f %s"
              % (lab, ra, "  " if diff < 0.05 else "->", rb, note))

    print()
    print("СЕМЬИ:")
    keys = sorted(set(A["families"]) | set(B["families"]))
    missing, extra, differ = [], [], []
    for k in keys:
        a, b = A["families"].get(k, 0), B["families"].get(k, 0)
        if a and not b:
            missing.append((k, a))
        elif b and not a:
            extra.append((k, b))
        elif a != b:
            differ.append((k, a, b))
    if missing:
        print("   НЕТ У МЕНЯ (%d):" % len(missing))
        for k, a in missing:
            print("      %-24s эталон %d коробок" % (k, a))
    if extra:
        print("   ЛИШНИЕ У МЕНЯ (%d):" % len(extra))
        for k, b in extra:
            print("      %-24s %d коробок" % (k, b))
    if differ:
        print("   РАЗНОЕ ЧИСЛО КОРОБОК (%d):" % len(differ))
        for k, a, b in differ:
            print("      %-24s эталон %2d -> моя %2d" % (k, a, b))
    if not (missing or extra or differ):
        print("   состав семей совпадает полностью")

    print()
    print("ДВИЖЕНИЕ:")
    if A["clips"] is None and B["clips"] is None:
        print("   ни у эталона, ни у меня нет файла анимаций")
    else:
        ca = A["clips"] if A["clips"] is not None else 0
        cb = B["clips"] if B["clips"] is not None else 0
        row("клипов", ca, cb, "%d")
        ka = A["kinds"] or {"const": 0, "molang": 0, "keys": 0}
        kb = B["kinds"] or {"const": 0, "molang": 0, "keys": 0}
        row("констант (позы)", ka["const"], kb["const"], "%d")
        row("формул", ka["molang"], kb["molang"], "%d")
        row("ключей", ka["keys"], kb["keys"], "%d")
        ma = ka["molang"] + ka["keys"]
        mb = kb["molang"] + kb["keys"]
        print()
        print("   подвижных каналов: эталон %d, моя %d" % (ma, mb))
        if mb == 0 and ma > 0:
            print("   МОЯ МОДЕЛЬ НЕ ДВИЖЕТСЯ ВООБЩЕ, а эталон движется.")
        elif mb and ma and mb < ma / 2:
            print("   Моя движется заметно беднее эталона.")

    print()
    print("ЧЕГО ЭТА СВЕРКА НЕ ДЕЛАЕТ:")
    print("   не сравнивает СИЛУЭТ — для этого модель надо нарисовать;")
    print("   не смотрит на текстуру;")
    print("   не знает, КАК выглядит поза покоя — только авторскую.")
    print("   Всё это проверяется глазами на рендере, и иначе никак.")


if __name__ == "__main__":
    main()
