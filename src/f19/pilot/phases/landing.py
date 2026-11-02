"""Landing (scripts/phases.py Landing) on step(state, ctx) -> Command.

Approach fix -> Final -> touchdown -> stopped, on the planner's N-S axis. Runway box (docs/game/landing-takeoff.md):
within +-5 units (+-78 m) of the base record's X and +-64 units (+-1 km) along Y. Touchdown limits (Realistic):
kt*sin(glide) <= 19, bank <= 16.9 deg, gear down. Aims AIM_UNITS short of the base record, glides down ALT_PER_KM,
flares to FLARE_VS, then idle + brakes (150 kt stops in ~0.84 km). Goes around (max power, climb, hand back) if it
isn't down by the base record or is more than GA_XTRACK units off the centreline low down.

What used to be keys: gear "6" / flaps "9" / brakes "0" -> Toggle requests; thr.idle / thr.max -> THROTTLE_IDLE /
THROTTLE_MAX (speed hold off); thr.target = APPROACH_KT / FINAL_KT -> Command.speed_kt (every approach / final tick).
"""
import math

from f19.core.types import FLAPS, GEAR_UP, Action
from f19.core.units import GAME_PER_WALL

from f19.pilot.phases._common import K, SpeedIntent, bearing, command_of, want_toggle, wrap


class Landing:
    name, priority = "landing", 30
    # First automatic landing (2026-10-18): touched down 26 units past the base record at 149 kt after floating at ~7 ft,
    # stopped 5 units short of the box end. So: aim 48 units short (box starts 64 short), 135 kt, shallower float.
    APPROACH_KT, FINAL_KT, ALT_PER_KM, AIM_UNITS = 170, 135, 60.0, 20
    # flaps + final speed at 11 km (was 7): lowering them on the glide ballooned the plane to 544 ft at 6 km and it reached
    # the aim point at 120 ft -> go-around (2026-10-18)
    GEAR_KM, FLAPS_KM, FLARE_ALT, FLARE_VS, GA_XTRACK = 12.0, 11.0, 25, 4.0, 8
    # Power to idle below IDLE_ALT (the float came from the speed hold adding power). 15 -> 30 ft (2026-10-30, Leck): at
    # 143 kt and 50 % power the plane floated level at 22-24 ft past the aim point and never reached 15 ft.
    # GA_PAST_UNITS: go around when more than this many units past the aim point and still above 20 ft (was AIM_UNITS = 48,
    # i.e. at the base record; the runway box runs another 64 units past it, 2026-10-30).
    IDLE_ALT, GA_PAST_UNITS = 30, 80
    # 2026-10-30, second Leck landing (348 kt, 765 ft, 19 km out): flaps down at 340 kt ballooned the plane ~120 ft, the gear would not
    # come down until ~260 kt (6 km out) and the speed hold took 100 s to bleed 348 kt, so the glide started ~190 ft high and ended
    # in a steep dive (21 ft at -19 ft/s, 140 ft over the glide at the aim point). So: BLEED_KT: idle the engine while more than
    # this above the target speed (resume the hold within RESUME_KT of it); HIGH_FT / HIGH_KM: go around when still above
    # HIGH_FT with HIGH_KM to the aim point left; IDLE_SINK_MAX: idle at IDLE_ALT only when sinking slower than this (ft/s),
    # else keep power down to LOW_IDLE_ALT. None switches each off.
    # BLEED_KT is OFF (None): the first live try (2026-10-30, 252 kt at 11.6 km) cut the throttle to 0 and the speed hold, which adds power in
    # small steps with pauses, only began adding it at 92 kt: stall, -90 ft/s, the plane hit the ground 3 km out. Do not switch it on
    # without a power floor / a direct throttle command on the way back (and a test in the air at altitude).
    BLEED_KT, RESUME_KT, HIGH_FT, HIGH_KM, IDLE_SINK_MAX, LOW_IDLE_ALT = None, 12, 160, 1.0, 10.0, 15
    # 2026-10-30, fourth Leck landing (246 kt, 641 ft, 9 km out): the 12 ft/s sink limit is only ~85 ft/km at 230 kt against a 60 ft/km glide
    # line, so a high fast entry never caught the line (190 ft above it at 1 km) and the height gate sent it around. So while more than
    # STEEP_EXCESS ft above the line and above STEEP_ALT the limit is STEEP_VS ft/s (None: off).
    STEEP_VS, STEEP_ALT, STEEP_EXCESS = 18.0, 150, 80
    LOG_GO_AROUND = True                           # one event line with the reason (the old phases logged none)
    # Short final (2026-10-20 go-around): below GLIDE_ALT the hold flies a SINK RATE aimed at the touchdown point
    # (height / time to the aim point, at least MIN_SINK) with a GLIDE_DEADBAND ft/s deadband. And no power added below
    # GLIDE_ALT unless slower than NO_THR_UP_KT.
    GLIDE_ALT, MIN_SINK, GLIDE_DEADBAND, NO_THR_UP_KT = 150, 1.5, 2.0, 112
    K_XT = 0.5
    # 2026-10-31 (first flight after the refactor, Veteran, Rhein-Main): crash code 1, touchdown 106 units short of the base record = 42 units
    # (0.65 km) short of the runway box, which starts BOX_HALF = 64 units short of the base. Findings (docs/game/landing-takeoff.md):
    #  * AIM_UNITS 48 left only 16 units (250 m) between the aim point and the box edge. Now 36.
    #  * the loops measure vertical speed per REAL second, the game runs GAME_PER_WALL x faster: vs_target (height / game seconds to the
    #    aim) was 2.46x too gentle, which is the float of the earlier flights; it is converted here.
    #  * the glide line was only a ceiling (alt_cap) with a 12-18 ft/s sink limit: from 280 ft the plane sank ~17 ft/s (real) against ~10 on
    #    the line, ended 55 ft under it 1.7 km out and nothing reacted (floor=0 switches off the loop's UP!/SINK! guards). Now a tracker:
    #    vs_target = -(sink on the line) + KG x (line - alt), which levels off under the line.
    #  * landing short is the fatal error, so the touchdown point is PREDICTED (height / sink x speed) against the box start; short ->
    #    power + level (SHORT_*), still short low down -> go around, nearly on the ground and outside the box -> eject (LevelOut).
    BOX_HALF, KG, TRACK_DEADBAND = 64, 0.25, 3.0
    SHORT_MARGIN_KM, SHORT_UNLATCH_KM, SHORT_ALT, GA_SHORT_ALT, GA_SHORT_KM, EJECT_ALT, EJECT_SINK = 0.15, 0.5, 300, 150, 0.3, 14, 3.0
    GA_EJECT = True                            # in a go-around: this low, still sinking, outside the box -> Action.EJECT
    SHORT_THR_KT = 15                          # while predicted short, hold FINAL_KT + this and allow the speed hold to add power
    SHORT_VS = 1.0                             # ft/s (real) wanted while predicted short (level to a slight climb)
    # Lead on the drift: steer on where the plane will be LEAD_S game s from now (xt + LEAD_S x drift rate).
    LEAD_S = 15.0
    # 2026-11-01 18:39 (Leck, nav 1793576324): 3.4 km from the aim point the plane was on the line at 187 ft and level (40 % power, 140 kt, pitch 5.6). The
    # pitch loop then asked for ~3 deg (-10 ft/s) and the pitch went to 2.1 as the speed hold cut 40 -> 30 % (the speed rose with the nose down):
    # the sink went -1 -> -17 -> -21 ft/s in 3 s, the plane was 37 ft under the line at 95 ft, predicted short and went around (correct). The
    # 10-31 crash had the same shape (pitch 1.2 deg, -18 ft/s). The clean landing (nav 1793571829) never went under 3.8 deg and sank 5-9 ft/s.
    # So below FLOOR_ALT: the pitch is never commanded under PITCH_FLOOR and the power never under THR_FLOOR (40 % holds 140 kt level).
    # (the power floor only while not fast: a fast entry still has to bleed speed)
    PITCH_FLOOR, THR_FLOOR, FLOOR_ALT, THR_FLOOR_MAX_KT = 3.5, 40, 300, 160
    # The same flight, the cause of the dive: `short` is a latch and it flips the wanted sink between +1 (level off) and -10 ft/s. It latched at 288 ft
    # (5149 s), unlatched ~5163 s and the target stepped 11 ft/s = ~3 deg nose-down in 3 taps; the sink overshot to -21, `short` latched again
    # at 98 ft and the go-around followed. So the wanted sink may grow (more sink) by at most SINK_SLEW ft/s per real s; less sink is immediate.
    SINK_SLEW = 1.5

    def __init__(self, base, approach_fix):
        self.base, self.state = base, "approach"
        self.rwy = bearing(approach_fix, base)                   # heading flown on final (0 or 180)
        self.s = 1 if abs(wrap(self.rwy)) < 90 else -1           # +1: landing northbound (approach from y larger)
        self.aim = (base[0], base[1] + self.s * self.AIM_UNITS)
        self.idled, self.bleeding, self.hist = False, False, []
        self.short, self.hist_vs, self.hist4 = False, None, []
        self.done = False
        self.vs_cmd, self.vs_cmd_t = None, None

    def wants_control(self, state, ctx): return not self.done

    def step(self, state, ctx):
        f, p, alt, spd, hdg = state.systems, state.xy, state.alt_ft, state.speed_kt, state.heading
        acts, events, thr = [], [], SpeedIntent(ctx)
        to_aim = (p[1] - self.aim[1]) * self.s / K               # km before the aim point (negative: past it)
        to_box = (p[1] - (self.base[1] + self.s * self.BOX_HALF)) * self.s / K   # km before the runway box start (negative: inside / past it)
        xt = p[0] - self.base[0] if self.s > 0 else self.base[0] - p[0]   # + = right of the centreline, units
        # One centreline law from intercept to touchdown: heading offset = -K * xt (units), capped 35 deg far out and
        # 10 deg inside 4 km (K = 0.5 deg/unit keeps the lateral loop ~4x slower than the press-based heading hold).
        cap = 35.0 if to_aim > 4.0 else 10.0
        drift = spd * 0.5144 * K / 1000 * math.sin(math.radians(wrap(hdg - self.rwy)))   # units per s, + = rightward
        want = (self.rwy - max(-cap, min(cap, self.K_XT * (xt + self.LEAD_S * drift)))) % 360
        out = dict(want=want, rate_cap=1.5, floor=0)
        if self.state == "final": out["pitch_ctl"] = True
        now = ctx.now(); self.hist = [h for h in self.hist + [(now, alt)] if h[0] >= now - 1.5]
        vs = (alt - self.hist[0][1]) / (now - self.hist[0][0]) if now - self.hist[0][0] >= 0.4 else None   # ft per REAL s
        self.hist_vs = vs
        self.hist4 = [h for h in self.hist4 + [(now, alt)] if h[0] >= now - 4.0]
        vs4 = (alt - self.hist4[0][1]) / (now - self.hist4[0][0]) if now - self.hist4[0][0] >= 2.0 else None   # smoother: the 1.5 s one swings +-5 ft/s
        if self.state in ("approach", "final"):
            if to_aim < self.GEAR_KM: want_toggle(acts, state, Action.GEAR_TOGGLE, False)
            if to_aim < self.FLAPS_KM: want_toggle(acts, state, Action.FLAPS_TOGGLE, True)
            tgt = self.FINAL_KT if to_aim < self.FLAPS_KM else self.APPROACH_KT
            if self.BLEED_KT is not None and (self.bleeding or spd > tgt + self.BLEED_KT):
                if not self.bleeding: thr.idle(acts); self.bleeding = True; events.append(f"landing: {spd:.0f} kt, engine idle until {tgt + self.RESUME_KT} kt")
                elif spd <= tgt + self.RESUME_KT: self.bleeding = False; thr.set(tgt)
            else: thr.set(tgt)
            if to_aim < self.FLAPS_KM: self.state = "final"
            out["alt_cap"] = max(0.0, to_aim * self.ALT_PER_KM)   # glide path: never above it, never climb to it
            # sink limits by height: 12 ft/s above 100 ft, 6 ft/s down to the flare, 4 ft/s in the flare
            out["vs_max"] = self.FLARE_VS if alt < self.FLARE_ALT else 6.0 if alt < 100 else 12.0
            if self.STEEP_VS is not None and alt > self.STEEP_ALT and alt - out["alt_cap"] > self.STEEP_EXCESS: out["vs_max"] = self.STEEP_VS
            # where will it touch down? height / sink (game s) x ground speed, against the box start
            sink_g = -vs4 / GAME_PER_WALL if vs4 is not None else 0.0
            reach = alt / sink_g * spd * 0.5144 / 1000 if sink_g > 0.5 and alt > 0 else math.inf     # km ahead at the current sink
            was_short = self.short
            # latched: once short it stays short until the prediction is SHORT_UNLATCH_KM clear (the sink estimate is noisy)
            lim = to_box + self.SHORT_MARGIN_KM + (self.SHORT_UNLATCH_KM if was_short else 0.0)
            self.short = (self.state == "final" and 0 < alt < self.SHORT_ALT and to_box > 0 and reach < lim)
            if self.short and not was_short and self.LOG_GO_AROUND:
                events.append(f"landing: predicted touchdown {reach:.2f} km ahead, box starts {to_box:.2f} km - short; power + level ({alt:.0f} ft, {spd:.0f} kt, sink {-vs4:.1f})")
            if self.state == "final" and alt >= self.GLIDE_ALT:
                # glide-slope tracker: feed-forward of the sink on the line (per real s) + correction toward the line
                ff = self.ALT_PER_KM * spd * 0.5144 / 1000 * GAME_PER_WALL
                out["vs_target"] = max(-out["vs_max"], min(6.0, -ff + self.KG * (out["alt_cap"] - alt)))
                out["deadband"] = self.TRACK_DEADBAND
            elif self.state == "final":
                t_aim = max(2.0, to_aim * 1000 / max(30.0, spd * 0.5144)) / GAME_PER_WALL   # REAL s to the aim point (2 game s once past it)
                out["vs_target"] = max(-out["vs_max"], min(-self.MIN_SINK, -alt / t_aim))
                out["deadband"] = self.GLIDE_DEADBAND
                out["no_thr_up"] = spd >= self.NO_THR_UP_KT
            if self.short:
                out["vs_target"] = max(out.get("vs_target", -99.0), self.SHORT_VS); out["no_thr_up"] = False
                out["deadband"] = self.GLIDE_DEADBAND; out["vs_max"] = 6.0
                thr.set(self.FINAL_KT + self.SHORT_THR_KT)
            if self.state == "final" and 0 < alt < self.FLOOR_ALT and not self.idled:
                out["pitch_floor"] = self.PITCH_FLOOR
                if spd < self.THR_FLOOR_MAX_KT: out["thr_floor"] = self.THR_FLOOR
            if "vs_target" in out:
                want_vs = out["vs_target"]
                if self.vs_cmd is not None and want_vs < self.vs_cmd:
                    want_vs = max(want_vs, self.vs_cmd - self.SINK_SLEW * max(0.0, now - self.vs_cmd_t))
                self.vs_cmd, self.vs_cmd_t, out["vs_target"] = want_vs, now, want_vs
            if alt < 60 and abs(state.att.roll) > 8 and abs(xt) <= 5: out["want"] = hdg   # aligned: wings level first
            sinking = self.IDLE_SINK_MAX is not None and vs is not None and vs < -self.IDLE_SINK_MAX
            if 0 < alt < (self.LOW_IDLE_ALT if sinking else self.IDLE_ALT) and not self.idled and not self.short:
                thr.idle(acts); self.idled = True
            if alt == 0: thr.idle(acts); self.state = "rollout"
            elif ((to_aim < -self.GA_PAST_UNITS / K and alt > 20) or (alt < 80 and abs(xt) > self.GA_XTRACK)
                  or (self.HIGH_FT is not None and 0 < to_aim < self.HIGH_KM and alt > self.HIGH_FT)
                  or (self.short and alt < self.GA_SHORT_ALT and reach < to_box - self.GA_SHORT_KM + self.SHORT_MARGIN_KM)):
                thr.max(acts); self.state = "go-around"
                why = (f"{-to_aim:.2f} km past the aim point at {alt:.0f} ft" if to_aim < -self.GA_PAST_UNITS / K
                       else f"{xt:+.0f} units off the centreline at {alt:.0f} ft" if alt < 80 and abs(xt) > self.GA_XTRACK
                       else f"predicted touchdown {reach:.2f} km ahead, the box starts {to_box:.2f} km ahead ({alt:.0f} ft)" if self.short and not (0 < to_aim < self.HIGH_KM and alt > self.HIGH_FT)
                       else f"too high on short final: {alt:.0f} ft with {to_aim:.2f} km to the aim point")
                if self.LOG_GO_AROUND: events.append(f"landing go-around: {why}, {spd:.0f} kt")
        if self.state == "rollout":
            out.update(alt_hold=False, roll_hold=False)
            want_toggle(acts, state, Action.BRAKES_TOGGLE, True)
            if spd <= 1: self.state = "stopped"; out["done"] = True
        if self.state == "go-around":
            out.update(alt=500, vs_max=10.0); want_toggle(acts, state, Action.GEAR_TOGGLE, True)
            if alt > 400: out["done"] = True
            elif self.GA_EJECT and 0 < alt <= self.EJECT_ALT and self.hist_vs is not None and self.hist_vs < -self.EJECT_SINK and not f.rwy_box:
                acts.append(Action.EJECT); events.append(f"landing: going down at {alt:.0f} ft, {self.hist_vs:.1f} ft/s outside the box - EJECT (level first)")
        if out.get("done"): self.done = True
        if self.state == "go-around": out.pop("pitch_floor", None); out.pop("thr_floor", None)
        out["banner"] = (f"  AUTO LANDING: {self.state}   aim {to_aim:5.2f} km   centreline {xt:+.0f} units (box +-5)"
                         f"   roll {state.att.roll:+.0f}   gear {'up' if f.flags & GEAR_UP else 'down'}"
                         f"   flaps {'down' if f.flags & FLAPS else 'up'}   box {f.rwy_box}")
        return command_of(out, events=events, actions=acts, speed_kt=thr.speed_kt)
