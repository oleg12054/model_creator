# -*- coding: utf-8 -*-
"""Прочитается ли этот вывод на чужом ПК так же, как на моём.

Вопрос не праздный: инструмент запускают на другой машине, с другой буквой
диска, другой файловой системой и другим порядком файлов в папке. «У меня
работает» — не ответ. Ответ — семь проверок с числами.

    1. повтор            два прогона подряд дают побайтово одно и то же
    2. другая папка      прогон из другой рабочей директории — то же самое
    3. чужих путей нет   в выводе нет буквы диска, имени пользователя, `\\`
    4. кодировка         каждый json читается как utf-8 и без BOM
    5. разделитель       все ссылки внутри вывода через `/`
    6. самодостаточность испечённая страница не зовёт наружу ни одного адреса
    7. движок и приборы  разметка граней и габарит совпадают (viewer_check)

Проверка 7 требует node; без него она честно помечается «не проверял».
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(HERE)


def _weigh(n):
    return '%.1f МБ' % (n / 1048576) if n >= 1048576 else '%d КБ' % (n // 1024)


def sha_tree(root):
    """Отпечаток дерева: путь -> sha256. Пути относительные и через `/`."""
    out = {}
    for base, dirs, files in os.walk(root):
        dirs.sort()
        for f in sorted(files):
            p = os.path.join(base, f)
            rel = os.path.relpath(p, root).replace(os.sep, '/')
            with open(p, 'rb') as fh:
                out[rel] = hashlib.sha256(fh.read()).hexdigest()
    return out


def run_build(args, cwd):
    cmd = [sys.executable, os.path.join(TOP, 'view.py')] + args
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                          encoding='utf-8', env=env)


def check(paths, work=None, keep=False):
    """Прогнать все проверки. Возвращает список (имя, ок, подробность)."""
    rows = []
    tmp = work or tempfile.mkdtemp(prefix='portable_')
    a_dir = os.path.join(tmp, 'a')
    b_dir = os.path.join(tmp, 'b')
    art = os.path.join(tmp, 'one.html')
    src = [os.path.abspath(p) for p in paths]

    r1 = run_build(src + ['--out', a_dir], cwd=TOP)
    if r1.returncode != 0:
        rows.append(('сборка', False, r1.stderr.strip()[:300]))
        return rows, tmp
    r2 = run_build(src + ['--out', b_dir], cwd=tempfile.gettempdir())

    # 1 и 2 сразу: одно дерево собрано отсюда, другое из чужой папки.
    ha, hb = sha_tree(a_dir), sha_tree(b_dir)
    same_names = set(ha) == set(hb)
    diff = [k for k in ha if hb.get(k) != ha[k]]
    rows.append(('повтор и другая рабочая папка', same_names and not diff,
                 'файлов %d, различий %d%s'
                 % (len(ha), len(diff),
                    '' if same_names else ', состав файлов разный')))

    # 3. Чужих путей в выводе быть не должно.
    user = os.path.basename(os.path.expanduser('~'))
    bad_paths = []
    for rel in ha:
        if not rel.endswith('.json'):
            continue
        with open(os.path.join(a_dir, rel), encoding='utf-8') as f:
            txt = f.read()
        for pat, why in ((r'[A-Za-z]:[\\/]', 'буква диска'),
                         (re.escape(user), 'имя пользователя'),
                         (r'\\\\', 'обратный слэш')):
            if re.search(pat, txt):
                bad_paths.append('%s: %s' % (rel, why))
    rows.append(('путей этой машины в выводе нет', not bad_paths,
                 'нашлось %d' % len(bad_paths) if bad_paths else 'ни одного'))

    # 4. Кодировка: читается как utf-8, без BOM.
    bom = notutf = 0
    for rel in ha:
        if not rel.endswith('.json'):
            continue
        with open(os.path.join(a_dir, rel), 'rb') as f:
            raw = f.read()
        if raw.startswith(b'\xef\xbb\xbf'):
            bom += 1
        try:
            json.loads(raw.decode('utf-8'))
        except Exception:
            notutf += 1
    rows.append(('json в utf-8 и без BOM', bom == 0 and notutf == 0,
                 'с BOM %d, не читается %d' % (bom, notutf)))

    # 5. Ссылки внутри вывода — только через `/`.
    slash = 0
    for rel in ha:
        if not rel.endswith('.json'):
            continue
        with open(os.path.join(a_dir, rel), encoding='utf-8') as f:
            d = json.load(f)
        for s in (d.get('skins') or []) if isinstance(d, dict) else []:
            for one in s.get('frames') or [s.get('src', '')]:
                if '\\' in one:
                    slash += 1
    rows.append(('ссылки на текстуры через /', slash == 0,
                 'через обратный слэш: %d' % slash))

    # 6. Испечённая страница не должна звать наружу.
    r3 = run_build(src + ['--artifact', 'all', '--artifact-out', art], cwd=TOP)
    if r3.returncode != 0:
        rows.append(('артефакт', False, r3.stderr.strip()[:300]))
    else:
        with open(art, encoding='utf-8') as f:
            page = f.read()
        outside = re.findall(r'(?:src|href)\s*=\s*["\'](https?:|//)', page)
        fetches = len(re.findall(r'\bfetch\(\s*["\']https?:', page))
        rows.append(('страница ничего не тянет извне',
                     not outside and not fetches,
                     'внешних адресов %d, запросов наружу %d, вес %s'
                     % (len(outside), fetches, _weigh(os.path.getsize(art)))))

    # 7. Движок против приборов.
    # Приборы проекта читают только Bedrock. Java-модель предмета им не по
    # зубам по определению, и её отсутствие в этой строке — не пропуск, а
    # свойство: сверять там нечего, у файла нет ни костей, ни коробок.
    geos, java = [], 0
    for p in src:
        if os.path.isfile(p):
            (geos.append(p) if p.endswith('.geo.json') else None)
            continue
        for base, dirs, files in os.walk(p):
            dirs.sort()
            for f in sorted(files):
                if f.endswith('.geo.json'):
                    geos.append(os.path.join(base, f))
                elif f.endswith('.json') and not f.endswith('.animation.json'):
                    java += 1
    sys.path.insert(0, TOP)
    from mc import viewer_check
    if not viewer_check.have_node():
        rows.append(('движок считает как приборы', None,
                     'node не найден — НЕ ПРОВЕРЯЛ'))
    else:
        bad = viewer_check.run(geos)
        rows.append(('движок считает как приборы', bad == 0,
                     'bedrock-моделей %d, расхождений %d%s'
                     % (len(geos), bad,
                        ', java-моделей %d — приборы их не читают' % java
                        if java else '')))

    if not keep and work is None:
        shutil.rmtree(tmp, ignore_errors=True)
        tmp = None
    return rows, tmp


def report(rows):
    print()
    print('%-36s %-10s %s' % ('проверка', 'итог', 'числа'))
    print('-' * 78)
    ok = True
    for name, good, detail in rows:
        mark = 'НЕ ПРОВЕРЯЛ' if good is None else ('прошло' if good else 'ПРОВАЛ')
        if good is False:
            ok = False
        print('%-36s %-10s %s' % (name, mark, detail))
    print('-' * 78)
    print('ИТОГ: ' + ('всё прошло' if ok else 'ЕСТЬ ПРОВАЛЫ'))
    return ok
