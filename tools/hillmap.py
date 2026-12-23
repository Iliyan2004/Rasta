"""Shaded hills without internet: heights (SRTM, tools/source/srtm) for zoom 5 to 9, data/hills.bin (engine/hills.py makes the pictures)."""
import math, multiprocessing as mp, os, sys, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__)); D = os.path.join(HERE, "..", "data"); sys.path[:0] = [HERE, os.path.join(HERE, "..", "engine")]
import pack
from hills import expected, split
S, W, N, E, TOP, LOW = 23.0, 60.0, 38.0, 78.0, 9, 5


def finer(job):
    """What a picture adds to the one below it -> its columns, and the heights as the phone will see them."""
    m, h = job; r = float(np.ptp(h[::8, ::8])); step = 8 if r > 800 else 4 if r > 250 else 2          # small steps where the land is flat, so that no false edges show
    v = (h[::2] + h[1::2]) / 2; kx = np.round((v[:, ::2] - v[:, 1::2] - expected(m, 1)) / step).astype(np.int16); r = split(m, kx, step, 1)
    ky = np.round((h[::2] - h[1::2] - expected(r, 0)) / step).astype(np.int16); o = split(r, ky, step, 0); f = lambda k: (pack.planes(pack.fold(k)), k.size); return step, [(b"", 0), f(kx), f(ky)], o


NX, NY = lambda lo: (lo + 180) / 360 * 2 ** TOP * 512, lambda la: (1 - math.asinh(math.tan(math.radians(la))) / math.pi) / 2 * 2 ** TOP * 512
X0, Y0, X1, Y1 = int(NX(W)) // 512, int(NY(N)) // 512, int(NX(E - .001)) // 512 + 1, int(NY(S)) // 512 + 1


def degree(job):
    """The heights of one square degree -> its place in the big picture."""
    import heights30
    path, la0, lo0 = job; A = np.memmap(path, "<i2", "r+", shape=((Y1 - Y0) * 512, (X1 - X0) * 512)); n = 2 ** TOP * 512
    x = np.arange(math.ceil(NX(lo0) - .5), math.ceil(NX(lo0 + 1) - .5)); y = np.arange(math.ceil(NY(la0 + 1) - .5), math.ceil(NY(la0) - .5))
    lo = (x + .5) / n * 360 - 180; la = np.degrees(np.arctan(np.sinh(math.pi * (1 - 2 * (y + .5) / n)))); La, Lo = np.meshgrid(la.clip(la0, la0 + .999999), lo.clip(lo0, lo0 + .999999), indexing="ij")
    A[y[0] - Y0 * 512:y[-1] + 1 - Y0 * 512, x[0] - X0 * 512:x[-1] + 1 - X0 * 512] = np.maximum(heights30.at(La.ravel(), Lo.ravel()), 0).reshape(La.shape).round()


def build():
    t = time.time(); big = os.path.join(HERE, "source", "heights.tmp")
    A = np.memmap(big, "<i2", "w+", shape=((Y1 - Y0) * 512, (X1 - X0) * 512)); jobs = [(big, int(f[1:3]), int(f[4:7])) for f in sorted(os.listdir(os.path.join(HERE, "source", "srtm"))) if f.endswith(".gz")]
    with mp.get_context("spawn").Pool(4) as pool:
        pool.map(degree, jobs, chunksize=1); print(f"  heights: {time.time() - t:.0f} s", flush=True)
        # beyond the border there are no heights: the last known one goes on and evens out, or a wall would stand there
        from scipy.ndimage import distance_transform_edt, gaussian_filter, zoom
        known = np.zeros(A.shape, bool)
        for _, la, lo in jobs: known[max(0, math.ceil(NY(la + 1) - .5) - Y0 * 512):math.ceil(NY(la) - .5) - Y0 * 512, max(0, math.ceil(NX(lo) - .5) - X0 * 512):math.ceil(NX(lo + 1) - .5) - X0 * 512] = True
        far, (i, j) = distance_transform_edt(~known[::8, ::8], return_indices=True); wide = A[::8, ::8][i, j].astype(np.float32); soft, even = gaussian_filter(wide, 3), gaussian_filter(wide, 60)
        for y in range(0, A.shape[0], 512):
            c = slice(y // 8, y // 8 + 64); k = known[y:y + 512]; f = np.repeat(np.repeat(np.minimum(far[c] / 25, 1), 8, 0), 8, 1).astype(np.float32); up = lambda a: zoom(a[c], 8, order=1, mode="nearest", grid_mode=True)
            A[y:y + 512] = np.where(k, A[y:y + 512], up(soft) * (1 - f) + up(even) * f)
        L = {(X0 + i, Y0 + j): A[j * 512:j * 512 + 512, i * 512:i * 512 + 512] for j in range(Y1 - Y0) for i in range(X1 - X0)}; L = {k: np.array(h, np.float32) for k, h in L.items() if h.any()}
        zoom_ = {TOP: L}
        for z in range(TOP - 1, LOW - 1, -1):
            up = zoom_[z] = {}
            for (x, y), h in zoom_[z + 1].items(): up.setdefault((x // 2, y // 2), np.zeros((512, 512), np.float32))[(y % 2) * 256:(y % 2) * 256 + 256, (x % 2) * 256:(x % 2) * 256 + 256] = h.reshape(256, 2, 256, 2).mean((1, 3))
        tiles, steps, blocks = [], [], []; seen = {k: h.round() for k, h in zoom_[LOW].items()}
        for k, h in seen.items(): tiles.append((LOW, *k)); steps.append(1); blocks.append([(pack.planes(pack.fold(np.diff(h.astype(np.int16), axis=1, prepend=0).astype(np.int16))), h.size), (b"", 0), (b"", 0)])
        for z in range(LOW + 1, TOP + 1):
            keys = list(zoom_[z]); got = pool.map(finer, ((seen[x // 2, y // 2][y % 2 * 256:y % 2 * 256 + 256, x % 2 * 256:x % 2 * 256 + 256], zoom_[z][x, y]) for x, y in keys), chunksize=4); err = np.sqrt(np.mean([np.mean((o - zoom_[z][k]) ** 2) for k, (_, _, o) in zip(keys, got)]))
            seen = {k: o for k, (_, _, o) in zip(keys, got)}; tiles += [(z, *k) for k in keys]; steps += [s for s, _, _ in got]; blocks += [b for _, b, _ in got]
            print(f"  hills zoom {z}: {len(keys)} pictures, {err:.1f} m off on average, {time.time() - t:.0f} s", flush=True)
    path = os.path.join(D, "hills.bin"); pack.write(path, [("base", "<i2", False), ("dx", "<i2", False), ("dy", "<i2", False)], blocks, {"tiles": tiles, "steps": steps}); del A; os.remove(big); print(f"  hills.bin: {os.path.getsize(path) / 1e6:.0f} MB")


if __name__ == "__main__": build()
