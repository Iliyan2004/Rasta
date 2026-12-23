"""The map under everything (land, water, green, streets, names, places) -> data/map.db: vector tiles for zoom 3 to 14, so that the whole
country can be drawn without internet. The layers have the names style.js uses.

  python3 tools/basemap.py            needs tools/source/ (see fetch_data.py), data/places.db and the program tippecanoe (brew install tippecanoe; the one in Ubuntu 24.04 loses most features)
"""
import json, os, re, sqlite3, subprocess, sys, time
import shapely

HERE = os.path.dirname(os.path.abspath(__file__)); SRC = os.path.join(HERE, "source"); D = os.path.join(HERE, "..", "data")
sys.path[:0] = [HERE, os.path.join(HERE, "..", "engine")]
from names import UR, translit

ROAD = {"motorway": ("motorway", 4), "motorway_link": ("motorway_link", 9), "trunk": ("trunk", 5), "trunk_link": ("motorway_link", 10), "primary": ("primary", 7), "primary_link": ("primary_link", 11), "secondary": ("secondary", 9), "secondary_link": ("secondary_link", 11),
        "tertiary": ("tertiary", 10), "tertiary_link": ("tertiary", 12), "residential": ("street", 12), "unclassified": ("street", 12), "living_street": ("street", 12), "road": ("street", 12), "service": ("service", 14), "track": ("track", 14), "busway": ("service", 13),
        "footway": ("path", 14), "path": ("path", 14), "steps": ("path", 14), "cycleway": ("path", 14), "bridleway": ("path", 14), "pedestrian": ("pedestrian", 14)}
GREEN = {("natural", "wood"): "wood", ("landuse", "forest"): "wood", ("natural", "scrub"): "scrub", ("natural", "grassland"): "grass", ("landuse", "grass"): "grass", ("landuse", "meadow"): "grass", ("landuse", "orchard"): "wood", ("leisure", "park"): "park", ("leisure", "garden"): "park",
         ("leisure", "nature_reserve"): "park", ("boundary", "national_park"): "park", ("leisure", "golf_course"): "park", ("leisure", "pitch"): "pitch", ("leisure", "stadium"): "pitch", ("landuse", "recreation_ground"): "pitch", ("landuse", "cemetery"): "cemetery", ("amenity", "grave_yard"): "cemetery",
         ("natural", "sand"): "sand", ("natural", "beach"): "sand", ("amenity", "school"): "school", ("amenity", "college"): "school", ("amenity", "university"): "school", ("amenity", "hospital"): "hospital", ("aeroway", "aerodrome"): "airport", ("landuse", "commercial"): "commercial_area",
         ("landuse", "retail"): "commercial_area", ("natural", "glacier"): "ice"}
RIVER = {"river": 7, "canal": 10, "stream": 12, "drain": 13, "ditch": 14}
R6 = lambda c: [[round(x, 6), round(y, 6)] for x, y in c]


def named(t):
    n, en = t.get("name", ""), t.get("name:en", "")
    if not en: en = translit(n) if UR.search(n) else n
    ur = t.get("name:ur") or (n if UR.search(n) else ""); out = {}
    if en: out["name_en"] = en
    if ur and en: out["name"] = ur
    return out


class Out:
    def __init__(self, path): self.fh = open(path, "w", encoding="utf-8"); self.n = {}
    def add(self, layer, geo, z, z1=None, **p):
        self.n[layer] = self.n.get(layer, 0) + 1; tc = {"layer": layer, "minzoom": z}
        if z1: tc["maxzoom"] = z1
        self.fh.write(json.dumps({"type": "Feature", "tippecanoe": tc, "properties": p, "geometry": geo}, ensure_ascii=False, separators=(",", ":")) + "\n")
    def shape(self, layer, g, z, **p):
        if not g.is_empty: self.add(layer, json.loads(shapely.to_geojson(shapely.set_precision(g, 1e-6))), z, **p)


def streets_and_land(out):
    import osmium
    F = osmium.filter; keys = ("highway", "railway", "waterway", "natural", "landuse", "leisure", "aeroway", "amenity", "boundary", "water", "route", "place")
    fp = osmium.FileProcessor(os.path.join(SRC, "pakistan.osm.pbf")).with_locations().with_areas().with_filter(F.KeyFilter(*keys)); wkb = osmium.geom.WKBFactory()
    for o in fp:
        if o.is_way():
            t = o.tags; hw = t.get("highway")
            if hw in ROAD and t.get("area") != "yes":
                c = [[round(n.lon, 6), round(n.lat, 6)] for n in o.nodes if n.location.valid()]
                if len(c) < 2: continue
                cl, z = ROAD[hw]; p = {"class": cl}; n = named(dict(t)); st = "bridge" if t.get("bridge", "no") != "no" else "tunnel" if t.get("tunnel", "no") not in ("no", "culvert") else "ford" if t.get("ford") == "yes" else None
                if not n and t.get("ref") and cl in ("motorway", "trunk", "primary"): n = {"name_en": t["ref"]}
                if st: p["structure"] = st
                if cl != "path" and "name_en" in n: p["name_en"] = n["name_en"]
                out.add("road", {"type": "LineString", "coordinates": c}, z, **p)
            elif t.get("railway") in ("rail", "light_rail", "subway", "narrow_gauge") or t.get("route") == "ferry" or t.get("waterway") in RIVER or t.get("aeroway") in ("runway", "taxiway"):
                c = [[round(n.lon, 6), round(n.lat, 6)] for n in o.nodes if n.location.valid()]
                if len(c) < 2: continue
                line = {"type": "LineString", "coordinates": c}
                if t.get("waterway") in RIVER:
                    if t.get("tunnel", "no") == "no": out.add("waterway", line, RIVER[t["waterway"]], **{"class": t["waterway"]})
                elif t.get("aeroway"): out.add("aeroway", line, 10, type=t["aeroway"])
                elif t.get("tunnel") != "yes": out.add("road", line, 9 if t.get("railway") != "narrow_gauge" else 11, **{"class": "major_rail" if t.get("railway") else "ferry"})
        elif o.is_area():
            t = o.tags; wet = t.get("natural") == "water" or t.get("waterway") == "riverbank" or t.get("landuse") in ("reservoir", "basin"); cl = None if wet else next((GREEN[k, t[k]] for k in ("leisure", "natural", "landuse", "amenity", "aeroway", "boundary") if (k, t.get(k)) in GREEN), None)
            if not wet and not cl: continue
            try: g = shapely.make_valid(shapely.from_wkb(bytes.fromhex(wkb.create_multipolygon(o))))
            except Exception: continue
            g = shapely.multipolygons([x for x in shapely.get_parts(g) if x.geom_type == "Polygon"] or []) if g.geom_type != "Polygon" else g
            if g.is_empty: continue
            km2 = g.area * 1e4; z = 5 if km2 > 60 else 8 if km2 > 3 else 10 if km2 > .3 else 12 if km2 > .02 else 14
            out.shape("water" if wet else "landuse", g, z, **({} if wet else {"class": cl}))
            if wet and km2 > .15 and named(dict(t)): p = g.representative_point(); out.add("natural_label", {"type": "Point", "coordinates": [p.x, p.y]}, 7 if km2 > 60 else 10 if km2 > 3 else 12, **{"class": "water"}, **named(dict(t)))
        elif o.is_node() and o.tags.get("natural") in ("peak", "volcano", "saddle") and named(dict(o.tags)):
            t = dict(o.tags); h = re.match(r"\d+", t.get("ele", "")); h = int(h[0]) if h else 0; out.add("natural_label", {"type": "Point", "coordinates": [o.lon, o.lat]}, 9 if h > 7000 else 10 if h > 5500 else 11, **{"class": "mountain"}, **({"elevation_m": h} if h else {}), **named(t))


def around(out):
    """The sea, the borders and the names of the neighbours."""
    from fetch_data import overture
    f = os.path.join(SRC, "around.json")
    if not os.path.exists(f):
        sea = [shapely.from_wkb(t["geometry"]) for t in overture("base", "water", ["subtype", "geometry"]).to_pylist() if t["subtype"] == "ocean"]
        lines = [(t["subtype"], bool(t["is_disputed"]), t["country"], shapely.from_wkb(t["geometry"])) for t in overture("divisions", "division_boundary", ["subtype", "is_disputed", "is_land", "country", "geometry"]).to_pylist() if t["subtype"] in ("country", "region") and t["is_land"]]
        with open(f, "w") as fh: json.dump({"sea": [shapely.to_wkt(g) for g in sea if g.geom_type.endswith("Polygon")], "lines": [(a, b, c, shapely.to_wkt(g)) for a, b, c, g in lines]}, fh)
    with open(f) as fh: A = json.load(fh)
    box = shapely.box(58, 21, 80, 40)
    for g in A["sea"]: out.shape("water", shapely.from_wkt(g).intersection(box), 3)
    with open(os.path.join(SRC, "pakistan.wkb"), "rb") as fh: land = shapely.from_wkb(fh.read())
    own, near = land.boundary, land.boundary.buffer(.03)
    # the border as Pakistan draws it, with Azad Kashmir and Gilgit-Baltistan; where another country claims the land beyond it, it is dashed
    claimed = shapely.box(73.6, 32.75, 78, 35.6)
    sea = shapely.union_all([shapely.from_wkt(g) for g in A["sea"]]).buffer(.02) if A["sea"] else shapely.Polygon()
    for g, dis in ((own.intersection(claimed), "true"), (own.difference(claimed).difference(sea), "false")): out.shape("admin", g, 3, admin_level=0, disputed=dis)
    for kind, dis, country, g in A["lines"]:
        g = shapely.from_wkt(g).intersection(box)
        if kind == "country": out.shape("admin", g.difference(near).difference(land), 3, admin_level=0, disputed="true" if dis else "false")
        elif country == "PK": out.shape("admin", g.difference(near), 4, admin_level=1)
    for n, lo, la in (("Afghanistan", 66.2, 34.2), ("India", 76.2, 28.6), ("Iran", 59.6, 29.6), ("China", 77.6, 38.2), ("Pakistan", 69.4, 29.2)): out.add("place_label", {"type": "Point", "coordinates": [lo, la]}, 3, 6, type="country", name_en=n)


# what a place is -> our symbols (icons.js)
SYMBOL = [("fuel", "fuel"), ("ev", "ev"), ("hospital", "hospital"), ("pharmacy", "pharmacy"), ("mosque", "mosque"), ("atm", "atm"), ("hotel", "hotel"), ("school", "school"), ("police", "police"), ("cafe", "cafe"), ("restaurant", "restaurant"), ("parking", "parking"), ("park", "park"), ("market", "shop"), ("metro", "transit"), ("bus_stop", "transit")]
WORDS = [("restaurant|eatery|pizz|burger|food|bbq|kebab|grill|diner", "restaurant"), ("cafe|coffee|tea house|bakery|ice cream|dessert|juice", "cafe"), ("pharmac|drug", "pharmacy"), ("hospital|clinic|doctor|dentist|medical|health", "hospital"), ("bank|atm|financ|money", "atm"), ("hotel|lodging|guest house|hostel", "hotel"),
         ("school|college|university|education|learning|academy|library", "school"), ("mosque|muslim", "mosque"), ("park|garden|playground|stadium|sport|pitch", "park"), ("police", "police"), ("gas station|fuel", "fuel"), ("bus|station|railway", "transit"), ("monument|museum|histor|attraction|fort|castle|viewpoint|landmark", "star"),
         ("store|shop|market|mall|retail|supermarket|clothes|convenience|dealer|electronics|jewel|mobile|furniture|fashion", "shop")]
SIZE = {"city": (3, 6), "town": (6, 11), "village": (9, 13), "hamlet": (11, 14), "suburb": (10, 12), "quarter": (11, 13), "neighbourhood": (12, 14)}


def places(out):
    from places import BIT
    db = sqlite3.connect(os.path.join(D, "places.db")); big = {r for r, in db.execute("SELECT id FROM major_docsize")} if db.execute("SELECT 1 FROM sqlite_master WHERE name='major_docsize'").fetchone() else set()
    for i, la, lo, kinds, cat, sub, w, js in db.execute("SELECT id, lat, lon, kinds, cat, sub, w, tags FROM places WHERE cat != 'road'"):
        t = json.loads(js); n = named(t); at = {"type": "Point", "coordinates": [lo / 1e6, la / 1e6]}
        if "name_en" not in n: continue
        if cat == "place":
            if sub not in SIZE: continue
            z, rank = SIZE[sub]; pop = float(re.sub(r"\D", "", t.get("population", "")) or 0)
            if sub == "city": rank = 6 if pop > 3e6 else 8 if pop > 9e5 else 11 if pop > 3e5 else 14; z = {6: 3, 8: 5, 11: 6}.get(rank, 7)
            out.add("place_label", at, z, type=sub, symbolrank=rank, **n); continue
        if cat == "airport":
            if "international" in n["name_en"].lower(): out.add("airport_label", at, 9, **n)
            continue
        s = next((v for k, v in SYMBOL if kinds & BIT[k]), None) or next((v for k, v in WORDS if re.search(k, sub)), "place")
        rank = 1 if t.get("known") or cat == "mall" else 2 if cat in ("hospital", "university", "station") and w > 1 or s == "star" else 3 if s in ("fuel", "mosque", "hospital", "school", "hotel", "park", "police", "shop", "atm", "transit") and w >= 1 else 4 if w >= .85 else 5
        out.add("poi_label", at, 14, sym=s, rank=rank, **n)


def tiles(f):
    t = time.time(); db = os.path.join(D, "map.db"); tmp = db + ".mbtiles"
    subprocess.run(["tippecanoe", "-q", "-f", "-o", tmp, "-Z3", "-z14", "-r1", "-P", "--no-feature-limit", "--no-tile-size-limit", "--simplify-only-low-zooms", "--no-tile-stats", "-b", "8", f], check=True)
    c = sqlite3.connect(tmp); c.executescript("ANALYZE;"); c.close(); os.replace(tmp, db)
    print(f"  map.db: {os.path.getsize(db) / 1e6:.0f} MB, {time.time() - t:.0f} s")


if __name__ == "__main__":
    t = time.time(); f = os.path.join(SRC, "map.geojsonl"); out = Out(f); parts = sys.argv[1:] or ["streets_and_land", "around", "places"]
    for p in parts: globals()[p](out); print(f"  {p}: {out.n}, {time.time() - t:.0f} s", flush=True)
    out.fh.close(); tiles(f)
