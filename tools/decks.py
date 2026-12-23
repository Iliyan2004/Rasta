"""Merged flyover decks: the raised parts of all roads, joined into one continuous surface wherever decks touch at
about the same height (forks, merges, consecutive pieces, ramps joining), kept apart where they cross at different
levels. Each merged deck is triangulated with a height at every vertex (from the nearest deck centre line), and its
outline is returned so walls and parapets follow the real outer edge only. The client draws these instead of
building every OSM piece separately, so pieces can never end square, overlap or step at a joint.

Output: [[verts [[lat, lon, z]...], tris [i, j, k, ...], rings [[i...]...]], ...]"""
import math
import numpy as np
import shapely
import shapely.ops
from shapely.geometry import LineString, Point

LAT0, LON0, KX, KY = 33.69, 73.05, 92600.0, 111320.0


def origin(lat, lon):
    """Everything below is worked out in metres from this point: call it with the middle of the area first."""
    global LAT0, LON0, KX
    LAT0, LON0, KX = lat, lon, math.cos(math.radians(lat)) * 111320.0


LANE_W = 3.3
RAISED = .3


def _raised_parts(c, z):
    """stretches with z > RAISED, cut where they cross it: [(coords, zs)]"""
    out, cur, cz = [], [], []
    for i in range(len(c)):
        if z[i] > RAISED: cur.append(c[i]); cz.append(z[i])
        if i == len(c) - 1: break
        a, b = z[i] > RAISED, z[i + 1] > RAISED
        if a != b:
            t = (RAISED - z[i]) / (z[i + 1] - z[i]); p = [c[i][0] + (c[i + 1][0] - c[i][0]) * t, c[i][1] + (c[i + 1][1] - c[i][1]) * t]
            if a: cur.append(p); cz.append(RAISED); out.append((cur, cz)); cur, cz = [], []
            else: cur, cz = [p], [RAISED]
    if len(cur) > 1: out.append((cur, cz))
    return out


def build(rows):
    P = []                                                       # (line xy, cumulative dist, z, hw)
    for c, N, two, cls, t_0, t_1, z, covered in rows:
        if not z or max(z) <= RAISED: continue
        hw = ((2 * N if two else N) * LANE_W) / 2 + .3
        for cc, zz in _raised_parts(c, z):
            xy = [((p[1] - LON0) * KX, (p[0] - LAT0) * KY) for p in cc]
            d = [0.0]
            for a, b in zip(xy, xy[1:]): d.append(d[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
            if d[-1] < .5: continue
            P.append((LineString(xy), np.array(d), np.array(zz, float), hw))
    if not P:
        return []
    lines = np.array([p[0] for p in P], dtype=object)
    foot = shapely.buffer(lines, np.array([p[3] for p in P]), quad_segs=4, cap_style="flat", join_style="round")
    tree = shapely.STRtree(foot)

    def z_at(i, pt):
        ln, d, zz, _ = P[i]
        s = ln.project(pt)
        return float(np.interp(s, d, zz))

    # pairs that touch: same level (heights within 2 m where they meet) join; different levels conflict
    a, b = tree.query(foot, predicate="intersects")
    m = a < b; a, b = a[m], b[m]
    parent = list(range(len(P)))
    def find(x):
        while parent[x] != x: parent[x] = parent[parent[x]]; x = parent[x]
        return x
    members = {i: {i} for i in range(len(P))}
    conflict = set()
    same = []
    for i, j in zip(a, b):
        ov = foot[i].intersection(foot[j])
        if ov.is_empty: continue
        # heights must agree all along the overlap (a road beside a deck may match at one point and part ways after)
        pts = [ov.representative_point()]
        for g in ([ov] if ov.geom_type == "Polygon" else [x for x in getattr(ov, "geoms", []) if x.geom_type == "Polygon"]):
            cs = list(g.exterior.coords); step = max(1, len(cs) // 12); pts += [Point(c) for c in cs[::step]]
        dz = max(abs(z_at(i, q) - z_at(j, q)) for q in pts)
        if dz < 1.2: same.append((dz, i, j))                       # only decks at the same height join (no step inside a deck)
        else: conflict.add((min(i, j), max(i, j)))
    same.sort()
    for _, i, j in same:
        ri, rj = find(i), find(j)
        if ri == rj: continue
        if any((min(x, y), max(x, y)) in conflict for x in members[ri] for y in members[rj]): continue   # would fold two levels together
        parent[rj] = ri; members[ri] |= members.pop(rj)

    def z_blend(mem_lines, pt):
        # height blended from every member deck close by (inverse distance), so where decks meet the surface is smooth
        best, bd = None, 1e18
        for q in mem_lines:
            d = P[q][0].distance(pt)
            if d < bd: bd, best = d, q
        if best is None: return 0.0
        z0 = z_at(best, pt); ws = zs = 0.0
        for q in mem_lines:                                     # blend only with decks at about the same height
            d = P[q][0].distance(pt)
            if d <= P[q][3] + 1.5:
                zq = z_at(q, pt)
                if abs(zq - z0) < 2.5: w = 1.0 / (d + 1.5) ** 2; ws += w; zs += w * zq   # same level: blend (a slope, never a step)
        return zs / ws if ws else z0

    out, outlines = [], []
    for root, mem in members.items():
        mem = sorted(mem)
        # close the hairline slits and notches left where pieces' square ends meet at an angle (grow, then shrink back)
        poly = shapely.union_all(foot[mem]).buffer(.25, quad_segs=3, join_style="round").buffer(-.25, quad_segs=3, join_style="round").simplify(.2)
        polys = [poly] if poly.geom_type == "Polygon" else [g for g in getattr(poly, "geoms", []) if g.geom_type == "Polygon"]
        mtree = shapely.STRtree(lines[mem])
        for pg in polys:
            if pg.area < 4: continue
            pg = shapely.segmentize(pg, 4.0)                         # heights vary along a deck: vertices every 4 m
            tris = shapely.constrained_delaunay_triangles(pg)
            idx, verts, T = {}, [], []
            def vid(x, y):
                k = (round(x, 2), round(y, 2))
                if k not in idx:
                    pt = Point(x, y)
                    cand = [mem[n] for n in mtree.query(pt.buffer(25))] or [mem[n] for n in np.atleast_1d(mtree.query_nearest(pt, return_distance=False))]
                    idx[k] = len(verts); verts.append([round(y / KY + LAT0, 7), round(x / KX + LON0, 7), round(z_blend(cand, pt), 2)])
                return idx[k]
            for t in tris.geoms:
                cs = list(t.exterior.coords)[:3]
                if t.area < .01: continue
                T += [vid(*cs[0]), vid(*cs[1]), vid(*cs[2])]
            rings = [[vid(x, y) for x, y in list(r.coords)[:-1]] for r in [pg.exterior, *pg.interiors]]
            out.append([verts, T, rings]); outlines.append((pg, verts, mem))
    # an outline edge with another deck continuing just beyond it at about the same height is a joint, not an edge:
    # flag it open so no wall or parapet goes up across the road there
    otree = shapely.STRtree([o[0] for o in outlines])
    for di, (pg, verts, _m) in enumerate(outlines):
        ring_open = []
        for ring in out[di][2]:
            fl = []
            for i in range(len(ring)):
                a_, b_ = verts[ring[i]], verts[ring[(i + 1) % len(ring)]]
                ax, ay = (a_[1] - LON0) * KX, (a_[0] - LAT0) * KY; bx, by = (b_[1] - LON0) * KX, (b_[0] - LAT0) * KY
                mx, my = (ax + bx) / 2, (ay + by) / 2; L = math.hypot(bx - ax, by - ay) or 1
                zm = (a_[2] + b_[2]) / 2; op = 0
                probes = [Point(mx + (by - ay) / L * 1.2 * sgn, my - (bx - ax) / L * 1.2 * sgn) for sgn in (1, -1)]
                if all(pg.contains(q) for q in probes): op = 1          # deck on both sides: a slit, not an outer edge
                mid = Point(mx, my)
                if not op:                                           # another deck within 1.5 m of this edge at about this height
                    for oj in otree.query(mid.buffer(2.0), predicate="intersects"):
                        if oj == di: continue
                        opg, om = outlines[oj][0], outlines[oj][2]
                        q = shapely.ops.nearest_points(opg, mid)[0]
                        if abs(z_blend(om, q) - zm) < 1.2: op = 1; break
                fl.append(op)
            ring_open.append(fl)
        out[di].append(ring_open)
    return out
