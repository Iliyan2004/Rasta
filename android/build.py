"""Builds Rasta for Android: python android/build.py

The app is the iPhone app: engine/, web/, data/ and rust/ are taken as they are; only this folder is Android's own.
Needs, in the folder RASTA_WORK (by default %LOCALAPPDATA%/rasta-android): jdk/, gradle-9.9.4/, sdk/ (with build-tools, platform 36 and an NDK),
py-aarch64/ (Python for Android from python.org, unpacked), dl/wheels/ (NumPy for Android, Requests and what it needs), data/ (the map files of the branch
map-data) and signing/ (rasta.jks, key.properties: keep these, updates must be signed with the same key). Also Rust with the target aarch64-linux-android.
Options: --x86 also builds for the emulator, for tests; --quick keeps the native parts of the last build; --no-token builds without data/map_config.json (the map does not start then: only for tests).
"""
import glob, json, os, shutil, subprocess, sys, zipfile
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
WORK = os.environ.get("RASTA_WORK") or os.path.join(os.environ["LOCALAPPDATA"], "rasta-android"); OUT = os.path.join(WORK, "out")
ABIS = {"arm64-v8a": ("aarch64", "aarch64-linux-android", "arm64_v8a")}
if "--x86" in sys.argv: ABIS["x86_64"] = ("x86_64", "x86_64-linux-android", "x86_64")
# modules the app never uses: the list of libraries/embed.sh
NEVER = {"test", "idlelib", "tkinter", "turtledemo", "turtle.py", "ensurepip", "venv", "pydoc_data", "lib2to3", "unittest", "pydoc.py", "_pyrepl", "curses", "dbm", "wsgiref", "xmlrpc", "sqlite3", "mailbox.py"}
NEVER_SO = ("_test", "_ctypes_test", "xx", "_xx", "_sqlite3", "_zstd", "_curses", "_dbm")
NDK = sorted(glob.glob(os.path.join(WORK, "sdk", "ndk", "*")))[-1]; LLVM = os.path.join(NDK, "toolchains", "llvm", "prebuilt", "windows-x86_64" if os.name == "nt" else "linux-x86_64", "bin")
EXE = ".exe" if os.name == "nt" else ""
CLANG = os.path.join(LLVM, "clang" + EXE); STRIP = os.path.join(LLVM, "llvm-strip" + EXE)


def run(cmd, **more): subprocess.run(cmd, check=True, **more)


def pack(path, items):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for src, name in items: z.write(src, name.replace(os.sep, "/"))


def tree(folder, name):
    for at, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for f in files: p = os.path.join(at, f); yield p, os.path.join(name, os.path.relpath(p, folder))


def compile_for(abi):
    arch, triple, tag = ABIS[abi]; prefix = os.path.join(WORK, "py-" + arch, "prefix"); lib = os.path.join(prefix, "lib"); so = os.path.join(OUT, "jniLibs", abi); os.makedirs(so)
    for n in ("libpython3.14.so", "libssl_python.so", "libcrypto_python.so"): shutil.copy(os.path.join(lib, n), so); run([STRIP, "--strip-unneeded", os.path.join(so, n)])
    run([CLANG, f"--target={triple}26", "-O2", "-fPIC", "-shared", "-Wl,-z,max-page-size=16384", "-Wl,-soname,librasta.so", "-I", os.path.join(prefix, "include", "python3.14"), os.path.join(HERE, "native", "engine.c"),
         "-L", lib, "-lpython3.14", "-llog", "-o", os.path.join(so, "librasta.so")])
    # the router; it is made for every Python from 3.9 on and asks the linker for that one by name: 3.14 answers to it
    alias = os.path.join(WORK, "cargo", "alias"); os.makedirs(alias, exist_ok=True); open(os.path.join(alias, "libpython3.9.so"), "w").write("INPUT(-lpython3.14)")
    target = os.path.join(WORK, "cargo", abi); t = triple.upper().replace("-", "_"); sep = "\x1f"
    flags = [f"-Clink-arg=--target={triple}26", f"-Clink-arg=-L{lib}", f"-Clink-arg=-L{alias}", "-Clink-arg=-Wl,--no-as-needed", "-Clink-arg=-lpython3.14", "-Clink-arg=-Wl,-z,max-page-size=16384"]
    env = dict(os.environ, PYO3_NO_PYTHON="1", PYO3_CROSS_LIB_DIR=lib, CARGO_TARGET_DIR=target, CARGO_ENCODED_RUSTFLAGS=sep.join(flags), **{f"CARGO_TARGET_{t}_LINKER": CLANG})
    run(["cargo", "rustc", "--release", "--locked", "--lib", "--target", triple, "--crate-type", "cdylib"], cwd=os.path.join(ROOT, "rust", "cch"), env=env)
    router = os.path.join(target, "cch_router.abi3.so"); shutil.copy(os.path.join(target, triple, "release", "libcch_router.so"), router); run([STRIP, "--strip-unneeded", router])
    # Python's own library and the packages
    std, items = os.path.join(lib, "python3.14"), []
    for p, name in tree(std, os.path.join("python", "lib", "python3.14")):
        rel = os.path.relpath(p, std).split(os.sep)
        if rel[0] in NEVER or rel[0].startswith("config-3") or rel[0] == "site-packages" or rel[0] == "lib-dynload" and rel[-1].startswith(NEVER_SO): continue
        items.append((p, name))
    room = os.path.join(OUT, "packages-" + abi); wheels = os.path.join(WORK, "dl", "wheels")
    for w in glob.glob(os.path.join(wheels, "*-none-any.whl")) + glob.glob(os.path.join(wheels, f"numpy-*_{tag}.whl")): zipfile.ZipFile(w).extractall(room)
    for p, name in tree(room, "app_packages"):
        rel = os.path.relpath(p, room).split(os.sep)
        if "tests" in rel[:-1] or rel[:2] == ["numpy", "f2py"] or p.endswith((".pyi", ".a", ".h", ".pxd", ".c")): continue
        items.append((p, name))
    items.append((router, "app_packages/cch_router.abi3.so"))
    pack(os.path.join(OUT, "assets", f"runtime-{abi}.zip"), items)


def main():
    config = os.path.join(ROOT, "data", "map_config.json"); secrets = os.path.join(ROOT, "data", "secrets.json"); bare = "--no-token" in sys.argv
    if not bare and not (os.path.exists(config) and json.load(open(config)).get("mapbox_token", "").startswith("pk.")):
        sys.exit('The Mapbox token is missing. Make data/map_config.json with {"mapbox_token": "pk...."} (free, from account.mapbox.com), then run this again.')
    data = os.path.join(OUT, "assets", "data")
    if "--quick" in sys.argv: shutil.rmtree(data)
    else: shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(data)
    if "--quick" not in sys.argv:
        with ThreadPoolExecutor(2) as ex: list(ex.map(compile_for, ABIS))
    test = os.path.join(OUT, "assets", "test")
    if "--x86" in sys.argv: open(test, "w").close()          # a computer connected by cable may look into the page
    elif os.path.exists(test): os.remove(test)
    pack(os.path.join(OUT, "assets", "runtime.zip"), [*tree(os.path.join(ROOT, "engine"), "engine"), *tree(os.path.join(ROOT, "web"), "web"), *tree(os.path.join(ROOT, "data", "cars"), "data/cars")])
    for f in ("roads", "scenery", "places", "words", "buildings", "map", "hills"):
        a = os.path.join(WORK, "data", f + ".bin"); b = os.path.join(data, f + ".bin")
        try: os.link(a, b)
        except OSError: shutil.copy(a, b)
    shutil.copy(os.path.join(ROOT, "data", "transit_lines.json"), data)
    if os.path.exists(secrets): shutil.copy(secrets, data)
    else: open(os.path.join(data, "secrets.json"), "w").write("{}")
    if os.path.exists(config): shutil.copy(config, data)
    else: open(os.path.join(data, "map_config.json"), "w").write('{"mapbox_token": ""}')
    env = dict(os.environ, RASTA_WORK=WORK, JAVA_HOME=glob.glob(os.path.join(WORK, "jdk", "*"))[0], ANDROID_HOME=os.path.join(WORK, "sdk"), ANDROID_USER_HOME=os.path.join(WORK, "user"), GRADLE_USER_HOME=os.path.join(WORK, "gradle-home"))
    # where Google's sign-in comes back to: the client ID backwards
    try: client = json.load(open(config))["carpool"]["google"]
    except (OSError, KeyError, TypeError): client = ""
    if client: env["RASTA_LOGIN"] = ".".join(reversed(client.split(".")))
    env.pop("ANDROID_SDK_ROOT", None); env.pop("ANDROID_AVD_HOME", None)
    run([os.path.join(WORK, "gradle-9.9.4", "bin", "gradle" + (".bat" if os.name == "nt" else "")), "--project-cache-dir", os.path.join(WORK, "gradle-cache"), "--no-daemon", "-q", "assembleRelease"], cwd=HERE, env=env)
    print(os.path.join(WORK, "build", "outputs", "apk", "release", "app-release.apk"))


if __name__ == "__main__": main()
