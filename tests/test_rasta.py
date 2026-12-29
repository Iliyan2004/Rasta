"""Checks of the routing engine, search and server. Run from the project folder:  python3 tests/test_rasta.py   (about a minute)

Works on a throw-away copy of the data folder, set up the way the phone does it. Needs SciPy and the router for this computer
(rust/cch: maturin build --release), neither of which the app itself carries.
"""
import datetime as dt, http.client, json, math, os, re, shutil, sqlite3, sys, tempfile, threading, time, unittest, urllib.request
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import main
TMP = tempfile.mkdtemp(); main.prepare(os.path.join(ROOT, "data"), TMP); os.environ["RASTA_DATA"] = TMP
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
import server as S
from core import Context, PKT, VEHICLES

NOON = Context(dt.datetime(2026, 12, 21, 11, 0, tzinfo=PKT), 0, 20000)
RUSH = Context(dt.datetime(2026, 12, 21, 8, 30, tzinfo=PKT), 0, 20000)
F10, BLUE, SADDAR, AIRPORT, FAIZ = (33.6952, 73.0137), (33.7100, 73.0600), (33.5973, 73.0480), (33.5490, 72.8258), (33.6640, 73.0830)
E = S.WORLD.ensure([F10, (33.60, 72.95), (33.74, 73.12), (33.60, 73.12), (33.74, 72.95)])
httpd = S.Server(("127.0.0.1", 0), S.H)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{httpd.server_address[1]}/api/"


def api(path, body=None):
    r = urllib.request.Request(URL + path, None if body is None else json.dumps(body).encode())
    return json.load(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r, timeout=60))


def points(n, seed=3):
    r = np.random.default_rng(seed)
    return [((r.uniform(33.60, 33.74), r.uniform(72.95, 73.12)), (r.uniform(33.60, 33.74), r.uniform(72.95, 73.12))) for _ in range(n)]


class Routing(unittest.TestCase):
    def test_emissions(self):
        """CO2 goes with the way and the fuel; the screens' own number for a petrol car and a motorcycle is the engine's."""
        kg = {v: api(f"route?o={F10[0]},{F10[1]}&d={SADDAR[0]},{SADDAR[1]}&vehicle={v}&alt=0&book=0") for v in ("car_petrol", "car_hybrid", "motorcycle", "bicycle")}
        kg = {v: r["features"]["co2_kg"] / r["km"] for v, r in kg.items()}
        self.assertGreater(kg["car_petrol"], kg["car_hybrid"]); self.assertGreater(kg["car_hybrid"], kg["motorcycle"]); self.assertEqual(kg["bicycle"], 0)
        page = open(os.path.join(ROOT, "web", "home.js")).read()
        for v, name in (("car_petrol", "drive"), ("motorcycle", "motorcycle")): self.assertAlmostEqual(float(re.search(name + r": (\.\d+)", page)[1]), kg[v], 3)

    def test_search_is_exact(self):
        """The router against plain Dijkstra on the same costs."""
        for veh in ("car_petrol", "walk"):
            M = E.fast.metric(RUSH, veh); tt, te = E.turn_cost(RUSH, veh)[1], E.edge_cost(RUSH, veh)[1]
            if veh != "walk": tt = np.where(E.tban, 1e7, tt)
            w = csr_matrix((tt + te[E.tt] + 1e-3, (E.tf, E.tt)), shape=(E.m, E.m))
            for o, d in points(8):
                src, dst = E.ends(*o, veh), E.ends(*d, veh)
                if not src or not dst or {a[0] for a in src} & {b[0] for b in dst}: continue
                got = M.solve([a[0] for a in src], [b[0] for b in dst], [0.0] * len(src), [0.0] * len(dst))
                D = dijkstra(w, indices=[a[0] for a in src])[:, [b[0] for b in dst]].min()
                if got is None: self.assertGreater(D, 1e6)
                else: self.assertLess(abs(got[1] - D), .5 + D * 1e-4)

    def test_never_uses_closed_roads_or_impossible_turns(self):
        for veh, fam in (("car_petrol", "car"), ("motorcycle", "mc")):
            for o, d in points(60, 5):
                r = E.route(o, d, veh, None, NOON)
                if not r: continue
                es = r["edges"]
                self.assertTrue(E.usable[fam][es].all())
                self.assertTrue((E.E["v"][es[:-1]] == E.E["u"][es[1:]]).all())

    def test_most_trips_have_a_route(self):
        self.assertGreaterEqual(sum(E.route(o, d, "car_petrol", None, NOON) is not None for o, d in points(200, 9)), 198)

    def test_rush_hour_is_slower_than_night(self):
        night = Context(dt.datetime(2026, 12, 21, 4, 0, tzinfo=PKT), 0, 20000)
        self.assertGreater(E.route(SADDAR, BLUE, ctx=RUSH)["eta_s"], 1.15 * E.route(SADDAR, BLUE, ctx=night)["eta_s"])

    def test_moving_car_is_not_turned_around(self):
        r = E.route(F10, FAIZ, ctx=NOON); k = len(r["edges"]) // 2; e = r["edges"][k]; g = E.geom[e]
        la, lo = E.mid[e]
        h = math.degrees(math.atan2((g[-1][1] - g[0][1]) * .833, g[-1][0] - g[0][0])) % 360
        self.assertNotIn(e ^ 1, [x for x, _, _ in E.ends(la, lo, "car_petrol", h)])

    def test_closure_is_avoided(self):
        r = E.route(F10, FAIZ, ctx=NOON); shut = r["edges"][len(r["edges"]) // 2]
        r2 = E.route(F10, FAIZ, ctx=Context(NOON.when, 0, 20000, closures=[shut]))
        self.assertNotIn(shut, r2["edges"]); self.assertGreaterEqual(r2["eta_s"], r["eta_s"] - 60)

    def test_instructions(self):
        for o, d in points(60, 7):
            r = E.route(o, d, "car_petrol", None, NOON)
            if not r: continue
            at = [s["d"] for s in r["steps"]]
            self.assertEqual(at, sorted(at)); self.assertEqual(r["steps"][0]["kind"], "start")
            self.assertLess(sum(s["kind"] == "uturn" for s in r["steps"]), 5)
            for s in r["steps"]: self.assertNotIn("nnamed", s["text"]); self.assertNotIn("None", s["text"])

    def test_geometry_starts_and_ends_at_the_pins(self):
        far = 0
        for o, d in points(80, 11):
            r = E.route(o, d, "car_petrol", None, NOON)
            if not r: continue
            for p, q in ((o, r["coords"][0]), (d, r["coords"][-1])):
                gap, near = math.hypot((p[0] - q[0]) * 111000, (p[1] - q[1]) * 92500), E.near_edges(*p, E.connected["car"])[0][0]
                far += gap > near + 15
        self.assertEqual(far, 0)


class Country(unittest.TestCase):
    """Trips between cities: distance and time as people know them (free road, by day)."""
    KNOWN = {"Lahore": ((31.5657, 74.3142), 360, 400, 3.6, 4.7), "Karachi": ((24.8547, 67.0207), 1380, 1480, 13.5, 17.5), "Murree": ((33.9070, 73.3943), 50, 75, .9, 1.7),
             "Peshawar": ((34.0151, 71.5249), 160, 200, 1.8, 2.9), "Multan": ((30.1978, 71.4720), 500, 580, 4.9, 6.8), "Skardu": ((35.2971, 75.6333), 580, 800, 9, 15), "Quetta": ((30.1958, 67.0172), 850, 1050, 10, 15)}

    def test_known_trips(self):
        for city, (at, km0, km1, h0, h1) in self.KNOWN.items():
            with self.subTest(city):
                r = S.WORLD.ensure([F10, at]).route(F10, at, "car_petrol", None, NOON)
                self.assertTrue(km0 < r["km"] < km1, r["km"]); self.assertTrue(h0 < r["eta_s"] / 3600 < h1, r["eta_s"] / 3600)

    def test_trips_inside_other_cities(self):
        for a, b in (((24.8138, 67.0300), (24.9008, 67.1681)), ((31.5102, 74.3441), (31.4697, 74.2728)), ((34.0151, 71.5249), (33.9950, 71.4300)), ((25.3868, 68.3715), (25.4245, 68.5296)), ((31.4180, 73.0790), (31.4504, 73.1350))):
            with self.subTest(a): r = S.WORLD.ensure([a, b]).route(a, b, "car_petrol", None, NOON); self.assertLess(math.hypot(r["coords"][-1][0] - b[0], r["coords"][-1][1] - b[1]), .003)

    def test_winter_closes_the_passes(self):
        gilgit = (35.9208, 74.3144); w = S.WORLD.ensure([F10, gilgit]); e = w.route(F10, gilgit, ctx=NOON); s = w.route(F10, gilgit, ctx=Context(dt.datetime(2026, 7, 20, 11, 0, tzinfo=PKT), 0, 20000))
        self.assertEqual(int(w.E["snow"][e["edges"]].sum()), 0); self.assertGreater(int(w.E["snow"][s["edges"]].sum()), 0)

    def test_old_windows_are_let_go(self):
        import gc, weakref
        r = weakref.ref(S.WORLD.eng); S.WORLD.build(S.WORLD.around(30.1958, 67.0172, 4000)); gc.collect(); self.assertIsNone(r()); S.WORLD.ensure([F10])


class Search(unittest.TestCase):
    def test_queries(self):
        want = {"f10 markaz": "F-10 Markaz", "f72": "F-7/2", "faisl moske": "Faisal Mosque", "centarus": "Cent", "airport": "Islamabad International Airport",
                "kfc f 10": "KFC", "jinah super": "Jinnah Super", "blue area": "Blue Area", "street 15 g-9/4": "15", "bahria town phase 7": "Bahria Town Phase 7",
                "pc hotel": "Pearl", "lahore": "Lahore", "karachi": "Karachi", "hunza": "Hunza", "liberty market lahore": "Liberty Market", "karachi airport": "Jinnah International Airport", "cheezious": "Cheezious", "srinagar highway": "Srinagar Highway", "shifa hospital": "Shifa"}
        for q, name in want.items():
            with self.subTest(q): self.assertIn(name, S.SEARCH.query(q)[0]["name"])

    def test_fast_enough_to_type(self):
        t = time.time()
        for q in ("f", "fa", "fai", "faisal m", "restaurant", "street", "zzqx"): S.SEARCH.query(q)
        self.assertLess(time.time() - t, 1.5)                                                # seven searches


class Server(unittest.TestCase):
    def route(self, **k):
        q = dict(o="33.6952,73.0137", d="33.6640,73.0830", when="2026-12-21T11:00"); q.update(k)
        return api("route?" + "&".join(f"{a}={b}" for a, b in q.items()))

    def test_every_vehicle(self):
        for v in VEHICLES:
            with self.subTest(v): r = self.route(vehicle=v); self.assertGreater(r["eta_s"], 60); self.assertEqual(r["steps"][-1]["kind"] == "arrive" or "Arrive" in r["steps"][-1]["text"], True)

    def test_alternatives_differ(self):
        r = self.route(alt=1); self.assertTrue(r["alternatives"])
        for a in r["alternatives"]: self.assertNotEqual(a["edges"], r["edges"])

    def test_transit_hours(self):
        r = self.route(mode="transit", o="33.5973,73.0480", d="33.7100,73.0600"); self.assertTrue(any(l["type"] == "ride" for l in r["legs"]))
        r = self.route(mode="transit", o="33.5973,73.0480", d="33.7100,73.0600", when="2026-12-21T02:00")
        self.assertFalse(any(l["type"] == "ride" for l in r.get("legs", [])) and r["eta_s"] < 3 * 3600)

    def test_nearby(self):
        for k in ("fuel", "atm", "pharmacy", "restaurant", "mosque", "hospital", "metro"):
            with self.subTest(k): r = api(f"nearby?o=33.6952,73.0137&kind={k}"); self.assertTrue(r); self.assertLess(r[0]["time_s"], 1200)

    def test_only_real_trips_teach(self):
        r = self.route(book=1, when=""); self.assertTrue(api("trip_done", {"trip_id": r["trip_id"], "actual_s": 5})["ok"])
        self.assertFalse(os.path.exists(S.TR.LOG))
        for _ in range(8):                                    # eight real trips that all take 30 % longer than predicted
            r = self.route(book=1, when=""); x = S.TRIPS[r["trip_id"]][0]
            api("trip_done", {"trip_id": r["trip_id"], "actual_s": x[0] * 1.3, "gps": 1})
        self.assertGreater(S.WORLD.eng.calib["time_scale"], 1.05); self.assertEqual(api("accuracy")["trips"], 8)
        api("forget?driver=me"); self.assertEqual(S.WORLD.eng.calib, {}); self.assertFalse(os.path.exists(S.TR.LOG))

    def test_gps_track_teaches_road_speeds(self):
        r = self.route(when=""); t = time.time() - 600
        c = r["coords"][:60]; tr = []
        for a, b in zip(c, c[1:]):
            m = math.hypot((b[0] - a[0]) * 111000, (b[1] - a[1]) * 92500)
            for k in range(max(1, int(m // 8))): tr.append([a[0] + (b[0] - a[0]) * k * 8 / max(m, 8), a[1] + (b[1] - a[1]) * k * 8 / max(m, 8), t]); t += 2
        self.assertGreater(api("probe", {"trace": tr, "vehicle": "car_petrol"})["edges_observed"], 3); api("forget?driver=me")

    def test_3d_files(self):
        near = [a["id"] for a in api("scenery?at=31.5102,74.3441&r=1500") if a["drawn"]]; self.assertTrue(near)
        for n in [f"scenery/{i}" for i in near[:2]]:
            d = api(n); self.assertEqual(set(d), {"roads", "decks", "furniture"}); self.assertGreater(len(d["roads"]), 1000); self.assertGreater(len(d["furniture"]["lamp"]), 100)

    def test_whole_country_without_internet(self):
        get = lambda p: urllib.request.build_opener(urllib.request.ProxyHandler({})).open(URL + p).read()
        for la, lo, houses in ((24.889, 67.03, 4000), (31.56, 74.33, 300), (30.20, 71.47, 1000), (34.01, 71.57, 1000), (30.19, 67.01, 1000), (36.316, 74.65, 10), (25.12, 62.33, 50)):
            tile = lambda z: (int((lo + 180) / 360 * 2 ** z), int((1 - math.asinh(math.tan(math.radians(la))) / math.pi) / 2 * 2 ** z)); x, y = tile(15); b = get(f"map/houses/{x}/{y}")
            self.assertGreater(b.count(b"\x18\x03\x22"), houses, (la, lo)); x, y = tile(14); raw = get(f"map/streets/14/{x}/{y}"); self.assertIn(b"road", raw); self.assertIn(b"poi_label", raw)
            x, y = tile(9); self.assertTrue(get(f"map/hills/9/{x}/{y}").startswith(b"\x89PNG")); self.assertTrue(all(a["drawn"] for a in api(f"scenery?at={la},{lo}&r=1500")), (la, lo))
            x, y = tile(6); self.assertIn(b"admin", get(f"map/streets/6/{x}/{y}"))
        self.assertGreater(len(S.STREETS.near), 4000)

    def test_faster_route_offer(self):
        r = self.route(when=""); k = len(r["edges"]) // 2; b = {"o": r["coords"][0], "d": [33.6640, 73.0830], "edges": r["edges"], "end": r["ends"][1]}
        self.assertEqual(api("better", b), {})                                            # already on the best route
        L = E.live; e = r["edges"][k]; I = S.WORLD.state().incidents; I[e] = {"since": time.time(), "ratio": 1.0, "reports": 3, "closed": True}; L.version += 1
        try: x = api("better", b); self.assertTrue(x["closed"]); self.assertGreater(x["saves_s"], 90)      # the road ahead has just closed
        finally: del I[e]; L.version += 1

    def test_profile_names_stay_in_their_folder(self):
        from core import DriverProfile
        self.assertEqual(os.path.dirname(os.path.realpath(DriverProfile.load("../../x").path)), os.path.realpath(os.path.join(S.D, "profiles")))


class Private(unittest.TestCase):
    def ask(self, port, path, **head):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=30); c.request(head.pop("method", "GET"), path, headers=head); r = c.getresponse(); r.read(); return r.status, r.getheader("Access-Control-Allow-Origin")

    def test_other_web_pages_get_nothing(self):
        port = httpd.server_address[1]; self.assertEqual(self.ask(port, "/api/vehicles")[0], 200); self.assertEqual(self.ask(port, "/api/vehicles", Origin=S.HOME)[0], 200)
        for head in ({"Origin": "https://example.com"}, {"Origin": "null"}, {"Host": "example.com"}, {"Origin": "https://example.com", "method": "POST"}): self.assertEqual(self.ask(port, "/api/vehicles", **head)[0], 404, head)

    def test_the_map_address_has_only_the_map(self):
        old, S.MAP_PORT = S.MAP_PORT, httpd.server_address[1]
        try:
            self.assertEqual(self.ask(S.MAP_PORT, "/api/map/houses/22487/14041", Origin=S.HOME), (200, S.HOME))
            for path in ("/api/vehicles", "/api/weather", "/", "/data/secrets.json"): self.assertEqual(self.ask(S.MAP_PORT, path)[0], 404, path)
            self.assertEqual(self.ask(S.MAP_PORT, "/api/map/x", method="POST")[0], 404); self.assertEqual(self.ask(S.MAP_PORT, "/", method="HEAD")[0], 404)
        finally: S.MAP_PORT = old


class Phone(unittest.TestCase):
    def test_router_for_iphone_is_up_to_date(self):
        """The built router inside libraries/ carries every function of the source."""
        import re
        names = re.findall(r"wrap_pyfunction!\((\w+)", open(os.path.join(ROOT, "rust/cch/src/lib.rs")).read()); self.assertTrue(names)
        for kind in ("ios-arm64", "ios-arm64-simulator"):
            lib = open(os.path.join(ROOT, "libraries/Router.xcframework", kind, "libcch_router.a"), "rb").read()
            for n in names: self.assertIn(n.encode(), lib, kind)


if __name__ == "__main__":
    try: unittest.main(verbosity=1, warnings="ignore")
    finally: shutil.rmtree(TMP)
