// Smooth 3D road structures around you, rendered on the GPU by a Mapbox custom WebGL layer.
//
//   * meshes are built once, off the UI thread (mesh-worker.js): flyover decks with vertical curves, parapets,
//     undersides, round piers and lane markings; underpass retaining walls; translucent tunnel roofs; junctions
//     merged into one surface. Navigation strips (route lane by level, allowed lanes, chevrons) the same way.
//   * the ground is flat: the map shades hills, but does not raise them, so nothing can sink into or float above it.
//   * only the structures in view are drawn (per-structure ranges, culled against the map's bounds every frame).
// Vertices are metres from Roads.origin (float32 keeps millimetres there); the model matrix is float64.
const Mesh3D = (() => {
  const worker = new Worker('mesh-worker.js');
  let gl = null, prog = null, vao = null, L = {}, O = null, U = 1, structs = [], strips = [];
  const grp = () => ({job: 0, mesh: null, buf: null, upload: false});
  const G = {s: grp(), n: grp()};

  function request(kind) {
    const g = G[kind], items = kind === 's' ? near() : strips; g.job++;
    if (!items.length) { g.mesh = null; g.upload = true; kick(); return; }
    worker.postMessage({kind, id: g.job, items, col: Roads.colours(), W: Roads.W, decks: kind === 's' ? DK : undefined, o: [Roads.origin.lat, Roads.origin.lon],
      near: map.ready ? [map.getCenter().lat, map.getCenter().lng] : null});
  }
  // only what is close is built: 500 m either side of the next kilometres of the route, or 3 km around the middle of the map
  let decks = [], DK = [], at = null;
  const spot = () => { if (Nav.active) return [Nav.route, Math.floor(Nav.cur() / 2000)]; const c = map.getCenter(); return [null, Math.round(c.lat / .012) + ',' + Math.round(c.lng / .012)]; };
  function near() {
    at = spot(); let inA;
    if (Nav.active) {
      const cell = new Set(), ck = (la, lo) => Math.floor(la / .0045) * 100000 + Math.floor(lo / .0054), s0 = Nav.cur();
      for (let s = Math.max(0, s0 - 1000); s <= Math.min(Nav.total, s0 + 9000); s += 200) { const p = Nav.pointAt(s); for (let a = -1; a <= 1; a++) for (let b = -1; b <= 1; b++) cell.add(ck(p[0] + a * .0045, p[1] + b * .0054)); }
      inA = (la, lo) => cell.has(ck(la, lo));
    } else { const c = map.getCenter(), R = .027; inA = (la, lo) => Math.abs(la - c.lat) < R && Math.abs(lo - c.lng) < R * 1.2; }
    DK = decks.filter(d => d[0].some((v, i) => i % 6 === 0 && inA(v[0], v[1])));
    return structs.filter(x => x.c.some((p, i) => i % 4 === 0 && inA(p[0], p[1])));
  }
  setInterval(() => { if (!structs.length || !map.ready) return; const n = spot(); if (!at || n[0] !== at[0] || n[1] !== at[1]) request('s'); }, 1000);
  const waiting = new Map(); let gid = 1e6;
  worker.onmessage = e => {
    if (e.data.kind === 'd') { const f = waiting.get(e.data.id); waiting.delete(e.data.id); if (f) f(e.data.h); return; }
    const d = e.data, g = G[d.kind]; if (d.id !== g.job || d.part === 'near' && g.mesh && g.mesh.id === d.id) return;   // stale
    if (d.kind === 's' && d.part === 'all') setTimeout(() => Mesh3D.onStructs.forEach(f => f()), 0);
    g.mesh = d; g.upload = true; Mesh3D.stats = Object.assign(Mesh3D.stats || {}, {[d.kind]: d.stats}); kick();
  };

  function mul(a, b) { const r = new Float64Array(16); for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) { let s = 0; for (let k = 0; k < 4; k++) s += a[k * 4 + j] * b[i * 4 + k]; r[i * 4 + j] = s; } return r; }
  const VS = `attribute vec3 p; attribute vec3 nrm; attribute vec4 c;
    uniform mat4 m; uniform vec3 sun; uniform float amb; uniform float lat0; uniform vec2 ctr; varying vec4 vc; varying vec3 wp;
    void main() {
      wp = p;
      // Mapbox scales heights by the latitude of each point; correct ours from the origin's scale
      float zf = cos(lat0) / cos(lat0 - p.y / 6371008.8);
      // positions relative to the view centre (ctr): small numbers, so no float32 cancellation on the GPU (Safari / Metal
      // flattened everything onto one line with one far-away origin)
      gl_Position = m * vec4(p.xy - ctr, p.z * zf, 1.0);
      vec3 n = normalize(nrm); float d = max(dot(n, sun), 0.0); float sky = .5 + .5 * n.z;
      vec3 lit = c.rgb * (amb * (.75 + .25 * sky) + (1.0 - amb) * d);
      // flat road tops are drawn in exactly the asphalt colour of the roads on the ground, so a deck meeting a road
      // reads as one surface; walls and slopes keep their shading
      vc = vec4(mix(lit, c.rgb, smoothstep(.97, .995, n.z)), c.a); }`;
  // whatever passes above the car nearby (a flyover you drive under) goes see-through,
  // so the road and the route ahead stay visible. pass 0 draws the solid parts, pass 1 the see-through ones.
  const FS = `precision highp float; varying vec4 vc; varying vec3 wp; uniform vec4 eye; uniform float fpass;
    void main() {
      float f = (eye.w > .5 && wp.z > eye.z + 4.0 && distance(wp.xy, eye.xy) < 50.0) ? 1.0 : 0.0;   // a deck passing over the car (clearance height), close by
      if (fpass < .5) { if (f > .5) discard; gl_FragColor = vc; }
      else { if (f < .5) discard; gl_FragColor = vec4(vc.rgb, vc.a * .12); } }`;

  function upload(gx, g) {
    if (!g.buf) g.buf = gx.createBuffer();
    if (g.upload) {
      const m = g.mesh, all = new Uint8Array(m ? (m.O.n + m.T.n) * 20 : 0);
      if (m) { all.set(new Uint8Array(m.O.buf), 0); all.set(new Uint8Array(m.T.buf), m.O.n * 20); m.O.buf = m.T.buf = null; }   // GPU holds it now
      gx.bindBuffer(gx.ARRAY_BUFFER, g.buf); gx.bufferData(gx.ARRAY_BUFFER, all, gx.STATIC_DRAW);
      g.upload = false;
    }
  }
  function bind(gx, g) {
    gx.bindBuffer(gx.ARRAY_BUFFER, g.buf);
    gx.enableVertexAttribArray(L.p); gx.vertexAttribPointer(L.p, 3, gx.FLOAT, false, 20, 0);
    gx.enableVertexAttribArray(L.nrm); gx.vertexAttribPointer(L.nrm, 3, gx.BYTE, true, 20, 12);
    gx.enableVertexAttribArray(L.c); gx.vertexAttribPointer(L.c, 4, gx.UNSIGNED_BYTE, true, 20, 16);
  }
  // draw ranges of the structures whose box meets the view (adjacent ranges merged into one call)
  function ranges(g, pass, box) {
    const m = g.mesh; if (!m) return [];
    const base = pass === 'T' ? m.O.n : 0;
    if (!m.chunks) return pass === 'O' ? [[0, m.O.n]] : [[base, m.T.n]];
    const out = [], a = pass === 'O' ? 0 : 2;
    for (const c of m.chunks) {
      if (c[a + 1] === c[a] || box && (c[6] < box[0] || c[4] > box[2] || c[7] < box[1] || c[5] > box[3])) continue;
      const s = base + c[a], n = c[a + 1] - c[a], last = out[out.length - 1];
      if (last && last[0] + last[1] === s) last[1] += n; else out.push([s, n]);
    }
    return out;
  }
  function viewBox() {
    try {
      const b = map.ml.getBounds(), pts = [[b.getWest(), b.getNorth()], [b.getEast(), b.getSouth()]].map(([lo, la]) => {
        const c = mapboxgl.MercatorCoordinate.fromLngLat([lo, la], 0); return [(c.x - O.x) / U, (c.y - O.y) / U]; });
      // tilted views reach the horizon: past ~7 km from the centre the fog hides structures, so they aren't drawn
      const c = mapboxgl.MercatorCoordinate.fromLngLat(map.ml.getCenter(), 0), cx = (c.x - O.x) / U, cy = (c.y - O.y) / U, R = 7000;
      return [Math.max(cx - R, Math.min(pts[0][0], pts[1][0]) - 200), Math.max(cy - R, Math.min(pts[0][1], pts[1][1]) - 200),
        Math.min(cx + R, Math.max(pts[0][0], pts[1][0]) + 200), Math.min(cy + R, Math.max(pts[0][1], pts[1][1]) + 200)];
    } catch { return null; }
  }

  function layer() {
    return {id: 'rd-mesh', type: 'custom', renderingMode: '3d',
      onAdd(m, gx) {
        gl = gx; const sh = (t, src) => { const s = gx.createShader(t); gx.shaderSource(s, src); gx.compileShader(s); return s; };
        prog = gx.createProgram(); gx.attachShader(prog, sh(gx.VERTEX_SHADER, VS)); gx.attachShader(prog, sh(gx.FRAGMENT_SHADER, FS)); gx.linkProgram(prog);
        ['p', 'nrm', 'c'].forEach(k => L[k] = gx.getAttribLocation(prog, k));
        ['m', 'sun', 'amb', 'lat0', 'eye', 'fpass', 'ctr'].forEach(k => L[k] = gx.getUniformLocation(prog, k));
        // own vertex-array object: never touch the attribute state of whatever VAO Mapbox has bound
        vao = gx.createVertexArray ? gx.createVertexArray() : null;
        home();
        for (const g of Object.values(G)) { g.buf = null; g.mesh = null; }   // rebuilt below (new context / colours)
        request('s'); request('n');   // colours follow the theme
      },
      onRemove(m, gx) { if (vao) gx.deleteVertexArray(vao); for (const g of Object.values(G)) if (g.buf) { gx.deleteBuffer(g.buf); g.buf = null; }
        gx.deleteProgram(prog); gl = null; vao = null; },
      render(gx, matrix) {
        const live = Object.values(G).filter(g => g.mesh && g.mesh.O.n + g.mesh.T.n);
        if (!live.length) return;
        if (vao) gx.bindVertexArray(vao);
        live.forEach(g => upload(gx, g));
        const cc = mapboxgl.MercatorCoordinate.fromLngLat(map.ml.getCenter(), 0), cx = Math.round((cc.x - O.x) / U), cy = Math.round((cc.y - O.y) / U);
        const M = mul(matrix, [U, 0, 0, 0, 0, U, 0, 0, 0, 0, U, 0, O.x + cx * U, O.y + cy * U, 0, 1]);
        const sun = map.constructor.sun ? map.constructor.sun() : {az: 180, alt: 50}, r = Math.PI / 180, alt = Math.max(12, sun.alt);
        gx.useProgram(prog);
        gx.uniformMatrix4fv(L.m, false, new Float32Array(M)); gx.uniform2f(L.ctr, cx, cy);
        gx.uniform3f(L.sun, Math.sin(sun.az * r) * Math.cos(alt * r), -Math.cos(sun.az * r) * Math.cos(alt * r), Math.sin(alt * r));
        gx.uniform1f(L.amb, sun.alt > 0 && !map.dark ? .58 : .75);
        gx.uniform1f(L.lat0, Roads.origin.lat * r);
        gx.enable(gx.DEPTH_TEST); gx.depthFunc(gx.LEQUAL); gx.disable(gx.CULL_FACE);
        const box = viewBox();
        const E = Mesh3D.eye && O ? mapboxgl.MercatorCoordinate.fromLngLat([Mesh3D.eye.lon, Mesh3D.eye.lat], 0) : null;
        gx.uniform4f(L.eye, E ? (E.x - O.x) / U : 0, E ? (E.y - O.y) / U : 0, E ? Mesh3D.eye.z : 0, E ? 1 : 0);
        gx.uniform1f(L.fpass, 0);
        gx.depthMask(true); gx.disable(gx.BLEND);
        const eyeOn = on => gx.uniform4f(L.eye, E ? (E.x - O.x) / U : 0, E ? (E.y - O.y) / U : 0, E ? Mesh3D.eye.z : 0, E && on ? 1 : 0);
        // route strips win the depth test against the deck they lie on, 8 cm below
        const bias = on => { if (on) { gx.enable(gx.POLYGON_OFFSET_FILL); gx.polygonOffset(-1, -24); } else gx.disable(gx.POLYGON_OFFSET_FILL); };
        for (const g of live) { eyeOn(g === G.s); bias(g === G.n); bind(gx, g); for (const [s, n] of ranges(g, 'O', box)) gx.drawArrays(gx.TRIANGLES, s, n); }
        bias(false);
        gx.enable(gx.BLEND); gx.blendFuncSeparate(gx.SRC_ALPHA, gx.ONE_MINUS_SRC_ALPHA, gx.ONE, gx.ONE_MINUS_SRC_ALPHA); gx.depthMask(false);
        for (const g of live) { eyeOn(g === G.s); bias(g === G.n); bind(gx, g); for (const [s, n] of ranges(g, 'T', box)) gx.drawArrays(gx.TRIANGLES, s, n); }
        bias(false);
        if (E && G.s.mesh) { gx.uniform1f(L.fpass, 1); eyeOn(true);   // the see-through deck parts last, over everything solid
          bind(gx, G.s); for (const pass of ['O', 'T']) for (const [s, n] of ranges(G.s, pass, box)) gx.drawArrays(gx.TRIANGLES, s, n); }
        gx.depthMask(true);
        if (vao) gx.bindVertexArray(null);
        else ['p', 'nrm', 'c'].forEach(k => gx.disableVertexAttribArray(L[k]));
      }};
  }
  const home = () => { O = mapboxgl.MercatorCoordinate.fromLngLat([Roads.origin.lon, Roads.origin.lat], 0); U = O.meterInMercatorCoordinateUnits(); };
  const kick = () => { if (map.ready) map.ml.triggerRepaint(); };
  return {layer, state: () => ({job: G.s.job, part: G.s.mesh && G.s.mesh.part, structs: structs.length, gl: !!gl}),
    setStructs(s, d) { structs = s; decks = d; request('s'); },
    // the origin moved: what is on the GPU no longer fits
    moved() { if (gl) home(); for (const g of Object.values(G)) { g.mesh = null; g.upload = true; } request('n'); },
    // the deck surface height as built under route points [lat, lon, z] (z: the server's profile)
    deckProfile(pts) { return new Promise(res => { const id = ++gid; waiting.set(id, res); worker.postMessage({kind: 'd', id, items: pts, o: [Roads.origin.lat, Roads.origin.lon]}); }); },
    onStructs: [], eye: null,
    setNav(list) { strips = (list || []).filter(x => x.pts && x.pts.length > 1); request('n'); }};
})();
