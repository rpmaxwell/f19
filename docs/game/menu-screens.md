# Menu screens and flight handoff (mission loop)

Goal: a loop that flies, debriefs, re-rolls a mission, arms and flies again (plan: mission loop, 2026-10-30).
Screen / cursor variables for START and END are still unknown (`memory/addresses.py` TODO).

## End-of-flight freeze (2026-10-30)
Established by live probe (read-only PEEKs, then one key at a time), landed on the runway, speed 0, EGAME resident.
Difficulty not recorded; not expected to matter.
- Frozen state: EGAME readable (alt 0, spd 0), frame counter ds:5520 constant (24125, fs 5) for 5 s. It is the game
  waiting, not a DOSBox pause (title not PAUSED, per the user).
- **`space` un-freezes it**: after one tap the counter advanced ~7 frames/s (24129, 24133, 24136, ...). A following
  `enter` tap did not stop it. (The `enter` may have done something else; it was not tried alone.)
- ~15 s later the EGAME reads went to garbage (alt 2053, spd 2313, frame 1288): EGAME's data segment was replaced,
  presumably by END (the debrief). `f19.cli.fly`'s "not in flight" rule (speed > 900) fires on exactly this.
- Untested: whether `enter` alone also un-freezes it; the bailout and crash end states; what END shows or expects.

## END screens (2026-10-30)
Conventional memory (0-0xA0000) dumped via `emu.read`, to `F19_DATA/dumps/menu/` (not in the repo):
- `safe_landing.bin`: END's "safe landing" screen (pilot smiling in the cockpit), reached after `space` (above).
- `summary.bin`: 2 s after one `enter` tap on that screen: the mission summary screen (score, "failed to accomplish his objectives"; user-confirmed). `enter` there opens the debrief map screen, which has an "exit debrief" option that returns to the roster page (per the user; not yet walked).
  82,179 bytes differ from `safe_landing.bin`. Variables that distinguish the two are not yet extracted.
- `debrief_map.bin`: 2 s after one `enter` on the summary screen: the debrief map screen (flight summary map with an
  "exit debrief" option). Not yet user-confirmed. Per the user, the cursor may need `down` before `enter` selects
  "exit debrief" (returns to the roster page); not yet tried.
  User-confirmed (screenshot): "Mission Debriefing" map, right panel lists a mission event ("Press Selector for next
  mission event"), then "Review Mission" (highlighted at entry) and "Exit Debriefing".
- `debrief_map_down.bin`: after one `down` on the debrief map. `roster.bin`: 2.5 s after `enter` following that
  `down` (expected: Exit Debriefing -> roster page; to be confirmed by the user).
- CORRECTION (user, 2026-10-30): `roster.bin` was not the roster. It is the **medals page** (renamed `medals_1.bin`),
  reached by `enter` on "Exit Debriefing". It always shows at least once ("remained at present rank"), and there can
  be several pages depending on which ribbon / medal / promotion the pilot earned. **The number of pages varies, so
  the loop cannot send a fixed count of keys: it needs a screen variable (or a roster-page detector) to know when to
  stop pressing.** Which key advances the medals page(s) and how the roster page is reached are not yet known.
- Sequence so far (Veteran, landed, no ribbon seen): landed -> `space` -> safe landing -> `enter` -> mission summary ->
  `enter` -> debrief map -> `down`, `enter` (Exit Debriefing) -> medals page(s) -> roster (not yet reached).
- `roster.bin`: 2.5 s after `enter` on the medals page (this mission: single medals page). Expected to be the roster
  page; awaiting user confirmation.
- CORRECTION (user, 2026-10-30): the previous `roster.bin` was the **bar screen** (every mission ends with the pilot in
  a bar: celebrating after a good mission, drinking alone after a bad one); renamed `bar.bin`. One more `enter` goes
  to the roster: that dump is the new `roster.bin` (awaiting user confirmation).
- Full end-of-mission sequence so far: landed -> `space` -> safe landing -> `enter` -> mission summary -> `enter` ->
  debrief map -> `down`, `enter` -> medals page(s) -> `enter` -> bar -> `enter` -> roster. Page count varies with
  medals and promotions, so a roster detector is needed.

## Roster detector (2026-10-30)
Established offline from the seven dumps above (user-confirmed screen names), Veteran, one pilot; nothing sent.
- **END vs START:** `memory.mission.start_ds(mem)` (MCB named "START") returns **None on every END screen** (safe
  landing, summary, debrief map, medals, bar) and a valid ds on the roster page (0x3d2a0 in this dump). Strings agree:
  END screens have "END.EXE" and "Mission Debrief" resident; the roster dump has neither, and has START's "Accept".
  So "the roster is reached" = `start_ds(mem) is not None` after leaving END.
- On the roster page `START_NEW_FLAG` (ds:CA6A) = 1, `START_SEED` = 0x1f8e, and the pilot pointer (ds:991C) resolves
  (0x19eae). The flag is 1 from "Select New Mission" until the generator runs (mission-generation.md), so it does not
  separate the roster from the next START menus; that needs dumps of Mission Assignment and the briefing (not taken).
- Loop consequence: from the debrief map, `down`+`enter`, then `enter` repeatedly (medals pages, bar) **until
  `start_ds` is found**, with a settle delay and a cap. Do not press `enter` blindly on the debrief map itself
  (the cursor starts on "Review Mission").
- Not done: telling END's own screens apart (not needed for the loop); the START screens after the roster; the
  frozen screen's `space` is the only key known to leave EGAME; bailout / crash end states.

## START screens (2026-10-30)
- `assignment.bin`: 2.5 s after one `enter` on the roster page (expected: Mission Assignment with "Accept assignment";
  awaiting user confirmation).
- `assignment.bin` is **Mission Assignment** (user screenshot): Cold War / Strike Missions / Veteran Opponents /
  Realistic Landings, Central Europe, "Change assignment" / "Accept assignment" (Accept highlighted on entry), Risk: 9.
- `briefing.bin`: after one `enter` on "Accept assignment" (expected: briefing room, Mission Targets selected;
  awaiting user confirmation). NEW_FLAG / briefing-block readings: see the 2026-10-30 note below.
- 2026-10-30 reading for that `enter` (Veteran, seed 8078 = 0x1f8e on the roster): `NEW_FLAG` ds:CA6A stayed 1 for
  ~3 s after the key, then went to 0 (generator ran); the briefing block ds:B946 changed (new type-1 primary:
  `0100 0c00 4800 0000 0400 ...`). So `NEW_FLAG` 1 -> 0 is the "mission rolled" signal on the live path too, and the
  settle wait after Accept is >= 3.5 s. The seed was already set on the roster (flag 1): untested whether POKEing a
  new seed there (instead of on the options menu, as `select_by_seed` does) selects the mission. Untested.

## Roster -> briefing (2026-10-30)
Read from `scripts/mission_finder.py` / `gamedata/mission_gen.py:select_by_seed` (not run live from the roster yet).
The finder predicts the mission offline (unicorn, `Generator` on a START memory image, `find_seed`), POKEs the seed to
START ds:7A50, and sends one round of Enters; the generator runs at the briefing entry. The debrief ends on the same
roster `select_by_seed` reaches after its first Enter (ds:CA6A = 1; seen on `roster.bin`), so from there only 2 Enters
remain. `gamedata.mission_gen.select_from_roster(emu, reader, seed, prediction)` does that: flag must be 1, POKE seed,
Enter (pilot), Enter (Accept), wait for ds:CA6A -> 0 (~3 s observed), compare the briefing block. Offline test only
(`tests/unit/memory/test_mission_gen.py`). **Untested live:** that a seed poked on the roster is the one the generator
uses (if not, ok comes back False and nothing is lost but one dealt mission). Arming is handled separately.

## Arming screen (2026-11-06)
Established by disassembling START's arming routine from a memory dump (physical 0x3A0F6-0x3AB4A at ds 0x3D2A0; START is
not on disk here, so these addresses are for that load) and by live keys with the user watching. Difficulty not re-read
this session (the pilot's assignment on 2026-10-30 was Veteran); nothing here looks difficulty-dependent, untested.
Dumps and the cursor graph: `F19_DATA/dumps/menu/arming_*`.

**Live-confirmed:**
- **Screen detector:** `ds:C7CE` = 1 while the weapon menu is up; `ds:CA4C` = 1 while the "into which bay?" prompt is up.
  On the first two dumps (`arming_0`, `arming_down1`) the routine had not started (`C7D6` = 1, `C7CE` = 0, same as the
  briefing dump), and `down` changed no variable; why is not known. Check `C7CE` before sending arming keys.
- **Cursor:** `ds:C7CC` (byte) = highlighted item: weapon index 0-17, or 18 = Arming Complete. Starts on 18, and returns
  to 18 after every placement.
- **Layout (83 taps, every arrow from every item):** three columns, no wrap. Column 1 = 0-5, column 2 = 6-11, column 3 =
  12-17 (top to bottom), left/right move between columns on the same row. 18 sits above 12: `down` from 18 goes to 12,
  and left / right / up on 18 do nothing. From 18: Camera (16) = `down` x5; Extra Fuel (17) = `down` x6; Maverick (5) =
  `down` x6, `left` x2.
- **Placing:** `enter` on a weapon opens the bay prompt, `enter` accepts the bay offered. Both respond within 0.05 s of
  polling. The bay offered starts at 0 and moves on by 1 mod 4 after each placement (seen 0,1,2,3,0,1,2,3).
- **Readback:** bays = 4 words at pilot block +0x38 (far pointer `ds:D066`, physical 0x18CA0 here), counts = 4 words at
  +0x40, updated at once. Count comes from the table at `ds:7156` by weapon index. The same weapon may fill several bays.
- Test on this screen: from (Camera, Snakeye, Maverick, AIM-9M) counts (1,3,2,4) to (Extra Fuel x3, Maverick) counts (1,1,1,2),
  then back, 8 placements, no failure. So one fixed key sequence arms `rules.loadout`'s Maverick loadout.

**From the disassembly, not seen live:**
- No code in this routine restricts a weapon to a bay.
- **Out-of-stock weapons:** on the first arming after START's startup code ran (`C7D6` = 1, see the Options note below), the game clears the flag
  table `ds:9924` (18 words), then makes `0x4134E(5)` attempts to flag `0x4134E(18)`. `0x4134E` is taken to be random(n)
  (not confirmed). A pick is skipped if `ds:7932[w]` = 0xFF (weapons 13 FAE, 16 Camera, 17 Extra Fuel: never flagged), if the
  weapon named by `7932[w]` is already flagged, or if `w` is in a bay. The menu refuses a flagged weapon (`enter` stays in
  the menu and greys it). This session's table was empty, so a refusal has not been seen, and the "out of stock" meaning is
  an inference from the code. A Maverick already in a bay when the screen opens should be safe.
- With `ds:98F7` = 1, item 16 is a special-equipment item: it stores weapon 0x13 (SP EQUIP), not Camera.
- Choosing 18 leaves the routine; then if pilot +0x2A = 0 all four counts are zeroed. Meaning of +0x2A unknown.

**Options menu and re-roll (2026-11-06, live, same session):**
- Arming Complete (`enter` on item 18) leaves the routine with the loadout unchanged and opens the options menu: 0 Select New
  Mission, 1 Intelligence Briefing, 2 Arm Your Plane, 3 Begin Mission. It uses the same menu routine (cs:0AE8, physical
  0x2DD88), so **`ds:C7CC` is its cursor too**; the highlight word of item i is `ds:6E84 + 0x32*i`. Entry is on 3. `down` on 3
  stays on 3 (no wrap); `up` x3 reaches 0, confirmed by C7CC and the highlight. **`mission_finder` assumes item 0, and its first
  Enter on item 3 would be Begin Mission**, so check C7CC = 0 first. It does not check this itself.
- `mission_finder --primary destroy --secondary destroy --no-time-limit` from item 0: dealt the predicted mission (seed
  0x008A05A6, Radom + Katowice).
- A new mission replaces the bays: (Camera, Snakeye, Maverick, AIM-9M) became (Snakeye, Fireye, Extra Fuel, AIM-9M), counts
  (3,2,1,4). Which loadout a mission deals is not decoded.
- From the fresh briefing, three `enter`s reach arming: C7CC 0, then 6, then C7CE = 1 with C7CC = 18.
- `C7D6` stayed 0 through the re-roll and the second arming, and the table stayed empty. Its only setter is 0x2D53E, next to
  `CA6A = 1` and `98F7 = 0`, not the briefing entry (cs:B5F0), which is taken to be START's startup path. So the roll appears
  to happen **once per START load, not once per mission**: re-rolling in place does not re-roll stock. That fits the roster
  having CA6A = 1 after a flight, but a roll after a flight has not been seen. This load's roll (2026-11-06) flagged nothing.

**Untested:** a load where the roll flags something; arrows or Esc
at the bay prompt; `enter` on a flagged weapon; a mission where `ds:98F7` = 1; whether these ds offsets hold in another load
of START (they should, ds-relative).

## Loop, END to arming, live (2026-11-07)
Veteran, CE, after the first loop flight (landed by the user). `Game.through_end` from Exit Debriefing / medals reached the roster
after one `enter`; pilot status Active. `select_from_roster` with seed 0xD8F16ADF (SameTaskSpec, no time limit, no SA-14 target)
dealt the predicted mission (Leck, photograph Tank Farm at Cottbus and SAM Radar at Mittenwalde): **a seed poked on the roster is
the one the generator uses** (the "untested" note above). Three Selectors from the briefing reached arming on Arming Complete. The
reader then warned of two differing mission copies in memory (0x18D52, 0x4865E) and chose the one matching the deal. The debrief
map with the cursor on Review Mission (`down` before `enter`) was not exercised: the user had already left the map.

## Change assignment wizard (2026-12-21)
Established live: one probe (state logged after every key) and then a 26-run capture driven by
`research/notebooks/finding_state_in_memory.ipynb` (`LiveDriver`), user watching. Difficulty does not apply to these screens;
the pilot record held Veteran when we started.
- **Route from the roster** (`ds:CA6A` = 1): `enter` (select pilot, Mission Assignment) -> `up` (Change assignment) -> `enter`.
  Five screens follow, in this order: theater, rules of engagement (era), mission type, opponents, landings. `up`/`down` move, `enter` accepts.
- **Every screen opens with the cursor on the CURRENT value, not the bottom item** (the first plan assumed "start on the bottom, tap up";
  the pilot record said otherwise). **`ds:C7CC` is the cursor and equals the level index counted from the top**:
  theater 0 Libya, 1 Persian Gulf, 2 North Cape, 3 Central Europe; era 0 Cold War, 1 Limited, 2 Conventional; type 0 Air-to-Air,
  1 Strike, 2 A-A Training, 3 Strike Training; opponents 0 Green, 1 Regular, 2 Veteran, 3 Elite; landings 0 No Crashes, 1 Easy,
  2 Realistic. `up` lowers it, no wrap (it stops at 0 and at the last item). These are the numbers stored in the pilot record, so
  "move by the difference, then check `C7CC` = target" is exact.
- **The pilot record is written at each screen's `enter`** (+0x38 theater, +0x3A era, +0x3C type, +0x3E opponents, +0x40
  landings, u16 each), before the mission is generated. In 26 of 26 runs the five words read back equal to the requested levels.
- **Generation:** `ds:CA6A` goes 1 -> 0 about 3 s after the last (landings) `enter`; the briefing is up 1-2 s later.
- **Leaving the briefing:** one run needed **four** `enter`s (`C7CC` 0, 0, 6, then 18 with `C7CE` = 1 = arming) to reach the options
  menu, not three. A fixed count of three stopped short and a wait for `C7CE` = 1 timed out. So press `enter` one at a time and read the
  screen variables each time. Options menu = `C7CE` 0, `C7CC` 3 and the highlight words at `ds:6E84 + 0x32*i` = (0,0,0,1); the briefing reads
  (1,0,0,0). Then `up` x3 (`C7CC` 0, highlight (1,0,0,0)) and `enter` = Select New Mission -> roster, `CA6A` = 1. A run takes about 25 s.
- **Danger:** `enter` on the options menu with `C7CC` = 3 is *Begin Mission*, and `enter` on Mission Assignment is Accept. The first harness
  (2026-12-19) assumed `enter` advanced a value and started a mission. Any key sequence here must be gated on `C7CC` / the highlight words.
- **Where else the settings show up** (blind scan of the 26 snapshots, pure hits; START `ds` = 0x3D2A0): opponents also as a byte at
  **ds:44E0**, which is the variable the generator tests as `ds:44E0 == 0` (mission-generation.md); era also at **ds:98C4**, next to the
  documented training flag `ds:98C6`; landings as 3 bytes at ds:63D0. Theater co-varies with ~46,700 bytes (bulk data loaded when the mission
  is generated, a function of the theater, not a stored setting; not identified further). Single bytes spaced 0x32 apart that are 1 for exactly
  one level look like the one-hot highlight flags of the wizard screens (same 0x32 stride as the options menu), i.e. display state.
  **Untested:** that those bulk bytes are map data; whether poking the pilot-record word or a copy changes the mission the generator deals;
  which copy the generator reads.
