"""Nearest-point lookups with NumPy alone (SciPy does not run on iPhone). Same calls as scipy's cKDTree, metres in, metres out."""
import numpy as np


class Grid:
    def __init__(self, P, cell=250.0):
        self.P = P = np.asarray(P, np.float64).reshape(-1, 2); self.cell = cell; self.n = len(P)
        self.lo = P.min(0) if len(P) else np.zeros(2)
        c = ((P - self.lo) // cell).astype(np.int64)
        self.shape = c.max(0) + 1 if len(P) else np.ones(2, int)
        key = c[:, 0] * self.shape[1] + c[:, 1]
        self.order = np.argsort(key, kind="stable").astype(np.int32)
        self.key = key[self.order]                          # only squares with points in them take memory: the map is a whole country

    @classmethod
    def ready(cls, P, key, lo, shape, cell):
        """From points that are already sorted by square (the router library does that for a whole window of roads)."""
        g = cls.__new__(cls); g.P, g.key, g.lo, g.shape, g.cell, g.n, g.order = P, key, np.array(lo), np.array(shape), cell, len(P), None; return g

    def _near(self, p, r):
        """(squared distances, indices) of the points within r."""
        a = np.floor((np.asarray(p, float) - r - self.lo) / self.cell).astype(int).clip(0)
        b = np.minimum(np.floor((np.asarray(p, float) + r - self.lo) / self.cell).astype(int), self.shape - 1)
        if (a > b).any(): return np.zeros(0), np.zeros(0, int)
        row = np.arange(a[0], b[0] + 1) * self.shape[1]
        i, j = np.searchsorted(self.key, row + a[1]), np.searchsorted(self.key, row + b[1] + 1)
        of = (lambda x, y: np.arange(x, y)) if self.order is None else (lambda x, y: self.order[x:y])
        ids = np.concatenate([of(x, y) for x, y in zip(i.tolist(), j.tolist())]); q = self.P[ids].astype(np.float64)
        d = (q[:, 0] - p[0]) ** 2 + (q[:, 1] - p[1]) ** 2; ok = d <= r * r
        return d[ok], ids[ok]

    def query_ball_point(self, p, r): return self._near(p, r)[1].tolist()

    def query(self, p, k=1, distance_upper_bound=np.inf):
        """k nearest within the bound, nearest first; missing ones have distance inf and index n."""
        cap = min(distance_upper_bound, float(np.abs(np.asarray(p, float) - self.lo).sum() + self.shape.sum() * self.cell))
        r = min(self.cell, cap)
        while True:
            d, i = self._near(p, r)
            if len(d) >= min(k, self.n) or r >= cap: break
            r = min(r * 2, cap)
        o = np.argsort(d, kind="stable")[:k]; d, i = np.sqrt(d[o]), i[o]
        if k == 1: return (float(d[0]), int(i[0])) if len(d) else (np.inf, self.n)
        return np.r_[d, np.full(k - len(d), np.inf)], np.r_[i, np.full(k - len(i), self.n)].astype(int)
