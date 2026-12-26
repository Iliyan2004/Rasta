// Builds the 3D structure meshes (flyovers, ramps, underpasses, tunnels) and the navigation strips off the UI thread.
//
// Output is GPU-ready: interleaved 20-byte vertices [x y z (float32, metres from the origin), normal (3 x int8),
// colour (4 x uint8)]. The ground is flat (z = 0): heights are metres above the road's own ground level.
//
// Shape is decided on a dense 1.5 m resampling (smooth vertical curves, lane tapers, junction tests) and then
// simplified: points are kept only where the 3D shape or a junction flag changes, up to 30 m apart on straight
// level decks. That keeps ~170 km of structures to a few hundred thousand vertices.
const BURY = 0, OPEN = 2.5, CLEAR = 5.5, STEP = 1.5, PAR_H = 1.0, PAR_W = .32, SLAB = 1.1, MAXSEG = 30, R_EARTH = 6371008.8;

const merc = (lat, lon) => [(180 + lon) / 360, (180 - (180 / Math.PI) * Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360))) / 360];
let OX, OY, U0;                     // the origin every mesh is measured from (sent with each job)
function origin([lat, lon]) { [OX, OY] = merc(lat, lon); U0 = 1 / (2 * Math.PI * R_EARTH * Math.cos(lat * Math.PI / 180)); }
origin([33.69, 73.05]);
const local = (lat, lon) => { const [x, y] = merc(lat, lon); return [(x - OX) / U0, (y - OY) / U0]; };
const hex = h => { h = (h || '#888').replace('#', ''); if (h.length === 3) h = h.split('').map(x => x + x).join('');
  return [parseInt(h.slice(0, 2), 16) / 255, parseInt(h.slice(2, 4), 16) / 255, parseInt(h.slice(4, 6), 16) / 255]; };
const norm = v => { const l = Math.hypot(v[0], v[1], v[2]) || 1; return [v[0] / l, v[1] / l, v[2] / l]; };
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];

// ---- growable vertex writer
function Writer() {
  let cap = 1 << 14, n = 0, buf, f, b, u;
  const alloc = c => { const nb = new ArrayBuffer(c * 20); if (buf) new Uint8Array(nb).set(new Uint8Array(buf, 0, n * 20)); buf = nb;
    f = new Float32Array(buf); b = new Int8Array(buf); u = new Uint8ClampedArray(buf); cap = c; };
  alloc(cap);
  return {
    get n() { return n; },
    v(p, nm, c, al) {
      if (n >= cap) alloc(cap * 2);
      const o = n * 5; f[o] = p[0]; f[o + 1] = p[1]; f[o + 2] = p[2];
      const k = o * 4 + 12; b[k] = Math.round(nm[0] * 127); b[k + 1] = Math.round(nm[1] * 127); b[k + 2] = Math.round(nm[2] * 127);
      u[k + 4] = c[0] * 255; u[k + 5] = c[1] * 255; u[k + 6] = c[2] * 255; u[k + 7] = al * 255;
      n++;
    },
    out() { return {buf: buf.slice(0, n * 20), n}; },
  };
}
const tri = (w, a, b, c, nm, col, al = 1) => { w.v(a, nm, col, al); w.v(b, nm, col, al); w.v(c, nm, col, al); };
const quad = (w, a, b, c, d, nm, col, al) => { tri(w, a, b, c, nm, col, al); tri(w, a, c, d, nm, col, al); };

// lateral offset o (metres or a function of the point), height h above that point's ground
const off = (p, o, h) => { if (typeof o === 'function') o = o(p); return [p.x + p.rx * o, p.y + p.ry * o, h]; };
// a point part-way between two kept points
function lerp(a, b, t) {
  const rx = a.rx + (b.rx - a.rx) * t, ry = a.ry + (b.ry - a.ry) * t, l = Math.hypot(rx, ry) || 1;
  return {x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t, z: a.z + (b.z - a.z) * t, s: a.s + (b.s - a.s) * t,
    hw: a.hw + (b.hw - a.hw) * t, rx: rx / l, ry: ry / l};
}

// dense resampling every STEP metres, with a ~15 m vertical curve, lane-count taper and averaged cross-section frames
function dense(c, z, nl) {
  const P = c.map(p => local(p[0], p[1])), out = [];
  let acc = 0;
  for (let i = 1; i < P.length; i++) {
    const a = P[i - 1], b = P[i], L = Math.hypot(b[0] - a[0], b[1] - a[1]), k = Math.max(1, Math.ceil(L / STEP));
    for (let j = i === 1 ? 0 : 1; j <= k; j++) {
      const f = j / k;
      out.push({x: a[0] + f * (b[0] - a[0]), y: a[1] + f * (b[1] - a[1]), z: z[i - 1] + f * (z[i] - z[i - 1]),
        s: acc + f * L,
        n: nl ? (f < .5 ? nl[i - 1] : nl[i]) : 0});
    }
    acc += L;
  }
  if (nl) { const ns = out.map(p => p.n), K = 12;
    out.forEach((p, i) => { let t = 0, m = 0; for (let j = Math.max(0, i - K); j <= Math.min(out.length - 1, i + K); j++) { t += ns[j]; m++; } p.n = t / m; }); }
  const R = 5, zs = out.map(p => p.z);
  out.forEach((p, i) => { if (i < R || i >= out.length - R) return; let t = 0; for (let j = -R; j <= R; j++) t += zs[i + j]; p.z = t / (2 * R + 1); });
  out.forEach((p, i) => { const a = out[Math.max(0, i - 1)], b = out[Math.min(out.length - 1, i + 1)];
    const tx = b.x - a.x, ty = b.y - a.y, L = Math.hypot(tx, ty) || 1; p.rx = -ty / L; p.ry = tx / L; });
  return out;
}

// keep only the points that matter: shape (xy within 3 cm, height 2 cm, width 3 cm), flag changes, <= MAXSEG apart
function simplify(Q, key) {
  if (Q.length < 3) return Q.slice();
  const out = [Q[0]]; let a = 0;
  const ok = (i, j) => {
    const A = Q[i], B = Q[j], L = B.s - A.s || 1;
    for (let k = i + 1; k < j; k++) {
      const t = (Q[k].s - A.s) / L, P = Q[k];
      if (Math.hypot(P.x - (A.x + (B.x - A.x) * t), P.y - (A.y + (B.y - A.y) * t)) > .05) return false;
      if (Math.abs(P.z - (A.z + (B.z - A.z) * t)) > .03 || Math.abs(P.hw - (A.hw + (B.hw - A.hw) * t)) > .05) return false;
      if (Math.abs(P.rx - (A.rx + (B.rx - A.rx) * t)) > .008 || Math.abs(P.ry - (A.ry + (B.ry - A.ry) * t)) > .008) return false;
    }
    return true;
  };
  for (let i = 1; i < Q.length - 1; i++) {
    if (key(Q[i]) !== key(Q[i - 1]) || key(Q[i]) !== key(Q[i + 1]) || Q[i + 1].s - Q[a].s > MAXSEG || !ok(a, i + 1)) { out.push(Q[i]); a = i; }
  }
  out.push(Q[Q.length - 1]);
  return out;
}

// ---- mesh pieces
function surface(w, Q, o0, o1, dz, col, al = 1, keep = () => true) {
  for (let i = 1; i < Q.length; i++) {
    const a = Q[i - 1], b = Q[i]; if (!keep(a, b, i)) continue;
    const p1 = off(a, o0, a.z + dz), p2 = off(b, o0, b.z + dz), p3 = off(b, o1, b.z + dz), p4 = off(a, o1, a.z + dz);
    let nm = norm(cross(sub(p2, p1), sub(p4, p1))); if (nm[2] < 0) nm = nm.map(x => -x);
    quad(w, p1, p2, p3, p4, nm, col, al);
  }
}
function wall(w, Q, o, lo, hi, col, side) {
  for (let i = 1; i < Q.length; i++) {
    const a = Q[i - 1], b = Q[i], nm = [a.rx * side, a.ry * side, 0];
    quad(w, off(a, o, lo(a)), off(b, o, lo(b)), off(b, o, hi(b)), off(a, o, hi(a)), nm, col);
  }
}
// call f(a', b') for every piece of the polyline where (s mod period) < on: dashes, chevrons, piers
function along(Q, period, on, f) {
  for (let i = 1; i < Q.length; i++) {
    const a = Q[i - 1], b = Q[i], L = b.s - a.s; if (L <= 0) continue;
    for (let k = Math.floor(a.s / period); k * period < b.s; k++) {
      const s0 = Math.max(a.s, k * period), s1 = Math.min(b.s, k * period + on); if (s1 <= s0) continue;
      f(lerp(a, b, (s0 - a.s) / L), lerp(a, b, (s1 - a.s) / L), i, k);
    }
  }
}
function pier(w, p, r, top, col) {   // 16-sided cylinder from the ground to under the deck
  const K = 16;
  for (let k = 0; k < K; k++) {
    const a0 = 2 * Math.PI * k / K, a1 = 2 * Math.PI * (k + 1) / K, c0 = [Math.cos(a0), Math.sin(a0), 0], c1 = [Math.cos(a1), Math.sin(a1), 0];
    const b0 = [p.x + r * c0[0], p.y + r * c0[1], BURY], b1 = [p.x + r * c1[0], p.y + r * c1[1], BURY];
    const t0 = [b0[0], b0[1], top], t1 = [b1[0], b1[1], top];
    w.v(b0, c0, col, 1); w.v(b1, c1, col, 1); w.v(t1, c1, col, 1); w.v(b0, c0, col, 1); w.v(t1, c1, col, 1); w.v(t0, c0, col, 1);
  }
}
const boundaries = (N, two, W) => two ? Array.from({length: 2 * N + 1}, (_, i) => [(i - N) * W, Math.abs(i - N) !== N])
  : Array.from({length: N + 1}, (_, b) => [(b - N / 2) * W, b !== 0 && b !== N]);

// ---- joining, welding (segments of one road become one mesh, joints share heights)
function join(list) {
  const k = p => p[0].toFixed(7) + ',' + p[1].toFixed(7), starts = new Map(), ends = new Map(), used = new Set(), out = [];
  const add = (m, key, i) => (m.get(key) || m.set(key, []).get(key)).push(i);
  list.forEach((s, i) => { add(starts, k(s.c[0]), i); add(ends, k(s.c[s.c.length - 1]), i); });
  const same = (a, b) => a.two === b.two && !!a.sunk === !!b.sunk && !!a.covered === !!b.covered;
  list.forEach((s, i) => {
    if (used.has(i)) return;
    const pe = ends.get(k(s.c[0])) || [];
    if (pe.length === 1 && (starts.get(k(s.c[0])) || []).length === 1 && same(list[pe[0]], s) && !used.has(pe[0]) && pe[0] !== i) return;
    let c = s.c.slice(), z = s.z.slice(), nl = s.c.map(() => s.N), cur = s; used.add(i);
    for (;;) {
      const e = k(c[c.length - 1]), nx = starts.get(e) || [], pv = ends.get(e) || [];
      if (nx.length !== 1 || pv.length !== 1 || used.has(nx[0]) || !same(list[nx[0]], cur)) break;
      cur = list[nx[0]]; used.add(nx[0]); c = c.concat(cur.c.slice(1)); z = z.concat(cur.z.slice(1)); nl = nl.concat(cur.c.slice(1).map(() => cur.N));
    }
    out.push(Object.assign({}, s, {c, z, nl, N: Math.max(...nl)}));
  });
  list.forEach((s, i) => { if (!used.has(i)) out.push(Object.assign({}, s, {nl: s.c.map(() => s.N)})); });
  return out;
}
function weld(list) {
  const k = p => p[0].toFixed(6) + ',' + p[1].toFixed(6), acc = new Map(), BL = 20;
  const add = (p, z) => { const v = acc.get(k(p)) || acc.set(k(p), [0, 0]).get(k(p)); v[0] += z; v[1]++; };
  list.forEach(s => { if (!s.sunk) { add(s.c[0], s.z[0]); add(s.c[s.c.length - 1], s.z[s.z.length - 1]); } });
  return list.map(s => {
    if (s.sunk) return s;
    const z = s.z.slice(), c = s.c, d = [0];
    for (let i = 1; i < c.length; i++) d.push(d[i - 1] + Math.hypot((c[i][0] - c[i - 1][0]) * 111320, (c[i][1] - c[i - 1][1]) * 111320 * Math.cos(c[i][0] * Math.PI / 180)));
    const L = d[d.length - 1], v0 = acc.get(k(c[0])), v1 = acc.get(k(c[c.length - 1]));
    const d0 = v0[1] > 1 ? v0[0] / v0[1] - s.z[0] : 0, d1 = v1[1] > 1 ? v1[0] / v1[1] - s.z[s.z.length - 1] : 0, b = Math.min(BL, L / 2);
    for (let i = 0; i < z.length; i++) z[i] += d0 * Math.max(0, 1 - d[i] / b) + d1 * Math.max(0, 1 - (L - d[i]) / b);
    return Object.assign({}, s, {z});
  });
}

// ---- the city's structures
// deck surface heights of the built structures, so route strips sit exactly on the deck (not under its smoothed surface)
let DECK = new Map();
const dcell = (x, y) => (Math.floor(x / 6) + 20000) * 40000 + Math.floor(y / 6) + 20000;
function deckZ(x, y, z) {
  const cx = Math.floor(x / 6), cy = Math.floor(y / 6); let best = null;
  const hi = z > .3 ? 3.5 : .6, lo = z > .3 ? 1.5 : .3;       // on the ground only a surface just above counts; raised: the deck as built
  if (TRI.size) return triZ(x, y, z, hi, lo);                 // the merged decks: exactly the surface drawn
  for (let a = -1; a <= 1; a++) for (let b = -1; b <= 1; b++) for (const [qx, qy, qz, rx, ry, hw] of DECK.get((cx + a + 20000) * 40000 + cy + b + 20000) || []) {
    if (qz - z > hi || z - qz > lo) continue;                  // another level (a deck above an underpass, the road below)
    const dx = x - qx, dy = y - qy;
    if (Math.abs(dx * rx + dy * ry) < hw + .6 && Math.abs(dx * ry - dy * rx) <= 2 * STEP) best = best == null ? qz : Math.max(best, qz);
  }
  return best;
}
// merged decks from the server (engine/decks.py): one continuous surface per flyover, walls on its real edge only
let DK = null;
// merged deck triangles by 8 m cell: the exact surface the user sees, for the car / route strips to sit on
let TRI = new Map();
const tcell = (x, y) => (Math.floor(x / 8) + 20000) * 40000 + Math.floor(y / 8) + 20000;
function triZ(x, y, z, hi, lo) {
  let best = null;
  for (const t of TRI.get(tcell(x, y)) || []) {
    const [ax, ay, az, bx, by, bz, cx, cy, cz] = t, d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy); if (Math.abs(d) < 1e-9) continue;
    const l1 = ((by - cy) * (x - cx) + (cx - bx) * (y - cy)) / d, l2 = ((cy - ay) * (x - cx) + (ax - cx) * (y - cy)) / d, l3 = 1 - l1 - l2;
    if (l1 < -.02 || l2 < -.02 || l3 < -.02) continue;
    const h = l1 * az + l2 * bz + l3 * cz;
    if (h - z > hi || z - h > lo) continue;
    // the surface nearest this level, not the highest: beside a fork a parallel deck a few metres up overlaps the
    // ramp's triangles and would lift the strip / car onto it (a solid blue block)
    if (best == null || Math.abs(h - z) < Math.abs(best - z)) best = h;
  }
  return best;
}
function buildDecks(WO, chunks, asphalt, conc, under_c) {
  TRI = new Map();
  for (const [verts, tris, rings, open] of DK) {
    const o0 = WO.n;
    const V = verts.map(([la, lo, z]) => { const [x, y] = local(la, lo); return {x, y, z}; });
    const P = (p, h, dx = 0, dy = 0) => [p.x + dx, p.y + dy, h];
    let mx = 1e9, my = 1e9, Mx = -1e9, My = -1e9; for (const p of V) { mx = Math.min(mx, p.x); my = Math.min(my, p.y); Mx = Math.max(Mx, p.x); My = Math.max(My, p.y); }
    for (let i = 0; i < tris.length; i += 3) {             // the deck top, and the slab's underside where it is open
      const a = V[tris[i]], b = V[tris[i + 1]], c = V[tris[i + 2]];
      let nm = norm(cross(sub([b.x, b.y, b.z], [a.x, a.y, a.z]), sub([c.x, c.y, c.z], [a.x, a.y, a.z]))); if (nm[2] < 0) nm = nm.map(x => -x);
      tri(WO, P(a, a.z), P(b, b.z), P(c, c.z), nm, asphalt);
      { const t = [a.x, a.y, a.z, b.x, b.y, b.z, c.x, c.y, c.z], x0 = Math.min(a.x, b.x, c.x), x1 = Math.max(a.x, b.x, c.x), y0 = Math.min(a.y, b.y, c.y), y1 = Math.max(a.y, b.y, c.y);
        for (let gx = Math.floor(x0 / 8); gx <= Math.floor(x1 / 8); gx++) for (let gy = Math.floor(y0 / 8); gy <= Math.floor(y1 / 8); gy++) {
          const k = (gx + 20000) * 40000 + gy + 20000; (TRI.get(k) || TRI.set(k, []).get(k)).push(t); } }
      if (a.z >= OPEN && b.z >= OPEN && c.z >= OPEN) tri(WO, P(a, a.z - SLAB), P(b, b.z - SLAB), P(c, c.z - SLAB), [0, 0, -1], under_c);
    }
    rings.forEach((ring, ri) => {                           // walls + parapets along the outline (not where it meets the road at ground level)
      let area = 0; for (let i = 0; i < ring.length; i++) { const p = V[ring[i]], q = V[ring[(i + 1) % ring.length]]; area += p.x * q.y - q.x * p.y; }
      const sg = area > 0 ? 1 : -1;                         // outward normal side
      for (let i = 0; i < ring.length; i++) {
        const a = V[ring[i]], b = V[ring[(i + 1) % ring.length]];
        if (a.z <= .45 && b.z <= .45) continue;
        if (open && open[ri] && open[ri][i]) continue;      // another deck carries on here: a joint, not an edge
        const dx = b.x - a.x, dy = b.y - a.y, L = Math.hypot(dx, dy) || 1, nx = dy / L * sg, ny = -dx / L * sg, nm = [nx, ny, 0], ix = -nx * PAR_W, iy = -ny * PAR_W;
        // only a low ramp (< OPEN) is a solid embankment down to the ground; higher up the deck is open underneath, so
        // no wall ever stands across a road passing below
        const bot = p => p.z >= OPEN ? p.z - Math.min(SLAB, p.z * .25) : BURY, par = p => p.z > .6 ? PAR_H : 0;
        quad(WO, P(a, bot(a)), P(b, bot(b)), P(b, b.z + par(b)), P(a, a.z + par(a)), nm, conc, 1);                 // outer face
        if (a.z > .6 || b.z > .6) {
          quad(WO, P(a, a.z, ix, iy), P(b, b.z, ix, iy), P(b, b.z + par(b), ix, iy), P(a, a.z + par(a), ix, iy), nm.map(x => -x), conc, 1);   // inner face
          quad(WO, P(a, a.z + par(a)), P(b, b.z + par(b)), P(b, b.z + par(b), ix, iy), P(a, a.z + par(a), ix, iy), [0, 0, 1], conc, 1); }   // cap
      }
    });
    chunks.push([o0, WO.n, 0, 0, mx - 30, my - 30, Mx + 30, My + 30]);
  }
}
function buildStructs(items, C, W) {
  DECK = new Map();
  const asphalt = hex(C.surf), conc = hex(C.concrete), mark = hex(C.mark), under_c = conc.map(x => x * .8);
  const S = weld(join(items)).map((st, i) => Object.assign({}, st, {i, Q: dense(st.c, st.z, st.nl),
    half: (st.two ? 2 * st.N : st.N) * W / 2 + .3, prio: (st.two ? 2 : 1) * st.N * 10 - (st.cls || 5)}));
  // forks / merges in lane terms: OSM starts every branch on the trunk's centre line, so a 5-lane deck splitting into
  // 4 + 1 would leave the trunk's corners sticking out. Branches start side by side across the trunk's width, in their
  // left-to-right order, and drift onto their own centre lines over 45 m (like the painted lanes really do).
  {
    const key = p => p[0].toFixed(6) + ',' + p[1].toFixed(6), ends = new Map(), starts = new Map();
    for (const st of S) if (!st.sunk && st.Q.length > 1) {
      (ends.get(key(st.c[st.c.length - 1])) || ends.set(key(st.c[st.c.length - 1]), []).get(key(st.c[st.c.length - 1]))).push(st);
      (starts.get(key(st.c[0])) || starts.set(key(st.c[0]), []).get(key(st.c[0]))).push(st); }
    const width = st => (st.two ? 2 : 1) * st.N * W;
    const shift = (trunk, tp, branches, atStart) => {
      if (tp.z < 2) return;                              // near the ground the merged road surface already joins them
      // trunk frame at the node; branch side from where it is ~25 m along
      const rx = tp.rx, ry = tp.ry, side = b => { const Q = b.Q, i = atStart ? Math.min(Q.length - 1, 16) : Math.max(0, Q.length - 17);
        return (Q[i].x - tp.x) * rx + (Q[i].y - tp.y) * ry; };
      const bs = branches.map(b => ({b, sd: side(b)})).sort((a, c) => a.sd - c.sd);
      const tot = bs.reduce((t, x) => t + width(x.b), 0), Wt = Math.max(width(trunk), tot);
      // outer branches line up with the trunk's outer edges; any width left over goes between them (a gore)
      const gap = bs.length > 1 ? (Wt - tot) / (bs.length - 1) : 0;
      let acc = bs.length > 1 ? -Wt / 2 : -tot / 2;
      for (const {b} of bs) {
        const off = acc + width(b) / 2; acc += width(b) + gap;
        if (Math.abs(off) < .2) continue;
        const Q = b.Q, n = Q.length;
        for (let j = 0; j < n; j++) { const p = Q[atStart ? j : n - 1 - j], d = Math.abs(p.s - Q[atStart ? 0 : n - 1].s); if (d > 45) break;
          const t = d / 45, k = 1 - t * t * (3 - 2 * t), sg = p.rx * rx + p.ry * ry < 0 ? -1 : 1;
          p.x += p.rx * sg * off * k; p.y += p.ry * sg * off * k; }
      }
      void Wt;
    };
    // the trunk: the widest road at the node that lines up with the branches (other roads may meet there too)
    const dirAt = (st, atStart) => { const Q = st.Q, a = atStart ? Q[0] : Q[Q.length - 1], b = atStart ? Q[Math.min(Q.length - 1, 8)] : Q[Math.max(0, Q.length - 9)];
      const dx = b.x - a.x, dy = b.y - a.y, l = Math.hypot(dx, dy) || 1; return [dx / l, dy / l]; };
    const pick = (cands, candAtStart, branches, brAtStart) => {
      const bd = branches.map(b => dirAt(b, brAtStart)), mx = bd.reduce((a, d) => [a[0] + d[0], a[1] + d[1]], [0, 0]);
      const ok = cands.filter(t => { const d = dirAt(t, candAtStart); return (d[0] * mx[0] + d[1] * mx[1]) / (Math.hypot(mx[0], mx[1]) || 1) < -.5; });
      return ok.sort((a, b) => width(b) - width(a))[0];
    };
    for (const [k, outs0] of starts) { const ins = ends.get(k) || []; if (!ins.length || outs0.length < 2) continue;
      const T = pick(ins, false, outs0, true); if (!T) continue;
      const td = dirAt(T, false), outs = outs0.filter(b => { const d = dirAt(b, true); return -(d[0] * td[0] + d[1] * td[1]) > .5; });
      if (outs.length >= 2) shift(T, T.Q[T.Q.length - 1], outs, true); }
    for (const [k, ins0] of ends) { const outs = starts.get(k) || []; if (!outs.length || ins0.length < 2) continue;
      const T = pick(outs, true, ins0, false); if (!T) continue;
      const td = dirAt(T, true), ins = ins0.filter(b => { const d = dirAt(b, false); return -(d[0] * td[0] + d[1] * td[1]) > .5; });
      if (ins.length >= 2) shift(T, T.Q[0], ins, false); }
  }
  // forks / merges: a branch starts with the cross-section of the road it splits from, turning into its own over ~15 m
  const nk = p => p[0].toFixed(6) + ',' + p[1].toFixed(6), atEnd = new Map(), atStart = new Map();
  const better = (m, k, st) => { const o = m.get(k); if (!o || st.prio > o.prio) m.set(k, st); };
  for (const st of S) if (!st.sunk && st.Q.length > 1) { better(atEnd, nk(st.c[st.c.length - 1]), st); better(atStart, nk(st.c[0]), st); }
  const blend = (p, f, t) => { const x = p.rx * (1 - t) + f[0] * t, y = p.ry * (1 - t) + f[1] * t, l = Math.hypot(x, y) || 1; p.rx = x / l; p.ry = y / l; };
  const NB = 10;
  for (const st of S) {
    if (st.sunk || st.Q.length < 2) continue; const Q = st.Q, L = Q.length - 1;
    const tr = atEnd.get(nk(st.c[0]));
    if (tr && tr !== st) { const e = tr.Q[tr.Q.length - 1], f = [e.rx, e.ry]; if (f[0] * Q[0].rx + f[1] * Q[0].ry > .3)
      for (let j = 0; j < Math.min(NB, Q.length); j++) blend(Q[j], f, 1 - j / NB); }
    const nx = atStart.get(nk(st.c[st.c.length - 1]));
    if (nx && nx !== st) { const f = [nx.Q[0].rx, nx.Q[0].ry]; if (f[0] * Q[L].rx + f[1] * Q[L].ry > .3)
      for (let j = 0; j < Math.min(NB, Q.length); j++) blend(Q[L - j], f, 1 - j / NB); }
  }
  // forks / merges: each deck runs ~12 m on into the deck it splits from / joins, as a fill surface tucked just
  // under it (no walls, kerbs or markings), so the square ends leave no notches, slits or end walls at the joint
  {
    const fwd = (Q, i) => { const p = Q[i], q = Q[i > 0 ? i - 1 : i + 1], s = i > 0 ? 1 : -1; let fx = p.ry, fy = -p.rx;
      if (((p.x - q.x) * fx + (p.y - q.y) * fy) * s < 0) { fx = -fx; fy = -fy; } return [fx, fy]; };
    // footprint of the real decks (before any extension): an extension point is kept only where it lies on another deck
    const fg = new Map(), fc = (x, y) => (Math.floor(x / 6) + 20000) * 40000 + Math.floor(y / 6) + 20000;
    for (const st of S) if (!st.sunk) for (const p of st.Q) if (p.z > .3) { const k = fc(p.x, p.y); (fg.get(k) || fg.set(k, []).get(k)).push([st, p, (st.two ? 2 : 1) * p.n * W / 2]); }
    const onOther = (me, x, y) => { const cx = Math.floor(x / 6), cy = Math.floor(y / 6);
      for (let a = -1; a <= 1; a++) for (let b = -1; b <= 1; b++) for (const [o, q, hw] of fg.get((cx + a + 20000) * 40000 + cy + b + 20000) || []) {
        if (o === me) continue; const dx = x - q.x, dy = y - q.y;
        if (Math.abs(dx * q.rx + dy * q.ry) < hw - 1 && Math.abs(dx * q.ry - dy * q.rx) <= STEP) return true; }
      return false; };
    const touching = new Map();
    for (const st of S) if (!st.sunk && st.Q.length > 1) for (const k of [nk(st.c[0]), nk(st.c[st.c.length - 1])]) (touching.get(k) || touching.set(k, []).get(k)).push(st);
    for (const st of S) {
      if (st.sunk || st.Q.length < 2) continue;
      const add = (Q, end, f) => { const p = Q[end], out = [], sg = end === 0 ? -1 : 1;
        for (let d = STEP; d <= 12; d += STEP) { const x = p.x + f[0] * d, y = p.y + f[1] * d; if (!onOther(st, x, y)) break;
          out.push(Object.assign({}, p, {x, y, s: p.s + sg * d, ext: true})); }
        return out; };
      const Q = st.Q;
      const other = k => (touching.get(k) || []).some(o => o !== st && Math.abs(o.Q[0].z - st.Q[0].z) < 40);
      const e0 = other(nk(st.c[0])) && Q[0].z > .3, e1 = other(nk(st.c[st.c.length - 1])) && Q[Q.length - 1].z > .3;
      if (e0) { const f = fwd(Q, 0); st.Q = add(Q, 0, f).reverse().concat(Q); }
      if (e1) { const Q2 = st.Q, f = fwd(Q2, Q2.length - 1); st.Q = Q2.concat(add(Q2, Q2.length - 1, f)); }
    }
  }
  for (const st of S) for (const p of st.Q) p.hw = st.sunk ? st.half : (st.two ? 2 : 1) * p.n * W / 2 + .3;
  // where one deck runs on into another of a different width, taper its width over the last 25 m to match, so the
  // join is flush (no ledge or wall across the part that is wider)
  {
    const at = new Map();
    for (const st of S) if (!st.sunk && st.Q.length > 1) {
      const Q = st.Q, a = Q.find(p => !p.ext) || Q[0], b = [...Q].reverse().find(p => !p.ext) || Q[Q.length - 1];
      for (const [k, p, s0] of [[nk(st.c[0]), a, true], [nk(st.c[st.c.length - 1]), b, false]]) (at.get(k) || at.set(k, []).get(k)).push({st, p, s0});
    }
    // every deck end at a node narrows to the deck that continues most nearly straight on from it (any number of
    // decks may meet there): a wide deck no longer ends square beyond a narrower one carrying on
    const dirAway = it => { const Q = it.st.Q.filter(p => !p.ext), n = Q.length, a = it.s0 ? Q[0] : Q[n - 1], b = it.s0 ? Q[Math.min(n - 1, 8)] : Q[Math.max(0, n - 9)];
      const dx = b.x - a.x, dy = b.y - a.y, l = Math.hypot(dx, dy) || 1; return [dx / l, dy / l]; };
    for (const list of at.values()) {
      if (list.length < 2) continue;
      const dirs = list.map(dirAway);
      list.forEach((A, i) => {
        let best = -1, bd = .5;                            // straight on: the other road leaves the node the opposite way
        list.forEach((B, j) => { if (i === j) return; const d = -(dirs[i][0] * dirs[j][0] + dirs[i][1] * dirs[j][1]); if (d > bd) { bd = d; best = j; } });
        if (best < 0) return;
        const target = list[best].p.hw; if (A.p.hw - target < .3) return;
        const Q = A.st.Q, n = Q.length, s0 = A.s0 ? Q[0].s : Q[n - 1].s;
        for (const p of Q) { const d = Math.abs(p.s - s0); if (d > 25) continue; const t = d / 25, k = t * t * (3 - 2 * t); p.hw = Math.min(p.hw, target + (p.hw - target) * k); }
      });
    }
  }
  // junction tests on the dense points; only points with another structure within ~25 m pay for them
  const grid = new Map(), cells = new Map(), cell = (x, y) => (Math.floor(x / 4) + 20000) * 40000 + Math.floor(y / 4) + 20000;
  for (const st of S) if (!st.sunk) for (const p of st.Q) if (p.z > .3) {
    const k = cell(p.x, p.y); (grid.get(k) || grid.set(k, []).get(k)).push([st, p]);
    (cells.get(k) || cells.set(k, new Set()).get(k)).add(st.i); }
  const near = (me, p) => { const cx = Math.floor(p.x / 4), cy = Math.floor(p.y / 4);
    for (let a = -6; a <= 6; a++) for (let b = -6; b <= 6; b++) { const s = cells.get((cx + a + 20000) * 40000 + cy + b + 20000); if (s && (s.size > 1 || !s.has(me.i))) return true; }
    return false; };
  const onDeck = (me, x, y, z, pri, pad = 0) => {
    const cx = Math.floor(x / 4), cy = Math.floor(y / 4);
    for (let a = -3; a <= 3; a++) for (let b = -3; b <= 3; b++) { const l = grid.get((cx + a + 20000) * 40000 + cy + b + 20000); if (l) for (const [o, q] of l) {
      if (o === me || pri && (o.prio < me.prio || o.prio === me.prio && o.i < me.i)) continue;
      if (Math.abs(q.z - z) > 1.8) continue;
      const dx = x - q.x, dy = y - q.y, lat = Math.abs(dx * q.rx + dy * q.ry), lon = Math.abs(dx * q.ry - dy * q.rx);
      if (lat < q.hw + pad && lon <= STEP * .75) return true;
    } }
    return false;
  };
  // gore areas: where a ramp runs inside another deck's footprint a little below it (it is really still on that deck),
  // lift it onto the deck, then let the lift fade along the ramp at a 6 % grade so it leaves without a step
  {
    const ends = st => [nk(st.c[0]), nk(st.c[st.c.length - 1])], linked = (a, b) => { const A = ends(a), B = ends(b); return A.some(k => B.includes(k)); };
    const lift = new Map();
    for (const st of S) {
      if (st.sunk || st.Q.length < 2) continue;
      const D = st.Q, d = new Float64Array(D.length); let any = false;
      D.forEach((p, i) => {
        if (p.z <= .3 || !near(st, p)) return;
        const cx = Math.floor(p.x / 4), cy = Math.floor(p.y / 4);
        for (let a = -3; a <= 3; a++) for (let b = -3; b <= 3; b++) { const l = grid.get((cx + a + 20000) * 40000 + cy + b + 20000); if (l) for (const [o, q] of l) {
          if (o === st || q.z <= p.z + .05 || q.z - p.z > 3.2 || !linked(st, o)) continue;   // only a ramp joined to that deck
          const dx = p.x - q.x, dy = p.y - q.y, lat = Math.abs(dx * q.rx + dy * q.ry), lon = Math.abs(dx * q.ry - dy * q.rx);
          if (lat < q.hw - p.hw * .25 && lon <= STEP) { d[i] = Math.max(d[i], q.z - p.z); any = true; }
        } }
      });
      if (!any) continue;
      const ds = i => Math.hypot(D[i].x - D[i - 1].x, D[i].y - D[i - 1].y);
      for (let i = 1; i < D.length; i++) d[i] = Math.max(d[i], d[i - 1] - .06 * ds(i));
      for (let i = D.length - 2; i >= 0; i--) d[i] = Math.max(d[i], d[i + 1] - .06 * ds(i + 1));
      lift.set(st, d);
    }
    for (const [st, d] of lift) st.Q.forEach((p, i) => { p.z += d[i]; });
  }
  const WO = Writer(), WT = Writer(), chunks = [];
  for (const st of S) {
    if (st.Q.length < 2) continue;
    const o0 = WO.n, t0 = WT.n, D = st.Q;
    if (st.sunk) {   // underpass / tunnel: the road itself is a ground layer; low walls here beside its way down and up, not where other roads cross over it
      const half = st.half, walls = p => Math.min(.8, .3 * -p.z), parts = []; let run = null;
      for (const p of st.covered ? [] : D) if (p.z < -.2 && p.z > -3.6) (run || parts[parts.push(run = []) - 1]).push(p); else run = null;
      for (const part of parts) if (part.length > 1) { const Q = simplify(part, p => 0);
      for (const side of [-1, 1]) {
        wall(WO, Q, side * (half + .4), () => BURY, walls, conc, side); wall(WO, Q, side * half, () => BURY, walls, conc, -side);
        surface(WO, Q.map(p => Object.assign({}, p, {z: walls(p)})), side > 0 ? half : -half - .4, side > 0 ? half + .4 : -half, 0, conc);
      }
      }
    } else {
      const bnd = !(st.cls > 4 && st.N < 2) ? boundaries(st.N, st.two, W) : [];
      for (const p of D) {
        const nr = p.z > .3 && near(st, p);
        p.under = nr && onDeck(st, p.x, p.y, p.z, true, -.2);
        p.fl = !(nr && onDeck(st, p.x - p.rx * (p.hw + PAR_W / 2), p.y - p.ry * (p.hw + PAR_W / 2), p.z, false, .4));
        p.fr = !(nr && onDeck(st, p.x + p.rx * (p.hw + PAR_W / 2), p.y + p.ry * (p.hw + PAR_W / 2), p.z, false, .4));
        p.mk = nr ? bnd.map(([o]) => Math.abs(o) < p.hw - .35 && !onDeck(st, p.x + p.rx * o, p.y + p.ry * o, p.z, true, -.1)).join() : '';
        p.pk = !(nr && onDeck(st, p.x, p.y, p.z, true));
        if (p.under) p.z -= .05;   // tucks under the bigger deck it merges into: one continuous surface, no flicker
        if (p.ext) { p.under = true; p.fl = p.fr = false; p.mk = bnd.map(() => false).join(); p.pk = false; p.z -= .12; }
      }
      for (const p of D) if (p.z > .05) { const k = dcell(p.x, p.y); (DECK.get(k) || DECK.set(k, []).get(k)).push([p.x, p.y, p.z, p.rx, p.ry, p.hw]); }
      // only the raised part is a structure (plus one point either side); the ground part is an ordinary road layer
      D.forEach((p, i) => p.on = p.z > .05 || (D[i - 1] && D[i - 1].z > .05) || (D[i + 1] && D[i + 1].z > .05));
      const Q = simplify(D, p => [p.on, p.under, p.fl, p.fr, p.mk, p.pk, p.z > .05, p.z >= CLEAR].join());
      // wall bottoms: under the slab where the deck is high enough to be open (piers), into the ground where it is an
      // embankment. Where one turns into the other the span side wins and an abutment face closes the embankment end.
      const open = p => p.z >= CLEAR, up = p => Math.max(0, p.z);
      Q.forEach((p, i) => { const n = Q[i + 1], q = Q[i - 1]; p.span = open(p) || (n && open(n)) || (q && open(q)); });
      const bot = p => p.span ? p.z - SLAB : BURY;
      // just past this point (along the face normal), across the deck, is there another structure at about this height?
      const intoDeck = (p, nm) => near(st, p) && [-.6, 0, .6].some(t => onDeck(st, p.x + nm[0] * 2.5 + p.rx * p.hw * t, p.y + nm[1] * 2.5 + p.ry * p.hw * t, p.z, false, .3));
      const H = p => p.hw, nH = p => -p.hw, HP = p => p.hw + PAR_W, nHP = p => -p.hw - PAR_W;
      if (!DK) {   // without the merged decks (still loading): each piece builds its own deck, walls and ends
      surface(WO, Q, nH, H, 0, asphalt, 1, (a, b) => a.on && b.on);
      for (const side of [-1, 1]) {   // parapets, split into runs where nothing else is in the way
        let run = [];
        const flush = () => { if (run.length > 1) {
          wall(WO, run, side > 0 ? HP : nHP, bot, p => up(p) + PAR_H, conc, side);
          wall(WO, run, side > 0 ? H : nH, up, p => up(p) + PAR_H, conc, -side);
          surface(WO, run, side > 0 ? H : nHP, side > 0 ? HP : nH, PAR_H, conc); } run = []; };
        for (const p of Q) { if (p.on && p.z > .6 && (side > 0 ? p.fr : p.fl)) run.push(p); else flush(); } flush();   // no walls on a deck barely off the ground
      }
      // embankment <-> open span: a vertical face from the ground up to the slab across the whole width
      for (let i = 1; i < Q.length; i++) { const a = Q[i - 1], b = Q[i]; if (open(a) === open(b) || !a.on || !b.on || a.under || b.under) continue;
        const p = open(a) ? b : a, f = open(a) ? -1 : 1;
        if (intoDeck(p, [p.ry * f, -p.rx * f, 0])) continue;
        quad(WO, off(p, nHP, BURY), off(p, HP, BURY), off(p, HP, p.z - SLAB), off(p, nHP, p.z - SLAB), [p.ry * f, -p.rx * f, 0], conc, 1); }
      // abutments: each end of a raised run is closed down into the ground (no slit under a ramp foot or a deck end)
      Q.forEach((p, i) => { if (!p.on || p.under || p.z >= CLEAR) return; const st0 = !Q[i - 1] || !Q[i - 1].on, en = !Q[i + 1] || !Q[i + 1].on; if (!st0 && !en) return;
        const f = st0 ? -1 : 1, nm = [p.ry * f, -p.rx * f, 0];
        if (intoDeck(p, nm)) return;                   // the run continues as another deck (a merge / fork): no end wall
        quad(WO, off(p, nHP, BURY), off(p, HP, BURY), off(p, HP, up(p)), off(p, nHP, up(p)), nm, conc, 1); });
      for (let i = 1; i < Q.length; i++) { const a = Q[i - 1], b = Q[i]; if (!a.span || !b.span || !a.on || !b.on || a.under && b.under) continue;
        quad(WO, off(a, nHP, bot(a)), off(a, HP, bot(a)), off(b, HP, bot(b)), off(b, nHP, bot(b)), [0, 0, -1], under_c, 1); }
      }
      // lane markings: solid edges, 3 m dashes / 6 m gaps between lanes
      bnd.forEach(([o, dash], bi) => {
        const okp = p => !p.under && !p.ext && (p.z > .3) && Math.abs(o) < p.hw - .35 && (!p.mk || p.mk.split(',')[bi] === 'true');
        const draw = (a, b) => { const p1 = off(a, o - .075, a.z + .02), p2 = off(b, o - .075, b.z + .02), p3 = off(b, o + .075, b.z + .02), p4 = off(a, o + .075, a.z + .02);
          quad(WO, p1, p2, p3, p4, [0, 0, 1], mark, 1); };
        if (dash) along(Q, 9, 3, (a, b, i) => { if (okp(Q[i - 1]) && okp(Q[i])) draw(a, b); });
        else for (let i = 1; i < Q.length; i++) if (okp(Q[i - 1]) && okp(Q[i])) draw(Q[i - 1], Q[i]);
      });
      // round piers every ~24 m under the open deck
      along(Q, 24, .01, (a, b, i) => { const A = Q[i - 1], B = Q[i];
        if (a.z >= CLEAR + .5 && A.pk && B.pk && !A.under) pier(WO, a, Math.min(.9, a.hw / 3), a.z - SLAB, conc); });
    }
    let mx = 1e9, my = 1e9, Mx = -1e9, My = -1e9;
    for (const p of D) { mx = Math.min(mx, p.x); my = Math.min(my, p.y); Mx = Math.max(Mx, p.x); My = Math.max(My, p.y); }
    chunks.push([o0, WO.n, t0, WT.n, mx - 30, my - 30, Mx + 30, My + 30]);
  }
  if (DK) { const t0 = WT.n; buildDecks(WO, chunks, asphalt, conc, under_c); chunks.forEach(c => { if (c[2] === 0 && c[3] === 0) { c[2] = WT.n; c[3] = WT.n; } }); void t0; }
  return {O: WO.out(), T: WT.out(), chunks};
}

// ---- navigation strips: the route lane by level and the allowed lanes, with chevrons
function buildStrips(items) {
  const WO = Writer(), WT = Writer();
  for (const st of items) {
    if (!st.pts || st.pts.length < 2) continue;
    const D = dense(st.pts.map(p => [p[0], p[1]]), st.pts.map(p => p[2]));
    for (const p of D) { p.hw = st.half;
      const dz = p.z > -.3 ? deckZ(p.x, p.y, Math.max(0, p.z)) : null;   // any deck surface at (or a little above) this level          // on a deck: its real (welded, blended) surface
      p.z = dz != null ? Math.max(dz, p.z) + .08 : Math.max(0, p.z) + .12; }   // ground and underpass: just above the drawn road
    // at level changes (ramp feet, deck ends) the deck surface is a smoothed curve: take the highest surface within
    // ~4.5 m either side, so the strip never dips under the deck for a few metres there
    { const z0 = D.map(p => p.z); D.forEach((p, i) => { let m = z0[i]; for (let j = Math.max(0, i - 3); j <= Math.min(D.length - 1, i + 3); j++) m = Math.max(m, z0[j]); p.z = m; }); }
    const Q = simplify(D, p => p.hw > 0), w = st.alpha ? WT : WO, col = hex(st.col), al = st.alpha || 1;
    surface(w, Q, p => -p.hw, p => p.hw, 0, col, al, (a, b) => a.hw > 0 && b.hw > 0);
    if (st.chev) along(Q, 9, .01, a => {   // a chevron every 9 m pointing the way
      if (!(a.hw > 0)) return;
      const fx = a.ry, fy = -a.rx, h = a.z + .015, W = st.half * .62, white = [1, 1, 1], A = Math.max(al, .9);
      const P = (x, y) => [x, y, h];
      const tip = P(a.x + fx * 1.3, a.y + fy * 1.3), l = P(a.x - fx * .5 - a.rx * W, a.y - fy * .5 - a.ry * W), r = P(a.x - fx * .5 + a.rx * W, a.y - fy * .5 + a.ry * W);
      const nl = P(a.x - a.rx * W * .45, a.y - a.ry * W * .45), nr = P(a.x + a.rx * W * .45, a.y + a.ry * W * .45);
      tri(w, tip, l, nl, [0, 0, 1], white, A); tri(w, tip, nr, r, [0, 0, 1], white, A);
    });
  }
  return {O: WO.out(), T: WT.out(), chunks: null};
}

async function run(kind, id, items, col, W, part) {
  const t = performance.now();
  const r = kind === 's' ? buildStructs(items, col, W) : buildStrips(items);
  postMessage({kind, id, part, O: {buf: r.O.buf, n: r.O.n}, T: {buf: r.T.buf, n: r.T.n}, chunks: r.chunks,
    stats: {items: items.length, build_ms: Math.round(performance.now() - t), verts: r.O.n + r.T.n}}, [r.O.buf, r.T.buf]);
}
// street furniture: one instance per object [x, y, z (deck height), heading (rad), scale, phase], sorted
// into 250 m cells so the renderer only draws the cells near the camera
function furniture(id, F) {
  const by = {};
  for (const [k, rows] of Object.entries(F)) for (const r of rows) { const [x, y] = local(r[0], r[1]);
    (by[k] = by[k] || []).push({x, y, z: r[2], h: r[3] * Math.PI / 180, sc: r[4], ph: r[5], cell: (Math.floor(x / 250) + 1000) * 8000 + Math.floor(y / 250) + 1000}); }
  const models = {}, tr = [];
  for (const [k, list] of Object.entries(by)) {
    list.sort((a, b) => a.cell - b.cell);
    const inst = new Float32Array(list.length * 6), chunks = [];
    list.forEach((o, i) => { inst.set([o.x, o.y, o.z, o.h, o.sc, o.ph], i * 6);
      const c = chunks[chunks.length - 1];
      if (!c || c.cell !== o.cell) chunks.push({cell: o.cell, s: i, n: 1, box: [o.x, o.y, o.x, o.y]});
      else { c.n++; c.box = [Math.min(c.box[0], o.x), Math.min(c.box[1], o.y), Math.max(c.box[2], o.x), Math.max(c.box[3], o.y)]; } });
    models[k] = {inst, n: list.length, chunks: chunks.map(c => [c.s, c.n, ...c.box])}; tr.push(inst.buffer);
  }
  postMessage({kind: 'f', id, models}, tr);
}
// structures: the ones around the view first (on screen in about a second), then all of them
let latest = {};
onmessage = async e => {
  const {kind, id, items, col, W, near} = e.data;
  if (e.data.o) origin(e.data.o);
  if (e.data.decks) DK = e.data.decks;
  latest[kind] = id;
  if (kind === 'f') return furniture(id, items);
  if (kind === 'd') {   // real deck surface (after welds / gore lifts) under route points [lat, lon, z]
    const h = new Float32Array(items.length);
    items.forEach(([la, lo, z], i) => { const [x, y] = local(la, lo), d = z > -.3 ? deckZ(x, y, Math.max(0, z)) : null; h[i] = d != null ? Math.max(d, z) : z; });
    postMessage({kind, id, h}, [h.buffer]); return;
  }
  if (kind === 's' && near) {
    const R = 3500, close = items.filter(it => it.c.some(q => Math.hypot((q[0] - near[0]) * 111320, (q[1] - near[1]) * 111320 * Math.cos(near[0] * Math.PI / 180)) < R));
    if (close.length < items.length) { await run(kind, id, close, col, W, 'near'); if (latest[kind] !== id) return; }
  }
  if (kind === 'n') lastStrips = e.data;
  await run(kind, id, items, col, W, 'all');
  // structures changed under existing route strips: rebuild them on the new deck surface
  if (kind === 's' && lastStrips && latest.n === lastStrips.id) { const d = lastStrips; await run('n', d.id, d.items, d.col, d.W, 'all'); }
};
let lastStrips = null;
