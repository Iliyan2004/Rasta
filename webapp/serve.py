"""Rasta on the web: the landing page (/), the web app (/app/) and the Android app (/download/Rasta.apk).

    python webapp/serve.py            then open http://localhost:8080

engine/ and web/ are used exactly as they are for the phones; what differs on the web is changed here, while it is served:
- One engine answers many people, so it remembers nobody. Position and reports come with every question; ratings, notes, prices and cameras stay in the
  visitor's own browser (client/web.js). Nothing about a visitor is written to disk or to a log. With a shared server (carpool in the settings) Live works too:
  crowd.py turns a drive into road speeds and forgets it. Without one no GPS track is sent.
- Signing in with Google is left out: Google only answers to web addresses registered with it. A Google key is never given to the page: anybody could read it.
- The page gets a manifest, a service worker and client/web.js, and texts that are only true for the iPhone app are put right (TEXTS).

Settings (environment): PORT (8080), HOST (127.0.0.1; 0.0.0.0 in the container), MAPBOX_TOKEN (else data/map_config.json), RASTA_MAPS (folder of the .bin files),
RASTA_STATE (a folder for weather and car lists), APK_URL (where the APK is published; else APK_FILE, a local file), TRUST_PROXY (how many proxies stand in front, 0), WINDOW_ROADS.
"""
import collections, gzip, hashlib, io, json, math, mimetypes, os, re, shutil, sys, tempfile, threading, time, traceback, types
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); WEB = os.path.join(ROOT, "web"); env = os.environ.get
PORT, HOST, HOPS = int(env("PORT") or 8080), env("HOST") or "127.0.0.1", int(env("TRUST_PROXY") or 0)
BINS = ("roads", "scenery", "places", "words", "buildings", "map", "hills")


# ---------------------------------------------------------------- the data folder: big files are linked, the project's data/ is never written to
def prepare():
    local = os.path.join(env("LOCALAPPDATA") or "", "rasta-android", "data"); data = os.path.join(ROOT, "data")
    maps = env("RASTA_MAPS") or next((d for d in (data, local) if os.path.exists(os.path.join(d, "roads.bin"))), None)
    if not maps: sys.exit("The map files are missing: run  sh tools/get_data.sh")
    state = env("RASTA_STATE") or os.path.join(env("LOCALAPPDATA") or tempfile.gettempdir(), "rasta-web"); os.makedirs(state, exist_ok=True)
    for name in [b + ".bin" for b in BINS] + ["transit_lines.json"]:
        a, b = os.path.join(maps if name.endswith(".bin") else data, name), os.path.join(state, name)
        if os.path.lexists(b): os.remove(b)
        for put in (os.symlink, os.link, shutil.copyfile):
            try: put(a, b); break
            except OSError: continue
    if not os.path.isdir(os.path.join(state, "cars")): shutil.copytree(os.path.join(data, "cars"), os.path.join(state, "cars"))
    try:
        with open(os.path.join(data, "map_config.json"), encoding="utf-8") as fh: config = json.load(fh)
    except OSError: config = {}
    config = {k: config[k] for k in ("mapbox_token", "carpool") if k in config}
    if env("MAPBOX_TOKEN"): config["mapbox_token"] = env("MAPBOX_TOKEN")
    if env("CARPOOL"): config["carpool"] = json.loads(env("CARPOOL"))
    if config.get("carpool"): config["carpool"] = {k: config["carpool"][k] for k in ("project", "key", "host") if k in config["carpool"]}
    else: config.pop("carpool", None)
    if not config.get("mapbox_token", "").startswith("pk."): sys.exit("The Mapbox token is missing: set MAPBOX_TOKEN to a public token (pk....)")
    with open(os.path.join(state, "map_config.json"), "w", encoding="utf-8") as fh: json.dump(config, fh)
    with open(os.path.join(state, "secrets.json"), "w") as fh: json.dump({"tomtom": env("TOMTOM_KEY")} if env("TOMTOM_KEY") else {}, fh)
    os.environ["RASTA_DATA"] = state
    return state


STATE = prepare()


# ---------------------------------------------------------------- the engine, for many people
class part:                                                             # engine/clock.py measures an iPhone; here there is nothing to measure
    def __init__(self, *_): pass
    def __enter__(self): return self
    def __exit__(self, *_): pass


sys.modules["clock"] = types.SimpleNamespace(part=part, hurry=lambda: None, report=dict)
sys.path.insert(0, os.path.join(ROOT, "engine"))
import core, fast, world                                                # noqa: E402
ASK = threading.local()                                                 # the question this thread is answering: at, shut, slow


class Here(dict):
    """core.HERE: where the person who asks is, not where the last person was."""
    def __getitem__(self, k): return getattr(ASK, "at", None) or (core.LAT, core.LON)
    def __setitem__(self, k, v): pass


core.HERE = Here(); fast.MAX_METRICS = 8; world.MOST = int(env("WINDOW_ROADS") or 660_000)
import requests                                                         # noqa: E402
import cars, crowd, features, houses, hills, scenery, server as S       # noqa: E402
S.FIRST.wait = lambda: None                                             # one person's route must not hold up everybody's map

WEATHER, WX_LOCK = {}, threading.Lock()


def fetch_weather(cell):
    try:
        w = requests.get("https://api.open-meteo.com/v1/forecast", timeout=10, headers={"User-Agent": "rasta-router/0.2"}, params={"latitude": cell[0], "longitude": cell[1], "timezone": "Asia/Karachi",
            "current": "temperature_2m,precipitation,rain,snowfall,showers,visibility,wind_speed_10m,wind_direction_10m,cloud_cover,weather_code,is_day", "hourly": "precipitation,visibility,temperature_2m", "forecast_days": 2}).json()
        if "current" in w: WEATHER[cell]["w"] = w
    except Exception as e: print("weather failed:", type(e).__name__, flush=True)
    WEATHER[cell]["done"].set()


def weather():
    """The weather around the person who asks: one forecast per half degree and quarter of an hour."""
    a, b = core.HERE["at"]; cell = (round(a * 2) / 2, round(b * 2) / 2)
    if not (23 <= a <= 38 and 60 <= b <= 78): return {}
    with WX_LOCK:
        x = WEATHER.get(cell)
        if not x or time.time() - x["t"] > 900:
            x = WEATHER[cell] = {"t": time.time(), "w": x["w"] if x else {}, "done": threading.Event()}; threading.Thread(target=fetch_weather, args=(cell,), daemon=True).start()
    if not x["w"]: x["done"].wait(getattr(ASK, "patience", 1.5))
    return x["w"]


def patched(old): return lambda name, default: weather() if name == "weather.json" else old(name, default)
features._load, S.read_json = patched(features._load), patched(S.read_json)
_context, _cost, _ctx_from, _nominatim = core.Context.__init__, core.Engine.edge_cost, S.ctx_from, S.SEARCH.nominatim


def context(self, when=None, rain_mm_h=None, visibility_m=None, **more):
    now = weather().get("current", {}) if rain_mm_h is None or visibility_m is None else {}
    _context(self, when, (now.get("precipitation") or 0.0) if rain_mm_h is None else rain_mm_h, (now.get("visibility") or 20000) if visibility_m is None else visibility_m, **more)


def ctx_from(q):
    """What this person reported travels in `avoid`, which is also part of the key under which the router keeps its costs."""
    c = _ctx_from(q); c.avoid |= {f"{k}:{g}" for k in ("shut", "slow") for g in getattr(ASK, k, ())}; return c


def edge_cost(self, ctx, veh, prof=None, idx=None, ahead=0.0):
    t, gc = _cost(self, ctx, veh, prof, idx, ahead)
    for kind in ("shut", "slow"):
        g = [int(x[5:]) for x in ctx.avoid if x.startswith(kind + ":")]
        if not g or veh in ("walk", "wheelchair"): continue
        e = self.local(np.array(g)); e = e[e >= 0]; at = e if idx is None else np.nonzero(np.isin(idx, e))[0]
        if kind == "shut": t[at] = gc[at] = core.BIG
        else: more = np.where(t[at] < core.BIG, t[at] * 1.5, 0); t[at] += more; gc[at] += more
    return t, gc


NOM = threading.Lock()


def nominatim(q, limit=5):
    if not NOM.acquire(timeout=3): return []                            # one question a second for all visitors together: OpenStreetMap's rule
    try: return _nominatim(q, limit)
    finally: NOM.release()


import numpy as np                                                      # noqa: E402
core.Context.__init__, core.Engine.edge_cost, S.ctx_from, S.SEARCH.nominatim = context, edge_cost, ctx_from, nominatim


# ---------------------------------------------------------------- what may be asked, and how often
HEAVY = {"/api/probe", "/api/route", "/api/nearby", "/api/transit_lines", "/api/better", "/api/here", "/api/traffic"}
GETS = HEAVY - {"/api/probe"} | {"/api/depart_advice", "/api/search", "/api/reverse", "/api/near", "/api/scenery", "/api/cars/makes", "/api/cars/models", "/api/config", "/api/layer", "/api/place", "/api/weather", "/api/vehicles", "/api/report"}
ROOM, ADVICE, DOORS = threading.BoundedSemaphore(max(2, os.cpu_count() or 2)), threading.BoundedSemaphore(1), threading.BoundedSemaphore(400)
LIMITS = {"heavy": (10.0, 300), "advice": (.1, 8), "other": (12.0, 300), "piece": (80.0, 2000)}       # a second, and at once; many phones share one address in Pakistan
BUCKETS, B_LOCK = collections.OrderedDict(), threading.Lock()


def allowed(ip, kind):
    rate, most = LIMITS[kind]; now = time.monotonic()
    with B_LOCK:
        n, t = BUCKETS.pop((ip, kind), (most, now)); n = min(most, n + (now - t) * rate); BUCKETS[ip, kind] = (n - 1 if n >= 1 else n, now)
        while len(BUCKETS) > 50000: BUCKETS.popitem(last=False)
    return n >= 1


NEEDS = {"/api/route": "od", "/api/depart_advice": "od", "/api/nearby": "o", "/api/near": ("at", "kind"), "/api/reverse": ("at",), "/api/place": ("at",), "/api/scenery": ("at",), "/api/here": ("at",), "/api/report": "o", "/api/traffic": ("bbox",), "/api/layer": ("bbox", "name")}


class Bad(ValueError): pass


def point(s):
    try: a, b = map(float, s.split(","))
    except ValueError: raise Bad("a point is lat,lon")
    if not (math.isfinite(a) and math.isfinite(b) and abs(a) <= 65 and abs(b) <= 180): raise Bad("a point is lat,lon")
    return a, b


def roads(s): return [int(x) for x in (s or "").split(",")[:20] if x.isdigit() and int(x) < 2 ** 40]


def checked(p, q):
    """Only sensible numbers get through to the engine."""
    q = {k: v[:300] for k, v in q.items() if k not in ("driver", "book", "shut", "slow")}
    for k in NEEDS.get(p, ()):
        if k not in q: raise Bad(k + " is missing")
    if q.get("vehicle", "car_petrol") not in S.VEHICLES: raise Bad("vehicle")
    for k in ("o", "d", "at", "near"):
        if k in q: q[k] = "%r,%r" % point(q[k])
    if "bbox" in q:
        try: b = [float(x) for x in q["bbox"].split(",")]
        except ValueError: raise Bad("bbox")
        if len(b) != 4 or not all(map(math.isfinite, b)): raise Bad("bbox")
        if p == "/api/layer" and max(b[2] - b[0], b[3] - b[1]) > 1.5: raise Bad("bbox")
    for k, lo, hi in (("z", 0, 24), ("r", 0, 15000), ("limit", 1, 40), ("heading", -720, 720)):
        if k in q:
            try: v = float(q[k])
            except ValueError: raise Bad(k)
            if not math.isfinite(v): raise Bad(k)
            v = min(hi, max(lo, v)); q[k] = str(int(v) if k == "limit" else v)
    return q


class Pieces:
    """Pieces of the map, packed for sending; the ones asked for last stay in memory."""
    def __init__(self, room=192 << 20): self.room, self.used, self.d, self.lock = room, 0, collections.OrderedDict(), threading.Lock()

    def get(self, path):
        with self.lock:
            if path in self.d: self.d.move_to_end(path); return self.d[path]
        m = re.fullmatch(r"/api/(?:map/(houses)/(\d+)/(\d+)|map/(hills|streets)/(\d+)/(\d+)/(\d+)|(scenery)/(\d+))", path)
        if not m: return None
        kind = m[1] or m[4] or m[8]; n = [int(x) for x in m.groups() if x and x.isdigit()]
        if max(n) > 2 ** 22 or kind == "scenery" and n[0] >= len(S.WORLD.tiles) or kind in ("hills", "streets") and n[0] > 20: return None
        b = {"houses": houses.tile, "hills": hills.picture, "streets": S.STREETS.tile, "scenery": lambda i: scenery.area(S.WORLD, i)}[kind](*n) or b""; b = bytes(b)
        x = (kind, b if kind == "hills" or not b else gzip.compress(b, 5))
        with self.lock:
            if path not in self.d: self.d[path] = x; self.used += len(x[1]) + 200
            while self.used > self.room: self.used -= len(self.d.popitem(last=False)[1][1]) + 200
        return x


PIECES, GLB = Pieces(), threading.Lock()

# ---------------------------------------------------------------- the pages
with open(os.path.join(STATE, "map_config.json"), encoding="utf-8") as _fh: SETTINGS = dict(json.load(_fh), map=S.WORLD.stamp); CONFIG = json.dumps(SETTINGS).replace("<", "\\u003c")
CROWD = crowd.Crowd(SETTINGS["carpool"], S.WORLD.stamp, S.WORLD.state().share, STATE) if SETTINGS.get("carpool") else None
TEXTS = {
    # asking for it at the start would hold up the page, and fail without internet
    "mapshim.js": [("const cfg = new XMLHttpRequest(); cfg.open('GET', '/api/config', false); cfg.send();", "const cfg = {responseText: JSON.stringify(" + CONFIG + ")};")],
    "native.js": [("`http://${location.hostname}:${+location.port + 1}/api/`", "`${location.origin}/api/`")],
    "index.html": [('<link rel="stylesheet" href="lib/mapbox-gl.css">', '<meta name="theme-color" content="#2446e8"><meta name="description" content="Rasta: navigation for all of Pakistan"><link rel="manifest" href="manifest.webmanifest">'
                    '<link rel="apple-touch-icon" href="/site/icon-180.png"><link rel="icon" href="/site/icon-192.png"><meta name="mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="Rasta">'
                    '<link rel="stylesheet" href="lib/mapbox-gl.css"><link rel="stylesheet" href="web.css">'),
                   ('<script src="native.js"></script>', '<script src="native.js"></script><script src="web.js"></script>')],
    "settings.js": [("Your places and trips stay on this iPhone", "Your places and trips stay on this device"),
                    ("What Rasta learns about you stays on this iPhone. A demo drive", "The Rasta server keeps no record of your drives. To answer you, it is sent your position and the places you look up. A demo drive"),
                    ],
    "features.js": [("They stay on this iPhone.", "They stay on this device.")],
    # the server fetches what others measured, for everybody at once (crowd.py)
    "live.js": [("await send(); await receive();", "await send();")]}
FILES = {}


def add(url, body, kind=None, keep="no-cache"):
    kind = kind or mimetypes.guess_type(url)[0] or "application/octet-stream"
    if url.endswith(".js"): kind = "text/javascript"
    if kind.startswith("text/") or kind.endswith("json"): kind += "; charset=utf-8"
    z = gzip.compress(body, 9) if len(body) > 600 and not kind.startswith(("image/", "font/")) else None
    FILES[url] = (body, z if z and len(z) < len(body) * .95 else None, kind, '"' + hashlib.sha256(body).hexdigest()[:20] + '"', keep)


def newest():
    """Rasta-<version>.apk beside the project's folder: the highest version."""
    at = os.path.dirname(ROOT); n = [(tuple(map(int, m[1].split("."))), f) for f in os.listdir(at) if (m := re.fullmatch(r"Rasta-(\d+(?:\.\d+)*)\.apk", f))]
    return os.path.join(at, max(n)[1] if n else "Rasta.apk")


APK_URL = env("APK_URL") or ""; APK_FILE = env("APK_FILE") or newest()
if APK_URL and not APK_URL.startswith("https://"): sys.exit("APK_URL must start with https://")


LIVE = '<p class="note">Live traffic, in both: while Rasta is open, it shares road speeds and your position without your name. Only the owner of Rasta can see the positions. The first and last 300 m of a trip are left out. You can switch it off under You.</p>'


def load_pages():
    read = lambda *p: open(os.path.join(*p), "rb").read(); lines = lambda b: b.replace(b"\r\n", b"\n")
    for at, _, names in os.walk(WEB):
        for n in names:
            rel = os.path.relpath(os.path.join(at, n), WEB).replace(os.sep, "/")
            if rel == "tour.js": continue
            b = read(at, n)
            if rel in TEXTS:
                t = lines(b).decode()
                for old, new in TEXTS[rel]:
                    if t.count(old) != 1: sys.exit(f"web/{rel} has changed: update TEXTS in webapp/serve.py ({old[:60]!r})")
                    t = t.replace(old, new)
                b = t.encode()
            url = "/app/" if rel == "index.html" else "/app/" + rel; add(url, b, "text/html" if rel == "index.html" else None)
            if rel.startswith("lib/"): add("/" + rel, b)                # the page asks for one of them from the top
    for n in ("web.js", "web.css", "manifest.webmanifest"): add("/app/" + n, lines(read(HERE, "client", n)), "application/manifest+json" if n.endswith("manifest") else None)
    build = hashlib.sha256("".join(k + v[3] for k, v in sorted(FILES.items())).encode()).hexdigest()[:12]
    shell = [k for k in FILES if k.startswith("/app/") and "/models/" not in k and "LICENSE" not in k] + ["/lib/rtl-text.js"]
    add("/app/sw.js", lines(read(HERE, "client", "sw.js")).replace(b"__BUILD__", build.encode()).replace(b"__SHELL__", json.dumps(shell).encode()))
    for n in os.listdir(os.path.join(HERE, "site")):
        if n != "index.html": add("/site/" + n, read(HERE, "site", n), keep="public, max-age=86400")
    size = os.path.getsize(APK_FILE) if not APK_URL and os.path.exists(APK_FILE) else 0
    mb = env("APK_MB") or (str(round(size / 1e6)) if size else "408"); has = bool(APK_URL or size)
    page = os.path.join(HERE, "site", "index.html")
    if os.path.exists(page): add("/", lines(read(page)).replace(b"__MB__", mb.encode()).replace(b"__APK__", b"yes" if has else b"no").replace(b"__LIVE__", LIVE.encode() if CROWD else b""), "text/html")


load_pages()
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval' https://maps.googleapis.com; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; font-src 'self' data:; "
       "connect-src 'self' data: blob: https:; worker-src 'self' blob:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


class Web(S.H):
    protocol_version, timeout, server_version, sys_version = "HTTP/1.1", 30, "Rasta", ""

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff"); self.send_header("Referrer-Policy", "strict-origin-when-cross-origin"); self.send_header("Permissions-Policy", "geolocation=(self), camera=(), microphone=()")
        if HOPS: self.send_header("Strict-Transport-Security", "max-age=31536000")
        SimpleHTTPRequestHandler.end_headers(self)

    def visitor(self):
        if HOPS:
            chain = [x.strip() for x in ",".join(self.headers.get_all("X-Forwarded-For") or []).split(",") if x.strip()]
            if len(chain) >= HOPS: return chain[-HOPS]
        return self.client_address[0]

    def zipped(self): return "gzip" in (self.headers.get("Accept-Encoding") or "")

    def give(self, code, body=b"", kind="application/json", **head):
        self.send_response(code)
        if body or code == 200: self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for k, v in head.items(): self.send_header(k.replace("_", "-"), v)
        try:
            self.end_headers()
            if self.command != "HEAD": self.wfile.write(body)
        except (ConnectionError, TimeoutError): self.close_connection = True      # the visitor went on to something else

    def send_json(self, obj, code=200):
        if code >= 400: obj = {"error": "This could not be answered"}   # what went wrong inside is nobody's business
        b = json.dumps(obj, default=lambda x: float(x) if isinstance(x, (np.floating, np.integer)) else str(x)).encode(); more = {"Cache_Control": "no-store"}
        if len(b) > 800 and self.zipped(): b = gzip.compress(b, 5); more["Content_Encoding"] = "gzip"
        self.give(code, b, **more)

    def refuse(self, code, text): self.give(code, json.dumps({"error": text}).encode(), Cache_Control="no-store", **({"Retry_After": "5"} if code in (429, 503) else {}))

    def do_HEAD(self): self.do_GET()

    def do_GET(self):
        try:
            u = urlparse(self.path); p = u.path
            if p.startswith("/api/") or re.fullmatch(r"/(app/)?models/(car|bike)_[a-z]+-[0-9a-f]{6}\.glb", p): return self.engine(p, u.query)
            if p == "/healthz": return self.give(200, b'{"ok": true}')
            if p in ("/app", "/app/index.html"): return self.give(301, Location="/app/" + ("?" + u.query if u.query else ""))
            if p == "/download/Rasta.apk": return self.apk()
            f = FILES.get(p)
            if not f: return self.give(404, b"Not found", "text/plain")
            body, z, kind, tag, keep = f; head = {"Cache_Control": keep, "ETag": tag, "Vary": "Accept-Encoding"}
            if kind.startswith("text/html"): head["Content_Security_Policy"] = CSP
            if self.headers.get("If-None-Match", "").removeprefix("W/") == tag: return self.give(304, **head)
            if z and self.zipped(): body = z; head["Content_Encoding"] = "gzip"
            self.give(200, body, kind, **head)
        except (ConnectionError, TimeoutError): self.close_connection = True

    def apk(self):
        """The Android app; a broken download goes on where it stopped."""
        if APK_URL: return self.give(302, Location=APK_URL)
        if not os.path.exists(APK_FILE): return self.give(404, b"The Android app is not here yet", "text/plain")
        n = os.path.getsize(APK_FILE); a, b, code = 0, n - 1, 200; m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        if m and (m[1] or m[2]):
            a, b = (int(m[1]), min(int(m[2] or n), n - 1)) if m[1] else (max(0, n - int(m[2])), n - 1); code = 206
            if a > b: return self.give(416, Content_Range=f"bytes */{n}")
        self.send_response(code); self.send_header("Content-Type", "application/vnd.android.package-archive"); self.send_header("Content-Disposition", 'attachment; filename="Rasta.apk"')
        self.send_header("Accept-Ranges", "bytes"); self.send_header("Content-Length", str(b - a + 1))
        if code == 206: self.send_header("Content-Range", f"bytes {a}-{b}/{n}")
        self.end_headers()
        if self.command == "HEAD": return
        with open(APK_FILE, "rb") as fh:
            fh.seek(a); left = b - a + 1
            while left:
                x = fh.read(min(left, 1 << 18))
                if not x: break
                self.wfile.write(x); left -= len(x)

    def engine(self, p, query):
        ip = self.visitor()
        if p.startswith(("/api/map/", "/api/scenery/")):
            if not allowed(ip, "piece"): return self.refuse(429, "Too many questions at once")
            x = PIECES.get(p)
            if not x or x[0] == "hills" and not x[1]: return self.give(404, Cache_Control="public, max-age=3600")
            kind, b = x; head = {"Cache_Control": "public, max-age=604800"}
            if not b: return self.give(204, **head)
            if kind != "hills":
                if self.zipped(): head["Content_Encoding"] = "gzip"
                else: b = gzip.decompress(b)
            return self.give(200, b, {"hills": "image/png", "scenery": "application/json"}.get(kind, "application/x-protobuf"), **head)
        if "/models/" in p:
            m = re.search(r"(car|bike)_([a-z]+)-([0-9a-f]{6})", p)
            if not allowed(ip, "other"): return self.refuse(429, "Too many questions at once")
            with GLB:                                                   # made on the spot, then forgotten again: there are 16 million colours
                old = sorted((os.path.join(cars.MODELS, f) for f in os.listdir(cars.MODELS)), key=os.path.getmtime)
                for f in old[:-300]: os.remove(f)
                b = cars.glb(m[2], m[3], m[1])
            return self.give(200, b, "model/gltf-binary", Cache_Control="public, max-age=604800")
        if p not in GETS or p == "/api/better": return self.refuse(404, "unknown")
        try: q = {k: v[0] for k, v in parse_qs(query).items()}; ASK.shut, ASK.slow = roads(q.get("shut")), roads(q.get("slow")); q = checked(p, q)
        except Bad as e: return self.refuse(400, str(e))
        at = q.get("o") or q.get("at") or q.get("near"); ASK.at = point(at) if at else None
        if "bbox" in q: s, w, n, e = map(float, q["bbox"].split(",")); ASK.at = ((s + n) / 2, (w + e) / 2)
        if CROWD and p in ("/api/here", "/api/route", "/api/traffic"): CROWD.asked(*([point(q["o"]), point(q["d"])] if "o" in q and "d" in q else [ASK.at]))
        ASK.patience = 10 if p == "/api/weather" else 1.5              # a route does not wait long for the weather
        self.path = p + "?" + urlencode(q); self.command = "GET" if self.command == "HEAD" else self.command
        if p == "/api/here": return self.limited(ip, p, lambda: self.here(q))
        if p == "/api/report": return self.limited(ip, p, lambda: self.report(q))
        if p == "/api/cars/models" and q.get("make", "").lower() not in {x.lower() for x in (cars.bike_makes() if q.get("kind") == "bike" else cars.makes())}: return self.send_json({"models": []})
        self.limited(ip, p, self.answer)

    def limited(self, ip, p, work):
        kind = "advice" if p == "/api/depart_advice" else "heavy" if p in HEAVY else "other"
        if not allowed(ip, kind): return self.refuse(429, "Too many questions at once")
        room = ADVICE if kind == "advice" else ROOM if kind == "heavy" else None
        if room is None: return work()
        if not room.acquire(timeout=20): return self.refuse(503, "Rasta is busy. Try again in a moment")
        try: work()
        finally: room.release()

    def here(self, q):
        a = point(q["at"]); S.know(a); self.send_json({"ok": True, "area": S.PLACES.area(*a)})

    def report(self, q):
        """Finds the road; the report itself stays with the person who made it."""
        o = point(q["o"]); S.know(o); near = S.ENG.ends(*o, "car_petrol", float(q["heading"]) if q.get("heading") else None)
        self.send_json({"edge": int(S.ENG.gid[near[0][0]])} if near else {"error": "no road here"})

    def probe(self, raw):
        """How fast the roads of a drive were. Goes back to the visitor's page, which shares it (web/live.js); nothing is kept here."""
        try:
            b = json.loads(raw); trace = [[float(x) for x in p[:3]] for p in b["trace"]]; vehicle = str(b.get("vehicle") or "car_petrol")
            if not 2 <= len(trace) <= 200 or vehicle not in S.VEHICLES or not all(len(p) == 3 and all(map(math.isfinite, p)) and 23 <= p[0] <= 38 and 60 <= p[1] <= 78 for p in trace): raise ValueError
            if max(max(p[i] for p in trace) - min(p[i] for p in trace) for i in (0, 1)) > .5: raise ValueError
        except (ValueError, KeyError, TypeError, AttributeError, IndexError): return self.refuse(400, "This could not be read")
        ASK.shut = ASK.slow = (); ASK.at = tuple(trace[-1][:2]); ASK.patience = 1.5
        def work():
            S.know(*[p[:2] for p in (trace[0], trace[len(trace) // 2], trace[-1])])
            try: r = crowd.measure(S.ENG.held.eng, trace, core.Context(), vehicle)
            except Exception: traceback.print_exc(); r = {}
            self.send_json(r)
        self.limited(self.visitor(), "/api/probe", work)

    def do_POST(self):
        try:
            n = self.headers.get("Content-Length", ""); n = int(n) if n.isdigit() else -1
            p = urlparse(self.path).path
            if p != "/api/better" and not (p == "/api/probe" and CROWD) or not 0 < n <= 400_000: self.close_connection = True; return self.refuse(404 if 0 <= n <= 400_000 else 413, "unknown")
            raw = self.rfile.read(n)
            if p == "/api/probe": return self.probe(raw)
            try:
                b = json.loads(raw); o, d = point("%s,%s" % tuple(b["o"])), point("%s,%s" % tuple(b["d"])); e = [int(x) for x in b["edges"]]
                ASK.shut, ASK.slow, ASK.at = roads(b.get("shut")), roads(b.get("slow")), o
                b = {"o": o, "d": d, "edges": e, "end": float(b["end"]), "vehicle": str(b.get("vehicle") or "car_petrol"), "heading": None if b.get("heading") is None else float(b["heading"]), "avoid": str(b.get("avoid") or "")}
                if not e or b["vehicle"] not in S.VEHICLES: raise ValueError
            except (ValueError, KeyError, TypeError, AttributeError): return self.refuse(400, "This could not be read")
            def work():
                S.ENG.held.eng = S.WORLD.eng; S.know(o, d)
                try: r = S.better(b)
                except Exception: traceback.print_exc(); r = {}
                self.send_json(r)
            self.limited(self.visitor(), "/api/better", work)
        except (ConnectionError, TimeoutError): self.close_connection = True


class Server(ThreadingHTTPServer):
    request_queue_size, daemon_threads = 256, True

    def process_request(self, request, address):
        if not DOORS.acquire(blocking=False): return self.shutdown_request(request)
        try: super().process_request(request, address)
        except BaseException: DOORS.release(); raise

    def process_request_thread(self, request, address):
        try: super().process_request_thread(request, address)
        finally: DOORS.release()

    def handle_error(self, request, address):                           # never the address of a visitor
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)): traceback.print_exc()


def tidy():
    while True:
        time.sleep(600)
        for d in (S._PHOTON, S._LIVE):
            if len(d) > 20000: d.clear()


def main():
    threading.Thread(target=tidy, daemon=True).start()
    if CROWD: threading.Thread(target=CROWD.run, daemon=True).start()
    a, b = core.LAT, core.LON; threading.Thread(target=lambda: S.ENG.route((a, b), (a + .02, b), "car_petrol", None, core.Context()), daemon=True).start()
    print(f"Rasta is ready: http://{'localhost' if HOST in ('127.0.0.1', '0.0.0.0') else HOST}:{PORT}", flush=True)
    Server((HOST, PORT), Web).serve_forever()


if __name__ == "__main__": main()
