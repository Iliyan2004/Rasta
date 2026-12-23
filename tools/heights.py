"""Height of every junction above (or below) ground: flyovers, underpasses, tunnels and their ramps.

From OSM bridge / tunnel / layer tags:
  * a bridge only counts as a flyover if it really passes over another road (most "bridges" in the plains are short
    nullah crossings that stay at grade); its deck sits at 7 m per OSM layer (5.5 m clearance + deck)
  * tunnels / underpasses go down 6.5 m per layer
  * approach ramps: the height eases back to ground along the same road (same name or class, no sharp turn)
    at a 5 % grade, the usual design gradient for urban flyovers
The app turns these into heights along each road (engine/structures.py).
"""
import heapq, math
import numpy as np

DECK_M, TUNNEL_M, GRADE = 7.0, -6.5, 0.05


def build(E, geom, names):
    """E: a piece of the road graph with kind (1 bridge, 2 tunnel), layer and fly (bridges that really pass over a road)."""
    m = len(E["u"]); kind, layer, fly = E["kind"], E["layer"], E["fly"].copy()
    under = (kind == 2) & (layer < 0)
    # node heights: structure nodes first, then ramps down/up along the same road
    nn = int(max(E["u"].max(), E["v"].max())) + 1
    h = np.zeros(nn)
    for e in np.nonzero(fly | under)[0]:
        z = DECK_M * layer[e] if fly[e] else TUNNEL_M * -layer[e]
        for n in (E["u"][e], E["v"][e]):
            if abs(z) > abs(h[n]): h[n] = z
    adj = [[] for _ in range(nn)]   # undirected: ramps run both ways from a deck, whatever the one-way direction
    for e in range(m):
        if E["cls"][e] <= 7: adj[E["u"][e]].append((e, int(E["v"][e]))); adj[E["v"][e]].append((e, int(E["u"][e])))
    def bear(e, frm):   # heading of edge e when leaving node frm (works for either direction)
        g = geom[e] if E["u"][e] == frm else geom[e][::-1]
        return math.atan2((g[-1][1] - g[0][1]) * .83, g[-1][0] - g[0][0])
    # at-grade junctions stay at ground level: where a road meets another at a real crossing angle (a T or a crossroads,
    # not a shallow fork or slip-road merge) a ramp can't be climbing, so heights never spread through it
    pinned = np.zeros(nn, bool)
    for n in range(nn):
        es = [(e, v) for e, v in adj[n] if not (fly[e] or under[e])]
        if len(es) < 3 or h[n] != 0: continue
        bs = [bear(e, n) for e, _ in es]; cs = [int(E["cls"][e]) for e, _ in es]
        for i in range(len(bs)):
            for j in range(i + 1, len(bs)):
                d = abs((bs[i] - bs[j] + math.pi) % (2 * math.pi) - math.pi)
                # a level crossing involves a local road (class 4+) at a real crossing angle; highway ramps joining
                # each other (both main classes) are grade-separated parts of an interchange, never pinned
                if .9 < d < 2.25 and max(cs[i], cs[j]) >= 4: pinned[n] = True; break
            if pinned[n]: break
    same = lambda a, b: (names[a] and names[a] == names[b]) or (not names[a] and E["cls"][a] == E["cls"][b])
    for sign in (1, -1):   # flyovers and underpasses ramp separately
        pq = [(-abs(h[n]), int(n), -1, 0.0, -1) for n in np.nonzero(h * sign > 0)[0]]
        heapq.heapify(pq)
        turn = lambda b, vb: abs((b - vb + math.pi) % (2 * math.pi) - math.pi)
        while pq:
            nz, n, via, vb, prev = heapq.heappop(pq); z = -nz
            if z < abs(h[n]) - 1e-6: continue
            if via < 0: nxt = [(e, v) for e, v in adj[n] if not (fly[e] or under[e])]   # every road leaving a deck end
            else:
                # carry on down the same road; if its name / class changes mid-ramp (common in OSM), follow the
                # straightest continuation instead, so a ramp always reaches the ground (never a cliff)
                c = [(e, v) for e, v in adj[n] if not (fly[e] or under[e]) and v != prev and turn(bear(e, n), vb) < 1.0]
                nxt = [x for x in c if same(via, x[0]) and turn(bear(x[0], n), vb) < .6]
                if not nxt and c: nxt = [min(c, key=lambda x: turn(bear(x[0], n), vb))]
            for e, v in nxt:
                nz2 = z - GRADE * float(E["length"][e])
                if nz2 > abs(h[v]) + .05 and not pinned[v]:
                    h[v] = sign * nz2; heapq.heappush(pq, (-nz2, v, e, bear(e, n), n))
    # a "level crossing" in the middle of a ramp (a short connector tied on part-way up) is not one: where a road runs
    # straight through a pinned node raised on both sides, lift the node onto that line and unpin it (no V-dip)
    for it in range(3):
        for n in np.nonzero(pinned)[0]:
            es = [(e, v) for e, v in adj[n] if not (fly[e] or under[e])]
            best = None
            for i in range(len(es)):
                for j in range(i + 1, len(es)):
                    (e1, v1), (e2, v2) = es[i], es[j]
                    if turn(bear(e1, n) + math.pi, bear(e2, n)) > 1.05: continue         # not through (a bend of up to 60 deg is still the same ramp)
                    if abs(h[v1]) > 1 and abs(h[v2]) > 1 and h[v1] * h[v2] > 0:
                        L1, L2 = float(E["length"][e1]), float(E["length"][e2])
                        z = (h[v1] * L2 + h[v2] * L1) / (L1 + L2)
                        if best is None or abs(z) > abs(best): best = z
            if best is not None: h[n] = best; pinned[n] = False
    # cone around each at-grade junction: nothing within d metres of one may be higher (or deeper) than 7 % of d,
    # bridge ends included (OSM often starts a bridge part-way up its ramp), so ramps leave junctions at a sane grade
    dpin = np.full(nn, np.inf); pq = [(0.0, int(n)) for n in np.nonzero(pinned)[0]]
    for _, n in pq: dpin[n] = 0.0
    heapq.heapify(pq)
    while pq:
        d0, n = heapq.heappop(pq)
        if d0 > dpin[n] or d0 > 150: continue
        for e, v in adj[n]:
            d1 = d0 + float(E["length"][e])
            if d1 < dpin[v]: dpin[v] = d1; heapq.heappush(pq, (d1, v))
    # bridge decks themselves keep most of their height (a steeper 12 % cone): OSM often ties a slip road from a
    # nearby junction straight into a deck, and pulling the deck down to it would dip the flyover in the middle
    deckn = np.zeros(nn, bool)
    for e in np.nonzero(fly | under)[0]: deckn[E["u"][e]] = deckn[E["v"][e]] = True
    cap = np.where(deckn, 0.10, 0.07) * dpin
    h = np.sign(h) * np.minimum(np.abs(h), cap)
    # safety net: every road connected to a raised (or sunk) node descends at no more than MAXG, whatever its
    # direction or name (side roads joining a ramp part-way up, slip lanes), so a height never drops off a cliff
    MAXG = 0.08
    for sign in (1, -1):
        pq = [(-abs(h[n]), int(n)) for n in np.nonzero(h * sign > 0)[0]]
        heapq.heapify(pq)
        while pq:
            nz, n = heapq.heappop(pq); z = -nz
            if z < abs(h[n]) - 1e-6: continue
            for e, v in adj[n]:
                if fly[e] or under[e]: continue
                nz2 = z - MAXG * float(E["length"][e])
                if nz2 > abs(h[v]) + .05 and h[v] * sign >= 0 and not pinned[v]:
                    h[v] = sign * nz2; heapq.heappush(pq, (-nz2, v))
    # the no-cliff pass may lift roads beside a level crossing again: the junction cone has the last word
    h = np.sign(h) * np.minimum(np.abs(h), cap)
    # a raised (or sunk) group that never gets high enough to clear anything (a culvert, a little bridge over a drain)
    # is really at grade: flatten it, so there's no pointless hump with walls in the road
    seen = np.zeros(nn, bool)
    for n0 in np.nonzero(h != 0)[0]:
        if seen[n0]: continue
        comp, st_ = [], [int(n0)]; seen[n0] = True
        while st_:
            n = st_.pop(); comp.append(n)
            for e, v in adj[n]:
                if h[v] != 0 and not seen[v] and (h[v] > 0) == (h[n] > 0): seen[v] = True; st_.append(v)
        if max(abs(h[c]) for c in comp) < 2.5:
            for c in comp: h[c] = 0.0
    for e in np.nonzero(fly | under)[0]:
        if h[E["u"][e]] == 0 and h[E["v"][e]] == 0: fly[e] = under[e] = False
    return h, (kind == 2) & under
