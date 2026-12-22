"""Phases on synthetic closed-loop worlds (f19.pilot.phases): takeoff, landing, Maverick / photo attacks and the gun attack,
each in scenarios that exercise its branches; the world answers the keys (through the FakeControls adapter) and the
scenario's outcome is asserted (states reached, done, log lines). Until 2026-10-30 the same worlds also ran the old
scripts/phases.py side by side and compared every tick; that oracle is retired."""
import math
import types

import pytest

from pilot_worlds import apply_keys, move, pos, projectile, run_new, world
from f19.pilot.phases import Attack, GunAttack, Landing, Takeoff
from f19.pilot.phases._common import K, game_dist

T0, DT = 1_800_000_000.0, 0.25

def ticks(w, n, dt=DT, t0=T0):
    for i in range(n): yield t0 + i * dt, w


# ----------------------------------------------------------------------------------------------------------- takeoff
def takeoff_world(lose_first_brakes=False, stuck_throttle_ticks=0, accel_anyway=0.0):
    w = world(alt=0, spd=0, hdg=10.0, flags=0x08, throttle=0)
    lost = {"brakes": lose_first_brakes, "thr": stuck_throttle_ticks}
    def after(w, keys, t, ov):
        s, f = w["s"], w["f"]
        lose = lost["brakes"] and any(k[1] == "0" for k in keys if k[0] == "tap")
        if lose: lost["brakes"] = False
        if any(k[0] == "scan" for k in keys): lost["rolled"] = True
        if lost["thr"] and any(k[0] == "scan" for k in keys): lost["thr"] -= 1; keys = [k for k in keys if k[0] != "scan"]
        apply_keys(w, keys, lose=lose)
        if f["throttle"] >= 100 and not f["flags"] & 0x08: s["spd"] = min(320, s["spd"] + 6)
        elif accel_anyway and lost.get("rolled") and s["spd"] < 110: s["spd"] = min(110, s["spd"] + accel_anyway)
        if s["spd"] >= 110: s["alt"] = max(0, int(s["alt"] + f["pitch"] * 2.2)); f["pitch"] -= 0.35
        elif f["pitch"] > 0: f["pitch"] = max(0.0, f["pitch"] - 0.5)
        if f["throttle"] < 100 and s["spd"] > 200: s["spd"] -= 3
        move(w, DT)
    return w, after


@pytest.mark.parametrize("cruise_ft,lose,stuck", [(450, False, 0), (300, True, 0), (450, False, 20)])
def test_takeoff_flies(egame, cruise_ft, lose, stuck):
    w, after = takeoff_world(lose, stuck)
    new = Takeoff(190.0, cruise_ft)
    rep = run_new(new, ticks(w, 600), after=after)
    assert {"setup", "roll", "rotate", "climb"} <= set(rep.states) and new.done, rep.states
    print(f"takeoff cruise {cruise_ft}: {rep.ticks} ticks, {rep.n_keys} key events")


def steer(w, ov, rate=1.5):
    """Turn toward the override heading (at most `rate` deg a tick); roll follows the turn."""
    if "want" not in ov: w["f"]["roll"] = 0.0; return
    d = (ov["want"] - w["s"]["hdg"] + 180) % 360 - 180
    d = max(-rate, min(rate, d)); w["s"]["hdg"] = (w["s"]["hdg"] + d) % 360; w["f"]["roll"] = max(-20.0, min(20.0, 9 * d))


# ----------------------------------------------------------------------------------------------------------- landing
BASE, FIX = (10000.0, 10000.0), (10000.0, 10000.0 + 20 * 64)


def _landing_step(alt, km_past_base, xt=0.0, spd=140, flags=0x02):
    """One Landing.step on short final, northbound: km_past_base > 0 = that far past the base record (the aim point is 32 units short)."""
    from pilot_worlds import gamestate
    from f19.core.types import Action, FlightContext
    from f19.core.clock import ManualClock
    w = world(x=BASE[0] + xt, y=BASE[1] - km_past_base * K, alt=alt, spd=spd, hdg=0.0, flags=flags, throttle=50)
    ld = Landing(BASE, FIX)
    cmd = ld.step(gamestate(w), FlightContext(ManualClock(0.0)))
    return ld, cmd, Action


# ----------------------------------------------------------------------------------------------------------- attack
T_REC, TGT = 12, (20000.0, 20000.0)


def attack_world(mode, start_km=30.0, opp=2, b_seq=(32, 2, 6, T_REC), trackcam=0, station=0, loadout=None,
                 enter_works=True, kills_on_shot=2, lose_bay=0, photo_event=True, alt=450, pitch=3.0):
    """Flying north at the target from start_km south. B steps through b_seq; Enter fires the selected station's
    weapon (Maverick: count - 1 and a projectile in slot 1 that lives 6 ticks; the kills_on_shot-th one kills);
    the first lose_bay '8' taps are lost."""
    w = world(x=TGT[0], y=TGT[1] + start_km * 64, alt=alt, spd=190, hdg=0.0, pitch=pitch, flags=0x01, throttle=60,
              station=station, loadout=loadout, opp=opp, trackcam=trackcam)
    w["targets"] = {T_REC: (int(TGT[0]), int(TGT[1]), False)}
    st = dict(b=0, shots=0, lose=lose_bay, ttl=0)
    def after(w, keys, t, ov):
        f = w["f"]
        for k in keys:
            if k[0] == "tap" and k[1] == "b": f["locked"] = b_seq[st["b"] % len(b_seq)]; st["b"] += 1
            if k[0] == "tap" and k[1] == "8" and st["lose"]: st["lose"] -= 1; keys = [x for x in keys if x is not k]
            if k[0] == "tap" and k[1] == "enter" and enter_works and f["flags"] & 0x04:
                wpn, n = f["loadout"][f["station"]]
                if wpn == 5 and n > 0:
                    f["loadout"][f["station"]] = (5, n - 1); st["shots"] += 1; st["ttl"] = 6
                    w["events"].append((4, 0, f["station"], 0))
                if wpn == 16 and photo_event: w["events"].append((10, 0x80, T_REC, 0))
        apply_keys(w, keys)
        if st["ttl"]:
            st["ttl"] -= 1; w["projectiles"][1] = projectile(0x1B, st["ttl"] * 10)
            if st["ttl"] == 0 and st["shots"] == kills_on_shot:
                w["events"].append((1, 0x80, T_REC, 0)); w["targets"][T_REC] = (int(TGT[0]), int(TGT[1]), True)
        steer(w, ov, rate=3.0)
        move(w, DT)
    return w, after


def run_attack(mode, photo_km=None, **kw):
    w, after = attack_world(mode, **kw)
    new = Attack("primary", mode, TGT, T_REC, 14.0 if mode == "maverick" else None, photo_km)
    rep = run_new(new, ticks(w, 4000), after=after)
    return rep, new


@pytest.mark.parametrize("case", ["maverick_reshoot", "maverick_no_fire", "maverick_too_close", "photo_elite",
                                  "photo_veteran_no_bay", "no_lock_abandon", "no_weapon", "overfly"])
def test_attack_flies(egame, case):
    kw, mode = {}, "maverick"
    if case == "maverick_no_fire": kw = dict(enter_works=False)
    if case == "maverick_too_close": kw = dict(start_km=5.5, b_seq=(T_REC,))
    if case == "photo_elite": mode, kw = "photo", dict(opp=3, lose_bay=1, alt=250, pitch=3.0, photo_km=2.0)
    if case == "photo_veteran_no_bay": mode, kw = "photo", dict(lose_bay=10 ** 6, alt=250, photo_km=1.0)
    if case == "no_lock_abandon": kw = dict(b_seq=(32, 2), start_km=8.0)
    if case == "no_weapon": kw = dict(loadout=[(17, 1), (0, 4), (0, 4), (0, 4)])
    if case == "overfly": mode = "overfly"
    rep, new = run_attack(mode, **kw)
    assert new.done, (rep.states, new.log)
    want = {"maverick_reshoot": ["prep", "track", "fire", "close", "result", "fire", "close", "result", "away"],
            "maverick_no_fire": None,
            "maverick_too_close": ["prep", "away"],
            "photo_elite": ["prep", "track", "photo", "close", "away"],
            "photo_veteran_no_bay": ["prep", "track", "photo", "close", "away"],
            "no_lock_abandon": ["prep"], "no_weapon": ["prep"], "overfly": ["prep", "past"]}[case]
    if want is None:
        assert {"fire", "close", "result", "away"} <= set(rep.states) and any("did NOT fire" in x for x in new.log), new.log
    else: assert rep.states == want, (rep.states, new.log)
    print(f"attack {case}: {rep.ticks} ticks, {rep.n_keys} key events, log {new.log}")


# ----------------------------------------------------------------------------------------------------------- gun
G_REC, G_T = 7, (30000.0, 30000.0)


def gun_world(start_km=10.0, rounds=650, kill_pass=2, repeat=True, alt=450, low_first=False, sink=1.0):
    """Run-in at 450 ft, 300 kt toward a ground target (2026-11-12 pass: sensitivity 1 -> 2 for the dive and back, the loops' Ins is
    instant here). Pitch follows the taps (6 deg/s held, nose-up held in the pull);
    the dive sinks at the pitch; bullets every tick while the trigger is held (repeat=False: only on a fresh press);
    the site dies at the end of pass kill_pass; low_first: no climb until the first extension (not set up at the push)."""
    w = world(x=G_T[0], y=G_T[1] + start_km * 64, alt=200 if low_first else alt, spd=300, hdg=0.0, pitch=0.0, flags=0x01,
              throttle=70, gun=(rounds, 4, 20), sens=1)
    w["targets"] = {G_REC: (int(G_T[0]), int(G_T[1]), False)}
    st = dict(held=False, passes=0, prev="")
    def after(w, keys, t, ov):
        s, f = w["s"], w["f"]
        fresh = False
        for k in keys:
            if k == ("down", "bs"): st["held"] = True; fresh = True
            if k == ("up", "bs"): st["held"] = False
            if k == ("down", "down"): st["pull"] = True
            if k == ("up", "down"): st["pull"] = False
        apply_keys(w, keys)
        if st.get("pull"): f["pitch"] += 6.0 * DT * 2
        rounds, fs, ns = w["gun"]
        if st["held"] and (repeat or fresh): w["gun"] = (max(0, rounds - 10), fs, ns)
        if ref[0].state == "check" and st["prev"] != "check": st["passes"] += 1
        if ref[0].state == "check" and st["passes"] >= kill_pass:
            w["targets"][G_REC] = (int(G_T[0]), int(G_T[1]), True)
        st["prev"] = ref[0].state
        w["sens"] = ov.get("sens", 1)                                  # the loops press Ins toward Command.sens (default 1)
        steer(w, ov, rate=2.0)
        if ref[0].state not in ("dive", "pull"):
            f["pitch"] += max(-1.0, min(1.0, -f["pitch"]))
            if ref[0].state != "runin": st["climb"] = True
            tgt = ov.get("alt", 450)
            if st.get("climb") or not low_first: s["alt"] += int(max(-20, min(20, tgt - s["alt"])))
        else:
            s["alt"] = max(0, int(s["alt"] + sink * 250 * 0.5144 * 3.281 * 2.5 * DT * math.sin(math.radians(f["pitch"]))))
        move(w, DT)
    ref = [None]
    return w, after, ref


@pytest.mark.parametrize("case", ["kill_on_pass2", "three_passes", "no_repeat", "not_set_up", "gun_empty"])
def test_gun_attack_flies(egame, case):
    kw = dict(kill_on_pass2={}, three_passes=dict(kill_pass=99), no_repeat=dict(repeat=False, kill_pass=1, sink=0.25),
              not_set_up=dict(low_first=True, kill_pass=1), gun_empty=dict(rounds=5))[case]
    w, after, ref = gun_world(**kw)
    new = GunAttack(G_REC, G_T)
    ref[0] = new
    rep = run_new(new, ticks(w, 6000), after=after)
    assert new.done, (rep.states, new.log)
    seen = set(rep.states)
    need = {"kill_on_pass2": {"runin", "arm", "dive", "pull", "check", "extend", "turn"}, "three_passes": {"arm", "dive", "pull", "check", "turn"},
            "no_repeat": {"arm", "dive", "pull", "check"}, "not_set_up": {"runin", "extend", "turn", "arm", "dive", "check"}, "gun_empty": {"runin"}}[case]
    assert need <= seen, (rep.states, new.log)
    kinds = {k if k[0] in ("down", "up") else (k[0], k[1]) for k in rep.keys}
    if case in ("kill_on_pass2", "three_passes", "no_repeat", "not_set_up"):
        assert {("down", "bs"), ("up", "bs"), ("down", "down"), ("up", "down")} <= kinds, kinds
        assert ("tap", "down") in kinds or ("tap", "up") in kinds, kinds        # band taps in the dive
    if case == "no_repeat":                                                       # pulse: re-press while held
        assert any(a == ("up", "bs") and b == ("down", "bs") for a, b in zip(rep.keys, rep.keys[1:])), rep.keys
    print(f"gun {case}: {rep.ticks} ticks, {rep.n_keys} key events, states {rep.states}, log {new.log}")


def test_photo_run_at_700_ft_has_a_firing_point():
    """First --auto flight 2026-10-27 (Veteran, 700 ft, 6.5 deg nose up): the photo score bottomed at 207 against 0.8 x 256 = 205, so
    no frame was ever fired although the game's own window (score < 256) was open from 3.5 km to 1 km."""
    from f19.core.types import Attitude, GameState, Position, Systems
    from f19.pilot.phases.attack import Attack
    T = (17352.0, 22200.0)
    a = Attack("primary", "photo", T, 2, 14.0, 2.0)
    def score(r):
        p = (T[0] - r * 0.9, T[1] - r * 0.4)
        st = GameState(t=0.0, pos=Position(p[0], p[1], 702), att=Attitude(114.0, pitch=6.5), speed_kt=190.0, systems=Systems(flags=0x205), opp=2)
        return a.photo_score(st, p)
    best = min(score(r)[0] for r in range(40, 400, 10))
    budget = score(100)[1]
    assert budget == 256 and best > 0.75 * budget                       # the 0.8 trigger had ~no margin (207 vs 205 in the flight)
    assert best < min(0.92 * budget, budget - 20)                       # the new one can


def test_photo_retries_until_photographed(egame, monkeypatch):
    """2026-10-28 Prague: one frame was taken, the game did not count it, the bay shut and the primary was lost. Now Enter is
    pressed every FRAME_RETRY_S until the event log shows the target photographed, and the bay stays open meanwhile."""
    monkeypatch.setattr(Attack, "CONFIRM_PHOTO", True)
    from pilot_worlds import FakeControls, FlightContext, ManualClock, gamestate, new_ov

    def fly(photo_event):
        w, after = attack_world("photo", photo_event=photo_event, alt=250)
        a = Attack("primary", "photo", TGT, T_REC, None, 2.0)
        ctx = FlightContext(ManualClock(0.0)); ctrl = FakeControls(ctx); enters = 0
        for t, w_ in ticks(w, 4000):
            ctx.clock.set(t); st = gamestate(w_); cmd = a.step(st, ctx); keys = ctrl.apply(cmd, st, t)
            enters += sum(1 for k in keys if k[:2] == ("tap", "enter"))
            after(w_, keys, t, new_ov(cmd))
            if a.done: break
        return a, enters
    a, enters = fly(photo_event=False)               # the game never counts a frame: keep clicking until the photo point is passed
    assert enters >= 3 and a.done, (enters, a.log)
    assert any("not photographed" in l for l in a.log) and not a.photographed
    a, enters = fly(photo_event=True)                # counted at once: one frame, then the bay shuts
    assert enters == 1 and a.photographed and any("photographed after 1 frame" in l for l in a.log), (enters, a.log)


@pytest.mark.parametrize("photo_event", [True, False])
def test_photo_run_pulls_up_over_the_target(egame, monkeypatch, photo_event):
    """2026-10-29 Kolobrzeg / Katowice: the run flew on at 250 ft into the Tank Farm (END: 'flying into that hill'). Inside
    CLEAR_KM the run ends photographed or not, the plane is told to climb CLEAR_UP_FT, and Attack keeps control until it is
    CLEAR_PAST_KM past the target."""
    monkeypatch.setattr(Attack, "CONFIRM_PHOTO", True); monkeypatch.setattr(Attack, "CLEAR_PASS", True)
    from pilot_worlds import FakeControls, FlightContext, ManualClock, gamestate, new_ov

    w, after = attack_world("photo", photo_event=photo_event, alt=250)
    a = Attack("primary", "photo", TGT, T_REC, None, 2.0)
    ctx = FlightContext(ManualClock(0.0)); ctrl = FakeControls(ctx); climbs = []; done_km = None
    for t, w_ in ticks(w, 4000):
        ctx.clock.set(t); st = gamestate(w_); cmd = a.step(st, ctx); keys = ctrl.apply(cmd, st, t)
        km = game_dist(st.xy, TGT) / K
        if cmd.alt is not None: climbs.append((km, cmd.alt))
        after(w_, keys, t, new_ov(cmd))
        if a.done: done_km = km; break
    assert climbs and all(km < Attack.CLEAR_KM + 0.3 for km, _ in climbs[:1]), climbs[:3]
    assert {alt for _, alt in climbs} == {250 + Attack.CLEAR_UP_FT}
    assert done_km is not None and done_km >= Attack.CLEAR_PAST_KM, done_km     # held until past the target
    assert any(l.startswith("pull-up over the target") for l in a.log)
    assert a.photographed == photo_event


def test_go_around_climb_out_flies_by_pitch_wings_level_with_the_sink_guard():
    """2026-11-07 crash (pilot KIA): from 30 ft the 500 ft hold with vs_max 10 pushed the nose down at 60 / 107 ft and the centreline turn went on."""
    ld, cmd, _ = _landing_step(alt=22, km_past_base=1.05, xt=-21.0)              # 21 units left of the line: the go-around of that flight
    assert ld.state == "go-around"
    assert cmd.pitch_ctl and cmd.vs_target == Landing.GA_CLIMB_VS and cmd.pitch_floor == Landing.GA_PITCH_FLOOR
    assert cmd.sink_guard and cmd.vs_max is None and cmd.heading == 0.0          # wings level on its own heading, not the centreline
    assert cmd.throttle_max                                                       # full power every tick (run 3: 40 % after the entry tap)
    from pilot_worlds import gamestate
    from f19.core.types import FlightContext
    from f19.core.clock import ManualClock
    ld.state = "go-around"
    w = world(x=BASE[0], y=BASE[1] - 1.5 * K, alt=320, spd=300, hdg=3.0, flags=0x02, throttle=100)
    cmd = ld.step(gamestate(w), FlightContext(ManualClock(1.0)))                  # above GA_SAFE_FT: the 500 ft hold, still guarded
    assert cmd.alt == 500 and cmd.vs_max == 10.0 and not cmd.pitch_ctl and cmd.pitch_floor is None and cmd.sink_guard and cmd.throttle_max


# ------------------------------------------------------------------------------------------------------------ carrier
def test_carrier_takeoff_power_then_flaps_then_brakes():
    """Deck at 128 ft, brakes on: Shift+= first, flaps, and only then the brake (2026-11-03; not flown)."""
    from f19.core.types import Action, Toggle
    w = world(alt=128, spd=0, hdg=185.6, flags=0x08, throttle=0)
    new, order = Takeoff(190.0, 450, carrier=True), []
    def after(w, keys, t, ov):
        for k in keys:
            if k[0] == "scan": order.append("power")
            if k[0] == "tap" and k[1] == "9": order.append("flaps")
            if k[0] == "tap" and k[1] == "0": order.append("brakes")
        apply_keys(w, keys)
        s, f = w["s"], w["f"]
        if f["throttle"] >= 100 and not f["flags"] & 0x08: s["spd"] = min(320, s["spd"] + 12)
        if s["spd"] >= 110: s["alt"] = max(128, int(s["alt"] + f["pitch"] * 2.2)); f["pitch"] -= 0.35
        move(w, DT)
    rep = run_new(new, ticks(w, 600), after=after)
    assert order[:3] == ["power", "flaps", "brakes"], order
    assert {"setup", "roll", "rotate", "climb"} <= set(rep.states)


def test_carrier_takeoff_heights_are_above_the_deck():
    from pilot_worlds import gamestate
    from f19.core.types import FlightContext
    from f19.core.clock import ManualClock
    w = world(alt=128 + 100, spd=150, hdg=185.6, flags=0x02, throttle=100)       # 100 ft above the deck: gear up now
    tk = Takeoff(190.0, 450, carrier=True); tk.state = "climb"
    cmd = tk.step(gamestate(w), FlightContext(ManualClock(0.0)))
    assert any(getattr(a, "action", a).name == "GEAR_TOGGLE" for a in cmd.actions)


def test_go_around_keeps_the_gear_down_while_low_and_sinking():
    # 2026-11-03 (nav 1793725971): the carrier go-around retracted the gear at 28 ft, still sinking, and touched the deck gear-up (crash code 5)
    from pilot_worlds import gamestate
    from f19.core.types import Action, FlightContext
    from f19.core.clock import ManualClock

    def gear_actions(alts):
        ld, clock = Landing(BASE, FIX), ManualClock(0.0)
        ld.state, acts = "go-around", []
        for n, alt in enumerate(alts):
            clock.set(n * 0.5)
            w = world(x=BASE[0], y=BASE[1] - 1.5 * K, alt=alt, spd=140, hdg=0.0, flags=0x02, throttle=100)
            acts += [getattr(a, 'action', a) for a in ld.step(gamestate(w), FlightContext(clock)).actions]
        return acts
    assert Action.GEAR_TOGGLE not in gear_actions([60, 55, 50, 45, 40])           # sinking
    assert Action.GEAR_TOGGLE not in gear_actions([40, 50, 60, 70, 80])           # climbing but low
    assert Action.GEAR_TOGGLE in gear_actions([120, 130, 140, 150, 160])          # climbing and high


def test_gun_attack_logs_each_new_ground_impact_against_the_ccip():
    """Calibration log (2026-11-03): one line per NEW ground impact (alt < 0), its miss to the target, IN inside the kill radius, and the CCIP then."""
    from types import SimpleNamespace as NS
    g = GunAttack(G_REC, (1000.0, 2000.0))
    st = lambda imp: NS(gun_impact=imp)
    g.preds = [(0.0, (1010.0, 2000.0, 90.0), 10.0), (1.0, (1004.0, 2000.0, 90.0), 4.0)]
    g._log_impact(st((1003, 2000, -12, 0)), 1.2, 1.0, 5, (1004.0, 2000.0, 90.0), 4.0, 6)
    assert len(g.log) == 1 and "gun impact (1003,2000) 3.0 u from the target (kill radius 6) - IN" in g.log[0] and "CCIP then" in g.log[0], g.log
    g._log_impact(st((1003, 2000, -12, 0)), 1.4, 1.0, 5, None, None, 6)              # the same impact again: nothing new
    g._log_impact(st((1050, 2000, 300, 0)), 1.6, 1.0, 5, None, None, 6)              # not a ground impact (alt >= 0): ignored
    g._log_impact(st(None), 1.8, 1.0, 5, None, None, 6)                              # not read: ignored
    assert len(g.log) == 1
    g._log_impact(st((1040, 2000, -3, 0)), 2.0, 1.0, 5, None, None, 6)
    assert len(g.log) == 2 and "40.0 u from the target" in g.log[1] and "IN" not in g.log[1]
    g._log_impact(st((1001, 2000, 0, 4)), 2.2, 1.0, 5, None, None, 6)               # the kill: alt 0, cooldown set
    assert len(g.log) == 3 and "KILL (cooldown 4)" in g.log[2] and "IN" in g.log[2]


def test_fly_leg_reports_the_leg_speed_but_not_on_runway_legs():
    from f19.pilot.phases import FlyLeg
    f = FlyLeg()       # speed_kt on a point is the setting from it on: the leg ending at point i flies point i-1's
    f.wps = [((0, 0), "A", {"speed_kt": 310}), ((1, 1), "B", {"speed_kt": 190, "kind": "cruise"}), ((2, 2), "C", {"kind": "approach"}),
             ((3, 3), "D", {"kind": "cruise"})]
    assert f.leg_speed(1) == 310 and f.leg_speed(2) is None and f.leg_speed(3) is None


def test_go_around_flies_a_circuit_then_a_new_approach():
    """2026-11-06 Rhein-Main: a go-around ended the autopilot at 405 ft. Now: circuit past the approach fix, then approach again."""
    from pilot_worlds import gamestate
    from f19.core.types import Action, FlightContext
    from f19.core.clock import ManualClock
    c = ManualClock(0.0); ld = Landing(BASE, FIX); ld.state = "go-around"
    def step(alt, y, t, hdg=0.0, flags=0x02):
        c.set(t); w = world(x=BASE[0], y=y, alt=alt, spd=230, hdg=hdg, flags=flags, throttle=100)
        return ld.step(gamestate(w), FlightContext(c))
    cmd = step(405, BASE[1] - 2 * K, 0.0)                              # climbing out past the runway (northbound)
    assert ld.state == "circuit" and not ld.done and any("circuit 1 of 3" in e for e in cmd.events)
    cmd = step(480, BASE[1] - 3 * K, 1.0, flags=0x02 | 0x01)            # flaps down: raised; out to the downwind point (18 km out, 6 km to the side)
    assert Action.FLAPS_TOGGLE in [getattr(a, "action", a) for a in cmd.actions] and cmd.speed_kt == ld.APPROACH_KT
    assert 90 < cmd.heading < 180 and cmd.rate_cap == ld.CIRCUIT_RATE
    for n in range(2, 4):                                                # three circuits, then the old hand-back
        ld.state = "go-around"; step(450, BASE[1] - 2 * K, 100.0 + n)
        assert ld.state == "circuit"
    ld.state = "go-around"; cmd = step(450, BASE[1] - 2 * K, 200.0)
    assert ld.done and any("handing back" in e for e in cmd.events)
