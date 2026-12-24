// Rasta: Google's map with live traffic, Google's places and drive times in that traffic. It stands apart on purpose: Google's terms forbid
// its places and traffic on or near another map, saving them, and reading them aloud. So nothing from here is drawn on Rasta's own map,
// kept on the phone or spoken. Needs internet and your own key (kept in this phone's settings, never in the code).
'use strict';

const Google = (() => {
  // Requests a day: below the 100 of a Demo Key, and in a month below what a normal key has free (1,000 place details, 5,000 searches and routes, 10,000 maps).
  const MOST = {map: 90, search: 90, route: 90, place: 30}, KINDS = [['fuel', 'Petrol', 'petrol station'], ['restaurant', 'Food', 'restaurant'], ['atm', 'Cash', 'ATM'], ['pharmacy', 'Pharmacy', 'pharmacy'], ['hospital', 'Hospitals', 'hospital'], ['shop', 'Shops', 'supermarket'], ['cafe', 'Cafés', 'cafe']];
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
    LS.set('googleKey', k); if (!k) return true;
    if (usedKey && usedKey !== k) { LS.set('googleOpen', 1); location.reload(); return true; }      // Google's code takes one key per start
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
  return {open, setKey, key, used, MOST};
})();
