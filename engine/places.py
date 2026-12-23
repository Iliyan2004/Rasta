"""Every place in the country (data/places.bin) and the words they are found by (data/words.bin), both made by tools/placelist.py.

Rows are numbered by position: all places of one 0.05-degree square sit next to each other, square after square from west to
east. "What is near here" is therefore a handful of row ranges, and nothing has to be held in the phone's memory: a
block of 128 is unpacked when the details of one of them are wanted.
"""
import json, math, os, threading
from functools import lru_cache
import numpy as np
from pack import Pack
from paths import D

CELL, BLOCK = .05, 128
FIELDS = ("name", "name:en", "name:ur", "address", "phone", "website", "addr:street", "addr:city", "addr:housenumber")     # a line each per place; everything else follows as JSON
KINDS = ("fuel", "cng", "ev", "mosque", "hospital", "police", "market", "bus_stop", "restaurant", "cafe", "atm", "pharmacy", "parking", "speed_camera",
         "hotel", "metro", "landmark", "school", "rest", "park")
BIT = {k: 1 << i for i, k in enumerate(KINDS)}; KNOWN = 1 << 24          # KNOWN: a landmark, Wikipedia's database has it


def kinds_of(t):
    a, s, n = t.get("amenity"), t.get("shop"), (t.get("name") or "").lower()
    yes = {"fuel": a == "fuel", "cng": a == "fuel" and (t.get("fuel:cng") == "yes" or "cng" in n), "ev": a == "charging_station",
           "mosque": a == "place_of_worship" and t.get("religion", "muslim") == "muslim", "hospital": a in ("hospital", "clinic"),
           "police": a == "police" or "police" in t, "market": a == "marketplace" or s in ("mall", "supermarket"), "bus_stop": t.get("highway") == "bus_stop",
           "restaurant": a in ("restaurant", "fast_food", "food_court"), "cafe": a == "cafe", "atm": a in ("atm", "bank"),
           "pharmacy": a == "pharmacy" or t.get("healthcare") == "pharmacy", "parking": a == "parking",
           "speed_camera": t.get("highway") == "speed_camera" or t.get("enforcement") == "maxspeed", "hotel": t.get("tourism") in ("hotel", "guest_house"),
           "metro": "metro" in t, "school": a in ("school", "college", "university"), "rest": t.get("highway") in ("rest_area", "services"), "park": t.get("leisure") in ("park", "nature_reserve"),
           "landmark": bool(t.get("name")) and (s in ("mall", "supermarket") or a in ("fuel", "place_of_worship", "hospital", "marketplace", "bank", "university", "police") or "metro" in t)}
    return sum(BIT[k] for k, v in yes.items() if v)


def cell(lat, lon): return int(math.floor(lat / CELL)), int(math.floor(lon / CELL))
def kx(lat): return 111195.0 * math.cos(math.radians(lat))


class Words:
    """The search index. For every word, in alphabetical order: the places that have it in a name, and those that only have it in their kind or address."""
    def __init__(self, size):
        self.pack, self.size = Pack(os.path.join(D, "words.bin")), size; m = self.pack.meta; self.text = self.pack(0, "text"); self.at = np.r_[0, np.cumsum(self.pack(0, "long"))]; self.n = self.pack(0, "n")
        self.major, self.first = np.cumsum(self.pack(0, "major")), {k: np.array(x) for k, x in m["first"].items()}          # places the whole country knows; first word of every block
        self.count = {k: self.pack(0, k) for k in m["first"]}; self.part = lru_cache(24)(self._part)

    def word(self, i): return self.text[self.at[i]:self.at[i + 1] - 1].decode()

    def place(self, w):
        """Where a word stands or would stand."""
        w = w.encode(); a, b = 0, len(self.n)
        while a < b:
            c = (a + b) // 2
            if self.text[self.at[c]:self.at[c + 1] - 1] < w: a = c + 1
            else: b = c
        return a

    def span(self, w, whole): a = self.place(w); return (a, a + (a < len(self.n) and self.word(a) == w)) if whole else (a, self.place(w + "\U0010ffff"))

    def _part(self, field, k):
        """One block: (where each word starts in it, place numbers)."""
        a, b = self.first[field][k:k + 2]; n = self.count[field][a:b]; at = np.r_[0, np.cumsum(n)]; d = self.pack(1 + k + (len(self.first["name"]) - 1 if field == "rest" else 0), "id"); c = np.cumsum(d); s = at[:-1][n > 0]; return at, c - np.repeat((c - d)[s], n[n > 0])

    def tick(self, have, a, b, names_only):
        """Ticks the places that have one of the words a..b."""
        for field in ("name",) if names_only else ("name", "rest"):
            F = self.first[field]
            for k in range(int(np.searchsorted(F, a, "right")) - 1, len(F) - 1):
                if F[k] >= b: break
                at, d = self.part(field, k); have[d[at[max(a, F[k]) - F[k]]:at[min(b, F[k + 1]) - F[k]]]] = True

    def match(self, terms, names_only=False, major=False):
        """Numbers of the places that have every term, in order; a term is [(word, whole word?), ...], any of which will do."""
        have = None
        for t in terms:
            x = np.zeros(self.size + 1, bool)
            for w in t: self.tick(x, *self.span(*w), names_only)
            have = x if have is None else have & x
        have = np.nonzero(have)[0]; return have[np.isin(have, self.major, assume_unique=True)] if major else have

    def used(self, start):
        """How often words beginning like this are used."""
        a, b = self.span(start, False); return int(self.n[a:b].sum())

    def like(self, start, short, long, least):
        """Words of short..long letters used more than `least` times."""
        a, b = self.span(start, False); w = [self.word(i) for i in (a + np.nonzero(self.n[a:b] > least)[0]).tolist()]; return [x for x in w if short <= len(x) <= long]


class Places:
    def __init__(self):
        self.pack = Pack(os.path.join(D, "places.bin")); m = self.pack.meta; self.lock = threading.Lock(); self.words = Words(int(m["cells"][-1][3]))
        self.cells = {}                                                      # row of squares -> [(column, first row number, last)]
        for a, b, i, j in m["cells"]: self.cells.setdefault(a, []).append((b, i, j))
        self.areas, self.cats, self.subs = [""] + m["areas"], m["cats"], m["subs"]
        self.lat, self.lon, self.kinds, self.town, self.cat, self.sub, self.w, self.mark = (self.pack(0, n) for n in ("lat", "lon", "kinds", "area", "cat", "sub", "w", "mark"))
        self.mine, self.edits = [], {}                                       # your own additions: (lat, lon, tags) and changed details
        self.lines, self.known = lru_cache(800)(self._lines), lru_cache(10_000)(self._known)

    def _lines(self, k):
        """The details of 128 places: a list for each of FIELDS and one for the rest."""
        x = self.pack(k + 1, "text").decode().split("\n"); n = len(x) // (len(FIELDS) + 1); return [x[i * n:i * n + n] for i in range(len(FIELDS) + 1)]

    def _known(self, k):
        L = self.lines(k // BLOCK); i = k % BLOCK; t = {f: x[i] for f, x in zip(FIELDS, L) if x[i]}
        if L[-1][i]: t.update(json.loads("{" + L[-1][i] + "}"))
        if t.get("kind") == 0: t["kind"] = self.subs[self.sub[k]]
        return t

    def tags(self, k):
        """Everything known about place k (from 0)."""
        return self._tags(int(self.lat[k]) / 1e6, int(self.lon[k]) / 1e6, dict(self.known(k)))

    def row(self, i):
        """Place number i (from 1): (lat, lon, area, category, kind, weight, tags)."""
        k = i - 1; return int(self.lat[k]) / 1e6, int(self.lon[k]) / 1e6, self.areas[self.town[k]], self.cats[self.cat[k]], self.subs[self.sub[k]], int(self.w[k]) / 1000, self.tags(k)

    def ranges(self, s, w, n, e):
        """Row-number ranges of the squares that touch this box."""
        (r0, c0), (r1, c1) = cell(s, w), cell(n, e); out = []
        for r in range(r0, r1 + 1):
            x = [(i, j) for c, i, j in self.cells.get(r, ()) if c0 <= c <= c1]
            if x: out.append((x[0][0], x[-1][1]))
        return out

    def _tags(self, la, lo, t):
        k = f"{round(la, 4)},{round(lo, 4)}"
        if k in self.edits: t.update(self.edits[k])
        return t

    def box(self, s, w, n, e, kind=None, limit=100000):
        """[(lat, lon, tags)] inside a box, of one kind or all."""
        bit = BIT[kind] if kind else 0; out = []; S, W, N, E = (round(x * 1e6) for x in (s, w, n, e))
        for i, j in self.ranges(s, w, n, e):
            r = slice(i - 1, j); la, lo = self.lat[r], self.lon[r]; ok = (la >= S) & (la <= N) & (lo >= W) & (lo <= E)
            if bit: ok &= self.kinds[r] & bit > 0
            out += [(int(self.lat[k]) / 1e6, int(self.lon[k]) / 1e6, self.tags(k)) for k in (np.nonzero(ok)[0][:limit - len(out)] + i - 1).tolist()]
            if len(out) >= limit: return out
        return out + [p for p in self.mine if s <= p[0] <= n and w <= p[1] <= e and (not bit or kinds_of(p[2]) & bit)]

    def near(self, lat, lon, r, kind=None):
        """[(metres, lat, lon, tags)] within r metres, nearest first."""
        dy, dx = r / 111195, r / kx(lat); out = []
        for la, lo, t in self.box(lat - dy, lon - dx, lat + dy, lon + dx, kind):
            d = math.hypot((la - lat) * 111195, (lo - lon) * kx(lat))
            if d <= r: out.append((d, la, lo, t))
        return sorted(out, key=lambda x: x[0])

    def count(self, lat, lon, r, kind): return len(self.near(lat, lon, r, kind))

    def area(self, lat, lon):
        """The neighbourhood and town of a point: that of the closest place that has one."""
        for r in (.005, .03, .12):
            best = None
            for i, j in self.ranges(lat - r, lon - r, lat + r, lon + r):
                q = np.nonzero(self.town[i - 1:j] > 0)[0] + i - 1
                if not len(q): continue
                d = (self.lat[q] / 1e6 - lat) ** 2 + ((self.lon[q] / 1e6 - lon) * .85) ** 2; k = int(np.argmin(d))
                if best is None or d[k] < best[0]: best = (float(d[k]), int(self.town[q[k]]))
            if best and best[0] < (2 * r) ** 2: return self.areas[best[1]]
        return ""
