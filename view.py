# -*- coding: utf-8 -*-
"""Стол разбора моделей: смотреть набор моделей в браузере, крутя и проигрывая.

Правило номер два этого проекта — СНАЧАЛА СМОТРЕТЬ. `learn.py --render` даёт
пять неподвижных сторон; здесь модель можно повернуть рукой, проиграть клип и
остановить на кадре. Числа те же самые: габарит и разметку граней движок
считает так же, как `mc/mcmodel.py`, и это сверено (см. PROTOCOL.md).

    python view.py ПУТЬ [ПУТЬ ...] --serve
    python view.py имя=ПУТЬ имя2=ПУТЬ2 --serve --port 8770
    python view.py ПУТЬ --artifact all --artifact-out одним_файлом.html

ПУТЬ — файл .geo.json или папка, которую надо обойти. Каждый ПУТЬ становится
НАБОРОМ и получает свою директорию в выводе. Имя набора берётся из имени папки
либо задаётся через `имя=путь`.

Ничего про конкретную игру или мод инструмент не знает. Всё, что зависит от
корпуса, подключается снаружи:

    --words   словарь имён: как называется вторая половина имени файла
    --hide    карта сокрытия: что прячется в каком состоянии
    --layers  модуль склейки слоёв, если краска лежит не только в базовом png

Открывать ТОЛЬКО через --serve. По file:// браузер запрещает читать соседние
файлы, и страница будет пустой. Исключение — файл, испечённый --artifact:
в нём всё внутри, он открывается двойным щелчком.
"""

import argparse
import base64
import hashlib
import io
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(HERE, 'mc', 'viewer_page.html')

sys.path.insert(0, HERE)
from mc.javamodel import classify, load_any

try:
    from mc.inputs import BadInput, describe_json, guard
except Exception:                                    # библиотека рядом не нужна
    class BadInput(Exception):
        pass

    def describe_json(raw):
        return 'не похоже на геометрию Bedrock'

    def guard(fn):
        return fn


# ---------------------------------------------------------------- словарь имён

# Ядро не знает ни одного слова про чьи-либо модели. Имена вроде
# `wing_left`, `body_shiny`, `hat_v2` разбираются общим правилом: общий
# префикс семьи отрезается, остаток — одно слово. Если в корпусе имена
# написаны как попало (переставлены слова, синонимы), словарь передаётся
# файлом: --words words.json
WORDS = {
    'split': [],        # слова, которые нужно уметь вырезать из слипшегося имени
    'same': {},         # синонимы: {"gmax": "gigantamax"}
    'skin_only': [],    # признак раскраски, а не другой модели: ["shiny"]
    'overlay': [],      # это слой поверх, а не раскраска: ["glow", "flame"]
    'labels': {},       # человеческие имена: {"shiny": "радужная"}
}


def load_words(path):
    if not path:
        return
    with open(path, encoding='utf-8') as f:
        raw = json.load(f)
    for k in WORDS:
        if k in raw:
            WORDS[k] = raw[k]
    WORDS['split'] = sorted(WORDS['split'], key=len, reverse=True)


def norm(s):
    """`venusaurmega` и `venusaur_mega` — одно имя, записанное по-разному."""
    return re.sub(r'[^a-z0-9]', '', s.lower())


def tokens(name, base):
    """Слова имени без имени семьи: `wing_left` при базе `wing` -> ['left']."""
    s = norm(name).replace(norm(base), '', 1) if base else norm(name)
    out, buf = [], ''
    while s:
        hit = next((v for v in WORDS['split'] if s.startswith(v)), None)
        if hit:
            if buf:
                out.append(buf)
                buf = ''
            out.append(WORDS['same'].get(hit, hit))
            s = s[len(hit):]
        else:
            buf += s[0]
            s = s[1:]
    if buf:
        out.append(buf)
    return out


def is_overlay(tk):
    return any(t.startswith(tuple(WORDS['overlay'])) for t in tk) \
        if WORDS['overlay'] else False


def family_base(stems):
    """Общее начало имён в папке — то, что у всех одинаково.

    Так семья находится без всякого знания о предмете: `charizard_gigantamax`,
    `charizard_mega_x`, `charizard_mega_y` дают `charizard`. Обрезаем по
    границе слова, чтобы не оставить огрызок.
    """
    if not stems:
        return ''
    if len(stems) == 1:
        # Одна модель в папке — она сама себе корень семьи, иначе её же
        # `имя_shiny.png` не сведётся к ней и раскраска потеряется.
        return stems[0]
    pref = os.path.commonprefix(sorted(stems))
    pref = re.sub(r'[^A-Za-z0-9]+$', '', pref)
    return pref if len(pref) >= 3 else ''


def claim(stems, name, base, visible=None, skip_overlay=True):
    """Чьим файлом считать `name`.

    Побеждает модель с самым длинным набором слов, целиком входящим в слова
    файла. `visible` — слова, которые вообще встречаются в именах текстур этой
    папки: требовать слово, которого там нет, нельзя, иначе модель с признаком
    в имени останется без текстуры, хотя красится общей.
    """
    tk = tokens(name, base)
    if skip_overlay and is_overlay(tk):
        return None
    pool = set(tk)
    best, best_len = None, -1
    skin_only = set(WORDS['skin_only'])
    for stem in stems:
        need = [t for t in tokens(stem, base)
                if t not in skin_only and (visible is None or t in visible)]
        if set(need) <= pool and len(need) > best_len:
            best, best_len = stem, len(need)
    return best


def skin_label(stem, png_stem, base):
    """Имя раскраски: что осталось в имени png сверх имени модели."""
    if png_stem == stem:
        return WORDS['labels'].get('', 'основная')
    extra = [t for t in tokens(png_stem, base) if t not in tokens(stem, base)]
    return WORDS['labels'].get('_'.join(extra),
                               ' '.join(extra) or WORDS['labels'].get('', 'основная'))


# ---------------------------------------------------------------- слои краски

_layers = None
_frames_cache = {}


def load_layers(path):
    """Подключить модуль склейки слоёв.

    Нужен, когда краска лежит не только в базовом png: у некоторых корпусов
    рядом с текстурой объявлен список слоёв, и без склейки модель рисуется
    без части рисунка. Модуль обязан давать layers_for/composite/describe.
    """
    global _layers
    if not path:
        return
    import importlib.util
    spec = importlib.util.spec_from_file_location('layers_plugin', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for need in ('layers_for', 'composite'):
        if not hasattr(mod, need):
            raise BadInput('модуль слоёв %s не умеет %s()' % (path, need))
    _layers = mod


def compose_frames(geo_path, png_path):
    """Кадры раскраски: база плюс слои. (None, 0) — базовый файл годится как есть."""
    if _layers is None:
        return None, 0
    key = (geo_path, png_path)
    if key in _frames_cache:
        return _frames_cache[key]
    try:
        lay = _layers.layers_for(geo_path)
    except Exception as e:
        print('  !! слои %s: %s' % (os.path.basename(geo_path), e))
        lay = []
    if not lay:
        _frames_cache[key] = (None, 0)
        return None, 0
    n, fps = 1, 0
    for one in lay:
        fr, f = _layers._frames_of(one)
        n = max(n, len(fr))
        fps = max(fps, f or 0)
    imgs = [_layers.composite(geo_path, png_path, frame=i) for i in range(n)]
    _frames_cache[key] = (imgs, fps)
    return imgs, fps


def layer_frames(geo_path):
    """Файлы, которые модуль слоёв уже вклеил в раскраску.

    Их нельзя показывать отдельными раскрасками: у Понитты кадры свечения
    гривы называются 1.png..4.png и по имени неотличимы от чего угодно, а по
    размеру совпадают с базовой текстурой. Кто знает правду — сам модуль.
    """
    if _layers is None:
        return set()
    try:
        out = set()
        for one in _layers.layers_for(geo_path):
            fr, _fps = _layers._frames_of(one)
            for f in fr:
                out.add(str(f).replace('\\', '/').rsplit('/', 1)[-1])
        return out
    except Exception:
        return set()


# Раскладка скина 64x64: угол куска текстуры -> размер коробки, которая
# там лежит. ВО ВСЕХ версиях игры одна и та же — это формат скина, а не
# свойство загрузчика. Проверять один угол мало: (0,0) и (16,16) есть в
# любой текстуре 64x64, и на покемоньем корпусе такая проверка записала
# в игроки пятерых существ. Угол вместе с размером уже не совпадёт.
SKIN_PARTS = {
    (0, 0): (8, 8, 8), (32, 0): (8, 8, 8),          # голова и шапка
    (16, 16): (8, 12, 4), (16, 32): (8, 12, 4),     # тело и куртка
    (40, 16): (4, 12, 4), (40, 32): (4, 12, 4),     # правая рука и рукав
    (32, 48): (4, 12, 4), (48, 48): (4, 12, 4),     # левая рука и рукав
    (0, 16): (4, 12, 4), (0, 32): (4, 12, 4),       # правая нога и штанина
    (16, 48): (4, 12, 4), (0, 48): (4, 12, 4),      # левая нога и штанина
}


def is_player_skin(bones, desc, need=5):
    """Похоже ли это на модель под скин игрока.

    Считаем не имена костей — их зовут как угодно, — а сколько коробок
    садится в канонические места раскладки СВОИМ размером.
    """
    if (desc.get('texture_width'), desc.get('texture_height')) != (64, 64):
        return False
    hit = 0
    for b in bones:
        for c in (b.get('cubes') or []):
            uv = c.get('uv')
            if not (isinstance(uv, list) and len(uv) == 2):
                continue
            want = SKIN_PARTS.get((int(uv[0]), int(uv[1])))
            if want and tuple(int(round(abs(v))) for v in c.get('size', ())) == want:
                hit += 1
    return hit >= need


def describe_kind(geo, anim, built):
    """Назвать вслух, ЧТО положили. Первая строка паспорта.

    Чужой человек (или чужой ИИ) открывает набор и должен сразу понимать, с
    чем имеет дело: предмет из ресурспака и существо из мода лечатся
    по-разному, а на вид оба json.
    """
    g = (geo.get('minecraft:geometry') or [{}])[0]
    bones = g.get('bones') or []
    cubes = sum(len(b.get('cubes') or []) for b in bones)
    clips = len((anim or {}).get('animations') or {})
    note = (built or [None])[0] if isinstance(built, list) else built

    if note and note.startswith('голая текстура'):
        return 'ГОЛАЯ ТЕКСТУРА: модели нет, пластина построена по силуэту'
    if note and note.startswith('плоский предмет'):
        return ('РЕСУРСПАК, плоский предмет (Java, parent+layer0): '
                'геометрии в файле нет, построена по силуэту')
    if note and note.startswith('java-модель'):
        return 'РЕСУРСПАК, Java-модель с элементами: %d коробок' % cubes
    if is_player_skin(bones, g.get('description') or {}):
        return ('СКИН ИГРОКА Minecraft, раскладка 64x64: %d костей, '
                '%d коробок, %d клипов. Одинаков во всех версиях и '
                'загрузчиках — к моду отношения не имеет'
                % (len(bones), cubes, clips))
    if clips:
        return ('МОД, Bedrock со скелетом и анимациями: '
                '%d костей, %d коробок, %d клипов' % (len(bones), cubes, clips))
    if len(bones) > 1:
        return ('Bedrock со скелетом, БЕЗ файла анимаций: '
                '%d костей, %d коробок' % (len(bones), cubes))
    return 'Bedrock, одна кость — скорее предмет или декорация: %d коробок' % cubes


def png_bytes(img):
    buf = io.BytesIO()
    img.save(buf, 'PNG')
    return buf.getvalue()


# ------------------------------------------------------------------ сбор папки

def pick_anim(folder, stem, stems, anims):
    """Файл анимаций для геометрии: точное имя, потом сквозь разделители,
    потом разбором на слова. Ничего не нашлось — модель показывается
    в позе покоя, это законно."""
    exact = stem + '.animation.json'
    if exact in anims:
        return exact
    want = norm(stem)
    for a in anims:
        if norm(a[:-len('.animation.json')]) == want:
            return a
    base = family_base(stems)
    seen = set()
    for a in anims:
        seen |= set(tokens(a[:-len('.animation.json')], base))
    for a in anims:
        if claim(stems, a[:-len('.animation.json')], base, seen,
                 skip_overlay=False) == stem:
            return a
    if base and base + '.animation.json' in anims:
        return base + '.animation.json'
    if len(anims) == 1 and len(stems) == 1:
        return anims[0]
    return None


_size_cache = {}


def png_size(path):
    """Размер картинки. Читается только заголовок, файл не разжимается."""
    if path in _size_cache:
        return _size_cache[path]
    try:
        from PIL import Image
        with Image.open(path) as im:
            _size_cache[path] = im.size
    except Exception:
        _size_cache[path] = None
    return _size_cache[path]


def pick_skins(folder, stem, stems, pngs, want_size=None, skip=()):
    """Все png этой геометрии. Точное имя первым."""
    base = family_base(stems)
    usable = [p for p in pngs
              if p not in skip and not is_overlay(tokens(p[:-4], base))]
    if want_size:
        # Раскраской модели может быть только png ОБЪЯВЛЕННОГО размера:
        # разметка граней считается в текселях этой сетки, чужая не ляжет.
        # Правило заодно отбрасывает то, что просто лежит рядом, — лист
        # сравнения, скриншот, иконку предмета.
        usable = [p for p in usable
                  if png_size(os.path.join(folder, p)) == want_size]
    visible = set()
    for p in usable:
        visible |= set(tokens(p[:-4], base))

    keep = [p for p in usable if claim(stems, p[:-4], base, visible) == stem]
    if not keep:
        # Своих текстур нет — спускаемся по признакам к тому, у кого они есть.
        skin_only = set(WORDS['skin_only'])
        need = {t for t in tokens(stem, base) if t not in skin_only}
        parents = []
        for other in stems:
            if other == stem:
                continue
            mine = {t for t in tokens(other, base) if t not in skin_only}
            if mine <= need:
                parents.append((len(mine), other))
        for _n, parent in sorted(parents, reverse=True):
            keep = [p for p in usable
                    if claim(stems, p[:-4], base, visible) == parent]
            if keep:
                break
    keep.sort(key=lambda p: (p[:-4] != stem, len(p), p))
    return keep


TEX_ROOTS = []


def read_geo(path):
    """Прочитать модель любого из трёх форматов.

    Возвращает (geo, png или None, пояснение или None). Пояснение не пустое,
    когда геометрию пришлось ПОСТРОИТЬ, а не прочитать: у плоского предмета
    её в файле нет вовсе, и смотрящий обязан это видеть.
    """
    try:
        return load_any(path, TEX_ROOTS)
    except json.JSONDecodeError as e:
        raise BadInput('%s: не разбирается как json (%s, строка %d)'
                       % (path, e.msg, e.lineno))
    except ValueError as e:
        raise BadInput('%s: %s' % (path, e))


def bare(name):
    """Имя модели без суффикса: и `.geo.json`, и просто `.json`."""
    if name.endswith('.geo.json'):
        return name[:-len('.geo.json')]
    return name[:-len('.json')] if name.endswith('.json') else name


def collect(folder, geo_name, set_name, key, title, hide_map, root):
    """Одна запись набора: геометрия, её анимации, её раскраски, её сокрытие."""
    stem = bare(geo_name)
    files = os.listdir(folder)
    anims = sorted(f for f in files if f.endswith('.animation.json'))
    pngs = sorted(f for f in files if f.endswith('.png'))
    stems = sorted(bare(f) for f in files if f.endswith('.geo.json'))
    base = family_base(stems)

    geo_path = os.path.join(folder, geo_name)
    geo, java_png, built = read_geo(geo_path)

    anim = None
    anim_name = pick_anim(folder, stem, stems, anims)
    if anim_name:
        with open(os.path.join(folder, anim_name), encoding='utf-8-sig') as f:
            anim = json.load(f)

    lay = []
    if _layers is not None and hasattr(_layers, 'describe'):
        try:
            lay = _layers.describe(geo_path)
        except Exception:
            lay = []

    desc = geo['minecraft:geometry'][0].get('description') or {}
    want_size = None
    if desc.get('texture_width') and desc.get('texture_height'):
        want_size = (int(desc['texture_width']), int(desc['texture_height']))

    if java_png:
        # Java-модель называет свою текстуру сама — гадать по именам не нужно.
        skins = [{'name': WORDS['labels'].get('', 'основная'),
                  'file': java_png,
                  'src': '%s/%s/%s' % (set_name, key,
                                       os.path.basename(java_png))}]
    else:
        skins = [{'name': skin_label(stem, p[:-4], base),
                  'file': os.path.join(folder, p),
                  'src': '%s/tex/%s/%s' % (set_name, key, p)}
                 for p in pick_skins(folder, stem, stems, pngs, want_size,
                                     layer_frames(geo_path))]

    try:
        rel = os.path.relpath(geo_path, root).replace('\\', '/')
    except ValueError:
        rel = geo_path.replace('\\', '/')
    return {'key': key, 'title': title, 'source': rel, 'geo_path': geo_path,
            'layers': ([built] + lay) if built else lay,
            'kind': describe_kind(geo, anim, built),
            'geo': geo, 'anim': anim,
            'hide': hide_map.get(key) or hide_map.get(stem) or {},
            'skins': skins}


def model_files(folder, files):
    """Какие файлы папки — модели.

    `.geo.json` берём всегда. Прочие `.json` проверяем на глаз формата: в
    папке ресурспака рядом с моделью предмета лежат языковые файлы, рецепты
    и описания, и открывать их как модель нельзя.
    """
    out = []
    for f in sorted(files):
        if f.endswith('.animation.json'):
            continue
        if f.endswith('.geo.json'):
            out.append(f)
            continue
        if not f.endswith('.json'):
            continue
        try:
            with open(os.path.join(folder, f), encoding='utf-8-sig') as fh:
                raw = json.load(fh)
        except Exception:
            continue
        if classify(raw) in ('java_elements', 'java_layers'):
            out.append(f)
    return out


def safe_key(s):
    return re.sub(r'[^A-Za-z0-9_.-]', '_', s)


def pretty_key(parts):
    """Имя модели из кусков пути, без удвоений.

    `demo/cart/cart.geo.json` — это `cart`, а не `cart_cart`; лежащая рядом
    `cart_wide.geo.json` — это `cart_wide`, а не `cart_cart_wide`. Имя
    читают глазами, и лишнее слово в нём — уже беда.
    """
    out = []
    for p in parts:
        p = (p or '').strip('_')
        if not p:
            continue
        if out:
            a, b = norm(out[-1]), norm(p)
            if a == b:
                continue
            if b.startswith(a):          # cart -> cart_wide: берём длинное
                out[-1] = p
                continue
            if a.startswith(b):          # обратный случай: короткое лишнее
                continue
        out.append(p)
    return safe_key('_'.join(out)) or 'model' 


def gather_list(spec_path, hide_map):
    """Наборы, перечисленные файлом: {"имя набора": ["путь.geo.json", ...]}.

    Нужно там, где деление смысловое, а не по папкам: базовые модели, их
    варианты и чужие формы могут лежать вперемешку в одной директории.
    Инструмент про смысл не знает — знает проект, и говорит списком.
    """
    with open(spec_path, encoding='utf-8') as f:
        spec = json.load(f)
    sets = {}
    for name, entries in spec.items():
        items = []
        for one in entries:
            if isinstance(one, dict):
                path, key, title = one['path'], one.get('key'), one.get('title')
            else:
                path, key, title = one, None, None
            if not os.path.exists(path):
                raise BadInput('в списке %s нет файла: %s' % (spec_path, path))
            folder = os.path.dirname(os.path.abspath(path))
            g = os.path.basename(path)
            key = safe_key(key or g[:-len('.geo.json')])
            items.append(collect(folder, g, name, key,
                                 title or key.replace('_', ' '),
                                 hide_map, os.getcwd()))
        sets[name] = items
    return sets


def collect_png(png_path, set_name, key, title, root):
    """Одна голая текстура без всякой модели.

    Третий случай, который приносят чаще всего: «вот текстурка, посмотри».
    Модели нет ни в каком виде — строим ту же пластину по силуэту, что
    строит клиент для плоского предмета, и честно пишем это в паспорт.
    """
    from mc.javamodel import _layers_to_bones
    bones, (tw, th) = _layers_to_bones(png_path)
    geo = {'format_version': '1.12.0', 'minecraft:geometry': [{
        'description': {'identifier': 'geometry.' + key,
                        'texture_width': tw, 'texture_height': th,
                        'visible_bounds_width': 2, 'visible_bounds_height': 2,
                        'visible_bounds_offset': [0, 0, 0]},
        'bones': bones}]}
    try:
        rel = os.path.relpath(png_path, root).replace(os.sep, '/')
    except ValueError:
        rel = png_path.replace(os.sep, '/')
    note = ('голая текстура: модели нет ВООБЩЕ, пластина построена '
            'по силуэту — %d коробок' % len(bones[0]['cubes']))
    return {'key': key, 'title': title, 'source': rel, 'geo_path': png_path,
            'layers': [note], 'kind': describe_kind(geo, None, note),
            'geo': geo, 'anim': None, 'hide': {},
            'skins': [{'name': WORDS['labels'].get('', 'основная'),
                       'file': png_path,
                       'src': '%s/%s/%s' % (set_name, key,
                                            os.path.basename(png_path))}]}


def gather_one(name, path, hide_map):
    """Собрать один набор: файл или дерево."""
    items = []
    if os.path.isfile(path) and path.lower().endswith('.png'):
        folder = os.path.dirname(os.path.abspath(path)) or '.'
        key = safe_key(os.path.basename(path)[:-4])
        items.append(collect_png(os.path.abspath(path), name, key,
                                 key.replace('_', ' '), folder))
        return items
    if os.path.isfile(path):
        folder = os.path.dirname(os.path.abspath(path)) or '.'
        g = os.path.basename(path)
        key = safe_key(bare(g))
        items.append(collect(folder, g, name, key, key.replace('_', ' '),
                             hide_map, folder))
        return items

    root = os.path.abspath(path)
    # Порядок обхода сортируем сами: os.walk отдаёт папки в порядке файловой
    # системы, и на другом диске набор собрался бы в другом порядке. Тогда
    # «первая модель набора» у двух людей разная — а это уже не тот же вывод.
    for base_dir, dirs, files in os.walk(root):
        dirs.sort()
        geos = model_files(base_dir, files)
        if not geos:
            # Ни одной модели, зато есть картинки — значит принесли текстуры.
            pngs = sorted(f for f in files if f.lower().endswith('.png'))
            rel0 = os.path.relpath(base_dir, root).replace(os.sep, '/')
            for one in pngs:
                key = pretty_key(([] if rel0 == '.' else rel0.split('/'))
                                 + [one[:-4]])
                items.append(collect_png(os.path.join(base_dir, one), name, key,
                                         key.replace('_', ' '), root))
            continue
        rel = os.path.relpath(base_dir, root).replace('\\', '/')
        for g in geos:
            stem = bare(g)
            key = pretty_key(([] if rel == '.' else rel.split('/')) + [stem])
            items.append(collect(base_dir, g, name, key, key.replace('_', ' '),
                                 hide_map, root))
    return items


# ---------------------------------------------------------------------- вывод

def write_tree(sets, out, notes):
    """Дерево: директория на набор, файл на модель, текстуры рядом."""
    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(out)
    shutil.copyfile(PAGE, os.path.join(out, 'index.html'))

    manifest = []
    for name, items in sets.items():
        if not items:
            continue
        folder = os.path.join(out, name)
        os.makedirs(folder, exist_ok=True)
        index = {'name': name, 'title': name, 'note': notes.get(name, ''),
                 'items': []}
        for rec in items:
            # Своя директория на модель: её описание и её текстуры рядом,
            # а не в общей куче и не в отдельном дереве.
            home = os.path.join(folder, rec['key'])
            os.makedirs(home, exist_ok=True)
            skins = []
            for s_ in rec['skins']:
                frames, fps = compose_frames(rec['geo_path'], s_['file'])
                stem = os.path.basename(s_['file'])[:-4]
                if frames is None:
                    shutil.copyfile(s_['file'], os.path.join(home, stem + '.png'))
                    srcs = [s_['src']]
                else:
                    srcs = []
                    for i, img in enumerate(frames):
                        fn = stem + ('.png' if i == 0 else '.f%d.png' % i)
                        img.save(os.path.join(home, fn))
                        srcs.append('%s/%s/%s' % (name, rec['key'], fn))
                skins.append({'name': s_['name'], 'src': srcs[0],
                              'frames': srcs, 'fps': fps})
            body = {k: rec[k]
                    for k in ('key', 'title', 'source', 'kind', 'layers', 'geo',
                              'anim', 'hide')}
            body['skins'] = skins
            with open(os.path.join(home, 'model.json'), 'w',
                      encoding='utf-8') as f:
                json.dump(body, f, separators=(',', ':'), ensure_ascii=False)
            index['items'].append({
                'key': rec['key'], 'title': rec['title'],
                'kind': rec.get('kind', ''),
                'bones': len(rec['geo']['minecraft:geometry'][0].get('bones', [])),
                'clips': len((rec['anim'] or {}).get('animations', {})),
                'skins': len(skins)})
        with open(os.path.join(folder, 'index.json'), 'w', encoding='utf-8') as f:
            json.dump(index, f, separators=(',', ':'), ensure_ascii=False)
        manifest.append({'name': name, 'title': name, 'count': len(items),
                         'note': notes.get(name, '')})

    with open(os.path.join(out, 'sets.json'), 'w', encoding='utf-8') as f:
        json.dump(manifest, f, separators=(',', ':'), ensure_ascii=False)
    write_listing(sets, out, notes, manifest)
    return manifest


def write_listing(sets, out, notes, manifest):
    """ОПИСЬ.txt: что к чему относится, без открывания json."""
    lines = ['СТОЛ РАЗБОРА МОДЕЛЕЙ — что здесь лежит', '']
    lines.append('Смотреть:  python view.py <тот же путь> --serve')
    lines.append('Открывать двойным щелчком НЕЛЬЗЯ: по file:// браузер не '
                 'читает соседние файлы.')
    lines.append('')
    for m in manifest:
        lines.append('%s — %d моделей%s'
                     % (m['name'], m['count'],
                        (', ' + m['note']) if m['note'] else ''))
    lines.append('')
    for name, items in sets.items():
        if not items:
            continue
        rows = ['НАБОР: %s' % name, '']
        head = '%-34s %6s %6s %6s  %s' % ('модель', 'кости', 'клипы',
                                          'краски', 'что это')
        rows += [head, '-' * len(head)]
        for rec in items:
            g = rec['geo']['minecraft:geometry'][0]
            rows.append('%-34s %6d %6d %6d  %s'
                        % (rec['key'],
                           len(g.get('bones', [])),
                           len((rec['anim'] or {}).get('animations', {})),
                           len(rec['skins']),
                           rec.get('kind', '')))
            rows.append('%-34s %s' % ('', 'откуда: ' + rec['source']))
        with open(os.path.join(out, name, 'ОПИСЬ.txt'), 'w',
                  encoding='utf-8') as f:
            f.write('\n'.join(rows) + '\n')
        lines += rows[:4] + ['   ... полностью в %s/ОПИСЬ.txt' % name, '']
    with open(os.path.join(out, 'ОПИСЬ.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')


def bake(sets, names, dst, notes):
    """Один файл, всё внутри: страница, которую можно просто открыть."""
    files, manifest, seen, anims = {}, [], {}, {}
    for only in names:
        index = {'name': only, 'title': only, 'note': notes.get(only, ''),
                 'items': []}
        for rec in sets[only]:
            skins = []
            for s in rec['skins']:
                key = (rec['geo_path'], s['file'])
                if key not in seen:
                    frames, fps = compose_frames(rec['geo_path'], s['file'])
                    if frames is None:
                        with open(s['file'], 'rb') as f:
                            blobs = [f.read()]
                    else:
                        blobs = [png_bytes(img) for img in frames]
                    seen[key] = (['data:image/png;base64,'
                                  + base64.b64encode(b).decode() for b in blobs],
                                 fps)
                srcs, fps = seen[key]
                skins.append({'name': s['name'], 'src': srcs[0],
                              'frames': srcs, 'fps': fps})
            body = {k: rec[k]
                    for k in ('key', 'title', 'source', 'kind', 'layers', 'geo',
                              'hide')}
            ref = None
            if rec['anim'] is not None:
                # Одинаковые анимации кладём раз и зовём по ссылке: у семьи из
                # десяти вариантов один файл на всех, копии весят больше самой
                # страницы.
                blob = json.dumps(rec['anim'], separators=(',', ':'),
                                  ensure_ascii=False)
                ref = hashlib.md5(blob.encode('utf-8')).hexdigest()[:12]
                anims.setdefault(ref, rec['anim'])
            body['animRef'] = ref
            body['skins'] = skins
            files['%s/%s/model.json' % (only, rec['key'])] = body
            index['items'].append({'key': rec['key'], 'title': rec['title'],
                                   'skins': len(skins)})
        files[only + '/index.json'] = index
        manifest.append({'name': only, 'title': only, 'count': len(sets[only]),
                         'note': notes.get(only, '')})
    files['sets.json'] = manifest

    with open(PAGE, encoding='utf-8') as f:
        page = f.read()
    blob = json.dumps({'files': files, 'anims': anims},
                      separators=(',', ':'), ensure_ascii=False)
    blob = blob.replace('</', '<\\/')        # чтобы </script> внутри не закрыл тег
    # Сборка идёт В КОНЕЦ: движок спрашивает её не при разборе, а по готовности
    # документа, зато <title> остаётся в начале файла.
    page = page.replace('<!--BUNDLE-->',
                        '<script>window.__BUNDLE__=' + blob + ';</script>')
    with open(dst, 'w', encoding='utf-8') as f:
        f.write(page)
    return os.path.getsize(dst)


# ------------------------------------------------------------------------ CLI

@guard
def main():
    ap = argparse.ArgumentParser(
        description='Стол разбора моделей: смотреть набор в браузере',
        epilog='ПУТЬ — файл .geo.json или папка. Можно писать имя=путь.')
    ap.add_argument('paths', nargs='*', metavar='ПУТЬ')
    ap.add_argument('--list', metavar='ФАЙЛ', dest='list_file',
                    help='наборы списком: {"имя": ["путь.geo.json", ...]}')
    ap.add_argument('--out', default='view_out', help='куда сложить дерево')
    ap.add_argument('--serve', action='store_true', help='поднять сервер')
    ap.add_argument('--port', type=int, default=8770)
    ap.add_argument('--no-open', action='store_true', help='не открывать браузер')
    ap.add_argument('--artifact', metavar='ИМЯ|all',
                    help='испечь один самодостаточный html')
    ap.add_argument('--artifact-out', metavar='ФАЙЛ')
    ap.add_argument('--words', metavar='ФАЙЛ', help='словарь имён (json)')
    ap.add_argument('--hide', metavar='ФАЙЛ',
                    help='карта сокрытия: {ключ: {клип: [кость, ...]}}')
    ap.add_argument('--layers', metavar='МОДУЛЬ.py',
                    help='склейка слоёв краски')
    ap.add_argument('--tex-root', action='append', default=[], metavar='ПАПКА',
                    dest='tex_root',
                    help='где искать текстуры java-моделей (можно повторять)')
    ap.add_argument('--note', action='append', default=[], metavar='ИМЯ=ТЕКСТ',
                    help='подпись к набору')
    a = ap.parse_args()

    load_words(a.words)
    load_layers(a.layers)
    TEX_ROOTS.extend(os.path.abspath(x) for x in a.tex_root)

    hide_map = {}
    if a.hide:
        with open(a.hide, encoding='utf-8') as f:
            hide_map = json.load(f)

    notes = {}
    for spec in a.note:
        if '=' in spec:
            k, v = spec.split('=', 1)
            notes[k] = v

    sets = {}
    if a.list_file:
        sets.update(gather_list(a.list_file, hide_map))
    for spec in a.paths:
        if '=' in spec and not os.path.exists(spec):
            name, path = spec.split('=', 1)
        else:
            name, path = None, spec
        if not os.path.exists(path):
            raise BadInput('нет такого пути: %s' % path)
        if name is None:
            base = os.path.abspath(path)
            name = os.path.basename(base if os.path.isdir(base)
                                    else os.path.dirname(base))
            name = safe_key(name) or 'модели'
        got = gather_one(name, path, hide_map)
        if not got:
            print('в %s нет ни одного .geo.json' % path)
            continue
        sets.setdefault(name, []).extend(got)

    if not sets:
        raise BadInput('не нашлось ни одной модели')

    if a.artifact:
        names = list(sets) if a.artifact == 'all' else a.artifact.split(',')
        for n in names:
            if n not in sets:
                raise BadInput('нет набора %r, есть: %s' % (n, ', '.join(sets)))
        dst = a.artifact_out or os.path.abspath('view_%s.html' % a.artifact)
        size = bake(sets, names, dst, notes)
        total = sum(len(sets[n]) for n in names)
        print('%s: %d моделей, %.1f МБ -> %s'
              % ('+'.join(names), total, size / 1048576, dst))
        if size > 16 * 1048576:
            print('ВНИМАНИЕ: больше 16 МБ — многие площадки столько не примут')
        return

    out = os.path.abspath(a.out)
    manifest = write_tree(sets, out, notes)
    for m in manifest:
        print('  %-14s %4d  %s' % (m['name'], m['count'], m['note']))
    print('всего %d моделей в %s' % (sum(m['count'] for m in manifest), out))

    if a.serve:
        import functools
        import threading
        import webbrowser
        from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
        h = functools.partial(SimpleHTTPRequestHandler, directory=out)
        srv = ThreadingHTTPServer(('127.0.0.1', a.port), h)
        url = 'http://127.0.0.1:%d/' % a.port
        if not a.no_open:
            # Открываем сами: двойной щелчок по index.html даёт file://,
            # а по нему браузер запрещает читать соседние файлы.
            threading.Timer(0.4, webbrowser.open, args=(url,)).start()
        print('открыто: %s  (Ctrl+C чтобы закрыть)' % url)
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            print('\nзакрыл')
    else:
        print('смотреть: python view.py ... --serve')


if __name__ == '__main__':
    main()
