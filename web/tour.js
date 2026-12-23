// A test drive around the country on the phone itself, without anyone touching it: demo drives in very different places, by day and
// by night. After each one the engine writes what it measured to tour.json, and what the map looked like to tour-<n>.jpg, in the app's
// own folder. Started by the Mac:  xcrun devicectl device process launch --environment-variables '{"RASTA_TOUR":"40"}' ... (seconds per drive)
'use strict';
(async () => {
  const each = +new URLSearchParams(location.search).get('tour') || 40, wait = ms => new Promise(r => setTimeout(r, ms));
  const DRIVES = [['Islamabad, roundabouts', [33.7000, 73.0560], [33.6008, 73.0467], 0], ['Islamabad, flyovers', [33.7120, 73.0550], [33.6700, 73.0900], 1], ['Lahore, old city', [31.5600, 74.3300], [31.5881, 74.3118], 0],
    ['Lahore, Kalma Chowk', [31.5200, 74.3480], [31.4850, 74.3250], 1], ['Karachi', [24.8607, 67.0104], [24.8890, 67.0700], 0], ['Peshawar', [34.0100, 71.5700], [33.9950, 71.4900], 1],
    ['Hunza, Karakoram Highway', [36.3160, 74.6500], [36.2700, 74.6900], 0], ['Quetta', [30.1900, 67.0100], [30.2100, 66.9700], 1], ['Islamabad to Lahore', [33.7000, 73.0560], [31.5497, 74.3436], 0]];
  const was = {sim: S.sim, dark: S.dark, voice: S.voice}, wrong = []; let gaps = null, last = 0;
  addEventListener('error', e => wrong.push(String(e.message).slice(0, 160))); addEventListener('unhandledrejection', e => wrong.push(String(e.reason).slice(0, 160)));
  const tick = t => { if (gaps && last) gaps.push(t - last); last = t; requestAnimationFrame(tick); }; requestAnimationFrame(tick);
  while (!map.ready) await wait(300); await wait(3000); S.sim = true; S.voice = 'off'; Native.drive(null); let n = 0;
  for (const [name, from, dest, dark] of DRIVES) {
    const out = {n: ++n, name, dark: !!dark, at: new Date().toISOString()}; wrong.length = 0; let jpeg = '';
    try {
      S.dark = !!dark; setDark(!!dark); me = from; map.ml.jumpTo({center: [from[1], from[0]], zoom: 15}); await wait(1500);
      let t = performance.now(); await directions({name: 'Start', lat: from[0], lon: from[1]}, {name, lat: dest[0], lon: dest[1], cat: 'place'}); out.directions_ms = Math.round(performance.now() - t);
      await startNav(); await wait(5000); let drawn = 0, jump = 0, was = null;                      // the first seconds load the map: measured from here on
      const look = () => { drawn++; if (!Motion.shown || !Nav.follow) return; const q = map.ml.project([Motion.shown[1], Motion.shown[0]]); if (was) jump = Math.max(jump, Math.hypot(q.x - was.x, q.y - was.y)); was = q; };
      map.ml.on('render', look); gaps = []; t = performance.now(); await wait(each * 1000); const G = gaps.sort((a, b) => a - b), T = performance.now() - t; gaps = null; map.ml.off('render', look);
      Object.assign(out, {frames_per_s: +(1000 * G.length / T).toFixed(1), map_per_s: +(1000 * drawn / T).toFixed(1), typical_ms: Math.round(G[G.length >> 1]), slowest_5pc_ms: Math.round(G[Math.floor(G.length * .95)]), worst_ms: Math.round(G[G.length - 1]),
        stalls: G.filter(g => g > 100).length, calm_30: !!Motion.half, car_jump_px: +jump.toFixed(1), driving: Nav.active, car: Motion.big, zoom: +map.getZoom().toFixed(1), areas: Roads.areas.size});
      map.ml.once('render', () => { const s = map.ml.getCanvas(), c = document.createElement('canvas'); c.width = s.width / 2; c.height = s.height / 2; c.getContext('2d').drawImage(s, 0, 0, c.width, c.height); jpeg = c.toDataURL('image/jpeg', .7).split(',')[1]; });
      map.ml.triggerRepaint(); await wait(500);
    } catch (e) { wrong.push('drive: ' + e); }
    out.wrong = [...new Set(wrong)]; await POST('tour', {out, jpeg}); if (Nav.active) Nav.stop(false); await wait(1500);
  }
  Object.assign(S, was); await POST('tour', {out: {done: true, at: new Date().toISOString()}, jpeg: ''}); location.replace('/');
})();
