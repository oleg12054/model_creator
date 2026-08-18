# -*- coding: utf-8 -*-
"""Три образца для приёмки: меч, существо, игрок со скином.

Три РАЗНЫХ формата, а не три файла одного вида. Если инструмент открывает
все три без ошибок — он читает то, что людям обычно приносят:

    меч      java-модель предмета: геометрии в файле НЕТ ВООБЩЕ,
             только ссылка на картинку; объём строит клиент
    существо Bedrock с костями, зеркальной лапой, плоским плавником
             и анимацией на формулах
    игрок    Bedrock по раскладке скина 64x64: голова, куртка поверх,
             руки и ноги отдельными кусками текстуры

Файлы делаются здесь, а не берутся из чужой игры: инструмент должен
проверяться на том, что можно положить рядом с ним.
"""

import json
import os

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'acceptance')


def w(path, obj):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def geo(ident, bones, tw, th):
    return {'format_version': '1.12.0', 'minecraft:geometry': [{
        'description': {'identifier': 'geometry.' + ident,
                        'texture_width': tw, 'texture_height': th,
                        'visible_bounds_width': 3, 'visible_bounds_height': 4,
                        'visible_bounds_offset': [0, 1, 0]},
        'bones': bones}]}


# ----------------------------------------------------------------- 1. меч

def sword():
    d = os.path.join(OUT, 'sword')
    os.makedirs(d, exist_ok=True)
    # Ровно то, что лежит в настоящем ресурспаке: родитель и один слой.
    w(os.path.join(d, 'wooden_sword.json'),
      {'parent': 'item/handheld',
       'textures': {'layer0': 'acceptance:item/wooden_sword'}})

    im = Image.new('RGBA', (16, 16), (0, 0, 0, 0))
    blade, edge = (198, 202, 209, 255), (233, 236, 240, 255)
    guard, grip, knob = (120, 92, 54, 255), (86, 62, 38, 255), (166, 128, 66, 255)
    for i in range(9):                       # клинок по диагонали
        x, y = 4 + i, 11 - i
        im.putpixel((x, y), blade)
        if y - 1 >= 0:
            im.putpixel((x, y - 1), edge)
    for x, y in ((3, 11), (4, 12), (2, 12), (3, 13)):   # гарда
        im.putpixel((x, y), guard)
    for i in range(3):                       # рукоять
        im.putpixel((2 - 0, 13 + i) if 13 + i < 16 else (2, 15), grip)
    im.putpixel((1, 14), knob)
    im.save(os.path.join(d, 'wooden_sword.png'))
    return d


# ------------------------------------------------------------- 2. существо

CREATURE = [
    {'name': 'root', 'pivot': [0, 0, 0]},
    {'name': 'body', 'parent': 'root', 'pivot': [0, 8, 0],
     'cubes': [{'origin': [-4, 6, -6], 'size': [8, 6, 12], 'uv': [0, 0]}]},
    {'name': 'head', 'parent': 'body', 'pivot': [0, 11, -6],
     'cubes': [{'origin': [-3, 8, -12], 'size': [6, 6, 6], 'uv': [0, 18]}]},
    {'name': 'fin', 'parent': 'body', 'pivot': [0, 12, 0],       # плоская карта
     'cubes': [{'origin': [0, 12, -3], 'size': [0, 5, 8], 'uv': [30, 18]}]},
    {'name': 'leg_right', 'parent': 'body', 'pivot': [-3, 6, -3],
     'cubes': [{'origin': [-4, 0, -4], 'size': [3, 6, 3], 'uv': [0, 30]}]},
    {'name': 'leg_left', 'parent': 'body', 'pivot': [3, 6, -3],   # зеркальная
     'cubes': [{'origin': [1, 0, -4], 'size': [3, 6, 3], 'uv': [0, 30],
                'mirror': True}]},
    {'name': 'tail', 'parent': 'body', 'pivot': [0, 9, 6],
     'cubes': [{'origin': [-1, 8, 6], 'size': [2, 2, 7], 'uv': [24, 30]}]},
]

CREATURE_ANIM = {'format_version': '1.8.0', 'animations': {
    'animation.critter.ground_idle': {'loop': True, 'bones': {
        'body': {'position': [0, 'math.sin(q.anim_time*90*2)*0.3', 0]},
        'head': {'rotation': ['math.sin(q.anim_time*90*1.5)*4', 0, 0]},
        'tail': {'rotation': [0, 'math.sin(q.anim_time*90*3)*14', 0]},
        'fin': {'rotation': [0, 0, 'math.sin(q.anim_time*90*4)*6']}}},
    'animation.critter.ground_walk': {'loop': True, 'animation_length': 1.0,
                                      'bones': {
        'leg_right': {'rotation': ['math.sin(q.anim_time*360)*35', 0, 0]},
        'leg_left': {'rotation': ['math.sin(q.anim_time*360+180)*35', 0, 0]},
        'tail': {'rotation': [0, 'math.sin(q.anim_time*720)*20', 0]}}},
    'animation.critter.faint': {'animation_length': 1.5, 'bones': {
        'body': {'rotation': {'0.0': [0, 0, 0], '1.0': [0, 0, -80],
                              '1.5': [0, 0, -90]}}}}}}


def creature():
    d = os.path.join(OUT, 'critter')
    os.makedirs(d, exist_ok=True)
    w(os.path.join(d, 'critter.geo.json'), geo('critter', CREATURE, 64, 64))
    w(os.path.join(d, 'critter.animation.json'), CREATURE_ANIM)

    def paint(path, base, belly, mark):
        im = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
        for y in range(64):
            for x in range(64):
                im.putpixel((x, y), base if (x // 8 + y // 8) % 2 else belly)
        for x in range(2, 10):            # несимметричная метка: видно зеркало
            im.putpixel((x, 33), mark)
        im.save(path)

    paint(os.path.join(d, 'critter.png'),
          (92, 128, 96, 255), (120, 156, 120, 255), (220, 60, 60, 255))
    paint(os.path.join(d, 'critter_shiny.png'),
          (150, 120, 40, 255), (188, 160, 70, 255), (60, 60, 220, 255))
    return d


# ---------------------------------------------------------------- 3. игрок

PLAYER = [
    {'name': 'root', 'pivot': [0, 0, 0]},
    {'name': 'body', 'parent': 'root', 'pivot': [0, 24, 0],
     'cubes': [{'origin': [-4, 12, -2], 'size': [8, 12, 4], 'uv': [16, 16]},
               {'origin': [-4, 12, -2], 'size': [8, 12, 4], 'uv': [16, 32],
                'inflate': 0.25}]},
    {'name': 'head', 'parent': 'body', 'pivot': [0, 24, 0],
     'cubes': [{'origin': [-4, 24, -4], 'size': [8, 8, 8], 'uv': [0, 0]},
               {'origin': [-4, 24, -4], 'size': [8, 8, 8], 'uv': [32, 0],
                'inflate': 0.5}]},
    {'name': 'arm_right', 'parent': 'body', 'pivot': [-5, 22, 0],
     'cubes': [{'origin': [-8, 12, -2], 'size': [4, 12, 4], 'uv': [40, 16]},
               {'origin': [-8, 12, -2], 'size': [4, 12, 4], 'uv': [40, 32],
                'inflate': 0.25}]},
    {'name': 'arm_left', 'parent': 'body', 'pivot': [5, 22, 0],
     'cubes': [{'origin': [4, 12, -2], 'size': [4, 12, 4], 'uv': [32, 48]},
               {'origin': [4, 12, -2], 'size': [4, 12, 4], 'uv': [48, 48],
                'inflate': 0.25}]},
    {'name': 'leg_right', 'parent': 'root', 'pivot': [-2, 12, 0],
     'cubes': [{'origin': [-4, 0, -2], 'size': [4, 12, 4], 'uv': [0, 16]},
               {'origin': [-4, 0, -2], 'size': [4, 12, 4], 'uv': [0, 32],
                'inflate': 0.25}]},
    {'name': 'leg_left', 'parent': 'root', 'pivot': [2, 12, 0],
     'cubes': [{'origin': [0, 0, -2], 'size': [4, 12, 4], 'uv': [16, 48]},
               {'origin': [0, 0, -2], 'size': [4, 12, 4], 'uv': [0, 48],
                'inflate': 0.25}]},
]

PLAYER_ANIM = {'format_version': '1.8.0', 'animations': {
    'animation.player.walk': {'loop': True, 'animation_length': 1.0, 'bones': {
        'arm_right': {'rotation': ['math.sin(q.anim_time*360)*40', 0, 0]},
        'arm_left': {'rotation': ['math.sin(q.anim_time*360+180)*40', 0, 0]},
        'leg_right': {'rotation': ['math.sin(q.anim_time*360+180)*40', 0, 0]},
        'leg_left': {'rotation': ['math.sin(q.anim_time*360)*40', 0, 0]}}},
    'animation.player.idle': {'loop': True, 'bones': {
        'head': {'rotation': [0, 'math.sin(q.anim_time*90)*8', 0]},
        'body': {'position': [0, 'math.sin(q.anim_time*90*2)*0.15', 0]}}}}}

SKIN = {                       # раскладка скина 64x64: куда что кладётся
    'head':      (0, 0, 8, 8, 8),
    'hat':       (32, 0, 8, 8, 8),
    'body':      (16, 16, 8, 12, 4),
    'jacket':    (16, 32, 8, 12, 4),
    'arm_right': (40, 16, 4, 12, 4),
    'sleeve_r':  (40, 32, 4, 12, 4),
    'arm_left':  (32, 48, 4, 12, 4),
    'sleeve_l':  (48, 48, 4, 12, 4),
    'leg_right': (0, 16, 4, 12, 4),
    'pant_r':    (0, 32, 4, 12, 4),
    'leg_left':  (16, 48, 4, 12, 4),
    'pant_l':    (0, 48, 4, 12, 4),
}


def player():
    d = os.path.join(OUT, 'player')
    os.makedirs(d, exist_ok=True)
    w(os.path.join(d, 'player.geo.json'), geo('player', PLAYER, 64, 64))
    w(os.path.join(d, 'player.animation.json'), PLAYER_ANIM)

    skin = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
    colour = {
        'head': (222, 180, 140, 255), 'hat': (60, 60, 70, 200),
        'body': (74, 108, 168, 255), 'jacket': (58, 86, 136, 200),
        'arm_right': (222, 180, 140, 255), 'sleeve_r': (74, 108, 168, 200),
        'arm_left': (222, 180, 140, 255), 'sleeve_l': (74, 108, 168, 200),
        'leg_right': (60, 62, 96, 255), 'pant_r': (48, 50, 80, 200),
        'leg_left': (60, 62, 96, 255), 'pant_l': (48, 50, 80, 200),
    }
    for part, (u, v, wid, hei, dep) in SKIN.items():
        c = colour[part]
        # развёртка коробки: ширина 2*(глубина+ширина), высота глубина+высота
        for y in range(v, v + dep + hei):
            for x in range(u, u + 2 * (dep + wid)):
                if x < 64 and y < 64:
                    skin.putpixel((x, y), c)
    # лицо: глаза несимметричны нарочно, чтобы зеркало было видно сразу
    for x, y in ((9, 4), (10, 4), (13, 4), (14, 4)):
        skin.putpixel((x, y), (255, 255, 255, 255))
    skin.putpixel((10, 4), (40, 60, 160, 255))
    skin.putpixel((13, 4), (40, 60, 160, 255))
    for x in range(10, 14):
        skin.putpixel((x, 6), (150, 80, 80, 255))
    skin.save(os.path.join(d, 'player.png'))
    return d


def main():
    os.makedirs(OUT, exist_ok=True)
    made = [sword(), creature(), player()]
    print('образцы приёмки в %s' % OUT)
    for d in made:
        print('   %-10s %s' % (os.path.basename(d),
                               ', '.join(sorted(os.listdir(d)))))


if __name__ == '__main__':
    main()
