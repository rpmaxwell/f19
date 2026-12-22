"""Gun passes in a memlog: the plane, every radar site near it and the game's own alert, snapshot by snapshot around each burst of rounds.

  python -m f19.cli.memlog_checks gun-pass <run>... [--km 15] [--before 40] [--after 15] [--sites]

For each engagement (rounds drops closer than 20 s) and each site within --km of the plane at any snapshot of the window (--before / --after seconds of
snapshots around it): range, altitude, speed, bank, turn rate, the site's bearing off the nose, its alert, the model's margin (radar.site_return + EMV
- 100, > 0 = seen on a pulse), and the rounds left. Then one summary line per site: the highest alert, the alert rises (each is a pulse that saw the
plane), the snapshots the model calls seen, whether the record died. It is the readout for docs/design/gun_pass_live_test.md and the check of the
pass model in planner/kill_options.py (turn rate, bank, exposure by aspect).

Units as memlog_checks. Turn rate is deg per GAME s (one frame = 2 / fs game s); snapshots are 1-3 s apart, so rates and rises are coarse.
Snapshots in the older memlog layout (opp / fs out of range) are skipped.
"""
import glob
import json
import math
import struct
import sys
from pathlib import Path

from f19.core.settings import settings as S
from f19.memory import addresses as A

BASE = 0x3C000                                   # old phys of the egame_data window
BURST_GAP_S = 20.0


def _g(b, off, fmt="<H"): return struct.unpack_from(fmt, b, off - 0x490)[0]      # ds offset -> snapshot byte


def read_snap(path):
    """One snapshot -> dict(t, frame, fs, opp, rounds, x, y, alt, hdg, pitch, roll, kt, emv, sites[(record, x, y, type, flags, alert)]), or None."""
    b = Path(path).read_bytes()
    if len(b) < 0xC000: return None
    opp, fs = _g(b, 0x4EF0), _g(b, 0x4EFC)
    if not 0 <= opp <= 3 or not 1 <= fs <= 16: return None
    n = min(struct.unpack_from("<H", b, A.N_TARGETS - BASE)[0], 255)
    sites = []
    for k in range(n):
        x, y, t, fl, al = struct.unpack_from("<HHHHH", b, A.TARGETS - BASE + 16 * k + 2)
        if t: sites.append((k, x, y, t, fl, al))
    return dict(t=float(Path(path).stem[5:]), frame=_g(b, 0x5520), fs=fs, opp=opp, rounds=struct.unpack_from("<H", b, A.GUN_ROUNDS - BASE)[0],
                x=_g(b, 0x94EE), y=_g(b, 0x94FE), alt=_g(b, 0x46E0), hdg=_g(b, 0x46DA) * 360 / 65536, pitch=_g(b, 0x46DC, "<h") * 360 / 65536,
                roll=_g(b, 0x46DE, "<h") * 360 / 65536, kt=_g(b, 0x7F94) // 27, emv=_g(b, 0x551C), sites=sites)


def load_run(run, logs=None):
    d = (logs or S.logs) / "memlog" / str(run)
    w = json.loads((d / "windows.json").read_text())
    theater = next((n.split("_", 1)[1] for n, *_ in w["windows"] if n.startswith("world_")), None)
    return theater, [s for s in (read_snap(f) for f in sorted(d.glob("snap_*.bin"))) if s]


def model_margin(theater):
    """-> f(snap, site) = site_return + EMV - 100 with the game's radar rule (None when the rule cannot be evaluated)."""
    from f19.gamedata.wld import grid
    from f19.rules import radar as rg
    tg = grid(theater) if theater else None
    def f(r, s):
        try:
            cl = int(tg[min(15, r["y"] // 2048)][min(15, r["x"] // 2048)]) if tg is not None else 8
            e = rg.emv(r["alt"], r["kt"], r["opp"], int(abs(r["roll"]) / 360 * 65536))
            return rg.site_return(r["x"], r["y"], r["alt"], int(r["hdg"] / 360 * 65536) & 0xFFFF, r["kt"], r["opp"], cl, s[1], s[2], s[3]) + e - 100
        except Exception: return None
    return f


def dist_km(r, s):
    dx, dy = abs(r["x"] - s[1]), abs(r["y"] - s[2])
    return (max(dx, dy) + min(dx, dy) / 2) / 64


def bearing_off(r, s):
    """The site's bearing off the plane's nose, deg (+ = right)."""
    brg = math.degrees(math.atan2(s[1] - r["x"], -(s[2] - r["y"]))) % 360
    return (brg - r["hdg"] + 180) % 360 - 180


def engagements(rows):
    """[(first, last)] snapshot indices of the rounds drops, merged when closer than BURST_GAP_S."""
    out = []
    for i in range(1, len(rows)):
        if rows[i]["rounds"] < rows[i - 1]["rounds"]:
            if out and rows[i]["t"] - rows[out[-1][1]]["t"] < BURST_GAP_S: out[-1] = (out[-1][0], i)
            else: out.append((i, i))
    return out


def turn_rate(a, b):
    """deg per game s between two snapshots (None when the frame counter did not advance)."""
    f = (b["frame"] - a["frame"]) % 65536
    if not 0 < f < 2000: return None
    return ((b["hdg"] - a["hdg"] + 180) % 360 - 180) / (f * 2 / a["fs"])


def report(rows, margin, km=15.0, before=40.0, after=15.0, only_sites=False):
    """Text lines for every engagement of a run's snapshots (margin: model_margin(theater) or None)."""
    out = []
    t0 = rows[0]["t"] if rows else 0.0
    for e, (i0, i1) in enumerate(engagements(rows)):
        lo = max(0, next((k for k in range(i0, -1, -1) if rows[i0]["t"] - rows[k]["t"] >= before), 0))
        hi = min(len(rows) - 1, next((k for k in range(i1, len(rows)) if rows[k]["t"] - rows[i1]["t"] >= after), len(rows) - 1))
        win = range(lo, hi + 1)
        ids = sorted({s[0] for k in win for s in rows[k]["sites"] if dist_km(rows[k], s) < km},
                     key=lambda r_: min(dist_km(rows[k], s) for k in win for s in rows[k]["sites"] if s[0] == r_))
        out.append(f"== engagement {e + 1}: rounds {rows[i0 - 1]['rounds']} -> {rows[i1]['rounds']} at t+{rows[i0]['t'] - t0:.0f}..{rows[i1]['t'] - t0:.0f} s "
                   f"(opp {rows[i0]['opp']}, fs {rows[i0]['fs']}); sites within {km:g} km: {ids or 'none'}")
        for sid in ids:
            out.append(f" site {sid}")
            out.append("   t+s   km    alt  kt  bank  turn/s  off-nose  type flags  alert  rise  model  seen  rounds")
            prev_alert, rises, seen_n, mx, last = None, 0, 0, 0, None
            for k in win:
                r = rows[k]; s = next((s for s in r["sites"] if s[0] == sid), None)
                if s is None: out.append(f"  {r['t'] - t0:5.0f}  (record gone)"); continue
                m = margin(r, s) if margin else None
                rise = "" if prev_alert is None else f"{s[5] - prev_alert:+d}" if s[5] != prev_alert else ""
                if prev_alert is not None and s[5] > prev_alert: rises += 1
                tr = turn_rate(rows[k - 1], r) if k else None
                seen_n += bool(m is not None and m > 0); mx = max(mx, s[5]); prev_alert, last = s[5], s
                out.append(f"  {r['t'] - t0:5.0f} {dist_km(r, s):5.1f} {r['alt']:5d} {r['kt']:3d} {r['roll']:+5.0f} {'' if tr is None else f'{tr:+6.1f}':>7} {bearing_off(r, s):+8.0f} "
                           f"{s[3]:4d} {s[4]:#6x} {s[5]:6d} {rise:>5} {'' if m is None else f'{m:+6.0f}':>6} {'yes' if m is not None and m > 0 else '':>5} {r['rounds']:6d}")
            out.append(f"   site {sid}: highest alert {mx}, {rises} alert rises, model sees the plane in {seen_n} snapshots, "
                       f"{'DEAD' if last and last[4] & 0x80 else 'alive'} at the end of the window")
    if not out: out = ["no rounds fired in this run"]
    return out


def main(args, flags=()):
    def opt(name, default):
        for a in flags:
            if a.startswith(f"--{name}="): return float(a.split("=", 1)[1])
        return default
    for run in args or sorted(Path(p).name for p in glob.glob(str(S.logs / "memlog/*")))[-1:]:
        theater, rows = load_run(run)
        print(f"#### {run}: {len(rows)} snapshots, theater {theater}")
        print("\n".join(report(rows, model_margin(theater) if rows else None, opt("km", 15.0), opt("before", 40.0), opt("after", 15.0))))


if __name__ == "__main__":
    main([a for a in sys.argv[1:] if not a.startswith("-")], [a for a in sys.argv[1:] if a.startswith("-")])
