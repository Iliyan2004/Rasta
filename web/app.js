// Rasta: the map, search, places, directions and driving. Home -> place -> directions -> drive.
'use strict';
const $ = id => document.getElementById(id);
const API = p => fetch('/api/' + p).then(r => r.json());
const POST = (p, b) => fetch('/api/' + p, {method: 'POST', body: JSON.stringify(b)}).then(r => r.json());
const LS = {get: (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d } catch { return d } }, set: (k, v) => localStorage.setItem(k, JSON.stringify(v))};

// ------------------------------------------------------------------ settings
const S = Object.assign({driver: '', vehicle: 'car_petrol', voice: 'ur', share: true, sim: false, dark: null, traffic: true}, LS.get('settings', {}), {sim: false});      // a demo drive is only for now: never on by itself the next time
const saveS = () => LS.set('settings', S);
if (!S.driver) { S.driver = 'u-' + (crypto.randomUUID ? crypto.randomUUID().slice(0, 12) : Math.random().toString(36).slice(2, 14)); saveS(); }   // profile id: created once, never typed

// ------------------------------------------------------------------ map
const map = L.map('map', {zoomControl: false, preferCanvas: true, attributionControl: true}).setView(LS.get('lastPos', [30.2, 69.6]), LS.get('lastPos', null) ? 14 : 5);
const lyTraffic = L.layerGroup(), lyTransit = L.layerGroup(), lyRoute = L.layerGroup().addTo(map), lyPOI = L.layerGroup().addTo(map);
const rend = L.canvas({padding: .5});
function setDark(on) { Native.theme(on); document.body.classList.toggle('dark', on); map.setTheme(on); }
// auto appearance: follows the real sun where you are (dark from civil dusk to civil dawn), re-checked every minute;
// the map's light, shadows and sky are re-aimed at the sun every minute too (see Map_._env)
function autoDark() { if (S.dark === null || S.dark === undefined) setDark(map.constructor.sun().alt < -4); }
if (S.dark === null || S.dark === undefined) autoDark(); else setDark(S.dark);
// live weather from Open-Meteo (server refreshes every 15 min); ?wx=<wmo code> forces a condition for testing
const wxForce = new URLSearchParams(location.search).get('wx');
function loadWeather() { (wxForce ? Promise.resolve((c => ({weather_code: c, precipitation: (c >= 51 && c <= 67) || c >= 80 ? 3 : 0, visibility: c === 45 || c === 48 ? 300 : c >= 51 ? 6000 : 20000,
    cloud_cover: c >= 3 ? 100 : c * 30, wind_speed_10m: 15, wind_direction_10m: 250, snowfall: c >= 71 && c <= 77 ? 1 : 0}))(+wxForce))
  : fetch('/api/weather').then(r => r.json())).then(w => { map.setWeather && map.setWeather(w); if (typeof Home !== 'undefined') Home.weather(w); }).catch(() => {}); }
loadWeather(); setInterval(loadWeather, 5 * 60000);
setInterval(() => { autoDark(); map.updateEnv && map.updateEnv(); }, 60000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) { autoDark(); map.updateEnv && map.updateEnv(); } });

// ------------------------------------------------------------------ helpers
const fmtD = m => m < 1000 ? `${Math.max(10, Math.round(m / 10) * 10)} m` : `${(m / 1000).toFixed(m < 10000 ? 1 : 0)} km`;
// how long something takes, the same everywhere: "3hrs 10mins". A time with a colon is always a time of day
const spell = s => { const m = Math.max(1, Math.round(s / 60)), h = Math.floor(m / 60), part = (n, unit) => n ? [[n, unit + (n > 1 ? 's' : '')]] : []; return [...part(h, 'hr'), ...part(m % 60, 'min')]; };
const fmtT = s => spell(s).map(p => p.join('')).join(' ');
const clock = s => new Date(Date.now() + s * 1000).toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'});
const dist = (a, b) => map.distance(a, b);
function toast(t, ms = 2500) { const e = $('toast'); e.textContent = t; e.hidden = false; clearTimeout(toast.h); toast.h = setTimeout(() => e.hidden = true, ms); }
// something worked: the same message with a tick that draws itself
function done(t) { toast(t); $('toast').insertAdjacentHTML('afterbegin', '<svg class="tick" viewBox="0 0 24 24" aria-hidden="true"><path pathLength="1" d="M5 12.5l4.7 4.7L19.5 7"/></svg>'); }
// for what cannot be taken back: the button fills while it is held, and only a full one acts. VoiceOver taps, so there a question comes instead
function hold(b, what, act, ms = 1100) {
  let h = 0; const off = () => { clearTimeout(h); h = 0; b.classList.remove('held'); };
  b.classList.add('hold'); b.style.setProperty('--hold', ms + 'ms');
  b.addEventListener('pointerdown', () => { b.classList.add('held'); h = setTimeout(() => { off(); act(); }, ms); });
  b.addEventListener('pointerup', () => { if (h) toast(`Keep holding to ${what}`); off(); });
  for (const e of ['pointerleave', 'pointercancel']) b.addEventListener(e, off);
  b.addEventListener('click', e => { if (!e.detail && confirm(`Do you want to ${what}?`)) act(); });
}
// rows that can be deleted: push one to the left and the button appears; the list closes the gap. drop(i) deletes the row with data-i = i
function swipable(box, drop) {
  const W = 88; let open = null;
  const slide = (row, x) => { row.style.transform = x ? `translateX(${x}px)` : ''; if (open && open !== row) open.style.transform = ''; open = x ? row : null; };
  box.querySelectorAll('.row[data-i]').forEach(row => {
    const w = Object.assign(document.createElement('div'), {className: 'swipe'}), del = Object.assign(document.createElement('button'), {className: 'del', textContent: 'Delete'});
    row.before(w); w.append(del, row); let x0 = 0, y0 = 0, at = 0, x = 0, on = null;                 // on: null = not decided, true = sideways, false = the list scrolls
    row.addEventListener('touchstart', e => { x0 = e.touches[0].clientX; y0 = e.touches[0].clientY; at = x = open === row ? -W : 0; on = e.touches.length === 1 ? null : false; }, {passive: true});
    row.addEventListener('touchmove', e => {
      const dx = e.touches[0].clientX - x0, dy = e.touches[0].clientY - y0; if (on === null && Math.hypot(dx, dy) > 6) on = Math.abs(dx) > Math.abs(dy);
      if (!on) return; e.stopPropagation(); if (e.cancelable) e.preventDefault(); row.classList.add('drag', 'moved');
      x = Math.min(0, at + dx); if (x < -W) x = -W + (x + W) * .25; row.style.transform = `translateX(${x}px)`;                              // past the button it gives way only a little
    }, {passive: false});
    const end = () => { row.classList.remove('drag'); if (on) slide(row, x < -W / 2 ? -W : 0); };
    row.addEventListener('touchend', end); row.addEventListener('touchcancel', end);
    row.addEventListener('click', e => { if (open === row) { e.stopImmediatePropagation(); slide(row, 0); } }, true);
    row.addEventListener('transitionend', () => { if (!row.style.transform) row.classList.remove('moved'); });      // the red field shows only when it is needed: it would shine through at the corners
    del.onclick = () => { w.style.height = w.offsetHeight + 'px'; void w.offsetHeight; w.classList.add('gone'); w.style.height = 0; open = null;
      setTimeout(() => { const g = w.parentElement; w.remove(); if (g && !g.children.length) { const t = g.previousElementSibling; if (t && t.matches('h3')) t.remove(); g.remove(); } drop(+row.dataset.i); }, 230); };
  });
}
// the marked field of a row of tabs slides to its new place, front edge first (app.css)
document.addEventListener('pointerdown', e => { const b = e.target.closest && e.target.closest('.seg button'); if (!b) return;
  const all = [...b.parentElement.children]; b.parentElement.classList.toggle('back', all.indexOf(b) < all.findIndex(x => x.classList.contains('on'))); });
const ICON = {
  straight: 'M12 2l6 6h-4v14h-4V8H6z',
  flyover: 'M12 2l5 5h-3.5v5h-3V7H7zM2 19c3-5.5 17-5.5 20 0v2.5c-3-5-17-5-20 0z',
  underpass: 'M2 4.5c3 5 17 5 20 0V7c-3 5.5-17 5.5-20 0zM12 22l-5-5h3.5v-5h3v5H17z',
  ground: 'M12 2l6 6h-4v8h-4V8H6zM2 19h20v3H2z',
  right: 'M4 22V12a4 4 0 0 1 4-4h8V4l6 6-6 6v-4H8v10z',
  left: 'M20 22V12a4 4 0 0 0-4-4H8V4L2 10l6 6v-4h8v10z',
  uturn: 'M8 22V9a5 5 0 0 1 10 0v5h3l-5 6-5-6h3V9a1 1 0 0 0-2 0v13z',
  slight_right: 'M7 22v-8.5L13.2 7.300H9V3h11v11h-4V10L11 15v7z',
  slight_left: 'M17 22v-8.5L10.800 7.300H15V3H4v11h4V10l5 5v7z',
  roundabout: 'M10 22v-4.300a6 6 0 1 1 7.800-6.900l3-.8-3.800 5.500-5.300-3.700 2.900-.4A3 3 0 1 0 12 14.900l2 .3V22z',
  start: 'M12 2l6 6h-4v14h-4V8H6z',
  arrive: 'M12 2a7 7 0 0 0-7 7c0 5 7 13 7 13s7-8 7-13a7 7 0 0 0-7-7zm0 9.5A2.5 2.5 0 1 1 12 6.5a2.5 2.5 0 0 1 0 5z'};
const svg = k => `<svg viewBox="0 0 24 24"><path d="${ICON[k] || ICON.straight}"/></svg>`;
const TRAFFIC_C = ['#2b50ff', Style.JAM.moderate, Style.JAM.heavy, Style.JAM.severe], tint = () => Style.colours(map.dark);      // level 0 is free: it takes the colour of the route

// ------------------------------------------------------------------ my location
let me = LS.get('lastPos', [33.6844, 73.0479]), meHeading = 0, meSpeed = 0, meMarker = null, haveGPS = false;
let meMode = null;
function drawMe(pos) {
  const nav = document.body.classList.contains('navigating');
  if (meMode !== nav) {
    meMode = nav;
    const html = nav ? `<svg class="arrow" viewBox="0 0 24 24"><path d="M12 2l7 19-7-4-7 4z" fill="#2b50ff" stroke="#fff" stroke-width="1.6"/></svg>` : '<div class="me"></div>';
    const ic = L.divIcon({className: '', html, iconSize: nav ? [42, 42] : [24, 24], iconAnchor: nav ? [21, 21] : [12, 12]});
    if (!meMarker) meMarker = L.marker(pos || me, {icon: ic, zIndexOffset: 1000, interactive: false}).addTo(map); else meMarker.setIcon(ic);
  }
  meMarker.setLatLng(pos || Motion.shown || me);
  if (nav) { const a = meMarker.el.firstChild; if (a) a.style.transform = `rotate(${(Motion.hd || meHeading) - map.getBearing()}deg)`; }
}
// ------------------------------------------------------------------ continuous motion (60 fps)
// GPS / simulation give ~1 fix per second. Between fixes we dead-reckon along the route at the measured speed,
// and blend corrections in over ~0.5 s instead of jumping. Heading and camera are smoothed every frame.
// vehicle model for the current travel mode / vehicle type (models generated by tools/make_models.py)
const VEH3D = {car: {len: 4.4, px: 58}, motorcycle: {len: 2.1, px: 48}, bicycle: {len: 1.8, px: 46}, person: {len: 1.2, px: 40},
  bus: {len: 11.5, px: 72}, truck: {len: 7.4, px: 66}, rickshaw: {len: 2.6, px: 52},
  // the user's own car (My car): one model per body style, generated by the server in the car's exact colour
  car_sedan: {len: 4.6, px: 58}, car_hatchback: {len: 4.0, px: 56}, car_mini: {len: 3.4, px: 54}, car_suv: {len: 4.7, px: 60},
  car_pickup: {len: 5.3, px: 62}, car_van: {len: 4.8, px: 60}, car_coupe: {len: 4.5, px: 58},
  bike_standard: {len: 1.95, px: 48}, bike_sport: {len: 2.05, px: 48}, bike_scooter: {len: 1.8, px: 46}, bike_cruiser: {len: 2.3, px: 50}};
// the colour for a model: your own car's exact paint, else the chosen preset colour
function vehColour(name) { return /^(car|bike)_/.test(String(name)) && S.myCar ? S.myCar.hex : S.vehColour || 'white'; }
function vehModel() {
  const m = typeof mode !== 'undefined' ? mode : 'drive';
  if (m === 'walk') return 'person'; if (m === 'bicycle') return 'bicycle';
  if (m === 'motorcycle') return S.myCar && S.myCar.on !== false && S.myCar.kind === 'bike' ? 'bike_' + (S.myCar.body || 'standard') : 'motorcycle';
  const v = S.vehicle || ''; const t = v === 'wheelchair' ? 'person' : v === 'motorcycle' ? 'motorcycle' : v === 'truck' ? 'truck' : v === 'bus' ? 'bus' : v === 'rickshaw' ? 'rickshaw' : 'car';
  // My car / my bike, when set: your own vehicle's shape and exact colour
  if (S.myCar && S.myCar.on !== false) { const bike = S.myCar.kind === 'bike';
    if (bike && (t === 'motorcycle' || m === 'motorcycle')) return 'bike_' + (S.myCar.body || 'standard');
    if (!bike && t === 'car') return 'car_' + (S.myCar.body || 'sedan'); }
  return t;
}
// write to the page only what changed: a page that is written to is laid out again, over the map
const put = (id, k, v) => { const e = $(id); v = String(v); if (e['_' + k] !== v || k === 'textContent' && e.textContent !== v) { e['_' + k] = v; e[k] = v; } };
const angDiff = (a, b) => ((b - a + 540) % 360) - 180;
const Motion = {
  sd: 0, hd: 0, z: 19.2, zOff: 0, userZoomT: -1e9, last: 0, shown: null, from: null, fromT: 0, lastUi: 0, raf: 0, gap: 17, half: 0,
  frame(now) {
    // 60 pictures a second; where the phone can't keep that up an even 30 looks calmer than an uneven 45. Tried again after a minute
    if (Nav.active && this.last) { const g = now - this.raf; if (g < 200) this.gap += (g - this.gap) * .03; if (!this.half && this.gap > 21) { this.half = now; } else if (this.half && now - this.half > 60000) { this.half = 0; this.gap = 17; } }
    this.raf = now; if (this.half && Nav.active && now - this.last < 30) return requestAnimationFrame(t => this.frame(t));
    const dt = Math.min(.1, (now - (this.last || now)) / 1000); this.last = now;
    if (Nav.active && Nav.fix) {
      const f = Nav.fix, age = Math.min(3, (now - f.t) / 1000);            // keep predicting up to 3 s without a fix
      const pred = Math.min(Nav.total, f.s + f.v * age);
      let sd = this.sd + f.v * dt + (pred - this.sd) * Math.min(1, dt * 2.5);
      if (Math.abs(pred - this.sd) > 120) sd = pred;                         // big correction (reroute, teleport)
      if (sd < this.sd && this.sd - pred < 25) sd = this.sd;                 // never creep backwards on small noise
      this.sd = Math.max(0, Math.min(Nav.total, sd)); Nav.sd = this.sd;
      let pos, hdg;
      if (Nav.offDist > 35) {                                               // off the line: smooth raw position
        const p = Nav.rawFix || me, k = Math.min(1, dt * 3), d = f.v * age, r = (Nav.rawHdg || 0) * Math.PI / 180;
        const tgt = [p[0] + d * Math.cos(r) / 111000, p[1] + d * Math.sin(r) / (111320 * Math.cos(p[0] * Math.PI / 180))];
        const c = this.shown || tgt; pos = [c[0] + (tgt[0] - c[0]) * k, c[1] + (tgt[1] - c[1]) * k]; hdg = Nav.rawHdg || this.hd;
      } else { pos = Nav.lanePoint(this.sd); hdg = Nav.headingAt(this.sd); }
      this.hd = (this.hd + angDiff(this.hd, hdg) * Math.min(1, dt * 6) + 360) % 360;   // path is smooth: follow it closely
      this.shown = pos; me = pos; meHeading = this.hd;
      const kmh = f.v * 3.6 / (Nav.simulating ? 3 : 1), zt = kmh > 80 ? 18.3 : kmh > 50 ? 18.8 : kmh > 25 ? 19.2 : 19.6;   // street-level, eases out with speed
      this.cxs = this.cxs == null ? (Nav.complex ?? 1) : this.cxs + ((Nav.complex ?? 1) - this.cxs) * Math.min(1, dt * .5); const cx = this.cxs;   // context camera: overview on open road, close and tilted into 3D at junctions and ramps
      this.z += (zt - 1.4 * (1 - cx) - this.z) * Math.min(1, dt * .6);
      // the camera turns after the car, eased (critically damped), so bends sweep smoothly instead of snapping
      this.cb = this.cb == null ? this.hd : this.cb; this.cbv = this.cbv || 0;
      { const w = 3.2, e = angDiff(this.cb, this.hd); this.cbv += (w * w * e - 2 * w * this.cbv) * dt; this.cb = (this.cb + this.cbv * dt + 360) % 360; }
      if (Nav.follow && !Motion.pressed) { const H = map.ml.getContainer().clientHeight, cam = {center: [pos[1], pos[0]], bearing: this.cb, pitch: this.pitch = (this.pitch ?? 55) + ((40 + 24 * cx) - (this.pitch ?? 55)) * Math.min(1, dt * 1.2), padding: {top: H * (innerWidth > innerHeight ? .3 : .42), bottom: 0, left: innerWidth > innerHeight ? Math.min(390, innerWidth * .46) : 0, right: 0}};
        // the user's zoom is kept as an offset on top of the speed-based zoom; while they are zooming, let the gesture animate
        this.zShown = (this.zShown ?? this.zOff) + (this.zOff - (this.zShown ?? this.zOff)) * Math.min(1, dt * 10);
        cam.zoom = this.z + this.zShown;
        map.ml.jumpTo(cam);
        // follow the road's height: the camera rises with the car onto flyovers / ramps (jumpTo looks at the ground only)
        { const zt2 = Math.max(0, Nav.carZ(this.sd)); this.camZ = (this.camZ ?? zt2) + (zt2 - (this.camZ ?? zt2)) * Math.min(1, dt * 4);
          if (this.camZ > .05 && mapboxgl.MercatorCoordinate) { const fc = map.ml.getFreeCameraOptions();
            fc.position = new mapboxgl.MercatorCoordinate(fc.position.x, fc.position.y, fc.position.z + this.camZ * mapboxgl.MercatorCoordinate.fromLngLat({lng: pos[1], lat: pos[0]}).meterInMercatorCoordinateUnits());
            map.ml.setFreeCameraOptions(fc); } } }
      // 3D vehicle; zoomed far out, the arrow instead
      const mpp = 40075016 * Math.cos(pos[0] * Math.PI / 180) / (512 * 2 ** map.getZoom());
      const big = map.vehOK && map.getZoom() > 15.2;
      if (big !== this.big) { this.big = big; map.showVehicle(big && Nav.active); if (meMarker) meMarker.el.style.visibility = big ? 'hidden' : ''; }
      const z = Nav.carZ(this.sd); this.zAbs = z;
      // whatever passes above the car nearby (a flyover over your road) is see-through, so the route and the car never disappear under it
      if (typeof Mesh3D !== 'undefined') Mesh3D.eye = Nav.active ? {lat: pos[0], lon: pos[1], z: this.zAbs} : null;
      // like a nav puck: never smaller than ~46 px on screen (true size from close by), so it can't vanish into the route strip
      const vlen = VEH3D[map.veh ? map.veh.name : vehModel()].len / mpp;
      this.vsc = Math.min(20, Math.max(1, 46 / vlen));
      const tun = Nav.coveredAt(this.sd); if (tun !== this.tun) { this.tun = tun; document.body.classList.toggle('intunnel', tun); }
      drawMe(pos);
      if (now - this.lastUi > 200) { this.lastUi = now; Nav.ui(); }
    } else if (this.from && meMarker) {                                     // exploring: glide between fixes
      const k = Math.min(1, (now - this.fromT) / 900), e = 1 - (1 - k) ** 3;
      this.shown = [this.from[0] + (me[0] - this.from[0]) * e, this.from[1] + (me[1] - this.from[1]) * e];
      meMarker.setLatLng(this.shown); if (k >= 1) this.from = null;
    }
    requestAnimationFrame(t => this.frame(t));
  },
  glide(prev) { this.from = this.shown || prev; this.fromT = performance.now(); }
};
requestAnimationFrame(t => Motion.frame(t));
map.ml.on('zoom', e => { if (e.originalEvent || Motion.btnZoom) Motion.userZoomT = performance.now(); });
map.ml.scrollZoom.setWheelZoomRate(1 / 200);
// while the camera follows the car, wheel/pinch adjust a zoom offset instead of fighting the follow camera
const mapEl = $('map');
addEventListener('wheel', e => {
  if (!(Nav.active && Nav.follow) || !mapEl.contains(e.target)) return;
  e.preventDefault(); e.stopPropagation();
  Motion.zOff = Math.max(-5, Math.min(2.5, Motion.zOff - e.deltaY / (e.deltaMode ? 8 : 300)));
}, {capture: true, passive: false});
let pinch = null;
const tdist = t => Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY);
addEventListener('touchstart', e => { if (Nav.active && Nav.follow && e.touches.length === 2 && mapEl.contains(e.target)) { pinch = {d: tdist(e.touches), z: Motion.zOff}; e.stopPropagation(); } }, {capture: true, passive: false});
addEventListener('touchmove', e => { if (!pinch || e.touches.length !== 2) return; e.preventDefault(); e.stopPropagation();
  Motion.zOff = Math.max(-5, Math.min(2.5, pinch.z + Math.log2(tdist(e.touches) / pinch.d))); }, {capture: true, passive: false});
addEventListener('touchend', e => { if (pinch && e.touches.length < 2) { pinch = null; e.stopPropagation(); } }, {capture: true});
// pan / rotate / tilt while navigating: pause the follow camera as soon as the map is pressed (its per-frame
// camera update would otherwise cancel the drag); a real drag leaves follow mode and shows Re-centre
let press = null;
addEventListener('pointerdown', e => {
  if (!Nav.active || !mapEl.contains(e.target) || e.target.closest('.layer')) return;
  press = {x: e.clientX, y: e.clientY, id: e.pointerId}; Motion.pressed = true;
}, true);
addEventListener('pointermove', e => {
  if (!press || e.pointerId !== press.id || !Nav.follow) return;
  if (Math.hypot(e.clientX - press.x, e.clientY - press.y) > 5) { Nav.follow = false; $('recenterBtn').hidden = false; }
}, true);
const release = () => { press = null; Motion.pressed = false; };
addEventListener('pointerup', release, true); addEventListener('pointercancel', release, true);
let autoPanned = false, userMoved = false;
mapEl.addEventListener('pointerdown', () => { userMoved = true; }, {once: true, capture: true});
mapEl.addEventListener('wheel', () => { userMoved = true; }, {once: true, capture: true, passive: true});
function startGPS() {
  Native.watch(p => {
    haveGPS = true;
    if (Nav.active && S.sim) return;          // the demo drive moves the position
    const np = [p.lat, p.lon];
    if (p.accuracy > 100 && Nav.active) return;      // a guess from phone masts: useless on a road
    if (p.heading != null && !isNaN(p.heading)) meHeading = p.heading;
    else if (dist(me, np) > 3) meHeading = bearing(me, np);
    meSpeed = p.speed != null ? p.speed * 3.6 : meSpeed;
    LS.set('lastPos', np); arrived(np);
    if (Nav.active) { Nav.rawHdg = meHeading; Nav.onPos(np, Date.now() / 1000, p.speed); }
    else { const prev = me; me = np; Motion.glide(prev);
      // first fix: centre on the user unless they already moved the map or opened something
      if (!autoPanned && !userMoved && state === 'explore') { autoPanned = true; map.flyTo(me, 16); } }
  });
}
// the engine gets the streets around you ready, and the badge shows the place and its weather; again every 3 km
let toldAt = null;
function arrived(p) {
  if (toldAt && dist(toldAt, p) < 3000) return; toldAt = p;
  API(`here?at=${p}`).then(r => { if (typeof Home !== 'undefined') Home.area(r.area); loadWeather(); }).catch(() => toldAt = null);
}
function bearing(a, b) { const y = Math.sin((b[1] - a[1]) * Math.PI / 180) * Math.cos(b[0] * Math.PI / 180);
  const x = Math.cos(a[0] * Math.PI / 180) * Math.sin(b[0] * Math.PI / 180) - Math.sin(a[0] * Math.PI / 180) * Math.cos(b[0] * Math.PI / 180) * Math.cos((b[1] - a[1]) * Math.PI / 180);
  return (Math.atan2(y, x) * 180 / Math.PI + 360) % 360; }
drawMe(); if ($('welcome').hidden) startGPS();
map.on('rotate', () => { $('compass').hidden = Math.abs(map.getBearing()) < 1 && !Nav.active;
  $('compass').firstChild.style.transform = `rotate(${-map.getBearing()}deg)`; });
$('compass').onclick = () => { if (Nav.active) { Nav.follow = false; $('recenterBtn').hidden = false; } map.northUp(); };
$('locBtn').onclick = () => { map.flyTo(me, 16.2); if (!haveGPS) toast('No GPS yet. This is your last known position'); };

// ------------------------------------------------------------------ UI state machine
let state = 'explore', place = null, from = null, to = null, mode = 'drive', routes = [], sel = 0;
function show(st) {
  const changed = st !== state; state = st;
  document.body.classList.toggle('navigating', st === 'navigate');   // synchronous: logic depends on it
  Motion.big = undefined; if (st !== 'navigate' && meMarker) meMarker.el.style.visibility = '';
  if (st === 'navigate') { map.setVehicle(vehModel(), vehColour(vehModel())); map.showVehicle(true); } else map.showVehicle(false);
  if (changed && document.startViewTransition && !document.hidden) document.startViewTransition(() => paint(st)).ready.catch(() => {}); else paint(st);
}
function paint(st) {
  $('explore').hidden = st !== 'explore' || !$('sheet').hidden; $('badge').hidden = st !== 'explore' || !$('badge').innerHTML;
  $('dirHeader').hidden = st !== 'directions'; document.body.classList.remove('editing');
  $('fabs').hidden = st === 'navigate';
  ['navTop', 'navBottom', 'navFabs', 'speed'].forEach(i => $(i).hidden = st !== 'navigate');
  if (st !== 'navigate') drawMe();
  // live traffic on every road at all times; Rasta's own guess of it only while exploring, because a route carries its own colours
  map.setLiveTraffic(S.traffic); if (st === 'explore' && S.traffic) { lyTraffic.addTo(map); loadTraffic(); } else lyTraffic.remove();
}
// ---- sheets. Each stops at a few heights (parts of the screen); drag it anywhere, its own list scrolls once it is up
function sheet(html, f = .52) {
  const b = $('sheetBody'); b.classList.toggle('fresh', html !== SKEL && !!b.querySelector(':scope>.skel')); b.innerHTML = html; $('sheet').hidden = !html; $('explore').hidden = state !== 'explore' || !!html;
  if (html) { $('sheet').stop(f); $('sheet').scrollTop = 0; }
}
function draggable(el, stops, onStop = () => {}) {
  const vh = () => innerHeight, max = () => stops[stops.length - 1];
  el.at = stops[0]; el.stop = f => { f = stops.reduce((a, b) => Math.abs(b - f) < Math.abs(a - f) ? b : a); el.at = f; el.style.maxHeight = f * 100 + 'vh'; onStop(f); };
  let y0 = 0, h0 = 0, on = null, last = 0, v = 0;                        // on: null = not decided, true = dragging, false = the list scrolls
  const start = y => { y0 = last = y; h0 = el.offsetHeight; on = null; v = 0; };
  const move = (y, e, grab) => {
    const dy = y - y0; if (on === null) { if (Math.abs(dy) < 6) return; on = grab || (dy > 0 ? el.scrollTop <= 0 : el.at < max() && el.scrollHeight > el.clientHeight + 2); if (on) { el.classList.add('drag'); y0 = y; } }
    if (!on) return; if (e.cancelable) e.preventDefault(); v = v * .6 + (y - last) * .4; last = y;
    const h = h0 - (y - y0), top = vh() * max(); el.style.maxHeight = (h > top ? top + (h - top) * .2 : h < 80 ? 80 - (80 - h) * .2 : h) + 'px';      // past its last stop it gives way only a little
  };
  const end = tap => {
    el.classList.remove('drag');
    if (on) { const h = el.offsetHeight - v * 12, near = stops.reduce((a, b) => Math.abs(b * vh() - h) < Math.abs(a * vh() - h) ? b : a); el.stop(near); }
    else if (on === null && tap) el.stop(stops[(stops.indexOf(el.at) + 1) % stops.length]);
    on = null;
  };
  let grab = false;
  el.addEventListener('touchstart', e => { grab = !!e.target.closest('.grab'); if (e.touches.length === 1 && !/INPUT|SELECT|TEXTAREA/.test(e.target.tagName) && !document.body.matches('.searching,.editing')) start(e.touches[0].clientY); else on = false; }, {passive: true});
  el.addEventListener('touchmove', e => on !== false && move(e.touches[0].clientY, e, grab), {passive: false});
  el.addEventListener('touchend', e => { end(grab); if (grab) e.preventDefault(); });
  return el;
}
draggable($('sheet'), [.2, .52, .92]);

// ------------------------------------------------------------------ search
let sugTimer = null, sugItems = [];
const rowHTML = (i, k, name, sub, right = '', cls = '') => `<button class="row ${cls}" data-i="${i}">${disc(k)}<span class="t"><b>${esc(name)}</b>${sub ? `<small>${sub}</small>` : ''}</span>${right}</button>`;
function renderSug(box, items, onPick, offline = false, title = '') {
  sugItems = items; const note = t => `<div class="empty">${t}</div>`;
  box.innerHTML = (title ? `<h3>${title}</h3>` : offline && items.length ? note('Search is not answering. These are your own places.') : '') + (items.length ? '<div class="group">' + items.map((it, i) =>
    rowHTML(i, it.me ? 'recent' : it.k || Icons.kind(it.cat === 'place' ? it.sub || 'city' : it.cat === 'poi' ? it.sub : it.cat, it.name), it.name, esc([it.sub, it.address && it.address.slice(0, 60)].filter(Boolean).join(' · ')),
      it.gid ? '<span class="r">Google</span>' : it.dist_km != null ? `<span class="r">${it.dist_km < 10 ? it.dist_km : Math.round(it.dist_km)} km</span>` : '')).join('') + '</div>' : title ? '' : note('Nothing found. Try another spelling, or add the city.'));
  box.hidden = false;
  box.querySelectorAll('.row').forEach(el => el.onclick = () => { box.hidden = true; onPick(items[+el.dataset.i]); });
}
// search that degrades gracefully: offline or on a server error, match recent and saved places on the device
function localPlaces(q) {
  const t = q.toLowerCase(), sv = LS.get('saved', {}), all = recents().concat(Object.entries(sv).filter(([, v]) => v && v.lat).map(([k, v]) => Object.assign({sub: 'Saved'}, v, {name: v.name || k})));
  const seen = new Set(); return all.filter(p => p.name && p.name.toLowerCase().includes(t) && !seen.has(p.name) && seen.add(p.name)).slice(0, 8);
}
// a point somebody sent you: "33.7, 73.05", 33°42'0"N 73°3'0"E, or a map link with the numbers in it
function pointIn(q) {
  const n = '(\\d{1,2}\\.\\d+)', dms = [...q.matchAll(/(\d{1,2})°\s*(\d{1,2})['′’]\s*(?:(\d{1,2}(?:\.\d+)?)["″”]?\s*)?([NE])/gi)];
  let t = q; try { t = decodeURIComponent(q); } catch {}
  const m = dms.length === 2 ? [0, ...dms.map(x => +x[1] + x[2] / 60 + (x[3] || 0) / 3600)]
    : t.match(new RegExp(`!3d${n}!4d${n}`)) || t.match(new RegExp(/^\s*https?:/.test(t) ? `[@=/]${n},\\s*\\+?${n}` : `^\\s*\\(?${n}\\s*°?\\s*N?\\s*[,;\\s]\\s*${n}\\s*°?\\s*E?\\)?\\s*$`, 'i'));
  const la = m && +m[1], lo = m && +m[2]; if (!m || la < 23 || la > 38 || lo < 60 || lo > 78.5) return null;
  return {name: `${la.toFixed(5)}, ${lo.toFixed(5)}`, lat: la, lon: lo, cat: 'spot', sub: 'Point on the map', dist_km: +(dist(me, [la, lo]) / 1000).toFixed(1)};
}
async function searchAPI(q, extra = '') {
  const at = pointIn(q); if (at) return {items: [at]};
  try { const r = await API(`search?q=${encodeURIComponent(q)}${extra}`); return {items: Array.isArray(r) ? r : []}; }
  catch { return {offline: true, items: localPlaces(q)}; }
}
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
function searchInto(input, box, onPick, extra = []) {
  let wait = null;      // Google's places join Rasta's own once the typing has stopped: every question counts
  const more = (own, q) => { clearTimeout(wait); if (q.length < 3 || pointIn(q)) return; wait = setTimeout(async () => {
    if (input.value.trim() !== q || box.hidden) return; const c = map.getCenter(), g = await Google.find(q, map.getZoom() > 9 ? [c.lat, c.lng] : me);
    if (g && g.length && input.value.trim() === q && !box.hidden) renderSug(box, own.slice(0, 4).concat(g.filter(x => !own.slice(0, 4).some(y => Google.same(x, y)))), onPick); }, 700); };
  input.addEventListener('input', () => {
    clearTimeout(sugTimer);
    const q = input.value.trim();
    if (input === $('q')) $('clearQ').hidden = !q;
    if (!q) { renderSug(box, extra(), onPick, false, 'Recent'); return; }
    sugTimer = setTimeout(async () => { const r = await searchAPI(q, `&near=${map.getCenter().lat},${map.getCenter().lng}`); if (input.value.trim() === q.trim()) { renderSug(box, r.items, onPick, r.offline); if (Google.on()) more(r.items, q); } }, 120);   // drop replies for text the user has since changed
  });
  input.addEventListener('keydown', async e => {
    if (e.key === 'Enter') { const r = await searchAPI(input.value, `&submit=1&near=${me}`); if (r.items.length) { box.hidden = true; onPick(r.items[0]); } else toast(`Nothing found for "${input.value.trim()}"`); }
    if (e.key === 'Escape') box.hidden = true;
  });
  input.addEventListener('focus', () => { if (input !== $('q')) input.select(); renderSug(box, input.value.trim() && input !== $('q') ? recents() : extra(), onPick, false, 'Recent'); });
}
const recents = () => LS.get('recents', []);
function addRecent(p) { if (p.gid) return;      // Google's places must not be kept
  const r = LS.get('recents', []).filter(x => x.name !== p.name); r.unshift({name: p.name, lat: p.lat, lon: p.lon, cat: p.cat || 'place', sub: p.sub || ''}); LS.set('recents', r.slice(0, 12)); }
searchInto($('q'), $('suggest'), p => openPlace(p), recents);
$('clearQ').onclick = () => { $('q').value = ''; $('q').focus(); $('q').dispatchEvent(new Event('input')); };

// ------------------------------------------------------------------ place sheet
let placeMarker = null;
const pinIcon = L.divIcon({className: '', html: '<div class="pin"></div>', iconSize: [30, 42], iconAnchor: [15, 42]});
function openPlace(p) {
  place = p; if (p.name !== 'Dropped pin') addRecent(p);
  $('q').value = ''; $('clearQ').hidden = true;
  if (placeMarker) placeMarker.remove();
  placeMarker = L.marker([p.lat, p.lon], {icon: pinIcon}).addTo(map);
  const city = p.cat === 'place' && /city|town/.test(p.sub || '');      // a whole town: show it from further away
  map.ml.flyTo({center: [p.lon, p.lat], zoom: city ? 12 : Math.max(map.getZoom(), 16.2), pitch: city ? 0 : 52, duration: 900, essential: true, offset: [0, -Math.round(innerHeight * .2)]});
  const d = dist(me, [p.lat, p.lon]);
  sheet(`<div class="title"><h2>${esc(p.name)}</h2><div class="sub">${[p.sub || p.area, fmtD(d) + ' away'].filter(Boolean).map(esc).join(' · ')}</div></div>
    <div class="tiles"><button class="main" id="pDir">${ic('car-profile')}<span id="pEta">Directions</span></button><button id="pStart">${ic('navigation-arrow')}Start</button>
    <button id="pSave">${ic('star')}Save</button><button id="pShare">${ic('share-fat')}Share</button></div><div id="pLists"></div><div id="pInfo"></div>`);
  $('pDir').onclick = () => directions(null, p);
  $('pStart').onclick = async () => { await directions(null, p); if (routes.length) startNav(); };
  $('pSave').onclick = () => saveMenu(p); showSaved(p);
  $('pShare').onclick = () => Native.share(p.name || 'Location', `https://maps.apple.com/?ll=${p.lat},${p.lon}&q=${encodeURIComponent(p.name || 'Location')}`);
  API(`route?o=${me}&d=${p.lat},${p.lon}&mode=drive&vehicle=${S.vehicle}&driver=${S.driver}&alt=0&book=0`).then(r => { if (place === p && r && r.eta_s) $('pEta').textContent = fmtT(r.eta_s); }).catch(() => {});
  placeDetails(p);
}
// ---- place details: rating, open hours, phone, website, reviews
const stars = n => '★'.repeat(Math.round(n)) + '☆'.repeat(5 - Math.round(n));
const hm = (h, m) => `${(+h % 12) || 12}${m === '00' ? '' : ':' + m} ${+h % 24 < 12 ? 'am' : 'pm'}`;
function openNow(oh) {   // handles "24/7" and "Mo-Su 09:00-22:00; Fr 14:00-22:00" style rules
  if (!oh) return null; if (/24\/7/.test(oh)) return 'Open 24 hours';
  const D = ['Su', 'Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa'], now = new Date(), d = now.getDay(), m = now.getHours() * 60 + now.getMinutes();
  const inDays = spec => spec.split(',').some(r => { const [a, b] = r.trim().split('-'); const i = D.indexOf(a), j = D.indexOf(b || a);
    return i < 0 ? false : i <= j ? d >= i && d <= j : d >= i || d <= j; });
  let res = null;
  for (const rule of oh.split(';')) {
    const mt = rule.trim().match(/^((?:[A-Z][a-z](?:-[A-Z][a-z])?,?)+)?\s*(.*)$/); if (!mt) continue;
    if (mt[1] && !inDays(mt[1])) continue;
    if (/off|closed/.test(mt[2])) { res = 'Closed today'; continue; }
    for (const t of mt[2].split(',')) { const x = t.match(/(\d\d):(\d\d)-(\d\d):(\d\d)/); if (!x) continue;
      const o = +x[1] * 60 + +x[2]; let c = +x[3] * 60 + +x[4]; if (c <= o) c += 1440;
      if (m >= o && m < c || m + 1440 < c) return `Open until ${hm(x[3], x[4])}`; res = `Closed · opens ${hm(x[1], x[2])}`; }
  }
  return res;
}
async function placeDetails(p) {
  const d = await API(`place?at=${p.lat},${p.lon}&name=${encodeURIComponent(p.name)}`); if (place !== p) return;
  if (p.gid) d.tags = {'addr:street': p.address};      // Rasta's own facts belong to its nearest place, which may be another one
  const t = d.tags, oh = openNow(t.opening_hours), ph = t.phone || t['contact:phone'], web = t.website || t['contact:website'];
  const addr = [t['addr:housenumber'], t['addr:street'], t['addr:city']].filter(Boolean).join(', ');
  const line = (icon, html) => `<div class="info">${ic(icon)}<div>${html}</div></div>`, box = $('pInfo');
  box.innerHTML = `<div class="group" id="pFacts">
    ${d.rating ? line('star', `<b>${d.rating}</b> <span class="stars">${stars(d.rating)}</span> <span class="sub">${d.count} of your ratings</span>`) : ''}
    ${t.opening_hours ? line('clock', `${oh ? `<span class="${/^Open/.test(oh) ? 'open' : 'closed'}">${esc(oh)}</span><br>` : ''}<span class="sub">${esc(t.opening_hours)}</span>`) : ''}
    ${ph ? line('phone', `<a href="tel:${esc(ph)}">${esc(ph)}</a>`) : ''}
    ${web ? line('globe', `<a href="${esc(web)}" target="_blank" rel="noopener">${esc(web.replace(/^https?:\/\/(www\.)?/, '').replace(/\/$/, ''))}</a>`) : ''}
    ${addr ? line('map-pin', esc(addr)) : ''}
    ${t.cuisine ? line('fork-knife', esc(t.cuisine.replace(/[;_]/g, ', '))) : ''}
    ${t.wheelchair === 'yes' ? line('wheelchair', 'Wheelchair accessible') : ''}
    ${line('map-trifold', `<span class="sub">${p.lat.toFixed(5)}, ${p.lon.toFixed(5)}</span>`)}</div><div id="pExtra"></div>
    <div ${p.cat === 'place' || p.cat === 'road' ? 'hidden' : ''}><h3>Your rating</h3><div class="group"><div class="rate" id="rate">${[1, 2, 3, 4, 5].map(i => `<button data-s="${i}" aria-label="${i} stars">★</button>`).join('')}</div>
    <div class="form" id="rvForm" hidden><textarea id="rvText" rows="2" placeholder="A note to yourself"></textarea><button class="btn primary" id="rvPost">Save</button></div>
    ${d.reviews.map(r => `<div class="rv"><span class="stars">${stars(r.stars)}</span> <span class="sub">${new Date(r.ts * 1000).toLocaleDateString()}</span>${r.text ? `<div>${esc(r.text)}</div>` : ''}</div>`).join('')}</div></div>`;
  placeExtras(p, d);
  if (Google.on() && (p.gid || p.cat === 'poi')) Google.facts(p, box, () => place === p && !!$('pFacts'));
  let mine = 0;
  box.querySelectorAll('#rate button').forEach(el => el.onclick = () => { mine = +el.dataset.s; $('rvForm').hidden = false;
    box.querySelectorAll('#rate button').forEach(x => x.classList.toggle('on', +x.dataset.s <= mine)); });
  $('rvPost').onclick = async () => { await POST('review', {key: d.key, stars: mine, text: $('rvText').value, driver: S.driver}); done('Rating saved'); placeDetails(p); };
}
function closePlace() { place = null; near.items = []; if (placeMarker) placeMarker.remove(); placeMarker = null; sheet(''); lyPOI.clearLayers(); }
map.on('click', async e => {
  if (state !== 'explore' || closePanels()) return;
  if (placeMarker) placeMarker.remove(); const pin = placeMarker = L.marker([e.latlng.lat, e.latlng.lng], {icon: pinIcon}).addTo(map);      // the pin at once, its name when it is known
  const r = await API(`reverse?at=${e.latlng.lat},${e.latlng.lng}`).catch(() => ({name: 'Dropped pin'})); if (placeMarker !== pin) return; if (state !== 'explore') { pin.remove(); placeMarker = null; return; }
  openPlace({name: r.name === 'Unnamed road' ? 'Dropped pin' : r.name, sub: r.area, lat: e.latlng.lat, lon: e.latlng.lng, cat: 'spot'});
});

// saved places
function setSaved(k, p) {
  const sp = LS.get('saved', {}); sp[k] = {name: p.name, lat: p.lat, lon: p.lon}; LS.set('saved', sp);
  if (S.driver) API(`places?driver=${encodeURIComponent(S.driver)}&name=${k}&at=${p.lat},${p.lon}`);
  done(`${k === 'home' ? 'Home' : 'Work'} saved`);
}
// ------------------------------------------------------------------ directions
const MODES = {drive: {mode: 'drive', veh: () => S.vehicle}, motorcycle: {mode: 'drive', veh: () => 'motorcycle'}, transit: {mode: 'transit'},
  walk: {mode: 'drive', veh: () => 'walk'}, bicycle: {mode: 'drive', veh: () => 'bicycle'}};
(function fillLeave() { const s = $('leave'); const add = (l, v) => s.add(new Option(l, v));
  const iso = d => new Date(d - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  [15, 30, 60, 120].forEach(m => add(`Leave in ${fmtT(m * 60)}`, iso(Date.now() + m * 60000)));
  const t = new Date(); t.setDate(t.getDate() + 1); t.setHours(8, 0, 0, 0); add('Tomorrow 8:00 AM', iso(t)); })();
async function directions(f, t) {
  from = f; to = t;
  $('fromIn').value = from ? from.name : 'Your location'; $('toIn').value = to ? to.name : '';
  if (state !== 'directions') show('directions'); sheet(SKEL);
  await computeRoutes(); prefetchModes();
}
searchInto($('fromIn'), $('dirSuggest'), p => { from = p.me ? null : p; $('fromIn').value = p.name; computeRoutes(); }, () => [{name: 'Your location', sub: '', lat: me[0], lon: me[1], me: true}].concat(recents()));
searchInto($('toIn'), $('dirSuggest'), p => { to = p; $('toIn').value = p.name; computeRoutes(); }, recents);
// a from / to / stop field is being typed in: the sheet takes the whole screen
$('dirHeader').addEventListener('focusin', e => e.target.closest('.field') && document.body.classList.add('editing'));
$('dirHeader').addEventListener('focusout', () => setTimeout(() => { if (document.activeElement.closest && document.activeElement.closest('.field')) return;
  document.body.classList.remove('editing'); $('dirSuggest').hidden = true; if (!from) $('fromIn').value = 'Your location'; else $('fromIn').value = from.name; if (to) $('toIn').value = to.name; }, 200));
const closePanels = () => { const o = [...document.querySelectorAll('.panel')].filter(p => !p.hidden); o.forEach(p => p.hidden = true); return o.length > 0; };
// the round x of the sheet: from directions back to the place, from a place back to the map
$('sheetX').onclick = () => {
  if (state === 'directions') { lyRoute.clearLayers(); stops = []; to = from = null; show('explore'); return place ? openPlace(place) : sheet(''); }
  closePlace(); lyRoute.clearLayers();
};
$('swapBtn').onclick = () => { const a = from, b = to; from = b; to = a || {name: 'Your location', lat: me[0], lon: me[1], me: true};
  if (from && from.me) from = null; $('fromIn').value = from ? from.name : 'Your location'; $('toIn').value = to.name; computeRoutes(); };
$('modes').onclick = e => { const b = e.target.closest('button'); if (!b) return; mode = b.dataset.mode;
  document.querySelectorAll('#modes button').forEach(x => x.classList.toggle('on', x === b)); computeRoutes(); };
['leave', 'optFuel'].forEach(i => $(i).onchange = () => computeRoutes());
const origin = () => from ? [from.lat, from.lon] : me;

function routeQuery(m, preview = true) {
  const M = MODES[m], o = origin();
  const q = new URLSearchParams({o: o.join(','), d: `${to.lat},${to.lon}`, mode: M.mode, vehicle: M.veh ? M.veh() : 'car_petrol',
    driver: S.driver, when: $('leave').value, fuel_low: $('optFuel').checked ? 1 : 0, book: preview ? 0 : 1, alt: preview ? 1 : 0});
  return q;
}
async function prefetchModes() {   // times under each way of travelling; nobody walks or cycles 40 km
  if (!to) return; const far = dist(origin(), [to.lat, to.lon]) > 40000;
  const goal = to, start = origin().join();
  for (const m of ['drive', 'motorcycle', 'transit', 'walk', 'bicycle']) {      // one after the other: together they would hold up the route you asked for
    if (to !== goal || state !== 'directions' || origin().join() !== start && from) return;
    if (far && /transit|walk|bicycle/.test(m)) { document.querySelector(`#modes [data-mode=${m}] span`).textContent = '–'; continue; }
    if (m === mode && routes.length) { document.querySelector(`#modes [data-mode=${m}] span`).textContent = fmtT(routes[0].eta_s); continue; }
    await API('route?' + routeQuery(m).toString().replace('alt=1', 'alt=0')).then(r => {
      if (to !== goal) return;
      const b = document.querySelector(`#modes [data-mode=${m}] span`); if (b && !(m === mode && routes.length)) b.textContent = r && r.eta_s ? fmtT(r.eta_s) : '–';
    }).catch(() => {});
  }
}
async function computeRoutes() {
  if (!to) return;
  lyRoute.clearLayers();
  sheet(SKEL); routes = []; const mine = computeRoutes.n = (computeRoutes.n || 0) + 1, q = routeQuery(mode).toString();
  const r = await API('route?first=1&' + q.replace('alt=1', 'alt=0')).catch(() => null);
  if (state !== 'directions' || mine !== computeRoutes.n) return;
  if (!r || r.error) return sheet(`<div class="empty"><b>No route found</b><br>${r && r.error !== 'no route' ? esc(r.error) : 'No road that this vehicle may use connects these two places.'}</div>`);
  if (r.mode === 'transit' || (r.mode === 'walk' && MODES[mode].mode === 'transit')) return showTransit(r);
  routes = [r]; sel = 0; drawRoutes(); listRoutes();
  const google = () => { const list = routes; Google.plan(list).then(ok => { if (ok && state === 'directions' && mine === computeRoutes.n && routes === list && !$('extra').innerHTML) { drawRoutes(); listRoutes(); } }); }; google();
  API('route?' + q).then(x => {        // the best route is on the screen; now the other ways
    if (state !== 'directions' || mine !== computeRoutes.n || !x || !(x.alternatives || []).length || sel || $('extra').innerHTML) return;
    routes = [x].concat(x.alternatives); drawRoutes(); listRoutes(); google(); }).catch(() => {});
}
function roadLengths(r) {   // metres driven on each named road
  const m = {};
  r.steps.forEach((s, i) => { const n = r.steps[i + 1]; const L_ = (n ? n.d : r.km * 1000) - (s.d || 0); if (s.road) m[s.road] = (m[s.road] || 0) + L_; });
  return m;
}
// "via" label: the main road for the first route; for alternatives, the longest road the others don't use, so each card reads differently
function viaName(r) {
  const own = roadLengths(r), best = o => Object.entries(o).sort((a, b) => b[1] - a[1]).map(x => x[0]);
  const i = routes.indexOf(r);
  if (i > 0) {
    const used = new Set(routes.filter((x, j) => j < i).flatMap(x => best(roadLengths(x)).slice(0, 2)));
    const uniq = best(own).filter(n => !used.has(n) && own[n] > 150);
    if (uniq.length) return uniq[0];
  }
  return best(own)[0] || '';
}
function trafficClass(r) { const lv = (r.traffic || []).reduce((a, s) => Math.max(a, s[0]), 0); return lv >= 2 ? 'red' : lv === 1 ? 'orange' : 'green'; }
// Traffic in one flowing colour: blue where it is free, over green and yellow to orange, red and dark red, fading in and out before and after a jam
const Jam = {
  // [level, from, to] in metres of a way that is `total` long
  of(r, total) {
    let at = 0; const T = (r.traffic || []).map(([lv, c]) => { let m = 0; for (let i = 1; i < c.length; i++) m += dist(c[i - 1], c[i]); at += m; return [lv, at - m, at]; }), f = total / (at || 1);
    return T.filter(([lv]) => lv).map(([lv, a, b]) => [lv, a * f, b * f]);
  },
  fade: total => Math.max(100, Math.min(900, total * .05)),
  at(jams, s, fade) { let v = 0; for (const [lv, a, b] of jams) { const d = s < a ? a - s : s > b ? s - b : 0; if (d < fade) v = Math.max(v, lv * (1 - d / fade)); } return Math.round(v * 5) / 5; },
  colour(v, free) {
    const S_ = [[0, free], [.35, '#1fa87a'], [.7, '#e3c52f'], [1, TRAFFIC_C[1]], [2, TRAFFIC_C[2]], [3, TRAFFIC_C[3]]], i = Math.max(1, S_.findIndex(([x]) => x >= v)), [a, p] = S_[i - 1], [b, q] = S_[i], f = (v - a) / (b - a);
    const n = (h, k) => parseInt(h.slice(1 + 2 * k, 3 + 2 * k), 16); return '#' + [0, 1, 2].map(k => Math.round(n(p, k) + (n(q, k) - n(p, k)) * f).toString(16).padStart(2, '0')).join('');
  },
  // a line cut into pieces of one colour each
  pieces(c, jams, total, free) {
    if (!jams.length) return [[free, c]];
    const fade = Jam.fade(total), step = fade / 5, out = []; let s = 0, v = Jam.at(jams, 0, fade), p = [c[0]];
    for (let i = 1; i < c.length; i++) { const a = c[i - 1], b = c[i], L_ = dist(a, b), n = Math.max(1, Math.ceil(L_ / step));
      for (let k = 1; k <= n; k++) { const q = k === n ? b : [a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n], w = Jam.at(jams, s + L_ * k / n, fade); p.push(q); if (w !== v) { out.push([Jam.colour(v, free), p]); p = [q]; v = w; } }
      s += L_; }
    if (p.length > 1) out.push([Jam.colour(v, free), p]); return out;
  }};
function drawRoutes() {
  lyRoute.clearLayers();
  routes.forEach((r, i) => { if (i === sel) return;
    L.polyline(r.coords, {color: tint().routeEdge, weight: 9}).addTo(lyRoute);
    L.polyline(r.coords, {color: tint().other, weight: 6}).on('click', () => { sel = i; drawRoutes(); listRoutes(); }).addTo(lyRoute)
      .bindTooltip(fmtT(r.eta_s), {permanent: true, direction: 'center', className: ''}); });
  const r = routes[sel];
  L.polyline(r.coords, {color: tint().routeEdge, weight: 13}).addTo(lyRoute);
  { const c = r.coords; let m = 0; for (let i = 1; i < c.length; i++) m += dist(c[i - 1], c[i]); Jam.pieces(c, Jam.of(r, m), m, tint().route).forEach(([color, p]) => L.polyline(p, {color, weight: 9}).addTo(lyRoute)); }
  const b = L.latLngBounds(routes.flatMap(x => x.coords.filter((_, k) => k % 20 === 0 || k === x.coords.length - 1))), span = b.n - b.s + b.e - b.w, placed = [];
  [sel].concat(routes.map((_, i) => i).filter(i => i !== sel)).forEach(i => { const x = routes[i];   // time bubbles, Google-style: selected = full time, others = difference
    // place the bubble where this route is farthest from the others (so bubbles never stack)
    const n = Math.ceil(x.coords.length / 120), others = routes.filter((_, j) => j !== i).flatMap(o => { const m = Math.ceil(o.coords.length / 200); return o.coords.filter((_, k) => k % m === 0); });
    let c = x.coords[Math.floor(x.coords.length / 2)], bd = -1;
    for (let k = Math.floor(x.coords.length * .15); k < x.coords.length * .85; k += n) {
      const d = others.reduce((m, o) => Math.min(m, Math.abs(o[0] - x.coords[k][0]) + Math.abs(o[1] - x.coords[k][1])), 1e9);
      if (d > bd) { bd = d; c = x.coords[k]; } }
    const dt = (x.eta_s - r.eta_s) / 60;
    const txt = i === sel ? fmtT(x.eta_s) : Math.abs(dt) < 1.5 ? 'Same time' : `${fmtT(Math.abs(dt) * 60)} ${dt > 0 ? 'more' : 'less'}`;
    if (placed.some(p => Math.abs(p[0] - c[0]) + Math.abs(p[1] - c[1]) < span * .12)) return; placed.push(c);
    L.marker(c, {zIndexOffset: i === sel ? 1 : 0, icon: {html: `<div class="bubble ${i === sel ? 'on' : ''}">${txt}</div>`, iconSize: [96, 30], iconAnchor: [48, 34]}})
      .on('click', () => { sel = i; drawRoutes(); listRoutes(); }).addTo(lyRoute); });
  if (to) L.marker([to.lat, to.lon], {interactive: false, icon: L.divIcon({iconSize: [30, 42], iconAnchor: [15, 42], html: `<div class="pin${r.walk_end ? ' off' : ''}"></div>`})}).addTo(lyRoute);
  if (r.fuel_stop) spot('fuel', r.fuel_stop).addTo(lyRoute);
  const wide = innerWidth > innerHeight;
  map.fitBounds(b, {paddingTopLeft: wide ? [Math.min(390, innerWidth * .46) + 60, 40] : [50, 90], paddingBottomRight: wide ? [80, 40] : [50, innerHeight * .52 + 20]});
}
const spot = (k, p) => L.marker([p.lat, p.lon], {icon: L.divIcon({iconSize: [30, 30], html: `<div class="spot">${disc(k)}</div>`})});
function listRoutes() {
  { const r0 = routes[0], b = document.querySelector(`#modes [data-mode=${mode}] span`);   // the chosen tab shows exactly the first route's time
    if (r0 && b) b.textContent = fmtT(r0.eta_s); }
  const warn = (icon, t, calm) => `<div class="warn${calm ? ' calm' : ''}">${ic(icon)}<span>${t}</span></div>`;
  sheet('<div class="group">' + routes.map((r, i) => { const F = r.features || {}, tolls = Math.round(F.tolls || 0);
    return `<div class="route ${i === sel ? 'sel' : ''}" data-i="${i}"><div>
      <span class="big ${trafficClass(r)}">${fmtT(r.eta_s)}</span>${i === 0 && routes.length > 1 ? '<span class="tag">Fastest</span>' : ''}
      <small>Arrive <b>${clock(r.eta_s + (r.parking_s || 0))}</b> · ${r.km < 100 ? r.km.toFixed(1) : Math.round(r.km)} km</small>
      <small>${esc(viaName(r) || 'Local roads')}</small><small>${F.fuel_pkr ? `Rs ${Math.round(F.fuel_pkr / 10) * 10 >= 1000 ? (Math.round(F.fuel_pkr / 10) * 10).toLocaleString() : Math.round(F.fuel_pkr)} fuel` : 'No fuel'}${tolls ? ` · ${tolls} toll plaza${tolls > 1 ? 's' : ''}` : ''}${r.parking_s > 90 ? ` · ${fmtT(r.parking_s)} to park` : ''}</small>${co2Line(F.co2_kg)}
      ${r.walk_end ? warn('car-profile', `The road ends ${fmtD(r.walk_end.m)} from the door`, true) : ''}${(r.alerts || []).map(a => warn('warning', esc(a.text))).join('')}
      ${r.fuel_stop ? warn('gas-pump', `Fuel at ${esc(r.fuel_stop.name)}`, true) : ''}</div><button class="rgo" data-i="${i}" aria-label="Start this route">GO</button></div>`;
  }).join('') + `</div><div class="btns"><button class="chip" id="stepsBtn">${ic('list-bullets')}Steps</button><button class="chip" id="adviceBtn">${ic('clock-countdown')}Best time to leave</button></div><div id="extra"></div>`, $('sheet').at);
  $('sheetBody').querySelectorAll('.route').forEach(el => el.onclick = () => { sel = +el.dataset.i; drawRoutes(); listRoutes(); });
  $('sheetBody').querySelectorAll('.rgo').forEach(b => b.onclick = e => { e.stopPropagation(); sel = +b.dataset.i; startNav(); });
  const more = html => { $('extra').innerHTML = html; $('sheet').stop(.92); };
  $('stepsBtn').onclick = () => { const st = routes[sel].steps;
    more('<div class="group">' + st.map((s, i) => { const seg = st[i + 1] ? st[i + 1].d - s.d : 0;
      return `<div class="st" data-i="${i}">${svg(s.kind || 'straight')}<div>${esc(lang() === 'ur' ? s.ur || s.text : s.en || s.text)}${s.lane ? `<div class="sub">${esc(s.lane)}</div>` : ''}</div><span class="r">${seg > 0 ? fmtD(seg) : ''}</span></div>`; }).join('') + '</div>');
    $('extra').querySelectorAll('.st').forEach(el => el.onclick = () => { const s = st[+el.dataset.i]; if (s.at) { $('sheet').stop(.5); map.ml.flyTo({center: [s.at[1], s.at[0]], zoom: 17, offset: [0, -innerHeight * .2]}); } }); };
  $('adviceBtn').onclick = async () => { more(SKEL); const a = await API(`depart_advice?o=${origin()}&d=${to.lat},${to.lon}&vehicle=${MODES[mode].veh ? MODES[mode].veh() : S.vehicle}&driver=${S.driver}`);
    const t12 = t => hm(...t.split(':'));
    more(`<h3>${a.save_s > 120 ? `Leave at ${t12(a.best.depart)} to save ${fmtT(a.save_s)}` : 'Now is a good time to leave'}</h3><div class="group">` + a.options.map(o => `<div class="info"><div>Leave ${t12(o.depart)}</div><span class="sub">${fmtT(o.eta_s)}, there at ${t12(o.arrive)}</span></div>`).join('') + '</div>'); };
}
// kg of CO2: grams while it is little
const fmtCO2 = kg => kg < .995 ? `${Math.round(kg * 100) * 10} g` : `${kg < 99.5 ? kg.toFixed(1) : Math.round(kg).toLocaleString()} kg`;
const co2Line = kg => kg == null ? '' : `<small class="co2">${ic('leaf')}${kg ? fmtCO2(kg) + ' CO₂' : 'No CO₂'}</small>`;
const SKEL = '<div class="skel"></div><div class="skel s2"></div><div class="skel"></div><div class="skel s2"></div>';
function showTransit(r) {
  lyRoute.clearLayers();
  if (r.coords && r.coords.length) { L.polyline(r.coords, {color: tint().routeEdge, weight: 13}).addTo(lyRoute); L.polyline(r.coords, {color: tint().route, weight: 9}).addTo(lyRoute);
    map.fitBounds(L.polyline(r.coords).getBounds(), {paddingTopLeft: [50, 90], paddingBottomRight: [50, innerHeight * .52 + 20]}); }
  const LC = {Red: '#d93025', Orange: '#e67700', Green: '#0b8043', Blue: '#1a73e8'}, col = l => LC[(l || '').split(' ')[0]] || '#5b5bd6';
  const leg = l => l.type === 'ride' ? ['bus', `<span class="line" style="background:${col(l.line)}">${esc(l.line)}</span><br>${esc(l.from)} to ${esc(l.to)} <span class="sub">${l.stops ? l.stops + ' stops' : ''}</span>`]
    : l.type === 'wait' ? ['clock', `Wait for ${esc(l.line)} at ${esc(l.at)}`] : l.type === 'transfer' ? ['arrows-down-up', `Change to ${esc(l.to)}`]
    : [l.type === 'bicycle' ? 'bicycle' : 'person-simple-walk', `${l.type === 'bicycle' ? 'Cycle' : 'Walk'}${l.to ? ' to ' + esc(l.to) : ''}`];
  sheet(`<div class="group"><div class="route"><div><span class="big">${fmtT(r.eta_s)}</span><small><b>${clock(r.eta_s)}</b> arrival${r.fare_pkr ? ' · Rs ' + r.fare_pkr : ''}</small>${co2Line(r.co2_kg)}</div></div></div>
    <div class="group">${r.legs.map(l => { const [i, t] = leg(l); return `<div class="leg">${ic(i)}<div>${t}</div><span class="sub">${fmtT(l.s)}</span></div>`; }).join('')}</div>${r.note ? `<div class="note">${esc(r.note)}</div>` : ''}`);
}

// ------------------------------------------------------------------ voice
const lang = () => S.voice === 'ur' ? 'ur' : 'en';
function speak(text) {
  if (S.voice !== 'off' && !Nav.muted) Native.speak(text, lang());
}
function phrase(step, d) {
  const base = lang() === 'ur' ? (step.ur || step.text) : (step.en || step.text);
  if (d == null) return base;
  const dd = d < 1000 ? `${Math.round(d / 50) * 50 || 50}` : (d / 1000).toFixed(1);
  if (/^You have arrived|^Arrive at (your )?destination/.test(step.en || step.text || '')) return lang() === 'ur' ? `${dd} ${d < 1000 ? 'میٹر' : 'کلومیٹر'} بعد منزل ہے` : `In ${dd} ${d < 1000 ? 'metres' : 'kilometres'} you will arrive`;
  return lang() === 'ur' ? `${dd} ${d < 1000 ? 'میٹر' : 'کلومیٹر'} بعد، ${base}` : `In ${d < 1000 ? dd + ' metres' : dd + ' kilometres'}, ${base}`;
}

// ------------------------------------------------------------------ lane-level guidance (Pakistan: left-hand traffic)
// Every 5 m of the route gets a planned lane (1 = kerb/left lane). Cruise in the left lane (middle on 3+ lanes),
// move to the lane a manoeuvre needs from 250 m out, taper every change over ~60 m. Car and route line both follow it.
const LANE_W = 3.3;
function laneSide() {
  const v = MODES[mode] && MODES[mode].veh ? MODES[mode].veh() : S.vehicle || 'car_petrol';
  return mode === 'motorcycle' || mode === 'bicycle' || /motorcycle|bicycle|rickshaw|truck|bus/.test(v) ? 'left' : 'right';
}
function buildLanes(r, cum) {
  const total = cum[cum.length - 1], STEP = 5, n = Math.ceil(total / STEP) + 1, carEnd = r.parkAt || total;
  const runs = r.lane_runs && r.lane_runs.length ? r.lane_runs : [[0, 1, 1]];
  const N = new Uint8Array(n), two = new Uint8Array(n), want = new Uint8Array(n), must = new Uint8Array(n);
  // cruising lane by vehicle (Pakistan drives on the left; the left lane is the slow lane): two-wheelers, rickshaws and
  // heavy vehicles (trucks, buses) keep to the left-most lane, cars to the right-most. Turns, exits and level changes
  // below override this ahead of each manoeuvre.
  const keepLeft = laneSide() === 'left';
  for (let i = 0, ri = 0; i < n; i++) { while (ri + 1 < runs.length && runs[ri + 1][0] <= i * STEP) ri++; N[i] = runs[ri][1]; two[i] = runs[ri][2]; want[i] = keepLeft ? 1 : N[i]; }
  (r.steps || []).forEach(st => {
    if (st.d == null || /start|straight/.test(st.kind || '')) return;
    const right = /right|uturn/.test(st.kind), left = /left/.test(st.kind) || st.kind === 'arrive';
    const ok = st.lanes_diagram ? st.lanes_diagram.map((x, j) => x === '*' ? j + 1 : 0).filter(Boolean) : null;
    for (let s = Math.max(0, st.d - 250); s <= Math.min(total, st.d + 10); s += STEP) {
      const i = Math.round(s / STEP), Ni = N[i];
      const lane = ok && ok.length ? (right ? Math.max(...ok) : Math.min(...ok)) : right ? Ni : left ? 1 : 0;
      if (lane) { want[i] = Math.min(Ni, lane); must[i] = 1; }
    }
  });
  (r.levels || []).forEach(ev => {
    for (let s = Math.max(0, ev.s - 500); s <= Math.min(total, ev.s + 5); s += STEP) {
      const i = Math.round(s / STEP), ok = ev.ok.filter(l => l <= N[i]); if (!ok.length) continue;
      // nearest allowed lane to where we would otherwise be (fewest lane changes)
      must[i] = 1; want[i] = ok.reduce((b, l) => Math.abs(l - want[i]) < Math.abs(b - want[i]) ? l : b, ok[0]);
    }
  });
  // one lane at a time: after a road widens or a ramp joins, the car crosses over lane by lane, faster only when a turn is coming
  for (let i = 1, held = 0; i < n; i++) { const was = Math.min(want[i - 1], N[i]), pace = must[i] ? 10 : 24; held++;
    if (want[i] === was || i * STEP < 40) continue; if (held < pace) want[i] = was; else { want[i] = was + Math.sign(want[i] - was); held = 0; } }
  const raw = new Float32Array(n), off = new Float32Array(n), W = 6;
  for (let i = 0; i < n; i++) { const Ni = N[i], L = Math.min(want[i], Ni); raw[i] = i * STEP > carEnd ? 0 : two[i] ? (Ni - L + .5) * LANE_W : ((Ni + 1) / 2 - L) * LANE_W; }
  for (let i = 0; i < n; i++) { let a = 0, c = 0; for (let j = Math.max(0, i - W); j <= Math.min(n - 1, i + W); j++) { a += raw[j]; c++; }
    off[i] = a / c * Math.min(1, i * STEP / 20, Math.max(0, carEnd - i * STEP) / 20); }
  // the smoothing must never carry the car out of the road it is on (a wide road's lane bleeding into a narrow
  // street, or across the centre line of a two-way road): clamp to the lane centres this road has, then soften
  const lim = i => { const Ni = N[i]; return two[i] ? [.5 * LANE_W, (Ni - .5) * LANE_W] : [-(Ni - 1) / 2 * LANE_W, (Ni - 1) / 2 * LANE_W]; };
  for (let i = 0; i < n; i++) { if (i * STEP > carEnd) continue; const [lo, hi] = lim(i), k = Math.min(1, i * STEP / 20, Math.max(0, carEnd - i * STEP) / 20); off[i] = Math.max(lo * k, Math.min(hi * k, off[i])); }
  { const o2 = Float32Array.from(off); for (let i = 0; i < n; i++) { let a = 0, c = 0; for (let j = Math.max(0, i - 2); j <= Math.min(n - 1, i + 2); j++) { a += o2[j]; c++; } const [lo, hi] = lim(i);
      off[i] = Math.max(Math.min(lo, 0) - .3, Math.min(Math.max(hi, 0) + .3, a / c)); } }
  return {STEP, N, want, off, two};
}

// the driven path: the planned lane sampled every metre and Gaussian-smoothed (sigma 4 m), which rounds each corner
// into an arc like a car's turning circle. The route's lane line and the car both use it, so they stay together.
function smoothPath(nav) {
  const n = Math.max(2, Math.ceil(nav.total) + 1), la = new Float64Array(n), lo = new Float64Array(n);
  for (let i = 0; i < n; i++) { const p = nav.rawLanePoint(Math.min(nav.total, i)); la[i] = p[0]; lo[i] = p[1]; }
  const K = 12, w = Array.from({length: 2 * K + 1}, (_, k) => Math.exp(-((k - K) ** 2) / (2 * 16)));
  const sla = new Float64Array(n), slo = new Float64Array(n);
  for (let i = 0; i < n; i++) {
    const r = Math.min(K, i, n - 1 - i);   // narrower near the ends so the start and the destination stay put
    let a = 0, b = 0, t = 0; for (let k = -r; k <= r; k++) { const q = w[k + K]; a += la[i + k] * q; b += lo[i + k] * q; t += q; }
    sla[i] = a / t; slo[i] = b / t;
  }
  return {la: sla, lo: slo, n};
}
// simulated driving speed every 2 m (m/s, already x3 like the demo clock): cruise at the trip's average, at most
// sqrt(a_lat * radius) in bends, braking / accelerating gently between them
function speedProfile(nav) {
  const X = 3, cruise = Math.max(3, nav.total / Math.max(60, nav.route.eta_s)) * X, n = Math.ceil(nav.total / 2) + 1, v = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const s = i * 2, a = nav.lanePoint(Math.max(0, s - 4)), b = nav.lanePoint(s), c = nav.lanePoint(Math.min(nav.total, s + 4));
    const turn = Math.abs(angDiff(bearing(a, b), bearing(b, c))) * Math.PI / 180, len = (dist(a, b) + dist(b, c)) || 1;
    const R = turn > 1e-3 ? len / turn : 1e9;
    v[i] = Math.max(Math.min(cruise, Math.sqrt(2.2 * R) * X), Math.min(cruise, 2 * X));   // never below ~7 km/h
  }
  v[n - 1] = Math.min(v[n - 1], 2);
  const acc = 1.4 * X * X, dec = 1.8 * X * X;   // v^2 = u^2 + 2as, scaled with the x3 demo clock
  for (let i = 1; i < n; i++) v[i] = Math.min(v[i], Math.sqrt(v[i - 1] ** 2 + 2 * acc * 2));
  for (let i = n - 2; i >= 0; i--) v[i] = Math.min(v[i], Math.sqrt(v[i + 1] ** 2 + 2 * dec * 2));
  v[0] = Math.max(v[0], 2);
  return v;
}

// ------------------------------------------------------------------ navigation engine (client side)
// How fast you are against what the route expects (1 = as expected): `near` follows the last minute and counts for the next 4 km,
// `far` the last ten minutes and counts for the rest. The first 90 seconds of standing still weigh little: red lights are part of the expected time.
// A stop counts for less in `far` the longer the trip still is: a red light must not add ten minutes to Lahore.
// The same sums are in App/Guide.swift, for the lock screen.
const Pace = {near: 1, far: 1, moved: false, still: 0,
  reset() { this.near = this.far = 1; this.moved = false; this.still = 0; },
  feed(v, expected, dt, rest) {
    if (v > Math.min(2, expected / 2)) this.moved = true; if (!this.moved || !(dt > 0)) return;            // not on the way yet
    this.still = v < Math.min(1.5, expected / 4) ? this.still + Math.min(dt, 5) : 0;
    const r = Math.min(2.5, v / Math.max(1, expected)), to = (was, tau) => was + (r - was) * (1 - Math.exp(-Math.min(dt, 5) / tau));
    this.near = Math.min(1.8, Math.max(.35, to(this.near, this.still > 90 ? 60 : this.still ? 300 : 45))); this.far = Math.min(1.6, Math.max(.5, to(this.far, this.still ? Math.max(600, rest) : 600)));
  },
  left(first, rest) { return first / this.near + rest / this.far; }};
const Nav = {
  active: false, route: null, cum: [], idx: 0, s: 0, off: 0, said: {}, t0: 0, follow: true, muted: false, probe: [], lastReroute: 0, simT: null,
  start(r) {
    this.active = true; Live.begin(); this.route = r; this.idx = 0; this.s = 0; this.sd = 0; Motion.sd = 0; this.fix = null; this.offDist = 0; this.off = 0; this.simulating = false; this.said = {}; this.t0 = this.routeT0 = Date.now() / 1000; this.follow = true; this.probe = [];
    const c = r.coords; this.cum = [0]; for (let i = 1; i < c.length; i++) this.cum.push(this.cum[i - 1] + dist(c[i - 1], c[i]));
    this.total = this.cum[this.cum.length - 1]; this.lanes = buildLanes(r, this.cum);
    this.path = null; this.path = smoothPath(this); this.vprof = speedProfile(this);
    // the height the car drives at: the deck profile with the same ~15 m vertical curve the 3D decks are built with
    this.zs = null;
    { const P = [], n = Math.ceil(this.total / 1.5) + 1; for (let i = 0; i < n; i++) P.push(this.zAt(i * 1.5));
      const R5 = 5, zs = new Float32Array(n); for (let i = 0; i < n; i++) { let t = 0, c = 0; for (let j = -R5; j <= R5; j++) { const k = i + j; if (k >= 0 && k < n) { t += P[k]; c++; } } zs[i] = t / c; }
      this.zs = zs;
        this.base = Float32Array.from(zs); }
    Motion.cb = null; Motion.cbv = 0;
    lyRoute.clearLayers();
    // the whole way as a line on the ground; the next kilometres get the 3D strip on top (paint)
    const way = this.way = []; this.wayLines = []; for (let s = 0; s < this.total; s += 6) { const p = this.lanePoint(s); way.push([p[0], p[1], this.zAt(s)]); }
    { const p = this.lanePoint(this.total); way.push([p[0], p[1], this.zAt(this.total)]); }
    this.traffic();
    // callouts where the road level changes
    (r.levels || []).forEach(ev => { const p = this.pointAt(Math.max(0, ev.s - 20));
      const t = ev.kind === 'flyover' ? ['up', 'GO UP', 'Flyover'] : ev.kind === 'underpass' ? ['down', 'GO BELOW', 'Underpass'] : ['ground', 'STAY', 'Ground level'];
      L.marker(p, {interactive: false, icon: L.divIcon({className: '', iconSize: [104, 44], iconAnchor: [52, 52],
        html: `<div class="lvlcall ${t[0]}"><b>${t[1]}</b><span>${t[2]}</span></div>`})}).addTo(lyRoute); });
    L.marker(c[c.length - 1], {icon: pinIcon}).addTo(lyRoute);
    show('navigate'); sheet('');
    if (!(r.steps[1] && r.steps[1].d < 150)) speak(phrase(r.steps[0]));      // a turn right away: that is what to say
    this.ui();
    if (S.sim) { this.simulate(); Native.drive(this.script()); toast('Demo drive', 4000); }
    else { if (!haveGPS) toast('Waiting for GPS. Guidance starts when your position is found', 6000); else this.onPos(me, Date.now() / 1000); Native.drive(this.script());
      LS.set('driving', {to: {name: to.name, lat: to.lat, lon: to.lon, cat: to.cat}, mode, ts: Date.now()}); }
  },
  stop(arrived) {
    Native.drive(null); LS.set('driving', null);
    document.body.classList.remove('intunnel', 'focus'); if (typeof Mesh3D !== 'undefined') Mesh3D.eye = null; map.setDriveLabels(false); Motion.tun = false; if (typeof Mesh3D !== 'undefined') Mesh3D.setNav([]); map.setFocus && map.setFocus(false);
    this.active = false; this.flush(true); Live.end(); this.finalTo = null; tripMenu(false); clearInterval(this.simT);
    if (this.route && this.route.trip_id) {
      if (arrived) POST('trip_done', {trip_id: this.route.trip_id, actual_s: Date.now() / 1000 - this.routeT0, gps: !this.simulating, driver: S.driver});
      else API(`trip_cancel?trip=${this.route.trip_id}`);
    }
    show('explore'); lyRoute.clearLayers(); map.northUp(); Style.setDrive(map.ml, false);
    if (arrived) sheet(`<div class="title"><h2>You have arrived</h2><div class="sub">${esc(to ? to.name : '')} · ${fmtT(Date.now() / 1000 - this.t0)} trip</div></div>
      <div class="btns"><button class="btn primary" id="doneBtn" style="flex:1">Done</button><button class="btn" id="parkBtn" style="flex:1">${ic('letter-circle-p')}Save parking</button></div>`),
      $('doneBtn').onclick = () => sheet(''), $('parkBtn').onclick = () => saveParking(me);
  },
  // the detailed 3D strip and exact heights, from 1 km behind to 7 km ahead (a whole intercity route would be far too much): done again every 3 km
  // the traffic on the way ahead: on the line, on the 3D strip and in the ribbon; again when newer traffic arrives
  traffic() {
    this.jams = Jam.of(this.route, this.total);
    this.wayLines.forEach(l => l.remove()); this.wayLines = [];
    const line = (p, color, weight) => { if (p.length > 1) this.wayLines.push(L.polyline(p, {color, weight, opacity: .97}).addTo(lyRoute)); }, runs = [];
    let run = null, last = null; const end = () => { if (run) runs.push(run); run = null; };
    this.way.forEach((p, i) => { const q = [p[0], p[1]], up = p[2] > .3, lv = this.jam(i * 6);      // on a flyover the 3D strip shows the way
      if (up) { if (run) run.p.push(q); end(); } else { if (!run || run.lv !== lv) { if (run) run.p.push(q); end(); run = {lv, p: last ? [last, q] : [q]}; } else run.p.push(q); }
      last = up ? null : q; }); end();
    const edge = []; runs.forEach(r => { const e = edge[edge.length - 1], q = e && e[e.length - 1]; if (q && r.p[1] && String(q) === String(r.p[1])) e.push(...r.p.slice(2)); else edge.push(r.p.slice()); });      // the white edge needs no colours: whole lines
    edge.forEach(p => line(p, '#fff', 2.9)); runs.forEach(r => line(r.p, Jam.colour(r.lv, tint().route), 2.4));
    this.painted = null; this.paint(); this.ribbon();
  },
  jam(s) { return this.jams.length ? Jam.at(this.jams, s, Jam.fade(this.total)) : 0; },
  paint() {
    const s0 = this.cur(); if (this.painted != null && Math.abs(s0 - this.painted) < 3000 || typeof Mesh3D === 'undefined') return;
    const r = this.route, A = Math.floor(Math.max(0, s0 - 1000) / 3) * 3, B = Math.min(this.total, s0 + 7000), n0 = Math.floor(A / 1.5), n1 = Math.min(this.zs.length, Math.ceil(B / 1.5)); this.painted = s0;
    // follow the decks exactly as the 3D mesh built them (welded joints, ramps lifted where they part)
    const sync = () => { if (this.route !== r) return; const q = []; for (let i = n0; i < n1; i++) { const p = this.lanePoint(Math.min(i * 1.5, this.total)); q.push([p[0], p[1], this.base[i]]); }
      Mesh3D.deckProfile(q).then(h => { if (this.route !== r) return;       // the highest surface within ~4.5 m either side, like the strip: the car never sinks into a ramp
        for (let i = 0; i < h.length; i++) { let m = -1e9; for (let j = Math.max(0, i - 3); j <= Math.min(h.length - 1, i + 3); j++) m = Math.max(m, this.base[n0 + j], h[j]); this.zs[n0 + i] = m; } }); };
    sync(); Mesh3D.onStructs = [sync];
    // coloured by level (ground, flyover, underpass) with chevrons. Only the lane to be in is shown, never the others that would do too
    const lvl = z => z > .3 ? 'up' : z < -.3 ? 'down' : 'ground', LC = {ground: tint().route, up: tint().up, down: tint().down}, strips = []; let cur = null;
    for (let s = A; s <= B; s += 3) { const q = this.lanePoint(s), z = this.zAt(s), p = [q[0], q[1], z], l = lvl(z), j = this.jam(s), k = l + '|' + j;
      if (!cur || cur.k !== k) { if (cur) cur.pts.push(p); cur = {k, pts: cur ? [cur.pts[cur.pts.length - 1], p] : [p], col: Jam.colour(j, LC[l]), half: 1.2, chev: l !== 'ground'}; strips.push(cur); }
      else cur.pts.push(p); }
    Mesh3D.setNav(strips);
  },
  // the whole trip as one line above the arrival time: where it is slow, what is done, where you are
  ribbon() {
    $('etaBtn').firstElementChild.className = 'main ' + trafficClass(this.route);
    const free = map.dark ? '#35436c' : '#d5dcee'; $('ribbon').innerHTML = '<u></u><b></b>';
    $('ribbon').style.background = this.jams.length ? `linear-gradient(90deg,${Array.from({length: 101}, (_, i) => Jam.colour(Jam.at(this.jams, this.total * i / 100, Math.max(Jam.fade(this.total), this.total * .02)), free)).join()})` : '';
  },
  // position helpers on the route polyline (distance s in metres from the start)
  pointAt(s) { const c = this.route.coords, cu = this.cum; let lo = 0, hi = cu.length - 1;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (cu[m] <= s) lo = m; else hi = m; }
    const f = Math.max(0, Math.min(1, (s - cu[lo]) / Math.max(.01, cu[hi] - cu[lo])));
    return [c[lo][0] + f * (c[hi][0] - c[lo][0]), c[lo][1] + f * (c[hi][1] - c[lo][1])]; },
  headingAt(s) { const a = this.lanePoint(Math.max(0, s - 2)), b = this.lanePoint(Math.min(this.total, s + 4)); return dist(a, b) > .5 ? bearing(a, b) : Motion.hd; },
  // road height (m) at s along the route: + on flyovers and ramps, - in underpasses; covered = inside a tunnel
  zAt(s) { const P = this.route && this.route.z_prof; if (!P || !P.length || s < P[0][0] || s > P[P.length - 1][0]) return 0;
    let lo = 0, hi = P.length - 1; while (hi - lo > 1) { const m = (lo + hi) >> 1; if (P[m][0] <= s) lo = m; else hi = m; }
    const f = (s - P[lo][0]) / Math.max(.01, P[hi][0] - P[lo][0]); return P[lo][1] + f * (P[hi][1] - P[lo][1]); },
  // the car's height above the ground at s: on the 3D deck surface where raised, on the road
  // (drawn at ground level) everywhere else, including underpasses (never below the visible road)
  carZ(s) {
    const Z = this.zs; if (!Z) return Math.max(0, this.zAt(s));
    const f = Math.max(0, Math.min(Z.length - 1, s / 1.5)), i = Math.floor(f), j = Math.min(Z.length - 1, i + 1), z = Z[i] + (Z[j] - Z[i]) * (f - i);
    // the route strip lies 12 cm above the ground and 8 cm above a deck: the car rides on it
    return z > .05 ? z + .11 : .15;
  },
  coveredAt(s) { const P = this.route && this.route.z_prof; if (!P || !P.length) return false;
    let lo = 0, hi = P.length - 1; while (lo < hi) { const m = (lo + hi) >> 1; if (P[m][0] >= s) hi = m; else lo = m + 1; } return !!(lo && P[lo][2] && P[lo - 1][2]); },
  laneAt(s) { const Ln = this.lanes; if (!Ln) return null; const f = Math.max(0, Math.min(Ln.off.length - 1, s / Ln.STEP)), i = Math.floor(f), j = Math.min(i + 1, Ln.off.length - 1);
    return {off: Ln.off[i] + (Ln.off[j] - Ln.off[i]) * (f - i), N: Ln.N[Math.round(f)], lane: Ln.want[Math.round(f)]}; },
  // the centreline point at s, moved sideways (left of travel) into the planned lane
  // the path the car drives: the planned lane, with corners rounded into arcs (see smoothPath)
  lanePoint(s) { const P = this.path; if (!P) return this.rawLanePoint(s);
    const f = Math.max(0, Math.min(P.n - 1, s)), i = Math.min(P.n - 2, Math.floor(f)), t = f - i;
    return [P.la[i] + (P.la[i + 1] - P.la[i]) * t, P.lo[i] + (P.lo[i + 1] - P.lo[i]) * t]; },
  rawLanePoint(s) { const l = this.laneAt(s); return this.offsetPoint(s, l ? l.off : 0); },
  offsetPoint(s, off) { const p = this.pointAt(s); if (!off) return p;
    const a = this.pointAt(Math.max(0, s - 4)), b = this.pointAt(Math.min(this.total, s + 4)); if (dist(a, b) < .5) return p;
    const h = (bearing(a, b) - 90) * Math.PI / 180;
    return [p[0] + off * Math.cos(h) / 111320, p[1] + off * Math.sin(h) / (111320 * Math.cos(p[0] * Math.PI / 180))]; },
  onPos(p, ts, gpsSpeed) {
    if (!this.active) return;
    this.rawFix = p;
    const c = this.route.coords;
    let best = 1e18, bi = this.idx, bp = 0;
    for (let i = Math.max(0, this.idx - 3); i < Math.min(c.length - 1, this.idx + 120); i++) {
      const [d, f] = segDist(p, c[i], c[i + 1]); if (d < best) { best = d; bi = i; bp = f; }
    }
    const s = this.cum[bi] + bp * (this.cum[bi + 1] - this.cum[bi]), now = performance.now();
    // speed along the route: GPS Doppler speed when available, else from successive fixes (smoothed)
    let v = gpsSpeed != null && gpsSpeed >= 0 ? gpsSpeed : this.fix ? Math.max(0, (s - this.fix.s) / Math.max(.2, (now - this.fix.t) / 1000)) : 0;
    if (this.fix && gpsSpeed == null) v = this.fix.v * .4 + v * .6;
    if (this.fix) Pace.feed(v / (this.simulating ? 3 : 1), this.expected(s), (now - this.fix.t) / 1000 * (this.simulating ? 3 : 1), this.due(this.total) - this.due(s));
    this.fix = {s, t: now, v: Math.min(v, 45)}; meSpeed = this.fix.v * 3.6 / (this.simulating ? 3 : 1);   // sim runs at 3x
    this.idx = bi; this.s = s; this.offDist = best;
    if ((S.share || Live.on()) && !this.simulating) { this.probe.push([p[0], p[1], ts]); if (this.probe.length >= 60) this.flush(false); }
    // off-route -> reroute (3 consecutive fixes > 45 m off, at most every 8 s)
    this.off = best > 45 ? this.off + 1 : 0;
    if (this.off >= 3 && Date.now() - this.lastReroute > 8000) return this.reroute();
    if (this.total - this.s < 25) {
      if (this.finalTo) { toast(`Arrived at ${to.name} · continuing`); to = this.finalTo; this.finalTo = null; return this.reroute(); }
      return this.stop(true);
    }
  },
  async reroute() {
    this.lastReroute = Date.now(); this.off = 0; toast('Finding a new route');
    const r = await this.fromHere();
    if (r && r.coords) { const keep = this.t0; this.start(r); this.t0 = keep; speak(lang() === 'ur' ? 'نیا راستہ' : 'New route'); }
  },
  // a new booked route from where we are now, keeping the direction of travel (no impossible turn-arounds)
  async fromHere() {
    const q = routeQuery(mode, false); q.set('o', me.join(',')); q.set('replace', this.route.trip_id || ''); q.set('alt', 0); q.set('when', '');
    const h = this.heading(); if (h != null) q.set('heading', Math.round(h));
    return API('route?first=1&' + q);
  },
  heading() { return meSpeed < 8 ? null : (this.simulating ? this.rawHdg : meHeading + 360) % 360; },
  cur() { return this.sd != null ? this.sd : this.s; },
  step() { const st = this.route.steps, s = this.cur(); let k = 0; for (let i = 0; i < st.length; i++) if ((st[i].d || 0) <= s + 8) k = i; return k; },
  remaining() {   // the arrival time stays put until it is 20 s out (a minute on a trip of hours), so that the minutes don't flicker
    const raw = this.left(), now = Date.now() / 1000, k = this.kept; if (this.simulating) return raw;
    if (!k || k.route !== this.route || Math.abs(now + raw - k.at) > Math.min(Math.max(20, raw / 200), raw / 6)) this.kept = {route: this.route, at: now + raw};
    return Math.max(0, this.kept.at - now);
  },
  left() { const s = this.cur(), a = this.due(s), b = this.due(Math.min(this.total, s + 4000)), end = this.due(this.total); return Pace.left(Math.max(0, b - a), Math.max(0, end - b)); },
  // the speed the route expects here, m/s
  expected(s) { const a = Math.max(0, Math.min(s, this.total) - 150), b = Math.min(this.total, s + 150); return Math.min(45, (b - a) / Math.max(1, this.due(b) - this.due(a))); },
  due(s) {        // seconds from the start to here at the expected speed, between the (d, t) of the steps
    const E = this.route.eta_s; let P = this.route.dues;
    if (!P) {      // live traffic changed the whole time, not the times of the steps: they get the same share
      const st = this.route.steps.filter(x => x.d != null && x.t != null), z = st[st.length - 1], k = z && z.t > 0 && z.d > this.total - 60 ? E / z.t : 1;
      P = this.route.dues = st.map(x => [x.d, Math.min(x.t * k, E)]).concat([[this.total, E]]);
    }
    for (let i = 0; i < P.length - 1; i++) if (s <= P[i + 1][0]) return P[i][1] + Math.max(0, s - P[i][0]) / Math.max(1, P[i + 1][0] - P[i][0]) * (P[i + 1][1] - P[i][1]);
    return E;
  },
  ui() {
    this.paint();
    const st = this.route.steps, k = this.step(), nx = st[k + 1], nn = st[k + 2];
    const target = nx || {kind: 'arrive', text: 'Arrive at destination', en: 'Arrive at your destination', ur: 'منزل', d: this.total};
    const dn = Math.max(0, (target.d ?? this.total) - this.cur());
    if (this.lastK !== k) { this.lastK = k; const b = $('navTop').querySelector('.banner'); b.classList.remove('morph'); void b.offsetWidth; b.classList.add('morph'); }
    put('mIcon', 'innerHTML', svg(target.kind === 'start' ? 'straight' : target.text === 'Arrive' ? 'arrive' : target.kind || 'arrive'));
    // the line under the turn runs empty over the last stretch before it; the card turns blue when it is time to act
    const from = Math.max(st[k] && st[k].d || 0, (target.d ?? this.total) - 1500);
    $('turnbar').style.transform = `scaleX(${Math.max(0, Math.min(1, dn / Math.max(60, (target.d ?? this.total) - from))).toFixed(3)})`; $('navTop').classList.toggle('now', dn < Math.max(140, meSpeed * 3.4));
    { const P = Math.min(1, this.cur() / this.total) * 100; $('ribbon').querySelector('u').style.width = P + '%'; $('ribbon').querySelector('b').style.left = P + '%'; }
    put('mDist', 'textContent', fmtD(dn));
    put('mRoad', 'textContent', stepLabel(target));
    { const here = this.laneAt(this.cur()), at = this.laneAt(Math.max(this.cur(), (target.d ?? this.total) - 30));
      const D = target.lanes_diagram, okay = D && D.map((x, j) => x === '*' ? j + 1 : 0).filter(Boolean);      // where the map knows the lanes: the one of them nearest to the planned one
      if (here && at && (D && D.length > 1 || here.N >= 2 && dn < 1500)) { const N = D ? D.length : at.N, soon = D || dn < 400, plan = okay && okay.length ? okay.reduce((a, b) => Math.abs(b - at.lane) < Math.abs(a - at.lane) ? b : a) : at.lane;
        $('lanes').hidden = false;   // lanes drawn left (kerb) to right (median)
        put('lanes', 'innerHTML', Array.from({length: N}, (_, j) => { const on = j + 1 === (soon ? plan : here.lane);
          return `<span class="${on ? 'on' : ''}" title="Lane ${j + 1} of ${N}">${svg(on && soon && target.kind !== 'arrive' ? target.kind : 'straight')}</span>`; }).join('')); }
      else $('lanes').hidden = true; }
    if (nn && nx && nn.d - nx.d < 600) {
      $('then').hidden = false; put('then', 'innerHTML', `Then ${svg(/^Arrive/.test(nn.text) || nn.kind === 'arrive' ? 'arrive' : nn.kind === 'start' ? 'straight' : nn.kind || 'straight')}<b>${esc(stepLabel(nn))}</b>`); }
    else $('then').hidden = true;
    const rem = this.remaining();
    const km = (this.total - this.cur()) / 1000;
    put('etaAt', 'textContent', clock(rem)); put('etaLeft', 'innerHTML', spell(rem).map(([n, unit]) => `<b>${n}</b><small>${unit}</small>`).join('')); put('etaKm', 'textContent', km < 10 ? km.toFixed(1) : Math.round(km));
    const cs = st[k]; $('limit').hidden = !(cs && cs.speed_limit); put('limit', 'textContent', cs && cs.speed_limit || '');
    put('curSpd', 'textContent', Math.round(meSpeed));
    // the speed turns red as it nears the limit (from 85 % of it, fully red at the limit)
    { const el = $('speed').querySelector('.cur'), lim = cs && cs.speed_limit, f = lim ? Math.max(0, Math.min(1, (meSpeed / lim - .85) / .15)) : 0;
      el.style.setProperty('--hot', f.toFixed(2)); el.classList.toggle('hot', f > .5); }
    // voice prompts at 800 / 400 / 100 m
    if (nx) for (const th of [800, 400, 100]) {
      const key = k + ':' + th;
      if (dn <= th && dn > th / 4 && !this.said[key] && (th !== 800 || meSpeed > 50)) { this.said[key] = 1; speak(th === 100 ? phrase(nx) : phrase(nx, dn)); break; }
    }
    this.levelUi(dn, target);
  },
  // flyover / underpass guidance: earlier (from 700 m) and stronger than a turn, with lanes and voice
  levelUi(dn, target) {
    const cur = this.cur(), ev = (this.route.levels || []).find(e => e.s > cur - 5);
    const d = ev ? ev.s - cur : 1e9, turnFirst = target && (target.d ?? 1e9) < (ev ? ev.s : 0) && dn < 400;
    const focus = (ev && d < 350 && d > -40) || (dn < 180 && target && target.kind !== 'arrive');
    // how complex the next stretch is (0 = open road, 1 = at the junction / ramp): drives the context camera
    const cl = x => Math.min(1, Math.max(0, x)), turny = target && !/^(arrive|straight|start)$/.test(target.kind || '');
    this.complex = Math.max(turny ? cl(1 - (dn - 120) / 480) : 0, ev ? cl(1 - (d - 150) / 550) * (d > -60 ? 1 : 0) : 0);
    if (focus !== this.focus) { this.focus = focus; document.body.classList.toggle('focus', focus); map.setFocus && map.setFocus(focus); }
    if (!ev || d > 700 || turnFirst) { $('navTop').classList.remove('lvl', 'up', 'down', 'ground'); return; }
    const K = {flyover: ['flyover', 'up', 'Take the flyover', 'Use lanes {} for the flyover', 'take the flyover', 'فلائی اوور پر چڑھیں'],
      underpass: ['underpass', 'down', 'Take the underpass', 'Use lanes {} for the underpass', 'take the underpass', 'انڈر پاس میں جائیں'],
      stay_ground: ['ground', 'ground', ev.avoid === 'underpass' ? 'Stay up, skip the underpass' : 'Stay at ground level', `Keep to lanes {}: don't take the ${ev.avoid || 'flyover'}`,
        'stay at ground level, do not take the ' + (ev.avoid || 'flyover'), 'نیچے ہی رہیں، فلائی اوور پر نہ جائیں']}[ev.kind];
    const nav = $('navTop'); nav.classList.add('lvl'); ['up', 'down', 'ground'].forEach(c => nav.classList.toggle(c, c === K[1]));
    put('mIcon', 'innerHTML', svg(K[0])); put('mDist', 'textContent', fmtD(Math.max(0, d))); put('mRoad', 'textContent', K[2] + (ev.name ? ' · ' + ev.name : ''));
    const plan = this.laneAt(ev.s), lane = plan && ev.ok.length ? ev.ok.reduce((a, b) => Math.abs(b - plan.lane) < Math.abs(a - plan.lane) ? b : a) : ev.ok[0];
    $('lanes').hidden = false;
    put('lanes', 'innerHTML', Array.from({length: ev.N}, (_, j) => `<span class="${j + 1 === lane ? 'on' : ''}">${svg(j + 1 === lane && K[1] !== 'ground' ? K[0] : 'straight')}</span>`).join(''));
    // voice: 500 m (earlier than any turn prompt) and 150 m
    for (const th of [500, 150]) { const key = 'lv' + ev.s + ':' + th;
      if (d <= th && d > th / 5 && !this.said[key]) { this.said[key] = 1;
        speak(lang() === 'ur' ? `${Math.round(d / 50) * 50} میٹر بعد ${K[5]}` : `In ${Math.round(d / 50) * 50} metres, ${ev.ok.length < ev.N ? 'use lane ' + lane + ' and ' : ''}${K[4]}`); } }
  },
  // the drive as the phone needs it to guide you by itself while another app is in front (App/Guide.swift)
  script() {
    const L_ = lang(), v = t => Native.voice(t, L_), st = this.route.steps, end = s => s.kind === 'arrive' || /^Arrive/.test(s.text || '');
    // for the lock screen and the small window (App/RideShow.swift): the turns, and when each step is reached
    const base = {coords: this.route.coords, says: [], to: to ? to.name : '', demo: this.simulating, pace: [Pace.near, Pace.far], window: true,
      turns: st.slice(1).map(s => ({at: s.d ?? this.total, kind: end(s) ? 'arrive' : ICON[s.kind] && s.kind !== 'start' ? s.kind : 'straight', road: stepLabel(s)})),
      times: (this.due(0), this.route.dues)};
    if (S.voice === 'off') return base;
    const says = st.slice(1).flatMap((n, k) => {      // each turn 100 m ahead (not before the previous one is made), and 400 m ahead on a longer stretch
      const gap = n.d - st[k].d, near = Object.assign({at: Math.max(n.d - 100, st[k].d + 10), end: n.d, key: k + ':100'}, v(phrase(n)));
      return gap > 450 ? [Object.assign({at: n.d - 400, end: n.d - 250, key: k + ':400'}, v(phrase(n, 400))), near] : [near]; });
    return Object.assign(base, {says, lost: v(L_ === 'ur' ? 'آپ راستے پر نہیں ہیں' : 'You left the route. Open Rasta for a new one')});
  },
  flush(done) {
    if (!(S.share || Live.on()) || this.probe.length < 4) { if (done) this.probe = []; return; }
    const tr = this.probe.slice(); this.probe = done ? [] : this.probe.slice(-1);
    const trip = Live.ends(); POST('probe', {trace: tr, trip, learn: S.share, vehicle: MODES[mode].veh ? MODES[mode].veh() : 'car_petrol'}).then(r => Live.measured(r, trip)).catch(() => {});
  },
  simulate() {   // demo: drive along the route at the predicted speed (x3)
    clearInterval(this.simT);
    this.simulating = true; const TICK = .25;
    let s = this.s, n = 0; this.simTo = at => { if (this.active && this.simulating) s = Math.max(s, at); };      // it went on behind another app
    this.simT = setInterval(() => {
      if (!this.active) return clearInterval(this.simT); if (n++ % 4 === 0) Native.tell('at', {s, pace: [Pace.near, Pace.far]});
      // speed from the curvature profile: eases down into every bend and back up out of it, like a real driver
      const vv = this.simSpeed(s);
      s += vv * TICK; const c = this.route.coords; let i = 0; while (i < this.cum.length - 2 && this.cum[i + 1] < s) i++;
      const f = Math.min(1, (s - this.cum[i]) / Math.max(1, this.cum[i + 1] - this.cum[i]));
      const p = [c[i][0] + f * (c[i + 1][0] - c[i][0]), c[i][1] + f * (c[i + 1][1] - c[i][1])];
      this.rawHdg = bearing(c[i], c[i + 1]); this.onPos(p, Date.now() / 1000, vv);
    }, TICK * 1000);
  },
  simSpeed(s) { const P = this.vprof; if (!P) return 10; const f = Math.max(0, Math.min(P.length - 1, s / 2)), i = Math.floor(f), j = Math.min(P.length - 1, i + 1);
    return P[i] + (P[j] - P[i]) * (f - i); }
};
// short label for a manoeuvre: the road it leads onto, or what to do when that road has no name
function stepLabel(s) {
  if (s.kind === 'arrive' || /^Arrive/.test(s.text || '')) return s.stop ? s.text.replace(/^Arrive at stop: /, '') : 'Destination';
  if (s.kind === 'roundabout') return `Exit ${s.exit}` + (s.road ? ' · ' + s.road : '');
  return s.road || {left: 'Turn left', right: 'Turn right', slight_left: 'Keep left', slight_right: 'Keep right', uturn: 'Make a U-turn'}[s.kind] || 'Continue';
}
function segDist(p, a, b) {   // metres + fraction along segment, local projection
  const ky = 111320, kx = ky * Math.cos(a[0] * Math.PI / 180);
  const ax = a[1] * kx, ay = a[0] * ky, bx = b[1] * kx, by = b[0] * ky, px = p[1] * kx, py = p[0] * ky;
  const dx = bx - ax, dy = by - ay, L2 = dx * dx + dy * dy;
  const f = L2 ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / L2)) : 0;
  return [Math.hypot(px - ax - f * dx, py - ay - f * dy), f];
}
async function startNav() {
  if (!routes.length || mode === 'transit') return toast('Follow the steps above: turn-by-turn works for driving, riding, walking and cycling');
  const chosen = routes[sel]; $('sheet').hidden = true;
  map.setDriveLabels(true); Style.setDrive(map.ml, true);
  Pace.reset();
  // start at once on the route already on screen; the engine is told in the background, so that it can learn from the trip
  Nav.start(Object.assign({}, chosen)); const use = Nav.route;
  API('route?' + routeQuery(mode, false)).then(r => { if (r && r.trip_id && Nav.route === use) use.trip_id = r.trip_id; }).catch(() => {});
}
$('exitNav').onclick = () => Nav.stop(false);
// J. tap the banner to hear the instruction again
$('navTop').onclick = () => { const st = Nav.route.steps, nx = st[Nav.step() + 1]; if (nx) speak(phrase(nx, Math.max(0, nx.d - Nav.s))); };
// pull the bar up (or tap the times): stops on the way, sharing the arrival time
const TRIP = [['fuel', 'Petrol'], ['restaurant', 'Food'], ['mosque', 'Mosque'], ['cafe', 'Café'], ['cng', 'CNG'], ['ev', 'EV charging'], ['hospital', 'Hospital'], ['atm', 'Cash']];
$('tripKinds').innerHTML = TRIP.map(([k, n]) => `<button data-k="${k}">${disc(k)}${n}</button>`).join('');
const tripMenu = on => { $('tripMenu').hidden = !on; document.body.classList.toggle('tripmenu', on); $('etaBtn').setAttribute('aria-expanded', String(on)); if (!on) $('tripList').innerHTML = ''; };
$('etaBtn').onclick = $('navBottom').querySelector('.grab').onclick = () => tripMenu($('tripMenu').hidden);
{ let y = 0; $('navBottom').addEventListener('touchstart', e => y = e.touches[0].clientY, {passive: true});
  $('navBottom').addEventListener('touchend', e => { const d = e.changedTouches[0].clientY - y; if (d < -30) tripMenu(true); else if (d > 40 && $('navBottom').scrollTop <= 0) tripMenu(false); }, {passive: true}); }
$('tripShare').onclick = () => { Native.share(`On my way to ${to.name}, arriving around ${clock(Nav.remaining())}`, `https://maps.apple.com/?ll=${me}&q=${encodeURIComponent('Where I am now')}`); tripMenu(false); };
$('tripKinds').onclick = async e => {     // what lies along the rest of the route, in the order you reach it
  const b = e.target.closest('button'); if (!b) return; const kind = b.dataset.k; $('tripList').innerHTML = SKEL;
  const c = Nav.route.coords, i0 = Nav.idx, ask = [me]; for (const km of [12, 30, 60]) if (Nav.s + km * 1000 < Nav.total) ask.push(Nav.pointAt(Nav.s + km * 1000));
  const got = (await Promise.all(ask.map(o => API(`near?at=${o}&kind=${kind}&r=12000`).catch(() => [])))).flat(), seen = new Set();
  const along = got.filter(p => !seen.has(p.lat + ',' + p.lon) && seen.add(p.lat + ',' + p.lon)).map(p => { let d = 1e9, s = 0;
    for (let i = i0; i < c.length - 1; i++) { if (Math.abs(c[i][0] - p.lat) > .02 || Math.abs(c[i][1] - p.lon) > .024) continue; const [x, f] = segDist([p.lat, p.lon], c[i], c[i + 1]); if (x < d) { d = x; s = Nav.cum[i] + f * (Nav.cum[i + 1] - Nav.cum[i]); } }
    return Object.assign(p, {off: d, ahead: s - Nav.s}); }).filter(p => p.off < 600 && p.ahead > 200).sort((a, b) => a.ahead - b.ahead).slice(0, 8);
  $('tripList').innerHTML = along.length ? '<div class="group">' + along.map((p, i) => rowHTML(i, kind, p.name, `in ${fmtD(p.ahead)} · ${p.off < 60 ? 'on your road' : fmtD(p.off) + ' off it'}`, '<span class="link">Add</span>')).join('') + '</div>' : '<div class="empty">Nothing close to your route</div>';
  $('tripList').querySelectorAll('.row').forEach(el => el.onclick = () => addStop(along[+el.dataset.i]));
};
async function addStop(p) {
  tripMenu(false); Nav.finalTo = Nav.finalTo || to; to = {name: p.name, lat: p.lat, lon: p.lon, cat: 'poi'};
  const r = await Nav.fromHere(); if (!r || !r.coords) return toast('No way to get there from here');
  const keep = Nav.t0, fin = Nav.finalTo; Nav.start(r); Nav.t0 = keep; Nav.finalTo = fin; toast(`Going by ${p.name}`);
}
// looked around while driving: ten seconds after the last touch the map goes back to the car by itself
let touched = 0; for (const t of ['pointerdown', 'pointermove']) $('map').addEventListener(t, () => { touched = Date.now(); }, {passive: true});
setInterval(() => { if (Nav.active && !Nav.follow && meSpeed > 8 && Date.now() - touched > 10000) $('recenterBtn').click(); }, 1000);
$('recenterBtn').onclick = () => { Nav.follow = true; Motion.zOff = 0; $('recenterBtn').hidden = true; };
$('routeOverview').onclick = () => { touched = Date.now(); tripMenu(false); Nav.follow = false; $('recenterBtn').hidden = false; map.fitBounds(L.polyline(Nav.route.coords).getBounds(), {padding: [120, 60]}); };
map.on('dragstart', () => { if (Nav.active) { Nav.follow = false; $('recenterBtn').hidden = false; } });
const showMute = () => $('muteBtn').innerHTML = ic(Nav.muted ? 'speaker-slash' : 'speaker-high');
$('muteBtn').onclick = () => { Nav.muted = !Nav.muted; showMute(); toast(Nav.muted ? 'Voice off' : 'Voice on', 1200); }; showMute();
const REPORTS = [['accident', 'Crash'], ['police', 'Checkpoint'], ['construction', 'Roadworks'], ['closure', 'Road closed'], ['flooding', 'Water'], ['jam', 'Jam'], ['camera', 'Camera']];
$('reportPanel').innerHTML = `<div class="phead"><h2>What do you see?</h2></div><button class="xbtn" aria-label="Close">${ic('x')}</button><div class="reports">${REPORTS.map(([k, n]) => `<button data-r="${k}">${disc(k, 1)}${n}</button>`).join('')}</div>`;
$('reportBtn').onclick = () => { $('reportPanel').hidden = false; };
$('reportPanel').onclick = async e => { const b = e.target.closest('button'); if (!b) return; $('reportPanel').hidden = true; if (!b.dataset.r) return;
  await API(`report?o=${me}&kind=${b.dataset.r === 'jam' ? 'accident' : b.dataset.r}`); done('Noted. Your routes take it into account'); if (Nav.active && /closure|flooding/.test(b.dataset.r)) Nav.reroute(); };

// ------------------------------------------------------------------ layers
let trafficTimer = null;
async function loadTraffic() {
  if (!S.traffic || Nav.active && map.getZoom() > 16) return;
  const b = map.getBounds();
  const r = await API(`traffic?bbox=${b.getSouth()},${b.getWest()},${b.getNorth()},${b.getEast()}&z=${map.getZoom()}`);
  if (!r || !r.segments) return;   // offline / interrupted
  lyTraffic.clearLayers();
  if (!map.hasLive || !map.live) r.segments.filter(([lv]) => lv).forEach(([lv, c]) => L.polyline(c, {color: TRAFFIC_C[lv], weight: map.getZoom() >= 15 ? 5 : 3, opacity: .95, renderer: rend, interactive: false}).addTo(lyTraffic));
  r.incidents.forEach(i => spot(i.closed ? 'closure' : Icons.KINDS[i.kind] ? i.kind : 'hazard', i).addTo(lyTraffic));
}
map.on('moveend', () => { clearTimeout(trafficTimer); trafficTimer = setTimeout(loadTraffic, 250); });
setInterval(loadTraffic, 60000);
if (S.traffic) lyTraffic.addTo(map);
async function showLines(on) {
  if (!on) return lyTransit.remove();
  const c = map.getCenter(), lines = await API(`transit_lines?at=${c.lat},${c.lng}`); lyTransit.clearLayers().addTo(map);
  if (!Object.keys(lines).length) return toast('No bus or metro lines are mapped here');
  const LC = {Red: '#d93025', Orange: '#e67700', Green: '#0b8043', Blue: '#1a73e8'};
  Object.entries(lines).forEach(([n, l]) => { const c = LC[n.split(' ')[0]] || '#5b5bd6'; const pts = l.shape && l.shape.length ? l.shape : l.stations.map(s => [s.lat, s.lon]);
    L.polyline(pts, {color: c, weight: 5}).addTo(lyTransit);
    l.stations.forEach(s => L.circleMarker([s.lat, s.lon], {radius: 4, color: c, fillColor: '#fff', fillOpacity: 1}).on('click', () => openPlace({name: s.name, sub: n, lat: s.lat, lon: s.lon, cat: 'transit'})).addTo(lyTransit)); });
}

setInterval(() => { const d = Nav.active && LS.get('driving', null); if (d) { d.ts = Date.now(); LS.set('driving', d); } }, 60000);
show('explore'); setTimeout(loadTraffic, 500);

// ------------------------------------------------------------------ deep links: ?to=lat,lon&name=..&mode=drive&nav=1&from=lat,lon
(async function deepLink() {
  const u = new URLSearchParams(location.search);
  if (u.get('tour')) return document.head.append(Object.assign(document.createElement('script'), {src: 'tour.js'}));      // a test run
  if (u.get('sim') === '1') S.sim = true;
  if (u.get('from')) { const [a, b] = u.get('from').split(',').map(Number); me = [a, b]; drawMe(); arrived(me); }
  if (u.get('dark')) { S.dark = u.get('dark') === '1'; setDark(S.dark); }
  if (u.get('mode')) { mode = u.get('mode'); document.querySelectorAll('#modes button').forEach(x => x.classList.toggle('on', x.dataset.mode === mode)); }
  const d = LS.get('driving', null);      // iOS closed the page or the app in the middle of a drive: carry on
  if (d && Date.now() - d.ts < 20 * 60e3 && !u.get('to')) {
    for (let i = 0; i < 40 && !haveGPS; i++) await new Promise(r => setTimeout(r, 250));
    if (!haveGPS) return LS.set('driving', null);
    mode = d.mode; await directions(null, d.to); if (routes.length) { await startNav(); toast('Carrying on with your trip'); }
  } else if (u.get('to')) {
    const [a, b] = u.get('to').split(',').map(Number);
    await directions(null, {name: u.get('name') || 'Destination', lat: a, lon: b, cat: 'place'});
    if (u.get('nav') === '1') await startNav();
  } else if (u.get('q')) { $('q').value = u.get('q'); $('q').dispatchEvent(new Event('input')); }
})();
