# Landing redesign: what a human does, why ours crashes, and a plan (2026-11-08)

Status: **proposal, nothing implemented.** Basis: the two latest landing crashes (nav csv), five human landings recorded
2026-11-08 from the 26 km Leck save (`F19_DATA/dumps/landing_human/1108_200711_human5.jsonl`, 10 Hz, recorder
`research/scripts/record_landing.py`), and the rules already decoded in `docs/game/landing-takeoff.md`.
Difficulty: the save's landing mode (gameData+0x40) was **not recorded**; the sink numbers below are inside the Realistic
limit, so they hold for any mode, but the recorder should log the mode next time. One pilot, one runway (Leck, northbound),
one start state.

## 1. Why the current approach keeps crashing

`Landing.step` (240 lines) is one function with ~25 tunables, each added after a specific crash, most of them fighting a previous one.
The recent crashes are different failures of the same structure:

| flight | what happened | structural cause |
|---|---|---|
| nav 1794166567, 11-08 15:49, Leck | handed over at 261 ft, 253 kt, flaps up, 23 km out; speed target dropped to 170, throttle cut 50 -> 20 %, sink 15-30 ft/s, **hit the ground 19 km short** | no vertical plan before 11 km (`alt_cap` is a ceiling at 1300 ft, no `vs_target`), no sink guard in the landing phase, speed hold fights altitude hold, flaps still up |
| nav 1794159545, 11-08 13:58, Gutersloh | `short` latch levelled the plane at 80 ft over the box start; floated 1.5 km at 145 kt, touched at 132 kt 5 units before the box end, left the box: crash code 1 | the **flare/level-off itself**: any rule that holds the plane level at low height turns "short" into "long" |
| 11-07 x2, Gutersloh | go-arounds from 30-78 ft flew into the ground | go-around decided too late, climb law pressed the nose down, guard held the stick at 40 % power (fixed in code, not flown) |
| earlier (docs) | short touchdowns, 110-150 kt speed-hold swings, limit cycles of the `short` latch | speed hold coupled to sink; latch flipping the sink target |

Autopilot landings that worked touched down at 116-122 kt. The human ones below touch down at 81-101 kt.
(CORRECTION 2026-11-08: an earlier version compared durations, 145 s against 96-121 s. The pilot ran accelerated time until ~7 km out, so
human durations and every "per real s" figure measured before that point are not comparable. Distances, speeds and the last 7 km are valid.)

## 2. What the human does (5 landings, all stopped in the box)

Start: 694 ft, 279 kt, 26.1 km out, flaps down, gear up, 20 units (0.3 km) east of the centreline. `d` = km before the base record
(the box starts at d = 1.0, ends at d = -1.0).

| | L1 | L2 | L3 | L4 | L5 |
|---|---|---|---|---|---|
| duration (real s, accelerated time until ~7 km) | 174 | 121 | 96 | 97 | 97 |
| level-off altitude | 300 ft by 16 km | 340-400 by 13 km | 200-300 by 15 km | 220-290 by 14 km | 320-370 by 15 km |
| gear down at | d 8.0, 186 kt | 6.3, 160 | 4.9, 150 | 3.8, 161 | 6.7, 163 |
| speed at 5 km | 113 (too slow, added power) | 161 | 150 | 154 | 147 |
| throttle on final | 30 -> 50 % | 40 % | 40 % | 40 -> 30 % | 40 % |
| throttle to idle at | 62 ft, d 0.83 | 81 ft, d 0.99 | 62 ft, d 0.98 | 72 ft, d 0.99 | 71 ft, d 0.99 |
| airbrake (brakes on) in the air | at 49 ft | at 64 ft | at 67 ft | 125 ft, off, then on at the stop | at 50 ft |
| **touchdown d (km before base)** | 0.48 | 0.66 | 0.73 | 0.80 | 0.69 |
| = km into the box (starts at 1.0) | 0.52 | 0.34 | 0.27 | 0.20 | 0.31 |
| speed at touchdown | 99 kt | 101 | 86 | 81 | 95 |
| sink at touchdown (`ds:9E90`, ft/step) | 21-25 | 29-35 | 21-29 | 24-33 | 20-30 |
| pitch at touchdown | 1.7 | 0.5 | 1.0 | -0.5 | 1.3 |
| rollout | 0.19 km | 0.19 | 0.14 | 0.48 | 0.18 |
| centreline error at touchdown | +2.9 units | +0.6 | +2.7 | +0.8 | +1.5 |

What this says:

1. **There is no flare.** Sink at touchdown is 20-35 ft per game step against a Realistic limit of 64 (`m * sink > 128`). Roughly 25 ft/s
   real, i.e. about half the limit. The pilot flies the plane *onto* the runway on a steepening path. Our code spends its complexity
   on a flare (`FLARE_VS 4`, `IDLE_ALT`, `short` level-off) that the rules do not need and that is the cause of the floats.
2. **The path is two-part.** ~45-60 ft/km (a 1 deg glide) from the level-off to about d 2 km, then a drop: 150 ft at d 1.9, 60-70 ft at d 1.0,
   0 at d 0.7. That last stretch is ~200 ft/km, i.e. 10-30 ft/s real. Idle is chosen by *height* (60-80 ft), not by distance.
3. **Speed is shed early and cheaply, in level flight.** Flaps down from the start, ~300 ft, throttle 40 %: 270 -> 150 kt takes ~10-12 km.
   Gear goes down at ~150-160 kt. On final the pilot sits at 140-160 kt, pitch 4-6 deg (level), and just reduces pitch to start the drop
   (5-6 ft/s per degree: 3 deg ~ -7, 2 deg ~ -15, 1 deg ~ -23 ft/s).
4. **The pilot touches down short in the box and stops short**: 0.2-0.5 km into a 2 km box, rollout 0.14-0.48 km. 1.5 km of runway is unused,
   and the box start is 0.2-0.5 km ahead of the wheels. The slow touchdown (81-101 kt, airbrake in the last 50-120 ft) makes the
   rollout short, which lets the pilot aim at the safe side of the *short* edge.
5. **Lateral is trivial**: within 3 units (box +-5) from d ~8 km to the stop. Heading stays 359.5-2.8.
6. L1 shows the one error and its recovery: too slow (113 kt) at d 5, so +power, pitch up to 9 deg, back to 148 kt by d 1.4.

## 3. How to land perfectly every time

Three ideas replace the pile of patches.

**A. Landing is a path to a point, not a regulation about sink.** Pick the touchdown point T once: **0.6 km before the base record
(0.4 km into the box)**, the human mean, 0.3 km from the box start (the human range was 0.2-0.5). Everything is a function of the
distance to T:

| distance to T | altitude target | speed | config |
|---|---|---|---|
| capture, 26 -> ~15 km | descend to 300 ft by ~16 km (<= 12 ft/s); then level | cruise -> ~160 | flaps down at once, throttle ~40 % |
| stabilise, 15 -> 4 km | 300 ft, level (pitch ~5 deg) | 140-160 | gear down by ~5 km |
| **stable gate, d_T 4 km** | 220-320 ft | 135-165 | gear down, flaps, centreline +-3, vs +-8, roll +-5 |
| final, 2.0 km -> T | straight line T-2 km at ~150 ft to T at -30 ft (so the line meets ground at ~200 ft/km, ~25 ft/s) | hold what it is | throttle idle when height < 70 ft |
| rollout | - | - | airbrake from ~60 ft, wheel brakes at touchdown, throttle idle |

**B. Shed the energy early, in level flight, with a fixed throttle.** Not with a closed speed loop (it swings, and it is what made speed
and sink one coupled system), and not low and on the glide. By the stable gate the plane is configured and at a known energy state;
from there only pitch is flown. Throttle is a schedule (40 % to the drop, idle at 70 ft) with one repair: if the speed is < 135 kt or
> 165 kt at 3 km, change throttle by a fixed step once (L1's 113 kt recovery).

**C. Decide at gates, early, and never fight a commitment low down.**
- *Stable gate (d_T 4 km, ~250-300 ft):* all criteria true -> land. Any false -> go around now, from a safe height, into the circuit.
  This is where our 11-07 crashes should have been decided instead of at 65 ft.
- *Decision height (~100-120 ft):* predicted touchdown must be inside [box start + 0.15 km, box end - 0.5 km] and the centreline +-6. If not,
  go around while there is still height. Below it we are committed: the steep line cannot float, so no level-off, no go-around, only
  line tracking (pitch) and the idle/airbrake rules.
- Go-around below 100 ft is a separate, simple routine (full power, pitch +8, wings level, gear up when climbing) and only for a non-recoverable
  centreline / roll state.

**Why this should be robust:** the box is 2 km long and the touchdown limit is 2x what the drop uses, so the targets have +-0.5 km and
+-60 % slack; the only sensitive things are (1) never levelling off low (float), (2) the energy at the gate, and (3) not diving early.
The pitch interface (a 0.5 s tap = +2.8 / -1.3 deg) is coarse, so the plan must tolerate +-6 ft/s sink scatter: at 25 ft/s that moves the
touchdown by ~0.1 km.

Not covered by the data yet: other runways and lengths (airstrip L 32 units, carrier), Elite, crosswinds, entries from the planner's
hand-over state (250 ft, 230-250 kt, ~23 km out, flaps up, gear up).

## 3b. Revision after the pilot's own summary (2026-11-08, same day): speed first, altitude follows

**Supersedes the path table in section 3 (idea A) and simplifies idea C.** The pilot's takeaway from flying the five: speed matters more than
altitude. The whole flight is below ~300 ft anyway, so stay straight and level, bring the speed down to just above stall, and once over the runway,
low enough and slow enough, kill the throttle (then the airbrake once sure) and let the plane drop onto it. The recordings agree:

- **The drop is one repeatable manoeuvre.** From the throttle going to idle to touchdown: 3.1-4.8 s real, **0.34-0.41 km** (mean 0.38), from 65-119 ft
  and 119-149 kt, touching at 81-101 kt. Sink at touchdown is what the low speed gives (AoA far above pitch); nobody commanded a sink rate.
- **Deceleration is measured** (kt per real s): 40 % power, gear down, flaps: **equilibrium at 145-160 kt** (0.1-0.8); 40 % clean-ish (gear up, flaps
  down): bleeds 265 -> 155 kt over about 12 km (the "2.1-2.6 kt/s" figure was measured in accelerated time and is wrong in real seconds); 30 % gear down: 3-4; idle alone: ~7; idle + airbrake: **14-15**.
- **Slow level flight is on the back side of the power curve.** Holding ~105 kt level (L1, d 4-5 km) took pitch 8-9 deg and 40-50 % power. The bleed
  to "just above stall" is therefore throttle-managed, not free; the pilot only goes below ~110 kt by *dropping* (idle, airbrake).

Revised design: **one controlled variable per phase.** (Numbers in this section: see section 5 for the fitted model, which replaces the rough decel figures.)
1. *Config + bleed (26 -> ~4 km):* flaps down, hold a low altitude (<= 300 ft; lower is fine) with the altitude hold, and fly a **speed schedule** by
   throttle (40 % until ~165 kt, then ~30 %, gear down by ~5 km) so the speed arrives at ~110-130 kt over the box start, not 150.
2. *Release (the only altitude decision):* trigger at a fixed distance from the touchdown point, **0.38 km + ~0.1 km** earlier, when
   `height <= ~80 ft` and `speed <= ~125 kt` and the line-up is good. Action: throttle idle, stop holding altitude (no pitch commands that
   resist the sink, pitch ~1-2 deg), airbrake as soon as the predicted touchdown is clear of the box start. Touchdown scatter is then the scatter of
   a 3-4 s drop, +-0.1 km.
3. *Not ready at the release point* (too high, too fast, off the centreline): go around from a **level, safe height** - cheap, because the plane is
   already low and slow with power available - instead of the late fixes.
4. What is deleted: the glide line, the flare, the `short` latch, sink-rate tracking. The altitude hold's only job is "stay at the commanded low altitude".

Risks the speed-first view adds (the simulator must show them): (a) the altitude hold keeps pitching up as the speed decays and mushes toward stall
(the 2026-11-08 15:49 dive was the opposite failure: speed cut while the hold lagged); the hold needs a pitch cap and a speed floor with a power
reflex; (b) the approach-end obstacles / terrain at 80 ft (terrain is in the planner data); (c) with the drop at 0.38 km and the box start the short edge,
the release must be computed from the true box start, not the base record.

## 4. Plan

1. **Landing simulator first** (now centred on the speed-to-sink mapping and the decel table in 3b; the simulator is what shows the stall/mush risk) (`research/` then `planner`/`pilot` tests): point mass with the decoded rules - `vs = 3.375 kt sin(pitch - AoA)`,
   AoA from stall speed, flaps/gear/airbrake drag, thrust lag, the tap response (+2.8 / -1.3 deg per 0.5 s). Fit to the 5 human runs (replay
   their pitch/throttle/flags, compare alt, speed, touchdown d) and the 2 crashes (the 15:49 dive and the 13:58 float must reproduce).
   Without this every change is tested by one live flight, which is how we got here.
2. **`rules/landing_profile.py`**: the profile, gates, stable criteria, decision height as one dataclass, each number with its source
   (rule, human run, or flight).
3. **Rewrite `Landing`** as a state machine `capture -> stabilise -> final -> rollout`, plus `go-around -> circuit` in its own module.
   One vertical controller (pitch-direct, target from the profile), throttle schedule instead of the speed hold, `SinkGuard` on in every
   state. Delete: `BLEED_KT`, `STEEP_*`, the `short` latch and `SINK_SLEW`, `FLARE_*`, the dual glide mode, `IDLE_SINK_MAX`.
   Behavior change, separate commit from the move.
4. **Test closed loop in the sim** across entries: the Leck save, the planner hand-over states (the 15:49 and 13:58 ones), 150-700 ft,
   200-280 kt, +-25 units offset, flaps up/down, gear up/down. Require 100 % in-box touchdowns with sink < 45 and no float > 0.5 km before any
   live flight.
5. **Live ladder (while you watch):** the 26 km save x5, then the hand-over states, then back-to-back loop runs. Then Elite, other fields, carriers.
6. Cheap prerequisites regardless: the recorder logs the landing mode; the landing phase gets `SinkGuard`; entry flaps down at ~22 km.

Open question for you: would you accept aiming deeper into the box (e.g. T = 0.3 km into it) if the sim says touchdown dispersion is
small enough? The human aimed short because he brakes from ~100 kt; our autopilot has been landing at 120.

## 5. Landing model fitted to the recordings (2026-11-08, `research/landing_sim.py`)

Point-mass longitudinal model, inputs pitch / throttle / airbrake / gear, fitted on the five human runs. The pilot used accelerated time until
~7 km, so the clock is **position-derived game time** (`game_time()`: distance flown / ground speed), never wall time or the frame counter
(game seconds per frame ranged 0.3-0.8).

- **Sink law (exact):** recorded `ds:9E90` = **1.69 x kt x sin(pitch - AoA)**, rms 0.35 over 4,500 samples. The docs' 3.375 is twice too big (CORRECTION
  filed in `landing-takeoff.md`). AoA = (0xC00 x stall / kt - 0x300) x 360/65536 matches the recorded `ds:6616` (mean residual 6/65536 of a turn). Stall
  (`ds:9B82`) read 79-102 kt with flaps down, varying with load; the model uses 91.
  Altitude rate in position-time: 0.75 ft/s per kt*sin(.) (fit 0.65-0.81; the rule-derived 0.527 does not fit, position-time is ~1.5x the rule's step time - unresolved).
- **Speed law:** v lags toward a thrust target, `dv/dt = (Vt(thr, gear) - v)/40 s - airbrake x v/40 s`. Targets, gear down + flaps: idle ~ -100 (extra drag),
  30 % ~70, 40 % ~139, 50 % ~180 kt; gear up: 40 % ~160, 50 % ~258. The airbrake in the air doubles the idle decel (confirmed: 14-15 vs ~7 kt per real s at normal speed).
- **Validation:** from 7 km out (normal time) with the recorded pitch / throttle / flags: speed within ~5 kt over the whole stretch, touchdown within
  -0.3 .. +0.5 km (mean abs 0.2 km; an open-loop replay with one pitch input amplifies small errors). **The release (idle -> touchdown) is predicted
  to 0.01-0.08 km and ~4-13 kt** for all five runs.
- **Release table** (idle at t0, gear + flaps down, pitch 1.5 deg; km to touchdown / touchdown kt / sink in `ds:9E90` units, Realistic limit 64):

| height | 110 kt | 125 kt | 140 kt | 155 kt |
|---|---|---|---|---|
| 40 ft | 0.17 / 94 / 29 | 0.21 / 106 / 27 | 0.25 / 118 / 25 | 0.31 / 129 / 23 |
| 60 ft | 0.24 / 86 / 30 | 0.29 / 98 / 29 | 0.36 / 109 / 27 | 0.43 / 119 / 25 |
| 80 ft | 0.30 / 80 / 31 | 0.37 / 90 / 30 | 0.45 / 100 / 28 | 0.53 / 110 / 27 |
| 100 ft | 0.36 / 74 / 32 | 0.43 / 84 / 31 | 0.52 / 93 / 29 | 0.62 / 101 / 28 |
| 130 ft | 0.43 / 65 / 34 | 0.52 / 74 / 32 | 0.62 / 82 / 31 | 0.73 / 90 / 30 |

  With the airbrake from the release: 5-15 % shorter, 10-20 kt slower, sink 1-2 higher. Pitch -1 .. +5 deg moves the distance by only 0.28-0.42 km (80 ft, 125 kt).
  **Findings:** (1) touchdown sink is 23-36 whatever the release state, always about half the limit: the speed-first drop is safe by construction;
  (2) the distance is a smooth function of height and speed, so the **release trigger can be computed**: release when the distance to the aim point equals
  `drop(height, kt)`, with a ~+-0.05 km scatter from a +-10 ft height error; (3) pitch is a weak knob, so the coarse tap interface does not matter in the drop.
- **Not yet modelled:** the level-flight bleed with the altitude hold (stall / mush risk), the tap interface, lateral, wind, flaps-up/gear-up configurations,
  the 15:49 dive and the 13:58 float replays. Next: closed-loop controller in this model, the two crash replays, then the `Landing` rewrite.

## 6. The two crashes replayed in the model (2026-11-08; Veteran, CE; open-loop with the recorded pitch / throttle / flags / stall)

Extraction: `research/scripts/extract_crash_states.py` (memlog snapshots, ~1 Hz) -> `research/landing_sim.py`. Neither replay was tuned on its own flight
(the 15:49 one uses the table fitted on the human runs with flaps up, scale 1.0).

**15:49, Leck, the 19 km dive (nav 1794166567).** From hand-over (260 ft, 249 kt) to the ground the model gives altitude within **~10 ft** and speed within 8 kt
(260 -> 96 ft at the last snapshot; recorded 63). Mechanism, from the model:
- Level flight needs **pitch = AoA(kt, stall)**. With flaps up (stall 120) that is 3.7 deg at 253 kt but **7.0 deg at 181 kt**. The autopilot flew 1.6-3.2 deg all the way
  (it even pitched down at 257 kt), a deficit that grew 0 -> 5 deg as the speed bled. Sink is just `0.75 x kt x sin(pitch - AoA)`.
- Counterfactuals (20 s from hand-over): same throttle but pitch = AoA -> **stays at 260 ft**; throttle held at 50 % with the flown pitch still ends at 127 ft
  (the throttle is not the cause); **flaps and gear down at hand-over with the flown pitch -> 235 ft** (stall 91 makes the needed pitch change small).
- So the failure is the vertical controller, not the speed schedule: the vs-error pitch taps (+2.8 deg per 0.5 s, every ~1.2 s, vs measured over 1.5 s) cannot track
  a level-pitch requirement that moves ~3 deg in 15 s, and nothing watched it.

**13:58, Gutersloh, the float (nav 1794159545).** The 40 % throttle was never reduced: at gear + flaps down 40 % is an equilibrium of ~140-145 kt, so the speed never fell
(145 kt at 42 ft, 140 kt at 14 ft; idle came at ~14 ft). With the recorded stall the model touches down at **-0.93 km** (recorded -0.99, the box ends at -1.0).
With the **release rule** (idle at <= 80 ft; the plane was at 81 ft over the box start): touchdown at **+0.58 km** (0.4 km into the box), 84 kt, 1.6 km of runway left;
with the airbrake from the release +0.65 km at 61 kt. Releasing at 60 ft is too late (+0.18 km), at 100-120 ft long of the box start edge (+0.66 / +0.85).
The `short` level-off made this worse (it held 80 ft) but the root cause is the same as 15:49: **no energy plan** - speed was left wherever the hold put it.

**Consequences for the design (to carry into the rewrite):**
1. The vertical controller flies a **feed-forward pitch = AoA(kt, stall_now)** (+ a small altitude trim), not vs-error taps: a speed change then costs no altitude.
2. **Read the stall speed from the game** (`ds:9B82`, 79-135 kt with load) rather than a constant: in the 13:58 replay +-8 kt of stall moved the touchdown by 1 km.
3. **Flaps and gear go down first**, at hand-over (it halves the pitch excursion over the bleed and drops the float equilibrium to ~140 kt).
4. The **release (idle) is a distance-and-height rule from the model's table**, not a latch; "40 % until 14 ft" cannot happen.
Still unmodelled: the tap interface (how well a +-1 deg feed-forward can be flown with 2.8 / -1.3 deg taps), lateral, wind. The model needs the closed loop next.

## 7. Closed-loop controller in the model (2026-11-08, `research/landing_ctl.py`)

Longitudinal only, on the fitted model of section 5. The controller may only do what the pilot layer can: pitch taps (+5.6 / -2.4 deg per s held, 0.1-0.5 s, 0.25 s apart; 0.33 s tick),
10 % throttle steps (1.5 s apart) or idle, toggles. Law (all numbers in `Cfg`):
- **Config:** flaps down at hand-over, gear down at 7 km (below 200 kt).
- **Vertical:** `pitch = AoA(kt, stall_now) + 0.10 (alt_tgt - alt) + 0.6 (vs_ref - vs)`; `alt_tgt` = hold the entry altitude (max 300 ft), then a ramp of 80 ft/km down to 70 ft at the release point; `vs_ref` is the ramp's sink.
- **Speed:** target 150 kt far out falling to 128 kt at the release; throttle duty-cycles between the two 10 % steps that bracket the target (40 % is the 139 kt equilibrium, 30 % decays toward 70).
- **Release:** idle when `distance to the aim point <= drop(alt, kt)` (the model's own drop table), aim point 0.6 km before the base record (0.4 km into the box), only if alt <= 110 ft, else go-around.
  No airbrake in these runs (it takes touchdown below 70 kt, outside the range the model was fitted on).

**Results** (OK = touchdown 0.9 .. -0.3 km from the base record, i.e. >= 0.1 km into the box and >= 0.7 km left, sink <= 45 against the Realistic limit 64, >= 70 kt):

| test | n | OK | notes |
|---|---|---|---|
| entry grid: 150/250/400/700 ft x 200/250/280 kt x 23/26 km x flaps/gear up or down | 72 | **72** | touchdown 0.51-0.56 km; sink <= 32; never below 97 ft before the release; speed >= 32 kt over stall |
| time ratio 2.0 / 3.0 / 4.0 | 72 each | 72 / 69 / 66 | failures are touchdowns at 62-69 kt (below the fitted range), still in the box |
| stall noise sd 6 / 12 kt (random walk, 3 seeds) | 216 each | 216 / 210 | min margin over stall 22 / 11 kt |
| controller reads stall 12 kt low / **12 kt high** | 144 each | 144 / **47** | too-high stall makes it climb: 90 go-arounds, none unsafe. The stall must be read from `ds:9B82`, not assumed |
| tap size noise 0 / 30 / 60 % + stall noise 6 | 48 each | 47 / 43 / 42 | the rest: slow touchdowns and 4 go-arounds at 60 % |
| 2 Hz tick | 72 | 72 | |
| mid-approach entries (9 km 280 ft 140 kt = the 13:58 state; down to 2 km at 100 ft) | 24 | 23 | |

The 15:49 hand-over state (250 ft, 250 kt, 23 km, flaps and gear up) is in the grid: lands at 0.5 km at ~75 kt in every seed.
Touchdown speeds are 72-82 kt, below the human 81-101 (v_rel 128 kt could be raised to ~135).

**What this does and does not show.** The *structure* (feed-forward pitch from AoA, speed schedule, computed release, flaps first) is robust inside the model, including to the
errors that sank the old code. It does not yet show: (1) the model's validity on the pitch interface - the tap rates were measured once, at 256 kt level flight, flaps up
(2026-11-01); (2) lateral control, wind, a real altimeter and the true `ds:9B82` behaviour with load; (3) behaviour in the ~0.5 s between a key and the game seeing it;
(4) the airbrake, the go-around climb, carriers and Elite. Everything above is simulation; **nothing has flown**.

## 8. Next steps

1. Port the controller to the pilot layer as `Landing` (rules in `rules/landing_profile.py`: AoA, drop table, gates; no tunables left in the phase): behavior commit, separate from any move.
2. Replay it over recorded states (`fly --replay --dry-run` on the two crash memlogs and the five human runs): check its commanded pitch / throttle against what the model assumed.
3. A live ladder while watching: the 26 km save x3 (compare with the human runs), then the planner hand-over state, then back-to-back loop runs.
4. Measure the tap response at landing speeds and flaps down (one short level-flight test) before step 3.
