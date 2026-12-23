"""Landmark guidance in Urdu and English, lane hints, parking time, rain and flood warnings, when to leave, fuel stops."""
import json, math, os, threading, time, datetime as dt
import numpy as np

from paths import D
_lock = threading.Lock()


def _load(name, default):
    p = os.path.join(D, name)
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def _save(name, obj):
    with _lock:
        json.dump(obj, open(os.path.join(D, name), "w", encoding="utf-8"), indent=1, ensure_ascii=False)


def _m(a, b):
    return math.hypot((a[0] - b[0]) * 111195, (a[1] - b[1]) * 111195 * math.cos(math.radians(a[0])))


# ---------------------------------------------------------------- landmarks + voice guidance
UR = {"right": "دائیں مڑیں", "left": "بائیں مڑیں", "uturn": "یو ٹرن لیں", "straight": "سیدھا چلتے رہیں",
      "start": "روانہ ہوں", "arrive": "آپ اپنی منزل پر پہنچ گئے ہیں", "at": "کے پاس", "onto": "پر",
      "slight_right": "دائیں طرف رہیں", "slight_left": "بائیں طرف رہیں"}
UR_NTH = ["پہلے", "دوسرے", "تیسرے", "چوتھے", "پانچویں", "چھٹے"]


class Guidance:
    def __init__(self, places): self.P = places

    def landmark(self, lat, lon, r=150):
        from names import translit, UR as urdu
        c = self.P.near(lat, lon, r, "landmark")
        if not c: return None
        t = c[0][3]; return t.get("name:en") or (translit(t["name"]) if urdu.search(t["name"]) else t["name"])

    def enrich(self, eng, route):
        """Adds landmark-based English + Urdu instructions and lane hints to route['steps']."""
        E = eng.E
        edges = route.get("edges") or []
        for s in route.get("steps", []):
            txt, kind, road = s["text"], s["kind"], s["road"]
            lm = self.landmark(*s["at"], r=60) if kind in ("right", "left", "uturn") else None    # a landmark helps only right at the turn
            s["landmark"] = lm
            s["en"] = txt + (f", at {lm}" if lm else "")
            ur = f"گول چکر سے {UR_NTH[min(s['exit'], 6) - 1]} راستے پر نکلیں" if kind == "roundabout" else UR[kind]
            s["ur"] = (f"{lm} {UR['at']} " if lm else "") + (f"{road} {UR['onto']} " if road else "") + ur
            # lane hint (left-hand traffic): right turns / U-turns from the rightmost lane, left turns from leftmost
            k = s.get("edge_index")
            tl = eng.turn_lanes[edges[k - 1]] if (k is not None and k > 0 and edges) else ""
            if tl:
                want = {"right": ("right", "slight_right", "sharp_right"), "left": ("left", "slight_left", "sharp_left"),
                        "uturn": ("reverse",), "straight": ("through",), "slight_right": ("slight_right", "right"), "slight_left": ("slight_left", "left")}.get(kind, ("through",))
                lanes_ = tl.split("|")
                ok = [i + 1 for i, l in enumerate(lanes_) if any(x in l.split(";") for x in want)]
                if ok:
                    s["lane"] = f"use lane {ok[-1] if kind in ('right', 'slight_right', 'uturn') else ok[0]} of {len(lanes_)} (from the left)"
                    s["lanes_diagram"] = ["*" if i + 1 in ok else "." for i in range(len(lanes_))]
            elif k is not None and k > 0 and edges:
                lanes = int(E["lanes"][edges[k - 1]])
                if lanes >= 2 and kind in ("right", "uturn", "slight_right"):
                    s["lane"] = "keep to the right lane"
                elif lanes >= 2 and kind in ("left", "slight_left"):
                    s["lane"] = "keep to the left lane"
        route.setdefault("steps", []).append({"text": "Arrive", "road": "", "en": "You have arrived", "ur": UR["arrive"], "kind": "arrive",
                                              "d": float(route.get("km", 0) * 1000),
                                              "t": route.get("eta_s", 0), "at": route["coords"][-1] if route.get("coords") else None})
        return route


# ---------------------------------------------------------------- parking search time
def parking_time(eng, pois_tree_counts, d, ctx):
    """Minutes to find parking near destination: busy markets and hospitals are slow at busy hours."""
    lat, lon = d
    markets, hospitals, parking = pois_tree_counts(lat, lon)
    busy = 11 <= ctx.when.hour <= 14 or 17 <= ctx.when.hour <= 21
    mins = 0.5 + 0.8 * min(markets, 4) + 1.5 * min(hospitals, 2)
    mins *= 1.6 if busy else 0.8
    mins -= 1.0 * min(parking, 3)
    return min(8.0, max(0.5, mins)) * 60


# ---------------------------------------------------------------- rain / flood alerts
def rain_alerts(eng, route, horizon_h=3):
    w = _load("weather.json", {})
    hrs = w.get("hourly", {})
    if not hrs: return []
    from core import PKT
    now = dt.datetime.now(PKT).strftime("%Y-%m-%dT%H:00")
    times, prec = hrs.get("time", []), hrs.get("precipitation", [])
    i = times.index(now) if now in times else 0
    nxt = prec[i:i + horizon_h]
    out = []
    if nxt and max(nxt) >= 2:
        fl = [e for e in route.get("edges", []) if eng.E["flood_prone"][e]]
        out.append({"type": "rain", "text": f"Heavy rain expected ({max(nxt):.1f} mm/h within {horizon_h} h)"})
        if fl:
            out.append({"type": "flood", "text": f"Route crosses {len(fl)} low-lying segments that flood in heavy rain",
                        "roads": sorted({eng.names[e] for e in fl if eng.names[e]})[:6]})
    vis = hrs.get("visibility", [])[i:i + horizon_h]
    if vis and min(vis) < 1000:
        out.append({"type": "fog", "text": f"Fog expected (visibility {min(vis):.0f} m)"})
    return out


# ---------------------------------------------------------------- departure-time advice
def departure_advice(eng, o, d, veh, prof, base_ctx, Context, offsets_min=(-30, -20, -10, 0, 10, 20, 30, 45, 60, 90)):
    def one(off):
        when = base_ctx.when + dt.timedelta(minutes=off)
        r = eng.route(o, d, veh, prof, Context(when))
        return r and {"depart": when.strftime("%H:%M"), "offset_min": off, "eta_s": r["eta_s"],
                      "arrive": (when + dt.timedelta(seconds=r["eta_s"])).strftime("%H:%M")}
    res = [x for x in map(one, offsets_min) if x]                     # one after the other: each departure time needs its own metric
    if not res: return {"error": "no route"}
    now = next((r for r in res if r["offset_min"] == 0), res[0])
    best = min(res, key=lambda r: r["eta_s"])
    tip = (f"Leave at {best['depart']} instead of {now['depart']} to save {(now['eta_s'] - best['eta_s']) / 60:.0f} min"
           if now["eta_s"] - best["eta_s"] > 120 else "Now is a good time to leave")
    return {"options": res, "best": best, "tip": tip}


# ---------------------------------------------------------------- fuel / CNG status + fuel stop
def station_report(station_name, lat, lon, status, queue_min=None, price=None):
    st = _load("fuel_status.json", {})
    key = f"{round(lat, 4)},{round(lon, 4)}"
    st[key] = {"name": station_name, "lat": lat, "lon": lon, "status": status, "queue_min": queue_min,
               "price": price, "ts": time.time()}
    _save("fuel_status.json", st)
    return st[key]


def station_state(lat, lon, max_age_h=6):
    st = _load("fuel_status.json", {}).get(f"{round(lat, 4)},{round(lon, 4)}")
    if st and time.time() - st["ts"] < max_age_h * 3600: return st
    return None


def fuel_stop(eng, o, d, veh, ctx, stations):
    """Best station to insert: min time(o->s) + queue + time(s->d); skips stations reported closed."""
    fwd = eng.one_to_many(o, veh, ctx, limit=3600)
    rev = eng.many_to_one(d, veh, ctx, limit=3600)
    best = None
    for la, lo, t in stations:
        stt = station_state(la, lo)
        if stt and stt["status"] == "closed": continue
        q = (stt or {}).get("queue_min") or 0
        c = fwd.at(la, lo) + q * 60 + 180 + rev.at(la, lo)        # +3 min fuelling
        if np.isfinite(c) and (best is None or c < best[0]): best = (c, la, lo, t.get("name", "Petrol station"), q)
    if not best: return None
    return {"name": best[3], "lat": best[1], "lon": best[2], "total_s": best[0], "queue_min": best[4]}


# ---------------------------------------------------------------- privacy
def trim_trace(trace, trim_m=300):
    """Drop points near the start and end of the trip: what is learned about roads never shows where you live or work."""
    if len(trace) < 4: return []
    s, e = trace[0], trace[-1]
    return [[p[0], p[1], p[2]] for p in trace if _m(p, s) > trim_m and _m(p, e) > trim_m]
