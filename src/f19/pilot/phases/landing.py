"""Landing: the speed-first landing (docs/design/landing_redesign.md, 2026-11-08) on step(state, ctx) -> Command.

Approach fix -> approach (configure, hold a low altitude, bleed the speed) -> drop (throttle to idle at a computed point, let the low speed
bring the plane down) -> rollout -> stopped, on the planner's N-S axis. Runway box (docs/game/landing-takeoff.md): within +-5 units
(+-78 m) of the base record's X and +-64 units (+-1 km) along Y; the touchdown limit (Realistic) allows kt*sin(pitch - AoA) <= 38, the drop uses 14-21.

What a human does, and what replaced the old glide / flare / `short` latch (which crashed 2026-11-08 twice, see the design doc):
  * flaps down at hand-over, gear down at GEAR_KM; the altitude is held LOW (the entry altitude, at most ALT_FAR) and the plane follows a gentle ramp
    down to H_REL at the release point; the speed is bled by the throttle (SpeedHold, 10 % steps, floor 30 %) toward V_REL;
  * the pitch is FED FORWARD from the game's angle-of-attack law: level flight needs pitch = AoA(kt, stall), which rises 3.7 -> 7 deg as the
    speed bleeds from 253 to 181 kt (the 15:49 dive was a 5 deg deficit of exactly this). Pitch = AoA + KP x altitude error + KD x (ramp sink - vs);
  * the release: idle when the distance to the aim point <= the drop distance for this height and speed (rules.landing_profile, model fitted on
    five human drops to 0.01-0.08 km), at most REL_MAX_ALT ft; no level-off and no go-around once the drop has started;
  * a stable gate at GATE_KM: too high / fast / gear up / off the centreline -> go around from a safe height, not at 60 ft.
Pitch is flown through Command.pitch_deg (one tap per call, spaced here, down taps scaled for the slower nose-down rate); AltitudeHold stays silent
while pitch_deg is set. Carrier (NOT flown; docs "Carrier"): the deck reads 128 ft, so heights are state.alt_ft - 128; box +-8 x +-30 units.
Untested live: everything in this file (the model it comes from is validated only against recorded landings).
"""
import math

from f19.core.types import FLAPS, GEAR_UP, Action
from f19.core.units import GAME_PER_WALL
from f19.rules import landing_profile as LP
from f19.rules.flight import CARRIER_DECK_FT

from f19.pilot import market as MK
from f19.pilot.phases._common import K, SpeedIntent, bearing, command_of, want_toggle, wrap


class Landing:
    name, priority = "landing", 30
    # --- the approach (all tuned in the model: research/landing_ctl.py, 72/72 landings over the entry grid)
    APPROACH_KT = 170                          # circuit speed
    AIM_UNITS = 32                             # touchdown aim point, units before the base record (0.5 km = 0.5 km into the box; the model's drop is 0.03-0.15 km long, so the plane lands a little short of it)
    V_FAR, V_REL, GEAR_KM, GEAR_KT = 150.0, 128.0, 7.0, 200.0
    ALT_FAR, H_REL, RAMP_FT_PER_KM, REL_MAX_ALT = 300.0, 70.0, 80.0, 110.0
    KP, KD, PITCH_MIN, PITCH_MAX, DROP_PITCH = 0.10, 0.6, -3.0, 14.0, 1.5
    P_TOL, TAP_GAP_S, DOWN_TAP_SCALE = 0.4, 0.25, 2.5     # deadband (deg), spacing (real s), nose-down taps move 2.4 deg/s against 6 assumed
    THR_FLOOR = 30                             # never below 30 % on the approach (the 15:49 crash cut to 20 %)
    STALL_BAND = 12.0                          # kt: the live stall (ds:9B82) is clamped to the configuration's value +- this, low-passed
    STALL_TAU_S = 3.0
    GATE_KM, GATE_ALT_OVER, GATE_KT, GATE_XT = 4.0, 70.0, 180.0, 6.0
    # the final check before the release (units: the box is +-5). CHECK_ALT = REL_MAX_ALT: it runs the moment the release is allowed, so the release
    # itself is unchanged (at 90 ft the closed-loop sims released ~0.04 km later); the live releases were at 82-86 ft.
    CHECK_ALT, CHECK_XT, CHECK_PRED, CHECK_KT = 110.0, 6.0, 10.0, 150.0
    SINK_GUARD_MIN_ALT = 120                   # SinkGuard backs the approach above this height only: its pull-up would fight the drop
    # --- rollout / go-around / circuit (unchanged from the 2026-11-07 work)
    GA_XTRACK, GA_PAST_UNITS, FLARE_ALT = 8, 80, 25
    K_XT, LEAD_S, TRACK_CAP_FAR, TRACK_CAP_NEAR = 0.5, 15.0, 35.0, 10.0
    LOG_GO_AROUND = True
    EJECT_ALT, EJECT_SINK = 14, 3.0
    GA_EJECT = True                            # in a go-around: this low, still sinking, outside the box -> Action.EJECT
    GA_GEAR_ALT = 100                          # go-around: gear up only above this height and climbing
    # carrier: untested; the box is +-8 x +-30 units
    CARRIER = dict(AIM_UNITS=14, V_REL=120.0, GA_XTRACK=6, GA_PAST_UNITS=14)
    GA_DONE_FT, CIRCUIT_FT, CIRCUIT_KM, MAX_GO_AROUNDS = 400, 500, 12.0, 3   # the fix is 20 km out: too far to go back to
    # The circuit (2026-11-09; run 3 of the Leck test flew straight at the turn point and reached it 130 deg off the final course, 10 km out of line):
    # fly out to the DOWNWIND point (CIRCUIT_OUT_KM past the turn-in distance, CIRCUIT_OFFSET_KM to the side the plane is on), then turn in with the
    # centreline law (cap 45 deg) and call it a new approach only when ALIGNED: inside CIRCUIT_XT units of the centreline, within CIRCUIT_HDG deg of
    # the final course, at least GATE_KM + 2 out. The 1.5 deg/s cap of the final is a 5 deg bank (an 8 km radius at 170 kt): the circuit turns at CIRCUIT_RATE.
    CIRCUIT_OUT_KM, CIRCUIT_OFFSET_KM, CIRCUIT_RATE, CIRCUIT_XT, CIRCUIT_HDG, CIRCUIT_TRIES = 6.0, 6.0, 4.0, 12.0, 20.0, 3
    # Go-around climb-out (2026-11-07 crash, pilot KIA): below GA_SAFE_FT fly by pitch toward a GA_CLIMB_VS climb, never under GA_PITCH_FLOOR,
    # wings level on the heading it has, and let SinkGuard take over a sink. Above it the 500 ft hold, then the circuit.
    GA_SAFE_FT, GA_CLIMB_VS, GA_PITCH_FLOOR = 300, 20.0, 6.0

    def __init__(self, base, approach_fix, carrier=False):
        self.carrier, self.deck = carrier, CARRIER_DECK_FT if carrier else 0
        if carrier:
            for k, v in self.CARRIER.items(): setattr(self, k, v)
        self.base, self.state = base, "approach"
        self.go_arounds = 0
        self.leg, self.side, self.tries = "out", 1, 0           # circuit: "out" to the downwind point, then "in" onto the final course
        self.rwy = bearing(approach_fix, base)                   # heading flown on final (0 or 180)
        self.s = 1 if abs(wrap(self.rwy)) < 90 else -1           # +1: landing northbound (approach from y larger)
        self.aim = (base[0], base[1] + self.s * self.AIM_UNITS)
        self.hist, self.hist_vs = [], None
        self.far_alt, self.stall_f, self.stall_t, self.next_tap = None, None, None, 0.0
        self.gate_done = self.final_ok = False
        self._carry = []                                    # event lines from a go-around decided in a nested step
        self.done = False

    def wants_control(self, state, ctx): return not self.done

    def _axis(self, a_km, l_km):
        """World position of a point a_km before the aim point along the final course and l_km right of the centreline."""
        return (self.base[0] + self.s * l_km * K, self.aim[1] + self.s * a_km * K)

    def _stall(self, state, now):
        """The stall speed the AoA law uses: the live ds:9B82 reading clamped to the configuration's value +- STALL_BAND and low-passed (it jumps
        with the load: 79-135 kt with flaps down in the recordings), or the configuration's value when it isn't readable."""
        cfg = LP.STALL_FLAPS if state.systems.flaps else LP.STALL_CLEAN
        raw = state.systems.stall_kt
        raw = cfg if not raw else max(cfg - self.STALL_BAND, min(cfg + self.STALL_BAND, float(raw)))
        if self.stall_f is None or self.stall_t is None: self.stall_f = raw
        else: self.stall_f += (raw - self.stall_f) * min(1.0, (now - self.stall_t) / self.STALL_TAU_S)
        self.stall_t = now
        return self.stall_f

    def step(self, state, ctx):
        f, p, alt, spd, hdg = state.systems, state.xy, state.alt_ft - self.deck, state.speed_kt, state.heading
        acts, events, thr = [], self._carry, SpeedIntent(ctx)
        self._carry = []
        to_aim = (p[1] - self.aim[1]) * self.s / K               # km before the aim point (negative: past it)
        xt = p[0] - self.base[0] if self.s > 0 else self.base[0] - p[0]   # + = right of the centreline, units
        # One centreline law from intercept to touchdown: heading offset = -K * xt (units), capped 35 deg far out and 10 deg inside 4 km.
        cap = 45.0 if self.state == "circuit" else self.TRACK_CAP_FAR if to_aim > 4.0 else self.TRACK_CAP_NEAR
        drift = spd * 0.5144 * K / 1000 * math.sin(math.radians(wrap(hdg - self.rwy)))   # units per s, + = rightward
        want = (self.rwy - max(-cap, min(cap, self.K_XT * (xt + self.LEAD_S * drift)))) % 360
        out = dict(want=want, rate_cap=1.5, floor=0)
        now = ctx.now(); self.hist = [h for h in self.hist + [(now, alt)] if h[0] >= now - 1.5]
        vs = (alt - self.hist[0][1]) / (now - self.hist[0][0]) if now - self.hist[0][0] >= 0.4 else None   # ft per REAL s
        self.hist_vs = vs
        g = GAME_PER_WALL * (state.ts or 1.0)                    # game s per real s
        if self.state in ("approach", "drop"):
            # the final flies the heading with single-frame BANK taps (loops.HeadingHold._bank_step); turn-rate cap 1.0 deg/s far out, 0.5 inside 6 km
            out.update(bank_taps=True, rate_cap=1.0 if to_aim > 6.0 else 0.5)
            if self.far_alt is None: self.far_alt = min(self.ALT_FAR, max(alt, self.H_REL))
            kt = spd
            want_toggle(acts, state, Action.FLAPS_TOGGLE, True)
            if to_aim < self.GEAR_KM and kt < self.GEAR_KT: want_toggle(acts, state, Action.GEAR_TOGGLE, False)
            gear_down = not (f.flags & GEAR_UP)
            stall = self._stall(state, now)
            if self.state == "approach":
                # --- speed: bleed toward V_REL by the release; the speed hold duty-cycles between the two 10 % steps that bracket it
                v_tgt = self.V_REL + (self.V_FAR - self.V_REL) * max(0.0, min(1.0, (to_aim - 1.0) / 6.0))
                thr.set(v_tgt); out["thr_floor"] = self.THR_FLOOR
                # --- release or go around
                drop_km = LP.drop_distance_km(alt, kt, False, self.DROP_PITCH, stall)
                # --- the final check (2026-11-11, user): at CHECK_ALT, before the release, is this approach going to make it? If not, full power
                # and a go-around NOW, while there is height to climb out (the 1794447685 run released 30 units off the centreline at 86 ft, in the
                # drop, where no go-around is allowed). The offset at the aim point is projected from the heading: 15 deg is 17 units over 4 km.
                if alt <= self.CHECK_ALT and not self.final_ok:
                    hdg_err = wrap(hdg - self.rwy)
                    pred = xt + math.tan(math.radians(max(-45.0, min(45.0, hdg_err)))) * max(0.0, to_aim) * K
                    bad = [t for t, c in ((f"{xt:+.0f} units off the centreline", abs(xt) > self.CHECK_XT),
                                          (f"{pred:+.0f} units off at the aim point (heading {hdg_err:+.0f} deg)", abs(pred) > self.CHECK_PRED),
                                          (f"{kt:.0f} kt", kt > self.CHECK_KT), ("gear up", bool(f.flags & GEAR_UP)),
                                          (f"{-to_aim:.2f} km past the aim point", to_aim < -self.GA_PAST_UNITS / K)) if c]
                    if bad: return self._around(f"final check at {alt:.0f} ft failed: " + ", ".join(bad), state, ctx)
                    self.final_ok = True
                    events.append(f"landing: final check ok at {alt:.0f} ft ({xt:+.0f} units, {pred:+.0f} at the aim point, {kt:.0f} kt)")
                if alt <= self.REL_MAX_ALT and self.final_ok and to_aim <= drop_km:
                    self.state = "drop"; thr.idle(acts)
                    events.append(f"landing: release at {alt:.0f} ft, {kt:.0f} kt, {to_aim:.2f} km to the aim point (drop {drop_km:.2f} km)")
                elif alt > self.REL_MAX_ALT and to_aim <= LP.drop_distance_km(self.REL_MAX_ALT, kt, False, self.DROP_PITCH, stall) - 0.3:
                    return self._around(f"too high to release: {alt:.0f} ft with {to_aim:.2f} km to the aim point", state, ctx)
                # --- the stable gate (once): early and cheap
                if not self.gate_done and to_aim <= self.GATE_KM:
                    self.gate_done = True
                    ramp_g = min(self.far_alt, self.H_REL + self.RAMP_FT_PER_KM * max(0.0, to_aim - LP.drop_distance_km(self.H_REL, kt, False, self.DROP_PITCH, stall)))
                    bad = [t for t, c in ((f"{alt:.0f} ft against a ramp of {ramp_g:.0f}", alt > ramp_g + self.GATE_ALT_OVER),
                                          (f"{kt:.0f} kt", kt > self.GATE_KT), ("gear up", bool(f.flags & GEAR_UP)),
                                          (f"{xt:+.0f} units off the centreline", abs(xt) > self.GATE_XT)) if c]
                    if bad and self.state == "approach":
                        return self._around("not stable at " + f"{to_aim:.1f} km: " + ", ".join(bad), state, ctx)
            if self.state == "approach":
                ramp = self.H_REL + self.RAMP_FT_PER_KM * (to_aim - LP.drop_distance_km(self.H_REL, kt, False, self.DROP_PITCH, stall))
                alt_tgt = max(self.H_REL, min(self.far_alt, ramp))
                on_ramp = self.H_REL < ramp < self.far_alt
                vs_ref = -self.RAMP_FT_PER_KM * kt * LP.KT_KM_PER_S if on_ramp else 0.0     # ft per game s along the ramp
                if alt > self.far_alt + 30 and not on_ramp: vs_ref = -4.0                    # high at entry: come down gently
                vs_g = None if vs is None else vs / g
                pitch_cmd = LP.aoa_deg(kt, stall) + self.KP * (alt_tgt - alt) + (self.KD * (vs_ref - vs_g) if vs_g is not None else 0.0)
                out["sink_guard"] = alt > self.SINK_GUARD_MIN_ALT
            else:
                pitch_cmd = self.DROP_PITCH
            pitch_cmd = max(self.PITCH_MIN, min(self.PITCH_MAX, pitch_cmd))
            # pitch_deg on EVERY tick, not only the tap ticks: between taps AltitudeHold ran and pulled the plane back to the leg's 300 ft (runs 3 and 4,
            # 2026-11-09). Not alt_hold=False: that also stops the SpeedHold (loops.py), and run 5 flew the whole approach at 50 % and 248 kt.
            if "pitch_deg" not in out and alt > 0: out["pitch_deg"], out["pitch_tol"] = state.att.pitch, self.P_TOL     # zero error: no tap
            err = pitch_cmd - state.att.pitch
            if abs(err) > self.P_TOL and now >= self.next_tap and alt > 0:
                # --- the market (pilot/market.py): this tick's keyboard goes to the pitch tap or to the roll; a pitch tap and a roll key never mix
                turn = wrap(want - hdg)
                b_cmd = MK.bank_cmd(turn, out["rate_cap"], spd)
                pb = MK.pitch_bid(err, self.P_TOL, alt, vs)
                rb = MK.roll_bid(state.att.roll, b_cmd, xt, drift, self.GA_XTRACK, alt)
                gb = MK.go_around_bid(alt, vs) if self.state == "approach" else MK.Bid("go-around", 0.0)
                win = MK.award(gb, pb, rb)
                if win is not None and win.axis == "go-around":
                    return self._around("imminent crash - " + win.why, state, ctx)
                if win is not None and win.axis == "pitch":
                    out["pitch_deg"] = state.att.pitch + (err if err > 0 else err * self.DOWN_TAP_SCALE)
                    out["pitch_tol"] = self.P_TOL
                    out["roll_lock"] = True
                    self.next_tap = now + self.TAP_GAP_S + min(0.5, abs(err) / (5.6 if err > 0 else 2.4))
                # roll won: no pitch tap this tick (the bank tap goes out in the loops), and next_tap stays due so the pitch is served next tick
            if alt < 60 and abs(state.att.roll) > 8 and abs(xt) <= 5: out["want"] = hdg   # aligned: wings level first
            if alt == 0 or (self.carrier and alt <= 0):
                thr.idle(acts); self.state = "rollout"
                for k in ("pitch_deg", "pitch_tol", "thr_floor"): out.pop(k, None)
            elif self.state == "approach" and ((alt < 80 and abs(xt) > self.GA_XTRACK)):
                return self._around(f"{xt:+.0f} units off the centreline at {alt:.0f} ft", state, ctx)
            elif to_aim < -self.GA_PAST_UNITS / K and alt > 20:
                return self._around(f"{-to_aim:.2f} km past the aim point at {alt:.0f} ft", state, ctx)
        if self.state == "rollout":
            out.update(alt_hold=False, roll_hold=False)
            want_toggle(acts, state, Action.BRAKES_TOGGLE, True)
            if spd <= 1: self.state = "stopped"; out["done"] = True
        ga_low = False
        if self.state == "go-around":
            ga_low = alt < self.GA_SAFE_FT
            for k in ("vs_target", "pitch_ctl", "deadband", "alt_cap", "vs_max", "no_thr_up"): out.pop(k, None)   # the final's glide settings
            if ga_low: out.update(want=hdg, alt=500 + self.deck, vs_target=self.GA_CLIMB_VS, pitch_ctl=True)
            else: out.update(alt=500 + self.deck, vs_max=10.0)
            out["sink_guard"] = True
            out["throttle_max"] = True      # full power every tick (Loops.full_power), not only the THROTTLE_MAX on entry
            # gear up only once it is really climbing: retracted at 28 ft while still sinking, the carrier go-around touched the deck
            # gear-up (crash code 5, nav 1793725971, 2026-11-03). Wheels down it is just a bolter.
            if alt > self.GA_GEAR_ALT and self.hist_vs is not None and self.hist_vs > 0: want_toggle(acts, state, Action.GEAR_TOGGLE, True)
            if alt > self.GA_DONE_FT:
                self.go_arounds += 1
                if self.go_arounds > self.MAX_GO_AROUNDS:
                    out["done"] = True
                    if self.MAX_GO_AROUNDS: events.append(f"landing: {self.go_arounds - 1} circuits flown - handing back")
                else:
                    self.state = "circuit"; self.leg, self.tries = "out", 0
                    self.side = 1 if xt >= 0 else -1
                    events.append(f"landing: circuit {self.go_arounds} of {self.MAX_GO_AROUNDS} - {self.CIRCUIT_KM:.0f} km out for a new approach")
            elif self.GA_EJECT and 0 < alt <= self.EJECT_ALT and self.hist_vs is not None and self.hist_vs < -self.EJECT_SINK and not f.rwy_box:
                acts.append(Action.EJECT); events.append(f"landing: going down at {alt:.0f} ft, {self.hist_vs:.1f} ft/s outside the box - EJECT (level first)")
        if self.state == "circuit":
            out.update(alt=self.CIRCUIT_FT + self.deck, vs_max=10.0, sink_guard=True, rate_cap=self.CIRCUIT_RATE)
            want_toggle(acts, state, Action.FLAPS_TOGGLE, False)
            if alt > self.GA_GEAR_ALT: want_toggle(acts, state, Action.GEAR_TOGGLE, True)
            thr.set(self.APPROACH_KT)
            a_dw = self.CIRCUIT_KM + self.CIRCUIT_OUT_KM
            if self.leg == "out":
                out["want"] = bearing(p, self._axis(a_dw, self.side * self.CIRCUIT_OFFSET_KM))      # fly out to the downwind point
                if to_aim >= a_dw - 1.0: self.leg = "in"; events.append("landing: circuit - turning in")
            else:                                                  # "in": the centreline law (cap 45 deg) from the downwind side
                out["want"] = want
                aligned = abs(xt) <= self.CIRCUIT_XT and abs(wrap(hdg - self.rwy)) <= self.CIRCUIT_HDG
                aligned = aligned and spd <= self.GATE_KT + 10          # slow enough to configure: run 5 began its approaches at 243-248 kt, gear up, and failed the gate
                if aligned and to_aim >= self.GATE_KM + 2.0:
                    self.state = "approach"; self.far_alt = None; self.gate_done = False; self.final_ok = False
                    self.hist, self.stall_f, self.next_tap = [], None, 0.0
                    events.append("landing: circuit done - new approach")
                elif to_aim < self.GATE_KM + 2.0:                  # turned in too late to be aligned: out again
                    self.tries += 1
                    if self.tries >= self.CIRCUIT_TRIES: out["done"] = True; events.append("landing: could not line up after the circuit - handing back")
                    else: self.leg = "out"; events.append(f"landing: not lined up at {to_aim:.1f} km ({xt:+.0f} units) - circuit again")
        if out.get("done"): self.done = True
        if self.state == "go-around":
            out.pop("pitch_floor", None); out.pop("thr_floor", None)
            if ga_low: out["pitch_floor"] = self.GA_PITCH_FLOOR
        out["banner"] = (f"  AUTO LANDING: {self.state}   aim {to_aim:5.2f} km   centreline {xt:+.0f} units (box +-5)"
                         f"   roll {state.att.roll:+.0f}   gear {'up' if f.flags & GEAR_UP else 'down'}"
                         f"   flaps {'down' if f.flags & FLAPS else 'up'}   box {f.rwy_box}")
        return command_of(out, events=events, actions=acts, speed_kt=thr.speed_kt)

    def _around(self, why, state, ctx):
        """Start a go-around now: the go-around state (full power, climb-out by pitch, circuit) runs this very tick."""
        self.state = "go-around"
        if self.LOG_GO_AROUND: self._carry.append(f"landing go-around: {why}")
        return self.step(state, ctx)
