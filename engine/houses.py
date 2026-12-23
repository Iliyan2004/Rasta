"""The buildings of the whole country as map tiles, made on the phone from data/buildings.bin (tools/buildings.py packs it).

Small ones are stored as a turned rectangle, big ones with their outline. tile(x, y) answers one square of zoom 15 in Mapbox's tile
format. Every number of a tile is written with the same length, so NumPy can write thousands of houses in one go.
"""
import lzma, mmap, os, threading
from functools import lru_cache
import numpy as np
from paths import D

Z, HALF, K, SIDE = 15, 2048, 2, 2 ** 13          # places are kept in steps of 1/2048 of a square: half a metre
PACK = [{"id": lzma.FILTER_LZMA2, "preset": 9, "dict_size": 1 << 23, "lc": 0, "lp": 0, "pb": 0}]
LOCK = threading.Lock()


@lru_cache(1)
def book():
    with open(os.path.join(D, "buildings.bin"), "rb") as fh: m = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
    k, n, end = np.frombuffer(m, "<i4", 3, len(m) - 12).tolist(); return m, np.frombuffer(m, "<i4", k * 3, end).reshape(k, 3).copy(), np.r_[np.frombuffer(m, "<i4", n * 5, end + k * 12).reshape(n, 5), [[0, 0, 0, 0, end]]]


@lru_cache(4)
def block(g):
    """Some squares of zoom 13 -> where each of their 16 parts starts, rectangles (x, y, half sizes, angle, height), outlines."""
    m, _, B = book(); q, n, k, p, a = B[g].tolist(); b = lzma.decompress(m[a:int(B[g + 1, 4])], format=lzma.FORMAT_RAW, filters=PACK); at = 0; q *= 16
    def col(c, t="u1"):
        nonlocal at
        a = np.frombuffer(b, t, c, at); at += a.nbytes; return a
    two = lambda c: (lambda l, h: l.astype(np.int32) | h.astype(np.int32) << 8)(col(c), col(c))
    s = np.r_[0, np.cumsum(col(q, "<u4"), dtype=np.int64)]; d = two(n) | col(n).astype(np.int32) << 16
    c = np.cumsum(d); f = s[:-1][np.diff(s) > 0]; c -= np.repeat((c - d)[f], np.diff(s)[np.diff(s) > 0])                  # counted from the start of each part
    R = np.stack([c % HALF * 2 + 1, (c // HALF * 32 + col(n)) * 2 + 1, col(n).astype(np.int32) * 2 - .5, col(n).astype(np.int32) * 2 - .5, col(n) * 3, col(n)], 1).astype(np.float32)
    so = np.r_[0, np.cumsum(col(q, "<u4"), dtype=np.int64)]; N, h = col(k).astype(np.int64), col(k); fx, fy, dx, dy = two(k), two(k), two(p), two(p); un = lambda v: v >> 1 ^ -(v & 1)
    P = np.cumsum(np.stack([un(dx), un(dy)], 1), 0) if p else np.zeros((0, 2), np.int64); to = np.r_[0, np.cumsum(N)]
    if k: P = P - np.repeat(P[to[:-1]], N, 0) + np.repeat(np.stack([fx, fy], 1), N, 0)
    return s, R, so, N, h, to, P * 2 + 1


def varint(v, n):
    """Numbers -> n bytes each: longer than needed, which the format allows."""
    v = v.astype(np.int64)[..., None] >> np.arange(n) * 7 & 127; v[..., :-1] |= 128; return v.astype(np.uint8)


def features(P, h, first):
    """Outlines with the same number of corners -> their bytes. A height is a number in the tile's list of values: the metres themselves."""
    m, n = P.shape[:2]; a = P[..., 0] * np.roll(P[..., 1], -1, 1) - np.roll(P[..., 0], -1, 1) * P[..., 1]; back = a.sum(1) < 0; P = np.where(back[:, None, None], P[:, ::-1], P)     # outside rings run clockwise
    d = np.diff(P, axis=1, prepend=0); d = varint(d << 1 ^ d >> 31, 3).reshape(m, n, 6); one = lambda *b: np.broadcast_to(np.array(b, np.uint8), (m, len(b)))
    geo = np.concatenate([one(9), d[:, 0], varint(np.full(m, (n - 1) << 3 | 2), 2), d[:, 1:].reshape(m, -1), one(15)], 1)
    body = np.concatenate([one(8), varint(first, 5), one(0x12, 3, 0), varint(h, 2), one(0x18, 3, 0x22), varint(np.full(m, geo.shape[1]), 2), geo], 1)
    return np.concatenate([one(0x12), varint(np.full(m, body.shape[1]), 2), body], 1).tobytes()


VALUES = b"".join(b"\x22" + bytes([len(v)]) + v for v in (b"\x28" + (bytes([h]) if h < 128 else bytes([h & 127 | 128, h >> 7])) for h in range(256)))


@lru_cache(12)
def tile(x, y):
    _, ix, _ = book(); key = (y >> K) * SIDE + (x >> K); i = int(np.searchsorted(ix[:, 0], key))
    if i == len(ix) or ix[i, 0] != key: return b""
    with LOCK: s, R, so, N, h, to, P = block(int(ix[i, 1]))
    t = int(ix[i, 2]) * 16 + (y & 3) * 4 + (x & 3); out = []; name = ((x >> K) * 7919 + (y >> K)) % 2 ** 14 << 17      # numbers of their own for every house around you
    r = R[s[t]:s[t + 1]]
    if len(r):
        q = np.radians(r[:, 4]); u, v = np.stack([np.cos(q), np.sin(q)], 1) * r[:, 2:3], np.stack([-np.sin(q), np.cos(q)], 1) * r[:, 3:4]; c = r[:, :2]
        out.append(features(np.round(np.stack([c - u - v, c + u - v, c + u + v, c - u + v], 1)).astype(np.int64), r[:, 5], name + np.arange(s[t], s[t + 1])))
    i = np.arange(so[t], so[t + 1])
    for n in np.unique(N[i]).tolist():
        j = i[N[i] == n]; out.append(features(P[to[j][:, None] + np.arange(n)], h[j], name + len(R) + j))
    if not out: return b""
    layer = b"\x78\x02\x0a\x08building" + b"".join(out) + b"\x1a\x06height" + VALUES; n = len(layer)
    return b"\x1a" + varint(np.array([n]), 4).tobytes() + layer
