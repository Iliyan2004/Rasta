"""The 3D scene of one area: its roads (from data/roads.bin), and from data/scenery.bin what only a computer can work out: where road
markings end at a junction, flyover decks and street furniture (tools/prepare.py)."""
import json, os, threading
from functools import lru_cache
import numpy as np
import structures as ST
from pack import Pack, planes
from paths import D

LOCK = threading.Lock()


class Roads:
    """The roads of one area, as edge_z wants them."""
    def __init__(self, G): self.E, self.geom, self.struct = G["edges"], G["shapes"], G["struct"]


def two_way(E, e): return int(not E["oneway_rev_blocked"][e ^ 1])


def drawn(E):
    """One edge per physical road, the open direction. Footpaths are not drawn as roads."""
    a, b = E["oneway_rev_blocked"][::2] == 1, E["oneway_rev_blocked"][1::2] == 1; first = b | ~a; car = E["foot_only"][::2] == 0
    return np.stack([first & car, ~first & car], 1).ravel()


def rows(R, trims):
    """One feature per physical road: [coords, lanes per direction, two-way, class, trim start, trim end, heights, covered]."""
    E = R.E; ids = np.nonzero(drawn(E))[0]; lanes, cls, cov = (E[k][ids].tolist() for k in ("lanes", "cls", "covered")); up = (R.struct["h"][E["u"][ids]] != 0) | (R.struct["h"][E["v"][ids]] != 0)
    return [[R.geom[e], max(1, int(round(n))), two_way(E, e), int(c), a, b, ST.edge_z(R.struct, R, e) if z else 0, int(v)] for e, n, c, (a, b), z, v in zip(ids.tolist(), lanes, cls, trims, up.tolist(), cov)]


# street furniture: [lat, lon, height, direction, size, moment in the cycle], and how fine each of them is kept
FINE, KINDS = (1e6, 1e6, 100, 1, 10, 10), ("lamp", "lamp2", "sig", "sigarm", "booth", "barrier")
COLS = [("start", "<i2", False), ("end", "<i2", False), ("many", "<i4", False), *((f"f{i}", "<i4", i < 2) for i in range(6)),
        ("deck", "<i4", False), ("lat", "<i4", True), ("lon", "<i4", True), ("up", "<i4", True), ("corner", "<i2", True), ("rings", "<i4", False), ("rim", "<i2", True), ("wall", "|u1", False)]


def squeeze(trims, decks, furniture):
    """The columns of one area (tools/prepare.py). A deck is [corners, triangles, rims, which parts of the rims have a wall]."""
    e = lambda a, t, s=False: (planes(np.asarray(a).astype(t), s), len(a)); t = np.round(np.array(trims).reshape(-1, 2) * 10); f = np.round(np.array([p for k in KINDS for p in furniture[k]]).reshape(-1, 6) * FINE)
    v = np.round(np.array([p for x in decks for p in x[0]]).reshape(-1, 3) * (1e6, 1e6, 100)); flat = lambda k: [i for x in decks for r in x[k] for i in r]
    return [e(t[:, 0], "<i2"), e(t[:, 1], "<i2"), e([len(furniture[k]) for k in KINDS], "<i4"), *(e(f[:, i], "<i4", i < 2) for i in range(6)), e([n for x in decks for n in (len(x[0]), len(x[1]), len(x[2]))], "<i4"),
            *(e(v[:, i], "<i4", True) for i in range(3)), e([i for x in decks for i in x[1]], "<i2", True), e([len(r) for x in decks for r in x[2]], "<i4"), e(flat(2), "<i2", True), e(flat(3), "|u1")]


def things(i):
    """(decks, furniture) of an area, as squeeze() got them."""
    S = lambda n: book()(i, n); f = np.stack([S(f"f{k}") for k in range(6)], 1) / FINE; at = np.r_[0, np.cumsum(S("many"))].tolist(); f = f.tolist()
    v = (np.stack([S("lat"), S("lon"), S("up")], 1) / (1e6, 1e6, 100)).tolist(); tri, long, rim, wall = S("corner").tolist(), S("rings").tolist(), S("rim").tolist(), S("wall").tolist(); decks = []; a = b = c = d = 0
    for nv, nt, nr in S("deck").reshape(-1, 3).tolist():
        R, W = [], []
        for n in long[c:c + nr]: R.append(rim[d:d + n]); W.append(wall[d:d + n]); d += n
        decks.append([v[a:a + nv], tri[b:b + nt], R, W]); a += nv; b += nt; c += nr
    return decks, {k: f[x:y] for k, x, y in zip(KINDS, at, at[1:])}


@lru_cache(1)
def book(): return Pack(os.path.join(D, "scenery.bin"))


@lru_cache(2)
def area(world, i):
    """-> JSON {"roads", "decks", "furniture"}"""
    with LOCK:
        S = book(); i = int(i); R = Roads(world.window([i], tuple(world.tiles[i, 4:6]))); trims = np.stack([S(i, "start"), S(i, "end")], 1) / 10
        decks, F = things(i); return json.dumps({"roads": rows(R, trims.tolist()), "decks": decks, "furniture": F}, separators=(",", ":")).encode()
