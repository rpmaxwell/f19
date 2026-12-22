"""Passive recorder for an intercept mission: reads memory only, sends no keys (research tool, may break).

Run it at the briefing screen (after `python -m f19.cli.read_mission`), leave it running through accept -> takeoff -> flight.
Every second it appends to <F19_DATA>/dumps/airair/<run>/watch.jsonl: the clock, our pose, the whole sim-object table as raw hex
(20 x 0x24 B), the event list tail, ds:684C / 486A, the weapon station and loadout. Full memory images are written when the sim-object table
first has a slot 0, then every --snap seconds, and when slot 0 is destroyed. It reconnects and re-finds the data segment when the game
changes program (START -> EGAME). Ctrl-C (SIGINT) to stop.
"""
import argparse, json, struct, time
from pathlib import Path
from f19.core.settings import settings as S
from f19.emulator import Emulator
from f19.memory import reader as R, addresses as A


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--snap", type=float, default=120.0, help="seconds between full memory images once slot 0 exists")
    ap.add_argument("--period", type=float, default=1.0)
    a = ap.parse_args()
    out = S.data / "dumps" / "airair" / time.strftime("%m%d_%H%M%S"); out.mkdir(parents=True, exist_ok=True)
    log = open(out / "watch.jsonl", "a"); print("recording to", out, flush=True)
    seen0, last_snap, killed, n = False, 0.0, False, 0
    with Emulator() as emu:
        while True:
            try:
                st = R.read_state(emu, tries=1); o = R.find_offset(emu)
                raw = R._peek_many(emu, [(A.SIMOBJ + o + k, 60) for k in range(0, 20 * 0x24, 60)])
                tab = b"".join(raw)[:20 * 0x24]
                w = lambda off, n=2: struct.unpack("<H", R._peek(emu, A.ds(off) + o, n))[0]
                rec = dict(t=round(time.time(), 1), clock=w(0x6630), me=st, f684c=w(0x684C), c486a=w(0x486A),
                           brief=[R.read_briefing(emu)], flight=R.read_flight(emu), ev=R.read_events(emu, 40)[-5:],
                           simobj=tab.hex())
            except Exception as e:
                if n % 10 == 0: print("waiting:", type(e).__name__, str(e)[:80], flush=True)
                n += 1; R._offset.clear() if hasattr(R, "_offset") else None; time.sleep(2); continue
            n = 0
            s0 = struct.unpack_from("<HHH", tab, 0); s0f = struct.unpack_from("<H", tab, 0x16)[0]
            has0 = any(s0)
            log.write(json.dumps(rec, default=str) + "\n"); log.flush()
            now = time.time(); why = None
            if has0 and not seen0: why = "first"
            elif has0 and now - last_snap > a.snap: why = "periodic"
            elif has0 and (s0f & 0x20) and not killed: why = "killed"
            if why:
                (out / f"snap_{int(now)}_{why}.bin").write_bytes(R.read_memory(emu)); last_snap = now; print("snapshot", why, flush=True)
            seen0 = seen0 or has0; killed = killed or bool(has0 and s0f & 0x20)
            time.sleep(a.period)


if __name__ == "__main__":
    main()
