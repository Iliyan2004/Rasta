// Pakistan's landmarks, built by hand in 3D and true to scale, at their real places and headings. You steer by them, so they show
// from further away than ordinary buildings, and at night they are floodlit. No downloads: every one is a few hundred triangles made here.
// Model frame: metres, z up, +y points along the heading given in the list, +x to its right.
'use strict';
const Landmarks = (() => {
  const MINZ = 13.4, FAR = 9000;
  const WHITE = '#f3f1ea', MARBLE = '#e9e6dc', RED = '#b4593f', BRICK = '#c08457', GLASS = '#5d7fa6', GOLD = '#d9a93a', STONE = '#cbbfa6', GREY = '#aeb4be', TILE = '#2b8f9e', DARK = '#4a3f3a';
  const hex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));

  function Build() {
    const V = [];
    let T = p => p;                                                        // current placement (turn and shift)
    const tri = (a, b, c, col) => { a = T(a); b = T(b); c = T(c); const u = b.map((v, i) => v - a[i]), w = c.map((v, i) => v - a[i]);
      const n = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]], l = Math.hypot(...n) || 1, k = hex(col); for (const p of [a, b, c]) V.push([p, n.map(v => v / l), k]); };
    const quad = (a, b, c, d, col) => { tri(a, b, c, col); tri(a, c, d, col); };
    const B = {
      tri, quad,
      at(x, y, deg, f) { const was = T, s = Math.sin(deg * Math.PI / 180), c = Math.cos(deg * Math.PI / 180); T = p => was([x + p[0] * c + p[1] * s, y - p[0] * s + p[1] * c, p[2]]); f(B); T = was; return B; },
      // a frustum with K sides: radius r0 at z0, r1 at z1; turned so that K = 4 gives a box standing square (then r is half its width)
      prism(x, y, z0, z1, r0, r1, col, K = 12, cap = true) {
        const f = K === 4 ? Math.SQRT2 : 1, P = (r, k, z) => { const a = 2 * Math.PI * (k + .5) / K; return [x + r * f * Math.cos(a), y + r * f * Math.sin(a), z]; };
        for (let k = 0; k < K; k++) { quad(P(r0, k, z0), P(r0, k + 1, z0), P(r1, k + 1, z1), P(r1, k, z1), col); if (cap && r1) tri([x, y, z1], P(r1, k, z1), P(r1, k + 1, z1), col); } return B; },
      box(x0, y0, z0, x1, y1, z1, col) {
        const P = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]; P.forEach((p, i) => { const q = P[(i + 1) % 4]; quad([...p, z0], [...q, z0], [...q, z1], [...p, z1], col); }); quad([x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1], col); return B; },
      // a dome of radius r whose widest ring is at z; bulge > 1 gives the onion shape of Mughal domes
      dome(x, y, z, r, col, {tall = 1, bulge = 1, K = 16, spire = GOLD} = {}) {
        const N = 7, R = t => r * Math.cos(t * Math.PI / 2) ** .75 * (1 + (bulge - 1) * Math.sin(t * Math.PI)), Z = t => z + r * tall * Math.sin(t * Math.PI / 2) ** 1.05;
        for (let i = 0; i < N; i++) B.prism(x, y, Z(i / N), Z((i + 1) / N), R(i / N), i === N - 1 ? .01 : R((i + 1) / N), col, K, false);
        if (spire) B.prism(x, y, z + r * tall * .98, z + r * tall * 1.32, r * .05, .02, spire, 5, false); return B; },
      // a pointed arch, dark, a hand's breadth in front of a wall that looks towards -y
      arch(x, y, z, w, h, col = DARK) { const s = h * .62; quad([x - w / 2, y, z], [x + w / 2, y, z], [x + w / 2, y, z + s], [x - w / 2, y, z + s], col); tri([x - w / 2, y, z + s], [x + w / 2, y, z + s], [x, y, z + h], col); return B; },
      minaret(x, y, h, r, col, top = WHITE, K = 8) { B.prism(x, y, 0, h * .8, r, r * .72, col, K); for (const t of [.38, .8]) B.prism(x, y, h * t, h * t + r * .5, r * 1.25, r * 1.25, col, K);
        B.prism(x, y, h * .8 + r * .5, h * .9, r * .6, r * .6, col, K); return B.dome(x, y, h * .9, r * .82, top, {tall: 1.1, K: 8}); },
      out() { const buf = new ArrayBuffer(V.length * 20), f = new Float32Array(buf), b = new Int8Array(buf), u = new Uint8Array(buf); V.forEach(([p, n, c], i) => { f.set(p, i * 5); const k = i * 20; b[k + 12] = n[0] * 127; b[k + 13] = n[1] * 127; b[k + 14] = n[2] * 127; u.set([...c, 255], k + 16); }); return {buf, n: V.length}; },
    };
    return B;
  }

  // name, lat, lon, heading of +y, metres around it where the mapped buildings give way, model
  const LIST = [
    ['Faisal Mosque', 33.72972, 73.03733, 76, 44, b => {
      const H = 37.8, top = [0, 0, 40], C = [[-H, -H], [H, -H], [H, H], [-H, H]];
      b.box(-46, -46, 0, 46, 46, 1.6, MARBLE);
      C.forEach((c, i) => { const d = C[(i + 1) % 4], m = [(c[0] + d[0]) / 2, (c[1] + d[1]) / 2], ridge = [m[0] * .98, m[1] * .98, 23], a = [...c, 1.6], e = [...d, 1.6];
        b.tri(a, ridge, top, WHITE); b.tri(ridge, e, top, WHITE);                     // the folded concrete shell, like a Bedouin tent
        const k = .93, g = p => [p[0] * k, p[1] * k, p[2]]; b.tri(g(a), g(e), [ridge[0] * k, ridge[1] * k, 21.4], GLASS); });
      C.forEach(([x, y]) => { const s = 1.16; b.prism(x * s, y * s, 0, 66, 2.7, 2.7, WHITE, 4).prism(x * s, y * s, 66, 90, 2.7, .05, WHITE, 4).prism(x * s, y * s, 48, 50, 3.3, 3.3, GREY, 4); });
      b.prism(0, 0, 40, 46, .35, .1, GOLD, 5);
    }],
    ['Minar-e-Pakistan', 31.592509, 74.309485, 0, 34, b => {
      b.prism(0, 0, 0, 1.4, 32, 32, RED, 20).prism(0, 0, 1.4, 3, 22, 22, MARBLE, 5).prism(0, 0, 3, 5, 15, 15, WHITE, 10);
      for (let k = 0; k < 10; k++) b.at(0, 0, k * 36, q => { q.quad([-2.6, 6, 5], [2.6, 6, 5], [2.2, 10.5, 12], [-2.2, 10.5, 12], WHITE); q.tri([-2.2, 10.5, 12], [2.2, 10.5, 12], [0, 12.6, 17], WHITE); q.quad([-2.6, 6, 5], [-2.2, 10.5, 12], [0, 4, 13], [0, 4, 5], MARBLE); q.quad([2.6, 6, 5], [2.2, 10.5, 12], [0, 4, 13], [0, 4, 5], MARBLE); });
      b.prism(0, 0, 5, 55, 4.9, 2.9, WHITE, 10); for (const z of [22, 38, 52]) b.prism(0, 0, z, z + 1.2, 5 - z * .02, 5 - z * .02, GREY, 10);
      b.prism(0, 0, 55, 58.5, 2.3, 2.3, WHITE, 10).dome(0, 0, 58.5, 2.5, GREY, {K: 10});
    }],
    ['Badshahi Mosque', 31.588117, 74.310147, 282.5, 100, b => {
      const W = 85;                                                        // +y looks west, to Mecca: the prayer hall is at the far side
      b.box(-W, -W, 0, W, W, .8, '#c98a6c');
      b.box(-W, -W, 0, -W + 6, W, 7, RED).box(W - 6, -W, 0, W, W, 7, RED).box(-W, -W, 0, W, -W + 6, 7, RED);
      b.box(-10, -W - 6, 0, 10, -W + 9, 20, RED).arch(0, -W - 6.2, 0, 11, 16, DARK);
      for (const x of [-9, 9]) b.prism(x, -W - 5, 20, 24, 1.6, 1.6, WHITE, 8).dome(x, -W - 5, 24, 1.8, WHITE, {K: 8});
      b.box(-42, W - 28, 0, 42, W, 15, RED).box(-11, W - 31, 0, 11, W - 20, 23, RED).arch(0, W - 31.2, .8, 13, 18, WHITE).arch(0, W - 31.4, .8, 10, 14.5, DARK);
      for (const x of [-35, -27, -19, 19, 27, 35]) b.arch(x, W - 28.2, .8, 6.4, 11, WHITE).arch(x, W - 28.4, .8, 5, 9, DARK);
      for (const [x, r, z] of [[0, 10.5, 24], [-26, 8, 20], [26, 8, 20]]) b.prism(x, W - 13, 15, z, r * .86, r * .86, WHITE, 16).dome(x, W - 13, z, r * .93, WHITE, {tall: 1.15, bulge: 1.13});
      for (const x of [-42, 42]) for (const y of [W - 28, W]) b.minaret(x, y, 22, 1.7, RED);
      for (const x of [-W, W]) for (const y of [-W, W]) b.minaret(x, y, 54, 4.6, RED);
    }],
    ['Mazar-e-Quaid', 24.87485, 67.03933, 0, 60, b => {
      b.box(-45, -45, 0, 45, 45, 2, STONE).box(-37, -37, 2, 37, 37, 4, MARBLE);
      b.prism(0, 0, 4, 28, 26, 21, WHITE, 4).prism(0, 0, 28, 29.4, 22, 22, WHITE, 4);
      for (let k = 0; k < 4; k++) b.at(0, 0, k * 90, q => { const y0 = -26.1, y1 = -22.2; q.quad([-7, y0, 4], [7, y0, 4], [7, y1 - 1, 18], [-7, y1 - 1, 18], '#8a7a62'); q.tri([-7, y1 - 1, 18], [7, y1 - 1, 18], [0, y1, 25], '#8a7a62'); });
      b.dome(0, 0, 29.4, 20, WHITE, {tall: .85, K: 20});
    }],
    ['Pakistan Monument', 33.69340, 73.06832, 20, 34, b => {
      b.prism(0, 0, 0, 1.2, 28, 28, MARBLE, 5).prism(0, 0, 1.2, 2, 7, 7, '#3b3f48', 5);
      const petal = (deg, r, h, w, col) => b.at(0, 0, deg, q => { const N = 6, at = t => [r * (1 - .9 * t ** 1.9 + .05), h * Math.sin(t * Math.PI / 2) ** 1.1 + 1], half = t => w * (1 - t ** 2.2) + .3;
        for (let i = 0; i < N; i++) { const [y0, z0] = at(i / N), [y1, z1] = at((i + 1) / N), a = half(i / N), c = half((i + 1) / N), d = 1.7;
          for (const s of [-1, 1]) q.quad([0, y0 + d, z0], [s * a, y0, z0], [s * c, y1, z1], [0, y1 + d, z1], col); } });
      for (let k = 0; k < 4; k++) petal(45 + k * 90, 21, 24, 12, '#a5503c'); for (let k = 0; k < 3; k++) petal(k * 120, 13, 13, 6.5, '#bb6a50');
    }],
    ['The Centaurus', 33.70785, 73.04970, 0, 62, b => {
      b.at(16, 5, 328 - 90, q => q.box(-88, -38, 0, 88, 38, 24, '#e3e8f1').box(-60, -24, 24, 60, 24, 30, GLASS));
      for (const [x, y, w, n] of [[-49, -29, 55, 1], [0, 0, 55, 2], [44, 30, 52, 3]]) b.at(x, y, 331 - 90, q => { const a = w / 2, d = 11.3, z = 98, t = n % 2 ? 1 : -1;
        q.box(-a, -d, 0, a, d, z, GLASS); q.quad([-a, -d, z], [a, -d, z], [a, -d, z + (t > 0 ? 14 : 2)], [-a, -d, z + (t > 0 ? 2 : 14)], '#7d9cc0'); q.quad([-a, d, z], [a, d, z], [a, d, z + (t > 0 ? 14 : 2)], [-a, d, z + (t > 0 ? 2 : 14)], '#7d9cc0');
        q.quad([-a, -d, z + (t > 0 ? 2 : 14)], [a, -d, z + (t > 0 ? 14 : 2)], [a, d, z + (t > 0 ? 14 : 2)], [-a, d, z + (t > 0 ? 2 : 14)], WHITE);
        for (let k = 1; k < 14; k++) q.box(-a - .25, -d - .25, k * 7, a + .25, d + .25, k * 7 + .9, '#dfe7f1');
        for (const s of [-a, a]) q.quad([s, -d, z], [s, d, z], [s, d, z + ((s > 0) === (t > 0) ? 14 : 2)], [s, -d, z + ((s > 0) === (t > 0) ? 14 : 2)], '#7d9cc0'); });
    }],
    ['Bab-e-Khyber', 34.002505, 71.380014, 285, 14, b => {
      for (const x of [-15, 15]) { b.prism(x, 0, 0, 11, 4.6, 4, STONE, 12); for (let k = 0; k < 8; k++) b.at(x, 0, k * 45, q => q.box(-.8, 3.1, 11, .8, 4, 12.4, STONE)); }
      for (const x of [-9.5, 9.5]) b.box(x - 1.9, -1.5, 0, x + 1.9, 1.5, 10, STONE);
      const N = 8; for (let i = 0; i < N; i++) { const a = Math.PI * i / N, c = Math.PI * (i + 1) / N, P = t => [-7.6 * Math.cos(t), 4 + 4.6 * Math.sin(t)]; const [x0, z0] = P(a), [x1, z1] = P(c); for (const y of [-1.5, 1.5]) b.quad([x0, y, z0], [x1, y, z1], [x1, y, 10], [x0, y, 10], STONE); b.quad([x0, -1.5, z0], [x1, -1.5, z1], [x1, 1.5, z1], [x0, 1.5, z0], '#a89b80'); }
      b.box(-11.4, -1.5, 10, 11.4, 1.5, 10.8, MARBLE);
    }],
    ['Shah Rukn-e-Alam', 30.19910, 71.47166, 0, 18, b => {
      b.prism(0, 0, 0, 2, 19, 19, BRICK, 8).prism(0, 0, 2, 15, 14, 12.6, BRICK, 8).prism(0, 0, 15, 16, 13, 13, TILE, 8);
      for (let k = 0; k < 8; k++) { const a = 2 * Math.PI * (k + .5) / 8, x = 13.6 * Math.cos(a), y = 13.6 * Math.sin(a); b.prism(x, y, 0, 19, 1.7, 1, BRICK, 8).dome(x, y, 19, 1.1, WHITE, {K: 6, spire: null}); b.at(0, 0, k * 45, q => q.arch(0, -12.9, 2.2, 4.4, 9, TILE)); }
      b.prism(0, 0, 16, 23, 9.6, 9.3, BRICK, 8).prism(0, 0, 23, 24, 9.7, 9.7, TILE, 8).dome(0, 0, 24, 8.9, WHITE, {tall: 1.05});
    }],
    ['Wazir Khan Mosque', 31.583200, 74.323614, 270, 34, b => {
      const A = 26, L = 42; b.box(-A, -L, 0, A, L, .6, '#c98a6c').box(-A, -L, 0, -A + 4, L, 6, BRICK).box(A - 4, -L, 0, A, L, 6, BRICK).box(-A, -L, 0, A, -L + 5, 7, BRICK).box(-7, -L - 3, 0, 7, -L + 6, 13, BRICK).arch(0, -L - 3.2, 0, 7, 10, TILE);
      b.box(-A, L - 13, 0, A, L, 9, BRICK).box(-5.5, L - 14.5, 0, 5.5, L - 8, 13, BRICK).arch(0, L - 14.7, .6, 7, 11, TILE);
      for (const x of [-18, -9, 9, 18]) b.arch(x, L - 13.2, .6, 5, 6.5, TILE).dome(x, L - 6.5, 9, 4, STONE, {K: 12}); b.dome(0, L - 6.5, 10, 5.2, STONE);
      for (const x of [-A + 2, A - 2]) for (const y of [-L + 14, L - 14]) b.minaret(x, y, 33, 2.7, BRICK, STONE);
    }],
    ['Derawar Fort', 28.768007, 71.334261, 0, 90, b => {
      const W = 100, n = 10; for (let s = 0; s < 4; s++) b.at(0, 0, s * 90, q => { q.box(-W, W - 5, 0, W, W, 24, BRICK); for (let k = 0; k < n; k++) q.prism(-W + k * 2 * W / n, W, 0, 30, 8, 5.6, BRICK, 10).prism(-W + k * 2 * W / n, W, 30, 31, 6.2, 6.2, STONE, 10); });
    }],
    ['Clock Tower', 31.418177, 73.078847, 45, 12, b => {
      b.prism(0, 0, 0, 2, 8, 8, STONE, 8).prism(0, 0, 2, 11, 4.4, 4, RED, 4).prism(0, 0, 11, 12, 4.8, 4.8, STONE, 4).prism(0, 0, 12, 24, 3, 2.7, RED, 4).prism(0, 0, 24, 25, 3.4, 3.4, STONE, 4);
      for (let k = 0; k < 4; k++) b.at(0, 0, k * 90, q => { q.arch(0, -4.6, 2, 3.4, 7, WHITE); q.prism(0, -2.9, 19, 19.01, 0, 0, WHITE, 4, false); q.quad([-1.6, -2.95, 19], [1.6, -2.95, 19], [1.6, -2.95, 22.2], [-1.6, -2.95, 22.2], WHITE); });
      b.dome(0, 0, 25, 2.9, STONE, {tall: 1.2, K: 10});
    }],
    ['Bahria Icon', 24.811621, 67.028658, 47, 26, b => {
      b.box(-24, -25, 0, 24, 25, 45, MARBLE).box(-17, -15, 45, 17, 15, 230, GLASS).box(-13, -11, 230, 13, 11, 268, '#7d9cc0').prism(0, 0, 268, 300, 1.4, .3, GREY, 6);
      for (let k = 0; k < 24; k++) b.box(-17.3, -15.3, 50 + k * 7.6, 17.3, 15.3, 51 + k * 7.6, '#dfe7f1');
    }],
  ].map(([name, lat, lon, head, clear, make]) => ({name, lat, lon, head, clear, make}));

  const VS = `#version 300 es
    in vec3 p; in vec3 n; in vec4 c; uniform mat4 m; uniform vec2 rot; uniform vec3 sun; uniform float night; uniform float fade; out vec4 v;
    void main() {
      vec3 q = vec3(p.x * rot.x + p.y * rot.y, p.x * rot.y - p.y * rot.x, p.z);               // world: x east, y south
      vec3 k = vec3(n.x * rot.x + n.y * rot.y, n.x * rot.y - n.y * rot.x, n.z);
      gl_Position = m * vec4(q, 1.0); float d = abs(dot(normalize(k), sun)) * step(0.0, dot(normalize(k), sun)), up = .5 + .5 * k.z;
      vec3 day = c.rgb * (.60 + .14 * up + .34 * d), lit = c.rgb * mix(vec3(1.0, .82, .55), vec3(.42, .45, .62), clamp(p.z / 60.0, 0.0, 1.0)) * (.62 + .25 * (1.0 - up));
      v = vec4(mix(day, lit, night), 1.0) * fade; }`;
  const FS = `#version 300 es
    precision mediump float; in vec4 v; out vec4 o; void main() { o = v; }`;
  let prog = null, vao = null, U = {}, A = {}, near = [];
  const cosl = la => Math.cos(la * Math.PI / 180), dist = (a, la, lo) => Math.hypot((a.lat - la) * 111320, (a.lon - lo) * 111320 * cosl(la));
  // once a second: which ones are around, and which mapped buildings they replace
  function look() {
    if (!map.ready || map.kind === 'satellite') { near = []; return; }
    const c = map.getCenter(), was = near; near = map.getZoom() < MINZ ? [] : LIST.filter(a => dist(a, c.lat, c.lng) < FAR);
    Style.setGone(map.ml, near.filter(a => a.clear).map(a => [a.lat, a.lon, a.clear]));
    if (near.length !== was.length) map.ml.triggerRepaint();
  }
  setInterval(look, 1000);

  const mul = (a, b) => { const r = new Float64Array(16); for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) for (let k = 0; k < 4; k++) r[i * 4 + j] += a[k * 4 + j] * b[i * 4 + k]; return r; };
  const layer = () => ({id: 'lm-3d', type: 'custom', renderingMode: '3d',
    onAdd(m, gl) {
      const sh = (t, src) => { const s = gl.createShader(t); gl.shaderSource(s, src); gl.compileShader(s); if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) console.error('landmarks shader', gl.getShaderInfoLog(s)); return s; };
      prog = gl.createProgram(); gl.attachShader(prog, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, FS)); gl.linkProgram(prog);
      for (const k of ['p', 'n', 'c']) A[k] = gl.getAttribLocation(prog, k); for (const k of ['m', 'rot', 'sun', 'night', 'fade']) U[k] = gl.getUniformLocation(prog, k);
      vao = gl.createVertexArray(); LIST.forEach(a => a.gpu = null);
    },
    onRemove(m, gl) { LIST.forEach(a => { if (a.gpu) gl.deleteBuffer(a.gpu.b); a.gpu = null; }); if (vao) gl.deleteVertexArray(vao); vao = prog = null; },
    render(gl, matrix) {
      if (!prog || !near.length || map.getZoom() < MINZ) return;
      const s = map.constructor.sun(), r = Math.PI / 180, alt = Math.max(14, s.alt);
      gl.bindVertexArray(vao); gl.useProgram(prog); gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LEQUAL); gl.depthMask(true); gl.disable(gl.CULL_FACE); gl.disable(gl.BLEND);
      gl.uniform3f(U.sun, Math.sin(s.az * r) * Math.cos(alt * r), -Math.cos(s.az * r) * Math.cos(alt * r), Math.sin(alt * r)); gl.uniform1f(U.night, map.dark ? 1 : 0); gl.uniform1f(U.fade, 1);
      for (const a of near) {
        if (Nav.active && dist(a, me[0], me[1]) < a.clear + 70) continue;               // driving right beside it: it must not stand between you and the road
        if (!a.gpu) { const g = Build(); a.make(g); if (a.clear > 20) g.prism(0, 0, 0, .1, Math.min(a.clear * .8, 85), Math.min(a.clear * .8, 85), STONE, a.name === 'Badshahi Mosque' ? 4 : 16); const o = g.out(); a.gpu = {b: gl.createBuffer(), n: o.n}; gl.bindBuffer(gl.ARRAY_BUFFER, a.gpu.b); gl.bufferData(gl.ARRAY_BUFFER, o.buf, gl.STATIC_DRAW); }
        const o = mapboxgl.MercatorCoordinate.fromLngLat([a.lon, a.lat], 0), k = o.meterInMercatorCoordinateUnits();
        gl.uniformMatrix4fv(U.m, false, new Float32Array(mul(matrix, [k, 0, 0, 0, 0, k, 0, 0, 0, 0, k, 0, o.x, o.y, 0, 1])));
        gl.uniform2f(U.rot, Math.cos(a.head * r), Math.sin(a.head * r));
        gl.bindBuffer(gl.ARRAY_BUFFER, a.gpu.b);
        for (const [n, size, type, norm, off] of [['p', 3, gl.FLOAT, false, 0], ['n', 3, gl.BYTE, true, 12], ['c', 4, gl.UNSIGNED_BYTE, true, 16]]) if (A[n] >= 0) { gl.enableVertexAttribArray(A[n]); gl.vertexAttribPointer(A[n], size, type, norm, 20, off); }
        gl.drawArrays(gl.TRIANGLES, 0, a.gpu.n);
      }
      gl.bindVertexArray(null);
    }});
  return {layer, LIST};
})();
