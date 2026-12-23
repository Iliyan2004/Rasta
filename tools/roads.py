"""The road network of Pakistan as plain arrays, from an OpenStreetMap extract (source/pakistan.osm.pbf).

read()   roads, footpaths, signals, speed breakers, barriers, turn bans, places and bus lines out of the file
build()  the turn-aware graph: roads are cut at every junction; edge 2k runs the way the road was drawn, 2k + 1 back
Everything after reading is NumPy: the country has millions of road pieces.
"""

import numpy as np
from scipy.spatial import cKDTree
import heights30
from names import UR, translit

# default free-flow speed (km/h), lanes, class number; tuned for Pakistani roads
CLASS = {"motorway": (110, 3, 0), "motorway_link": (60, 1, 0), "trunk": (80, 2, 1), "trunk_link": (45, 1, 1), "primary": (60, 2, 2), "primary_link": (40, 1, 2),
         "secondary": (50, 1, 3), "secondary_link": (35, 1, 3), "tertiary": (40, 1, 4), "tertiary_link": (30, 1, 4), "unclassified": (30, 1, 5),
         "residential": (25, 1, 6), "road": (25, 1, 6), "living_street": (15, 1, 7), "service": (15, 1, 7)}
CAP_PER_LANE = np.array([1900, 1700, 1300, 1000, 850, 600, 500, 300])      # vehicles an hour
FOOT = {"footway", "path", "steps", "pedestrian", "track", "cycleway"}      # walking network only
NO = ("no", "private", "permit", "customers", "delivery", "agricultural", "forestry", "military")
BAD = ("unpaved", "dirt", "gravel", "ground", "earth", "sand", "mud", "compacted", "fine_gravel", "pebblestone")
POI_KEYS = ("amenity", "shop", "tourism", "leisure", "office", "healthcare", "aeroway", "place", "historic", "railway", "public_transport", "enforcement", "natural", "landuse", "building")
SIGNAL, BUMP, CROSSING, CHECKPOINT, TOLL, GATE, LAMP = 1, 2, 4, 8, 16, 32, 64


def access_of(t, keys=("motorcar", "motor_vehicle", "vehicle", "access")):
    """0 open, 1 private / destination only (usable at the ends of a trip, not to cut through), 2 closed to motor vehicles."""
    if t["highway"] in FOOT: return 2
    for k in keys:                                                          # most specific tag wins
        v = t.get(k)
        if v is None: continue
        if v == "no": return 2
        return 1 if v in NO or v == "destination" else 0
    return 1 if t.get("service") in ("driveway", "parking_aisle", "drive-through") else 0


def num(v, default):
    try: return float(str(v).split(";")[0].split()[0])
    except (ValueError, IndexError): return default


def node_flags(t):
    f = 0
    if t.get("highway") == "traffic_signals" or t.get("crossing") == "traffic_signals": f |= SIGNAL
    if "traffic_calming" in t: f |= BUMP
    if t.get("highway") == "crossing" or "crossing" in t: f |= CROSSING
    if t.get("barrier") in ("checkpoint", "border_control") or "police" in t: f |= CHECKPOINT
    if t.get("barrier") == "toll_booth": f |= TOLL
    if t.get("barrier") in ("gate", "lift_gate"): f |= GATE
    if t.get("highway") == "street_lamp": f |= LAMP
    return f


def road_name(t):
    n = t.get("name", "")
    if not n: return t.get("ref", "").split(";")[0]
    if UR.search(n):
        for k in ("name:en", "int_name", "name:latin", "official_name:en", "alt_name:en"):
            if t.get(k) and not UR.search(t[k]): return t[k]
        return translit(n)
    return n


def read(pbf):
    """Everything the app needs from the extract, in one pass over the file."""
    import osmium
    from array import array
    F = osmium.filter; W, half = [], []; first, refs, lat, lon = array("q", [0]), array("q"), array("i"), array("i")
    text = {"": 0}; word = lambda s: text.setdefault(s, len(text))
    pois, fl_id, fl_v, bans, lines, stops = [], [], [], [], [], {}
    fp = osmium.FileProcessor(pbf).with_locations().with_filter(F.KeyFilter("highway", "traffic_calming", "crossing", "barrier", "police", "restriction", "restriction:motorcar", "route", *POI_KEYS))
    for o in fp:
        t = dict(o.tags)
        if o.is_node():
            f = node_flags(t)
            if f: fl_id.append(o.id); fl_v.append(f)
            if ("public_transport" in t or "railway" in t or t.get("highway") == "bus_stop") and t.get("name"): stops[o.id] = (o.lat, o.lon, t.get("name:en") or t["name"])
            if any(k in t for k in POI_KEYS) or t.get("highway") in ("bus_stop", "speed_camera", "street_lamp") or "police" in t: pois.append((o.lat, o.lon, t))
        elif o.is_way():
            hw = t.get("highway")
            if hw in CLASS or hw in FOOT:
                n0 = len(refs)
                for n in o.nodes:
                    l = n.location
                    if l.valid() and (len(refs) == n0 or refs[-1] != n.ref): refs.append(n.ref); lat.append(l.y); lon.append(l.x)
                if len(refs) - n0 < 2:
                    del refs[n0:], lat[n0:], lon[n0:]; continue
                first.append(len(refs))
                sp, ln, ci = CLASS.get(hw, (15, 1, 7)); ms = num(t.get("maxspeed"), sp)
                one = -1 if t.get("oneway") == "-1" else int(t.get("oneway") in ("yes", "1", "true") or t.get("junction") in ("roundabout", "circular") or (hw == "motorway" and t.get("oneway") != "no"))
                lanes = num(t.get("lanes"), ln)
                if hw == "secondary" and one and t.get("junction") not in ("roundabout", "circular"): half.append((len(W), "lanes" not in t, one))
                if not one and "lanes" in t: lanes = max(1.0, lanes / 2)
                bridge, tunnel = t.get("bridge") not in (None, "no"), t.get("tunnel") not in (None, "no", "culvert")
                kind = 1 if bridge else 2 if tunnel else 0
                layer = int(max(-5, min(5, num(t.get("layer"), 1 if bridge else -1)))) if kind else 0
                W.append((o.id, ci, min(ms, sp * 1.15) if ms > 0 else sp, min(lanes, 8.0), t.get("surface") in BAD, {"yes": 1, "no": 0}.get(t.get("lit"), -1),
                          "construction" in t, word(road_name(t)), access_of(t), access_of(t, ("motorcycle", "motor_vehicle", "vehicle", "access")), hw in FOOT,
                          hw not in ("motorway", "motorway_link") and t.get("foot", "yes" if t.get("access") != "no" else "no") != "no", hw == "steps", kind, layer,
                          t.get("junction") in ("roundabout", "circular"), word(t.get("turn:lanes:forward", t.get("turn:lanes", ""))), word(t.get("turn:lanes:backward", "")), one, hw == "track", int(ms) if 10 <= num(t.get("maxspeed"), 0) <= 130 else 0))
            elif any(k in t for k in POI_KEYS):
                p = [(n.lat, n.lon) for n in o.nodes if n.location.valid()]
                if p and ("name" in t or t.get("amenity") or t.get("shop") or t.get("tourism")): pois.append((sum(a for a, _ in p) / len(p), sum(b for _, b in p) / len(p), t))
        else:
            kind = t.get("restriction") or t.get("restriction:motorcar")
            if kind: bans.append((kind, [(m.type, m.ref, m.role) for m in o.members], t.get("except", "")))
            elif t.get("route") in ("bus", "subway", "light_rail", "monorail", "trolleybus", "tram"):
                lines.append((o.id, t, [(m.type, m.ref, m.role) for m in o.members]))
    cols = ("osm_way", "cls", "speed", "lanes", "surface_bad", "lit", "construction", "name", "access", "access_mc", "foot_only", "foot_ok", "steps", "kind", "layer",
            "roundabout", "tl_f", "tl_b", "oneway", "track", "limit")
    w = {c: np.array([r[i] for r in W]) for i, c in enumerate(cols)}
    i, untold, way = np.array(half, int).reshape(-1, 3).T; w["lanes"][i[second_lane(np.array(first), np.array(lat) / 1e7, np.array(lon) / 1e7, i, way) & (untold > 0)]] = 2.0
    return {"way": w, "first": np.array(first), "refs": np.array(refs), "lat": np.array(lat, np.int32), "lon": np.array(lon, np.int32), "text": list(text), "pois": pois,
            "flag_id": np.array(fl_id, np.int64), "flag": np.array(fl_v, np.int64), "bans": bans, "lines": lines, "stops": stops}


def second_lane(first, lat, lon, ways, one):
    """Which halves of divided city roads have two lanes where the map doesn't say. True for all, except where the other half is drawn
    so close that two lanes each would not fit side by side."""
    P, U, own = [], [], []
    for j, (k, o) in enumerate(zip(ways, one)):
        i = slice(first[k], first[k + 1]); g = np.c_[lat[i], lon[i] * np.cos(np.radians(lat[first[k]]))][::o] * 111195.0; d = np.diff(g, axis=0); l = np.maximum(np.hypot(*d.T), .01)
        n = np.maximum(1, (l / 10).astype(int)); q = np.repeat(np.arange(len(l)), n); f = (np.concatenate([np.arange(c) for c in n]) + .5) / n[q]
        P.append(g[q] + d[q] * f[:, None]); U.append((d / l[:, None])[q]); own.append(np.full(len(q), j))
    P, U, own = np.concatenate(P), np.concatenate(U), np.concatenate(own); gap = np.full(len(P), 99.0)
    for i, near in enumerate(cKDTree(P).query_ball_point(P, 22)):
        near = np.array(near); near = near[U[near] @ U[i] < -.9]                                  # the ones that go the other way
        if len(near): d = P[near] - P[i]; gap[i] = np.abs(d[:, 0] * U[i, 1] - d[:, 1] * U[i, 0]).min()
    return np.array([np.median(gap[own == j]) for j in range(len(ways))]) >= 7.6


def big_places(pbf):
    """Named places drawn as several outlines (large mosques, universities, parks, lakes), which read() does not see."""
    import osmium
    F = osmium.filter; out = []
    for o in osmium.FileProcessor(pbf).with_areas(F.KeyFilter(*POI_KEYS)).with_filter(F.KeyFilter(*POI_KEYS)):
        if not o.is_area() or o.from_way(): continue
        t = dict(o.tags)
        if "name" not in t or "boundary" in t and "leisure" not in t: continue
        p = [(n.lat, n.lon) for r in o.outer_rings() for n in r]
        if p: out.append((sum(a for a, _ in p) / len(p), sum(b for _, b in p) / len(p), t))
    return out


def metres(lat1, lon1, lat2, lon2):
    """Distance and bearing between points in degrees (arrays); exact enough for road pieces."""
    y = (lat2 - lat1) * 111195.0; x = (lon2 - lon1) * 111195.0 * np.cos(np.radians((lat1 + lat2) / 2))
    return np.hypot(x, y), np.degrees(np.arctan2(x, y))


def spread(start, count):
    """[start0, start0+1, ... (count0 of them), start1, ...] as one array."""
    n = int(count.sum()); at = np.r_[0, np.cumsum(count)[:-1]]
    return np.arange(n) - np.repeat(at - start, count)


def turn_bans(bans, T, way, node_osm, E):
    """OSM turn restrictions -> which turns are forbidden. no_* bans the named turn, only_* every other one."""
    a, b, v = way[T["from"]], way[T["to"]], node_osm[E["v"][T["from"]]]
    key = lambda x, n: (x.astype(np.uint64) * np.uint64(0x9E3779B97F4A7C15)) ^ (n.astype(np.uint64) * np.uint64(0xC2B2AE3D27D4EB4F))
    k = key(a, v); order = np.argsort(k); ks = k[order]; out = np.zeros(len(a), bool); used = 0
    want = {"left": lambda x: x < -15, "right": lambda x: x > 15, "straight": lambda x: np.abs(x) < 60, "u": lambda x: np.abs(x) > 140}
    for kind, mem, exc in bans:
        if "motorcar" in exc: continue
        by = {}
        for t, r, role in mem: by.setdefault(role, []).append((t, r))
        via = [r for t, r in by.get("via", []) if t == "n"]
        if len(via) != 1: continue
        to = {r for _, r in by.get("to", [])}; way_ok = want.get(next((x for x in kind.split("_") if x in want), ""), lambda x: np.ones(len(x), bool))
        for _, f in by.get("from", []):
            q = key(np.array([f]), np.array([via[0]]))[0]; i = order[np.searchsorted(ks, q):np.searchsorted(ks, q, "right")]
            if not len(i): continue
            hit = np.isin(b[i], list(to)) & way_ok(T["angle"][i]) & ((T["uturn"][i] == 1) == ("u_turn" in kind))
            if kind.startswith("no_"): out[i[hit]] = True; used += hit.any()
            elif kind.startswith("only_") and hit.any(): out[i[~hit & (T["uturn"][i] == 0)]] = True; used += 1
    print(f"  turn bans: {len(bans)} on the map, {used} applied, {int(out.sum())} turns forbidden")
    return out


NEAR = {"near_mosque": (lambda t: t.get("amenity") == "place_of_worship" and t.get("religion", "muslim") == "muslim", 120),
        "near_school": (lambda t: t.get("amenity") in ("school", "college", "university"), 150),
        "near_market": (lambda t: t.get("amenity") == "marketplace" or t.get("shop") in ("mall", "supermarket"), 150),
        "near_hospital": (lambda t: t.get("amenity") in ("hospital", "clinic"), 120),
        "bus_stops": (lambda t: t.get("highway") == "bus_stop" or t.get("public_transport") in ("platform", "stop_position"), 25),
        "near_construction": (lambda t: "construction" in t or t.get("landuse") == "construction", 80),
        "street_lamps": (lambda t: t.get("highway") == "street_lamp", 30)}


def build(R, keep_way):
    """keep_way: which of the ways to use (inside Pakistan). -> dict with edges, turns, nodes and shapes."""
    w, first = R["way"], R["first"]; n_pts = np.diff(first)
    pick = np.nonzero(keep_way)[0]; pts = spread(first[pick], n_pts[pick]); W = {k: v[pick] for k, v in w.items()}
    refs, lat, lon = R["refs"][pts], R["lat"][pts] / 1e7, R["lon"][pts] / 1e7
    own = np.repeat(np.arange(len(pick)), n_pts[pick]); end = np.cumsum(n_pts[pick]); start = np.r_[0, end[:-1]]
    ids, inv, use = np.unique(refs, return_inverse=True, return_counts=True)
    cut = use[inv] > 1; cut[start] = True; cut[end - 1] = True
    flag = np.zeros(len(ids), np.int64); i = np.searchsorted(ids, R["flag_id"]).clip(0, len(ids) - 1); ok = ids[i] == R["flag_id"]; flag[i[ok]] = R["flag"][ok]
    cp = np.nonzero(cut)[0]; same = own[cp[:-1]] == own[cp[1:]]
    a, b = cp[:-1][same], cp[1:][same]                                       # one physical piece of road: points a..b
    loop = inv[a] == inv[b]; short = loop & (b - a < 3); a, b = a[~short], b[~short]
    k, o = len(a), own[a]; m = 2 * k
    seg, brg = metres(lat[:-1], lon[:-1], lat[1:], lon[1:])                   # between consecutive points
    cs = np.r_[0, np.cumsum(seg)]; L = np.maximum(cs[b] - cs[a], .1)
    z = heights30.at(lat, lon); dz = np.diff(z); up, dn = np.r_[0, np.cumsum(np.maximum(dz, 0))], np.r_[0, np.cumsum(np.maximum(-dz, 0))]
    over = W["kind"][o] > 0; d = z[b] - z[a]                                  # a deck does not follow the ground under it
    rise, fall = np.where(over, np.maximum(d, 0), up[b] - up[a]), np.where(over, np.maximum(-d, 0), dn[b] - dn[a])
    pair = lambda f, r=None: np.stack([f, f if r is None else r], 1).ravel()
    nodes, nu = np.unique(np.r_[inv[a], inv[b]], return_inverse=True); u, v = nu[:k], nu[k:]
    E = {"u": pair(u, v), "v": pair(v, u), "length": pair(L), "rise": pair(rise, fall), "fall": pair(fall, rise)}
    fp = flag[inv]
    for name, bit in (("signals", SIGNAL), ("bumps", BUMP), ("crossings", CROSSING), ("checkpoints", CHECKPOINT), ("tolls", TOLL), ("gates", GATE)):
        c = np.r_[0, np.cumsum((fp & bit) > 0)]; E[name] = pair(c[b + 1] - c[a + 1], c[b] - c[a])     # the end node counts, the start node not
    for c in ("osm_way", "cls", "speed", "lanes", "surface_bad", "lit", "construction", "access", "access_mc", "foot_only", "foot_ok", "steps", "roundabout", "kind", "layer", "track", "limit"):
        E[c] = pair(W[c][o].astype(np.int64 if c == "osm_way" else np.float32 if c in ("speed", "lanes") else np.int16 if c == "limit" else np.int8))
    E["structure"] = (E["kind"] > 0).astype(np.int8); one = W["oneway"][o]
    E["oneway_rev_blocked"] = pair((one == -1).astype(np.int8), (one == 1).astype(np.int8))
    E["cap"] = CAP_PER_LANE[E["cls"]] * E["lanes"]
    tl_b = np.where(one == 1, 0, np.where(W["tl_b"][o] > 0, W["tl_b"][o], 0)); names, turn_lanes = pair(W["name"][o]), pair(W["tl_f"][o], tl_b)
    # shapes: the points of each physical piece, in the direction it was drawn
    cnt = b - a + 1; sh = spread(a, cnt); shapes = (np.r_[0, np.cumsum(cnt)], np.stack([R["lat"][pts][sh], R["lon"][pts][sh]], 1))
    mid_p = a + cnt // 2; mid = np.repeat(np.c_[lat[mid_p], lon[mid_p]], 2, 0)
    # places beside the road
    tree = cKDTree(np.c_[mid[::2, 0] * 111195, mid[::2, 1] * 111195 * np.cos(np.radians(mid[::2, 0]))])
    for name, (pred, r) in NEAR.items():
        P = np.array([(la, lo) for la, lo, t in R["pois"] if pred(t)]).reshape(-1, 2); c = np.zeros(k, np.int32)
        if len(P):
            hit = tree.query_ball_point(np.c_[P[:, 0] * 111195, P[:, 1] * 111195 * np.cos(np.radians(P[:, 0]))], r, workers=-1)
            np.add.at(c, np.concatenate([np.array(h, int) for h in hit]), 1)
        E[name] = pair(np.minimum(c, 100))
    low = heights30.at(mid[::2, 0], mid[::2, 1], wide=True) - heights30.at(mid[::2, 0], mid[::2, 1]) > 12       # well below its surroundings
    E["flood_prone"] = pair((low & ~over).astype(np.int8))
    # turns: every road out of the junction at the end of every road
    by = np.argsort(E["u"], kind="stable"); at = np.searchsorted(E["u"][by], np.arange(len(nodes) + 1)); deg = np.diff(at)
    n_out = deg[E["v"]]; tf = np.repeat(np.arange(m), n_out); tt = by[spread(at[E["v"]], n_out)]
    b_out, b_in = pair(brg[a], brg[b - 1] + 180), pair(brg[b - 1], brg[a] + 180)
    ang = ((b_out[tt] - b_in[tf] + 540) % 360) - 180; isu = tt == (tf ^ 1)
    drop = isu & (n_out[tf] > 1) & (E["cls"][tf] > 2) & (E["foot_only"][tf] == 0)   # no U-turns at ordinary crossings of small roads
    shut = (E["oneway_rev_blocked"] == 1) | (E["access"] == 2)
    real = np.bincount(tf[~shut[tt] & (E["v"][tt] != E["u"][tf])], minlength=m)     # drivable ways on: two or more make a junction
    q = np.nonzero(~drop)[0]; tf, tt = tf[q], tt[q]
    q2 = np.lexsort((tt, tf)); q, tf, tt = q[q2], tf[q2], tt[q2]
    T = {"from": tf.astype(np.int32), "to": tt.astype(np.int32), "angle": ang[q].astype(np.float32), "uturn": isu[q].astype(np.int8), "junction": real[tf] > 1}
    node_osm = ids[nodes]; T["banned"] = turn_bans(R["bans"], T, E["osm_way"], node_osm, E)
    first_pt = np.full(len(ids), -1, np.int64); first_pt[inv[::-1]] = np.arange(len(inv))[::-1]; np_ = first_pt[nodes]
    print(f"  graph: {m} road directions, {len(nodes)} junctions, {len(tf)} turns, {int(E['foot_only'].sum())} footpath directions")
    return {"edges": E, "turns": T, "names": names, "turn_lanes": turn_lanes, "text": R["text"], "shapes": shapes, "mid": mid,
            "node": {"osm": node_osm, "lat": lat[np_], "lon": lon[np_], "flags": flag[nodes]}}
