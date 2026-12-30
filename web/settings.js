// Rasta: you and your settings (the round button in the search bar) and the map panel. How the map and the 3D view look is decided
// in style.js, not here: only what differs from driver to driver is a setting.
'use strict';

// =================================================================== settings
const VEH = {car_petrol: 'Petrol car', car_diesel: 'Diesel car', car_cng: 'CNG car', car_hybrid: 'Hybrid car', car_ev: 'Electric car', motorcycle: 'Motorcycle', rickshaw: 'Rickshaw', truck: 'Truck', bus: 'Bus', wheelchair: 'Wheelchair'};
const sq = (icon, colour) => `<i class="disc sq" style="background-color:${colour}">${ic(icon)}</i>`;
const setRow = (icon, colour, label, right, attr = '', tag = 'button') => `<${tag} class="row set" ${attr}>${sq(icon, colour)}<span class="t">${label}</span>${right}</${tag}>`;
const choice = (id, o, v) => `<select id="${id}">${Object.entries(o).map(([k, n]) => `<option value="${k}" ${k === v ? 'selected' : ''}>${n}</option>`).join('')}</select>`;
const toggle = (id, on) => `<input type="checkbox" id="${id}" ${on ? 'checked' : ''}>`;
const initial = () => $('avatar').textContent = ((S.name || 'R')[0] || 'R').toUpperCase();
// signing in is a choice: everything works without it. What it gives: a carpool account that survives a new iPhone, and for Rasta's owner the live map
const Account = (() => {
  const C = window.CFG && CFG.carpool, cloud = C && C.google && Cloud(C, 'poolLogin');
  const G = '<span class="gsign" aria-hidden="true"><svg viewBox="0 0 48 48"><path fill="#4285F4" d="M45.1 24.5c0-1.6-.1-3.1-.4-4.5H24v8.5h11.8c-.5 2.8-2.1 5.1-4.4 6.700v5.500h7.100c4.200-3.800 6.600-9.500 6.600-16.200z"/><path fill="#34A853" d="M24 46c6 0 11-2 14.600-5.300l-7.100-5.500c-2 1.300-4.500 2.100-7.500 2.100-5.700 0-10.600-3.900-12.300-9.100H4.300v5.700C8 41.100 15.400 46 24 46z"/><path fill="#FBBC05" d="M11.700 28.200c-.4-1.300-.7-2.700-.7-4.200s.2-2.900.7-4.200v-5.700H4.300C2.900 17.100 2 20.400 2 24s.9 6.900 2.300 9.900l7.400-5.700z"/><path fill="#EA4335" d="M24 10.700c3.200 0 6.100 1.100 8.400 3.300l6.300-6.300C34.900 4.200 30 2 24 2 15.400 2 8 6.900 4.300 14.100l7.400 5.700c1.700-5.200 6.600-9.100 12.300-9.100z"/></svg></span>';
  async function enter() {
    if (!navigator.onLine) return toast('Signing in needs internet');
    try {
      const m = await cloud.join(await Native.login(C.google), !!Carpool.ride); if (!S.name && m.name) { S.name = m.name; saveS(); initial(); } toast('Signed in'); openSettings();
    } catch (e) { if (e.message !== 'cancelled') toast(e.ride ? 'Finish your shared ride first, then sign in' : /NOT_ALLOWED/.test(e.message) ? 'Google sign-in is not switched on yet' : 'Signing in did not work. Try again'); }
  }
  function open() {
    if (!cloud.person) return enter();
    const el = panel('accountPanel', 'Your account', `<div class="group"><div class="row set">${G}<span class="t">${esc(cloud.person.email)}</span></div></div>
      <p class="note">Carpool offers and requests are made with this account. Live traffic never carries your name or account.</p>
      <div class="group"><button class="row set plain" id="acOut">Sign out</button><button class="row set plain" id="acDel" style="color:var(--red)">Hold to delete account</button></div>`);
    const free = () => !Carpool.ride || (toast('Finish or cancel your shared ride first'), false), done = t => { el.hidden = true; toast(t); };
    $('acOut').onclick = () => { if (free()) { cloud.part(); done('Signed out'); } };
    hold($('acDel'), 'delete your account', async () => { if (!free()) return; try { await cloud.who(); await cloud.renew(true); done('Account deleted'); } catch (e) { toast('That needs internet. Try again'); } }, 1500);
  }
  return {open, G, get can() { return !!cloud; }, get me() { return cloud && cloud.person; }};
})();
function openSettings() {
  const go = ic('caret-right'), look = S.dark == null ? 'auto' : S.dark ? 'dark' : 'light', col = {blue: 1, white: 1, black: 1, silver: 1, red: 1, green: 1};
  const el = panel('settings', 'You', `<div class="group prohead"><div class="avatar big">${esc($('avatar').textContent)}</div><div><input id="proName" placeholder="Your name" maxlength="40" value="${esc(S.name || '')}"><div class="sub">Your places and trips stay on this iPhone</div></div></div>
    ${Account.can ? `<div class="group"><button class="row set" id="account">${Account.G}<span class="t">${Account.me ? esc(Account.me.email) : 'Sign in with Google'}</span>${go}</button></div>` : ''}
    <div class="group">${setRow('star', '#f2b600', 'Saved places', go, 'id="dSaved"')}${setRow('path', '#30a46c', 'My trips', go, 'id="dTimeline"')}${setRow('letter-circle-p', '#0a7aff', LS.get('parking', null) ? 'Parked car' : 'Remember where I parked', go, 'id="dPark"')}</div>
    <h3>Driving</h3><div class="group">${setRow('gas-pump', '#f5820b', 'Vehicle', choice('vehSel', VEH, S.vehicle), '', 'label')}
      ${setRow('car-profile', S.myCar ? '#' + S.myCar.hex : '#0a7aff', 'My car on the map', `<span class="r">${S.myCar ? esc(S.myCar.make + ' ' + S.myCar.model) : 'Choose'}</span>${go}`, 'id="myCarBtn"')}
      ${S.myCar ? '' : `<div class="row set">${sq('palette', '#af52de')}<span class="t">Colour</span><div class="swatches" id="vehCol">${Object.keys(col).map(c => `<button data-c="${c}" class="sw sw-${c}${c === (S.vehColour || 'white') ? ' on' : ''}" aria-label="${c}"></button>`).join('')}</div></div>`}
      ${setRow('speaker-high', '#ff3b30', 'Voice', choice('voiceSel', {ur: 'اردو', en: 'English', off: 'Off'}, S.voice), '', 'label')}
      ${setRow('stack', '#5b6ad0', 'Small window over other apps', toggle('floatSel', S.window !== false), '', 'label')}</div>
    <h3>Look</h3><div class="seg" id="appearance">${[['auto', 'Automatic'], ['light', 'Light'], ['dark', 'Dark']].map(([k, n]) => `<button data-t="${k}" class="${k === look ? 'on' : ''}">${n}</button>`).join('')}</div>
    <h3>Google</h3><div class="group"><label class="row set">${sq('globe', '#30a46c')}<span class="t">Key</span><input id="gKey" placeholder="Paste it here" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" value="${Google.key() ? '••••' + esc(Google.key().slice(-4)) : ''}"></label>${setRow('car-profile', '#f5820b', 'Google places and traffic', toggle('gOn', S.google !== false), '', 'label')}</div>
    <div class="note" style="margin:0 16px 8px">Google's places join Rasta's search and map, and its live traffic times your route. Your key stays on this iPhone. Rasta stops by itself before the free requests of a day run out. For private testing only.</div>
    ${Live.can ? `<h3>Everyone on Rasta</h3><div class="group">${setRow('users-three', '#2b50ff', 'Live traffic', toggle('liveOn', Live.on()), '', 'label')}${Live.owner ? setRow('map-pin', '#30a46c', 'Live map', go, 'id="liveMap"') : ''}</div>
    <div class="note" style="margin:0 16px 8px">While Rasta is open, your phone shares road speeds and your position without your name, and gets the traffic everybody else measures. Only Rasta's owner can see the moving dots. The start and end of your trips are left out.</div>` : ''}
    <h3>Learning</h3><div class="group">${setRow('heart', '#30a46c', 'Learn from my drives', toggle('shareData', S.share), '', 'label')}${setRow('play', '#8e8e93', 'Demo drive', toggle('simGps', S.sim), '', 'label')}
      <button class="row set plain" id="delData" style="color:var(--red)">Hold to forget everything</button></div>
    <div class="note" style="margin:0 16px 8px">What Rasta learns about you stays on this iPhone. A demo drive runs along the route without GPS, three times as fast.</div>`);
  const on = (id, f) => { const e = $(id); if (e) e[e.matches('button') ? 'onclick' : 'onchange'] = () => f(e); };
  on('proName', e => { S.name = e.value.trim(); saveS(); initial(); el.querySelector('.avatar').textContent = $('avatar').textContent; });
  on('account', () => Account.open()); on('dSaved', showLists); on('dTimeline', showTimeline); on('dPark', () => { if (LS.get('parking', null)) return showParking(); saveParking(me); closePanels(); showParking(); });
  on('vehSel', e => { S.vehicle = e.value; saveS(); }); on('voiceSel', e => { S.voice = e.value; saveS(); if (e.value !== 'off') speak(e.value === 'ur' ? 'دائیں مڑیں' : 'Turn right'); });
  on('gOn', e => { S.google = e.checked; saveS(); Google.refresh(); }); on('gKey', e => { const k = e.value.trim(); if (!k.includes('•')) Google.setKey(k); e.value = Google.key() ? '••••' + Google.key().slice(-4) : ''; }); $('gKey').onfocus = e => e.target.select();
  on('floatSel', e => { S.window = e.checked; saveS(); });
  on('liveOn', e => Live.set(e.checked)); on('liveMap', () => Live.watch());
  on('shareData', e => { S.share = e.checked; saveS(); }); on('simGps', e => { S.sim = e.checked; saveS(); });
  on('myCarBtn', () => MyCar.open());
  hold($('delData'), 'erase your places, trips and everything learned', async () => { if (Carpool.ride) await Carpool.cancel(); if (Live.on()) await Promise.race([Live.set(false), new Promise(r => setTimeout(r, 4000))]); await API(`forget?driver=${encodeURIComponent(S.driver)}`); localStorage.clear(); location.reload(); }, 2000);
  if ($('vehCol')) $('vehCol').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.vehColour = b.dataset.c; saveS(); $('vehCol').querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b)); };
  $('appearance').onclick = e => { const b = e.target.closest('button'); if (!b) return; $('appearance').querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b));
    S.dark = b.dataset.t === 'auto' ? null : b.dataset.t === 'dark'; saveS(); S.dark === null ? autoDark() : setDark(S.dark); };
}
$('avatar').onclick = openSettings; initial();

// =================================================================== the map panel
const LAYERS = [['signals', 'Signals', 'traffic-signal', '#e08a00'], ['tolls', 'Toll plazas', 'receipt', '#8e4ec6'],
  ['bus_stops', 'Bus stops', 'bus', '#0fa8a0'], ['parking', 'Parking', 'letter-circle-p', '#2b50ff']];
S.layers = Object.assign({signals: true}, S.layers);
const lyGroups = {}, LDEF = Object.fromEntries(LAYERS.map(([k, ...l]) => [k, l]));
$('layersBtn').onclick = $('navLayersBtn').onclick = () => {
  const kinds = [['default', 'def', 'Map'], ['satellite', 'sat', 'Satellite']];
  const el = panel('layersPanel', 'Map', `<div class="maptypes">${kinds.map(([k, c, n]) => `<button data-k="${k}" class="${k === (S.mapKind || 'default') ? 'on' : ''}"><i class="${c}"></i>${n}</button>`).join('')}</div>
    <div class="group">${setRow('car-profile', '#f5820b', 'Slow traffic', toggle('lyTraffic', S.traffic), '', 'label')}${setRow('bus', '#0fa8a0', 'Metro and bus lines', toggle('lyTransit', lyTransit.on_), '', 'label')}</div>
    <h3>Show on the map</h3><div class="picks">${LAYERS.map(([k, n, icon, col]) => `<button data-ly="${k}" aria-pressed="${!!S.layers[k]}" style="--c:${col}">${ic(icon)}${n}</button>`).join('')}</div>`);
  el.querySelectorAll('[data-k]').forEach(b => b.onclick = () => { el.querySelectorAll('[data-k]').forEach(x => x.classList.toggle('on', x === b)); S.mapKind = b.dataset.k; saveS(); map.setKind(S.mapKind); if (Nav.active) closePanels(); });      // on the way one tap is enough
  $('lyTraffic').onchange = e => { S.traffic = e.target.checked; saveS(); map.setLiveTraffic(S.traffic); if (state === 'explore') S.traffic ? (lyTraffic.addTo(map), loadTraffic()) : lyTraffic.remove(); };
  $('lyTransit').onchange = e => showLines(e.target.checked);
  el.querySelectorAll('[data-ly]').forEach(b => b.onclick = () => { const k = b.dataset.ly, on = S.layers[k] = !S.layers[k]; b.setAttribute('aria-pressed', on); saveS(); loadLayer(k, on); if (on && map.getZoom() < 12.5) toast('Zoom in to see this'); });
};
// flat or 3D: one button, and two fingers pushed up or down do the same
let was3D = null;
const show3D = () => { const on = map.ml.getPitch() > 20; if (on === was3D) return; was3D = on; $('tiltBtn').textContent = on ? '2D' : '3D'; $('tiltBtn').setAttribute('aria-label', on ? 'Look straight down' : 'Look at the city in 3D'); };
$('tiltBtn').onclick = () => { const on = map.ml.getPitch() > 20; map.ml.easeTo(on ? {pitch: 0, bearing: 0, duration: 700} : {pitch: 60, zoom: Math.max(map.getZoom(), 15.8), duration: 900}); };
map.on('pitchend', show3D); map.on('moveend', show3D);
if (S.mapKind === 'terrain') S.mapKind = 'default';
if (S.mapKind && S.mapKind !== 'default') map.setKind(S.mapKind);
async function loadLayer(k, user) {
  const g = lyGroups[k] = lyGroups[k] || L.layerGroup().addTo(map);
  if (!S.layers[k]) { g.clearLayers(); return; }
  if (map.getZoom() < 12.5) { g.clearLayers(); return; }
  const b = map.getBounds(), [label, kind, col] = LDEF[k], box = Nav.active ? [me[0] - .03, me[1] - .035, me[0] + .03, me[1] + .035] : [b.getSouth(), b.getWest(), b.getNorth(), b.getEast()];      // on the way: 3 km around you
  const r = await API(`layer?name=${k}&bbox=${box}`);
  g.clearLayers(); if (!S.layers[k] || r.error) return;
  if (user && !r.items.length) toast(`No ${label.toLowerCase()} mapped in this area`);
  r.items.forEach(p => L.circleMarker([p[0], p[1]], {icon: {bus_stops: 'transit', parking: 'parking', tolls: 'toll', signals: 'signal'}[k], radius: map.getZoom() > 15 ? 6 : 4, color: '#fff', weight: 1.5, fillColor: col, fillOpacity: 1}).bindTooltip(p[2] || label).addTo(g));
}
const loadLayers = () => Object.keys(LDEF).forEach(k => (S.layers[k] || lyGroups[k]) && loadLayer(k));
let lyT = null; map.on('moveend', () => { clearTimeout(lyT); lyT = setTimeout(loadLayers, 300); });
map.whenReady(loadLayers);
let lyAt = null; setInterval(() => { if (!Nav.active) lyAt = null; else if (!lyAt || dist(lyAt, me) > 1000) { lyAt = me; loadLayers(); } }, 3000);
