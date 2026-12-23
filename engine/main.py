"""Starts Rasta's engine inside the iPhone app. The Swift side calls start(bundle data, writable folder) once and serve() each
time the app comes back to the screen.

An installed app can't write into itself, so everything you add or teach it lives in the writable folder; the large map files
are linked from there, never copied. An app update brings new map files and leaves your own files alone.
"""
import os, shutil

YOURS = {"weather.json", "secrets.json", "cars"}       # start from the copy in the app, then belong to this phone


def prepare(bundle, folder):
    os.makedirs(os.path.join(folder, "profiles"), exist_ok=True)
    for name in os.listdir(folder):                    # links of an earlier installation: the app moves on every update
        p = os.path.join(folder, name)
        if os.path.islink(p): os.remove(p)
    for name in os.listdir(bundle):
        a, b = os.path.join(bundle, name), os.path.join(folder, name)
        if name not in YOURS:
            if os.path.exists(b): os.remove(b)
            os.symlink(a, b)
        elif not os.path.exists(b): (shutil.copytree if os.path.isdir(a) else shutil.copyfile)(a, b)


def start(bundle, folder):
    prepare(bundle, folder); os.environ["RASTA_DATA"] = folder
    import certifi
    os.environ.setdefault("SSL_CERT_FILE", certifi.where())
    import server
    server.start()


def serve():
    import server
    server.serve()
