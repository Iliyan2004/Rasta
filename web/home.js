// Rasta: the home sheet. Search, Home and Work with live minutes, your places, recent ones, what is nearby and this week's driving; and the badge with the weather and the place you are in.
const Home = (() => {
  const ex = draggable($('explore'), [.13, .34, .92]), q = $('q'); let place = '', wx = null;
  // Home and Work with the minutes to get there right now; the one you are likely to want comes first
  const live = {};
  function render() {
    const sv = LS.get('saved', {}), pk = LS.get('parking', null), fav = lists().Favourites || [], h = new Date().getHours(), two = [['home', 'Home', sv.home], ['work', 'Work', sv.work]];
    if (h >= 5 && h < 13) two.reverse();
    $('homeGo').innerHTML = two.map(([k, n, p], i) => `<button class="gocard${p ? '' : ' none'}" data-i="${i}">${ic(k === 'home' ? 'house' : 'briefcase')}<span><small>${n}</small><b id="go-${k}">${p ? live[k] ? live[k].t : 'Go' : 'Add'}</b></span></button>`).join('');
    $('homeGo').querySelectorAll('button').forEach(b => b.onclick = () => { const [, n, p] = two[+b.dataset.i];
      if (!p) { q.focus(); return toast(`Search for the address, open it and tap Save, then ${n}`, 4000); } directions(null, Object.assign({cat: 'place', sub: p.name}, p, {name: n})); });
    const C = (pk ? [['car', 'Parked car', pk]] : []).concat(fav.slice(0, 8).map(p => [Icons.kind(p.sub, p.name), p.name, p]), [['star', 'Saved places', null]]);
    $('homeFav').innerHTML = C.map(([k, n], i) => `<button class="chip" data-i="${i}">${ic((Icons.KINDS[k] || Icons.KINDS.place)[0])}<span>${esc(n)}</span></button>`).join('');
    $('homeFav').querySelectorAll('button').forEach(b => b.onclick = () => { const [k, , p] = C[+b.dataset.i]; k === 'star' && !p ? showLists() : k === 'car' && p === pk ? showParking() : openPlace(p); });
    const rec = recents().slice(0, 4);
    $('homeRecent').innerHTML = rec.length ? '<h3>Recent</h3><div class="group">' + rec.map((p, i) => rowHTML(i, Icons.kind(p.cat === 'poi' || p.cat === 'place' ? p.sub || 'city' : p.cat, p.name), p.name, esc(p.sub || ''),
      `<span class="goto" role="button" aria-label="Directions to ${esc(p.name)}">${ic('arrow-bend-up-right')}</span>`)).join('') + '</div>' : '';
    $('homeRecent').querySelectorAll('.row').forEach(b => b.onclick = e => { const p = rec[+b.dataset.i]; e.target.closest('.goto') ? directions(null, p) : openPlace(p); });
    swipable($('homeRecent'), i => { LS.set('recents', recents().filter(p => p.name !== rec[i].name)); render(); });
    week();
  }
  async function minutes() {
    if (!haveGPS || state !== 'explore' || document.hidden) return; const sv = LS.get('saved', {});
    for (const k of ['home', 'work']) { const p = sv[k], was = live[k]; if (!p || was && Date.now() - was.at < 5 * 60e3 && dist(was.me, me) < 1500) continue;
      const from = me, r = dist(me, [p.lat, p.lon]) < 250 ? {here: 1} : await API(`route?o=${me}&d=${p.lat},${p.lon}&mode=drive&vehicle=${S.vehicle}&driver=${S.driver}&alt=0&book=0`).catch(() => null);
      if (!r || !r.here && !r.eta_s) continue; live[k] = {t: r.here ? 'Here' : fmtT(r.eta_s), at: Date.now(), me: from}; const e = $('go-' + k); if (e) e.textContent = live[k].t; }
  }
  setInterval(minutes, 15000); setTimeout(minutes, 4000);
  // trips from before the emissions were noted: from their length, as a petrol car or a motorcycle
  const co2 = t => t.co2 != null ? t.co2 : (t.km || 0) * ({drive: .186, motorcycle: .058}[t.mode] || 0);
  function week() {
    const now = Date.now() / 1000, tl = LS.get('timeline', []).filter(t => now - t.ts < 7 * 86400), secs = tl.reduce((a, t) => a + t.end - t.ts, 0), km = tl.reduce((a, t) => a + (t.km || 0), 0);
    if (!tl.length) return $('homeWeek').innerHTML = '';
    const d0 = new Date(); d0.setHours(0, 0, 0, 0); const day = Array(7).fill(0), kg = Array(7).fill(0); tl.forEach(t => { const d = 6 - Math.max(0, Math.ceil((d0 / 1000 - t.ts) / 86400)); if (d >= 0) { day[d] += t.end - t.ts; kg[d] += co2(t); } });
    const top = Math.max(900, ...day), name = i => new Date(d0 - (6 - i) * 864e5).toLocaleDateString([], {weekday: 'narrow'});
    $('homeWeek').innerHTML = `<h3>This week</h3><div class="group week"><div class="nums"><div><b>${fmtT(secs)}</b><span>driving</span></div><div><b>${tl.length}</b><span>trip${tl.length === 1 ? '' : 's'}</span></div><div><b>${km.toFixed(km < 10 ? 1 : 0)}</b><span>km</span></div><div><b>${fmtCO2(tl.reduce((a, t) => a + co2(t), 0))}</b><span>CO₂</span></div></div>
      <div class="keys"><span><i></i>Minutes driven</span><span>${ic('leaf')}kg of CO₂</span></div>
      <div class="bars">${day.map((h, i) => `<div><i class="${h ? '' : 'zero'}" style="height:${Math.max(4, h / top * 50)}px"></i><span>${name(i)}</span><small>${kg[i] ? kg[i] < 9.95 ? kg[i].toFixed(1) : Math.round(kg[i]) : h ? '0' : '–'}</small></div>`).join('')}</div></div>`;
  }
  // searching takes the whole screen; Cancel, or opening something, brings the map back
  const search = on => { document.body.classList.toggle('searching', on); $('suggest').hidden = !on; if (!on) { q.value = ''; $('clearQ').hidden = true; q.blur(); } ex.scrollTop = 0; };
  // the keyboard covers the page here instead of making it smaller: lists end above it, and the page never slides up
  const typing = () => {
    const vv = window.visualViewport; if (!vv) return; document.documentElement.style.setProperty('--kb', Math.max(0, innerHeight - vv.height) + 'px');
    if (/\b(searching|editing)\b/.test(document.body.className) || $('poolPanel') && !$('poolPanel').hidden) scrollTo(0, 0);
  };
  if (window.visualViewport) for (const e of ['resize', 'scroll']) visualViewport.addEventListener(e, typing);
  addEventListener('scroll', typing);
  q.addEventListener('focus', () => search(true)); $('cancelQ').onclick = () => search(false);
  new MutationObserver(() => { if (ex.hidden) { if (document.body.classList.contains('searching')) search(false); } else { render(); if (ex.at > .6) ex.stop(.34); } }).observe(ex, {attributes: true, attributeFilter: ['hidden']});

  function badge() {
    const c = wx ? wx.weather_code | 0 : -1, day = !wx || wx.is_day !== 0;
    const [i, col] = c < 0 ? ['map-pin', 'var(--sub)'] : c >= 95 ? ['cloud-lightning', '#8a7bd8'] : c >= 71 && c <= 77 ? ['cloud-snow', '#7fb6e6'] : c >= 51 ? ['cloud-rain', '#5b8fd6'] : c === 45 || c === 48 ? ['cloud-fog', '#9aa4b2'] : c === 3 ? ['cloud', '#93a1b3'] : c >= 1 ? [day ? 'cloud-sun' : 'cloud-moon', '#f0a92c'] : day ? ['sun', '#f7a614'] : ['moon', '#8a7bd8'];
    if (!wx && !place) return; $('badge').innerHTML = `<i style="color:${col}">${ic(i)}</i>${wx && wx.temperature_2m != null ? Math.round(wx.temperature_2m) + '°' : ''}<span>${esc(place)}</span>`; $('badge').hidden = state !== 'explore';
  }
  render(); ex.stop(.34);
  return {render, area(a) { place = a || ''; badge(); }, weather(w) { wx = w && w.temperature_2m != null ? w : wx; badge(); }};
})();
fetch('/api/weather').then(r => r.json()).then(Home.weather).catch(() => {});
