"""Report-only: which radar sites the planned route is still exposed to would be cheaper to shoot with the gun than to live with.

  python -m f19.planner.kill_options <plan_dir> [--war N] [--kill-p P]     plan the dir (as `python -m f19.planner` does) and print the table

NOT used by the router, the route or report.txt (2026-11-03: phase 4 of the preemptive-kill plan; the router is untouched, so the golden
runs do not change). It compares, per SAM site the alert sim lists:
  stay      = the expected seen pulses the planned route still takes from that site x the router's own price of a pulse (w_pulse, transit km).
              A LOWER bound on what a kill saves: the detours the router already flew to dodge the site are not counted.
  kill      = the gun attack flown at the pilot's turn rate from the route's nearest point: turn onto the site, dive (1500 ft, then down to 300 ft over
              the last 7 km), extend 8 km, then (E[passes] - 1) x turn back + dive + extend, then back to the route 25 km on; E[passes] = 1 / KILL_P.
              Extra km = that path less the route it replaces; the pulses of every leg (the TURNS are side-on, where a pulse radar sees us) x w_pulse.
              Guns need no bay and no loadout.
2026-11-03 correction: the first version priced only the straight run-in, where a pulse radar sees nothing (head-on / going away: Cottbus SA-11
-31 at 12 km and 7 km, 1500 ft), and so called every pulse radar free to attack. The turns are side-on (+28 to +45).
Cold War (war 0): kills pay nothing and are penalised (not decoded: the user's report), so no candidate is proposed.
UNMEASURED: TURN_RATE_DEG_S and TURN_BANK_DEG (the pilot's turn at 250 kt), KILL_P (one pass kills; flights: SA-13 killed on the first pass, SA-10 survived 20 bullets), the pass speed, and the SAM launch
risk of a pass (flagged when the pass takes >= LAUNCH_PULSES pulses: at Veteran 64 alert per seen pulse, launches above 0xC0). Elite untested.
"""
import argparse, json, math, sys
from pathlib import Path

import numpy as np

from f19.rules import engagement as E

from .radar import GROUND_KMH_PER_KT, QUIET_PULSE_S
from .world import K

ENTRY_FT, PASS_FT, DIVE_KM, ENTRY_KM = 1500.0, 300.0, 7.0, 12.0     # GunAttack.ENTRY_FT, the cease height, the bullet reach, where the dive starts
EXTEND_KM, EXTEND_FT, PASS_KT = 8.0, 450.0, 250.0                      # GunAttack.EXTEND_KM; the plane climbs after the pass; the pass speed (placeholder)
TURN_RATE_DEG_S, TURN_BANK_DEG = 3.0, 35.0                             # the pilot's fast turn (FighterWatch.RATE); bank for it at 250 kt (placeholder: sets EMV)
REJOIN_KM, STEP_KM, OVER_KM = 25.0, 0.5, 0.5                            # the route point flown back to; path step; "over the site" within this
KILL_P, LAUNCH_PULSES = 0.5, 3.5
SAM_RADAR_CATEGORY = 2                                                 # for the kill points (.WLD category of a SAM Radar)
OTH_KIND = 21                                                          # alertsim: OTH radar (no SAM, not a gun target here)


def _alt_at(d_km, cruise_ft):
    """Pass altitude with d_km still to go to the site: cruise until the dive starts, ENTRY_FT, then down to PASS_FT over the bullet reach."""
    if d_km > ENTRY_KM: return cruise_ft
    if d_km >= DIVE_KM: return ENTRY_FT
    return PASS_FT + (ENTRY_FT - PASS_FT) * d_km / DIVE_KM


def _pursue(goal, pos, hdg, cruise_ft, stop_km, over=True, max_steps=400):
    """Fly from pos (units) on heading hdg (rad, 0 = north, clockwise) toward goal at the pilot's turn rate until within stop_km.
    Returns (points dict of arrays x, y, ux, uy, alt, roll, km), end pos, end heading. over: the altitude follows _alt_at(distance to goal)."""
    R = PASS_KT * 0.514444 * (180 / math.pi) / TURN_RATE_DEG_S / 1000.0      # km (true speed ~ indicated for this estimate)
    pos = np.array(pos, float); out = []
    for _ in range(max_steps):
        d = math.hypot(*(goal - pos)) / K
        if d <= stop_km: break
        want = math.atan2(goal[0] - pos[0], -(goal[1] - pos[1]))
        dh = (want - hdg + math.pi) % (2 * math.pi) - math.pi
        step = min(STEP_KM, d)
        turn = max(-step / R, min(step / R, dh)); hdg += turn
        u = np.array([math.sin(hdg), -math.cos(hdg)]); pos = pos + u * step * K
        out.append((pos[0], pos[1], u[0], u[1], _alt_at(d, cruise_ft) if over else cruise_ft, TURN_BANK_DEG if abs(turn) > 1e-6 and abs(dh) > 0.02 else 0.0, step))
    return _pack(out), pos, hdg


def _straight(pos, hdg, km, alt):
    u = np.array([math.sin(hdg), -math.cos(hdg)]); n = max(1, int(round(km / STEP_KM))); pos = np.array(pos, float)
    out = []
    for _ in range(n):
        pos = pos + u * (km / n) * K; out.append((pos[0], pos[1], u[0], u[1], alt, 0.0, km / n))
    return _pack(out), pos, hdg


def _pack(rows):
    a = np.array(rows, float).reshape(-1, 7)
    return dict(x=a[:, 0], y=a[:, 1], ux=a[:, 2], uy=a[:, 3], alt=a[:, 4], roll=a[:, 5], km=a[:, 6])


def _pulses(radar, seg, n):
    """Expected seen pulses of site n over a path segment."""
    if not len(seg["km"]): return 0.0
    m = radar.margins(seg["x"], seg["y"], seg["ux"], seg["uy"], np.full(len(seg["km"]), PASS_KT), seg["alt"], seg["roll"], False)[n]
    s_per_km = 3600.0 / (PASS_KT * GROUND_KMH_PER_KT)
    return float(((m > -radar.M) * radar.duty / QUIET_PULSE_S * s_per_km * seg["km"]).sum())


def pass_plan(radar, n, site, pos, hdg, cruise_ft, rejoin, passes):
    """The flown gun attack on site n from the route at pos / hdg (rad): turn onto the site, dive, extend, (passes - 1) x turn back + dive +
    extend, then back to the route point `rejoin`. -> dict(pulses, first_pulses, km, segs)."""
    first, p, h = _pursue(site, pos, hdg, cruise_ft, OVER_KM)
    ext, p, h = _straight(p, h, EXTEND_KM, EXTEND_FT)
    again, p2, h2 = _pursue(site, p, h, cruise_ft, OVER_KM)
    ext2, p2, h2 = _straight(p2, h2, EXTEND_KM, EXTEND_FT)
    back, _, _ = _pursue(rejoin, p2 if passes > 1 else p, h2 if passes > 1 else h, EXTEND_FT, 2.0, over=False)
    k = max(0.0, passes - 1.0)
    P = lambda s: _pulses(radar, s, n)
    L = lambda s: float(s["km"].sum())
    first_pulses = P(first) + P(ext)
    return dict(first_pulses=first_pulses, pulses=first_pulses + k * (P(again) + P(ext2)) + (P(back)),
                km=L(first) + L(ext) + k * (L(again) + L(ext2)) + L(back), approach_pulses=P(first), turn_back_pulses=P(again) + P(ext2), exit_pulses=P(back))


def options(pl, best, sim, war=None, kill_p=KILL_P):
    """One row per alertsim site the route is exposed to."""
    W, RM, P = pl.W, pl.RM, pl.P
    war = W.war if war is None else war
    steps = best["fuel"]["steps"]
    if not steps or not RM.R: return []
    X = np.array([s["xy"][0] for s in steps]); Y = np.array([s["xy"][1] for s in steps])
    U = np.array([s["u"] for s in steps]); kt = np.array([s["kt"] for s in steps], float)
    alt = np.array([s["alt"] for s in steps], float); roll = np.array([s["bank"] for s in steps])
    bay = np.array([s["bay"] for s in steps]); km = np.array([s["km"] for s in steps])
    cum = np.cumsum(km)
    M = RM.margins(X, Y, U[:, 0], U[:, 1], kt, alt, roll, bay)
    s_per_km = 3600.0 / (kt * GROUND_KMH_PER_KT)
    w_pulse = pl.router.w_pulse
    rows = []
    for n, (site, _, kind, name) in enumerate(RM.R):
        seen = M[n] > -RM.M
        if not seen.any(): continue
        route_pulses = float((seen * RM.duty / QUIET_PULSE_S * s_per_km * km).sum())
        d = np.hypot(X - site[0], Y - site[1]) / K; j = int(d.argmin())
        r = int(min(len(steps) - 1, np.searchsorted(cum, cum[j] + REJOIN_KM)))
        passes = 1.0 / kill_p
        hdg = math.atan2(U[j][0], -U[j][1])
        fp = pass_plan(RM, n, site, (X[j], Y[j]), hdg, float(alt[j]), np.array([X[r], Y[r]]), passes)
        extra_km = max(0.0, fp["km"] - float(cum[r] - cum[j]))
        kill_km = extra_km + fp["pulses"] * w_pulse
        stay_km = route_pulses * w_pulse
        rows.append(dict(site=name, kind=int(kind), killable=int(kind) != OTH_KIND, near_km=float(d[j]), route_pulses=route_pulses, stay_km=stay_km,
                         pass_pulses=fp["pulses"], first_pass_pulses=fp["first_pulses"], approach_pulses=fp["approach_pulses"], passes=passes, extra_km=extra_km,
                         kill_km=kill_km, launch_risk=fp["first_pulses"] >= LAUNCH_PULSES, points=E.ground_kill_points(war, SAM_RADAR_CATEGORY)))
    war_ok = E.may_engage(war)
    for r in rows:
        r["verdict"] = ("no: " + ("war 0, kills pay nothing and are penalised" if not war_ok else "not a gun target") if not (war_ok and r["killable"])
                        else "kill" if r["kill_km"] < r["stay_km"] else "stay")
    return sorted(rows, key=lambda r: -r["stay_km"])


def lines(pl, best, sim, war=None, kill_p=KILL_P):
    W = pl.W; war = W.war if war is None else war
    rows = options(pl, best, sim, war, kill_p)
    head = [f"KILL OPTIONS (report only, not planned; gun pass, ROE {war}, kill chance per pass {kill_p:.0%} UNMEASURED, costs in transit km, one seen pulse = {pl.router.w_pulse:.1f} km):"]
    if W.war != W.roe: head.append(f"  !! settings war {W.war} and roe {W.roe} differ; kill points use war {war}")
    if not rows: return head + ["  no site sees the planned route"]
    head.append("  site                    near km  route pulses  stay km | pass pulses (approach)  extra km  kill km  pts | verdict")
    for r in rows:
        head.append(f"  {r['site']:22} {r['near_km']:8.1f} {r['route_pulses']:13.2f} {r['stay_km']:8.1f} | {r['pass_pulses']:11.2f} ({r['approach_pulses']:4.2f}) {r['extra_km']:9.1f} {r['kill_km']:8.1f} "
                    f"{r['points']:4d} | {r['verdict']}" + ("  (launch possible in the pass)" if r["launch_risk"] else ""))
    head.append("  stay = pulses the route still takes (lower bound: the router's own detours are not counted); kill = the flown path's extra km + its pulses (turns included).")
    return head


def main(argv=None):
    ap = argparse.ArgumentParser(); ap.add_argument("plan_dir"); ap.add_argument("--spec", default="plan.json")
    ap.add_argument("--war", type=int, default=None, help="ROE to price the kills at (default: the plan's)"); ap.add_argument("--kill-p", type=float, default=KILL_P)
    a = ap.parse_args(argv); D = Path(a.plan_dir)
    from .api import plan_mission, resolve_takeoff_heading
    from .cli import load_mission
    spec = json.load(open(D / a.spec)); mission = load_mission(spec, D)
    res = plan_mission({**spec, "takeoff_heading": resolve_takeoff_heading(spec, mission)}, mission, str(D))
    print("\n".join(lines(res.planner, res.best, res.sim, a.war, a.kill_p)))


if __name__ == "__main__":
    main()
