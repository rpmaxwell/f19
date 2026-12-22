# Landing and takeoff

Takeoff direction and the landing and takeoff rules (EGAME). Moved verbatim from FINDINGS.md on 2026-10-25 (WP-9); see [the index](../../FINDINGS.md).

## Takeoff direction: decided by the theater alone — decoded from EGAME.EXE (2026-10-17)

EGAME flight init at image 0x1FC1 (after `python -m f19.gamedata.exe`; ds offsets are EGAME DGROUP = image 0x1ecf0):
```
les bx,[6640]            ; far ptr to the pilot record (same fields as START's ds:991C one): +0x38 theater, +0x3A level
test byte es:[bx+38],1 ; ax = 0
jne  -> heading = 0       ; ds:46DA = player heading (= old phys 0x4024A), 65536 = 360 deg
else    heading = 0x8000
if takeoff record flags & 0x200 (carrier): heading high byte += 4   (+0x400 = +5.6 deg)
```
and at 0x3CFB the start point is put at the runway end: dir = +1 (theater odd) / -1 (even);
airbase: 3D Y -= 0x708 * dir (0x708 position units = 56.25 waypoint units, ~0.9 km, south of the
base record for a northbound start); carrier: X -= dir << 7. The takeoff record index is ds:8798.
- Theater index (pilot +0x38) = 0 Libya, 1 Persian Gulf, 2 North Cape, 3 Central Europe: EGAME's
  per-theater file table at ds:006E reads lb/pg/nc/ce.xxx in that order.
- **Rule:** Gulf and Central Europe take off **north (0)**; Libya and North Cape take off **south (180)**.
  Carriers: 5.6 (Gulf) / 185.6 (Libya, North Cape). Base, wind, mission and targets play no part.
- Matches every logged takeoff: CE Ramstein (start 3392,23288), Gutersloh (3392,19192), Rhein-Main
  (rolling north at 3392,21103) all 0.0; NC Gallivare (rolling south at 3392,21671, nav 1792032168) 180.0;
  NC USS Kennedy (11012,3328) 185.6 on every carrier flight (the earlier "catapult ~185").
  Libya and Gulf are unflown; the rule there comes from the code only.
- `scripts/read_mission.py` now writes `takeoff_heading` (and `takeoff.heading`, `takeoff.carrier`) in the
  mission json; the planner (analysis/planner/plan.py `game_takeoff_heading`) applies the same rule by default and
  writes one route.json ("both" -> route_N/route_S only when plan.json asks for it).

## Landing rules — EGAME (2026-10-17)

Landing mode m = gameData+0x40 (0 No Crashes, 1 Easy, 2 Realistic). ds:684C bits: 0x01 gear UP, 0x02 flaps,
0x04 bay open, 0x08 brakes. Airspeed kt = ds:7F94/27. One fs-frame step (ds:4EFC frames) = ~3.2 game s
(position += 27*kt/8 units of 2048/km per step).
- **Runway box** (0x4144, every frame): nearest friendly base (flags & 0x201 and & 0x500), used within 0x200
  units (8 km) or when on the ground. Inside if |X - baseX| <= W and |Y - baseY| <= L (units; runways are N-S):
  airbase W 5, L 64 (+-1 km); flags & 0x800 (airstrip) L 32; carrier (flags & 0x200) W 8, L 30, deck at 128 ft
  (ground level ds:94EC). Easy adds W +4, L +8. Result in ds:5534.
- **Touchdown** (0x2cf2, the frame altitude reaches ground level, inside the box): crash code 5 ("crashed onto
  the runway, cartwheeled and exploded") if m * sink > 128 (carrier 256), or m > 0 and gear up, or
  |roll| > (24/m) << 8 (Easy 33.75 deg, Realistic 16.9 deg). m = 0 skips all three.
  sink = -ds:9E90, vs = (velocity/16 * sin(pitch - AoA)) >> 14 with a Q15 sine = 3.375 * kt * sin(gamma) ft per step.
  So kt * sin(pitch - AoA) <= 19 (Realistic) / 38 (Easy), x2 on a carrier: <= 64 / 128 ft of altitude per 3.2 game s.
  AoA ds:6616 = (0xC00 * stall_kt / kt - 0x300) * cos(roll) (~12.7 deg at stall, less when faster); stall ds:9B82,
  -1/4 with flaps. No airspeed test as such: speed enters only through the sink.
- **On the ground:** roll forced to 0, negative pitch to 0, nose can't rise below stall speed. Brakes (bit 3) on the
  ground: velocity -= (32 - 8m) kt per step (Realistic 5 kt/game s, Easy 7.5); in the air they're an airbrake
  (v/16 per step). Speed also lags toward the thrust target (v/16 per step at idle).
- **Off the box** (alt 0 at ground level, outside the box, includes overrunning the end): crash code 1 ("Flying into
  the ground") if kt > 50, except No Crashes with damage <= 4 and fuel left.
- **Safe Landing:** in the box, kt <= 1, friendly base (flags & 0x500, not 0x800) for fs frames -> end code 0.
  Type-4 landing missions: "Cargo delivered" if this base is the block's target, before the deadline.
- Carrier wire (0x41a2): deck altitude, kt > 80, 16-20 units along the deck from the centre, heading within 45 deg. (2026-11-03: decoded further - it is 16-20 units SHORT of the record in the takeoff direction and zeroes the velocity; see "Carriers" at the end.)
- END crash codes (commData+0x28): 1 ground, 2 hill, 3 fuel, 4 missiles, 5 runway cartwheel, 6 ejection failed.
  END.EXE has no "tire"/"careened" text in this build.
- Rollout with brakes and idle (simulated): Realistic 150 kt stops in 0.84 km (below 50 kt after 0.73), 180 kt 1.15 km;
  without brakes 150 kt still does 50 kt after 2.6 km.

## Takeoff rules — EGAME (2026-10-17)

- Stall speed ds:9B82 = 120 kt * (1 + alt/65536) * isqrt(4 * load16) / 8, then -1/4 with flaps (684C bit 1).
  load16 = ds:662A = table ds:45FE[|roll| >> 8] (16 = 1 g wings level, up to 208) + elevator pull when airborne,
  capped at 128 (8 g). On the ground roll is forced to 0, so **stall = 120 kt (90 kt with flaps)**.
- On the ground the nose can't rise above 0 below stall speed (0x2b9e): **rotation speed = stall speed.**
- The plane climbs once pitch > AoA (vs = 3.375 kt sin(pitch - AoA)); AoA = 0xC00*stall/kt - 0x300:
  12.7 deg at 120 kt clean, 10.3 deg at 140, 5.9 deg at 200; with flaps 8.4 deg at 120 kt, 4.2 deg at 180.
- Runway left: start point 56 units (0.88 km) before the base record (see ["Takeoff direction"](#takeoff-direction-decided-by-the-theater-alone--decoded-from-egameexe-2026-10-17)); the runway box ends
  64 units past it, so **~1.9 km** (Easy +0.125 km). Touching the ground outside the box above 50 kt = crash code 1.
- Logged nav takeoffs (CE, full throttle): lift-off at 123 / 129 kt; 139 kt after 0.53 km, 190 kt after 1.03 km,
  206 kt after 1.12 km (~20 kt per real second).

## Ejection: when it kills you — EGAME + END (2026-10-28)

Established by static disassembly of EGAME.bin / END (`research/analysis/egame_re/egame_all.asm`, `end_re/END_decomp.c`) and a sanity check
of the inputs on the logged flights. **Not tested live** (Shift+F10 has not been pressed in a flight yet, see first_flight_checklist.md (g)).
Addresses are image offsets in EGAME.

- **The key:** BIOS key code 0x5D00 (Shift+F10) in the key dispatch (0xD9EF) jumps to the handler at 0xD6F5. Its only gate is
  `ds:944A == 0` (not already ejecting). No altitude, speed, gear or damage precondition.
- **The death roll is made once, at the instant of ejection** (0xD6FF-0xD75F):
  `T = 500 + rand(300)`; `S = (|pitch16| >> 5) + (|roll16| >> 5) + kt`; **if S > T: crash code 6 ("ejection failed"), else landingType (+0x26) = 2.**
  Then `ds:944A = 1` and the seat starts. pitch16 / roll16 are ds:46DC / ds:46DE as signed 16-bit angles (65536 = 360 deg, so
  each degree of |pitch| or |roll| adds 5.69 to S); kt is ds:855A = ds:7F94 / 27 (computed every frame at 0x29D4);
  `0xFB7C` is `abs(int16)`; `rand(n)` (0xD34B) is `(lcg15 * n) >> 15` with the MSVC LCG `seed * 0x343FD + 0x269EC3` (0xFBA4), uniform on 0..n-1.
  Hence **P(death | eject command) = clamp(S - 500, 0, 300) / 300**. **It does not depend on altitude.**
  Level at 190 kt it is 0; it starts when |pitch| + |roll| exceeds about 54 deg (190 kt) / 47 deg (230 kt) / 35 deg (300 kt) and is certain
  above about 107 / 100 / 88 deg. Example: a 60 deg bank at 230 kt is S = 571, 24 %; a 90 deg bank is S = 742, 81 %.
- **Nothing after a successful ejection kills.** Every later crash code is ignored: the setter 0x4ACD does nothing for a non-zero code while
  `ds:944A != 0`, and the ground-crash (0x4291, code 1) and missile-damage (0x486A) paths are themselves gated on `944A == 0`. The seat
  (0x24F1-0x2552) integrates `ds:966A` (altitude + 8 at ejection) by `clamp(32 - n, -160/fs, 128/fs)` per frame; reaching 0 calls the setter with
  **code 0** (no crash), so landing under the seat at any altitude is survived.
- **Setter callers (all of them, by a scan for near calls to 0x4ACD):** code 1 at 0x2159 and 0x42DB (ground), 2 at 0x43E9 (hill), 5 at 0x2D9C (runway cartwheel),
  6 at 0xD753 (ejection failed), 0 at 0x254C and 0x439A (no crash). Codes 3 (fuel) and 4 (missiles) are **not** set through this setter (no other
  write to commData+0x28 exists in EGAME.bin); where END gets them is open.
- **Debrief (END 0x449C, case 1):** landingType 2 shows "Good Bailout" if +0x28 == 0 and ds:978C != 0, "Captured" if +0x28 == 0 and ds:978C == 0
  (the territory byte already used for the x2/8 rule), and **"Bailed & Died" if +0x28 != 0**. With the guard above that needs a non-zero code set *before*
  the ejection began (a plane already crashing or destroyed). A failed roll leaves landingType unset and prints "your attempt to eject ... failed" instead.
  commData+0x28 != 0 is the "dead" flag (see scoring-awards.md).
- **Sanity check of the inputs, 34 logged flights (ReplayReader), 19,357 airborne states at 100-450 kt:** S median 259, p99 469; the roll would fail in 0.07 % of
  states, mean P(fail) 0.02 %. Only states with |roll| > 30 deg (69 of them) are at risk: 11.6 % of those have P > 0. These are autopilot flights, mostly level,
  so they say nothing about missile evasion. (About 5,000 snapshots in one run are a frozen junk state, 1285 kt, and were excluded.)
- **Still open:** the live effect of the roll (it should match the formula; try ejecting from a save state in a steep bank and in level flight); whether the damage state
  also feeds S (ds:855A is the only non-attitude term found); where codes 3 and 4 are set; what "Captured" does to the next mission beyond no medal and no promotion.

## Safe bail-out: level first, then Shift+F10 (2026-10-28)

Built on the death-roll formula above, so it is only as good as that disassembly read. `src/f19/pilot/eject.py` (`LevelOut`), called by
`Runner._level_then_eject` for every permitted `Action.EJECT` (so the director's bail-outs too; on by default in `fly` since 2026-10-29, `--no-eject` turns it off):
steer pitch and roll to 0 with key taps (keypad 5 stops the rates when the coast would overshoot), **arm** when both are within 5 deg, both
rates are under 1.5 deg/s and S <= 470, and send the key on the **next** read only if the plane is still inside those limits. Fallbacks, because
not ejecting is worse than a risky eject: 25 s without level, altitude under 40 ft, or a failed read all eject at once.
- Established: offline only (a toy plane with key gains different from the controller's guesses, `tests/unit/pilot/test_eject_level.py`).
- **Untested live:** the roll and pitch key gains (`ROLL_GAIN`, `PITCH_GAIN` are guesses), the roll-key sign (taken from the bank-limit code in
  `loops.py`), and whether centring with keypad 5 behaves as the toy plane assumes. Try it from a save state in a steep bank first.
- Not handled: S has a speed term, so above ~450 kt even a level plane can fail the roll; the sequence does not slow the plane down.

## Hill crash (END code 2) = a solid hit while airborne; photo-run pull-up (2026-10-29)

- END's two crash texts: code 1 "Flying into the ground…", code 2 "Flying into that hill…". There is no "mountain" string in END.
- Code 2 (EGAME 0x43A9-0x43E9): the renderer's collision flag ds:6EAC (= ds:33C6 after the terrain/object draw call at 0x3A15) is set,
  ds:94E0 bit 0x80 is clear, landing mode (gameData+0x40) is not No Crashes, and altitude ds:46E2 is non-zero. With altitude 0 the same
  flag only bumps altitude by +500 (0x43F1). Code 1 is the altitude-reaches-ground-level path instead.
- Established by disassembly (`research/analysis/egame_re/egame_all.asm` 0x43a9) and two live flights (Veteran-or-below, `level` 0 in
  the mission file; difficulty not otherwise recorded): Kolobrzeg (nav 1793275501) and Katowice (nav 1793240391) both ended in
  "hill" 0.11-0.12 km from the Tank Farm's coordinates at 247-251 ft, 196-204 kt, mid photo run. No decoded terrain solid (`World.solids_at`)
  exists at either point, so the solid was most likely the Tank Farm's own model. Liberec (nav 1793236937) passed 0.08 km from its
  Tank Farm at 314 ft and survived, so the model tops out between ~251 and ~314 ft (two data points; not measured).
- Cause in our code: the photo run held a straight line at 250 ft and only ended on the event-log photo record, which was never seen
  (below), and nothing climbed over the target. `Attack` now ends the run inside `CLEAR_KM` (1.0 km) whether or not the photo is
  confirmed, climbs `CLEAR_UP_FT` (150 ft) over the run-in altitude and keeps control until `CLEAR_PAST_KM` past the target.
  Untested live: whether +150 ft clears every Tank Farm, and the radar cost of the climb.
- **First live run (2026-10-29, Veteran-agnostic: the roll does not depend on difficulty as read), dry: Shift+F10 replaced by a log line.** From a -34 deg bank at 289 kt and 1900 ft the
  loop reached roll -4 / pitch +4.5 (S 537 -> 362) in ~10 s and armed; keyboard sensitivity 1 -> 2 worked (Ins); learned key gains at sensitivity 2: roll ~32,
  pitch ~17 deg/s per s held (baseline now 25 / 15). The first version levelled roll first and let the nose drop 510 ft; the vertical-speed term
  (nose-up target 0.15 deg per ft/s of sink + a creeping bias, no arming while sinking > 15 ft/s, eject at once under 2 s from the ground) and tapping both
  axes in one pass came after. The roll swung +-10 deg while converging (taps too long for the gain); re-test pending. **The Shift+F10 itself is still untried.**

## Landing crash 2026-10-31 and the wrong assumptions behind it (CE, Veteran, Rhein-Main, nav 1793447313 / memlog 1793447328)

How established: nav CSV + memlog states of the last 75 s, `pilot/phases/landing.py` and `pilot/loops.py` read against the box rule above, the new
logic replayed open-loop over the recorded states. **Not flown yet.**
- **What happened:** no go-around. A continuous glide that ended 0.9 km short of the aim point: touchdown at y 21078 = 106 units short of the base record, i.e.
  42 units (0.65 km) short of the runway box (starts 64 units short). Outside the box above 50 kt = crash code 1. 280 ft at 4.4 km, 53 ft at 1.8 km (line: 108 ft),
  sink 12-18 ft/s (real) against ~10 on the line. The planner's route and the lateral track were fine (xtrack -0.02 km).
- **Wrong assumption 1 - the aim point was safe.** Aim 48 units short left 16 units (250 m) to the box edge. The 10-30 tuning only ever saw floats that landed
  LONG (+26 to +40 units), so every change pushed the plane shorter, and nothing watched the short side. Now AIM_UNITS 36, and the touchdown is predicted
  against the box start.
- **Wrong assumption 2 - vs is in game seconds.** The loops measure vertical speed per REAL second (the game runs 2.46x faster, `GAME_PER_WALL`); the glide
  target `-alt / t_aim` used game seconds, so the commanded sink was 2.46x too gentle (the earlier floats), while the glide line itself is ~10 ft/s real at
  135 kt (60 ft/km x 0.069 km/s x 2.46). Both now converted.
- **Wrong assumption 3 - `alt_cap` keeps it on the glide line.** It is only a ceiling for the hold target; the sink limit (12-18 ft/s) is far above the line's rate,
  and landing passes `floor=0`, which also switches off the loop's UP! / SINK! guards. Under the line, nothing but slow 0.5 s pitch taps (every 1.2 s;
  pitch rose ~0.4 deg/s) worked against the sink. Replaced by a tracker (feed-forward of the line's sink + 0.25 x error, clamped 6 up / -vs_max down).
- **Speed hold and sink are coupled:** the hold swung 125-149 kt (power 30-50 %); slower = higher AoA = more sink at the same pitch (AoA 7-8 deg with flaps
  at 130 kt). The sink began where the hold cut power after overshooting to 149 kt.
- **New safety net (`Landing.short`):** predicted touchdown = alt / (sink / 2.46) x ground speed; "short" when it falls < 0.15 km past the box start
  (latched, unlatches 0.5 km clear) below 300 ft -> level/slight climb, +15 kt, power may be added; short below 150 ft -> go-around (max power, 500 ft);
  in the go-around, <= 14 ft, sinking > 3 ft/s and not in the box -> `Action.EJECT` (the Runner levels the plane first, `pilot/eject.py`).
  Replayed over the crash flight it flags short at 162 ft (14.6 s before impact), goes around at 137 ft, would eject at 10 ft if still sinking.
- **Untested:** all of the above in the air. Unknown: whether a go-around from 140 ft at 18 ft/s sink and idle power recovers (the pitch authority per tap
  is the weak point), what the pilot does after the go-around's hand-back (the director re-plans a landing), and the true AoA / pitch needed for the
  glide. First flight: watch `landing:` event lines; the speed hold's 125-149 kt swing is a known loose end.

## Landing flights 2026-11-01: the speed hold was the cause of the sink swings (CE, Veteran, Leck, 26 km start, nav 1793555693 / 1793556164 / 1793557484)

How established: three live landings from one save state (plane 26 km out, 690 ft, 279 kt, `fly --auto --land-now --memlog`), nav CSVs compared, the Landing step replayed over the CSV.
- **Cause of "sinks too soon / too late":** `SpeedHold` (10 kt band, 10 % throttle steps every 3 s, thrust lag ~5 s) overshot every time: 110-150 kt swings,
  throttle 30 <-> 50 %, period ~12 s. Low speed = high AoA = more sink at the same pitch, so sink swung in step (-2 .. -18 ft/s real) and the glide line was never held.
- **Fix:** in the landing phase `SpeedHold.lead_s = 5`: act on speed + 5 x trend with a 6 kt band (no trend gates). Result: 136 kt +-2 at 40 % from 4 km out
  to 3 km, first time ever steady. (Speed later drifted to ~118 kt at 50 ft because `no_thr_up` blocks power below 150 ft above 112 kt; stall with flaps is ~90 kt.)
- **Run 1 (unflown 10-31 code, no lead):** same swings, went around at 100 ft (short check on a noisy 1.5 s sink).  **Run 2 (lead + 4 s sink for the prediction):**
  held 136 kt but sank ~25 ft under the line by 90 ft; with the aim only 28 units... 0.44 km past the box start that put the predicted touchdown at the box edge -> go-around at 74 ft.
- **Run 3 (AIM_UNITS 36 -> 20 = 0.7 km past the box start):** landed, stopped inside the box, no go-around. Sink at 35 ft was ~7 ft/s real.
- **Untested:** repeatability (one clean landing), Elite, other runways/wind, entries from other speeds/altitudes (this save is 690 ft / 279 kt at 26 km). Pitch is still
  bang-bang taps, vs swings -2..-12 ft/s around the mean.

### Update 2026-11-01 (later): pitch is a position control; landing flies pitch directly (nav 1793558095 crash, 1793559132 landing)
- **Run 4 (lead speed hold, aim 20 units):** crashed 0.1 km short of the box (y 8966): sink jumped -9 -> -18 ft/s between 114 and 80 ft while pitch moved only 3.1 -> 1.2 deg.
  The vs-error taps (1.5 s averaged vs) lag the pitch they cause and overshoot.
- **Pitch calibration (live, level flight 256 kt, flaps up, keys read at ~2 Hz, `scratchpad/tap.py` style):** a 0.5 s nose-up tap steps pitch **+2.8 deg**, a 0.5 s
  nose-down tap **-1.2..-1.4 deg**, within the first 0.5 s, and the pitch then STAYS (no coast, no decay). vs follows pitch at ~6.7 ft/s (real) per deg at 256 kt
  (`VS_PER_DEG_KT` 0.026 x kt assumed linear in speed: **only measured at 256 kt**). vs = 0 at pitch 1.95 there (the 3.375 kt sin(pitch - AoA) formula would give more
  sink per degree than seen; unresolved).
- **Fix:** `AltitudeHold.pitch_step` (Command.pitch_ctl, set by Landing in `final`): pitch target = learned trim + wanted vs / (0.026 x kt); trim = low-pass of
  pitch - vs/gain while no tap in the last 1.8 s; one tap sized to the pitch error (5.6 / 2.4 deg per s held), 0.7 s apart, 0.35 deg deadband.
- **Run 5:** touchdown ~y 8934 (box 8832-8960, 26 units past its start), stopped in the box, sink -5..-10 ft/s all the way down, no go-around, speed 126-140 kt.
- **Run 6 (same start, final design): clean again** (touchdown ~y 8942, stopped 8933, sink -2..-12 ft/s, 122 kt at 30 ft).
- **Untested:** more repeats (2 of 2 clean with the final design), other start states, Elite, a crosswind, other fields.

## Landing go-around 2026-11-01 18:39 (CE, Veteran, Leck; nav 1793576324, memlog 1793576342): the `short` latch dived the plane (fix written, NOT flown)

How established: nav CSV + memlog pitch/throttle (ReplayReader) over the last 4 km, and `fly --replay --dry-run` of the new code over the memlog (now prints the landing reason lines).
- **Lateral was fine:** within +-3 units of the centreline from ~12 km out (box +-5, go-around gate 8). The go-around was the *predicted-short* rule (98 ft, 149 kt, sink 21.6 ft/s, predicted touchdown 0.86 km ahead, box start 1.49 km).
- **The cause was a limit cycle, not the glide line:** `short` latched at 288 ft (sink 13.1 against 10.6 on the line; the line itself is only ~0.2 km inside the latch limit), flipped the wanted sink to +1 ft/s (level-off, 4 s level at 280 ft, 3 s level at 187 ft),
  then unlatched and the wanted sink stepped +1 -> -10 ft/s: three nose-down taps, pitch 5.6 -> 2.1 deg, the speed rose to 149 kt so the speed hold cut 40 -> 30 % power: sink -1 -> -17 -> -21 ft/s in 3 s, 37 ft under the line, `short` again, go-around (which recovered from 76 ft).
- **Pitch vs sink (flaps down, 130-140 kt, 40 % power):** level at ~5.6 deg; 4.3-5.1 deg = -7..-11 ft/s; 3.8-5.5 deg in the clean landing (nav 1793571829) = -5..-9; **2.1 deg = -17..-21; the 10-31 crash 1.2 deg = -18**. Sink per degree at this speed is ~5, not the 3.6 the linear `VS_PER_DEG_KT x kt` model gives.
- **Changes (behaviour fixes):** below 300 ft on final the pitch is never commanded under `PITCH_FLOOR` 3.5 deg and (under 160 kt) the speed hold never lowers the throttle under `THR_FLOOR` 40 % and raises it to it (new `Command.pitch_floor` / `thr_floor`);
  the wanted sink may grow by at most `SINK_SLEW` 1.5 ft/s per real s (less sink is immediate); `Arbiter` forwards the landing's own event lines (`landing: ... short`, `landing go-around: <why>`, `EJECT`), which it dropped before.
- **Untested in the air:** the 3.5 deg / 40 % / 1.5 ft/s-per-s numbers come from this one flight and two earlier ones. Open: whether a 3.5 deg floor is enough sink on steep entries and in the flare (idle at 30 ft is unchanged), whether 40 % at 160 kt holds the speed down, Elite.
- **After the go-around the plane is handed back with nothing flying it** (`phase handover`, throttle stuck at max): it climbed to 8,494 ft at 553 kt, ran dry in ~150 s and crashed. Not fixed here (landing first); see the review of this flight.

## Dead-stick eject, flown 2026-11-02 (CE, Cottbus mission save at 26 km, 1790 lb, 2 Extra Fuel; Veteran not recorded)

Why: after the Lukow flight (2026-11-01) the plane, with the autopilot handed back and the tanks dry, climbed hands-off and crashed. Nothing
ejected it. `Runner._dead_stick` (`pilot/runner.py`) now adds `Action.EJECT` to the tick when the plane is above 150 ft, the tanks read 0 lb
(the game writes fuel 0 when empty, `fuel.md`) for `DRY_S` = 3 s, `FuelTransfer` is not busy and no Extra Fuel tank is left to try. It goes
through the normal path: `--no-eject` suppresses it, `LevelOut` levels the plane first, and the run exits `dead stick: out of fuel - ejected`
(`fly --exit-on-done` status 10). It does not depend on the phase or the director.

Established by a live flight: a throwaway route (7 laps of a 31 km square at 700 ft, no landing point, `--auto --hdg --alt 700`). Fuel went
498 -> 2391 lb (t 622) and 497 -> 2391 lb (t 1518) by Extra Fuel transfer, then 3 -> 0 lb at t 2646 with the speed falling 182 -> 143 kt at
40-50% throttle. `LevelOut` pressed Shift+F10 on `pitch +4.0 roll -0.1, S 148` (level; S = 5.69 x (|pitch| + |roll|) + kt, so about 125 kt;
T >= 500, so the death roll could not fail). The user saw the ejection succeed in the game window; the emulator then paused. That makes
the Shift+F10 scancode path and the level-then-eject sequence confirmed live for the first time.

Not covered: the guard has not run at night, low (the level-out needs height only for the sink; it ignores altitude), on a dead engine
from damage with fuel left (only fuel 0 is detected), or above 150 ft with a tank that fails to transfer (it waits for `FuelTransfer` to give
up, then the 3 s). Difficulty effects on the ejection are unchecked. Known gap: the `EJECT` / `dead stick` event lines reached the console
only; the exit tick returns before a telemetry frame is published, so the CSV and `events.txt` end at the tick before (director ejects
too). Open: the post-go-around hand-back is still not flown by anything - a plane handed back with fuel left still flies on hands-off.

### End of flight: wait for END.EXE, and log the last tick (2026-11-02, written from the two flights above; NOT yet flown)
- **Problem (user, 2026-11-02; same as the 2026-10-30 TODO in `docs/design/refactor_plan.md`):** `fly --exit-on-done` exited the moment the plane stopped
  (and an eject exited on the key). The DOSBox-X automation build only runs while a client is connected, so the emulator froze before the game could go on
  to the debrief. The `EJECT` / `dead stick` lines also never reached the CSV / `events.txt`: the exit tick returned before the telemetry frame.
- **Change (`Runner._finish` / `_linger_tick`):** the exit tick now publishes its events and a last frame. A landing (`--exit-on-done`) or an eject
  then lingers with every key up, the client still connected, and rescans for EGAME's data segment every 2 s (`reader.offset(refresh=True)`, a fresh
  scan: the cached offset would read END's memory as EGAME). Two misses in a row mean END.EXE is running -> the run exits with the original text
  (`nav: landed and stopped - done`, or the eject text; status 0 / 10). After 180 s without a miss it exits anyway with "(END.EXE not seen within 180 s)".
  Other exits (strafe done, not in flight) are unchanged. `fly --replay --dry-run` stops at the point where it would start waiting.
- **Evidence it is enough:** after the dead-stick eject the game was frozen at the key (697 ft, 119 kt, two reads 6 s apart identical); when a client
  next connected the data segment was gone (END running). No key to start the debrief was needed or sent. **Untested:** the whole wait live, whether
  the game reaches END.EXE by itself after a *landing* (it may want a key at the "landed" screen - then the wait times out at 180 s and says so), and
  that the 2 s scan does not disturb the game.

## En-route sink crash 2026-11-02 and the SinkGuard (CE, Kolobrzeg; difficulty not recorded; nav 1793673033 / memlog 1793673062; guard written 2026-11-03, NOT flown)

How established: nav CSV + events + memlog attitude of the last 60 s, `pilot/loops.py` and `pilot/arbiter.py` read against it, and the plan's `terrain.npz`
(ground height 0 under the crash: flat sea, not a ridge). Phase `route`, leg 4 of a replanned route, after an AA-6 hit (damage bits 0x86, throttle cap 80 %).
- **What happened:** a terrain-escape turn (3 deg/s, bank -20) at 112-149 ft, 40-50 % throttle, 177-224 kt. From 1405.4 s (148 ft, vs +3, pitch +6.9) the vs went
  -16, -26, -35, -47, -73 ft/s and the pitch +6.9 -> +1.9 -> -4.9 while the speed rose 177 -> 199 kt: a dive, into the sea at 1409 s. The altitude hold sent three
  "UP!" taps (0.6 s each, >= 0.8 s apart; a tap blocks the loop, so ~1.4-1.8 s between them) and the pitch still fell. TerrainEscape had stopped at 80 ft
  (`alt > 100` gate in the arbiter), so nothing else was flying the plane.
- **The same flight had two near misses first:** t=1305 s, 28 ft (306 ft at 1280 s, right after the AA-6 hit and a missile evasion; caught by UP! + thr+), and
  1361-1370 s, 277 -> 43 ft at -17 .. -29 ft/s after a fighter evasion that asked for 250 ft. Three sags to under 50 ft in 100 s: the altitude hold cannot
  hold this (damaged) plane through evasions, so the crash was not a one-off. `fly --replay --dry-run` of the memlog with the guard fires 4 times (132 ft / -41,
  133 ft / -25, 157 ft / -24, and 41 ft / -46 at the end; the memlog's ~1-2 s snapshots are too coarse to show the earlier 1406.6 s trigger).
- **Not established:** why the pitch fell in spite of the taps (missile damage to the controls, the escape's bank at low speed, or the taps' size); the leg's hold
  altitude (the replanned route was not saved, only the original `route.json`).
- **Fix (pilot/loops.py `SinkGuard`, `Loops.guard`):** in phase route (and attack / strafe unless the phase flies by vs / pitch itself) it takes over when
  `vs < -8 ft/s, alt < 400 ft and alt/-vs < 7 s`, or `alt < 50 ft and vs < -4`: heading hold, altitude hold, speed hold and the sensitivity fix all stand
  down, the roll key is released, and it taps NOSE_UP toward one goal pitch (trim + 10 ft/s / (0.026 x kt), trim = pitch - vs/gain, capped 14 deg, 9 deg
  below 140 kt). It never runs in takeoff, landing, landed or hand-over, so the landing sequence is untouched. TerrainEscape now runs down to 30 ft
  (`arbiter.ESCAPE_MIN_ALT`).
- **Keyboard sensitivity as a booster:** when one level-1 tap (<= 0.6 s, ~+3.4 deg) cannot reach the goal the guard presses Ins once (level 2: the same tap
  moves the nose further; eject.py measured pitch gain 17 vs 6 deg/s per s at level 2 vs the level-1 guess, live 2026-10-29, so the guard assumes 2.5x and learns
  from each tap, clamped 0.5x-2x). Level 3 is never used (it crashed a flight 2026-10-14): a reading of 3 gets no pitch taps, only Ins round to 1. After the
  recovery the guard presses Ins back to 1 (2 -> 3 -> 1; the pitch stays put meanwhile), then hands back. While the sensitivity is not 1 the arbiter's phases
  wait (existing rule), so an attack can stall for the ~3 s of the recovery.
- **Tests:** `tests/unit/pilot/test_sink_guard.py` flies the 1406.6 s and 1407.9 s states in a crude closed loop (pitch = position control, vs lags 1.5 s,
  Ins cycles the level): without the guard the 80-100 ft / -35 ft/s case hits the sea; with it the 124 ft / -21 ft/s case bottoms at ~90 ft and the sensitivity
  ends at 1. The level-2 gain in that model is the assumption above, so these show the logic, not live margins. The loop digests for the replays that really sank
  (1792609731 at 170 ft / -27 ft/s; 1792715432 at 83 ft / -13 ft/s at 133 kt) were re-recorded; every other digest is unchanged.
- **Untested / known gaps:** live: the level-2 tap size, whether Ins is reliable at that moment, the trigger thresholds against real attack runs and
  against the fighter evasion's deliberate descents. The altitude is MSL: over high ground the guard fires later than it should (TerrainEscape is what avoids
  mountains). No roll levelling and no extra throttle in the recovery. `tests/unit/memory/test_mission_gen.py[northcape]` fails with or without this change.

## Carriers: takeoff, landing and the arrestor wire (2026-11-03; code written, NOT flown)

How established: EGAME disassembly (`research/analysis/egame_re/egame_all.asm` 0x4144-0x42e4 and 0x2a49), the logged USS Kennedy takeoff (nav 1792034377: alt 128, 0 kt, brakes on at the
start, 173 kt / 155 ft five seconds after release), the user's account of the carrier start. Difficulty: nothing here depends on it except the Realistic/Easy box and sink numbers above.
- **Deck altitude reads 128 ft** (ds:94EC / ds:46E0 == 0x80), not 0. Every height in Takeoff and Landing is now `alt_ft - 128` on a carrier (`rules.flight.CARRIER_DECK_FT`, `on_carrier_deck`).
- **Start:** the plane stands on the deck with the **brakes on**. User-given order (the catapult): throttle 100, flaps down, THEN brakes off. `Takeoff(carrier=True)` does exactly that, waiting for the
  throttle to read 100 (8 s cap). Same N/S orientation as an airstrip; heading +5.6 deg on a carrier (see above).
- **The arrestor wire exists** (EGAME 0x41a2, in the per-frame ground-level code): it fires when the altitude is exactly the deck (46E0 == 0x80), kt > 80, the plane is **16-20 units short of the carrier
  record in the takeoff direction** (`dir * (planeY - baseY)` in 16..20 with dir = +1 for PG/CE (y grows southward, heading 0), -1 for LB/NC) and the heading is within 45 deg of the takeoff direction
  (so landing the way you took off). The effect (0x2a49): **velocity ds:7F94 and ds:46F2 are set to 0 at once** - an instant stop - and the sound/message 0x16 plays. Wire geometry in
  `rules.flight.carrier_wire_catches`.
- **Not known:** the window is only 4-5 units (~75 m) wide while a frame moves the plane ~14 units at 135 kt if one frame is the "3.2 game s" step, so the wire may be missed by the frame stepping. The autopilot
  therefore does not depend on it: the brakes must stop the plane inside the box (box W 8, L 30 units: 0.94 km long; rollout from 135 kt is ~0.6-0.7 km to 50 kt), and a plane still above 50 kt off the end crashes (code 1).
- **Planner:** a carrier landing (`plan.json` landing = `{x, y, label, carrier: true}`; `f19.planner.new_plan` writes it when the landing record's flags & 0x200 - the old CLI passed the unnamed record's
  empty place name and failed with "unknown airbase") puts the approach on the takeoff-direction side (CE/PG fix south, LB/NC fix north) so the wire can catch; if that approach cannot be routed it
  falls back to the other side with a report note. Route points of the takeoff and landing carry `carrier: true` (route.json, `RoutePoint.carrier`); the pilot reads them. Severomorsk (NC, USS Kennedy 52 km
  from the north edge) cannot route the north fix (32 km straight-in + the turn) and plans the south approach: **there the wire cannot catch.**
- **Landing numbers (`Landing.CARRIER`, guesses):** aim 17 units short of the record (13 units = 0.2 km past the box start, at the wire window), 130 kt, go-around when 14 units past the aim and still above
  20 ft, 6 units off the centreline below 80 ft, predicted-short margin 0.08 km. The sink limit on a carrier is double (256) so a firm touchdown survives; the box is the problem, not the sink.
- **Untested:** all of it in the air - the takeoff order, whether the brakes flag reads set at the start, whether 0.2 km past the start leaves room to stop, whether the wire catches at all, Easy/Realistic differences.
- **First live carrier takeoff (2026-11-03, NC, USS Kennedy, `fly --auto`, nav 1793720127, memlog 1793720142; Veteran not recorded): worked.** Setup, roll and rotate ran in the order
  power -> flaps -> brakes off; 0 -> 131 kt in ~5.5 s, off the deck at ~173 kt, `takeoff done` at game t 33 s. The brake flag did read set at the start. Overshoot: the climb peaked at 927 ft / 315 kt against the
  700 ft hold (about +230 ft, recovering by ~55 s). The run was stopped on purpose after the climb-out; the landing is still unflown.
- **First live carrier landing (2026-11-03, NC, USS Kennedy, Veteran not recorded; user lined the plane up 24 km out at 530 ft, then `fly --auto --land-now`, route.json of the plan): landed and stopped on the deck.**
  Touchdown at y 3327 (the record is 3328; aim was 3342), 113 kt, alt 128 = the deck; brakes stopped it in ~0.3 km at y 3307 (box end 3298), `box 1`, `landing stopped`. Centreline held within a few units from 20 km.
  The plane was still ~25 ft up at the wire window (y 3344-3348), so **the wire was not tested**. Earlier tries: (1) `--land-now` from 24 km but 12-17 km off the axis never lined up (aborted before the gear);
  (2) aim 17 units / 130 kt: on the glide line to ~10 ft, then `short` (level + 15 kt) floated it 0.25 km past the aim -> go-around at 33 ft. Settings now: aim 14 units short, 120 kt target (flew 131-133 at 30 ft), carrier `short` = sink 5 ft/s
  and +5 kt instead of level and +15 kt. One landing only; the `short` rule still fired once (279 ft). Rollout margin is thin (9 units of 60 left); a faster or longer touchdown would have gone off the end above 50 kt.

- **Carrier landing crash 2026-11-03 (NC, Severomorsk, Veteran; nav 1793725971 / memlog 1793725986; route plan nc_severomorsk_1103_1127):** full autopilot flight
  (no manual line-up), fixes written, NOT re-flown. Established from the nav CSV and the last memlog snapshots.
  * Cause of the crash: the plane arrived **41 ft above the deck at the aim point at 136 kt** (target 120) and floated; at 0.31 km past the aim (28 ft) the go-around
    fired, and the go-around **retracted the gear at once** (`want_toggle(GEAR_TOGGLE, True)` with no height or climb test). The plane was still sinking
    (4-5 ft/s), touched the deck 2 s later with the gear up: ds:684C bit 0x01 set (flags 0x2002 -> 0x2003), i.e. crash code 5 (gear up, `m > 0`). Same defect on
    any field; it just had not met a go-around this low.
  * Why it was high and fast: `THR_FLOOR` (40 %) raises the throttle to the floor whatever the speed (loops.py `thr_floor`), and below 160 kt it applied all the
    way down. 40 % holds ~136 kt here, so the 120 kt `FINAL_KT` was never reached (121 kt at 3.4 km, 136 kt at the aim point) and the fast plane could not sink onto
    the line (30 ft over it at the aim point). Entry was also messy (195 kt at 22 km, down to 101 kt at 8.5 km, close to the flaps-down stall of 90).
  * Fixes: go-around raises the gear only above `GA_GEAR_ALT` (100 ft) and climbing (`hist_vs > 0`); the carrier uses `THR_FLOOR = 25`.
  * Untested: whether 25 % holds 120 kt without the sink running away (watch: speed under 110 kt, sink above 10 ft/s), and a gear-down go-around on the deck
    (should be a bolter: 135 kt, max power, ~0.4 km of deck left). Not addressed: the slow 101 kt dip at 8.5 km on entry.

## Go-around: circuit and a new approach (2026-11-07)

Live, Veteran, Rhein-Main (nav 1794021190, the first mission-loop flight): the landing went around at 79 ft, 19 units off the
centreline, 158 kt, and at 405 ft the Landing phase reported done, so the arbiter switched to `handover` and released the plane.
That was by design for a human; the loop flies unattended. `Landing` now flies a circuit above GA_DONE_FT (400): flaps up, gear up,
500 ft, approach speed, to a turn point 12 km out on the approach side of the centreline (the approach fix, 20 km, costs too much
fuel to go back to), then a fresh approach with the short / idle latches cleared; after MAX_GO_AROUNDS (3) it hands back as before.
Tested on synthetic states only. **Not flown**: the turn back at 500 ft, the intercept from the turn point (35 deg cap from >4 km),
fuel for a circuit, carriers.

## Go-around crash, pilot KIA (2026-11-07, loop run 1107_134356; CE, Veteran, Gutersloh; nav 1794077084, memlog 1794077098)

Live, hands off (the mission loop): both photos taken, then the landing went around at 65 ft (-21 units off the centreline, 147 kt)
and flew into the ground 18 s later at 449 kt, full power, the whole time in the `go-around` state (it never reached GA_DONE_FT,
so the circuit added that day played no part). From the nav csv:
- The go-around's `vs_max 10` made the altitude hold press nose **down** at 60 ft (vs +18) and 107 ft (vs +18) while the speed ran
  from 150 to 300 kt; the climb stalled at 118-138 ft.
- The centreline law was still steering (want 174, heading 183: a 9 deg turn and the bank with it) at under 150 ft.
- From 138 ft it sank at up to -37 ft/s; the only response was two single `up` taps (3029.9 s, 3033.0 s). SinkGuard, which pulled the
  same flight up from 104 ft en route (t 2576), does not run in the landing phase. No eject (GA_EJECT needs alt <= EJECT_ALT and the sink).
- Result: crash, END, pilot status 2 (KIA). The loop's END driver handled the crash path (enter, enter, `down` on Review Mission,
  enter, enter -> roster in 5 keys) and stopped on the KIA check.
Fix written the same day (NOT flown): below GA_SAFE_FT 300 the go-around flies by pitch (`pitch_ctl`, vs_target +20 ft/s, pitch never
under +6 deg), wings level on its own heading, the final's glide settings dropped (the old go-around tick still carried alt_cap 56 ft and
vs_target -18 with pitch_ctl), and `Command.sink_guard` lets SinkGuard take the stick in the go-around and the circuit. The SinkGuard model
(tests/unit/pilot/test_sink_guard.py) recovers this crash's worst point (109 ft, -24 ft/s, ~400 kt). The pilot record was set back to
Active in ROSTER.FIL and START's memory at the user's request (backup in F19_DATA/saves).

## Go-around fix, first live flight: the guard held the stick with the throttle at 40 %, pilot KIA again (2026-11-07, loop run 1107_160417; CE, Veteran, Gutersloh; nav 1794085540)

Live, hands off, with the climb-out fix above:
- **Go-around 1, 20 km out** (75 ft, -10 units, 170 kt, near the approach fix: the plane had sunk to 75 ft that far out; why is not checked):
  SinkGuard took it at once (vs -24 ft/s, 3.1 s to the ground) and cleared at 74 ft climbing 25 ft/s; the climb-out passed 400 ft and the
  circuit started. The 12 km turn point lay AHEAD of the plane (the circuit assumes a go-around past the runway), reached in 8 s.
- **Go-around 2, short final** (78 ft, +18 units, 148 kt, after two "short" latches): the guard cleared once, then took the stick again at
  3089 s (68 ft, -14 ft/s) and **never let go**: while it recovers, the speed hold is off, so the throttle stayed at the final's 40 % floor.
  At 105-114 kt and 40 % the plane could only hold 30-60 ft in a slow sink, never the guard's exit (+4 ft/s at 60 ft). It flew away
  straight for ~170 s and hit the ground 21 km past the runway at 16 ft MSL. Pilot KIA (status 2).
- Fix needed: the guard (and the go-around) must command full power while recovering; the go-around should keep THROTTLE_MAX every tick, not
  only on entry; and the guard needs an exit or a power rule for a slow, level, low state.

- **2026-11-07, fix for the run 3 crash (offline-tested only).** `Loops.full_power` taps Shift+= while the throttle reads under 95 %,
  at most every 2 s, in the landing phase only, whenever the sink guard is recovering and on every tick of a landing go-around (the go-around now sets
  `Command.throttle_max`; the speed hold stands aside while it does). In the landing phase `SinkGuard` also hands back after `STUCK_S` = 8 s of recovery once
  the sink has stopped (vs >= 0), even below `EXIT_ALT`, and re-arms straight away if the plane sinks again. Tests:
  `tests/unit/pilot/test_sink_guard.py` (full power while recovering, stuck exit, go-around power without the guard). Route / attack recoveries are unchanged (their replay digests are identical). Untested live.

- **2026-11-07 loop run 4 (CE, Veteran, `f19.cli.loop --missions 2 --no-sa14 --from-roster`): two missions flown and landed hands off.**
  Both flights of the Cottbus/Mittenwalde photo mission landed at Gutersloh with no go-around (the "short" power + level correction at ~300 ft
  was enough), so the go-around power fix above is still **untested live**. **Answers the 2026-11-02 open question:** after a *landing* the game
  does NOT go to END.EXE on its own - it waits for a key on the landed screen. `fly` lingered the full 180 s both times (the game looked frozen
  to the user), then the loop's `space` x2 left the landed screen and END ran (8 keys to the roster each time). Fix to make: after a landing
  `--exit-on-done` should exit at once (an eject still lingers: the game moves on by itself there).

- **2026-11-08 loop crash, long float off the runway end (CE, Veteran, Gutersloh southbound; nav 1794159545, memlog 1794159560;
  established from the nav CSV against the box rule above).** Both photos done, 907 km mission. At 4758 s the `short` rule fired
  (223 ft, 146 kt, sink 15) and levelled the plane: it then held 80 ft over the box start (y 19054, 4775 s) at 145 kt (FINAL_KT 135 +
  SHORT_THR_KT 15), crossed the aim point (y 19116) at ~45 ft and the base record (19136) at 37 ft, sinking only 4-6 ft/s, and touched
  down at y 19195 - 5 units before the box end (19200) - at 132 kt, then left the box above 50 kt: crash code 1, pilot KIA.
  No go-around: the "past the aim" gate is GA_PAST_UNITS 80 = the box end itself, and needs alt > 20 ft; the plane was below 20 ft
  by then. Gaps: (1) nothing ends the `short` level-off once the plane is over the box; (2) no long-landing gate - touching down with
  less than the rollout left (~0.6-0.8 km from 130-145 kt) should be a go-around while there is still height. Not fixed yet.

## Human landings, recorded 2026-11-08 (Leck northbound, 26 km save, 694 ft / 279 kt; landing mode not recorded)

Five landings flown by hand, recorded read-only at 10 Hz (`research/scripts/record_landing.py`, data in `F19_DATA/dumps/landing_human/`). All five
stopped in the box. Touchdown 0.48-0.80 km before the base record (0.2-0.5 km into the box, which starts 1.0 km before it), 81-101 kt, `ds:9E90` sink
20-35 per step (Realistic limit 64: **no flare**), airbrake in the last 50-120 ft, idle at 60-80 ft, rollout 0.14-0.48 km, centreline within 3 units.
Final: flaps down from the start, ~300 ft level at 40 % from ~16 km, gear at 150-160 kt (d 4-8 km), 140-160 kt on final, then a drop of ~200 ft/km from d ~2 km.
The autopilot's good landings touch down at 116-122 kt. Analysis, the two latest crashes and the redesign proposal: `docs/design/landing_redesign.md`.
Crashes 2026-11-08: 15:49 (nav 1794166567) dove from 261 ft at hand-over, 19 km short, speed target 170 with flaps up and no vertical plan; 13:58 (nav 1794159545) see above.

CORRECTION 2026-11-08 (sink law): the 2026-11-01 note that `3.375 kt sin(pitch - AoA)` gives more sink per degree than seen is resolved: the recorded
`ds:9E90` equals **1.69 x kt x sin(pitch - AoA)** (rms 0.35 over 4,500 samples from five human landings, `docs/design/landing_redesign.md` section 5), so the
touchdown limit `m * sink > 128` allows kt*sin(pitch - AoA) up to 38 (Realistic) / 76 (Easy), not 19 / 38. Human touchdowns used 20-35 ft per step, about half the Realistic limit.
Also: the pilot ran accelerated time until ~7 km out in those recordings; per-real-second rates measured there are not normal-speed rates.
Crash replays 2026-11-08 (`docs/design/landing_redesign.md` section 6): the 15:49 dive is a pitch deficit (level flight needs pitch = AoA, 3.7 deg at 253 kt to 7.0 deg at 181 kt flaps up; flown 1.6-3.2),
the 13:58 float is 40 % power left on (equilibrium 145 kt gear + flaps down). Both reproduce in `research/landing_sim.py`.

## Roll-tap response (2026-11-09, live probe `research/scripts/probe_roll_taps.py`, Veteran, sensitivity 1, ~215 -> 177 kt, flaps up)
Roll is a POSITION control like pitch, not a rate: one short tap steps the bank and it stays. Nine taps of 0.1-0.15 s at ~6 game frames per wall second:
a tap that lasts one frame moves the bank **~0.85 deg** (left 0.1 s: -0.93 -> -1.77; right 0.15 s: -1.76 -> -0.91; right 0.1 s: -0.64 -> +0.60), and a
0.1 s tap can be missed entirely (first tap: no change; the frame is ~0.17 s). One 0.15 s tap gave 3.4 deg once (two frames?). Once banked a few deg the bank crept
further the same way (~+0.15 deg/s) while the pilot slowed 200 -> 177 kt, so holding level needs a small tap every ~3 s. The existing heading hold's 1.0-2.5 s
holds are 6-15 frames each. Not yet tested: holds of 0.2-0.8 s (the probe stopped after 3 of its 16 taps: its re-level feedback was too weak for the creep),
landing speed with flaps down, other sensitivity levels, Elite. Raw data: `<F19_DATA>/dumps/probe_roll/1109_202616.jsonl`.

### Lateral flown with bank taps (2026-11-09, live, Leck northbound final, Veteran; human flew pitch and speed)
`research/scripts/fly_lateral.py` (Landing's centreline law -> turn-rate command -> bank command -> one frame-synced tap whenever the bank is 0.9 deg off) took the plane from -19.7 units
at 25 km to -1.8 by 12 km and held -1.5 to the aim point: roll sd 0.3-0.5 deg and heading 0.2-0.6 deg over the last 8 km, 70 taps in 147 s. Measured turn rate per degree of bank 0.065
deg/s at 200 kt (0.08 assumed). Now in the pilot: `Command.bank_taps` + `HeadingHold._bank_step` (key down for one tick, tap gap 0.5 s, bank command limit 10 deg, rate cap 1.0 deg/s beyond 6 km and
0.5 inside), set by Landing on the approach/drop states. The circuit and go-around still use the old rate loop (the circuit's 4 deg/s turn needs a bank this gain model puts above any limit). NOT flown yet
through the pilot's own tick (~0.16 s, so a tap may span two frames) or at landing speed with flaps down.

## A held roll key cancels a pitch tap; the final's keyboard market (2026-11-11)

Established from the landing key log (`<id>.keys.txt`, added 2026-11-10) of loop run 1110_134746 (nav 1794336570), Veteran, Leck final: of the nose-up taps
of 0.3 s or more, 11 sent with no roll key down raised the pitch by +2.29 deg on average (next tick), 14 sent with a roll key down by -0.20 deg. The bank
taps held a roll key almost continuously: the pilot tick is ~0.6 s, longer than the 0.5 s tap gap, so the key was released and pressed again in the same
tick. Both 2026-11-09/10 final-approach crashes show 14 deg of nose-up commanded with the pitch stuck at 0-3 deg. (Not checked: why the pre-bank-tap rate
loop, which also held roll keys, did not show this; other speeds, flaps-up, Elite.)

Fix (pilot/market.py, Landing approach/drop): a pitch tap and a roll key never mix (`Command.roll_lock`: held roll keys released before the pitch tap, none
pressed that tick); the bank tap is never pressed in the tick it was released. Pitch and roll bid `need x (0.05 + 1/time_to_their_cliff)` (ground for
pitch; lateral go-around gate or a bank over 16 deg for roll); a go-around bids only for an imminent crash (sink over 15 ft/s, under 2.5 s, 15-200 ft).
Throttle presses are scancodes and not in the market. UNTESTED live.

## Manual landing at a higher keyboard sensitivity; final check before the release (2026-11-11)

Source: the user flew a Leck approach by hand (start 22.5 km out, heading 325, 255 kt, 645 ft, ~107 units off the centreline, Veteran) at a keyboard
sensitivity above 1, while `fly --no-keys` recorded it (nav 1794448559, read-only). Observed in that log: the offset was closed and the plane was on the
centreline (heading ~0) by ~11 km out, with banks of about 16-22 deg; it touched down at ~155 kt, nose not up, and stopped in ~9 s with the brakes.
The user's reading: sensitivity DOES matter for the intercept (the pilot, at sensitivity 1 with a 10 deg bank limit and a 0.5-1.0 deg/s rate cap, overshot the
same geometry to +30 units and crashed, nav 1794447685); a nose-up flare matters less in this game than in real life; the brake applied while still airborne
limits the speed (user's observation, NOT verified by us). Not yet built: sensitivity switching in the pilot (pitch gain changes with it too, Ins takes a tick to
show, level 3 has crashed a flight), the brake as a speed bleed, a landing without the nose-up.

Built: `Landing.CHECK_*` - once, as the release becomes allowed (alt <= 110 ft), the approach is checked for the centreline offset (> 6 units), the offset projected
to the aim point from the heading (> 10 units), the speed (> 150 kt), gear up, or past the aim point; any of them -> go-around now (full power, climb), while there is
height. The old gate at 4 km looked at the position only (a plane 6 units off with 15 deg of heading passed it), and the 80 ft check only ran in the approach state,
so a release 30 units off was committed (the drop state allows no go-around).
