# -*- coding: utf-8 -*-
"""Проверка входного файла — с внятным ответом вместо стек-трейса.

Заведено 17.08 по итогам опытов над самим инструментом. Пять входов из
пяти давали сырое исключение питона:

    несуществующий файл  -> FileNotFoundError
    не json              -> JSONDecodeError
    пустой json          -> KeyError: 'minecraft:geometry'
    JAVA item-модель     -> KeyError: 'minecraft:geometry'
    bedrock без костей   -> НЕ ПАДАЛ, печатал нули и все советы,
                            как будто что-то разобрал

Последние два опаснее первых трёх: `KeyError` на java-модели получает
именно тот, кто делает самое естественное — берёт файл из чужого
ресурспака. А нули без предупреждения читаются как успех.
"""

import json
import os
import sys


class BadInput(Exception):
    """Вход не тот. Сообщение уже написано по-человечески."""


def describe_json(raw):
    """Что это за файл, если не геометрия Bedrock."""
    if not isinstance(raw, dict):
        return "json, но не объект — на модель не похоже"
    if "elements" in raw or ("parent" in raw and "textures" in raw):
        return (
            "это JAVA item-модель ресурспака, а не геометрия Bedrock.\n"
            "\n"
            "   Форматы разные:\n"
            "      Bedrock  {\"minecraft:geometry\": [{\"bones\": [...]}]}\n"
            "      Java     {\"parent\": ..., \"elements\": [{\"from\",\"to\",\"faces\"}]}\n"
            "\n"
            "   Инструмент пока читает только Bedrock (.geo.json из Blockbench).\n"
            "   Чтение java-моделей из чужих паков — открытый пункт,\n"
            "   см. PROTOCOL.md."
        )
    if "animations" in raw:
        return ("это файл АНИМАЦИЙ (.animation.json), а не геометрия.\n"
                "   Нужен файл .geo.json; анимации подхватятся сами, "
                "если лежат рядом.")
    if "minecraft:client_entity" in raw:
        return "это описание сущности Bedrock, а не геометрия."
    keys = ", ".join(list(raw)[:6]) or "(пусто)"
    return "не похоже на геометрию Bedrock. Ключи верхнего уровня: %s" % keys


def open_model(path, Model):
    """Прочитать модель или объяснить, почему нельзя.

    `Model` передаётся параметром, чтобы модуль не тянул зависимость и
    его можно было проверять отдельно.
    """
    if not os.path.exists(path):
        raise BadInput("файла нет: %s" % path)
    if os.path.isdir(path):
        raise BadInput("это папка, а нужен файл .geo.json: %s" % path)

    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            raw = json.load(f)
    except UnicodeDecodeError as e:
        raise BadInput("файл не читается как текст utf-8: %s" % e)
    except json.JSONDecodeError as e:
        raise BadInput("файл не разбирается как json: %s\n"
                       "   строка %d, символ %d" % (e.msg, e.lineno, e.colno))

    if "minecraft:geometry" not in raw:
        raise BadInput(describe_json(raw))

    geo = raw.get("minecraft:geometry")
    if not isinstance(geo, list) or not geo:
        raise BadInput("`minecraft:geometry` есть, но пуст — моделей внутри нет")

    model = Model(path)

    if not model.bones:
        raise BadInput("в модели НЕТ НИ ОДНОЙ КОСТИ — разбирать нечего.\n"
                       "   Файл читается, но пуст по содержанию.")

    cubes = sum(len(b.cubes) for b in model.bones)
    if cubes == 0:
        raise BadInput("кости есть (%d), но НИ ОДНОЙ КОРОБКИ — рисовать нечего."
                       % len(model.bones))

    if len(geo) > 1:
        sys.stderr.write(
            "ВНИМАНИЕ: в файле %d геометрий, разбирается ПЕРВАЯ (%s).\n"
            % (len(geo), model.identifier))

    return model


def guard(fn):
    """Обёртка для main(): показать BadInput по-людски и выйти с кодом 2."""
    def wrapped(*a, **kw):
        try:
            return fn(*a, **kw)
        except BadInput as e:
            sys.stderr.write("\nНЕ МОГУ ПРОЧИТАТЬ ВХОД\n\n   %s\n\n" % e)
            sys.exit(2)
    return wrapped
