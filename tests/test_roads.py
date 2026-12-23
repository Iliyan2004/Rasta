"""Every road must be painted, near and far, by day and by night. Looks at the picture itself: points along each road are
projected onto the screen and the pixels there must have a road's colour. Two sources say where roads are: the map's own
data, and the ways our engine sends you along. Buildings, names and signs are hidden while it looks.

    python3 tests/test_roads.py [part/of] [--night]        needs: pip install playwright, Google Chrome, and the engine
                                                            running on port 8765 (python3 -c "import main; main.start(...)")
"""
import json, os, sys
from playwright.sync_api import sync_playwright

PLACES = [('Islamabad',33.7000,73.0560),('Rawalpindi',33.6000,73.0500),('Lahore',31.5497,74.3436),('Lahore walled',31.5830,74.3200),('Karachi Saddar',24.8607,67.0104),('Karachi Lyari',24.8730,66.9900),('Karachi Clifton',24.8138,67.0300),('Faisalabad',31.4181,73.0789),('Multan',30.1978,71.4711),('Peshawar',34.0100,71.5700),('Quetta',30.1900,67.0100),('Hyderabad',25.3900,68.3700),('Sialkot',32.4950,74.5300),('Gujranwala',32.1600,74.1900),('Sukkur',27.7050,68.8570),('Gwadar',25.1260,62.3250),('Gilgit',35.9200,74.3100),('Murree',33.9070,73.3940),('Skardu',35.2970,75.6330),('Hunza',36.3160,74.6500),('Bahawalpur',29.3950,71.6830),('Abbottabad',34.1500,73.2150),('M2 Kallar Kahar',32.7800,72.7100),('Muzaffarabad',34.3700,73.4700),('Mirpur',33.1480,73.7510),('Chitral',35.8510,71.7860),('Turbat',26.0020,63.0440),('Zhob',31.3410,69.4490),('Tharparkar Mithi',24.7360,69.7970),('village Sargodha',32.0500,72.7500),('Swat Mingora',34.7730,72.3600),('Larkana',27.5600,68.2100)]
ARGS = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"]
if os.environ.get("HTTPS_PROXY"): ARGS += ["--proxy-server=" + os.environ["HTTPS_PROXY"], "--proxy-bypass-list=127.0.0.1"]
ZOOMS = (11, 13, 14.4, 16, 18)          # not 14.6 to 15.2: there the colours are half way between the far and the near look
WAYS = """async ([la, lo]) => { const o = []; for (const [a, b] of [[.02, .015], [-.018, .02], [.012, -.022], [-.03, -.01]]) {
  const r = await API(`route?o=${la},${lo}&d=${la + a},${lo + b}&mode=drive&vehicle=car_petrol&alt=0&book=0`); if (r.coords) o.push(r.coords); (r.routes || []).forEach(x => o.push(x.coords)); } return o; }"""
LOOK = """async([la,lo,z,way])=>{const m=map.ml;m.jumpTo({center:[lo,la],zoom:z,pitch:0,bearing:0});
 const t0=performance.now();await new Promise(r=>{const f=()=>{if((m.areTilesLoaded()&&performance.now()-t0>1300)||performance.now()-t0>9000)r();else setTimeout(f,150)};f()});
 const g=m.painter.context.gl,W=g.drawingBufferWidth,H=g.drawingBufferHeight,px=new Uint8Array(W*H*4);
 await new Promise(r=>{m.once('render',()=>{g.readPixels(0,0,W,H,g.RGBA,g.UNSIGNED_BYTE,px);r()});m.triggerRepaint()});
 const C=Style.colours(map.dark),hx=h=>[1,3,5].map(i=>parseInt(h.slice(i,i+2),16)),R=['road','big','fast','surf','kerb','surfEdge','bigEdge','fastEdge','mark','concrete','sunk','path'].map(k=>hx(C[k])),N=['land','wood','park','sand','campus','water','waterline'].map(k=>hx(C[k]));
 const d=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1],a[2]-b[2]),near=(x,y)=>{let best=[1e9,1e9];for(let i=-2;i<=2;i++)for(let j=-2;j<=2;j++){const X=Math.round(x)+i,Y=H-1-Math.round(y)-j;if(X<0||Y<0||X>=W||Y>=H)continue;const k=(Y*W+X)*4,p=[px[k],px[k+1],px[k+2]];best[0]=Math.min(best[0],...R.map(c=>d(c,p)));}
   const k=((H-1-Math.round(y))*W+Math.round(x))*4;best[1]=Math.min(...N.map(c=>d(c,[px[k],px[k+1],px[k+2]])));return best};
 const out={};const test=(cls,coords)=>{for(let i=1;i<coords.length;i++){const a=m.project(coords[i-1]),b=m.project(coords[i]),L=Math.hypot(b.x-a.x,b.y-a.y);for(let s=0;s<L;s+=14){const x=a.x+(b.x-a.x)*s/L,y=a.y+(b.y-a.y)*s/L;if(x<4||y<4||x>W-4||y>H-4)continue;const [r]=near(x,y),o=out[cls]=out[cls]||[0,0,null];o[0]++;if(r>14){o[1]++;o[2]=o[2]||(()=>{const q=m.unproject([x,y]);return [q.lat.toFixed(5),q.lng.toFixed(5),r|0].join()})()}}}};
 const MIN={motorway:4,trunk:5,primary:7.5,trunk_link:7.5,motorway_link:7.5,secondary:9,tertiary:10.5,secondary_link:10.5,primary_link:10.5,street:12.2,street_limited:12.2,service:14,track:14,path:15,pedestrian:15},seen=new Set();
 for(const f of m.querySourceFeatures('composite',{sourceLayer:'road'})){const c=f.properties.class;if(!(MIN[c]<=z-.3)||f.geometry.type==='Point'||/Polygon/.test(f.geometry.type))continue;const G=f.geometry.type==='LineString'?[f.geometry.coordinates]:f.geometry.coordinates;for(const l of G){const k=l[0]+'|'+l[l.length-1];if(seen.has(k))continue;seen.add(k);test(c,l)}}
 for(const c of way)test('WAY',c.map(p=>[p[1],p[0]]));return {out,loaded:m.areTilesLoaded(),areas:Roads.areas.size}}"""


def main():
    part, of = map(int, next((a for a in sys.argv[1:] if "/" in a), "0/1").split("/")); dark = "--night" in sys.argv; total, bad = {}, []
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", args=ARGS); pg = b.new_page(viewport={"width": 390, "height": 844}); pg.goto("http://127.0.0.1:8765/?lite=1", timeout=90000)
        pg.wait_for_function("typeof map === 'object' && map.ready", timeout=60000)
        pg.evaluate("d => { S.dark = d; setDark(d); S.traffic = false; map.setLiveTraffic(false); }", dark); pg.wait_for_timeout(1500)
        pg.evaluate("() => map.ml.getStyle().layers.forEach(l => { if (l.type === 'symbol' || /^(bld|building|st-3d|lm-3d|hills)/.test(l.id) || l.source === 'mapbox-traffic') map.ml.setLayoutProperty(l.id, 'visibility', 'none'); })")
        for name, la, lo in PLACES[part::of]:
            way = pg.evaluate(WAYS, [la, lo])
            for z in ZOOMS:
                for a, c in ((0, 0),) if z < 16 else ((0, 0), (.006, .004)):
                    r = pg.evaluate(LOOK, [la + a, lo + c, z, way if z > 14.2 else []])
                    for kind, (n, miss, where) in r["out"].items():
                        t = total.setdefault(kind, [0, 0]); t[0] += n; t[1] += miss
                        if miss > max(3, .03 * n): bad.append(f"{name}, zoom {z}: {miss} of {n} points of '{kind}' not painted, for example {where}")
        b.close()
    print(json.dumps({"night": dark, "points": sum(t[0] for t in total.values()), "missing": sum(t[1] for t in total.values()), "by kind": total})); print("\n".join(bad) or "OK"); return bool(bad)


if __name__ == "__main__": sys.exit(main())
