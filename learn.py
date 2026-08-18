# -*- coding: utf-8 -*-
"""ВЫУЧИТЬ ЧУЖУЮ МОДЕЛЬ: досье по одному .geo.json.

Смысл не в том, чтобы посмотреть на модель, а в том, чтобы РАЗОБРАТЬ ЕЁ НА
ЧИСЛА, по которым можно писать свою. Каждый раздел отвечает на вопрос,
который иначе решается на глаз и решается неверно.

    python learn.py путь/к/model.geo.json
    python learn.py путь/к/model.geo.json --render out/      (+ картинки)

Что печатает:
    СКЕЛЕТ      кто чей родитель, глубина цепи, пустые узлы
    СЕМЬИ       части, сведённые по общему имени, и сколько в них коробок
    СИММЕТРИЯ   какие пары точные зеркала, а какие только называются парой
    ФОРМА       плоские карты, повороты, габарит, посадка
    ДВИЖЕНИЕ    позы против формул против ключей — по каждому клипу
    ПАЛИТРА     чем модель покрашена, по площади
"""

import argparse
import collections
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "mc"))

from mcmodel import Model, flatten, bounds        # noqa: E402
from inputs import open_model, guard              # noqa: E402


def channel_kind(value):
    if isinstance(value, dict):
        return "keys"
    if isinstance(value, str):
        return "molang"
    if isinstance(value, list):
        return "molang" if any(isinstance(v, str) for v in value) else "const"
    return "const"


def mirror_of(name):
    """Имя зеркальной кости.

    Сторона встречается в КОНЦЕ имени, в СЕРЕДИНЕ и в НАЧАЛЕ, и правило,
    знающее только один из трёх случаев, молча пропускает часть пар. Это
    чинилось трижды, каждый раз после того, как пропущенная пара давала
    ложный вывод о несимметричности.
    """
    for a, b in (("_left", "_right"), ("_right", "_left")):
        if name.endswith(a):
            return name[:-len(a)] + b
    for a, b in (("_left", "_right"), ("_right", "_left")):
        i = name.find(a)
        if i >= 0:
            return name[:i] + b + name[i + len(a):]
    for a, b in (("left_", "right_"), ("right_", "left_")):
        if name.startswith(a):
            return b + name[len(a):]
    return None


def family_of(name):
    """Свести имя кости к семье: убрать сторону и хвостовые цифры."""
    n = name
    for tok in ("_left", "_right", "left_", "right_"):
        n = n.replace(tok, "_")
    n = re.sub(r"\d+$", "", n)
    n = re.sub(r"_+", "_", n).strip("_")
    return n or name


def depth_of(model):
    par = {b.name: getattr(b, "parent", None) for b in model.bones}
    par = {k: (v.name if hasattr(v, "name") else v) for k, v in par.items()}
    best = 0
    for n in par:
        d = 0
        cur = n
        seen = set()
        while par.get(cur) and cur not in seen:
            seen.add(cur)
            cur = par[cur]
            d += 1
        best = max(best, d)
    return best


def section(t):
    print()
    print("=" * 68)
    print(t)
    print("=" * 68)


def skeleton(model):
    section("СКЕЛЕТ")
    par = {}
    for b in model.bones:
        p = getattr(b, "parent", None)
        par[b.name] = p.name if hasattr(p, "name") else p
    kids = collections.defaultdict(list)
    for n, p in par.items():
        kids[p].append(n)
    cubes = {b.name: len(b.cubes) for b in model.bones}

    def show(n, d=0):
        mark = "" if cubes.get(n) else "   <- ПУСТОЙ УЗЕЛ"
        print("   " + "  " * d + "%-26s %d кор.%s"
              % (n, cubes.get(n, 0), mark))
        for k in sorted(kids.get(n, [])):
            show(k, d + 1)

    roots = sorted(kids.get(None, []))
    for r in roots:
        show(r)
    empty = [n for n, c in cubes.items() if not c]
    print()
    print("   костей %d, из них с геометрией %d, пустых узлов %d"
          % (len(model.bones), len(model.bones) - len(empty), len(empty)))
    print("   глубина цепи %d звеньев" % depth_of(model))
    print()
    print("   Пустой узел — это КРЕПЛЕНИЕ или ПЕРЕКЛЮЧАТЕЛЬ группы,")
    print("   а не мусор. Прежде чем выбрасывать — посмотреть, кто на нём висит.")


def families(model):
    section("СЕМЬИ ЧАСТЕЙ")
    fam = collections.defaultdict(lambda: [0, 0])
    for b in model.bones:
        f = family_of(b.name)
        fam[f][0] += 1
        fam[f][1] += len(b.cubes)
    rows = sorted(fam.items(), key=lambda kv: (-kv[1][1], kv[0]))
    print("   %-26s %6s %8s" % ("семья", "костей", "коробок"))
    for name, (nb, nc) in rows:
        print("   %-26s %6d %8d" % (name, nb, nc))
    print()
    print("   семей %d" % len(rows))
    print()
    print("   ВНИМАНИЕ: имя семьи может не значить того, что кажется.")
    print("   Встречалось: `tail` — это лужа под телом; `flipper` — у одной")
    print("   ступени хвостовой плавник, у следующей передняя ласта.")
    print("   Сверять по РОДИТЕЛЮ кости, а не по слову в имени.")


def symmetry(model):
    section("СИММЕТРИЯ")
    names = {b.name for b in model.bones}
    box = {}
    for b in model.bones:
        for i, c in enumerate(b.cubes):
            box[(b.name, i)] = (tuple(c.origin), tuple(c.size))
    exact, off, lonely = [], [], []
    done = set()
    for b in model.bones:
        if b.name in done:
            continue
        m = mirror_of(b.name)
        if not m:
            continue
        if m not in names:
            lonely.append(b.name)
            continue
        done.add(b.name)
        done.add(m)
        other = next(x for x in model.bones if x.name == m)
        if len(b.cubes) != len(other.cubes):
            off.append((b.name, m, "разное число коробок"))
            continue
        worst = 0.0
        for c1, c2 in zip(b.cubes, other.cubes):
            want = -(c1.origin[0] + c1.size[0])
            worst = max(worst, abs(want - c2.origin[0]))
        if worst < 0.01:
            exact.append((b.name, m))
        else:
            off.append((b.name, m, "расходится на %.2f" % worst))
    print("   точных зеркал: %d" % len(exact))
    for a, b in exact[:12]:
        print("      %-24s <-> %s" % (a, b))
    if len(exact) > 12:
        print("      ... и ещё %d" % (len(exact) - 12))
    print()
    if off:
        print("   НАЗЫВАЮТСЯ ПАРОЙ, НО НЕ ЗЕРКАЛО: %d" % len(off))
        for a, b, why in off:
            print("      %-24s <-> %-24s %s" % (a, b, why))
        print()
        print("   Это НЕ обязательно дефект. Бывает замысел (капли слизи")
        print("   висят на разных звеньях), а бывает и то, что две ветки")
        print("   различены ЦИФРОЙ, и тогда зеркало надо искать по цифре,")
        print("   а не по слову `left`/`right`.")
    else:
        print("   Пар, названных парой и не совпавших, нет.")
    if lonely:
        print()
        print("   БЕЗ ПАРЫ ВООБЩЕ: %d — %s" % (len(lonely), ", ".join(lonely[:8])))
        print("   Правило симметрии их МОЛЧА ПРОПУСКАЕТ. Смотреть отдельно.")


def shape(model):
    section("ФОРМА")
    els = flatten(model, yaw180=False, exact=True)
    lo, hi = bounds(els)
    flat = own_rot = total = 0
    for b in model.bones:
        for c in b.cubes:
            total += 1
            if min(c.size) == 0:
                flat += 1
            if c.rotation and any(abs(v) > 1e-9 for v in c.rotation):
                own_rot += 1
    bone_rot = sum(1 for b in model.bones
                   if getattr(b, "rotation", None)
                   and any(abs(v) > 1e-9 for v in b.rotation))
    print("   габарит      %.2f x %.2f x %.2f"
          % (hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]))
    print("   низ модели   %.2f" % lo[1])
    if lo[1] > 0.05:
        print("                ПАРИТ над нулём — это может быть замыслом")
    elif lo[1] < -0.05:
        print("                УХОДИТ ПОД НОЛЬ — тоже может быть замыслом")
    print("   коробок      %d" % total)
    print("   плоских карт %d (%.1f%%)" % (flat, 100.0 * flat / total if total else 0))
    if flat:
        print("                Карта нулевой толщины — две совпадающие грани.")
        print("                Спереди даёт силуэт, с ребра пропадает в нить.")
    print("   поворот на коробке %d, на кости %d" % (own_rot, bone_rot))
    print("   лист текстуры %d x %d" % (model.texture_width, model.texture_height))
    print()
    print("   ВАЖНО: это АВТОРСКАЯ поза, а не то, что видит игрок.")
    print("   Поза покоя меняет габарит вдвое и чаще, чем не меняет.")


def motion(model, anim):
    section("ДВИЖЕНИЕ")
    if not anim or not os.path.exists(anim):
        print("   файла анимаций нет")
        return
    with open(anim, "r", encoding="utf-8-sig") as f:
        raw = json.load(f)
    names = {b.name for b in model.bones}
    print("   %-24s %6s %7s %7s %6s" % ("клип", "костей", "КОНСТ", "формул", "ключей"))
    still, ghosts = [], []
    for k, body in sorted((raw.get("animations") or {}).items()):
        if not isinstance(body, dict):
            continue
        short = k.split(".")[-1]
        kinds = {"const": 0, "molang": 0, "keys": 0}
        bones = body.get("bones") or {}
        for bn, ch in bones.items():
            if bn not in names:
                ghosts.append((short, bn))
            if isinstance(ch, dict):
                for cn, v in ch.items():
                    kinds[channel_kind(v)] += 1
        n = sum(kinds.values())
        print("   %-24s %6d %7d %7d %6d"
              % (short, len(bones), kinds["const"], kinds["molang"], kinds["keys"]))
        if n and kinds["const"] == n:
            still.append(short)
        if not n and body.get("sound_effects"):
            print("      ^ костей нет, но есть ЗВУК — пустым не считать")
    print()
    if still:
        print("   НЕПОДВИЖНЫЕ КЛИПЫ (все каналы — числа): %s" % ", ".join(still))
        print("   Это ПОЗЫ. Считать их анимацией — ошибка, стоившая нам")
        print("   вывода про 385 клипов в 109 моделях.")
    else:
        print("   Полностью неподвижных клипов нет.")
    if ghosts:
        print()
        print("   МЁРТВЫЕ АДРЕСА: %d" % len(ghosts))
        for c, b in ghosts[:8]:
            print("      %-20s -> %s" % (c, b))


def palette(model, texture):
    if not texture or not os.path.exists(texture):
        return
    try:
        from PIL import Image
    except ImportError:
        return
    section("ПАЛИТРА")
    im = Image.open(texture).convert("RGBA")
    cnt = collections.Counter()
    tot = 0
    data = getattr(im, "get_flattened_data", None)
    for px in list(data() if data else im.getdata()):
        r, g, b, a = px
        if a < 128:
            continue
        cnt[(r // 8 * 8, g // 8 * 8, b // 8 * 8)] += 1
        tot += 1
    print("   непрозрачных текселей %d из %d (%.1f%% листа)"
          % (tot, im.width * im.height, 100.0 * tot / (im.width * im.height)))
    print()
    for (r, g, b), n in cnt.most_common(8):
        print("      #%02x%02x%02x  %5.1f%%   R%3d G%3d B%3d   тепло R-B = %+d"
              % (r, g, b, 100.0 * n / tot, r, g, b, r - b))
    print()
    print("   Тепло R−B берут ЧИСЛОМ. Глаз ошибается: у двух моделей подряд")
    print("   красный канал совпадал с оригиналом точно, а зелёный был")
    print("   занижен на 24 — модель выходила заметно теплее, чем задумано.")


@guard
def main():
    ap = argparse.ArgumentParser(description="Досье по чужой модели")
    ap.add_argument("geo")
    ap.add_argument("--anim")
    ap.add_argument("--texture")
    ap.add_argument("--render", metavar="DIR",
                    help="дополнительно нарисовать модель с пяти сторон")
    args = ap.parse_args()

    model = open_model(args.geo, Model)
    anim = args.anim or args.geo.replace(".geo.json", ".animation.json")
    tex = args.texture
    if not tex:
        guess = args.geo.replace(".geo.json", ".png")
        tex = guess if os.path.exists(guess) else None

    print("МОДЕЛЬ: %s" % model.identifier)
    print("ФАЙЛ:   %s" % args.geo)

    skeleton(model)
    families(model)
    symmetry(model)
    shape(model)
    motion(model, anim if os.path.exists(anim) else None)
    palette(model, tex)

    if args.render:
        os.makedirs(args.render, exist_ok=True)
        import subprocess
        here = os.path.dirname(os.path.abspath(__file__))
        out = os.path.join(args.render,
                           os.path.basename(args.geo).replace(".geo.json", "_5.png"))
        cmd = [sys.executable, os.path.join(here, "mc", "preview.py"),
               args.geo] + ([tex] if tex else []) + [
            "-o", out, "--size", "960", "--exact",
            "--views", "front,three-quarter,side,back,top"]
        subprocess.run(cmd)
        print()
        print("картинка: %s" % out)

    section("ЧТО ДЕЛАТЬ ДАЛЬШЕ")
    print("   1. ПОСМОТРЕТЬ на модель (--render), а не только прочитать числа.")
    print("   2. Выбрать цель и прогнать constrain.py — узнать, что потеряется.")
    print("   3. Писать своё. Проверять check.py против этой же модели.")


if __name__ == "__main__":
    main()
