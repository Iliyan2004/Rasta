"""Live traffic layer: GPS probe map-matching (HMM/Viterbi), live speeds, learned historical speed
profiles (hour-of-week x edge) and automatic incident detection.

Calibration idea: the cost model's hand-set parameters (signal waits, background congestion, checkpoint
delays ...) are only priors. Every matched probe gives observed/predicted travel time for an edge at an
hour-of-week; the multiplicative correction is learned per (edge, hour-of-week) and applied on top of the
model, so wrong priors are corrected wherever data exists.
"""
import json, math, os, threading, time
import numpy as np

from paths import D


class State:
    """What is known about traffic, by fixed road number, so it outlives any window."""
    def __init__(self, world):
        self.world, self.path, self.lock, self.version = world, os.path.join(D, "speed_history.json"), threading.RLock(), 0
        self.hist, self.now, self.incidents = {}, {}, {}      # hour of the week -> {road: [mean measured / model time, count]};  road -> (ratio, when, count);  road -> report
        try:
            with open(self.path) as fh: saved = json.load(fh)
        except (OSError, ValueError): saved = {}
        if saved:
            at = world.find_keys({k for d in saved.values() for k in d})
            self.hist = {int(h): {at[k]: v for k, v in d.items() if k in at} for h, d in saved.items()}

    def save(self):
        with self.lock: out = {str(h): {self.world.osm_key(g): v for g, v in d.items()} for h, d in self.hist.items()}
        with open(self.path + ".tmp", "w") as fh: json.dump(out, fh)
        os.replace(self.path + ".tmp", self.path)


class LiveTraffic:
    HOW = 168          # hours of week
    LIVE_TTL = 20 * 60  # live observation lifetime (s)
    TRAFFIC = {"car_petrol", "car_diesel", "car_cng", "car_hybrid", "car_ev", "motorcycle", "rickshaw", "truck"}

    def __init__(self, eng, state):
        self.eng, self.state, self.lock = eng, state, state.lock; m = eng.m
        self.live_ratio, self.live_t, self.live_n = np.ones(m, dtype=np.float32), np.full(m, -1e12), np.zeros(m, dtype=np.uint16)
        if state.now:                                                # what was measured on the last window still counts
            g = np.array(list(state.now)); e = eng.local(g); ok = e >= 0; v = np.array([state.now[x] for x in g[ok].tolist()]).reshape(-1, 3)
            self.live_ratio[e[ok]], self.live_t[e[ok]], self.live_n[e[ok]] = v[:, 0], v[:, 1], v[:, 2]
        self._hist = {}

    version = property(lambda s: s.state.version, lambda s, v: setattr(s.state, "version", v))

    @property
    def incidents(self):
        """Reports and jams in this window: {road: report}."""
        with self.lock: g = list(self.state.incidents.items())
        return {int(e): v for e, (_, v) in zip(self.eng.local([k for k, _ in g]).tolist(), g) if e >= 0} if g else {}

    def next_roads(self, e): return self.eng.tt[self.eng.indptr_base[e]:self.eng.indptr_base[e + 1]].tolist()

    # ------------------------------------------------------------------ correction factor used by the cost model
    def factor(self, ctx, idx=None, ahead=0.0):
        """Observed / model time per edge. Live readings count for the next minutes and fade into this hour's history for
        roads reached later (or for a trip planned for another time)."""
        idx = slice(None) if idx is None else idx
        at = ctx.when.timestamp() + ahead; how = int(ctx.wd * 24 + (ctx.sec + ahead) // 3600) % self.HOW
        # shrink historical ratio toward 1 by evidence count (empirical Bayes, prior strength 5)
        if self._hist.get("for") != (how, self.version):
            h = np.ones(self.eng.m, dtype=np.float32); d = self.state.hist.get(how)
            if d:
                with self.lock: g, v = np.array(list(d)), np.array(list(d.values()), float)
                e = self.eng.local(g); ok = e >= 0; h[e[ok]] = ((v[:, 0] * v[:, 1] + 5.0) / (v[:, 1] + 5.0))[ok]
            self._hist = {"for": (how, self.version), "all": h}
        hist = self._hist["all"][idx]
        gap = max(0.0, at - time.time())
        if gap > 3 * 3600 or at < time.time() - 3600: return hist
        w = np.clip(1 - (time.time() - self.live_t[idx]) / self.LIVE_TTL, 0, 1) * np.minimum(self.live_n[idx], 5) / 5.0 * math.exp(-gap / 1800)
        return ((1 - w) * hist + w * self.live_ratio[idx]).astype(np.float32)

    def closures(self):
        now = time.time()
        with self.lock:
            for g in [g for g, inc in self.state.incidents.items() if now - inc["since"] > 45 * 60]:
                del self.state.incidents[g]; self.version += 1
            return [e for e, inc in self.incidents.items() if inc.get("closed")]

    # ------------------------------------------------------------------ map matching (HMM / Viterbi)
    def candidates(self, lat, lon, radius=50):
        ok = self.eng.usable["car"] | self.eng.usable["mc"] if not hasattr(self, "_ok") else self._ok; self._ok = ok
        return [(e, d, 0, f) for d, e, f in self.eng.near_edges(lat, lon, ok, k=24, reach=radius + 15.0) if d <= radius][:8]

    def match(self, trace, sigma=12.0):
        """trace: list of (lat, lon, unix_time). Returns list of (point_index, edge, offset_m)."""
        layers = []
        for p in trace:
            c = self.candidates(p[0], p[1])
            if c: layers.append((p, c))
        if len(layers) < 2:
            return []
        eng = self.eng
        nxt = {}
        def after(e):
            if e not in nxt: nxt[e] = set(self.next_roads(e))
            return nxt[e]
        # Viterbi
        V = [{c[0]: -0.5 * (c[1] / sigma) ** 2 for c in layers[0][1]}]
        back = [{}]
        for (p, cands), (pp, _) in zip(layers[1:], layers[:-1]):
            cur, bk = {}, {}
            for e, dist, seg_i, frac in cands:
                emis = -0.5 * (dist / sigma) ** 2
                best, arg = -1e18, None
                for pe, sc in V[-1].items():
                    if pe == e: tr = 0.0
                    elif e in after(pe): tr = -0.5
                    elif any(e in after(x) for x in after(pe)): tr = -2.0
                    else: tr = -8.0
                    if pe != e and eng.E["v"][pe] == eng.E["u"][e] and eng.E["u"][pe] == eng.E["v"][e]:
                        tr -= 4.0  # discourage spurious U-turns
                    if sc + tr > best: best, arg = sc + tr, pe
                cur[e] = best + emis; bk[e] = arg
            V.append(cur); back.append(bk)
        e = max(V[-1], key=V[-1].get)
        path = [e]
        for k in range(len(V) - 1, 0, -1):
            e = back[k][e]; path.append(e)
        path.reverse()
        return [(layers[i][0], path[i]) for i in range(len(path))]

    # ------------------------------------------------------------------ ingestion
    def ingest(self, trace, ctx, veh="car_petrol"):
        """Map-match a GPS trace, derive per-edge observed traversal speeds, update live + historical tables."""
        matched = self.match(trace)
        if not matched or veh not in self.TRAFFIC:       # walkers and cyclists say nothing about traffic
            return {"matched": len(matched)}
        eng = self.eng
        # predicted model time WITHOUT existing correction (so learning is not self-referential)
        used = np.unique([e for _, e in matched])
        t_model = dict(zip(used.tolist(), (eng.edge_cost(ctx, veh, None, idx=used)[0] / self.factor(ctx, used)).tolist()))
        # group consecutive points by edge
        runs, cur = [], None
        for p, e in matched:
            if cur and cur[0] == e: cur[1].append(p)
            else:
                cur = (e, [p]); runs.append(cur)
        how = ctx.wd * 24 + ctx.when.hour
        obs = []
        with self.lock:
            for e, pts in runs:
                if len(pts) < 2: continue
                dist = sum(math.hypot((a[0] - b[0]) * 111195, (a[1] - b[1]) * 111195 * math.cos(math.radians(a[0]))) for a, b in zip(pts, pts[1:]))
                dtm = pts[-1][2] - pts[0][2]
                if dist < 30 or dtm <= 0 or dist / dtm > 45: continue      # faster than 160 km/h: a GPS jump or a replay
                v_obs = dist / dtm
                v_mod = eng.E["length"][e] / max(t_model[e], 0.1)
                ratio = float(np.clip(v_mod / max(v_obs, 0.3), 0.2, 8.0))   # observed time / model time
                # live EWMA
                a = 0.4
                self.live_ratio[e] = ratio if time.time() - self.live_t[e] > self.LIVE_TTL else (1 - a) * self.live_ratio[e] + a * ratio
                self.live_t[e] = time.time(); self.live_n[e] = min(self.live_n[e] + 1, 1000); self.keep(e)
                # historical running mean
                h = self.state.hist.setdefault(how, {}).setdefault(int(eng.gid[e]), [1.0, 0])
                h[0] = (h[0] * h[1] + ratio) / (h[1] + 1); h[1] = min(h[1] + 1, 60000)
                obs.append((int(e), ratio))
                self._incident_check(e, ratio)
            if obs: self.version += 1
        return {"matched": len(matched), "edges_observed": len(obs), "observations": obs[:50]}

    def _incident_check(self, e, ratio):
        """Edge running >= 4x slower than expected with repeated evidence -> incident. Near-standstill on a
        major road confirmed by several probes -> treated as closed (protest/container/VIP block)."""
        if ratio < 4.0:
            inc = self.state.incidents.get(int(self.eng.gid[e]))
            if inc and ratio < 1.8: del self.state.incidents[int(self.eng.gid[e])]
            return
        inc = self.state.incidents.setdefault(int(self.eng.gid[e]), {"since": time.time(), "ratio": ratio, "reports": 0, "closed": False})
        inc["reports"] += 1; inc["ratio"] = ratio
        if inc["reports"] >= 3 and ratio >= 7.0:
            inc["closed"] = True

    def report(self, e, kind):
        """User report: accident / closure / police / flooding / construction."""
        self.version += 1
        inc = self.state.incidents.setdefault(int(self.eng.gid[e]), {"since": time.time(), "ratio": 1.0, "reports": 0, "closed": False})
        inc["reports"] += 1; inc["kind"] = kind
        if kind in ("closure", "flooding"): inc["closed"] = True        # you saw it yourself: routes avoid it (45 minutes)
        if kind in ("accident", "construction"):
            self.live_ratio[e] = max(self.live_ratio[e], 2.5); self.live_t[e] = time.time(); self.live_n[e] = 5; self.keep(e)
        return inc

    def keep(self, e): self.state.now[int(self.eng.gid[e])] = (float(self.live_ratio[e]), float(self.live_t[e]), int(self.live_n[e]))
