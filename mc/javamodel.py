# -*- coding: utf-8 -*-
"""Java-модель ресурспака -> геометрия Bedrock, чтобы её можно было смотреть.

Три формата лежат в папках вперемешку и выглядят похоже — все три json:

    Bedrock  {"minecraft:geometry": [{"bones": [...]}]}   существо, кости
    Java     {"elements": [{"from","to","faces"}]}        блок или предмет
    Java     {"parent": ..., "textures": {"layer0": ...}} ПЛОСКИЙ предмет

Третий — самый частый и самый обманчивый: **геометрии в файле нет вообще**.
Меч, лопата, ягода — это одна строка со ссылкой на картинку, а объём клиент
строит сам, выдавливая непрозрачные пиксели. Инструмент, который просто
скажет «нет ключа minecraft:geometry», формально прав и бесполезен: чаще
всего именно такой файл и приносят.

Здесь оба java-случая переводятся в кости и коробки. Перевод не выдумывает
ничего: у `elements` берутся те же from/to и та же разметка граней, у
плоского предмета строится ровно то, что построит клиент, — пластина
толщиной в один тексель по силуэту непрозрачных пикселей.
"""

import json
import os

FACES = ('north', 'south', 'east', 'west', 'up', 'down')


def classify(raw):
    """Что это за файл: 'bedrock', 'java_elements', 'java_layers' или None."""
    if not isinstance(raw, dict):
        return None
    if 'minecraft:geometry' in raw:
        return 'bedrock'
    if isinstance(raw.get('elements'), list) and raw['elements']:
        return 'java_elements'
    tex = raw.get('textures')
    if isinstance(tex, dict) and any(k.startswith('layer') for k in tex):
        return 'java_layers'
    if 'parent' in raw:
        return 'java_layers'          # родитель без своих элементов
    return None


def _tex_name(ref):
    """`pixelmon:item/tools/aluminumsword` -> `aluminumsword`."""
    return str(ref).split(':')[-1].split('/')[-1]


def find_texture(model_path, raw, roots=()):
    """Найти png, на который ссылается модель.

    Ссылка внутри json — адрес ресурспака, а не путь на диске, поэтому ищем
    по имени файла: рядом с моделью, потом в указанных корнях.
    """
    tex = raw.get('textures') or {}
    ref = tex.get('layer0') or next((v for v in tex.values()
                                     if isinstance(v, str)), None)
    if not ref:
        return None
    want = _tex_name(ref) + '.png'
    here = os.path.dirname(os.path.abspath(model_path))
    cand = os.path.join(here, want)
    if os.path.exists(cand):
        return cand
    for root in roots:
        for base, _dirs, files in os.walk(root):
            if want in files:
                return os.path.join(base, want)
    return None


def _elements_to_bones(raw, tw, th):
    """Java elements -> одна кость с коробками и поgranной разметкой."""
    cubes = []
    k = 16.0                      # java пишет uv в долях от 16, не в текселях
    for el in raw['elements']:
        a, b = el['from'], el['to']
        origin = [float(a[0]), float(a[1]), float(a[2])]
        size = [float(b[i]) - float(a[i]) for i in range(3)]
        cube = {'origin': origin, 'size': size}
        faces = {}
        for f in FACES:
            spec = (el.get('faces') or {}).get(f)
            if not spec or 'uv' not in spec:
                continue
            u1, v1, u2, v2 = [float(x) for x in spec['uv']]
            faces[f] = {'uv': [u1 / k * tw, v1 / k * th],
                        'uv_size': [(u2 - u1) / k * tw, (v2 - v1) / k * th]}
        if faces:
            cube['uv'] = faces
        else:
            cube['uv'] = [0, 0]
        rot = el.get('rotation')
        if isinstance(rot, dict) and rot.get('angle'):
            axis = {'x': 0, 'y': 1, 'z': 2}.get(rot.get('axis', 'y'), 1)
            triple = [0.0, 0.0, 0.0]
            triple[axis] = float(rot['angle'])
            cube['rotation'] = triple
            cube['pivot'] = [float(x) for x in rot.get('origin', [8, 8, 8])]
        cubes.append(cube)
    return [{'name': 'item', 'pivot': [0, 0, 0], 'cubes': cubes}]


def _rows_of_opaque(img):
    """Слитные отрезки непрозрачных пикселей по строкам: (строка, с, по)."""
    w, h = img.size
    px = img.load()
    out = []
    for y in range(h):
        run = None
        for x in range(w):
            solid = px[x, y][3] > 0
            if solid and run is None:
                run = x
            elif not solid and run is not None:
                out.append((y, run, x))
                run = None
        if run is not None:
            out.append((y, run, w))
    return out


def _layers_to_bones(png_path, thickness=1.0):
    """Плоский предмет -> пластина по силуэту, как её строит клиент.

    Каждый слитный отрезок непрозрачных пикселей строки становится коробкой
    толщиной в один тексель. Лицо и изнанка берут свой кусок текстуры,
    торцы — крайний тексель отрезка: ровно так выглядит меч в руке.
    """
    from PIL import Image
    img = Image.open(png_path).convert('RGBA')
    w, h = img.size
    if h > w and h % w == 0:            # анимированная текстура: берём кадр 1
        img = img.crop((0, 0, w, w))
        h = w
    runs = _rows_of_opaque(img)
    if not runs:
        raise ValueError('в текстуре %s нет ни одного непрозрачного пикселя'
                         % os.path.basename(png_path))

    sx, sy = 16.0 / w, 16.0 / h        # предмет всегда 16x16 единиц
    z0 = 8.0 - thickness / 2.0
    cubes = []
    for (row, c0, c1) in runs:
        x0 = c0 * sx
        wid = (c1 - c0) * sx
        y0 = (h - row - 1) * sy
        cubes.append({
            'origin': [x0, y0, z0],
            'size': [wid, sy, thickness],
            'uv': {
                'south': {'uv': [c0, row], 'uv_size': [c1 - c0, 1]},
                'north': {'uv': [c1, row], 'uv_size': [c0 - c1, 1]},
                'west':  {'uv': [c0, row], 'uv_size': [1, 1]},
                'east':  {'uv': [c1 - 1, row], 'uv_size': [1, 1]},
                'up':    {'uv': [c0, row], 'uv_size': [c1 - c0, 1]},
                'down':  {'uv': [c0, row], 'uv_size': [c1 - c0, 1]},
            }})
    return [{'name': 'item', 'pivot': [0, 0, 0], 'cubes': cubes}], img.size


def to_bedrock(path, raw, tex_roots=()):
    """Перевести java-модель в геометрию Bedrock.

    Возвращает (geo, путь к текстуре, пояснение). Пояснение печатают в
    паспорт: смотрящий обязан видеть, что модель ПОСТРОЕНА, а не прочитана.
    """
    kind = classify(raw)
    png = find_texture(path, raw, tex_roots)
    ident = 'geometry.' + os.path.basename(path).replace('.json', '')

    if kind == 'java_elements':
        tw = th = 16
        if png:
            from PIL import Image
            tw, th = Image.open(png).size
        bones = _elements_to_bones(raw, tw, th)
        note = ('java-модель ресурспака: %d элементов переведены в коробки'
                % len(raw['elements']))
    elif kind == 'java_layers':
        if not png:
            raise ValueError(
                'плоский предмет ссылается на текстуру %r, а файла нет.\n'
                '   Укажите, где искать: --tex-root ПАПКА'
                % ((raw.get('textures') or {}).get('layer0'),))
        bones, (tw, th) = _layers_to_bones(png)
        note = ('плоский предмет: геометрии в файле НЕТ, пластина построена '
                'по силуэту текстуры — %d коробок'
                % len(bones[0]['cubes']))
    else:
        raise ValueError('это не java-модель')

    geo = {'format_version': '1.12.0', 'minecraft:geometry': [{
        'description': {'identifier': ident,
                        'texture_width': tw, 'texture_height': th,
                        'visible_bounds_width': 2, 'visible_bounds_height': 2,
                        'visible_bounds_offset': [0, 0, 0]},
        'bones': bones}]}
    return geo, png, note


def load_any(path, tex_roots=()):
    """Прочитать модель любого из трёх форматов.

    Возвращает (geo, png или None, пояснение или None).
    """
    with open(path, encoding='utf-8-sig') as f:
        raw = json.load(f)
    kind = classify(raw)
    if kind == 'bedrock':
        return raw, None, None
    if kind is None:
        raise ValueError('не похоже ни на Bedrock, ни на java-модель')
    return to_bedrock(path, raw, tex_roots)
