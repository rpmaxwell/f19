"""Closed-loop speed-first landing controller on the fitted model (research tool, may break).

docs/design/landing_redesign.md sections 3b, 5, 6. Longitudinal only. The controller sees alt / kt / stall / distance every TICK_S real
seconds and may only: tap pitch (tap-limited like the keys), step the throttle by 10 %, idle, toggle gear / flaps / airbrake.
Control law:
  pitch_cmd = AoA(kt, stall) [feed-forward: level flight] + KP * (alt_tgt - alt) - KD * vs        (trim around level)
  throttle  = schedule on speed (band around v_tgt(d), 10 % steps), idle at the release
  release   = idle (+ airbrake) when the distance to the aim point <= drop(alt, kt) [the model's own drop table]
"""
import math
import random
import sys
from dataclasses import dataclass, field
from functools import lru_cache

import landing_sim as M

M.VS_K = 0.75
TICK_S = 0.33                       # real seconds between controller ticks (the nav loop runs ~3 Hz)
PITCH_UP_RATE, PITCH_DN_RATE = 5.6, 2.4     # deg per real s of key held (docs: +2.8 deg / 0.5 s, -1.2..-1.4 deg / 0.5 s)
TAP_MIN, TAP_MAX, TAP_GAP = 0.1, 0.5, 0.25   # s
THR_GAP = 1.5                       # s between 10 % throttle steps
D_T = 0.6                           # aim touchdown point, km before the base record (box: +1.0 .. -1.0)
H_REL = 70.0                        # altitude flown to the release point (ft)


@lru_cache(maxsize=None)
def drop_km(alt, kt, brake):
    """Distance from idle (+airbrake) to touchdown, from the model, gear + flaps down, pitch 1.5 deg."""
    p = M.Plane(0.0, float(alt), float(kt))
    while not p.landed and p.t < 150 and p.kt > 40:
        p.step(0.1, 1.5, 0, brake, True, stall=91.0)
    return -p.d_km


def drop_est(alt, kt, brake=True):
    return drop_km(int(round(alt / 5.0) * 5), int(round(kt / 3.0) * 3), brake)


@dataclass
class Cfg:
    kp: float = 0.10                # deg per ft of altitude error
    kd: float = 0.6                # deg per (ft / game s) of climb rate
    v_far: float = 150.0            # kt target far out
    v_rel: float = 128.0            # kt target near the release
    gear_km: float = 7.0
    use_brake: bool = False
    brake_alt: float = 60.0         # airbrake on below this height after the release
    rel_max_alt: float = 110.0
    h_rel: float = H_REL
    d_t: float = D_T
    alt_far: float = 300.0
    descend_slope: float = 80.0     # ft per km, shallow descent from alt_far to h_rel
    stall_bias: float = 0.0         # controller's error in the stall it reads (kt)


@dataclass
class World:
    g: float = 2.46                 # game s per real s
    stall_noise: float = 0.0        # sd of true stall variation (kt), slow random walk
    tap_noise: float = 0.0          # relative sd of each pitch tap's size (the real taps vary)
    seed: int = 0


def vt_inv(kt_target, gear_down):
    """Throttle step (0..100 by 10) whose thrust target is closest to kt_target."""
    return min(range(0, 101, 10), key=lambda t: abs(M.vt(t, gear_down) - kt_target))


def fly(alt0, kt0, d0, flaps_down0=False, gear_down0=False, cfg=Cfg(), world=World(), brake_at=None, verbose=False):
    rng = random.Random(world.seed)
    p = M.Plane(d0, float(alt0), float(kt0))
    flaps, gear = flaps_down0, gear_down0
    stall_walk = 0.0
    pitch = M.aoa_deg(kt0, 91.0 if flaps else 120.0)       # trimmed level at entry
    thr = 50 if kt0 > 200 else 40
    brake = False
    released = False
    t_real = 0.0
    next_tap = 0.0
    next_thr = 0.0
    hist = []                       # (t_real, alt)
    log = []
    min_alt_before_rel = alt0
    stall_min_margin = 1e9
    sub = 4
    while True:
        # ---- sense
        stall_true = (91.0 if flaps else 120.0) + stall_walk
        stall_read = stall_true + cfg.stall_bias
        hist.append((t_real, p.alt)); hist = [h for h in hist if h[0] >= t_real - 1.2]
        vs_game = (p.alt - hist[0][1]) / ((t_real - hist[0][0]) * world.g) if t_real - hist[0][0] >= 0.4 else 0.0
        d = p.d_km
        # ---- configuration
        flaps = True                                            # flaps down at hand-over (design point 3)
        if not gear and d < cfg.gear_km and p.kt < 200: gear = True
        # ---- release decision
        if not released:
            D = drop_est(p.alt, p.kt, False)
            if d - D <= cfg.d_t and p.alt <= cfg.rel_max_alt:
                released = True
            elif p.alt > cfg.rel_max_alt and d - drop_est(cfg.rel_max_alt, p.kt, False) <= cfg.d_t - 0.3:
                return dict(outcome="GA", why="too high %d ft at %.2f km" % (p.alt, d), d=d, kt=p.kt, alt=p.alt, t=t_real, min_alt=min_alt_before_rel, log=log)
        # ---- speed
        v_tgt = cfg.v_rel + (cfg.v_far - cfg.v_rel) * max(0.0, min(1.0, (d - cfg.d_t - 1.0) / 6.0))
        if released:
            thr = 0
            if cfg.use_brake and p.alt <= cfg.brake_alt: brake = True
        elif t_real >= next_thr:
            steps = list(range(0, 101, 10))
            lo = max((t for t in steps if M.vt(t, gear) <= v_tgt), default=0)
            hi = min(100, lo + 10)
            want = hi if p.kt < v_tgt else lo               # duty-cycle between the two steps that bracket the target speed
            if want > thr: thr = min(100, thr + 10); next_thr = t_real + THR_GAP
            elif want < thr: thr = max(0, thr - 10); next_thr = t_real + THR_GAP
        # ---- altitude target and pitch
        if released: pitch_cmd = 1.5
        else:
            ramp = cfg.h_rel + cfg.descend_slope * (d - cfg.d_t - drop_est(cfg.h_rel, p.kt, False))
            far = min(cfg.alt_far, alt0)                      # hold what we have if already below the far altitude
            alt_tgt = max(cfg.h_rel, min(far, ramp))
            on_ramp = ramp < far and ramp > cfg.h_rel
            vs_ref = -cfg.descend_slope * p.kt * 0.0005144 if on_ramp else 0.0     # ft per game s along the ramp
            if p.alt > far + 30 and not on_ramp: vs_ref = -4.0                      # high at entry: come down gently to the far altitude
            pitch_cmd = M.aoa_deg(p.kt, stall_read) + cfg.kp * (alt_tgt - p.alt) + cfg.kd * (vs_ref - vs_game)
            pitch_cmd = max(-3.0, min(14.0, pitch_cmd))
        if t_real >= next_tap and abs(pitch_cmd - pitch) > 0.4:
            err = pitch_cmd - pitch
            rate = PITCH_UP_RATE if err > 0 else PITCH_DN_RATE
            dur = max(TAP_MIN, min(TAP_MAX, round(abs(err) / rate / 0.05) * 0.05))
            pitch += math.copysign(rate * dur * max(0.0, rng.gauss(1.0, world.tap_noise)), err); next_tap = t_real + dur + TAP_GAP
        # ---- integrate one tick
        dt = TICK_S * world.g / sub
        for _ in range(sub):
            stall_walk += rng.gauss(0, world.stall_noise * math.sqrt(dt) / 6.0)
            stall_walk = max(-25.0, min(25.0, stall_walk))
            p.step(dt, pitch, thr, brake, gear, stall=(91.0 if flaps else 120.0) + stall_walk)
            if p.landed: break
        t_real += TICK_S
        if not released: min_alt_before_rel = min(min_alt_before_rel, p.alt)
        if not released: stall_min_margin = min(stall_min_margin, p.kt - ((91.0 if flaps else 120.0) + stall_walk))
        if verbose and int(t_real / TICK_S) % 6 == 0:
            log.append("t=%5.1f d=%5.2f alt=%4.0f kt=%3.0f pitch=%4.1f cmd=%4.1f thr=%3d %s" % (t_real, p.d_km, p.alt, p.kt, pitch, pitch_cmd, thr, "REL" if released else ""))
        if p.landed:
            raw_sink = 1.6875 * p.kt * math.sin(math.radians(pitch - M.aoa_deg(p.kt, 91.0)))
            return dict(outcome="LAND", d=p.d_km, kt=p.kt, sink=-raw_sink, t=t_real, min_alt=min_alt_before_rel, stall_margin=stall_min_margin, log=log, released=released)
        if t_real > 600 or p.d_km < -3.0:
            return dict(outcome="LOST", d=p.d_km, kt=p.kt, alt=p.alt, t=t_real, log=log)


def verdict(r):
    """Safe landing = inside the box with room to stop, sink under half the Realistic limit... (limit 64)."""
    if r["outcome"] == "GA": return "GA"
    if r["outcome"] != "LAND": return "LOST"
    if r["d"] > 0.9: return "SHORT"          # < 0.1 km into the box: too close to the edge
    if r["d"] < -0.3: return "LONG"          # less than 0.7 km left; rollout ~0.2-0.5 km
    if r["sink"] > 45: return "HARD"
    if r["kt"] < 70: return "SLOW"           # outside the range the model was fitted on (human touchdowns 81-101 kt)
    return "OK"


def grid(cfg=Cfg(), g=2.46, stall_noise=0.0, seeds=3):
    res = []
    for alt0 in (150, 250, 400, 700):
        for kt0 in (200, 250, 280):
            for d0 in (23.0, 26.0):
                for flaps0 in (False, True):
                    for gear0 in (False, True):
                        if gear0 and not flaps0: continue
                        for s in range(seeds):
                            r = fly(alt0, kt0, d0, flaps0, gear0, cfg, World(g=g, stall_noise=stall_noise, seed=s))
                            r.update(entry=(alt0, kt0, d0, flaps0, gear0), verdict=verdict(r)); res.append(r)
    return res


def summarize(res, label):
    from collections import Counter
    c = Counter(r["verdict"] for r in res)
    ok = [r for r in res if r["verdict"] == "OK"]
    land = [r for r in res if r["outcome"] == "LAND"]
    ds = sorted(r["d"] for r in land)
    print(f"{label}: n={len(res)} " + " ".join(f"{k}={v}" for k, v in sorted(c.items())) +
          (f" | touchdown d km p5/med/p95 = {ds[len(ds)//20]:.2f}/{ds[len(ds)//2]:.2f}/{ds[-1 - len(ds)//20]:.2f}; sink max {max(r['sink'] for r in land):.0f}; min alt before release min {min(r['min_alt'] for r in land):.0f} ft; stall margin min {min(r['stall_margin'] for r in land):.0f} kt" if land else ""))
    return c


if __name__ == "__main__":
    summarize(grid(), "baseline g=2.46")
