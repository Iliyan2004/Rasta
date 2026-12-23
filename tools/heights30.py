"""Ground heights from SRTM (30 m), one 1-degree tile at a time: source/srtm/N33E073.hgt.gz (see fetch_data.py)."""
import gzip, os
from functools import lru_cache
import numpy as np
from scipy.ndimage import gaussian_filter, map_coordinates

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "source", "srtm")


@lru_cache(maxsize=2)
def tile(la, lo):
    """(heights, heights of the wider surroundings), row 0 = north. Lightly smoothed (45 m): the raw surface model includes
    roofs and trees, which would add phantom climbs to every flat city street."""
    p = os.path.join(DIR, f"N{la:02d}E{lo:03d}.hgt.gz")
    if not os.path.exists(p): return None
    with gzip.open(p) as fh: a = np.frombuffer(fh.read(), ">i2").astype(np.float32)
    n = int(round(len(a) ** .5)); a = a.reshape(n, n); bad = a < -200
    if bad.any(): a = np.where(bad, np.median(a[~bad]) if (~bad).any() else 0, a)
    e = gaussian_filter(a, 1.5); return e, gaussian_filter(e, 10)


def at(lat, lon, wide=False):
    lat, lon = np.asarray(lat, float), np.asarray(lon, float); out = np.zeros(len(lat), np.float32)
    key = np.floor(lat).astype(int) * 1000 + np.floor(lon).astype(int); o = np.argsort(key, kind="stable"); ks = key[o]
    b = np.r_[0, np.nonzero(np.diff(ks))[0] + 1, len(ks)]
    for i, j in zip(b, b[1:]):
        if i == j: continue
        la, lo = divmod(int(ks[i]), 1000); t = tile(la, lo)
        if t is None: continue
        q = o[i:j]; n = t[0].shape[0] - 1
        out[q] = map_coordinates(t[1 if wide else 0], [(la + 1 - lat[q]) * n, (lon[q] - lo) * n], order=1, mode="nearest")
    return out
