"""GunAttack (scripts/phases.py GunAttack) on step(state, ctx) -> Command.

Strafe a ground target with the gun: run-in -> arm -> dive -> pull -> check, then extend and come back for another pass until
it's dead, the gun is empty or MAX_PASSES are flown. REWRITTEN 2026-11-12 from five hand-flown passes at a Tank Farm
(docs/game/weapons.md "Gun passes flown by hand", memlog 1794536023) after the autopilot's pass of 2026-11-11 flew into the ground
(1500 ft / -12 deg dive, pull at 481 ft at 291 kt and a pitch rate it did not have at keyboard sensitivity 1, and no round fired):

  runin   RUN_FT (580), PASS_KT (300) at sensitivity 1, heading and altitude holds on, toward the target.
  arm     SENS_LEAD_U before the push point: Command.sens = 2 (the loops press Ins). At level 2 one tap moves the nose 5-6 deg and a
          pop-up climbs 7-8 deg/s; level 1 manages ~3.5 deg/s held, which is why the level-1 passes spread 120-150 rounds over 2.5 km
          and missed. The heading / altitude holds are off at level 2 (Loops: their gains are level 1's), so the pass is short.
  dive    ONE shallow band (-5 deg: the descent per frame k = round(r sin(-pitch)) picks the range; k0 = 2 at fs 5), set at the push
          point where that band's impact lands LEAD_U past the target. The plane then sinks and the impact walks back through the target
          (the three kills fired 40 / 64 / 88 rounds from 2.8 km -> 0.9 km). Fire while the CCIP impact is inside the window
          (-FIRE_SHORT_U .. +FIRE_LONG_U along, 2 radii across), at most MAX_PASS_ROUNDS a pass.
  pull    at the first of: the altitude one tick ahead <= HARD_FLOOR (260 ft), < MIN_TTI_S to the ground, the impact walked
          past the target, the round cap. Nose-up held to PULL_TO (a level-2 pop-up takes ~1 s). The SinkGuard stays out of the dive.
  check   sensitivity back to 1 (Ins 2 -> 3 -> 1 through the loops), let the last bullets land, read the target, then extend / turn.
Aiming is the flight-validated CCIP (f19.rules.weapons.ccip): bullet velocities are whole units a frame, so the pitch only has to
sit inside a band. UNTESTED in the autopilot: everything above (the five passes were flown by hand); the pitch tap size at level 2
(Controls taps |err| / 6 deg/s) and the Ins 1 -> 2 timing (SENS_LEAD_U).

What used to be keys / reads:
  Backspace held (key_down / key_up)  Command.gun_fire (True = held this tick); re-press -> Command.gun_repress when the
                                      rounds haven't moved for 0.8 s. Controls must ALSO re-press the trigger when the
                                      set of other held keys changed since the last tick it was held (db._held rule).
  pitch tap toward a band             Command.pitch_deg + pitch_tol (one tap this tick; this phase spaces them 0.15 s)
  nose-up held in the pull            Command.pitch_hold = "up" (held while set)
  abort() on done                     nothing: Controls releases the trigger / pitch hold when they are no longer set
  read_gun / read_target              state.systems.gun_rounds, frame_scale, gun_slots / state.target_records
"""
import math


from f19.core.units import GAME_PER_WALL
from f19.rules.weapons import ccip, gun_kill_radius

from f19.pilot.phases._common import K, bearing, command_of, game_dist, wrap


class GunAttack:
    name, priority = "gun_attack", 20
    RUN_FT, PASS_KT = 580, 300                         # run-in height and speed (hand-flown kills: pass 4 dived from 579 ft, 290-360 kt; 450 ft left no
                                                       # room: the 2026-11-12 pass pulled after ~1 s of fire at 340 ft with the impact still 18 u long)
    PUSH_PITCH, LEAD_U = 5.2, 15                       # the dive band (k0 = 2 at fs 5); push where it lands LEAD_U past the target
    MAX_DIVE_DEG = 9.0                                 # no band steeper than this (k <= r sin 9 deg = 3 at fs 5: sink <= ~90 ft/s)
    SENS_LEAD_U, DIVE_SENS = 45, 2                     # Ins to level 2 this far before the push (~4 s at 300 kt; the Ins took ~1.4 s live)
    SETTLE_S = 1.6                                     # the dive is SET over ~2 ticks of 0.8 s (live: +1.9 -> -6.2 deg took 2.4 s): push this much earlier
    PITCH_RATE_L2 = 11.0                               # deg/s of key at level 2 (one 0.5 s tap moved the nose 5-6 deg in the hand-flown passes)
    ALIGN_DEG, BIAS_GAIN, BIAS_MAX = 1.0, 0.2, 4.0     # heading error allowed at arm / push (1 deg = 4 u at 3 km, the kill radius is 6); integral trim of the heading hold's residual
    GIVE_UP_S = 120.0                                  # real s in extend / turn before the attack is given up (2026-11-12: 230 s in a fight, then dead)
    HARD_FLOOR = 260                                   # pull when the altitude one tick (+0.2 s) ahead would be under this; the hand-flown passes pulled at 288-333 ft
    MIN_TTI_S = 3.5                                    # ... or when the ground is this many (game-corrected real) s away
    PULL_TO, PULL_MAX_S = 4.0, 1.5                     # hold nose-up until this pitch (or this long): ~1 s at level 2
    FIRE_SHORT_U, FIRE_LONG_U, MAX_PASS_ROUNDS = 45, 40, 130   # fire while the impact is this far short / long of the target (the three kills had the
                                                       # CCIP 5-48 u short and 6-19 u long at the 1 Hz samples: the pose lag is that big); rounds a pass
    PITCH_RATE, TAP_MIN, TAP_MAX = 6.0, 0.08, 0.5      # deg/s while a pitch key is held (Controls' tap size; ~right at level 2)
    MAX_OFF, EXTEND_KM, MAX_PASSES = 3.0, 6.0, 5       # run-in heading error allowed at the push; extension before a re-attack
    TAP_GAP_S = 0.15                                   # after a pitch tap (was time.time() + 0.15 after the blocking tap)

    def __init__(self, record, target):
        self.record, self.T = record, target
        self.state, self.passes, self.log, self.next_ok = "runin", 0, [], 0.0
        self.k = None; self.firing = False; self.fire_t = None; self.rounds_at = None; self.pulse = False
        self.hist = []; self.last_t = None; self.cycle = 0.5; self.pull_t = None
        self.run_hdg = None; self.bottom = None; self.fired = 0; self.rounds0 = None; self.arm_t = None
        self.bias = 0.0; self.t_loose = None             # heading trim (integral of the hold's residual); when extend / turn began
        self.preds, self.last_imp = [], None             # (real s, CCIP point, CCIP miss) of the last few seconds; the last impact logged
        self.want_sens = 1                               # the keyboard sensitivity this phase wants now (the arbiter lets level 2 through)
        self.done = False

    @property
    def target_reads(self): return (self.record,)

    def wants_control(self, state, ctx): return not self.done

    # -- helpers
    def _fire(self, on, now, rounds, out):
        if on and not self.firing:
            out["gun_fire"] = True; self.firing, self.fire_t, self.rounds_at = True, now, rounds
        elif not on and self.firing:
            self.firing = False                                    # gun_fire unset: released
        elif on:
            # a re-press when the rounds haven't moved in 0.8 s of trigger (no typematic repeat at all); Controls adds
            # the re-press when another key was pressed or released since the last cycle (that stops the repeat)
            if rounds != self.rounds_at: self.rounds_at, self.fire_t = rounds, now
            elif now - self.fire_t > 0.8: self.pulse = True
            out["gun_fire"] = True
            if self.pulse: out["gun_repress"] = True

    def _pitch_to(self, state, want, tol, now, ts, out):
        err = want - state.att.pitch
        if abs(err) <= tol or now < self.next_ok: return ""
        hold = max(self.TAP_MIN, min(self.TAP_MAX, abs(err) / self.PITCH_RATE / ts))
        out["pitch_deg"], out["pitch_tol"] = want, tol; self.next_ok = now + self.TAP_GAP_S
        return f"pitch {'up' if err > 0 else 'down'} {hold:.2f}s"

    def _kmax(self, fs):
        return max(1, int((112 // max(fs, 1)) * math.sin(math.radians(self.MAX_DIVE_DEG))))

    def _bands(self, state, p, fs, nslots):
        """[(k, pitch, impact, along error)] for every descent band up to MAX_DIVE_DEG: along error > 0 = impact past the target."""
        r = 112 // max(fs, 1); out = []; hdg, alt = state.heading, state.alt_ft
        ux, uy = math.sin(math.radians(hdg)), -math.cos(math.radians(hdg))
        for k in range(1, self._kmax(fs) + 1):
            pit = -math.degrees(math.asin(k / r))
            c = ccip(p[0], p[1], alt, pit, hdg, fs, nslots)
            if c: out.append((k, pit, c, (c[0] - self.T[0]) * ux + (c[1] - self.T[1]) * uy))
        return out

    def _along_cross(self, c, hdg):
        """Impact point c relative to the target along / across the heading (units; along > 0 = past the target)."""
        ux, uy = math.sin(math.radians(hdg)), -math.cos(math.radians(hdg))
        dx, dy = c[0] - self.T[0], c[1] - self.T[1]
        return dx * ux + dy * uy, dx * uy - dy * ux

    def _abort_pass(self, hdg, why):
        self.log.append(f"pass {self.passes + 1}: {why} - extending")
        self.state, self.run_hdg = "extend", hdg; self.want_sens = 1

    def step(self, state, ctx):
        n_log = len(self.log)
        out = self._step(state, ctx)
        if out.get("done"): self.done = True; self.want_sens = 1
        return command_of(out, self.log[n_log:])

    def _step(self, state, ctx):
        now, ts, p = ctx.now(), state.ts, state.xy
        alt, hdg, pitch, opp = state.alt_ft, state.heading, state.att.pitch, state.opp
        rounds, fs, nslots = state.systems.gun_rounds, state.frame_scale, state.gun_slots
        if self.rounds0 is None: self.rounds0 = rounds
        if self.last_t is not None: self.cycle = 0.7 * self.cycle + 0.3 * (now - self.last_t)
        self.last_t = now
        self.hist.append((now, alt)); self.hist = [h for h in self.hist if h[0] >= now - 1.0]
        sink = max(0.0, -(self.hist[-1][1] - self.hist[0][1]) / max(0.3, self.hist[-1][0] - self.hist[0][0]) / ts)
        d = game_dist(p, self.T); brg = bearing(p, self.T); off = wrap(brg - hdg)
        radius = gun_kill_radius(opp)                              # kill if the impact is within v x 6 / (opp + 2) units of the target
        c = ccip(p[0], p[1], alt, pitch, hdg, fs, nslots)
        miss = game_dist(c, self.T) if c else None
        self._log_impact(state, now, ts, fs, c, miss, radius)
        if self.state in ("runin", "arm") and state.sensitivity == 1 and abs(off) < 4.0:      # the level-1 hold leaves ~1 deg: trim it out
            self.bias = max(-self.BIAS_MAX, min(self.BIAS_MAX, self.bias + self.BIAS_GAIN * off))
        out = dict(want=wrap(brg + (self.bias if self.state in ("runin", "arm") else 0.0)), speed_kt=self.PASS_KT, sens=self.want_sens if self.want_sens != 1 else None,
                   banner=f"  AUTO GUN record {self.record}: {self.state}   pass {self.passes + 1}/{self.MAX_PASSES}"
                   f"   {d / K:.2f} km, {off:+.1f} deg off   rounds {rounds}   CCIP miss {'-' if miss is None else f'{miss:.1f}'} u   sens {state.sensitivity}")
        r = 112 // max(fs, 1); k0 = max(1, min(self._kmax(fs), round(r * math.sin(math.radians(self.PUSH_PITCH)))))
        c0 = ccip(p[0], p[1], alt, -math.degrees(math.asin(k0 / r)), hdg, fs, nslots)
        closure = self.SETTLE_S * state.speed_kt * 0.03292              # units flown while the nose goes down (64 u/km, 0.5144 m/s per kt)
        push_at = (game_dist(p, c0) if c0 else 0) + self.LEAD_U + closure
        if self.state == "runin":
            out.update(alt=self.RUN_FT, vs_max=20.0, rate_cap=0.8)
            if rounds < 40 // max(fs, 1):
                self.log.append("gun empty"); out["done"] = True; out.pop("want"); out.pop("speed_kt"); return out
            out["banner"] += f"   push at {push_at / K:.2f} km"
            if d <= push_at + self.SENS_LEAD_U:
                if abs(off) > self.ALIGN_DEG or alt < self.RUN_FT - 150:
                    if d > push_at + 20: return out                       # not lined up yet: keep trimming while there is room
                    self._abort_pass(hdg, f"not set up at the sensitivity point ({off:+.1f} deg off, {alt} ft)"); return out
                self.state, self.arm_t = "arm", now; self.want_sens = out["sens"] = self.DIVE_SENS
            return out
        if self.state == "arm":                                        # Ins to level 2, then the push point
            out.update(alt=self.RUN_FT, vs_max=20.0, rate_cap=0.8)
            if state.sensitivity == self.DIVE_SENS and d <= push_at:
                if abs(off) > 1.5 * self.ALIGN_DEG or alt < self.RUN_FT - 150:
                    self._abort_pass(hdg, f"not set up at the push ({off:+.1f} deg off, {alt} ft)"); out.pop("sens", None); return out
                self.state, self.k, self.bottom, self.fired, self.next_ok = "dive", k0, None, rounds, 0.0
                self.log.append(f"pass {self.passes + 1}: dive at {alt} ft, {state.speed_kt} kt, band k={k0}, {d / K:.2f} km out")
            elif d < push_at - 2 * self.LEAD_U:
                self._abort_pass(hdg, f"sensitivity {state.sensitivity} at the push point"); out.pop("sens", None)
            return out
        if self.state == "dive":
            out.update(alt_hold=False, guard_off=True)
            low = alt - sink * (self.cycle + 0.2) <= self.HARD_FLOOR
            tti = alt / sink if sink > 5 else float("inf")
            along, cross = self._along_cross(c, hdg) if c else (None, None)
            walked = along is not None and along < -self.FIRE_SHORT_U      # the impact has walked back past the target
            spent = self.fired - rounds >= self.MAX_PASS_ROUNDS
            if low or tti < self.MIN_TTI_S or walked or spent:
                why = ("cease altitude" if low else f"{tti:.1f} s to the ground" if tti < self.MIN_TTI_S else "impact past the target" if walked else "round cap")
                self._fire(False, now, rounds, out); out["pitch_hold"] = "up"; self.pull_t = now; self.state = "pull"
                self.log.append(f"pass {self.passes + 1}: pull ({why}) at {alt} ft, pitch {pitch:+.1f}, sink {sink:.0f} ft/s, {self.fired - rounds} rounds")
                return out
            band = next((b for b in self._bands(state, p, fs, nslots) if b[0] == self.k), None)
            if band:
                tol = 1.0
                out["banner"] += f"   band k={band[0]} pitch {band[1]:+.1f} (now {pitch:+.1f})  impact {band[3]:+.0f} u along"
                if abs(band[1] - pitch) > tol and now >= self.next_ok:
                    self._fire(False, now, rounds, out)                 # no bullets while the nose moves
                    out["pitch_rate"] = self.PITCH_RATE_L2
                    out["banner"] += "   " + self._pitch_to(state, band[1], tol, now, ts, out); return out
            inside = along is not None and -self.FIRE_SHORT_U <= along <= self.FIRE_LONG_U and abs(cross) <= 2 * max(radius, 3)
            self._fire(inside, now, rounds, out)
            if self.firing: out["banner"] += "   FIRING"
            return out
        if self.state == "pull":
            out.update(alt_hold=False, roll_hold=False)
            self.bottom = alt if self.bottom is None else min(self.bottom, alt)
            if pitch >= self.PULL_TO or now - self.pull_t > self.PULL_MAX_S / ts:
                self.state, self.next_ok = "check", now + 1.5            # pitch_hold unset: nose-up released
                self.want_sens = 1; out.pop("sens", None)                # back to level 1: the loops press Ins (2 -> 3 -> 1)
            else: out["pitch_hold"] = "up"
            return out
        if self.state == "check":
            out.update(alt=self.RUN_FT, vs_max=20.0)
            self.bottom = min(self.bottom, alt)
            if now < self.next_ok: return out                          # let the last bullets land
            self.passes += 1; dead = self._record(state)[2]
            self.log.append(f"pass {self.passes}: bottom {self.bottom} ft, {self.rounds0 - rounds} rounds used so far, "
                            f"target {'DESTROYED' if dead else 'alive'}")
            if dead or self.passes >= self.MAX_PASSES or rounds < 40 // max(fs, 1):
                out["done"] = True; out.pop("want"); out.pop("speed_kt"); return out
            self.state, self.run_hdg = "extend", hdg
            return out
        if self.state in ("extend", "turn"):
            self.t_loose = now if self.t_loose is None else self.t_loose
            if now - self.t_loose > self.GIVE_UP_S / ts:
                self.log.append(f"pass {self.passes + 1}: still not back on the run-in after {self.GIVE_UP_S:.0f} s - giving up the attack")
                out["done"] = True; out.pop("want"); out.pop("speed_kt"); return out
        else: self.t_loose = None
        if self.state == "extend":                                     # straight on past it, then turn back
            out.update(want=self.run_hdg, alt=self.RUN_FT, vs_max=20.0)
            if d > self.EXTEND_KM * K and abs(wrap(brg - hdg)) > 90: self.state = "turn"
            return out
        if self.state == "turn":
            out.update(alt=self.RUN_FT, vs_max=20.0, rate_cap=1.6)
            if abs(off) < self.MAX_OFF: self.state, self.bias = "runin", 0.0
            return out
        return out

    PRED_KEEP_S = 6.0

    def _log_impact(self, state, now, ts, fs, c, miss, radius):
        """Calibration log (2026-11-03): each NEW ground impact the game records (ds:94EA/94F6, alt < 0, or the kill's alt 0 with the cooldown set), its miss to the target, and what the CCIP
        said when that bullet was fired (the prediction from one flight time earlier: n frames of 2 / fs game s, in real s). The memlog of the
        North Cape flight showed the pose read lags the bullet by 8-20 units at 220-490 kt, so the gate's tolerance wants this data."""
        self.preds = [q for q in self.preds if q[0] >= now - self.PRED_KEEP_S / ts] + [(now, c, miss)]
        imp = state.gun_impact
        if imp is None: return
        x, y, a, cd = imp
        if (a >= 0 and cd <= 0) or (x, y) == self.last_imp: return                # a kill leaves alt 0 and the cooldown set (2026-11-02 radar: 18623,14017, cd 4)
        self.last_imp = (x, y)
        m = game_dist((x, y), self.T)
        r = 112 // max(fs, 1)
        then = None
        if self.preds:
            cand = [q for q in self.preds if q[1] is not None]
            if cand:
                flight_s = lambda q: (q[1][2] / max(1, r)) * 2 / max(fs, 1) / GAME_PER_WALL / ts     # real s the bullet flew: n frames x 2 / fs game s
                then = min(cand, key=lambda q: abs((now - flight_s(q)) - q[0]))
        said = (f"CCIP then ({then[1][0]:.0f},{then[1][1]:.0f}) miss {then[2]:.1f} u, impact - CCIP = ({x - then[1][0]:+.0f},{y - then[1][1]:+.0f}) u"
                if then else "no CCIP in the last seconds") + f"; CCIP now {'-' if miss is None else f'{miss:.1f}'} u"
        self.log.append(f"gun impact ({x},{y}) {m:.1f} u from the target (kill radius {radius}){' - IN' if m < radius else ''}{' - KILL (cooldown ' + str(cd) + ')' if cd > 0 else ''}; {said}")

    def _record(self, state):
        r = state.target_record(self.record)
        if r is None: raise KeyError(f"target record {self.record} not in the GameState (read target_reads)")
        return r
