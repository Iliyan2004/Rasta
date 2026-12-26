// Rasta: carpool. A driver offers the free seats of a route at a price of their own; whoever goes the same way sees the offer, asks for a
// seat or doesn't, and the driver says yes or no. After a yes the pickup and the drop-off are stops of the driver's route.
//
// People find each other through a shared server (Firestore; its access rules are in server/firestore.rules). It gets as little as possible:
// a first name, the route with both ends cut off and rounded to 100 m, and the price. The exact pickup, the phone numbers and the number
// plate can be read only by the other one, and only after a yes. The server's address comes from data/map_config.json; without it the same
// screens work with two made-up people, marked as examples.
'use strict';

const Carpool = (() => {
  const CELL = .02, MIN = 60e3, HOUR = 3600e3, DAY = 864e5, OK = 'yes', NO = 'no', ASKED = 'asked', GONE = 'gone';
  const rs = n => n ? 'Rs ' + n.toLocaleString() : 'Free', at = ms => new Date(ms).toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'});
  const round = (v, n = 1000) => Math.round(v * n) / n, first = n => (n || '').trim().split(/\s+/)[0].slice(0, 20);
  const day = ms => Math.floor((ms + 5 * HOUR) / DAY), cell = (d, la, lo) => `${d}|${Math.floor(la / CELL)}|${Math.floor(lo / CELL)}`;
  // both phones work the same four digits out of the request, so nobody has to send them
  const code = id => { let h = 7; for (const c of id) h = (h * 31 + c.charCodeAt(0)) % 9000; return String(1000 + h); };

  // =================================================================== the server
  const enc = v => v === null ? {nullValue: null} : typeof v === 'string' ? {stringValue: v} : typeof v === 'boolean' ? {booleanValue: v} : Array.isArray(v) ? {arrayValue: {values: v.map(enc)}}
    : Number.isInteger(v) ? {integerValue: String(v)} : {doubleValue: v};
  const dec = f => Object.fromEntries(Object.entries(f || {}).map(([k, v]) => [k, 'integerValue' in v ? +v.integerValue : 'arrayValue' in v ? (v.arrayValue.values || []).map(x => dec({x}).x) : Object.values(v)[0]]));
  function firestore(C) {
    const docs = `projects/${C.project}/databases/(default)/documents`, root = `${C.host || 'https://firestore.googleapis.com'}/v1/${docs}`;
    let me_ = LS.get('poolLogin', null), going = null;
    const send = async (url, body, token) => {
      const r = await fetch(url, {method: body ? 'POST' : 'GET', headers: Object.assign({}, body && {'Content-Type': 'application/json'}, token && {Authorization: 'Bearer ' + token}), body: body && JSON.stringify(body)}), j = await r.json().catch(() => ({}));
      if (!r.ok) throw Object.assign(Error((Array.isArray(j) ? j[0] : j).error?.message || r.status), {code: r.status}); return j;
    };
    // nobody signs up: every phone gets a nameless account of its own the first time
    async function login() {
      if (me_ && me_.till > Date.now() + MIN) return me_;
      const fresh = () => send(`https://identitytoolkit.googleapis.com/v1/accounts:signUp?key=${C.key}`, {returnSecureToken: true});
      const j = me_ ? await send(`https://securetoken.googleapis.com/v1/token?key=${C.key}`, {grant_type: 'refresh_token', refresh_token: me_.refresh}).catch(e => { if (e.code === 400) return fresh(); throw e; }) : await fresh();
      me_ = {token: j.id_token || j.idToken, refresh: j.refresh_token || j.refreshToken, uid: j.user_id || j.localId, till: Date.now() + 1000 * (j.expires_in || j.expiresIn)}; LS.set('poolLogin', me_); return me_;
    }
    const who = () => going = going || login().finally(() => going = null);
    const ask = async (path, body) => send(root + path, body, (await who()).token);
    const get = path => ask('/' + path).then(d => dec(d.fields)).catch(e => { if (e.code === 404) return null; throw e; });
    const make = (path, o) => ({update: {name: `${docs}/${path}`, fields: Object.fromEntries(Object.entries(o).map(([k, v]) => [k, enc(v)]))}, currentDocument: {exists: false}});
    const change = (path, o) => Object.assign(make(path, o), {updateMask: {fieldPaths: Object.keys(o)}, currentDocument: {exists: true}});
    const drop = path => ({delete: `${docs}/${path}`}), commit = writes => ask(':commit', {writes});
    const query = async (from, filters, limit) => (await ask(':runQuery', {structuredQuery: {from: [{collectionId: from}], limit, where: {compositeFilter: {op: 'AND', filters: filters.map(([f, op, v]) => ({fieldFilter: {field: {fieldPath: f}, op, value: enc(v)}}))}}}}))
      .filter(x => x.document).map(x => Object.assign(dec(x.document.fields), {id: x.document.name.split('/').pop()}));
    return {
      uid: async () => (await who()).uid,
      find: cells => query('offers', [['cells', 'ARRAY_CONTAINS_ANY', cells]], 30),
      offer: async (id, o, contact) => { o.uid = (await who()).uid; await commit([make('offers/' + id, o), make(`offers/${id}/private/contact`, contact)]); },
      asks: async id => query('asks', [['offer', 'EQUAL', id], ['driver', 'EQUAL', (await who()).uid]], 30),
      answer: (r, yes, offer, seats) => commit([change('asks/' + r.id, {state: yes ? OK : NO}), change('offers/' + offer, {seats})]),
      seats: (id, seats) => commit([change('offers/' + id, {seats})]),
      exact: id => get(`asks/${id}/private/exact`),
      ask: async (o, a, exact) => { const uid = (await who()).uid, id = `${o.id}_${uid}`; await commit([make('asks/' + id, Object.assign({offer: o.id, driver: o.uid, rider: uid, state: ASKED}, a)), make(`asks/${id}/private/exact`, exact)]); return id; },
      state: async id => { const a = await get('asks/' + id); return a ? a.state : NO; },
      contact: id => get(`offers/${id}/private/contact`),
      leave: id => commit([change('asks/' + id, {state: GONE})]),
      close: async (id, riders, over) => { await commit(over ? riders.flatMap(r => [drop(`asks/${r.id}/private/exact`), drop('asks/' + r.id)]).concat([drop(`offers/${id}/private/contact`), drop('offers/' + id)])
        : riders.filter(r => r.state === OK || r.state === ASKED).map(r => change('asks/' + r.id, {state: NO})).concat([drop(`offers/${id}/private/contact`), drop('offers/' + id)])); },
      report: async (uid, ride) => commit([make('reports/' + crypto.randomUUID(), {by: (await who()).uid, about: uid, ride, at: Date.now()})])};
  }

  // The same without a server: two made-up drivers for whoever looks for a seat, one made-up rider for whoever offers some
  const example = (() => {
    let t0 = 0, r = null; const near = (p, m) => ({lat: round(p[0] + m / 111000, 1e5), lon: round(p[1] + m / 111000, 1e5)});
    const from = f => { const L_ = ride.line; return L_[Math.round((L_.length - 1) * f)]; };
    return {example: true, uid: async () => 'you',
      find: async () => { const x = routes[sel] || routes[0]; if (!x) return []; const p = pack(x, when()); return [['Ali', 'White Corolla', 1], ['Hina', 'Red Alto', .7]].map(([name, car, k], i) =>
        Object.assign({}, p, {id: `example${i}_${Date.now()}`, uid: `example${i}_${Date.now()}`, name, car, seats: 2 + i, rate: Math.round(share(x, 2) * k / 10) * 10 + 10, detour: 10, leave: when() + (i * 12 + 6) * MIN})); },
      offer: async () => { t0 = Date.now(); r = null; },
      asks: async id => { if (Date.now() - t0 < 6000 || ride.line.length < 5) return []; const a = near(from(.25), 200), b = near(from(.75), -200);
        return [r = r || {id: id + '_sara', rider: 'sara', name: 'Sara', state: ASKED, price: Math.round(ride.rate / 20) * 10, pick: [a.lat, a.lon], drop: [b.lat, b.lon]}]; },
      seats: async () => {}, answer: async (x, yes) => { if (r) r.state = yes ? OK : NO; }, exact: async () => ({pick: r.pick, drop: r.drop, phone: ''}),
      ask: async o => { t0 = Date.now(); return o.id + '_you'; }, state: async () => Date.now() - t0 > 4000 ? OK : ASKED, contact: async () => ({phone: '', plate: 'ABC 123'}),
      leave: async () => {}, close: async () => {}, report: async () => {}};
  })();
  const server = window.CFG && CFG.carpool ? firestore(CFG.carpool) : example;

  // =================================================================== the way of an offer
  // [lat, lon, minutes after leaving] every 200 m or more; what is sent has its ends cut off and is rounded
  function lineOf(r) {
    const c = r.coords, st = (r.steps || []).filter(s => s.d != null && s.t != null), total = r.km * 1000, step = Math.max(200, total / 600), out = []; let m = 0, next = 0, k = 0;
    const time = s => { while (k < st.length - 2 && st[k + 1].d <= s) k++; const a = st[k], b = st[k + 1]; return !a || !b || b.d <= a.d ? r.eta_s * s / total : a.t + (b.t - a.t) * Math.min(1, Math.max(0, (s - a.d) / (b.d - a.d))); };
    c.forEach((p, i) => { const q = i ? c[i - 1] : p, L_ = i ? dist(q, p) : 0;
      while (next <= m + L_) { const f = L_ ? (next - m) / L_ : 0; out.push([q[0] + (p[0] - q[0]) * f, q[1] + (p[1] - q[1]) * f, time(next) / 60]); next += step; } m += L_; });
    out.push([...c[c.length - 1], r.eta_s / 60]); return out;
  }
  function pack(r, leave) {
    const a = lineOf(r), cut = r.km > 3 ? Math.max(1, Math.ceil(300 / Math.max(200, r.km * 1000 / 600))) : 0, p = a.slice(cut, a.length - cut), cells = new Set();
    p.forEach(([la, lo, t]) => cells.add(cell(day(leave + t * MIN), la, lo)));
    return {line: p.map(([la, lo, t]) => `${la.toFixed(3)},${lo.toFixed(3)},${Math.round(t)}`).join(';'), cells: [...cells], m: Math.round(r.km * 1000), leave};
  }
  const unpack = o => o.line.split(';').map(x => x.split(',').map(Number));
  // where a place comes closest to a line, from its point i0 on: [metres away, metres along, minutes, point]
  function closest(line, p, i0 = 0) {
    let best = [1e9, 0, 0, 0], m = 0;
    for (let i = 1; i < line.length; i++) { const L_ = dist(line[i - 1], line[i]); if (i > i0) { const [d, f] = segDist(p, line[i - 1], line[i]); if (d < best[0]) best = [d, m + f * L_, line[i - 1][2] + f * (line[i][2] - line[i - 1][2]), i - 1]; } m += L_; }
    return best;
  }
  // minutes a pickup away from the route costs: there and back through side streets at 25 km/h, and a minute to get in
  const costs = d => 1 + (d < 60 ? 0 : 2 * d * 1.4 / 417);
  function match(o, pick, drop, want) {
    const line = unpack(o); if (line.length < 2) return null; const a = closest(line, pick), b = closest(line, drop, a[3]), ridden = b[1] - a[1], t = o.leave + a[2] * MIN;
    const extra = costs(a[0]) + costs(b[0]);
    if (o.seats < 1 || ridden < 500 || ridden < dist(pick, drop) * .7 || extra > o.detour + 2 || t < Math.max(Date.now(), want - 20 * MIN) || t > want + 3 * HOUR) return null;
    return Object.assign({}, o, {at: t, there: o.leave + b[2] * MIN, km: ridden / 1000, off: a[0], price: Math.round(o.rate * Math.min(1, ridden / o.m) / 10) * 10});
  }
  // what the fuel comes to when everybody in the car pays the same
  const share = (r, seats) => Math.round(((r.features || {}).fuel_pkr || 0) / (seats + 1) / 10) * 10;
  const when = () => { const v = leaveAt || ($('leave').value && $('leave').value !== '__arrive' ? new Date($('leave').value) : null); return v ? +v : Date.now(); };

  // =================================================================== my ride: the one I offer, or the one I asked for
  let ride = LS.get('ride', null); const blocked = () => LS.get('poolBlocked', []);
  const keep = r => { ride = r; LS.set('ride', r); Home.render(); };
  const drives = () => ride && ride.role === 'driver', taken = () => drives() ? ride.riders.filter(r => r.state === OK) : [];
  const goal = () => Nav.finalTo || to, ours = () => drives() && goal() && dist([goal().lat, goal().lon], [ride.to.lat, ride.to.lon]) < 300;
  const veh = () => MODES[ride.mode].veh();

  // the pickups and drop-offs still ahead, in the order the route comes past them
  const halts = r => [!r.got && {ride: r.id, what: 'got', name: `${r.name}'s pickup`, lat: r.pick[0], lon: r.pick[1]}, !r.out && {ride: r.id, what: 'out', name: `${r.name}'s drop-off`, lat: r.drop[0], lon: r.drop[1]}].filter(Boolean);
  function inOrder(others, riders) {
    const pos = new Map(), all = others.filter(Boolean).concat(riders.flatMap(halts)); const along = (p, i0) => closest(ride.line, [p.lat, p.lon], i0);
    riders.forEach(r => { const a = closest(ride.line, r.pick), b = closest(ride.line, r.drop, a[3]); all.forEach(p => { if (p.ride === r.id) pos.set(p, p.what === 'got' ? a[1] : b[1] + 1); }); });
    all.forEach(p => { if (!pos.has(p)) pos.set(p, along(p)[1]); }); return all.sort((a, b) => pos.get(a) - pos.get(b)).concat(others.filter(p => !p));
  }
  async function seconds(points) {      // the time it takes to go by all of them
    let t = 0; for (let i = 1; i < points.length; i++) { const r = await API(`route?o=${points[i - 1]}&d=${points[i]}&mode=drive&vehicle=${veh()}&driver=${S.driver}&alt=0&book=0`); if (!r || !r.eta_s) return null; t += r.eta_s; } return t;
  }
  async function extra(r) {
    const o = Nav.active && ours() ? me : ride.from ? [ride.from.lat, ride.from.lon] : ride.start, P = a => [o, ...a.map(p => [p.lat, p.lon]), [ride.to.lat, ride.to.lon]], old = Nav.active && ours() ? manual() : [];
    const [a, b] = [await seconds(P(inOrder(old, taken()))), await seconds(P(inOrder(old, taken().concat([r]))))]; return a && b ? Math.max(0, b - a) + 120 : null;
  }
  const manual = () => (Nav.route.via || []).filter(v => !v.p.ride && v.s > Nav.cur() + 30).map(v => v.p);

  // the stops of a route being planned, and of the one being driven
  const _compute = computeRoutes;
  computeRoutes = async function () {
    stops = stops.filter(p => !p || !p.ride); if (ours() && MODES[mode].mode === 'drive' && taken().length) stops = inOrder(stops, taken()); return _compute();
  };
  const _fromHere = Nav.fromHere;
  Nav.fromHere = function () { if (!ours() || this.finalTo || !taken().some(r => !r.out)) return _fromHere.call(this); return planStops(me, inOrder(manual(), taken()), to); };
  const _stop = Nav.stop;
  Nav.stop = function (arrived) { const over = arrived && ours() && !this.finalTo; _stop.call(this, arrived); if (over) close(true); };
  // the rest of the way with nobody to pick up or drop off any more
  const alone = () => { Nav.route.via = (Nav.route.via || []).filter(v => !v.p.ride); return _fromHere.call(Nav); };
  async function join(what) {
    if (Nav.active && ours() && !Nav.finalTo) { const past = Nav.t0, r = taken().some(x => !x.out) ? await Nav.fromHere() : await alone(); if (r && r.coords && Nav.active) { Nav.start(r); Nav.t0 = past; } }
    else if (state === 'directions' && ours()) computeRoutes();
    done(what);
  }

  // =================================================================== offering seats
  const form = (id, label, attr) => `<label class="row set plain"><span class="t">${label}</span><input id="${id}" ${attr}></label>`;
  const seg = (id, o, v) => `<div class="seg" id="${id}">${o.map(([k, n]) => `<button data-v="${k}" class="${k === v ? 'on' : ''}">${n}</button>`).join('')}</div>`;
  const picks = (id, f) => { $(id).onclick = e => { const b = e.target.closest('button'); if (!b) return; $(id).querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b)); f(+b.dataset.v); }; };
  const known = driver => `<div class="group">${form('plName', 'First name', `placeholder="Shown to others" maxlength="20" autocomplete="given-name" value="${esc(first(S.name))}"`)}${form('plTel', 'Phone', `type="tel" placeholder="Only after a yes" maxlength="20" autocomplete="tel" value="${esc(S.phone || '')}"`)}
    ${driver ? form('plPlate', 'Number plate', `placeholder="Only after a yes" maxlength="14" autocapitalize="characters" value="${esc(S.plate || '')}"`) : ''}</div>`;
  // the field being typed in stays above the keyboard
  document.addEventListener('focusin', e => { if (e.target.matches('#poolPanel input')) setTimeout(() => e.target.scrollIntoView({block: 'center'}), 400); });
  function learn(driver) {
    const n = first($('plName').value), t = $('plTel').value.replace(/[^+\d]/g, ''); if (!n) { $('plName').focus(); return toast('Your first name is missing'); }
    if (!server.example && t.replace(/\D/g, '').length < 7) { $('plTel').focus(); return toast('Your phone number is missing'); }
    if (!first(S.name) || first(S.name) !== n) S.name = n; S.phone = t; if (driver) S.plate = $('plPlate').value.trim().toUpperCase(); saveS(); initial(); return true;
  }
  const note = t => `<div class="note" style="margin:0 16px 12px">${t}</div>`, tries = server.example ? note('An example: no other people see this until the shared server is connected.') : '';
  function offerPanel() {
    const r = routes[sel]; if (!r) return; const bike = MODES[mode].veh() === 'motorcycle', now = when() - Date.now() < 2 * MIN, fuel = Math.round((r.features || {}).fuel_pkr || 0);
    let seats = bike ? 1 : 3, detour = 10, own = false, rate = share(r, seats);
    const el = panel('poolPanel', 'Offer seats', `<div class="group"><div class="info">${ic('flag')}<div><b>${esc(to.name)}</b><br><span class="sub">${esc(viaName(r) || 'Local roads')} · ${fmtT(r.eta_s)}</span></div></div>
        <label class="row set plain"><span class="t">Leave</span>${now ? `<select id="plWhen"><option value="0">Now</option><option value="15" selected>In 15mins</option><option value="30">In 30mins</option><option value="60">In 1hr</option></select>` : `<span class="r">${at(when())}</span>`}</label></div>
      <h3>Price for a seat, all the way</h3><div class="price"><button class="btn" id="plLess" aria-label="Less">${ic('minus')}</button><label>Rs<input id="plRate" type="number" inputmode="numeric" min="0" max="20000"></label><button class="btn" id="plMore" aria-label="More">${ic('plus')}</button></div><div class="note" id="plWhy" style="margin:8px 16px 0"></div>
      ${bike ? '' : `<h3>Free seats</h3>${seg('plSeats', [[1, 1], [2, 2], [3, 3], [4, 4]], seats)}`}<h3>Longest detour for a pickup</h3>${seg('plDetour', [[5, '5mins'], [10, '10mins'], [15, '15mins']], detour)}
      <h3>You</h3>${known(true)}${tries}<button class="btn primary wide" id="plGo">Offer ${bike ? 'the seat' : 'the seats'}</button>`);
    const show_ = () => { $('plRate').value = rate; $('plWhy').textContent = `The fuel for this way is about ${rs(fuel)}. Shared by everybody in the ${bike ? 'saddle' : 'car'} that is ${rs(share(r, seats))} each. Who rides half of the way pays half.`; }; show_();
    const set = v => { own = true; rate = Math.min(20000, Math.max(0, Math.round(v) || 0)); show_(); };
    $('plLess').onclick = () => set(rate - (rate > 500 ? 50 : 10)); $('plMore').onclick = () => set(rate + (rate >= 500 ? 50 : 10)); $('plRate').onchange = e => /^\d+$/.test(e.target.value.trim()) ? set(+e.target.value) : show_();      // nothing typed: the price stays
    if (!bike) picks('plSeats', v => { seats = v; if (!own) rate = share(r, seats); show_(); }); picks('plDetour', v => detour = v);
    $('plGo').onclick = async e => {
      if (ride) { return toast('You already have a ride. End it first'); } if (!learn(true)) return; e.target.disabled = true;
      const leave = now ? Date.now() + $('plWhen').value * MIN : when(), id = crypto.randomUUID(), p = pack(r, leave), ends = Math.round(leave + r.eta_s * 1000 + 2 * HOUR);
      const car = bike ? 'Motorcycle' : S.myCar ? `${S.myCar.make} ${S.myCar.model}` : S.vehColour ? S.vehColour[0].toUpperCase() + S.vehColour.slice(1) + ' car' : (VEH[S.vehicle] || 'Car').replace('Petrol car', 'Car');
      const mine = {role: 'driver', id, to: {name: to.name, lat: to.lat, lon: to.lon, cat: to.cat, sub: to.sub}, from: from && !from.me ? from : null, start: origin(), mode, leave, ends, rate, seats, left: seats, detour, line: lineOf(r), riders: []};
      try { await server.offer(id, Object.assign(p, {leave: Math.round(leave), ends, name: first(S.name), car: car.slice(0, 40), seats, rate, detour}), {phone: S.phone || '', plate: S.plate || ''}); }
      catch (x) { e.target.disabled = false; return toast(why(x)); }
      keep(mine); el.hidden = true; done('Your seats are on offer'); draw(); tick(true);
    };
  }
  const why = e => /fetch|load failed|network/i.test(e.message) ? 'No internet. Try again when you are connected' : e.code === 429 ? 'Too many people are using carpool right now' : 'That did not work. Please try again';

  // =================================================================== looking for a seat
  let found = [], asked = '', trouble = '';
  async function look() {
    if (!to || state !== 'directions' || ride && !drives()) return; const pick = origin(), drop = [to.lat, to.lon], want = when(), k = [pick.map(x => round(x)), drop, Math.round(want / 5 / MIN)].join(); if (k === asked) return; asked = k;
    const d = day(want), cells = []; for (const i of [-1, 0, 1]) for (const j of [-1, 0, 1]) cells.push(cell(d, pick[0] + i * CELL, pick[1] + j * CELL));
    try { const a = await server.find(cells), uid = await server.uid(), no = blocked(); if (k !== asked) return; trouble = '';
      found = a.filter(o => o.uid !== uid && !no.includes(o.uid) && !no.includes(o.id)).map(o => match(o, pick, drop, want)).filter(Boolean).sort((x, y) => x.at - y.at).slice(0, 5); }
    catch (e) { if (k !== asked) return; found = []; trouble = why(e); setTimeout(() => { if (asked === k) asked = ''; }, 20000); }
    draw();
  }
  const save = o => o.km * .186;      // kg of CO2, against going alone in a petrol car
  function askPanel(o) {
    const el = panel('poolPanel', `Ride with ${esc(o.name)}`, `<div class="group"><div class="info">${ic('car-profile')}<div><b>${esc(o.car)}</b><br><span class="sub">${o.seats} seat${o.seats > 1 ? 's' : ''} free</span></div><b class="fare">${rs(o.price)}</b></div>
        <div class="info">${ic('clock')}<div>Picks you up around <b>${at(o.at)}</b><br><span class="sub">There around ${at(o.there)}</span></div></div><div class="info">${ic('leaf')}<div>${fmtCO2(save(o))} of CO₂ less than driving there alone</div></div></div>
      <h3>You</h3>${known(false)}${tries || note(`You pay ${esc(o.name)} yourself. ${esc(o.name)} sees roughly where you are now, and the exact place after saying yes.`)}<div class="btns two"><button class="btn" id="plNo">No thanks</button><button class="btn primary" id="plGo">Ask for a seat</button></div>`);
    $('plNo').onclick = () => { el.hidden = true; };
    $('plGo').onclick = async e => {
      if (ride) return toast('You already have a ride. End it first'); if (!learn(false)) return; e.target.disabled = true; const p = origin(), q = [to.lat, to.lon];
      let id; try { id = await server.ask(o, {name: first(S.name), price: o.price, pick: p.map(x => round(x)), drop: q.map(x => round(x)), at: Math.round(o.at)}, {pick: p.map(x => round(x, 1e5)), drop: q.map(x => round(x, 1e5)), phone: S.phone || ''}); }
      catch (x) { e.target.disabled = false; return toast(x.code === 409 ? 'You asked for this seat before' : x.code === 403 ? 'This seat is no longer free' : why(x)); }
      keep({role: 'rider', id, offer: o.id, uid: o.uid, name: o.name, car: o.car, price: o.price, at: o.at, there: o.there, km: o.km, to: {name: to.name, lat: q[0], lon: q[1]}, state: ASKED}); el.hidden = true; done(`${o.name} has your request`); draw(); tick(true);
    };
  }

  // =================================================================== my ride on the screen
  const call = t => t ? `<a class="btn" href="tel:${esc(t.replace(/[^+\d]/g, ''))}" aria-label="Call">${ic('phone')}</a>` : '';
  const status = () => drives() ? `${at(ride.leave)} · ${taken().length} of ${ride.seats} seat${ride.seats > 1 ? 's' : ''} taken` : ride.state === OK ? `${ride.name} picks you up around ${at(ride.at)}` : `Waiting for ${ride.name}'s answer`;
  function ridePanel() {
    if (!ride) return; const T = taken(), end = `<button class="btn wide" id="plEnd" style="color:var(--red)">Hold to cancel ${drives() ? 'the ride' : ride.state === OK ? 'the ride' : 'the request'}</button>`;
    const el = panel('poolPanel', drives() ? 'Your carpool' : `Ride with ${esc(ride.name)}`, drives() ? `<div class="group"><div class="info">${ic('flag')}<div><b>${esc(ride.to.name)}</b><br><span class="sub">${status()} · ${rs(ride.rate)} a seat</span></div></div></div>
        ${T.length ? `<div class="group">${T.map(r => `<div class="info">${ic('users-three')}<div><b>${esc(r.name)}</b> · ${rs(r.price)}<br><span class="sub">${r.out ? 'Dropped off' : r.got ? 'On board' : `Code ${code(r.id)}: ask for it at the pickup`}</span></div>${call(r.phone)}<button class="btn" data-bad="${esc(r.id)}" aria-label="Remove ${esc(r.name)}">${ic('x')}</button></div>`).join('')}</div>` : note('Nobody has asked yet. Keep Rasta open: requests reach you only while it is on the screen.')}
        ${tries}${Nav.active ? '' : '<button class="btn primary wide" id="plStart" style="margin-bottom:8px">Show the route</button>'}${end}`
      : `<div class="group"><div class="info">${ic('car-profile')}<div><b>${esc(ride.car)}</b>${ride.plate ? `<br><span class="sub">Number plate <b>${esc(ride.plate)}</b></span>` : ''}</div><b class="fare">${rs(ride.price)}</b></div><div class="info">${ic('clock')}<div>${esc(status())}<br><span class="sub">${esc(ride.to.name)} around ${at(ride.there)}</span></div>${call(ride.phone)}</div>
        ${ride.state === OK ? `<div class="info">${ic('check')}<div>Your code is <b>${code(ride.id)}</b><br><span class="sub">Get in only if the car and the number plate are right</span></div></div>` : ''}</div>${tries}
        ${ride.state === OK ? '<button class="btn wide" id="plBad" style="margin-bottom:8px">Report a problem with this driver</button>' : ''}${end}`);
    hold($('plEnd'), 'cancel', () => { el.hidden = true; cancel(); });
    if ($('plStart')) $('plStart').onclick = () => { el.hidden = true; mode = ride.mode; document.querySelectorAll('#modes button').forEach(b => b.classList.toggle('on', b.dataset.mode === mode)); directions(ride.from, Object.assign({cat: 'place', sub: ''}, ride.to)); };
    if ($('plBad')) $('plBad').onclick = async () => { const {uid, offer} = ride; LS.set('poolBlocked', blocked().concat(uid)); await server.report(uid, offer).catch(() => {}); el.hidden = true; await cancel(); done('Reported. You will not see each other again'); };
    el.querySelectorAll('[data-bad]').forEach(b => { b.onclick = async () => { const r = ride.riders.find(x => x.id === b.dataset.bad); el.hidden = true; await answer(r, false); }; });
  }
  async function cancel() {
    const r = ride; if (!r) return; try { r.role === 'driver' ? await server.close(r.id, r.riders, false) : await server.leave(r.id); } catch (e) { if (e.code !== 404) return toast(why(e)); }
    if (r.role === 'rider') LS.set('poolBlocked', blocked().concat(r.offer).slice(-200)); await over(); done('Cancelled');
  }
  async function close(finished) { const r = ride; await over(); if (r) server.close(r.id, r.riders, finished).catch(() => {}); }
  async function over() { const was = taken().length; if (Nav.active && ours() && was) { keep(null); const r = await alone(); if (r && r.coords && Nav.active) { const past = Nav.t0; Nav.start(r); Nav.t0 = past; } } else { keep(null); if (state === 'directions' && was) computeRoutes(); } asked = ''; asking = null; bar(false); draw(); look(); }

  function draw() {
    const box = $('sheetBody'); let el = $('pool'); if (state !== 'directions' || !to || box.querySelector('.skel')) return;
    if (!el) { el = Object.assign(document.createElement('section'), {id: 'pool'}); const x = $('extra'); x ? x.before(el) : box.append(el); }
    const can = MODES[mode].mode === 'drive' && /^(car|motorcycle)/.test((MODES[mode].veh || String)() || '') && routes.length, own = ride && (drives() ? ours() : dist([to.lat, to.lon], [ride.to.lat, ride.to.lon]) < 300);
    const more = ic('caret-right'), tag = server.example ? '<span class="tag">Example</span>' : '';
    const seats = own ? rowHTML('ride', 'carpool', drives() ? 'Your seats are on offer' : `Ride with ${ride.name}`, esc(status()), more) : found.map((o, i) => rowHTML(i, 'carpool', `${o.name} · ${rs(o.price)}`, `Pickup around ${at(o.at)}<br>${esc(o.car)}`, tag + more)).join('')
      || `<div class="info">${ic('users-three')}<div class="sub">${trouble || 'Nobody offers a seat this way right now'}</div></div>`;
    el.innerHTML = `<h3>Carpool</h3><div class="group">${seats}${can && !ride ? `<button class="row" data-i="offer">${disc('car')}<span class="t"><b>Offer your free seats</b><small>At a price you set yourself</small></span>${more}</button>` : ''}</div>`;
    el.querySelectorAll('.row').forEach(b => b.onclick = () => b.dataset.i === 'ride' ? ridePanel() : b.dataset.i === 'offer' ? offerPanel() : askPanel(found[+b.dataset.i]));
  }
  const _list = listRoutes; listRoutes = function () { _list(); draw(); look(); };
  const _transit = showTransit; showTransit = function (r) { _transit(r); routes = []; draw(); look(); };

  // =================================================================== news from the server
  document.body.insertAdjacentHTML('beforeend', '<div id="poolAsk" class="layer glass offerbar" hidden></div>');
  let busy = false, last = 0, asking = null; const bar = on => { $('poolAsk').hidden = !on; document.body.classList.toggle('offer', on && Nav.active); };
  async function answer(r, yes) {
    const left = ride.left + (yes ? -1 : r.state === OK ? 1 : 0);
    try { await server.answer(r, yes, ride.id, left); } catch (e) { return toast(e.code === 403 || e.code === 404 ? `${r.name} no longer needs the seat` : why(e)); }
    const was = r.state; r.state = yes ? OK : NO; ride.left = left;
    if (yes) { const x = await server.exact(r.id).catch(() => null); if (x) Object.assign(r, {pick: x.pick, drop: x.drop, phone: x.phone}); }
    keep(ride); if (yes) await join(`${r.name} comes along`); else if (was === OK) await join(`${r.name} no longer comes along`);
  }
  async function prompt_(r) {
    asking = r.id; const more = await extra(r).catch(() => null); if (!ride || r.state !== ASKED) { asking = null; return; }
    const el = $('poolAsk'), shut = () => { bar(false); asking = null; };
    el.innerHTML = `<div><b>${esc(r.name)} asks for a seat</b><span class="sub">${rs(r.price)}${more != null ? ` · ${fmtT(more)} longer` : ''}${server.example ? ' · Example' : ''}</span></div><button class="btn" id="paNo">No</button><button class="btn primary" id="paYes">Yes</button>`;
    if (more != null && more > (ride.detour + 3) * 60) el.querySelector('.sub').classList.add('orange'); if (typeof Faster !== 'undefined') Faster.open(false); bar(true);
    if (Nav.active) speak(lang() === 'ur' ? `${r.name} آپ کے ساتھ جانا چاہتے ہیں` : `${r.name} asks for a seat`);
    $('paNo').onclick = () => { shut(); answer(r, false); }; $('paYes').onclick = () => { shut(); answer(r, true); };
  }
  function passed() {      // who got in and out, by where the car is on its route
    if (!Nav.active || !ours() || Nav.finalTo) return; let news = false;
    (Nav.route.via || []).forEach(v => { const r = v.p.ride && ride.riders.find(x => x.id === v.p.ride); if (r && !r[v.p.what] && v.s < Nav.cur() - 20) { r[v.p.what] = news = true; } }); if (news) keep(ride);
  }
  async function tick(now) {
    passed(); if (!ride || busy || document.hidden || !now && Date.now() - last < (server.example ? 2000 : drives() ? 15000 : ride.state === ASKED ? 8000 : 60000)) return;
    if (Date.now() > (drives() ? ride.ends : ride.there + HOUR)) return drives() && Nav.active && ours() ? null : drives() ? close(true) : over();
    busy = true; last = Date.now(); const mine = ride;
    try {
      if (drives()) {
        const a = await server.asks(ride.id); if (ride !== mine) return;
        for (const x of a) { let r = ride.riders.find(y => y.id === x.id);
          if (!r) { if (x.state !== ASKED || blocked().includes(x.rider)) continue; ride.riders.push(r = {id: x.id, uid: x.rider, name: x.name, price: x.price, pick: x.pick, drop: x.drop, state: ASKED}); }
          else if (x.state === GONE && r.state !== GONE) { const was = r.state; r.state = GONE; if (asking === r.id) { asking = null; bar(false); }
            if (was === OK && !r.out) { ride.left++; keep(ride); await server.seats(ride.id, ride.left); await join(`${r.name} cancelled`); } } }
        const next = ride.riders.find(r => r.state === ASKED); if (next && !asking) { if (ride.left > 0) prompt_(next); else answer(next, false); }
      } else {
        const s = await server.state(ride.id); if (ride !== mine) return;
        if (s === OK && ride.state !== OK) { const c = await server.contact(ride.offer).catch(() => null); keep(Object.assign(ride, {state: OK}, c)); done(`${ride.name} takes you along`); draw(); ridePanel(); }
        else if (s === NO || s === GONE) { const n = ride.name, had = ride.state === OK; if (had && Date.now() > ride.at) return over(); LS.set('poolBlocked', blocked().concat(ride.offer).slice(-200)); $('poolPanel') && ($('poolPanel').hidden = true); await over(); toast(had ? `${n} had to cancel the ride` : `${n} has no seat for you this time`, 5000); }
      }
    } catch (e) { /* no internet: the next round asks again */ } finally { busy = false; }
  }
  setInterval(tick, 1000); document.addEventListener('visibilitychange', () => { if (!document.hidden) tick(true); });

  // on the home sheet the ride comes first
  $('homeTop').insertAdjacentHTML('afterend', '<div id="homePool"></div>');
  const _render = Home.render;
  Home.render = () => { _render(); $('homePool').innerHTML = ride ? `<div class="group">${rowHTML(0, 'carpool', drives() ? `Carpool to ${ride.to.name}` : `Ride to ${ride.to.name}`, esc(status()), ic('caret-right'))}</div>` : ''; if (ride) $('homePool').querySelector('.row').onclick = ridePanel; };
  Home.render();
  return {cancel, tick, get ride() { return ride; }};
})();
