"""Heights for the shaded hills, from data/hills.bin (tools/hills.py). Only what a closer zoom adds to the one before is in the file:
for every four points the height they have in common is known already, and what comes is how they differ, as far as you could see it."""
import os, struct, threading, zlib
from functools import lru_cache
import numpy as np
from pack import Pack, unfold
from paths import D

LOW, SIZE = 5, 512
LOCK = threading.Lock()


def expected(m, axis):
    """How much two halves of a point should differ, going by its neighbours."""
    p = np.pad(m, [(1, 1) if k == axis else (0, 0) for k in (0, 1)], "edge"); return ((p[:, :-2] - p[:, 2:]) if axis else (p[:-2] - p[2:])) / 4


def split(m, k, step, axis):
    """Points and the steps their halves differ -> twice as many points."""
    d = (expected(m, axis) + k * step) / 2; o = np.empty((m.shape[0] * (2 - axis), m.shape[1] * (1 + axis)), np.float32)
    if axis: o[:, ::2], o[:, 1::2] = m + d, m - d
    else: o[::2], o[1::2] = m + d, m - d
    return o


@lru_cache(1)
def book(): p = Pack(os.path.join(D, "hills.bin")); return p, {tuple(k): i for i, k in enumerate(p.meta["tiles"])}


@lru_cache(12)
def heights(z, x, y):
    p, at = book(); i = at.get((z, x, y))
    if i is None: return None
    if z == LOW: return np.cumsum(unfold(p(i, "base")).reshape(SIZE, SIZE), 1, dtype=np.int32).astype(np.float32)
    n = SIZE // 2; m = heights(z - 1, x // 2, y // 2)[y % 2 * n:y % 2 * n + n, x % 2 * n:x % 2 * n + n]; step = p.meta["steps"][i]
    return split(split(m, unfold(p(i, "dx")).reshape(n, n), step, 1), unfold(p(i, "dy")).reshape(n, SIZE), step, 0)


@lru_cache(12)
def picture(z, x, y):
    """A PNG in which red, green and blue spell the height (the "terrarium" way). It only travels inside the phone, so it is not compressed."""
    with LOCK: h = heights(z, x, y)
    if h is None: return b""
    v = np.round((h + 32768) * 256).astype(np.uint32); b = np.zeros((SIZE, 1 + SIZE * 3), np.uint8); b[:, 1::3], b[:, 2::3], b[:, 3::3] = v >> 16, v >> 8 & 255, v & 255
    part = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(b.tobytes(), 0)) + part(b"IEND", b"")
