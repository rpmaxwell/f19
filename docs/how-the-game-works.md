# F-19 Stealth Fighter: how the game really works

Written 2026-11-03, updated 2026-12-02. A player-facing summary of the findings in `docs/game/`; the topic files there are the source of truth.

Most of F-19's rules turn out to be simple, and several contradict the manual. Every answer below comes from the decoded game code and logged flights in [rpmaxwell/f19](https://github.com/rpmaxwell/f19), mostly its `docs/game/` notes. Those notes come from the START, EGAME and END executables, checked against memory logs.

**Updated 2 December 2026** with findings from 3-16 November. Where an earlier answer turned out wrong, the section says so with **CORRECTION**. The biggest one: the weapon-effectiveness answers used the wrong target-category table, so the old "HARM can't kill a SAM radar" was wrong.

Conventions used throughout:

- **Opponent level** ("opp") is 0 Green, 1 Regular, 2 Veteran, 3 Elite. Many formulas scale with it.
- **War level** is Cold War, Limited War or Conventional War (the mission's rules of engagement).
- "Game seconds" are in-game time. The sim ran about 2x real time in these tests.
- **Decoded** means read from the disassembly. **Confirmed** means it was also seen in a flight or a memory log. **Open** means not known yet.

## Mission selection

### How does it plan missions?

START builds every mission from a random-number draw, in a fixed order (decoded, START cs:7738-801A):

1. **Pick the primary target.** In a strike setup it is a target near a random enemy-territory position, never an enemy airbase. In an air-to-air setup it is always a random enemy airbase, so the mission is always an intercept.
2. **Pick the secondary** by position, the same way in both setups.
3. **Pick the bases.** Each target gets the nearest suitable friendly base, with some jitter. The primary's becomes the takeoff base and the secondary's the landing base.
4. **Pick a mission number for each target** from a 56-entry table, filtered by theater, war level and target category. The two numbers must differ.
5. **Check the pairing, and reroll if it fails** (see below). It also rerolls if the whole route (takeoff to primary to secondary to landing) is longer than 740 km plus the attempt count.
6. **Set the deadline and the clock.** The start time is random: 10:00-12:00 by day or 20:00-22:00 at night. Landing missions force night. A photo mission forces day.

The briefing's **Fuel Estimate is the route length**, at 16 lb per km. It isn't a fuel prediction; it feeds the score multiplier. Training mode skips all of this and gives fixed targets: mission 5 for strike, 55 for air-to-air.

### How does it pick objectives?

A mission number fixes the task, the briefing text and the target *type*. The place is any object of that type in the theater: mission 4 is always "photograph a SAM radar", but the site varies. The tasks are photograph, destroy, supply drop, landing, and four intercept types (5-8).

Pairing rules (confirmed against the mission table):

- **Primary-only missions:** anything with a time limit, and every intercept. These are never the secondary.
- A landing mission and a supply drop can't be paired with each other or with a photo mission.
- If the secondary's base scores higher than the primary's, the two are swapped.
- **Deadlines:** start + 15 min + about 8 s per km of straight-line distance from takeoff to the primary. That works out to about 155 kt on a 200 km leg, or 245 kt on a long one. Intercept types 5/6 use the target plane's arrival time. Type 7 has no deadline, but the plane leaves its base at mission start.

### Are there secret missions?

Yes. Missions 0-3 go to a **secret airstrip or drop point**.

- Missions 0 and 1: land at the strip, load or unload, and take off again. The strip's runway box is half the usual length (±0.5 km).
- Missions 2 and 3: air-drop supplies onto a radio beacon. A drop counts if the canister lands within 4 km of the beacon before the deadline. Mission 3's "drop above 500 ft" is never checked.

**CORRECTION (2 Nov): the airstrip isn't placed by the generator.** It's a real 3D "Airstrip" object in the theater files. The generator only offers it where the map's category byte for it is non-zero, and only the Gulf's is. So **missions 0-3 appear only in the Persian Gulf**: in 400 test deals per theater the Gulf dealt them 139 times and the other three never. North Cape has two airstrip objects with that byte at 0; setting it to 1 makes North Cape offer them. That's why the blog author never saw the secret mission trigger there.

**Nine missions are never offered at all.** The repo ran START's own generator on 36,000 deals (every theater, war level and setup), and missions 9, 10, 23, 24, 34, 35, 37, 40 and 41 never came up:

- **34/35 (Sub Pen):** the North Cape Sub Pen sits in the farthest level of detail (LOD 3), which the target picker never scans. Moving it to LOD 2 in NC.3DT/NC.3DG makes the generator deal them; a patched game dealt #35 live on 3 Nov. Nobody has flown it yet.
- **23/24 (CV Kremlin):** most likely the same kind of data problem, not yet traced.
- **9, 10, 37, 40, 41:** they ask for target types (LPAR radar, merchant ship, army depot) that no theater file lists.

Missions 11, 12, 32, 33, 38 and 44 are possible but rare: 14-52 times in 36,000 deals.

### What are the "special events"?

**Open.** "Special Events" is a briefing-room menu item; the repo only knows its screen position. It isn't decoded. The nearest decoded behavior happens right after the generator runs: the briefing entry code makes more random draws that flag a few records and **zero some of them**. In mission data a radar site or ship slot with code 0 means "eliminated / no ship". That fits a page listing what intelligence reports destroyed or absent (for example, Lukow SAM eliminated and 4 boats in one North Cape mission), but it hasn't been checked against the screen.

### What is variable vs what is constant in the map?

| Constant (theater files) | Variable per mission |
| --- | --- |
| Every place record: SAM sites, radars, bases, cities, targets (.WLD) | Which records are targets, and the bases |
| Mountains and 3D terrain (.3DG/.3DT/.3D3) | Which radar sites and ship slots are active (some are zeroed) |
| The 16x16 territory grid (sides follow the real 1988 map, see Maps) | Which SA-14 cells are live: 0 or 3-5 of the 8-10 in the file |
| Takeoff direction, set by theater alone: Gulf and Central Europe north; Libya and North Cape south | Start time, day or night, deadline |
| SAM and radar types per site | When each quiet site's radar is switched on |
| Enemy airbase positions, and each theater's roster of enemy aircraft slots | **Which aircraft type each enemy airbase hosts, and how many (0-4)** |
|  | The loadout already in the bays when you reach arming (how it's chosen isn't decoded) |

One more thing changes only **once per START load**, not per mission: a random roll that can mark some weapons "out of stock" on the arming screen. Decoded, but no load has yet rolled any.

The whole mission is reproducible from START's random seed. The repo's mission finder replays the generator in an emulator and reproduced 34 of 34 live rerolls in order.

### Does ordnance actually matter?

Yes, for kills. No, for flying.

**CORRECTION (3 Nov): the first version looked targets up in the wrong category table.** Each .WLD file has two 100-byte category tables. The one the doc used is START's mission table. The game's kill code uses a different one ("table A", 557 bytes before the name list). With the right table several answers flip: **HARM can kill SAM radars**, and **only the Fuel-Air bomb (and, barely, the Fireeye) can kill the Sub Pen.** It was confirmed live on 3 Nov: a Maverick aimed at the Sub Pen got the black box and no lock.

The values below were computed on 2026-12-02 with `f19.rules.weapons` from EGAME.bin and NC.WLD (table A). **0 means that weapon can never kill it.** Column names come from North Cape's table. The Central Europe values checked so far (Tank Farm, SAM radar, Mobile SAM, HQ, Airbase, AirPlane) match.

| Weapon (type) | Airbase | AirPlane | Hangar | Camp / Tower | HQ | Depot | Mobile SAM | SAM / LPAR radar | Tank Farm | Sub Pen | Ships |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Maverick | 0 | 2 | 2 | 3 | 4 | 3 | 3 | 4 | 4 | 0 | 4 |
| HARM | 0 | 0 | 0 | 0 | 0 | 0 | 0 | **6** | 0 | 0 | 5 |
| Penguin / Harpoon | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 4 / 6 |
| Paveway GBU-12 (laser) | 1 | 2 | 4 | 4 | 5 | 4 | 4 | 5 | 4 | 0 | 3 |
| **Fuel-Air (laser)** | 0 | 0 | 4 | 6 | 5 | 0 | 0 | 0 | 0 | **5** | 2 |
| Rockeye II (laser) | 0 | 4 | 0 | 4 | 0 | 4 | 4 | 4 | 4 | 0 | 3 |
| Mk82 Slick (free-fall) | 1 | 3 | 3 | 4 | 1 | 4 | 2 | 3 | 4 | 0 | 3 |
| Fireeye (free-fall) | 0 | 4 | 2 | 4 | 2 | 5 | 3 | 3 | 5 | 1 | 3 |
| Rockeye (retarded) | 0 | 4 | 0 | 4 | 0 | 5 | 5 | 4 | 5 | 0 | 4 |
| Snakeye (retarded) | 1 | 4 | 0 | 4 | 0 | 4 | 0 | 2 | 4 | 0 | 0 |
| IN Cluster (retarded) | 0 | 6 | 1 | 4 | 0 | 6 | 6 | 3 | 6 | 0 | 3 |
| Durandal (retarded) | **8** | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| Minelets (retarded) | 6 | 0 | 0 | 3 | 0 | 2 | 3 | 0 | 3 | 0 | 0 |
| 20 mm gun | 0 | 4 | 3 | 4 | 2 | 4 | 4 | 3 | 5 | 0 | 3 |

The Sidewinder and AMRAAM are 0 against every ground target. Note that **the Fuel-Air bomb is laser-guided** in this game (same weapon type as the Paveway), not free-fall. How a laser-guided bomb or a HARM picks its target once released is only partly decoded.

What the numbers do:

- **Missiles:** a direct hit kills if the value beats a roll of 0-3. So 4 or more always kills, 3 kills 75% of the time, 2 kills 50%, 1 kills 25%, and a loss shows "Ineffective". Confirmed 7 Nov: a Maverick hit on a Central Europe AirPlane (value 2) was Ineffective, and the second one killed it.
- **Bombs:** they kill if they land within value / (opp + 2) km of the target object: a Fuel-Air on the Sub Pen has 1.25 km at Veteran and 1 km at Elite. The impact snaps to the nearest 3D object, so another building nearer the impact takes the blast.
- **Guns:** they kill within value x 6 / (opp + 2) units. At Veteran that's about 60 m against a radar or ship (3) and 110 m against a Tank Farm (5). Gun kills flown so far: a SAM radar and a Tank Farm (2 of 3 passes, 3 Nov), and six fighters in one flight.
- **Weight doesn't matter for flying.** Nothing in the speed, fuel or stall code reads the loadout. The Extra Fuel tank weighs nothing until you transfer it (+1,900 lb, confirmed live). Fuel weight does count: full tanks fly about 20% slower at the same throttle.
- **Your own bombs can hurt you.** At Regular and above, a bomb landing within opp x 32 units (allowing for altitude) does opp + 1 random damage. Directly overhead, you're inside that radius below 1,000 / 2,000 / 3,000 ft for Regular / Veteran / Elite. Green is immune.
- **There's no altitude check on release.** You can drop or fire at any height if your roll is under \~67° and the bay is open.

## Flying

### How does radar detection work?

A radar sees you when **its return + your EMV > 100**. Both halves are decoded exactly (EMV matched 4,067 of 4,067 memory snapshots).

Your **EMV** (the signature gauge) is the sum of:

- **Altitude:** rises steadily with height (Veteran: 300 ft 5, 1,000 ft 18, 10,000 ft 56) and scales with opponent level. There is **no high-altitude benefit**, despite the manual.
- **Bank:** half your bank angle. A 30° bank adds 10, so turn flat.
- **Speed:** +1 per 38 kt.
- **Bay open +24. Radar jammer on +16.** Gear and flaps add nothing.

The **radar's return** = (range − distance) / range x (power + 2 x opp + 1) x terrain clutter x aspect.

- **Clutter is per 32 km cell** of the territory grid: mountains 0, rough x0.5, flat x1, sea x1.5. In a **mountain cell, no radar can see you at all**.
- **There is no line-of-sight test.** Ridges don't hide you; only the cell type counts.
- **Pulse radars** see you best side-on (x1.5) and worst flying straight at or away (x0.5).
- **Doppler radars** (SA-10, SA-12, OTH, ship SA-N-4/6) are the reverse. Their return also grows with your speed.
- **Directly overhead** a site, within altitude/1,024 km, you're invisible (the cone).

Each site **pulses every 32 game seconds when quiet**, up to 5x as often once alerted. A quiet site is only switched on about 37.5% of the time, in \~8.5-minute windows. Each pulse that sees you adds to the site's alert (48 at Veteran). One that misses takes 16 off.

| Alert | What happens |
| --- | --- |
| > 127 | Network alert: every site is raised, your position is broadcast, fighters scramble |
| > 192 | The site may launch, if you're inside missile range and few missiles are already homing on you |
| ≥ 250 | Radar ID (a scoring penalty) |

At Veteran, being seen on consecutive pulses means 3 for a network alert, 4 for launches and 6 for a radar ID. **No site launches or IDs you within 20 km of an airfield.** Destroyed sites go completely silent.

A few detection ranges at Veteran, 200 kt, EMV 10, over flat land (sea in brackets):

| Radar | Type | Flying at / away | Side-on |
| --- | --- | --- | --- |
| SA-2 | pulse | never | 12 km (75) |
| SA-10 | doppler | 15 km (117) | never (15) |
| SA-11 | pulse | never | 50 km (100) |
| SA-12 | doppler | never (89) | never |
| OTH | doppler | never (119) | never |

Over rough ground nothing sees you at EMV 10.

### How do enemy planes work?

**CORRECTION (28 Oct): the first version said a network alert scrambles fighters from every airfield within reach. The sortie code is more specific.** It was decoded from EGAME and checked on 123 logged launches, all in Central Europe; nothing was tested live.

**Where they come from:**

- **Each theater has a fixed roster** of 6-8 enemy aircraft slots. Central Europe has a MiG-23, two Su-27s, a MiG-29, an IL-76, a MiG-31 and two MiG-25s.
- **Some slots are "auto sortie"** and take off with no alert at all. The rest launch only during a network alert. The four auto slots are usually airborne from the start.
- **Each enemy airbase hosts one aircraft type and 0-4 aircraft, drawn per mission.** A slot can only take off from a base hosting its own type.
- **Launch windows:** each slot gets a 32-game-second window every 256 s in Cold War, every 512 s in Limited War and every 1,024 s in Conventional War.

**How long they stay up:**

- **Sorties have a fixed length**, 4096 x reach / top speed game seconds: Su-27 67 min, MiG-31 80, MiG-25 84, MiG-23 52, MiG-29 39.
- Then the aircraft lands at the nearest field friendly to it, which is often not where it took off.
- **Aircraft more than 350 km from you are removed.**

**How they fly:**

- **With a network alert they hunt:** they fly straight at you, at your altitude + 1,000 ft (kept between 5,000 and 20,000 ft).
- **Without one they patrol.** Every 128 game s each picks a new point within 90° (Green), 67.5°, 45° or 22.5° (Elite) of the bearing to you. So patrols drift toward you, more tightly at higher difficulty.
- **Difficulty doesn't change how many launch.** On average 3.6 fighters were airborne at Veteran and 4.1 at Elite, and the nearest was within 100 km about three-quarters of the time.

**How they see you and shoot.** Each type has its own radar and missile, and checks for you about every 32 game seconds using the same return + EMV > 100 test:

- **Pulse fighters (MiG-23, MiG-25, F-4E)** never see you head-on or going away. Fly at or away from them.
- **Doppler fighters (MiG-29, Su-27, MiG-31, F-14) and the IL-76** never see you on the beam. Keep them 45-135° off your nose and stay slow (\~165 kt).
- **The IL-76 Mainstay is the strongest radar in the air.** It sees a 190 kt F-19 head-on at 43 km at Elite, and it's slightly faster than you, so beam it early.
- **A fighter can only fire** when its nose is within \~34° of you, you're inside its missile range, and you're farther than 8 − 2 x opp km. First Veteran case (2 Nov): a MiG-25 ID'd the player at 5.7 km and fired an AA-6 at 5.3 km a second later.
- **Mountain cells** hide you from aircraft too.

Once a hunting fighter is inside \~8 km at twice your speed, aspect tricks stop working. The real lever is **not setting off the network alert** in the first place.

### How do enemy missiles work?

- **Launch:** a SAM leaves the site straight up at full speed. It flies **exactly its range in km**, then vanishes. A fighter's missile flies twice its range.
- **Seeker cone:** a missile steers only while you're within **22.5° of its nose**. If you get more than 135° off its nose, it is destroyed (overshoot). IR tail-chasers (SA-13, SA-14, AA-8) also need you heading within 45° of the missile's own heading.
- **Launcher support:** beyond 8 km, a missile is guided only while its launcher keeps seeing you on each pulse. Inside 8 km it's on its own.
- **Unlocked missiles** fly straight and level off. They don't dive into the ground.
- **Hits:** within about one second's travel, while locked. **No hits in the last 8 game seconds** of its flight.
- **Damage:** each hit sets opp + 1 random damage bits.
- **Jammers:** a jammer only breaks lock once the missile is farther than the burn-through distance (6 / 10 / 14 / 18 km for Green-Elite). Against command-guided missiles (SA-2, SA-5) and all-aspect IR missiles (AA-2, SA-N-5), the matching jammer works at any distance.
- **SA-14s are not fired by radar sites.** Certain 32 km cells spawn one every 32 game seconds while you're in them, by day only. They fly only 16 km. These cells were the "lucky SA-14" hits in the logs.

**Who actually hits you** (33 logged flights to 28 Oct, plus 2-3 Nov):

- **At Elite, every hit taken was a fighter missile.** Fighters fired 23 and hit 10. Ground SAMs and SA-14s fired 71 and hit nothing.
- **Fighter missiles give little warning:** they were visible for a median of only 5 s, and none of the 23 got a countermeasure. Ground SAMs gave 46-160 s.
- **At Veteran** the first fighter shot came on 2 Nov, an AA-6 from a MiG-25, and it hit. A flare at launch would very likely have beaten it; that's untested against an AA-6.

### Visual IDs

An aircraft whose alert on you passes 192 makes a **visual ID** if you're within **8 km by day or 4 km at night**. It also fires a network alert. A visual ID costs **−20** points in Cold War, −12 in Limited and 0 in Conventional. A site's radar ID costs −10 / −6 / 0.

**Shooting down the plane that ID'd you gives the penalty back.** This was open before; a debrief on 4 Nov confirmed it. Destroying a site likewise takes back its radar ID. In Cold War, though, shooting down an aircraft that *hadn't* ID'd you (and wasn't the mission target) is listed in the debrief as an "unauthorized military target", an ROE violation.

### Taking damage

A hit sets random bits in a damage word, and each bit is a different system:

| Bit | System | Effect |
| --- | --- | --- |
| 0x01 | Threat warning | Missile warning lamp stops working |
| 0x02 | Engine | Throttle capped at 100 − 4 x damage count |
| 0x04 | Flight controls | Random control input every frame: the "rough flying" |
| 0x08 | Autopilot / INS | Autopilot off, waypoint cue gone |
| 0x10 | Bay doors | **Jammed open**: +24 EMV for the rest of the flight |
| 0x20 | Fuel tank | Leaks the damage count in lb every 4 s (one Veteran hit = +75 lb/min) |
| 0x40 | Countermeasures | Both jammers off; decoys fail (flares and chaff still work) |
| 0x80 | (none) | Rolled, but nothing tests it |

The damage count starts at 2 and rises by opp + 1 per hit (Elite: +4). One hit at Elite usually ends the mission in practice. A count over 8 makes stalls drop the nose twice as fast. Bits repeat, so a second hit may hurt nothing new.

Each hit rolls opp + 1 random bits, so the chance that one hit jams the bay, or starts a leak, is **33% at Veteran and 41% at Elite** (each). A leak burns an extra 15 x damage count lb per game minute: 75 after one Veteran hit, 90 after one Elite hit.

### Why friendly aircraft are worthless

The only friendly type in any theater is the **F-18 Hornet**. The last four aircraft slots are always F-18s, and the enemy launch code skips them. The F-18's record has **no radar and no weapon**, so it can't detect anything, can't fire anything, and can't affect any radar or missile rule. A dogfight it's in is one it can only lose. The F-4E and F-14 in the Gulf are enemies (Iran's). Still open: why F-18s launch and where they fly.

### Evasion methods

Radar first, because unseen beats everything:

- Fly **low** (300 ft or below at Veteran and above), **slow** (\~165-190 kt), **flat** and with the **bay closed**. Leave the radar jammer **off** unless a missile is coming, since it adds EMV.
- Hide in **mountain cells**, which are invisible to everything. Avoid sea, which multiplies the return by 1.5.
- Beam doppler radars, and fly at or away from pulse ones.
- Keep out of **SA-14 cells by day**.

Against a missile in flight:

- **Beyond 8 km, break the launcher's track** (turn to its blind aspect, or get into a rough or mountain cell). The missile goes dumb. One logged SA-10 flew 140 s and missed by 16 km this way.
- **Inside 8 km, use countermeasures.** The F-19 turns at about 0.6°/s at a 20° bank and \~1.9°/s at 45°. Missiles turn 1.4-7°/s, so **you can't out-turn one**.

| Counter | Works against | Notes |
| --- | --- | --- |
| Flare (12 carried; key 1) | IR missiles | Captures a missile with the flare in its 22.5° cone. Keeps capturing after it "expires" |
| Chaff (18; key 2) | Radar missiles | SA-10, SA-12 and SA-N-6 only when you're beaming them |
| Decoy (3; key 5) | Everything | While it lives (48-144 game s), no missile damage and no network alerts |
| IR jammer (key 3) | IR missiles | Beyond burn-through; any range vs AA-2 / SA-N-5 |
| Radar jammer (key 4) | Radar missiles | Beyond burn-through; any range vs SA-2 / SA-5 |

A missile that flies past a flare or chaff it was chasing is destroyed. Running away also works against short missiles: an SA-14 has an effective reach of about 12 km.

### Why can't I find my target on the trackcam?!?!

**B can only pick targets within 45° of where the camera looks.** This is new since the first version: decoded 30 Oct from EGAME and replayed against three logged flights. It applies by day; night is untested.

- **B steps outward by distance.** It moves to the next-farther record inside a ±45° cone around your heading, out to 100 km by day (50 km at night), skipping destroyed ones. In air-to-ground mode the cone includes friendly records and an unnamed "scenery" record. After the farthest it wraps to the nearest.
- **A target more than 45° off the nose can never be selected**, however often you press B. In one logged flight the briefing target sat 97-126° off the nose and B cycled one other record 40 times. In another, the five records in the cone came round in exact distance order.
- **"/" (trackcam ahead) clears the lock**, and on the next frame the camera grabs the nearest record in the cone. Use it as a reset.
- **N isn't "nearest on screen".** It projects your nose line to the ground and locks the 3D object there. Unless that object sits exactly on a target record, you get the unnamed scenery record. Near a SAM site the nose point usually lands on part of the site, which is why N "locks the SAM".
- **The trackcam screen must be up, and you must be in the cockpit view.** With the left screen on the waypoint page, B does nothing.

What works: turn until the target is within 45° of the nose, press /, then press B until the name matches the briefing; the fewer records in the cone, the quicker. One logged case is still unexplained: B never stepped from an SA-14 site to the real target 1° off the nose.

### Missile lock vs the red hexagon

They are two different ranges, and **only the hexagon tells you the missile will arrive**.

- **Lock** happens when the target is near the HUD centre and closer than 56 x R units. R is the weapon's range value. For the Maverick (R 32) that's **28 km**.
- **The hexagon turns red inside 32 x R units**: **16 km** for the Maverick.
- At launch the missile's lifetime is set to the time needed to fly the red-hexagon distance at **top speed**. It starts slower and climbs a little, so a Maverick really reaches only \~14.5-15.5 km. **Fired outside the hexagon, it runs out before the target** and you get "Ineffective" (3 of 3 such shots in testing).
- Rule of thumb: fire the Maverick at 14 km or less. HARM's cue is 10 km. Laser-guided bombs are in range when the distance is under altitude x 5/32 units.
- Inside range, a hit can still fail the effectiveness roll ("Ineffective" 25% of the time for Maverick vs an airplane).

Fire with the HUD lock on. On 3 Nov two Mavericks fired without it (13.5 and 9 km) both missed.

### How to eject safely

**Eject slow and wings level; altitude doesn't matter.** The rule is new since the first version: decoded 28 Oct. Shift+F10 was first used live on 2 Nov, from level flight, and the ejection succeeded.

- **The game rolls once, the moment you press Shift+F10.** S = speed in kt + 5.69 x (|pitch| + |bank|, in degrees), against T = 500 + random(0-299). If S is greater than T, "your attempt to eject failed". So the chance of failing is (S − 500) / 300, kept between 0 and 100%.
- **Level flight is always safe** below 500 kt. At 230 kt the risk starts at about 47° of pitch plus bank: a 60° bank fails 24% of the time, a 90° bank 81%.
- **After a good ejection nothing can kill you.** No crash, missile or ground impact counts while you're in the seat, from any height.
- **Over enemy territory you're captured.** Your score is multiplied by 2/8, you get no medal, and a promotion below Colonel is delayed. Confirmed: 833 points fell to 212. Otherwise the debrief says "Good Bailout". The friendly and neutral multipliers (3/8, 6/8, 4/8 in the table) still aren't matched to territories.
- **Crashing costs no score at all;** only ejecting carries a multiplier. A dead pilot still gets medals and promotions, posthumously, and is marked KIA on the roster.
- The mission counts toward your total either way.

### How to land safely

A landing counts when you stop (≤ 1 kt) in the **runway box** of a friendly base. The box is about ±80 m wide and runs from about 1 km before the base point to 1 km past it; Easy mode makes it bigger. The rules, by landing setting:

- **Sink at touchdown. CORRECTION (8 Nov): the limit is twice what the first version said.** The game's sink figure is 1.69 x kt x sin(pitch − angle of attack). A touchdown fails when kt x sin(pitch − AoA) is over **38 on Realistic or 76 on Easy** (double on a carrier), not 19 / 38.
- **Gear down**, except on No Crashes.
- **Bank** under 17° on Realistic, or 34° on Easy.
- **Touch down outside the box above 50 kt and you crash.** Overrunning the end counts as outside.
- **After you stop, the game waits for a key** (Space) before the debrief.

**How a human does it.** Five hand-flown landings were recorded on 8 Nov, and all five stopped in the box:

- **Approach:** flaps down from the start, \~300 ft level at 40% throttle from \~16 km, gear down at 150-160 kt 4-8 km out, 140-160 kt on final, then a descent of about 200 ft per km from 2 km.
- **Touchdown:** 81-101 kt, 0.2-0.5 km into the box, sinking about half the Realistic limit, **with no flare**.
- **Rollout:** idle at 60-80 ft, brakes in the last 50-120 ft, 0.14-0.48 km to stop, within 3 units of the centreline.
- **The keys are position controls:** a tap of pitch or roll moves the nose or the bank by a step, and it stays there.

**Carriers** (decoded and flown 3 Nov):

- **The deck reads 128 ft** on the altimeter.
- **Takeoff:** you start with the brakes on. Full throttle, flaps down, then brakes off.
- **The arrestor wire** stops you instantly if you're on the deck above 80 kt, 16-20 units short of the carrier point, heading within 45° of the takeoff direction. The catch window is narrower than one frame's travel, so it can be missed; brake anyway.
- **The autopilot's one carrier landing** stopped with only 9 units of deck to spare.

## Debrief

### How does scoring work?

There's no running score during the flight. The game keeps a **flight log** (a 6-byte record per event), and the debrief replays it. The **base score** is the sum of those events. Then six multipliers apply, each in eighths. Decoded from END.EXE and confirmed on live debriefs: one rating of 1,042 is reproduced exactly.

**Base points**, by war level (Cold / Limited / Conventional):

| Event | Points |
| --- | --- |
| Every 64 s spent in an enemy cell | +1 / +1 every 4th sample / 0 |
| Primary objective done | +140 / +120 / +100 |
| Secondary objective | +70, or +35 if the primary is also done |
| Ground kill | 0 / 1-9 / 3-18, by target type |
| Air kill | 0 / 3 / 6 (up to 12) |
| Destroying anything in a friendly or neutral cell | −25 |
| Visual ID by an aircraft | −20 / −12 / 0 |
| Radar ID by a site | −10 / −6 / 0 |

A negative running total is reset to 0 at takeoff and at the end. **In Cold War, time behind enemy lines is the score.** One visual ID wipes out 20 minutes of it, and kills earn nothing.

**Multipliers** (x n/8):

| Factor | Values |
| --- | --- |
| Theater | Libya 8, Persian Gulf 10, North Cape 12, Central Europe 13 |
| Mission setup | Air-to-air 8, Strike 9 |
| Opponents | Green 8, Regular 11, Veteran 14, Elite 17 |
| Landing setting | No Crashes 5, Easy 8, Realistic 10 |
| Fuel Estimate (= route length) | 7,000 lb+ x9, 9,000+ x10, 11,500+ x11 |
| Ejected in enemy territory | x2 |

Worked example (Central Europe, Strike, Veteran, Realistic, \~572 km route): photo primary 140 + secondary 35 + 57 enemy samples = 232 base, x13/8 x9/8 x14/8 x10/8 x9/8 = **1,042**. At the top settings one minute behind the lines is worth about 6.7 points. A crash costs nothing; only ejecting does.

**New since the first version** (4 Nov):

- **Intercept primaries** (missions 47-55) are completed by shooting down the target aircraft, which is always the first aircraft slot. The kill is logged with the objective flag and sets the primary done. Confirmed live: a Tu-95 downed with one AMRAAM at 11.5 km. It takes off near your own side of the map, not at the briefed place.
- **Kill an aircraft that ID'd you and the ID penalty comes back.**
- **In Cold War other air kills score 0, and the debrief lists them as "unauthorized military targets".**
- One intercept debrief rated 801, which the formula above doesn't reproduce yet; the multipliers for that flight weren't all known.

### How are medals handed out?

**At most one medal per mission, decided by that mission's score.** The game checks from the top down. Each repeat of a medal needs a higher score:

| Medal | Score needed |
| --- | --- |
| Medal of Honor | over 1,200 (once per career) |
| Air Force Cross | 900 x (crosses held + 1) |
| Silver Star | 600 x (stars held + 1) |
| Distinguished Flying Cross | 300 x (DFCs held + 1) |
| Airman's Medal | 100 x (held + 1), at most 9 |

- **Captured: no medal.** The commander "will not recommend you".
- **Purple Heart:** once per career, even when captured. Needs a damage count over 6 with both the flight-controls and autopilot bits set.
- **Ribbons** come from the number of missions flown, training excluded. **Short Tour** is 5-9 missions and **Long Tour** 10+. **Longevity** is 30-59 and **Longevity with Gold Cluster** 60+.
- **Combat Readiness Ribbon:** once, for a training mission with an objective done.
- Training missions score 0, so they never earn medals.

### How do promotions work?

**At most one rank per mission.** To move up from rank r you need all three: a career total, a mission count and an average score. The total already includes this mission.

| From → to | Career total | Missions | Average per mission |
| --- | --- | --- | --- |
| 2nd Lt → 1st Lt | 300 | 2 | 100 |
| 1st Lt → Captain | 1,125 | 5 | 150 |
| Captain → Major | 3,000 | 10 | 200 |
| Major → Lt Col | 7,000 | 20 | 250 |
| Lt Col → Colonel | 16,000 | 40 | 280 |
| Colonel → Brig Gen | 27,720 | 99 | 280 |

- **Brigadier General can only come on exactly the 99th mission**, the retirement mission.
- **Captured below Colonel:** the promotion is delayed, but can still come on a later mission.
- **Dead pilots are still promoted**, posthumously.
- **Every non-training mission counts** toward the mission total, including death and capture. That drags the average down: a bad flight hurts promotions as well as medals.

## Other

### How the maps work

Each theater (Libya, Persian Gulf, North Cape, Central Europe) is one .WLD file plus three 3D terrain files. The .WLD holds three things:

- **Place records** (16 bytes each): name, position, type, and the radar code for SAM sites and ship slots.
- **A target-category table** saying which mission types each kind of object can be.
- **A 16x16 territory grid of 32 km cells** (512 km square). This grid drives more of the game than anything you can see. Each cell's byte holds three fields:
  - **Side** (friendly / neutral / enemy), used for scoring, kill penalties and capture.
  - **Terrain clutter** (mountain / rough / flat / sea), the only terrain the radar code knows about.
  - **An SA-14 bit**, marking cells that spawn shoulder-fired missiles by day.

Distances use the octagonal approximation max + min/2 (64 units per km), and every panel distance matches it. The flight plan has 4 waypoints; waypoint 1 is the midpoint of the takeoff-to-primary leg. On the MAP display, **each radar pulse that sees you at least poorly is drawn as a pink expanding ring**, so the rings show which site is painting you. Pulses that miss draw nothing.

Airbases are few outside Europe: Persian Gulf has 5, North Cape 3 (Lakselv, Kautokeino, Gallivare), and Libya only Sigonella. The large rectangular clouds in the Gulf and Libya are 3D boxes 96 x 80 km wide that reach 8,192 ft. Open: whether flying into one counts as a crash.

**Real-world scale and sides** (fitted 3-7 Nov against real coordinates and the 1988 borders):

- **North is up, and y increases southward.** The map squeezes real geography about **2.2 : 1**: Berlin-Warsaw is 256 game km against 520 real. Places sit on a 32 km lattice, so a city can be up to ±35 real km off.
- **The territory grid is a hand-painted 1988 map,** correct to within a cell. Friendly is NATO plus the West's neutrals (Austria, Sweden, Switzerland); enemy is the Warsaw Pact, Libya, Iran and Iraq.
- **"Neutral" is mostly sea.** Some Gulf coastal cells are neutral too, including Bahrain's, a home base: a kill there costs 25.
- **A fourth value marks Finland, Kuwait and Oman.** What it does isn't decoded.
- **Every SAM site in all four theaters is in an enemy cell.**
- **Enemy airbases** are fixed per theater (nine in Central Europe and the Gulf, ten in North Cape). Which aircraft each hosts is drawn per mission (see enemy planes).

### Mountains

**The altimeter lies near mountains.** All land and sea sit at one level, and altitude is height above that flat world. Mountains are 3D solids standing on it, and the altimeter never shows them. You crash when you're inside a solid, which is why crashes look like "500 ft at impact". Edges are fuzzy, so near misses can clip through. Five of six logged crashes were inside decoded solids; the sixth wasn't terrain.

| Theater | Highest terrain |
| --- | --- |
| Central Europe (Alps) | 9,216-12,288 ft |
| Libya, Persian Gulf | 8,192 ft |
| North Cape (Finnmark, Khibiny) | 6,144 ft |

The Gulf also has \~140 small knolls of 256-384 ft. They're a real obstacle if you fly at 250 ft.

**Radar masking comes from the cell, not the ridge.** The radar code has no line-of-sight test. A 32 km cell marked "mountain" makes you invisible to every radar, ground or air. A ridge between you and a site in a flat cell does nothing. Climbing over mountains only raises your EMV. The repo's planner routes around them at constant low altitude.

The mountain solids follow real ranges as stylised diamonds:

- **Central Europe:** the Alps, the Erzgebirge and Sudetes, the Carpathians.
- **North Cape:** the Scandes and the Khibiny.
- **Libya:** the Jebel Nafusa and the Jebel Akhdar.
- **Gulf:** the Zagros.

Heights weren't squeezed the way distances were, so the game's mountains are about **twice as steep** as the real ones.

**Targets can be solid too.** Two photo runs at \~250 ft crashed "into that hill" next to a Tank Farm with no terrain there; the solid was most likely the Tank Farm's own model. A pass at 314 ft cleared one.

### The difficulty levels

Three separate settings, each with its own score multiplier:

- **Opponents (Green / Regular / Veteran / Elite)** is the big one. Score x8 / 11 / 14 / 17 (in eighths). It also changes:
  - **Your EMV:** the altitude term scales with level, so you show up \~1.7-2x as strongly at Veteran as at Green.
  - **Radar power:** every site's return gets +2 per level.
  - **Alert gain** per sighting.
  - **How many missiles can home on you at once** (up to opp; Green gets far fewer launches).
  - **Missile turn rate** limits.
  - **Jammer burn-through:** 6 / 10 / 14 / 18 km.
  - **Damage per hit:** opp + 1 bits.
  - **Flare and chaff life:** 18 / 14 / 10 / 6 game seconds.
  - **Fighter minimum launch range:** 8 / 6 / 4 / 2 km.
  - **Your bomb and gun kill radius:** divided by opp + 2, so tighter at higher levels.
  - **The photo window:** (8 − 2 x opp) x 64 units.
  - **Self-damage from your own bombs:** none at Green.
- **War level (Cold / Limited / Conventional)** changes what is scored (see Debrief) and which missions can be drawn. It also feeds alert gain through the (war + opp) term. In every logged flight it was Cold War, so its effect on radar is only decoded, not seen.
- **Landing (No Crashes / Easy / Realistic)** sets the touchdown limits and the runway box size. No Crashes forgives ground contact if the damage count is ≤ 4 and you have fuel. Score x5 / 8 / 10.

What difficulty does **not** change: fuel burn, the flight model and weapon loads.

Found since the first version:

- **Also scaled by opponent level:**
  - **Enemy patrols:** they head within 90° of you at Green, 67.5° at Regular, 45° at Veteran and 22.5° at Elite.
  - **The SA-14 launch chance at each 32 s check:** about 21%, 56%, 80% and 95%. This is derived from the spawn rule, and the 57 Veteran launches logged fit it.
- **Not scaled by opponent level:**
  - How many fighters launch: the airbase draw and the launch windows ignore it.
  - The ejection roll.
- **The war level** also sets how often reserve fighters get a launch window: every 256 / 512 / 1,024 game s for Cold / Limited / Conventional.

### The pilot roster

ROSTER.FIL holds **10 pilot slots of 80 bytes each**, plus a 2-byte header that names the active pilot. Each record stores:

- Name, rank, and the Purple Heart and Medal of Honor flags.
- Counts of each other medal and the four ribbons.
- Best mission score, last mission score and the career total.
- Missions flown, and the pilot's chosen theater, war level, setup, opponents and landing settings.

All the award logic is in END.EXE; the file only stores results. Only START reads or writes it, with **no checksum, magic number or size check**, so hand edits are safe. Pressing Esc on the duty roster **erases a pilot**. Open: two record fields are unidentified, and the repo doesn't say what happens to a dead or captured pilot's slot afterwards.

**New pilots sit an aircraft-recognition exam** (START's copy protection, decoded 16 Nov). The game shows one of 20 silhouettes at random and you pick its name from a list. It runs once per pilot; a pilot who fails is discarded as "Failed ID". In our copy (v435.04) the check was bypassed in the shipped START.EXE (it always scored "Correct"). `research/scripts/airid_quiz.py` turns it back on and makes a PDF guide of the 20 pictures. It hasn't been tested in a live game yet.

**Dead pilots stay on the roster as KIA.** The mission loop revived one by editing ROSTER.FIL and START's memory.
