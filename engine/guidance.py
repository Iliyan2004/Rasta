"""Turn-by-turn instructions from a path on the road graph.

An instruction is given where a driver has to decide something: a turn, a fork, a roundabout exit, a U-turn, or a change of
road name. Bends of the road you are already on say nothing. A turn between two unnamed streets is still a turn (a third of
the streets here have no name in OSM). Turning across a dual carriageway passes two or three graph nodes within a few metres:
those are merged into the one turn, or the one U-turn, that the driver makes.
"""
MERGE_M = 35.0      # turns this close together are one manoeuvre
SAY = {"right": "Turn right", "left": "Turn left", "uturn": "Make a U-turn", "slight_right": "Keep right", "slight_left": "Keep left"}
VERB = dict(SAY, uturn="U-turn")


def _kind(a):
    return "uturn" if abs(a) >= 150 else ("right" if a > 0 else "left") if abs(a) >= 38 else "slight_right" if a > 0 else "slight_left"


def build_steps(eng, path, ti, cum_m, cum_t, start, fam):
    """[{kind, text, road, at, d (m from start), t (s from start), edge_index, speed_limit, exit?}]"""
    E, names, usable = eng.E, eng.names, eng.usable[fam]
    step = lambda k, kind, road, **x: dict({"kind": kind, "road": road, "edge_index": k, "at": eng.geom[path[k]][0] if k else start,
                                            "d": float(cum_m[k]), "t": float(cum_t[k]), "speed_limit": int(E["limit"][path[k]])}, **x)
    raw = [step(0, "start", names[path[0]], turn=0.0)]
    last = names[path[0]]; i = 1
    while i < len(path):
        e, f, j = path[i - 1], path[i], ti[i - 1]; a, nm = float(eng.tang[j]), names[f]
        if E["roundabout"][f] and not E["roundabout"][e]:                     # roundabout: count the exits to ours
            k, n = i, 0
            while k < len(path) and E["roundabout"][path[k]]:
                n += any(not E["roundabout"][o] and usable[o] for o in eng.out_edges.get(int(E["v"][path[k]]), ())); k += 1
            if k < len(path):
                raw.append(step(i, "roundabout", names[path[k]], exit=max(1, n), turn=0.0)); last = names[path[k]] or last
            i = k + 1; continue
        outs = [(abs(float(eng.tang[q])), int(eng.tt[q])) for q in range(eng.indptr_base[e], eng.indptr_base[e + 1])
                if usable[eng.tt[q]] and eng.tt[q] != f and not eng.tu[q] and (fam == "foot" or not E["foot_only"][eng.tt[q]])]
        straighter = any(x < abs(a) - 5 for x, _ in outs)
        if eng.tu[j]: raw.append(step(i, "uturn", nm, turn=180.0))
        elif abs(a) >= 38 and outs and (straighter or not (nm and nm == names[e])): raw.append(step(i, _kind(a), nm, turn=a))
        elif abs(a) >= 38 and nm and nm != last: raw.append(step(i, _kind(a), nm, turn=a))
        elif any(x < 38 and E["cls"][o] <= E["cls"][f] + 1 for x, o in outs) and abs(a) >= 8 and straighter and E["cls"][e] <= 4:
            raw.append(step(i, _kind(a), nm, turn=a))                         # a fork: the other branch goes straighter on
        elif nm and nm != last: raw.append(step(i, "straight", nm, turn=0.0))
        if nm: last = nm
        i += 1
    out = []
    for s in raw:
        p = out[-1] if out else None
        near = p is not None and s["d"] - p.get("d_end", p["d"]) <= MERGE_M and p["kind"] not in ("start", "roundabout")
        if near and s["kind"] == "straight" and p["kind"] != "straight":      # "turn right" + 10 m later the name starts
            p["road"] = s["road"] or p["road"]; continue
        if near and s["turn"] * p["turn"] > 0 and s["kind"] != "roundabout":  # same direction twice: one wide turn or U-turn
            p["turn"] += s["turn"]; p["kind"] = _kind(p["turn"]); p["road"] = s["road"] or p["road"]; p["d_end"] = s["d"]; continue
        out.append(s)
    for s in out:
        s.pop("turn"); s.pop("d_end", None); k, r = s["kind"], s["road"]
        s["text"] = (f"Head out on {r}" if r else "Head out") if k == "start" else (f"Continue onto {r}" if k == "straight" else
                     f"At the roundabout, take exit {s['exit']}" + (f" onto {r}" if r else "") if k == "roundabout" else
                     f"{VERB[k]} onto {r}" if r else SAY[k])
    return out
