// Rasta: stops, route options, arrive by, saved lists, trips, parking, nearby places, measuring, hazards ahead and faster routes. Extends app.js.
'use strict';
const ago = ts => { const m = Math.round((Date.now() / 1000 - ts) / 60); return m < 1 ? 'just now' : m < 1440 ? `${fmtT(m < 60 ? m * 60 : Math.round(m / 60) * 3600)} ago` : `${Math.round(m / 1440)} day${m < 2160 ? '' : 's'} ago`; };
const isoLocal = d => new Date(d - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16);
S.avoid = S.avoid || []; S.access = S.access || 'walk';

// =================================================================== 1. multiple stops (planned in advance)
let stops = [];
const fields = document.querySelector('#dirHeader .fields');
const addStopBtn = Object.assign(document.createElement('button'), {className: 'chip', innerHTML: ic('plus') + 'Add stop'});
document.querySelector('#dirHeader .opts').append(addStopBtn);
addStopBtn.onclick = () => { if (stops.length >= 5) return toast('Up to 5 stops'); stops.push(null); renderStops(); [...fields.querySelectorAll('.stopfield input')].pop().focus(); };
function renderStops() {
  fields.querySelectorAll('.stopfield').forEach(e => e.remove());
  const toField = $('toIn').closest('.field');
  stops.forEach((p, i) => {
    const f = document.createElement('div'); f.className = 'field stopfield';
    f.innerHTML = `<span class="dot stop">${i + 1}</span><input placeholder="Add stop" value="${p ? esc(p.name) : ''}">
      ${p && p.ride ? '' : `${i ? `<button class="mini" data-a="up" aria-label="Move up">${ic('arrow-up')}</button>` : ''}<button class="mini" data-a="x" aria-label="Remove stop">${ic('x')}</button>`}`;      // who comes along is decided in the carpool
    fields.insertBefore(f, toField);
    const inp = f.querySelector('input');
    if (p && p.ride) { inp.readOnly = true; return; }
    searchInto(inp, $('dirSuggest'), pl => { stops[i] = pl; inp.value = pl.name; computeRoutes(); }, recents);
    f.querySelector('[data-a=x]').onclick = () => { stops.splice(i, 1); renderStops(); computeRoutes(); };
    if (i) f.querySelector('[data-a=up]').onclick = () => { [stops[i - 1], stops[i]] = [stops[i], stops[i - 1]]; renderStops(); computeRoutes(); };
  });
  addStopBtn.hidden = MODES[mode].mode === 'transit';
}
async function planStops(o, via, dest) {   // via: places to pass on the way; null when one cannot be reached
  const pts = [o, ...via.map(p => [p.lat, p.lon]), [dest.lat, dest.lon]];
  const legs = await Promise.all(pts.slice(1).map((d, i) => { const q = routeQuery(mode, true); q.set('o', pts[i].join(',')); q.set('d', d.join(',')); q.set('alt', 0); return API('route?' + q); }));
  if (legs.some(l => !l || l.error)) return null;
  const r = chain(legs, via.map(p => p.name).concat([dest.name])); let s = 0;
  r.via = via.map((p, i) => ({p, s: s += legs[i].km * 1000}));
  return r;
}
function chain(legs, names) {   // join leg routes into one navigable route
  const out = {coords: [], steps: [], traffic: [], alerts: [], lane_runs: [], levels: [], z_prof: [], via: [], eta_s: 0, km: 0, features: {fuel_pkr: 0, co2_kg: 0}, parking_s: legs[legs.length - 1].parking_s || 0, stops: names};
  let d0 = 0;
  legs.forEach((r, i) => {
    out.coords.push(...(i ? r.coords.slice(1) : r.coords));
    r.steps.forEach((s, k) => {
      if (k === 0 && i) return;
      const st = Object.assign({}, s, {d: s.d != null ? s.d + d0 : null, t: (s.t || 0) + out.eta_s});
      if (/^Arrive/.test(s.text) && i < legs.length - 1) Object.assign(st, {text: `Arrive at stop: ${names[i]}`, en: `Arrive at ${names[i]}`, ur: `${names[i]} پہنچ گئے`, kind: 'arrive', stop: true});
      out.steps.push(st);
    });
    out.traffic.push(...(r.traffic || [[0, r.coords]]));
    out.alerts.push(...(r.alerts || []));
    ['lane_runs', 'z_prof'].forEach(k => out[k].push(...(r[k] || []).map(x => [x[0] + d0, ...x.slice(1)])));
    out.levels.push(...(r.levels || []).map(e => Object.assign({}, e, {s: e.s + d0})));
    out.eta_s += r.eta_s; out.km += r.km; for (const k in out.features) out.features[k] += (r.features && r.features[k]) || 0; d0 += r.km * 1000;
  });
  return out;
}

// =================================================================== 2/3. route options + arrive by
const optsRow = document.querySelector('#dirHeader .opts');
const optBtn = Object.assign(document.createElement('button'), {className: 'chip', innerHTML: ic('sliders-horizontal') + 'Avoid'});
optsRow.appendChild(optBtn);
const arriveIn = Object.assign(document.createElement('input'), {type: 'time', className: 'arrive', hidden: true, title: 'Arrive by'});
optsRow.children[0].after(arriveIn);
$('leave').add(new Option('Arrive by…', '__arrive'), 1);
let arriveBy = null, leaveAt = null;
$('leave').onchange = () => {
  if ($('leave').value === '__arrive') { arriveIn.hidden = false; const t = new Date(Date.now() + 3600e3); arriveIn.value = `${String(t.getHours()).padStart(2, '0')}:00`; arriveIn.onchange(); }
  else { arriveIn.hidden = true; arriveBy = leaveAt = null; computeRoutes(); }
};
arriveIn.onchange = () => { const [h, m] = arriveIn.value.split(':').map(Number); const t = new Date(); t.setHours(h, m, 0, 0); if (t < Date.now()) t.setDate(t.getDate() + 1); arriveBy = t; computeRoutes(); };
const panel = (id, title, body) => { let el = $(id); if (!el) { el = Object.assign(document.createElement('section'), {id, className: 'layer sheet panel'}); document.body.appendChild(el); }
  el.innerHTML = `<div class="phead"><h2>${title}</h2></div><button class="xbtn" aria-label="Close">${ic('x')}</button>${body}`; el.querySelector('.xbtn').onclick = () => el.hidden = true; el.hidden = false; return el; };
const tick = (label, attr, on) => `<label class="row set plain"><span class="t">${label}</span><input type="checkbox" ${attr} ${on ? 'checked' : ''}></label>`;
optBtn.onclick = () => {
  const box = panel('optPanel', 'Route options', `<div class="group">${tick('Avoid motorways', 'data-av="motorways"', S.avoid.includes('motorways'))}${tick('Avoid highways', 'data-av="highways"', S.avoid.includes('highways'))}${tick('Avoid toll plazas', 'data-av="tolls"', S.avoid.includes('tolls'))}</div>
    <div class="group">${tick('Low on fuel: add a petrol station', 'id="optFuel2"', $('optFuel').checked)}${tick('Wheelchair-friendly buses', 'id="optWheel"', S.access === 'wheelchair')}</div><button class="btn primary wide" id="optDone">Show routes</button>`);
  const x = box.querySelector('.xbtn'); x.onclick = $('optDone').onclick = () => { box.hidden = true;
    S.avoid = [...box.querySelectorAll('[data-av]:checked')].map(c => c.dataset.av); S.access = $('optWheel').checked ? 'wheelchair' : 'walk'; $('optFuel').checked = $('optFuel2').checked; saveS(); computeRoutes(); };
};
function updateOptBadge() { const n = S.avoid.length + (S.access === 'wheelchair') + $('optFuel').checked; optBtn.classList.toggle('on', n > 0); optBtn.lastChild.textContent = n ? `Options · ${n}` : 'Options'; }
const _routeQuery = routeQuery;
routeQuery = function (m, preview = true) {
  const q = _routeQuery(m, preview);
  if (S.avoid.length) q.set('avoid', S.avoid.join(','));
  if (S.access === 'wheelchair') q.set('access', 'wheelchair');
  if (arriveBy) q.set('when', leaveAt ? isoLocal(leaveAt) : '');
  return q;
};
async function solveArriveBy() {   // fixed point: leave = arrive - eta(leave)
  leaveAt = new Date(arriveBy - 30 * 60e3);
  for (let k = 0; k < 3; k++) {
    const q = routeQuery(mode, true); q.set('alt', 0);
    const r = await API('route?' + q); if (!r || r.error) return;
    const nl = new Date(arriveBy - (r.eta_s + (r.parking_s || 0)) * 1000 - 120e3);   // 2 min margin
    if (Math.abs(nl - leaveAt) < 60e3) { leaveAt = nl; break; } leaveAt = nl;
  }
}
const _compute = computeRoutes;
computeRoutes = async function () {
  renderStops(); updateOptBadge();
  if (!to) return;
  if (arriveBy) await solveArriveBy();
  const ss = stops.filter(Boolean);
  if (!ss.length || MODES[mode].mode === 'transit') return _compute();
  lyRoute.clearLayers(); sheet(SKEL, .62);
  const joined = await planStops(origin(), ss, to);
  if (!joined) return sheet('<div class="empty"><b>No route found</b><br>One of the stops cannot be reached.</div>', .62);
  computeRoutes.n = (computeRoutes.n || 0) + 1; routes = [joined]; sel = 0; drawRoutes(); listRoutes();
};
const _listRoutes = listRoutes;
listRoutes = function () {
  _listRoutes();
  const r = routes[sel], top = document.createElement('div');
  const t = d => d.toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'}), line = (i, x) => `<div class="group"><div class="info">${ic(i)}<div>${x}</div></div></div>`;
  if (arriveBy && leaveAt) top.innerHTML = line('clock', `Leave by <b>${t(leaveAt)}</b> to be there at ${t(arriveBy)}`);
  if (r && r.stops) top.innerHTML += line('flag', `By way of ${r.stops.slice(0, -1).map(esc).join(', ')}`);
  if (top.innerHTML) $('sheetBody').prepend(top);
};
// destination not reachable by car: the drive ends at the nearest road / parking spot; no walking leg. The real
// destination keeps a highlighted pin so you can see where it is from where you stop.
function withWalk(r) {
  if (!r || !r.walk_end || r._parked) return r;
  const steps = r.steps.filter(s => !/^Arrive/.test(s.text) && s.kind !== 'arrive');
  const carM = r.coords.reduce((a, c, i) => i ? a + dist(r.coords[i - 1], c) : 0, 0);
  steps.push({d: carM, t: r.eta_s, kind: 'arrive', text: 'Arrive · nearest road to destination', en: `You have arrived at the nearest road. ${to ? to.name : 'Your destination'} is ${fmtD(r.walk_end.m)} away`,
    ur: 'آپ منزل کے قریب ترین سڑک پر پہنچ گئے', park: true});
  return Object.assign({}, r, {steps, walk_end: null, dest_off: r.walk_end, _parked: true});
}
function destPin(r) { if (to) L.marker([to.lat, to.lon], {interactive: false, icon: L.divIcon({iconSize: [30, 42], iconAnchor: [15, 42], html: `<div class="pin${r && r.dest_off ? ' off' : ''}"></div>`})}).addTo(lyRoute); }
const _NavStart = Nav.start.bind(Nav);
// what was driven before a new route took over belongs to the same trip
const part = n => { const m = n.cur(), F = n.route.features || {}; return {m, co2: (F.co2_kg || 0) * Math.min(1, m / Math.max(1, n.total))}; };
Nav.start = function (r) {
  const a = this.active && this.route ? part(this) : null; this.past = a ? {m: this.past.m + a.m, co2: this.past.co2 + a.co2} : {m: 0, co2: 0};
  r = withWalk(r); _NavStart(r); destPin(r);
};
setInterval(() => {   // swap the 3D vehicle for a walking person after parking
  if (!Nav.active || !Nav.route.parkAt) return;
  const walking = Nav.cur() > Nav.route.parkAt - 5, want = walking ? 'person' : vehModel();
  if (map.veh && map.veh.name !== want) { map.setVehicle(want, vehColour(want)); if (walking) toast('Park here and continue on foot'); }
}, 500);
const _fromHere = Nav.fromHere.bind(Nav);
Nav.fromHere = function () {   // rerouting keeps the stops that are still ahead
  const ahead = (this.route.via || []).filter(v => v.s > this.cur() + 30).map(v => v.p);
  return ahead.length ? planStops(me, ahead, to) : _fromHere();
};
const _startNav = startNav;
startNav = async function () {
  const r = routes[sel];
  if (r && r.stops) { Pace.reset(); Nav.start(r); return; }      // multi-stop: navigate the joined route
  return _startNav();
};

// =================================================================== 4. saved lists
const lists = () => LS.get('lists', {'Favourites': [], 'Want to go': []});
function saveTo(name, p) {
  const L_ = lists(); L_[name] = L_[name] || [];
  const i = L_[name].findIndex(x => x.name === p.name && Math.abs(x.lat - p.lat) < 1e-4);
  if (i >= 0) L_[name].splice(i, 1); else L_[name].unshift({name: p.name, lat: p.lat, lon: p.lon, sub: p.sub || '', ts: Date.now()});
  LS.set('lists', L_); return i < 0;
}
function saveMenu(p) {
  const L_ = lists(), sv = LS.get('saved', {}), at = x => x && Math.abs(x.lat - p.lat) < 1e-4 && Math.abs(x.lon - p.lon) < 1e-4;
  const row = (k, attr, n, on) => `<button class="row set" ${attr}><i class="disc sq" style="background-color:${Icons.KINDS[k][1]}">${ic(Icons.KINDS[k][0])}</i><span class="t">${esc(n)}</span>${on ? ic('check') : ''}</button>`;
  const box = panel('savePanel', 'Save', `<div class="group">${row('home', 'data-s="home"', 'Home', at(sv.home))}${row('work', 'data-s="work"', 'Work', at(sv.work))}</div>
    <div class="group">${Object.keys(L_).map(n => row(n === 'Favourites' ? 'star' : n === 'Want to go' ? 'flag' : 'list', `data-n="${esc(n)}"`, n, L_[n].some(at))).join('')}
    <button class="row set" data-new="1"><i class="disc sq" style="background-color:var(--faint)">${ic('plus')}</i><span class="t">New list</span></button></div>`);
  box.querySelectorAll('.row').forEach(b => b.onclick = () => {
    if (b.dataset.s) { setSaved(b.dataset.s, p); box.hidden = true; showSaved(p, true); return Home.render(); }
    let n = b.dataset.n; if (b.dataset.new) { n = prompt('Name of the list'); if (!n) return; }
    saveTo(n, p) ? done(`Saved to ${n}`) : toast(`Removed from ${n}`); box.hidden = true; Home.render(); showSaved(p, true);
  });
}
// the star of the place on the screen: blue once it is saved
function showSaved(p, now) {
  const b = $('pSave'); if (!b || place !== p) return; const at = x => x && Math.abs(x.lat - p.lat) < 1e-4 && Math.abs(x.lon - p.lon) < 1e-4, on = Object.values(lists()).flat().concat(Object.values(LS.get('saved', {}))).some(at);
  b.setAttribute('aria-pressed', on); b.lastChild.textContent = on ? 'Saved' : 'Save'; b.classList.toggle('pop', !!now && on);
}
function showLists() {
  closePanels(); show('explore'); const L_ = lists();
  sheet(`<div class="title"><h2>Saved places</h2></div><div class="group">` + Object.entries(L_).map(([n, a], i) => rowHTML(i, n === 'Favourites' ? 'star' : n === 'Want to go' ? 'flag' : 'list', n, `${a.length} place${a.length === 1 ? '' : 's'}`, ic('caret-right'))).join('') + '</div>');
  $('sheetBody').querySelectorAll('.row').forEach(el => el.onclick = () => {
    const [n, a] = Object.entries(lists())[+el.dataset.i]; lyPOI.clearLayers();
    if (!a.length) return toast('Nothing in this list yet. Open a place and tap Save');
    showPlaces(n, a, p => p.sub || p.cat || '', p => { saveTo(n, p); Home.render(); }); });
}
// a titled list of places, with their pins on the map
function showPlaces(title, a, kind, drop) {
  const gone = new Set(), pins = () => { lyPOI.clearLayers(); a.forEach(p => gone.has(p) || spot(Icons.kind(kind(p), p.name), p).on('click', () => openPlace(p)).addTo(lyPOI)); }; pins();
  fitAbove(a.map(p => [p.lat, p.lon]));
  sheet(`<div class="title"><h2>${esc(title)}</h2></div><div class="group">` + a.map((p, i) => rowHTML(i, Icons.kind(kind(p), p.name), p.name, fmtD(dist(me, [p.lat, p.lon])) + ' away')).join('') + '</div>');
  $('sheetBody').querySelectorAll('.row').forEach(el => el.onclick = () => openPlace(a[+el.dataset.i]));
  if (drop) swipable($('sheetBody'), i => { gone.add(a[i]); drop(a[i]); gone.size < a.length ? pins() : showLists(); });
}
const fitAbove = pts => map.fitBounds(L.latLngBounds(pts), {paddingTopLeft: [50, 90], paddingBottomRight: [50, innerHeight * .5 + 30], maxZoom: 16});

// =================================================================== 14. fuel prices (crowd-reported, like GasBuddy) + place sheet extras
// what you know better than the map: opening hours, the pump price and the queue
function placeExtras(p, d) {
  const box = $('pExtra'); box.innerHTML = '';
  const fuel = /fuel|petrol|cng/i.test((p.sub || '') + ' ' + (d.tags.amenity || '')) || d.fuel, f = d.fuel;
  if (fuel) {
    box.insertAdjacentHTML('beforeend', `<div class="group"><div class="info">${ic('gas-pump')}<div>${f && f.price ? `<b>Rs ${f.price}</b> a litre <span class="sub">${ago(f.ts)}</span>` : '<span class="sub">No price noted yet</span>'}
      ${f && f.status ? `<br><span class="${f.status === 'closed' ? 'closed' : 'open'}">${f.status === 'closed' ? 'Closed' : f.queue_min ? `Queue of about ${fmtT(f.queue_min * 60)}` : 'Open'}</span>` : ''}</div></div>
      <div class="form"><input class="field2" id="fPrice" type="number" inputmode="decimal" step="0.01" placeholder="Rs / litre"><select class="field2" id="fStatus"><option value="open">Open</option><option value="queue">Queue</option><option value="closed">Closed</option></select><button class="btn" id="fSend">Save</button></div></div>`);
    $('fSend').onclick = async () => {
      const st = $('fStatus').value, pr = parseFloat($('fPrice').value);
      await POST('fuel_status', {name: p.name, lat: p.lat, lon: p.lon, status: st === 'queue' ? 'open' : st, queue_min: st === 'queue' ? 15 : null, price: isFinite(pr) ? pr : (f && f.price) || null});
      done('Saved'); placeDetails(p);
    };
  }
  if (d.tags.opening_hours || !Object.keys(d.tags).length || p.cat === 'place' || p.cat === 'road') return;
  $('pFacts').insertAdjacentHTML('afterbegin', `<button class="row set" id="addHours" style="padding-left:14px">${ic('clock')}<span class="t link">Add opening hours</span></button>`);
  $('addHours').onclick = () => {
    $('addHours').outerHTML = `<div class="form"><select class="field2" id="hDays"><option value="Mo-Su">Every day</option><option value="Mo-Sa">Mon to Sat</option><option value="Mo-Fr">Mon to Fri</option><option value="Sa-Th">Sat to Thu</option></select>
      <input class="field2" type="time" id="hOpen" value="09:00"><input class="field2" type="time" id="hClose" value="22:00"><button class="btn" id="h24">Open 24 hours</button><button class="btn primary" id="hSave">Save</button></div>`;
    const save = async oh => { const r = await POST('place_edit', {lat: p.lat, lon: p.lon, name: p.name, opening_hours: oh}); if (!r.ok) return toast(r.error); done('Hours saved'); placeDetails(p); };
    $('h24').onclick = () => save('24/7'); $('hSave').onclick = () => save(`${$('hDays').value} ${$('hOpen').value}-${$('hClose').value}`);
  };
}

// =================================================================== 5. timeline + 6. parking
const _stop = Nav.stop.bind(Nav);
Nav.stop = function (arrived) {
  const r = this.route, t0 = this.t0, a = r ? part(this) : null, done = a ? this.past.m + a.m : 0;
  if (r && t0 && done > 100 && !this.simulating) {      // a demo drive is not a trip
    const tl = LS.get('timeline', []);
    tl.unshift({ts: t0, end: Date.now() / 1000, to: to ? to.name : 'Trip', km: +(done / 1000).toFixed(2), co2: +(this.past.co2 + a.co2).toFixed(3), mode, arrived: !!arrived,
      c: r.coords.filter((_, i) => i % Math.ceil(r.coords.length / 300) === 0)});
    LS.set('timeline', tl.slice(0, 300));
  }
  _stop(arrived);
};
function showTimeline() {
  closePanels(); show('explore');
  const tl = LS.get('timeline', []), day = {};
  if (!tl.length) return sheet('<div class="title"><h2>My trips</h2></div><div class="empty">The drives you make with Rasta appear here. They stay on this iPhone.</div>');
  tl.forEach((t, i) => { const d = new Date(t.ts * 1000).toDateString(); (day[d] = day[d] || []).push([t, i]); });
  const icon = {motorcycle: 'motorcycle', walk: 'person-simple-walk', bicycle: 'bicycle'};
  sheet('<div class="title"><h2>My trips</h2></div>' + Object.entries(day).map(([d, a]) => `<h3>${d === new Date().toDateString() ? 'Today' : new Date(d).toLocaleDateString([], {weekday: 'long', day: 'numeric', month: 'long'})}</h3><div class="group">` + a.map(([t, i]) =>
    `<button class="row" data-i="${i}"><i class="disc" style="background-color:var(--blue)">${ic(icon[t.mode] || 'car-profile')}</i><span class="t"><b>${esc(t.to)}</b><small>${new Date(t.ts * 1000).toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'})} · ${fmtT(t.end - t.ts)} · ${t.km} km${t.co2 ? ` · ${fmtCO2(t.co2)} CO₂` : ''}</small></span></button>`).join('') + '</div>').join(''));
  $('sheetBody').querySelectorAll('.row').forEach(el => el.onclick = () => {
    const t = tl[+el.dataset.i]; lyRoute.clearLayers(); if (!t.c || t.c.length < 2) return;
    L.polyline(t.c, {color: '#fff', weight: 10}).addTo(lyRoute); L.polyline(t.c, {color: tint().route, weight: 7}).addTo(lyRoute); $('sheet').stop(.5); fitAbove(t.c); });
  swipable($('sheetBody'), i => { LS.set('timeline', LS.get('timeline', []).filter(t => t.ts !== tl[i].ts)); lyRoute.clearLayers(); Home.render(); if (!LS.get('timeline', []).length) showTimeline(); });
}
function saveParking(p, meterMin) {
  LS.set('parking', {lat: p[0], lon: p[1], ts: Date.now() / 1000, due: meterMin ? Date.now() / 1000 + meterMin * 60 : null});
  // ten minutes before the time is up, or half-way through a short stay
  Native.remind(meterMin ? Date.now() / 1000 + Math.max(meterMin * 30, (meterMin - 10) * 60) : 0, meterMin ? 'Your parking time is almost up' : null);
  Home.render(); done('Your parking spot is saved');
}
function showParking() {
  const pk = LS.get('parking', null); if (!pk) return; closePanels();
  lyPOI.clearLayers(); spot('car', pk).addTo(lyPOI);
  map.ml.flyTo({center: [pk.lon, pk.lat], zoom: 17, duration: 800, offset: [0, -Math.round(innerHeight * .2)]});
  const chip = (m, t) => `<button class="chip" data-m="${m}">${t}</button>`;
  sheet(`<div class="title"><h2>Parked car</h2><div class="sub">${ago(pk.ts)} · ${fmtD(dist(me, [pk.lat, pk.lon]))} away${pk.due ? ` · time is up at ${new Date(pk.due * 1000).toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'})}` : ''}</div></div>
    <div class="tiles"><button class="main" id="pkWalk">${ic('person-simple-walk')}Walk there</button><button id="pkClear">${ic('trash')}Forget</button></div>
    <h3>Remind me before the time is up</h3><div class="filters">${[30, 60, 120, 240].map(m => chip(m, fmtT(m * 60))).join('')}</div>`);
  $('pkWalk').onclick = () => { mode = 'walk'; document.querySelectorAll('#modes button').forEach(x => x.classList.toggle('on', x.dataset.mode === 'walk')); directions(null, {name: 'Parked car', lat: pk.lat, lon: pk.lon, cat: 'parking'}); };
  $('sheetBody').querySelectorAll('[data-m]').forEach(b => b.onclick = () => { saveParking([pk.lat, pk.lon], +b.dataset.m); LS.set('parking', Object.assign(LS.get('parking'), {ts: pk.ts})); showParking(); });
  hold($('pkClear'), 'forget where the car is', () => { Native.remind(0, null); localStorage.removeItem('parking'); Home.render(); sheet(''); lyPOI.clearLayers(); }, 700);
}

// =================================================================== 10. explore nearby with filters
const NEAR = [['fuel', 'Petrol'], ['restaurant', 'Food'], ['mosque', 'Mosques'], ['cafe', 'Cafés'], ['atm', 'Cash'], ['hospital', 'Hospitals'], ['pharmacy', 'Pharmacy'], ['market', 'Shops'],
  ['cng', 'CNG'], ['ev', 'EV charging'], ['parking', 'Parking'], ['hotel', 'Hotels'], ['metro', 'Metro'], ['police', 'Police'], ['rest', 'Rest areas'], ['park', 'Parks']];
const nearKind = k => ({market: 'shop', metro: 'transit'}[k] || k);
// the seven most wanted; the last field opens the rest
$('chips').innerHTML = NEAR.map(([k, n]) => `<button data-kind="${k}">${disc(nearKind(k))}${n}</button>`).join('') + `<button class="all"><i class="disc">${ic('dots-three')}</i>More</button>`;
let near = {kind: null, items: [], filter: 'near', label: ''};
$('chips').onclick = async e => {
  const b = e.target.closest('button'); if (!b) return; if (b.className === 'all') { $('chips').classList.add('whole'); return $('explore').stop(.92); }
  const n = near = {kind: b.dataset.kind, items: [], filter: 'near', label: b.textContent.trim()};
  // around you, or around the middle of the map when you are looking somewhere else
  const c = map.getCenter(); n.from = dist(me, [c.lat, c.lng]) > 15000 && map.getZoom() > 9 ? [c.lat, c.lng] : me;
  sheet(SKEL);
  n.items = await API(`nearby?o=${n.from}&kind=${n.kind}&vehicle=${S.vehicle}&limit=30`).catch(() => []); if (near !== n) return; renderNearby();
  if (Google.on()) { const g = await Google.find({fuel: 'petrol station', cng: 'CNG station', ev: 'EV charging station', market: 'shops', metro: 'metro station', rest: 'rest area'}[n.kind] || n.label, n.from, 15, 5000);
    if (g && near === n && state === 'explore' && !$('sheet').hidden) { n.items = n.items.concat(g.filter(x => !n.items.some(y => Google.same(x, y)))).sort((x, y) => dist(n.from, [x.lat, x.lon]) - dist(n.from, [y.lat, y.lon])); if (!place) renderNearby(); } }
};
function renderNearby() {
  let a = near.items.slice();
  if (near.filter === 'open') a = a.filter(p => !p.hours || /^Open/.test(openNow(p.hours) || '')).sort((x, y) => !!y.hours - !!x.hours);
  if (near.filter === 'top') a = a.filter(p => p.rating).sort((x, y) => y.rating - x.rating);
  if (near.filter === 'cheap') a = a.filter(p => p.price).sort((x, y) => x.price - y.price);
  const k = nearKind(near.kind); lyPOI.clearLayers();
  a.slice().reverse().forEach(p => L.circleMarker([p.lat, p.lon], {icon: k, radius: 8, color: '#fff', weight: 2, fillColor: '#ff453a', fillOpacity: 1}).bindTooltip(p.name)
    .on('click', () => openPlace({name: p.name, sub: near.label, lat: p.lat, lon: p.lon, cat: 'poi', gid: p.gid})).addTo(lyPOI));
  if (a.length) fitAbove(a.slice(0, 12).map(p => [p.lat, p.lon]).concat([near.from]));
  const fl = [['near', 'Nearest'], ['open', 'Open now'], ['top', 'Top rated']].concat(['fuel', 'cng'].includes(near.kind) ? [['cheap', 'Cheapest']] : []);
  sheet(`<div class="title" style="margin:0"><h2>${esc(near.label)}</h2></div><div class="filters">${fl.map(([f, l]) => `<button data-f="${f}" class="chip ${near.filter === f ? 'on' : ''}">${l}</button>`).join('')}</div>` +
    (a.length ? '<div class="group">' + a.map((p, i) => { const o = openNow(p.hours);
      return rowHTML(i, k, p.name, [p.rating && `<span class="stars">★</span> ${p.rating}`, o ? `<span class="${/^Open/.test(o) ? 'open' : 'closed'}">${esc(o)}</span>` : near.filter === 'open' && 'Hours unknown', p.price && `Rs ${p.price}`, fmtD(dist(me, [p.lat, p.lon]))].filter(Boolean).join(' · '),
        `<span class="r">${p.gid ? 'Google' : fmtT(p.time_s)}</span>`); }).join('') + '</div>' : `<div class="empty">${near.filter === 'near' ? 'None mapped around here' : 'Nothing matches this'}</div>`), $('sheet').hidden ? .5 : $('sheet').at);
  $('sheetBody').querySelectorAll('[data-f]').forEach(b => b.onclick = () => { near.filter = b.dataset.f; renderNearby(); });
  $('sheetBody').querySelectorAll('.row').forEach(el => el.onclick = () => { const p = a[+el.dataset.i]; openPlace({name: p.name, sub: near.label, lat: p.lat, lon: p.lon, cat: 'poi', gid: p.gid}); });
}

// =================================================================== 11. hazards ahead: checkpoints, crashes, closures, speed cameras
const Hazard = {list: [], said: {}, t: 0,
  async refresh() {
    if (!Nav.active) return;
    const s0 = Nav.cur(), c = Nav.route.coords, i0 = Math.max(0, Nav.idx - 2); let i1 = i0 + 1; while (i1 < c.length - 1 && Nav.cum[i1] < s0 + 15000) i1++;   // the next 15 km
    const b = L.latLngBounds(c.slice(i0, i1 + 1));
    const [tr, cams] = await Promise.all([API(`traffic?bbox=${b.getSouth()},${b.getWest()},${b.getNorth()},${b.getEast()}&z=12`), API(`near?at=${me}&kind=speed_camera&r=15000`)]);
    const items = (tr.incidents || []).map(i => ({lat: i.lat, lon: i.lon, kind: i.closed ? 'closure' : i.kind}))
      .concat((Array.isArray(cams) ? cams : []).map(p => ({lat: p.lat, lon: p.lon, kind: 'camera'})));
    this.list = items.map(h => {   // project onto the route: keep those within 40 m of it
      let best = 1e9, s = 0;
      for (let i = i0; i < i1; i++) { const [d, f] = segDist([h.lat, h.lon], c[i], c[i + 1]); if (d < best) { best = d; s = Nav.cum[i] + f * (Nav.cum[i + 1] - Nav.cum[i]); } }
      return Object.assign(h, {off: best, s});
    }).filter(h => h.off < 40);
  },
  tick() {
    const el = $('hazard'); if (!Nav.active) { el.hidden = true; return; }
    if (Date.now() - this.t > 30000) { this.t = Date.now(); this.refresh(); }
    const s = Nav.cur(), ahead = this.list.filter(h => h.s > s && h.s - s < 1500).sort((a, b) => a.s - b.s)[0];
    if (!ahead) { el.hidden = true; return; }
    const N = {police: ['police', 'Checkpoint', 'پولیس چیک پوسٹ'], accident: ['accident', 'Crash', 'حادثہ'], closure: ['closure', 'Road closed', 'سڑک بند'],
      construction: ['construction', 'Roadworks', 'سڑک پر کام'], flooding: ['flooding', 'Water on the road', 'پانی'], camera: ['camera', 'Speed camera', 'اسپیڈ کیمرہ']}[ahead.kind] || ['hazard', 'Hazard', 'خطرہ'];
    const d = ahead.s - s; el.hidden = false; el.innerHTML = `${disc(N[0])}${N[1]}<span class="sub">${fmtD(d)}</span>`;
    const key = `${ahead.lat},${ahead.lon}`;
    if (d < 600 && !this.said[key]) { this.said[key] = 1; speak(lang() === 'ur' ? `آگے ${N[2]}` : `${N[1]} ahead`); }
  }};
$('navTop').insertAdjacentHTML('beforeend', '<div id="hazard" class="hazard" hidden></div>');
setInterval(() => Hazard.tick(), 1000);


// =================================================================== faster route while driving
// every 2 minutes the rest of this route is compared with the best route right now; the driver decides, nothing switches by itself
const Faster = {t: 0,
  async check() {
    const r = Nav.route; if (!Nav.active || !r || !r.edges || r.via || r._parked || Nav.finalTo || Nav.due(Nav.total) - Nav.due(Nav.cur()) < 240) return;
    const b = await POST('better', {o: me, d: [to.lat, to.lon], edges: r.edges, end: r.ends[1], heading: Nav.heading(), vehicle: MODES[mode].veh(), driver: S.driver, avoid: S.avoid.join(',')}).catch(() => null);
    if (b && b.saves_s && Nav.active && Nav.route === r) this.offer(b);
  },
  offer(b) {
    const el = $('faster'), txt = b.closed ? 'Road closed ahead' : `${fmtT(b.saves_s)} faster route`;
    el.innerHTML = `<div><b>${txt}</b><span class="sub">${b.road ? 'via ' + esc(b.road) : 'the traffic has changed'}</span></div><button class="btn" id="fNo">Keep</button><button class="btn primary" id="fYes">Switch</button>`;
    this.open(true); clearTimeout(this.h); this.h = setTimeout(() => this.open(false), 25000);
    speak(lang() === 'ur' ? (b.closed ? 'آگے سڑک بند ہے۔ دوسرا راستہ موجود ہے' : 'تیز راستہ مل گیا') : txt + ' found');
    $('fNo').onclick = () => { this.open(false); this.t = Date.now() + 480e3; };      // no new offer for ten minutes
    $('fYes').onclick = () => { this.open(false); Nav.reroute(); };
  },
  open(on) { $('faster').hidden = !on; document.body.classList.toggle('offer', on); },
  tick() { if (!Nav.active) { this.open(false); this.t = Date.now(); } else if (Date.now() - this.t > 120e3) { this.t = Date.now(); this.check(); } }};
document.body.insertAdjacentHTML('beforeend', '<div id="faster" class="layer glass" hidden></div>');
setInterval(() => Faster.tick(), 2000);

// =================================================================== what floats rides just above the sheet at the bottom
function layoutFloat() {
  let h = 0; for (const i of ['explore', 'sheet', 'navBottom']) { const e = $(i); if (!e.hidden) h = Math.max(h, innerHeight - e.offsetTop); }
  document.documentElement.style.setProperty('--float', Math.min(h, innerHeight * .66) + 'px');
  $('fabs').style.opacity = h > innerHeight * .68 && innerHeight > innerWidth ? 0 : ''; $('fabs').style.pointerEvents = $('fabs').style.opacity ? 'none' : '';
}
for (const i of ['explore', 'sheet', 'navBottom']) { new ResizeObserver(layoutFloat).observe($(i)); new MutationObserver(layoutFloat).observe($(i), {attributes: true, attributeFilter: ['hidden']}); }
addEventListener('resize', layoutFloat);
updateOptBadge();
