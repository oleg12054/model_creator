# -*- coding: utf-8 -*-
"""Самопроверка просмотрщика: считает ли он то же, что mc/mcmodel.py.

Просмотрщик рисует не тем кодом, которым меряют остальные приборы: страница
на JavaScript, приборы на питоне. Две реализации одного правила расходятся
молча — и уже расходились. Поэтому инвариант проверяется командой, а не
верой:

    разметка граней   cubeRects()  против  assign_faces()
    габарит покоя     buildMesh()  против  bounds(flatten())

Оба должны совпасть до сотых на КАЖДОМ кубе корпуса, который дали.
Нужен node в PATH; без него честно говорим, что не проверяли.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def have_node():
    return shutil.which('node') is not None


def engine_side(paths):
    """Что насчитал движок страницы."""
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False,
                                     encoding='utf-8') as f:
        json.dump(list(paths), f)
        listfile = f.name
    try:
        res = subprocess.run(
            ['node', os.path.join(HERE, 'viewer_check.js'), listfile],
            capture_output=True, text=True, encoding='utf-8')
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or 'node вышел с ошибкой')
        return json.loads(res.stdout)
    finally:
        os.unlink(listfile)


def python_side(paths):
    """Что насчитали приборы проекта."""
    sys.path.insert(0, os.path.dirname(HERE))
    from mc.mcmodel import Model, Element, assign_faces, flatten, bounds
    out = {}
    for p in paths:
        model = Model(p)
        rects = []
        for cube in model.cubes():
            lo, hi = cube.box()
            el = Element(cube, lo, hi)
            assign_faces(el, model)
            rects.append({f: [round(v, 4) for v in r]
                          for f, r in el.faces.items()})
        lo, hi = bounds(flatten(model, yaw180=False, exact=True))
        out[p] = {'rects': rects,
                  'lo': [round(v, 4) for v in lo],
                  'hi': [round(v, 4) for v in hi]}
    return out


def run(paths, tol=0.01):
    """Сверить и напечатать. Возвращает число расхождений."""
    paths = [os.path.abspath(p) for p in paths]
    if not have_node():
        print('node не найден — разметку и габарит движка НЕ ПРОВЕРЯЛ.')
        print('Поставьте node, чтобы самопроверка работала.')
        return -1

    mine = engine_side(paths)
    theirs = python_side(paths)

    cubes = faces = models = 0
    bad = []
    for p in paths:
        a, b = mine.get(p), theirs.get(p)
        if not a or 'err' in a:
            bad.append('%s: движок не прочитал (%s)'
                       % (os.path.basename(p), (a or {}).get('err')))
            continue
        models += 1
        if len(a['rects']) != len(b['rects']):
            bad.append('%s: коробок %d против %d'
                       % (os.path.basename(p), len(a['rects']), len(b['rects'])))
            continue
        for i, (ra, rb) in enumerate(zip(a['rects'], b['rects'])):
            cubes += 1
            for f, want in rb.items():
                faces += 1
                got = ra.get(f)
                if got is None:
                    bad.append('%s коробка %d грань %s: у движка её нет'
                               % (os.path.basename(p), i, f))
                    continue
                if any(abs(x - y) > tol for x, y in zip(want, got)):
                    bad.append('%s коробка %d грань %s: прибор %s движок %s'
                               % (os.path.basename(p), i, f, want, got))
        for k in range(3):
            if abs(a['lo'][k] - b['lo'][k]) > tol or abs(a['hi'][k] - b['hi'][k]) > tol:
                bad.append('%s: габарит по оси %d — прибор [%.2f,%.2f] движок [%.2f,%.2f]'
                           % (os.path.basename(p), k, b['lo'][k], b['hi'][k],
                              a['lo'][k], a['hi'][k]))
                break

    print('моделей сверено: %d, коробок: %d, граней: %d' % (models, cubes, faces))
    print('расхождений: %d' % len(bad))
    for line in bad[:15]:
        print('   ' + line)
    if len(bad) > 15:
        print('   ... и ещё %d' % (len(bad) - 15))
    return len(bad)
