// Rasta: Google's places and live traffic, on Rasta's own map: in search, nearby and place details, and as the time and the colours of your
// route. Needs internet and your own key (kept in this phone's settings, never in the code); without them Rasta uses its own data.
// For private tests only: Google's terms forbid its content on another map, saving it and reading it aloud. Take this file out before Rasta
// is given to anybody else.
'use strict';

const Google = (() => {
  // Requests a day: together below the 100 a Demo Key has for each service (places = search + around + place; routes = colour), and in a
  // month below what a normal key has free (1,000 place details and coloured routes, 5,000 searches)
  const MOST = {search: 45, around: 24, place: 26, colour: 30};
  const key = () => LS.get('googleKey', '');
  // Google counts its days in California
  const day = () => new Date().toLocaleDateString('en-CA', {timeZone: 'America/Los_Angeles'});
  const used = () => { const c = LS.get('googleUsed', {}); return c.day === day() ? c : {day: day()}; };
  function take(what) { const c = used(); if ((c[what] || 0) >= MOST[what]) return false; c[what] = (c[what] || 0) + 1; LS.set('googleUsed', c); return true; }
  const full = what => LS.set('googleUsed', Object.assign(used(), {[what]: MOST[what]}));
  const why = (e, what) => { const t = String(e && e.message || e); if (/RESOURCE_EXHAUSTED|quota|429/i.test(t)) { full(what); return 'Today\'s free Google requests are used up. Rasta goes on with its own data.'; }
    return /DENIED|not authorized|API key|403/i.test(t) ? 'Google did not accept the key. Check it in the settings.' : ''; };
  function setKey(k) {
    if (k && !/^[\w.-]{20,200}$/.test(k)) return toast('This doesn\'t look like a Google key');
    LS.set('googleKey', k); done(k ? 'Key saved' : 'Key removed'); refresh();
  }

  const on = () => !!(key() && S.google !== false);
  let told = 0;
  async function ask(what, url, mask, body) {
    if (!take(what)) throw Error('quota');
    const r = await fetch(url, {method: body ? 'POST' : 'GET', headers: Object.assign({'X-Goog-Api-Key': key(), 'X-Goog-FieldMask': mask}, body && {'Content-Type': 'application/json'}), body: body && JSON.stringify(body)}).catch(e => { const c = used(); if (c[what]) LS.set('googleUsed', Object.assign(c, {[what]: c[what] - 1})); throw e; }), j = await r.json();      // without internet nothing was used
    if (!r.ok) throw Error(`${r.status} ${j.error && j.error.status} ${j.error && j.error.message}`); return j;
  }
  // Rasta goes on without Google; say why, but not again and again
  const failed = (e, what) => { const t = why(e, what); if (t && Date.now() - told > 600e3) { told = Date.now(); toast(t, 5000); } return null; };
  const PLACES = 'https://places.googleapis.com/v1/places', FACTS = 'places.id,places.displayName,places.formattedAddress,places.location,places.primaryType,places.primaryTypeDisplayName';
  const circle = ([la, lo], radius) => ({circle: {center: {latitude: la, longitude: lo}, radius}});
  const ours = a => (a.places || []).filter(p => p.location && p.displayName).map(p => ({name: p.displayName.text, lat: p.location.latitude, lon: p.location.longitude, cat: 'poi', gid: p.id, address: p.formattedAddress || '',
    sub: p.primaryTypeDisplayName ? p.primaryTypeDisplayName.text : 'Place', k: Icons.kind((p.primaryType || '').replace(/_/g, ' '), p.displayName.text), dist_km: +(dist(me, [p.location.latitude, p.location.longitude]) / 1000).toFixed(1)}));
  const find = (q, at, n = 8, radius = 20000) => ask('search', PLACES + ':searchText', FACTS, {textQuery: q, pageSize: n, languageCode: 'en', regionCode: 'PK', locationBias: circle(at, radius)}).then(ours).catch(e => failed(e, 'search'));
  const same = (a, b) => dist([a.lat, a.lon], [b.lat, b.lon]) < 80 && (x => y => x.includes(y) || y.includes(x))(a.name.toLowerCase())(b.name.toLowerCase());

  // everything Google knows about one place; one of Rasta's own is looked up by its name first
  async function details(p) {
    let id = p.gid; const at = [p.lat, p.lon];
    if (!id) { const a = await find(p.name, at, 3, 500), x = a && a.find(x => dist(at, [x.lat, x.lon]) < 250); if (!x) return null; id = x.gid; }
    return ask('place', `${PLACES}/${id}`, 'rating,userRatingCount,regularOpeningHours.weekdayDescriptions,regularOpeningHours.openNow,nationalPhoneNumber,websiteUri').catch(e => failed(e, 'place'));
  }
  async function facts(p, box, still) {
    const d = await details(p); if (!d || !still()) return;
    const fact = (icon, html) => `<div class="info">${ic(icon)}<div>${html}</div></div>`, h = d.regularOpeningHours, tel = d.nationalPhoneNumber, web = /^https?:/.test(d.websiteUri || '') ? d.websiteUri : '';
    const html = (d.rating ? fact('star', `<b>${d.rating}</b> <span class="stars">${stars(d.rating)}</span> <span class="sub">${d.userRatingCount || 0} ratings</span>`) : '')
      + (h && h.weekdayDescriptions ? fact('clock', `${h.openNow != null ? `<span class="${h.openNow ? 'open' : 'closed'}">${h.openNow ? 'Open now' : 'Closed now'}</span><br>` : ''}<span class="sub">${esc(h.weekdayDescriptions[(new Date().getDay() + 6) % 7])}</span>`) : '')
      + (tel ? fact('phone', `<a href="tel:${esc(tel.replace(/[^+\d]/g, ''))}">${esc(tel)}</a>`) : '') + (web ? fact('globe', `<a href="${esc(web)}" target="_blank" rel="noopener">${esc(web.replace(/^https?:\/\/(www\.)?/, '').replace(/[/?].*$/, ''))}</a>`) : '');
    if (html) box.insertAdjacentHTML('afterbegin', `<h3>Google</h3><div class="group">${html}</div>`);
  }

  // Google's places on the map around the middle of the screen, from close up; each spot is asked for once
  const lyG = L.layerGroup().addTo(map), seen = new Set(); let aroundT = 0;
  async function around() {
    if (!on() || state !== 'explore' || map.getZoom() < 16) return;
    const c = map.getCenter(), cell = `${Math.round(c.lat / .006)},${Math.round(c.lng / .007)}`; if (seen.has(cell)) return; seen.add(cell);
    const a = await ask('around', PLACES + ':searchNearby', FACTS, {maxResultCount: 20, languageCode: 'en', regionCode: 'PK', locationRestriction: circle([c.lat, c.lng], 450)}).then(ours).catch(e => (seen.delete(cell), failed(e, 'around')));
    if (on()) (a || []).forEach(p => { if (seen.has(p.gid)) return; seen.add(p.gid); L.circleMarker([p.lat, p.lon], {icon: p.k, radius: 8, color: '#fff', weight: 2, fillColor: '#30a46c', fillOpacity: 1}).bindTooltip(p.name).on('click', () => openPlace(p)).addTo(lyG); });
  }

  // Google's time for exactly this road: points along it, each with the direction of travel, keep Google from taking another one
  const drives = () => on() && mode === 'drive' && /^car/.test(S.vehicle);
  async function timing(c) {
    const cum = [0]; for (let i = 1; i < c.length; i++) cum.push(cum[i - 1] + dist(c[i - 1], c[i]));
    const L_ = cum[cum.length - 1], n = Math.min(L_ > 60000 ? 8 : 4, Math.floor(L_ / 1500)), via = [], at = d => { let i = 1; while (i < c.length - 1 && cum[i] < d) i++; return i; }; if (L_ < 300) return null;
    for (let k = 1; k <= n; k++) {      // the straightest of a few spots: a point in a junction could end up on the wrong road
      let best = null; for (let j = -3; j <= 3; j++) { const d = L_ * k / (n + 1) + j * 60, i = at(d), a = c[at(d - 40)], b = c[at(d + 40)], turn = Math.abs(angDiff(bearing(a, c[i]), bearing(c[i], b))) || 0; if (dist(a, b) > 20 && (!best || turn < best.turn)) best = {turn, p: c[i], h: bearing(a, b)}; }
      if (best) via.push({via: true, location: {latLng: {latitude: best.p[0], longitude: best.p[1]}, heading: Math.round(best.h + 360) % 360}});
    }
    const end = p => ({location: {latLng: {latitude: p[0], longitude: p[1]}}});
    const j = await ask('colour', 'https://routes.googleapis.com/directions/v2:computeRoutes', 'routes.duration,routes.distanceMeters,routes.polyline.geoJsonLinestring,routes.travelAdvisory.speedReadingIntervals',
      {origin: end(c[0]), destination: end(c[c.length - 1]), intermediates: via, travelMode: 'DRIVE', routingPreference: 'TRAFFIC_AWARE', extraComputations: ['TRAFFIC_ON_POLYLINE'], polylineEncoding: 'GEO_JSON_LINESTRING'});
    const r = j.routes && j.routes[0], more = r ? r.distanceMeters / L_ - 1 : 9; if (Math.abs(more) > .7) return null;
    const g = r.polyline.geoJsonLinestring.coordinates, m = [0]; for (let i = 1; i < g.length; i++) m.push(m[i - 1] + dist([g[i - 1][1], g[i - 1][0]], [g[i][1], g[i][0]]));
    const f = L_ / (m[m.length - 1] || 1), slow = ((r.travelAdvisory || {}).speedReadingIntervals || []).filter(x => /SLOW|JAM/.test(x.speed)), jams = slow.map(x => [x.speed === 'SLOW' ? 1 : 2, m[x.startPolylinePointIndex || 0] * f, m[x.endPolylinePointIndex] * f]);
    if (Math.abs(more) > .12) {      // not quite the same way: its speed still tells the time, and its jams count where both ways run on the same road
      const legs = slow.flatMap(x => g.slice(x.startPolylinePointIndex || 0, x.endPolylinePointIndex + 1).map((p, i, a) => i && [x.speed === 'SLOW' ? 1 : 2, [a[i - 1][1], a[i - 1][0]], [p[1], p[0]]]).filter(Boolean)), traffic = [];
      for (let i = 1; i < c.length; i++) { const q = [(c[i - 1][0] + c[i][0]) / 2, (c[i - 1][1] + c[i][1]) / 2], h = bearing(c[i - 1], c[i]);
        const v = legs.reduce((v, [lv, a, b]) => lv > v && q[0] > Math.min(a[0], b[0]) - 4e-4 && q[0] < Math.max(a[0], b[0]) + 4e-4 && q[1] > Math.min(a[1], b[1]) - 4e-4 && q[1] < Math.max(a[1], b[1]) + 4e-4 && segDist(q, a, b)[0] < 25 && Math.abs(angDiff(bearing(a, b), h)) < 40 ? lv : v, 0), l = traffic[traffic.length - 1]; if (l && l[0] === v) l[1].push(c[i]); else traffic.push([v, [c[i - 1], c[i]]]); }
      return {s: parseFloat(r.duration) / (1 + more), traffic: traffic.some(([v]) => v) ? traffic : null};      // nothing in common: Rasta's own idea of where it is slow stays
    }

    const lv = d => { const x = jams.find(([, a, b]) => d >= a && d < b); return x ? x[0] : 0; }, traffic = [];
    for (let i = 1; i < c.length; i++) { const v = lv((cum[i - 1] + cum[i]) / 2), l = traffic[traffic.length - 1]; if (l && l[0] === v) l[1].push(c[i]); else traffic.push([v, [c[i - 1], c[i]]]); }
    return {s: parseFloat(r.duration), traffic};
  }
  // a planned route: Google's time and colours; the other ways are moved by the same share
  const last = {};
  const lay = r => { const x = last.at && Date.now() - last.at < 300e3 && last.n === r.coords.length && String(last.a) === String(r.coords[0]) && String(last.b) === String(r.coords[last.n - 1]) && last; if (!x) return 0;
    const k = x.s / r.eta_s; for (const e of ['eta_p10', 'eta_p90']) if (r[e]) r[e] *= k; r.eta_s = x.s; if (x.traffic) r.traffic = x.traffic; r.google = x.at; delete r.dues; return k; };
  async function plan(list) {
    if (!drives() || $('leave').value) return false; const r = list[0], c = r.coords;
    if (r.google) return false;
    if (!lay(r)) { const x = await timing(c).catch(e => failed(e, 'colour')); if (!x) return false; Object.assign(last, {traffic: null}, x, {at: Date.now(), n: c.length, a: c[0], b: c[c.length - 1]}); const was = r.eta_s; lay(r); r.share = r.eta_s / was; last.share = r.share; }
    list.slice(1).forEach(a => { if (!a.google) { a.eta_s *= last.share; a.google = last.at; } });
    return true;
  }
  // on the way: the rest of the road again every 5 minutes. Google's time knows the jams, so your pace starts afresh from it
  let busy = false;
  async function onTheWay() {
    const r = Nav.route; if (busy || !Nav.active || !drives() || !r || r.via || Date.now() - (r.google || 0) < 300e3) return;
    const s = Nav.cur(), left = Nav.total - s; if (left < 1500) return; busy = true; r.google = Date.now();
    let i = Nav.idx + 1; const c = [Nav.lanePoint(s)].concat(r.coords.slice(i)), x = await timing(c).catch(e => failed(e, 'colour')); busy = false;
    if (!x || Nav.route !== r || !Nav.active) return;
    const t0 = Nav.due(s), old = Nav.due(Nav.total) - t0, k = x.s / Math.max(1, old);
    r.dues = r.dues.filter(([d]) => d < s).concat([[s, t0]], r.dues.filter(([d]) => d > s).map(([d, t]) => [d, t0 + (t - t0) * k])); r.eta_s = t0 + x.s;
    if (x.traffic) { r.traffic = [[0, r.coords.slice(0, i + 1)]].concat(x.traffic); Nav.traffic(); } Pace.near = Pace.far = 1; Nav.kept = null; Native.tell('times', {times: r.dues});
  }
  setInterval(() => { onTheWay(); }, 10000);
  map.on('moveend', () => { clearTimeout(aroundT); aroundT = setTimeout(around, 700); });
  const refresh = () => { if (on()) around(); else { lyG.clearLayers(); seen.clear(); } };
  return {key, setKey, used, MOST, on, find, same, facts, plan, refresh};
})();
