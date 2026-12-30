"""Checks of Live: who may read and write what on the shared server, and what the engine makes of other phones' measurements.

    FIRESTORE=127.0.0.1:8089 python3 tests/test_live.py Rules        needs the Firestore emulator, see test_carpool.py
    python3 tests/test_live.py Engine                                 needs what test_rasta.py needs
"""
import sys, time, unittest, uuid
from test_carpool import DOCS, call, commit, enc, find, make


def put(path, o): w = make(path, o); del w["currentDocument"]; return w
def add(path, **o): return {"update": {"name": f"{DOCS}/{path}", "fields": {}}, "updateMask": {"fieldPaths": []}, "updateTransforms": [{"fieldPath": k, "increment": enc(v)} for k, v in o.items()]}


class Rules(unittest.TestCase):
    def setUp(self): self.a, self.b, self.boss = (n + uuid.uuid4().hex[:8] for n in ("a", "b", "boss")); self.now = int(time.time() * 1000)
    def ok(self, r): self.assertIsInstance(r, (dict, list), r)
    def no(self, r): self.assertEqual(r, 403)
    def dot(self, uid=None, to=None, **o): return commit(uid or self.a, put("live/" + (to or uid or self.a), {**dict(at=self.now, p=[33.6, 73.0], v=40, h=90, m="drive"), **o}))
    def speeds(self, uid=None, to=None, **o): return commit(uid or self.a, put("speeds/" + (to or uid or self.a), {**dict(at=self.now, cells=["t|" + self.a], roads="12:150:60"), **o}))

    def test_dots_are_for_the_owner_only(self):
        self.ok(self.dot()); self.no(self.dot(to=self.b)); self.no(self.dot(uid=self.b, name="Ali")); self.no(self.dot(uid=self.b, at=self.now - 10 ** 7)); self.no(self.dot(uid=self.b, v=900)); self.no(self.dot(uid=self.b, m="x" * 40))
        self.no(self.dot(at=self.now + 1000)); self.ok(self.dot(at=self.now + 20000))                    # not more often than every 15 s
        for who in (self.b, self.a, self.boss, None): self.no(call(who, "/live/" + self.a)); self.no(find(who, "live", "at", "GREATER_THAN", 0))
        self.no(commit(self.boss, put("owners/" + self.boss, dict(x=1))))                                # nobody makes himself the owner
        self.ok(call_admin(put("owners/" + self.boss, dict(x=1))))
        self.ok(find(self.boss, "live", "at", "GREATER_THAN", 0)); self.no(call(self.a, "/owners/" + self.boss)); self.ok(call(self.boss, "/owners/" + self.boss))
        self.no(commit(self.b, {"delete": f"{DOCS}/live/{self.a}"})); self.ok(commit(self.a, {"delete": f"{DOCS}/live/{self.a}"}))

    def test_speeds(self):
        self.ok(self.speeds()); self.no(self.speeds(to=self.b)); self.no(self.speeds(at=self.now + 30000)); self.ok(self.speeds(at=self.now + 61000)); self.no(self.speeds(uid=self.b, roads="x" * 9000)); self.no(self.speeds(uid=self.b, p=[1.0, 2.0]))
        self.assertTrue(find(self.b, "speeds", "cells", "ARRAY_CONTAINS_ANY", ["t|" + self.a])[0].get("document")); self.no(find(self.b, "speeds", "cells", "ARRAY_CONTAINS_ANY", ["t|" + self.a], 500)); self.no(find(None, "speeds", "at", "GREATER_THAN", 0))
        self.no(commit(self.b, {"delete": f"{DOCS}/speeds/{self.a}"}))

    def test_owner_by_google_account(self):
        m = uuid.uuid4().hex[:8] + "@example.com"; self.ok(self.dot()); boss = self.boss + "=" + m
        self.no(find(boss, "live", "at", "GREATER_THAN", 0)); self.ok(call_admin(put("owners/" + m, dict(x=1))) ); self.ok(call(boss, "/owners/" + m)); self.ok(find(boss, "live", "at", "GREATER_THAN", 0))
        fake = "fake" + m; call_admin(put("owners/" + fake, dict(x=1))); self.no(find(self.b + "=" + fake, "live", "at", "GREATER_THAN", 0)); self.no(call(self.b, "/owners/" + m))      # an address nobody has confirmed

    def test_usual_speeds_add_up(self):
        d = "usual/" + uuid.uuid4().hex
        self.ok(commit(self.a, add(d, g12=10 ** 9 + 150))); self.ok(commit(self.b, add(d, g12=10 ** 9 + 250, g13=10 ** 9 + 100)))
        self.assertEqual({k: int(v["integerValue"]) for k, v in call(self.b, "/" + d)["fields"].items()}, dict(g12=2 * 10 ** 9 + 400, g13=10 ** 9 + 100))
        self.no(commit(self.a, put(d, dict(g12=1)))); self.no(commit(self.a, {"delete": f"{DOCS}/{d}"})); self.no(commit(None, add(d, g12=1))); self.no(commit(self.a, add(d, **{f"g{i}": 1 for i in range(100, 200)})))


def call_admin(w):
    """As the console does it: past the rules."""
    import json, urllib.request
    from test_carpool import HOST
    q = urllib.request.Request(f"http://{HOST}/v1/{DOCS}:commit", json.dumps({"writes": [w]}).encode(), {"Content-Type": "application/json", "Authorization": "Bearer owner"})
    return json.load(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(q, timeout=20))


class Engine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global np, T, S
        import numpy as np, test_rasta as T
        S = T.S; cls.E = T.E

    def setUp(self): self.st = S.WORLD.state(); self.clear()
    def tearDown(self): self.clear()
    def clear(self):
        for d in (self.st.others, self.st.usual, self.st.hist, self.st.now, self.st.incidents): d.clear()
        self.st.version += 1

    def factor(self, ctx=None, **k): return S.ENG.live.factor(ctx or T.Context(), **k)

    def test_other_phones_change_traffic(self):
        e = int(np.nonzero(S.ENG.E["cls"] == 2)[0][100]); g = int(S.ENG.gid[e])
        one = self.st.share([f"{g}:300:0"], {}); self.assertEqual(one["roads"], 1); a = float(self.factor()[e])
        self.st.share([f"{g}:300:0", f"{g}:320:10", f"{g}:280:20"], {}); b = float(self.factor()[e]); self.assertTrue(1.3 < a < 2 < b < 3.1, (a, b))
        self.st.share([f"{g}:300:0", f"{g}:320:10", f"{g}:20:0"], {}); self.assertGreater(float(self.factor()[e]), 2.5)      # one wrong phone among three
        self.st.others[g] = (3.0, time.time() - 3600, 3); self.st.version += 1; self.assertAlmostEqual(float(self.factor()[e]), 1, 2)      # an hour old: gone
        self.assertEqual(self.st.share(["999999999999:300:0;-5:100:0"], {})["roads"], 0)

    def test_route_goes_around_a_shared_jam(self):
        q = f"route?o={T.F10[0]},{T.F10[1]}&d={T.SADDAR[0]},{T.SADDAR[1]}&alt=0&book=0"; r = T.api(q)
        gids = T.api("probe", {"trace": [[p[0], p[1], time.time() + 3 * i] for i, p in enumerate(r["coords"])]})["share"]; self.clear(); gids = [x[0] for x in gids[len(gids) // 4:len(gids) // 2]]; self.assertTrue(gids)
        text = ";".join(f"{g}:700:5" for g in gids); T.api("share", {"speeds": [text] * 3, "usual": {}}); after = T.api(q); self.assertNotEqual(after["coords"], r["coords"]); self.assertGreater(after["eta_s"], r["eta_s"])

    def test_prediction_from_everybodys_history(self):
        """A made-up city with a rush hour the model does not know: 25 drives on some roads must bring all its main roads closer to the truth."""
        import datetime as dt
        E, rng = S.ENG, np.random.default_rng(5); near = (abs(E.mid[:, 0] - 33.65) < .05) & (abs(E.mid[:, 1] - 73.05) < .05); main = np.nonzero(near & (E.E["cls"] <= 3))[0]
        ctx = T.Context(dt.datetime(2026, 12, 21, 17, 30, tzinfo=T.PKT), 0, 20000); how = 17; truth = np.clip(rng.normal(1.8, .25, len(main)), 1, 3); seen = rng.random(len(main)) < .3
        self.assertAlmostEqual(float(abs(self.factor(ctx)[main] - 1).max()), 0, 5); before = float(abs(1 - truth).mean()); drives = {}
        for i in np.nonzero(seen)[0]: n = int(rng.integers(1, 25)); drives[str(int(E.gid[main[i]]))] = n * 10 ** 9 + int(sum(100 * truth[i] * rng.normal(1, .15, n)))
        self.st.share([], {str(how): drives}); f = self.factor(ctx)[main]; known, unknown = float(abs(f - truth)[seen].mean()), float(abs(f - truth)[~seen].mean())
        print(f"\nmean error of the travel time: {before:.2f} without, {known:.2f} on roads driven, {unknown:.2f} on the others"); self.assertLess(known, before * .35); self.assertLess(unknown, before * .6)
        tue = T.Context(dt.datetime(2026, 12, 22, 17, 30, tzinfo=T.PKT), 0, 20000); sun = T.Context(dt.datetime(2026, 12, 20, 17, 30, tzinfo=T.PKT), 0, 20000)
        self.assertGreater(float(self.factor(tue)[main].mean()), 1.3); self.assertAlmostEqual(float(self.factor(sun)[main].mean()), 1, 2)      # like Monday; not like Sunday
        import live; again = live.State(S.WORLD); self.assertEqual(len(again.usual[how]), len(drives))      # still there after a restart, without internet


if __name__ == "__main__": unittest.main(warnings="ignore")
