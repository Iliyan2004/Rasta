"""Turns the raw map data (tools/source/, see fetch_data.py) into the files the app carries in data/.

  roads/*.npy        every road and turn in Pakistan as plain columns the phone reads in place (see engine/world.py)
  places.db          places, named roads and the search index (placelist.py)
  scenery/<n>.json.gz    3D roads, flyover decks and street furniture of one area
  transit_lines.json     bus and train lines: the hand-made ones stay, lines mapped in OpenStreetMap are added

Everything heavy (SciPy, Shapely) happens here, on a computer, so the phone only has to open the result.
  python tools/prepare.py [roads] [places] [scenery]        nothing named = everything
"""
import gzip, json, math, multiprocessing as mp, os, pickle, shutil, sys, time
from types import SimpleNamespace
import numpy as np
import shapely
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

HERE = os.path.dirname(os.path.abspath(__file__)); SRC = os.path.join(HERE, "source"); OUT = os.path.join(HERE, "..", "data")
sys.path[:0] = [HERE, os.path.join(HERE, "..", "engine")]
import decks, furniture, heights, roads
import structures as ST
from roadnet import Groups
from roads import metres, spread

PBF, GRAPH = os.path.join(SRC, "pakistan.osm.pbf"), os.path.join(SRC, "graph.pkl")
LEAF = 12_000                    # physical roads in one area at most


def source(name, default=None):
    p = os.path.join(SRC, name)
    if not os.path.exists(p): return default
    with open(p, encoding="utf-8") as fh: return json.load(fh)


def border():
    with open(os.path.join(SRC, "pakistan.wkb"), "rb") as fh: g = shapely.from_wkb(fh.read())
    shapely.prepare(g); return lambda la, lo: shapely.contains_xy(g, lo, la)


def small(a, half=False):
    """The smallest type that holds the values; half = three digits are enough."""
    if a.dtype.kind == "f": return a.astype(np.float16 if half else np.float32)
    if a.dtype == bool: return a.astype(np.int8)
    return a.astype(next(t for t in (np.int8, np.int16, np.int32, np.int64) if np.iinfo(t).min <= a.min() and a.max() <= np.iinfo(t).max))


def store(folder, C):
    """Writes the columns of the road network. What can be worked out from another column is left out; a column that is mostly zeros
    keeps only the rest (<name>_has: where, <name>: what); shapes are steps of 11 cm from the junction where the road starts."""
    save = lambda n, a: np.save(os.path.join(folder, n + ".npy"), np.ascontiguousarray(a)); C = dict(C)
    assert (C["edge_v"] == C["edge_u"][np.arange(len(C["edge_u"])) ^ 1]).all() and (C["edge_fall"] == C["edge_rise"][np.arange(len(C["edge_u"])) ^ 1]).all()
    del C["edge_v"], C["edge_fall"]
    C["turn"] = (C.pop("turn_angle").astype(np.int16) << 3) | C.pop("turn_flag")                  # -180..180 and three yes/no
    at, xy = C.pop("shape_at"), np.round(C.pop("shape_xy") / 10).astype(np.int64); d = np.diff(xy, axis=0); n = np.diff(at)
    step = np.ones(len(d), bool); step[at[1:-1] - 1] = False; d = d[step]; own = np.repeat(np.arange(len(n)), n - 1)
    k = np.abs(d).max(1) // 32000 + 1; i = np.repeat(np.arange(len(d)), k); j = spread(np.zeros(len(k), np.int64), k)        # a step too long for 16 bits becomes several
    d = d[i] * (j + 1)[:, None] // k[i][:, None] - d[i] * j[:, None] // k[i][:, None]
    C["shape_step"], C["shape_at"] = d.astype(np.int16), np.r_[0, np.cumsum(np.bincount(own, k, len(n)))].astype(np.int32)
    for name, a in C.items():
        i = np.nonzero(a)[0] if a.ndim == 1 else None
        if i is not None and len(a) > 1e6 and len(i) * (4 + a.itemsize) < .8 * a.nbytes: save(name + "_has", i.astype(np.int32)); save(name, a[i])
        else: save(name, a)


# ---------------------------------------------------------------- roads
def ground():
    """The road graph, from the extract."""
    t = time.time(); R = roads.read(PBF); inside = border(); f = R["first"]
    print(f"  read {len(f) - 1} roads and paths, {len(R['pois'])} places in {time.time() - t:.0f} s", flush=True)
    q = f[:-1] + np.diff(f) // 2; w = R["way"]; keep = inside(R["lat"][q] / 1e7, R["lon"][q] / 1e7)
    keep &= ~w["track"]                                             # farm tracks: a third of the map, and no use to a driver
    G = roads.build(R, keep); lat, lon = np.array([(p[0], p[1]) for p in R["pois"]]).T; ok = inside(lat, lon)
    G["pois"] = [p for p, k in zip(R["pois"], ok) if k]; G["lines"], G["stops"] = R["lines"], R["stops"]
    with open(GRAPH, "wb") as fh: pickle.dump(G, fh, protocol=5)
    print(f"  graph in {time.time() - t:.0f} s", flush=True); return G


def signal_weights(G, E):
    """One junction, one wait: where two dual carriageways cross, the map has a signal per crossing (up to 4) and a car passes
    two of them on one green. Signals within 45 m of each other share the delay of a single junction."""
    fl = G["node"]["flags"] & 1 > 0; ids = np.nonzero(fl)[0]; w = np.ones(len(fl), np.float32); la, lo = G["node"]["lat"][ids], G["node"]["lon"][ids]
    if len(ids):
        pr = cKDTree(np.c_[la * 111195, lo * 111195 * .85]).query_pairs(45, output_type="ndarray")
        _, lab = connected_components(csr_matrix((np.ones(len(pr)), (pr[:, 0], pr[:, 1])), shape=(len(ids),) * 2), directed=False)
        w[ids] = 1 / np.sqrt(np.bincount(lab)[lab])
    return E["signals"] * np.where(fl[E["v"]], w[E["v"]], 1.0)


def busy(E, mid):
    """How much of a city's traffic a road carries: 1 where streets are dense (more than 12 km of them within 1 km), .35 in the country."""
    P = np.c_[mid[::2, 0] * 111195, mid[::2, 1] * 111195 * .85]; L = np.where(E["foot_only"][::2] == 1, 0, E["length"][::2]); c = np.floor(P / 500).astype(np.int64)
    key = c[:, 0] * 100000 + c[:, 1]; k, inv = np.unique(key, return_inverse=True); s = np.bincount(inv, L); tot = np.zeros(len(k))
    for a in range(-2, 3):
        for b in range(-2, 3):
            j = np.searchsorted(k, k + a * 100000 + b).clip(0, len(k) - 1); tot += np.where(k[j] == k + a * 100000 + b, s[j], 0)
    return np.repeat(np.clip(.35 + .65 * (tot[inv] / 2 - 2000) / 12000, .35, 1.0), 2).astype(np.float32)


def bend_speed(G, E, dense):
    """Speed (km/h) the bends of a road allow outside towns, from how much it turns per kilometre: 1.8 m/s2 sideways."""
    at, xy = G["shapes"]; la, lo = xy[:, 0] / 1e7, xy[:, 1] / 1e7; _, b = metres(la[:-1], lo[:-1], la[1:], lo[1:]); t = np.abs((np.diff(b) + 180) % 360 - 180)
    c = np.r_[0, 0, np.cumsum(t), 0]; turn = c[at[1:] - 1] - c[at[:-1] + 1]; turn = np.where(np.diff(at) > 2, turn, 0)
    # neighbouring pieces belong to the same road: look at half a kilometre at least
    L = E["length"][::2]; w, inv = np.unique(E["osm_way"][::2], return_inverse=True); TL, TT = np.bincount(inv, L), np.bincount(inv, turn)
    r = 57.3 * np.where(L > 400, L, TL[inv]) / np.maximum(np.where(L > 400, turn, TT[inv]), 1.0)
    v = np.sqrt(1.8 * np.maximum(r, 12)) * 3.6
    v = np.where((dense[::2] > .6) | (TL[inv] < 300) | (E["roundabout"][::2] == 1) | (E["cls"][::2] > 6), 999, np.maximum(v, 18)); return np.repeat(v, 2)


def roadside(E):
    """Share (0-1) of the speed above 60 km/h that shops, side streets and U-turn gaps along a main road take away: 0 below one
    side road per km (expressways), 1 from five per km on (the Grand Trunk Road through its towns). Motorways are fenced."""
    c, L = E["cls"][::2], E["length"][::2]; _, inv = np.unique(E["osm_way"][::2], return_inverse=True); km = np.bincount(inv, L)[inv] / 1000
    n = np.bincount(np.r_[E["u"], E["v"]]) // 2; meet = (n[E["v"][::2]] > 2) + 0; per = np.bincount(inv, meet)[inv] / np.maximum(km, .5)
    return np.repeat(np.where((c >= 1) & (c <= 4), np.clip((per - 1) / 4, 0, 1), 0), 2)


def usual_speed(G, E):
    """What a free road is really driven at: the limit, less for bends in the country and for life along the roadside."""
    v = np.minimum(E["speed"], bend_speed(G, E, E["busy"])); return np.where(v > 60, 60 + (v - 60) * (1 - .8 * roadside(E)), v).astype(np.float32)


def snow(G, E):
    """Roads over passes that winter closes: above 3,500 m, except the Karakoram Highway, which is cleared."""
    import heights30
    M = G["mid"][::2]; kkh = np.array([i for i, x in enumerate(G["text"]) if "karakoram" in x.lower() or x in ("N-35", "N35")])
    return np.repeat((heights30.at(M[:, 0], M[:, 1]) > 3500) & ~np.isin(G["names"][::2], kkh), 2).astype(np.int8)


def reachable(E, T):
    """Per vehicle family: the roads it may use, and those that also connect to the rest of the country."""
    way, foot = E["oneway_rev_blocked"] == 0, E["foot_only"] == 1; m = len(way)
    ok = [way & (E["access"] < 2), way & (E["access_mc"] < 2) & (E["cls"] > 0), way & ~foot & (E["access_mc"] < 2) & (E["cls"] > 0), E["foot_ok"] == 1]; bits = np.zeros(m, np.uint8)
    for k, a in enumerate(ok):
        con = connected(a, T, m, T["banned"] if k < 3 else None); bits |= (a << k | con << (k + 4)).astype(np.uint8)
    return ok, bits


def connected(a, T, m, banned=None):
    t = a[T["from"]] & a[T["to"]]
    if banned is not None: t &= ~banned
    _, lab = connected_components(csr_matrix((np.ones(int(t.sum()), np.int8), (T["from"][t], T["to"][t])), shape=(m, m)), connection="strong")
    n = np.bincount(lab[a]); return a & (n[lab.clip(0, len(n) - 1)] > max(3000, .002 * m) ) & (lab < len(n))


def flyovers(G, E):
    """Heights of junctions above the ground, worked out around every bridge that really passes over a road and every underpass."""
    at, xy = G["shapes"]; k = len(at) - 1; kind, layer = E["kind"][::2], E["layer"][::2]; h = np.zeros(len(G["node"]["lat"]), np.float32); cov = np.zeros(2 * k, bool)
    line = lambda ids: shapely.linestrings(np.c_[xy[spread(at[ids], np.diff(at)[ids]), 1], xy[spread(at[ids], np.diff(at)[ids]), 0]] / 1e7, indices=np.repeat(np.arange(len(ids)), np.diff(at)[ids]))
    br = np.nonzero((kind == 1) & (layer > 0) & (E["foot_only"][::2] == 0))[0]; ok = np.nonzero(E["cls"][::2] <= 7)[0]; B, A = line(br), line(ok)
    i, j = shapely.STRtree(A).query(B, predicate="crosses"); hit = layer[ok[j]] < layer[br[i]]; fly = np.zeros(k, bool); fly[br[i[hit]]] = True
    special = np.nonzero(fly | ((kind == 2) & (layer < 0)))[0]; M = G["mid"][::2]; P = np.c_[M[:, 0] * 111195, M[:, 1] * 111195 * .85]
    far = cKDTree(P[special]).query(P, distance_upper_bound=900)[0] + 0; sub = np.nonzero(far < 900)[0]; pr = np.stack([sub * 2, sub * 2 + 1], 1).ravel()
    S = {q: E[q][pr] for q in ("u", "v", "length", "cls", "lanes", "kind", "layer")}; S["fly"] = np.repeat(fly[sub], 2)
    nd, inv = np.unique(np.r_[S["u"], S["v"]], return_inverse=True); S["u"], S["v"] = inv[:len(pr)], inv[len(pr):]
    pts = [[(a / 1e7, b / 1e7) for a, b in xy[at[p]:at[p + 1]].tolist()] for p in sub.tolist()]; geom = [g for x in pts for g in (x, x[::-1])]
    hh, cc = heights.build(S, geom, G["names"][pr].tolist()); h[nd] = hh; cov[pr] = cc
    print(f"  {int(fly.sum())} flyover pieces, {int(cov.sum()) // 2} covered ones, {int((h != 0).sum())} raised or sunk junctions", flush=True); return h, cov


def areas(mid):
    """Splits the country into areas of at most LEAF roads: [(south, west, north, east, roads)], neighbours next to each other."""
    out = []
    def cut(ids, s, w, n, e):
        if len(ids) <= LEAF or e - w < .02: 
            if len(ids): out.append((s, w, n, e, ids))
            return
        a, o = (s + n) / 2, (w + e) / 2; up, right = mid[ids, 0] >= a, mid[ids, 1] >= o
        for sel, box in ((~up & ~right, (s, w, a, o)), (~up & right, (s, o, a, e)), (up & right, (a, o, n, e)), (up & ~right, (a, w, n, o))): cut(ids[sel], *box)
    cut(np.arange(len(mid)), 23.0, 60.0, 38.0, 78.0); return out


def network(G):
    """data/roads/ from the graph."""
    import cch_router
    E, T, t = G["edges"], G["turns"], time.time(); m = len(E["u"]); mid = G["mid"]
    E["sig_w"], E["busy"] = signal_weights(G, E), busy(E, mid); E["speed"], E["snow"] = usual_speed(G, E), snow(G, E); ok, E["way_ok"] = reachable(E, T)
    h, E["covered"] = flyovers(G, E); print(f"  costs and connections: {time.time() - t:.0f} s", flush=True)
    # main roads of the whole country, and the smaller ones between places, as far as they hang together on their own
    main = ok[0] & ((E["cls"] <= 3) | (E["cls"] == 4) & (E["busy"] < .6)); b = connected(main, T, m, T["banned"]); keep = b[::2] | b[1::2]
    tl = areas(mid[::2]); new = np.concatenate([x[4] for x in tl]); at_new = np.empty(len(new), np.int64); at_new[new] = np.arange(len(new)); eo = np.stack([new * 2, new * 2 + 1], 1).ravel()
    eid = np.empty(m, np.int64); eid[eo] = np.arange(m)                                   # old edge -> its number in the files
    print(f"  {len(new)} roads in {len(tl)} areas; {int(keep.sum())} main roads always loaded", flush=True)
    order = cch_router.CCH(m, T["from"].astype(np.uint32), T["to"].astype(np.uint32), np.ascontiguousarray(mid[:, 1] * .85), np.ascontiguousarray(mid[:, 0])).order(); rank = np.empty(m, np.int32); rank[np.asarray(order, np.int64)] = np.arange(m)
    print(f"  router order: {time.time() - t:.0f} s", flush=True)
    p = os.path.join(OUT, "roads"); shutil.rmtree(p, ignore_errors=True); os.makedirs(p); C = {}; save = C.__setitem__
    road = ["cls", "speed", "lanes", "length", "surface_bad", "lit", "construction", "near_construction", "street_lamps", "near_mosque", "near_school", "near_market", "bus_stops", "flood_prone",
            "access", "access_mc", "foot_only", "foot_ok", "steps", "roundabout", "covered", "busy", "snow", "limit", "osm_way"]
    edge = ["u", "v", "rise", "fall", "signals", "sig_w", "bumps", "crossings", "checkpoints", "tolls", "gates", "oneway_rev_blocked", "way_ok"]
    for k in road: save("road_" + k, small(E[k][::2][new], k != "length"))
    for k in edge: save("edge_" + k, E[k][eo] if k == "way_ok" else small(E[k][eo], True))
    text, ti = np.unique(np.r_[G["names"][eo[::2]], G["turn_lanes"][eo]], return_inverse=True); words = [G["text"][i].encode() for i in text]
    save("road_name", ti[:len(new)].astype(np.int32)); save("edge_turn_lanes", ti[len(new):].astype(np.int32))
    save("text", np.frombuffer(b"".join(words), np.uint8)); save("text_at", np.r_[0, np.cumsum([len(w) for w in words])].astype(np.int64))
    n = G["node"]; save("node_osm", n["osm"]); save("node_lat", (n["lat"] * 1e7).round().astype(np.int32)); save("node_lon", (n["lon"] * 1e7).round().astype(np.int32)); save("node_h", h.astype(np.float16)); save("node_signal", (n["flags"] & 1).astype(np.int8))
    f, to = eid[T["from"]], eid[T["to"]]; o = np.lexsort((to, f)); save("turn_at", np.searchsorted(f[o], np.arange(m + 1)).astype(np.int32)); save("turn_to", to[o].astype(np.int32))
    save("turn_angle", T["angle"][o].round().astype(np.int16)); save("turn_flag", ((T["uturn"] == 1) | (T["junction"] << 1) | (T["banned"] << 2))[o].astype(np.uint8))
    at, xy = G["shapes"]; c = np.diff(at)[new]; save("shape_at", np.r_[0, np.cumsum(c)].astype(np.int32)); save("shape_xy", xy[spread(at[new], c)].astype(np.int32))
    save("rank", rank[eo]); save("backbone", np.sort(at_new[keep]).astype(np.int32)); e = np.cumsum([0] + [len(x[4]) for x in tl]); save("tiles", np.array([[*x[:4], e[i], e[i + 1]] for i, x in enumerate(tl)])); store(p, C)
    survey = measured(source("survey.json", []), E, G, eid)
    with open(os.path.join(p, "meta.json"), "w") as fh: json.dump({"road": road, "edge": edge, "survey": survey, "made": int(time.time())}, fh)
    print(f"  roads/: {sum(os.path.getsize(os.path.join(p, x)) for x in os.listdir(p)) / 1e6:.0f} MB, {int(T['banned'].sum())} forbidden turns, {time.time() - t:.0f} s", flush=True)


def measured(items, E, G, eid):
    """What was measured on the street wins over the map -> [[road number, value, ...]]. signal: cycle_s, green_s | speed_breaker: count |
    checkpoint | uturn: extra_s | lanes: lanes."""
    out = []; at, xy = G["shapes"]; tree = cKDTree(np.c_[G["mid"][::2, 0], G["mid"][::2, 1] * .85])
    for it in items:
        c = tree.query([it["lat"], it["lon"] * .85], k=40)[1]; pt = shapely.Point(it["lon"] * .85, it["lat"])
        d = [(pt.distance(shapely.LineString(xy[at[p]:at[p + 1], ::-1] / 1e7 * [.85, 1])), int(p)) for p in c.tolist()]; d, p = min(d)
        if d * 111195 > 60: print("  survey: no road near", it); continue
        t = it["type"]; new = {"signal": {"signals": 1, "sig_w": 1, "sig_cycle": it.get("cycle_s", 120), "sig_green": it.get("green_s", 50)}, "speed_breaker": {"bumps": it.get("count", 1)}, "checkpoint": {"checkpoints": 1},
                               "uturn": {"uturn_extra": it.get("extra_s", 30)}, "lanes": {"lanes": it.get("lanes", 1)}}.get(t, {})
        out += [[int(eid[2 * p]), k, v] for k, v in new.items()]
    return out


# ---------------------------------------------------------------- the 3D city
def two_way(E, e): return int(not E["oneway_rev_blocked"][e ^ 1])


def drawn(E):
    """One edge per physical road, the open direction. Footpaths are not drawn as roads."""
    a, b = E["oneway_rev_blocked"][::2] == 1, E["oneway_rev_blocked"][1::2] == 1; first = b | ~a; car = E["foot_only"][::2] == 0
    return np.stack([first & car, ~first & car], 1).ravel()


def road_rows(R, keep):
    """One feature per physical road: [coords, lanes per direction, two-way, class, trim start, trim end, heights, covered].
    Trim = metres to leave unmarked at each end where it meets a junction (3+ roads)."""
    E, geom = R.E, R.geom; deg = np.bincount(np.r_[E["u"], E["v"]]) // 2; at = {}
    for e in np.nonzero(keep & (E["cls"] <= 7))[0].tolist():
        for n in (int(E["u"][e]), int(E["v"][e])): at.setdefault(n, []).append(e)
    def wid(e): return max(1, int(round(float(E["lanes"][e])))) * (2 if two_way(E, e) else 1) * 3.3
    def head(e, n):   # unit direction leaving node n along edge e (metres east, north)
        g = geom[e] if int(E["u"][e]) == n else geom[e][::-1]
        k = min(len(g) - 1, 3); dx, dy = (g[k][1] - g[0][1]) * 111320 * math.cos(math.radians(g[0][0])), (g[k][0] - g[0][0]) * 111320; l = math.hypot(dx, dy) or 1
        return dx / l, dy / l
    def trim(e, n, L):
        # markings stop where this road is still overlapping another at the junction: for two roads at angle a the
        # edges separate after (w1/2 + w2/2) / sin(a); a shallow merge or fork needs far more than a crossing
        if deg[n] < 3: return 0.0
        h = head(e, n); t = 8.0
        for o in at.get(n, ()):
            if o == e: continue
            ho = head(o, n); c = max(-1.0, min(1.0, h[0] * ho[0] + h[1] * ho[1])); sa = math.sqrt(1 - c * c)
            if c > 0: t = max(t, (wid(e) + wid(o)) / 2 / max(sa, .12))   # roads leaving the node on the same side
        return min(t, 80.0, L * .45)
    out = []
    for e in np.nonzero(keep)[0].tolist():
        L = float(E["length"][e])
        out.append([[[round(a, 6), round(b, 6)] for a, b in geom[e]], max(1, int(round(float(E["lanes"][e])))), two_way(E, e), int(E["cls"][e]),
                    round(trim(e, int(E["u"][e]), L), 1), round(trim(e, int(E["v"][e]), L), 1), ST.edge_z(R.struct, R, e) or 0, int(R.struct["covered"][e])])
    return out


_W = {}


def scene(i):
    """The 3D file of one area: its own roads, plus a margin of neighbours so that junctions at the edge come out right."""
    if not _W:
        os.environ["RASTA_DATA"] = os.path.abspath(OUT)
        from world import World
        _W["w"] = World(); _W["mly"] = np.array([r[:2] for r in (source("mapillary_features.json") or {"rows": []})["rows"]]).reshape(-1, 2); _W["rows"] = (source("mapillary_features.json") or {"rows": []})["rows"]
        _W["block"] = np.array(source("furniture_blocked.json", [])).reshape(-1, 2); n = _W["w"].node; f = np.load(os.path.join(SRC, "flags.npy")); la, lo = np.asarray(n["lat"]) / 1e7, np.asarray(n["lon"]) / 1e7
        _W["sig"], _W["chk"] = np.c_[la, lo][f & 1 > 0], np.c_[la, lo][f & 8 > 0]
    w = _W["w"]; s, west, n, e, a, b = w.tiles[i]; pairs = np.arange(int(a), int(b)); E = w.road
    G = w.window(pairs); G["edges"]["cls"] = G["edges"]["cls"].astype(int); R = SimpleNamespace(E=G["edges"], geom=[g for g in G["shapes"]], struct=G["struct"], mid=np.repeat(G["mid"], 2, 0))
    R.in_edges = Groups(R.E["v"], len(G["node"]["id"])); keep = drawn(R.E); rows = road_rows(R, keep); decks.origin((s + n) / 2, (west + e) / 2)
    box = lambda P: P[(P[:, 0] >= s) & (P[:, 0] < n) & (P[:, 1] >= west) & (P[:, 1] < e)] if len(P) else P; inb = (_W["mly"][:, 0] >= s) & (_W["mly"][:, 0] < n) & (_W["mly"][:, 1] >= west) & (_W["mly"][:, 1] < e)
    F = furniture.build(R, R.struct, ST, box(_W["sig"]).tolist(), box(_W["chk"]).tolist(), keep, lambda x: two_way(R.E, x), [_W["rows"][j] for j in np.nonzero(inb)[0]], box(_W["block"]).tolist())
    raw = json.dumps({"roads": rows, "decks": decks.build(rows), "furniture": F}, separators=(",", ":")).encode()
    with open(os.path.join(OUT, "scenery", f"{i}.json.gz"), "wb") as fh: fh.write(gzip.compress(raw, 9, mtime=0))
    return fh.tell() if not fh.closed else os.path.getsize(os.path.join(OUT, "scenery", f"{i}.json.gz"))


def scenery():
    p = os.path.join(OUT, "scenery"); shutil.rmtree(p, ignore_errors=True); os.makedirs(p); t = time.time(); n = len(np.load(os.path.join(OUT, "roads", "tiles.npy")))
    with mp.get_context("spawn").Pool(max(1, os.cpu_count() - 1)) as pool:
        got = []
        for k, x in enumerate(pool.imap_unordered(scene, range(n), chunksize=1)):
            got.append(x)
            if k % 50 == 49: print(f"  scenery {k + 1} of {n}, {time.time() - t:.0f} s", flush=True)
    print(f"  scenery: {sum(g > 0 for g in got)} areas, {sum(got) / 1e6:.0f} MB, {time.time() - t:.0f} s")


# ---------------------------------------------------------------- places and lines
def lines(G):
    """Metro, BRT and other mapped lines -> transit_lines.json. Lines made by hand stay as they are."""
    p = os.path.join(OUT, "transit_lines.json")
    with open(p, encoding="utf-8") as fh: L = {k: v for k, v in json.load(fh).items() if not v.get("osm")}
    from names import UR, translit
    en = lambda n: translit(n) if UR.search(n) else n; mine = [(s["lat"], s["lon"]) for v in L.values() for s in v["stations"]]
    for i, t, mem in G["lines"]:
        st = []
        for ty, r, role in mem:
            if ty == "n" and role.startswith(("stop", "platform")) and r in G["stops"]:
                la, lo, nm = G["stops"][r]
                if not st or st[-1]["name"] != en(nm): st.append({"name": en(nm), "lat": round(la, 6), "lon": round(lo, 6), "approx": False})
        name = en(t.get("name:en") or t.get("name") or t.get("ref") or ""); rail = t["route"] in ("subway", "light_rail", "monorail")
        if len(st) < 4 or not name or sum(min((abs(s["lat"] - a) + abs(s["lon"] - b) for a, b in mine), default=1) < .004 for s in st) > .6 * len(st): continue
        ends = {st[0]["name"], st[-1]["name"]}
        if any({v["stations"][0]["name"], v["stations"][-1]["name"]} == ends for v in L.values()): continue       # the way back of a line already there
        brt = rail or any(w in (name + t.get("network", "")).lower() for w in ("metro", "brt", "zu ", "green line", "orange line"))
        L[name] = {"headway_min": 5 if brt else 12, "brt_kmh": 33 if rail else 26 if brt else None, "fare": 50, "hours": [6.0, 22.0], "stations": st, "osm": i}
    with open(p, "w", encoding="utf-8") as fh: json.dump(L, fh, ensure_ascii=False, indent=1)
    print(f"  transit_lines.json: {len(L)} lines:", ", ".join(list(L)[:40])); return L


USEFUL = {"toilets", "drinking_water", "doctors", "dentist", "bus_station", "taxi", "car_repair", "car_wash", "motorcycle_parking", "grave_yard", "post_office", "courthouse", "fire_station", "library", "cinema",
          "community_centre", "veterinary", "kindergarten", "bureau_de_change", "money_transfer", "marriage_hall", "events_venue", "social_facility", "townhall", "vehicle_inspection", "compressed_air", "ice_cream"}


def places(G):
    import placelist as PL
    useful = lambda t: t.get("shop", "no") not in ("no", "vacant") or t.get("tourism") or t.get("office") or t.get("healthcare") or t.get("amenity") in USEFUL      # these help without a name too
    L = lines(G); base = [(la, lo, t) for la, lo, t in G["pois"] if t.get("highway") != "street_lamp" and (PL.english(t) or PL.kinds_of(t) or useful(t))]
    base += [p for p in roads.big_places(PBF) if PL.english(p[2])]
    base += [(s["lat"], s["lon"], {"metro": n, "name": s["name"]}) for n, v in L.items() if v.get("brt_kmh") or not v.get("osm") for s in v["stations"]]
    known = PL.merge(base, PL.businesses(os.path.join(SRC, "places.parquet"), border()))
    PL.write(os.path.join(OUT, "places.db"), PL.merge(known, PL.foursquare(os.path.join(SRC, "foursquare.parquet"), border())), G)


if __name__ == "__main__":
    want = set(sys.argv[1:]) or {"roads", "places", "scenery"}; G = None
    if "roads" in want:
        G = ground() if "again" not in want else pickle.load(open(GRAPH, "rb")); np.save(os.path.join(SRC, "flags.npy"), G["node"]["flags"]); network(G)
    if "places" in want:
        if G is None:
            with open(GRAPH, "rb") as fh: G = pickle.load(fh)
        places(G)
    del G
    if "scenery" in want: scenery()
