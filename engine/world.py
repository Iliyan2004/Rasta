"""All of Pakistan on a phone. The whole road network lies on disk (data/roads/, read straight from the files, never loaded whole);
what is in memory is a window of it: the main roads of the entire country, plus every street of the areas you are in, look at or
drive to. A trip from Karachi to Gilgit is one search over one network. When you ask for somewhere new, the next window is built
in a second or two and takes over; questions already being answered finish on the old one.

Roads have a fixed number (gid) in the files and a local one inside a window (e). Everything that is remembered (learned speeds,
reports, the route you are driving) uses the fixed number.
"""
import gc, json, math, os, threading, time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import numpy as np
from paths import D

NEED_M, LOAD_M = 4000.0, 11000.0        # streets must be there this far around a point; load them this far
CAP_PER_LANE = np.array([1900, 1700, 1300, 1000, 850, 600, 500, 300], np.float32)      # vehicles an hour, per road class
MOST = 330_000                          # physical roads in one window (each is two directions): what an iPhone 12 holds easily


class Text:
    """Strings kept in a file, looked up by number."""
    def __init__(self, path):
        self.at = np.load(path + "_at.npy", mmap_mode="r"); self.b = np.load(path + ".npy", mmap_mode="r")

    @lru_cache(maxsize=20000)
    def __getitem__(self, i): return bytes(self.b[self.at[i]:self.at[i + 1]]).decode()


class Column:
    """Text per road: names[e]."""
    def __init__(self, text, number): self.text, self.number = text, number
    def __getitem__(self, e): return self.text[int(self.number[e])]
    def __len__(self): return len(self.number)


class Sparse:
    """A column that is zero for most roads: only the others are in the file."""
    def __init__(self, has, val, n): self.has, self.val, self.n, self.dtype = np.array(has), np.array(val), n, val.dtype
    def __len__(self): return self.n

    def __getitem__(self, i):
        if not len(self.has): return np.zeros(np.shape(i), self.dtype)
        k = np.minimum(np.searchsorted(self.has, i), len(self.has) - 1); return np.where(self.has[k] == i, self.val[k], self.dtype.type(0))

    def window(self, i):
        """The same for many numbers in rising order: much faster, the few with a value look for their place in the many."""
        out = np.zeros(len(i), self.dtype); k = np.minimum(np.searchsorted(i, self.has), len(i) - 1); ok = i[k] == self.has; out[k[ok]] = self.val[ok]; return out


class Shapes:
    """Road shapes: shapes[e] -> [(lat, lon), ...], read from the file when asked. Only the forward direction is
    stored: where it starts, then steps of a millionth of a degree (11 cm)."""
    def __init__(self, at, step, start, pairs): self.at, self.step, self.start, self.pairs = at, step, start, pairs
    def __len__(self): return 2 * len(self.pairs)

    def __getitem__(self, e):
        k = e >> 1; p = int(self.pairs[k]); a, b = self.start[k].tolist(); g = [(a / 1e6, b / 1e6)]
        for x, y in self.step[self.at[p]:self.at[p + 1]].tolist(): a += x; b += y; g.append((a / 1e6, b / 1e6))
        return g[::-1] if e & 1 else g

    def __iter__(self): return (self[e] for e in range(len(self)))

    def positions(self, cell=250.0):
        """(middle of every road, road of every point, Grid of points ~25 m apart along all roads): where a position finds its street."""
        import cch_router
        from grid import Grid
        s0 = np.asarray(self.at[self.pairs]).astype(np.int64); n = np.asarray(self.at[self.pairs + 1]) - s0
        mid, own, xy, key, lo, side = cch_router.positions(self.start.ravel(), s0, n, np.asarray(self.step), cell)
        return mid.reshape(-1, 2), own, Grid.ready(xy.reshape(-1, 2), key, lo, side, cell)


def spread(start, count):
    """[start0, start0+1, ... (count0 of them), start1, ...] as one array."""
    n = int(count.sum()); at = np.r_[0, np.cumsum(count)[:-1]]
    return np.arange(n) - np.repeat(at - start, count)


class World:
    FAMILY = ("car", "mc", "bike", "foot")

    def __init__(self):
        p = os.path.join(D, "roads"); load = lambda n: np.load(os.path.join(p, n + ".npy"), mmap_mode="r")
        def f(n, size=0): return Sparse(load(n + "_has"), load(n), size) if os.path.exists(os.path.join(p, n + "_has.npy")) else load(n)
        with open(os.path.join(p, "meta.json")) as fh: self.meta = json.load(fh)
        self.road = {n: f("road_" + n) for n in self.meta["road"]}                              # one value per physical road
        self.edge = {n: f("edge_" + n) for n in self.meta["edge"] if n not in ("v", "fall")}    # one per direction; the other direction's u and rise are its v and fall
        self.name, self.lane_text = f("road_name"), f("edge_turn_lanes")                       # numbers into text
        self.node = {n: f("node_" + n) for n in ("osm", "lat", "lon", "h", "signal")}
        self.turn = {"at": f("turn_at"), "to": f("turn_to"), "how": f("turn")}                   # how: angle * 8 + the yes/no bits
        self.shape_at, self.shape_step, self.rank, self.backbone = f("shape_at"), f("shape_step"), f("rank"), np.array(f("backbone"))
        self.tiles = np.array(f("tiles"))                                                       # south, west, north, east, first road, end
        self.text = Text(os.path.join(p, "text")); self.n_roads = len(self.road["cls"])
        self.lock, self.used, self.eng = threading.Lock(), {}, None                             # tile -> when it was last asked for
        self.key = (np.zeros(0, int), None)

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
            self.build(want); return self.eng

    # ---------------- one window
    def build(self, tiles):
        from core import Engine
        t = np.array(sorted(tiles), int); parts = [np.arange(int(self.tiles[i, 4]), int(self.tiles[i, 5])) for i in t]
        inside = np.zeros(self.n_roads, bool); inside[self.backbone] = True
        for a in parts: inside[a] = True
        pairs = np.nonzero(inside)[0]
        if self.eng is not None: self.eng.fast.cache.clear()                                     # room for the new one
        self.eng = Engine(self.window(pairs)); self.key = (t, pairs); gc.collect()               # an engine and its parts point at each other

    def window(self, pairs):
        gid = np.stack([pairs * 2, pairs * 2 + 1], 1).ravel(); m = len(gid)
        a = np.asarray(self.edge["u"][pairs * 2]); start = np.round(np.stack([np.asarray(self.node["lat"][a]), np.asarray(self.node["lon"][a])], 1) / 10).astype(np.int64)
        shapes = Shapes(self.shape_at, self.shape_step, start, pairs)
        side = ThreadPoolExecutor(1); near = side.submit(shapes.positions); side.shutdown(wait=False)      # next to the rest, on another core
        take = lambda v, i: v.window(i) if isinstance(v, Sparse) else np.asarray(v[i])
        E = {k: np.repeat(take(v, pairs), 2) for k, v in self.road.items()}
        E.update((k, take(v, gid)) for k, v in self.edge.items()); back_way = np.arange(m) ^ 1; E["v"], E["fall"] = E["u"][back_way], E["rise"][back_way]
        for k, v in E.items():
            if v.dtype == np.float16: E[k] = v.astype(np.float32)
        E["cap"] = CAP_PER_LANE[E["cls"]] * E["lanes"].astype(np.float32)
        loc = np.zeros(len(self.node["lat"]), np.int32); loc[E["u"]] = 1; loc[E["v"]] = 1; nodes = np.nonzero(loc)[0]
        loc[nodes] = np.arange(len(nodes), dtype=np.int32); E["u"], E["v"] = loc[E["u"]], loc[E["v"]]
        for k in ("sig_cycle", "sig_green", "uturn_extra"): E[k] = np.zeros(m, np.float32)
        at, back = {int(g): i for i, g in enumerate(gid)} if self.meta["survey"] else {}, np.full(2 * self.n_roads, -1, np.int32); back[gid] = np.arange(m, dtype=np.int32)
        for g, k, v in self.meta["survey"]:                                                       # measured on the street
            if g in at: E[k][at[g]] = v
        a = np.asarray(self.turn["at"][gid]); n = np.asarray(self.turn["at"][gid + 1]) - a; q = spread(a, n); to = back[np.asarray(self.turn["to"][q])]
        ok = to >= 0; q = q[ok]; tf = np.repeat(np.arange(m, dtype=np.int32), n)[ok]; how = np.asarray(self.turn["how"][q]); fl = (how & 7).astype(np.uint8)
        back = np.full(2 * self.n_roads, -1, np.int32); back[np.asarray(self.rank[gid])] = np.arange(m, dtype=np.int32); o = back[back >= 0]
        w = E.pop("way_ok"); mid, own, grid = near.result()
        return {"gid": gid, "edges": E, "node": {"id": nodes}, "shapes": shapes, "mid": mid,
                "names": Column(self.text, np.repeat(np.asarray(self.name[pairs]), 2)), "turn_lanes": Column(self.text, np.asarray(self.lane_text[gid])),
                "struct": {"h": np.asarray(self.node["h"][nodes]).astype(np.float32), "covered": E["covered"]}, "order": o.astype(np.uint32),
                "turns": {"from": tf, "to": to[ok], "angle": (how >> 3).astype(np.float32), "uturn": fl & 1, "junction": (fl & 2) > 0, "banned": (fl & 4) > 0},
                "sig_at_v": np.asarray(self.node["signal"][nodes])[E["v"]] > 0, "usable": {k: (w >> i & 1) > 0 for i, k in enumerate(self.FAMILY)},
                "connected": {k: (w >> (i + 4) & 1) > 0 for i, k in enumerate(self.FAMILY)}, "snap_road": own, "snap": grid, "state": self.state()}

    def state(self):
        if not hasattr(self, "_state"):
            from live import State
            self._state = State(self)
        return self._state

    def osm_key(self, gid):
        """What was learned is saved under OpenStreetMap numbers (way:from:to), so it survives an update of the map."""
        n = self.node["osm"]; return f'{self.road["osm_way"][gid >> 1]}:{n[self.edge["u"][gid]]}:{n[self.edge["u"][gid ^ 1]]}'

    def find_keys(self, keys):
        """{saved key: gid} for the ones that still exist."""
        by = {}
        for k in keys: by.setdefault(int(k.split(":")[0]), []).append(k)
        way = np.asarray(self.road["osm_way"]); out = {}
        for p in np.nonzero(np.isin(way, list(by)))[0].tolist():
            for g in (2 * p, 2 * p + 1):
                k = self.osm_key(g)
                if k in by[int(way[p])]: out[k] = g
        return out
