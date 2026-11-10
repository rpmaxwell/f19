"""Lateral-only autopilot experiment (research tool, may break): flies the final's centreline with SINGLE-FRAME roll taps.
A human flies pitch, speed, flaps, gear; this sends only the left/right arrow keys.

Law: Landing's centreline law (want heading = course - K_XT * (xt + LEAD * drift), capped) -> turn-rate command -> bank command
(bank in deg; roll is a position control, one game frame of key-down steps it ~0.85 deg: docs/game/landing-takeoff.md 2026-11-09)
-> one tap whenever the bank is more than DEAD deg from the command, never more often than every GAP s.
Usage: uv run python research/scripts/fly_lateral.py [--route <route.json>]. Ctrl-C / SIGTERM releases the keys.
Log: <F19_DATA>/dumps/fly_lateral/<run>.jsonl
"""
import argparse, json, math, signal, struct, time
from pathlib import Path
from f19.core.settings import settings as S
from f19.core.units import K
from f19.emulator import Emulator
from f19.memory import reader as R, addresses as A

K_XT, LEAD_S, CAP_FAR, CAP_NEAR = 0.5, 15.0, 35.0, 10.0      # Landing's constants
W_GAIN, W_MAX = 0.10, 0.5          # turn-rate command = W_GAIN * heading error, capped (deg per wall s)
BANK_PER_RATE_AT_200 = 12.5        # deg of bank per deg/s of turn rate at 200 kt (probe 2026-11-09: ~0.08 deg/s per deg bank), scales with 1/speed
BANK_MAX, DEAD, GAP = 7.0, 0.9, 0.5
ABORT_ROLL = 16.0


def wrap(a): return (a + 180) % 360 - 180


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--route", default=str(S.data / "logs/plan/ce_cottbus_1030_1327/route.json"))
    a = ap.parse_args()
    pts = {p.get("kind"): p for p in json.load(open(a.route))["points"]}
    base, fix = (pts["landing"]["x"], pts["landing"]["y"]), (pts["approach"]["x"], pts["approach"]["y"])
    rwy = math.degrees(math.atan2(base[0] - fix[0], -(base[1] - fix[1]))) % 360     # heading from the fix to the base (x east, y south = 180)
    s = 1 if abs(wrap(rwy)) < 90 else -1
    aim_y = base[1] + s * 32
    out = S.data / "dumps" / "fly_lateral"; out.mkdir(parents=True, exist_ok=True)
    path = out / (time.strftime("%m%d_%H%M%S") + ".jsonl"); log = open(path, "w")
    print(f"landing course {rwy:.0f}, base {base}, logging to {path}", flush=True)
    stop = []
    with Emulator() as emu:
        o = R.find_offset(emu)
        signal.signal(signal.SIGINT, lambda *_: stop.append(1)); signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
        last_tap, last_print, n_taps = 0.0, 0.0, 0
        try:
            while not stop:
                t0 = time.time()
                reqs = [R._r_state(o), R._r_flight(o)]
                got = R._peek_many(emu, [q for rq, _ in reqs for q in rq] + [(A.FRAME + o, 2)])
                i = len(reqs[0][0]); j = i + len(reqs[1][0])
                if not R._state_ok(got[:i]): time.sleep(0.5); continue
                st, fl = R._d_state(got[:i]), R._d_flight(got[i:j])
                frame = struct.unpack("<H", got[j])[0]
                x, y, alt, spd, hdg, roll = st["x"] / 32, st["y"] / 32, st["alt"], max(st["spd"], 100), st["hdg"], fl["roll"]
                to_aim = (y - aim_y) * s / K
                xt = (x - base[0]) if s > 0 else (base[0] - x)
                if to_aim < -0.6 or (alt <= 3 and to_aim < 3): print("past the aim point / on the ground: done", flush=True); break
                cap = CAP_FAR if to_aim > 4.0 else CAP_NEAR
                drift = spd * 0.5144 * K / 1000 * math.sin(math.radians(wrap(hdg - rwy)))
                want = (rwy - max(-cap, min(cap, K_XT * (xt + LEAD_S * drift)))) % 360
                w_cmd = max(-W_MAX, min(W_MAX, W_GAIN * wrap(want - hdg)))
                bank_cmd = max(-BANK_MAX, min(BANK_MAX, w_cmd * BANK_PER_RATE_AT_200 * 200.0 / spd))
                err = bank_cmd - roll
                key = None
                if abs(roll) > ABORT_ROLL: key = "left" if roll > 0 else "right"
                elif abs(err) > DEAD and t0 - last_tap >= GAP: key = "right" if err > 0 else "left"
                if key:
                    f0 = frame; emu.key_down(key); t1 = time.time()
                    while time.time() - t1 < 0.45:                       # hold for exactly one game frame
                        time.sleep(0.01)
                        if struct.unpack("<H", emu.peek(A.FRAME + o, 2))[0] != f0: break
                    emu.key_up(key); last_tap = time.time(); n_taps += 1
                rec = dict(t=round(t0, 2), km=round(to_aim, 2), xt=round(xt, 1), alt=alt, spd=spd, hdg=round(hdg, 1), want=round(want, 1), roll=round(roll, 2), bank_cmd=round(bank_cmd, 2), tap=key, frame=frame)
                log.write(json.dumps(rec) + "\n")
                if t0 - last_print > 2.0:
                    last_print = t0
                    print(f"{to_aim:5.1f} km  xt {xt:+5.1f}  hdg {hdg:5.1f} want {want:5.1f}  roll {roll:+5.1f} cmd {bank_cmd:+4.1f}  alt {alt:4d} {spd} kt  taps {n_taps}", flush=True)
                time.sleep(max(0.0, 0.08 - (time.time() - t0)))
        finally:
            emu.release_all(); log.close(); print("keys released", flush=True)


if __name__ == "__main__":
    main()
