// Street furniture in 3D, true to scale: traffic signals, street lights and police checkpoints of the areas around you.
//
// Placement is worked out beforehand (stop lines, kerbs, medians, parapets: tools/furniture.py);
// the mesh worker sorts it into cells. Every model is built once here and drawn with GPU instancing: one draw call per
// model type for all the copies near the camera. The vehicle you drive is drawn here too, so that it moves with the camera.
//   * signals show all three colours at once: which one is lit is not known, so none is claimed
//   * lamp heads glow after sunset / in the night theme and light the road under them
// Model frame: metres, +y = direction of travel, +x = right of it, z up. A negative scale mirrors the model.
const Street3D = (() => {
  const MINZ = 15;
  const worker = new Worker('mesh-worker.js');
  let gl = null, prog = null, vao = null, A = {}, O = null, U = 1, data = null, job = 0, inst = null, geo = null;

  // ---- model geometry: interleaved [x y z][nx ny nz][r g b code], code 255 = surface, 1 = signal lens
  //      4 = lamp head, 5 = light on the road under it (8 = its rim), 6 = headlight beam, 7 = tail lamp, 9 = shadow
  const hex = h => [parseInt(h.slice(1, 3), 16) / 255, parseInt(h.slice(3, 5), 16) / 255, parseInt(h.slice(5, 7), 16) / 255];
  function Model() {
    const v = [];
    const put = (p, n, c, code) => v.push([p, n, c, code]);
    const quad = (a, b, c, d, n, col, code = 255) => { put(a, n, col, code); put(b, n, col, code); put(c, n, col, code); put(a, n, col, code); put(c, n, col, code); put(d, n, col, code); };
    const M = {
      box(x0, y0, z0, x1, y1, z1, col, code = 255) {
        col = hex(col);
        quad([x0, y0, z0], [x1, y0, z0], [x1, y0, z1], [x0, y0, z1], [0, -1, 0], col, code);
        quad([x1, y1, z0], [x0, y1, z0], [x0, y1, z1], [x1, y1, z1], [0, 1, 0], col, code);
        quad([x0, y1, z0], [x0, y0, z0], [x0, y0, z1], [x0, y1, z1], [-1, 0, 0], col, code);
        quad([x1, y0, z0], [x1, y1, z0], [x1, y1, z1], [x1, y0, z1], [1, 0, 0], col, code);
        quad([x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1], [0, 0, 1], col, code);
        quad([x0, y1, z0], [x1, y1, z0], [x1, y0, z0], [x0, y0, z0], [0, 0, -1], col, code);
        return M;
      },
      cyl(x, y, z0, z1, r, col, K = 6) {
        col = hex(col);
        for (let k = 0; k < K; k++) {
          const a0 = 2 * Math.PI * k / K, a1 = 2 * Math.PI * (k + 1) / K, c0 = [Math.cos(a0), Math.sin(a0), 0], c1 = [Math.cos(a1), Math.sin(a1), 0];
          quad([x + r * c0[0], y + r * c0[1], z0], [x + r * c1[0], y + r * c1[1], z0], [x + r * c1[0], y + r * c1[1], z1], [x + r * c0[0], y + r * c0[1], z1], c0, col);
        }
        return M;
      },
      // a cone / frustum from radius r0 at z0 to r1 at z1 (r1 = 0: a point), smooth-ish normals
      cone(x, y, z0, z1, r0, r1, col, K = 9) {
        col = hex(col); const h = z1 - z0, sl = (r0 - r1) / h;
        for (let k = 0; k < K; k++) {
          const a0 = 2 * Math.PI * k / K, a1 = 2 * Math.PI * (k + 1) / K, n0 = [Math.cos(a0), Math.sin(a0), sl], n1 = [Math.cos(a1), Math.sin(a1), sl];
          const l = Math.hypot(1, sl); n0[0] /= l; n0[1] /= l; n0[2] /= l; n1[0] /= l; n1[1] /= l; n1[2] /= l;
          const p00 = [x + r0 * Math.cos(a0), y + r0 * Math.sin(a0), z0], p01 = [x + r0 * Math.cos(a1), y + r0 * Math.sin(a1), z0];
          const p10 = [x + r1 * Math.cos(a0), y + r1 * Math.sin(a0), z1], p11 = [x + r1 * Math.cos(a1), y + r1 * Math.sin(a1), z1];
          put(p00, n0, col, 255); put(p01, n1, col, 255); put(p11, n1, col, 255); put(p00, n0, col, 255); put(p11, n1, col, 255); put(p10, n0, col, 255);
        }
        return M;
      },
      disc(x, y, z, r, col, code, K = 24) {
        col = hex(col);
        for (let k = 0; k < K; k++) { const a0 = 2 * Math.PI * k / K, a1 = 2 * Math.PI * (k + 1) / K;
          // rim vertices carry code + 3 (transparent): the light fades smoothly from the centre to the edge
          put([x, y, z], [0, 0, 1], col, code); put([x + r * Math.cos(a0), y + r * Math.sin(a0), z], [0, 0, 1], col, code + 3); put([x + r * Math.cos(a1), y + r * Math.sin(a1), z], [0, 0, 1], col, code + 3); }
        return M;
      },
      // a 3-aspect signal head facing oncoming traffic (-y), k times life size so that it can be seen from the driving camera
      head(x, zc, k = 1.7) {
        M.box(x - .17 * k, -.12 * k, zc - .5 * k, x + .17 * k, .12 * k, zc + .5 * k, '#1b1c1e').box(x - .27 * k, .12 * k, zc - .58 * k, x + .27 * k, .14 * k, zc + .58 * k, '#f2c230');
        [[.33, '#ff2a1f'], [0, '#ffb000'], [-.33, '#22e07a']].forEach(([dz, c]) => {
          M.box(x - .12 * k, -.15 * k, zc + (dz - .12) * k, x + .12 * k, -.12 * k, zc + (dz + .12) * k, c, 1).box(x - .12 * k, .14 * k, zc + (dz - .12) * k, x + .12 * k, .16 * k, zc + (dz + .12) * k, c, 1);
        });
        return M;
      },
      out() {
        const b = new ArrayBuffer(v.length * 20), f = new Float32Array(b), i8 = new Int8Array(b), u8 = new Uint8ClampedArray(b);
        v.forEach(([p, n, c, code], i) => { f.set(p, i * 5); const k = i * 20 + 12;
          i8[k] = n[0] * 127; i8[k + 1] = n[1] * 127; i8[k + 2] = n[2] * 127; u8[k + 4] = c[0] * 255; u8[k + 5] = c[1] * 255; u8[k + 6] = c[2] * 255; u8[k + 7] = code; });
        return {buf: b, n: v.length};
      },
    };
    return M;
  }
  const POLE = '#7c838c', DARK = '#3a3d40';
  function models() {
    const lampArm = (M, s) => M.box(0, -.08, 9.86, 2.3 * s, .08, 10.02, POLE).box(Math.min(1.45 * s, 2.75 * s), -.3, 9.72, Math.max(1.45 * s, 2.75 * s), .3, 10.06, '#e9e2cc', 4);      // the whole head glows: the camera looks down on it
    const lamp = Model().cyl(0, 0, 0, .7, .24, '#6b7077').cyl(0, 0, 0, 10.1, .14, POLE); lampArm(lamp, 1);
    const lamp2 = Model().cyl(0, 0, 0, .7, .26, '#6b7077').cyl(0, 0, 0, 10.1, .15, POLE); lampArm(lamp2, 1); lampArm(lamp2, -1);
    const sig = Model().cyl(0, 0, 0, 3.3, .13, DARK).head(0, 4.1);
    const sigarm = Model().cyl(0, 0, 0, 6.3, .16, DARK).box(0, -.09, 6.0, 7.0, .09, 6.2, DARK).head(3.6, 5.1).head(6.6, 5.1).head(-.35, 3.0, 1.4);
    const booth = Model().box(-1.2, -1.2, 0, 1.2, 1.2, 2.5, '#e9e9e6').box(-1.25, -1.25, 2.15, 1.25, 1.25, 2.45, '#1d4ed8')
      .box(-1.55, -1.55, 2.5, 1.55, 1.55, 2.66, '#5c5f63').box(-1.23, -.8, 1.0, -1.2, .8, 1.85, '#22303f').box(-.6, -1.23, 1.0, .6, -1.2, 1.85, '#22303f')
      .box(.6, -1.24, 0, 1.0, -1.2, 2.0, '#8b5a2b');
    const barrier = Model().box(-1.1, -.35, 0, -.95, .35, .05, '#555').box(.95, -.35, 0, 1.1, .35, .05, '#555')
      .box(-1.06, -.03, 0, -.99, .03, 1.05, '#666').box(.99, -.03, 0, 1.06, .03, 1.05, '#666');
    for (let k = 0; k < 4; k++) barrier.box(-1.0 + k * .5, -.025, .35, -.5 + k * .5, .025, 1.0, k % 2 ? '#f4f4f4' : '#d62828');
    // the light of the vehicle you drive (made for 4.5 m, scaled to the real one). Low beams: a widening wedge of light on the road ahead of each headlamp, fading out by ~22 m, no wider than the lane
    const beamV = []; const bput = (x, y) => beamV.push([[x, y, .3], [0, 0, 1], hex('#fff1cc'), 6]);
    for (const sx of [-1, 1]) { const q = [[sx * .3, 2.3], [sx * 1.05, 2.3], [sx * 1.75, 22], [sx * -.5, 22]];
      bput(...q[0]); bput(...q[1]); bput(...q[2]); bput(...q[0]); bput(...q[2]); bput(...q[3]); }
    const pack = v => { const b = new ArrayBuffer(v.length * 20), f = new Float32Array(b), i8 = new Int8Array(b), u8 = new Uint8ClampedArray(b);
      v.forEach(([p, n, c, code], i) => { f.set(p, i * 5); const k = i * 20 + 12; i8[k + 2] = 127; u8[k + 4] = c[0] * 255; u8[k + 5] = c[1] * 255; u8[k + 6] = c[2] * 255; u8[k + 7] = code; });
      return {buf: b, n: v.length}; };
    return {lamp: lamp.out(), lamp2: lamp2.out(), sig: sig.out(), sigarm: sigarm.out(), booth: booth.out(), barrier: barrier.out(), 'car:beam': pack(beamV), 'lamp:pool': Model().disc(2.1, 0, .16, 8.5, '#ffcf8a', 5, 10).out(), 'lamp2:pool': Model().disc(2.1, 0, .16, 8.5, '#ffcf8a', 5, 10).disc(-2.1, 0, .16, 8.5, '#ffcf8a', 5, 10).out(), 'car:shadow': Model().disc(0, 0, .02, 1, '#000000', 9, 20).out()};
  }

  const VS = `#version 300 es
    in vec3 p; in vec3 nrm; in vec4 c; in vec3 ip; in vec3 ia;
    uniform mat4 m; uniform vec3 sun; uniform float amb; uniform float lat0; uniform float night; uniform vec2 ctr;
    out vec4 vc;
    void main() {
      float mir = ia.y < 0.0 ? -1.0 : 1.0, sc = abs(ia.y), h = ia.x;
      vec2 fwd = vec2(sin(h), -cos(h)), rgt = vec2(cos(h), sin(h));   // world: x east, y south
      vec3 q = p * sc; q.x *= mir;
      vec2 xy = ip.xy + rgt * q.x + fwd * q.y; float z = ip.z + q.z;
      float zf = cos(lat0) / cos(lat0 - xy.y / 6371008.8);
      gl_Position = m * vec4(xy - ctr, z * zf, 1.0);   // relative to the view centre (GPU precision)
      vec3 nl = nrm; nl.x *= mir; vec3 n = normalize(vec3(rgt * nl.x + fwd * nl.y, nl.z));
      float d = max(dot(n, sun), 0.0), sky = .5 + .5 * n.z;
      vec3 col = c.rgb * (amb * (.75 + .25 * sky) + (1.0 - amb) * d);
      float code = floor(c.a * 255.0 + .5), a = 1.0;
      if (code < 3.5) {            // signal lens: always all three. The app can't know which one is lit, so it never shows one as if it did
        col = c.rgb * (night > .5 ? 1.35 : 1.1);
      } else if (code < 4.5) {     // lamp glass
        col = night > .5 ? vec3(1.0, .9, .7) * 1.5 : c.rgb * .85;
      } else if (code < 5.5) {     // light on the road under a lamp: brightest in the middle, nothing at the rim (code 8)
        col = c.rgb; a = .34;
      } else if (code < 6.5) {     // headlight beam, fading with distance
        col = c.rgb; a = night * .42 * clamp(1.0 - (p.y - 2.3) / 19.7, 0.0, 1.0);
      } else if (code < 7.5) {     // tail lamp
        col = night > .5 ? vec3(1.0, .12, .08) * 1.6 : c.rgb * .8;
      } else if (code < 8.5) {
        col = c.rgb; a = 0.0;
      } else if (code < 9.5) {     // shadow under the vehicle
        a = .5;
      } else if (code < 12.5) {
        a = 0.0;
      }
      vc = vec4(col, a); }`;
  const FS = `#version 300 es
    precision mediump float; in vec4 vc; out vec4 o; void main() { o = vc; }`;

  function request() { if (data) worker.postMessage({kind: 'f', id: ++job, items: data, o: [Roads.origin.lat, Roads.origin.lon]}); }
  worker.onmessage = e => { if (e.data.id !== job) return; inst = e.data.models; if (gl) upload(gl); kick(); };
  function upload(gx) {
    if (!geo) { geo = {}; for (const [k, md] of Object.entries(models())) { const b = gx.createBuffer(); gx.bindBuffer(gx.ARRAY_BUFFER, b); gx.bufferData(gx.ARRAY_BUFFER, md.buf, gx.STATIC_DRAW); geo[k] = {b, n: md.n}; } }
    if (inst) for (const md of Object.values(inst)) if (md.inst) { md.b = gx.createBuffer(); gx.bindBuffer(gx.ARRAY_BUFFER, md.b); gx.bufferData(gx.ARRAY_BUFFER, md.inst, gx.STATIC_DRAW); md.inst = null; }
  }
  // what is near enough to see: with a tilted view that is far less than what is on the screen
  function box() {
    const R = Math.min(900, Math.max(350, 2600 / 2 ** (map.getZoom() - 14.6)));
    const c = mapboxgl.MercatorCoordinate.fromLngLat(map.ml.getCenter(), 0), x = (c.x - O.x) / U, y = (c.y - O.y) / U;
    return [x - R, y - R, x + R, y + R];
  }
  function draw(gx, key, md, B) {
    const g = geo[key]; if (!g || !md.b) return;
    gx.bindBuffer(gx.ARRAY_BUFFER, g.b);
    gx.enableVertexAttribArray(A.p); gx.vertexAttribPointer(A.p, 3, gx.FLOAT, false, 20, 0); gx.vertexAttribDivisor(A.p, 0);
    gx.enableVertexAttribArray(A.nrm); gx.vertexAttribPointer(A.nrm, 3, gx.BYTE, true, 20, 12); gx.vertexAttribDivisor(A.nrm, 0);
    gx.enableVertexAttribArray(A.c); gx.vertexAttribPointer(A.c, 4, gx.UNSIGNED_BYTE, true, 20, 16); gx.vertexAttribDivisor(A.c, 0);
    gx.bindBuffer(gx.ARRAY_BUFFER, md.b); gx.enableVertexAttribArray(A.ip); gx.enableVertexAttribArray(A.ia);
    gx.vertexAttribDivisor(A.ip, 1); gx.vertexAttribDivisor(A.ia, 1);
    let run = null;
    const flush = () => { if (!run) return;
      gx.vertexAttribPointer(A.ip, 3, gx.FLOAT, false, 24, run[0] * 24); gx.vertexAttribPointer(A.ia, 3, gx.FLOAT, false, 24, run[0] * 24 + 12);
      gx.drawArraysInstanced(gx.TRIANGLES, 0, g.n, run[1]); run = null; };
    for (const c of md.chunks) {
      if (c[4] < B[0] || c[2] > B[2] || c[5] < B[1] || c[3] > B[3]) { flush(); continue; }
      if (run && run[0] + run[1] === c[0]) run[1] += c[1]; else { flush(); run = [c[0], c[1]]; }
    }
    flush();
  }
  // ---- the vehicle you drive: models/*.glb (engine/make_models.py: y up, nose towards -z), one instance, placed anew in every frame
  let car = null, carB = null, wanted = '';
  const carMd = {b: null, chunks: [[0, 1, -1e9, -1e9, 1e9, 1e9]]};
  async function setVehicle(name, colour) {
    const id = `${name}-${colour}`; if (id === wanted) return; wanted = id;
    try {
      const b = await (await fetch(`models/${id}.glb`)).arrayBuffer(), dv = new DataView(b), jl = dv.getUint32(12, true), J = JSON.parse(new TextDecoder().decode(new Uint8Array(b, 20, jl))), at = 28 + jl, v = [];
      const view = (i, T, n) => { const a = J.accessors[i]; return new T(b.slice(at + J.bufferViews[a.bufferView].byteOffset, at + J.bufferViews[a.bufferView].byteOffset + a.count * n * 4)); };
      for (const p of J.meshes[0].primitives) {
        const P = view(p.attributes.POSITION, Float32Array, 3), N = view(p.attributes.NORMAL, Float32Array, 3), m = J.materials[p.material], c = m.pbrMetallicRoughness.baseColorFactor.slice(0, 3).map(x => Math.round(255 * x ** (1 / 2.2)));
        const code = {light: 4, tail: 7}[m.name] || 255;
        for (const i of view(p.indices, Uint32Array, 1)) v.push([P[i * 3], -P[i * 3 + 2], P[i * 3 + 1], N[i * 3], -N[i * 3 + 2], N[i * 3 + 1], ...c, code]);
      }
      if (id !== wanted) return;
      const buf = new ArrayBuffer(v.length * 20), f = new Float32Array(buf), i8 = new Int8Array(buf), u8 = new Uint8Array(buf);
      v.forEach((q, i) => { f.set(q.slice(0, 3), i * 5); for (let k = 0; k < 3; k++) i8[i * 20 + 12 + k] = Math.round(q[3 + k] * 127); u8.set(q.slice(6), i * 20 + 16); });
      car = {buf, n: v.length, name}; kick();
    } catch (e) { console.warn('vehicle', e); if (id === wanted) wanted = ''; }
  }
  function instance(gx, p, scale) {
    const c = mapboxgl.MercatorCoordinate.fromLngLat([p[1], p[0]], 0); carMd.b = carMd.b || gx.createBuffer();
    gx.bindBuffer(gx.ARRAY_BUFFER, carMd.b); gx.bufferData(gx.ARRAY_BUFFER, new Float32Array([(c.x - O.x) / U, (c.y - O.y) / U, Motion.zAbs || 0, Motion.hd * Math.PI / 180, scale, 0]), gx.DYNAMIC_DRAW);
    return carMd;
  }
  function vehicle(gx, B, night) {
    if (!car || !map.vehOn || !Nav.active || !Motion.shown) return;
    if (!carB) carB = gx.createBuffer();
    if (geo.vehicle !== car) { gx.bindBuffer(gx.ARRAY_BUFFER, carB); gx.bufferData(gx.ARRAY_BUFFER, car.buf, gx.STATIC_DRAW); car.b = carB; geo.vehicle = car; }
    const s = Motion.vsc || 1, len = VEH3D[car.name] ? VEH3D[car.name].len : 4.5;
    gx.enable(gx.BLEND); gx.depthMask(false); gx.blendFuncSeparate(gx.SRC_ALPHA, gx.ONE_MINUS_SRC_ALPHA, gx.ONE, gx.ONE_MINUS_SRC_ALPHA);
    draw(gx, 'car:shadow', instance(gx, Motion.shown, s * len * .62), B);
    if (night && car.name !== 'person') { gx.blendFuncSeparate(gx.SRC_ALPHA, gx.ONE, gx.ZERO, gx.ONE); draw(gx, 'car:beam', instance(gx, Motion.shown, s * len / 4.5), B); }
    gx.depthMask(true); gx.disable(gx.BLEND);
    draw(gx, 'vehicle', instance(gx, Motion.shown, s), B);
  }
  function mul(a, b) { const r = new Float64Array(16); for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) { let s = 0; for (let k = 0; k < 4; k++) s += a[k * 4 + j] * b[i * 4 + k]; r[i * 4 + j] = s; } return r; }

  function layer() {
    return {id: 'st-3d', type: 'custom', renderingMode: '3d',
      onAdd(m, gx) {
        gl = gx; geo = null;
        const sh = (t, src) => { const s = gx.createShader(t); gx.shaderSource(s, src); gx.compileShader(s);
          if (!gx.getShaderParameter(s, gx.COMPILE_STATUS)) console.error('street3d shader', gx.getShaderInfoLog(s)); return s; };
        prog = gx.createProgram(); gx.attachShader(prog, sh(gx.VERTEX_SHADER, VS)); gx.attachShader(prog, sh(gx.FRAGMENT_SHADER, FS)); gx.linkProgram(prog);
        ['p', 'nrm', 'c', 'ip', 'ia'].forEach(k => A[k] = gx.getAttribLocation(prog, k));
        ['m', 'sun', 'amb', 'lat0', 'night', 'ctr'].forEach(k => A[k] = gx.getUniformLocation(prog, k));
        vao = gx.createVertexArray();
        home();
        if (inst) for (const md of Object.values(inst)) md.b = null;
        request();        // a new map style: everything is sent again
      },
      onRemove(m, gx) { gl = null; geo = null; carB = null; carMd.b = null; if (vao) gx.deleteVertexArray(vao); vao = null; },
      render(gx, matrix) {
        if (!prog || map.getZoom() < MINZ) return;
        gx.bindVertexArray(vao); upload(gx);
        const sun = map.constructor.sun ? map.constructor.sun() : {az: 180, alt: 50}, r = Math.PI / 180, alt = Math.max(12, sun.alt);
        const night = map.dark ? 1 : 0;                                       // lit lamps on a light map would look like snow
        gx.useProgram(prog);
        const cc = mapboxgl.MercatorCoordinate.fromLngLat(map.ml.getCenter(), 0), cx = Math.round((cc.x - O.x) / U), cy = Math.round((cc.y - O.y) / U);
        gx.uniformMatrix4fv(A.m, false, new Float32Array(mul(matrix, [U, 0, 0, 0, 0, U, 0, 0, 0, 0, U, 0, O.x + cx * U, O.y + cy * U, 0, 1]))); gx.uniform2f(A.ctr, cx, cy);
        gx.uniform3f(A.sun, Math.sin(sun.az * r) * Math.cos(alt * r), -Math.cos(sun.az * r) * Math.cos(alt * r), Math.sin(alt * r));
        gx.uniform1f(A.amb, sun.alt > 0 && !map.dark ? .58 : .75); gx.uniform1f(A.lat0, Roads.origin.lat * r);
        gx.uniform1f(A.night, night);
        gx.enable(gx.DEPTH_TEST); gx.depthFunc(gx.LEQUAL); gx.disable(gx.CULL_FACE); gx.depthMask(true); gx.disable(gx.BLEND);
        const B = box();
        if (inst) for (const [k, md] of Object.entries(inst)) draw(gx, k, md, B);
        if (night && inst) {
          gx.enable(gx.BLEND); gx.depthMask(false); gx.blendFuncSeparate(gx.SRC_ALPHA, gx.ONE, gx.ZERO, gx.ONE);
          for (const k of ['lamp', 'lamp2']) if (inst[k]) draw(gx, k + ':pool', inst[k], B);
          gx.depthMask(true); gx.disable(gx.BLEND);
        }
        vehicle(gx, B, night);
        gx.vertexAttribDivisor(A.ip, 0); gx.vertexAttribDivisor(A.ia, 0);
        gx.bindVertexArray(null);
      }};
  }
  const kick = () => { if (map.ready) map.ml.triggerRepaint(); };
  const home = () => { O = mapboxgl.MercatorCoordinate.fromLngLat([Roads.origin.lon, Roads.origin.lat], 0); U = O.meterInMercatorCoordinateUnits(); };
  return {layer, setVehicle, hasVehicle: () => !!car, setData(d) { data = d; request(); }, moved() { if (gl) home(); inst = null; }, counts: () => inst && Object.fromEntries(Object.entries(inst).map(([k, v]) => [k, v.n]))};
})();
