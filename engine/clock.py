"""Where the engine's time goes on the phone. Kept only during a test run (web/tour.js): the environment holds RASTA_TOUR then.

Each entry is [what, seconds since the last report, milliseconds that passed, milliseconds this thread was really computing]. A long
time with little computing means it was waiting: for another thread, for memory or for the processor.
"""
import collections, ctypes, os, resource, threading, time

ON, LOG, LATE = bool(os.environ.get("RASTA_TOUR")), collections.deque(maxlen=1500), collections.deque(maxlen=5000)
_since, _lib = [time.perf_counter()], ctypes.CDLL(None)


class part:
    def __init__(self, name): self.name = name

    def __enter__(self): self.t, self.c = time.perf_counter(), time.thread_time(); return self

    def __exit__(self, *_):
        if ON: LOG.append([self.name, round(self.t - _since[0], 2), round((time.perf_counter() - self.t) * 1000), round((time.thread_time() - self.c) * 1000)])


def hurry():
    """Tells iOS that somebody is waiting for what this thread does: it gets the fast cores then."""
    try: _lib.pthread_set_qos_class_self_np(0x19, 0)                                          # user-initiated
    except AttributeError: pass                                                              # not on a computer


def process():
    """Heat (0 cool to 3 critical) and Low Power Mode, as iOS sees them."""
    try:
        o = _lib; o.objc_getClass.restype = o.sel_registerName.restype = ctypes.c_void_p; ask = lambda kind: ctypes.CFUNCTYPE(kind, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", o)); sel = lambda s: o.sel_registerName(s)
        me = ask(ctypes.c_void_p)(o.objc_getClass(b"NSProcessInfo"), sel(b"processInfo")); return {"heat": ask(ctypes.c_long)(me, sel(b"thermalState")), "low_power": ask(ctypes.c_bool)(me, sel(b"isLowPowerModeEnabled"))}
    except (OSError, AttributeError): return {}


def report():
    """Everything since the last report, longest first."""
    u = resource.getrusage(resource.RUSAGE_SELF); late = sorted(LATE); a = sorted(LOG, key=lambda x: -x[2]); by = {}
    for n, _, ms, cpu in a: k = by.setdefault(n.split(" ")[0], [0, 0, 0]); k[0] += 1; k[1] += ms; k[2] += cpu
    out = {"by_kind": by, "longest": a[:60], "wait_for_a_turn_ms": {"median": late[len(late) // 2], "worst_5pc": late[len(late) * 19 // 20], "worst": late[-1]} if late else None,
           "memory_max": u.ru_maxrss, "pages_from_disk": u.ru_majflt, "cpu_s": round(u.ru_utime + u.ru_stime, 1), **process()}
    LOG.clear(); LATE.clear(); _since[0] = time.perf_counter(); return out


def watch():
    while True: t = time.perf_counter(); time.sleep(.02); LATE.append(round((time.perf_counter() - t) * 1000 - 20))


if ON: threading.Thread(target=watch, daemon=True).start()
