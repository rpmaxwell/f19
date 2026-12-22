# Landing: keyboard sensitivity for the intercept (design, 2026-11-11)

Status: DESIGN ONLY, nothing built. Difficulty: everything below was seen on Veteran at Leck.

## Why

Nav 1794447685 (pilot, sensitivity 1): started ~107 units off the centreline, crossed it ~5 km out heading 18 deg, overshot to +30 units, crashed. The user flew the same
geometry by hand at a higher sensitivity (recorded read-only, nav 1794448559): on the centreline by ~11 km out with banks of 16-22 deg, landed fine. The pilot's limits at
sensitivity 1 are its own: `BANK_LIM` 10 deg, turn-rate cap 0.5-1.0 deg/s, 1 frame of key = ~0.85 deg of bank. Taking out 18 deg of heading in ~12 s needs ~1.5 deg/s = ~25 deg of
bank at 150 kt (`bank = rate x 12.5 x 200 / kt`). Sensitivity is how the plane gets to that bank quickly and in few taps; the limit table is how much of it we allow.

## What we know (and from where)

- Ins cycles the level 1 -> 2 -> 3 -> 1. Level 3 crashed a flight (2026-10-14); never use it. The level is a byte in memory (`state.sensitivity`, memory-map: u8 = level - 1).
- Level 2 pitch gain ~2.5-2.8x level 1 (eject.py: 17 vs 6 deg/s per s held; SinkGuard assumes 2.5x and learns from each tap, clamped 0.5-2x). Roll at level 2 is ~4x per held key
  (loops.py docstring); eject.py measured roll ~32 at level 2 against 25 (what that baseline is: unchecked).
- Stick position persists across a sensitivity change (SinkGuard: "the pitch stays put while Ins goes round").
- `SensitivityFix` forces the level back to 1 whenever it is not 1 (press Ins every 1.5 s, releasing the roll key); `Loops` runs no heading/altitude loop while `sens_ok` is false; the
  arbiter's phases wait while it is not 1.

## Unknown, to MEASURE before building (a live probe, user flies the other axis, as `research/scripts/probe_roll_taps.py`)

1. Roll step per frame and bank creep at level 2, flaps and gear down, ~150 kt (level 1: 0.85 deg/frame, ~+0.15 deg/s creep).
2. Pitch step per tap at level 2 in the landing configuration (level 1: +2.3 deg per 0.5 s tap, one run at 135-150 kt).
3. Latency: frames from the Ins key to the memory byte changing, and whether a tap sent in that window uses the old or the new level (the user's worry).
4. The 2 -> 3 -> 1 return: how long the transient at level 3 lasts and whether held stick keys do anything at 3 (they must all be up).

## Design

**Principle: pass the angle actually needed; pick the level that can deliver it; never fly a stick key while the level is in transition.**

1. **Needed bank, then a limit table.** `market.bank_cmd` stops clamping at 10 deg; it returns the needed bank. A separate limit (`bank_limit(alt, kt, flaps)`, landing only: e.g. 25 deg above
   300 ft, 15 deg 150-300 ft, 10 deg below 150 ft, 5 deg below 60 ft; stall margin at flaps-down speeds checked against `landing_profile`) caps it. Friendly territory: no radar term. The route's
   limits (radar exposure) are not used on the final.
2. **Level policy (hybrid).** Level 2 only for the intercept, level 1 for the last stretch:
   - want level 2 when the needed bank > what level 1 can reach in time (> ~8 deg) AND ALT >= 150 ft AND to_aim >= 8 km (plenty of time for the transitions);
   - want level 1 once aligned (|xt| < 8 units, heading error < 3 deg) or to_aim < 8 km, whichever comes first. Level 1 is where the pitch, bank and sink-guard numbers are known and where
     the fine centreline hold needs the small 0.85 deg step. If it is still not aligned at 8 km: the existing gates decide (circuit / go-around), unchanged.
3. **Landing asks, loops execute: `Command.sens_want`** (1 or 2; default None = 1, as today). `SensitivityFix` targets the commanded level instead of always 1; `sens_ok` becomes
   `sens == sens_want`. The phase never taps Ins itself (Controls is the only key sender; the loops own Ins today).
4. **Transition state machine in the loops** (one owner, `SensChange`): `hold -> press (all stick keys up first, no pitch or roll key this tick) -> wait (read the byte; at most N frames) ->
   confirm | retry (Ins gap 0.6 s, at most 3 presses) | give up`. 1 -> 2 is one press; 2 -> 1 is two presses through level 3, with every stick key up and the sink guard / go-around still
   owning the keyboard if it fires. A reading of 3 sends only Ins. Give up = stay at whatever level reads 1 or 2 and fly with that level's gains; a stuck 3 -> hands off the stick, Ins only, then
   the existing go-around rules.
5. **Gains per level, one table** (`market.GAINS = {1: ..., 2: ...}`: bank step per frame, bank deadband = ~1.3 x the step, pitch deg per second of key). Roll deadband and tap size scale with the
   level so the bank law does not dither at the coarser step; the pitch tap length is err / gain(level), so a level-2 tap is 0.3-0.4x as long. Pitch learns its gain online like SinkGuard.
6. **The market** keeps its rule (pitch tap and roll key never share a tick). New: a level change is a bid by a third bidder, `sens`, that only bids when the policy wants a different level, and
   it wins the tick only if nothing is urgent (pitch ground-time > 8 s, bank under the abort limit); it excludes stick keys for its ticks. Go-around outbids it, as before.
7. **Go-around and sink guard stay at level 1 rules** (they already raise to 2 themselves for a pull-up and restore); the final does not hold level 2 into them: any go-around or `to_aim < 8 km`
   asks for level 1.

## Failure handling

- Ins not confirmed after 3 presses: fly the intercept with level-1 limits (10 deg, as today) and let the final check decide at 110 ft.
- Level 3 seen: no stick keys, Ins only; if not out of 3 by 4 presses, go-around request and hands off the stick.
- A go-around or sink guard fires during a transition: the transition stops where it is; the guard has the keyboard (it already handles any level, including 3).

## Tests and rollout

1. Probe (live, user flies the other axis): items 1-4 above. Write the numbers into `docs/game/landing-takeoff.md`.
2. Offline: unit tests for `SensChange` (press/confirm/retry/3-seen/give up), the level policy (the 325 deg / 107 units case wants 2 until aligned, 1 by 8 km), the gains table; a closed-loop
   model of the intercept at both levels (the crash track as a scenario: level 1 overshoots, level 2 does not). Replay-check the existing digests (landing commands gain `sens_want`).
3. Live ladder: the 325 deg / 107 units start (landing-only run) -> the same from 233 kt / 935 ft -> a full mission handover (245 kt) -> the loop. Elite is untested throughout.

## Build order

(a) probe + measurements; (b) `bank_cmd` unclamped + limit table + gains table (level 1 only: behaviour identical except the limit); (c) `Command.sens_want`, `SensitivityFix` target,
`SensChange`, policy; (d) tests; (e) live ladder.
