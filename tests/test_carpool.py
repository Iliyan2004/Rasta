"""Checks of who may read and write what on the shared server.  FIRESTORE=127.0.0.1:8089 python3 tests/test_carpool.py

Needs Google's Firestore emulator (Java):  java -jar cloud-firestore-emulator.jar --host 127.0.0.1 --port 8089 --rules server/firestore.rules
"""
import base64, json, os, time, unittest, urllib.error, urllib.request, uuid
HOST, DOCS = os.environ.get("FIRESTORE", "127.0.0.1:8089"), "projects/rasta-test/databases/(default)/documents"
NOW = int(time.time() * 1000)


def token(uid, mail=None):
    p = lambda o: base64.urlsafe_b64encode(json.dumps(o).encode()).decode().rstrip("=")
    t = int(time.time())
    return f'{p(dict(alg="none", typ="JWT"))}.{p(dict(iss="https://securetoken.google.com/rasta-test", aud="rasta-test", sub=uid, user_id=uid, iat=t, exp=t + 3600, auth_time=t, firebase=dict(sign_in_provider="anonymous", identities={}), **(dict(email=mail, email_verified=not mail.startswith('fake')) if mail else {})))}.'


def call(uid, path, body=None):
    """The answer, or the refusal's number."""
    q = urllib.request.Request(f"http://{HOST}/v1/{DOCS}{path}", None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json", **({"Authorization": "Bearer " + token(*uid.split("="))} if uid else {})})
    try: return json.load(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(q, timeout=20))
    except urllib.error.HTTPError as e: return e.code


def enc(v): return {"stringValue": v} if isinstance(v, str) else {"integerValue": str(v)} if isinstance(v, int) else {"doubleValue": v} if isinstance(v, float) else {"arrayValue": {"values": [enc(x) for x in v]}}
def make(path, o): return {"update": {"name": f"{DOCS}/{path}", "fields": {k: enc(v) for k, v in o.items()}}, "currentDocument": {"exists": False}}
def change(path, **o): return {"update": {"name": f"{DOCS}/{path}", "fields": {k: enc(v) for k, v in o.items()}}, "updateMask": {"fieldPaths": list(o)}, "currentDocument": {"exists": True}}
def commit(uid, *w): return call(uid, ":commit", {"writes": list(w)})
def find(uid, col, field, op, v, limit=30):
    q = {"from": [{"collectionId": col}], "where": {"fieldFilter": {"field": {"fieldPath": field}, "op": op, "value": enc(v)}}}
    if limit: q["limit"] = limit
    return call(uid, ":runQuery", {"structuredQuery": q})


class Rules(unittest.TestCase):
    def setUp(self):
        self.offer = str(uuid.uuid4()); self.o = dict(uid="ali", name="Ali", car="Corolla", line="33.6,73.0,0;33.7,73.1,20", cells=["1|2|" + self.offer], m=15000, leave=NOW, ends=NOW + 7200000, seats=2, rate=200, detour=10)
        self.ask = f"{self.offer}_sara"; self.a = dict(offer=self.offer, driver="ali", rider="sara", state="asked", name="Sara", price=150, pick=[33.61, 73.02], drop=[33.69, 73.08], at=NOW)

    def ok(self, r): self.assertIsInstance(r, (dict, list), r)
    def no(self, r): self.assertEqual(r, 403)
    def put(self, uid="ali", **o): return commit(uid, make("offers/" + self.offer, {**self.o, **o}), make(f"offers/{self.offer}/private/contact", dict(phone="0300", plate="ABC")))
    def want(self, uid="sara", **a): return commit(uid, make("asks/" + self.ask, {**self.a, **a}), make(f"asks/{self.ask}/private/exact", dict(pick=[33.61234, 73.02345], drop=[33.69, 73.08], phone="0301")))

    def test_offers(self):
        self.no(self.put(uid="eve")); self.no(self.put(uid=None)); self.no(self.put(seats=9)); self.no(self.put(rate=-5)); self.no(self.put(name="x" * 50)); self.no(self.put(ends=NOW - 1)); self.no(self.put(extra="x")); self.ok(self.put())
        self.assertTrue(find("sara", "offers", "cells", "ARRAY_CONTAINS_ANY", self.o["cells"])[0].get("document")); self.no(find(None, "offers", "uid", "EQUAL", "ali")); self.no(find("sara", "offers", "uid", "EQUAL", "ali", 500))
        self.no(commit("sara", change("offers/" + self.offer, seats=0))); self.no(commit("ali", change("offers/" + self.offer, uid="eve"))); self.no(commit("eve", {"delete": f"{DOCS}/offers/{self.offer}"}))

    def test_nothing_private_before_a_yes(self):
        self.ok(self.put()); self.no(self.want(uid="eve")); self.no(self.want(state="yes")); self.no(self.want(driver="eve")); self.ok(self.want())
        contact, exact = f"/offers/{self.offer}/private/contact", f"/asks/{self.ask}/private/exact"
        self.no(call("sara", contact)); self.no(call("ali", exact)); self.ok(call("ali", "/asks/" + self.ask)); self.no(call("eve", "/asks/" + self.ask)); self.no(find("eve", "asks", "driver", "EQUAL", "ali"))
        self.no(commit("sara", change("asks/" + self.ask, state="yes"))); self.no(commit("ali", change("asks/" + self.ask, price=900))); self.no(commit("eve", change("asks/" + self.ask, state="no")))
        self.ok(commit("ali", change("asks/" + self.ask, state="yes"), change("offers/" + self.offer, seats=1)))
        self.ok(call("sara", contact)); self.ok(call("ali", exact)); self.no(call("eve", contact)); self.no(call("eve", exact))
        self.ok(commit("sara", change("asks/" + self.ask, state="gone"))); self.no(call("ali", exact)); self.no(call("sara", contact)); self.no(commit("ali", change("asks/" + self.ask, state="yes")))

    def test_full_car_and_clearing_up(self):
        self.ok(self.put()); self.ok(self.want()); d = lambda p: {"delete": f"{DOCS}/{p}"}
        gone = [d(f"asks/{self.ask}/private/exact"), d("asks/" + self.ask), d(f"offers/{self.offer}/private/contact"), d("offers/" + self.offer)]
        self.no(commit("sara", *gone)); self.ok(commit("ali", change("offers/" + self.offer, seats=0))); self.ask = f"{self.offer}_omar"; self.no(self.want(uid="omar", rider="omar")); self.ok(commit("ali", *gone))
        self.assertEqual(call("ali", "/offers/" + self.offer), 404)

    def test_reports_are_only_written(self):
        r = str(uuid.uuid4()); o = dict(by="sara", about="ali", ride="x", at=NOW)
        self.no(commit("eve", make("reports/" + r, o))); self.ok(commit("sara", make("reports/" + r, o))); self.no(call("sara", "/reports/" + r)); self.no(commit("sara", make("other/" + r, o)))


if __name__ == "__main__": unittest.main()
