"""Fast route search: the Rust customizable contraction hierarchy (rust/cch), linked into the app as `cch_router`.

A metric = the cost of every road and turn for one vehicle, driver and moment (time of day, weather, live reports). Building one
takes a fraction of a second; after that a search takes about a millisecond. The last few are kept in memory for a short while.
"""
import threading, time
from collections import OrderedDict
import numpy as np
import cch_router

MAX_METRICS = 3           # about 50 MB each
IDLE_S = 60               # one that nobody has used for so long goes; the traffic they were made for changes every 5 minutes anyway


class FastMetric:
    def __init__(self, met, t_e, gc_e):
        self.met, self.t_e, self.gc_e, self.used = met, t_e.astype(np.float32), gc_e.astype(np.float32), time.monotonic()

    def _ends(self, ids, off):
        k = [i for i, e in enumerate(ids) if self.gc_e[e] < 1e6]
        return [int(ids[i]) for i in k], [float(off[i]) for i in k]

    def solve(self, src, dst, src_off, dst_off):
        """Offsets: cost to finish each source edge; correction for not driving a target edge to its end (<= 0)."""
        (s, so), (d, do) = self._ends(src, src_off), self._ends(dst, dst_off)
        if not s or not d: return None
        c, p = self.met.query(s, so, d, do)
        if not np.isfinite(c) or c > 1e6 or not p: return None
        return [int(x) for x in p], float(c)

    def one_to_all(self, ids, off, reverse=False):
        s, o = self._ends(ids, off)
        if not s: return np.full(len(self.gc_e), np.inf)
        d = self.met.one_to_all(s, o, reverse).astype(np.float64)
        d[d > 1e6] = np.inf
        return d

    def all_to_one(self, ids, off): return self.one_to_all(ids, off, True)


class FastPaths:
    def __init__(self, eng, order):
        self.eng = eng
        self.cache = OrderedDict(); self.building = {}
        self.lock = threading.Lock()
        self.cch = cch_router.CCH(eng.m, eng.tf.astype(np.uint32), eng.tt.astype(np.uint32), np.ascontiguousarray(eng.mid[:, 1]), np.ascontiguousarray(eng.mid[:, 0]), order=order)

    def _key(self, ctx, veh, prof, time_only):
        bucket, live = int((ctx.when.hour * 60 + ctx.when.minute) // 5), self.eng.live.version     # rebuilt only when something changed
        if veh in ("walk", "bicycle", "wheelchair"): bucket, live = int(ctx.night), live if veh == "bicycle" else 0
        return (veh, prof and (prof.trips, round(sum(prof.w.values()), 3)), bucket, ctx.when.date().isoformat(), ctx.winter, round(ctx.rain, 1),
                int(ctx.vis // 500), live, time_only, tuple(sorted(ctx.closures)), tuple(sorted(ctx.avoid)))

    def _take(self, key): self.cache.move_to_end(key); m = self.cache[key]; m.used = time.monotonic(); return m

    def tidy(self):
        with self.lock:
            for k in [k for k, m in self.cache.items() if time.monotonic() - m.used > IDLE_S]: del self.cache[k]

    def metric(self, ctx, veh, prof=None, time_only=False):
        if prof is not None and prof.trips < 2: prof = None            # nothing learned about this driver yet
        key = self._key(ctx, veh, prof, time_only)
        with self.lock:
            if key in self.cache: return self._take(key)
            kl = self.building.setdefault(key, threading.Lock())        # requests for the same metric wait for one build
        with kl:
            with self.lock:
                if key in self.cache: return self._take(key)
            fm = self._build(ctx, veh, prof, time_only)
            with self.lock:
                self.cache[key] = fm
                while len(self.cache) > MAX_METRICS: self.cache.popitem(last=False)
                self.building.pop(key, None)
        return fm

    def _build(self, ctx, veh, prof, time_only):
        eng = self.eng
        t_e, gc_e = eng.edge_cost(ctx, veh, prof)
        t_t, gc_t = eng.turn_cost(ctx, veh, prof)
        if time_only: gc_e, gc_t = t_e, t_t
        if veh not in ("walk", "wheelchair"): gc_t = np.where(eng.tban, 1e7, gc_t)
        w = (gc_t + gc_e[eng.tt] + 1e-3).astype(np.float32)
        return FastMetric(self.cch.customize(w), t_e, gc_e)
