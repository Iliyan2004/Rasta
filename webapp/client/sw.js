// Keeps the screens of the web app and the pieces of the map you have seen, so that it opens fast and survives a weak signal. Routes and search need the internet.
'use strict';
const SHELL = 'rasta-shell-__BUILD__', MAP = 'rasta-map-1', FILES = __SHELL__, MOST = 1500;
self.addEventListener('install', e => e.waitUntil(caches.open(SHELL).then(c => c.addAll(FILES.map(f => new Request(f, {cache: 'no-cache'})))).then(() => self.skipWaiting())));
self.addEventListener('activate', e => e.waitUntil(caches.keys().then(all => Promise.all(all.filter(k => k !== SHELL && k !== MAP).map(k => caches.delete(k)))).then(() => self.clients.claim())));
let n = 0;
async function trim(c) { if (++n % 100) return; const k = await c.keys(); await Promise.all(k.slice(0, Math.max(0, k.length - MOST)).map(x => c.delete(x))); }
async function piece(e) {
  const c = await caches.open(MAP), had = await c.match(e.request); if (had) return had;
  const r = await fetch(e.request); if (r.status === 200) e.waitUntil(c.put(e.request, r.clone()).then(() => trim(c)).catch(() => {})); return r;
}
async function file(e, key) {      // the newest one, or after 4 seconds without an answer the kept one
  const c = await caches.open(SHELL), had = await c.match(key), net = fetch(e.request);
  if (!had) return net;
  return Promise.race([net.then(r => r.ok ? r : had, () => had), new Promise(r => setTimeout(r, 4000, had))]);
}
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url); if (e.request.method !== 'GET' || u.origin !== location.origin) return;
  if (/^\/api\/(map|scenery)\//.test(u.pathname) || /models\/.*\.glb$/.test(u.pathname)) return e.respondWith(piece(e));
  if (e.request.mode === 'navigate' && u.pathname === '/app/') return e.respondWith(file(e, '/app/'));
  if (FILES.includes(u.pathname)) e.respondWith(file(e, u.pathname));
});
self.addEventListener('notificationclick', e => { e.notification.close(); e.waitUntil(self.clients.matchAll({type: 'window'}).then(w => w[0] ? w[0].focus() : self.clients.openWindow('/app/'))); });
