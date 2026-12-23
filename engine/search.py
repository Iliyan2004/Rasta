"""Place search as you type, over every place and named road in the country (data/places.bin, words.bin).

Three lookups, merged and ranked: around the map you are looking at, the places the whole country knows (cities, towns, airports,
universities, big hospitals, landmarks), and, if those say little, everywhere. Ranking: how well the words match (name > other name
> kind > address), kind of place, how sure we are it exists, and distance. Spelling mistakes are corrected from the words of the map.
"""
import difflib, heapq, itertools, math, re, time
from functools import lru_cache
import numpy as np
import requests
from places import KNOWN, kx

CAT_W = {"place": 3.0, "station": 2.5, "mall": 2.2, "hospital": 2.0, "university": 2.0, "road": 1.6, "poi": 1.2, "parking": .4, "airport": 6.0}
KIND = {"fuel": "fuel petrol station pump", "place of worship": "mosque masjid", "gas station": "fuel petrol station pump", "shopping mall": "mall shopping",
        "pharmacy and drug store": "pharmacy chemist", "muslim place of worship": "mosque masjid", "fast food": "restaurant food", "bus stop": "bus stop", "metro station": "metro station bus"}
FAR = {"city": 900.0, "town": 400.0, "airport": 300.0}                    # km at which being far away halves the score; everything else: 12
COLS = {"name": 1.0, "alt": .9, "kind": .5, "address": .45}


def category(t):
    if "place" in t and "amenity" not in t: return "place", t["place"]
    if "metro" in t: return "station", "metro station"
    if t.get("aeroway") == "aerodrome": return "airport", "airport"
    if t.get("railway") in ("station", "halt"): return "station", "railway station"
    if t.get("shop") == "mall": return "mall", "shopping mall"
    if t.get("amenity") in ("hospital", "clinic"): return "hospital", t["amenity"]
    if t.get("amenity") in ("university", "college", "school"): return "university", t["amenity"]
    if t.get("highway") == "bus_stop": return "poi", "bus stop"
    k = t.get("kind") or t.get("amenity") or t.get("shop") or t.get("tourism") or t.get("office") or t.get("healthcare") or t.get("historic") or t.get("natural") or t.get("leisure") or "place"
    return "parking" if k == "parking" else "poi", str(k if k != "yes" else "place").replace("_", " ")


# Islamabad sector addresses: "F-10", "f 10", "f10", "G-9/4", "f72" all become f10 / g9 + g9x4
SECTOR = re.compile(r"\b([a-i])\s*[-–.]?\s*(\d{1,2})(?:\s*[/\-]\s*([1-4]))?\b", re.I)


def _sector(m):
    a, n, sub = m.group(1).lower(), m.group(2), m.group(3)
    if not sub and len(n) == 2 and int(n) > 17 and n[1] in "1234": n, sub = n[0], n[1]      # sectors run up to 17: f72 is F-7/2
    return f" {a}{int(n)}" + (f" {a}{int(n)}x{sub}" if sub else "") + " "


OTHER = re.compile(r"[^a-z0-9\u0600-\u06ff ]+")


def norm(s):
    s = s.lower().replace("'", "")
    return " ".join(OTHER.sub(" ", SECTOR.sub(_sector, s) if any(c in s for c in "0123456789") else s).split())


norm_few = lru_cache(maxsize=4000)(norm)               # for texts that come again and again: kinds and towns


class Search:
    FILLER = {"near", "me", "nearby", "in", "at", "the", "around", "closest", "nearest", "sector", "please", "to", "of", "and"}
    ALIAS = {"petrol": "fuel", "gas": "fuel", "masjid": "mosque", "chemist": "pharmacy", "pindi": "rawalpindi", "isb": "islamabad", "khi": "karachi", "lhr": "lahore",
             "uni": "university", "centre": "center", "jinah": "jinnah", "pc": "pearl", "rd": "road", "st": "street", "ave": "avenue", "hosp": "hospital", "blvd": "boulevard"}

    def __init__(self, places):
        self.P, self._nom = places, 0.0

    # ---- one lookup
    def _fts(self, toks, table, lat, lon, box=None, limit=1500, best=36):
        """Rows whose text holds every word (as a beginning), scored. best: enough to have these many right, the rest may be left out."""
        def term(t):
            a = self.ALIAS.get(t); return [(t, bool(re.match(r"[a-i]\d", t)) or t.isdigit())] + ([(a, False)] if a else [])      # F-1 must not find F-10
        terms = [term(t) for t in toks]; W, major = self.P.words, table == "major"; ids = []
        if not box: ids = W.match(terms, True, major)[:limit].tolist()     # by name first: thousands of addresses say "Lahore"
        hit = W.match(terms, False, major)
        for i, j in (self.P.ranges(*box) if box else [(1, 1 << 30)]): a, b = np.searchsorted(hit, (i, j + 1)); ids += hit[a:b][:limit].tolist()
        out = []; qn = " ".join(toks); ids = np.array(list(dict.fromkeys(ids)), np.int64); P, k = self.P, ids - 1; top = []
        # the most each could score, going by weight and distance: when that is less than what enough others have, there is no need to look at its details
        dist = np.hypot((P.lat[k] / 1e6 - lat) * 111.195, (P.lon[k] / 1e6 - lon) * kx(lat) / 1000); far = np.where(P.kinds[k] & KNOWN > 0, 400.0, 12.0); far = np.maximum(far, np.array([FAR.get(s, 12.0) for s in P.subs])[P.sub[k]])
        most = 2.51 * (P.w[k] / 1000) / (1 + dist / far); o = np.argsort(-most, kind="stable") if best else np.arange(len(ids))
        for i, m in zip(ids[o].tolist(), most[o].tolist()):
            if best and len(top) == best and m < top[0]: break
            la, lo, ar, cat, sub, w, t = self.P.row(i); nm = t.get("name:en") or t.get("name") or ""; n = norm(nm)
            S = [self._word(x, n, t, sub, ar) for x in toks]
            full = 1.0 if n == qn or sub == qn == "airport" else .35 if n.startswith(qn) else 0
            named = sum(s >= .7 for s in S); d = math.hypot((la - lat) * 111.195, (lo - lon) * kx(lat) / 1000)
            far = 400.0 if t.get("known") and (n == qn or len(toks) > 1 and named == len(toks) >= len(n.split()) - 1) else FAR.get(sub, 12.0)        # a landmark asked for by name
            score = (sum(S) / len(S) + .5 * named / max(len(n.split()), len(toks)) + full) * w / (1 + d / far)
            if best: (heapq.heappush if len(top) < best else heapq.heappushpop)(top, score)
            out.append((score, d, i, {"name": nm, "alt": t.get("name:ur") or (t.get("name", "") if nm != t.get("name") else ""), "lat": la, "lon": lo, "cat": cat, "sub": sub,
                                      "address": t.get("address") or ar if sub not in ("city", "town") else "", "area": ar if sub not in ("city", "town") else "", "dist_km": round(d, 1)}))
        return sorted(out, key=lambda r: (-r[0], r[2]))

    def _word(self, q, name, t, sub, area):
        best = 0.0; also = self.ALIAS.get(q)
        for k, w in enumerate((1.0, .9, .5, .45)):                       # each is prepared only if the ones before it did not settle it
            if k == 0: text = name
            elif k == 1: text = norm(" ".join(t.get(q) or "" for q in ("alt_name", "name:ur", "name"))) if "alt_name" in t or "name:en" in t or "name:ur" in t else ""
            elif k == 2: text = norm_few(sub + " " + KIND.get(sub, ""))
            else: text = (norm(t["address"]) + " " if t.get("address") else "") + norm_few(area)
            for x in text.split():
                s = w if x == q or x == also else w * .8 if x.startswith(q) else 0
                if s > best: best = s
            if best >= w: break
        return best

    def _find(self, toks, lat, lon, limit):
        dy, dx = .25, .25 / .85; seen, out = set(), []
        near = self._fts(toks, "find", lat, lon, (lat - dy, lon - dx, lat + dy, lon + dx))
        res = near + self._fts(toks, "major", lat, lon, None, 400)
        if len({r[2] for r in res}) < limit: res += self._fts(toks, "find", lat, lon, None, 400)
        for r in sorted(res, key=lambda r: -r[0]):
            if r[2] in seen: continue
            seen.add(r[2]); out.append(r)
        return out[:limit * 3]

    def _town(self, toks, lat, lon):
        """The town or neighbourhood these words name exactly (the best known one)."""
        r = [x for x in self._fts(toks, "major", lat, lon, None, 600, None) + self._fts(toks, "find", lat, lon, (lat - .25, lon - .3, lat + .25, lon + .3), 200, None)
             if x[3]["cat"] == "place" and norm(x[3]["name"]) == " ".join(self.ALIAS.get(t, t) for t in toks)]
        return max(r, key=lambda x: x[0], default=(0, 0, 0, None))[3]

    def _fix(self, t):
        """Common spellings close to a word that few places or none use."""
        if len(t) < 4 or t.isdigit(): return [t]
        W = self.P.words; n = W.used(t)
        if n >= 9:                                                          # used, but a far more common word is one letter away
            return [t] + difflib.get_close_matches(t, W.like(t[0], len(t) - 1, len(t) + 1, 8 * n), n=1, cutoff=.88)
        near = W.like(t[0], len(t) - 2, len(t) + 2, max(4, 5 * n))
        return difflib.get_close_matches(t, near, n=3, cutoff=.72 if n else .7) + [t]

    # ---- what the app calls
    def query(self, q, lat=33.69, lon=73.05, limit=8):
        house = re.search(r"\b(?:house|h|plot|office|shop)\s*(?:no\.?)?\s*#?\s*(\d+)\b", q, re.I)
        street = re.search(r"\b(?:street|st|gali)\s*(?:no\.?)?\s*#?\s*(\d+)", q, re.I); out = []
        if house and street: q = q[:house.start()] + q[house.end():]; street = re.search(street.re, q)
        if street:                                                          # "street 15 g-9/4": the street of that number in that area
            rest = [t for t in norm(q[:street.start()] + " " + q[street.end():]).split() if t not in self.FILLER]
            sec = (self._town(rest, lat, lon) or self._town(rest[:1], lat, lon) or next((r for r in self.query(" ".join(rest), lat, lon, 4)), None)) if rest else None
            a, b = (sec["lat"], sec["lon"]) if sec else (lat, lon); n = street.group(1)
            hit = [r for r in self._fts(["street", n], "find", a, b, (a - .04, b - .045, a + .04, b + .045), best=None) if r[3]["cat"] == "road" and re.fullmatch(rf"(?:street|st|gali)(?: no)? {n}[a-z]?", norm(r[3]["name"]))]
            if hit:
                h = min(hit, key=lambda r: r[1])[3]; out.append(dict(h, sub="street", dist_km=round(math.hypot((h["lat"] - lat) * 111.195, (h["lon"] - lon) * kx(lat) / 1000), 1)))
        toks = [t for t in norm(q).split() if t not in self.FILLER][:8] or norm(q).split()[:8]
        if not toks: return out
        res = self._find(toks, lat, lon, limit)
        exact = any(norm(r[3]["name"]) == " ".join(toks) for r in res[:1])
        for k in range(1, len(toks) if not exact else 0):                                       # "kfc f-10", "liberty market lahore": search around that place
            a = self._town(toks[k:], lat, lon)
            if a:
                box = (a["lat"] - .12, a["lon"] - .14, a["lat"] + .12, a["lon"] + .14); near = self._fts(toks[:k], "find", a["lat"], a["lon"], box)[:limit * 2]
                for r in near: r[3]["dist_km"] = round(math.hypot((r[3]["lat"] - lat) * 111.195, (r[3]["lon"] - lon) * kx(lat) / 1000), 1)
                got = {r[2] for r in near}; res = near + [r for r in res if r[2] not in got]; break
        if not res or res[0][0] < .9 and not exact:                                       # spelling
            fixed = [self._fix(t) for t in toks]
            if any(f != [t] for f, t in zip(fixed, toks)):
                best = max((self._find(list(c), lat, lon, limit) for c in itertools.islice(itertools.product(*fixed), 8)), key=lambda r: r[0][0] if r else 0); got = {r[2] for r in best}
                res = best + [r for r in res if r[2] not in got]
        if not res and len(toks) > 1:                                       # drop the least useful word rather than show nothing
            res = max((self._find(toks[:i] + toks[i + 1:], lat, lon, limit) for i in range(len(toks))), key=lambda r: r[0][0] if r else 0)
        for _, _, _, it in res:
            if len(out) >= limit: break
            if not any(o["name"].lower() == it["name"].lower() and math.hypot(o["lat"] - it["lat"], o["lon"] - it["lon"]) < .004 for o in out): out.append(it)
        return out

    def nominatim(self, q, limit=5):
        """OpenStreetMap's own search, when you press Search and nothing here fits (at most one request a second)."""
        time.sleep(max(0.0, 1.1 - (time.time() - self._nom))); self._nom = time.time()
        try:
            r = requests.get("https://nominatim.openstreetmap.org/search", params={"q": q, "format": "json", "limit": limit, "countrycodes": "pk"},
                             headers={"User-Agent": "rasta-router/0.2"}, timeout=15).json()
        except Exception: return []
        return [{"name": h.get("name") or h["display_name"].split(",")[0], "alt": "", "lat": float(h["lat"]), "lon": float(h["lon"]), "cat": "poi",
                 "sub": h.get("type", "place").replace("_", " "), "address": h["display_name"]} for h in r]

    def reverse(self, eng, lat, lon):
        bd, best = next(((d, eng.names[e]) for d, e, _ in eng.near_edges(lat, lon) if eng.names[e]), (1e18, None))
        return {"name": best if bd < 400 else "Unnamed road", "area": self.P.area(lat, lon), "lat": lat, "lon": lon}
