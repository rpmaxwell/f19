"""Longitudinal landing model fitted to the 2026-11-08 human recordings (research tool, may break).

Laws (docs/design/landing_redesign.md section 3b, fits in this file's replay):
  AoA   = (0xC00 * stall / kt - 0x300) * 360 / 65536 deg          (EGAME; checked on the recordings, residual ~6/65536*360)
  vs    = VS_K * kt * sin(pitch - AoA)   ft per REAL s            (ds:9E90 = 1.6875 kt sin(.), x 1.3065 game-step/real-s -> 2.205)
  dv/dt = (Vt(thr) - kt)/TAU - brake * kt/TAU + GRAV * vs          (v lags toward the thrust target 1/16 per step = TAU 20.8 real s;
                                                                    the airbrake adds the same term in the air)
  ground speed: kt * 0.5144/1000 km per game s * GAME_PER_WALL
Pitch, throttle and flags are INPUTS (a controller or a recording). Lateral is not modelled.
"""
import json
import math
from dataclasses import dataclass

# All dynamics are in GAME seconds (the game runs 2.5-4x real here and the ratio drifts within a flight: do not use wall time).
TAU = 40.0                      # speed lag time constant in position-derived seconds (fit 2026-11-08: rule says 16 steps x 3.2 s = 51; brake gain ~1.0 at 40)
VS_K = 0.814                    # ft per position-derived s per kt*sin(pitch - AoA) (fit; the rule's 1.6875 ft/step / 3.2 s = 0.527 does not match: position-time is ~1.54x the rule's step time)
GRAV = 0.0
STALL_FLAPS = 91.0
UNITS_PER_KM = 64.0
# thrust-target speed by throttle %, gear down (flaps down); fitted, rough above 50 %
VT_GEAR = [(0, -100.0), (10, -60.0), (20, 0.0), (30, 70.0), (40, 139.0), (50, 180.0), (60, 235.0), (80, 340.0), (100, 600.0)]   # gear down, flaps down
VT_CLEAN = [(0, -100.0), (10, -60.0), (20, 10.0), (30, 80.0), (40, 160.0), (50, 258.0), (60, 330.0), (80, 450.0), (100, 700.0)]   # gear up (little data above 50 %)


def vt(thr, gear_down=True):
    tab = VT_GEAR if gear_down else VT_CLEAN
    for (a, va), (b, vb) in zip(tab, tab[1:]):
        if thr <= b: return va + (vb - va) * (thr - a) / (b - a)
    return tab[-1][1]


def aoa_deg(kt, stall=STALL_FLAPS):
    return (3072.0 * stall / max(kt, 20.0) - 768.0) * 360.0 / 65536.0


@dataclass
class Plane:
    d_km: float          # km before the base record (positive = before)
    alt: float           # ft
    kt: float
    t: float = 0.0
    landed: bool = False

    def step(self, dt, pitch, thr, brake, gear_down=True, stall=STALL_FLAPS):
        vs = VS_K * self.kt * math.sin(math.radians(pitch - aoa_deg(self.kt, stall)))
        dv = (vt(thr, gear_down) - self.kt) / TAU - (self.kt / TAU if brake else 0.0) + GRAV * vs
        self.alt += vs * dt
        self.kt = max(0.0, self.kt + dv * dt)
        self.d_km -= self.kt * 0.5144 / 1000.0 * dt
        self.t += dt
        if self.alt <= 0.0: self.alt, self.landed = 0.0, True
        return vs


def load_runs(segs_path, which=(0, 3, 6, 9, 12)):
    segs = json.load(open(segs_path))
    return [segs[i] for i in which]


def replay(seg, base_y=8896.0, shift_pitch=0.0, from_km=None, use_stall=False):
    """Open-loop: drive the model with the recorded pitch / throttle / brake from the first sample, return (trace, touchdown)."""
    i0 = 0
    if from_km is not None: i0 = next(i for i, r in enumerate(seg) if (r["y"] / 32 - base_y) / UNITS_PER_KM <= from_km and r["alt"] > 0)
    seg = seg[i0:]
    r0 = seg[0]
    p = Plane((r0["y"] / 32 - base_y) / UNITS_PER_KM, r0["alt"], r0["spd"])
    gt = game_time(seg)
    out, i = [], 0
    while not p.landed and i < len(seg) - 1:
        r = seg[i]
        dt = gt[i + 1] - gt[i]
        i += 1
        if dt <= 0: continue
        p.step(dt, r["pitch"] + shift_pitch, r["throttle"], bool(r["flags"] & 8), not r["flags"] & 1, stall=(r["stall9b82"] if use_stall else STALL_FLAPS))
        out.append((gt[i], p.d_km, p.alt, p.kt, (seg[i]["y"] / 32 - base_y) / UNITS_PER_KM, seg[i]["alt"], seg[i]["spd"]))
    return out, p


def game_time(seg, win=10):
    """Cumulative game seconds per sample, from distance flown / ground speed over +-win samples (position and kt are exact; the frame
    counter and wall time are not)."""
    n = len(seg); g = [0.0] * n
    for i in range(n):
        a, b = seg[max(0, i - win)], seg[min(n - 1, i + win)]
        kt = (a["spd"] + b["spd"]) / 2.0
        dy = abs(a["y"] - b["y"]) / 32.0 / UNITS_PER_KM            # km
        dw = b["t"] - a["t"]
        g[i] = (dy / (kt * 0.5144 / 1000.0) / dw) if kt > 30 and dy > 0.02 and dw > 0 else (g[i - 1] if i else 2.5)   # game s per real s
    gt, acc = [0.0], 0.0
    for i in range(1, n):
        acc += g[i] * (seg[i]["t"] - seg[i - 1]["t"]); gt.append(acc)
    return gt


if __name__ == "__main__":
    import sys
    segs = sys.argv[1]
    for n, seg in enumerate(load_runs(segs), 1):
        tr, p = replay(seg, from_km=float(sys.argv[2]) if len(sys.argv) > 2 else None)
        td = next(i for i, r in enumerate(seg) if r["alt"] <= 0 and i > 0 and seg[i - 1]["alt"] > 0)
        real_d = (seg[td]["y"] / 32 - 8896.0) / UNITS_PER_KM
        print(f"run {n}: sim landed={p.landed} gt={p.t:.0f}s d={p.d_km:.2f} km kt={p.kt:.0f} | recorded td d={real_d:.2f} kt={seg[td]['spd']}")
        for k in range(0, len(tr), max(1, len(tr) // 8)):
            t, d, a, v, dr, ar, vr = tr[k]
            print(f"    t={t:5.1f}  sim d={d:6.2f} alt={a:4.0f} kt={v:4.0f}   rec d={dr:6.2f} alt={ar:4.0f} kt={vr:4.0f}")
