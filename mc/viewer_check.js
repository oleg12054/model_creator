/* Что движок просмотрщика считает на самом деле.
 *
 * Берём из страницы ТОЛЬКО математику (всё до раздела WebGL) и прогоняем её
 * по списку моделей. Печатаем то, что можно сверить с mc/mcmodel.py:
 * разметку граней в текселях и габарит в позе покоя.
 *
 *     node mc/viewer_check.js список.json > ответ.json
 *
 * Список — массив путей к .geo.json.
 */
const fs = require('fs');
const path = require('path');

const HERE = __dirname;
const page = fs.readFileSync(path.join(HERE, 'viewer_page.html'), 'utf8');
const js = page.match(/<script>([\s\S]*)<\/script>/)[1];
const cut = js.indexOf('/* ---------- WebGL ---------- */');
if (cut < 0) {
  console.error('в странице не нашёлся раздел WebGL — движок изменился');
  process.exit(3);
}
const math = js.slice(0, cut);

const S = {};
new Function('exp', 'window', 'document', math + `
  exp.cubeRects = cubeRects;
  exp.buildMesh = buildMesh;
  exp.opt = opt;
  exp.setM = m => { M = m; };
`)(S, {}, {});

// Приборы проекта меряют без пол-оборота и без карты сокрытия.
S.opt.yaw = false;
S.opt.useHide = false;

const list = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const out = {};
for (const p of list) {
  let geo;
  try {
    geo = JSON.parse(fs.readFileSync(p, 'utf8'));
  } catch (e) {
    out[p] = { err: String(e.message || e) };
    continue;
  }
  const g = geo['minecraft:geometry'][0];
  const bones = g.bones || [];
  const byName = {};
  bones.forEach(b => byName[b.name] = b);
  const d = g.description || {};
  S.setM({
    key: p, geo, anim: null, bones, byName, hide: {},
    TW: d.texture_width || 64, TH: d.texture_height || 64,
    ident: d.identifier || p,
  });

  const rects = [];
  for (const b of bones) for (const c of (b.cubes || [])) {
    const r = S.cubeRects(c);
    const row = {};
    for (const f of Object.keys(r)) row[f] = r[f].map(v => Math.round(v * 1e4) / 1e4);
    rects.push(row);
  }
  const mesh = S.buildMesh({});
  out[p] = {
    rects,
    lo: mesh.lo.map(v => Math.round(v * 1e4) / 1e4),
    hi: mesh.hi.map(v => Math.round(v * 1e4) / 1e4),
  };
}
process.stdout.write(JSON.stringify(out));
