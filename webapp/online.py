"""Puts Rasta online from this computer through a free Cloudflare quick tunnel: double-click online.cmd. Closing the window takes it offline.
The address is new every time. For a lasting one, use a host (README.md) or a named tunnel with a domain of your own."""
import os, re, subprocess, sys, threading, time, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__)); WORK = os.path.join(os.environ["LOCALAPPDATA"], "rasta-android"); PORT = "8080"


def up():
    try: return urllib.request.urlopen(f"http://127.0.0.1:{PORT}/healthz", timeout=2).status == 200
    except OSError: return False


def known(name):
    """Waits until the new address is known everywhere: whoever asks too early is told for a while that it does not exist."""
    for _ in range(40):
        try:
            ask = urllib.request.Request(f"https://1.1.1.1/dns-query?name={name}&type=A", headers={"accept": "application/dns-json"})
            if '"Answer"' in urllib.request.urlopen(ask, timeout=5).read().decode(): time.sleep(3); return
        except OSError: pass
        time.sleep(1.5)


if up(): sys.exit("Rasta already runs on this computer. Close its other window first.")
def serve(): return subprocess.Popen([sys.executable, "-B", os.path.join(HERE, "serve.py")], env=dict(os.environ, PORT=PORT, HOST="127.0.0.1", TRUST_PROXY="1"))


def keep():
    """Starts the server again when it has ended, for example to use a new version: the address stays the same."""
    global server
    while True:
        server.wait(); time.sleep(2)
        if ending: return
        print("Starting Rasta again ...", flush=True); server = serve()


print("Starting Rasta ..."); server, ending = serve(), False
while not up():
    if server.poll() is not None: sys.exit("Rasta could not start.")
    time.sleep(.5)
threading.Thread(target=keep, daemon=True).start()
tunnel = subprocess.Popen([os.path.join(WORK, "cloudflared", "cloudflared.exe"), "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{PORT}"], stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
try:
    link = None
    for line in tunnel.stderr:
        m = re.search(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com", line)
        if m and not link:
            link = m[0]; known(link[8:]); open(os.path.join(WORK, "link.txt"), "w").write(link)
            print(f"\n  Rasta is online:  {link}\n\n  Keep this window open. Closing it takes Rasta offline.\n", flush=True)
        elif " ERR " in line: print(line.strip(), flush=True)
except KeyboardInterrupt: pass
finally: ending = True; tunnel.terminate(); server.terminate()
