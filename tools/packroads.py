"""The road network -> data/roads.bin (engine/world.py reads it). One block per area, and one with the main roads of the whole country.

What the phone can work out again is not written: the length of a road and the angles of a turn (from its shape), which roads meet
(from the junctions), the last step of a shape (it ends where the next junction is) and which U-turns are left out.
"""
import multiprocessing as mp, os, time
import numpy as np
import pack
from world import spread


def block(job):
    return [(pack.planes(a, step), len(a)) for a, step in job]


def write(C, meta, path):
    """C: road_* (one per road), edge_* (one per direction, without v and fall), node_lat and node_lon (millionths of a degree),
    node_h, node_signal, shape_at and shape_step (16 bit), rank, backbone (road numbers), tiles, turn_from, turn_to, turn_flag (1 U-turn, 2 junction, 4 forbidden)."""
    t = time.time(); u = C["edge_u"]; m = len(u); k = m // 2; tiles = C["tiles"]; f, to, fl = C["turn_from"], C["turn_to"], C["turn_flag"]
    deg = np.bincount(u); foot, cls = np.repeat(C["road_foot_only"], 2), np.repeat(C["road_cls"], 2); v = u[np.arange(m) ^ 1]
    # the turns, worked out the way the phone does it, must be the ones that are there
    n = deg[v]; by = np.argsort(u, kind="stable"); at = np.r_[0, np.cumsum(deg)]; F = np.repeat(np.arange(m), n); T = by[spread(at[v], n)]; keep = ~((T == F ^ 1) & (n[F] > 1) & (cls[F] > 2) & (foot[F] == 0)); F, T = F[keep], T[keep]
    assert np.array_equal(F, f) and np.array_equal(T, to) and np.array_equal(fl & 1, T == F ^ 1), "turns"
    junction = np.zeros(m, np.int8); junction[f[fl & 2 > 0]] = 1; assert np.array_equal(junction[f], fl >> 1 & 1), "junctions"
    main = np.zeros(k, bool); main[C["backbone"]] = True; parts = [C["backbone"].astype(np.int64)] + [np.arange(int(a), int(b))[~main[int(a):int(b)]] for a, b in tiles[:, 4:6]]
    # junctions get their number in the order in which the roads need them, so that neighbours in the file are neighbours on the map
    both = lambda p: np.stack([p * 2, p * 2 + 1], 1).ravel(); s = np.concatenate([u[both(p)] for p in parts]); ids, first = np.unique(s, return_index=True); o = np.argsort(first); num = np.empty(len(deg), np.int32); num[ids[o]] = np.arange(len(o)); real = ids[o]
    road, edge = [n for n in C if n.startswith("road_") and n != "road_length"], [n for n in C if n.startswith("edge_") and n != "edge_u"]
    node = [("lat", True), ("lon", True), ("h", False), ("signal", False)]; many = (deg > 1).astype(np.int8); step_n = np.diff(C["shape_at"]).astype(np.int32); st = C["shape_step"].astype(np.int64); la, lo = C["node_lat"].astype(np.int64), C["node_lon"].astype(np.int64)
    cols = [(n, C[n].dtype.str, n in ("road_osm_way", "road_name")) for n in road] + [(n, C[n].dtype.str, False) for n in edge] + [("edge_junction", "|i1", False), ("rank", "<i4", True), ("new", "<i4", False), ("node", "<i4", True), ("node_many", "|i1", False)]
    cols += [("node_" + n, C["node_" + n].dtype.str, s) for n, s in node] + [("road", "<i4", False), ("steps", "<i4", False), ("dlat", "<i2", False), ("dlon", "<i2", False)]
    def jobs():
        for p in parts:
            e = both(p); s = num[u[e]]; ids, first, inv = np.unique(s, return_index=True, return_inverse=True); o = np.argsort(first); loc = np.empty(len(o), np.int32); loc[o] = np.arange(len(o)); s = loc[inv]; new = np.zeros(len(s), np.int32); new[first] = 1
            code = np.where(new > 0, 0, np.cumsum(new) - s); N = ids[o]; q = real[N]; n = step_n[p]; a, b = u[p * 2], u[p * 2 + 1]
            i = spread(C["shape_at"][p].astype(np.int64), n); own = np.repeat(np.arange(len(p)), n); last = np.zeros(len(i), bool); last[np.cumsum(n) - 1] = True
            d = [pack.fold((st[i, j] - ((x[b] - x[a]) // np.maximum(n, 1))[own])[~last].astype(np.int16)) for j, x in enumerate((la, lo))]
            yield [(C[n][p], n in ("road_osm_way", "road_name")) for n in road] + [(C[n][e], False) for n in edge] + [(junction[e], False), (C["rank"][e], True), (code.astype(np.int32), False), (N.astype(np.int32), True), (many[q], False)] + [(C["node_" + n][q], s) for n, s in node] + [((np.diff(p, prepend=0) if p is parts[0] else p[:0]).astype(np.int32), False), (n, False)] + [(x, False) for x in d]
    with mp.get_context("fork").Pool(os.cpu_count()) as pool: B = pool.map(block, jobs(), chunksize=4)
    ban = fl & 4 > 0; sig = np.nonzero(C["node_signal"] > 0)[0]
    meta = dict(meta, roads=k, nodes=len(real), tiles=tiles.tolist(), banned=[f[ban].tolist(), to[ban].tolist()], signals=np.c_[la[sig], lo[sig]].tolist(), road=[n[5:] for n in road if n not in ("road_name", "road_osm_way")], edge=[n[5:] for n in edge if n != "edge_turn_lanes"])
    pack.write(path, cols, B, meta); size = {n: 0 for n, *_ in cols}
    for b in B:
        for (n, *_), (x, _) in zip(cols, b): size[n] += len(x)
    print(f"  roads.bin: {os.path.getsize(path) / 1e6:.0f} MB, {time.time() - t:.0f} s;", ", ".join(f"{n} {s / 1e6:.1f}" for n, s in sorted(size.items(), key=lambda x: -x[1])[:16]))
