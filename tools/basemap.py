"""The map under everything (land, water, green, streets, names, places) -> data/map.bin, so that the whole country can be
drawn without internet. The layers have the names style.js uses.

  python3 tools/basemap.py            needs tools/source/ (see fetch_data.py), data/places.bin and the program tippecanoe (brew install tippecanoe; the one in Ubuntu 24.04 loses most features)
"""
import array, gzip, json, multiprocessing as mp, os, re, sqlite3, subprocess, sys, time
import numpy as np
import shapely

HERE = os.path.dirname(os.path.abspath(__file__)); SRC = os.path.join(HERE, "source"); D = os.path.join(HERE, "..", "data")
sys.path[:0] = [HERE, os.path.join(HERE, "..", "engine")]
import pack
from places import Places
from streets import EDGE, EXTENT, FAR, NEAR, named as names, spread

ROAD = {"motorway": ("motorway", 4), "motorway_link": ("motorway_link", 9), "trunk": ("trunk", 5), "trunk_link": ("motorway_link", 10), "primary": ("primary", 7), "primary_link": ("primary_link", 11), "secondary": ("secondary", 9), "secondary_link": ("secondary_link", 11),
        "tertiary": ("tertiary", 10), "tertiary_link": ("tertiary", 12), "residential": ("street", 12), "unclassified": ("street", 12), "living_street": ("street", 12), "road": ("street", 12), "service": ("service", 14), "track": ("track", 14), "busway": ("service", 13),
        "footway": ("path", 14), "path": ("path", 14), "steps": ("path", 14), "cycleway": ("path", 14), "bridleway": ("path", 14), "pedestrian": ("pedestrian", 14)}
GREEN = {("natural", "wood"): "wood", ("landuse", "forest"): "wood", ("natural", "scrub"): "scrub", ("natural", "grassland"): "grass", ("landuse", "grass"): "grass", ("landuse", "meadow"): "grass", ("landuse", "orchard"): "wood", ("leisure", "park"): "park", ("leisure", "garden"): "park",
         ("leisure", "nature_reserve"): "park", ("boundary", "national_park"): "park", ("leisure", "golf_course"): "park", ("leisure", "pitch"): "pitch", ("leisure", "stadium"): "pitch", ("landuse", "recreation_ground"): "pitch", ("landuse", "cemetery"): "cemetery", ("amenity", "grave_yard"): "cemetery",
         ("natural", "sand"): "sand", ("natural", "beach"): "sand", ("amenity", "school"): "school", ("amenity", "college"): "school", ("amenity", "university"): "school", ("amenity", "hospital"): "hospital", ("aeroway", "aerodrome"): "airport", ("landuse", "commercial"): "commercial_area",
         ("landuse", "retail"): "commercial_area", ("natural", "glacier"): "ice"}
RIVER = {"river": 7, "canal": 10, "stream": 12, "drain": 13, "ditch": 14}


def named(t): return names(t.get("name", ""), t.get("name:en", ""), t.get("name:ur", ""))


class Out:
    """What the map shows. Things seen from afar go to a file for tippecanoe; streets and areas seen from close by are kept as steps of 60 cm, for pack()."""
    def __init__(self, path):
        self.fh = open(path, "w", encoding="utf-8"); self.n, self.kinds, self.words, self.points = {}, {}, {"": 0}, []
        self.kind, self.name, self.parts, self.size, self.xy = (array.array(t) for t in ("H", "i", "i", "i", "d"))

    def add(self, layer, geo, z, z1=None, **p):
        self.n[layer] = self.n.get(layer, 0) + 1
        if z <= FAR:
            tc = {"layer": layer, "minzoom": z}
            if z1: tc["maxzoom"] = z1
            self.fh.write(json.dumps({"type": "Feature", "tippecanoe": tc, "properties": p, "geometry": geo}, ensure_ascii=False, separators=(",", ":")) + "\n")
        if z1 and z1 <= FAR: return
        c, ty = geo["coordinates"], geo["type"]
        if ty == "Point": self.points.append((*c, max(z, FAR + 1), layer, p)); return
        word = "\t".join(x for x in (p.pop("name_en", ""), p.pop("name", "")) if x); lines = [c] if ty == "LineString" else c if ty in ("MultiLineString", "Polygon") else [r for g in c for r in g] if ty == "MultiPolygon" else []
        if not lines: return
        self.kind.append(self.kinds.setdefault((layer, int("Polygon" in ty), max(z, FAR + 1), json.dumps(p)), len(self.kinds))); self.name.append(self.words.setdefault(word, len(self.words))); self.parts.append(len(lines))
        for l in lines: self.size.append(len(l)); self.xy.extend(v for q in l for v in q[:2])

    def shape(self, layer, g, z, **p):
        """Areas: outer rings one way round, holes the other."""
        if g.geom_type.endswith("Polygon"): g = shapely.orient_polygons(g, exterior_cw=True)            # (north is up here, down in the tiles)
        if not g.is_empty: self.add(layer, json.loads(shapely.to_geojson(shapely.set_precision(g, 1e-6) if not g.geom_type.endswith("Polygon") else g)), z, **p)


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


SIZE = {"city": (3, 6), "town": (6, 11), "village": (9, 13), "hamlet": (11, 14), "suburb": (10, 12), "quarter": (11, 13), "neighbourhood": (12, 14)}


def places(out):
    """Names of cities, towns and villages, and the airports. The points of interest stay in places.bin (streets.py)."""
    P = Places(); m = P.pack.meta; want = [m["cats"].index(c) for c in ("place", "airport")]
    for k in np.nonzero(np.isin(P.cat, want))[0].tolist():
        sub, t = m["subs"][P.sub[k]], P.tags(k); n = named(t); at = {"type": "Point", "coordinates": [P.lon[k] / 1e6, P.lat[k] / 1e6]}
        if "name_en" not in n: continue
        if P.cat[k] == want[1]:
            if "international" in n["name_en"].lower(): out.add("airport_label", at, 9, **n)
        elif sub in SIZE:
            z, rank = SIZE[sub]; pop = float(re.sub(r"\D", "", t.get("population", "")) or 0)
            if sub == "city": rank = 6 if pop > 3e6 else 8 if pop > 9e5 else 11 if pop > 3e5 else 14; z = {6: 3, 8: 5, 11: 6}.get(rank, 7)
            out.add("place_label", at, z, type=sub, symbolrank=rank, **n)


# ---------------------------------------------------------------- packing (engine/streets.py unpacks)
ONE = EXTENT << NEAR - FAR                                                       # steps in a square of zoom FAR
LEVEL = ((2.5 * 4, 0), (2.5 * 2, 1), (.75, 2))                                   # steps a line may be off, for zoom 12, 13 and 14: less than you can see
COLS = [("kind", "<u2", False), ("name", "<i4", True), ("parts", "<u2", False), ("n", "<u2", False), ("level", "|u1", False), ("x", "<i4", True), ("y", "<i4", True), ("names", "text", False), ("points", "text", False), ("index", "<i4", False), ("tiles", "text", False)]


def levels(P, n):
    """From which zoom on each point of these lines is needed: 0, 1, 2, or 9 for never."""
    own = np.repeat(np.arange(len(n)), n); g = shapely.linestrings(np.c_[P, np.arange(len(P))], indices=own); out = np.full(len(P), 9, np.uint8)
    for off, lv in LEVEL[::-1]: g = shapely.simplify(g, off, preserve_topology=False); out[shapely.get_coordinates(g, include_z=True)[:, 2].astype(np.int64)] = lv      # each time from what the closer zoom keeps
    return out


def square(job):
    """All that touches one square of zoom FAR -> its columns."""
    (X, Y), kind, name, parts, n, P, area, words, points = job; lo, hi = -EDGE * 4, ONE + EDGE * 4; P = P - (X * ONE, Y * ONE); first = np.cumsum(n) - n; pf = np.cumsum(parts) - parts
    # long things are cut to this square: whole points only for lines, a clean cut for areas
    K, N, W, S, Q = [], [], [], [], []; small = (np.minimum.reduceat(P, first) >= lo - ONE / 4).all(1) & (np.maximum.reduceat(P, first) <= hi + ONE / 4).all(1); small = np.logical_and.reduceat(small, pf)
    for i in range(len(kind)):
        r = range(pf[i], pf[i] + parts[i]); rings = [P[first[k]:first[k] + n[k]] for k in r]
        if not small[i]:
            if area[i]:
                try: g = shapely.clip_by_rect(shapely.make_valid(shapely.build_area(shapely.multilinestrings([shapely.linestrings(x) for x in rings]))), lo, lo, hi, hi)
                except shapely.GEOSException: continue
                rings = [shapely.get_coordinates(x) for p in shapely.orient_polygons(shapely.get_parts(shapely.get_parts(g)), exterior_cw=False) if p.geom_type == "Polygon" for x in shapely.get_rings(p)]
            else:
                cut = []
                for x in rings:
                    a, b = x[:-1], x[1:]; t = np.nonzero((np.minimum(a, b) <= hi).all(1) & (np.maximum(a, b) >= lo).all(1))[0]
                    cut += [x[q[0]:q[-1] + 2] for q in np.split(t, np.nonzero(np.diff(t) > 1)[0] + 1) if len(q)]
                rings = cut
        # a line through very many points becomes several
        rings = [x for x in rings if len(x) > (3 if area[i] else 1)]
        if rings: K.append(kind[i]); N.append(name[i]); W.append(len(rings)); S += [len(x) for x in rings]; Q += rings
    if not K and not points: return None
    if K:
        K, N, W, S, Q = np.array(K), np.array(N), np.array(W), np.array(S), np.round(np.concatenate(Q)); lv = levels(Q, S); own = np.repeat(np.arange(len(S)), S); feature = np.repeat(np.arange(len(W)), W); ring = area_of(K)[feature]
        last = np.cumsum(S) - 1; lv[last[ring]] = 9                              # rings are written without their last point, which is the first one
        keep = lv < 9; Q, lv, own = Q[keep], lv[keep], own[keep]; S = np.bincount(own, minlength=len(S)); ok = S >= np.where(ring, 3, 2); keep = ok[own]; Q, lv, S, feature = Q[keep], lv[keep], S[ok], feature[ok]; W = np.bincount(feature, minlength=len(K)); K, N, W = K[W > 0], N[W > 0], W[W > 0]
    if not K if isinstance(K, list) else not len(K): K = N = W = S = np.zeros(0, np.int64); Q, lv = np.zeros((0, 2)), np.zeros(0, np.uint8)
    # neighbours next to each other, kind by kind
    f = np.cumsum(S) - S; pf = np.cumsum(W) - W; c = (Q[f[pf]] // 1024).astype(np.int64).clip(-1, 40) + 1 if len(K) else np.zeros((0, 2), np.int64); o = np.lexsort((c[:, 0], c[:, 1], N, K)) if len(K) else np.zeros(0, int); r = spread(pf[o], W[o]) if len(K) else o; q = spread(f[r], S[r]) if len(K) else o
    used, idx = np.unique(N[o][N[o] > 0], return_inverse=True); nm = np.zeros(len(o), np.int32); nm[N[o] > 0] = idx + 1; Q = Q[q].astype(np.int32)
    assert not len(S) or S.max() < 65536
    pts = json.dumps([[round(x), round(y), *rest] for x, y, *rest in points], ensure_ascii=False, separators=(",", ":")).encode() if points else b""; e = lambda a, t, s=False: (pack.planes(np.asarray(a).astype(t), s), len(a)); no = (b"", 0)
    return [e(K[o], "<u2"), e(nm, "<i4", True), e(W[o], "<u2"), e(S[r], "<u2"), e(lv[q], "|u1"), e(Q[:, 0], "<i4", True), e(Q[:, 1], "<i4", True), (pack.planes("\n".join(words[i] for i in used.tolist()).encode()), 0), (pack.planes(pts), 0), no, no]


def area_of(k): return AREA[k]


def far(job):
    """Ready-made tiles, 8 x 8 of them together."""
    b = [(i, gzip.decompress(t)) for i, t in sorted(job)]; ix = np.array([(i, len(t)) for i, t in b], "<i4").ravel(); no = (b"", 0); return [no] * 9 + [(pack.planes(ix), len(ix)), (pack.planes(b"".join(t for _, t in b)), 0)]


def tiles(f, out):
    global AREA
    t = time.time(); db = os.path.join(D, "map.mbtiles"); say = lambda *a: print(f"  {time.time() - t:4.0f} s", *a, flush=True)
    subprocess.run(["tippecanoe", "-q", "-f", "-o", db, "-Z3", f"-z{FAR}", "-d11", "-D11", "-r1", "-P", "--no-feature-limit", "--no-tile-size-limit", "--simplification=2", "--no-tile-stats", "-b", "8", f], check=True); say("seen from afar")
    c = sqlite3.connect(db); groups = {}
    for z, x, y, b in c.execute("SELECT zoom_level, tile_column, tile_row, tile_data FROM tiles"): y = (1 << z) - 1 - y; groups.setdefault((z, x >> 3, y >> 3), []).append(((y & 7) * 8 + (x & 7), b))
    c.close(); os.remove(db); keys = sorted(groups)
    kind, name, parts, size = (np.frombuffer(a, a.typecode).astype(np.int64) for a in (out.kind, out.name, out.parts, out.size)); G = np.frombuffer(out.xy).reshape(-1, 2); n = 1 << NEAR; world = lambda lo, la: ((lo + 180) / 360 * n * EXTENT, (1 - np.arcsinh(np.tan(np.radians(la))) / np.pi) / 2 * n * EXTENT)
    P = np.stack(world(G[:, 0], G[:, 1]), 1); first = np.cumsum(size) - size; pf = np.cumsum(parts) - parts; AREA = np.array([k[1] for k in out.kinds], bool); words = list(out.words); say(len(kind), "streets and areas,", len(P), "points")
    lo, hi = (((f.reduceat(f.reduceat(P, first), pf)) + d * EDGE * 4) // ONE for f, d in ((np.minimum, -1), (np.maximum, 1))); lo, hi = lo.astype(np.int64), hi.astype(np.int64); w = hi - lo + 1; m = w[:, 0] * w[:, 1]; own = np.repeat(np.arange(len(m)), m); j = spread(np.zeros(len(m), np.int64), m)
    cx, cy = lo[own, 0] + j % w[own, 0], lo[own, 1] + j // w[own, 0]; key = cx << 20 | cy; o = np.argsort(key, kind="stable"); own, key = own[o], key[o]; at = np.nonzero(np.r_[True, key[1:] != key[:-1], True])[0]; dots = {}
    for lo_, la, z, layer, p in out.points: x, y = (float(v) for v in world(lo_, la)); k = (int(x // ONE), int(y // ONE)); dots.setdefault(k, []).append((x - k[0] * ONE, y - k[1] * ONE, z, layer, p))
    have = {(int(k) >> 20, int(k) & (1 << 20) - 1): (a, b) for k, a, b in zip(key[at[:-1]], at[:-1], at[1:])}; near = sorted(set(have) | set(dots), key=lambda k: k[::-1])
    def jobs():
        for k in near:
            a, b = have.get(k, (0, 0)); i = own[a:b]; r = spread(pf[i], parts[i]) if len(i) else i; yield k, kind[i], name[i], parts[i], size[r], P[spread(first[r], size[r])] if len(i) else P[:0], AREA[kind[i]], words, dots.get(k, [])
    with mp.get_context("fork").Pool(os.cpu_count()) as pool:
        A = pool.map(far, (groups[k] for k in keys), chunksize=4); say("those packed"); B = list(pool.imap(square, jobs(), chunksize=4))
    near = [k for k, b in zip(near, B) if b]; B = [b for b in B if b]; path = os.path.join(D, "map.bin")
    pack.write(path, COLS, A + B, {"kinds": [(a, b, c, json.loads(p)) for a, b, c, p in out.kinds], "far": keys, "near": near}); tot = [sum(len(b[k][0]) for b in A + B) / 1e6 for k in range(len(COLS))]
    say(f"map.bin: {os.path.getsize(path) / 1e6:.0f} MB;", ", ".join(f"{c[0]} {x:.1f}" for c, x in zip(COLS, tot)))


if __name__ == "__main__":
    t = time.time(); f = os.path.join(SRC, "map.geojsonl"); out = Out(f)
    for p in ("streets_and_land", "around", "places"): globals()[p](out); print(f"  {p}: {out.n}, {time.time() - t:.0f} s", flush=True)
    out.fh.close(); tiles(f, out); os.remove(f)
