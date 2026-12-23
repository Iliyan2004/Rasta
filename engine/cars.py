"""Car database + per-car 3D models.

Makes / models: the NHTSA vPIC open vehicle database (public, no key; every make sold in the US market, which covers
nearly every global brand), merged with the Pakistan / Asia market models vPIC does not list. Each list is fetched
once and cached in data/cars/. Body style per model comes from vPIC's vehicle type (car / MPV / truck) refined by
name, so the 3D model matches the shape. 3D models are generated on demand in any colour (exact hex) and cached.
Nothing about the user is sent anywhere: only make names go to vPIC.
"""
import json, os, re, threading, time
import requests

from paths import D
CACHE = os.path.join(D, "cars"); os.makedirs(CACHE, exist_ok=True)
MODELS = os.path.join(CACHE, "glb"); os.makedirs(MODELS, exist_ok=True)
VPIC = "https://vpic.nhtsa.dot.gov/api/vehicles"
_lock = threading.Lock()

# Pakistan / regional models (vPIC is US-market): make -> [(model, body)]
EXTRA = {
    "Suzuki": [("Mehran", "mini"), ("Alto", "mini"), ("Cultus", "hatchback"), ("Wagon R", "hatchback"), ("Swift", "hatchback"),
               ("Bolan", "van"), ("Every", "van"), ("Ravi", "pickup"), ("Ciaz", "sedan"), ("Vitara", "suv"), ("Jimny", "suv"), ("Khyber", "hatchback")],
    "Toyota": [("Corolla", "sedan"), ("Corolla Altis", "sedan"), ("Corolla Cross", "suv"), ("Yaris", "sedan"), ("Vitz", "hatchback"),
               ("Aqua", "hatchback"), ("Prius", "hatchback"), ("Hilux Revo", "pickup"), ("Fortuner", "suv"), ("Land Cruiser", "suv"),
               ("Prado", "suv"), ("Hiace", "van"), ("Passo", "mini"), ("Raize", "suv"), ("Rush", "suv")],
    "Honda": [("City", "sedan"), ("Civic", "sedan"), ("BR-V", "suv"), ("HR-V", "suv"), ("Vezel", "suv"), ("N-Wgn", "mini"), ("N-Box", "mini"), ("Fit", "hatchback")],
    "Daihatsu": [("Mira", "mini"), ("Move", "mini"), ("Cuore", "mini"), ("Hijet", "van")],
    "Changan": [("Alsvin", "sedan"), ("Karvaan", "van"), ("Oshan X7", "suv"), ("M9", "pickup")],
    "Proton": [("Saga", "sedan"), ("X70", "suv")],
    "Prince": [("Pearl", "mini")],
    "United": [("Bravo", "mini"), ("Alpha", "hatchback")],
    "FAW": [("V2", "hatchback"), ("Carrier", "pickup"), ("X-PV", "van")],
    "Kia": [("Picanto", "hatchback"), ("Sportage", "suv"), ("Stonic", "suv"), ("Sorento", "suv"), ("Carnival", "van")],
    "Hyundai": [("Tucson", "suv"), ("Elantra", "sedan"), ("Sonata", "sedan"), ("Santa Fe", "suv"), ("Porter", "pickup")],
    "MG": [("HS", "suv"), ("ZS", "suv"), ("MG5", "sedan")],
    "Haval": [("H6", "suv"), ("Jolion", "suv")],
    "BAIC": [("BJ40", "suv")],
    "DFSK": [("Glory 580", "suv")],
    "Chery": [("Tiggo 4 Pro", "suv"), ("Tiggo 8 Pro", "suv")],
    "Peugeot": [("2008", "suv")],
    "Isuzu": [("D-Max", "pickup")],
}
BIKE_EXTRA = {
    "Honda": [("CD 70", "standard"), ("CD 70 Dream", "standard"), ("Pridor", "standard"), ("CG 125", "standard"), ("CB 125F", "standard"), ("CB 150F", "sport")],
    "Yamaha": [("YBR 125", "standard"), ("YBR 125G", "standard"), ("YB 125Z", "standard"), ("YZF-R15", "sport")],
    "Suzuki": [("GD 110S", "standard"), ("GS 150", "standard"), ("GR 150", "standard"), ("GSX-R150", "sport")],
    "United": [("US 70", "standard"), ("US 125", "standard")], "Road Prince": [("RP 70", "standard"), ("Wego 150", "sport")],
    "Super Power": [("SP 70", "standard")], "Unique": [("UD 70", "standard")], "Super Star": [("SS 70", "standard")],
    "Vespa": [("Primavera", "scooter"), ("GTS", "scooter")],
}
_SCOOT = re.compile(r"\b(scooter|vespa|primavera|gts|pcx|nmax|xmax|activa|dio|burgman|address|lead|vision|zip|jog|aerox|forza|sh\d*)\b", re.I)
_SPORT = re.compile(r"(?:^|[^a-z])(r\d+[a-z]*|yzf|cbr|gsx-?r|ninja|zx-?\d+|panigale|rsv|s\s?1000|duke|rc\s?\d+|mt-?\d+|fz)", re.I)
_CRUISE = re.compile(r"\b(cruiser|harley|softail|sportster|fat boy|road king|street glide|rebel|shadow|vulcan|bolt|boulevard|indian|scout|chief|bobber|classic 350|bullet|meteor)\b", re.I)


def bike_body(name):
    return "scooter" if _SCOOT.search(name) else "sport" if _SPORT.search(name) else "cruiser" if _CRUISE.search(name) else "standard"


def bike_makes():
    def fetch():
        r = requests.get(f"{VPIC}/GetMakesForVehicleType/motorcycle", params={"format": "json"}, timeout=40).json()
        return sorted({(m.get("MakeName") or "").strip().title() for m in r.get("Results", []) if (m.get("MakeName") or "").strip()})
    with _lock:
        v = _cached("bike_makes", fetch) or []
    names = {n.lower(): n for n in v}
    for m in BIKE_EXTRA: names.setdefault(m.lower(), m)
    return sorted(names.values(), key=str.lower)


def bike_models(make):
    make = make.strip()[:60]
    def fetch():
        r = requests.get(f"{VPIC}/GetModelsForMakeYear/make/{requests.utils.quote(make)}/vehicletype/motorcycle", params={"format": "json"}, timeout=40).json()
        return {n: bike_body(n) for n in ((m.get("Model_Name") or "").strip() for m in r.get("Results", [])) if n}
    v = _cached("bike_models_" + make, fetch) or {}
    for k, ex in BIKE_EXTRA.items():
        if k.lower() == make.lower():
            for n, b in ex: v.setdefault(n, b)
    return sorted(([n, b] for n, b in v.items()), key=lambda x: x[0].lower())


BODIES = ["sedan", "hatchback", "mini", "suv", "pickup", "van", "coupe"]
_SUV = re.compile(r"\b(suv|cross|cruiser|prado|tiggo|vitara|tucson|sportage|cr-v|rav4|x[1-7]\b|q[2-8]\b|gl[abcs]|explorer|tahoe|escape|wrangler|cherokee|4runner|highlander|pathfinder|outlander|range rover|defender|santa fe|sorento|kona|seltos|telluride|pilot|passport|forester|outback|ascent|equinox|traverse|blazer|bronco|edge|expedition|navigator|escalade)\b", re.I)
_PICK = re.compile(r"\b(pickup|hilux|revo|ranger|f-?150|f-?250|silverado|sierra|tacoma|tundra|ram|frontier|titan|colorado|canyon|ridgeline|gladiator|d-max|navara|triton|maverick)\b", re.I)
_VAN = re.compile(r"\b(van|hiace|bolan|transit|sprinter|odyssey|sienna|carnival|caravan|pacifica|express|savana|metris|promaster|every|hijet|karvaan)\b", re.I)
_COUPE = re.compile(r"\b(coupe|mustang|camaro|corvette|911|supra|gt-?r|brz|86|miata|mx-5|challenger|z4|tt|r8|huracan|aventador)\b", re.I)
_HATCH = re.compile(r"\b(hatch|golf|polo|fit|yaris hatch|i3|leaf|bolt|swift|fiesta|mini|clio|208|micra|picanto|rio|spark|vitz|aqua|prius)\b", re.I)


def body_for(name, vtype=""):
    for rx, b in ((_PICK, "pickup"), (_VAN, "van"), (_SUV, "suv"), (_COUPE, "coupe"), (_HATCH, "hatchback")):
        if rx.search(name): return b
    v = vtype.lower()
    return "pickup" if "truck" in v else "suv" if "multipurpose" in v or v == "mpv" else "sedan"


def _cached(name, fetch, ttl=30 * 86400):
    f = os.path.join(CACHE, re.sub(r"[^a-z0-9_-]+", "_", name.lower()) + ".json")
    if os.path.exists(f) and time.time() - os.path.getmtime(f) < ttl:
        return json.load(open(f, encoding="utf-8"))
    try:
        v = fetch()
        json.dump(v, open(f, "w", encoding="utf-8"))
        return v
    except Exception as e:
        print("cars: fetch failed", name, e)
        return json.load(open(f, encoding="utf-8")) if os.path.exists(f) else None


def makes():
    def fetch():
        out = {}
        for vt in ("car", "multipurpose passenger vehicle (mpv)"):
            r = requests.get(f"{VPIC}/GetMakesForVehicleType/{vt}", params={"format": "json"}, timeout=40).json()
            for m in r.get("Results", []):
                n = (m.get("MakeName") or "").strip()
                if n: out[n.title() if n.isupper() and len(n) > 3 else n] = 1
        return sorted(out)
    with _lock:
        v = _cached("makes", fetch) or []
    names = {n.lower(): n for n in v}
    for m in EXTRA:
        names.setdefault(m.lower(), m)
    return sorted(names.values(), key=str.lower)


def models(make):
    make = make.strip()[:60]
    def fetch():
        out = {}
        for vt in ("car", "mpv", "truck"):
            r = requests.get(f"{VPIC}/GetModelsForMakeYear/make/{requests.utils.quote(make)}/vehicletype/{vt}", params={"format": "json"}, timeout=40).json()
            for m in r.get("Results", []):
                n = (m.get("Model_Name") or "").strip()
                if n and n not in out: out[n] = body_for(n, vt)
        return out
    v = _cached("models_" + make, fetch) or {}
    for k, ex in EXTRA.items():
        if k.lower() == make.lower():
            for n, b in ex: v.setdefault(n, b)
    return sorted(([n, b] for n, b in v.items()), key=lambda x: x[0].lower())


# ---------------------------------------------------------------- 3D model per body style, any colour
import make_models as MM
box, wheel = MM.box, MM.wheel
# (length, width, body height, cabin height, cabin length, cabin offset, wheel radius); front = -Z
DIMS = {"sedan": (4.6, 1.8, .6, .5, 2.3, .25, .33), "hatchback": (4.0, 1.75, .62, .55, 2.2, .45, .32),
        "mini": (3.4, 1.48, .6, .62, 2.1, .3, .28), "suv": (4.7, 1.9, .8, .62, 2.9, .45, .4),
        "pickup": (5.3, 1.9, .8, .62, 1.9, -.75, .4), "van": (4.8, 1.85, .9, .95, 3.9, .25, .34),
        "coupe": (4.5, 1.85, .52, .4, 1.9, .35, .34)}
LENGTH = {b: d[0] for b, d in DIMS.items()}


def body_parts(body):
    L, W, bh, ch, cl, co, wr = DIMS.get(body, DIMS["sedan"])
    p = []; y0 = wr + .02 + bh / 2
    p.append(("body", box((0, y0, 0), (W, bh, L))))
    cy = y0 + bh / 2 + ch / 2
    p.append(("body", box((0, cy, co), (W - .2, ch, cl))))
    p.append(("glass", box((0, cy + .02, co - cl / 2 - .02), (W - .3, ch * .8, .04))))     # windscreen
    p.append(("glass", box((0, cy + .02, co + cl / 2 + .02), (W - .3, ch * .76, .04))))    # rear window
    for sx in (-1, 1): p.append(("glass", box((sx * ((W - .2) / 2 + .01), cy + .02, co), (.02, ch * .72, cl - .2))))
    if body == "pickup":                                                                  # open bed walls
        bz = co + cl / 2 + (L / 2 - co - cl / 2) / 2; bl = L / 2 - co - cl / 2 - .05
        for sx in (-1, 1): p.append(("body", box((sx * (W / 2 - .04), y0 + bh / 2 + .2, bz), (.08, .4, bl))))
        p.append(("dark", box((0, y0 + bh / 2 + .01, bz), (W - .16, .02, bl))))
    for sx in (-1, 1):
        p.append(("light", box((sx * (W / 2 - .28), y0 + .05, -L / 2 - .01), (.4, .14, .04))))
        p.append(("tail", box((sx * (W / 2 - .28), y0 + .08, L / 2 + .01), (.4, .14, .04))))
    ax = L / 2 - wr - .5
    for sx in (-1, 1):
        for sz in (-ax, ax): wheel(p, sx * (W / 2 - .04), wr, sz, wr, .24)
    return p


import avatars as AV
LENGTH.update({"bike_" + k: v for k, v in {"standard": 1.95, "sport": 2.05, "scooter": 1.8, "cruiser": 2.3}.items()})


def glb(body, hexcol, kind="car"):
    """kind car: body = sedan|hatchback|mini|suv|pickup|van|coupe; kind bike: standard|sport|scooter|cruiser."""
    if kind == "bike": body = body if body in AV.BIKES else "standard"
    else: body = body if body in AV.CAR else "sedan"
    hexcol = re.sub(r"[^0-9a-f]", "", hexcol.lower())[:6].ljust(6, "0")
    name = f"{kind}_{body}-{hexcol}"; f = os.path.join(MODELS, "v2_" + name + ".glb")
    if not os.path.exists(f):
        with _lock:
            rgb = tuple(int(hexcol[i:i + 2], 16) / 255 for i in (0, 2, 4))
            lin = tuple(c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in rgb)   # glTF colours are linear
            MM.MAT["body"] = ((*lin, 1), 0.45, 0.28)
            parts = AV.car_parts(body) if kind == "car" else AV.bike_parts(body)
            out0 = MM.OUT; MM.OUT = MODELS
            try: MM.write_glb("v2_" + name, parts)
            finally: MM.OUT = out0
    return open(f, "rb").read()
