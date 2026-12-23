"""Downloads the map data of Pakistan into tools/source/, then makes the files the app carries (prepare.py).

  python3 tools/fetch_data.py                  everything (about 5 GB pass through)
  python3 tools/fetch_data.py roads build      only the named ones: roads border places foursquare heights buildings build

Needs: pip install numpy scipy shapely requests osmium pyarrow, and the router for this computer (rust/cch: maturin build --release),
and the program tippecanoe.
Free sources, no keys: OpenStreetMap (roads, turn bans, places, bus lines) as the Pakistan extract of Geofabrik; Overture Maps on AWS
(businesses with addresses and phone numbers, buildings, the border with Azad Kashmir and Gilgit-Baltistan); Foursquare's open places; SRTM 30 m heights on AWS.
A source that can't be reached keeps its existing file.
"""
import os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
import requests

HERE = os.path.dirname(os.path.abspath(__file__)); D = os.path.join(HERE, "source")
S, W, N, E = 23.0, 60.0, 38.0, 78.0


def download(url, name):
    """Beside the target, then swapped: an interrupted download never leaves half a file."""
    p = os.path.join(D, name); os.makedirs(os.path.dirname(p), exist_ok=True)
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(p + ".tmp", "wb") as fh:
            for b in r.iter_content(1 << 20): fh.write(b)
    os.replace(p + ".tmp", p); print(f"  {name}: {os.path.getsize(p) / 1e6:.1f} MB", flush=True)


def roads(): download("https://download.geofabrik.de/asia/pakistan-latest.osm.pbf", "pakistan.osm.pbf")


def proxy():
    """Settings for computers that reach the internet through a proxy."""
    e = os.environ; return {**({"proxy_options": e["HTTPS_PROXY"]} if e.get("HTTPS_PROXY") else {}), **({"tls_ca_file_path": e["SSL_CERT_FILE"]} if e.get("SSL_CERT_FILE") else {})}


# ------------------------------------------------------------------ Overture (Parquet on S3: only the rows for this part of the world are read)
def overture(theme, typ, columns):
    import pyarrow as pa, pyarrow.compute as pc, pyarrow.fs as fs, pyarrow.parquet as pq
    s3 = fs.S3FileSystem(region="us-west-2", anonymous=True, **proxy()); base = "overturemaps-us-west-2/release"
    rel = max(f.base_name for f in s3.get_file_info(fs.FileSelector(base)) if f.type == fs.FileType.Directory)
    files = [f.path for f in s3.get_file_info(fs.FileSelector(f"{base}/{rel}/theme={theme}/type={typ}"))]

    def scan(p):
        f = pq.ParquetFile(s3.open_input_file(p)); md = f.metadata
        ix = {md.schema.column(i).path: i for i in range(md.num_columns)}
        st = lambda g, k: md.row_group(g).column(ix["bbox." + k]).statistics
        hit = [g for g in range(md.num_row_groups) if st(g, "xmin").min < E and st(g, "xmax").max > W and st(g, "ymin").min < N and st(g, "ymax").max > S]
        if not hit: return None
        T = f.read_row_groups(hit, columns=columns + ["bbox"]); b = T["bbox"].combine_chunks()
        return T.filter(pc.and_(pc.and_(pc.less(b.field("xmin"), E), pc.greater(b.field("xmax"), W)),
                                pc.and_(pc.less(b.field("ymin"), N), pc.greater(b.field("ymax"), S))))
    with ThreadPoolExecutor(16) as ex: parts = [t for t in ex.map(scan, files) if t is not None and len(t)]
    print(f"  Overture {rel} {typ}: {sum(map(len, parts))} rows")
    return pa.concat_tables(parts, promote_options="default")


def border():
    """The land of Pakistan, Azad Kashmir and Gilgit-Baltistan as one shape."""
    import shapely
    T = overture("divisions", "division_area", ["country", "subtype", "class", "geometry"]).to_pylist()
    g = shapely.union_all([shapely.from_wkb(t["geometry"]) for t in T if t["country"] == "PK" and t["class"] == "land" and t["subtype"] in ("country", "region")])
    with open(os.path.join(D, "pakistan.wkb"), "wb") as fh: fh.write(shapely.to_wkb(g))


def places():
    import pyarrow.parquet as pq
    pq.write_table(overture("places", "place", ["names", "geometry", "confidence", "basic_category", "addresses", "phones", "websites", "operating_status"]), os.path.join(D, "places.parquet"))


def heights():
    """One file per degree that touches the country."""
    import shapely
    with open(os.path.join(D, "pakistan.wkb"), "rb") as fh: g = shapely.from_wkb(fh.read())
    shapely.prepare(g); T = [f"N{a:02d}E{o:03d}.hgt.gz" for a in range(int(S), int(N)) for o in range(int(W), int(E)) if g.intersects(shapely.box(o, a, o + 1, a + 1))]
    T = [n for n in T if not os.path.exists(os.path.join(D, "srtm", n))]                       # the ground does not change
    with ThreadPoolExecutor(8) as ex: list(ex.map(lambda n: download(f"https://elevation-tiles-prod.s3.amazonaws.com/skadi/{n[:3]}/{n}", "srtm/" + n), T))


def foursquare():
    """Foursquare's open places: the last edition that is free to download (February 2025), as mirrored on Source Cooperative."""
    import pyarrow as pa, pyarrow.compute as pc, pyarrow.fs as fs, pyarrow.parquet as pq
    s3 = fs.S3FileSystem(region="us-west-2", anonymous=True, **proxy()); base = "us-west-2.opendata.source.coop/fused/fsq-os-places/2025-02-06/places"

    def scan(p):
        f = pq.ParquetFile(s3.open_input_file(p)); md = f.metadata; ix = {md.schema.column(i).path: i for i in range(md.num_columns)}; hit = []
        for g in range(md.num_row_groups):
            c, la, lo = (md.row_group(g).column(ix[k]).statistics for k in ("country", "latitude", "longitude"))
            if (not c or not c.has_min_max or c.min <= "PK" <= c.max) and (not la or la.max > S and la.min < N and lo.max > W and lo.min < E): hit.append(g)
        if hit: T = f.read_row_groups(hit, columns=["name", "latitude", "longitude", "address", "tel", "website", "country", "date_closed", "date_refreshed", "fsq_category_labels"]); return T.filter(pc.equal(T["country"], "PK"))
    with ThreadPoolExecutor(12) as ex: parts = [t for t in ex.map(scan, [f.path for f in s3.get_file_info(fs.FileSelector(base)) if f.path.endswith(".parquet")]) if t is not None and len(t)]
    pq.write_table(pa.concat_tables(parts, promote_options="default"), os.path.join(D, "foursquare.parquet"))


def run(*a): subprocess.run([sys.executable, os.path.join(HERE, a[0] + ".py"), *a[1:]], check=True)
def buildings(): run("buildings", "get")
def build(): run("prepare"); run("buildings", "pack"); run("basemap"); run("hillmap")


if __name__ == "__main__":
    ALL = [roads, border, places, foursquare, heights, buildings, build]
    want = sys.argv[1:] or [f.__name__ for f in ALL]; failed = []
    if set(want) - {f.__name__ for f in ALL}: sys.exit(__doc__)
    for f in ALL:
        if f.__name__ not in want: continue
        print(f.__name__, flush=True)
        try: f()
        except Exception as ex: failed.append(f.__name__); print("  FAILED, keeping the existing file:", str(ex)[:200])
    if failed: sys.exit("Not refreshed: " + ", ".join(failed))
