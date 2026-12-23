"""Columns of numbers, packed small: a file of blocks, every block with the same named columns, each compressed on its own.

A column is written byte plane by byte plane (all low bytes, then all high ones), which is what LZMA likes best; "step" columns keep
the difference to the number before. Reading one column of one block touches nothing else, so a phone unpacks only what it needs.
"""
import json, lzma, mmap
import numpy as np
from cch_router import unpack, unpack_all                                            # our own: the unpacker in Python for iPhone is very slow

HOW = [{"id": lzma.FILTER_LZMA2, "preset": 9 | lzma.PRESET_EXTREME, "dict_size": 1 << 22, "lc": 0, "lp": 0, "pb": 0}]


WORDS = [dict(HOW[0], lc=3)]                                           # better for text


def squeeze(b, how=HOW): return lzma.compress(b, format=lzma.FORMAT_RAW, filters=how) if any(b) else b""


def fold(a): return a << 1 ^ a >> a.itemsize * 8 - 1                   # small numbers of either sign -> small ones without a sign


def unfold(a): return (a.view("u%d" % a.itemsize) >> 1).view(a.dtype) ^ -(a & 1)


def planes(a, step=False):
    """One column -> bytes. Its type says how many planes it has. Text (bytes) stays as it is."""
    if isinstance(a, bytes): return squeeze(a, WORDS)
    a = np.asarray(a)
    if a.dtype.kind == "f": a = a.view("i%d" % a.itemsize)
    if step: a = fold(np.diff(a, prepend=a.dtype.type(0)))
    return squeeze(a.astype(a.dtype.newbyteorder("<")).view(np.uint8).reshape(-1, a.itemsize).T.tobytes())


def column(b, n, kind, step=False):
    if kind == "text": return unpack(b, 0, 1, False).tobytes() if len(b) else b""
    kind = np.dtype(kind); return unpack(b, n * kind.itemsize, kind.itemsize, step).view(kind) if len(b) and n else np.zeros(n, kind)


def write(path, cols, blocks, meta):
    """cols: [(name, type or "text", step)]; blocks: for each the list of (bytes, length) in that order."""
    with open(path, "wb") as fh:
        size, count = [], []
        for block in blocks:
            for b, n in block: fh.write(b); size.append(len(b)); count.append(n)
        end = fh.tell(); head = lzma.compress(json.dumps({"cols": cols, "size": size, "count": count, "meta": meta}).encode()); fh.write(head); fh.write(np.array([end], "<i8").tobytes())


class Pack:
    def __init__(self, path):
        with open(path, "rb") as fh: self.m = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        head = json.loads(unpack(self.m[int(np.frombuffer(self.m, "<i8", 1, len(self.m) - 8)[0]):-8], 0, 1, False).tobytes()); self.meta = head["meta"]
        self.cols = {c[0]: (i, *c[1:]) for i, c in enumerate(head["cols"])}; self.at = np.r_[0, np.cumsum(head["size"], dtype=np.int64)]; self.count = np.array(head["count"], np.int32)

    def __call__(self, block, name):
        i, kind, step = self.cols[name]; k = block * len(self.cols) + i; return column(self.m[int(self.at[k]):int(self.at[k + 1])], int(self.count[k]), kind, step)

    def many(self, wanted):
        """[(block, name), ...] -> their numbers, unpacked side by side. Not for text."""
        jobs, kinds = [], []
        for block, name in wanted: i, kind, step = self.cols[name]; k = block * len(self.cols) + i; kind = np.dtype(kind); kinds.append(kind); jobs.append((self.m[int(self.at[k]):int(self.at[k + 1])], int(self.count[k]) * kind.itemsize, kind.itemsize, step))
        return [a.view(k) for a, k in zip(unpack_all(jobs), kinds)]
