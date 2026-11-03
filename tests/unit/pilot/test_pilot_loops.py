"""Loops (f19.pilot.loops: heading hold, altitude hold, speed hold, flaps rule, sensitivity fix) with Controls: a
CHARACTERISATION test. The same tick inputs that once ran next to nav's old inline loop code (the two agreed on every
tick of ~33k) now run through Loops + Controls alone, and a digest of everything they output (key events with hold
times, press / rate / rate_cmd / roll event / vs / hold altitude, the speed target, the flaps flag, log texts, timers)
is compared with the stored digest of that agreeing run. A change of loop behaviour fails here: if it was meant, re-run
with PRINT_DIGESTS=1 (pytest -s) and paste the new digests, saying why in the commit.

Inputs: the replay fixtures' nav CSV rows (dense: every nav cycle) with the bank from the nearest memlog snapshot, and a
synthetic closed loop. The overrides cycle through a fixed set covering every override the loops read, with stretches of
keyboard sensitivity 2, loiter legs, a leg alt_ft and the ALT file. Open loop on the replays. The recording emulator can
advance the clock by the hold time of a tap (blocking taps, as live)."""
import bisect
import hashlib
import math
import os

import pytest

from pilot_worlds import KeyLog
import harness as H  # noqa: E402
from f19.core.clock import ManualClock
from f19.core.types import Attitude, Command, FlightContext, GameState, Position, Systems
from f19.memory import ReplayReader
from f19.pilot.controls import Controls
from f19.pilot.loops import Loops, Modes, SpeedHold

# digest of every tick's outputs per scenario (see the module docstring); recorded 2026-10-30 from the run that agreed with nav's old loop code.
# 2026-11-03: the runs 1792609731 / 1792715432 and 'synthetic' were re-recorded for SinkGuard (it fires in the real sinks of those two flights: 170 ft at
# -27 ft/s, and 83 ft at -13 ft/s at 133 kt; the dive of the synthetic loop). With the guard switched off every old digest still matches.
GOLD = {
'1792609731-auto-False': 'a5b74d997f8c85e9',
    '1792546698-auto-False': 'ade52f29723f540e',
    '1792715432-auto-False': '6da377a8a75ca351',
    '1792609731-hdg-False': 'c45c9156e52acfaf',
    '1792546698-hdg-False': '3d8e9589ef3ccc4d',
    '1792715432-hdg-False': 'f44ec2cbe9ef517c',
    '1792609731-alt-False': '37bcd0d9b226e4bd',
    '1792546698-alt-False': '7ed560efdf0f0086',
    '1792715432-alt-False': '75cb1a66a2c24c23',
    '1792609731-auto-True': '4e3e98169f6293bc',
    '1792546698-auto-True': 'f0e721aea9d76f7a',
    '1792715432-auto-True': '1e03c972c4667ca2',
    '1792609731-hdg-True': 'd57f7a136f564553',
    '1792546698-hdg-True': '106238469e1006aa',
    '1792715432-hdg-True': '341159732792b7d4',
    '1792609731-alt-True': '465144e456bbd2a1',
    '1792546698-alt-True': '4c53fb9d6ea16ce4',
    '1792715432-alt-True': 'bae9782a61fddb2a',
    'synthetic': 'a49bd64c215ad809',
}


OVS = [{}, {"rate_cap": 3.0}, {"rate_cap": 1.5, "floor": 0, "alt_cap": 300.0, "vs_max": 6.0},
       {"roll_hold": False, "alt_hold": False}, {"bank_max": 45.0, "alt_min": 250, "rate_cap": 2.2},
       {"alt": 1500, "vs_max": 20.0}, {"vs_target": -3.0, "deadband": 2.0, "no_thr_up": True, "floor": 0},
       {"alt": 250, "rate_cap": 3.0}, {"roll_hold": True, "no_thr_up": False}]
ARGS = {"auto": dict(auto=True, hdg=True, alt=450.0, strafe=None), "hdg": dict(auto=False, hdg=True, alt=None, strafe=None),
        "alt": dict(auto=False, hdg=False, alt=300.0, strafe=None)}


class AdvKeyLog(KeyLog):
    """KeyLog whose taps advance a clock by their hold time (the blocking emulator), when adv."""
    def __init__(self, advance, adv):
        super().__init__(); self.advance, self.adv = advance, adv
    def tap(self, key, hold_secs=0.05):
        super().tap(key, hold_secs)
        if self.adv: self.advance(hold_secs)
    def scan_tap(self, code, hold_secs=0.5, shift=False):
        super().scan_tap(code, hold_secs, shift)
        if self.adv: self.advance(hold_secs)


class Pair:
    """Loops + Controls on a recording emulator; every tick's outputs go into a digest."""
    def __init__(self, mode, alt_file, adv, thr0=190.0):
        a = ARGS[mode]
        self.clock = ManualClock(0.0)
        self.emu = AdvKeyLog(self.clock.advance, adv)
        self.speed = SpeedHold(); self.speed.target = thr0 if a["auto"] else None
        self.ctl = Controls(self.emu, self.speed)
        self.modes = Modes(hdg=a["hdg"], alt=a["alt"], auto=a["auto"])
        self.loops = Loops(self.clock, self.modes, alt_file, self.speed)
        self.ctx = FlightContext(self.clock)
        self.n = 0
        self.h = hashlib.sha256()
        self.presses = set()
        self.events = []

    def tick(self, t, alt, spd, hdg, want, ts, phase, flags, throttle, roll, sens, loiter, leg_alt, ov, tko_active):
        self.clock.set(t)
        st = GameState(t=None, pos=Position(0.0, 0.0, alt), att=Attitude(hdg, 0.0, roll), speed_kt=spd,
                       systems=Systems(flags=flags, throttle=throttle), sensitivity=sens, time_mult=ts)
        cmd = Command(heading=want, rate_cap=2.5 if loiter else 0.8, alt=leg_alt).merged(Command.from_overrides(ov))
        rep = self.loops.step(self.ctl, st, cmd, self.ctx, phase, tko_active, now=t)
        nkeys = self.emu.take()
        new = (nkeys, rep.press, rep.rate, rep.rate_cmd, rep.roll_evt, rep.vs, rep.hold_alt, self.speed.target,
               self.loops.flaps.slow_flaps, rep.events, self.loops.sens.next, self.loops.altitude.last_press,
               self.loops.heading.key, self.modes.alt)
        self.n += 1; self.h.update(repr(new).encode()); self.events += rep.events
        for p in (rep.press or "").split(): self.presses.add(p)
        if rep.roll_evt: self.presses.add(rep.roll_evt.split(" ")[0])
        return nkeys

    @property
    def digest(self): return self.h.hexdigest()[:16]


def _check(name, got):
    if os.environ.get("PRINT_DIGESTS"): print(f"DIGEST {name!r}: {got!r},")
    else: assert got == GOLD[name], f"{name}: loop behaviour changed (digest {got}, stored {GOLD[name]})"


def _num(v, d=0):
    try: return int(v, 16) if isinstance(v, str) and v.startswith("0x") else int(float(v))
    except (TypeError, ValueError): return d


@pytest.mark.skipif(not H.have_fixtures(), reason="replay fixtures missing")
@pytest.mark.parametrize("run_id", ["1792609731", "1792546698", "1792715432"])
@pytest.mark.parametrize("mode", ["auto", "hdg", "alt"])
@pytest.mark.parametrize("adv", [False, True])
def test_loops_on_replays(run_id, mode, adv, tmp_path, egame):
    R = H.Run.load(run_id)
    rr = ReplayReader(R.dir)
    rolls = [(t, st.att.roll) for t, st in rr.states(threats=False)]
    rt = [t for t, _ in rolls]
    alt_file = tmp_path / "ALT"
    P = Pair(mode, alt_file, adv)
    if True:
        for i, r in enumerate(R.rows):
            t = float(r["t"])
            k = min(max(bisect.bisect_left(rt, t), 0), len(rt) - 1)
            if i == 1500: alt_file.write_text("650\n")
            if i == 2200: alt_file.unlink()
            P.tick(t, _num(r["alt"]), _num(r["spd"]), float(r["hdg"]), float(r["want"]), float(r["tscale"] or 1),
                   r["phase"], _num(r.get("flags")), _num(r.get("throttle"), 60), rolls[k][1],
                   2 if i % 700 < 12 else 1, (i // 300) % 4 == 1, 700 if (i // 450) % 3 == 2 else None,
                   OVS[(i // 37) % len(OVS)], r["phase"] == "takeoff")
        assert P.n > 1000
    _check(f"{run_id}-{mode}-{adv}", P.digest)
    print(f"loops {run_id} {mode} adv={adv}: {P.n} ticks; presses seen {sorted(P.presses)}")


def test_loops_closed_loop_synthetic(egame, tmp_path):
    """A crude closed loop (the keys move the plane) through the branches the replays rarely reach: a slow sag below
    140 kt (flaps rule, throttle guard, slow: no pull), a dive toward the floor (UP!, SINK!), a deep bank (bank limit),
    a stuck turn with no key held (UNSTICK), sensitivity 3."""
    P = Pair("auto", tmp_path / "ALT", True, thr0=200.0)
    alt, spd, hdg, roll, vs, thr, flags = 600.0, 200.0, 0.0, 0.0, 0.0, 60, 0x01
    if True:
        for i in range(3000):
            t = 1_800_000_000.0 + i * 0.25
            phase = "route"
            ov = OVS[(i // 53) % len(OVS)]
            if 400 <= i < 700: spd = max(110.0, spd - 0.6)                       # sag
            if 900 <= i < 960: vs = -45.0                                         # dive
            if 1200 <= i < 1260: roll = -40.0                                     # deep bank
            if 1500 <= i < 1560: hdg = (hdg + 2.0) % 360                          # stuck turn
            sens = 3 if 1800 <= i < 1830 else 1
            keys = P.tick(t, int(alt), int(spd), hdg, (hdg + 40) % 360 if i % 400 < 200 else (hdg - 25) % 360, 2.0,
                          phase, flags, thr, roll, sens, False, None, ov, False)
            for k in keys:                                                        # the game's side
                if k[0] == "tap" and k[1] == "down": vs += 12 * k[2]
                elif k[0] == "tap" and k[1] == "up": vs -= 12 * k[2]
                elif k[0] == "tap" and k[1] == "9": flags ^= 0x02
                elif k[0] == "scan" and k[1] == 0x0D: thr = 100 if k[2] else min(100, thr + 10)
                elif k[0] == "scan" and k[1] == 0x0C: thr = 0 if k[2] else max(0, thr - 10)
                elif k[0] == "down" and k[1] in ("left", "right"): roll += (-6 if k[1] == "left" else 6)
            alt = max(50.0, alt + vs * 0.25); vs *= 0.97
            if i >= 700: spd = min(260.0, spd + (thr - 55) * 0.01)
            if not (1500 <= i < 1560): hdg = (hdg + math.tan(math.radians(roll)) * 0.5) % 360
            if not (1200 <= i < 1260): roll *= 0.98
        assert {"UP!", "SINK!", "up", "down", "UNSTICK", "BANK", "THR", "thr+", "thr-"} <= P.presses, P.presses
        assert any("flaps down" in e for e in P.events)
    _check("synthetic", P.digest)


def test_pitch_step_taps_toward_the_pitch_for_the_wanted_sink():
    """2026-11-01: pitch is a position control (+2.8 deg per 0.5 s nose-up tap, -1.2 deg per nose-down tap, then it stays)."""
    from f19.pilot.loops import AltitudeHold
    from f19.pilot.controls import NOSE_DOWN, NOSE_UP
    class C:
        def __init__(self): self.taps = []
        def tap(self, k, h): self.taps.append((k, round(h, 2)))
    class St:
        def __init__(self, pitch, kt): self.att = type("A", (), {"pitch": pitch})(); self.speed_kt = kt
    a, c = AltitudeHold(), C()
    assert a.pitch_step(c, None, 10.0, St(3.0, 135), -10.0, -10.0, 1.0) == ""        # first read: trim = 3.0 + 10 / 3.51 = 5.85; target = pitch
    assert not c.taps
    assert a.pitch_step(c, None, 20.0, St(3.0, 135), -2.0, -10.0, 1.0)                # wants a gentler sink: nose up ~2 deg
    assert c.taps[-1][0] == NOSE_UP and 0.2 <= c.taps[-1][1] <= 0.6
    assert a.pitch_step(c, None, 20.2, St(3.0, 135), -2.0, -10.0, 1.0) == ""          # taps are spaced
    assert a.pitch_step(c, None, 30.0, St(6.0, 135), -10.0, -10.0, 1.0)               # ... and nose down when the pitch is too high
    assert c.taps[-1][0] == NOSE_DOWN


def test_pitch_step_never_commands_below_the_floor():
    """2026-11-01 Leck: the model wanted ~3 deg (-10 ft/s) and the plane sank 17-21 ft/s at 2.1 deg; the landing floors the pitch at 3.5."""
    from f19.pilot.loops import AltitudeHold
    from f19.pilot.controls import NOSE_DOWN, NOSE_UP
    class C:
        def __init__(self): self.taps = []
        def tap(self, k, h): self.taps.append((k, round(h, 2)))
    class St:
        def __init__(self, pitch, kt): self.att = type("A", (), {"pitch": pitch})(); self.speed_kt = kt
    a, c = AltitudeHold(), C()
    a.pitch_step(c, None, 10.0, St(5.6, 140), -1.0, -1.0, 1.0, floor=3.5)           # level: trim 5.6 + 1 / 3.64 = 5.87
    assert a.pitch_step(c, None, 20.0, St(5.6, 140), -10.0, -1.0, 1.0, floor=3.5)     # wants ~3.1 deg: nose down
    assert c.taps[-1][0] == NOSE_DOWN
    assert a.pitch_step(c, None, 30.0, St(3.6, 140), -10.0, -1.0, 1.0) != ""           # no floor: 3.6 -> 3.1 is still tapped down
    assert c.taps[-1][0] == NOSE_DOWN
    assert a.pitch_step(c, None, 40.0, St(3.6, 140), -10.0, -1.0, 1.0, floor=3.5) == ""    # floored target 3.5: inside the deadband
    assert a.pitch_step(c, None, 50.0, St(2.1, 140), -10.0, -1.0, 1.0, floor=3.5)          # under it: nose up
    assert c.taps[-1][0] == NOSE_UP


def test_speed_hold_throttle_floor():
    from f19.pilot.loops import SpeedHold
    from f19.pilot.controls import EQUALS, MINUS
    class C:
        def __init__(self): self.keys = []
        def scan(self, code, shift, hold): self.keys.append(code)
    class St:
        def __init__(self, kt, thr): self.speed_kt = kt; self.systems = type("S", (), {"throttle": thr})()
    def run(kt, thr, floor):
        h, c = SpeedHold(), C(); h.target = 135; h.lead_s = 5.0
        for i in range(4): ev = h.step(c, St(kt, thr), 10.0 + i * 0.5, 1.0, thr_floor=floor)
        return c.keys
    assert run(150, 40, None) == [MINUS]                 # too fast at 40 %: the hold lowers the power
    assert run(150, 40, 40) == []                        # ... not below the floor
    assert run(150, 50, 40) == [MINUS]                   # above it, it still can
    assert run(150, 30, 40) == [EQUALS]                  # below the floor: up, whatever the speed
