"""The speed-first landing (docs/design/landing_redesign.md): the rules, the commands, and a closed loop on the fitted model.

The closed-loop world integrates the game's own laws (f19.rules.landing_profile: sink 1.69 kt sin(pitch - AoA), speed lag toward the thrust
target) and applies the Command the way Controls / SpeedHold do (pitch_deg taps 5.6 up / 2.4 down deg per s, 10 % throttle steps every 3 s).
It is a regression test for the control law, not evidence the laws are right: the model was checked against recorded landings
(research/landing_sim.py, design doc sections 5-7). Nothing here has flown.
"""
import math

import pytest

from pilot_worlds import gamestate, world
from f19.core.clock import ManualClock
from f19.core.types import Action, FlightContext, Toggle
from f19.pilot.phases import Landing
from f19.rules import landing_profile as LP

K = 64.0
BASE, FIX = (10000.0, 10000.0), (10000.0, 10000.0 + 20 * 64)
DT = 0.33                                       # real s per tick
G = 2.46


# ------------------------------------------------------------------------------------------------------------- rules
def test_level_flight_needs_pitch_equal_to_the_aoa_and_it_rises_as_speed_bleeds():
    assert LP.aoa_deg(253, 118) == pytest.approx(3.65, abs=0.1) and LP.aoa_deg(181, 118) == pytest.approx(6.8, abs=0.1)   # the 15:49 dive: 3.7 -> 7 deg
    assert LP.aoa_deg(279, 91) == pytest.approx(1.27, abs=0.05)                                                           # the recorded ds:6616 at the Leck start


def test_drop_distance_matches_the_human_drops_and_the_table():
    for alt, kt in ((65, 149), (86, 149), (86, 141), (76, 139)):                       # the recorded drops: 0.34-0.41 km
        assert 0.30 <= LP.drop_distance_km(alt, kt, stall=91) <= 0.56, (alt, kt)     # the model is 0.03-0.15 km long at a fixed 1.5 deg pitch
    assert LP.drop_distance_km(40, 110) < LP.drop_distance_km(80, 125) < LP.drop_distance_km(130, 155)
    assert LP.drop_distance_km(80, 125, brake=True) < LP.drop_distance_km(80, 125)
    assert 70 < LP.drop_touchdown_kt(80, 125) < 110


def test_throttle_steps_bracket_the_target_speed():
    assert LP.throttle_steps(128, True) == (30, 40) and LP.throttle_steps(150, True) == (40, 50)


# ---------------------------------------------------------------------------------------------------------- commands
def _step(ld, alt, to_aim_km, spd=150, flags=0x02, xt=0.0, pitch=5.0, t=0.0, stall=88, clock=None):
    clock = clock or ManualClock(0.0); clock.set(t)
    w = world(x=BASE[0] + xt, y=ld.aim[1] + to_aim_km * K, alt=alt, spd=spd, hdg=0.0, pitch=pitch, flags=flags, throttle=40)
    w["f"]["stall"] = stall
    return ld.step(gamestate(w), FlightContext(clock))


def _acts(cmd): return [getattr(a, "action", a) for a in cmd.actions]


def test_hand_over_configures_the_plane_and_flies_pitch_not_vertical_speed():
    ld = Landing(BASE, FIX)
    cmd = _step(ld, 260, 21.0, spd=250, flags=0x01, pitch=3.0)
    assert Action.FLAPS_TOGGLE in _acts(cmd) and Action.GEAR_TOGGLE not in _acts(cmd)         # flaps at once, gear only inside GEAR_KM
    assert cmd.speed_kt == pytest.approx(Landing.V_FAR) and cmd.thr_floor == Landing.THR_FLOOR  # bleed toward 150 kt, never under 30 %
    assert cmd.sink_guard and cmd.pitch_ctl is None and cmd.vs_target is None and cmd.alt_cap is None
    cmd = _step(ld, 260, 6.0, spd=165, flags=0x03, t=1.0)                        # flaps down, gear still up (bit 0 = gear UP)
    assert Action.GEAR_TOGGLE in _acts(cmd)


def test_pitch_command_follows_the_aoa_and_nose_down_taps_are_scaled():
    ld = Landing(BASE, FIX)
    c = ManualClock(0.0)
    cmd = _step(ld, 260, 20.0, spd=250, pitch=0.0, clock=c)                                    # level needs ~3.6 deg (stall 118 flaps up)... flaps down: 88
    want = LP.aoa_deg(250, 88)
    assert cmd.pitch_deg == pytest.approx(0.0 + (min(14, want) - 0.0), abs=0.6) and cmd.pitch_tol == Landing.P_TOL
    cmd = _step(ld, 260, 20.0, spd=250, pitch=9.0, t=5.0, clock=c)                             # too much nose up: a nose-down tap, scaled 2.5x
    assert cmd.pitch_deg is not None and cmd.pitch_deg < 9.0 - 2.5 * 0.4
    cmd = _step(ld, 260, 20.0, spd=250, pitch=9.0, t=5.1, clock=c)                             # taps are spaced
    assert cmd.pitch_deg == 9.0                                                                  # zero error: no tap (and AltitudeHold stays silent)


def test_release_idles_the_throttle_and_stops_the_sink_guard():
    ld = Landing(BASE, FIX)
    d = LP.drop_distance_km(80, 128, False, Landing.DROP_PITCH, 88)
    cmd = _step(ld, 80, d + 0.2, spd=128)
    assert ld.state == "approach" and Action.THROTTLE_IDLE not in _acts(cmd)
    cmd = _step(ld, 80, d - 0.02, spd=128, t=1.0)
    assert ld.state == "drop" and Action.THROTTLE_IDLE in _acts(cmd) and any("release" in e for e in cmd.events)
    cmd = _step(ld, 60, 0.2, spd=120, t=2.0)
    assert ld.state == "drop" and not cmd.sink_guard and cmd.pitch_deg is None or cmd.pitch_deg is not None   # the drop is committed
    assert cmd.sink_guard is not True


def test_too_high_at_the_release_point_goes_around_early():
    ld = Landing(BASE, FIX); ld.far_alt = 300.0
    cmd = _step(ld, 220, LP.drop_distance_km(Landing.REL_MAX_ALT, 128, False, 1.5, 88) - 0.4, spd=128)
    assert ld.state == "go-around" and any("too high to release" in e for e in cmd.events) and cmd.throttle_max


@pytest.mark.parametrize("kw,why", [(dict(alt=300, spd=150), "ft against a ramp"), (dict(alt=120, spd=200), "200 kt"),
                                    (dict(alt=120, spd=150, flags=0x03), "gear up"), (dict(alt=120, spd=150, xt=8.0), "off the centreline")])
def test_unstable_at_the_gate_goes_around_with_height_to_spare(kw, why):
    ld = Landing(BASE, FIX); ld.far_alt = 200.0
    kw = dict(dict(flags=0x02, xt=0.0), **kw)
    cmd = _step(ld, kw.pop("alt"), 3.9, **kw)
    assert ld.state == "go-around" and any("not stable" in e and why in e for e in cmd.events)


def test_stable_at_the_gate_carries_on():
    ld = Landing(BASE, FIX); ld.far_alt = 300.0
    cmd = _step(ld, 190, 3.9, spd=150)
    assert ld.state == "approach" and ld.gate_done


def test_the_stall_reading_is_clamped_and_low_passed():
    ld = Landing(BASE, FIX); c = ManualClock(0.0)
    _step(ld, 200, 10.0, stall=88, clock=c)
    _step(ld, 200, 10.0, stall=135, t=0.3, clock=c)                       # a load spike
    assert ld.stall_f < 88 + 4
    for n in range(40): _step(ld, 200, 10.0, stall=135, t=1.0 + n * 0.5, clock=c)
    assert ld.stall_f == pytest.approx(88 + Landing.STALL_BAND, abs=0.5)    # never more than the band over the configuration's value


def test_altitude_hold_is_silent_while_the_phase_sets_pitch_deg():
    from f19.pilot.loops import AltitudeHold
    from f19.core.types import Command
    class Ctl:
        def __init__(self): self.taps = []
        def tap(self, *a, **k): self.taps.append(a)
    ah, ctl, clock = AltitudeHold(), Ctl(), ManualClock(0.0)
    w = world(x=0, y=0, alt=100, spd=150, flags=0x02, throttle=40); st = gamestate(w)
    for n in range(8):
        clock.set(n * 0.5)
        press, _ = ah.step(ctl, clock, n * 0.5, st, Command(pitch_deg=3.0, pitch_tol=0.4), 300.0, "landing", 1.0, None, True, True)
        assert press == ""
    assert ctl.taps == []


# --------------------------------------------------------------------------------------------------------- closed loop
class Sim:
    """The plane: the game's sink / speed laws (rules.landing_profile) driven by Landing's Commands."""
    def __init__(self, alt, kt, d_km, flaps, gear, ld):
        self.ld, self.alt, self.kt, self.flaps, self.gear = ld, float(alt), float(kt), flaps, gear
        self.y = BASE[1] + d_km * K
        self.stall = 88.0 if flaps else 118.0
        self.pitch = LP.aoa_deg(kt, self.stall)
        self.thr = 50 if kt > 200 else 40
        self.target, self.next_thr, self.t = None, 0.0, 0.0
        self.min_alt, self.clock = alt, ManualClock(0.0)
        self.toggled = {}

    def flags(self): return (0 if self.gear else 0x01) | (0x02 if self.flaps else 0)

    def tick(self):
        w = world(x=BASE[0], y=self.y, alt=int(round(self.alt)), spd=int(round(self.kt)), hdg=0.0, pitch=self.pitch, flags=self.flags(), throttle=self.thr)
        w["f"]["stall"] = int(self.stall)
        self.clock.set(self.t)
        ctx = FlightContext(self.clock); ctx.toggled = self.toggled
        cmd = self.ld.step(gamestate(w), ctx)
        if cmd.pitch_deg is not None:
            err = cmd.pitch_deg - self.pitch
            if abs(err) > cmd.pitch_tol:
                dur = max(0.08, min(0.5, abs(err) / 6.0))
                self.pitch += (5.6 if err > 0 else -2.4) * dur
        for a in cmd.actions:
            if isinstance(a, Toggle):
                if a.action is Action.FLAPS_TOGGLE: self.flaps = a.on
                elif a.action is Action.GEAR_TOGGLE: self.gear = not a.on          # on=False -> gear bit clear -> gear down
            elif a is Action.THROTTLE_IDLE: self.thr, self.target = 0, None
            elif a is Action.THROTTLE_MAX: self.thr, self.target = 100, None
        if cmd.speed_kt is not None: self.target = cmd.speed_kt
        if self.target is not None and self.t >= self.next_thr:
            lo, hi = LP.throttle_steps(self.target, self.gear)
            want = max(hi if self.kt < self.target else lo, cmd.thr_floor or 0)
            if want != self.thr: self.thr += 10 if want > self.thr else -10; self.next_thr = self.t + 3.0
        self.stall = 88.0 if self.flaps else 118.0
        dg = DT * G / 4
        for _ in range(4):
            vs = LP.sink_ft_per_s(self.kt, self.pitch, self.stall)
            self.kt = max(0.0, self.kt + (LP.thrust_target_kt(self.thr, self.gear) - self.kt) / LP.TAU_S * dg)
            self.alt += vs * dg; self.y -= self.kt * LP.KT_KM_PER_S * dg * K
            if self.alt <= 0: break
        self.t += DT
        if self.ld.state == "approach": self.min_alt = min(self.min_alt, self.alt)
        return cmd


def land(alt, kt, d_km, flaps, gear):
    ld = Landing(BASE, FIX); sim = Sim(alt, kt, d_km, flaps, gear, ld)
    while sim.alt > 0 and sim.t < 500 and ld.state in ("approach", "drop"): sim.tick()
    d_td = (sim.y - BASE[1]) / K
    sink = 1.6875 * sim.kt * -math.sin(math.radians(sim.pitch - LP.aoa_deg(sim.kt, sim.stall)))
    return ld, sim, d_td, sink


ENTRIES = [(250, 250, 23.0, False, False, "the planner hand-over"), (261, 253, 23.0, False, False, "15:49: the dive, 19 km short"),
           (280, 140, 9.0, True, True, "13:58: the float, flaps and gear down"), (150, 200, 26.0, False, False, "low and fast"),
           (700, 280, 26.0, False, False, "the 26 km save"), (400, 220, 23.0, True, False, "high, flaps down")]


@pytest.mark.parametrize("alt,kt,d,flaps,gear,why", ENTRIES, ids=[e[-1] for e in ENTRIES])
def test_closed_loop_lands_in_the_box_with_a_gentle_sink(alt, kt, d, flaps, gear, why):
    ld, sim, d_td, sink = land(alt, kt, d, flaps, gear)
    assert ld.state in ("drop", "rollout") and sim.alt <= 0, (ld.state, sim.alt, sim.t)         # no go-around
    assert 0.1 <= d_td <= 0.95, d_td                       # km before the base record: the box starts at 1.0, the aim point is 0.6
    assert sink < 45, sink                                  # the Realistic limit is 64 (ds:9E90 units)
    assert sim.min_alt > 60, sim.min_alt                    # never close to the ground before the release


# ------------------------------------------------------------------------------------------------------------- the circuit
def _circuit(x0, y0, hdg0, kt=170.0, rate=4.0, ticks=1500):
    """Fly a go-around's circuit in a kinematic world: heading follows Command.heading at most Command.rate_cap deg per real s,
    170-230 kt ground speed at 2.46 game s per real s. -> (new approach reached?, xt, heading error, km out) at the moment it is called."""
    ld = Landing(BASE, FIX); ld.state = "go-around"
    c = ManualClock(0.0)
    x, y, hdg, t = x0, y0, hdg0, 0.0
    for _ in range(ticks):
        c.set(t)
        cmd = ld.step(gamestate(world(x=x, y=y, alt=450, spd=kt, hdg=hdg, flags=0x02, throttle=100)), FlightContext(c))
        if ld.state == "approach": return True, x - BASE[0], (hdg - ld.rwy + 180) % 360 - 180, (y - ld.aim[1]) / K, ld
        if ld.done: return False, x - BASE[0], hdg, (y - ld.aim[1]) / K, ld
        spd = ld.APPROACH_KT if ld.state == "circuit" else kt
        cap = cmd.rate_cap if cmd.rate_cap is not None else 3.0
        if cmd.heading is not None: hdg = (hdg + max(-cap * DT, min(cap * DT, (cmd.heading - hdg + 180) % 360 - 180))) % 360
        v = spd * 0.5144 / 1000 * K * G * DT               # units per tick
        x += v * math.sin(math.radians(hdg)); y -= v * math.cos(math.radians(hdg)); t += DT
    return False, x - BASE[0], hdg, (y - ld.aim[1]) / K, ld


@pytest.mark.parametrize("x0,y0,hdg0,label", [
    (BASE[0], BASE[1] - 2 * K, 0.0, "just past the runway, straight on"),
    (BASE[0], BASE[1] - 15 * K, 0.0, "15 km past the runway (run 3 had gone this far)"),
    (BASE[0] + 3 * K, BASE[1] - 6 * K, 40.0, "past the runway, drifted right and turning"),
    (BASE[0] - 2 * K, BASE[1] - 4 * K, 330.0, "past the runway, left of the course"),
    (BASE[0] + 9 * K, BASE[1] - 12 * K, 223.0, "run 3: heading 223 east of the line"),
])
def test_the_circuit_ends_lined_up_on_the_final_course(x0, y0, hdg0, label):
    ok, xt, hdg_err, km, ld = _circuit(x0, y0, hdg0)
    assert ok, label
    assert abs(xt) <= ld.CIRCUIT_XT and km >= ld.GATE_KM + 2 and abs(hdg_err) <= ld.CIRCUIT_HDG, (label, xt, hdg_err, km)


def test_altitude_hold_stays_silent_between_taps_and_the_speed_hold_stays_on():
    """2026-11-09 runs 3 and 4 hovered at 300-320 ft to 0.7 km: on the ticks without a pitch tap AltitudeHold ran and pulled back to the leg's 300 ft.
    The first cure, alt_hold=False, also switched off the SpeedHold (loops.py gates both): run 5 held 50 % and 248 kt to the gate."""
    ld = Landing(BASE, FIX); clock = ManualClock(0.0)
    for n, (alt, km) in enumerate(((300, 12.0), (300, 11.9), (200, 2.0), (200, 1.9))):
        cmd = _step(ld, alt, km, pitch=LP.aoa_deg(150, 88), t=n * 0.1, clock=clock)
        assert cmd.alt_hold is not False and cmd.pitch_deg is not None, n          # AltitudeHold returns early on pitch_deg; SpeedHold needs alt_hold not False
        if n == 1: assert cmd.pitch_deg == pytest.approx(LP.aoa_deg(150, 88)) and cmd.pitch_tol == Landing.P_TOL     # inside the tap gap: zero error, no tap
    ld.state = "drop"
    cmd = _step(ld, 60, 0.3, pitch=1.5, t=5.0, clock=clock)
    assert cmd.alt_hold is not False and cmd.pitch_deg is not None
