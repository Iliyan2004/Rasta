// Rasta — "My car": pick your own car (make / model from the server's car database, any colour) once; navigation
// then always drives that car's 3D model in its exact colour. Stored in S.myCar and synced with the account.
'use strict';
const MyCar = (() => {
  // car paint names first (what people call their car), then every CSS named colour; the colour wheel covers the rest
  const PAINT = [['Pearl White', 'f4f4f0'], ['Super White', 'f7f7f7'], ['Silver', 'c0c3c7'], ['Metallic Silver', 'a9acb1'], ['Graphite Grey', '50545a'],
    ['Gunmetal', '3c4146'], ['Midnight Black', '111214'], ['Jet Black', '0a0a0a'], ['Crimson Red', 'b0121b'], ['Candy Red', 'd0161e'],
    ['Burgundy', '6d1a2a'], ['Maroon', '5e1219'], ['Navy Blue', '1b2a4a'], ['Royal Blue', '2350b8'], ['Sky Blue', '76a9d8'],
    ['Teal', '1f7a7a'], ['British Racing Green', '1d4030'], ['Olive', '5f6b3a'], ['Lime', '9bc53d'], ['Champagne', 'd8c8a8'],
    ['Beige', 'd6c7a5'], ['Bronze', '8a5a33'], ['Copper', 'a65a33'], ['Gold', 'c8a24a'], ['Sunset Orange', 'e1641e'],
    ['Yellow', 'f2c400'], ['Brown', '5a3d2b'], ['Purple', '5b2a86'], ['Pink', 'e48ab0'], ['Matte Grey', '6c6f73']];
  const CSS = 'aliceblue f0f8ff antiquewhite faebd7 aqua 00ffff aquamarine 7fffd4 azure f0ffff beige f5f5dc bisque ffe4c4 black 000000 blanchedalmond ffebcd blue 0000ff blueviolet 8a2be2 brown a52a2a burlywood deb887 cadetblue 5f9ea0 chartreuse 7fff00 chocolate d2691e coral ff7f50 cornflowerblue 6495ed cornsilk fff8dc crimson dc143c cyan 00ffff darkblue 00008b darkcyan 008b8b darkgoldenrod b8860b darkgray a9a9a9 darkgreen 006400 darkkhaki bdb76b darkmagenta 8b008b darkolivegreen 556b2f darkorange ff8c00 darkorchid 9932cc darkred 8b0000 darksalmon e9967a darkseagreen 8fbc8f darkslateblue 483d8b darkslategray 2f4f4f darkturquoise 00ced1 darkviolet 9400d3 deeppink ff1493 deepskyblue 00bfff dimgray 696969 dodgerblue 1e90ff firebrick b22222 floralwhite fffaf0 forestgreen 228b22 fuchsia ff00ff gainsboro dcdcdc ghostwhite f8f8ff gold ffd700 goldenrod daa520 gray 808080 green 008000 greenyellow adff2f honeydew f0fff0 hotpink ff69b4 indianred cd5c5c indigo 4b0082 ivory fffff0 khaki f0e68c lavender e6e6fa lavenderblush fff0f5 lawngreen 7cfc00 lemonchiffon fffacd lightblue add8e6 lightcoral f08080 lightcyan e0ffff lightgoldenrodyellow fafad2 lightgray d3d3d3 lightgreen 90ee90 lightpink ffb6c1 lightsalmon ffa07a lightseagreen 20b2aa lightskyblue 87cefa lightslategray 778899 lightsteelblue b0c4de lightyellow ffffe0 lime 00ff00 limegreen 32cd32 linen faf0e6 magenta ff00ff maroon 800000 mediumaquamarine 66cdaa mediumblue 0000cd mediumorchid ba55d3 mediumpurple 9370db mediumseagreen 3cb371 mediumslateblue 7b68ee mediumspringgreen 00fa9a mediumturquoise 48d1cc mediumvioletred c71585 midnightblue 191970 mintcream f5fffa mistyrose ffe4e1 moccasin ffe4b5 navajowhite ffdead navy 000080 oldlace fdf5e6 olive 808000 olivedrab 6b8e23 orange ffa500 orangered ff4500 orchid da70d6 palegoldenrod eee8aa palegreen 98fb98 paleturquoise afeeee palevioletred db7093 papayawhip ffefd5 peachpuff ffdab9 peru cd853f pink ffc0cb plum dda0dd powderblue b0e0e6 purple 800080 rebeccapurple 663399 red ff0000 rosybrown bc8f8f royalblue 4169e1 saddlebrown 8b4513 salmon fa8072 sandybrown f4a460 seagreen 2e8b57 seashell fff5ee sienna a0522d silver c0c0c0 skyblue 87ceeb slateblue 6a5acd slategray 708090 snow fffafa springgreen 00ff7f steelblue 4682b4 tan d2b48c teal 008080 thistle d8bfd8 tomato ff6347 turquoise 40e0d0 violet ee82ee wheat f5deb3 white ffffff whitesmoke f5f5f5 yellow ffff00 yellowgreen 9acd32'
    .split(' ').reduce((a, v, i, A) => (i % 2 ? a : a.concat([[A[i].replace(/([a-z])(blue|green|red|gray|white|yellow|pink|purple|cyan|brown|orange|violet|turquoise|salmon|khaki|orchid|goldenrod|seagreen|slateblue|slategray|aquamarine|springgreen|skyblue|steelblue|coral|magenta|chiffon|lace|rose|puff|whip|smoke|wood|almond|sand|blush|dew|silk|wheat)/g, '$1 $2').replace(/^./, c => c.toUpperCase()), A[i + 1]]])), []);
  const COLOURS = PAINT.concat(CSS.filter(c => !PAINT.some(p => p[1] === c[1])));
  const CARB = {sedan: 'Sedan', hatchback: 'Hatchback', mini: 'Small / kei car', suv: 'SUV / crossover', pickup: 'Pickup', van: 'Van / MPV', coupe: 'Coupe / sports'};
  const BIKEB = {standard: 'Standard (e.g. CD 70, CG 125)', sport: 'Sport', scooter: 'Scooter', cruiser: 'Cruiser'};
  const BODY = Object.assign({}, CARB, BIKEB);
  let makes = {}, models = [], kind = 'car';

  const F = (id, label, hint, list) => `<label class="row set plain"><span class="t" style="flex:0 0 70px">${label}</span><input id="${id}" ${list ? `list="${list}"` : ''} placeholder="${hint}" autocomplete="off"></label>`;
  panel('carPanel', 'My car', `<div class="seg" id="carKind"><button data-k="car">Car</button><button data-k="bike">Motorcycle</button></div>
    <div class="group">${F('carMake', 'Make', 'Toyota', 'carMakes')}${F('carModel', 'Model', 'Corolla', 'carModels')}<label class="row set plain"><span class="t">Shape</span><select id="carBody"></select></label></div><datalist id="carMakes"></datalist><datalist id="carModels"></datalist>
    <h3>Colour</h3><div class="group"><label class="row set plain"><span class="carsw" id="carPrevSw"></span><span class="t" id="carPrevSub"></span><input type="color" id="carHex" value="#1a73e8" aria-label="Any other colour"></label>
      <label class="row set plain"><input id="carColQ" style="text-align:left" placeholder="Search colours: pearl, maroon…" autocomplete="off"></label><div class="carcols" id="carCols"></div></div>
    <div class="group"><label class="row set plain"><span class="t">Show my car while driving</span><input type="checkbox" id="carOn" checked></label></div>
    <button class="btn primary wide" id="carSave">Save</button><button class="btn wide" id="carDel" style="margin-top:8px;color:var(--red)">Remove my car</button>`).hidden = true;
  const sel = {hex: '1a73e8', name: 'Royal Blue'};
  const paintCols = q => { q = (q || '').trim().toLowerCase();
    $('carCols').innerHTML = COLOURS.filter(c => !q || c[0].toLowerCase().includes(q)).slice(0, q ? 80 : 30)
      .map(([n, h]) => `<button class="csw${h === sel.hex ? ' on' : ''}" data-h="${h}" data-n="${esc(n)}" title="${esc(n)}" style="background:#${h}"></button>`).join('') || '<div class="sub">No named colour; use the colour wheel below</div>'; };
  const preview = () => { $('carPrevSw').style.background = '#' + sel.hex; $('carHex').value = '#' + sel.hex;
    $('carPrevSub').textContent = sel.name;
    $('carCols').querySelectorAll('.csw').forEach(b => b.classList.toggle('on', b.dataset.h === sel.hex)); };
  function setKind(k) { kind = k; $('carKind').querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    const B = k === 'bike' ? BIKEB : CARB, cur = $('carBody').value;
    $('carBody').innerHTML = Object.entries(B).map(([v, t]) => `<option value="${v}">${t}</option>`).join(''); $('carBody').value = B[cur] ? cur : Object.keys(B)[0];
    $('carMake').placeholder = k === 'bike' ? 'Honda' : 'Toyota'; $('carModel').placeholder = k === 'bike' ? 'CD 70' : 'Corolla'; loadMakes(); }
  async function loadMakes() { const k = kind; if (!makes[k]) { try { makes[k] = (await (await fetch('/api/cars/makes?kind=' + k)).json()).makes || []; } catch { makes[k] = []; } }
    if (k === kind) $('carMakes').innerHTML = makes[k].map(m => `<option value="${esc(m)}">`).join(''); }
  async function loadModels() { const mk = $('carMake').value.trim(); models = []; $('carModels').innerHTML = ''; if (!mk) return;
    try { models = (await (await fetch(`/api/cars/models?kind=${kind}&make=` + encodeURIComponent(mk))).json()).models || []; } catch { }
    $('carModels').innerHTML = models.map(([n]) => `<option value="${esc(n)}">`).join(''); }
  function open() {
    const c = S.myCar || {}; setKind(c.kind || 'car'); $('carMake').value = c.make || ''; $('carModel').value = c.model || ''; $('carBody').value = c.body || $('carBody').value;
    sel.hex = c.hex || '1a73e8'; sel.name = c.colour || 'Royal Blue'; $('carOn').checked = c.on !== false; $('carDel').hidden = !S.myCar;
    closePanels(); $('carPanel').hidden = false; paintCols(''); preview(); if (c.make) loadModels(); }
  $('carMake').addEventListener('change', loadModels); $('carMake').addEventListener('input', () => { if ((makes[kind] || []).includes($('carMake').value)) loadModels(); preview(); });
  $('carKind').onclick = e => { const b = e.target.closest('button'); if (!b || b.dataset.k === kind) return; setKind(b.dataset.k); $('carMake').value = $('carModel').value = ''; models = []; preview(); };
  $('carModel').addEventListener('input', () => { const m = models.find(x => x[0].toLowerCase() === $('carModel').value.trim().toLowerCase()); if (m) $('carBody').value = m[1]; preview(); });
  $('carBody').onchange = preview;
  $('carColQ').oninput = () => paintCols($('carColQ').value);
  $('carCols').onclick = e => { const b = e.target.closest('.csw'); if (!b) return; sel.hex = b.dataset.h; sel.name = b.dataset.n; preview(); };
  $('carHex').oninput = () => { sel.hex = $('carHex').value.slice(1).toLowerCase(); const n = COLOURS.find(c => c[1] === sel.hex); sel.name = n ? n[0] : '#' + sel.hex.toUpperCase(); preview(); };
  $('carSave').onclick = () => {
    const make = $('carMake').value.trim(), model = $('carModel').value.trim();
    if (!make || !model) return toast('Choose a make and a model');
    S.myCar = {kind, make, model, body: $('carBody').value, hex: sel.hex, colour: sel.name, on: $('carOn').checked}; saveS();
    $('carPanel').hidden = true; toast(`${make} ${model} is now your car on the map`);
    if (Nav.active) map.setVehicle(vehModel(), vehColour(vehModel()));
  };
  $('carDel').onclick = () => { S.myCar = null; saveS(); $('carPanel').hidden = true; toast('Car removed'); if (Nav.active) map.setVehicle(vehModel(), vehColour(vehModel())); };
  return {open, BODY};
})();
