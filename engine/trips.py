"""Learns from finished trips (data/trip_log.jsonl): how far off the arrival times are, and corrections to the travel-time model.

With a few trips only one overall factor is fitted, pulled towards "no change". From 50 trips on, the waits at signals, speed
breakers and U-turns are fitted too:  actual = s * predicted + a * signals + b * breakers + c * U-turns.
Speeds per road and hour are learned separately, from the GPS track (live.py).
"""
import json, os
import numpy as np
from paths import D

LOG, OUT = os.path.join(D, "trip_log.jsonl"), os.path.join(D, "calibration.json")
FEW, MANY = 5, 50


def features(route, ctx):
    f = route["features"]
    return [route["eta_s"], f["km"], f["signals"], f["bumps"], f["uturns"], ctx.when.hour + ctx.when.minute / 60, ctx.wd, ctx.rain]


def log_trip(x, actual_s, scale):
    """`scale`: the overall factor already inside this prediction."""
    with open(LOG, "a") as fh: fh.write(json.dumps({"x": [float(v) for v in x], "y": float(actual_s), "scale": scale}) + "\n")


def _trips():
    if not os.path.exists(LOG): return None
    with open(LOG) as fh: rows = [json.loads(l) for l in fh if l.strip()]
    rows = [r for r in rows if "scale" in r and r["y"] > 60 and .25 < r["y"] / max(1, r["x"][0]) < 6]      # stops on the way are not traffic
    return rows and (np.array([r["x"] for r in rows]), np.array([r["y"] for r in rows]), np.array([r["scale"] for r in rows]))


def accuracy():
    t = _trips()
    if not t: return {"trips": 0}
    err = (t[0][:, 0] - t[1]) / t[1]
    return {"trips": len(err), "average_error_pct": float(np.abs(err).mean() * 100), "bias_pct": float(err.mean() * 100),
            "within_20pct": float((np.abs(err) < .2).mean() * 100)}


def _bounded_fit(A, y, lo, hi, rounds=20000):
    """Least squares with limits on each coefficient (coordinate descent on the normal equations)."""
    G, b = A.T @ A, A.T @ y; x = np.clip(np.zeros(len(lo)), lo, hi)
    for _ in range(rounds):
        old = x.copy()
        for i in range(len(x)):
            if G[i, i] > 0: x[i] = np.clip(x[i] + (b[i] - G[i] @ x) / G[i, i], lo[i], hi[i])
        if np.abs(x - old).max() < 1e-6: break
    return x


def calibrate():
    """Fits the corrections and saves them; None until there are enough trips."""
    t = _trips()
    if not t or len(t[1]) < FEW: return None
    X, y, scale = t; base = X[:, 0] / scale
    if len(y) < MANY:
        w = len(y) / (len(y) + 10.0); cal = {"time_scale": float(np.clip(1 + w * (np.median(y / base) - 1), .6, 1.7))}
    else:
        s, a, b, c = _bounded_fit(np.c_[base, X[:, 2], X[:, 3], X[:, 4]], y, np.array([.5, -20, -4, -15]), np.array([2.0, 60, 15, 90]))
        cal = {"time_scale": float(s), "signal_extra_s": float(a), "bump_extra_s": float(b), "uturn_extra_s": float(c)}
    cal["trips"] = len(y)
    with open(OUT, "w") as fh: json.dump(cal, fh, indent=1)
    return cal
