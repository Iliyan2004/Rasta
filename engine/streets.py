"""The background map as vector tiles in Mapbox's format, from data/map.bin (tools/basemap.py packs it).

From afar (zoom 3 to 11) the tiles are ready-made. From zoom 12 on they are cut on the phone: the file holds every street, river and
wood once per square of zoom 11, with a mark on each point that says from which zoom it is needed. The points of interest of zoom 14
come from the list of places. Numbers of a tile are written with a fixed length, so NumPy can write thousands of streets in one go.
"""
import json, os, threading
from functools import lru_cache
import numpy as np
from names import UR, translit
from pack import Pack
from paths import D
from places import BLOCK

FAR, NEAR, EXTENT, EDGE = 11, 14, 4096, 128                          # ready-made up to FAR, cut from there to NEAR
LOCK = threading.Lock()


def spread(start, count):
    """[start0, start0+1, ... (count0 of them), start1, ...] as one array."""
    n = int(count.sum()); at = np.r_[0, np.cumsum(count)[:-1]]
    return np.arange(n) - np.repeat(at - start, count)


# ---------------------------------------------------------------- Mapbox's format
def varint(v):
    b = bytearray()
    while v > 127: b.append(v & 127 | 128); v >>= 7
    b.append(v); return bytes(b)


def field(n, b): return varint(n << 3 | 2) + varint(len(b)) + b


class Layer:
    """One layer of a tile: features = attributes + ready geometry."""
    def __init__(self, name): self.name, self.keys, self.vals, self.out = name, {}, {}, []

    def tags(self, p):
        b = bytearray()
        for k, v in p.items():
            x = field(1, v.encode()) if isinstance(v, str) else b"\x30" + varint(v << 1 ^ v >> 63)
            b += varint(self.keys.setdefault(k, len(self.keys))) + varint(self.vals.setdefault(x, len(self.vals)))
        return field(2, bytes(b))

    def add(self, p, kind, geometry): self.out.append(field(2, self.tags(p) + bytes((0x18, kind)) + field(4, geometry)))
    def point(self, p, x, y): self.add(p, 1, b"\x09" + varint(x << 1 ^ x >> 63) + varint(y << 1 ^ y >> 63))
    def bytes(self): return field(3, b"\x78\x02" + field(1, self.name.encode()) + b"".join(self.out) + b"".join(field(3, k.encode()) for k in self.keys) + b"".join(field(4, v) for v in self.vals)) if self.out else b""


def geometry(P, n, group, closed):
    """Lines or rings (n points each, one after the other) of which those with the same group belong to one feature -> (bytes, where each group starts in them)."""
    m = len(n); at = np.r_[0, np.cumsum(n)]; new = np.r_[True, group[1:] != group[:-1]]; d = np.diff(P, axis=0, prepend=0); first = at[:-1]; d[first[new]] = P[first[new]]     # every feature starts from the corner of the tile
    z = (d << 1 ^ d >> 31).astype(np.uint32); w = np.empty((len(P), 4), np.uint8); w[:, 0], w[:, 1], w[:, 2], w[:, 3] = z[:, 0] & 127 | 128, z[:, 0] >> 7, z[:, 1] & 127 | 128, z[:, 1] >> 7
    size = 4 * n + 4 + closed; to = np.r_[0, np.cumsum(size)]; out = np.empty(int(to[-1]), np.uint8); c = (n - 1) << 3 | 2; s = to[:-1]
    out[s] = 9; out[s + 5], out[s + 6], out[s + 7] = c & 127 | 128, c >> 7 & 127 | 128, c >> 14                                    # move, one point, line, n - 1 points
    if closed: out[to[1:] - 1] = 15
    where = np.repeat(s + 4, n) + 4 * (np.arange(len(P)) - np.repeat(first, n)); where[first] = s + 1
    for i in range(4): out[where + i] = w[:, i]
    return out, np.r_[s[new], to[-1]]


# ---------------------------------------------------------------- cutting
def cut_lines(P, n, own, lo, hi):
    """The pieces of lines inside a square."""
    if not len(n): return P, n, own
    last = np.zeros(len(P), bool); last[np.cumsum(n) - 1] = True; a = np.nonzero(~last)[0]; A, B = P[a].astype(np.float64), P[a + 1].astype(np.float64); line = np.repeat(np.arange(len(n)), n)[a]
    ok = (np.minimum(A, B) <= hi).all(1) & (np.maximum(A, B) >= lo).all(1); a, A, B, line = a[ok], A[ok], B[ok], line[ok]
    t0, t1, D_ = np.zeros(len(A)), np.ones(len(A)), B - A
    with np.errstate(divide="ignore", invalid="ignore"):
        for k in (0, 1):
            x, y = (lo - A[:, k]) / D_[:, k], (hi - A[:, k]) / D_[:, k]; go = D_[:, k] != 0; t0 = np.where(go, np.maximum(t0, np.minimum(x, y)), t0); t1 = np.where(go, np.minimum(t1, np.maximum(x, y)), t1)
    ok = t0 < t1; a, A, D_, line, t0, t1 = a[ok], A[ok], D_[ok], line[ok], t0[ok], t1[ok]
    if not len(a): return P[:0], n[:0], own[:0]
    S, E = A + D_ * t0[:, None], A + D_ * t1[:, None]; new = np.r_[True, (a[1:] != a[:-1] + 1) | (t1[:-1] < 1) | (t0[1:] > 0)]      # where a new piece starts
    k = np.cumsum(new) - 1; at = np.arange(len(a)) + k; Q = np.empty((len(a) + int(new.sum()), 2)); Q[at + 1] = E; Q[at[new]] = S[new]; return Q, np.bincount(k) + 1, own[line[new]]


def cut_rings(P, n, own, lo, hi):
    """Rings cut off at the edges of a square (the way of Sutherland and Hodgman, all rings at once)."""
    P = P.astype(np.float64)
    for k in (0, 1):
        for limit, sign in ((lo, 1), (hi, -1)):
            if not len(n): return P, n, own
            s = (P[:, k] - limit) * sign; i = s >= 0
            if i.all(): continue
            first = np.cumsum(n) - n; nxt = np.arange(1, len(P) + 1); nxt[first + n - 1] = first; cross = i != i[nxt]; c = i.astype(np.int64) + cross; to = np.cumsum(c) - c; Q = np.empty((int(c.sum()), 2)); Q[to[i]] = P[i]
            q = np.nonzero(cross)[0]; f = s[q] / (s[q] - s[nxt[q]]); Q[to[q] + i[q]] = P[q] + (P[nxt[q]] - P[q]) * f[:, None]
            n = np.add.reduceat(c, first); keep = n > 0; P, n, own = Q, n[keep], own[keep]
    return P, n, own


def neat(P, n, own, least):
    """Whole numbers, without points that fall on the one before; what is left with too few points goes."""
    P = np.round(P).astype(np.int32); line = np.repeat(np.arange(len(n)), n); keep = np.ones(len(P), bool); keep[1:] = (P[1:] != P[:-1]).any(1) | (line[1:] != line[:-1])
    n = np.bincount(line[keep], minlength=len(n)); ok = n >= least; return P[keep & ok[line]], n[ok], own[ok]


class Square:
    """Everything in one square of zoom 11, unpacked. Positions: steps of 1/4096 of a square of zoom 14 (60 cm)."""
    def __init__(self, pack, i, kinds):
        C = {n: pack(i, n) for n in ("kind", "name", "parts", "n", "level", "x", "y")}; self.names = pack(i, "names").decode().split("\n"); self.points = json.loads(pack(i, "points") or b"[]"); n = self.n = C["n"].astype(np.int64)
        self.P = np.stack([C["x"], C["y"]], 1); self.level = C["level"]; own = np.repeat(np.arange(len(C["kind"])), C["parts"]); self.kind = C["kind"][own]; self.name = C["name"][own]; self.first = np.cumsum(n) - n
        self.lo, self.hi = (f.reduceat(self.P, self.first, axis=0) if len(n) else self.P[:0] for f in (np.minimum, np.maximum)); self.feature = own
        self.area = np.array([k[1] for k in kinds], bool)[self.kind]; self.zoom = np.array([k[2] for k in kinds], np.int8)[self.kind]

    def layers(self, z, x, y, kinds, out):
        s = NEAR - z; one = EXTENT << s; X, Y = (x % (1 << z - FAR)) * one, (y % (1 << z - FAR)) * one; e = EDGE << s
        near = (self.zoom <= z) & (self.lo <= (X + one + e, Y + one + e)).all(1) & (self.hi >= (X - e, Y - e)).all(1)
        for area in (True, False):
            i = np.nonzero(near & (self.area == area))[0]
            if not len(i): continue
            q = spread(self.first[i], self.n[i]); line = np.repeat(np.arange(len(i)), self.n[i]); ok = self.level[q] <= z - FAR - 1; q, line = q[ok], line[ok]; n = np.bincount(line, minlength=len(i)); P = (self.P[q] - (X, Y)) / (1 << s); own = np.arange(len(i))
            P, n, own = neat(*(cut_rings if area else cut_lines)(P, n, own, -EDGE, EXTENT + EDGE), 3 if area else 2)
            if not len(n): continue
            # streets of one name and kind become one feature, and so do all those without a name; a wood keeps its clearings
            i = i[own]; key = self.kind[i].astype(np.int64) << 32 | self.name[i]; o = np.lexsort((np.arange(len(i)), key)); at = np.cumsum(n) - n; P, n, key, i = P[spread(at[o], n[o])], n[o], key[o], i[o]
            if area: f = np.cumsum(np.r_[0, np.diff(self.feature[i]) != 0]); before = (np.cumsum(n) - n)[np.r_[True, np.diff(f) != 0]][f]; key = key << 16 | before // 4000 & 65535       # but not too much in one
            b, to = geometry(P, n, key, area); b = b.tobytes(); new = np.r_[True, key[1:] != key[:-1]]; to = to.tolist()
            for k, name, a, c in zip(self.kind[i[new]].tolist(), self.name[i[new]].tolist(), to, to[1:]):
                layer, _, _, p = kinds[k]
                if name: en, _, ur = self.names[name - 1].partition("\t"); p = dict(p, name_en=en, **({"name": ur} if ur else {}))
                out(layer).add(p, 3 if area else 2, b[a:c])
        for px, py, z0, layer, p in self.points:
            if z0 <= z and X <= px < X + one and Y <= py < Y + one: out(layer).point(p, px - X >> s, py - Y >> s)


class Streets:
    def __init__(self, places=None):
        self.pack = Pack(os.path.join(D, "map.bin")); m = self.pack.meta; self.kinds, self.places = m["kinds"], places
        self.far = {(z, x, y): i for i, (z, x, y) in enumerate(m["far"])}; self.near = {(x, y): i + len(m["far"]) for i, (x, y) in enumerate(m["near"])}
        self.square = lru_cache(5)(lambda i: Square(self.pack, i, self.kinds)); self.group = lru_cache(16)(self._group)

    def _group(self, i):
        b, at, out = self.pack(i, "tiles"), 0, {}
        for k, n in self.pack(i, "index").reshape(-1, 2).tolist(): out[k] = b[at:at + n]; at += n
        return out

    def tile(self, z, x, y):
        def out(name):
            if name not in L: L[name] = Layer(name)
            return L[name]
        with LOCK:
            if z <= FAR: i = self.far.get((z, x >> 3, y >> 3)); return b"" if i is None else self.group(i).get((y & 7) * 8 + (x & 7), b"")
            L = {}; i = self.near.get((x >> z - FAR, y >> z - FAR))
            if i is not None: self.square(i).layers(z, x, y, self.kinds, out)
        if z == NEAR and self.places: self.interest(x, y, out)
        return b"".join(l.bytes() for l in L.values())

    def interest(self, x, y, out):
        """The places people look for, with symbol and importance."""
        n = 1 << NEAR; lat = lambda v: np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * v / n)))); lon = lambda v: v / n * 360 - 180; P = self.places; marks = P.pack.meta["marks"]
        for i, j in P.ranges(lat(y + 1), lon(x), lat(y), lon(x + 1)):
            r = np.nonzero(P.mark[i - 1:j] > 0)[0] + i - 1; X = np.floor(((P.lon[r] / 1e6 + 180) / 360 * n - x) * EXTENT).astype(int); Y = np.floor(((1 - np.arcsinh(np.tan(np.radians(P.lat[r] / 1e6))) / np.pi) / 2 * n - y) * EXTENT).astype(int)
            for k in np.nonzero((X >= 0) & (X < EXTENT) & (Y >= 0) & (Y < EXTENT))[0].tolist():
                q = int(r[k]); p = named(*(l[q % BLOCK] for l in P.lines(q // BLOCK)[:3])); m = int(P.mark[q])
                if "name_en" in p: out("poi_label").point(dict(p, sym=marks[m >> 3], rank=m & 7), int(X[k]), int(Y[k]))


def named(n, en="", ur=""):
    """The names the map shows: English letters first, Urdu if there is one."""
    if not en: en = translit(n) if UR.search(n) else n
    ur = ur or (n if UR.search(n) else ""); out = {}
    if en: out["name_en"] = en
    if ur and en: out["name"] = ur
    return out
