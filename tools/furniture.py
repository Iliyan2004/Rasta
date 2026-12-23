"""Street furniture for the 3D map, placed true to scale from the road graph and OpenStreetMap.

  * traffic signals: OSM highway=traffic_signals (and signalised crossings). At a junction every approach gets a
    pole at its stop line on the kerb (left, Pakistan drives on the left), a second one on the median side of
    divided roads, and a cantilever mast arm over roads of 3+ lanes. Mid-block signals get poles where they stand.
    Crossing directions get opposite phases, so the lights cycle like a real junction.
  * street lights: along lit roads (OSM lit=yes / lamp counts), every ~33-40 m. Avenues split into two one-way
    carriageways (most in Islamabad) carry them on the median side; other roads on the kerb; flyovers on the
    parapet. Heights 11 m (trunk / primary), 9 m (secondary / tertiary), 7.5 m (streets).
  * police checkpoints: a booth on the kerb and staggered barriers forming a chicane across the lanes.

Every item: [lat, lon, z (m above ground: decks / ramps), heading (deg, direction of travel), scale, phase].
Model frame on the client: +y forward, +x to the right of travel; a negative scale mirrors the model left-right.
"""
import math, random
import numpy as np
from scipy.spatial import cKDTree

W = 3.3
M_LAT, K = 111320.0, .832           # K: a degree of longitude in degrees of latitude, set for each area


def _len(g):
    return [0.0] + list(np.cumsum([math.hypot((b[0] - a[0]) * M_LAT, (b[1] - a[1]) * M_LAT * math.cos(math.radians(a[0])))
                                   for a, b in zip(g, g[1:])]))


def _at(g, L, s):
    """point and heading (deg) at distance s along polyline g with cumulative lengths L"""
    s = max(0.0, min(L[-1], s))
    i = max(1, int(np.searchsorted(L, s)))
    i = min(i, len(g) - 1)
    a, b = g[i - 1], g[i]; f = (s - L[i - 1]) / max(1e-6, L[i] - L[i - 1])
    p = (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
    h = math.degrees(math.atan2((b[1] - a[1]) * math.cos(math.radians(a[0])), b[0] - a[0])) % 360
    return p, h


def _off(p, h, o):
    """move o metres to the LEFT of heading h"""
    r = math.radians(h - 90)
    return (p[0] + o * math.cos(r) / M_LAT, p[1] + o * math.sin(r) / (M_LAT * math.cos(math.radians(p[0]))))


def build(eng, struct, st_mod, sigs, chk_nodes, keep, two_way, mly=(), blocked=()):
    """sigs, chk_nodes: (lat, lon) of mapped signals and checkpoints; mly: objects seen in street photos; blocked: spots inside buildings."""
    global K
    K = math.cos(math.radians(float(eng.mid[:, 0].mean())))
    E, G = eng.E, eng.geom
    m = len(E["u"])
    rnd = random.Random(7)
    out = {k: [] for k in ("lamp", "lamp2", "sig", "sigarm", "booth", "barrier")}
    zc = {}

    def zprof(e):
        if e not in zc: zc[e] = st_mod.edge_z(struct, eng, int(e))
        return zc[e]

    def z_at(e, L, s):
        z = zprof(e)
        if not z: return 0.0
        return float(np.interp(s, L, z))

    def lanes(e): return max(1, int(round(float(E["lanes"][e]))))

    def span(e):
        """lateral extent of this direction's carriageway: (right edge, left edge) as left-offsets from the way"""
        N = lanes(e)
        return (0.0, N * W) if two_way(e) else (-N * W / 2, N * W / 2)

    covered = struct["covered"]

    # ---------------------------------------------------------------- road surfaces, for clearance tests
    # every road's centreline sampled every 2 m with the half width it is drawn with (lanes + kerb line) and its height
    twin = {}
    for e in range(m - 1):
        if E["u"][e + 1] == E["v"][e] and E["v"][e + 1] == E["u"][e]: twin[e] = e + 1; twin[e + 1] = e
    P, HW, HT, EID, ZZ = [], [], [], [], []
    for e in range(m):
        if not keep[e] or E["cls"][e] > 7: continue
        g = np.asarray(G[e]); L = np.asarray(_len(G[e])); n = max(2, int(L[-1] / 2) + 1); ss = np.linspace(0, L[-1], n)
        la = np.interp(ss, L, g[:, 0]); lo = np.interp(ss, L, g[:, 1]); z = zprof(e)
        N = lanes(e); full = (2 * N if two_way(e) else N) * W
        P.append(np.c_[la * M_LAT, lo * M_LAT * K]); HW.append(np.full(n, full / 2 + .25 + .6)); HT.append(np.full(n, full / 2))
        EID.append(np.full(n, e)); ZZ.append(np.interp(ss, L, z) if z else np.zeros(n))
    if not P: return out
    P = np.vstack(P); HW = np.concatenate(HW); HT = np.concatenate(HT); EID = np.concatenate(EID); ZZ = np.concatenate(ZZ)
    rtree = cKDTree(P)
    stats = {"moved": 0, "dropped": 0}
    # spots found inside a building by the map audit (scripts: building sweep): never place anything within 10 m (a nudge along the road would often stay in the same building)
    btree = cKDTree(np.array([[a * M_LAT, b * M_LAT * K] for a, b in blocked])) if blocked else None

    def clear(q, z, e, own_ok):
        """True if point q (lat, lon) at height z is off every road surface: other roads with their kerb and a
        clearance, its own road only against the carriageway itself (kerb poles stand right at its edge)"""
        x = np.array([q[0] * M_LAT, q[1] * M_LAT * K])
        if btree is not None and btree.query_ball_point(x, 10.0): return False
        idx = np.asarray(rtree.query_ball_point(x, 16.0), dtype=int)
        if not len(idx): return True
        d = np.hypot(*(P[idx] - x).T); same = (EID[idx] == e) | (EID[idx] == twin.get(e, -1))
        near = np.abs(ZZ[idx] - z) < 2.5                       # a road on another level (deck above, ground below) doesn't count
        bad_other = ~same & near & (d < HW[idx] + .25)
        bad_own = same & near & (d < HT[idx] - .05) & (not own_ok)
        return not (bad_other.any() or bad_own.any())

    def place(kind, e, L, s, lat, scale, phase, tries):
        """put an object `lat` metres left of edge e at s; if that is on a road, try the nudges in turn
        (ds along the road, dl further away from it) and drop it if none is clear"""
        for k, (ds, dl) in enumerate(tries):
            ss = min(max(s + ds, 0.0), L[-1]); p, hd = _at(G[e], L, ss); z = z_at(e, L, ss)
            o = lat + (dl if lat > 0 else -dl if lat < 0 else 0)
            q = _off(p, hd, o)
            if clear(q, z, e, lat == 0):
                out[kind].append([*q, z, hd, scale, phase]); stats["moved"] += k > 0; return True
        stats["dropped"] += 1
        return False
    T_LAMP = [(0, 0), (0, .4), (4, 0), (-4, 0), (4, .4), (-4, .4), (8, 0), (-8, 0), (0, .9)]
    T_SIG = [(0, 0), (0, .5), (-3, 0), (-3, .5), (-6, 0), (-6, .6), (-9, 0), (0, 1.0), (-12, .5)]
    T_BOOTH = [(0, 0), (0, 1), (5, 0), (-5, 0), (5, 1), (-5, 1), (10, 0), (-10, 0), (0, 2)]

    # Mapillary: objects detected in real street photos (tools/source/mapillary_features.json)
    # a road with a real street light photographed beside it (nearest road within 15 m, same level) is lit
    lit_seen = set()
    for la, lo, v in mly:
        if not v.startswith("object--street-light"): continue
        d, i = rtree.query([la * M_LAT, lo * M_LAT * K])
        if d < 15 + HT[i]: lit_seen.add(int(EID[i])); lit_seen.add(twin.get(int(EID[i]), -1))
    stats["mly_lit_roads"] = 0

    # ---------------------------------------------------------------- street lights
    for e in range(m):
        if not keep[e] or covered[e]: continue
        cls = int(E["cls"][e])
        # lit: tagged lit / lamps mapped, or a main road (class < 4) not tagged unlit, the routing engine's rule too
        rule = E["lit"][e] != 0 and (E["lit"][e] > 0 or E["street_lamps"][e] > 0 or cls < 4)
        if cls > 7 or not (rule or e in lit_seen): continue    # photos beat tags: a lamp seen there means it is lit
        stats["mly_lit_roads"] += not rule
        g = G[e]; L = _len(g); T = L[-1]
        spacing = 40.0 if cls <= 3 else 33.0
        n = int(round(T / spacing))
        if n < 1: continue
        h_pole = 11.0 if cls <= 2 else 9.0 if cls <= 4 else 7.5
        N, two = lanes(e), two_way(e)
        for i in range(n):
            s = (i + .5) * T / n
            p, hd = _at(g, L, s); z = z_at(e, L, s)
            if z < -.3: continue                               # underpass floor: lit by its walls, not poles
            deck = z > .3
            half = (2 * N if two else N) * W / 2
            pad = .15 if deck else 1.0
            if two and N >= 2 and cls <= 3:                    # wide two-way road with no median: kerb poles, alternating sides
                sd = 1 if i % 2 == 0 else -1
                place("lamp", e, L, s, sd * (half + pad), sd * h_pole / 10, 0, T_LAMP); continue
            if not two and cls <= 4:                           # one carriageway of a divided avenue: median side
                if not place("lamp", e, L, s, -(half + pad), -h_pole / 10, 0, T_LAMP):      # no room between the halves: at the kerb
                    place("lamp", e, L, s, half + pad, h_pole / 10, 0, T_LAMP)
            else:                                              # kerb side, arm over the road
                place("lamp", e, L, s, half + pad, h_pole / 10, 0, T_LAMP)

    # ---------------------------------------------------------------- traffic signals
    # graph nodes: coordinates from edge ends; degree counts physical roads
    nodes = {}
    for e in range(m):
        nodes.setdefault(int(E["u"][e]), G[e][0]); nodes.setdefault(int(E["v"][e]), G[e][-1])
    nid = np.array(list(nodes.keys())); nxy = np.array([[nodes[k][0] * M_LAT, nodes[k][1] * M_LAT * K] for k in nid])
    ntree = cKDTree(nxy)
    deg = {}
    for e in range(m):
        if keep[e] and E["cls"][e] <= 7:
            for n in (int(E["u"][e]), int(E["v"][e])): deg[n] = deg.get(n, 0) + 1
    drivable = lambda e: not E["oneway_rev_blocked"][e] and E["cls"][e] <= 7
    mid = eng.mid; mtree = cKDTree(np.c_[mid[:, 0] * M_LAT, mid[:, 1] * M_LAT * K])

    # merge signal nodes of one junction (OSM often tags each approach)
    sites = []
    for p in sigs:
        for s in sites:
            if math.hypot((p[0] - s[0]) * M_LAT, (p[1] - s[1]) * M_LAT * K) < 25: break
        else: sites.append(p)

    # real traffic lights from photos: cluster detections (40 m) and add every junction OSM doesn't tag
    tl = np.array([[la * M_LAT, lo * M_LAT * K] for la, lo, v in mly if v.startswith("object--traffic-light")
                   and "pedestrians" not in v and "cyclists" not in v]).reshape(-1, 2)
    stats["mly_signal_sites"] = 0
    if len(tl):
        tt = cKDTree(tl); lab = -np.ones(len(tl), int); c = 0
        for i in range(len(tl)):
            if lab[i] >= 0: continue
            st = [i]; lab[i] = c
            while st:
                j = st.pop()
                for k in tt.query_ball_point(tl[j], 40):
                    if lab[k] < 0: lab[k] = c; st.append(k)
            c += 1
        for k in range(c):
            cx = tl[lab == k].mean(0)
            if any(math.hypot(cx[0] - s_[0] * M_LAT, cx[1] - s_[1] * M_LAT * K) < 60 for s_ in sites): continue
            J = [int(nid[i]) for i in ntree.query_ball_point(cx, 45) if deg.get(int(nid[i]), 0) >= 3]
            if not J: continue                                 # only junctions: a lone detection may be a pedestrian light
            n0 = min(J, key=lambda n: (nodes[n][0] * M_LAT - cx[0]) ** 2 + (nodes[n][1] * M_LAT * K - cx[1]) ** 2)
            sites.append(tuple(nodes[n0])); stats["mly_signal_sites"] += 1

    def pole_set(e, L, s, phase):
        lo, hi = span(e); N = lanes(e)
        place("sigarm" if N >= 3 else "sig", e, L, s, hi + 1.0, 1.0, phase, T_SIG)
        if not two_way(e) and N >= 2:                          # divided road: a second pole on the median
            place("sig", e, L, s, lo - 1.0, -1.0, phase, T_SIG)

    for c in sites:
        cx = [c[0] * M_LAT, c[1] * M_LAT * K]
        J = {int(nid[i]) for i in ntree.query_ball_point(cx, 24) if deg.get(int(nid[i]), 0) >= 3}
        base = rnd.uniform(0, 50); h0 = None
        if J:                                                  # junction: every approach, at its stop line
            for n in J:
                for e in eng.in_edges.get(n, []):
                    if not drivable(e) or int(E["u"][e]) in J: continue
                    g = G[e]; L = _len(g); T = L[-1]
                    _, hd = _at(g, L, T)
                    if h0 is None: h0 = hd
                    cross = abs(math.sin(math.radians(hd - h0))) > .7
                    pole_set(e, L, max(T * .4, T - 9.0), (base + (25 if cross else 0)) % 50)
        else:                                                  # mid-block (pedestrian) signal
            for i in mtree.query_ball_point(cx, 120):
                e = int(i)
                if not drivable(e): continue
                g = G[e]; L = _len(g)
                d = [math.hypot((a[0] - c[0]) * M_LAT, (a[1] - c[1]) * M_LAT * K) for a in g]
                j = int(np.argmin(d))
                if d[j] > 8: continue
                pole_set(e, L, max(0.0, L[j] - 3.0), base)

    # ---------------------------------------------------------------- police checkpoints
    spots = []
    for e in np.nonzero(E["checkpoints"] > 0)[0]:
        if drivable(int(e)): spots.append((int(e), None))
    for p in chk_nodes:
        for i in mtree.query_ball_point([p[0] * M_LAT, p[1] * M_LAT * K], 60):
            if drivable(int(i)): spots.append((int(i), p))
    done = []
    for e, p in spots:
        g = G[e]; L = _len(g); T = L[-1]
        if p is not None:
            d = [math.hypot((a[0] - p[0]) * M_LAT, (a[1] - p[1]) * M_LAT * K) for a in g]; s = L[int(np.argmin(d))]
        else: s = T / 2
        c, hd = _at(g, L, s)
        if any(math.hypot((c[0] - a[0]) * M_LAT, (c[1] - a[1]) * M_LAT * K) < 50 and abs(((hd - b) + 180) % 360 - 180) < 60
               for a, b in done): continue
        done.append((c, hd))
        z = z_at(e, L, s); lo, hi = span(e); w = hi - lo
        if not place("booth", e, L, s, hi + 2.6, 1.0, 0, T_BOOTH): continue
        # chicane: barriers from the kerb 8 m before, from the median side 8 m after, always leaving one lane open
        for k in range(max(1, int((w - W) // 2.3))):
            for ds, side in ((-8.0, 1), (8.0, -1)):
                q, h2 = _at(g, L, s + ds)
                o = hi - 1.2 - k * 2.3 if side > 0 else lo + 1.2 + k * 2.3
                out["barrier"].append([*_off(q, h2, o), z_at(e, L, s + ds), h2, 1.0, 0])
    return {k: [[round(v, 7) if i < 2 else round(v, 2) for i, v in enumerate(r)] for r in rows] for k, rows in out.items()}
