"""Multimodal public transport: walk/bike access -> Metro / e-feeder buses -> walk egress.

Frequency-based model (headway-based waiting = headway/2), solved with Dijkstra on a stop-level graph.
Ride times between consecutive stops come from the road engine (BRT lines use a dedicated-lane speed,
feeder buses use congested bus times). Station positions live in data/transit_lines.json, editable:
stations marked "approx": true are best-known approximate locations and should be verified on the ground.
Upgrade path: once a real GTFS timetable exists, replace with RAPTOR/ULTRA (see METHODOLOGY.md).
"""
import heapq, math
import numpy as np


def apart(a, b):
    """Metres between two stations."""
    return math.hypot((a["lat"] - b["lat"]) * 111195, (a["lon"] - b["lon"]) * 111195 * math.cos(math.radians(a["lat"])))


# kg of CO2 for a passenger-kilometre in a bus: US EPA, 0.054 kg a mile. Pakistan has no figure of its own; its fuller buses should do better.
BUS_CO2 = 0.034


class Transit:
    def __init__(self, eng, lines):
        self.eng = eng
        self.lines = lines
        self._ride_cache = {}

    def ride_time(self, line, i, ctx):
        key = (line, i, ctx.when.hour)
        if key not in self._ride_cache:
            L = self.lines[line]; a, b = L["stations"][i], L["stations"][i + 1]
            r = self.eng.route((a["lat"], a["lon"]), (b["lat"], b["lon"]), "bus", None, ctx)
            if r is None:   # e.g. BRT busway missing from the bus network -> trace the parallel road
                r = self.eng.route((a["lat"], a["lon"]), (b["lat"], b["lon"]), "car_petrol", None, ctx)
            if r is None:
                d = apart(a, b) * 1.3
                t, coords = d / (20 / 3.6), [(a["lat"], a["lon"]), (b["lat"], b["lon"])]
            else:
                t, coords = r["eta_s"], r["coords"]       # geometry follows the real road corridor
                if L.get("brt_kmh"):  # dedicated lane: not affected by traffic
                    t = r["km"] * 1000 / (L["brt_kmh"] / 3.6)
            self._ride_cache[key] = (t + 25.0, coords)   # + dwell
        return self._ride_cache[key]

    def near(self, lat, lon, r=.35):
        """The lines of the city around a point."""
        return {ln: L for ln, L in self.lines.items() if any(abs(s["lat"] - lat) < r and abs(s["lon"] - lon) < r for s in L["stations"])}

    def shapes(self, ctx, lines):
        """Road-snapped polyline per line (for the map layer)."""
        out = {}
        for ln, L in lines.items():
            pts = []
            for i in range(len(L["stations"]) - 1):
                seg = self.ride_time(ln, i, ctx)[1]
                pts += [list(map(float, c)) for c in (seg[1:] if pts else seg)]
            out[ln] = pts
        return out

    def plan(self, o, d, ctx, access="walk", max_access_s=2400):
        eng = self.eng
        acc = eng.one_to_many(o, access, ctx, limit=max_access_s)
        egr = eng.one_to_many(d, "walk", ctx, limit=max_access_s)   # walking is symmetric
        walk_direct = eng.route(o, d, "walk", None, ctx)
        # stop-level graph nodes: (line, idx)
        dist, prev = {}, {}
        now = ctx.sec / 3600; running = {ln for ln, L in self.near(*o).items() if L.get("hours", [0, 24])[0] <= now <= L.get("hours", [0, 24])[1]}
        pq = []
        for ln in running:
            L = self.lines[ln]
            wait = L["headway_min"] * 60 / 2
            for i, s in enumerate(L["stations"]):
                ta = acc.at(s["lat"], s["lon"])
                if np.isfinite(ta):
                    c = ta + 0.3 * max(0.0, ta - 600) + wait
                    if c < dist.get((ln, i), 1e18):
                        dist[(ln, i)] = c; prev[(ln, i)] = ("access", ta, wait)
                        heapq.heappush(pq, (c, ln, i))
        # transfers: stations within 400 m on other lines
        allst = [(ln, i, s) for ln, L in self.lines.items() if ln in running for i, s in enumerate(L["stations"])]
        best_total, best_end = (walk_direct["eta_s"] if walk_direct else 1e18), None
        while pq:
            c, ln, i = heapq.heappop(pq)
            if c > dist.get((ln, i), 1e18): continue
            s = self.lines[ln]["stations"][i]
            te = egr.at(s["lat"], s["lon"])
            if np.isfinite(te) and c + te < best_total:
                best_total, best_end = c + te, (ln, i, te)
            nxt = []
            if i + 1 < len(self.lines[ln]["stations"]):
                nxt.append(((ln, i + 1), self.ride_time(ln, i, ctx)[0], "ride"))
            if i > 0:  # lines run both directions
                nxt.append(((ln, i - 1), self.ride_time(ln, i - 1, ctx)[0], "ride"))
            for ln2, j, s2 in allst:
                if ln2 == ln: continue
                dd = apart(s, s2)
                if dd < 400:
                    nxt.append(((ln2, j), dd * 1.3 / 1.2 + self.lines[ln2]["headway_min"] * 30, "transfer"))
            for node, w, kind in nxt:
                if c + w < dist.get(node, 1e18):
                    dist[node] = c + w; prev[node] = (kind, (ln, i), w)
                    heapq.heappush(pq, (c + w, node[0], node[1]))
        if best_end is None:
            return {"mode": "walk", "eta_s": walk_direct["eta_s"] if walk_direct else None,
                    "legs": [{"type": "walk", "s": walk_direct["eta_s"] if walk_direct else None}],
                    "coords": walk_direct["coords"] if walk_direct else [],
                    "note": None if running else "No bus or metro line runs here at this hour"}
        ln, i, te = best_end
        legs, coords, node, fare_lines = [{"type": "walk", "to": self.lines[ln]["stations"][i]["name"], "s": te}], [], (ln, i), set()
        ride_m = 0.0
        while True:
            p = prev[node]
            st = self.lines[node[0]]["stations"][node[1]]
            if p[0] == "access":
                legs.append({"type": "wait", "line": node[0], "at": st["name"], "s": p[2]})
                legs.append({"type": access, "to": st["name"], "s": p[1]})
                fare_lines.add(node[0]); break
            if p[0] == "ride":
                a, b = p[1][1], node[1]
                legs.append({"type": "ride", "line": node[0], "from": self.lines[node[0]]["stations"][a]["name"],
                             "to": st["name"], "s": p[2]})
                seg = list(self.ride_time(node[0], min(a, b), ctx)[1])
                if b < a: seg = seg[::-1]          # riding towards lower-numbered stations
                coords = seg + coords; ride_m += sum(apart(dict(lat=p[0], lon=p[1]), dict(lat=q[0], lon=q[1])) for p, q in zip(seg, seg[1:]))
            else:
                legs.append({"type": "transfer", "to": f'{node[0]} @ {st["name"]}', "s": p[2]})
                fare_lines.add(node[0])
            node = p[1]
        legs.reverse()
        # merge consecutive rides on the same line
        merged = []
        for l in legs:
            if merged and l["type"] == "ride" and merged[-1]["type"] == "ride" and merged[-1]["line"] == l["line"]:
                merged[-1]["to"] = l["to"]; merged[-1]["s"] += l["s"]; merged[-1]["stops"] = merged[-1].get("stops", 1) + 1
            else:
                merged.append(dict(l, stops=1) if l["type"] == "ride" else l)
        fare = sum(self.lines[l]["fare"] for l in fare_lines)
        return {"mode": "transit", "eta_s": best_total, "fare_pkr": fare, "co2_kg": ride_m / 1000 * BUS_CO2, "legs": merged, "coords": coords,
                "walk_only_s": walk_direct["eta_s"] if walk_direct else None,
                "note": "station positions partly approximate (data/transit_lines.json)"}
