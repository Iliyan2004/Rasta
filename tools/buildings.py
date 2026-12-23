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
Z, UNIT = 15, 4096                      # positions are in steps of 1/4096 of a square of zoom 15: 26 cm; the file keeps every second one, and directions to 3 degrees
SMALL, FULL = 14.0, .80                 # m2 a hut needs to be drawn; share of its rectangle a building must fill to be drawn as one
N = 2 ** Z * UNIT


def world(lon, lat): return (lon + 180) / 360 * N, (1 - np.arcsinh(np.tan(np.radians(lat))) / math.pi) / 2 * N


def envelopes(g):
    """The smallest turned rectangle around every shape, as shapely.oriented_envelope gives it, but for many at once: before Shapely 2.1 that one
    works through them one by one, which takes an hour for a country. Shapes without an area are left out: (corners [n, 5, 2], which ones)."""
    u = shapely.convex_hull(g); ok = shapely.get_type_id(u) == 3; at = np.nonzero(ok)[0]; u = u[ok]; n = shapely.get_num_coordinates(u); xy = shapely.get_coordinates(u); first = np.r_[0, np.cumsum(n)[:-1]]; out = np.zeros((len(u), 5, 2))
    for k in np.unique(n).tolist():
        who = np.nonzero(n == k)[0]
        for i in np.array_split(who, max(1, len(who) * k * k // 4_000_000)):
            P = xy[first[i][:, None] + np.arange(k - 1)]; o = P[:, :1]; P = P - o; e = np.roll(P, -1, 1) - P; e /= np.maximum(np.hypot(e[..., 0], e[..., 1]), 1e-12)[..., None]
            a = e @ P.transpose(0, 2, 1); b = np.stack([-e[..., 1], e[..., 0]], -1) @ P.transpose(0, 2, 1); a0, a1, b0, b1 = a.min(2), a.max(2), b.min(2), b.max(2); j = np.argmin((a1 - a0) * (b1 - b0), 1); r = np.arange(len(i))
            d = e[r, j]; q = np.stack([-d[:, 1], d[:, 0]], 1); c = lambda s, v: s[r, j][:, None] * d + v[r, j][:, None] * q; out[i] = np.stack([c(a0, b0), c(a1, b0), c(a1, b1), c(a0, b1), c(a0, b0)], 1) + o
    return out, at


def shapes(wkb, height, floors):
    """One batch of buildings -> (rows of rectangles, outlines of the odd ones)."""
    g = shapely.from_wkb(wkb); xy = shapely.get_coordinates(g); own = shapely.get_num_coordinates(g); lat = np.repeat(shapely.get_y(shapely.centroid(g)), own)
    x, y = world(xy[:, 0], xy[:, 1]); g = shapely.set_coordinates(g, np.c_[x, y]); m = 40075016.7 * np.cos(np.radians(lat[np.r_[0, np.cumsum(own)[:-1]]])) / N      # metres per step
    a = shapely.area(g) * m * m; ok = np.nonzero(a >= SMALL)[0]; g, a, m = g[ok], a[ok], m[ok]
    h = np.where(np.isfinite(height), height, np.where(np.isfinite(floors), floors * 3.1 + .5, 0))[ok].clip(0, 250).round().astype(np.uint8)
    c, keep = envelopes(g); g, a, m, h = g[keep], a[keep], m[keep], h[keep]
    u, v = c[:, 1] - c[:, 0], c[:, 2] - c[:, 1]; lu, lv = np.hypot(*u.T), np.hypot(*v.T); mid = c[:, :4].mean(1)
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

CHUNK, FULL_BLOCK = 13, 20_000; K = Z - CHUNK                # houses are packed per square of zoom 13, read per square of zoom 15
PACK = [{"id": lzma.FILTER_LZMA2, "preset": 9, "dict_size": 1 << 23, "lc": 0, "lp": 0, "pb": 0}]


def squeeze(job):
    """Some neighbouring squares: the columns one after the other (see engine/houses.py), compressed. kb, ko: which square a building belongs to."""
    m, B, kb, n, h, ko, pts = job; out = []; lo = lambda a: (a & 255).astype(np.uint8).tobytes(); hi = lambda a: (a >> 8 & 255).astype(np.uint8).tobytes()
    sub = lambda x, y: ((y // UNIT) % 2 ** K) * 2 ** K + (x // UNIT) % 2 ** K
    x, y = B[:, 0], B[:, 1]; t = kb * 4 ** K + sub(x, y); x, y = x % UNIT // 2, y % UNIT // 2; q = np.round(B[:, 4] / 3).astype(int); turn = q == 30; u, v = np.where(turn, B[:, 3], B[:, 2]) + 1 >> 1, np.where(turn, B[:, 2], B[:, 3]) + 1 >> 1; q %= 30
    p = (y // 32) * (UNIT // 2) + x; o = np.lexsort((p, t)); t, p = t[o], p[o]
    d = np.diff(p, prepend=0); first = np.r_[True, np.diff(t) != 0] if len(t) else np.zeros(0, bool); d[first] = p[first]
    out += [np.bincount(t, minlength=m * 4 ** K).astype("<u4").tobytes(), lo(d), hi(d), lo(d >> 16), lo((y % 32)[o]), lo(u[o]), lo(v[o]), lo(q[o]), lo(B[o, 5])]
    if len(n):
        at = np.r_[0, np.cumsum(n)]; f = pts[at[:-1]]; t = ko * 4 ** K + sub(f[:, 0], f[:, 1]); o = np.argsort(t, kind="stable"); pts = pts >> 1; i = np.repeat(at[:-1][o], n[o]) + (np.arange(len(pts)) - np.repeat(np.r_[0, np.cumsum(n[o])[:-1]], n[o]))
        n, h, f, t, pts = n[o], h[o], f[o] >> 1, t[o], pts[i]; d = np.diff(pts, axis=0, prepend=pts[:1]); d[np.r_[0, np.cumsum(n)[:-1]]] = 0; d = (d << 1) ^ (d >> 31)
    else: t = np.zeros(0, int); f = d = np.zeros((0, 2), int)
    f = f % (UNIT // 2); out += [np.bincount(t, minlength=m * 4 ** K).astype("<u4").tobytes(), lo(n), lo(h), lo(f[:, 0]), hi(f[:, 0]), lo(f[:, 1]), hi(f[:, 1]), lo(d[:, 0]), hi(d[:, 0]), lo(d[:, 1]), hi(d[:, 1])]
    return (m, len(B), len(n), len(pts)), lzma.compress(b"".join(out), format=lzma.FORMAT_RAW, filters=PACK)


def pack():
    t = time.time(); F = sorted(glob.glob(os.path.join(SRC, "[0-9]*.npz"))); D = [np.load(f) for f in F]; box = np.concatenate([d["box"] for d in D]); n = np.concatenate([d["n"] for d in D]).astype(np.int64)
    h, pts = np.concatenate([d["h"] for d in D]), np.concatenate([d["pts"] for d in D]); at = np.r_[0, np.cumsum(n)]; s = UNIT * 2 ** K; side = 2 ** CHUNK
    kb = box[:, 1] // s * side + box[:, 0] // s; ko = pts[at[:-1], 1] // s * side + pts[at[:-1], 0] // s; b, o = np.argsort(kb, kind="stable"), np.argsort(ko, kind="stable"); box, kb, ko = box[b], kb[b], ko[o]
    # squares next to each other share a block of about 20,000 buildings: a small one alone would not be worth compressing
    keys = np.union1d(kb, ko); near = np.zeros(len(keys), np.int64)
    for i in range(CHUNK): near |= (keys % side >> i & 1) << 2 * i | (keys // side >> i & 1) << 2 * i + 1
    count = (np.bincount(np.searchsorted(keys, kb), minlength=len(keys)) + 4 * np.bincount(np.searchsorted(keys, ko), minlength=len(keys)))[np.argsort(near)]; keys = keys[np.argsort(near)]; group, room = np.zeros(len(keys), np.int64), 0
    for i, c in enumerate(count.tolist()):
        group[i] = (group[i - 1] + (room + c > FULL_BLOCK) if i else 0); room = c if i and group[i] != group[i - 1] else room + c
    i0, i1, j0, j1 = (np.searchsorted(k, keys, side_) for k in (kb, ko) for side_ in ("left", "right")); cut = np.r_[np.searchsorted(group, np.arange(group[-1] + 1)), len(keys)]
    def jobs():
        for a, z in zip(cut[:-1].tolist(), cut[1:].tolist()):
            r = range(a, z); q = o[np.concatenate([np.arange(j0[x], j1[x]) for x in r])]; kbs, kos = (np.repeat(np.arange(z - a), hi[a:z] - lo[a:z]) for lo, hi in ((i0, i1), (j0, j1)))
            yield z - a, np.concatenate([box[i0[x]:i1[x]] for x in r]), kbs, n[q], h[q].astype(np.int64), kos, pts[np.concatenate([np.arange(at[x], at[x + 1]) for x in q]) if len(q) else np.zeros(0, int)]
    head, off = [], 0; os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with mp.get_context("fork").Pool(os.cpu_count()) as pool, open(OUT + ".tmp", "wb") as fh:
        for size, z in pool.imap(squeeze, jobs(), chunksize=2): head.append((*size, off)); fh.write(z); off += len(z)
        # at the end: the squares (their number, block, place in it), the blocks (squares, buildings, outlines, corners, where it starts), how many there are of both and where this begins
        order = np.argsort(keys); fh.write(np.stack([keys, group, np.arange(len(keys)) - cut[group]], 1)[order].astype("<i4").tobytes()); fh.write(np.array(head, "<i4").tobytes()); fh.write(np.array([len(keys), len(head), off], "<i4").tobytes())
    os.replace(OUT + ".tmp", OUT); print(f"  buildings.bin: {(len(box) + len(n)) / 1e6:.1f} million buildings, {len(keys)} squares in {len(head)} blocks, {os.path.getsize(OUT) / 1e6:.0f} MB, {time.time() - t:.0f} s", flush=True)



if __name__ == "__main__":
    for a in sys.argv[1:] or ["get", "pack"]: globals()[a]()
