// The map itself: our own drawing of Pakistan (streets, water, green, buildings, names), by day and by night. Its data is in the app
// (tools/basemap.py, tools/buildings.py), so it needs no internet.
// Few layers and few colours on purpose. What helps you drive stands out: the route is the only cobalt thing on the map, amber and
// red only ever mean trouble, and a landmark is worth more than a hundred shop names.
'use strict';
const Style = (() => {
  const DAY = {land: '#f1f3f8', wood: '#d9eadb', park: '#c9e7cd', sand: '#f4eedd', ice: '#e3f2f8', campus: '#e9ebf6', water: '#9ad6e4', waterline: '#7cc6d8', building: '#e2e4ec', wall: '#f3f1ee', kerb: '#c5ccdc', path: '#c5ccdc', road: '#ffffff',
    big: '#ffe3ac', bigEdge: '#e8b655', fast: '#ffc766', fastEdge: '#d9942a', rail: '#b3bacb', border: '#8b93ab', text: '#2a3350', soft: '#66708f', halo: '#ffffff', waterText: '#2a7f95', greenText: '#3b7a4c',
    surf: '#a9b4cc', surfEdge: '#ffffff', mark: '#ffffff', concrete: '#dde1ea', sunk: '#8b96b0', route: '#2b50ff', routeEdge: '#ffffff', other: '#93a4d8', up: '#6a2bff', down: '#0a9c93', shade: '#5b6687', light: '#ffffff'};
  const NIGHT = {land: '#0d1323', wood: '#0f1d25', park: '#11272a', sand: '#151a29', ice: '#1c2c44', campus: '#111930', water: '#0b2f45', waterline: '#13415c', building: '#141c33', wall: '#18213c', kerb: '#0a0f1c', path: '#27314f', road: '#33406a',
    big: '#4a4a57', bigEdge: '#0a0f1c', fast: '#75603a', fastEdge: '#0a0f1c', rail: '#36415f', border: '#5d6990', text: '#d5def6', soft: '#8f9cc2', halo: '#0d1323', waterText: '#5fb4cb', greenText: '#6fb588',
    surf: '#3b4873', surfEdge: '#0a0f1c', mark: '#a9b5dc', concrete: '#5a6794', sunk: '#262f50', route: '#6f8cff', routeEdge: '#0d1323', other: '#46568f', up: '#a484ff', down: '#2cc9bd', shade: '#02040a', light: '#33406b'};
  const colours = dark => dark ? NIGHT : DAY;
  const JAM = {moderate: '#ffab1a', heavy: '#ef3e42', severe: '#8c1230'};

  // metres -> pixels at the middle of Pakistan; min = pixels it never gets thinner than when you look from far away
  const PXM = z => 2 ** z * 512 / (40075016 * Math.cos(31 * Math.PI / 180));
  // a road's colour turns into the asphalt of our own roads (roads.js) as you come near
  const tar = (c, asphalt) => ['interpolate', ['linear'], ['zoom'], 14.6, c, 15.2, asphalt];
  const wide = (m, far, z0 = 6) => ['interpolate', ['exponential', 1.7], ['zoom'], z0, far * .35, 11, far, 14, Math.max(far * 1.7, m * PXM(14)), 15.5, Math.max(far * 2, m * PXM(15.5)), 22, m * PXM(22)];
  const CLASSES = [          // id, road classes, carriageway in metres, pixels from afar, from zoom, colour, edge colour
    ['path', ['path', 'pedestrian'], 2, 1, 15, 'path', null],
    ['service', ['service', 'track'], 4, .8, 14, 'road', 'kerb'],
    ['street', ['street', 'street_limited'], 6, .9, 12.2, 'road', 'kerb'],
    ['tertiary', ['tertiary', 'secondary_link', 'primary_link'], 7, 1.5, 10.5, 'road', 'kerb'],
    ['secondary', ['secondary'], 7.5, 1.9, 9, 'road', 'kerb'],
    ['primary', ['primary', 'trunk_link', 'motorway_link'], 8, 2.3, 7.5, 'road', 'kerb'],
    ['trunk', ['trunk'], 9, 2.7, 5, 'big', 'bigEdge'],
    ['motorway', ['motorway'], 11, 3, 4, 'fast', 'fastEdge']];
  const EN = ['coalesce', ['get', 'name_en'], ['get', 'name']];
  // the English name with the Urdu one under it, where the map knows both
  const BOTH = ['case', ['all', ['has', 'name'], ['has', 'name_en'], ['!=', ['get', 'name'], ['get', 'name_en']]], ['format', ['get', 'name_en'], {}, '\n', {}, ['get', 'name'], {'font-scale': .78}], ['format', EN, {}]];
  const FONT = ['Medium'], BOLD = ['Bold'];                   // only the weight: letters are drawn with the iPhone's own font (localFontFamily)
  function build(dark) {
    const C = colours(dark), L = [], src = 'composite';
    const add = (id, type, layer, rest) => L.push(Object.assign({id, type, source: src, 'source-layer': layer}, rest));
    const fade = (a, b, from, to) => ['interpolate', ['linear'], ['zoom'], a, from, b, to];
    L.push({id: 'land', type: 'background', paint: {'background-color': C.land}});
    add('green', 'fill', 'landuse', {minzoom: 5, filter: ['match', ['get', 'class'], ['wood', 'park', 'grass', 'pitch', 'cemetery', 'scrub'], true, false],
      paint: {'fill-color': ['match', ['get', 'class'], ['park', 'pitch', 'grass'], C.park, C.wood], 'fill-opacity': fade(5, 11, .5, 1)}});
    add('campus', 'fill', 'landuse', {minzoom: 12, filter: ['match', ['get', 'class'], ['school', 'hospital', 'airport', 'commercial_area'], true, false], paint: {'fill-color': C.campus}});
    add('ice', 'fill', 'landuse', {minzoom: 5, filter: ['==', ['get', 'class'], 'ice'], paint: {'fill-color': C.ice}});
    add('sand', 'fill', 'landuse', {minzoom: 8, filter: ['==', ['get', 'class'], 'sand'], paint: {'fill-color': C.sand}});
    add('waterway', 'line', 'waterway', {minzoom: 7, layout: {'line-cap': 'round', 'line-join': 'round'}, paint: {'line-color': C.waterline, 'line-width': ['interpolate', ['exponential', 1.4], ['zoom'], 8, ['match', ['get', 'class'], 'river', 1, .3], 18, ['match', ['get', 'class'], 'river', 14, 5]]}});
    add('water', 'fill', 'water', {paint: {'fill-color': C.water}});
    add('runway', 'line', 'aeroway', {minzoom: 10, paint: {'line-color': C.kerb, 'line-width': ['interpolate', ['exponential', 1.7], ['zoom'], 10, 1, 18, ['match', ['get', 'type'], 'runway', 90, 26]]}});
    add('rail', 'line', 'road', {minzoom: 9, filter: ['==', ['get', 'class'], 'major_rail'], paint: {'line-color': C.rail, 'line-width': ['interpolate', ['linear'], ['zoom'], 9, .6, 16, 2.4]}});
    add('ferry', 'line', 'road', {minzoom: 9, filter: ['==', ['get', 'class'], 'ferry'], paint: {'line-color': C.waterline, 'line-dasharray': [3, 3]}});
    // edges first, then surfaces, so that junctions read as one piece; bridges of the base map sit on top
    const flat = {'line-cap': 'round', 'line-join': 'round'};
    for (const [part, structure] of [['road', ['none', 'ford', 'tunnel']], ['bridge', ['bridge']]]) {
      for (const [id, cls, m, far, z, , edge] of CLASSES) if (edge)
        add(`${part}-${id}-case`, 'line', 'road', {maxzoom: part === 'road' ? 16.5 : 24, minzoom: Math.max(z, part === 'bridge' ? 12 : 9), filter: ['all', ['match', ['get', 'class'], cls, true, false], ['match', ['coalesce', ['get', 'structure'], 'none'], structure, true, false]], layout: Object.assign({}, flat, part === 'bridge' && {'line-cap': 'butt'}),
          paint: {'line-color': tar(C[edge], C.surfEdge), 'line-width': wide(m + 1.6, far + 1.3), 'line-opacity': 1}});
      for (const [id, cls, m, far, z, col] of CLASSES)
        add(`${part}-${id}`, 'line', 'road', {minzoom: part === 'bridge' ? Math.max(z, 12) : z, filter: ['all', ['match', ['get', 'class'], cls, true, false], ['match', ['coalesce', ['get', 'structure'], 'none'], structure, true, false]], layout: flat,
          paint: {'line-color': id === 'path' ? C[col] : tar(C[col], C.surf), 'line-width': wide(m, far), 'line-opacity': 1}});
    }
    // live traffic: only where it is slow. A free road needs no paint
    L.push({id: 'traffic', type: 'line', source: 'mapbox-traffic', 'source-layer': 'traffic', minzoom: 8, maxzoom: 17, filter: ['match', ['get', 'congestion'], Object.keys(JAM), true, false], layout: {'line-cap': 'round', 'line-join': 'round', visibility: 'none'},
      paint: {'line-color': ['match', ['get', 'congestion'], ...Object.entries(JAM).flat(), JAM.moderate], 'line-width': ['interpolate', ['exponential', 1.5], ['zoom'], 8, 1.2, 14, 3, 17, 7], 'line-offset': ['interpolate', ['exponential', 1.5], ['zoom'], 12, -1, 14, -2.2, 17, -7]}});
    add('border', 'line', 'admin', {filter: ['==', ['get', 'admin_level'], 0], paint: {'line-color': C.border, 'line-width': ['interpolate', ['linear'], ['zoom'], 3, .8, 10, 2.2], 'line-dasharray': ['case', ['==', ['get', 'disputed'], 'true'], ['literal', [2, 2]], ['literal', [1, 0]]]}});
    add('province', 'line', 'admin', {minzoom: 4, filter: ['==', ['get', 'admin_level'], 1], paint: {'line-color': C.border, 'line-opacity': .45, 'line-width': .8, 'line-dasharray': [4, 3]}});

    // ---- names
    const sym = (id, layer, minzoom, filter, layout, colour, extra = {}) => add(id, 'symbol', layer, Object.assign({minzoom, filter, layout: Object.assign({'text-field': EN, 'text-font': FONT, 'text-size': 13, 'text-max-width': 8}, layout),
      paint: {'text-color': C[colour], 'text-halo-color': C.halo, 'text-halo-width': 1.4, 'text-halo-blur': .3}}, extra));
    sym('road-label', 'road', 12, ['match', ['get', 'class'], ['motorway', 'trunk', 'primary', 'secondary', 'tertiary', 'street'], true, false], {'symbol-placement': 'line', 'symbol-spacing': 380, 'text-letter-spacing': .01, 'text-pitch-alignment': 'viewport', 'text-rotation-alignment': 'map',
      'text-size': ['interpolate', ['linear'], ['zoom'], 12, ['match', ['get', 'class'], ['street', 'tertiary'], 10, 11], 18, ['match', ['get', 'class'], ['street', 'tertiary'], 14, 17]]}, 'text');
    sym('water-label', 'natural_label', 6, ['==', ['get', 'class'], 'water'], {'text-letter-spacing': .04, 'text-size': 12.5}, 'waterText');
    sym('peak-label', 'natural_label', 9, ['==', ['get', 'class'], 'mountain'], {'text-field': ['case', ['has', 'elevation_m'], ['format', '▲ ', {}, EN, {}, '\n', {}, ['concat', ['to-string', ['get', 'elevation_m']], ' m'], {'font-scale': .8}], ['format', EN, {}]], 'text-size': 12}, 'soft');
    sym('poi-label', 'poi_label', 14, ['<=', ['get', 'rank'], ['step', ['zoom'], 1, 15, 2, 16, 3, 17, 4, 18, 5]], {'icon-image': ['concat', 'poi-', ['get', 'sym']], 'icon-size': ['interpolate', ['linear'], ['zoom'], 14, .8, 18, 1.1], 'text-anchor': 'top', 'text-offset': [0, 1.05], 'text-size': 12, 'text-optional': true, 'symbol-sort-key': ['get', 'rank']}, 'soft');
    sym('airport-label', 'airport_label', 9, ['has', 'name_en'], {'icon-image': 'poi-airport', 'text-anchor': 'top', 'text-offset': [0, 1.05], 'text-size': 12}, 'soft');
    const place = (id, z0, z1, types, size, font, colour, field = EN) => { sym(id, 'place_label', z0, ['match', ['get', 'type'], types, true, false], {'text-field': field, 'text-size': size, 'text-font': font, 'text-padding': 6, 'symbol-sort-key': ['get', 'symbolrank']}, colour, {maxzoom: z1}); };
    place('area-label', 11, 16, ['suburb', 'neighbourhood', 'quarter'], ['interpolate', ['linear'], ['zoom'], 11, 11, 15, 15], FONT, 'soft');
    place('village-label', 9.5, 16, ['village', 'hamlet'], ['interpolate', ['linear'], ['zoom'], 9.5, 11, 14, 15], FONT, 'soft');
    place('town-label', 6.5, 15, ['town'], ['interpolate', ['linear'], ['zoom'], 7, 11.5, 13, 19], BOLD, 'text', BOTH);
    place('city-label', 3, 14, ['city'], ['interpolate', ['linear'], ['zoom'], 4, ['interpolate', ['linear'], ['get', 'symbolrank'], 6, 14, 14, 11], 11, ['interpolate', ['linear'], ['get', 'symbolrank'], 6, 27, 14, 20]], BOLD, 'text', BOTH);
    sym('country-label', 'place_label', 2, ['==', ['get', 'type'], 'country'], {'text-size': 15, 'text-letter-spacing': .12, 'text-transform': 'uppercase', 'text-font': BOLD}, 'soft', {maxzoom: 6});
    const own = {background: 'background', fill: 'fill', line: 'line'}; for (const l of L) if (own[l.type]) l.paint[own[l.type] + '-emissive-strength'] = 1;      // flat things keep their exact colours; the sun lights only what stands up
    const mine = kind => [`${location.origin}/api/map/${kind}`];
    return {version: 8, name: dark ? 'night' : 'day', glyphs: '/none/{fontstack}/{range}', layers: L, sources: {
      composite: {type: 'vector', tiles: mine('streets/{z}/{x}/{y}'), minzoom: 3, maxzoom: 14, attribution: '© OpenStreetMap, Overture Maps, Foursquare'},
      houses: {type: 'vector', tiles: mine('houses/{x}/{y}'), minzoom: 15, maxzoom: 15},
      // live traffic is the one thing here that needs internet. Its squares are asked for one by one, so that they appear as soon as there is a connection
      'mapbox-traffic': {type: 'vector', tiles: ['mapbox://tiles/mapbox.mapbox-traffic-v1/{z}/{x}/{y}.vector.pbf'], minzoom: 6, maxzoom: 16}}};
  }

  // ---- buildings in 3D. Where the map knows no height it is guessed from the number of the building, never higher than three floors.
  // While you drive none is higher than two floors, so that nothing stands between you and the road you are about to take.
  const guess = ['+', 3.6, ['*', 3.1, ['%', ['id'], 3]]];
  const tall = ['case', ['>', ['to-number', ['get', 'height'], 0], 6], ['to-number', ['get', 'height']], guess];
  const near = {drive: false, gone: []};
  const off = ['boolean', ['feature-state', 'off'], false];                      // stands on a road (roads.js finds out): not drawn
  const height = () => ['case', off, 0, near.drive ? ['min', 6, tall] : tall];
  const shown = () => ['all', ...near.gone.map(([la, lo, r]) => ['>', ['distance', {type: 'Point', coordinates: [lo, la]}], r])];
  function buildings(ml, dark, before) {
    const C = colours(dark); if (ml.getLayer('bld') || !ml.getSource('houses')) return;
    ml.addLayer({id: 'bld', type: 'fill-extrusion', source: 'houses', 'source-layer': 'building', minzoom: 15, filter: shown(), paint: {
      'fill-extrusion-color': ['case', off, 'rgba(0,0,0,0)', ['interpolate', ['linear'], tall, 3, C.wall, 40, dark ? '#26335c' : '#dcdff0']], 'fill-extrusion-height': height(), 
      'fill-extrusion-opacity': ['interpolate', ['linear'], ['zoom'], 15, 0, 15.6, dark ? .92 : .95], 'fill-extrusion-vertical-gradient': true, 'fill-extrusion-emissive-strength': dark ? .35 : .7, 'fill-extrusion-cutoff-fade-range': .25}}, before);
    if (near.drive) { near.drive = false; setDrive(ml, true); }                // the theme changed on the way
  }
  function setDrive(ml, on) { if (on === near.drive) return; near.drive = on; if (ml.getLayer('bld')) ml.setPaintProperty('bld', 'fill-extrusion-height', height());
    for (const id of ['road-path', 'bridge-path']) if (ml.getLayer(id)) ml.setLayoutProperty(id, 'visibility', on ? 'none' : 'visible'); }       // footpaths only confuse a driver
  function setGone(ml, gone) { if (JSON.stringify(gone) === JSON.stringify(near.gone)) return; near.gone = gone; if (ml.getLayer('bld')) ml.setFilter('bld', shown()); }
  return {build, colours, buildings, setDrive, setGone, JAM, PXM};
})();
