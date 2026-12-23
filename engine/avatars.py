"""Shaped low-poly vehicle avatars (cars by body style, motorcycles by type), original geometry, any body colour.

Bodies are lofted: a list of cross-sections along the length (each a chamfered rectangle with its own width, floor and
roof height) joined by flat-shaded quads, so bonnets slope, windscreens rake and roofs curve instead of being boxes.
glTF convention: +Y up, front of the vehicle towards -Z, metres.
"""
import math
import numpy as np

# ------------------------------------------------------------------ primitives -> (P, N, I) flat shaded


def _tri_mesh(tris):
    P, N, I = [], [], []
    for a, b, c in tris:
        a, b, c = np.array(a, float), np.array(b, float), np.array(c, float)
        n = np.cross(b - a, c - a); ln = np.linalg.norm(n)
        if ln < 1e-12: continue
        n = n / ln; k = len(P)
        P += [tuple(a), tuple(b), tuple(c)]; N += [tuple(n)] * 3; I += [k, k + 1, k + 2]
    return P, N, I


def _section(z, w, y0, y1, ch):
    """Chamfered rectangle cross-section at length position z (8 points, counter-clockwise seen from the front)."""
    h = y1 - y0; c = min(ch * w, ch * h, w / 2 - 1e-3, h / 2 - 1e-3); x = w / 2
    return [(-x, y0 + c, z), (-x + c, y0, z), (x - c, y0, z), (x, y0 + c, z),
            (x, y1 - c, z), (x - c, y1, z), (-x + c, y1, z), (-x, y1 - c, z)]


def loft(secs, ch=.22, caps=True, xoff=0.0):
    """secs: [(z, width, floor, roof)] from front to back."""
    S = [[(p[0] + xoff, p[1], p[2]) for p in _section(z, w, y0, y1, ch)] for z, w, y0, y1 in secs]
    tris = []
    for a, b in zip(S, S[1:]):
        n = len(a)
        for i in range(n):
            j = (i + 1) % n
            tris += [(a[i], b[i], b[j]), (a[i], b[j], a[j])]
    if caps:
        for s, flip in ((S[0], True), (S[-1], False)):
            c = tuple(np.mean(s, 0))
            for i in range(len(s)):
                j = (i + 1) % len(s)
                tris.append((c, s[j], s[i]) if flip else (c, s[i], s[j]))
    P, N, I = _tri_mesh(tris)
    return _outward(P, N, I, np.mean([p for s in S for p in s], 0))


def _outward(P, N, I, centre):
    """Flip triangles whose normal points into the body (keeps lighting right whatever the winding)."""
    P, N, I = list(P), list(N), list(I)
    for t in range(0, len(I), 3):
        a = np.array(P[I[t]]); n = np.array(N[I[t]])
        if np.dot(a - centre, n) < 0:
            I[t + 1], I[t + 2] = I[t + 2], I[t + 1]
            for k in range(3): N[I[t + k]] = tuple(-np.array(N[I[t + k]]))
    return P, N, I


def box(c, s):
    cx, cy, cz = c; w, h, l = (v / 2 for v in s)
    return loft([(cz - l, 2 * w, cy - h, cy + h), (cz + l, 2 * w, cy - h, cy + h)], ch=0.001)


def cyl(c, r, length, axis="x", seg=16):
    cx, cy, cz = c; tris = []
    ring = [(math.cos(2 * math.pi * k / seg) * r, math.sin(2 * math.pi * k / seg) * r) for k in range(seg)]
    def pt(a, b, t): return (cx + t, cy + a, cz + b) if axis == "x" else (cx + a, cy + b, cz + t) if axis == "z" else (cx + a, cy + t, cz + b)
    for k in range(seg):
        (a0, b0), (a1, b1) = ring[k], ring[(k + 1) % seg]
        tris += [(pt(a0, b0, -length / 2), pt(a1, b1, -length / 2), pt(a1, b1, length / 2)), (pt(a0, b0, -length / 2), pt(a1, b1, length / 2), pt(a0, b0, length / 2))]
        tris += [(pt(0, 0, -length / 2), pt(a1, b1, -length / 2), pt(a0, b0, -length / 2)), (pt(0, 0, length / 2), pt(a0, b0, length / 2), pt(a1, b1, length / 2))]
    P, N, I = _tri_mesh(tris)
    return _outward(P, N, I, np.array(c, float))


def wheel(parts, x, y, z, r, w, spokes=False):
    parts.append(("tyre", cyl((x, y, z), r, w)))
    parts.append(("rim", cyl((x + (w / 2 + .005) * (1 if x >= 0 else -1), y, z), r * (.62 if not spokes else .9), .02)))
    if spokes:
        parts.append(("dark", cyl((x, y, z), r * .82, w * .6)))


# ------------------------------------------------------------------ cars
# body style: overall (length, width), lower-body sections and greenhouse sections as fractions of the length
# lower: (t, width factor, floor, top) along the length t=0 nose .. 1 tail; cabin: (t, width factor, top) between the pillars
CAR = {
    "sedan": dict(L=4.6, W=1.80, wr=.32, lower=[(0, .86, .28, .62), (.04, .96, .24, .74), (.22, 1, .22, .84), (.30, 1, .22, .88), (.70, 1, .22, .90), (.80, 1, .24, .92), (.96, .96, .26, .86), (1, .88, .30, .74)],
                  cabin=[(.29, .90, .88), (.40, .84, 1.40), (.62, .84, 1.42), (.79, .90, .92)]),
    "hatchback": dict(L=4.0, W=1.75, wr=.31, lower=[(0, .86, .28, .62), (.05, .96, .24, .76), (.24, 1, .22, .86), (.85, 1, .22, .92), (.97, .97, .26, .9), (1, .9, .3, .8)],
                      cabin=[(.30, .9, .9), (.43, .86, 1.44), (.86, .86, 1.42), (.97, .9, .94)]),
    "mini": dict(L=3.4, W=1.48, wr=.27, lower=[(0, .88, .26, .6), (.05, .97, .22, .74), (.2, 1, .2, .8), (.9, 1, .2, .86), (1, .94, .26, .8)],
                 cabin=[(.22, .92, .84), (.36, .9, 1.46), (.9, .9, 1.46), (.99, .92, .9)]),
    "suv": dict(L=4.7, W=1.90, wr=.38, lower=[(0, .88, .36, .80), (.05, .97, .32, .98), (.23, 1, .3, 1.06), (.86, 1, .3, 1.1), (.97, .97, .34, 1.06), (1, .9, .4, .94)],
                cabin=[(.27, .92, 1.08), (.40, .88, 1.72), (.88, .88, 1.72), (.97, .92, 1.12)]),
    "pickup": dict(L=5.3, W=1.90, wr=.38, lower=[(0, .88, .38, .82), (.05, .97, .34, 1.0), (.22, 1, .32, 1.08), (1, 1, .32, 1.06)],
                   cabin=[(.25, .92, 1.1), (.34, .88, 1.78), (.52, .88, 1.78), (.55, .92, 1.1)], bed=(.56, .99)),
    "van": dict(L=4.8, W=1.85, wr=.33, lower=[(0, .9, .3, .78), (.06, .98, .26, .96), (.16, 1, .24, 1.02), (.98, 1, .24, 1.04), (1, .96, .28, .98)],
                cabin=[(.12, .94, 1.0), (.24, .92, 1.9), (.98, .92, 1.9), (1, .94, 1.04)]),
    "coupe": dict(L=4.5, W=1.85, wr=.33, lower=[(0, .86, .24, .56), (.05, .96, .2, .66), (.30, 1, .2, .78), (.75, 1, .2, .82), (.95, .97, .22, .8), (1, .9, .26, .7)],
                  cabin=[(.33, .9, .8), (.47, .82, 1.24), (.6, .82, 1.24), (.82, .9, .84)]),
}


def car_parts(body):
    s = CAR.get(body, CAR["sedan"]); L, W, wr = s["L"], s["W"], s["wr"]
    Z = lambda t: -L / 2 + t * L
    p = [("body", loft([(Z(t), W * wf, y0, y1) for t, wf, y0, y1 in s["lower"]], ch=.28))]
    cab = s["cabin"]; belt = max(y1 for _, _, _, y1 in s["lower"]) - .04
    # greenhouse: glass sides, roof panel on top in the body colour
    p.append(("glass", loft([(Z(t), W * wf, belt, top) for t, wf, top in cab], ch=.3)))
    roof = [(Z(t), W * wf * .86, top - .02, top + .025) for t, wf, top in cab[1:-1]]
    if len(roof) >= 2: p.append(("body", loft(roof, ch=.4)))
    for t, wf, top in (cab[1], cab[-2]):                                          # pillars
        for sx in (-1, 1): p.append(("body", box((sx * W * wf * .43, (belt + top) / 2, Z(t)), (.06, top - belt, .08))))
    if "bed" in s:                                                                # pickup bed: open, walls
        a, b = s["bed"]; zc, ln = (Z(a) + Z(b)) / 2, Z(b) - Z(a); top = max(y1 for _, _, _, y1 in s["lower"])
        p.append(("dark", box((0, top + .005, zc), (W * .9, .01, ln))))
        for sx in (-1, 1): p.append(("body", box((sx * W * .47, top + .18, zc), (.06, .36, ln))))
        p.append(("body", box((0, top + .18, Z(b) - .03), (W * .94, .36, .06))))
    # lights, grille, bumpers, mirrors
    fy = s["lower"][1][3] - .12
    for sx in (-1, 1):
        p.append(("light", box((sx * W * .33, fy, Z(0) + .06), (W * .2, .1, .05))))
        p.append(("tail", box((sx * W * .36, s["lower"][-2][3] - .12, Z(1) - .04), (W * .18, .12, .05))))
        p.append(("body", box((sx * (W / 2 + .05), belt + .08, Z(cab[0][0]) + .15), (.1, .08, .16))))     # mirror
    p.append(("dark", box((0, fy - .02, Z(0) + .02), (W * .38, .14, .04))))                            # grille
    p.append(("dark", box((0, .3, Z(0) + .03), (W * .9, .1, .08))))                                    # bumpers
    p.append(("dark", box((0, .32, Z(1) - .03), (W * .9, .1, .08))))
    ax = L / 2 - wr - (.55 if body != "van" else .4)
    for sx in (-1, 1):
        for sz in (-ax, ax): wheel(p, sx * (W / 2 - .1), wr, sz, wr, .24)
    return p


# ------------------------------------------------------------------ motorcycles
def bike_parts(kind):
    p = []; r = .3 if kind != "scooter" else .22; wb = {"standard": 1.25, "sport": 1.4, "cruiser": 1.6, "scooter": 1.3}.get(kind, 1.25)
    zf, zb = -wb / 2, wb / 2
    for z in (zf, zb): wheel(p, 0, r, z, r, .1 if kind != "cruiser" else .14, spokes=kind == "standard")
    if kind == "scooter":
        p.append(("body", loft([(zf + .12, .34, .3, .9), (zf + .3, .36, .25, 1.0), (zf + .42, .3, .22, .4), (zb - .35, .3, .22, .42), (zb - .3, .4, .3, .74), (zb + .1, .36, .36, .72)], ch=.35)))
        p.append(("dark", box((0, .82, zb - .15), (.3, .08, .6))))                                     # seat
        p.append(("dark", box((0, 1.05, zf + .18), (.62, .04, .04))))                                  # handlebar
        p.append(("light", box((0, .95, zf + .05), (.14, .08, .04))))
        return p
    # frame / engine
    p.append(("dark", box((0, r + .08, 0), (.26, .3, .42))))                                          # engine block
    p.append(("rim", cyl((.12, r - .02, .25), .04, .8, axis="z")))                                    # exhaust
    tank = {"standard": [(-.3, .26, .66, .86), (-.1, .32, .64, .92), (.12, .26, .66, .86)], "sport": [(-.38, .3, .64, .92), (-.12, .36, .62, .98), (.1, .28, .66, .9)],
            "cruiser": [(-.35, .3, .6, .82), (-.05, .36, .58, .88), (.2, .28, .6, .8)]}[kind]
    p.append(("body", loft(tank, ch=.45)))
    seat = (.2, .5) if kind != "cruiser" else (.2, .6)
    p.append(("dark", loft([(seat[0], .26, .66 if kind != "cruiser" else .58, .76 if kind != "cruiser" else .66), (seat[1], .24, .7 if kind != "cruiser" else .58, .8 if kind != "cruiser" else .7)], ch=.4)))
    p.append(("body", loft([(seat[1] - .05, .2, .66, .76), (zb + .15, .14, .7, .78)], ch=.4)))        # tail
    if kind == "sport":
        p.append(("body", loft([(zf - .02, .3, .48, .7), (zf + .12, .4, .38, .98), (zf + .32, .42, .4, .9)], ch=.4)))   # fairing
        p.append(("glass", box((0, 1.0, zf + .1), (.26, .14, .04))))
    for sx in (-1, 1): p.append(("rim", cyl((sx * .1, (r + .95) / 2, zf + .12), .025, .95 - r, axis="y")))   # fork legs
    hb = {"standard": .98, "sport": .86, "cruiser": 1.02}[kind]
    p.append(("dark", box((0, hb, zf + .22), (.7 if kind != "sport" else .5, .03, .03))))              # handlebar
    p.append(("light", cyl((0, hb - .08, zf + .08), .08, .05, axis="z")))                              # headlamp
    p.append(("tail", box((0, .74, zb + .16), (.1, .05, .03))))
    if kind != "cruiser":
        for z in (zf, zb): p.append(("body", box((0, 2 * r + .03, z), (.14, .03, .5))))               # mudguards
    return p


BIKES = ["standard", "sport", "scooter", "cruiser"]
