"""Generate original low-poly vehicle models (glTF binary .glb) for the 3D navigation puck.

Units are metres, glTF convention: +Y up, vehicle front points to -Z (checked against the map at runtime).
Each part is a box / cylinder / sphere with a flat-shaded PBR material. No third-party assets.
"""
import json, math, os, struct
import numpy as np

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "models")
os.makedirs(OUT, exist_ok=True)

MAT = {  # name: (rgba, metallic, roughness)
    "body": ((0.04, 0.45, 1.0, 1), 0.3, 0.35), "glass": ((0.08, 0.12, 0.18, 1), 0.1, 0.1),
    "tyre": ((0.05, 0.05, 0.06, 1), 0.0, 0.9), "rim": ((0.75, 0.77, 0.8, 1), 0.8, 0.3),
    "light": ((1.0, 0.95, 0.75, 1), 0.0, 0.2), "tail": ((0.9, 0.08, 0.08, 1), 0.0, 0.3),
    "dark": ((0.12, 0.13, 0.15, 1), 0.2, 0.6), "skin": ((0.85, 0.65, 0.5, 1), 0.0, 0.8),
    "cloth": ((0.04, 0.45, 1.0, 1), 0.0, 0.8), "yellow": ((1.0, 0.78, 0.1, 1), 0.2, 0.4),
    "green": ((0.1, 0.55, 0.3, 1), 0.2, 0.5), "white": ((0.95, 0.95, 0.96, 1), 0.1, 0.4),
}


def box(c, s):
    """Axis-aligned box: centre c=(x,y,z), size s=(w,h,l). Returns (pos, nrm, idx) flat shaded."""
    cx, cy, cz = c; w, h, l = (v / 2 for v in s)
    faces = [((1, 0, 0), [(w, -h, -l), (w, h, -l), (w, h, l), (w, -h, l)]),
             ((-1, 0, 0), [(-w, -h, l), (-w, h, l), (-w, h, -l), (-w, -h, -l)]),
             ((0, 1, 0), [(-w, h, -l), (-w, h, l), (w, h, l), (w, h, -l)]),
             ((0, -1, 0), [(-w, -h, l), (-w, -h, -l), (w, -h, -l), (w, -h, l)]),
             ((0, 0, 1), [(w, -h, l), (w, h, l), (-w, h, l), (-w, -h, l)]),
             ((0, 0, -1), [(-w, -h, -l), (-w, h, -l), (w, h, -l), (w, -h, -l)])]
    P, N, I = [], [], []
    for n, vs in faces:
        b = len(P)
        P += [(cx + x, cy + y, cz + z) for x, y, z in vs]; N += [n] * 4
        I += [b, b + 1, b + 2, b, b + 2, b + 3]
    return P, N, I


def cyl(c, r, length, axis="x", seg=14):
    """Cylinder centred at c along an axis (wheels along x)."""
    P, N, I = [], [], []
    def v(a, t):   # a: angle, t: axial offset
        y, z = r * math.cos(a), r * math.sin(a)
        return {"x": (t, y, z), "y": (y, t, z), "z": (y, z, t)}[axis]
    def n_(a):
        return {"x": (0, math.cos(a), math.sin(a)), "y": (math.cos(a), 0, math.sin(a)), "z": (math.cos(a), math.sin(a), 0)}[axis]
    ax = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}[axis]
    add = lambda p: tuple(c[i] + p[i] for i in range(3))
    h = length / 2
    for k in range(seg):   # side
        a0, a1 = 2 * math.pi * k / seg, 2 * math.pi * (k + 1) / seg; b = len(P)
        P += [add(v(a0, -h)), add(v(a1, -h)), add(v(a1, h)), add(v(a0, h))]
        am = (a0 + a1) / 2; N += [n_(am)] * 4; I += [b, b + 2, b + 1, b, b + 3, b + 2]
    for sgn in (-1, 1):    # caps
        b = len(P); P.append(add(tuple(sgn * h * x for x in ax))); N.append(tuple(sgn * x for x in ax))
        for k in range(seg):
            P.append(add(v(2 * math.pi * k / seg, sgn * h))); N.append(tuple(sgn * x for x in ax))
        for k in range(seg):
            a, bb = b + 1 + k, b + 1 + (k + 1) % seg
            I += [b, a, bb] if sgn > 0 else [b, bb, a]
    return P, N, I


def sphere(c, r, seg=10):
    P, N, I = [], [], []
    for i in range(seg + 1):
        th = math.pi * i / seg
        for j in range(seg * 2 + 1):
            ph = 2 * math.pi * j / (seg * 2)
            n = (math.sin(th) * math.cos(ph), math.cos(th), math.sin(th) * math.sin(ph))
            P.append(tuple(c[k] + r * n[k] for k in range(3))); N.append(n)
    W = seg * 2 + 1
    for i in range(seg):
        for j in range(seg * 2):
            a, b = i * W + j, (i + 1) * W + j
            I += [a, a + 1, b, a + 1, b + 1, b]
    return P, N, I


def wheel(parts, x, y, z, r, w):
    parts.append(("tyre", cyl((x, y, z), r, w))); parts.append(("rim", cyl((x + (w / 2 + .01) * (1 if x > 0 else -1), y, z), r * .55, .02)))


# ---------------------------------------------------------------- vehicles (front = -Z)
def car():
    p = []
    p.append(("body", box((0, .55, 0), (1.8, .6, 4.4))))             # lower body
    p.append(("body", box((0, 1.05, .25), (1.6, .5, 2.3))))           # cabin
    p.append(("glass", box((0, 1.07, -.92), (1.5, .4, .04))))         # windscreen
    p.append(("glass", box((0, 1.07, 1.42), (1.5, .38, .04))))        # rear window
    for sx in (-1, 1): p.append(("glass", box((sx * .81, 1.07, .25), (.02, .36, 2.1))))
    for sx in (-1, 1):
        p.append(("light", box((sx * .62, .62, -2.21), (.4, .14, .04))))
        p.append(("tail", box((sx * .62, .65, 2.21), (.4, .14, .04))))
    for sx in (-1, 1):
        for sz in (-1.35, 1.35): wheel(p, sx * .86, .34, sz, .34, .24)
    return p


def motorcycle():
    p = []
    wheel(p, 0, .32, -.72, .32, .12); wheel(p, 0, .32, .72, .32, .14)
    p.append(("body", box((0, .62, -.05), (.32, .32, 1.0))))          # tank/body
    p.append(("dark", box((0, .78, .42), (.28, .1, .55))))            # seat
    p.append(("rim", box((0, .78, -.62), (.06, .6, .06))))            # fork
    p.append(("dark", box((0, 1.05, -.6), (.7, .05, .05))))           # handlebar
    p.append(("light", box((0, .9, -.72), (.16, .12, .06))))
    p.append(("cloth", box((0, 1.15, .3), (.42, .6, .3))))            # rider torso
    p.append(("skin", sphere((0, 1.58, .22), .14)))                   # helmet/head
    p.append(("dark", sphere((0, 1.6, .22), .16)))
    return p


def bicycle():
    p = []
    wheel(p, 0, .34, -.55, .34, .04); wheel(p, 0, .34, .55, .34, .04)
    p.append(("green", box((0, .58, 0), (.05, .05, 1.0))))
    p.append(("green", box((0, .75, .15), (.05, .45, .05))))
    p.append(("dark", box((0, .98, .2), (.12, .05, .22))))
    p.append(("dark", box((0, .95, -.48), (.5, .04, .04))))
    p.append(("cloth", box((0, 1.25, .1), (.38, .55, .26))))
    p.append(("skin", sphere((0, 1.65, .02), .13)))
    return p


def person():
    p = []
    p.append(("cloth", box((0, 1.15, 0), (.42, .6, .24))))
    for sx in (-1, 1): p.append(("dark", box((sx * .1, .45, 0), (.14, .85, .16))))
    for sx in (-1, 1): p.append(("cloth", box((sx * .27, 1.12, 0), (.1, .55, .12))))
    p.append(("skin", sphere((0, 1.62, 0), .14)))
    p.append(("white", box((0, 1.3, -.13), (.18, .18, .02))))         # chest mark shows facing direction
    return p


def bus():
    p = []
    p.append(("body", box((0, 1.55, 0), (2.5, 2.5, 11.5))))
    for sx in (-1, 1): p.append(("glass", box((sx * 1.26, 2.0, .3), (.02, .9, 9.5))))
    p.append(("glass", box((0, 2.0, -5.76), (2.2, 1.2, .04))))
    for sx in (-1, 1): p.append(("light", box((sx * .9, .75, -5.76), (.35, .18, .04))))
    for sx in (-1, 1):
        for sz in (-3.8, 3.6): wheel(p, sx * 1.15, .5, sz, .5, .32)
    return p


def truck():
    p = []
    p.append(("body", box((0, 1.5, -2.7), (2.4, 2.2, 2.0))))          # cab
    p.append(("glass", box((0, 1.95, -3.71), (2.1, .8, .04))))
    p.append(("white", box((0, 1.8, 1.3), (2.5, 2.8, 6.0))))          # box
    for sx in (-1, 1): p.append(("light", box((sx * .9, .8, -3.71), (.35, .18, .04))))
    for sx in (-1, 1):
        for sz in (-2.7, .9, 2.8): wheel(p, sx * 1.12, .5, sz, .5, .34)
    return p


def rickshaw():
    p = []
    p.append(("yellow", box((0, .75, .3), (1.3, .7, 1.8))))
    p.append(("green", box((0, 1.55, .35), (1.36, .08, 2.0))))        # canopy
    for sx in (-1, 1):
        for sz in (-.55, 1.2): p.append(("dark", box((sx * .64, 1.15, sz), (.05, .8, .05))))
    p.append(("glass", box((0, 1.25, -.62), (1.1, .5, .03))))
    p.append(("yellow", box((0, .65, -1.0), (.5, .5, .5))))           # nose
    p.append(("light", box((0, .78, -1.26), (.2, .14, .03))))
    wheel(p, 0, .26, -1.05, .26, .12)
    for sx in (-1, 1): wheel(p, sx * .7, .26, .75, .26, .14)
    return p


def write_glb(name, parts):
    by = {}
    for m, (P, N, I) in parts:
        g = by.setdefault(m, ([], [], []))
        b = len(g[0]); g[0].extend(P); g[1].extend(N); g[2].extend(i + b for i in I)
    bin_, views, accs, prims, mats = bytearray(), [], [], [], []
    def add(arr, target, comp, typ, mm=False):
        off = len(bin_); data = arr.tobytes(); bin_.extend(data)
        while len(bin_) % 4: bin_.append(0)
        views.append({"buffer": 0, "byteOffset": off, "byteLength": len(data), "target": target})
        a = {"bufferView": len(views) - 1, "componentType": comp, "count": len(arr), "type": typ}
        if mm: a["min"] = arr.min(0).tolist(); a["max"] = arr.max(0).tolist()
        accs.append(a); return len(accs) - 1
    for m, (P, N, I) in by.items():
        col, met, rough = MAT[m]
        mats.append({"name": m, "pbrMetallicRoughness": {"baseColorFactor": list(col), "metallicFactor": met, "roughnessFactor": rough}})
        pa = add(np.array(P, np.float32), 34962, 5126, "VEC3", True)
        na = add(np.array(N, np.float32), 34962, 5126, "VEC3")
        ia = add(np.array(I, np.uint32), 34963, 5125, "SCALAR")
        prims.append({"attributes": {"POSITION": pa, "NORMAL": na}, "indices": ia, "material": len(mats) - 1})
    gltf = {"asset": {"version": "2.0", "generator": "rasta make_models.py"}, "scene": 0, "scenes": [{"nodes": [0]}],
            "nodes": [{"mesh": 0, "name": name}], "meshes": [{"primitives": prims}], "materials": mats,
            "buffers": [{"byteLength": len(bin_)}], "bufferViews": views, "accessors": accs}
    js = json.dumps(gltf, separators=(",", ":")).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    out = struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(bin_))
    out += struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(bin_), 0x004E4942) + bytes(bin_)
    open(os.path.join(OUT, name + ".glb"), "wb").write(out)
    return len(out)


COLOURS = {"blue": (0.04, 0.45, 1.0), "white": (0.93, 0.94, 0.95), "black": (0.06, 0.06, 0.07), "silver": (0.62, 0.64, 0.68),
           "red": (0.85, 0.08, 0.1), "green": (0.08, 0.5, 0.3)}

if __name__ == "__main__":
    total = 0
    for col, rgb in COLOURS.items():
        MAT["body"] = ((*rgb, 1), 0.35, 0.3); MAT["cloth"] = ((*rgb, 1), 0.0, 0.8)
        for nm, fn in [("car", car), ("motorcycle", motorcycle), ("bicycle", bicycle), ("person", person),
                       ("bus", bus), ("truck", truck), ("rickshaw", rickshaw)]:
            total += write_glb(f"{nm}-{col}", fn())
    print(len(COLOURS) * 7, "models,", total // 1024, "KB")
