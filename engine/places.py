"""Every place in the country, in one SQLite file (data/places.db, made by tools/places.py).

Rows are numbered by position: all places of one 0.05-degree square sit next to each other, square after square from west to
east. "What is near here" is therefore a handful of row ranges, and nothing has to be held in the phone's memory.
"""
import json, math, os, sqlite3, threading
from paths import D

CELL = .05
KINDS = ("fuel", "cng", "ev", "mosque", "hospital", "police", "market", "bus_stop", "restaurant", "cafe", "atm", "pharmacy", "parking", "speed_camera",
         "hotel", "metro", "landmark", "school", "rest", "park")
BIT = {k: 1 << i for i, k in enumerate(KINDS)}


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


class Places:
    def __init__(self):
        p = os.path.join(D, "places.db")
        self.db = sqlite3.connect(f"file:{os.path.realpath(p)}?mode=ro&immutable=1", uri=True, check_same_thread=False); self.lock = threading.Lock()
        self.cells = {}                                                      # row of squares -> [(column, first row number, last)]
        for a, b, i, j in self.all("SELECT r, c, first, last FROM cells ORDER BY r, c"): self.cells.setdefault(a, []).append((b, i, j))
        self.areas = [""] + [n for n, in self.all("SELECT name FROM areas ORDER BY id")]
        self.mine, self.edits = [], {}                                       # your own additions: (lat, lon, tags) and changed details

    def all(self, sql, args=()):
        with self.lock: return self.db.execute(sql, args).fetchall()

    def ranges(self, s, w, n, e):
        """Row-number ranges of the squares that touch this box."""
        (r0, c0), (r1, c1) = cell(s, w), cell(n, e); out = []
        for r in range(r0, r1 + 1):
            x = [(i, j) for c, i, j in self.cells.get(r, ()) if c0 <= c <= c1]
            if x: out.append((x[0][0], x[-1][1]))
        return out

    def _tags(self, la, lo, js):
        t = json.loads(js); k = f"{round(la, 4)},{round(lo, 4)}"
        if k in self.edits: t.update(self.edits[k])
        return t

    def box(self, s, w, n, e, kind=None, limit=100000):
        """[(lat, lon, tags)] inside a box, of one kind or all."""
        bit = BIT[kind] if kind else 0; out = []
        for i, j in self.ranges(s, w, n, e):
            for la, lo, js in self.all("SELECT lat, lon, tags FROM places WHERE id BETWEEN ? AND ?" + (" AND kinds & ?" if bit else ""), (i, j) + ((bit,) if bit else ())):
                la, lo = la / 1e6, lo / 1e6
                if s <= la <= n and w <= lo <= e: out.append((la, lo, self._tags(la, lo, js)))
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
                for la, lo, a in self.all("SELECT lat, lon, area FROM places WHERE id BETWEEN ? AND ? AND area > 0", (i, j)):
                    d = (la / 1e6 - lat) ** 2 + ((lo / 1e6 - lon) * .85) ** 2
                    if best is None or d < best[0]: best = (d, a)
            if best and best[0] < (2 * r) ** 2: return self.areas[best[1]]
        return ""
