"""Navigation engine core.

Layers
  cost model      time-of-day / weather / vehicle / driver aware edge + turn costs (NumPy, a fraction of a second for a whole window)
  Engine          door-to-door routing: trips start and end at the exact point along the road, on the turn-aware graph;
                  arrival times use the traffic expected when you reach each road, not the traffic at departure
  DriverProfile   per-driver learning (speed, turn/U-turn/bump aversion, route preference via
                  inverse-RL style perceptron updates).
"""
import json, math, os, re, threading, datetime as dt
import numpy as np
from functools import lru_cache
from grid import Grid
from roadnet import Groups

from paths import D

PKT = dt.timezone(dt.timedelta(hours=5))
LAT, LON = 33.6844, 73.0479        # used until the phone knows where it is
HERE = {"at": (LAT, LON)}          # where the driver is: prayer times and daylight depend on it
BIG = 1e7

# ---------------------------------------------------------------- prayer times (Karachi method, Hanafi Asr)
def prayer_times(day: dt.date, lat=LAT, lon=LON, tz=5.0):
    d = (dt.date(day.year, day.month, day.day) - dt.date(2000, 1, 1)).days + 0.5
    g = math.radians((357.529 + 0.98560028 * d) % 360)
    q = (280.459 + 0.98564736 * d) % 360
    L = math.radians((q + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g)) % 360)
    e = math.radians(23.439 - 0.00000036 * d)
    ra = math.degrees(math.atan2(math.cos(e) * math.sin(L), math.cos(L))) / 15
    decl = math.asin(math.sin(e) * math.sin(L))
    eqt = q / 15 - (ra % 24)
    noon = 12 + tz - lon / 15 - eqt
    la = math.radians(lat)

    def ha(angle):
        c = (-math.sin(math.radians(angle)) - math.sin(la) * math.sin(decl)) / (math.cos(la) * math.cos(decl))
        return math.degrees(math.acos(max(-1, min(1, c)))) / 15

    asr_alt = -math.degrees(math.atan(1 / (2 + math.tan(abs(la - decl)))))  # Hanafi shadow factor 2
    t = {"fajr": noon - ha(18), "dhuhr": noon + 0.05, "asr": noon + ha(asr_alt),
         "maghrib": noon + ha(0.833), "isha": noon + ha(18)}
    return {k: (v % 24) * 3600 for k, v in t.items()}  # seconds since local midnight


# ---------------------------------------------------------------- vehicle profiles
# co2: kg per unit of fuel: petrol, diesel and gas from the US EPA (8.78 and 10.21 kg per US gallon, 0.0544 kg per cubic foot), electricity from
# Pakistan's mix of power stations (346 g per kWh in 2024, lowcarbonpower.org). Making and transporting the fuel or the car is not in it.
# price: petrol Rs 311, diesel Rs 319 per litre (OGRA, 16 December 2026); CNG and electricity are estimates
VEHICLES = {
    #               vmax  motorway  bump_s  slope_s_per_m  oneway  fuel L|kg|kWh/100km  price and co2 per unit  size(turn)
    "car_petrol":  dict(vmax=120, motorway=1, bump=4.0, slope=0.05, oneway=1, cons=8.0, price=311, co2=2.32, size=1.0),
    "car_diesel":  dict(vmax=120, motorway=1, bump=4.0, slope=0.05, oneway=1, cons=7.0, price=319, co2=2.70, size=1.0),
    "car_cng":     dict(vmax=100, motorway=1, bump=4.0, slope=0.12, oneway=1, cons=6.5, price=200, co2=2.70, size=1.0),
    "car_hybrid":  dict(vmax=120, motorway=1, bump=4.0, slope=0.03, oneway=1, cons=4.5, price=311, co2=2.32, size=1.0),
    "car_ev":      dict(vmax=120, motorway=1, bump=4.0, slope=0.02, oneway=1, cons=16.0, price=60, co2=0.35, size=1.0),
    "motorcycle":  dict(vmax=70, motorway=0, bump=2.0, slope=0.08, oneway=1, cons=2.5, price=311, co2=2.32, size=0.5),
    "rickshaw":    dict(vmax=45, motorway=0, bump=3.0, slope=0.25, oneway=1, cons=4.0, price=200, co2=2.70, size=0.8),
    "truck":       dict(vmax=70, motorway=1, bump=8.0, slope=0.60, oneway=1, cons=30.0, price=319, co2=2.70, size=2.5),
    "bus":         dict(vmax=70, motorway=1, bump=7.0, slope=0.45, oneway=1, cons=28.0, price=319, co2=2.70, size=2.5),
    "bicycle":     dict(vmax=18, motorway=0, bump=1.0, slope=1.20, oneway=1, cons=0, price=0, co2=0, size=0.3),
    "wheelchair":  dict(vmax=3.6, motorway=0, bump=0.0, slope=3.00, oneway=0, cons=0, price=0, co2=0, size=0.1),
    "walk":        dict(vmax=4.8, motorway=0, bump=0.0, slope=0.90, oneway=0, cons=0, price=0, co2=0, size=0.1),
}
CAR_LIKE = {"car_petrol", "car_diesel", "car_cng", "car_hybrid", "car_ev", "truck", "bus", "rickshaw"}

# background traffic in a city: volume/capacity ratio by hour (weekday); roads outside cities carry a share of it (E["busy"])
# morning office peak, 1-3pm school + government closing, evening peak
VC_WEEKDAY = [0.08, 0.05, 0.04, 0.04, 0.06, 0.12, 0.30, 0.62, 0.88, 0.82, 0.62, 0.58,
              0.62, 0.80, 0.86, 0.78, 0.74, 0.86, 0.84, 0.70, 0.55, 0.42, 0.28, 0.15]
VC_FRIDAY = [v * (0.6 if 12 <= h <= 14 else 1.0) for h, v in enumerate(VC_WEEKDAY)]
VC_WEEKEND = [v * 0.65 for v in VC_WEEKDAY]


# How much a full road slows down, by road class (0 motorway ... 7 lane): share of extra time at 100 % of capacity.
# Signalised arterials suffer far more than the textbook 0.15 for motorways. A prior: measured speeds replace it.
JAM = np.array([0.15, 0.45, 0.6, 0.6, 0.5, 0.4, 0.3, 0.3], np.float32)


# ---------------------------------------------------------------- context (time, weather, special days)
class Context:
    def __init__(self, when: dt.datetime = None, rain_mm_h=None, visibility_m=None, ramadan=False, holiday=False,
                 closures=(), avoid=()):
        self.when = when or dt.datetime.now(PKT)
        self.avoid = set(avoid)            # {"tolls", "motorways", "highways"}
        self.ramadan, self.holiday = ramadan, holiday
        self.closures = set(closures)
        if rain_mm_h is None or visibility_m is None:
            try:
                w = json.load(open(os.path.join(D, "weather.json")))["current"]
                rain_mm_h = w.get("precipitation", 0.0) if rain_mm_h is None else rain_mm_h
                visibility_m = w.get("visibility", 20000) if visibility_m is None else visibility_m
            except Exception:
                rain_mm_h, visibility_m = rain_mm_h or 0.0, visibility_m or 20000
        self.rain, self.vis = float(rain_mm_h or 0), float(visibility_m or 20000)
        self.sec = self.when.hour * 3600 + self.when.minute * 60 + self.when.second
        self.winter = self.when.month < 5 or self.when.month > 10          # Babusar, Shandur and Deosai are under snow
        self.wd = self.when.weekday()  # 4 = Friday
        self.prayers = prayer_times(self.when.date(), *HERE["at"])
        self.night = self.sec < self.prayers["fajr"] or self.sec > self.prayers["maghrib"]

    def bg_vc(self, hour_offset_s=0):
        x = ((self.sec + hour_offset_s) / 3600 - .5) % 24          # the table holds hourly means: blend between mid-hours
        h, f = int(x), x % 1
        if self.holiday or self.wd == 6:
            prof = VC_WEEKEND
        elif self.wd == 4:
            prof = VC_FRIDAY
        else:
            prof = VC_WEEKDAY
        v = prof[h] * (1 - f) + prof[(h + 1) % 24] * f
        if self.ramadan:
            mag = self.prayers["maghrib"]
            if mag - 5400 < self.sec < mag - 600: v = min(1.1, v * 1.35)   # pre-iftar rush
            elif mag - 300 < self.sec < mag + 2700: v *= 0.25              # iftar: empty roads
        return v

    def namaz_active(self):
        """Returns congestion multiplier for mosque-adjacent roads (people arriving/leaving)."""
        for name, t in self.prayers.items():
            if abs(self.sec - t) < 20 * 60 or 0 < self.sec - t < 40 * 60 and name != "fajr":
                return 3.0 if (self.wd == 4 and name == "dhuhr") else 1.0
        return 0.0

    def school_active(self):
        if self.wd >= 5 or self.holiday: return False
        return 7.25 * 3600 <= self.sec <= 8.25 * 3600 or 12.75 * 3600 <= self.sec <= 14.25 * 3600

    def market_active(self):
        return 11 * 3600 <= self.sec <= 23 * 3600


# ---------------------------------------------------------------- driver profile + learning
FEATURES = ["time_s", "km", "right_turns", "uturns", "bumps", "signals", "unlit_km", "motorway_km",
            "residential_km", "fuel_pkr", "risk"]


class DriverProfile:
    DEFAULT_W = {"time_s": 1.0, "km": 0.0, "right_turns": 6.0, "uturns": 15.0, "bumps": 2.0, "signals": 5.0,
                 "unlit_km": 20.0, "motorway_km": 0.0, "residential_km": 10.0, "fuel_pkr": 0.4, "risk": 30.0}

    def __init__(self, driver_id, vehicle="car_petrol"):
        self.id, self.vehicle = driver_id, vehicle
        self.speed = {str(c): [1.0, 15.0] for c in range(8)}   # [posterior mean ratio, pseudo-count]
        self.reaction_s = [1.2, 10.0]                          # launch delay at signals
        self.w = dict(self.DEFAULT_W)
        self.trips = 0

    # the id comes from the client: keep only safe characters so it can never point outside data/profiles
    path = property(lambda s: os.path.join(D, "profiles", re.sub(r"[^A-Za-z0-9_-]", "_", str(s.id))[:64] + ".json"))

    @classmethod
    def load(cls, driver_id, vehicle=None):
        p = cls(driver_id, vehicle or "car_petrol")
        if os.path.exists(p.path):
            p.__dict__.update(json.load(open(p.path)))
            if vehicle: p.vehicle = vehicle
        return p

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        json.dump(self.__dict__, open(self.path, "w"), indent=1)

    def speed_ratio(self, cls_arr):
        lut = np.array([self.speed[str(c)][0] for c in range(8)])
        return lut[cls_arr]

    # ---- learning: observed travel times (Bayesian shrinkage update per road class)
    def learn_speeds(self, cls_ids, predicted_s, observed_s):
        for c, p, o in zip(cls_ids, predicted_s, observed_s):
            if p <= 1 or o <= 1: continue
            ratio = float(np.clip(p / o, 0.4, 2.0))  # >1 = driver faster than predicted
            m, n = self.speed[str(int(c))]
            self.speed[str(int(c))] = [(m * n + ratio) / (n + 1), min(n + 1, 200)]

    def learn_reaction(self, launch_delays):
        for x in launch_delays:
            m, n = self.reaction_s
            self.reaction_s = [(m * n + float(np.clip(x, 0.3, 6))) / (n + 1), min(n + 1, 200)]

    # ---- learning: route choice (driver took `chosen` instead of `suggested`) -> perceptron / max-margin IRL step
    def learn_choice(self, f_suggested: dict, f_chosen: dict, lr=0.15):
        cost = lambda f: sum(self.w[k] * f[k] for k in FEATURES)
        if cost(f_chosen) <= cost(f_suggested):
            return False  # weights already explain the choice
        for k in FEATURES:
            if k == "time_s": continue  # keep time as the anchor unit (seconds)
            scale = max(abs(f_suggested[k]) + abs(f_chosen[k]), 1e-6)
            self.w[k] = float(max(0.0, self.w[k] + lr * self.w["time_s"] * 60 * (f_suggested[k] - f_chosen[k]) / scale))
        return True


# ---------------------------------------------------------------- the engine
def family(veh):
    """Vehicles that may use the same roads share one snapping / reachability mask."""
    return "foot" if veh in ("walk", "wheelchair") else "bike" if veh == "bicycle" else "mc" if veh in ("motorcycle", "rickshaw") else "car"


class Reach:
    """Travel times between one point and everywhere (see Engine.one_to_many / many_to_one)."""
    def __init__(self, eng, veh, d, t_e, reverse):
        self.eng, self.veh, self.d, self.t_e, self.reverse = eng, veh, d, t_e, reverse

    def at(self, lat, lon):
        best = np.inf
        for e, f, _ in self.eng.ends(lat, lon, self.veh):
            c = self.d[e] + (1 - f) * self.t_e[e] * (1 if self.reverse else -1)
            if c < best: best = max(0.0, float(c))
        return best


class Floats:
    """The roads' values as float32, one column at a time and only the roads asked for: the calculation needs them so, memory does not."""
    def __init__(self, E, idx): self.E, self.idx, self.got = E, idx, {}

    def __getitem__(self, k):
        if k not in self.got: self.got[k] = np.asarray(self.E[k] if self.idx is None else self.E[k][self.idx], np.float32)
        return self.got[k]


class Engine:
    PRIVATE_S = 600.0      # cost of cutting through a private / gated / destination-only road (never blocks a trip that ends there)
    SLICE = 600            # arrival times look up traffic in 10-minute steps along the trip

    def __init__(self, g):
        """g: a window of the road network, see world.py."""
        self.E = g["edges"]; self.m = len(g["gid"]); self.gid, self.node = g["gid"], g["node"]
        self.geom, self.names, self.turn_lanes, self.struct = g["shapes"], g["names"], g["turn_lanes"], g["struct"]
        self.mid = np.repeat(g["mid"], 2, 0)
        # turns: one graph node per direction of a road, one arc per turn; rows = from-road, columns = to-road
        T = g["turns"]; self.tf, self.tt, self.tang, self.tu, self.tjunc, self.tban = (T[k] for k in ("from", "to", "angle", "uturn", "junction", "banned"))
        self.indptr_base = np.searchsorted(self.tf, np.arange(self.m + 1))
        n = len(self.node["id"]); self.out_edges, self.in_edges = Groups(self.E["u"], n), Groups(self.E["v"], n)
        self.sig_at_v = g["sig_at_v"]
        self.usable, self.connected = g["usable"], g["connected"]
        self._pt_own = g["snap_road"]; self._pt_tree = g["snap"]
        self.lock = threading.RLock()
        self.refresh_costs()
        try:
            with open(os.path.join(D, "calibration.json")) as fh: self.calib = json.load(fh)
        except (OSError, ValueError):
            self.calib = {}
        from live import LiveTraffic
        self.live = LiveTraffic(self, g["state"])
        self._ends = lru_cache(maxsize=20_000)(self._find_ends)      # its own, so that it goes when this window goes
        from fast import FastPaths
        self.fast = FastPaths(self, g["order"])

    def local(self, gids):
        """Fixed road numbers -> the numbers in this window, -1 where a road is not in it."""
        q = np.asarray(gids, np.int64).reshape(-1); i = np.searchsorted(self.gid, q).clip(0, self.m - 1)
        return np.where(self.gid[i] == q, i, -1)

    def project(self, e, lat, lon):
        """Nearest position on edge e: (distance m, fraction along the edge)."""
        g = self.geom[e]; best, L = (1e18, 0.0), 0.0; kx = 111195 * math.cos(math.radians(lat)); px, py = lon * kx, lat * 111195
        for a, b in zip(g, g[1:]):
            ax, ay = a[1] * kx, a[0] * 111195; dx, dy = b[1] * kx - ax, b[0] * 111195 - ay
            l2 = dx * dx + dy * dy; s = math.sqrt(l2)
            f = 0.0 if l2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
            d = math.hypot(px - ax - f * dx, py - ay - f * dy)
            if d < best[0]: best = (d, L + f * s)
            L += s
        return best[0], best[1] / L if L else 0.0

    def near_edges(self, lat, lon, mask=None, k=48, reach=4000.0):
        """Roads around a point, nearest first: [(distance m, edge, fraction)], both directions, `mask` = allowed edges."""
        while True:
            d, i = self._pt_tree.query([lat * 111000, lon * 92500], k=k, distance_upper_bound=reach)
            out = []
            for e in dict.fromkeys(self._pt_own[i[np.isfinite(d)]].tolist()):
                a, b = mask is None or mask[e], mask is None or mask[e + 1]
                if not (a or b): continue
                dist, f = self.project(e, lat, lon)
                if a: out.append((dist, e, f))
                if b: out.append((dist, e + 1, 1 - f))
            if out or k > 5000 or not np.isfinite(d[-1]): return sorted(out)
            k *= 6

    def nearest_edge(self, lat, lon):
        r = self.near_edges(lat, lon)
        return (r[0][1], r[0][0]) if r else (None, 1e18)

    def ends(self, lat, lon, veh, heading=None):
        """Where a trip starting / ending at this point meets the road: [(edge, fraction along it, distance m)].
        Only the nearest road counts (within 8 m of the closest), so on a dual carriageway you arrive on the right side.
        `heading` (moving vehicle): only roads that run your way, so a reroute never begins with an impossible turn-around."""
        return self._ends(round(lat, 6), round(lon, 6), family(veh), None if heading is None else int(heading) % 360)

    def _find_ends(self, lat, lon, fam, heading):
        c = self.near_edges(lat, lon, self.connected[fam])
        if not c: return ()
        if heading is not None:
            def off(e, f):
                g = self.geom[e]; k = min(len(g) - 2, int(f * (len(g) - 1)))
                b = math.degrees(math.atan2((g[k + 1][1] - g[k][1]) * math.cos(math.radians(lat)), g[k + 1][0] - g[k][0]))
                return abs((b - heading + 180) % 360 - 180)
            h = [x for x in c if x[0] < c[0][0] + 25 and x[0] < 60 and off(x[1], x[2]) < 60]
            if h: return tuple((e, f, d) for d, e, f in h if d <= h[0][0] + 8)
        return tuple((e, f, d) for d, e, f in c if d <= c[0][0] + 8)

    # ---------------- cost model
    def refresh_costs(self):
        """Call after changing self.E (survey, calibration): refreshes what is derived from them."""
        f = lambda a: np.asarray(a, dtype=np.float32)
        E, a, b = self.E, self.tf, self.tt
        self.Tt = {"a": f(self.tang), "u": f(self.tu), "sig": self.sig_at_v[a], "uex": f(E["uturn_extra"][a]), "junc": self.tjunc, "ban": self.tban,
                   "private": (E["access"][b] == 1) & (E["access"][a] != 1),
                   "private_mc": (E["access_mc"][b] == 1) & (E["access_mc"][a] != 1),
                   "yield": self.tjunc & ~self.sig_at_v[a] & (E["cls"][b] + 1 < E["cls"][a]) & (E["cls"][b] <= 4)}

    def edge_cost(self, ctx: Context, veh: str, prof: DriverProfile = None, idx=None, ahead=0.0):
        """(time_s, generalized_cost) over all edges, or only edges `idx`; `ahead` = seconds after ctx.when the road is reached."""
        E, V, W = Floats(self.E, idx), VEHICLES[veh], np.where
        cls, L = E["cls"], E["length"]
        motor = veh in CAR_LIKE or veh == "motorcycle"
        speed = np.minimum(E["speed"], V["vmax"]) if veh not in ("walk", "wheelchair") else np.full_like(L, V["vmax"])
        if veh not in ("walk", "wheelchair"):
            speed = speed * W((E["surface_bad"] == 1) | (E["construction"] == 1), 0.6, 1.0) * W(E["near_construction"] > 0, 0.85, 1.0)
            if ctx.vis < 1500:
                speed = speed * W(cls <= 2, max(0.35, ctx.vis / 1500), max(0.6, ctx.vis / 1500))
            if ctx.night:
                speed = speed * W((E["lit"] == 0) | ((E["lit"] == -1) & (E["street_lamps"] == 0) & (cls >= 4)), 0.85, 1.0)
        if ctx.rain > 0.2:
            speed = speed * (1 - min(0.25, 0.03 * ctx.rain))
        if prof is not None and veh != "walk":
            speed = speed * np.array([prof.speed[str(c)][0] for c in range(8)], np.float32)[cls.astype(int)]
        t0 = L / (speed / 3.6)
        t = t0
        bgvc = ctx.bg_vc(ahead)
        if motor:
            cap = np.maximum(E["cap"], 1)
            x = bgvc * E["busy"] * cap * W(cls >= 6, 0.35, 1.0)
            r = np.minimum(x / cap, 3.0)
            t = t0 * (1 + JAM[cls.astype(int)] * r ** 4)
            if veh == "motorcycle":
                t = t0 + 0.5 * (t - t0)
        cal = getattr(self, "calib", None) or {}
        if motor: t = t * cal.get("time_scale", 1.0)
        near = np.clip(L / 200, 0.02, 1.5)            # "near a school / mosque / market" delays grow with the metres driven there
        if veh not in ("walk", "wheelchair"):
            cyc, grn = E["sig_cycle"], E["sig_green"]
            surveyed = np.maximum(cyc - grn, 0) ** 2 / (2 * np.maximum(cyc, 1))
            default = (22.0 + cal.get("signal_extra_s", 0.0)) * (0.7 + 0.6 * bgvc)
            t = t + E["sig_w"] * (W(cyc > 0, surveyed, default) + (prof.reaction_s[0] if prof else 1.2))
            t = t + E["bumps"] * max(0.0, V["bump"] + cal.get("bump_extra_s", 0.0))
            t = t + E["checkpoints"] * (15.0 + (25.0 if ctx.night else 0.0)) + E["tolls"] * (25.0 if veh in CAR_LIKE else 0)
            t = t + E["gates"] * 20.0
            t = t + E["crossings"] * (2.0 if veh in CAR_LIKE else 0.5)
        else:
            t = t + E["sig_w"] * 15.0
        t = t + E["rise"] * V["slope"] + (E["fall"] * 0.3 if veh == "walk" else 0)
        if motor:
            nm = ctx.namaz_active()
            if nm: t = t + np.minimum(E["near_mosque"], 2) * (cls >= 3) * 12.0 * nm * near
            if ctx.school_active(): t = t + np.minimum(E["near_school"], 2) * (cls >= 2) * 20.0 * near
            if ctx.market_active(): t = t + np.minimum(E["near_market"], 3) * 8.0 * near
            t = t + np.minimum(E["bus_stops"], 4) * W(cls <= 3, 4.0, 1.5) * np.minimum(near, 1)
            if getattr(self, "live", None) is not None:
                t = t * self.live.factor(ctx, idx, ahead)
        if ctx.rain > 2 and veh != "walk":            # low ground, from terrain: slow, not shut (reports and probes close roads)
            t = t + E["flood_prone"] * (90 if ctx.rain < 10 else 300)
        ok = self.usable[family(veh)]; blocked = ~(ok if idx is None else ok[idx])
        if not V["motorway"]: blocked |= cls == 0
        if veh == "wheelchair": blocked |= (E["surface_bad"] == 1) | (cls <= 1) | (E["steps"] == 1)   # no footpath on trunk roads
        if ctx.winter: blocked |= E["snow"] == 1
        cl = list(ctx.closures)
        if getattr(self, "live", None) is not None and veh not in ("walk", "wheelchair"):
            cl += self.live.closures()
        if cl:
            if idx is None: blocked[cl] = True
            else: blocked |= np.isin(idx, cl)
        w = prof.w if prof else DriverProfile.DEFAULT_W
        if ctx.night and veh not in ("bus", "truck"): w = safer_at_night(w)
        km = L / 1000
        unlit_km = km * ((E["lit"] == 0) | ((E["lit"] == -1) & (E["street_lamps"] == 0))) * (E["busy"] - .35) / .65 * (cls > 0) * (1 if ctx.night else 0)   # a choice inside towns
        risk = km * (0.2 + 0.8 * ((cls <= 2) & (cls > 0))) * 0.01 + unlit_km * 0.02
        gc = w["time_s"] * t + w["unlit_km"] * unlit_km + w["risk"] * risk + w["km"] * km
        if veh not in ("walk", "wheelchair"):
            gc = gc + w["bumps"] * E["bumps"] + w["signals"] * E["sig_w"] + w["motorway_km"] * km * (cls <= 1) \
                + w["residential_km"] * km * (cls >= 6) + w["fuel_pkr"] * km * V["cons"] / 100 * V["price"]
        else:                                         # on foot: footpaths and quiet streets are worth a small detour
            gc = gc + t * W(E["foot_only"] == 1, 0.0, W(cls <= 2, 0.35, W(cls <= 4, 0.15, 0.05)))
        if veh in CAR_LIKE: gc = gc + w["fuel_pkr"] * 150.0 * E["tolls"]   # toll charges count as money, like fuel
        if veh in ("truck", "bus") and 6 <= ctx.when.hour < 22: gc = gc + 4.0 * t * (cls >= 6)   # daytime: only the last street
        av = getattr(ctx, "avoid", ())
        if av:   # route options: strong penalty (still possible if there is no other way)
            if "tolls" in av: gc = gc + 3600.0 * (E["tolls"] > 0)
            if "motorways" in av: gc = gc + 20.0 * t * (cls <= 1)
            if "highways" in av: gc = gc + 3.0 * t * (cls <= 2)
        return W(blocked, BIG, t).astype(np.float64), W(blocked, BIG, gc).astype(np.float64)

    def turn_cost(self, ctx, veh, prof=None, idx=None, ahead=0.0):
        """Left-hand traffic: right turns (+angle) cross oncoming traffic; U-turns are expensive and congest.
        Bends without a junction cost nothing; joining a bigger road without a signal means waiting for a gap."""
        T, V, W = self.Tt if idx is None else {k: v[idx] for k, v in self.Tt.items()}, VEHICLES[veh], np.where
        a, u, vc = T["a"], T["u"], ctx.bg_vc(ahead)
        if veh in ("walk", "wheelchair"):
            z = np.zeros(len(a)); return z, z.copy()
        base = W(np.abs(a) < 30, 0.0, W(a > 0, 9.0, 3.5)) * T["junc"]
        base = (base + W((np.abs(a) > 120) & T["junc"], 6.0, 0.0)) * V["size"] ** 0.5
        cal = getattr(self, "calib", None) or {}
        uq = (20.0 + cal.get("uturn_extra_s", 0.0)) * (1 + 2.5 * vc ** 2)
        t = base + u * (uq + T["uex"]) + T["sig"] * T["junc"] * W(a > 30, 15.0, 0.0)
        t = t + T["yield"] * W(a > -30, 10.0, 4.0) * (0.4 + vc)
        w = prof.w if prof else DriverProfile.DEFAULT_W
        gc = t + w["right_turns"] * ((a > 30) & T["junc"]) + w["uturns"] * u
        gc = gc + self.PRIVATE_S * T["private_mc" if family(veh) in ("mc", "bike") else "private"] + BIG * T["ban"]
        return t.astype(np.float64), gc.astype(np.float64)

    # ---------------- search
    def one_to_many(self, o, veh="walk", ctx=None, limit=1800.0, prof=None):
        """Travel times from point o to everywhere: .at(lat, lon) for a place, .d[e] to the end of edge e."""
        M = self.fast.metric(ctx or Context(), veh, prof, time_only=True)
        en = self.ends(*o, veh)
        d = M.one_to_all([e for e, _, _ in en], [(1 - f) * M.t_e[e] for e, f, _ in en])
        d[d > limit] = np.inf
        return Reach(self, veh, d, M.t_e, False)

    def many_to_one(self, d, veh="car_petrol", ctx=None, limit=3600.0, prof=None):
        """Travel times from everywhere to point d; .d[e] is counted from the end of edge e."""
        M = self.fast.metric(ctx or Context(), veh, prof, time_only=True)
        en = self.ends(*d, veh)
        r = M.all_to_one([e for e, _, _ in en], [-(1 - f) * M.t_e[e] for e, f, _ in en])
        r[r > limit] = np.inf
        return Reach(self, veh, r, M.t_e, True)

    def search(self, M, src, dst):
        """Cheapest path between two sets of positions along roads: (edges, (start fraction, end fraction)) or None."""
        def q(S, T):
            r = M.solve([e for e, _, _ in S], [e for e, _, _ in T], [(1 - f) * M.gc_e[e] for e, f, _ in S], [-(1 - f) * M.gc_e[e] for e, f, _ in T])
            return r and (r[1], r[0], (next(f for e, f, _ in S if e == r[0][0]), next(f for e, f, _ in T if e == r[0][-1])))
        behind = {e for e, f, _ in src for x, g, _ in dst if e == x and g < f}      # destination just behind us on the same road:
        if not behind: r = q(src, dst); return r and r[1:]                          # one must drive round, not backwards
        tries = [q([s for s in src if s[0] not in behind], dst), q(src, [t for t in dst if t[0] not in behind])]
        for e, f, _ in src:
            if e not in behind: continue
            lo, hi = self.indptr_base[e], self.indptr_base[e + 1]
            for nx in self.tt[lo:hi].tolist():
                r = M.solve([nx], [t for t, _, _ in dst], [0.0], [-(1 - g) * M.gc_e[t] for t, g, _ in dst])
                if r: tries.append((r[1] + M.gc_e[nx] + (1 - f) * M.gc_e[e], [e] + r[0], (f, next(g for t, g, _ in dst if t == r[0][-1]))))
        tries = [t for t in tries if t]
        return min(tries, key=lambda t: t[0])[1:] if tries else None

    def alternatives(self, o, d, veh, prof, ctx, main, k=2, stretch=1.35, max_share=0.7, heading=None):
        """Via-node alternatives: one forward + one backward sweep, then candidate via-edges v with d(s,v)+d(v,t) <= stretch*best;
        keep s->v->t if it shares <= max_share (by length) with the routes chosen so far and has no pointless there-and-back."""
        M = self.fast.metric(ctx, veh, prof)
        src, dst = self.ends(*o, veh, heading), self.ends(*d, veh)
        off = lambda en, s: [s * (1 - f) * M.gc_e[e] for e, f, _ in en]
        se, de = [e for e, _, _ in src], [e for e, _, _ in dst]
        fwd, bwd = M.one_to_all(se, off(src, 1)), M.all_to_one(de, off(dst, -1))
        tot = fwd + bwd; best = np.min(tot, initial=np.inf)
        if not np.isfinite(best): return []
        L = self.E["length"]; mine = np.zeros(self.m, bool); mine[main["edges"]] = True
        cand = np.nonzero((tot <= best * stretch + 60) & ~mine & (self.E["cls"] <= 5))[0]
        cand = cand[np.argsort(tot[cand])]
        chosen, out = [set(main["edges"])], []
        ln = lambda es: float(L[list(es)].sum())
        for v in cand[::max(1, len(cand) // 300)].tolist():
            if any(v in c for c in chosen): continue
            a = M.solve(se, [v], off(src, 1), [0.0]); b = M.solve([v], de, [0.0], off(dst, -1))
            if not a or not b: continue
            path = a[0] + b[0][1:]; ps = set(path)
            if len(ps) < len(path) or any((e ^ 1) in ps for e in path): continue       # loop, or out and back along one road
            if max(ln(ps & c) / max(1.0, ln(ps)) for c in chosen) > max_share: continue
            fr = (next(f for e, f, _ in src if e == path[0]), next(f for e, f, _ in dst if e == path[-1]))
            r = self.describe(path, ctx, veh, prof, ends=fr)
            chosen.append(ps)
            if r["eta_s"] > main["eta_s"] * stretch + 120: continue
            out.append(r)
            if len(out) >= k: break
        return out

    def route(self, o, d, veh="car_petrol", prof=None, ctx=None, heading=None):
        ctx = ctx or Context()
        r = self.search(self.fast.metric(ctx, veh, prof), self.ends(*o, veh, heading), self.ends(*d, veh))
        return r and self.describe(r[0], ctx, veh, prof, ends=r[1])

    def path_turns(self, path):
        idx = []
        for a, b in zip(path, path[1:]):
            lo, hi = self.indptr_base[a], self.indptr_base[a + 1]
            idx.append(int(lo + np.searchsorted(self.tt[lo:hi], b)))
        return np.array(idx, dtype=int)

    def path_times(self, p, ti, ctx, veh, prof=None, share=None):
        """Seconds on each edge (with the turn into it), using the traffic expected at the moment each road is reached."""
        out, t, cache = np.zeros(len(p)), 0.0, {}
        share = np.ones(len(p)) if share is None else share
        for i in range(len(p)):
            k = int(t // self.SLICE)
            if k not in cache:
                te = self.edge_cost(ctx, veh, prof, idx=p, ahead=k * self.SLICE)[0] * share
                if len(ti): te[1:] += self.turn_cost(ctx, veh, prof, idx=ti, ahead=k * self.SLICE)[0]
                cache[k] = te.tolist()
            out[i] = cache[k][i]; t += out[i]
        return out

    def clip(self, e, f0=0.0, f1=1.0):
        """Edge geometry between two fractions of its length."""
        g = self.geom[e]
        if f0 <= 0 and f1 >= 1: return list(g)
        kx = 111195 * math.cos(math.radians(g[0][0])); seg = [math.hypot((b[0] - a[0]) * 111195, (b[1] - a[1]) * kx) for a, b in zip(g, g[1:])]
        L = sum(seg); out, at = [], 0.0
        pt = lambda i, s: (round(g[i][0] + (g[i + 1][0] - g[i][0]) * s, 7), round(g[i][1] + (g[i + 1][1] - g[i][1]) * s, 7))
        for i, s in enumerate(seg):
            a, b = f0 * L, f1 * L
            if not out and at + s >= a: out.append(pt(i, (a - at) / s if s else 0))
            if out and at + s >= b: out.append(pt(i, (b - at) / s if s else 1)); break
            if out: out.append(g[i + 1])
            at += s
        return out if len(out) > 1 else [g[0], g[-1]]

    def describe(self, path, ctx, veh, prof=None, ends=(0.0, 1.0)):
        """Evaluate a path: per-edge times, ETA, features (for learning), geometry, instructions."""
        E, ti, p = self.E, self.path_turns(path), np.array(path)
        a, b = np.zeros(len(p)), np.ones(len(p)); a[0], b[-1] = ends          # the part of each edge that is driven
        share = np.maximum(b - a, 0.0)
        times = self.path_times(p, ti, ctx, veh, prof, share)
        m = E["length"][p] * share; km = m / 1000; J = self.tjunc[ti] if len(ti) else np.zeros(0, bool)
        ang, ut = self.tang[ti] if len(ti) else np.zeros(0), self.tu[ti] if len(ti) else np.zeros(0)
        feats = {"time_s": float(times.sum()), "km": float(km.sum()), "right_turns": int(((ang > 30) & J).sum()), "uturns": int(ut.sum()),
                 "bumps": int(E["bumps"][p].sum()), "signals": int(round(E["sig_w"][p].sum())), "tolls": int((E["tolls"][p] > 0).sum()),
                 "unlit_km": float((km * (E["lit"][p] == 0)).sum()) if ctx.night else 0.0,
                 "motorway_km": float((km * (E["cls"][p] <= 1)).sum()), "residential_km": float((km * (E["cls"][p] >= 6)).sum()),
                 "fuel_pkr": float(km.sum() * VEHICLES[veh]["cons"] / 100 * VEHICLES[veh]["price"]),
                 "co2_kg": float(km.sum() * VEHICLES[veh]["cons"] / 100 * VEHICLES[veh]["co2"]),
                 "climb_m": float((E["rise"][p] * share).sum()), "risk": float((km * (0.2 + 0.8 * (E["cls"][p] <= 2)) * 0.01).sum())}
        coords = []
        for e, f0, f1 in zip(path, a, b):
            g = self.clip(e, f0, f1); coords.extend(g if not coords else g[1:])
        from guidance import build_steps
        steps = build_steps(self, path, ti, np.r_[0, np.cumsum(m)], np.r_[0, np.cumsum(times)], coords[0], family(veh))
        # uncertainty band: travel-time variance grows with congestion & signals
        sd = math.sqrt(float(((times * 0.12) ** 2).sum()) + feats["signals"] * 20 ** 2 + (0.08 * feats["time_s"]) ** 2)
        return {"edges": [int(x) for x in path], "ends": [float(ends[0]), float(ends[1])], "edge_m": m.round(2).tolist(),
                "edge_times": times.round(2).tolist(), "eta_s": feats["time_s"],
                "eta_p10": max(0.0, feats["time_s"] - 1.28 * sd), "eta_p90": feats["time_s"] + 1.28 * sd,
                "km": feats["km"], "features": feats, "coords": coords, "steps": steps, "vehicle": veh}

    def route_geom(self, r):
        """[(edge, geometry driven, metres from the start of the route)] - first and last edge cut to the trip's ends."""
        out, at, n = [], 0.0, len(r["edges"])
        for i, e in enumerate(r["edges"]):
            out.append((e, self.clip(e, r["ends"][0] if i == 0 else 0.0, r["ends"][1] if i == n - 1 else 1.0), at)); at += r["edge_m"][i]
        return out


def safer_at_night(w):
    """After dark: lit main roads, fewer residential shortcuts and isolated roads."""
    return dict(w, unlit_km=max(w["unlit_km"], 200.0), residential_km=max(w["residential_km"], 60.0), risk=max(w["risk"], 120.0))
