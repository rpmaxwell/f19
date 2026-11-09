"""Landing rules: the speed-first landing (docs/design/landing_redesign.md, 2026-11-08). Pure functions, no I/O.

The game flies the plane with two laws (fitted on 5 human landings, checked on the 2 crashes of 2026-11-08):
  sink:   ds:9E90 = 1.69 x kt x sin(pitch - AoA)  [ft per step], AoA = (0xC00 x stall / kt - 0x300) x 360 / 65536 deg
          -> level flight needs pitch = AoA(kt, stall); stall is ds:9B82 (flaps down ~79-102, up ~105-135, varies with load)
  speed:  kt lags toward a thrust target Vt(throttle, gear) with a time constant ~TAU_S (airbrake in the air: a second -kt/TAU_S)
Times below are position-derived game seconds (distance flown / ground speed), not wall time: see landing_redesign.md section 5.
The touchdown limit allows 38 (Realistic) of kt x sin(pitch - AoA); the speed-first drop uses 14-21.
"""
import math
from functools import lru_cache

TAU_S = 40.0                        # speed-lag time constant, game s (fit; the rule says 16 steps x 3.2 s = 51)
VS_K = 0.75                         # ft per game s per kt x sin(pitch - AoA) (fit 0.65-0.81)
STALL_FLAPS, STALL_CLEAN = 88.0, 118.0      # kt, used when the live ds:9B82 reading is missing (slightly low: the safe side)
KT_KM_PER_S = 0.5144 / 1000.0       # km per game s per kt

# thrust-target speed (kt) by throttle %, gear down + flaps down / gear up (fitted; little data above 50 %)
VT_GEAR = ((0, -100.0), (10, -60.0), (20, 0.0), (30, 70.0), (40, 139.0), (50, 180.0), (60, 235.0), (80, 340.0), (100, 600.0))
VT_CLEAN = ((0, -100.0), (10, -60.0), (20, 10.0), (30, 80.0), (40, 160.0), (50, 258.0), (60, 330.0), (80, 450.0), (100, 700.0))


def aoa_deg(kt, stall):
    """Angle of attack the game computes (ds:6616), degrees; the pitch that holds level flight."""
    return (3072.0 * stall / max(kt, 20.0) - 768.0) * 360.0 / 65536.0


def thrust_target_kt(thr, gear_down):
    tab = VT_GEAR if gear_down else VT_CLEAN
    for (a, va), (b, vb) in zip(tab, tab[1:]):
        if thr <= b: return va + (vb - va) * (thr - a) / (b - a)
    return tab[-1][1]


def throttle_steps(target_kt, gear_down):
    """(lo, hi): the two 10 % throttle settings whose thrust targets bracket target_kt (hi = lo + 10, capped at 100)."""
    lo = max((t for t in range(0, 101, 10) if thrust_target_kt(t, gear_down) <= target_kt), default=0)
    return lo, min(100, lo + 10)


def sink_ft_per_s(kt, pitch_deg, stall):
    """Vertical speed, ft per game s (negative = sinking)."""
    return VS_K * kt * math.sin(math.radians(pitch_deg - aoa_deg(kt, stall)))


@lru_cache(maxsize=None)
def _drop(alt, kt, brake, pitch, stall):
    h, v, d, t, dt = float(alt), float(kt), 0.0, 0.0, 0.1
    while h > 0.0 and t < 150.0 and v > 40.0:
        vs = sink_ft_per_s(v, pitch, stall)
        v = max(0.0, v + ((thrust_target_kt(0, True) - v) / TAU_S - (v / TAU_S if brake else 0.0)) * dt)
        h += vs * dt; d += v * KT_KM_PER_S * dt; t += dt
    return d, v


def drop_distance_km(alt_ft, kt, brake=False, pitch_deg=1.5, stall=STALL_FLAPS):
    """Ground distance (km) from 'throttle to idle' at this height and speed (gear + flaps down, pitch held at pitch_deg) to touchdown.
    Model-validated: the five human drops to 0.01-0.08 km (landing_redesign.md section 5)."""
    return _drop(int(round(alt_ft / 5.0)) * 5, int(round(kt / 3.0)) * 3, bool(brake), round(pitch_deg * 2) / 2, int(round(stall)))[0]


def drop_touchdown_kt(alt_ft, kt, brake=False, pitch_deg=1.5, stall=STALL_FLAPS):
    return _drop(int(round(alt_ft / 5.0)) * 5, int(round(kt / 3.0)) * 3, bool(brake), round(pitch_deg * 2) / 2, int(round(stall)))[1]
