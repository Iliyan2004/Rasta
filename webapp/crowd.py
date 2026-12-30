"""Live on the web (web/live.js, engine/live.py): what a visitor's drive says about the roads, and what everybody's phones measured.

On a phone the page fetches the others' speeds and hands them to its own engine. Here one engine answers everybody, so nobody may hand it speeds:
the server reads them from the shared server itself, for the squares people asked about, with a nameless account of its own. A visitor's track comes
without its first and last 300 m (client/web.js does that), is turned into speeds per road and is forgotten.
"""
import collections, json, math, os, re, threading, time, types
import requests
import live

SLOT, SQUARES, READS = 600, 60, 6000                                    # seconds; how many squares at once; readings of usual speeds a day (the free plan has 50,000 of all kinds)


class Once(live.LiveTraffic):
    """Measures one track on empty tables: the engine learns nothing from it."""
    def __init__(self, eng):
        super().__init__(eng, types.SimpleNamespace(lock=threading.RLock(), version=0, hist={}, now={}, incidents={}, others={}, usual={}))

    def factor(self, ctx, idx=None, ahead=0.0): return self.eng.live.factor(ctx, idx, ahead)


def measure(eng, trace, ctx, vehicle):
    r = Once(eng).ingest(trace, ctx, vehicle)
    return {k: r[k] for k in ("matched", "how", "share") if k in r}


def square(la, lo): return f"{math.floor(la * 10)}|{math.floor(lo * 10)}"


class Crowd:
    def __init__(self, C, stamp, share, folder):
        self.C, self.stamp, self.share, self.file = C, stamp, share, os.path.join(folder, "live_login.json")
        self.docs = f"{C.get('host') or 'https://firestore.googleapis.com'}/v1/projects/{C['project']}/databases/(default)/documents"
        self.want, self.lock, self.had, self.day, self.n = collections.OrderedDict(), threading.Lock(), {}, "", 0
        try:
            with open(self.file) as fh: self.me = json.load(fh)
        except (OSError, ValueError): self.me = None

    def asked(self, *points):
        """Somebody is here, or goes from here to there: these squares matter for the next quarter of an hour."""
        s = []
        for a, b in zip(points, points[1:] or points):
            n = min(8, 1 + int(max(abs(a[0] - b[0]), abs(a[1] - b[1])) * 10)); s += [square(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1)]
        with self.lock:
            for x in s: self.want.pop(x, None); self.want[x] = time.time()
            while len(self.want) > SQUARES: self.want.popitem(last=False)

    def token(self):
        if self.me and self.me["till"] > time.time() + 60: return self.me["token"]
        r = self.me and requests.post(f"https://securetoken.googleapis.com/v1/token?key={self.C['key']}", json={"grant_type": "refresh_token", "refresh_token": self.me["refresh"]}, timeout=15)
        if not r or r.status_code == 400: r = requests.post(f"https://identitytoolkit.googleapis.com/v1/accounts:signUp?key={self.C['key']}", json={"returnSecureToken": True}, timeout=15)
        r.raise_for_status(); j = r.json()
        self.me = {"token": j.get("id_token") or j["idToken"], "refresh": j.get("refresh_token") or j["refreshToken"], "till": time.time() + int(j.get("expires_in") or j["expiresIn"])}
        with open(self.file, "w") as fh: json.dump(self.me, fh)
        return self.me["token"]

    def ask(self, path, body=None):
        r = requests.request("POST" if body else "GET", self.docs + path, json=body, headers={"Authorization": "Bearer " + self.token()}, timeout=15)
        if r.status_code == 404: return None
        r.raise_for_status(); return r.json()

    def speeds(self, near, now):
        """One text per phone, as State.share wants them."""
        got, slot = {}, int(now // SLOT)
        for i in range(0, len(near), 10):
            cells = [{"stringValue": f"{self.stamp}|{slot - b}|{c}"} for c in near[i:i + 10] for b in range(3)]
            for x in self.ask(":runQuery", {"structuredQuery": {"from": [{"collectionId": "speeds"}], "limit": 50, "where": {"fieldFilter": {"field": {"fieldPath": "cells"}, "op": "ARRAY_CONTAINS_ANY", "value": {"arrayValue": {"values": cells}}}}}}):
                if "document" in x: got[x["document"]["name"]] = x["document"]["fields"]
        out = []
        for f in got.values():
            late = max(0, int(now - int(f["at"]["integerValue"]) / 1000)); l = [x.split(":") for x in f["roads"]["stringValue"].split(";") if re.fullmatch(r"\d{1,9}:\d{1,5}:\d{1,5}", x)]
            out.append(";".join(f"{g}:{q}:{int(t) + late}" for g, q, t in l))
        return out

    def usual(self, near, now):
        """The usual speeds of this hour and the next two; each square once a day."""
        out, day = {}, time.strftime("%Y-%m-%d", time.gmtime(now))
        if day != self.day: self.day, self.n = day, 0
        self.had = {k: t for k, t in self.had.items() if now - t < 86400}
        for h in range(3):
            t = time.gmtime(now + 5 * 3600 + h * 3600); how = t.tm_wday * 24 + t.tm_hour
            for c in near:
                if (c, how) in self.had or self.n >= READS: continue
                d = self.ask(f"/usual/{self.stamp}_{c.replace('|', '_')}_{how}"); self.n += 1; self.had[c, how] = now
                if d: out.setdefault(how, {}).update({k[1:]: int(v["integerValue"]) for k, v in d.get("fields", {}).items() if re.fullmatch(r"g\d{1,9}", k) and "integerValue" in v})
        return out

    def once(self):
        now = time.time()
        with self.lock: near = [c for c, t in self.want.items() if now - t < 900][::-1]
        if not near: return
        speeds, usual = self.speeds(near, now), self.usual(near, now)
        for i in range(0, len(speeds), 50): self.share(speeds[i:i + 50], {})
        if usual: self.share([], usual)

    def run(self):
        while True:
            rest = 150
            try: self.once()
            except Exception as e: print("live traffic failed:", type(e).__name__, flush=True); rest = 600      # never the address: it has the key in it
            time.sleep(rest)
