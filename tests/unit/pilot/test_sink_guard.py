"""SinkGuard (f19.pilot.loops): the low-altitude sink recovery added after the 2026-11-02 Kolobrzeg crash (CE, nav 1793673033: 149 -> 0 ft
in 4 s over flat sea, one 0.6 s UP! tap per ~1.5 s from the altitude hold). A small closed loop stands in for the game: pitch is a position
control (taps step it, then it stays), the vertical speed follows the pitch with a lag, Ins cycles the keyboard sensitivity 1 -> 2 -> 3 -> 1.
The tap sizes at level 2 are an assumption (2.5x level 1, eject.py's measured ratio is 2.8x): these tests show the logic, not the live gain."""
import math

from pilot_worlds import KeyLog

from f19.core.clock import ManualClock
from f19.core.types import Attitude, Command, FlightContext, GameState, Position, Systems
from f19.pilot.controls import Controls
from f19.pilot.loops import AltitudeHold, Loops, Modes, SinkGuard, SpeedHold

UP_RATE = {1: 5.6, 2: 14.0, 3: 20.0}      # the "game": deg of pitch per s of nose-up key, by sensitivity level (level 2 near the guess)
NEXT_SENS = {1: 2, 2: 3, 3: 1}


class Sim:
    """Loops + Controls + a crude vertical model. tick() returns the LoopReport."""
    def __init__(self, alt, vs, pitch, phase="route", sens=1, kt=180.0, roll=-20.0, guard=True, cmd=None, up_rate=None, thr=50):
        self.thr = thr
        self.clock = ManualClock(0.0)
        self.kt, self.alt, self.vs, self.pitch, self.roll, self.sens, self.phase = kt, alt, vs, pitch, roll, sens, phase
        self.trim = pitch - vs / (AltitudeHold.VS_PER_DEG_KT * kt)           # pitch that gives vs = 0
        self.up_rate = up_rate or UP_RATE
        self.emu = KeyLog()
        self.emu.tap = self._tap
        self.speed = SpeedHold(); self.speed.target = 190.0
        self.ctl = Controls(self.emu, self.speed)
        self.modes = Modes(hdg=True, alt=250.0, auto=True)
        self.loops = Loops(self.clock, self.modes, None, self.speed)
        self.loops.climbed = True                                            # the flight got above 300 ft once (takeoff done)
        if not guard: self.loops.guard.TTI_S = 0.0; self.loops.guard.LOW_ALT = -1
        self.ctx = FlightContext(self.clock)
        self.cmd = cmd or Command(heading=100.0, rate_cap=0.8, alt=250)
        self.log, self.min_alt, self.ins, self.pitch_taps, self.events, self.t = [], alt, 0, [], [], 0.0

    def _tap(self, key, hold=0.05):
        self.emu.keys.append(("tap", key, hold))
        if key == "down": self.pitch += self.up_rate[self.sens] * hold          # NOSE_UP
        elif key == "up": self.pitch -= 2.4 * hold                               # NOSE_DOWN
        elif key == "ins": self.sens = NEXT_SENS[self.sens]; self.ins += 1
        self.advance(hold)

    def advance(self, dt):
        """The plane over dt s: vs relaxes to the pitch's steady vs (tau 1.5 s); the clock moves."""
        steps = max(1, int(dt / 0.05))
        for _ in range(steps):
            target = AltitudeHold.VS_PER_DEG_KT * self.kt * (self.pitch - self.trim)
            self.vs += (target - self.vs) * (dt / steps) / 1.5
            self.alt = max(0.0, self.alt + self.vs * dt / steps)
            self.min_alt = min(self.min_alt, self.alt)
        self.t += dt; self.clock.set(self.t)

    def tick(self, read_s=0.25):
        if self.alt <= 0.0: return None
        st = GameState(t=None, pos=Position(0.0, 0.0, int(self.alt)), att=Attitude(98.0, self.pitch, self.roll), speed_kt=self.kt,
                       systems=Systems(flags=0x01, throttle=self.thr), sensitivity=self.sens, time_mult=1.0)
        rep = self.loops.step(self.ctl, st, self.cmd, self.ctx, self.phase, False, now=self.t)
        self.events += rep.events; self.log.append((round(self.t, 2), int(self.alt), round(self.vs, 1), round(self.pitch, 1), self.sens, rep.press))
        self.emu.take()
        self.advance(read_s)
        return rep

    def run(self, secs, read_s=0.25):
        end = self.t + secs
        while self.t < end and self.alt > 0.0: self.tick(read_s)
        return self


def test_the_kolobrzeg_sink_without_the_guard_hits_the_sea():
    """The scenario is lethal as it was: the old guards alone fly it into the ground (the test is meaningful)."""
    s = Sim(alt=100, vs=-35, pitch=-2.0, kt=189, guard=False).run(20)
    assert s.alt <= 0.0, s.log[-5:]


def test_the_kolobrzeg_sink_is_recovered_and_the_sensitivity_restored():
    s = Sim(alt=124, vs=-21, pitch=3.0).run(30)          # 1406.6 s of the log: where the guard would have fired
    assert s.min_alt > 40, (s.min_alt, s.log)
    assert any("SINK GUARD:" in e and "pulling up" in e for e in s.events) and any("clear" in e for e in s.events), s.events
    assert s.sens == 1, "Ins back round to 1 (2 -> 3 -> 1) once recovered"
    assert s.loops.guard.state == "off"


def test_the_worse_second_half_of_the_crash_is_recovered_too():
    """vs -35 at 80 ft, pitch -3 (1407.9 s of the log): too late for much margin, but the boost still has to save it or get close."""
    boosted = Sim(alt=80, vs=-35, pitch=-3.0, kt=189).run(20)
    plain = Sim(alt=80, vs=-35, pitch=-3.0, kt=189); plain.loops.guard.BOOST = False; plain.run(20)
    assert boosted.min_alt > plain.min_alt, (boosted.min_alt, plain.min_alt)
    assert boosted.ins >= 1


def test_the_level_two_boost_beats_level_one_taps():
    """The user's point: the same taps move the nose further at level 2. Compared at equal time from the same sink."""
    a = Sim(alt=130, vs=-25, pitch=2.0); b = Sim(alt=130, vs=-25, pitch=2.0)
    b.loops.guard.BOOST = False
    a.run(5); b.run(5)
    assert a.pitch > b.pitch and a.min_alt > b.min_alt, (a.pitch, b.pitch, a.min_alt, b.min_alt)


def test_a_tap_that_moves_the_nose_less_than_assumed_is_learned():
    s = Sim(alt=124, vs=-21, pitch=3.0, up_rate={1: 5.6, 2: 6.0, 3: 20.0}).run(8)
    assert s.loops.guard.up_rate[2] < SinkGuard.UP_RATE0[2], s.loops.guard.up_rate


def test_level_three_gets_no_pitch_taps_only_ins_round_to_one():
    s = Sim(alt=100, vs=-30, pitch=0.0, sens=3)
    s.loops.sens.step = lambda *a: False                      # the ordinary sensitivity fix would do the same job before the guard fires
    s.tick(); s.tick(); s.tick()
    assert s.sens == 1 and s.ins == 1 and any("level 3" in e[-1] for e in s.log), s.log
    assert s.pitch == 0.0, "no pitch tap at level 3"


def test_no_trigger_in_landing_takeoff_or_handover():
    for phase in ("landing", "takeoff", "landed", "handover"):
        s = Sim(alt=120, vs=-30, pitch=0.0, phase=phase)
        for _ in range(8): s.tick()
        assert not s.loops.guard.active and s.ins == 0 and not s.events, (phase, s.events)


def test_no_trigger_in_an_attack_flown_by_vs_or_pitch():
    for cmd in (Command(heading=100.0, vs_target=-20.0, pitch_ctl=True), Command(heading=100.0, pitch_deg=-8.0)):
        s = Sim(alt=120, vs=-30, pitch=0.0, phase="attack", cmd=cmd)
        for _ in range(6): s.tick()
        assert not s.loops.guard.active and s.ins == 0, (cmd, s.events)


def test_triggers_in_an_attack_that_only_holds_an_altitude():
    s = Sim(alt=120, vs=-30, pitch=0.0, phase="attack", cmd=Command(heading=100.0, alt=250))
    for _ in range(6): s.tick()
    assert s.events and "pulling up" in s.events[0]


def test_a_gentle_descent_never_triggers():
    s = Sim(alt=500, vs=-8, pitch=2.0)
    for _ in range(20): s.tick()
    assert not s.events and s.ins == 0
    s = Sim(alt=300, vs=-12, pitch=2.0)                      # 25 s to the ground: not a sink
    for _ in range(4): s.tick(0.1)
    assert not s.events


def test_the_guard_owns_the_keys_while_it_recovers():
    """No roll key, throttle press or the sensitivity fix in the same ticks (a held roll key is ~4x as fast at level 2)."""
    s = Sim(alt=124, vs=-21, pitch=3.0)
    s.loops.heading.roll["key"] = "left"                      # a held roll key from the heading hold
    s.emu.key_down("left")
    s.tick(); s.tick()
    assert s.loops.heading.key is None and "left" not in s.emu._held
    assert all(k[0] != "scan" for k in s.emu.keys)


def test_escape_runs_down_to_30_ft():
    from f19.pilot import arbiter
    assert arbiter.ESCAPE_MIN_ALT <= 30


def test_go_around_opts_in_to_the_guard():
    """2026-11-07: the landing's go-around (phase "landing", flown by pitch) sank from 138 ft at -37 ft/s with no guard. Command.sink_guard opts in."""
    ga = Command(heading=183.0, alt=500, vs_target=20.0, pitch_ctl=True, pitch_floor=6.0, sink_guard=True)
    s = Sim(alt=120, vs=-24, pitch=-1.0, kt=400, phase="landing", cmd=ga)
    for _ in range(4): s.tick()
    assert s.loops.guard.active and any("pulling up" in e for e in s.events), s.events
    s = Sim(alt=120, vs=-24, pitch=-1.0, kt=400, phase="landing", cmd=Command(heading=183.0, alt=500, vs_max=10.0))
    for _ in range(4): s.tick()
    assert not s.loops.guard.active, "without the opt-in the landing phase still never sees the guard"


def test_the_fatal_go_around_sink_is_recovered():
    """The 2026-11-07 crash from its worst point: 109 ft, -24 ft/s, ~400 kt (nav 1794077084, t 3031.6)."""
    ga = Command(heading=183.0, alt=500, vs_target=20.0, pitch_ctl=True, pitch_floor=6.0, sink_guard=True)
    s = Sim(alt=109, vs=-24, pitch=-2.0, kt=400, phase="landing", cmd=ga).run(20)
    assert s.min_alt > 30 and s.alt > 109, (s.min_alt, s.log[-5:])


def test_the_guard_gives_full_power_while_it_recovers():
    """2026-11-07 loop run 3: the guard flew a go-around for 170 s with the throttle at 40 % (the speed hold is off while it flies)."""
    ga = Command(heading=183.0, alt=500, vs_target=20.0, pitch_ctl=True, sink_guard=True)
    s = Sim(alt=68, vs=-14, pitch=8.0, kt=110, phase="landing", cmd=ga, thr=40)
    presses = [s.tick().press for _ in range(12)]
    assert s.loops.guard.active or any("clear" in e for e in s.events)
    assert sum("full power (40%)" in p for p in presses) >= 2, presses       # re-pressed every POWER_RETRY s while it reads low
    s = Sim(alt=68, vs=-14, pitch=8.0, kt=110, phase="landing", cmd=ga, thr=100)
    assert not any("full power" in (s.tick().press or "") for _ in range(6)), "no presses at full power"


def test_the_guard_hands_back_when_level_and_stuck_low():
    """Run 3 again: level at 30-60 ft, never reaching EXIT_ALT. After STUCK_S with the sink stopped the guard hands back."""
    ga = Command(heading=183.0, alt=500, vs_target=20.0, pitch_ctl=True, sink_guard=True)
    s = Sim(alt=45, vs=-6, pitch=4.0, kt=110, phase="landing", cmd=ga, up_rate={1: 0.0, 2: 0.0, 3: 0.0})
    s.trim = s.pitch                                                          # the plane levels off but cannot climb
    s.run(SinkGuard.STUCK_S + 4)
    assert any("level after" in e and "handing back" in e for e in s.events), s.events


def test_the_go_around_keeps_full_power_without_the_guard():
    """Command.throttle_max in the landing phase: full power every POWER_RETRY s while the throttle reads low, and no speed-hold presses."""
    ga = Command(heading=183.0, alt=500, vs_max=10.0, sink_guard=True, throttle_max=True)
    s = Sim(alt=300, vs=10, pitch=8.0, kt=150, phase="landing", cmd=ga, thr=40)
    presses = [s.tick().press for _ in range(20)]
    assert not s.loops.guard.active
    assert sum("full power" in p for p in presses) >= 2 and not any("thr" in p for p in presses), presses


def test_a_phase_can_ask_for_sensitivity_2_and_the_holds_stay_off_there():
    """Command.sens (2026-11-12, the gun pass): Ins presses aim at the level the phase asked for (default 1), and at any level but 1 the
    heading and altitude holds press nothing (their gains are level 1's: a held roll key is ~4x as fast at level 2)."""
    s = Sim(alt=450.0, vs=0.0, pitch=0.0, guard=False, roll=-5.0, cmd=Command(heading=120.0, rate_cap=0.8, alt=450, sens=2))
    for _ in range(12): s.tick()
    assert s.sens == 2 and s.ins == 1, (s.sens, s.ins)                        # one Ins from 1 to 2, then it stays
    n = len(s.emu.keys)
    for _ in range(12): s.tick()
    held = [k for k in s.emu.keys[n:]]
    assert not [k for k in held if k[1] in ("left", "right", "up", "down")], held   # no roll / pitch key at level 2
    s.cmd = Command(heading=120.0, rate_cap=0.8, alt=450)                       # the phase lets go: back to level 1 (2 -> 3 -> 1)
    for _ in range(30): s.tick(read_s=0.5)
    assert s.sens == 1 and s.ins == 3, (s.sens, s.ins)


def test_guard_off_keeps_the_sink_guard_out_of_a_dive():
    """Command.guard_off: GunAttack flies its own pull-up in the dive; the SinkGuard (7 s to the ground) would take the stick at 350 ft."""
    cmd = Command(heading=100.0, alt=450, alt_hold=False, guard_off=True)
    s = Sim(alt=350.0, vs=-50.0, pitch=-5.0, phase="strafe", cmd=cmd)
    for _ in range(4): s.tick()
    assert not s.loops.guard.active and not s.events, s.events
    s2 = Sim(alt=350.0, vs=-50.0, pitch=-5.0, phase="strafe", cmd=Command(heading=100.0, alt=450, alt_hold=False, pitch_deg=None))
    for _ in range(4): s2.tick()
    assert s2.loops.guard.active, "without guard_off the guard takes it (the 2026-11-11 pass)"
