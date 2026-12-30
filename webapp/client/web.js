// The web app's stand-in for the phone app around the page. Loaded right after native.js. Ratings, notes, prices, cameras and reports stay in this browser;
// the server is asked questions and keeps nothing.
'use strict';
(() => {
  const real = window.fetch.bind(window), json = o => new Response(JSON.stringify(o), {headers: {'Content-Type': 'application/json'}});
  const get = (k, d) => { try { return JSON.parse(localStorage.getItem('web.' + k)) ?? d; } catch { return d; } }, set = (k, v) => localStorage.setItem('web.' + k, JSON.stringify(v));
  const now = () => Date.now() / 1000, spot = (a, b) => (+a).toFixed(4) + ',' + (+b).toFixed(4), say = (t, ms) => typeof toast === 'function' && toast(t, ms);
  const metres = (a, b) => Math.hypot((a[0] - b[0]) * 111195, (a[1] - b[1]) * 111195 * Math.cos(a[0] * Math.PI / 180));
  let here = null;

  // ---------------------------------------------------------------- what stays on this device
  const reports = () => { const r = get('reports', []).filter(x => now() - x.t < 45 * 60); return r; };
  const mine = q => { const r = reports(), of = f => [...new Set(r.filter(f).map(x => x.edge))].slice(-20).join(','), shut = of(x => /closure|flooding/.test(x.kind)), slow = of(x => /accident|construction/.test(x.kind)); if (shut) q.shut = shut; if (slow) q.slow = slow; return q; };
  const rating = key => { const r = get('reviews', {})[key] || []; return {n: r.length, avg: r.length ? Math.round(r.reduce((a, x) => a + x.stars, 0) / r.length * 10) / 10 : null, list: r.slice().sort((a, b) => b.ts - a.ts).slice(0, 10)}; };
  const nameKey = (a, b, n) => `${spot(a, b)}|${(n || '').toLowerCase()}`;
  const post = {
    review(b) { const r = get('reviews', {}); (r[b.key] = r[b.key] || []).push({stars: b.stars, text: String(b.text || '').slice(0, 500), ts: now()}); set('reviews', r); return {ok: true}; },
    place_edit(b) { const e = get('edits', {}), k = spot(b.lat, b.lon); e[k] = Object.assign({}, e[k], Object.fromEntries(['opening_hours', 'phone', 'website'].filter(f => b[f]).map(f => [f, String(b[f]).slice(0, 200)]))); set('edits', e); return {ok: true}; },
    fuel_status(b) { const f = get('fuel', {}); f[spot(b.lat, b.lon)] = {status: b.status, queue_min: b.queue_min, price: b.price, ts: now()}; set('fuel', f); return {ok: true}; },
    trip_done: () => ({ok: true}), tour: () => ({ok: true})};
  const fuelAt = (a, b) => { const f = get('fuel', {})[spot(a, b)]; return f && now() - f.ts < 30 * 86400 ? f : null; };

  async function ask(path, q) {
    const r = await real('/api/' + path + (Object.keys(q).length ? '?' + new URLSearchParams(q) : ''));
    if (r.status === 429 || r.status === 503) say('Rasta is busy. Try again in a moment', 4000);
    return r;
  }
  const changed = async (r, f) => { if (!r.ok) return r; const d = await r.json(); return json(f(d) || d); };
  const own = {
    forget: () => json({ok: true}), trip_cancel: () => json({ok: true}), places: () => json({ok: true}),
    here(q) { here = q.at; return ask('here', q); },
    weather: () => ask('weather', here ? {at: here} : {}),
    route: q => ask('route', mine(q)), depart_advice: q => ask('depart_advice', mine(q)),
    async report(q) {
      if (q.kind === 'camera') { const c = get('cameras', []), o = q.o.split(',').map(Number); if (!c.some(x => metres(x, o) < 50)) set('cameras', c.concat([o])); return json({ok: true}); }
      const r = await ask('report', {o: q.o}); if (!r.ok) return r; const d = await r.json(); if (d.edge != null) set('reports', reports().concat({edge: d.edge, kind: q.kind, t: now()})); return json(d);
    },
    place: async q => changed(await ask('place', q), d => {
      const [a, b] = q.at.split(','), r = rating(d.key); Object.assign(d.tags, get('edits', {})[spot(a, b)]); d.rating = r.avg; d.count = r.n; d.reviews = r.list; d.fuel = fuelAt(a, b); }),
    nearby: async q => changed(await ask('nearby', q), d => { if (Array.isArray(d)) d.forEach(p => { p.rating = rating(nameKey(p.lat, p.lon, p.name)).avg; const f = fuelAt(p.lat, p.lon); if (f) { p.price = f.price; p.price_ts = f.ts; } }); }),
    near: async q => changed(await ask('near', q), d => {
      if (q.kind !== 'speed_camera' || !Array.isArray(d)) return; const at = q.at.split(',').map(Number);
      return d.concat(get('cameras', []).map(c => ({name: 'Speed camera', lat: c[0], lon: c[1], m: Math.round(metres(at, c))})).filter(c => c.m <= (+q.r || 8000))).sort((a, b) => a.m - b.m); }),
  };
  // a drive becomes road speeds on the server, which forgets it; only with Live switched on, and never the first and last 300 m
  async function probe(b) {
    if (typeof Live === 'undefined' || !Live.on() || !(b.trip || []).length) return json({matched: 0});
    const trace = b.trace.filter(p => b.trip.every(e => metres(p, e) > 300)); if (trace.length < 4) return json({matched: 0});
    return real('/api/probe', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({trace, vehicle: b.vehicle})});
  }
  window.fetch = async (what, how) => {
    if (typeof what !== 'string' || !what.startsWith('/api/')) return real(what, how);
    const u = new URL(what, location.origin), path = u.pathname.slice(5), q = Object.fromEntries(u.searchParams); delete q.driver; delete q.book;
    if (how && how.method === 'POST') {
      const b = JSON.parse(how.body || '{}'); if (path === 'probe') return probe(b); if (post[path]) return json(post[path](b));
      if (path === 'better') { delete b.driver; return real(what, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(mine(b))}); }
      return json({error: 'unknown'});
    }
    return own[path] ? own[path](q) : ask(path, q);
  };

  // ---------------------------------------------------------------- position
  // what is shared is said before the browser asks for the location: its own question cannot say it
  const agree = then => {
    if (!(window.CFG && CFG.carpool) || get('toldLive', 0)) return then();
    const d = document.createElement('div'); d.id = 'told'; d.setAttribute('role', 'dialog'); d.setAttribute('aria-label', 'Live traffic');
    d.innerHTML = '<p>Rasta uses your location to guide you. While Rasta is open, road speeds and your position are shared without your name, for live traffic. You can switch that off under You.</p><button class="btn wide">Continue</button>';
    d.querySelector('button').onclick = () => { set('toldLive', 1); d.remove(); then(); }; document.body.append(d);
  };
  Native.watch = cb => {
    if (!navigator.geolocation) return say('This browser does not share a location', 6000);
    agree(() => follow(cb));
  };
  const follow = cb => {
    let told = false;
    navigator.geolocation.watchPosition(p => cb({lat: p.coords.latitude, lon: p.coords.longitude, heading: p.coords.heading, speed: p.coords.speed, accuracy: p.coords.accuracy}),
      e => { if (e.code === 1 && !told) { told = true; say(isSecureContext ? 'Location is off for Rasta. Allow it in the settings of your browser to be guided' : 'Location needs a secure address (https)', 7000); } }, {enableHighAccuracy: true, maximumAge: 1000});
  };

  // ---------------------------------------------------------------- voice: the browser's own; iPhones allow it only after a first touch
  const synth = window.speechSynthesis; let voices = [], silent = false; const learn = () => { voices = synth ? synth.getVoices() : []; };
  if (synth) { learn(); synth.addEventListener && synth.addEventListener('voiceschanged', learn); addEventListener('pointerup', () => { try { synth.speak(new SpeechSynthesisUtterance('')); } catch { } }, {once: true, capture: true}); }
  Native.speak = (text, lang) => {
    if (!synth) return; if (!voices.length) learn();
    const has = l => voices.find(v => v.lang.toLowerCase().replace('_', '-').startsWith(l)); let v = Native.voice(text, lang), pick = has(v.lang.slice(0, 2));
    if (lang === 'ur' && voices.length && !pick) {
      if (has('hi')) { v = {text: Native.hindi(text), lang: 'hi-IN'}; pick = has('hi'); }
      else { if (!silent) { silent = true; say('This device has no Urdu voice. Choose English under Voice in the settings', 7000); } return; }
    }
    const u = new SpeechSynthesisUtterance(v.text); u.lang = v.lang; if (pick) u.voice = pick; synth.cancel(); synth.speak(u);
  };

  // ---------------------------------------------------------------- the screen stays on during a drive
  let lock = null, driving = false;
  const awake = async () => { try { if (driving && !lock && navigator.wakeLock && document.visibilityState === 'visible') { const l = await navigator.wakeLock.request('screen'); if (!driving) return l.release(); lock = l; l.addEventListener('release', () => { if (lock === l) lock = null; }); } } catch { } };
  document.addEventListener('visibilitychange', awake);
  Native.drive = route => {
    const starts = route && !driving; driving = !!route; if (driving) awake(); else if (lock) { lock.release(); lock = null; }
    if (starts && !get('knowsScreen', 0)) { set('knowsScreen', 1); setTimeout(say, 6500, 'Keep Rasta open while you drive: the web app cannot guide you with the screen off', 7000); }
  };

  // ---------------------------------------------------------------- sharing and reminders
  Native.share = async (text, url) => {
    if (navigator.share) return navigator.share({text, url}).catch(() => {});
    try { await navigator.clipboard.writeText(text + ' ' + url); say('Copied. Paste it into a message'); } catch { say(url, 8000); }
  };
  let timer = null;
  const arm = () => {
    clearTimeout(timer); const r = get('remind', null); if (!r) return;
    timer = setTimeout(async () => {
      set('remind', null); say(r.text, 15000);
      try { if (window.Notification && Notification.permission === 'granted') (await navigator.serviceWorker.ready).showNotification('Rasta', {body: r.text, icon: '/site/icon-192.png'}); } catch { }
    }, Math.min(2 ** 31 - 1, Math.max(0, r.at * 1000 - Date.now())));
  };
  Native.remind = (at, text) => { set('remind', text ? {at, text} : null); arm(); if (text) { if (window.Notification && Notification.permission === 'default') Notification.requestPermission(); setTimeout(say, 2500, 'The reminder comes only while Rasta is open', 5000); } };

  // ---------------------------------------------------------------- on the home screen
  if ('serviceWorker' in navigator && isSecureContext) navigator.serviceWorker.register('sw.js', {scope: '/app/'}).catch(() => {});
  const standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone, ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || navigator.maxTouchPoints > 1 && /Macintosh/.test(navigator.userAgent);
  let offer = null;
  function invite() {
    if (standalone || document.getElementById('install') || now() - get('installLater', 0) < 14 * 86400 || !offer && !ios) return;
    const d = document.createElement('div'); d.id = 'install'; d.setAttribute('role', 'region'); d.setAttribute('aria-label', 'Add Rasta to your home screen');
    d.innerHTML = `<img src="/site/icon-192.png" alt=""><p><b>Keep Rasta at hand</b>${ios ? 'Tap Share, then Add to Home Screen' : 'Add it to your home screen'}</p>${ios ? '' : '<button class="yes">Add</button>'}<button class="no">Not now</button>`;
    d.querySelector('.no').onclick = () => { set('installLater', now()); d.remove(); };
    if (!ios) d.querySelector('.yes').onclick = async () => { d.remove(); offer.prompt(); const c = await offer.userChoice; offer = null; if (c.outcome !== 'accepted') set('installLater', now()); };
    document.body.append(d);
  }
  addEventListener('beforeinstallprompt', e => { e.preventDefault(); offer = e; setTimeout(invite, 6000); });
  addEventListener('appinstalled', () => { const d = document.getElementById('install'); if (d) d.remove(); });
  addEventListener('load', () => { arm(); if (ios) setTimeout(invite, 6000); });
  addEventListener('offline', () => say('No internet. Routes and search come back with the signal', 5000));
})();
