# Kill whatever identifies us (draft 2026-11-04, nothing built)

Goal: when an enemy aircraft gets a **visual ID** on the player, or a radar site gets a **radar ID**, destroy it, so the ID penalty is
given back, and shoot **nothing else**. Everything below is from one hand-flown flight plus the decoded rules; it is written for
**Cold War (ROE 0), Veteran (opp 2), CE**. Elite and the other ROE levels are not covered: the fighters, the penalties and the
kill points all differ (see CLAUDE.md "Difficulty matters").

## 1. Why, and what it is worth

- An ID is a score event: **visual ID (event 6) -20, radar ID (event 7) -10** in Cold War (`scoring-awards.md`; Limited -12 / -6, Conventional 0).
  The rating is then multiplied by roughly 3.5x (theater x opponents x landing x fuel), so 20 base points are worth ~70 rating points per plane.
- The game takes the penalty back when the identifier is shot down: the kill routine at EGAME 0x76b5 does `V--` (ds:966E) when the plane
  has flag 0x800, and a radar site's destruction does `R--` (0x77f1). The user observed the points come back in the 2026-11-04 debrief.
  **What END actually does with this is not decoded** (section 4, item 1).
- A kill of anything else is not free: the debrief said "In violation of your Rules Of Engagement, **2 unauthorized military targets** were destroyed", and
  Cold War pays 0 for a kill. So the rule is **kill the identifier, never an innocent**.
- Avoiding the ID in the first place is still cheaper: this is the second line (`FighterWatch` evasion is the first). Today the only
  mechanism that deals with an ID that has already happened is to run.

## 2. What we know

### The ID itself (EGAME, `aircraft.md`, `memory-map.md` "Visual ID")
- Each fighter does a sighting check about every 32 game s: seen when return + EMV > 100 (its own radar). Alert on us rises **+64 per seen pulse at Veteran**, falls 32 per unseen.
- Alert **> 0xC0** sets slot flag **0x4000** (network alert: it hunts us, other fighters scramble). Then, if it is not yet ID'd and the range is under the visual limit
  (8 >> night, in the game's distance unit), flag **0x800** is set, `V++` (ds:966E), HUD "Visual ID - <type>", event 6 (target = aircraft type).
- Radar ID: site alert >= 0xFA, flag 0x1000 on its record, `R++` (ds:9672), event 7 (target = the site's record).

### The 2026-11-04 flight (mission 52, hand-flown; `~/f19-data/dumps/airair/1104_201050/watch.jsonl`, one row per second, all 20 sim-object slots)
Slot flags and alert come straight from the sim-object table (`+0x16`, `+0x20`), so the state is readable every tick.

| episode | plane | alert history (clock: alert @ range) | flags at ID | ID -> kill | at the kill |
|---|---|---|---|---|---|
| 1 | Su-27 (slot 7) | 102: 64 @ 16.9 km, 109: 128 @ 13.2, 125: 192 @ 3.6, **141: 255 @ 3.0 km** | `0x490b` (0x4000 + 0x800) | 83 clock ticks (~166 game s) | 1.9 km, flags `0x4923`, event target `0x84` |
| 2 | MiG-31 (slot 5) | 1137: 64 @ 7.1, 1153: 128 @ 3.7, 1156: 192 @ 3.4, **1171: 255 @ 1.2 km** | `0x488b` | 273 ticks | 3.4 km, flags `0x48a3`, event target `0x83` |

- Both IDs came **after** the plane was already within ~4 km and hunting: from the first alert to the ID took 16-40 ticks (30-80 game s). The window between "network alert" and "visual ID" is short.
- The two **unauthorized** kills were the MiG-23 (slot 1, killed at 6.7 km, flags `0x33`, alert 32) and a second Su-27 (slot 2, killed at 3.1 km, flags `0xa3`, alert 0).
  **Neither had flag 0x4000 or 0x800.** The two authorized kills had both. The data cannot say which of the two flags the game goes by.
- An IL-76 (slot 4) reached alert 255 (flags `0x40cb`, 55-60 km) with no visual ID. A network alert does not need a visual ID.
- Weapon: the AIM-120 killed the Tu-95 from 11.5 km (launch) and 5.1 km in the earlier run; the other kills were at 1.4-3.4 km. The weapons used for the four fighter kills were not analysed.

### Kill mechanics that apply (`weapons.md`, 2026-11-04 sections)
- A gun bullet inside the hit radius kills any sim-object with flag 0x2 set, **ID'd or not**: no hit points, no check of who is who. A missile kills what it is locked to.
- The kill event is type 3, target byte = aircraft type, **+0x80 when the plane has flag 0x4000**.
- The track camera (F2 air-to-air, B) picks the nearest candidate in a 45 deg cone; which plane is locked is not ours to choose directly.
- `rules/engagement.py` already has the gun's reach and ROE helpers; `phases/gun_attack.py` flies a gun pass on a ground radar; air gunnery was flown with +-40 to 63 deg bank at 220-320 kt.

## 3. What the autopilot would do

1. **Detect** each tick, from `state.aircraft` (already read: flags, alert): a plane is an *identifier* when its flags show the ID (0x800) and it is not yet destroyed (0x20).
   Candidate earlier trigger: 0x4000 (it is already hunting us). Which one to use depends on question 2 below.
2. **Decide**: engage only if fuel, ammunition and route allow, the plane is within weapon reach, and **no other aircraft that is not an identifier lies near the line of fire** (a bullet or missile that kills a bystander is an unauthorized kill).
3. **Engage** with a new `AirIntercept`/`KillIdentifier` phase, shared with the Tu-95 intercept plan: pursue the live slot position, select the weapon (guns inside ~2-3 km, AIM-9 / AIM-120 outside it), get the lock on the *right* plane, fire, confirm by flag 0x20 and the type-3 event.
4. **Arbitrate**: this sits between `FighterWatch` (evade, priority 40) and the route; running from a hunting fighter and shooting it are opposite orders, so the arbiter needs a rule for when an ID'd plane overrides evasion (it cannot be outrun: fighters fly ~2x our speed).
5. **Resume the route** after the kill or after giving up (a time or ammunition budget).
6. **Radar IDs** are a separate, easier case: the site cannot hunt us; the existing `planner/kill_options.py` already prices a gun pass or Maverick, and killing it must keep the extra route time and exposure below the 10 base points (~35 rating points) it returns.

## 4. What we still have to figure out

Ordered by what blocks what.

1. **How END scores the give-back and the penalty.** Decode END.EXE (`research/analysis/end_re/`) for: the exact amount returned for a kill of an ID'd plane (the V-- in EGAME only changes a counter; the rating is computed in END from the event list and the 0x80 bit of the kill's target byte), the penalty for an unauthorized kill (`ds:4222` -10 / -4 / +1 by ROE is the candidate, applied to targets *without* 0x80?), and reconcile the 801 rating of the 2026-11-04 flight exactly (needs the final event list, landing type and fuel estimate of that flight). Without this we cannot say whether killing is worth the time, or how bad a stray kill is.
2. **What makes a kill "authorized".** Candidates: flag 0x4000 (network alert, = event target 0x80), flag 0x800 (visual ID), or "hostile act" (it fired at us). One flight cannot separate them. Test: kill a plane that has 0x4000 but no 0x800 (the IL-76 case, or any fighter alerted by a radar site) and read the debrief; and kill one that has neither, to measure the penalty size. Also check ground targets: whether killing a radar that has **not** ID'd us (the earlier gun flight killed one) is "unauthorized" in Cold War.
3. **Does the give-back depend on kill order or on being airborne?** In episode 2 the kill came 273 ticks after the ID. Does a kill of an ID'd plane *after we landed* matter (no), and does the +20 apply only while its 0x800 is still set? The plane's flags kept 0x800 until death in both episodes.
4. **Detection timing.** How early can the pilot tell that a plane is about to ID us (alert 192 + a pulse banked, range under the visual limit), so it can pre-position? The fighter alert model is in `FighterWatch` for evasion only; `planner/alertsim.py` does not model fighters at all.
5. **How the fighter shoots back at Veteran.** No Veteran fighter launch or hit is in the logs before 2026-11-02 (one launch and hit then); at Elite it is 43 % of launches. How long we can stay in a turning fight with a fighter that has a missile is unknown, and decides whether "engage after the ID" is survivable. The ID is also the condition under which armed types fire.
6. **Air-to-air shooting quality.** Missile envelope and lock time against a fighter that is *chasing us* (head-on closure in the Tu-95 case, tail-chase here), minimum range, the AIM-9 vs AIM-120 choice, gun-sight lead against a crossing target, hit rate. The one gun air kill (Su-27, 2026-11-03) and the two 2026-11-04 missile kills are all we have; the weapon used in the four fighter kills was not extracted.
7. **Bystander safety.** Formations (the Tu-95's MiG-25 and Su-27 escorts, wingmen with flag 0x100) put a non-ID'd plane next to an ID'd one. Needs the geometry rule for "no innocent within the burst or the missile's blast", and the lock-selection control to choose the target (F2 cycle rules in `rules/trackcam.py`).
8. **Budget.** Rounds (650), missile count (this flight's loadout: weapon index 1 x3, 17 x1, 5 x2, 17 x1; indices as `python -m f19.rules.weapons`, not decoded here), and fuel for a pursuit. A policy for skipping a kill that costs more than it returns, and for not engaging while a primary deadline is running.
9. **Controls.** The keys for weapon station select, F2 mode, lock cycle and trigger exist for the ground attacks; the air-to-air versions are untested, as is the gun's pitch-rate control under a turn.
10. **Testing path.** Replay the 2026-11-04 `watch.jsonl` through the new detector (both ID episodes and both unauthorized kills must be classified correctly), then a dry run on a memlog replay, then a live flight started from a save state with a fighter already hunting, with the user watching and a hand on the stick.

## 5. Suggested order

1. Decode END's accounting (item 1) and run the two authorization experiments (item 2): both are read-only plus a short hand-flown flight, no autopilot.
2. Add the identifier detector to the pilot's state, with the replay test (item 10, first step).
3. Build the air-to-air attack phase once, for the Tu-95 intercept, then reuse it for identifiers (the two share steps 3 and 5 of section 3).
4. Add the arbiter rule and the bystander check; dry-run on replays.
5. Live trials, Veteran only, gun first.

Related: [intercept results](../game/weapons.md) (2026-11-04), [FighterWatch and fighter radars](../game/aircraft.md), [scoring](../game/scoring-awards.md).
