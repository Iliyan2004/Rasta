"""Places of the whole country -> data/places.bin and words.bin: OpenStreetMap places and Overture businesses merged, with the neighbourhood and
town each one is in, named streets, and a full-text index in the same spelling search.py uses for what you type."""
import collections, json, math, os, re
import numpy as np
from scipy.spatial import cKDTree
from names import UR, translit
import pack
from places import BIT, BLOCK, FIELDS, KNOWN, cell, kinds_of
from search import CAT_W, KIND, category, norm

TAG = {"gas_station": ("amenity", "fuel"), "pharmacy_and_drug_store": ("amenity", "pharmacy"), "bank_or_credit_union": ("amenity", "bank"), "atm": ("amenity", "atm"),
       "restaurant": ("amenity", "restaurant"), "casual_eatery": ("amenity", "restaurant"), "fast_food_restaurant": ("amenity", "fast_food"), "cafe": ("amenity", "cafe"),
       "coffee_shop": ("amenity", "cafe"), "hotel": ("tourism", "hotel"), "shopping_mall": ("shop", "mall"), "muslim_place_of_worship": ("amenity", "place_of_worship"),
       "hospital": ("amenity", "hospital"), "college_university": ("amenity", "university"), "police_station": ("amenity", "police"), "high_school": ("amenity", "school"),
       "electric_vehicle_charging_station": ("amenity", "charging_station")}
KEEP = ("name", "name:en", "name:ur", "alt_name", "amenity", "shop", "tourism", "highway", "place", "aeroway", "religion", "healthcare", "fuel:cng", "fuel:octane_95", "opening_hours", "phone",
        "contact:phone", "website", "contact:website", "cuisine", "addr:street", "addr:housenumber", "addr:city", "wheelchair", "brand", "operator", "description", "address", "kind", "metro",
        "office", "leisure", "enforcement", "police", "population", "railway", "historic", "natural", "building", "known")
RANK = {"city": 6, "town": 4, "suburb": 3, "neighbourhood": 2, "quarter": 2, "village": 2, "hamlet": 1, "locality": 1}


def xy(la, lo): return np.c_[np.asarray(la) * 111195, np.asarray(lo) * 111195 * np.cos(np.radians(np.asarray(la)))]


def tidy(s): return re.sub(r"\s+", " ", s or "").strip()


def businesses(path, inside):
    """Overture places in Pakistan as OSM-style (lat, lon, tags), the surest first."""
    import pyarrow.parquet as pq, shapely
    T = pq.read_table(path, columns=["names", "geometry", "confidence", "basic_category", "addresses", "phones", "websites", "operating_status"])
    P = shapely.get_coordinates(shapely.from_wkb(T["geometry"].to_numpy(zero_copy_only=False))); ok = np.nonzero(inside(P[:, 1], P[:, 0]))[0]
    out = []
    for t, (x, y) in zip(T.take(ok).to_pylist(), P[ok].tolist()):
        cat, conf, a = t["basic_category"], t["confidence"], (t["addresses"] or [{}])[0]
        if conf < .1 or t["operating_status"] == "permanently_closed" or cat == "airport": continue          # airports: misplaced copies, gates and travel agents; OSM has the real ones
        out.append((y, x, conf, (t["names"] or {}).get("primary"), cat, a.get("freeform"), (t["phones"] or [None])[0], (t["websites"] or [None])[0]))
    return listed(out)


FSQ = [("fuel station", "gas_station"), ("pharmacy", "pharmacy_and_drug_store"), ("> bank", "bank_or_credit_union"), ("atm", "atm"), ("fast food", "fast_food_restaurant"), ("caf", "cafe"), ("restaurant", "restaurant"), ("hotel", "hotel"),
       ("shopping mall", "shopping_mall"), ("mosque", "muslim_place_of_worship"), ("hospital", "hospital"), ("> university", "college_university"), ("police", "police_station"), ("high school", "high_school"), ("electric vehicle", "electric_vehicle_charging_station")]


def foursquare(path, inside):
    """Foursquare's open places (February 2025, the last free edition), the same way. Roads, areas and people's homes are left out."""
    import pyarrow.parquet as pq
    if not os.path.exists(path): return []
    out = []
    for t in pq.read_table(path, columns=["name", "latitude", "longitude", "address", "tel", "website", "date_closed", "date_refreshed", "fsq_category_labels"]).to_pylist():
        lab = (t["fsq_category_labels"] or [""])[0] or ""
        if t["date_closed"] or t["latitude"] is None or re.search(r"Road$|Intersection|States and Muni|Home \(private|Residential Building|Airport|Moving Target|Structure$", lab): continue
        cat = next((v for k, v in FSQ if k in lab.lower()), lab.split(" > ")[-1].replace(" ", "_").lower() or None)
        out.append((t["latitude"], t["longitude"], .5 if (t["date_refreshed"] or "") > "2022" else .3, t["name"], cat, t["address"], t["tel"], t["website"]))
    ok = inside(np.array([o[0] for o in out]), np.array([o[1] for o in out])); return listed([o for o, k in zip(out, ok) if k])


def listed(rows):
    stack = collections.Counter((round(r[0], 5), round(r[1], 5)) for r in rows)       # dozens on one point = "somewhere in Lahore": sending you there would be wrong
    out, seen = [], set()
    for y, x, conf, name, cat, ad, phone, web in sorted(rows, key=lambda r: -r[2]):
        nm = tidy(name); k = (re.sub(r"\W", "", nm.lower()), round(y, 3), round(x, 3))
        if len(k[0]) < 2 or len(nm) > 90 or stack[(round(y, 5), round(x, 5))] > 12 or k in seen: continue
        seen.add(k); g = {"name": nm, "conf": conf, "kind": (cat or "place").replace("_", " ")}
        if cat in TAG and conf >= .5: g[TAG[cat][0]] = TAG[cat][1]
        if tidy(ad): g["address"] = tidy(ad)[:120]
        if phone: g["phone"] = phone
        if web: g["website"] = web[:120]
        out.append((round(y, 6), round(x, 6), g))
    return out


def merge(base, extra, near_m=150.0):
    """Adds `extra` to `base`, skipping a place already there under (nearly) the same name; its phone / website still help."""
    tree = cKDTree(xy([p[0] for p in base], [p[1] for p in base])); out = list(base)
    key = lambda s: set(norm(s).split()) - {"the", "islamabad", "rawalpindi", "lahore", "karachi", "pakistan", "branch"}
    own = [key(t.get("name:en") or t.get("name") or "") for _, _, t in base]
    for (la, lo, t), near in zip(extra, tree.query_ball_point(xy([p[0] for p in extra], [p[1] for p in extra]), near_m, workers=-1)):
        k = key(t["name"])
        for i in near:
            q = own[i]
            if k and q and len(k & q) >= .67 * max(len(k), len(q)):
                for f in ("phone", "website", "address"):
                    if f in t: base[i][2].setdefault(f, t[f])
                break
        else: out.append((la, lo, t))
    return out


def english(t):
    if re.fullmatch(r"[A-Z]{2,}\d+", t.get("name:en", "")) and t.get("name"): del t["name:en"]          # a survey code, not a name
    n = t.get("name:en") or t.get("name") or t.get("brand:en") or t.get("brand") or t.get("operator") or ""
    return translit(n) if UR.search(n) else n


def streets(g):
    """One entry for every named road, and one more for each 3 km along it or away from it."""
    E, best = g["edges"], {}; use = (E["foot_only"] == 0) & (E["cls"] <= 7); names = np.asarray(g["names"]); text = g["text"]
    for e in np.nonzero(use[::2] & (names[::2] > 0))[0] * 2:
        la, lo = g["mid"][e]; k = (int(names[e]), int(la / .03), int(lo / .035)); L = E["length"][e]
        if k not in best or L > best[k][0]: best[k] = (L, float(la), float(lo), int(E["cls"][e]))
    return [(la, lo, {"name": text[k[0]], "road": c}) for k, (_, la, lo, c) in best.items()]


REGIONS = [("Hunza Valley", 36.3254, 74.6692), ("Swat Valley", 34.7725, 72.3608), ("Neelum Valley", 34.5862, 73.9101), ("Kaghan Valley", 34.7739, 73.5253), ("Kalash Valley", 35.6965, 71.6918), ("Fairy Meadows", 35.3878, 74.5792),
           ("Naran", 34.9095, 73.6507), ("Saif ul Malook Lake", 34.8770, 73.6930), ("Khunjerab Pass", 36.8500, 75.4280), ("Passu", 36.4870, 74.8930), ("Kund Malir", 25.3930, 65.4610), ("Chaman", 30.9210, 66.4597)]


# what a place is -> our symbols (icons.js)
SYMBOL = [("fuel", "fuel"), ("ev", "ev"), ("hospital", "hospital"), ("pharmacy", "pharmacy"), ("mosque", "mosque"), ("atm", "atm"), ("hotel", "hotel"), ("school", "school"), ("police", "police"), ("cafe", "cafe"), ("restaurant", "restaurant"), ("parking", "parking"), ("park", "park"), ("market", "shop"), ("metro", "transit"), ("bus_stop", "transit")]
WORDS = [("restaurant|eatery|pizz|burger|food|bbq|kebab|grill|diner", "restaurant"), ("cafe|coffee|tea house|bakery|ice cream|dessert|juice", "cafe"), ("pharmac|drug", "pharmacy"), ("hospital|clinic|doctor|dentist|medical|health", "hospital"), ("bank|atm|financ|money", "atm"), ("hotel|lodging|guest house|hostel", "hotel"),
         ("school|college|university|education|learning|academy|library", "school"), ("mosque|muslim", "mosque"), ("park|garden|playground|stadium|sport|pitch", "park"), ("police", "police"), ("gas station|fuel", "fuel"), ("bus|station|railway", "transit"), ("monument|museum|histor|attraction|fort|castle|viewpoint|landmark", "star"),
         ("store|shop|market|mall|retail|supermarket|clothes|convenience|dealer|electronics|jewel|mobile|furniture|fashion", "shop")]


MARKS = ["place"] + sorted({v for _, v in SYMBOL + WORDS} - {"place"})


def mark(cat, sub, kinds, w, t):
    """How the map shows a place: symbol * 8 + rank (1 is seen from afar, 5 only close by), 0 for what is no point of interest."""
    if cat in ("road", "place", "airport"): return 0
    s = next((v for k, v in SYMBOL if kinds & BIT[k]), None) or next((v for k, v in WORDS if re.search(k, sub)), "place")
    rank = 1 if t.get("known") or cat == "mall" else 2 if cat in ("hospital", "university", "station") and w > 1 or s == "star" else 3 if s in ("fuel", "mosque", "hospital", "school", "hotel", "park", "police", "shop", "atm", "transit") and w >= 1 else 4 if w >= .85 else 5
    return MARKS.index(s) * 8 + rank


def store(folder, rows, areas, cells):
    """rows: [(lat, lon, kinds, area, category, kind, weight, tags, words of the name, words of the rest, known country-wide?)] in the order of the squares -> places.bin (first all numbers, then the details, 128 places at a time) and words.bin"""
    cats, subs = (sorted({r[k] for r in rows}) for k in (4, 5)); ci, si = ({x: i for i, x in enumerate(v)} for v in (cats, subs)); blocks = []
    cols = [("lat", "<i4", True), ("lon", "<i4", True), ("kinds", "<i4", False), ("area", "<i4", True), ("cat", "|u1", False), ("sub", "<i2", False), ("w", "<i2", False), ("mark", "|u1", False), ("text", "text", False)]
    C = [r[:4] + (ci[r[4]], si[r[5]], round(r[6] * 1000), mark(r[4], r[5], r[2], r[6], r[7])) for r in rows]; blocks.append([(pack.planes(np.array(x, c[1]), c[2]), len(rows)) for x, c in zip(zip(*C), cols)] + [(b"", 0)])
    for k in range(0, len(rows), BLOCK):
        R = rows[k:k + BLOCK]; T = [dict(r[7]) for r in R]; lines = [[(t.pop(f, "") or "").replace("\n", " ") for t in T] for f in FIELDS]
        for t, r in zip(T, R):
            if t.get("kind") == r[5]: t["kind"] = 0
        lines.append([json.dumps(t, ensure_ascii=False, separators=(",", ":"))[1:-1] for t in T]); blocks.append([(b"", 0)] * len(C[0]) + [(pack.planes("\n".join("\n".join(x) for x in lines).encode()), 0)])
    pack.write(os.path.join(folder, "places.bin"), cols, blocks, {"areas": areas, "cells": cells, "cats": cats, "subs": subs, "marks": MARKS})
    # the words: which places have each of them in a name, and which only somewhere else
    name, rest, used, main = {}, {}, collections.Counter(), []; around = [norm(a) for a in [""] + areas]
    for i, r in enumerate(rows, 1):
        if not r[8]: continue
        n = set(r[8].split()) | set(r[9].split()); own = set(r[8].split())
        for w in n: name.setdefault(w, []).append(i)
        for w in set(r[10].split()) - n: rest.setdefault(w, []).append(i)
        used.update(own | set(around[r[3]].split()))
        if r[11]: main.append(i)
    V = sorted(set(name) | set(rest), key=str.encode); first, count, parts = {}, {}, []
    for field, P in (("name", name), ("rest", rest)):
        n = count[field] = np.array([len(P.get(w, ())) for w in V], np.int32); cut = [0]; room = 0
        for i, c in enumerate(n.tolist()):
            room += c
            if room >= 16384: cut.append(i + 1); room = 0
        if cut[-1] < len(V): cut.append(len(V))
        first[field] = cut
        for a, b in zip(cut[:-1], cut[1:]): parts.append(np.concatenate([np.diff(np.array(P[w], np.int32), prepend=0) for w in V[a:b] if w in P] or [np.zeros(0, np.int32)]).astype(np.int32))
    n = np.array([used[w] if used[w] > 2 and len(w) > 2 and not w.isdigit() else 0 for w in V], np.int32); e = lambda a, s=False: (pack.planes(a, s), len(a)); no = (b"", 0)
    cols = [("text", "text", False), ("long", "|u1", False), ("n", "<i4", False), ("name", "<i4", False), ("rest", "<i4", False), ("major", "<i4", False), ("id", "<i4", False)]
    head = [e(b"".join(w.encode() + b"\n" for w in V)), e(np.array([len(w.encode()) + 1 for w in V], np.uint8)), e(n), e(count["name"]), e(count["rest"]), e(np.diff(np.array(main, np.int32), prepend=0).astype(np.int32)), no]
    pack.write(os.path.join(folder, "words.bin"), cols, [head] + [[no] * 6 + [e(p)] for p in parts], {"first": first}); size = lambda f: os.path.getsize(os.path.join(folder, f)) / 1e6
    print(f"  places.bin: {len(rows)} entries ({len(main)} known country-wide), {len(areas)} areas, {size('places.bin'):.1f} MB; words.bin: {len(V)} words, {size('words.bin'):.1f} MB", flush=True)


def write(folder, items, g):
    """items: [(lat, lon, tags)]."""
    items = items + [(la, lo, {"name": n, "place": "town"}) for n, la, lo in REGIONS]              # how people call them; the map has no point for a valley
    hoods = [(la, lo, english(t), t["place"]) for la, lo, t in items if t.get("place") in RANK and english(t) and "unknown" not in english(t).lower()]
    fine, towns = [h for h in hoods if h[3] not in ("city", "town")], [h for h in hoods if h[3] in ("city", "town")]
    big = [(la, lo, float(re.sub(r"\D", "", t.get("population", "")) or 0)) for la, lo, t in items if t.get("place") == "city"]
    def swallowed(h):                                                               # "Saddar Town" is Karachi, not a town of its own
        return h[3] == "town" and any(math.hypot((h[0] - a) * 111, (h[1] - o) * 95) < (20 if p > 9e5 else 6) for a, o, p in big)
    fine += [h for h in towns if swallowed(h)]; towns = [h for h in towns if not swallowed(h)]
    size_of = lambda h: 1.0 if h[3] == "town" else 5.0 if any(abs(h[0] - a) + abs(h[1] - o) < .01 and p > 3e6 for a, o, p in big) else 3.0
    items = [p for p in items if p[2].get("place") not in ("country", "state", "region", "province", "district", "county", "sea", "ocean")] + streets(g)
    order = sorted(range(len(items)), key=lambda i: cell(items[i][0], items[i][1]) + (items[i][1],)); items = [items[i] for i in order]
    P = xy([p[0] for p in items], [p[1] for p in items]); d1, i1 = cKDTree(xy([h[0] for h in fine], [h[1] for h in fine])).query(P, workers=-1)
    # a big city reaches further than a small town: distance is weighed by its size
    tx = cKDTree(xy([h[0] for h in towns], [h[1] for h in towns])); d2, i2 = tx.query(P, k=6, workers=-1); size = np.array([size_of(h) for h in towns] + [1.0])
    pickT = np.argmin(d2 / size[i2], 1); r = np.arange(len(P)); town, dt = i2[r, pickT], d2[r, pickT]
    areas, ids = [], {}
    def area(k):
        a = fine[i1[k]][2] if d1[k] < 2500 else ""; b = towns[town[k]][2] if dt[k] < (30000 if towns[town[k]][3] == "city" else 12000) else ""
        s = ", ".join(x for x in dict.fromkeys((a, b)) if x)
        if s and s not in ids: areas.append(s); ids[s] = len(areas)
        return s, ids.get(s, 0)
    cells, rows = {}, []
    for k, (la, lo, t) in enumerate(items):
        i = k + 1; c = cell(la, lo); cells.setdefault(c, [i, i])[1] = i; name = english(t); road = t.pop("road", None); conf = t.pop("conf", None)
        cat, sub = ("road", "road") if road is not None else category(t); ar, ai = area(k)
        alt = " ".join(x for x in (t.get("alt_name"), t.get("name:ur"), t.get("name") if name != t.get("name") else None) if x)
        ad = t.get("address") or " ".join(x for x in (t.get("addr:street"), t.get("addr:city")) if x)
        w = CAT_W.get(cat, 1.0) ** .5 * (1.0 if road is not None else .55 + .5 * conf if conf is not None else 1.1)
        if cat == "place": w *= {"city": 1.6, "town": 1.25}.get(sub, 1.0) * (1.25 if float(re.sub(r"\D", "", t.get("population", "")) or 0) > 4e5 else 1.0)
        if cat == "airport": w *= 1.5 if "international" in name.lower() else .5                          # airstrips and air bases too are "aerodromes"
        if t.get("wikidata") and cat not in ("place", "road", "bank", "school"): t["known"] = 1; w *= 1.3           # Wikipedia's database knows it: a landmark
        tags = {q: v for q, v in t.items() if q in KEEP}
        if name and name != t.get("name"): tags["name:en"] = name
        known = bool(name) and (sub in ("city", "town", "suburb") or cat in ("airport", "station") or (cat in ("university", "mall", "hospital") and conf is None and t.get("amenity") != "school")
                                or (road is not None and road <= 1) or t.get("historic") or t.get("tourism") in ("attraction", "museum", "viewpoint") or t.get("known") or t.get("natural") in ("peak", "water", "glacier"))
        rows.append((round(la * 1e6), round(lo * 1e6), kinds_of(t) | (KNOWN if t.get("known") else 0), ai, cat, sub, round(w, 3), tags, norm(name), norm(alt), norm(sub + " " + KIND.get(sub, "")) + " " + norm(ad + " " + ar), bool(known)))
    store(folder, rows, areas, [(r, c, a, b) for (r, c), (a, b) in cells.items()])
