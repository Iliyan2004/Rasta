"""All of Pakistan on a phone. The whole road network lies on disk, packed area by area (data/roads.bin, made by
tools/packroads.py), and is never loaded whole; what is in memory is a window of it: the main roads of the entire country, plus every street of the areas you are in, look at or
drive to. A trip from Karachi to Gilgit is one search over one network. When you ask for somewhere new, the next window is built
in a second or two and takes over; questions already being answered finish on the old one.

Roads have a fixed number (gid) in the files and a local one inside a window (e). Everything that is remembered (learned speeds,
reports, the route you are driving) uses the fixed number.
"""
import gc, json, math, os, threading, time, weakref, zlib
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import numpy as np
import clock
from pack import Pack, unfold
from paths import D

NEED_M, LOAD_M = 4000.0, 11000.0        # streets must be there this far around a point; load them this far
CAP_PER_LANE = np.array([1900, 1700, 1300, 1000, 850, 600, 500, 300], np.float32)      # vehicles an hour, per road class
MOST = 330_000                          # physical roads in one window (each is two directions): what an iPhone 12 holds easily


class Column:
    """Text per road: names[e]."""
    def __init__(self, text, number): self.text, self.number = text, number
    def __getitem__(self, e): return self.text[int(self.number[e])]
    def __len__(self): return len(self.number)


class Shapes:
    """Road shapes: shapes[e] -> [(lat, lon), ...]. Only the forward direction is kept: where it starts, then steps of a millionth of a degree (11 cm)."""
    def __init__(self, at, step, start): self.at, self.step, self.start = at, step, start
    def __len__(self): return 2 * len(self.start)

    def __getitem__(self, e):
        k = e >> 1; a, b = self.start[k].tolist(); g = [(a / 1e6, b / 1e6)]
        for x, y in self.step[self.at[k]:self.at[k + 1]].tolist(): a += x; b += y; g.append((a / 1e6, b / 1e6))
        return g[::-1] if e & 1 else g

    def __iter__(self): return (self[e] for e in range(len(self)))

    def positions(self, cell=250.0):
        """(middle of every road, road of every point, Squares with points ~25 m apart along all roads): where a position finds its street."""
        import cch_router
        from grid import Squares
        mid, own, xy, key, first, lo, side = cch_router.positions(self.start.ravel(), self.at[:-1], np.diff(self.at), self.step, cell)
        return mid.reshape(-1, 2), own, Squares(xy.reshape(-1, 2), key, first, lo, side, cell)

    def measure(self):
        """(length of every road in metres, direction in degrees at its start and at its end), forward."""
        own = np.repeat(np.arange(len(self.start)), np.diff(self.at)); first, last = self.at[:-1], self.at[1:] - 1; d = self.step.astype(np.float32); c = np.cumsum(self.step[:, 0], dtype=np.int64)
        la = self.start[own, 0] + c - (c[first] - self.step[first, 0])[own] - self.step[:, 0] / 2                      # the middle of every step
        y = d[:, 0] * .111195; x = d[:, 1] * (.111195 * np.cos(np.radians(la / 1e6))).astype(np.float32)
        def turn(i, j):                                                                              # a first step of a few centimetres has no direction: take the next one with it
            j = np.minimum(j, len(x) - 1); j = np.where((x[i] ** 2 + y[i] ** 2 < .25) & (j >= first) & (j <= last), j, i); more = j != i; return np.degrees(np.arctan2(x[i] + x[j] * more, y[i] + y[j] * more))
        return np.maximum(np.bincount(own, np.hypot(x, y), len(self.start)), .1).astype(np.float32), turn(first, first + 1), turn(last, last - 1)


def spread(start, count):
    """[start0, start0+1, ... (count0 of them), start1, ...] as one array."""
    n = int(count.sum()); at = np.r_[0, np.cumsum(count)[:-1]]
    return np.arange(n) - np.repeat(at - start, count)


class World:
    FAMILY = ("car", "mc", "bike", "foot")

    def __init__(self):
        self.pack = Pack(os.path.join(D, "roads.bin")); m = self.meta = self.pack.meta; self.n_roads, self.n_nodes, self.text = m["roads"], m["nodes"], m["text"]
        with open(os.path.join(D, "roads.bin"), "rb") as fh: self.stamp = f"{zlib.crc32(fh.read(1 << 20)):08x}{os.path.getsize(fh.name) & 0xffff:04x}"      # phones with the same map have the same road numbers
        self.tiles = np.array(m["tiles"])                                                       # south, west, north, east, first road, end
        self.backbone = np.cumsum(self.pack(0, "road"))      # block 0 holds the main roads, block i + 1 the other roads of tile i
        self.lock, self.used, self.eng = threading.Lock(), {}, None                             # tile -> when it was last asked for
        self.key = (np.zeros(0, int), None); self.old = lambda: None; threading.Thread(target=self.tidy, daemon=True).start()

    # ---------------- which areas
    def around(self, lat, lon, r):
        """Tiles within r metres of a point."""
        t = self.tiles; k = 111195 * math.cos(math.radians(lat))
        dy = np.maximum(np.maximum(t[:, 0] - lat, lat - t[:, 2]), 0) * 111195; dx = np.maximum(np.maximum(t[:, 1] - lon, lon - t[:, 3]), 0) * k
        d = np.hypot(dy, dx); o = np.argsort(d); return [int(i) for i in o if d[i] <= r]

    def covers(self, points, r=NEED_M):
        have = set(self.key[0].tolist()); return self.eng is not None and all(set(self.around(la, lo, r)) <= have for la, lo in points)

    def ensure(self, points, r=LOAD_M):
        """The engine for a question about these points: the current one if it knows the streets there, else a new window."""
        now = time.time(); need = NEED_M if r == LOAD_M else r
        if self.covers(points, need):
            for la, lo in points:
                for i in self.around(la, lo, need): self.used[i] = now
            return self.eng
        with self.lock:
            if self.covers(points, need): return self.eng
            size = lambda i: int(self.tiles[i, 5] - self.tiles[i, 4]); room = MOST - len(self.backbone); want = []
            must = [i for la, lo in points for i in self.around(la, lo, need)]
            more = [i for la, lo in points for i in self.around(la, lo, r)]
            old = sorted((i for i in self.key[0].tolist()), key=lambda i: -self.used.get(i, 0))  # then the areas used last
            for k, i in enumerate(must + more + old):
                if i in want: continue
                if k >= len(must) and room < size(i): continue
                want.append(i); room -= size(i)
            for i in must: self.used[i] = now
            with clock.part(f"build {len(want)} areas"): self.build(want)
            return self.eng

    # ---------------- one window
    def build(self, tiles):
        from core import Engine
        t = np.array(sorted(tiles), int)
        if self.eng is not None: self.eng.fast.cache.clear(); self.old = weakref.ref(self.eng)   # room for the new one
        self.eng = Engine(self.window(t)); self.key = (t, None)

    def tidy(self):
        """Gives memory back: the window before this one, once the last question to it is answered (an engine and its parts point at each other, so
        Python alone would find that out much later), and what the router has not needed for a while."""
        while True:
            time.sleep(5)
            if self.eng is not None: self.eng.fast.tidy()
            if self.old() not in (None, self.eng) and not self.lock.locked(): gc.collect()

    def own(self, i):
        """The roads of a tile that are no main roads."""
        a, b = self.tiles[i, 4:6].astype(int); x, y = np.searchsorted(self.backbone, (a, b)); keep = np.ones(b - a, bool); keep[self.backbone[x:y] - a] = False; return a + np.nonzero(keep)[0]

    def columns(self, blocks):
        """{column: [one array per block]}, unpacked on several cores at once."""
        names = [n for n in self.pack.cols if n not in ("road", "road_osm_way")]
        with clock.part("unpack"): got = iter(self.pack.many([(b, n) for n in names for b in blocks]))
        return {n: [next(got) for _ in blocks] for n in names}

    def window(self, tiles, only=None):
        """The network of these tiles plus all main roads; only=(a, b): nothing but the roads with these numbers. Roads keep the order of the files."""
        blocks = [0] + [int(i) + 1 for i in tiles]; C = self.columns(blocks); num = np.concatenate([self.backbone] + [self.own(i) for i in tiles]); o = np.argsort(num)
        if only: o = o[slice(*np.searchsorted(num[o], only))]
        pairs = num[o]; eo = np.stack([o * 2, o * 2 + 1], 1).ravel()
        gid = np.stack([pairs * 2, pairs * 2 + 1], 1).ravel(); m = len(gid); back_way = np.arange(m) ^ 1
        # junctions: every block has a list of its own; the same one can be in several
        ends, ids, first = [], C["node"], 0
        for code, n in zip(C["new"], ids): fresh = code == 0; k = np.cumsum(fresh) - fresh; ends.append(np.where(fresh, k, k - code) + first); first += len(n)
        ids = np.concatenate(ids); nodes, pick, inv = np.unique(ids, return_index=True, return_inverse=True); node = lambda n: np.concatenate(C["node_" + n])[pick]; lat, lon, many = node("lat"), node("lon"), node("many") > 0
        u = inv[np.concatenate(ends)][eo].astype(np.int32); v = u[back_way]; a, b = u[::2], v[::2]
        # shapes: the last step ends at the junction, the others are kept as what they differ from the straight line
        n = np.concatenate(C["steps"]); s0 = np.r_[0, np.cumsum(n)]; near = [((x[b] - x[a]) // np.maximum(n[o], 1)).astype(np.int32) for x in (lat, lon)]; at = np.r_[0, np.cumsum(n[o], dtype=np.int64)]; step = np.empty((len(n[o]) and int(at[-1]), 2), np.int16)
        q = spread((s0 - np.arange(len(s0)))[:-1][o], n[o] - 1); rest = np.ones(len(step), bool); rest[at[1:] - 1] = False; own = np.repeat(np.arange(len(o)), n[o] - 1)
        for j, (c, x) in enumerate(((C["dlat"], lat), (C["dlon"], lon))):
            d = (unfold(np.concatenate(c))[q] + near[j][own]).astype(np.int16); step[rest, j] = d; step[at[1:] - 1, j] = x[b] - x[a] - np.bincount(own, d, len(o)).astype(np.int64)
        shapes = Shapes(at, step, np.stack([lat[a], lon[a]], 1).astype(np.int64)); side = ThreadPoolExecutor(1); found = side.submit(shapes.positions); side.shutdown(wait=False)      # next to the rest, on another core
        E = {k: np.repeat(np.concatenate(C["road_" + k])[o], 2) for k in self.meta["road"]}; edge = lambda n: np.concatenate(C[n])[eo]
        E.update((k, edge("edge_" + k)) for k in self.meta["edge"]); E["u"], E["v"], E["fall"] = u, v, E["rise"][back_way]
        for k, x in E.items():
            if x.dtype == np.float16: E[k] = x.astype(np.float32)
        L, out, into = shapes.measure(); E["length"] = np.repeat(L, 2); E["cap"] = CAP_PER_LANE[E["cls"]] * E["lanes"].astype(np.float32)
        for k in ("sig_cycle", "sig_green", "uturn_extra"): E[k] = np.zeros(m, np.float32)
        for g, k, x in self.meta["survey"]:                                                       # measured on the street
            i = int(np.searchsorted(gid, g))
            if i < m and gid[i] == g: E[k][i] = x
        # turns: every road out of the junction at the end of every road, but no U-turns at ordinary crossings of small roads
        deg = np.bincount(u, minlength=len(nodes)); by = np.argsort(u, kind="stable"); n = deg[v]; tf = np.repeat(np.arange(m, dtype=np.int32), n); to = by[spread(np.r_[0, np.cumsum(deg)][v], n)].astype(np.int32)
        uturn = to == tf ^ 1; ok = ~uturn | ~(many[v] & (E["cls"] > 2) & (E["foot_only"] == 0))[tf]; tf, to, uturn = tf[ok], to[ok], uturn[ok]; leave, come = np.stack([out, into + 180], 1).ravel(), np.stack([into, out + 180], 1).ravel()
        banned = np.zeros(len(tf), bool); f, t = (np.searchsorted(gid, x).clip(0, m - 1) for x in self.meta["banned"]); ok = (gid[f] == self.meta["banned"][0]) & (gid[t] == self.meta["banned"][1])
        i = np.searchsorted(tf.astype(np.int64) * m + to, f[ok] * m + t[ok]); banned[i] = True
        w = E.pop("way_ok"); mid, own, grid = found.result()
        return {"gid": gid, "edges": E, "node": {"id": nodes}, "shapes": shapes, "mid": mid, "names": Column(self.text, np.repeat(np.concatenate(C["road_name"])[o], 2)), "turn_lanes": Column(self.text, edge("edge_turn_lanes")),
                "struct": {"h": node("h").astype(np.float32), "covered": E["covered"]}, "order": np.argsort(edge("rank")).astype(np.uint32),
                "turns": {"from": tf, "to": to, "angle": np.round((leave[to] - come[tf] + 540) % 360 - 180).astype(np.float32), "uturn": uturn.astype(np.uint8), "junction": edge("edge_junction")[tf] > 0, "banned": banned},
                "sig_at_v": (node("signal") > 0)[v], "usable": {k: (w >> i & 1) > 0 for i, k in enumerate(self.FAMILY)},
                "connected": {k: (w >> (i + 4) & 1) > 0 for i, k in enumerate(self.FAMILY)}, "snap_road": own, "snap": grid, "state": self.state()}

    def state(self):
        if not hasattr(self, "_state"):
            from live import State
            self._state = State(self)
        return self._state

    @lru_cache(8)
    def keys(self, block):
        """What was learned is saved under OpenStreetMap's number of the way and the two ends, so it survives an update of the map: (road numbers, way, ends)."""
        num = self.backbone if not block else self.own(block - 1); code = self.pack(block, "new"); fresh = code == 0; k = np.cumsum(fresh) - fresh
        return num, self.pack(block, "road_osm_way"), np.stack([self.pack(block, "node_lat"), self.pack(block, "node_lon")], 1)[np.where(fresh, k, k - code)]

    def osm_key(self, gid):
        p = gid >> 1; i = int(np.searchsorted(self.backbone, p)); main = i < len(self.backbone) and self.backbone[i] == p; num, way, ends = self.keys(0 if main else int(np.searchsorted(self.tiles[:, 5], p, "right")) + 1)
        i = int(np.searchsorted(num, p)); (a, b), (c, d) = ends[2 * i + (gid & 1)].tolist(), ends[2 * i + 1 - (gid & 1)].tolist(); return f"{way[i]}:{a},{b}:{c},{d}"

    def find_keys(self, keys):
        """{saved key: gid} for the ones that still exist."""
        want = np.unique([int(k.split(":")[0]) for k in keys]); out = {}
        for block in range(len(self.tiles) + 1):
            hit = np.nonzero(np.isin(self.pack(block, "road_osm_way"), want))[0]
            for p in self.keys(block)[0][hit].tolist() if len(hit) else ():
                for g in (2 * p, 2 * p + 1):
                    k = self.osm_key(g)
                    if k in keys: out[k] = g
        return out
