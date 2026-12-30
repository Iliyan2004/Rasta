// A small map API on top of Mapbox GL. The map's own look is in style.js, the 3D roads are in roads.js.
// Overlays are batched per layer group into one GeoJSON source -> drawn on the GPU, not as DOM/canvas paths.
'use strict';
(function () {
  const GL = window.mapboxgl;
  // phones (iPhone Safari above all) get far less memory / GPU than a desktop tab: a lighter build there
  window.LITE = /iPhone|iPad|iPod|Android/i.test(navigator.userAgent) || (navigator.maxTouchPoints > 1 && /Macintosh/.test(navigator.userAgent)) || /[?&]lite=1/.test(location.search);
  const cfg = new XMLHttpRequest(); cfg.open('GET', '/api/config', false); cfg.send();   // token before the map is created
  window.CFG = JSON.parse(cfg.responseText); GL.accessToken = CFG.mapbox_token;
  let MAP = null, uid = 0;
  const PXM = Style.PXM;
  // weight = metres. Exact true scale from z16 (px per metre doubles each zoom); below z14 a readable minimum
  const LW = ['interpolate', ['exponential', 2], ['zoom'], 0, ['*', ['get', 'w'], .7], 14, ['*', ['get', 'w'], .7], 16, ['*', ['get', 'w'], PXM(16)], 22, ['*', ['get', 'w'], PXM(22)], 24, ['*', ['get', 'w'], PXM(24)]];
  // right-to-left shaping for Urdu/Arabic labels that have no English name
  try { if (GL.getRTLTextPluginStatus() === 'unavailable') GL.setRTLTextPlugin(location.origin + '/lib/rtl-text.js', null, true); } catch { }
  const ll = a => Array.isArray(a) ? a : [a.lat, a.lng ?? a.lon];
  const gl = a => { a = ll(a); return [a[1], a[0]]; };

  class Bounds {
    constructor(pts) { this.s = 90; this.w = 180; this.n = -90; this.e = -180; (pts || []).forEach(p => this.extend(p)); }
    extend(p) { if (p instanceof Bounds) { this.extend([p.s, p.w]); return this.extend([p.n, p.e]); }
      p = ll(p); this.s = Math.min(this.s, p[0]); this.n = Math.max(this.n, p[0]); this.w = Math.min(this.w, p[1]); this.e = Math.max(this.e, p[1]); return this; }
    getSouth() { return this.s; } getNorth() { return this.n; } getWest() { return this.w; } getEast() { return this.e; }
    isValid() { return this.s <= this.n; }
    toGL() { return [[this.w, this.s], [this.e, this.n]]; }
  }

  // ---------- overlay items
  class Item {
    constructor() { this.id = ++uid; this.h = {}; this.tip = null; this.g = null; }
    addTo(t) { (t instanceof Group ? t : t.base).addLayer(this); return this; }
    remove() { if (this.g) this.g.removeLayer(this); return this; }
    on(ev, fn) { this.h[ev] = fn; return this; }
    bindTooltip(t) { this.tip = t; return this; }
    _attach() {} _detach() {}
  }
  class Line extends Item {
    constructor(c, o = {}) { super(); this.c = c; this.o = o; }
    getBounds() { return new Bounds(this.c); }
    feature(k) { const o = this.o; return {type: 'Feature', id: this.id, geometry: {type: 'LineString', coordinates: this.c.map(gl)},
      properties: {c: o.color || '#3388ff', w: o.weight ?? 3, o: o.opacity ?? 1, k, d: o.dashArray === 'lane' ? 2 : o.dashArray ? 1 : 0, ch: o.chevrons ? 1 : 0}}; }
  }
  class Circle extends Item {
    constructor(p, o = {}) { super(); this.p = p; this.o = o; }
    feature(k) { const o = this.o; return {type: 'Feature', id: this.id, geometry: {type: 'Point', coordinates: gl(this.p)},
      properties: {r: o.radius ?? 10, f: o.fillColor || o.color || '#3388ff', fo: o.fillOpacity ?? .2, s: o.color || '#3388ff', sw: o.weight ?? 3, k,
        ic: o.icon && PINS[o.icon] ? 'pin-' + o.icon : ''}}; }
  }
  class Marker extends Item {
    constructor(p, o = {}) { super(); this.p = p; this.el = document.createElement('div'); this.el.style.zIndex = o.zIndexOffset ? 5 : 1;
      if (o.interactive === false) this.el.style.pointerEvents = 'none';
      this.el.onclick = e => { if (this.h.click) { e.stopPropagation(); this.h.click(); } };
      this.setIcon(o.icon || {html: '<div class="pin"></div>', iconSize: [26, 26], iconAnchor: [13, 26]}); }
    setIcon(ic) { this.ic = ic; this.el.innerHTML = ic.html; const [w, h] = ic.iconSize || [20, 20];
      Object.assign(this.el.style, {width: w + 'px', height: h + 'px'});
      const [ax, ay] = ic.iconAnchor || [w / 2, h / 2];
      if (this.mk) this.mk.setOffset([w / 2 - ax, h / 2 - ay]); this.off = [w / 2 - ax, h / 2 - ay]; return this; }
    setLatLng(p) { this.p = p; if (this.mk) this.mk.setLngLat(gl(p)); return this; }
    getLatLng() { const a = ll(this.p); return {lat: a[0], lng: a[1]}; }
    _attach(m) { if (!this.mk) this.mk = new GL.Marker({element: this.el, offset: this.off}); this.mk.setLngLat(gl(this.p)).addTo(m.ml); }
    _detach() { if (this.mk) this.mk.remove(); }
  }

  // ---------- layer group = one GeoJSON source + line/dash/circle layers
  class Group {
    constructor() { this.gid = 'g' + (++uid); this.items = new Set(); this.on_ = false; if (MAP) { MAP.groups.push(this); if (MAP.ready) MAP.whenReady(() => this.install(MAP.ml, MAP.firstSym)); } }
    addLayer(it) { this.items.add(it); it.g = this; if (this.on_) it._attach(MAP); this.dirty(); return this; }
    removeLayer(it) { this.items.delete(it); it._detach(); it.g = null; this.dirty(); return this; }
    clearLayers() { this.items.forEach(it => it._detach()); this.items.clear(); this.dirty(); return this; }
    eachLayer(f) { this.items.forEach(f); return this; }
    addTo(m) { if (!this.on_) { this.on_ = true; this.items.forEach(it => it._attach(m)); m._vis(this); this.dirty(); } return this; }
    remove() { if (this.on_) { this.on_ = false; this.items.forEach(it => it._detach()); MAP._vis(this); } return this; }
    dirty() { if (this.p_) return; this.p_ = true; queueMicrotask(() => { this.p_ = false; this.flush(); }); }
    flush() {
      const src = MAP && MAP.ready && MAP.ml.getSource(this.gid); if (!src) return;
      const f = []; let k = 0; this.byId = new Map();
      this.items.forEach(it => { if (it.feature) { f.push(it.feature(k++)); this.byId.set(it.id, it); } });
      src.setData({type: 'FeatureCollection', features: f});
      if (this.full !== f.length > 0) { this.full = f.length > 0; MAP._vis(this); }       // an empty group stays hidden: the map would look for its tiles in every frame
    }
    layers() { return [this.gid + '-l', this.gid + '-d', this.gid + '-m', this.gid + '-a', this.gid + '-c', this.gid + '-s']; }
    install(ml, before) {
      ml.addSource(this.gid, {type: 'geojson', data: {type: 'FeatureCollection', features: []}, tolerance: .3});
      this.full = false; const vis = 'none';                               // flush shows it when there is something in it
      const line = d => ({type: 'line', source: this.gid, filter: ['all', ['==', ['geometry-type'], 'LineString'], ['==', ['get', 'd'], d]],
        layout: {'line-cap': 'round', 'line-join': 'round', 'line-sort-key': ['get', 'k'], visibility: vis},
        paint: {'line-color': ['get', 'c'], 'line-width': LW, 'line-emissive-strength': 1, 'line-opacity': ['get', 'o']}});
      ml.addLayer(Object.assign({id: this.gid + '-l'}, line(0)), before);
      ml.addLayer(Object.assign({id: this.gid + '-d'}, line(1), {paint: {'line-color': ['get', 'c'], 'line-width': LW, 'line-emissive-strength': 1, 'line-opacity': ['get', 'o'], 'line-dasharray': [1, 2]}}), before);
      // painted lane dividers: ~3 m dash, ~6 m gap at true scale (dash lengths are in line widths)
      ml.addLayer(Object.assign({id: this.gid + '-m'}, line(2), {layout: {'line-cap': 'butt', 'line-join': 'round', visibility: vis},
        paint: {'line-color': ['get', 'c'], 'line-width': LW, 'line-emissive-strength': 1, 'line-opacity': ['get', 'o'], 'line-dasharray': [12, 22]}}), before);
      // direction chevrons lying flat on the line
      ml.addLayer({id: this.gid + '-a', type: 'symbol', source: this.gid, filter: ['all', ['==', ['geometry-type'], 'LineString'], ['==', ['get', 'ch'], 1]],
        layout: {'symbol-placement': 'line', 'symbol-spacing': ['interpolate', ['exponential', 2], ['zoom'], 15, 4.5, 20, 145], 'icon-image': 'chev',
          'icon-size': ['interpolate', ['exponential', 2], ['zoom'], 15, .028, 20, .9], 'icon-rotation-alignment': 'map', 'icon-pitch-alignment': 'map',
          'icon-allow-overlap': true, 'icon-ignore-placement': true, 'icon-keep-upright': false, visibility: vis}}, before);
      ml.addLayer({id: this.gid + '-s', type: 'symbol', source: this.gid, filter: ['all', ['==', ['geometry-type'], 'Point'], ['!=', ['get', 'ic'], '']],
        layout: {'icon-image': ['get', 'ic'], 'icon-anchor': 'bottom', 'icon-allow-overlap': true, 'icon-ignore-placement': false, 'symbol-sort-key': ['get', 'k'],
          'icon-size': ['interpolate', ['linear'], ['zoom'], 11, .7, 16, 1], visibility: vis}}, before);
      ml.addLayer({id: this.gid + '-c', type: 'circle', source: this.gid, filter: ['all', ['==', ['geometry-type'], 'Point'], ['==', ['get', 'ic'], '']],
        layout: {'circle-sort-key': ['get', 'k'], visibility: vis},
        paint: {'circle-emissive-strength': 1, 'circle-radius': ['get', 'r'], 'circle-color': ['get', 'f'], 'circle-opacity': ['get', 'fo'], 'circle-stroke-color': ['get', 's'], 'circle-stroke-width': ['get', 'sw']}});
      this.flush();
      MAP && MAP.lift3D && MAP.lift3D();
    }
  }

  // ---------- pins: the place symbols (icons.js), drawn once to canvases and uploaded as GPU textures
  const PINS = Icons.KINDS;
  function pinImage(icon, col) {
    const R = 3, w = 38, h = 44, c = document.createElement('canvas'); c.width = w * R; c.height = h * R;
    const x = c.getContext('2d'); x.scale(R, R);
    x.shadowColor = 'rgba(0,0,0,.35)'; x.shadowBlur = 4 * R / 2; x.shadowOffsetY = R; x.fillStyle = '#fff';
    x.beginPath(); x.arc(19, 18, 15, 0, 7); x.fill(); x.shadowColor = 'transparent'; x.beginPath(); x.moveTo(13.5, 31); x.lineTo(19, 39); x.lineTo(24.5, 31); x.fill();
    x.fillStyle = col; x.beginPath(); x.arc(19, 18, 13, 0, 7); x.fill();
    x.translate(10.5, 9.5); x.scale(17 / 256, 17 / 256); x.fillStyle = '#fff'; x.fill(new Path2D(Icons.D[icon]));
    return {img: x.getImageData(0, 0, w * R, h * R), R};
  }
  function dotImage(icon, col) {         // a place on the map: a small disc with its symbol
    const R = 3, w = 24, c = document.createElement('canvas'); c.width = c.height = w * R; const x = c.getContext('2d'); x.scale(R, R);
    x.fillStyle = '#fff'; x.beginPath(); x.arc(12, 12, 11, 0, 7); x.fill(); x.fillStyle = col; x.beginPath(); x.arc(12, 12, 9.6, 0, 7); x.fill();
    x.translate(6.2, 6.2); x.scale(11.6 / 256, 11.6 / 256); x.fillStyle = '#fff'; x.fill(new Path2D(Icons.D[icon])); return {img: x.getImageData(0, 0, w * R, w * R), R};
  }
  function chevron() {   // white chevron pointing along the line (+x), 64 px
    const c = document.createElement('canvas'); c.width = c.height = 64; const x = c.getContext('2d');
    x.fillStyle = '#fff'; x.beginPath(); x.moveTo(54, 32); x.lineTo(14, 6); x.lineTo(14, 22); x.lineTo(34, 32); x.lineTo(14, 42); x.lineTo(14, 58); x.closePath(); x.fill();
    return x.getImageData(0, 0, 64, 64);
  }
  let drawn = null;       // drawn once: Mapbox holds on to the pictures of every map it has shown, so each change of map gets the same ones
  function addPins(ml) {
    if (!drawn) { drawn = [['chev', chevron(), 2]]; for (const [k, [icon, col]] of Object.entries(PINS)) for (const [n, {img, R}] of [['pin-', pinImage(icon, col)], ['poi-', dotImage(icon, col)]]) drawn.push([n + k, img, R]); }
    for (const [id, {width, height, data}, pixelRatio] of drawn) if (!ml.hasImage(id)) ml.addImage(id, {width, height, data: data.buffer}, {pixelRatio});       // from a buffer Mapbox makes no copy
  }
  // In every frame Mapbox works out which tiles are in view, separately for each source, and leaves a lot of memory to clean up. Most
  // sources ask the same question, so the answer for a view is kept until the view changes. Each source gets its own copy.
  function shareTiles(proto) {
    const find = proto.coveringTiles; let view = [], known = new Map();
    const copy = l => l.map(t => { const c = new t.constructor(t.overscaledZ, t.wrap, t.canonical.z, t.canonical.x, t.canonical.y); if (t.visibleQuadrants !== undefined) c.visibleQuadrants = t.visibleQuadrants; return c; });
    proto.coveringTiles = function (o) {
      if (this._elevation || this.projection.name !== 'mercator') return find.call(this, o);
      const now = [...this.invProjMatrix, this.zoom, this.width, this.height, this.center.lng, this.center.lat, this.pitch, this.fogCullDistSq, this.renderWorldCopies];
      if (now.length !== view.length || now.some((v, i) => v !== view[i])) { view = now; known = new Map(); }
      const k = [this.tileCoverLift, o.tileSize, o.minzoom, o.maxzoom, o.roundZoom, o.reparseOverscaled, o.isTerrainDEM, o.calculateQuadrantVisibility, o.renderWorldCopies].join(), had = known.get(k);
      if (had) return copy(had);
      const l = find.call(this, o); known.set(k, copy(l)); return l;
    };
  }
  // ---------- map wrapper
  class Map_ {
    constructor(id, o = {}) {
      MAP = this; this.groups = []; this.clickFns = []; this.ready = false; this.dark = false;
      this.ml = new GL.Map({container: id, pixelRatio: window.LITE ? Math.min(devicePixelRatio || 1, 2) : devicePixelRatio, antialias: !window.LITE, style: {version: 8, sources: {}, layers: []}, center: [69.6, 30.2], zoom: 4.6, maxPitch: 70,
        attributionControl: false, logoPosition: 'bottom-left', fadeDuration: 150, localFontFamily: '-apple-system, "SF Pro Text", system-ui, sans-serif', dragRotate: true, touchPitch: true});
      this.ml.addControl(new GL.AttributionControl({compact: true}), 'bottom-left');
      shareTiles(Object.getPrototypeOf(this.ml.transform));
      this.base = new Group(); this.base.on_ = true;   // items added straight to the map
      this.ml.on('style.load', () => this._install());
      addEventListener('DOMContentLoaded', () => { this.whole = true; this._load(); });        // when every part of the page is there
      this.ml.on('click', e => this._click(e));
      this.tipPop = new GL.Popup({closeButton: false, closeOnClick: false, offset: 10, className: 'tip'});
      this.ml.on('mousemove', e => {
        const hit = this._hit(e.point, true);
        this.ml.getCanvas().style.cursor = hit ? 'pointer' : '';
        if (hit && hit.tip) this.tipPop.setLngLat(e.lngLat).setText(hit.tip).addTo(this.ml); else this.tipPop.remove();
      });
    }
    _install() {
      const ml = this.ml, st = ml.getStyle();
      if (!st.layers.length) return;   // the empty placeholder style
      this.hasLive = st.layers.some(l => l.source === 'mapbox-traffic'); this._liveVis();
      // overlays go above the last road/bridge line, below the labels that follow it
      let lastRoad = -1; st.layers.forEach((l, i) => { if (l.type === 'line' && /road|bridge|tunnel/.test(l.id)) lastRoad = i; });
      const sym = st.layers.slice(lastRoad + 1).find(l => l.type === 'symbol'); this.firstSym = sym && sym.id;
      this.ready = true;
      this.groups.forEach(g => g.install(ml, sym && sym.id));
      addPins(ml); this._realism(); if (this.driveLabels) this._driveLabels();
      (this.styleHooks || []).forEach(f => { try { f(ml, st); } catch (e) { console.warn(e); } });
      (this.onReady || []).forEach(f => f()); this.onReady = [];
    }
    _vis(g) { if (!this.ready) return; g.layers().forEach(id => this.ml.getLayer(id) && this.ml.setLayoutProperty(id, 'visibility', g.on_ && g.full ? 'visible' : 'none')); }
    _hit(point, any) {
      if (!this.ready) return null;
      const ids = this.groups.filter(g => g.on_).flatMap(g => g.layers()).filter(id => this.ml.getLayer(id));
      const box = [[point.x - 6, point.y - 6], [point.x + 6, point.y + 6]];
      for (const f of this.ml.queryRenderedFeatures(box, {layers: ids})) {
        const g = this.groups.find(x => f.layer.id.startsWith(x.gid + '-'));
        const it = g && g.byId && g.byId.get(f.id);
        if (it && (it.h.click || (any && it.tip))) return it;
      }
      return null;
    }
    _click(e) {
      const it = this._hit(e.point, false);
      if (it) return it.h.click({latlng: {lat: e.lngLat.lat, lng: e.lngLat.lng}});
      const ev = {latlng: {lat: e.lngLat.lat, lng: e.lngLat.lng}};
      for (const f of this.clickFns) if (f(ev) === true) break;   // a handler returning true consumes the click
    }
    on(ev, fn) { if (ev === 'click') this.clickFns.push(fn); else this.ml.on(ev, fn); return this; }
    whenReady(f) { if (this.ready) f(); else (this.onReady = this.onReady || []).push(f); }
    setView(p, z, o = {}) { this.ml.easeTo({center: gl(p), zoom: z ?? this.ml.getZoom(), duration: o.animate === false ? 0 : 500}); return this; }
    flyTo(p, z, o = {}) { this.ml.flyTo({center: gl(p), zoom: z ?? this.ml.getZoom(), duration: (o.duration ?? 1) * 1000, essential: true, offset: [0, -(parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--float')) || 0) / 2]}); return this; }   // the middle of what the sheet leaves free
    fitBounds(b, o = {}) {
      if (!(b instanceof Bounds)) b = new Bounds(b); if (!b.isValid()) return this;
      let pad = {top: 40, bottom: 40, left: 40, right: 40};
      if (o.padding) { const [x, y] = Array.isArray(o.padding) ? o.padding : [o.padding, o.padding]; pad = {top: y, bottom: y, left: x, right: x}; }
      if (o.paddingTopLeft) { pad.left = o.paddingTopLeft[0]; pad.top = o.paddingTopLeft[1]; }
      if (o.paddingBottomRight) { pad.right = o.paddingBottomRight[0]; pad.bottom = o.paddingBottomRight[1]; }
      const W = this.ml.getContainer().clientWidth, H = this.ml.getContainer().clientHeight;   // never pad more than the screen
      if (pad.left + pad.right > W - 40) pad.left = pad.right = 20; if (pad.top + pad.bottom > H - 40) pad.top = pad.bottom = 20;
      this.ml.fitBounds(b.toGL(), {padding: pad, maxZoom: o.maxZoom ?? 17, bearing: 0, pitch: 0, duration: 600});
      return this;
    }
    getBounds() { const b = this.ml.getBounds(); return new Bounds([[b.getSouth(), b.getWest()], [b.getNorth(), b.getEast()]]); }
    getCenter() { const c = this.ml.getCenter(); return {lat: c.lat, lng: c.lng}; }
    pxm(z) { return PXM(z); }
    getZoom() { return this.ml.getZoom(); }
    getBearing() { return this.ml.getBearing(); }
    distance(a, b) { a = ll(a); b = ll(b); const R = 6371008, r = Math.PI / 180, dLa = (b[0] - a[0]) * r, dLo = (b[1] - a[1]) * r;
      const h = Math.sin(dLa / 2) ** 2 + Math.cos(a[0] * r) * Math.cos(b[0] * r) * Math.sin(dLo / 2) ** 2; return 2 * R * Math.asin(Math.sqrt(h)); }
    // our own style, or real pictures from above with names. Without internet our own roads and the route still show on the plain ground
    async _load() {
      if (!this.whole) return;                                         // dark or satellite chosen while the scripts are still loading: DOMContentLoaded draws it
      const seq = this._seq = (this._seq || 0) + 1; let st = Style.build(this.dark);
      if (this.kind === 'satellite') try {
        const names = st.layers.filter(l => l.type === 'symbol' && !/^poi/.test(l.id)).map(l => Object.assign({}, l, {paint: Object.assign({}, l.paint, {'text-color': '#fff', 'text-halo-color': 'rgba(8,12,24,.75)'})}));
        st = Object.assign(st, {sources: Object.assign(st.sources, {sat: {type: 'raster', url: 'mapbox://mapbox.satellite', tileSize: 512}}), layers: [st.layers[0], {id: 'sat', type: 'raster', source: 'sat', paint: {'raster-emissive-strength': this.dark ? .8 : 1}}, ...st.layers.filter(l => l.id === 'traffic'), ...names]});
      } catch { }
      if (seq !== this._seq) return;
      this.ml.setStyle(st, {diff: false});
      clearTimeout(this._retry); this._retry = setTimeout(() => { if (seq === this._seq && !this.ready) { this.ml.resize(); this._load(); } }, 12000);       // it never came up: once more
    }
    // Mapbox live traffic (real-time speeds from phones, licensed for display with this token)
    setLiveTraffic(on) { this.live = on; if (this.ready) this._liveVis(); }
    _liveVis() { this.ml.getStyle().layers.forEach(l => { if (l.source === 'mapbox-traffic' || /traffic/.test(l.id)) { this.ml.setLayoutProperty(l.id, 'visibility', this.live ? 'visible' : 'none'); } }); }
    setTheme(dark) { if (dark === this.dark) return; this.dark = dark; this.ready = false; this._load(); }
    setKind(kind) { if (kind === this.kind) return; this.kind = kind; this.ready = false; this._load(); }
    // focus mode at critical moments: only roads, road names and the route; places and clutter step back
    setFocus(on) {
      this.focusOn = on; if (!this.ready) return; const ml = this.ml;
      ml.getStyle().layers.forEach(l => { if (l.type !== 'symbol' || /road|street|motorway|shield|exit|g\d/.test(l.id)) return;
        try { ml.setPaintProperty(l.id, 'text-opacity', on ? 0 : 1); ml.setPaintProperty(l.id, 'icon-opacity', on ? 0 : 1); } catch { } });
    }
    // while driving only the roads keep their names
    setDriveLabels(on) { this.driveLabels = on; if (this.ready) this._driveLabels(); }
    _driveLabels() {
      this.ml.getStyle().layers.forEach(l => { if (l.type !== 'symbol' || /^g\d|road-label/.test(l.id)) return;
        try { this.ml.setLayoutProperty(l.id, 'visibility', this.driveLabels ? 'none' : 'visible'); } catch { } });
    }
    // our 3D layers (decks, street furniture) must come after every flat layer: one placed after them is painted over
    // them, which made crossing roads cut through flyovers and routes
    lift3D() { const ml = this.ml; if (!this.ready) return; const top = this.firstSym && ml.getLayer(this.firstSym) ? this.firstSym : undefined;
      for (const g of this.groups) if (ml.getLayer(g.gid + '-s')) try { ml.moveLayer(g.gid + '-s'); } catch { }                              // pins stand on the route line, not under it
      for (const id of ['rd-mesh', 'lm-3d', 'st-3d']) if (ml.getLayer(id)) try { ml.moveLayer(id, id === 'st-3d' ? undefined : top); } catch { } }   // st-3d on top of the names: none may cover the car
    // the sun over the middle of the map right now (azimuth from north, altitude), for shadows and light colour
    static sun(d = new Date()) {
      const r = Math.PI / 180, c = MAP ? MAP.getCenter() : {lat: 31, lng: 72}, la = c.lat * r, n = (d - Date.UTC(d.getUTCFullYear(), 0, 1)) / 864e5;
      const decl = -23.44 * r * Math.cos(2 * Math.PI / 365 * (n + 10));
      const ha = ((d.getUTCHours() + d.getUTCMinutes() / 60 + c.lng / 15) - 12) * 15 * r;
      const alt = Math.asin(Math.sin(la) * Math.sin(decl) + Math.cos(la) * Math.cos(decl) * Math.cos(ha));
      let az = Math.atan2(Math.sin(ha), Math.cos(ha) * Math.sin(la) - Math.tan(decl) * Math.cos(la)) / r + 180;
      return {az: (az + 360) % 360, alt: alt / r};
    }
    // time-of-day environment from the sun's real altitude: night -> blue hour -> golden hour -> day.
    // Colours blend continuously; building shadows follow the sun's azimuth and lengthen as it sinks.
    updateEnv() { if (this.ready) this._env(); }
    // live weather (Open-Meteo "current" block): clouds dim the sun and soften shadows, fog and haze close in with low visibility. Codes: WMO 45/48 fog, 51-67 drizzle/rain, 71-77 snow, 80-82 showers, 95+ storm.
    setWeather(w) { this.wx = w; this.updateEnv(); }
    _wx() {
      const w = this.wx || {}, c = w.weather_code | 0, cl = (x, a, b) => Math.min(1, Math.max(0, (x - a) / (b - a)));
      const p = (w.precipitation || 0) + (w.showers || 0);
      const snow = (c >= 71 && c <= 77) || c === 85 || c === 86 || (w.snowfall || 0) > 0;
      const rain = !snow && ((c >= 51 && c <= 67) || (c >= 80 && c <= 82) || c >= 95 || p > 0);
      const storm = c >= 95, fog = c === 45 || c === 48;
      const cloud = Math.max((w.cloud_cover ?? (c >= 3 ? 90 : c * 30)) / 100, rain || snow ? .85 : 0);
      const vis = w.visibility ?? 20000, haze = Math.max(fog ? .9 : 0, 1 - cl(vis, 800, 15000));
      // strength follows the measured amount: drizzle (WMO 51-57) is a faint mist, 4 mm/h+ is heavy, storms are full
      const drizzle = c >= 51 && c <= 57;
      const inten = snow ? .2 + .8 * cl(w.snowfall || .2, 0, 2) : rain ? (storm ? 1 : Math.min(drizzle ? .25 : 1, .05 + cl(p, 0, 4))) : 0;
      return {rain, snow, storm, fog, cloud, haze, inten, wind: w.wind_speed_10m || 0, windDir: w.wind_direction_10m ?? 270};
    }
    _env() {
      const ml = this.ml, dark = this.dark, sun = Map_.sun(), A = sun.alt;
      const cl = (x, a, b) => Math.min(1, Math.max(0, (x - a) / (b - a)));
      const mix = (c1, c2, t) => '#' + [0, 2, 4].map(i => Math.round(parseInt(c1.substr(1 + i, 2), 16) * (1 - t) + parseInt(c2.substr(1 + i, 2), 16) * t).toString(16).padStart(2, '0')).join('');
      const tw = cl(A, -8, 0), gold = cl(A, 0, 6) * (1 - cl(A, 6, 22));   // twilight, golden hour
      // sun colour: deep orange at the horizon, warm gold, then near-white
      let sunC = mix('#ff8c4a', '#ffd2a1', cl(A, 0, 10)); sunC = mix(sunC, '#fffaf0', cl(A, 10, 35));
      const lit = A > -1;                                   // sun (or its glow) still lights the scene
      const nightC = '#9fb0d0', ambC = lit ? mix('#c9b8d8', '#ffffff', cl(A, 0, 20)) : nightC;
      const W = this._wx(), ov = W.cloud * W.cloud;         // overcast skies: diffuse light, faint shadows
      const gloom = W.storm ? .45 : (W.rain || W.snow ? .25 * W.inten : 0) + .1 * W.haze;   // heavy cloud darkens the whole scene
      const ambI = (dark ? .3 + .12 * tw : .32 + .25 * cl(A, -4, 25)) * (1 + .15 * ov) * (1 - gloom);
      const sunI = (lit ? .2 + .5 * cl(A, 0, 30) : .25) * (1 - .75 * ov);          // at night a faint moon light from the opposite side
      const az = lit ? sun.az : (sun.az + 180) % 360, polar = lit ? Math.min(85, 90 - Math.max(A, 4)) : 50;
      try {
        ml.setLights([{id: 'amb', type: 'ambient', properties: {color: ambC, intensity: ambI}},
          {id: 'sun', type: 'directional', properties: {direction: [az, polar], color: lit ? sunC : '#b8c4e0', intensity: sunI,
            'cast-shadows': !window.LITE && A > 1 && ov < .8, 'shadow-intensity': (.35 + .3 * cl(A, 2, 30)) * (1 - ov)}}]);
        // sky: deep blue at night, violet/orange at dusk/dawn, pale blue by day
        const fogDay = {color: '#e9eef5', high: '#a8c8f0', space: '#d8e6f7'}, fogNight = {color: '#1b1e24', high: '#0d1b33', space: '#05070c'};
        const dusk = {color: '#f1d2bd', high: '#c48fa8', space: '#5a4f7a'};
        const f = dark ? {color: mix(fogNight.color, '#3a2c3a', tw), high: mix(fogNight.high, '#3b3a6b', tw), space: fogNight.space}
          : A < 8 ? {color: mix(dusk.color, fogDay.color, cl(A, 0, 8)), high: mix(dusk.high, fogDay.high, cl(A, 0, 8)), space: mix(dusk.space, fogDay.space, cl(A, -4, 8))}
          : fogDay;
        // clouds turn the sky grey; fog/rain haze pulls the fog wall in close
        const grey = dark ? '#22252b' : W.storm ? '#7d838d' : '#b9bec6', g = Math.max(W.cloud * .8, W.haze);
        f.color = mix(f.color, grey, g); f.high = mix(f.high, dark ? '#16181d' : '#9aa1ab', g); f.space = mix(f.space, dark ? '#0b0c10' : '#a9b0ba', g * .8);
        const far = (dark ? 12 : 14) * (1 - W.haze) + .7 * W.haze;     // thick fog: you see a few hundred metres
        ml.setFog({range: [W.haze > .5 ? -.6 : 1, far], color: f.color, 'high-color': f.high, 'space-color': f.space,
          'horizon-blend': (dark ? .08 : .06 + .06 * gold) + .25 * W.haze, 'star-intensity': dark ? (.25 * (1 - tw) + .02) * (1 - W.cloud) : 0});
        if (ml.getLayer('hills')) ml.setPaintProperty('hills', 'hillshade-illumination-direction', Math.round(az) % 360);
      } catch (e) { console.warn('env', e); }
    }
    _realism() {
      const ml = this.ml, dark = this.dark, sun = Map_.sun(), C = Style.colours(dark);
      try {
        // hills are shaded, not raised: raised ground has to be drawn twice, and roads, decks and buildings never sat cleanly on it
        if (!ml.getSource('dem')) ml.addSource('dem', {type: 'raster-dem', tiles: [MAPS + 'map/hills/{z}/{x}/{y}'], tileSize: 512, minzoom: 5, maxzoom: 9, encoding: 'terrarium'});
        if (!ml.getLayer('hills') && this.kind !== 'satellite') ml.addLayer({id: 'hills', type: 'hillshade', source: 'dem', maxzoom: 15, paint: {
          'hillshade-exaggeration': dark ? .5 : .28, 'hillshade-illumination-direction': Math.round(sun.az) % 360,
          'hillshade-shadow-color': C.shade, 'hillshade-highlight-color': C.light, 'hillshade-accent-color': C.shade, 'hillshade-emissive-strength': 1}},
          'waterway');
        this._env();
        if (this.kind !== 'satellite') Style.buildings(ml, dark, this.firstSym);
      } catch (e) { console.warn('realism', e); }
    }
    // the vehicle you drive is drawn by Street3D, in the same frame as the camera moves
    setVehicle(name, colour) { this.veh = {name, colour}; Street3D.setVehicle(name, colour); }
    showVehicle(on) { this.vehOn = on; if (this.ready) this.ml.triggerRepaint(); }
    get vehOK() { return Street3D.hasVehicle(); }
    onStyle(f) { (this.styleHooks = this.styleHooks || []).push(f); if (this.ready) f(this.ml, this.ml.getStyle()); }
    restyle() { if (!this.ready) return; const st = this.ml.getStyle(); (this.styleHooks || []).forEach(f => f(this.ml, st)); }
    northUp() { this.ml.easeTo({bearing: 0, pitch: 0, padding: {top: 0, bottom: 0, left: 0, right: 0}, duration: 500}); }
  }

  window.L = {
    map: (id, o) => new Map_(id, o),
    tileLayer: () => ({addTo() { return this; }}),
    layerGroup: () => new Group(),
    polyline: (c, o) => new Line(c, o),
    circleMarker: (p, o) => new Circle(p, o),
    marker: (p, o) => new Marker(p, o),
    divIcon: o => o,
    canvas: () => null,
    latLngBounds: p => new Bounds(p),
  };
})();
