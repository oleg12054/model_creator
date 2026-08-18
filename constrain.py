# -*- coding: utf-8 -*-
"""ЧТО ВЫ ПОТЕРЯЕТЕ, если понесёте ЭТУ модель в ЭТОТ формат.

Запускать ДО того, как сесть писать. Смысл один: креатор должен знать, что
получит, пока ещё можно передумать, — а не после того, как модель уже
собрана и в игре выглядит не так.

    python constrain.py путь/к/model.geo.json --target resource_pack
    python constrain.py путь/к/model.geo.json --target fabric_mod
    python constrain.py путь/к/model.geo.json --target plugin_manifest

Каждая строка отчёта — замер, а не мнение. Если инструмент чего-то не
проверял, он так и пишет: НЕ ПРОВЕРЯЛ.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "mc"))

from mcmodel import (Model, flatten, bounds, euler, mat_mul,      # noqa: E402
                     classify_rotation, nearest_legal)
from animate import load_animations                               # noqa: E402
from inputs import open_model, guard                              # noqa: E402


# Ванильная модель предмета умеет ОДИН поворот на элемент: одна ось и один
# из пяти углов. Это не наша выдумка и не настройка — это формат Minecraft.
LEGAL_ANGLES = (0.0, 22.5, 45.0, -22.5, -45.0)

# И элемент обязан целиком лежать в этом кубе, иначе клиент не загрузит файл.
VANILLA_MIN = -16.0
VANILLA_MAX = 32.0


def channel_kind(value):
    """const | molang | keys — три способа записать канал.

    Плоские числа `[-10, 0, 0]` — это ПОЗА, а не движение. Складывать их с
    формулами в одну колонку значит выдавать неподвижный клип за анимацию;
    на этом инструмент однажды соврал про 385 клипов в 109 моделях.
    """
    if isinstance(value, dict):
        return "keys"
    if isinstance(value, str):
        return "molang"
    if isinstance(value, list):
        return "molang" if any(isinstance(v, str) for v in value) else "const"
    return "const"


def motion_summary(anim_path):
    """Сколько в файле анимаций поз, а сколько настоящего движения."""
    out = {"clips": 0, "const": 0, "molang": 0, "keys": 0, "still": [],
           "sound_only": [], "particles": [], "timeline": []}
    if not anim_path or not os.path.exists(anim_path):
        return out
    try:
        with open(anim_path, "r", encoding="utf-8-sig") as f:
            raw = json.load(f)
    except Exception:
        return out
    for name, body in (raw.get("animations") or {}).items():
        if not isinstance(body, dict):
            continue
        out["clips"] += 1
        short = name.split(".")[-1]
        kinds = {"const": 0, "molang": 0, "keys": 0}
        for bone, channels in (body.get("bones") or {}).items():
            if not isinstance(channels, dict):
                continue
            for ch, value in channels.items():
                kinds[channel_kind(value)] += 1
        for k in kinds:
            out[k] += kinds[k]
        total = sum(kinds.values())
        if total and kinds["const"] == total:
            out["still"].append(short)
        if not total and body.get("sound_effects"):
            out["sound_only"].append(short)
        if body.get("particle_effects"):
            out["particles"].append(short)
        if body.get("timeline"):
            out["timeline"].append(short)
    return out


def rotation_cost(model):
    """Кубы, чей СОСТАВНОЙ поворот ванильный формат не запишет.

    Составной, а не собственный: у ванильной модели нет костей, поэтому
    поворот каждой кости выше по цепи запекается в куб. Куб, стоящий ровно
    внутри кости, повёрнутой на 30°, — это куб, повёрнутый на 30°.
    """
    bad = []
    total = 0
    for bone in model.bones:
        bone_rot, _ = model.rest_transform(bone)
        for i, cube in enumerate(bone.cubes):
            total += 1
            own = euler(*(cube.rotation or (0.0, 0.0, 0.0)))
            composed = mat_mul(bone_rot, own)
            if classify_rotation(composed) is not None:
                continue
            axis, angle, off = nearest_legal(composed)
            bad.append((bone.name, i, off, angle, axis))
    bad.sort(key=lambda r: -r[2])
    return bad, total


def out_of_box(model):
    """Элементы, которые не влезают в -16..32 и потому НЕ ЗАГРУЗЯТСЯ."""
    out = []
    for el in flatten(model, yaw180=False, exact=True):
        lo, hi = bounds([el])
        worst = 0.0
        for a in range(3):
            worst = max(worst, VANILLA_MIN - lo[a], hi[a] - VANILLA_MAX)
        if worst > 1e-6:
            out.append((getattr(el, "name", None) or "(без имени)", worst))
    out.sort(key=lambda r: -r[1])
    return out


def flat_cards(model):
    """Коробки нулевой толщины: две совпадающие грани вместо объёма."""
    n = 0
    total = 0
    for bone in model.bones:
        for cube in bone.cubes:
            total += 1
            if min(cube.size) == 0:
                n += 1
    return n, total


def locators(model):
    return [b.name for b in model.bones if "locator" in b.name.lower()]


def say(line=""):
    print(line)


def head(title):
    say()
    say("=" * 68)
    say(title)
    say("=" * 68)


def report_resource_pack(model, anim, motion):
    head("ЦЕЛЬ: РЕСУРСПАК — ванильная модель предмета (Java JSON)")
    say()
    say("ЧЕГО В ЭТОМ ФОРМАТЕ НЕТ ВООБЩЕ:")
    say("   костей          иерархии нет, всё схлопывается в плоский список")
    say("   анимации        ни клипов, ни формул, ни ключей")
    say("   поворот         ОДИН на элемент: одна ось, пять углов")
    say("                   (0, ±22.5, ±45) и ничего между ними")
    say("   размер          элемент обязан лежать в -16..32 целиком")

    bad, total = rotation_cost(model)
    say()
    say("ЧТО ЭТО СТОИТ НА ВАШЕЙ МОДЕЛИ:")
    say()
    if total == 0:
        say("   коробок в модели нет вовсе")
    elif not bad:
        say("   ПОВОРОТЫ: все %d коробок записываются ТОЧНО." % total)
        say("   Редкий случай. Форма не изменится.")
    else:
        pct = 100.0 * len(bad) / total
        say("   ПОВОРОТЫ: %d коробок из %d (%.1f%%) записать точно НЕЛЬЗЯ."
            % (len(bad), total, pct))
        say("   Их развернёт к ближайшему разрешённому углу — форма поедет.")
        say()
        say("   худшие промахи:")
        for bone, i, off, angle, axis in bad[:8]:
            say("      %-24s [%d]  на %6.2f° мимо (%+g по %s)"
                % (bone, i, off, angle, axis))
        if len(bad) > 8:
            say("      ... и ещё %d" % (len(bad) - 8))

    oob = out_of_box(model)
    say()
    if oob:
        say("   ГАБАРИТ: %d элементов выходят за -16..32." % len(oob))
        say("   ЭТО НЕ ПРЕДУПРЕЖДЕНИЕ, А ОТКАЗ: клиент такой файл не загрузит.")
        say("   Придётся либо резать деталь, либо выбрасывать её целиком.")
        for name, worst in oob[:6]:
            say("      %-24s вылезает на %.2f" % (name, worst))
    else:
        say("   ГАБАРИТ: всё лежит в -16..32. Файл загрузится.")

    flat, tot = flat_cards(model)
    say()
    if flat:
        say("   ПЛОСКИЕ КАРТЫ: %d коробок из %d нулевой толщины (%.1f%%)."
            % (flat, tot, 100.0 * flat / tot))
        say("   В ванильной модели это две совпадающие грани: они мерцают")
        say("   и с ребра пропадают. Чем их больше, тем хуже вид сбоку.")
    else:
        say("   ПЛОСКИХ КАРТ НЕТ — мерцать нечему.")

    say()
    if motion["clips"]:
        moving = motion["molang"] + motion["keys"]
        say("   АНИМАЦИЯ: %d клипов, %d подвижных каналов — ВСЁ ПРОПАДЁТ."
            % (motion["clips"], moving))
        if motion["still"]:
            say("   Из них %d клипов и так неподвижны (позы из констант):"
                % len(motion["still"]))
            say("      " + ", ".join(motion["still"][:10]))
            say("   ПОЗУ можно запечь в геометрию — движение нельзя.")
    else:
        say("   АНИМАЦИЯ: файла клипов нет, терять нечего.")

    say()
    say("ЧТО ДЕЛАТЬ:")
    say("   1. Выбрать ОДНУ позу и запечь её в геометрию.")
    say("   2. Углы, кратные 22.5, оставить; остальные пересобрать,")
    say("      разложив поворот по цепи так, чтобы каждый куб попал в сетку.")
    say("   3. Плоские карты заменить коробками толщиной хотя бы 0.01,")
    say("      если деталь должна быть видна сбоку.")


def report_fabric_mod(model, anim, motion, geo_path):
    head("ЦЕЛЬ: КЛИЕНТСКИЙ МОД (Bedrock-геометрия, GeckoLib)")
    say()
    say("ЧТО ЭТОТ ФОРМАТ УМЕЕТ:")
    say("   кости и иерархию · любые углы · моланг · ключи ·")
    say("   масштаб во времени · звук · частицы · локаторы")
    say()
    say("   ПОТЕРЬ ФОРМАТА НЕТ. Модель уходит как есть.")
    say()
    say("НО ЭТИ ВЕЩИ ЛОМАЮТСЯ ПО СВОИМ ПРИЧИНАМ:")

    names = {b.name for b in model.bones}
    ghosts = []
    if anim and os.path.exists(anim):
        with open(anim, "r", encoding="utf-8-sig") as f:
            raw = json.load(f)
        for clip, body in (raw.get("animations") or {}).items():
            if not isinstance(body, dict):
                continue
            for bone in (body.get("bones") or {}):
                if bone not in names:
                    ghosts.append((clip.split(".")[-1], bone))
    say()
    if ghosts:
        say("   МЁРТВЫЕ АДРЕСА: %d каналов зовут кость, которой нет."
            % len(ghosts))
        for clip, bone in ghosts[:8]:
            say("      %-22s -> %s" % (clip, bone))
        say("   Канал просто не сыграет. Чаще всего это переименование,")
        say("   не доведённое до конца.")
    else:
        say("   МЁРТВЫХ АДРЕСОВ НЕТ: каждый канал попадает в существующую кость.")

    say()
    if motion["particles"]:
        locs = set(locators(model))
        miss = []
        with open(anim, "r", encoding="utf-8-sig") as f:
            raw = json.load(f)
        for clip, body in (raw.get("animations") or {}).items():
            if not isinstance(body, dict):
                continue
            for stamp, entries in (body.get("particle_effects") or {}).items():
                if isinstance(entries, dict):
                    entries = [entries]
                for e in entries or []:
                    if not isinstance(e, dict):
                        continue
                    loc = e.get("locator")
                    if loc and loc not in names and ("locator_" + loc) not in names:
                        miss.append((clip.split(".")[-1], loc, e.get("effect")))
        say("   ЧАСТИЦЫ: объявлены в клипах %s."
            % ", ".join(sorted(set(motion["particles"]))))
        if miss:
            say("   ИЗ НИХ %d висят на локаторе, которого в геометрии НЕТ:"
                % len(miss))
            for clip, loc, eff in miss[:6]:
                say("      %-18s локатор '%s'  эффект %s" % (clip, loc, eff))
            say("   Имя ищется и как есть, и с приставкой `locator_`.")
        else:
            say("   Все локаторы частиц найдены.")
    else:
        say("   ЧАСТИЦ НЕТ.")

    say()
    still = motion["still"]
    if still:
        say("   НЕПОДВИЖНЫЕ КЛИПЫ: %d из %d собраны только из чисел."
            % (len(still), motion["clips"]))
        say("      " + ", ".join(still[:10]))
        say("   Это ПОЗЫ, а не анимации. Если среди них покой или ходьба —")
        say("   существо в игре стоять будет неподвижно.")
    if motion["sound_only"]:
        say("   КЛИПЫ БЕЗ КОСТЕЙ, НО СО ЗВУКОМ: %s"
            % ", ".join(motion["sound_only"]))
        say("   Пустыми их считать нельзя.")

    say()
    say("ЧТО ДЕЛАТЬ:")
    say("   1. Мёртвые адреса — переименовать или удалить канал.")
    say("   2. Локаторы частиц — добавить кость или поправить имя в клипе.")
    say("   3. Проверить, что покой и ходьба действительно движутся.")


def report_plugin_manifest(model, anim, motion):
    head("ЦЕЛЬ: МАНИФЕСТ ПЛАГИНА (состояния + сокрытие + взгляд)")
    say()
    say("ЧТО НУЖНО ОБЪЯВИТЬ:")
    say("   states   какой клип играет в каком состоянии")
    say("   hide     какие кости НЕ рисовать в каждом состоянии")
    say("   look     какая кость поворачивается за игроком")
    say()

    names = [b.name for b in model.bones]
    say("КАНДИДАТЫ ИЗ ВАШЕЙ МОДЕЛИ:")
    say()
    clips = sorted({c.split(".")[-1] for c in (
        json.load(open(anim, encoding="utf-8-sig")).get("animations") or {})}) \
        if anim and os.path.exists(anim) else []
    if clips:
        say("   клипы: " + ", ".join(clips))
    else:
        say("   клипов нет")

    look = [n for n in names if n.lower() in ("head", "neck", "torso", "body")]
    say()
    say("   кость взгляда: " + (", ".join(look) if look else
                                "НЕ НАЙДЕНА — ни head, ни neck, ни torso"))
    if not look:
        say("   Без неё существо не будет поворачиваться за игроком.")

    # Наборы вариантов: несколько костей с общим основанием имени.
    import collections
    import re
    stems = collections.defaultdict(list)
    for n in names:
        stem = re.sub(r"(_left|_right|_l|_r)$", "", n)
        stem = re.sub(r"\d+$", "", stem)
        stems[stem].append(n)
    variants = {k: v for k, v in stems.items() if len(v) > 2}
    say()
    if variants:
        say("   ПОХОЖИЕ НА НАБОРЫ ВАРИАНТОВ (кандидаты в карту сокрытия):")
        for k in sorted(variants)[:8]:
            say("      %-22s %d костей" % (k, len(variants[k])))
        say("   Если это варианты одного органа, в каждом состоянии должен")
        say("   рисоваться РОВНО ОДИН, а остальные попасть в `hide`.")
        say()
        say("   ЛОВУШКА, стоившая нам 21 вида: правило «живой тот, кто")
        say("   ДВИЖЕТСЯ» ломается, когда вариант поставлен на место")
        say("   КОНСТАНТОЙ. Тогда состояние `happy` прячет `eye_happy`,")
        say("   и эмоция не показывается никогда.")
    else:
        say("   Наборов вариантов не видно.")

    say()
    if motion["still"]:
        say("   ВНИМАНИЕ: %d клипов неподвижны — %s"
            % (len(motion["still"]), ", ".join(motion["still"][:8])))
        say("   Ставить их в states можно, но существо не будет двигаться.")


@guard
def main():
    ap = argparse.ArgumentParser(
        description="Что вы потеряете, унеся эту модель в этот формат")
    ap.add_argument("geo", help="путь к .geo.json")
    ap.add_argument("--target", required=True,
                    choices=("resource_pack", "fabric_mod", "plugin_manifest"),
                    help="куда собираетесь нести модель")
    ap.add_argument("--anim", help="файл анимаций (по умолчанию рядом с geo)")
    args = ap.parse_args()

    model = open_model(args.geo, Model)
    anim = args.anim
    if not anim:
        guess = args.geo.replace(".geo.json", ".animation.json")
        anim = guess if os.path.exists(guess) else None
    motion = motion_summary(anim)

    lo, hi = bounds(flatten(model, yaw180=False, exact=True))
    print("модель:      %s" % model.identifier)
    print("файл:        %s" % os.path.basename(args.geo))
    print("костей:      %d, коробок: %d"
          % (len(model.bones), sum(len(b.cubes) for b in model.bones)))
    print("габарит:     %.2f x %.2f x %.2f"
          % (hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]))
    print("лист:        %d x %d" % (model.texture_width, model.texture_height))
    print("клипов:      %d%s" % (motion["clips"],
                                 "" if anim else "  (файла анимаций нет)"))

    if args.target == "resource_pack":
        report_resource_pack(model, anim, motion)
    elif args.target == "fabric_mod":
        report_fabric_mod(model, anim, motion, args.geo)
    else:
        report_plugin_manifest(model, anim, motion)

    say()
    say("Подробности формата — в targets/%s.md" % args.target)


if __name__ == "__main__":
    main()
