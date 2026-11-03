# Mission generation

How START generates a mission (targets, bases, mission numbers, deadlines, fuel estimate, rerolls) and the .WLD mission data; the mission catalog is in [missions.md](missions.md). Moved verbatim from FINDINGS.md on 2026-10-25 (WP-9); see [the index](../../FINDINGS.md).

## Generator rules, fuel estimate and rerolls (from the briefing-block section)

- **Generator rules** (START code 0x7738-0x801A, disassembled from the live image):
  1. Primary target: if pilot +0x3C bit 0 is set (= *strike*), it's picked near a random enemy-territory
     position (0x866C, slot 1), and records with flags & 0x801 == 1 (enemy airbases) are rejected.
     If bit 0 is clear (*air-to-air*), it's a random record with flags & 0xD01 == 1, i.e. an enemy airbase,
     so the mission is always an intercept (types 5-8). The secondary is always picked by position (slot 2).
  2. Bases: for each target, the nearest suitable friendly base (flags & 0x500 and & 0x201), with jitter.
  3. Mission number: for each block, a random table entry matching theater, level and category; the
     secondary's must differ from the primary's.
  4. Training (+0x3C bit 1, ds:98C6 == 0): fixed targets; mission 5 for strike, 55 for air-to-air.
  5. Swap the blocks when the primary's base metric is smaller than the secondary's. Then reject (retry)
     if the secondary has code bit 1 or type 5-8 (so those are **primary-only**), if primary type 4 and
     ds:44E0 == 0, or if code bit 0 / bit 3 is paired with a photograph mission or with each other.
  6. Deadline ds:CA4A: code bit 1 -> 450 + dist(takeoff, primary)/16. Types 5/6 -> computed from the target
     plane's route and speed; types 7/8 set none. Stored as CA4A >> 4 at ds:B956 (spare bytes after the
     primary's ONC string). 0 = no time limit. Clock units (formatter
     0x8E9C): 1800 per hour = 2 game seconds each; minutes are rounded down to 5; the hour tens digit is
     1 + ds:44E4 (44E4 = night: forced 1 for landing missions, 0 with a photograph mission). Start time
     = (random & 0xF) << 8, i.e. 10:00-12:00 (day) or 20:00-22:00 (night). Strings built at 0x8620:
     ds:4DB6 start, 4DBC start + CA4A (the "before HH:MM hours" deadline), 4DC2 deadline + 15 min
     (airstrip-lighting window end). dist is in 64/km units, so code-bit-1 deadline = start + 15 min
     + 8 s per km. Live check 2026-10-17: mission 51 (type 7) had B956 = 0 and the start and deadline both
     10:00, with the An-72 "leaving from Tabor airbase at 10:00"; type 7 is a race from mission start.
- **Fuel estimate = mission length** (2026-10-24, START cs:7A04 / 845B): the generator writes 16 x L to
  commData+0x2e (far ptr ds:D066), L = takeoff->primary + primary->secondary + secondary->landing km. The briefing
  ("FUEL ESTIMATE") and arming ("Fuel Est.") print that word, and END scores it (x9/8 from 7000, x10/8 from 9000,
  x11/8 from 11500 lb). So the buckets are L < 438 / 438-562 / 563-718 / >= 719 km. Checked: Fuel Est. 9,152 = 572 km.
  The accept rule is L <= 740 + attempts, and the attempt counter goes to 999, so L can pass 900 km (CE).
- **Rerolling** (2026-10-24): options menu "Select New Mission" (item 0) sets ds:CA6A = 1 (cs:CE1C) and returns to
  the duty roster; pilot -> Mission Assignment -> "Accept assignment" -> the briefing entry (cs:B5F0) clears four flags,
  calls the generator (76C8), clears CA6A, then **draws more random numbers** at cs:B61C-B72E (random(3) records get
  flagged, some of them zeroed). Nothing else between rerolls touches rand. Running 76C8 + B61C-B72E in unicorn on a
  memory image reproduced all 34 live rerolls that day in order. A fresh briefing room opens with Mission Targets
  selected (targets flashing): arrows queue until Selector, Selector twice returns with the cursor on Exit Briefing
  Rm. Exit leads to arming, "Arming Complete" to the options menu (cursor on Begin Mission). Esc on the roster erases
  the pilot. `scripts/mission_finder.py` does all of this.
- **Turbo for rerolls** (2026-10-24): DOSBox-X CPU menu "Turbo (fast-forward)" (mapper_speedlock2, `ticksLocked`)
  runs emulated time 29x real time at 3000 cycles/ms (BIOS tick 0040:006C: 535/s vs 18.2). It can be clicked and
  read (AXMenuItemMarkChar) through System Events without focusing the window, and keys from the automation socket
  don't cancel it ("stop turbo on key" only sees SDL key events). Under turbo a 0.1 s key hold is ~3 s of game time,
  past the typematic delay, so taps must be bare press/release. A reroll takes 2.0 s, down from 22 s.

## Mission data (targets + radar types) — CONFIRMED (2026-10-09)
- **CE.WLD** (theater file) = 2937 B: header, then 16-byte place records from
  0x38: u16 name_id (1-based into the NUL-separated name list; one entry is
  empty), X, Y (waypoint-table units, 64/km), kind, 3 x u16 flags, u16 class
  (294 SAM site, 309 ship slot, 324 OTH radar, 277 search radar, 318 city,
  286 tank farm). Parser: `python -m f19.gamedata.wld` -> logs/theater/CE.json.
  All 16 named SAM sites match briefing positions (within the ~5 km bias of my
  briefing-map fit).
- The game's **resident launcher** (low memory; chains SU/START/missions/EGAME/END)
  keeps a working copy of the .WLD, and the mission generator writes the mission
  into it, so it is readable during the briefing and in flight:
  - copy +0x18 / +0x28: primary / secondary target records (name, X, Y, ..., class)
    (CORRECTION 2026-10-17: these are only generated target slots, not the targets in role order;
    the real primary/secondary + bases are in START's briefing block, see ["Mission briefing block in OUR build"](memory-map.md#mission-briefing-block-in-our-build--confirmed-live-2026-10-17))
  - SAM/ship/OTH records: kind = radar code, 0 = eliminated / no ship
  - codes: 1 SA-2 P37, 2 SA-5 P43, 3 SA-8B P39, 4 SA-10 D140, 5 SA-11 P62,
    6 SA-12 D108, 7 SA-13 P23, 8 SA-N-4 D50, 9 SA-N-5 P28, 11 SA-N-7 P62, 21 OTH D156
- `scripts/read_mission.py` decodes it; on mission 3's snapshot it reproduces
  the briefing exactly (2 targets, 21/21 radars incl. the eliminated Lukow and 4 boats).

## Selecting a mission by seed (2026-10-25)

- `f19.gamedata.mission_gen` (from mission_finder) emulates START cs:76C8 + cs:B61C-B72E under unicorn. `find_seed`
  searches seeds offline for a wanted mission shape.
- **Offline check:** `verify_image` steps the MS C rand state backwards from a saved START image and found the exact
  starting state for both saved images: North Cape 2413 draws back, Central Europe 1495. Both the mission and the
  image's final rand state are reproduced. The new Generator matches the old mission_finder one.
- **Live sequence, not run yet:** POKE the u32 seed at ds:7A50, press Enter ×3 for Select New Mission (it assumes the
  options menu with "Select New Mission" highlighted), then read the mission back (ds:CA6A and the briefing block) and
  compare it with the prediction. This replaces the screenshot-checked reroll loop.
- **Open:** START's menu and cursor variables aren't known yet; there are TODOs in `memory/addresses.py` and
  `mission_gen.py`. Until they're found, menu moves are fixed key sequences checked only by memory reads.


## Missions the generator never deals (2026-10-30)

Established by running START's generator (`f19.gamedata.mission_gen.Generator`, unicorn, memory image
`dumps/menu/briefing.bin`, the same engine `scripts/mission_finder.py` uses) on 1500 random seeds for every
theater (LB/PG/NC/CE) x level (Cold/Limited/Conventional) x setup (strike/air-to-air) = 36,000 deals, counting both
the primary and secondary mission numbers. Opponent level was left as in the image (not varied); Veteran/Elite not distinguished.

**Never dealt, as primary or secondary: 9, 10, 23, 24, 34, 35, 37, 40, 41** (LPAR photo/destroy, CV Kremlin
photo/destroy, Sub Pen photo/destroy, merchant-ship destroy, army depot photo/destroy). Missions 0-3 (airstrip/drop) **are** dealt
(primary only), so they are real. 23/24/34/35 are North Cape-only in the catalog, yet NC deals none of them: most likely no
matching target record exists in the NC data, not just bad luck. 9/10/37/40/41 are the rows already marked "unconfirmed" in missions.md.
**Very rare but dealt:** 32 (14 of 36k), 12 (15), 44 (25), 38 (45), 11 (45), 33 (52). A zero for these would need a bigger run.
**Not proof:** absence in 36k deals is strong evidence, not a disassembly proof; the table-matching code was not re-read for these rows.
Also: as *secondary* the generator never deals 0-3, 19, 20, 22, 26, 34-37, 40, 41, 44 and 47-55 (by the primary-only rules above, plus
the airstrip/deadline rules), and 7/8 almost never (9 and 2 deals).

### CORRECTION / cause for 34 and 35 (Sub Pen), 2026-11-02 — found by disassembly + offline generator runs

Missions 34/35 are not missing from the data; the North Cape Sub Pen is just unreachable by the target picker.
- Target pick (START cs:7738): random position -> `cs:866C` -> `cs:6E8C` finds the *nearest 3D object* around that position, then
  matches a place record with the same X,Y (else builds a scratch record, class = shape + 0x100). `6E8C` skips objects whose
  shape has category byte 0 (table ds:C162 = the .WLD category table), and **scans only LOD 1 and LOD 2** (`cmp [bp-0xc],2; jg` at cs:7049).
- NC.3DT holds exactly one shape-70 (Sub Pen, category byte 16 = what missions 34/35 ask for) object, at **LOD 3**, tile id 2 of
  the LOD-3 list, cell (10,9), offset (512,-512) = waypoint (21760,13568) = the "Severomorsk" place record. LOD 3 is never scanned, so
  the Sub Pen can never be picked. (All other NC targets sit in LOD 1/2.)
- Offline test (Generator on `dumps/menu/briefing.bin`, game dir = a symlinked copy with NC.3DT/NC.3DG patched; 1500 seeds per level, NC):
  original files: 0 deals of 34/35. Patched: Cold War 169 primary mission 34; Limited 89 of 34 + 91 of 35 as primary; Conventional 493 of 35
  as primary (plus secondaries). Deals read "Sub Pen at Severomorsk (21760,13568)".
- **The patch:** move that object from LOD 3 to LOD 2. NC.3DT: remove (512,-512,0,70) from lists[3][2]; add (0,0,0,70) to lists[2][20]
  (id 20 is unused, empty); NC.3DG: byte at 274 + 2*16 + (42&3) + (37&3)*4 = offset 312 changes from 16 (an empty list) to 20. File
  sizes do not change. Coordinates: LOD 2 units are 4x finer, LOD-2 cell (42,37), local offset (0,0).
- **Secret airstrip (missions 0-3) is the same story, 2026-11-02:** it is not "placed by the generator". It is a real 3D "Airstrip" object
  (name slot 73 in NC.WLD, shape 73, 1 face). NC.3DT has two, at LOD 2: waypoints (24832,21248) and (20736,15104). But NC.WLD's category
  table byte for slot 73 is 0 (the finder skips category 0), whereas GULF.WLD has 1 for its AirStrip (slot 80), so only the Gulf
  deals 0-3 (400 offline deals per theater: PG 139 hits, NC/CE/LB 0; LB also has one airstrip object, not checked). Patching
  NC.WLD category byte 73 to 1 (offset name_start(full) - 357 + 73) makes the offline generator deal 0-3 in NC at every level (about 5-13% of
  deals), at those two airstrips. Cold War 2/3 and level masks behave as in the catalog. Same untested caveat as the Sub Pen: not flown.
- **Live check 2026-11-03:** with the patched NC files installed (originals in `F19_DATA/game_backup/2026-11-02/`) and START already running
  (no restart), `select_by_seed` with seed 0xefae0b46 (NC, Limited War, Veteran, strike) dealt exactly the predicted mission:
  #35 destroy Sub Pen at Severomorsk + #14 TankFarm at Murmansk, 524 km, fuel est 8384. So START re-reads the .WLD/.3DT/.3DG at each
  generation, and the first live run of the seed-poke sequence worked from the options menu with "Select New Mission" highlighted
  (a first attempt with the cursor elsewhere left ds:CA6A at 0 and changed nothing but the seed).
- **Untested:** flying it. Whether END/EGAME still scores and renders the Sub Pen from LOD 2 (bombs snap to the nearest 3D object;
  which LODs that search covers in EGAME is not read yet), and what the Sub Pen looks like at LOD 2 draw range.

## Planner time limit (2026-11-03)
- The planner now enforces the briefing deadline (`plan.json` `time_limit`: `"auto"` default = `deadline_raw` x 32 game s, `"off"`, or seconds).
  It times the first launch / photo / overfly point of the primary on the planned clock (takeoff = 0). If that is later than the limit minus
  `deadline_margin_s` (120 s), nav's held speed (`nav_hold_kt`, also written to route.json `profile.cruise_kt`, which `fly` uses) is raised until
  it fits, capped at what 80 % throttle holds (`fuelplan.max_hold_kt`); still late -> error "time limit: ...", `route.invalid.json`.
  Applies to every mission with a deadline, not only airstrip / supply drop. Burn above 190 kt: `nav_lb_min` x the fuel model's burn ratio
  (`fuelplan.hold_lb_min`); a light plane's 50 % already holds ~230 kt, so per-km burn can fall while the per-minute burn does not.
- **Established by:** unit tests on the golden CE route (offline). **Untested / assumed:** that the game clock the deadline is measured against
  starts at takeoff (it may start at briefing start time with the ground time before takeoff counting); that nav holds 235+ kt as well as 190;
  radar exposure is still evaluated at the model's speed, not the sped-up one. Not applied in-flight (`api.route`, start_t > 0). The route
  itself is not shortened to meet a limit (no cheaper-radar re-plan as for fuel yet). The airstrip landing and relaunch are separate work.
