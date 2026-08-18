# -*- coding: utf-8 -*-
"""Приёмка: читается ли всё, что людям обычно приносят, и одинаково ли везде.

    python selftest.py

Ничего не спрашивает, ничего не портит, пишет во временную папку.
Выход 0 — всё прошло. Выход 1 — есть провал, он назван в таблице.

ЧТО ПРОВЕРЯЕТСЯ

Четыре образца ЧЕТЫРЁХ РАЗНЫХ родов (`examples/acceptance/`):

    ресурспак  java-модель предмета. Геометрии в файле НЕТ ВООБЩЕ — только
               ссылка на картинку; объём строится по силуэту непрозрачных
               пикселей, как это делает клиент игры
    мод        Bedrock с костями, зеркальной лапой, плоским плавником
               и анимациями на формулах — то, что грузит GeckoLib
    скин       раскладка скина игрока 64x64. НЕ частный случай мода:
               она одинакова в ванили, в fabric, в forge и в любой версии,
               поэтому род отдельный
    текстурка  просто png, без модели в каком бы то ни было виде —
               то, что приносят чаще всего

Плюс семь проверок переносимости (`mc/portable.py`): повтор, чужая рабочая
папка, отсутствие путей этой машины в выводе, кодировка, разделитель путей,
самодостаточность испечённой страницы и совпадение движка с приборами.

ЗАЧЕМ ИМЕННО ТАК

Меч проверяет, что инструмент не спотыкается о самый частый файл
ресурспака: там нет геометрии, и наивный читатель говорит «нет ключа
minecraft:geometry» — формально прав и бесполезен. Существо — что
зеркальная деталь и плоская карта не ломаются (на них уже ломалось:
162 модели корпуса из 231 красились зеркальной половиной неверно).
Скин — что раскладка 64x64 узнаётся и называется своим именем, а не
записывается в моды. Текстурка — что голый png тоже вход, а не ошибка.

Инструмент обязан не просто прочитать, а СКАЗАТЬ, что ему дали: строка
«что это» в паспорте модели. Чужой человек и чужой ИИ должны понимать,
с чем имеют дело, не разбирая json руками.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

FIXTURES = os.path.join(HERE, 'examples', 'acceptance')

# Что должно получиться. Числа не «примерно», а ровно эти: образцы
# порождаются скриптом и не меняются сами по себе.
EXPECT = {
    'ресурспак': {
        'file': 'sword/wooden_sword.json', 'arg': 'sword',
        'bones': 1, 'cubes': 15, 'clips': 0, 'skins': 1, 'tex': (16, 16),
        'kind': 'РЕСУРСПАК'},
    'мод': {
        'file': 'critter/critter.geo.json', 'arg': 'critter',
        'bones': 7, 'cubes': 6, 'clips': 3, 'skins': 2, 'tex': (64, 64),
        'kind': 'МОД'},
    'скин': {
        'file': 'player/player.geo.json', 'arg': 'player',
        'bones': 7, 'cubes': 12, 'clips': 2, 'skins': 1, 'tex': (64, 64),
        'kind': 'СКИН ИГРОКА'},
    'текстурка': {
        'file': 'sword/wooden_sword.png', 'arg': 'sword/wooden_sword.png',
        'bones': 1, 'cubes': 15, 'clips': 0, 'skins': 1, 'tex': (16, 16),
        'kind': 'ГОЛАЯ ТЕКСТУРА'},
}


def ensure_fixtures():
    need = [os.path.join(FIXTURES, v['file']) for v in EXPECT.values()]
    if all(os.path.exists(p) for p in need):
        return
    print('образцов нет — делаю заново')
    subprocess.check_call([sys.executable,
                           os.path.join(HERE, 'examples', 'make_acceptance.py')],
                          env=dict(os.environ, PYTHONIOENCODING='utf-8'))


def read_all(out):
    """Прогнать все образцы через просмотрщик и вернуть, что вышло."""
    args = [sys.executable, os.path.join(HERE, 'view.py')]
    for name, want in EXPECT.items():
        args.append(name + '=' + os.path.join(FIXTURES, want['arg']))
    args += ['--out', out]
    res = subprocess.run(args, capture_output=True, text=True, encoding='utf-8',
                         env=dict(os.environ, PYTHONIOENCODING='utf-8'))
    if res.returncode != 0:
        return None, (res.stderr or res.stdout).strip()
    got = {}
    for name in EXPECT:
        folder = os.path.join(out, name)
        if not os.path.isdir(folder):
            continue
        # У каждой модели своя директория, внутри model.json и её текстуры.
        for sub in sorted(os.listdir(folder)):
            one = os.path.join(folder, sub, 'model.json')
            if not os.path.isfile(one):
                continue
            with open(one, encoding='utf-8') as f:
                d = json.load(f)
            g = d['geo']['minecraft:geometry'][0]
            bones = g.get('bones', [])
            got[name] = {
                'kind': (d.get('kind') or '').strip(),
                'bones': len(bones),
                'cubes': sum(len(b.get('cubes', [])) for b in bones),
                'clips': len((d['anim'] or {}).get('animations', {})),
                'skins': len(d['skins']),
                'tex': (g['description']['texture_width'],
                        g['description']['texture_height']),
            }
    return got, None


def main():
    ensure_fixtures()
    tmp = tempfile.mkdtemp(prefix='selftest_')
    rows = []
    try:
        got, err = read_all(os.path.join(tmp, 'three'))
        if err:
            rows.append(('образцы читаются', False, err[:200]))
        else:
            for name, want in EXPECT.items():
                have = got.get(name)
                if not have:
                    rows.append((name, False, 'не прочитался вовсе'))
                    continue
                # род сверяем по началу строки: инструмент дописывает к нему
                # числа, и придираться к хвосту незачем
                diff = [k for k in ('bones', 'cubes', 'clips', 'skins', 'tex')
                        if have[k] != want[k]]
                if not have['kind'].startswith(want['kind']):
                    diff.insert(0, 'kind')
                detail = ('%s | кости %d, коробки %d, клипы %d, раскраски %d, '
                          'текстура %dx%d'
                          % (have['kind'], have['bones'], have['cubes'],
                             have['clips'], have['skins'],
                             have['tex'][0], have['tex'][1]))
                if diff:
                    detail += ' | разошлось: ' + ', '.join(
                        '%s %r против %r' % (k, have[k], want[k]) for k in diff)
                rows.append((name, not diff, detail))

        from mc import portable
        prows, _ = portable.check([FIXTURES], work=os.path.join(tmp, 'port'))
        rows += prows
        ok = portable.report(rows)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
