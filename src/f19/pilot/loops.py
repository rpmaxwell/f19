"""The control loops (WP-7a), moved out of scripts/nav.py's main loop with the same gains, thresholds and timers:

  SensitivityFix   nav :651-658  keyboard sensitivity must be 1: let go of the roll key and press Ins every 1.5 s
  HeadingHold      nav :660-688  roll keys set a TURN RATE (a held key changes the steady rate ~0.28 deg/s per s held,
                                 the bank persists after release); rate caps, bank limits, stuck-key watchdog
  AltitudeHold     nav :689-734  vertical-speed hold with pitch taps: vs estimate, deadband, floor / sink guards,
                                 alt / alt_cap / alt_min / vs_max / vs_target / deadband / floor, the ALT file override
  FlapsRule        nav :735-742  slow flight: flaps down below 140 kt, up again above 180 kt (only if it lowered them)
  SpeedHold        phases.Throttle  speed hold with the throttle keys (max / idle / guard / step)

They read the tick's merged Command (the arbiter's: the route's heading / rate_cap / alt under every override) and
press keys only through Controls. Loops.step runs them in nav's order. Timers run on the injected clock: nav took
time.time() AFTER a blocking tap for last_press and the next Ins press (so the gap counted from the release); the
loops do the same with clock.now() (a WallClock reproduces it; tests advance a fake clock in the recording emulator).

Modes: nav's flags that change in flight (args.hdg, args.alt, args.auto, args.strafe); the arbiter and the runner
share one Modes (a hand-over sets hdg False and alt None).
"""
from dataclasses import dataclass, field
from pathlib import Path

from f19.core.geometry import wrap_deg as wrap
from f19.core.types import FLAPS, Action, Toggle
from f19.pilot import market as MK
from f19.pilot.controls import EQUALS, MINUS, NOSE_DOWN, NOSE_UP, TAP

CLIMB_ALT = 300                       # nav: above this once, the plane counts as airborne at any height


@dataclass
class Modes:
    hdg: bool = False                 # nav --hdg: hold heading (roll keys)
    alt: float | None = None          # nav --alt: base hold altitude (None: no altitude hold); the ALT file changes it
    auto: bool = False                # nav --auto
    strafe: bool = False              # nav --strafe given


@dataclass
class LoopReport:
    """What one tick of the loops did (nav's CSV / display variables)."""
    turn: float = 0.0
    press: str = ""
    rate: float | None = None
    rate_cmd: float | None = None
    roll_evt: str = ""
    vs: float | None = None
    hold_alt: float | None = None
    sens: int | None = None
    sens_ok: bool = True
    want_sens: int = 1                # the level the phase asked for (Command.sens), 1 by default
    sens_tap: bool = False            # Ins pressed this tick (nav logged its 11-column row)
    ts: float = 1.0
    airborne: bool = False
    events: list = field(default_factory=list)   # mission-log texts (without the time prefix)


# ------------------------------------------------------------------------------------------------- speed hold
class SpeedHold:
    """phases.Throttle (speed hold with the throttle keys: nudges -/= every few seconds from airspeed and its trend,
    one tap = 10 %, 5 % below 10 %). guard(): full power at once when the throttle setting reads below GUARD_THR or
    the speed below GUARD_KT, then straight down to RECOVER_THR at RECOVER_KT and back to the kept target; with
    engine damage (full power doesn't raise the reading) the guard stops pressing (capped). See phases.Throttle for
    the flights behind each number."""
    GAP, BAND, LEAD_BAND = 3.0, 10.0, 6.0
    GUARD_THR, GUARD_KT, GUARD_RETRY = 30, 138, 2.0
    RECOVER_KT, RECOVER_THR = 155, 60

    def __init__(self):
        self.target, self.next_ok, self.hist = None, 0.0, []
        self.guarding, self.saved, self.guard_next = False, None, 0.0
        self.capped, self.pressed_at = None, None
        self.lead_s = 0.0                 # > 0 (landing): act on the speed expected in lead_s s (speed + lead_s x trend), no trend gates

    def max(self, controls): controls.scan(EQUALS, True, TAP); self.target = None

    def idle(self, controls): controls.scan(MINUS, True, TAP); self.target = None

    def guard(self, controls, state, now, ts):
        """-> event text ("" when nothing done). Every tick while airborne in cruise / attack."""
        thr, spd = state.systems.throttle, state.speed_kt
        low = thr < self.GUARD_THR or spd < self.GUARD_KT
        if self.pressed_at is not None and now >= self.pressed_at + self.GUARD_RETRY / ts:
            if thr < 95 and self.capped is None:
                self.capped = thr; self.pressed_at = None
                return f"throttle capped at {thr}% (engine damage: 100 - 4 x damage count) - guard stops pressing"
            self.pressed_at = None
        if low and now >= self.guard_next and self.capped is None:
            if not self.guarding: self.saved = self.target
            controls.scan(EQUALS, True, TAP)
            self.guarding, self.target, self.guard_next, self.pressed_at = True, None, now + self.GUARD_RETRY / ts, now
            return f"THR GUARD ({thr}% {spd} kt)"
        if self.guarding and not low and spd >= self.RECOVER_KT:
            taps = max(0, (thr - self.RECOVER_THR) // 10)
            for _ in range(int(taps)): controls.scan(MINUS, False, TAP)
            self.guarding, self.target, self.next_ok = False, self.saved, now + self.GAP / ts
            return f"thr guard off ({spd} kt, throttle {thr} -> {thr - 10 * taps}%)"
        if self.capped is not None and thr > self.capped: self.capped = None
        return ""

    def step(self, controls, state, now, ts, allow_up=True, thr_floor=None):
        """thr_floor (landing): never lower the throttle below it, and raise it to it whatever the speed. 2026-11-01 (Leck, 18:39): on short final
        the hold cut 40 -> 30 % as the nose-down pitch let the speed rise, which sank the plane (-1 -> -21 ft/s in 3 s) just when it needed power."""
        spd, thr = state.speed_kt, state.systems.throttle
        self.hist.append((now, spd)); self.hist = [h for h in self.hist if h[0] >= now - 3.0]
        if self.guarding or self.target is None or now < self.next_ok or len(self.hist) < 3: return ""
        if thr_floor is not None and thr is not None and thr < thr_floor:
            controls.scan(EQUALS, False, TAP); self.next_ok = now + self.GAP / ts; return "thr+ (floor)"
        trend = (self.hist[-1][1] - self.hist[0][1]) / max(0.5, self.hist[-1][0] - self.hist[0][0]) / ts
        if self.lead_s:
            # 2026-11-01: the thrust lags ~5 s, so the plain band/trend rule overshot every time (110-150 kt swings on final, power 30 <-> 50 %,
            # with the sink swinging in step). Act on where the speed is heading instead.
            err = self.target - (spd + self.lead_s * trend)
            if err > self.LEAD_BAND:
                if not allow_up: return ""
                controls.scan(EQUALS, False, TAP); evt = "thr+"
            elif err < -self.LEAD_BAND:
                if thr_floor is not None and thr is not None and thr <= thr_floor: return ""
                controls.scan(MINUS, False, TAP); evt = "thr-"
            else: return ""
            self.next_ok = now + self.GAP / ts; return evt
        err = self.target - spd
        if err > self.BAND and trend < 1.0:
            if not allow_up: return ""
            controls.scan(EQUALS, False, TAP); evt = "thr+"
        elif err < -self.BAND and trend > -1.0:
            if thr_floor is not None and thr is not None and thr <= thr_floor: return ""
            controls.scan(MINUS, False, TAP); evt = "thr-"
        else: return ""
        self.next_ok = now + self.GAP / ts; return evt


# ------------------------------------------------------------------------------------------------ heading hold
class HeadingHold:
    """nav's heading hold (sensitivity level 1, measured 2026-10-09: a held roll key changes the steady turn rate by
    ~0.28 deg/s per second held). Turn-rate cap 0.8 deg/s (EMV ~10 vs ~18 at 1.5; the planner's TURN_RATE), 2.5 on
    loiter legs (FlyLeg's rate_cap); bank limits 20 deg below 500 ft, 30 above (2026-10-23 fighter-evasion crash), a
    missile evasion's bank_max only above 500 ft."""
    H_GAIN, H_RATE_MAX, H_PER_S = 0.1, 0.8, 0.28
    H_DEAD, H_MIN, H_MAX, H_SETTLE = 0.25, 0.6, 2.5, 2.5
    BANK_LIMIT_LOW, BANK_LIMIT, BANK_LOW_ALT = 20.0, 30.0, 500
    UNSTICK_RATE = 2.5

    def __init__(self):
        self.roll = dict(key=None, release=0.0, next_ok=0.0)
        self.hist = []

    @property
    def key(self): return self.roll["key"]

    def let_go(self, controls):
        """Release the roll key now (sensitivity fix, a hand-over)."""
        if self.roll["key"]: controls.up(self.roll["key"]); self.roll["key"] = None

    def roll_rate(self, now):
        pts = [(t, h) for t, h in self.hist if t >= now - 2.0]
        if len(pts) < 4 or pts[-1][0] - pts[0][0] < 1.0: return None
        t0, h0 = pts[0]; dh = sum(wrap(b[1] - a[1]) for a, b in zip(pts, pts[1:]))
        return dh / (pts[-1][0] - t0)

    # Bank taps (2026-11-09, docs/game/landing-takeoff.md "Roll-tap response"): roll is a POSITION control, one game frame of key-down steps the bank
    # ~0.85 deg and it stays. A flown final held the centreline to 1.5 units with this (roll sd 0.3-0.5 deg), where the rate loop's 1-2.5 s holds
    # (a 3-4 deg step each) swung the bank +-10 deg and the heading +-4. Turn rate per degree of bank was measured 0.065-0.08 deg/s at 200 kt (scales 1/kt).
    BANK_PER_RATE, BANK_REF_KT, BANK_LIM, BANK_DEAD, BANK_ABORT = MK.BANK_PER_RATE, MK.BANK_REF_KT, MK.BANK_LIM, MK.BANK_DEAD, MK.BANK_ABORT
    BANK_GAP = 0.5

    def _bank_step(self, controls, now, state, cmd, turn, ts, bank):
        """One bank tap (key down for one tick, ~one frame) whenever the bank is BANK_DEAD deg from the bank that gives the wanted turn rate,
        at most every BANK_GAP s. -> roll_evt. Never in the tick the previous tap was released (2026-11-10 key log: the ~0.6 s tick is longer
        than BANK_GAP, so the key was released and pressed again in one tick and stayed down - and a held roll key cancels a pitch tap)."""
        roll = self.roll
        if roll["key"] or now < roll.get("bank_next", 0.0) or roll.get("freed") == now: return ""
        cap = cmd.rate_cap if cmd.rate_cap is not None else 0.5
        bank_cmd = MK.bank_cmd(turn, cap, state.speed_kt, self.H_GAIN)
        err = bank_cmd - bank
        if abs(bank) > self.BANK_ABORT: k = "left" if bank > 0 else "right"
        elif abs(err) > self.BANK_DEAD: k = "right" if err > 0 else "left"
        else: return ""
        controls.down(k); roll.update(key=k, release=now, bank_next=now + self.BANK_GAP / ts)
        return f"bank {bank:+.1f}->{bank_cmd:+.1f} {k}"

    def step(self, controls, now, state, cmd, turn, ts, bank, airborne, sens_ok):
        """-> (rate, rate_cmd, roll_evt). bank: the roll angle (nav: only with --auto, else None)."""
        roll, alt, roll_evt = self.roll, state.alt_ft, ""
        self.hist.append((now, state.heading)); self.hist[:] = [h for h in self.hist if h[0] >= now - 3.0]
        if roll["key"] and now >= roll["release"]:
            controls.up(roll["key"]); roll["key"] = None; roll["next_ok"] = now + max(1.2, self.H_SETTLE / ts); roll["freed"] = now
        rate = self.roll_rate(now); rate = None if rate is None else rate / ts
        cap = cmd.rate_cap if cmd.rate_cap is not None else self.H_RATE_MAX
        rate_cmd = max(-cap, min(cap, self.H_GAIN * turn))
        # stuck-key watchdog: a turn this fast with no roll key held by us means the game still sees one held (a lost
        # break code; 2026-10-17 spiral): re-send both releases
        if rate is not None and abs(rate) > self.UNSTICK_RATE and roll["key"] is None and airborne:
            controls.up("left"); controls.up("right"); roll_evt = "UNSTICK"
        roll_hold = cmd.roll_hold is not False and not cmd.roll_lock     # roll_lock: the market gave this tick's keys to the pitch
        if not roll_hold and roll["key"]: controls.up(roll["key"]); roll["key"] = None
        if cmd.bank_taps and bank is not None and airborne and roll_hold and sens_ok:
            return rate, rate_cmd, self._bank_step(controls, now, state, cmd, turn, ts, bank)
        blim = self.BANK_LIMIT_LOW if alt < self.BANK_LOW_ALT else self.BANK_LIMIT
        if cmd.bank_max is not None and alt >= self.BANK_LOW_ALT: blim = max(blim, cmd.bank_max)
        deeper = None if bank is None else ("left" if bank < 0 else "right")
        if bank is not None and airborne and roll_hold and abs(bank) > blim:
            if roll["key"] == deeper: controls.up(roll["key"]); roll["key"] = None; roll_evt = f"BANK LIMIT {bank:+.0f}"
            if roll["key"] is None and abs(bank) > blim + 5 and now >= roll.get("bank_next", 0.0):
                k = "right" if bank < 0 else "left"
                controls.down(k); roll.update(key=k, release=now + 0.8 / ts, bank_next=now + 1.5 / ts)
                roll_evt = f"BANK {bank:+.0f} -> {k}"
        if sens_ok and airborne and roll_hold and rate is not None and roll["key"] is None and now >= roll["next_ok"]:
            err = rate_cmd - rate
            if abs(err) > self.H_DEAD:
                k = "right" if err > 0 else "left"; hold = max(0.5, max(self.H_MIN, min(self.H_MAX, abs(err) / self.H_PER_S)) / ts)
                if bank is not None and k == deeper and abs(bank) > 0.8 * blim:
                    roll_evt = f"bank {bank:+.0f}: no deeper"
                else:
                    controls.down(k); roll.update(key=k, release=now + hold); roll_evt = f"{k} {hold:.1f}s"
        return rate, rate_cmd, roll_evt


# ----------------------------------------------------------------------------------------------- altitude hold
class AltitudeHold:
    """nav's altitude hold (alt_hold_mem.py tuning): a vertical-speed target KP x (hold - alt) within +-VS_MAX, pitch
    taps of PRESS s at least MIN_GAP (x speed / 200) apart, outside a deadband. Guards: below the floor or a predicted
    sink under it -> 0.6 s nose-up ("UP!"); a fast sink -> "SINK!"; near the stall high up and not sinking, no pull."""
    KP, VS_MAX, DEADBAND, PRESS, MIN_GAP, FLOOR = 0.25, 15.0, 6.0, 0.5, 1.2, 250
    STALL_KT = 140
    LOW_ALT, SINK_LOOK_S, SINK_LOW_VS, NO_PUSH_BANK = 500, 8.0, -15.0, 15.0
    SLOW_HOLD_ALT = 400

    def __init__(self, alt_file=None):
        self.alt_file = None if alt_file is None else Path(alt_file)
        self.hist, self.last_press = [], 0.0
        self.trim, self.last_tap = None, 0.0          # pitch_step: pitch (deg) that gives vs = 0 at this speed, learned; last tap time

    # Pitch is a POSITION control (2026-11-01, level flight at 256 kt, taps read at 10 Hz): a nose-up tap of 0.5 s steps the pitch +2.8 deg and
    # a nose-down tap of 0.5 s -1.2 deg, immediately, and it then stays put; vs follows pitch at ~VS_PER_DEG_KT x kt ft/s (real) per deg.
    # The vs-error taps above lag ~1.5 s behind the pitch they cause and overshot (the landing sinks of -3 .. -18 ft/s at 3 deg of pitch swing).
    UP_DEG_PER_S, DOWN_DEG_PER_S, VS_PER_DEG_KT = 5.6, 2.4, 0.026
    P_DEAD, P_GAP, TRIM_TAU = 0.35, 0.7, 4.0
    P_MIN_HOLD, P_MAX_HOLD = 0.12, 0.6

    def pitch_step(self, controls, clock, now, state, tvs, vs, ts, floor=None):
        """Fly vertical speed tvs (ft/s real) through the pitch: target = learned trim + tvs / (VS_PER_DEG_KT x kt), one tap sized to the
        pitch error. The trim (pitch at vs 0) is the low-pass of pitch - vs / gain, updated only while the pitch has been still."""
        pitch, kt = state.att.pitch, max(60.0, state.speed_kt)
        gain = self.VS_PER_DEG_KT * kt
        if vs is not None and now - self.last_tap > 1.8 / ts:
            est = pitch - vs / gain
            a = min(1.0, 0.25 / ts / self.TRIM_TAU * 4) if self.trim is not None else 1.0
            self.trim = est if self.trim is None else self.trim + a * (est - self.trim)
        if self.trim is None: return ""
        target = self.trim + tvs / gain
        # floor: below ~3 deg at 130-140 kt with flaps the plane sank 17-21 ft/s (2026-11-01 Leck 2.1 deg; the 10-31 crash 1.2 deg), the
        # clean landings flew 3.8-5.5 deg at 5-9 ft/s. The vs-per-degree gain is not linear in speed, so the model undershoots the sink.
        if floor is not None: target = max(target, floor)
        err = target - pitch
        if abs(err) <= self.P_DEAD or now - self.last_tap < self.P_GAP / ts: return ""
        if err > 0: controls.tap(NOSE_UP, max(self.P_MIN_HOLD, min(self.P_MAX_HOLD, err / self.UP_DEG_PER_S)))
        else: controls.tap(NOSE_DOWN, max(self.P_MIN_HOLD, min(self.P_MAX_HOLD, -err / self.DOWN_DEG_PER_S)))
        self.last_tap = now
        return f"pitch {err:+.1f}"

    def read_alt_file(self, base):
        """nav: a number (ft) written to logs/nav/ALT changes the hold mid-flight (only while a hold is on)."""
        if base is not None and self.alt_file is not None and self.alt_file.exists():
            try: return float(self.alt_file.read_text().split()[0])
            except (ValueError, IndexError, OSError): pass
        return base

    @staticmethod
    def hold_target(cmd, base):
        """nav's hold_alt: the leg's alt_ft (FlyLeg's Command.alt) or the base, then the overrides alt / alt_cap /
        alt_min. In the merged Command `alt` is the top override's alt or the leg's; None base = no hold at all."""
        if base is None: return None
        h = cmd.alt if cmd.alt is not None else base
        if cmd.alt_cap is not None: h = min(h, cmd.alt_cap)
        if cmd.alt_min is not None: h = max(h, cmd.alt_min)
        return h

    def step(self, controls, clock, now, state, cmd, hold_alt, phase, ts, banked_roll, airborne, sens_ok):
        """-> (press, vs). banked_roll: the roll angle when known (nav: with --auto) else None."""
        alt, spd = state.alt_ft, state.speed_kt
        vs_max = cmd.vs_max if cmd.vs_max is not None else self.VS_MAX
        press, vs = "", None
        if hold_alt is None or cmd.alt_hold is False or cmd.pitch_deg is not None: return press, vs     # pitch_deg: the phase flies the pitch itself (GunAttack, Landing)
        # vertical speed over the last ~1.5 s; no estimate -> no press (2026-10-17: a stale 0 flew into the ground)
        self.hist.append((now, alt)); self.hist = [h for h in self.hist if h[0] >= now - 1.5]
        span = self.hist[-1][0] - self.hist[0][0]
        vs = (self.hist[-1][1] - self.hist[0][1]) / span / ts if len(self.hist) >= 2 and span >= 0.4 else None
        # descents near the ground at most 8 ft/s (a 15 ft/s descent at 340 kt overshot to -40 ft/s, 2026-10-18)
        dn = min(vs_max, 8.0) if alt < 700 and cmd.vs_max is None else vs_max
        tvs = max(-dn, min(vs_max, self.KP * (hold_alt - alt)))
        if cmd.vs_target is not None: tvs = cmd.vs_target
        dband = cmd.deadband if cmd.deadband is not None else self.DEADBAND
        gap = self.MIN_GAP * max(1.0, spd / 200.0)
        if cmd.pitch_ctl and cmd.vs_target is not None and airborne and sens_ok:
            press = self.pitch_step(controls, clock, now, state, tvs, vs, ts, cmd.pitch_floor)
            if press: self.last_press = clock.now()
            return press, vs
        slow = phase in ("route", "attack", "strafe") and spd < self.STALL_KT and alt > self.SLOW_HOLD_ALT and (vs is None or vs > -5)
        if airborne and sens_ok and vs is not None and slow:
            press = "slow: no pull"
        elif airborne and sens_ok and vs is not None:
            floor = cmd.floor if cmd.floor is not None else max(80, min(self.FLOOR, hold_alt - 100))
            look = self.SINK_LOOK_S if alt < self.LOW_ALT else 5.0
            predict = cmd.floor is None and alt + look * vs < floor
            banked = banked_roll is not None and abs(banked_roll) > self.NO_PUSH_BANK
            if (alt < floor or predict) and vs < 5 and now - self.last_press >= 0.8:
                controls.tap(NOSE_UP, 0.6); press = "UP!"
            elif vs < -40 and alt < 1000 + 15 * -vs and now - self.last_press >= 0.8:
                controls.tap(NOSE_UP, 0.6); press = "SINK!"
            elif cmd.floor is None and alt < self.LOW_ALT and vs < self.SINK_LOW_VS and now - self.last_press >= 0.8:
                controls.tap(NOSE_UP, 0.6); press = "SINK!"
            elif now - self.last_press >= gap:
                if vs < tvs - dband * ts: controls.tap(NOSE_UP, self.PRESS); press = "up"
                elif vs > tvs + dband * ts and not (phase == "takeoff" and alt < CLIMB_ALT) and not banked:
                    controls.tap(NOSE_DOWN, self.PRESS); press = "down"
        if press and press != "slow: no pull": self.last_press = clock.now()
        return press, vs


# --------------------------------------------------------------------------------------------------- flaps rule
class FlapsRule:
    """Slow flight (engine damage, a sag): flaps down cut the stall from ~120 to ~90 kt; up again once fast - only the
    flaps this rule lowered."""
    FLAPS_SLOW_KT, FLAPS_UP_KT = 140, 180

    def __init__(self): self.slow_flaps = False

    def step(self, controls, state, now, toggled):
        spd, flags = state.speed_kt, state.systems.flags
        if spd < self.FLAPS_SLOW_KT and not flags & FLAPS:
            if controls.toggle(Toggle(Action.FLAPS_TOGGLE, True), state, now, toggled) and not self.slow_flaps:
                self.slow_flaps = True; return f"slow ({spd} kt): flaps down"
        elif self.slow_flaps and spd > self.FLAPS_UP_KT and flags & FLAPS:
            if controls.toggle(Toggle(Action.FLAPS_TOGGLE, False), state, now, toggled):
                self.slow_flaps = False; return f"flaps up ({spd} kt)"
        return ""


# ----------------------------------------------------------------------------------------------- sink guard
class SinkGuard:
    """Low-altitude sink recovery (2026-11-03). The 2026-11-02 Kolobrzeg flight sank 149 -> 0 ft in 4 s (vs -16 -> -73 ft/s, pitch +7 -> -5 deg,
    over flat sea) while the altitude hold sent one 0.6 s "UP!" tap (~+3 deg) per ~1.5 s, and the same hold had let it sag 277 -> 44 ft an
    hour earlier. The hold's guards are too weak and too slow for a steep sink, so this takes the pitch over:

      trigger   (vs < -MIN_SINK and alt < ALT_MAX and alt / -vs < TTI_S)  or  (alt < LOW_ALT and vs < -LOW_SINK)
      recover   pitch is a position control, so aim at ONE goal pitch = trim + RECOVER_VS / (VS_PER_DEG_KT x kt), trim = pitch - vs / gain,
                capped; re-aimed only once the pitch has been still for SETTLE_S (vs lags the pitch it caused by ~1.5 s: re-aiming from a
                lagging vs overshot to +14 deg / +40 ft/s in the model); tap NOSE_UP toward it, sized by the measured rate of the last tap
      boost     when one sensitivity-1 tap cannot reach the goal, Ins once to level 2 (BOOST_TO): the same tap moves the nose ~2.5x as far
                (eject.py: pitch gain 17 vs 6 at level 1, live 2026-10-29). Never level 3 (it crashed a flight 2026-10-14): a reading of 3
                gets no pitch taps, only Ins back round to 1
      exit      vs >= EXIT_VS and alt >= EXIT_ALT after HOLD_S; then, if the guard raised the sensitivity, Ins back to 1 (the pitch stays put
                while it does), then the loops and the phases carry on. While the guard owns the stick the heading hold, altitude hold,
                speed hold and the sensitivity fix are all off (at level 2 a held roll key is ~4x as fast).
    Only in PHASES, and in attack / strafe only when the phase flies by vertical speed or pitch itself (Command.vs_target / pitch_ctl /
    pitch_deg): takeoff, landing and the hand-over never see it. UNTESTED live: the level-2 tap size (up_rate[2] starts at a cautious 2.5x
    and learns from the taps), and the trigger thresholds against real attack runs. Altitude is MSL (the guard has no ground height), so over
    high ground it fires later than it should: TerrainEscape is still what avoids mountains."""
    PHASES = ("route", "attack", "strafe")
    TTI_S, MIN_SINK, ALT_MAX, LOW_ALT, LOW_SINK = 7.0, 8.0, 400, 50, 4.0
    EXIT_VS, EXIT_ALT, HOLD_S = 4.0, 60, 1.0
    # 2026-11-07 loop run 3: in a go-around the guard held the stick for 170 s at 30-60 ft, never reaching EXIT_VS / EXIT_ALT, with the
    # throttle left at 40 % (the speed hold is off while the guard flies) until it flew into the ground. In the landing phase, after STUCK_S
    # of recovery with the sink stopped (vs >= STUCK_VS) it hands back anyway; it re-arms at once if the plane sinks again. Loops also gives
    # full power meanwhile (Loops.full_power, landing only).
    STUCK_S, STUCK_VS = 8.0, 0.0
    RECOVER_VS = 10.0                                  # ft/s: the climb the goal pitch is aimed at
    PITCH_CAP, PITCH_CAP_SLOW, SLOW_KT = 14.0, 9.0, 140
    P_DEAD, P_GAP, EVAL_S, SETTLE_S = 0.5, 0.35, 0.9, 2.0
    UP_RATE0 = {1: AltitudeHold.UP_DEG_PER_S, 2: 2.5 * AltitudeHold.UP_DEG_PER_S}   # deg of pitch per s of nose-up key, by sensitivity level
    HOLD_MIN, HOLD_MAX = 0.1, {1: 0.6, 2: 0.35}
    BOOST, BOOST_TO, RAISE_ERR, INS_GAP, INS_MAX = True, 2, 1.0, 0.6, 3
    VS_WINDOW_S, VS_SPAN_S, VS_MAX_SPAN_S = 1.5, 0.4, 3.0       # the window is the hold's: a blocking tap + a read can leave one sample in 1 s

    def __init__(self):
        self.state, self.hist, self.last_vs = "off", [], None
        self.up_rate = dict(self.UP_RATE0)
        self.vs = None
        self._reset()

    def _reset(self):
        self.t0 = self.eval_t = self.last_tap = self.last_ins = -1e9
        self.goal, self.last, self.raised, self.ins_n = None, None, False, 0

    @property
    def active(self): return self.state != "off"

    def _vs(self, now, alt, ts):
        self.hist.append((now, alt))
        while len(self.hist) > 2 and self.hist[1][0] <= now - self.VS_WINDOW_S: self.hist.pop(0)   # the window, plus the sample before it when a tap + read made a gap
        span = self.hist[-1][0] - self.hist[0][0]
        self.vs = (self.hist[-1][1] - self.hist[0][1]) / span / ts if len(self.hist) >= 2 and self.VS_SPAN_S <= span <= self.VS_MAX_SPAN_S else None
        return self.vs

    def _ins(self, controls, clock, now):
        controls.tap("ins", TAP); self.last_ins = clock.now(); self.ins_n += 1

    def step(self, controls, clock, now, state, cmd, phase, ts, airborne):
        """-> (active, press, events). active: the guard owns the keys this tick (the caller skips every other loop)."""
        alt, sens, events, press = state.alt_ft, state.sensitivity, [], ""
        vs = self._vs(now, alt, ts)
        if vs is not None: self.last_vs = vs
        # cmd.sink_guard: a phase outside PHASES opts in (the landing's go-around and circuit: the 2026-11-07 go-around sank from 138 ft at
        # -37 ft/s into the ground with no guard), even while it flies by pitch itself
        eligible = airborne and vs is not None and not cmd.guard_off and (cmd.sink_guard or (phase in self.PHASES and (
            phase == "route" or (cmd.vs_target is None and not cmd.pitch_ctl and cmd.pitch_deg is None))))
        if self.state == "off":
            if not eligible: return False, press, events
            tti = alt / -vs if vs < 0 else float("inf")
            if not ((vs < -self.MIN_SINK and alt < self.ALT_MAX and tti < self.TTI_S) or (alt < self.LOW_ALT and vs < -self.LOW_SINK)):
                return False, press, events
            self._reset(); self.state, self.t0 = "recover", now
            events.append(f"SINK GUARD: {alt} ft, vs {vs:+.0f} ft/s, {tti:.1f} s to the ground, pitch {state.att.pitch:+.1f}, sens {sens} - pulling up")
        if self.state == "recover":
            left = phase not in self.PHASES and not cmd.sink_guard           # the phase ended under us: hand back
            stuck = phase == "landing" and now - self.t0 >= self.STUCK_S / ts and vs is not None and vs >= self.STUCK_VS
            if left or stuck or (now - self.t0 >= self.HOLD_S / ts and vs is not None and vs >= self.EXIT_VS and alt >= self.EXIT_ALT):
                events.append(f"SINK GUARD: {'level after ' + str(round(self.STUCK_S)) + ' s, handing back' if stuck and not left else 'clear'} at {alt} ft, vs {0 if vs is None else vs:+.0f} ft/s, pitch {state.att.pitch:+.1f}"
                              + (", sensitivity back to 1" if self.raised and sens != 1 else ""))
                self.state = "restore" if self.raised and sens != 1 else "off"
            else:
                press = self._pitch(controls, clock, now, state, vs if vs is not None else self.last_vs, ts, events)
                return True, press, events
        if self.state == "restore":
            if sens in (None, 1) or self.ins_n > 8: self.state = "off"; return False, press, events
            if clock.now() - self.last_ins >= self.INS_GAP / ts: self._ins(controls, clock, now); press = "SINK GUARD: Ins"
            return True, press, events
        return False, press, events

    def _pitch(self, controls, clock, now, state, vs, ts, events):
        pitch, kt, sens, press = state.att.pitch, max(60.0, state.speed_kt), state.sensitivity, ""
        if self.last is not None:                                              # what the last tap did -> that level's rate
            p0, hold, lvl = self.last; self.last = None
            if hold >= 0.15 and lvl == sens and pitch > p0:
                base = self.UP_RATE0[lvl]; self.up_rate[lvl] = max(0.5 * base, min(2.0 * base, 0.5 * self.up_rate[lvl] + 0.5 * (pitch - p0) / hold))
        if sens not in self.up_rate:                                           # level 3 / unknown: no pitch taps, round to 1
            if sens is not None and clock.now() - self.last_ins >= self.INS_GAP / ts:
                self._ins(controls, clock, now); return "SINK GUARD: Ins (level 3)"
            return press
        if vs is None: return press                                            # no sink estimate yet (a gap in the reads): next tick
        cap = self.PITCH_CAP if kt >= self.SLOW_KT else self.PITCH_CAP_SLOW
        # the goal is the pitch that gives vs = RECOVER_VS: trim (the pitch for vs 0, from the pitch and the sink) + RECOVER_VS / gain. vs lags
        # the pitch it caused, so the trim is only re-read once the pitch has been still for SETTLE_S (as AltitudeHold.pitch_step does)
        if self.goal is None or (now - self.last_tap >= self.SETTLE_S / ts and now - self.eval_t >= self.EVAL_S / ts):
            gain = AltitudeHold.VS_PER_DEG_KT * kt
            self.goal = min(cap, pitch - vs / gain + self.RECOVER_VS / gain); self.eval_t = now
        err = self.goal - pitch
        expect = 0.0
        if err > self.P_DEAD and now - self.last_tap >= self.P_GAP / ts:
            hold = max(self.HOLD_MIN, min(self.HOLD_MAX[sens], err / self.up_rate[sens]))
            controls.tap(NOSE_UP, hold); self.last_tap = clock.now(); self.last = (pitch, hold, sens)
            expect = hold * self.up_rate[sens]; press = f"SINK GUARD pitch {err:+.1f} s{sens}"
        if self.BOOST and sens == 1 and self.ins_n < self.INS_MAX and err - expect > self.RAISE_ERR and clock.now() - self.last_ins >= self.INS_GAP / ts:
            self._ins(controls, clock, now); self.raised = True; press = (press + " + Ins").strip()
        return press


# --------------------------------------------------------------------------------------------- sensitivity fix
class SensitivityFix:
    """Keyboard sensitivity must be level 1 (all tuning assumes it; level 3 crashed the plane 2026-10-14). If it
    isn't: let go of the roll key and press Ins (0.2 s: longer auto-repeats two steps) every 1.5 s until it is."""
    GAP_S = 1.5

    def __init__(self): self.next = 0.0

    def step(self, controls, clock, now, sens):
        """-> True when Ins was pressed."""
        if now >= self.next:
            controls.tap("ins", TAP); self.next = clock.now() + self.GAP_S
            return True
        return False


# ---------------------------------------------------------------------------------------------------- all loops
class Loops:
    """The loops in nav's order: sensitivity fix, heading hold, altitude hold, flaps rule + throttle guard, speed
    hold. Loops(clock, modes, alt_file=None, speed=None); speed: the SpeedHold Controls shares."""

    def __init__(self, clock, modes, alt_file=None, speed=None):
        self.clock, self.modes = clock, modes
        self.sens = SensitivityFix()
        self.heading = HeadingHold()
        self.altitude = AltitudeHold(alt_file)
        self.guard = SinkGuard()
        self.flaps = FlapsRule()
        self.speed = speed if speed is not None else SpeedHold()
        self.climbed = False
        self.power_next = -1e9

    POWER_THR, POWER_RETRY = 95, 2.0

    def full_power(self, controls, state, now, ts):
        """Shift+= while the throttle reads under POWER_THR, at most every POWER_RETRY s (2026-11-07 loop run 3: the go-around's one
        THROTTLE_MAX on entry left the throttle at 40 % for the rest of the flight). A damaged engine (SpeedHold.capped) gets no presses."""
        thr = state.systems.throttle
        if thr is None or thr >= self.POWER_THR or now < self.power_next or self.speed.capped is not None: return ""
        controls.scan(EQUALS, True, TAP); self.power_next = now + self.POWER_RETRY / ts
        return f"full power ({thr}%)"

    def airborne(self, state):
        """nav: never act on the ground (takeoff roll included), but once above CLIMB_ALT stay in control at any
        height (the old alt > 150 test let go below 150 ft and the 2026-10-16 flight sank into the ground)."""
        self.climbed = self.climbed or state.alt_ft > CLIMB_ALT
        return self.climbed or state.alt_ft > 150

    def let_go(self, controls): self.heading.let_go(controls)

    def step(self, controls, state, cmd, ctx, phase, takeoff_active=False, now=None):
        """One tick. cmd: the merged Command (heading = the final want). phase: nav's phase string (takeoff, route,
        attack, strafe, landing, landed, handover). takeoff_active: a Takeoff phase is running (nav: tko not finished)."""
        m = self.modes
        now = ctx.now() if now is None else now
        rep = LoopReport()
        want = cmd.heading if cmd.heading is not None else state.heading
        rep.turn = turn = wrap(want - state.heading)
        rep.airborne = airborne = self.airborne(state)
        rep.sens = sens = state.sensitivity
        want_sens = cmd.sens if cmd.sens is not None else 1          # Command.sens: a phase may fly at level 2 (GunAttack's dive)
        rep.want_sens = want_sens
        rep.sens_ok = sens_ok = sens == want_sens                    # where the Ins presses aim
        gain_ok = sens == 1                                          # the heading and altitude loops' gains are level 1's
        rep.ts = ts = state.ts
        # the sink guard owns the stick (and the sensitivity key) while it recovers: nothing else presses a key that tick
        g_on, g_press, g_events = self.guard.step(controls, self.clock, now, state, cmd, phase, ts, airborne)
        rep.events.extend(g_events)
        # full power while the guard recovers (the speed hold is off) and through a landing go-around (Command.throttle_max)
        power = m.auto and airborne and phase == "landing" and (g_on or cmd.throttle_max)   # landing only: route recoveries flew well live
        p_evt = self.full_power(controls, state, now, ts) if power else ""
        if g_on:
            self.heading.let_go(controls)
            rep.press, rep.vs, rep.sens_ok = (g_press + " " + p_evt).strip(), self.guard.vs, True
            rep.hold_alt = AltitudeHold.hold_target(cmd, self.modes.alt)
            return rep
        if not sens_ok and (m.hdg or m.alt is not None):
            self.heading.let_go(controls)
            rep.sens_tap = self.sens.step(controls, self.clock, now, sens)
        elif not gain_ok:
            self.heading.let_go(controls)                            # level 2 on request: no roll keys (a held one is ~4x as fast)
        bank = state.att.roll if m.auto else None
        if m.hdg:
            rep.rate, rep.rate_cmd, rep.roll_evt = self.heading.step(controls, now, state, cmd, turn, ts, bank, airborne, gain_ok)
        m.alt = self.altitude.read_alt_file(m.alt)
        rep.hold_alt = hold_alt = AltitudeHold.hold_target(cmd, m.alt)
        rep.press, rep.vs = self.altitude.step(controls, self.clock, now, state, cmd, hold_alt, phase, ts, bank, airborne, gain_ok)
        if m.auto and airborne and phase in ("route", "attack", "strafe") and not takeoff_active:
            ev = self.flaps.step(controls, state, now, ctx.toggled)
            if ev: rep.events.append(ev)
            g = self.speed.guard(controls, state, now, ts)
            if g: rep.press = (rep.press + " " + g).strip(); rep.events.append(g)
        # no throttle presses while an attack holds the nose (a press blocks ~0.6 s: the pop overshot to +23.5)
        self.speed.lead_s = 5.0 if phase == "landing" else 0.0
        if p_evt: rep.press = (rep.press + " " + p_evt).strip()
        if m.auto and airborne and phase not in ("landed", "handover") and cmd.alt_hold is not False and not power:
            thr_evt = self.speed.step(controls, state, now, ts, allow_up=not cmd.no_thr_up, thr_floor=cmd.thr_floor)
            rep.press = (rep.press + " " + thr_evt).strip()
        return rep
