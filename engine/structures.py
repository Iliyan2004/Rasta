"""Heights along flyovers, ramps and underpasses, from the junction heights worked out by tools/heights.py."""
import math

GRADE = 0.05         # design grade of a ramp


def edge_z(S, eng, e):
    """Height (m) at each vertex of edge e. Ramps follow a 5 % grade away from the higher/deeper end and then
    level out (a long road touching a flyover is not tilted along its whole length); decks stay level."""
    E = eng.E; g = eng.geom[e]; a, b = float(S["h"][E["u"][e]]), float(S["h"][E["v"][e]])
    if a == 0 and b == 0: return None
    L = [0.0]
    for p, q in zip(g, g[1:]): L.append(L[-1] + math.hypot((q[0] - p[0]) * 111195, (q[1] - p[1]) * 111195 * math.cos(math.radians(p[0]))))
    T = L[-1] or 1
    if a * b < 0: return [round(a + (b - a) * x / T, 2) for x in L]
    sg = 1 if a + b > 0 else -1; A, B = abs(a), abs(b)
    if abs(A - B) < .01: return [round(sg * A, 2)] * len(L)                       # level deck / tunnel floor
    # ramp: descend at the design grade from whichever end is raised (or sunk), never past that end's height
    # a road too short to get between its two node heights at the design grade (e.g. a side road joining a ramp
    # part-way up) runs straight between them instead: steeper, but continuous at both ends (never a cliff)
    if max(A, B) - GRADE * T > min(A, B): return [round(sg * (A + (B - A) * x / T), 2) for x in L]
    return [round(sg * min(max(A, B), max(A - GRADE * x, B - GRADE * (T - x), 0.0)), 2) for x in L]
