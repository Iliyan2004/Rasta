// Rasta: Google's map with live traffic, Google's places and drive times in that traffic. It stands apart on purpose: Google's terms forbid
// its places and traffic on or near another map, saving them, and reading them aloud. Needs internet and your own key (kept in this
// phone's settings, never in the code). The second half puts them on Rasta's own map all the same: a switch for private tests, off
// unless you turn it on (S.googleTest). It breaks those terms and must go before Rasta is given to anybody else.
'use strict';

const rastaMap = map;
const Google = (() => {
  // Requests a day: together below the 100 a Demo Key has for each service (maps; places = search + around + place; routes = route + colour),
  // and in a month below what a normal key has free (1,000 place details and coloured routes, 5,000 searches and plain routes, 10,000 maps).
  const MOST = {map: 90, search: 45, around: 24, place: 26, route: 60, colour: 30}, KINDS = [['fuel', 'Petrol', 'petrol station'], ['restaurant', 'Food', 'restaurant'], ['atm', 'Cash', 'ATM'], ['pharmacy', 'Pharmacy', 'pharmacy'], ['hospital', 'Hospitals', 'hospital'], ['shop', 'Shops', 'supermarket'], ['cafe', 'Cafés', 'cafe']];
  const el = document.createElement('section'); el.id = 'google'; el.className = 'layer'; el.hidden = true; el.setAttribute('aria-label', 'Google map'); document.body.append(el);
  let map = null, loading = null, usedKey = null, refused = false, marks = [], line = null, dot = null, found = [], turn = 0;
  const key = () => LS.get('googleKey', '');
  // Google counts its days in California
  const day = () => new Date().toLocaleDateString('en-CA', {timeZone: 'America/Los_Angeles'});
  const used = () => { const c = LS.get('googleUsed', {}); return c.day === day() ? c : {day: day()}; };
  function take(what) { const c = used(); if ((c[what] || 0) >= MOST[what]) return false; c[what] = (c[what] || 0) + 1; LS.set('googleUsed', c); return true; }
  const full = what => LS.set('googleUsed', Object.assign(used(), {[what]: MOST[what]}));
  const SPENT = 'Today\'s free Google requests are used up. They start again tomorrow. Rasta\'s own search always works.';
  const why = (e, what) => { const t = String(e && e.message || e); if (/RESOURCE_EXHAUSTED|OVER_QUERY_LIMIT|quota|429/i.test(t)) { full(what); return SPENT; }
    return /DENIED|not authorized|API key|403|ApiNotActivated/i.test(t) ? 'Google did not accept the key for this. Check it in the settings.' : navigator.onLine === false ? 'This needs internet' : 'Google is not answering. Please try again.'; };

  function load() {
    if (loading) return loading;
    usedKey = key();
    return loading = new Promise((ok, no) => {
      window.gm_authFailure = () => { refused = true; no(Error('DENIED')); below(note('Google did not accept this key.') + keyForm()); };
      window.googleReady = ok; const s = document.createElement('script');
      s.src = `https://maps.googleapis.com/maps/api/js?key=${encodeURIComponent(usedKey)}&v=weekly&loading=async&callback=googleReady&language=en&region=PK`;
      s.onerror = () => { s.remove(); loading = null; no(Error('offline')); }; document.head.append(s);
    });
  }
  const note = t => `<div class="empty">${esc(t)}</div>`;
  const below = html => { const b = el.querySelector('.gbelow'); if (b) { b.innerHTML = html; b.scrollTop = 0; wire(b); } };
  const keyForm = () => `<div class="form gkey"><input placeholder="Google key" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false"><button class="btn primary wide">Use this key</button></div>`;
  function wire(b) { const f = b.querySelector('.gkey'); if (f) f.querySelector('button').onclick = () => setKey(f.querySelector('input').value); }
  function setKey(k) {
    k = k.trim(); if (k && !/^[\w.-]{20,200}$/.test(k)) { toast('This doesn\'t look like a Google key'); return false; }
    LS.set('googleKey', k); if (!k) { done('Key removed'); return true; }
    if (usedKey && (usedKey !== k || refused)) { LS.set('googleOpen', 1); location.reload(); return true; }      // Google's code takes one key per start
    done('Key saved'); if (!el.hidden) open(); return true;
  }

  async function open(q = '') {
    el.hidden = false; document.activeElement.blur();
    if (!el.firstChild) {
      el.innerHTML = `<div class="gtop"><button class="card round" id="gBack" aria-label="Back to Rasta's map">${ic('caret-left')}</button><label class="searchbar card"><input placeholder="Search Google" autocomplete="off" autocorrect="off" spellcheck="false" enterkeyhint="search"></label></div>
        <div class="gmap"></div><div class="gbelow"></div>`;
      $('gBack').onclick = close; const i = el.querySelector('.gtop input'); i.onkeydown = e => { if (e.key === 'Enter' && i.value.trim()) { i.blur(); search(i.value.trim()); } };
    }
    if (!key()) return below(`<h2>Google's map</h2><p class="sub">Live traffic, Google's places and drive times in that traffic. It needs internet and your own Google key.</p>${keyForm()}`);
    if (!map) {
      if (!take('map')) return below(note(SPENT));
      below(note('Opening Google\'s map'));
      try {
        await load(); const {Map} = await google.maps.importLibrary('maps');
        map = new Map(el.querySelector('.gmap'), {center: {lat: me[0], lng: me[1]}, zoom: 14, disableDefaultUI: true, gestureHandling: 'greedy', colorScheme: document.body.classList.contains('dark') ? 'DARK' : 'LIGHT'});
        new google.maps.TrafficLayer({map});
        map.addListener('click', e => { if (e.placeId) { e.stop(); place({id: e.placeId, at: e.latLng}); } });
      } catch (e) { if (!el.querySelector('.gkey')) below(note(why(e, 'map'))); return; }
    }
    const at = {lat: me[0], lng: me[1]};
    if (dot) dot.setPosition(at); else dot = new google.maps.Marker({map, position: at, clickable: false, icon: {path: google.maps.SymbolPath.CIRCLE, scale: 8, fillColor: '#2446e8', fillOpacity: 1, strokeColor: '#fff', strokeWeight: 3}});
    if (q) { el.querySelector('.gtop input').value = q; return search(q); }
    if (!found.length && !refused) home();
  }
  function close() { el.hidden = true; wipe(); found = []; const i = el.querySelector('.gtop input'); if (i) i.value = ''; }
  function wipe() { turn++; marks.forEach(m => m.setMap(null)); marks = []; if (line) line.setMap(null); line = null; }
  function home() {
    below(`<div class="filters">${KINDS.map(([k, n], i) => `<button class="chip" data-i="${i}">${n}</button>`).join('')}</div><div class="note">Colours on the roads are Google's live traffic. Tap a place on the map to see it.</div>`);
    el.querySelectorAll('.gbelow .chip').forEach(b => b.onclick = () => search(KINDS[+b.dataset.i][2]));
  }
  const pin = (at, label, f) => { const m = new google.maps.Marker({map, position: at, label: label && {text: label, color: '#fff', fontWeight: '700'}}); if (f) m.addListener('click', f); marks.push(m); };

  async function search(q) {
    if (!map) return; wipe(); found = []; const mine = turn;
    if (!take('search')) return below(note(SPENT));
    below(note('Searching'));
    try {
      const {Place} = await google.maps.importLibrary('places'), c = map.getCenter();
      const r = await Place.searchByText({textQuery: q, fields: ['id', 'displayName', 'formattedAddress', 'location', 'primaryTypeDisplayName'], locationBias: {center: {lat: c.lat(), lng: c.lng()}, radius: 15000}, maxResultCount: 12, language: 'en', region: 'pk'});
      if (mine !== turn) return; found = r.places || [];
    } catch (e) { if (mine === turn) below(note(why(e, 'search'))); return; }
    list(true);
  }
  function list(fit) {
    wipe(); if (!found.length) return below(note('Google found nothing here. Move the map or try other words.'));
    const box = new google.maps.LatLngBounds(); found.forEach((p, i) => { box.extend(p.location); pin(p.location, String(i + 1), () => place(p)); });
    below('<div class="group">' + found.map((p, i) => `<button class="row" data-i="${i}"><i class="disc" style="background-color:#d9343a"><b>${i + 1}</b></i><span class="t"><b>${esc(p.displayName || '')}</b><small>${esc([p.primaryTypeDisplayName, p.formattedAddress].filter(Boolean).join(' · '))}</small></span><span class="r">${fmtD(dist(me, [p.location.lat(), p.location.lng()]))}</span></button>`).join('') + '</div>');
    el.querySelectorAll('.gbelow .row').forEach(b => b.onclick = () => place(found[+b.dataset.i]));
    if (fit) map.fitBounds(box, 50);
  }

  async function place(p) {
    wipe(); const mine = turn, at = p.location || p.at; pin(at, ''); map.panTo(at);
    below(note('Asking Google')); let error = '';
    if (take('place')) try {
      const {Place} = await google.maps.importLibrary('places'), x = new Place({id: p.id});
      await x.fetchFields({fields: ['displayName', 'formattedAddress', 'location', 'primaryTypeDisplayName', 'rating', 'userRatingCount', 'regularOpeningHours', 'nationalPhoneNumber', 'websiteURI']}); p = x;
    } catch (e) { error = why(e, 'place'); } else error = SPENT;
    if (mine !== turn) return;
    if (!p.displayName) return below(note(error));
    const fact = (icon, html) => `<div class="info">${ic(icon)}<div>${html}</div></div>`, week = p.regularOpeningHours && p.regularOpeningHours.weekdayDescriptions, web = /^https?:/.test(p.websiteURI || '') ? p.websiteURI : '';
    below(`<div class="title"><h2>${esc(p.displayName)}</h2><div class="sub">${esc([p.primaryTypeDisplayName, fmtD(dist(me, [at.lat(), at.lng()])) + ' away'].filter(Boolean).join(' · '))}</div></div>
      <div class="gdrive sub">Checking the traffic</div>
      <div class="tiles"><button class="main" id="gGo">${ic('navigation-arrow')}Directions in Rasta</button><button id="gList">${ic(found.length ? 'list-bullets' : 'x')}${found.length ? 'All results' : 'Close'}</button></div>
      <div class="group">${p.rating ? fact('star', `<b>${p.rating}</b> <span class="sub">${p.userRatingCount || 0} ratings on Google</span>`) : ''}${week ? fact('clock', esc(week[(new Date().getDay() + 6) % 7])) : ''}
      ${p.nationalPhoneNumber ? fact('phone', `<a href="tel:${esc(p.nationalPhoneNumber.replace(/[^+\d]/g, ''))}">${esc(p.nationalPhoneNumber)}</a>`) : ''}${web ? fact('globe', `<a href="${esc(web)}" target="_blank" rel="noopener">${esc(web.replace(/^https?:\/\/(www\.)?/, '').replace(/[/?].*$/, ''))}</a>`) : ''}${p.formattedAddress ? fact('map-pin', esc(p.formattedAddress)) : ''}</div>
      ${error ? `<div class="note">${esc(error)}</div>` : ''}`);
    $('gList').onclick = () => found.length ? list(true) : (wipe(), home()); $('gGo').onclick = () => go(p.displayName, at);
    drive(at, mine);
  }
  async function drive(at, mine) {
    const say = t => { const e = el.querySelector('.gdrive'); if (mine === turn && e) e.innerHTML = t; };
    if (!take('route')) return say(esc(SPENT));
    try {
      const {Route} = await google.maps.importLibrary('routes');
      const r = await Route.computeRoutes({origin: {lat: me[0], lng: me[1]}, destination: {lat: at.lat(), lng: at.lng()}, travelMode: 'DRIVING', routingPreference: 'TRAFFIC_AWARE', fields: ['path', 'viewport', 'durationMillis', 'staticDurationMillis', 'distanceMeters']});
      if (mine !== turn) return; const x = r.routes && r.routes[0]; if (!x) return say('Google found no way there');
      const late = Math.round((x.durationMillis - x.staticDurationMillis) / 60000);
      line = new google.maps.Polyline({map, path: x.path, strokeColor: '#2446e8', strokeOpacity: .55, strokeWeight: 9, clickable: false}); if (x.viewport) map.fitBounds(x.viewport, 40);
      say(`<b class="big">${fmtT(x.durationMillis / 1000)}</b> by car now · ${fmtD(x.distanceMeters)}${late >= 2 ? ` · <span class="closed">${fmtT(late * 60)} more than usual</span>` : ''}`);
    } catch (e) { say(esc(why(e, 'route'))); }
  }
  // Rasta's own map must not show Google's data: look for the same place among Rasta's own, or else take the bare point
  async function go(name, at) {
    const p = [at.lat(), at.lng()], r = await API(`search?q=${encodeURIComponent(name)}&near=${p}`).catch(() => []);
    const own = (Array.isArray(r) ? r : []).find(x => dist(p, [x.lat, x.lon]) < 300);
    close(); directions(null, own || {name: 'Point on the map', lat: p[0], lon: p[1], cat: 'spot'});
  }

  const b = document.createElement('button'); b.id = 'googleBtn'; b.className = 'card round'; b.setAttribute('aria-label', 'Google\'s map with live traffic'); b.innerHTML = ic('globe'); b.onclick = () => open(); $('fabs').prepend(b);
  if (LS.get('googleOpen', 0)) { localStorage.removeItem('googleOpen'); open(); }

  // ------------------------------------------------------------------ the test on Rasta's own map
  const on = () => !!(S.googleTest && key());
  let told = 0;
  async function ask(what, url, mask, body) {
    if (!take(what)) throw Error('quota');
    const r = await fetch(url, {method: body ? 'POST' : 'GET', headers: Object.assign({'X-Goog-Api-Key': key(), 'X-Goog-FieldMask': mask}, body && {'Content-Type': 'application/json'}), body: body && JSON.stringify(body)}).catch(e => { const c = used(); if (c[what]) LS.set('googleUsed', Object.assign(c, {[what]: c[what] - 1})); throw e; }), j = await r.json();      // without internet nothing was used
    if (!r.ok) throw Error(`${r.status} ${j.error && j.error.status} ${j.error && j.error.message}`); return j;
  }
  // Rasta goes on without Google; say why, but not again and again
  const failed = (e, what) => { const t = why(e, what); if (Date.now() - told > 600e3) { told = Date.now(); toast(t, 5000); } return null; };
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
  const lyG = L.layerGroup().addTo(rastaMap), seen = new Set(); let aroundT = 0;
  async function around() {
    if (!on() || state !== 'explore' || rastaMap.getZoom() < 16) return;
    const c = rastaMap.getCenter(), cell = `${Math.round(c.lat / .006)},${Math.round(c.lng / .007)}`; if (seen.has(cell)) return; seen.add(cell);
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
    if (Math.abs(more) > .12) return {s: parseFloat(r.duration) / (1 + more)};      // not quite the same way: its speed still tells the time, its colours don't fit
    const g = r.polyline.geoJsonLinestring.coordinates, m = [0]; for (let i = 1; i < g.length; i++) m.push(m[i - 1] + dist([g[i - 1][1], g[i - 1][0]], [g[i][1], g[i][0]]));
    const f = L_ / (m[m.length - 1] || 1), jams = ((r.travelAdvisory || {}).speedReadingIntervals || []).filter(x => /SLOW|JAM/.test(x.speed)).map(x => [x.speed === 'SLOW' ? 1 : 2, m[x.startPolylinePointIndex || 0] * f, m[x.endPolylinePointIndex] * f]);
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
    if (x.traffic) { r.traffic = [[0, r.coords.slice(0, i + 1)]].concat(x.traffic); Nav.ribbon(); } Pace.near = Pace.far = 1; Nav.kept = null; Native.tell('times', {times: r.dues});
  }
  setInterval(() => { onTheWay(); }, 10000);
  rastaMap.on('moveend', () => { clearTimeout(aroundT); aroundT = setTimeout(around, 700); });
  const test = v => { S.googleTest = v; saveS(); if (!v) { lyG.clearLayers(); seen.clear(); } else around(); };
  return {open, setKey, key, used, MOST, on, find, same, facts, plan, test};
})();
