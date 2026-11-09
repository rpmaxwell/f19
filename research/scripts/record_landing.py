"""Passive landing recorder: reads game memory ~10 Hz, sends NO keys (research tool, may break).

Run while a human flies a landing. Every sample is one JSON line in <F19_DATA>/dumps/landing_human/<run>.jsonl:
wall time, frame counter (ds:5520), pose (x,y in raw 2048/km, alt ft, speed kt, hdg, pitch, roll), the pilot's controls as the
game holds them (throttle %, flags ds:684C = gear/flaps/bay/brakes bits), rwy_box ds:5534, and the game's own landing
quantities: ds:9E90 (sink per frame step), ds:6616 (AoA), ds:9B82 (stall kt), ds:94EC (ground level), ds:4EFC (frame scale).
Ctrl-C (SIGINT) to stop. One client at a time: do not run alongside `fly`.
"""
import argparse, json, struct, time
from f19.core.settings import settings as S
from f19.emulator import Emulator
from f19.memory import reader as R, addresses as A

EXTRA = {"sink9e90": (0x9E90, 2, "<h"), "aoa6616": (0x6616, 2, "<h"), "stall9b82": (0x9B82, 2, "<H"),
         "ground94ec": (0x94EC, 2, "<H"), "fs4efc": (0x4EFC, 2, "<H"), "frame5520": (0x5520, 2, "<H"),
         "load662a": (0x662A, 2, "<H")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--period", type=float, default=0.1)
    ap.add_argument("--tag", default="")
    a = ap.parse_args()
    out_dir = S.data / "dumps" / "landing_human"; out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / (time.strftime("%m%d_%H%M%S") + (f"_{a.tag}" if a.tag else "") + ".jsonl")
    log = open(path, "w"); print("recording to", path, flush=True)
    n = bad = 0
    with Emulator() as emu:
        while True:
            t0 = time.time()
            try:
                o = R.find_offset(emu)
                reqs = [R._r_state(o), R._r_flight(o)]
                flat = [q for rq, _ in reqs for q in rq] + [(A.ds(off) + o, ln) for off, ln, _ in EXTRA.values()]
                got = R._peek_many(emu, flat)
                i = len(reqs[0][0]); st_raw, fl_raw = got[:i], got[i:i + len(reqs[1][0])]
                ex_raw = got[i + len(reqs[1][0]):]
                if not R._state_ok(st_raw): raise RuntimeError("bad state")
                rec = dict(t=round(t0, 3), **R._d_state(st_raw))
                f = R._d_flight(fl_raw)
                rec.update({k: f[k] for k in ("pitch", "roll", "flags", "box", "throttle", "fuel")})
                for (k, (off, ln, fmt)), b in zip(EXTRA.items(), ex_raw): rec[k] = struct.unpack(fmt, b)[0]
            except Exception as e:
                bad += 1
                if bad % 20 == 1: print("waiting:", type(e).__name__, str(e)[:80], flush=True)
                time.sleep(1.0); continue
            log.write(json.dumps(rec) + "\n"); n += 1
            if n % 50 == 0:
                log.flush()
                print(f"\r{n} samples  alt {rec['alt']} ft  {rec['spd']} kt  thr {rec['throttle']}  flags {rec['flags']:#x}  box {rec['box']}   ", end="", flush=True)
            time.sleep(max(0.0, a.period - (time.time() - t0)))


if __name__ == "__main__":
    main()
