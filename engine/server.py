"""The engine room of the Rasta app. Runs inside the iPhone app and answers the interface (web/) on 127.0.0.1 only.

GET   /api/route      o=lat,lon d=lat,lon [vehicle] [driver] [mode=transit] [when=ISO] [heading] [avoid] [alt=1] [book=1] [fuel_low=1]
      /api/search q at    /api/reverse at    /api/nearby o kind    /api/place at name    /api/depart_advice o d
      /api/traffic bbox z    /api/transit_lines    /api/layer name bbox    /api/weather
      /api/accuracy    /api/forget driver    /api/report o kind    /api/config    /api/vehicles    /api/cars/makes|models
      /api/scenery at    which 3D areas are around a point    /api/scenery/<n>    one of them
      /api/map/streets|hills/z/x/y    /api/map/houses/x/y    the background map, made on the phone
POST  /api/probe      {"trace": [[lat, lon, unix time], ...], "vehicle"}      own GPS track -> speeds per road and hour
      /api/share      {"speeds", "usual"}      what everybody's phones measured -> live traffic and predictions
      /api/better     the rest of the current route -> a clearly faster one, if there is one
      /api/trip_done  {"trip_id", "actual_s", "gps"}    /api/trip_cancel    /api/review    /api/place_edit    /api/fuel_status
"""
import base64, datetime as dt, itertools, json, math, os, re, socket, threading, time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
import numpy as np
import requests

import clock
import features as F
import hills, houses, scenery
from streets import Streets
import structures as ST
import trips as TR
import core
from core import Context, DriverProfile, VEHICLES, PKT, JAM
from paths import D, WEB
from places import KINDS, Places, kx
from search import Search
from transit import Transit
from world import World


def read_json(name, default):
    try:
        with open(os.path.join(D, name), encoding="utf-8") as fh: return json.load(fh)
    except (OSError, ValueError):
        return default


def write_json(name, obj):
    """Written beside the old file, then swapped: iOS may stop the app at any moment."""
    p = os.path.join(D, name)
    with open(p + ".tmp", "w", encoding="utf-8") as fh: json.dump(obj, fh, ensure_ascii=False)
    os.replace(p + ".tmp", p)


class Now:
    """The engine a question is answered with: the window that was current when the question came in (see world.py)."""
    held = threading.local()
    def __getattr__(self, k): return getattr(getattr(self.held, "eng", None) or WORLD.eng, k)


class First:
    """You wait for a route, not for the map around it: while one is worked out, new pieces of the map wait (but never for long)."""
    def __init__(self): self.n, self.lock, self.free = 0, threading.Lock(), threading.Event(); self.free.set()

    def __enter__(self):
        with self.lock: self.n += 1; self.free.clear()

    def __exit__(self, *_):
        with self.lock:
            self.n -= 1
            if not self.n: self.free.set()

    def wait(self): self.free.wait(4)


FIRST = First()


def know(*points):
    """Makes sure the streets around these points are loaded, and answers the rest of this question with them."""
    ENG.held.eng = WORLD.ensure([p for p in points if p])


WORLD, ENG = World(), Now()
core.HERE["at"] = tuple(read_json("where.json", list(core.HERE["at"])))
WORLD.ensure([core.HERE["at"]])
PLACES = Places()
TRANSIT = Transit(ENG, read_json("transit_lines.json", {}))
TRIPS, TRIP_ID = {}, itertools.count(int(time.time()))     # trip under way: id -> (features, driver, vehicle)
CAMERAS = read_json("user_cameras.json", [])
PLACES.mine = [(la, lo, {"highway": "speed_camera", "name": "Speed camera", "source": "user"}) for la, lo, _ in CAMERAS]
PLACES.edits = read_json("place_edits.json", {})           # opening hours / phone / website you added


def edit_key(la, lo): return f"{round(la, 4)},{round(lo, 4)}"


GUIDE = F.Guidance(PLACES)
SEARCH = Search(PLACES)
REVIEWS = read_json("reviews.json", {})
_LOCK = threading.Lock()
DETAIL_KEYS = ("opening_hours", "phone", "contact:phone", "website", "contact:website", "cuisine", "addr:street",
               "addr:housenumber", "addr:city", "wheelchair", "brand", "operator",
               "amenity", "shop", "tourism", "fuel:cng", "fuel:octane_95", "description", "name:ur", "address", "kind")
BRANDS_EN = {"پاکستان اسٹیٹ آئل": "PSO", "شیل": "Shell", "ٹوٹل": "Total", "ٹوٹل پارکو": "TotalEnergies", "اٹک": "Attock"}
def poi_name(t, kind):
    """English display name: name:en > Latin name > brand > known Urdu brand > generic label."""
    import re as _re
    ur = lambda x: bool(_re.search(r"[؀-ۿ]", x or ""))
    for k in ("name:en", "name", "brand:en", "brand", "operator"):
        v = t.get(k)
        if v and not ur(v) and v.lower() not in ("fuel", "petrol", "petrol pump", "mosque", "masjid"): return v
    n = t.get("name") or t.get("brand") or ""
    if n in BRANDS_EN: return BRANDS_EN[n] + " " + {"fuel": "petrol station"}.get(kind, kind)
    if n: from names import translit; return translit(n)
    return {"fuel": "Petrol station", "cng": "CNG station", "ev": "EV charger", "mosque": "Mosque", "hospital": "Hospital",
            "police": "Police", "market": "Market", "metro": "Metro station"}.get(kind, kind.title())


def place_key(lat, lon, name): return f"{round(lat, 4)},{round(lon, 4)}|{(name or '').lower()}"
def place_detail(lat, lon, name):
    tags, nl = {}, (name or "").lower()
    near = PLACES.near(lat, lon, 150)
    def same(t):   # exact, or shares the distinctive word ("Faisal Mosque" ~ "Faisal Masjid")
        ns = [(t.get(k) or "").lower() for k in ("name", "name:en")]
        if nl in ns: return 2
        w = [x for x in nl.split() if len(x) > 3 and x not in ("mosque", "masjid", "road", "market", "park")]
        return 1 if w and any(x in n for x in w for n in ns) else 0
    best = max(near, key=lambda p: same(p[3]), default=None)
    if best is not None and same(best[3]): tags = best[3]
    elif near and near[0][0] < 40: tags = near[0][3]
    key = place_key(lat, lon, name)
    rv = REVIEWS.get(key, [])
    return {"key": key, "tags": {k: tags[k] for k in DETAIL_KEYS if k in tags},
            "rating": round(sum(r["stars"] for r in rv) / len(rv), 1) if rv else None, "count": len(rv),
            "reviews": sorted(rv, key=lambda r: -r["ts"])[:10],
            "fuel": F.station_state(lat, lon, max_age_h=24 * 30)}


_TRAFFIC = {"t": 0, "ratio": None, "for": None}
def traffic_ratio():
    """Congestion-only ratio per edge (time with traffic / time without traffic), cached 30 s.
    Fixed delays (speed breakers, signals, crossings) are excluded so quiet side streets don't show as red."""
    E = ENG.E
    if time.time() - _TRAFFIC["t"] > 30 or _TRAFFIC["for"] is not E:
        ctx = Context()
        cap = np.maximum(E["cap"], 1.0)
        x = ctx.bg_vc() * E["busy"] * cap * np.where(E["cls"] >= 6, 0.35, 1.0)
        r = 1 + JAM[E["cls"]] * np.minimum(x / cap, 3.0) ** 4
        r = r * ENG.live.factor(ctx)
        cl = ENG.live.closures()
        if cl: r[cl] = 99.0
        _TRAFFIC.update({"t": time.time(), "ratio": r, "for": E})
        return r
    return _TRAFFIC["ratio"]


def poi_counts(lat, lon, r=300): return [PLACES.count(lat, lon, r, k) for k in ("market", "hospital", "parking")]


def add_walk_end(r, d, ctx, veh):
    """Destination not reachable by this vehicle (park, building interior, footpath-only area): the vehicle route
    ends at the nearest reachable road point; add the walking leg from there and include its time."""
    end = r["coords"][-1]
    gap = math.hypot((end[0] - d[0]) * 111195, (end[1] - d[1]) * kx(d[0]))
    if gap < 40 or veh in ("walk", "wheelchair"): return
    w = ENG.route((end[0], end[1]), d, "walk", None, ctx)
    if w and w["coords"]:
        c = [list(map(float, x)) for x in w["coords"]]
        tail = math.hypot((c[-1][0] - d[0]) * 111195, (c[-1][1] - d[1]) * kx(d[0]))
        m, t = w["km"] * 1000 + tail, w["eta_s"] + tail / 1.2
        if tail > 5: c.append([float(d[0]), float(d[1])])
        if m > gap * 3:   # walking network detours wildly (missing footpaths): straight line instead
            c, m, t = [[float(end[0]), float(end[1])], [float(d[0]), float(d[1])]], gap * 1.25, gap * 1.25 / 1.2
    else:
        c, m, t = [[float(end[0]), float(end[1])], [float(d[0]), float(d[1])]], gap * 1.25, gap * 1.25 / 1.2
    r["walk_end"] = {"coords": c, "m": round(m), "eta_s": round(t)}
    r["door_to_door_s"] = r.get("door_to_door_s", r["eta_s"]) + t


def _two_way(e):
    """Edges come in (forward, reverse) pairs; the road is two-way if its twin is open to vehicles."""
    U, V, B = ENG.E["u"], ENG.E["v"], ENG.E["oneway_rev_blocked"]
    for t in (e + 1, e - 1):
        if 0 <= t < len(U) and U[t] == V[e] and V[t] == U[e]: return int(not B[t])
    return 0


def level_events(r):
    """Where the route changes road level, or passes a ramp it must NOT take, with the lanes that lead there.
    [{s, kind: flyover | underpass | stay_ground, ok: [lanes, 1 = left/kerb], N, name}]. Left-hand traffic: at a
    fork the flyover / underpass branch takes the right-hand (median-side) lanes, the ground road the left ones."""
    E, ev, at = ENG.E, [], -r["ends"][0] * float(ENG.E["length"][r["edges"][0]])
    zend = lambda e: abs(float(ENG.struct["h"][E["v"][e]]))
    def head(e, rev=False):
        g = ENG.geom[e][::-1] if rev else ENG.geom[e]; a, b = g[0], g[min(len(g) - 1, 3)]
        return math.atan2((b[1] - a[1]) * .83, b[0] - a[0])
    edges = r["edges"]
    for i, e in enumerate(edges):
        at += float(E["length"][e])
        if i + 1 >= len(edges): break
        nx, n = edges[i + 1], int(E["v"][e])
        h0 = float(ENG.struct["h"][n]); z1 = float(ENG.struct["h"][E["v"][nx]])
        N = max(1, int(round(float(E["lanes"][e]))))
        if abs(h0) < .3 and abs(z1) > .3:                      # route leaves ground level here
            kind = "flyover" if z1 > 0 else "underpass"
            k = max(1, int(round(float(E["lanes"][nx]))))
            others = [o for o in ENG.out_edges.get(n, []) if o != nx and not ENG.E["oneway_rev_blocked"][o]
                      and abs((head(o) - head(nx) + math.pi) % (2 * math.pi) - math.pi) < .8]
            ok = list(range(max(1, N - k + 1), N + 1)) if others and k < N else list(range(1, N + 1))
            ev.append({"s": round(at, 1), "kind": kind, "ok": ok, "N": N, "name": ENG.names[nx] or ""})
        elif abs(h0) < .3 and abs(z1) < .3:                    # staying on the ground: is there a ramp beside us?
            for o in ENG.out_edges.get(n, []):
                if o == nx or ENG.E["oneway_rev_blocked"][o]: continue
                if zend(o) > 1.0 and abs((head(o) - head(nx) + math.pi) % (2 * math.pi) - math.pi) < .7:
                    k = max(1, int(round(float(E["lanes"][o]))))
                    ok = list(range(1, max(1, N - k) + 1)) if k < N else list(range(1, N + 1))
                    up = float(ENG.struct["h"][E["v"][o]]) > 0
                    ev.append({"s": round(at, 1), "kind": "stay_ground", "ok": ok, "N": N, "name": ENG.names[nx] or "",
                               "avoid": "flyover" if up else "underpass"})
                    break
    out = []                                                    # one event per structure: drop repeats of the same kind within 250 m
    for x in ev:
        if out and out[-1]["kind"] == x["kind"] and x["s"] - out[-1]["s"] < 250: continue
        out.append(x)
    return out


def _from_start(prof):
    """Height profile [[metres, z, covered?]] cut at the start of the trip (it begins part-way along its first road)."""
    k = next((i for i, p in enumerate(prof) if p[0] >= 0), len(prof))
    if k == 0 or k == len(prof): return prof[k:]
    a, b = prof[k - 1], prof[k]; f = -a[0] / max(.01, b[0] - a[0])
    return [[0.0, a[1] + (b[1] - a[1]) * f] + a[2:]] + prof[k:]


def finish_drive(r, o, d, ctx, veh, fuel_low=False):
    """Common post-processing: parking, guidance, alerts, optional fuel stop."""
    r["parking_s"] = F.parking_time(ENG, poi_counts, d, ctx) if veh in ("car_petrol", "car_diesel", "car_cng",
                                                                       "car_hybrid", "car_ev") else 0.0
    r["door_to_door_s"] = r["eta_s"] + r["parking_s"]
    GUIDE.enrich(ENG, r)
    # lane model along the route: [start metre, lanes in our direction, two-way?] so the client can drive in a lane
    runs, G = [], ENG.route_geom(r)
    for e, _, at in G:
        n = max(1, int(round(float(ENG.E["lanes"][e])))); two = _two_way(e)
        if not runs or runs[-1][1] != n or runs[-1][2] != two: runs.append([round(at, 1), n, two])
    r["lane_runs"] = runs
    prof = []
    for i, (e, _, at) in enumerate(G):
        at -= r["ends"][0] * float(ENG.E["length"][e]) if i == 0 else 0     # heights are given for the whole edge
        z = ST.edge_z(ENG.struct, ENG, int(e)); g = ENG.geom[int(e)]; L = float(ENG.E["length"][e])
        if z:
            dd = [0.0]   # (not `d`: that is the destination)
            for p_, q_ in zip(g, g[1:]): dd.append(dd[-1] + math.hypot((q_[0] - p_[0]) * 111195, (q_[1] - p_[1]) * kx(p_[0])))
            k = L / (dd[-1] or 1)
            if not prof or prof[-1][1] != 0 or prof[-1][0] < at - 1: prof.append([round(at, 1), 0.0])
            prof += [[round(at + x * k, 1), z_, int(ENG.struct["covered"][e])] for x, z_ in zip(dd, z)]
        elif prof and prof[-1][1] != 0: prof.append([round(at, 1), 0.0])
    r["z_prof"] = _from_start(prof)
    r["levels"] = level_events(r)
    # traffic-coloured route segments (0 free, 1 slow, 2 heavy, 3 standstill)
    ratio = traffic_ratio(); segs = []
    for e, g, _ in G:
        lvl = 0 if ratio[e] < 1.3 else 1 if ratio[e] < 1.8 else 2 if ratio[e] < 3 else 3
        if segs and segs[-1][0] == lvl: segs[-1][1].extend(g[1:])
        else: segs.append([lvl, list(g)])
    r["traffic"] = segs
    r["alerts"] = F.rain_alerts(ENG, r)
    near_inc = [ENG.live.incidents[e] for e in r["edges"] if e in ENG.live.incidents]
    if near_inc: r["alerts"].append({"type": "incident", "text": f"{len(near_inc)} reported incident(s) on/near route"})
    add_walk_end(r, d, ctx, veh)
    if fuel_low:
        kind = "ev" if veh == "car_ev" else "cng" if veh == "car_cng" else "fuel"
        r["fuel_stop"] = F.fuel_stop(ENG, o, d, veh, ctx, [p[1:] for q in (o, d) for p in PLACES.near(*q, 12000, kind)])
    return r


def refresh_weather():
    try:
        w = requests.get("https://api.open-meteo.com/v1/forecast", params={
            "latitude": round(core.HERE["at"][0], 2), "longitude": round(core.HERE["at"][1], 2), "timezone": "Asia/Karachi",
            "current": "temperature_2m,precipitation,rain,snowfall,showers,visibility,wind_speed_10m,wind_direction_10m,cloud_cover,weather_code,is_day",
            "hourly": "precipitation,visibility,temperature_2m", "forecast_days": 2},
            headers={"User-Agent": "rasta-router/0.2"}, timeout=30).json()
        if "current" in w:
            write_json("weather.json", w)
    except Exception as e:
        print("weather refresh failed", e)


_PHOTON = {}
def photon(qs, c, n, have):
    """Free, keyless OSM geocoder (Komoot Photon) for addresses our local index lacks. Cached; 2 s timeout."""
    k = qs.lower().strip()
    if k not in _PHOTON:
        try:
            j = requests.get("https://photon.komoot.io/api/", params={"q": qs, "limit": 6, "lang": "en", "lat": c[0], "lon": c[1],
                             "bbox": "60.8,23.6,77.2,37.1"}, headers={"User-Agent": "rasta-router/0.2"}, timeout=1.5).json()
            _PHOTON[k] = [{"name": f["properties"].get("name") or f["properties"].get("street", "Place"), "alt": "",
                           "lat": f["geometry"]["coordinates"][1], "lon": f["geometry"]["coordinates"][0], "cat": "poi",
                           "sub": f["properties"].get("osm_value", "place").replace("_", " "),
                           "address": ", ".join(x for x in (f["properties"].get("street"), f["properties"].get("district"), f["properties"].get("city")) if x)}
                          for f in j.get("features", [])]
        except Exception:
            return []
    seen = {(h["name"].lower(), round(h["lat"], 3)) for h in have}
    out = [h for h in _PHOTON[k] if (h["name"].lower(), round(h["lat"], 3)) not in seen][:n]
    for h in out: h["dist_km"] = round(math.hypot((h["lat"] - c[0]) * 111, (h["lon"] - c[1]) * 92.5), 1)
    return out


_LIVE = {}
def live_adjust(r, o, d, veh):
    """Free live traffic: Mapbox driving-traffic (same public token, 100k free/month). Scales our ETAs by
    today's live/typical ratio for this trip; silently skipped if Mapbox is unreachable."""
    if veh in ("walk", "bicycle"): return
    k = (round(o[0], 3), round(o[1], 3), round(d[0], 3), round(d[1], 3))
    hit = _LIVE.get(k)
    if not hit or time.time() - hit[0] > 120:
        if _LIVE.get(("busy",) + k): return hit and _apply_live(r, hit[1])
        _LIVE[("busy",) + k] = 1
        th = threading.Thread(target=_fetch_live, args=(k, o, d), daemon=True); th.start()
        if not hit:   # first time for this trip: wait briefly, never more than 0.8 s
            th.join(0.8); hit = _LIVE.get(k)
            if not hit: return
    _apply_live(r, hit[1])


def _secret(name): return read_json("secrets.json", {}).get(name)


def _mapbox_ratio(o, d):
    tok = read_json("map_config.json", {})["mapbox_token"]
    j = requests.get(f"https://api.mapbox.com/directions/v5/mapbox/driving-traffic/{o[1]},{o[0]};{d[1]},{d[0]}",
                     params={"access_token": tok, "overview": "false"}, timeout=2.5).json()
    rt = j["routes"][0]; return rt["duration"] / max(1, rt.get("duration_typical") or rt["duration"])


def _tomtom_ratio(o, d):
    tt = _secret("tomtom")
    if not tt: return None
    j = requests.get(f"https://api.tomtom.com/routing/1/calculateRoute/{o[0]},{o[1]}:{d[0]},{d[1]}/json",
                     params={"key": tt, "traffic": "true", "computeTravelTimeFor": "all"}, timeout=2.5).json()
    sm = j["routes"][0]["summary"]
    return sm["travelTimeInSeconds"] / max(1, sm.get("historicTrafficTravelTimeInSeconds") or sm["travelTimeInSeconds"])


def _fetch_live(k, o, d):
    """Live/typical ratio from every free provider we have (Mapbox, TomTom), queried in parallel and averaged."""
    from concurrent.futures import ThreadPoolExecutor
    def safe(f):
        try: return f(o, d)
        except Exception: return None
    with ThreadPoolExecutor(2) as ex: ratios = [x for x in ex.map(safe, (_mapbox_ratio, _tomtom_ratio)) if x]
    if ratios: _LIVE[k] = (time.time(), max(.7, min(2.5, sum(ratios) / len(ratios))), len(ratios))
    _LIVE.pop(("busy",) + k, None)


_INC = {"t": 0, "items": [], "at": None}
def tomtom_incidents(lat, lon):
    """Live incidents from TomTom (accidents, closures, roadworks, jams) in the city around a point. One call per 3 min."""
    tt = _secret("tomtom")
    if not tt: return []
    at = (round(lat * 4) / 4, round(lon * 4) / 4)
    if time.time() - _INC["t"] > 180 or _INC["at"] != at:
        _INC.update(t=time.time(), at=at)
        try:
            j = requests.get("https://api.tomtom.com/traffic/services/5/incidentDetails", timeout=4, params={
                "key": tt, "bbox": f"{at[1] - .3},{at[0] - .25},{at[1] + .3},{at[0] + .25}", "language": "en-GB", "timeValidityFilter": "present",
                "fields": "{incidents{type,geometry{type,coordinates},properties{iconCategory,magnitudeOfDelay,events{description}}}}"}).json()
            KIND = {1: "accident", 6: "jam", 7: "closure", 8: "closure", 9: "construction", 11: "flooding", 3: "hazard", 14: "accident"}
            out = []
            for it in j.get("incidents", []):
                g = it["geometry"]; c = g["coordinates"][0] if g["type"] == "LineString" else g["coordinates"]
                pr = it["properties"]; kind = KIND.get(pr.get("iconCategory"), "slowdown")
                out.append({"lat": c[1], "lon": c[0], "kind": kind, "closed": kind == "closure", "source": "TomTom",
                            "text": "; ".join(e.get("description", "") for e in pr.get("events", []))})
            _INC["items"] = out
        except Exception: pass
    return _INC["items"]


def _apply_live(r, ratio):
    for x in [r] + r.get("alternatives", []):
        for k in ("eta_s", "eta_p10", "eta_p90"): x[k] *= ratio
        x["live"] = {"ratio": round(ratio, 2), "source": "Mapbox + TomTom live traffic" if _secret("tomtom") else "Mapbox live traffic"}


def ctx_from(q):
    w = None
    when = (q.get("when") or "").strip()
    if when and when not in ("undefined", "null"):
        try: w = dt.datetime.fromisoformat(when).replace(tzinfo=PKT)
        except ValueError: w = None
    av = [x for x in (q.get("avoid") or "").split(",") if x in ("motorways", "highways")]   # tolls are priced automatically
    return Context(w, avoid=av)   # weather always live


def pt(s):
    a, b = s.split(","); return float(a), float(b)


def better(b, min_s=90, min_share=.1):
    """Re-times the rest of the driver's route under current conditions and compares it with the best route from here."""
    o, veh, ctx = tuple(b["o"]), b.get("vehicle", "car_petrol"), ctx_from({"avoid": b.get("avoid", "")})
    prof = DriverProfile.load(b["driver"], veh) if b.get("driver") else None
    at = {e: f for d_, e, f in ENG.near_edges(*o) if d_ < 40}; edges = ENG.local(b["edges"]).tolist()
    k = next((i for i, e in enumerate(edges) if e in at), None)
    if k is None or min(edges[k:]) < 0: return {}                       # not on the route: the app reroutes by itself
    cur = ENG.describe(edges[k:], ctx, veh, prof, ends=(at[edges[k]], b["end"]))
    new = ENG.route(o, tuple(b["d"]), veh, prof, ctx, b.get("heading"))
    if not new or new["eta_s"] > cur["eta_s"] - max(min_s, min_share * cur["eta_s"]): return {}
    ours, by_road = set(edges), {}
    for e, m in zip(new["edges"], new["edge_m"]):
        if ENG.names[e] and e not in ours: by_road[ENG.names[e]] = by_road.get(ENG.names[e], 0) + m
    return {"saves_s": cur["eta_s"] - new["eta_s"], "closed": cur["eta_s"] > 1e5, "road": max(by_road, key=by_road.get, default="")}


def slim(r):
    if r is None: return None
    r = dict(r); r.pop("edge_times", None); r["alternatives"] = [slim(a) for a in r.get("alternatives", [])]
    if "edges" in r: r["edges"] = ENG.gid[r["edges"]].tolist()          # fixed road numbers: they mean the same in every window
    return r


# ---------------------------------------------------------------- the 3D city, made ahead of time by tools/prepare.py
STREETS = Streets(PLACES)


class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=WEB, **k)

    def log_message(self, *a): pass

    def end_headers(self):
        if not self.path.startswith(("/api/", "/models/")): self.send_header("Cache-Control", "no-cache")      # after an app update: the new files
        elif self.path.startswith(PIECES): self.send_header("Access-Control-Allow-Origin", HOME)      # they come from an address of their own
        super().end_headers()

    def send_json(self, obj, code=200):
        b = json.dumps(obj, default=lambda x: float(x) if isinstance(x, (np.floating, np.integer)) else str(x)).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def ours(self):
        """Only the app's own page gets answers, no other web page open on this phone. The address for the map has nothing but the map."""
        ok = self.headers.get("Host", "").split(":")[0] == "127.0.0.1" and self.headers.get("Origin", HOME) == HOME and (self.server.server_port != MAP_PORT or self.command == "GET" and self.path.startswith(PIECES))
        if not ok: self.send_error(404)
        return ok

    def do_HEAD(self):
        if self.ours(): super().do_HEAD()

    def do_GET(self):
        if not self.ours(): return
        if not self.path.startswith("/api/"): return self.answer()
        clock.hurry()
        with clock.part(re.sub(r"\?|/(?=\d)", " ", self.path[5:60], count=1)):
            if not self.path.startswith("/api/route?first=1"): return self.answer()
            with FIRST: self.answer()

    def answer(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        ENG.held.eng = WORLD.eng
        try:
            p = u.path
            if p.startswith(PIECES) or p == "/api/traffic": FIRST.wait()
            if p == "/api/route":
                o, d = pt(q["o"]), pt(q["d"]); know(o, d); ctx = ctx_from(q)
                mode = q.get("mode", "drive"); t = time.perf_counter()
                if mode in ("transit", "bike_transit"):
                    r = TRANSIT.plan(o, d, ctx, access="bicycle" if mode == "bike_transit" else "wheelchair" if q.get("access") == "wheelchair" else "walk")
                else:
                    veh = q.get("vehicle", "car_petrol")
                    prof = DriverProfile.load(q["driver"], veh) if q.get("driver") else None
                    hd = float(q["heading"]) if q.get("heading") else None      # moving: never start with a turn-around
                    r = ENG.route(o, d, veh, prof, ctx, hd)
                    if not r:                                       # an end that hangs together only through streets further out
                        ENG.held.eng = WORLD.ensure([o, d], 26000.0); r = ENG.route(o, d, veh, prof, ctx, hd)
                    snowed = not r and ctx.winter
                    if snowed: ctx.winter = False; r = ENG.route(o, d, veh, prof, ctx, hd)      # only over a pass: show it, with a warning
                    if r and q.get("alt") == "1":
                        r["alternatives"] = []
                        for a in ENG.alternatives(o, d, veh, prof, ctx, r, k=2, heading=hd):
                            finish_drive(a, o, d, ctx, veh); a.pop("edge_times", None)
                            r["alternatives"].append(a)
                    if r:
                        x = TR.features(r, ctx)
                        finish_drive(r, o, d, ctx, veh, q.get("fuel_low") == "1")
                        if snowed: r["alerts"].insert(0, {"type": "snow", "text": "This way crosses a high pass that snow usually closes from November to April. Ask locally before you go."})
                        if q.get("book") == "1":                       # the trip is really being driven: time it
                            r["trip_id"] = next(TRIP_ID); TRIPS[r["trip_id"]] = (x, q.get("driver"), veh)
                if r and mode not in ("transit", "bike_transit") and not (q.get("when") or "").strip(" undefinednull"):
                    live_adjust(r, o, d, q.get("vehicle", "car_petrol"))
                if r: r["compute_ms"] = (time.perf_counter() - t) * 1000
                return self.send_json(slim(r) if r else {"error": "no route"})
            if p == "/api/nearby":
                o = pt(q["o"]); kind = q.get("kind", "fuel"); veh = q.get("vehicle", "car_petrol")
                if kind not in KINDS: return self.send_json({"error": f"kinds: {KINDS}"}, 400)
                know(o); cand = [p[1:] for p in PLACES.near(*o, 8000, kind)] or [p[1:] for p in PLACES.near(*o, 40000, kind)][:20]
                dist = ENG.one_to_many(o, veh, ctx_from(q), limit=5400)
                res = []
                for la, lo, t in cand:
                    tt = dist.at(la, lo)
                    if np.isfinite(tt):
                        k_ = place_key(la, lo, t.get("name", "")); rv = REVIEWS.get(k_, [])
                        fs = F.station_state(la, lo, max_age_h=24 * 30) if kind in ("fuel", "cng") else None
                        res.append({"name": poi_name(t, kind), "lat": la, "lon": lo, "time_s": tt, "hours": t.get("opening_hours"),
                                    "rating": round(sum(x["stars"] for x in rv) / len(rv), 1) if rv else None,
                                    "price": fs and fs.get("price"), "price_ts": fs and fs.get("ts")})
                res.sort(key=lambda r: r["time_s"])
                return self.send_json(res[:int(q.get("limit", 10))])
            if p == "/api/near":                # places around a point, straight-line order, no travel times
                a, kind = pt(q["at"]), q["kind"]
                if kind not in KINDS: return self.send_json({"error": f"kinds: {KINDS}"}, 400)
                return self.send_json([{"name": poi_name(t, kind), "lat": la, "lon": lo, "m": round(m)} for m, la, lo, t in PLACES.near(*a, min(40000, float(q.get("r", 8000))), kind)[:60]])
            if p == "/api/report" and q.get("kind") == "camera":
                o = pt(q["o"]); cams = CAMERAS
                if any(math.hypot((c[0] - o[0]) * 111195, (c[1] - o[1]) * kx(o[0])) < 50 for c in cams):
                    return self.send_json({"ok": True, "dup": True})
                cams.append([o[0], o[1], time.time()]); write_json("user_cameras.json", cams)
                PLACES.mine.append((o[0], o[1], {"highway": "speed_camera", "name": "Speed camera", "source": "user"}))
                return self.send_json({"ok": True})
            if p == "/api/report":
                know(pt(q["o"]))
                near = ENG.ends(*pt(q["o"]), "car_petrol", float(q["heading"]) if q.get("heading") else None)
                if not near: return self.send_json({"error": "no road here"}, 400)
                best = near[0][0]
                return self.send_json({"edge": int(ENG.gid[best]), "incident": ENG.live.report(best, q.get("kind", "accident"))})
            if p == "/api/search":
                c = pt(q["near"]) if q.get("near") else core.HERE["at"]
                res = SEARCH.query(q.get("q", ""), *c, limit=int(q.get("limit", 8)))
                if not res and len(q.get("q", "")) >= 3: res = res + photon(q["q"], c, 5 - len(res), res)
                if not res and q.get("submit") == "1": res = SEARCH.nominatim(q["q"])
                return self.send_json(res)
            if p == "/api/reverse":
                know(pt(q["at"])); return self.send_json(SEARCH.reverse(ENG, *pt(q["at"])))
            if p == "/api/traffic":
                s_, w_, n_, e_ = map(float, q["bbox"].split(",")); z = int(float(q.get("z", 13)))
                if z >= 13:
                    at = ((s_ + n_) / 2, (w_ + e_) / 2)
                    if not WORLD.covers([at]): time.sleep(2.5); FIRST.wait()       # somewhere new: if you ask for a route there now, its streets are loaded just once
                    know(at)
                maxcls = 1 if z < 9 else 2 if z < 12 else 3 if z < 14 else 4 if z < 16 else 6
                ratio = traffic_ratio(); mid = ENG.mid; E = ENG.E
                sel = np.nonzero((E["cls"] <= maxcls) & (mid[:, 0] > s_) & (mid[:, 0] < n_) & (mid[:, 1] > w_) & (mid[:, 1] < e_)
                                 & (E["oneway_rev_blocked"] == 0))[0]
                # side streets only when congested; main roads always (green = free flowing)
                sel = sel[(E["cls"][sel] <= 3) | (ratio[sel] >= 1.3)]
                sel = sel[np.argsort(-ratio[sel])][:8000]
                out = []
                for e in sel:
                    r_ = float(ratio[e])
                    lvl = 0 if r_ < 1.3 else 1 if r_ < 1.8 else 2 if r_ < 3 else 3
                    g = ENG.geom[e]
                    out.append([lvl, g if len(g) <= 6 else g[::max(1, len(g) // 6)] + [g[-1]]])
                inc = [{"lat": float(ENG.mid[e][0]), "lon": float(ENG.mid[e][1]), "kind": v.get("kind", "slowdown"),
                        "closed": v.get("closed", False)} for e, v in ENG.live.incidents.items()]
                inc += [i for i in tomtom_incidents((s_ + n_) / 2, (w_ + e_) / 2) if s_ <= i["lat"] <= n_ and w_ <= i["lon"] <= e_]
                return self.send_json({"segments": out, "incidents": inc})
            if p == "/api/scenery":             # the 3D areas around a point (the client keeps a few of them)
                here = pt(q["at"]); return self.send_json([{"id": i, "drawn": True} for i in WORLD.around(*here, float(q.get("r", 1500)))])
            if p.startswith("/api/scenery/"):
                b = scenery.area(WORLD, int(p[13:])); self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
            if p == "/api/cars/makes":     # every car / motorcycle make (NHTSA vPIC + regional models), cached
                import cars as CARS; return self.send_json({"makes": CARS.bike_makes() if q.get("kind") == "bike" else CARS.makes()})
            if p == "/api/cars/models":    # models of one make with the body style for the 3D model
                import cars as CARS; mk = q.get("make", "")
                return self.send_json({"models": CARS.bike_models(mk) if q.get("kind") == "bike" else CARS.models(mk)})
            if (p.startswith("/models/car_") or p.startswith("/models/bike_")) and p.endswith(".glb"):   # your own vehicle, exact colour
                import re, cars as CARS
                mt = re.match(r"^/models/(car|bike)_([a-z]+)-([0-9a-f]{6})\.glb$", p)
                if not mt: self.send_error(404); return
                b = CARS.glb(mt.group(2), mt.group(3), mt.group(1))
                self.send_response(200); self.send_header("Content-Type", "model/gltf-binary"); self.send_header("Cache-Control", "public, max-age=31536000")
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
            if p.startswith("/api/map/"):              # the map under everything: houses/x/y, hills/z/x/y, streets/z/x/y
                kind, *at = p[9:].split("/"); b = {"houses": houses.tile, "hills": hills.picture, "streets": STREETS.tile}[kind](*map(int, at)); self.send_response(200 if b else 404 if kind == "hills" else 204)
                self.send_header("Content-Type", "image/png" if kind == "hills" else "application/x-protobuf"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
            if p == "/api/config":   # the Mapbox token (public kind)
                return self.send_json(dict(read_json("map_config.json", {}), map=WORLD.stamp))
            if p == "/api/layer":         # map layers from the engine's road data / POIs
                s_, w_, n_, e_ = map(float, q["bbox"].split(",")); name = q["name"]
                if name == "signals":         # one per junction: the map marks one for every arm
                    out = []
                    for la, lo in ((a / 1e6, b / 1e6) for a, b in WORLD.meta["signals"]):
                        if s_ < la < n_ and w_ < lo < e_ and all(math.hypot((la - a) * 111195, (lo - b) * 93000) > 60 for a, b in out): out.append([la, lo])
                    return self.send_json({"items": out})
                if name == "tolls":
                    know(((s_ + n_) / 2, (w_ + e_) / 2)); E = ENG.E; mid = ENG.mid
                    idx = np.nonzero((mid[:, 0] > s_) & (mid[:, 0] < n_) & (mid[:, 1] > w_) & (mid[:, 1] < e_) & (E["oneway_rev_blocked"] == 0) & (E[name] > 0))[0][:3000]
                    return self.send_json({"items": [[float(mid[e][0]), float(mid[e][1])] for e in idx]})
                kind = {"bus_stops": "bus_stop", "parking": "parking"}.get(name)
                if kind: return self.send_json({"items": [[la, lo, poi_name(t, kind)] for la, lo, t in PLACES.box(s_, w_, n_, e_, kind, 2000)]})
                return self.send_json({"error": "unknown layer"}, 400)
            if p == "/api/place":
                la, lo = pt(q["at"]); return self.send_json(place_detail(la, lo, q.get("name", "")))
            if p == "/api/transit_lines":
                at = pt(q["at"]) if q.get("at") else core.HERE["at"]; know(at); L = TRANSIT.near(*at); shp = TRANSIT.shapes(Context(), L)
                return self.send_json({k: dict(v, shape=shp.get(k, [])) for k, v in L.items()})
            if p == "/api/trip_cancel":
                return self.send_json({"ok": TRIPS.pop(int(q["trip"]), None) is not None})
            if p == "/api/depart_advice":
                veh = q.get("vehicle", "car_petrol")
                prof = DriverProfile.load(q["driver"], veh) if q.get("driver") else None
                return self.send_json(F.departure_advice(ENG, *(know(pt(q["o"]), pt(q["d"])) or (pt(q["o"]), pt(q["d"]))), veh, prof, ctx_from(q), Context))
            if p == "/api/accuracy":
                return self.send_json(dict(TR.accuracy(), learned=ENG.calib))
            if p == "/api/forget":            # everything learned from your driving
                S = WORLD.state()
                for f in (DriverProfile(q["driver"]).path, TR.LOG, TR.OUT, S.path, S.shared_path):
                    if os.path.exists(f): os.remove(f)
                S.hist.clear(); S.now.clear(); S.others.clear(); S.usual.clear(); S.incidents.clear(); ENG.live.live_t[:] = 0; WORLD.eng.calib = {}; S.version += 1; TRIPS.clear()
                return self.send_json({"ok": True})
            if p == "/api/here":               # where the phone is: its streets, weather and prayer times
                a = pt(q["at"]); moved = math.hypot(a[0] - core.HERE["at"][0], a[1] - core.HERE["at"][1]) > .1; core.HERE["at"] = a; know(a)
                write_json("where.json", list(a))
                if moved: refresh_weather()
                return self.send_json({"ok": True, "area": PLACES.area(*a)})
            if p == "/api/weather":
                return self.send_json(read_json("weather.json", {}).get("current"))
            if p == "/api/vehicles":
                return self.send_json(list(VEHICLES))
        except Exception as e:
            import traceback; traceback.print_exc()
            return self.send_json({"error": repr(e)}, 400)
        return super().do_GET()

    def do_POST(self):
        if not self.ours(): return
        u = urlparse(self.path)
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}"); ENG.held.eng = WORLD.eng
        try:
            if u.path == "/api/place_edit":   # user-supplied opening hours / phone / website
                la, lo = float(body["lat"]), float(body["lon"]); k = edit_key(la, lo)
                ch = {f: str(body[f])[:200] for f in ("opening_hours", "phone", "website") if body.get(f)}
                if not ch: return self.send_json({"error": "nothing to save"}, 400)
                PLACES.edits[k] = dict(PLACES.edits.get(k, {}), **ch); write_json("place_edits.json", PLACES.edits)
                return self.send_json({"ok": True})
            if u.path == "/api/review":
                stars = int(body.get("stars", 0))
                if not 1 <= stars <= 5: return self.send_json({"error": "stars 1-5"}, 400)
                with _LOCK:
                    REVIEWS.setdefault(body["key"], []).append({"stars": stars, "text": str(body.get("text", ""))[:500],
                                                                "by": str(body.get("driver") or "Anonymous")[:40], "ts": time.time()})
                    write_json("reviews.json", REVIEWS)
                return self.send_json({"ok": True})
            if u.path == "/api/tour":         # what a test run (web/tour.js) saw
                done = read_json("tour.json", []) if body["out"].get("n") != 1 else []; write_json("tour.json", done + [dict(body["out"], engine=clock.report())])
                if body["jpeg"]:
                    with open(os.path.join(D, f"tour-{int(body['out']['n'])}.jpg"), "wb") as fh: fh.write(base64.b64decode(body["jpeg"]))
                return self.send_json({"ok": True})
            if u.path == "/api/probe":
                trace = F.trim_trace(body["trace"], body["trip"]) if "trip" in body else body["trace"]
                if trace: know(*[p[:2] for p in (trace[0], trace[len(trace) // 2], trace[-1])])
                return self.send_json(ENG.live.ingest(trace, Context(), body.get("vehicle", "car_petrol"), body.get("learn", True)))
            if u.path == "/api/share":        # what the phones of others measured (web/live.js)
                return self.send_json(WORLD.state().share(body.get("speeds", []), body.get("usual", {})))
            if u.path == "/api/better":       # while driving: is there a clearly quicker way than the rest of the current route?
                know(tuple(body["o"]), tuple(body["d"])); return self.send_json(better(body))
            if u.path == "/api/fuel_status":
                return self.send_json(F.station_report(body.get("name", "station"), body["lat"], body["lon"],
                                                       body.get("status", "open"), body.get("queue_min"), body.get("price")))
            if u.path == "/api/trip_done":
                t = TRIPS.pop(int(body["trip_id"]), None)
                if t and body.get("gps"):                               # demo drives teach nothing
                    TR.log_trip(t[0], float(body["actual_s"]), ENG.calib.get("time_scale", 1.0))
                    cal = TR.calibrate()
                    if cal: WORLD.eng.calib = cal; ENG.live.version += 1      # new travel times from the next route on
                    WORLD.state().save()
                return self.send_json({"ok": True, "calibrated": ENG.calib})
        except Exception as e:
            import traceback; traceback.print_exc()
            return self.send_json({"error": repr(e)}, 400)
        self.send_json({"error": "unknown"}, 404)


PORT = 8765                      # fixed: the interface keeps your saved places under this address
MAP_PORT = 8766                  # the pieces of the map: a web page asks one address for six things at a time, and a route must not queue behind them
HOME, PIECES = f"http://127.0.0.1:{PORT}", ("/api/map/", "/api/scenery/")
_SRV = {}


class Server(ThreadingHTTPServer):
    request_queue_size = 128     # the interface asks for about 20 files at once
    daemon_threads = True


def serve():
    """Starts answering. Called again whenever the app returns to the screen: iOS may have closed the socket meanwhile."""
    for port in (MAP_PORT, PORT):
        old = _SRV.get(port)
        if old:
            try:
                with socket.create_connection(("127.0.0.1", port), 1): continue
            except OSError:
                old.server_close()
        _SRV[port] = h = Server(("127.0.0.1", port), H)
        threading.Thread(target=h.serve_forever, daemon=True).start()


def background():
    k = 0
    while True:
        if k % 30 == 0: refresh_weather()                       # every 15 minutes
        if k % 10 == 9 and WORLD.state().hist: WORLD.state().save()
        time.sleep(30); k += 1


def start():
    serve()
    threading.Thread(target=background, daemon=True).start()
    a, b = core.HERE["at"]; threading.Thread(target=lambda: ENG.route((a, b), (a + .02, b)), daemon=True).start()   # so your first route is quick
