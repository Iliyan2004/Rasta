// The road world around you, from our own road graph (the one routing uses), so that the road surface, the lane markings, the
// route line and the car share one geometry. The country is split into areas (see tools/prepare.py); the few around the
// car, or around the middle of the map, are loaded here and handed on:
//   roads and lane markings   drawn below, in true metres (a lane is 3.3 m wide), from zoom 15
//   flyovers and underpasses  Mesh3D (mesh3d.js)
//   signals, lamps, booths    Street3D (street3d.js)
const Roads = (() => {
  const W = 3.3, ZIN = 14.6, ZON = 15.2, KMAX = 8;                       // KMAX: the widest road has 8 lanes across
  const MW = v => ['interpolate', ['exponential', 2], ['zoom'], 12, ['*', v, map.pxm(12)], 22, ['*', v, map.pxm(22)], 24, ['*', v, map.pxm(24)]];
  const fade = (a, b) => ['interpolate', ['linear'], ['zoom'], ZIN, a, ZON, b];
  const LAYERS = ['rd-kerb', 'rd-surf', ...Array.from({length: KMAX - 1}, (_, k) => 'rd-dash' + (k + 1)), 'rd-mesh', 'st-3d', 'lm-3d'];
  const M = 111320, cosl = la => Math.cos(la * Math.PI / 180), EMPTY = {type: 'FeatureCollection', features: []};
  // every 3D mesh is in metres from this point; it moves along when you are more than 40 km from it, which keeps the GPU's numbers exact
  const origin = {lat: 33.69, lon: 73.05};

  function colours() {
    const C = Style.colours(map.dark); return {surf: C.surf, minor: C.surf, kerb: C.surfEdge, mark: C.mark, concrete: C.concrete, sunk: C.sunk};
  }

  // ---------------------------------------------------------------- one area -> map features
  const seglen = (a, b) => Math.hypot((b[0] - a[0]) * M, (b[1] - a[1]) * M * cosl(a[0]));
  // cut t0 metres off the start and t1 off the end of a polyline (lane markings stop at junctions)
  function trim(c, t0, t1) {
    const cut = (c, t) => { let acc = 0; for (let i = 1; i < c.length; i++) { const s = seglen(c[i - 1], c[i]);
      if (acc + s >= t) { const f = (t - acc) / s; return [[c[i - 1][0] + f * (c[i][0] - c[i - 1][0]), c[i - 1][1] + f * (c[i][1] - c[i - 1][1])], ...c.slice(i)]; } acc += s; } return null; };
    let r = t0 ? cut(c, t0) : c; if (r && t1) { r = cut(r.slice().reverse(), t1); r = r && r.reverse(); } return r;
  }
  // the stretches of a polyline whose height stays at ground level (<= 0.3 m), cut exactly where it crosses 0.3 m
  function groundParts(c, z) {
    const out = []; let cur = [];
    const at = (i, t) => [c[i][0] + (c[i + 1][0] - c[i][0]) * t, c[i][1] + (c[i + 1][1] - c[i][1]) * t];
    for (let i = 0; i < c.length; i++) {
      if (z[i] <= .3) cur.push(c[i]);
      if (i === c.length - 1) break;
      const a = z[i] <= .3, b = z[i + 1] <= .3;
      if (a !== b) { const t = (.3 - z[i]) / (z[i + 1] - z[i]), p = at(i, t);
        if (a) { cur.push(p); if (cur.length > 1) out.push(cur); cur = []; } else cur = [p]; }
    }
    if (cur.length > 1) out.push(cur);
    return out.filter(p => p.length > 1 && seglen(p[0], p[p.length - 1]) > .5);
  }
  // a road below ground: the stretches deeper than 30 cm are painted darker, and under the roads that cross them
  function depthParts(c, z) {
    if (!z || Math.min(...z) > -.3) return [[c, 0]];
    const out = []; let was = -1;
    for (let i = 1; i < c.length; i++) { const d = Math.min(z[i - 1], z[i]) < -.3 ? 1 : 0; if (d !== was) { out.push([[c[i - 1]], d]); was = d; } out[out.length - 1][0].push(c[i]); }
    return out;
  }
  // Maps store a bend as a few straight pieces. Drawn wide that looks like a folded strip, so each bend is drawn as a curve through the
  // same points. A road runs on smoothly into the one that continues it; real corners (over 55 degrees) and raised roads stay as they are.
  function rounded(rows) {
    const D = (a, b) => { const x = (b[1] - a[1]) * cosl(a[0]) * M, y = (b[0] - a[0]) * M, l = Math.hypot(x, y) || 1e-6; return [x / l, y / l, l]; };
    const key = p => p[0].toFixed(6) + ',' + p[1].toFixed(6), ends = new Map(), dot = (a, b) => a[0] * b[0] + a[1] * b[1], SOFT = Math.cos(55 * Math.PI / 180);
    rows.forEach(([c], r) => { const n = c.length; if (n > 1) for (const [p, d, e] of [[c[0], D(c[1], c[0]), 0], [c[n - 1], D(c[n - 2], c[n - 1]), 1]]) (ends.get(key(p)) || ends.set(key(p), []).get(key(p))).push({r, e, d}); });
    const best = (me, all) => { let b = null, s = SOFT; for (const o of all) { const t = -dot(me.d, o.d); if (o !== me && t > s) { s = t; b = o; } } return b; };
    const beyond = rows.map(() => [null, null]);                          // direction and length of the road that carries on, seen from this one
    for (const all of ends.values()) for (const me of all) { const o = best(me, all); if (o && best(o, all) === me) beyond[me.r][me.e] = o.d; }
    // the direction at a point between two pieces leans towards the longer one, so a long straight stays straight
    const lean = (a, b) => { const x = a[0] * a[2] + b[0] * b[2], y = a[1] * a[2] + b[1] * b[2], l = Math.hypot(x, y) || 1; return [x / l, y / l]; };
    return rows.map((row, r) => {
      const c = row[0], n = c.length; if (n < 2 || row[6]) return row;
      const d = []; for (let i = 1; i < n; i++) d.push(D(c[i - 1], c[i]));
      const flip = q => q && [-q[0], -q[1], q[2]], pre = beyond[r][0], post = flip(beyond[r][1]);
      const tan = []; for (let i = 0; i < n; i++) { const a = i ? d[i - 1] : pre, b = i < n - 1 ? d[i] : post; tan.push(a && b && dot(a, b) > SOFT ? lean(a, b) : null); }
      const out = [c[0]]; let bent = false;
      for (let i = 0; i < n - 1; i++) {
        const [x, y, l] = d[i], k = cosl(c[i][0]) * M, side = t => t ? x * t[1] - y * t[0] : 0; let a = side(tan[i]), b = side(tan[i + 1]);      // how far each end turns away from the straight line
        const m = Math.max(Math.abs(a), Math.abs(b));
        if (l > 4 && m > .04) { const q = Math.min(1, 6 / (l * m)); a *= q; b *= q; const N = Math.min(8, Math.max(2, Math.ceil(l * m / 1.2)));      // never more than about 1.5 m off
          for (let j = 1; j < N; j++) { const u = j / N, h = l * (u * (1 - u) * (1 - u) * a - u * u * (1 - u) * b), s = u * l; out.push([c[i][0] + (y * s + x * h) / M, c[i][1] + (x * s - y * h) / k]); } bent = true; }
        out.push(c[i + 1]);
      }
      return bent ? [out, ...row.slice(1)] : row;
    });
  }
  // On a bigger road that runs straight on past smaller side roads, the lane lines run on too, as on the real road
  function through(rows) {
    const ends = new Map(), key = p => p[0] + ',' + p[1];
    const way = (c, end) => { const p = end ? c[c.length - 1] : c[0], q = end ? c[c.length - 2] : c[1], x = (q[1] - p[1]) * cosl(p[0]), y = q[0] - p[0], l = Math.hypot(x, y) || 1; return [x / l, y / l]; };
    rows.forEach((r, i) => [0, 1].forEach(e => { const k = key(e ? r[0][r[0].length - 1] : r[0][0]), l = ends.get(k), v = {i, e, cls: r[3], d: way(r[0], e)}; l ? l.push(v) : ends.set(k, [v]); }));
    const out = rows.map(r => r.slice());
    for (const l of ends.values()) { if (l.length < 3) continue;
      const top = Math.min(...l.map(v => v.cls)), main = l.filter(v => v.cls === top); if (main.length !== 2) continue;
      if (main[0].d[0] * main[1].d[0] + main[0].d[1] * main[1].d[1] < -.94) main.forEach(v => out[v.i][4 + v.e] = 0); }
    return out;
  }
  // lane lines are one feature per road: each line layer finds its place from the road's own lane count, on the GPU
  function features(rows) {
    const ln = c => ({type: 'LineString', coordinates: c.map(p => [p[1], p[0]])}), roads = [], marks = [], structs = [];
    for (const [c, N, two, cls, t0, t1, z, covered] of rounded(through(rows))) {
      const zmax = z ? Math.max(...z) : 0, zmin = z ? Math.min(...z) : 0, lanes = two ? 2 * N : N;
      if (zmax > .3 || zmin < -.3) structs.push({c, N, two, cls, z, covered, sunk: zmin < -.3 && zmax <= .3});
      // of a partly raised road, only the parts at ground level are drawn here
      for (const piece of zmax > .3 ? groundParts(c, z) : [c]) {
        for (const [part, deep] of piece === c ? depthParts(c, z) : [[piece, 0]]) roads.push({type: 'Feature', geometry: ln(part), properties: {w: lanes * W + .5, deep, tol: cls > 4 ? 1.6 : .7}});
        if (cls > 4 && N < 2) continue;                                   // small residential streets are unmarked, like the real ones
        const m = trim(piece, piece[0] === c[0] ? t0 : 0, piece[piece.length - 1] === c[c.length - 1] ? t1 : 0); if (!m || m.length < 2) continue;
        marks.push({type: 'Feature', geometry: ln(m), properties: {c: lanes / 2, k: lanes}});
      }
    }
    return {roads: together(roads), marks: together(marks), structs};
  }
  // Roads that look the same and lie in the same square of about 500 m become one feature with many lines. It looks the same, and the map
  // then has a few hundred things to remember instead of ten thousand.
  function together(list) {
    const by = new Map();
    for (const f of list) { const c = f.geometry.coordinates, k = Object.values(f.properties).join() + '/' + Math.floor(c[0][0] * 200) + '/' + Math.floor(c[0][1] * 200), g = by.get(k); g ? g.push(c) : by.set(k, [f.properties, c]); }
    return [...by.values()].map(([properties, ...coordinates]) => ({type: 'Feature', geometry: {type: 'MultiLineString', coordinates}, properties}));
  }

  // ---------------------------------------------------------------- which areas are loaded
  const areas = new Map(); let busy = false, last = null, whole = false;                 // id -> {roads, marks, structs, decks, furniture}
  function focus() {
    if (Nav.active) { const s = Nav.cur(); return [me, Nav.pointAt(Math.min(Nav.total, s + 2500))]; }
    if (map.getZoom() < 14 || !map.ready) return null;
    const c = map.getCenter(); return [[c.lat, c.lng]];
  }
  async function update() {
    const at = focus(); if (busy || !at) return;
    if (last && at.every(p => last.some(q => seglen(p, q) < 400))) return;
    busy = true;
    try {
      const want = new Set(); let full = true;
      for (const p of at) for (const a of await API(`scenery?at=${p[0].toFixed(5)},${p[1].toFixed(5)}&r=1500`)) a.drawn ? want.add(a.id) : full = false;
      whole = full && want.size > 0; base();
      const add = [...want].filter(i => !areas.has(i)).slice(0, 5), drop = [...areas.keys()].filter(i => !want.has(i));
      for (const i of add) { const d = await fetch(MAPS + 'scenery/' + i).then(r => r.json()); areas.set(i, Object.assign(features(d.roads), {decks: d.decks, furniture: d.furniture})); }
      if (areas.size > 3) drop.slice(0, areas.size - 3).forEach(i => areas.delete(i));     // the oldest ones go first: every area kept takes memory in the map, too
      const moved = seglen(at[0], [origin.lat, origin.lon]) > 40000;
      if (moved) { origin.lat = +at[0][0].toFixed(3); origin.lon = +at[0][1].toFixed(3); Mesh3D.moved(); Street3D.moved(); }
      last = at; if (add.length || moved) show();
    } catch (e) { last = at; console.warn('scenery', e); } finally { busy = false; }
  }
  const all = k => [...areas.values()].flatMap(a => a[k]);
  function draw() {
    if (!map.ready || !map.ml.getSource('rd')) return;
    map.ml.getSource('rd').setData({type: 'FeatureCollection', features: all('roads')}); map.ml.getSource('rdm').setData({type: 'FeatureCollection', features: all('marks')});
  }
  function show() {
    draw(); seen.clear(); lots = job = null; soon(); Mesh3D.setStructs(all('structs'), all('decks'));
    const F = {}; for (const a of areas.values()) for (const [k, v] of Object.entries(a.furniture)) F[k] = (F[k] || []).concat(v);
    Street3D.setData(F);
  }
  setInterval(update, 1000);

  // ---------------------------------------------------------------- buildings that stand on a road
  // Buildings and roads come from different surveys, so some buildings reach over the kerb. Those are left out. The search takes at most
  // 3 ms of a frame, so that it never holds up the drive.
  const CELL = 24, seen = new Set(); let lots = null, job = null, again = false;             // lots: the roads by square, made anew only when the roads change
  const cell = (x, y) => Math.floor(x / CELL) * 65536 + Math.floor(y / CELL), here = (la, lo) => [(lo - origin.lon) * M * cosl(origin.lat), (la - origin.lat) * M];
  function addLots(roads) {
    for (const f of roads) for (const c of f.geometry.coordinates) { const h = f.properties.w / 2 - f.properties.tol; let a = here(c[0][1], c[0][0]);
      if (h > 0) for (let i = 1; i < c.length; i++) { const b = here(c[i][1], c[i][0]), s = [a[0], a[1], b[0] - a[0], b[1] - a[1], h];
        for (let x = Math.floor((Math.min(a[0], b[0]) - h) / CELL); x <= Math.floor((Math.max(a[0], b[0]) + h) / CELL); x++) for (let y = Math.floor((Math.min(a[1], b[1]) - h) / CELL); y <= Math.floor((Math.max(a[1], b[1]) + h) / CELL); y++) {
          const k = x * 65536 + y, l = lots.get(k); l ? l.push(s) : lots.set(k, [s]); }
        a = b; } }
  }
  function onRoad(x, y) {
    for (const [ax, ay, dx, dy, h] of lots.get(cell(x, y)) || []) { const t = Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy || 1))), ex = x - ax - t * dx, ey = y - ay - t * dy; if (ex * ex + ey * ey < h * h) return true; }
    return false;
  }
  const blocks = ring => { let a = here(ring[0][1], ring[0][0]);
    for (let i = 1; i < ring.length; i++) { const b = here(ring[i][1], ring[i][0]), n = Math.min(40, Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / 5)); for (let k = 0; k < n; k++) if (onRoad(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n)) return true; a = b; }
    return false; };
  function* clear() {
    if (!lots) { lots = new Map(); for (const a of areas.values()) for (let i = 0; i < a.roads.length; i += 2) { addLots(a.roads.slice(i, i + 2)); yield; } }
    const ml = map.ml; if (!ml.getLayer('bld')) return;
    const all = ml.querySourceFeatures('houses', {sourceLayer: 'building'}); yield;
    for (const f of all) { if (f.id == null) continue; const z = f.tile ? f.tile.z : '', k = f.id; if (seen.has(k + '/' + z)) continue; seen.add(k + '/' + z);
      const g = f.geometry; if ((g.type === 'Polygon' ? [g.coordinates] : g.coordinates).some(p => blocks(p[0]))) ml.setFeatureState({source: 'houses', sourceLayer: 'building', id: k}, {off: true}); yield; }
  }
  function work() {
    if (!job) return;
    const t = performance.now(); try { while (performance.now() - t < 3) if (job.next().done) { job = null; if (again) { again = false; sweep(); } return; } } catch (e) { job = null; return console.warn('buildings', e); }
    requestAnimationFrame(work);
  }
  function sweep() { if (job) { again = true; return; } if (!areas.size || !map.ready || map.getZoom() < 14.8) return; job = clear(); requestAnimationFrame(work); }
  let due = 0; const soon = () => { clearTimeout(due); due = setTimeout(sweep, 700); };

  // ---------------------------------------------------------------- map layers
  function install(ml) {
    LAYERS.forEach(id => ml.getLayer(id) && ml.removeLayer(id));         // done again when the theme changes
    const before = map.groups.length ? map.groups[0].gid + '-l' : map.firstSym, col = colours(), B = ml.getLayer(before) ? before : undefined;
    for (const id of ['rd', 'rdm']) if (!ml.getSource(id)) ml.addSource(id, {type: 'geojson', data: EMPTY, tolerance: .2, maxzoom: 16, buffer: 32});
    const L = (id, source, filter, paint, layout = {}) => ml.addLayer({id, type: 'line', source, filter, minzoom: ZIN, layout: Object.assign({'line-cap': 'butt', 'line-join': 'round'}, layout), paint: Object.assign({'line-emissive-strength': 1}, paint)}, id === 'rd-kerb' && ml.getLayer('road-path') ? 'road-path' : B);
    L('rd-kerb', 'rd', ['all'], {'line-color': col.kerb, 'line-width': MW(['+', ['get', 'w'], 1.2]), 'line-opacity': fade(0, map.kind === 'satellite' ? 0 : 1)}, {'line-cap': 'round'});
    // one asphalt colour for every road, the 3D decks included: where roads meet they read as one surface
    L('rd-surf', 'rd', ['all'], {'line-color': ['case', ['==', ['get', 'deep'], 1], col.sunk, col.surf], 'line-width': MW(['get', 'w']), 'line-opacity': fade(0, map.kind === 'satellite' ? .35 : 1)}, {'line-cap': 'round', 'line-sort-key': ['-', 0, ['get', 'deep']]});
    const off = k => MW(['*', ['-', k, ['get', 'c']], W]), mark = (id, k, o, filter = ['all'], dash) => L(id, 'rdm', filter,
      Object.assign({'line-color': col.mark, 'line-width': MW(.15), 'line-offset': off(k), 'line-opacity': fade(0, o)}, dash && {'line-dasharray': dash}));
    for (let k = 1; k < KMAX; k++) mark('rd-dash' + k, k, .9, ['>', ['get', 'k'], k], [20, 40]);
    const top = map.firstSym && ml.getLayer(map.firstSym) ? map.firstSym : undefined;
    ml.addLayer(Mesh3D.layer(), top); ml.addLayer(Street3D.layer(), top); ml.addLayer(Landmarks.layer(), top); map.lift3D();
    // the base map's flat bridge shapes would float under our decks
    ml.getStyle().layers.forEach(l => { if (/bridge/.test(l.id) && l.type === 'fill') try { ml.setPaintProperty(l.id, 'fill-opacity', fade(1, 0)); } catch { } });
    base(); draw();
  }
  // the base map's roads always stay underneath, so that no road is ever missing. Only its flat copies of bridges step aside where our 3D ones stand
  function base() {
    if (map.ready) map.ml.getStyle().layers.forEach(l => {
      if (l.type !== 'line' || !/^bridge-/.test(l.id) || /path/.test(l.id)) return;
      try { map.ml.setPaintProperty(l.id, 'line-opacity', whole ? fade(1, 0) : 1); } catch { } });
  }
  map.onStyle(install); map.onStyle(ml => { seen.clear(); soon(); if (!ml._lots) { ml._lots = true; ml.on('sourcedata', e => { if (e.sourceId === 'houses' && e.tile) soon(); }); } });
  return {W, colours, origin, areas, update};
})();
