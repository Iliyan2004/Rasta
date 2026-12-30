// Live: everybody who says yes is connected. A phone sends how fast the roads under it are, and where it is; it gets the speeds others
// measured around it and along its route, and the usual speeds of every hour. engine/live.py turns them into traffic, times and routes.
//
//   live/<phone>            the last position, no name. Only Rasta's owner can read it (server/firestore.rules)
//   speeds/<phone>          the roads of the last 20 minutes: read by phones nearby
//   usual/<square>_<hour>   a sum over all drives, for one hour of the week: what predictions are made of
//
// Nothing is sent before a yes. The first and last 300 m of a trip are never sent, and a phone that is not on a trip only says where it is to
// about a kilometre. The account is nameless, apart from carpool's, and new every day. Demo drives send nothing.
'use strict';
const Live = (() => {
  const MIN = 60e3, HOUR = 3600e3, SLOT = 10 * MIN, END = 300, C = window.CFG && CFG.carpool, cloud = C && Cloud(C, 'liveLogin'), on = () => !!cloud && S.live === true, today = () => new Date().toDateString();
  const sq = (la, lo) => Math.floor(la * 10) + '|' + Math.floor(lo * 10), hourOf = t => { const p = new Date(t + 5 * HOUR); return (p.getUTCDay() + 6) % 7 * 24 + p.getUTCHours(); };      // squares of about 10 km; hour 0: Monday, midnight in Pakistan
  const round = (v, n) => Math.round(v * n) / n, quiet = p => p.catch(e => { if (e.code) console.warn('live', e.code, e.message); });

  // ---------------------------------------------------------------- what this phone measured
  let trip = null, seen = new Map(), sums = LS.get('liveSums', {});             // seen: road -> [ratio x 100, when, square];  sums: square_hour -> {road: drives x 1e9 + ratios}
  const begin = () => { trip = trip || {from: me.slice()}; }, ends = () => { const t = Nav.finalTo || to; return [trip && trip.from, t && [t.lat, t.lon], ...(Nav.route && Nav.route.via || []).map(v => [v.p.lat, v.p.lon])].filter(Boolean); };      // carpool stops too: somebody lives there
  const hidden = p => ends().some(q => dist(p, q) < END);
  function measured(r, at) {
    if (!on() || !r || !r.share) return; const now = Date.now();
    for (const [g, q, la, lo] of r.share) {
      if (at.some(p => dist(p, [la, lo]) < END)) continue; const k = sq(la, lo); seen.set(g, [q, now, k]);
      const d = sums[`${k}|${r.how}`] = sums[`${k}|${r.how}`] || {}; if (Object.keys(d).length < 400 || d[g]) d[g] = (d[g] || 0) + 1e9 + q;
    }
    LS.set('liveSums', sums);
  }

  // ---------------------------------------------------------------- sending
  let dotAt = 0, speedAt = 0, sumAt = Date.now(), busy = false, rest = 0;
  async function account() {                                                     // a new one every day, so that no long trail ever belongs to one account
    if (LS.get('liveDay', '') === today()) return cloud.who(); if (LS.get('liveLogin', null)) await leave(true);
    LS.set('liveDay', today()); return cloud.who();
  }
  async function leave(forget) {
    dotAt = 0; const u = LS.get('liveLogin', null); if (!u) return; await quiet(cloud.commit(forget ? [cloud.drop('live/' + u.uid), cloud.drop('speeds/' + u.uid)] : [cloud.drop('live/' + u.uid)])); if (forget) await cloud.renew();
  }
  async function send() {
    const now = Date.now(), going = Nav.active && !Nav.simulating, out = []; if (Nav.simulating || !haveGPS) return; const {uid} = await account();
    if (now - dotAt > (going ? 40e3 : 2 * MIN)) {
      const exact = going && !hidden(me); dotAt = now;
      out.push(cloud.put('live/' + uid, {at: now, p: me.map(v => round(v, exact ? 1e4 : 100)), v: Math.min(250, Math.max(0, Math.round(meSpeed || 0))), h: exact ? (Math.round(meHeading || 0) % 360 + 360) % 360 : -1, m: going ? mode : 'open'}));
    }
    for (const [g, v] of seen) if (now - v[1] > 20 * MIN) seen.delete(g);
    if (seen.size && now - speedAt > 2 * MIN && [...seen.values()].some(v => v[1] > speedAt)) {
      const l = [...seen].sort((a, b) => b[1][1] - a[1][1]).slice(0, 300); speedAt = now;
      out.push(cloud.put('speeds/' + uid, {at: now, cells: [...new Set(l.map(([, v]) => `${CFG.map}|${Math.floor(now / SLOT)}|${v[2]}`))].slice(0, 20), roads: l.map(([g, [q, t]]) => `${g}:${q}:${Math.round((now - t) / 1000)}`).join(';')}));
    }
    if (!on()) return; if (out.length) await cloud.commit(out); if (!on()) return leave(true);
    if (now - sumAt > SLOT || !trip && Object.keys(sums).length) {              // the sums: every ten minutes and after a trip
      sumAt = now; for (const [k, d] of Object.entries(sums).slice(0, 6)) { const part = Object.entries(d).slice(0, 80);
        await cloud.commit([cloud.add(`usual/${CFG.map}_${k.replace(/\|/g, '_')}`, Object.fromEntries(part.map(([g, v]) => ['g' + g, v])))]);
        part.forEach(([g, v]) => { if (d[g] === v) delete d[g]; else d[g] -= v; }); if (!Object.keys(d).length) delete sums[k]; LS.set('liveSums', sums); }
    }
  }

  // ---------------------------------------------------------------- what others measured
  let askAt = 0, gone = 0;
  const around = () => {                                                         // the squares around you and along the route
    const l = [me]; if (Nav.active) for (let s = Nav.s; s < Math.min(Nav.total, Nav.s + 60000); s += 5000) l.push(Nav.pointAt(s)); else if (state === 'directions' && routes[sel]) { const c = routes[sel].coords; for (let i = 0; i < c.length; i += Math.max(1, c.length >> 4)) l.push(c[i]); }
    return [...new Set(l.map(p => sq(p[0], p[1])))].slice(0, 9); };
  async function receive() {
    const now = Date.now(); if (!on() || now - askAt < (Nav.active ? 2.5 : 5) * MIN) return; askAt = now;
    const {uid} = await account(), slot = Math.floor(now / SLOT), near = around();
    const had = LS.get('liveHad', {}), usual = {}; if (had.day !== today()) { had.day = today(); had.n = had.read = 0; had.at = Object.fromEntries(Object.entries(had.at || {}).filter(([, t]) => now - t < 24 * HOUR)); }
    const got = had.read > 1000 ? [] : (await cloud.query('speeds', [['cells', 'ARRAY_CONTAINS_ANY', near.flatMap(c => [0, 1, 2].map(b => `${CFG.map}|${slot - b}|${c}`))]], 50)).filter(d => d.id !== uid); had.read += got.length + 1;
    const speeds = got.map(d => { const late = Math.max(0, Math.round((now - d.at) / 1000)); return d.roads.split(';').filter(x => /^\d+:\d+:\d+$/.test(x)).map(x => { const [g, q, t] = x.split(':'); return `${g}:${q}:${+t + late}`; }).join(';'); });
    // the usual speeds of this hour and the next two; each square once a day, at most 60 a day
    const want = [0, 1, 2].flatMap(h => near.map(c => [hourOf(now + h * HOUR), c])).filter(([h, c]) => !had.at[c + '|' + h]).slice(0, Math.max(0, 60 - had.n));
    for (let i = 0; i < want.length; i += 6) await Promise.all(want.slice(i, i + 6).map(async ([h, c]) => { const d = await cloud.get(`usual/${CFG.map}_${c.replace('|', '_')}_${h}`); had.n++; had.at[c + '|' + h] = now;
      if (d) Object.assign(usual[h] = usual[h] || {}, Object.fromEntries(Object.entries(d).filter(([k]) => /^g\d+$/.test(k)).map(([k, v]) => [k.slice(1), v]))); }));
    if (speeds.length || Object.keys(usual).length) { await POST('share', {speeds, usual}); if (state === 'explore') loadTraffic(); }
    LS.set('liveHad', had); gone = speeds.length;
  }
  async function tick() {
    if (!on() || busy || Date.now() < rest || document.hidden || !navigator.onLine) return; busy = true;
    try { await send(); await receive(); } catch (e) { rest = Date.now() + (e.code === 403 || e.code === 429 ? 30 : 1) * MIN; if (e.code) console.warn('live', e.code, e.message); } finally { busy = false; }
  }
  setInterval(tick, 5000);
  document.addEventListener('visibilitychange', () => { if (document.hidden && on() && dotAt) leave(false); });      // off the screen: off the map

  // ---------------------------------------------------------------- yes or no
  const WHAT = `<p class="note">Your phone shares how fast the roads are, and gets the same from everybody else: fresher traffic, better arrival times.</p>
    <p class="note">Rasta's owner sees a moving dot on a map, never a name. The start and end of your trips are left out, and only your last position is kept. You can stop at any time under You.</p>`;
  function set(v) { S.live = v; saveS(); if (!v && cloud) { sums = {}; seen.clear(); LS.set('liveSums', {}); return leave(true); } askAt = rest = 0; }
  function ask() {
    const el = panel('livePanel', 'Join live traffic?', WHAT + '<button class="btn primary wide" id="liveYes">Share and join</button><button class="btn wide" id="liveNo">Not now</button>');
    $('liveYes').onclick = () => { set(true); el.hidden = true; toast('You are connected'); }; $('liveNo').onclick = el.querySelector('.xbtn').onclick = () => { set(false); el.hidden = true; };
  }
  if (cloud && S.live === undefined) setTimeout(function wait() { if (state === 'explore' && !document.querySelector('.panel:not([hidden])') && !document.body.matches('.searching') && !document.hidden) ask(); else setTimeout(wait, 5000); }, 4000);

  // ---------------------------------------------------------------- the owner's map
  const boss = C && Cloud(C, 'poolLogin'), dots = L.layerGroup().addTo(map); let timer = null, card = null, seenAll = false;
  const KIND = {drive: 'Car', motorcycle: 'Motorcycle', walk: 'Walking', bicycle: 'Bicycle', open: 'Looking at the map'};
  async function look() {
    if (document.hidden) return; const now = Date.now(), l = (await boss.query('live', [['at', 'GREATER_THAN', now - 4 * MIN]], 500)).filter(d => Array.isArray(d.p)); if (!timer) return;
    dots.clearLayers(); l.forEach(d => L.marker(d.p, {zIndexOffset: 9, icon: L.divIcon({iconSize: [44, 44], html: `<div class="liveDot${d.m === 'open' ? ' idle' : ''}" style="--c:${d.m === 'open' ? '#8b93a7' : d.v < 15 ? '#e5484d' : d.v < 35 ? '#f5820b' : '#30a46c'}">${d.m === 'open' ? '' : d.v}</div>`})})
      .on('click', () => toast(`${KIND[d.m] || 'Rasta'}${d.m === 'open' ? ', about here' : ` at ${d.v} km/h`}, ${Math.max(1, Math.round((Date.now() - d.at) / 1000))} s ago`)).addTo(dots));
    if (!seenAll && l.length) { seenAll = true; map.fitBounds(l.map(d => d.p).concat(l.length > 1 ? [] : [me]), {padding: 70, maxZoom: 15}); }      // everybody at once, the first time
    const going = l.filter(d => d.m !== 'open').length; card.firstElementChild.textContent = l.length ? `${l.length} on Rasta now, ${going} on the way` : 'Nobody is on Rasta right now';
  }
  function close() { clearInterval(timer); timer = null; dots.clearLayers(); if (card) card.hidden = true; }
  async function watch() {
    if (!navigator.onLine) return toast('The live map needs internet');
    let uid, yes; try { uid = (await boss.who()).uid; yes = await boss.get('owners/' + uid) || boss.person && await boss.get('owners/' + encodeURIComponent(boss.person.email)); } catch (e) { return toast(e.code === 403 ? 'The new rules are not published yet' : 'The server does not answer. Try again'); }
    if (!yes) { const el = panel('ownerPanel', 'Live map', `<p class="note">This map is only for Rasta's owner. In the Firebase console, under Firestore Database, make a collection named <b>owners</b> and in it a document with this as its ID:</p>
      <div class="group"><button class="row set" id="ownCode"><span class="t" style="font:600 15px ui-monospace,monospace;user-select:text;-webkit-user-select:text">${esc(boss.person ? boss.person.email : uid)}</span><span class="link">Send</span></button></div><button class="btn primary wide" id="ownTry">I made it</button>`);
      $('ownCode').onclick = () => Native.share(boss.person ? boss.person.email : uid); $('ownTry').onclick = () => { el.hidden = true; watch(); }; return; }
    closePanels(); if (!card) { card = Object.assign(document.createElement('div'), {id: 'liveCard', className: 'layer card'}); card.innerHTML = '<b role="status"></b><button class="xbtn" aria-label="Close the live map"></button>'; card.lastChild.innerHTML = ic('x'); card.lastChild.onclick = close; document.body.appendChild(card); }
    card.firstElementChild.textContent = 'Looking for everyone…'; card.hidden = false; clearInterval(timer); seenAll = false; const t0 = Date.now();
    const run = () => look().catch(() => toast('The live map did not answer')); timer = setInterval(() => Date.now() - t0 > 15 * MIN ? (close(), toast('Live map closed after 15 minutes')) : run(), 30e3); run();
    boss.query('live', [['at', 'LESS_THAN', Date.now() - 24 * HOUR]], 100).then(l => l.length && boss.commit(l.map(d => boss.drop('live/' + d.id)))).catch(() => {});       // what phones left behind when they lost their connection
    boss.query('speeds', [['at', 'LESS_THAN', Date.now() - 24 * HOUR]], 50).then(l => l.length && boss.commit(l.map(d => boss.drop('speeds/' + d.id)))).catch(() => {});
  }
  return {on, set, begin, end: () => { trip = null; }, ends, measured, tick, watch, get can() { return !!cloud; }, get owner() { return !!(C && C.owner); }, get others() { return gone; }};
})();
