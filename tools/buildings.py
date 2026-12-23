"""Every building of the country -> data/buildings.bin, for the 3D houses without internet.

Overture Maps joins the buildings of OpenStreetMap, Microsoft and Google. A house is stored as its place, size and direction (a turned
rectangle); a big or odd-shaped one keeps its outline. They are packed per map square of zoom 13, engine/houses.py unpacks them.
  python3 tools/buildings.py get        reads them from AWS into tools/source/buildings/ (4 GB pass through, about 15 minutes)
  python3 tools/buildings.py pack       makes data/buildings.bin
"""
import glob, lzma, math, multiprocessing as mp, os, sys, time
import numpy as np
import shapely
from fetch_data import proxy

HERE = os.path.dirname(os.path.abspath(__file__)); SRC = os.path.join(HERE, "source", "buildings"); OUT = os.path.join(HERE, "..", "data", "buildings.bin")
Z, UNIT = 15, 4096                      # positions are in steps of 1/4096 of a square of zoom 15: 26 cm
SMALL, FULL = 14.0, .80                 # m2 a hut needs to be drawn; share of its rectangle a building must fill to be drawn as one
N = 2 ** Z * UNIT


def world(lon, lat): return (lon + 180) / 360 * N, (1 - np.arcsinh(np.tan(np.radians(lat))) / math.pi) / 2 * N


def shapes(wkb, height, floors):
    """One batch of buildings -> (rows of rectangles, outlines of the odd ones)."""
    g = shapely.from_wkb(wkb); xy = shapely.get_coordinates(g); own = shapely.get_num_coordinates(g); lat = np.repeat(shapely.get_y(shapely.centroid(g)), own)
    x, y = world(xy[:, 0], xy[:, 1]); g = shapely.set_coordinates(g, np.c_[x, y]); m = 40075016.7 * np.cos(np.radians(lat[np.r_[0, np.cumsum(own)[:-1]]])) / N      # metres per step
    a = shapely.area(g) * m * m; ok = np.nonzero(a >= SMALL)[0]; g, a, m = g[ok], a[ok], m[ok]
    h = np.where(np.isfinite(height), height, np.where(np.isfinite(floors), floors * 3.1 + .5, 0))[ok].clip(0, 250).round().astype(np.uint8)
    r = shapely.oriented_envelope(g); c = shapely.get_coordinates(r)
    if len(c) != 5 * len(g): keep = shapely.get_num_coordinates(r) == 5; g, a, m, h, r = g[keep], a[keep], m[keep], h[keep], r[keep]; c = shapely.get_coordinates(r)
    c = c.reshape(-1, 5, 2); u, v = c[:, 1] - c[:, 0], c[:, 2] - c[:, 1]; lu, lv = np.hypot(*u.T), np.hypot(*v.T); mid = c[:, :4].mean(1)
    q = np.degrees(np.arctan2(u[:, 1], u[:, 0])) % 180; turn = q >= 90; lu, lv = np.where(turn, lv, lu), np.where(turn, lu, lv); q = np.round(q % 90).astype(int)
    lu, lv = np.where(q == 90, lv, lu), np.where(q == 90, lu, lv); q %= 90
    fill = shapely.area(g) / np.maximum(lu * lv, 1); odd = ((a > 160) & (fill < FULL)) | (np.maximum(lu, lv) > 510)
    k = np.sqrt(fill.clip(.5, 1)); box = np.c_[mid[:, 0], mid[:, 1], (lu * k / 2).round().clip(1, 255), (lv * k / 2).round().clip(1, 255), q, h].astype(np.int64)[~odd]     # the same floor area, never bigger than the house
    p = shapely.simplify(g[odd], 1.2 / m[odd], preserve_topology=False); parts, own = shapely.get_parts(p, return_index=True); ring = shapely.get_exterior_ring(parts); n = shapely.get_num_coordinates(ring) - 1
    good = (n >= 3) & (n < 120) & ~shapely.is_empty(parts); ring, n, own = ring[good], n[good], own[good]; pts = np.round(shapely.get_coordinates(ring)).astype(np.int64)
    last = np.cumsum(n + 1) - 1; pts = np.delete(pts, last, 0)
    return box.astype(np.int32), n.astype(np.int16), h[odd][own], pts.astype(np.int32)


def part(job):
    import pyarrow.fs as fs, pyarrow.parquet as pq
    path, groups, k = job; dst = os.path.join(SRC, f"{k:04d}.npz")
    if os.path.exists(dst): return 0
    with open(os.path.join(HERE, "source", "pakistan.wkb"), "rb") as fh: land = shapely.from_wkb(fh.read())
    shapely.prepare(land); s3 = fs.S3FileSystem(region="us-west-2", anonymous=True, **proxy())
    T = pq.ParquetFile(s3.open_input_file(path), pre_buffer=True).read_row_groups(groups, columns=["geometry", "height", "num_floors", "bbox", "is_underground"]); b = T["bbox"].combine_chunks()
    at = lambda n: b.field(n).to_numpy(zero_copy_only=False); keep = np.nonzero(shapely.contains_xy(land, (at("xmin") + at("xmax")) / 2, (at("ymin") + at("ymax")) / 2))[0]
    T = T.take(keep); val = lambda n: T[n].to_numpy(zero_copy_only=False).astype(float); R = shapes(T["geometry"].to_numpy(zero_copy_only=False), val("height"), val("num_floors")) if len(keep) else None
    if R is None: R = np.zeros((0, 6), np.int32), np.zeros(0, np.int16), np.zeros(0, np.uint8), np.zeros((0, 2), np.int32)
    np.savez(dst + ".tmp.npz", box=R[0], n=R[1], h=R[2], pts=R[3]); os.replace(dst + ".tmp.npz", dst); return len(R[0]) + len(R[1])


def get():
    import pyarrow.fs as fs, pyarrow.parquet as pq
    from concurrent.futures import ThreadPoolExecutor
    s3 = fs.S3FileSystem(region="us-west-2", anonymous=True, **proxy()); base = "overturemaps-us-west-2/release"; os.makedirs(SRC, exist_ok=True); t = time.time()
    with open(os.path.join(HERE, "source", "pakistan.wkb"), "rb") as fh: land = shapely.from_wkb(fh.read())
    shapely.prepare(land); rel = max(f.base_name for f in s3.get_file_info(fs.FileSelector(base)) if f.type == fs.FileType.Directory)
    def look(p):
        md = pq.ParquetFile(s3.open_input_file(p)).metadata; ix = {md.schema.column(i).path: i for i in range(md.num_columns)}; st = lambda g, k: md.row_group(g).column(ix["bbox." + k]).statistics
        return p, [g for g in range(md.num_row_groups) if land.intersects(shapely.box(st(g, "xmin").min, st(g, "ymin").min, st(g, "xmax").max, st(g, "ymax").max))]
    with ThreadPoolExecutor(32) as ex: files = sorted(x for x in ex.map(look, [f.path for f in s3.get_file_info(fs.FileSelector(f"{base}/{rel}/theme=buildings/type=building"))]) if x[1])
    jobs = [(p, g[i:i + 6]) for p, g in files for i in range(0, len(g), 6)]; jobs = [(*j, k) for k, j in enumerate(jobs)]; tot = 0; print(f"  Overture {rel}: {len(jobs)} parts", flush=True)
    with mp.get_context("spawn").Pool(int(os.environ.get("JOBS", 6))) as pool:
        for k, n in enumerate(pool.imap_unordered(part, jobs), 1):
            tot += n
            if k % 20 == 0: print(f"  {k} of {len(jobs)}, {tot / 1e6:.1f} million buildings, {time.time() - t:.0f} s", flush=True)

CHUNK = 13; K = Z - CHUNK                # houses are packed per square of zoom 13, read per square of zoom 15
PACK = [{"id": lzma.FILTER_LZMA2, "preset": 9, "dict_size": 1 << 23, "lc": 0, "lp": 0, "pb": 0}]


def squeeze(job):
    """One square: the columns one after the other (see engine/houses.py), compressed."""
    key, B, n, h, pts = job; out = []; lo = lambda a: (a & 255).astype(np.uint8).tobytes(); hi = lambda a: (a >> 8 & 255).astype(np.uint8).tobytes()
    sub = lambda x, y: ((y // UNIT) % 2 ** K) * 2 ** K + (x // UNIT) % 2 ** K
    x, y = B[:, 0], B[:, 1]; t = sub(x, y); p = (y % UNIT // 64) * UNIT + x % UNIT; o = np.lexsort((p, t)); B, t, p = B[o], t[o], p[o]
    d = np.diff(p, prepend=0); first = np.r_[True, np.diff(t) != 0] if len(t) else np.zeros(0, bool); d[first] = p[first]
    out += [np.bincount(t, minlength=4 ** K).astype("<u4").tobytes(), lo(d), hi(d), lo(d >> 16), lo(B[:, 1] % 64), lo(B[:, 2]), lo(B[:, 3]), lo(B[:, 4]), lo(B[:, 5])]
    if len(n):
        at = np.r_[0, np.cumsum(n)]; f = pts[at[:-1]]; t = sub(f[:, 0], f[:, 1]); o = np.argsort(t, kind="stable"); i = np.repeat(at[:-1][o], n[o]) + (np.arange(len(pts)) - np.repeat(np.r_[0, np.cumsum(n[o])[:-1]], n[o]))
        n, h, f, t, pts = n[o], h[o], f[o], t[o], pts[i]; d = np.diff(pts, axis=0, prepend=pts[:1]); d[np.r_[0, np.cumsum(n)[:-1]]] = 0; d = (d << 1) ^ (d >> 31)
    else: t = np.zeros(0, int); f = d = np.zeros((0, 2), int)
    f = f % UNIT; out += [np.bincount(t, minlength=4 ** K).astype("<u4").tobytes(), lo(n), lo(h), lo(f[:, 0]), hi(f[:, 0]), lo(f[:, 1]), hi(f[:, 1]), lo(d[:, 0]), hi(d[:, 0]), lo(d[:, 1]), hi(d[:, 1])]
    return key, (len(B), len(n), len(pts)), lzma.compress(b"".join(out), format=lzma.FORMAT_RAW, filters=PACK)


def pack():
    t = time.time(); F = sorted(glob.glob(os.path.join(SRC, "[0-9]*.npz"))); D = [np.load(f) for f in F]; box = np.concatenate([d["box"] for d in D]); n = np.concatenate([d["n"] for d in D]).astype(np.int64)
    h, pts = np.concatenate([d["h"] for d in D]), np.concatenate([d["pts"] for d in D]); at = np.r_[0, np.cumsum(n)]; s = UNIT * 2 ** K; side = 2 ** CHUNK
    kb = box[:, 1] // s * side + box[:, 0] // s; ko = pts[at[:-1], 1] // s * side + pts[at[:-1], 0] // s; b, o = np.argsort(kb, kind="stable"), np.argsort(ko, kind="stable"); box, kb, ko = box[b], kb[b], ko[o]
    keys = np.union1d(kb, ko); i0, i1, j0, j1 = (np.searchsorted(k, keys, side) for k in (kb, ko) for side in ("left", "right"))
    def jobs():
        for k, a, z, c, e in zip(keys.tolist(), i0, i1, j0, j1):
            q = o[c:e]; yield k, box[a:z], n[q], h[q].astype(np.int64), pts[np.concatenate([np.arange(at[x], at[x + 1]) for x in q]) if len(q) else np.zeros(0, int)]
    head, at_, off = [], [], 0; os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with mp.get_context("fork").Pool(os.cpu_count()) as pool, open(OUT + ".tmp", "wb") as fh:
        for key, size, z in pool.imap(squeeze, jobs(), chunksize=8): head.append((key, *size)); at_.append(off); fh.write(z); off += len(z)
        # at the end: the list of squares (number, how many of each, where it starts), and how long that list is
        ix = np.array([(*x, a) for x, a in zip(head, at_)], "<i8"); fh.write(ix.tobytes()); fh.write(np.array([len(ix)], "<i8").tobytes())
    os.replace(OUT + ".tmp", OUT); print(f"  buildings.bin: {(len(box) + len(n)) / 1e6:.1f} million buildings, {len(ix)} squares, {os.path.getsize(OUT) / 1e6:.0f} MB, {time.time() - t:.0f} s", flush=True)



if __name__ == "__main__":
    for a in sys.argv[1:] or ["get", "pack"]: globals()[a]()
