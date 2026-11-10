"""Roll-tap response probe (research tool, may break): how much does ONE roll tap of h seconds change bank and turn rate?

Run in level flight at landing speed (flaps down, ~150 kt, 500+ ft, nothing else sending keys; one client at a time).
Sends ONLY the left/right arrow keys. Per tap: level, record bank + heading rate before, tap, record 6 s after; directions alternate
so the net bank stays near zero.
Aborts (keys released) on |bank| > BANK_ABORT, alt < ALT_ABORT, speed < SPD_ABORT. Ctrl-C / SIGTERM releases the keys.
Output: <F19_DATA>/dumps/probe_roll/<run>.jsonl (10 Hz samples + tap marks) and a summary.
"""
import argparse, json, signal, struct, sys, time
from f19.core.settings import settings as S
from f19.emulator import Emulator
from f19.memory import reader as R, addresses as A

BANK_ABORT, ALT_ABORT, SPD_ABORT = 22.0, 60.0, 118.0
GUARD_ALT, GUARD_VS = 160.0, -3.0     # below this height and sinking faster than this (ft/s): one 0.3 s nose-up tap, at most every 1.5 s
HOLDS = [0.1, 0.2, 0.4, 0.8]


def wrap(a): return (a + 180) % 360 - 180


class Probe:
    def __init__(self, emu, log):
        self.emu, self.log, self.o = emu, log, R.find_offset(emu)
        self.hist = []        # (t, hdg, roll)
        self.alts, self.guard_t, self.use_guard = [], 0.0, False
        self.stop = False

    def sample(self):
        reqs = [R._r_state(self.o), R._r_flight(self.o)]
        flat = [q for rq, _ in reqs for q in rq] + [(A.FRAME + self.o, 2)]
        got = R._peek_many(self.emu, flat)
        i = len(reqs[0][0]); j = i + len(reqs[1][0])
        if not R._state_ok(got[:i]): raise RuntimeError("bad state")
        st = R._d_state(got[:i]); fl = R._d_flight(got[i:j])
        rec = dict(t=round(time.time(), 3), alt=st["alt"], spd=st["spd"], hdg=st["hdg"], roll=fl["roll"], pitch=fl["pitch"],
                   flags=fl["flags"], frame=struct.unpack("<H", got[j])[0])
        self.hist.append((rec["t"], rec["hdg"], rec["roll"])); self.hist = self.hist[-120:]
        self.alts.append((rec["t"], rec["alt"])); self.alts = self.alts[-30:]
        self.log.write(json.dumps(rec) + "\n")
        if rec["alt"] < ALT_ABORT or rec["spd"] < SPD_ABORT or abs(rec["roll"]) > BANK_ABORT:
            self.emu.release_all(); self.stop = True
            print(f"ABORT: alt {rec['alt']} spd {rec['spd']} roll {rec['roll']:.1f}", flush=True)
        return rec

    def rate(self, t0, t1):
        pts = [h for h in self.hist if t0 <= h[0] <= t1]
        if len(pts) < 4: return None
        dh = sum(wrap(b[1] - a[1]) for a, b in zip(pts, pts[1:]))
        return dh / (pts[-1][0] - pts[0][0])

    def guard(self):
        if not self.use_guard: return          # a human (or the pilot) flies pitch and speed
        old = [a for a in self.alts if a[0] <= self.alts[-1][0] - 1.0]
        if not old or time.time() - self.guard_t < 1.5: return
        vs = (self.alts[-1][1] - old[-1][1]) / (self.alts[-1][0] - old[-1][0])
        if self.alts[-1][1] < GUARD_ALT and vs < GUARD_VS:
            self.guard_t = time.time(); print(f"guard: {self.alts[-1][1]} ft, vs {vs:.1f} ft/s - nose-up tap", flush=True)
            self.emu.key_down("down"); time.sleep(0.3); self.emu.key_up("down")

    def run_for(self, secs, period=0.1):
        end = time.time() + secs
        while time.time() < end and not self.stop:
            t0 = time.time(); self.sample(); self.guard(); time.sleep(max(0.0, period - (time.time() - t0)))

    def tap(self, key, hold):
        self.log.write(json.dumps(dict(t=round(time.time(), 3), tap=key, hold=hold)) + "\n")
        self.emu.key_down(key); end = time.time() + hold
        while time.time() < end: self.sample(); time.sleep(0.02)
        self.emu.key_up(key)

    def level(self, tries=12):
        """Feedback taps (0.15 s) until |bank| < 1.5 and |turn rate| < 0.3 deg/s."""
        for _ in range(tries):
            self.run_for(2.5)
            if self.stop: return False
            now = time.time(); r = self.rate(now - 2.0, now); b = self.hist[-1][2]
            if abs(b) < 1.5 and r is not None and abs(r) < 0.3: return True
            self.tap("left" if (b + 2.0 * (r or 0)) > 0 else "right", 0.15)
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--guard", action="store_true", help="tap nose-up when low and sinking (only when nobody else flies pitch)")
    ap.add_argument("--repeats", type=int, default=2, help="direction pairs per hold")
    a = ap.parse_args()
    out = S.data / "dumps" / "probe_roll"; out.mkdir(parents=True, exist_ok=True)
    path = out / (time.strftime("%m%d_%H%M%S") + ".jsonl"); log = open(path, "w"); print("logging to", path, flush=True)
    results = []
    with Emulator() as emu:
        p = Probe(emu, log); p.use_guard = a.guard
        def bye(*_): p.stop = True
        signal.signal(signal.SIGINT, bye); signal.signal(signal.SIGTERM, bye)
        try:
            r = p.sample()
            print(f"start: alt {r['alt']} ft, {r['spd']} kt, hdg {r['hdg']:.1f}, bank {r['roll']:+.1f}, flags {r['flags']:#x}", flush=True)
            if r["alt"] < 90 or r["spd"] < 125: sys.exit("need alt >= 90 ft and speed >= 125 kt")
            f0 = p.sample(); time.sleep(1.0); f1 = p.sample()      # a paused game un-pauses on the first key: no waiting
            if not (f1["frame"] - f0["frame"]) % 65536: print("game paused: the first tap un-pauses it", flush=True)
            print(f"frame counter +{(f1['frame'] - f0['frame']) % 65536} in {f1['t'] - f0['t']:.1f} s; alt {f1['alt']} ft, {f1['spd']} kt", flush=True)
            if not p.level(): print("could not level first; stopping"); return
            for h in HOLDS:
                for k in range(a.repeats * 2):
                    if p.stop: break
                    key = "right" if k % 2 == 0 else "left"
                    if not p.level(): print("could not re-level; stopping"); p.stop = True; break
                    t0 = time.time(); b0 = p.hist[-1][2]; r0 = p.rate(t0 - 2.0, t0)
                    p.tap(key, h); t1 = time.time()
                    p.run_for(6.0)
                    b1 = p.hist[-1][2]; r1 = p.rate(t1 + 1.5, t1 + 6.0)
                    pk = max((abs(x[2] - b0) for x in p.hist if x[0] >= t1), default=0)
                    sgn = 1 if key == "right" else -1
                    results.append(dict(hold=h, key=key, d_roll=sgn * (b1 - b0), d_rate=None if r0 is None or r1 is None else sgn * (r1 - r0)))
                    print(f"{key:5s} {h:.1f}s: bank {b0:+5.1f} -> {b1:+5.1f} (peak move {pk:.1f}), turn rate {None if r0 is None else round(r0, 2)} -> {None if r1 is None else round(r1, 2)}", flush=True)
        finally:
            emu.release_all(); emu.release_arrows()
            print("\nper hold (signed: a tap in its own direction is +): mean change in bank (deg), in turn rate (deg/s)")
            for h in HOLDS:
                rs = [x for x in results if x["hold"] == h]
                if rs:
                    dr = [x["d_roll"] for x in rs]; dt = [x["d_rate"] for x in rs if x["d_rate"] is not None]
                    print(f"  {h:.1f} s: n={len(rs)}  d_bank {sum(dr)/len(dr):+.2f} ({min(dr):+.1f}..{max(dr):+.1f})  d_rate " + (f"{sum(dt)/len(dt):+.2f}" if dt else "n/a"))


if __name__ == "__main__":
    main()
