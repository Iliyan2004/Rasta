"""Checks of the web server: python webapp/test_web.py [address]   (a running webapp/serve.py; about a minute)
That one visitor's data never reaches another, that only sensible questions get through, and that many people can ask at once."""
import concurrent.futures as cf, gzip, http.client, json, os, sys, time
from urllib.parse import urlparse, quote
U = urlparse(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080"); fails = 0


def ask(path, method="GET", body=None, **head):
    c = (http.client.HTTPSConnection if U.scheme == "https" else http.client.HTTPConnection)(U.hostname, U.port, timeout=60)
    c.request(method, path, body, head); r = c.getresponse(); b = r.read(); h = {k.lower(): v for k, v in r.getheaders()}; c.close()
    if h.get("content-encoding") == "gzip": b = gzip.decompress(b)
    return r.status, h, b


def j(path, *a, **k): s, h, b = ask(path, *a, **k); return s, json.loads(b)


def check(name, ok, note=""):
    global fails; fails += not ok; print("ok  " if ok else "FAIL", name, note, flush=True)


ISB, FSL, LHE, KHI = "33.6844,73.0479", "33.7295,73.0372", "31.5497,74.3436", "24.8607,67.0011"
# pages
for p, kind in (("/", "text/html"), ("/app/", "text/html"), ("/app/sw.js", "text/javascript"), ("/app/manifest.webmanifest", "application/manifest+json"), ("/lib/rtl-text.js", "text/javascript"), ("/site/icon-512.png", "image/png"), ("/app/models/car-white.glb", "")):
    s, h, b = ask(p, **{"Accept-Encoding": "gzip"}); check("page " + p, s == 200 and h["content-type"].startswith(kind), f"{len(b)} bytes")
s, h, b = ask("/app/"); check("a known page is not sent twice", "etag" not in h or ask("/app/", **{"If-None-Match": h["etag"]})[0] == 304); check("web layer is in the page", b"web.js" in b and b"manifest" in b)
check("map pieces come from the same address", b"location.origin}/api/" in ask("/app/native.js")[2])
# the APK
s, h, _ = ask("/download/Rasta.apk", "HEAD"); check("APK", s in (200, 302), h.get("content-length", h.get("location")))
if s == 200:
    n = int(h["content-length"]); a = ask("/download/Rasta.apk", Range="bytes=0-3"); check("APK goes on where it stopped", a[0] == 206 and a[2] == b"PK\x03\x04" and a[1]["content-range"] == f"bytes 0-3/{n}")
    check("APK, end of the file", len(ask("/download/Rasta.apk", Range=f"bytes={n - 10}-")[2]) == 10); check("APK, beyond the end", ask("/download/Rasta.apk", Range=f"bytes={n + 5}-")[0] == 416)
# engine
s, r0 = j(f"/api/route?o={ISB}&d={FSL}&vehicle=car_petrol&driver=x&book=1&alt=1"); check("route", s == 200 and r0["eta_s"] > 60 and len(r0["coords"]) > 10, f"{r0.get('km', 0):.1f} km"); check("no trip is kept", "trip_id" not in r0)
s, r = j(f"/api/route?o={KHI}&d={ISB}"); check("Karachi to Islamabad", s == 200 and 1100 < r["km"] < 1700, f"{r.get('km', 0):.0f} km")
check("search", any("Faisal" in x["name"] for x in j(f"/api/search?q=faisal+mosque&near={ISB}")[1])); check("nearby", len(j(f"/api/nearby?o={LHE}&kind=fuel")[1]) > 3)
s, h, b = ask("/api/map/streets/12/2878/1638", **{"Accept-Encoding": "gzip"}); check("map piece", s == 200 and len(b) > 1000 and h["content-encoding"] == "gzip")
check("weather", "temperature_2m" in (j(f"/api/weather?at={LHE}")[1] or {})); check("bus lines", s == 200 and bool(j(f"/api/transit_lines?at={ISB}")[1]))
# a report changes only the route of the person who made it
mid = r0["edges"][len(r0["edges"]) // 2]; w = j(f"/api/route?o={ISB}&d={FSL}&shut={mid}")[1]; check("your closed road is avoided", mid not in w["edges"])
check("nobody else notices", j(f"/api/route?o={ISB}&d={FSL}")[1]["edges"] == r0["edges"])
slow = j(f"/api/route?o={ISB}&d={FSL}&slow={','.join(map(str, r0['edges'][5:25]))}")[1]; check("a crash makes a road slower", slow["eta_s"] > r0["eta_s"] or slow["edges"] != r0["edges"])
s, e = j(f"/api/report?o={ISB}&kind=closure"); check("report finds the road and keeps nothing", s == 200 and "edge" in e and "incident" not in e)
b = json.dumps({"o": r0["coords"][0], "d": r0["coords"][-1], "edges": r0["edges"], "end": r0["ends"][1], "vehicle": "car_petrol", "shut": str(mid)}); s, x = j("/api/better", "POST", b); check("better way round your closed road", s == 200 and x.get("closed") is True, str(x))
# two places at once: nobody gets the other's surroundings
with cf.ThreadPoolExecutor(8) as ex: a = list(ex.map(lambda p: (p, j(f"/api/here?at={p}")[1].get("area", "")), [ISB, LHE, KHI] * 6))
seen = {p: {str(x) for q, x in a if q == p} for p, _ in a}; check("places stay apart", all(len(v) == 1 for v in seen.values()) and len({*map(str, seen.values())}) == 3, str(seen))
# a drive becomes speeds only where there is a shared server, and the engine learns nothing from it
eta = lambda: j(f"/api/route?o={ISB}&d={FSL}")[1]["eta_s"]; before = eta()
drive = [[*p, time.time() - 600 + 4 * i] for i, p in enumerate(r0["coords"][:150])]; s, m = j("/api/probe", "POST", json.dumps({"trace": drive, "vehicle": "car_petrol"}))
if j("/api/config")[1].get("carpool"):
    check("a drive becomes road speeds", s == 200 and len(m["share"]) > 3 and 0 <= m["how"] < 168, str(len(m.get("share", [])))); check("the engine learns nothing from it", abs(eta() - before) < 2)
    for x in ("[]", '{"trace":[[1,2,3],[1,2,3]]}', '{"trace":[[33,73,1],[34,74,2]]}', '{"trace":[["a"]]}'): check("wrong drive " + x, ask("/api/probe", "POST", x)[0] == 400)
else: check("no shared server: no drives", s == 404)
check("nobody can hand in others' speeds", ask("/api/share", "POST", '{"speeds":[],"usual":{}}')[0] == 404)
# what must not get through
for m, p in (("GET", "/api/forget?driver=x"), ("GET", "/api/trip_cancel?trip=1"), ("POST", "/api/review"), ("POST", "/api/tour"), ("POST", "/api/place_edit"), ("POST", "/api/fuel_status"), ("POST", "/api/trip_done"), ("GET", "/app/../webapp/serve.py"),
             ("GET", "/app/%2e%2e/data/secrets.json"), ("GET", "/data/map_config.json"), ("GET", "/engine/server.py"), ("GET", "/app/tour.js"), ("GET", "/api/map/streets/99/1/1"), ("GET", "/api/scenery/99999999"), ("GET", "/api/map/houses/-1/4")):
    s = ask(p, m, "{}" if m == "POST" else None)[0]; check(f"refused: {m} {p}", s == 404, str(s))
for p in ("/api/route?o=nan,1&d=1,1", "/api/route?o=1&d=2", "/api/route", "/api/layer?name=signals&bbox=20,60,38,78", "/api/traffic?bbox=1,2,3&z=13", f"/api/nearby?o={ISB}&kind=x", "/api/search?q=x&near=inf,2"):
    s, _, b = ask(p); check("wrong question: " + p, s == 400 and b"Traceback" not in b and b"Error(" not in b, str(s))
for b in ("", "[]", "{", '{"o":[1,2]}', '{"o":[33,73],"d":[33,73],"edges":[],"end":1}'): check(f"wrong POST {b!r}", ask("/api/better", "POST", b)[0] in (400, 404), "")
def huge():
    try: return ask("/api/better", "POST", None, **{"Content-Length": "999999999"})[0]
    except (http.client.HTTPException, OSError): return "cut off"      # a proxy in front may do that by itself
s = huge(); check("a huge POST", s in (413, 400, 502, "cut off"), str(s))
check("unknown car make", j("/api/cars/models?make=" + quote("../../x"))[1] == {"models": []})
c = j("/api/config")[1]; check("only public settings", set(c) <= {"mapbox_token", "carpool", "map"} and set(c.get("carpool") or {}) <= {"project", "key", "host"} and c["mapbox_token"].startswith("pk."))
# many at once
trips = [(ISB, FSL), (LHE, "31.5204,74.3587"), (KHI, "24.9263,67.0229"), ("34.0151,71.5249", "34.0000,71.4800"), ("30.1575,71.5249", "30.1900,71.4700")]
def one(i): t = time.time(); o, d = trips[i % 5]; s, r = j(f"/api/route?o={o}&d={d}&vehicle={('car_petrol', 'motorcycle')[i % 2]}"); return s == 200 and "eta_s" in r, time.time() - t
with cf.ThreadPoolExecutor(20) as ex: got = list(ex.map(one, range(60)))
t = sorted(x for _, x in got); check("60 routes, 20 people, 5 cities", all(o for o, _ in got), f"middle {t[30]:.2f} s, slowest {t[-1]:.2f} s")
print("ALL OK" if not fails else f"{fails} FAILED"); sys.exit(bool(fails))
