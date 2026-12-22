# Weapons

Ordnance vs target strength, weapon release and blast damage, photo/lock/guidance and guns (EGAME). Moved verbatim from FINDINGS.md on 2026-10-25 (WP-9); see [the index](../../FINDINGS.md).

## Ordnance vs target strength — decoded from EGAME.EXE (2026-10-17)

`python -m f19.rules.weapons` prints all of this from the game files. EGAME DGROUP = image 0x1ecf0 after
`python -m f19.gamedata.exe` (START has the same tables at its own DS).
- **Missile/bomb specs** (18 B: name[8], u16 range?, speed?, mode, agility?, flags?), indexed by `spec`:
  0x16 AIM120, 0x17 AIM-9, 0x18 HARM, 0x19 Penguin, 0x1a Harpoon, 0x1b AGM-65, **0x1c LGBOMB, 0x1d RTBOMB,
  0x1e FFBOMB** (laser-guided / retarded / free-fall), plus the enemy SA-x/AA-x entries.
- **Loadout catalog** (20 x 26 B: short[10], long[12], u16 spec, u16 qty), weapon index 0-19: AIM-9M, AIM-120,
  HARM, Penguin, Harpoon, Maverick, GBU-12, Rockeye, Durandal, Mk82 Slick, Mk82 Snakeye, Rockeye II, Fireeye,
  Fuel-Air, IN Cluster, Minelets, Camera, Extra Fuel, Guns, Special. No damage field anywhere.
- **Effectiveness matrix** ds:5106, int8 [20 weapons][13 categories], right after the catalog.
  missileTargetCompat = code 0x91ae: `matrix[w*13 + (cat[class & 0x7f] & 0xf)]`. Target table ds:80AA,
  16-B records in .WLD order (class at +0xE, destroyed = byte +8 bit 0x80). Category table ds:95D2.
- **Target category** = .WLD 100-B table (just before the territory grid) indexed by name id of the
  type (= class & 0x7f); low nibble = category, 0x10 = flag (airbases, bridges, planes, camps, Sub Pen...).
  Categories: 1 AirStrip/Cargo Ship, 2 SAM Radar/Typhoon, 3 Mobile SAM, 4 Bridge/OTH/LPAR radar, 5 AirBase,
  6 AirPlane/Refinery, 7 Tank Farm/Camp, 8 Hangar, 9 HQ, 10 CV Kremlin, 12 boats, 13 SA/SS-20 missile,
  14 Oil Rig, 15 Nuclear Plant; 0 everything else (Sub Pen, Depot, Tower, Buildings, Destroyer, carriers).
  **13-15 overflow** the 13-column row and read the next weapon's row (no bounds check).
- **All three ground-kill paths are gated by the matrix** (destroyGroundTarget 0x77c3 has no other caller);
  v = matrix value, opp = opponent level (ds:4EF0 = gameData+0x3e):
  - bombs (spec 0x1c-0x1e), 0x7123: kill if dist(impact, nearest 3D object) < v*64/(opp+2) waypoint units
    (= v/(opp+2) km). The impact snaps to the nearest 3D object; a record at exactly that spot is the victim,
    else a scratch slot with the 3D shape's category (as F-15's findWaypointEntry).
  - missile direct hit, 0x7380: kill if v > random(4), else HUD "Ineffective".
  - guns, 0xb423: kill if dist < v*6/(opp+2).
  - v = 0 -> that weapon can never kill that target. Unlike F-15 SE2, bombs don't bypass the matrix.
- Sub Pen (NC class 0x146, record "Severomorsk" at 21760,13568; none at Murmansk) is category 0: only Maverick 2,
  GBU-12 4, Mk82 Slick 3, Fireeye 2, Fuel-Air 4, IN Cluster 1, guns 3 can kill it.
- **CORRECTION 2026-11-03 (NC flight memlog 1793725491 + disassembly): the weapon category EGAME uses is NOT the table above.** EGAME's
  ds:95D2 (read by missileTargetCompat 0x91ae, and it picks the black HUD box when matrix = 0, cs:B6E4-B7A0) is a *different* 100-byte
  table in the .WLD: **100 bytes at name_start(full) - 557** ("table A"; NC file offset 1214). The table at name_start - 357 ("table C") is
  START's *mission* category (generator, cs:7A94). Table B (- 457) is all zeros in all four theaters. In A the low nibble is the matrix
  column; e.g. NC: Airbase 161 (col 1), HQ 5, TankFarm 138 (10), SA Missile 7, SAM Radar/LPAR 8, Tower/Camp 3, Airplane 2, ships 12
  (Cargo 172, Destroyer/Kennedy 108, Krivak/Typhoon/CV Kremlin 44), **Sub Pen 43 = column 11**. So the category list and the
  "Sub Pen is category 0" lines above are wrong; this also explains HARM = 0 on "SAM Radar" (SAM radar is column 8, HARM 6) and Durandal
  8 on the airbase column 1. Column 11 (Sub Pen): only **Fuel-Air 5** and Fireeye 1 are non-zero; Maverick, GBU-12, Mk82, Rockeye, guns are 0
  -> black box, "Ineffective". Seen live 2026-11-03: Maverick on the Sub Pen (user report: black square, no lock). A bomb then kills if
  impact < v*64/(opp+2) units from the object (Fuel-Air 5: 80 units = 1.25 km at Veteran, 1 km at Elite). Not yet flown: Fuel-Air on the
  Sub Pen. The other lines in this section that give per-category weapon values were derived from table C and need redoing with A.
- (old, superseded) HARM is 0 against SAM Radar (cat 2): it must work some other way (radar shutdown?), not checked yet.
- territory.py bug: GULF.WLD's first name is "Bandar Abbas", so the `[A-Z][a-z]{2,}\0` search lands 7 bytes late
  and the PG grid is shifted (ordnance.py backs up over the multi-word name).

## Weapon release, altitude and blast damage — EGAME (2026-10-17)

- ds:46DA/46DC/46DE/46E0 = heading/pitch/roll/altitude ft (ds:46E0 = phys 0x40250 at this DS).
- Fire routine 0x7a65: refuses only if |roll| > 0x3000 (~67 deg), no ammo, spec 0/-1, or bay closed
  (ds:684C bit 2; message "Bay closed"; extra fuel exempt). **No altitude check.**
- Projectile slots ds:53FC + 0x18*i (player 8-11): +0 X, +2 Y, +4 alt ft, +6 speed (= velocity >> 11),
  +8 heading, +A pitch, +C roll, +E ttl, +10 spec, +12 weapon, +14 locked target, +16 pitch floor.
  Spawned at plane alt - 20 ft. Pitch: missiles and LGBs = plane pitch - 0x1000 (22.5 deg nose-down);
  free-fall (0x1e) keeps the plane's pitch and noses over 0x800/frame-unit to a floor; retarded (0x1d)
  = straight down (0xC000) at speed 1. LGB pitch is kept <= -0x800 (always >= 11 deg down).
- Guided steering 0x6df7: pitch/heading error clamped per update to agility (spec +6) << 8 / << 7;
  enemy missiles get an extra opponent-level clamp. Unlocked missiles never pull up.
- Impact: alt < 0 or terrain -> projectile ends ("<weapon> ground impact" for player missiles).
  Missile proximity uses |dAlt| / 32 + horizontal; bombs kill on horizontal distance only (at ground).
- **Blast damage 0x7185** (after every bomb impact): horizontal dist(plane, impact) + alt_ft/32 < opp*32 ->
  damage via 0x7a0b (opp+1 random damage bits, skipped if ds:684C bit 0x1000). Directly overhead that's
  < 1024 / 2048 / 3072 ft for Regular / Veteran / Elite; never on Green.

## Photo, lock and guidance — EGAME (2026-10-17)

Planner-facing summary: [notes/targeting_for_planner.md](../design/targeting_for_planner.md).
- Briefing blocks in EGAME: ds:8794 + 0x12*k (+0 type, +2 target index), as in START.
- **Photo** (0xba36): camera selected (spec -1), bay open, frame taken (ds:5B18 == 3). For each type-1 block whose
  target == locked ground target ds:5526 and not destroyed: r = range (0xc954, octagonal waypoint units, also sets
  bearing ds:6348); e = atan2(-alt/32, r) (0xd17d, 65536 = 360 deg); pass if
  r + |e - pitch + 0x6ef|/16 + |bearing - heading|/16 < (8 - 2*opp)*64 -> "Target photographed.".
  Boresight mode (ds:684C bit 0x100) picks the target where the nose meets the ground (10 km ahead if not nose-down).
- **HUD lock** (ds:6342, "Missile Lock"): HUD projection 0xc673 stores depth ds:9642 = camDepth >> 3 (negative ahead).
  Ground: target within 0x30 (octagonal px) of the HUD centre and -depth/7 < spec range (+0x8) -> D < 56*R units;
  in-range colour at -depth/4 < R. LGB (class 0x1c): range < alt*5/32 units. Air (class 7, sim objects
  ds:8854 + 0x24*i): -depth/8 < R -> D < R km.
- **Spec table** ds:4C10 + 0x12*spec: +8 range R, +A max speed (>> 6 = speed cap), +C class (7 AAM, 4 HARM,
  5 anti-ship, 6 Maverick, 0x1c/1d/1e bombs), +E agility.
- **Guidance** (0x6af4): projectile speed starts at velocity >> 11 and rises 1 every other frame to max >> 6.
  Classes 4/5/6/0x1c steer to the projectile's own target (+0x14, set at launch for class 6, or class 5 when the
  target has flag 8); without one they search the target table (4: active radars; 5: category & 0xC; 0x1c:
  category & 0xC == 0; 6: any) through the seeker test 0x760c. Nothing depends on the plane after launch.
- **Supply drop:** the canister impact (spec 0x26) within 0x100 units of a type-3 block target before the deadline
  (ds:6630 < ds:9638) -> "Equipment Delivered", else "Bad Drop". Cue "Drop supplies now": on screen and depth > -16.
- **Seeker test** 0x760c: passes if the bearing from projectile to target is within 0x1000 (22.5 deg) of the
  projectile heading. Player classes skip the plane-heading check (class 0 only). No range or elevation limit.
- **Guided aim point** (0x6e75): desired pitch = atan2((target_alt - alt)/32 + range/8, range), i.e. ~7 deg above
  the target line, so missiles loft.
- **Airspeed** kt = ds:7F94 / 27 (ds:855A). Missile start speed = ds:7F94 >> 11 = kt/76.
- **Frame scale** ds:4EFC = (measured frame value + 2)/4, clamped [4 - accel, 15]; halved in time acceleration.
- `python -m f19.rules.weapons release` simulates the low-altitude Maverick sink and the photo windows from these rules.

## Guns — EGAME (2026-10-18, from the disassembly; not yet seen in flight)

Plan built on this: [notes/gun_attack_plan.md](../design/gun_attack_plan.md).
- **Trigger:** key 0x0E08 (Backspace) sets ds:5C6E = 1 ("button 0", OR'd with joystick button 0 in 0xd364); Enter (0x1C0D)
  sets ds:5C70 (button 1). Both are cleared at the start of each key-processing pass (0xd3b0).
- **Spawn** (0x47f4, odd frames only: ds:5520 & 1): if button 0, rounds ds:4EEC > 0 and ds:944A == 0: rounds -= 40/fs,
  slot = (ds:5520 >> 1) mod ds:855E; speed r = 0x70/fs units/frame along the **nose** (ds:46DC pitch, ds:46DA heading):
  vAlt = r*sin(pitch) << 5 (ft), vX/vY from r*cos(pitch) and heading (Y negated); position = player units ds:94EE/94FE
  + one step, alt = ds:46E0 + vAlt - 2. With no trigger the odd-frame slot is cleared. Slots ds:9B88 + 12*i
  (X, Y, alt, vX, vY, vAlt), count ds:855E = clamp(2*fs, 3, 16), +4 more in the loops (other shooters?).
- **Motion:** every frame pos += v. There is no gravity and the plane's velocity isn't added, so the impact is the nose line meeting alt 0.
  Life ~4*fs frames x 112/fs = ~448 units (~7 km) of slant range.
- **Ground impact** (0xb37a: alt < 0): the point goes to ds:94EA/94F6/94FC; 0xc892 snaps to the nearest 3D object (0x11080) and returns
  the target record at exactly that spot, or 0 = a scratch slot with the object's category. If it isn't destroyed, kill when
  octagonal dist(impact, object) < matrix[18][cat]*6/(opp+2) -> 0x77c3 + "<name> destroyed by gunfire". SAM Radar / Mobile SAM
  (v 4): dist <= 11 / 7 / 5 / 3 units for Green / Regular / Veteran / Elite.
- **Flight-tested 2026-10-18 (Leck, Regular, logs/gun/):** Backspace held fires (8 rounds/bullet at fs 5, 10 at fs 4).
  **Velocities are whole units a frame, rounded:** r = 112//fs, k = round(r*sin(-pitch)) units (x32 ft) of descent,
  rh = round(r*cos pitch), vX = round(rh*sin hdg), vY = -round(rh*cos hdg). Impact after n = (alt-2-32k)//(32k) + 2 frames
  at player + n*v (reach n <= 2*slots). gun_probe.ccip() predicted 8 of 8 impacts to 0-3.5 units over -3.7/-15/-24 deg
  dives; the exact nose line was ~140 units off. So pitch only has to sit in a band, range comes in r-unit steps set by
  altitude, and only a heading within ~asin(0.5/rh) (~1-1.3 deg) of N/S/E/W fires with no drift. fs changed 5 -> 4 mid-dive.
  Pull-outs from -15 / -24 deg lost ~125 ft (bottoms 367 / 202 ft).
- **Live 2026-10-19 (Regular):** Wittenberg SA-13 (record 7) killed by a burst landing 6.5 / 1.5 u from its record.
  Wittstock SA-10 (record 16, 11328,12992) survived 20 bullets on its exact X line, all 6-55 u *past* it (three at
  6.5 u). After that run the scratch record 0 held an unnamed object (class 0x21) at (11344,13016), so bullets snapped to
  another site object. The distance test uses the snapped 3D object's own position ([ds:6E58]+4/+8 >> 5), not the record.
  Unresolved: how 0x11080 (far call, not decoded) picks the object. Aim for the record itself (miss <= 3), not the edge.
  ds:94EA is only written while ds:6C54 <= 0 (set to 8 after a kill) and also by enemy gunfire hitting the player
  (IL-76 hits logged at the player's own X/Y).
  Cottbus SA-13 (radar record at 14016,15168) killed on heading ~133-134 deg (diagonal) in a -12..-19 deg dive from ~2000 ft
  at fs 4: the burst clustered 1-40 u around it and a bullet 1 u off killed it (ds:94EA then froze, as the 6C54 cooldown
  predicts). Off-cardinal rounding costs < 0.5 u/frame per axis, so with a steep dive (n ~ 8 frames) it's only ~3-4 u:
  cardinal headings matter for shallow, long shots, not steep ones. Bottom after that pass: 126 ft.
  Impacts also appeared 3.5 u from the Cottbus Mobile SAM record ~400 u from the player with no rounds fired: other
  shooters (the 4 extra slots) write ds:94EA too.
- **Air:** bullets vs sim objects with flag 2: |dX| + |dY| + |dAlt|/32 (octagonal-ish) < (0x17a/fs)/(opp+1) -> "Hit by gunfire" damage.
- Kill points (END 0x4258 [roe][cat], cat = END ds:998A[class & 0x7f] & 0xf, the .WLD 100-B category table read at
  END_decomp.c:132): Limited 2,6,1,1,3,8,2,2,5,3,1,9,4,0,0,0; Conventional 4,12,3,3,6,16,4,5,11,7,3,18,8,0,0,0.
  Before the table: type flag 0x40 or a target in a non-enemy cell -> -25; flag 0x80 -> ds:4222 (-10/-4/+1).

## Air gun kill: Su-27 (2026-11-03, from memlog 1793668947)

Established from the memlog snapshots (ds:40A5C rounds, sim-object slot 2, player ds:94EE/94FE/46E0/46DA); **one kill, one difficulty (Veteran, opp 2), flown by the user** (the nav log is the autopilot's, so how the gun was aimed is not recorded). This is the first evidence that the "Air:" line above is the player's bullets.
- Rounds 650 -> 642 between snapshots 1466.2 and 1467.3 s into the log: **8 rounds = one bullet at fs 5** (see the spawn rule above), a single short burst.
- Su-27 (type 4, slot 2, flags 0x83) was **5.7 km** away, **+1 deg off the nose** (+2 deg to -2 deg across the burst), 650 ft above the plane (1758 ft vs 1106 ft; elevation ~2 deg; plane pitch +2.0 deg), plane ~150 kt, ~1100 ft.
- Time of flight fits the bullet: 16 frames (5.7 km = 365 u at 22.4 u/frame at fs 5); the Su-27's flags went 0x83 -> **0xa3** (bit 0x20) 14 frames after the burst and its altitude then fell 1744 -> 1480 -> 951 -> 93 ft over ~4 s real; the slot cleared (position 0/0 -> ~283 km, alt 12, flags **0x483**, bit 0x400) at the next snapshot. So 0x20 = hit/going down, 0x400 = dead (inferred).
- Hit window at fs 5, Veteran: (0x17a / fs) / (opp + 1) = 25 u = 0.4 km (octagonal, alt term /32). The bullet connected at 5.7 km, inside the ~7 km life.
- NOT established: lead needed against a crossing target (this one was nearly in line: bearing 90, heading 88); fighter speed (snapshot-derived speeds are noisy); hit rate; Elite; whether the autopilot can hold the nose within ~1-2 deg of a fighter in the time the bullet needs. Snapshots are 1-3 s apart, so the exact frame of the hit isn't seen.

## Gun passes against radar: what the logs can and cannot say about exposure (2026-11-03)

Checked while validating `planner/kill_options.py` (report-only kill-versus-avoid):
- **No recorded gun pass at a site has site alerts.** Every memlog with a rounds drop since 2026-10-28 (1793161199 Elite, 1793576342, 1793663695) is a test-fire 60-120 km from any site; the 2026-10-13..14 memlogs have an older layout the readers do not parse, and the 2026-10-18/19 gun_probe CSVs (logs/gun) carry the plane but not the sites. So the exposure of a real pass (pulses seen, alert rise) is **not measured**; it is the radar rule applied to a flown path.
- **The radar rule says (radar.site_return, validated elsewhere against flights):** a PULSE radar (SA-11, SA-13, SA-8) does not see a plane flying straight at it or straight away: Cottbus SA-11 margin -31 head-on at 12 and 7 km and 1500 ft, -40 at 4 km / 800 ft, -50 at 300 ft (30 deg off the bearing: -5, still under the hard threshold of 0, inside the planner's -10 safety margin); side-on **+28 to +45** at the same points. DOPPLER radars (SA-10, SA-12) are the opposite: head-on +13 to +31 at every point of the pass, side-on -6 to -30. So a gun attack on a pulse radar is exposed only in the TURNS (onto the site, back for a second pass, back to the route); on a doppler site it is exposed the whole run-in.
- Untested: the turn rate and bank of the pilot's gun-pass turns (TURN_RATE_DEG_S 3, TURN_BANK_DEG 35 are placeholders), the kill chance per pass, Elite.

## Gun flight: a radar, a Tank Farm and six fighters (2026-11-03, North Cape, Veteran; memlog 1793725491, nav 1793725479)

Established from the memlog (rounds ds:40A5C, target records, sim-object slots), flown by the user while `fly` ran (CM mode only); one flight, Veteran, human-aimed. All 650 rounds went in 5 engagements (the log's first engagement, t+36..92, is two passes: Tank Farm, then radar).
- **Corrected the same day (the user: unsuccessful Tank Farm pass, one radar pass, then the Tank Farm again).** Record 2 = the Murmansk Tank Farm (the secondary, 18872,14032); record 15 = the Murmansk SA-5 radar (18624,14016), 3.9 km further along the same east-west line, so a westbound run at the farm points at the radar next. Three passes, all with `fly` running in CM mode:
  - **Pass 1, Tank Farm, westbound, t+36..72 s: no kill, ~296 rounds.** Fired from 8.2 km at pitch -3.5..-5.7 (the CCIP, `rules.weapons.ccip`, put the impact 3.9-6.1 km SHORT of the farm), then at 3.8-0.8 km at pitch -2.8..+1.1 deg and 70-370 ft: ~136 rounds went out with the nose level or up (pitch >= 0: no impact at all), and the bursts that had an impact straddled the record by 16-36 units (kill radius at Veteran: 6 units).
  - **Pass 2, radar, westbound, t+90..92: killed, 32 rounds (4 bullets).** The game's own impact record (ds:94EA/94F6, read from the memlog) shows a bullet at **(18623,14017), 1.4 units from the radar record**, from the 8-round burst at 171 ft, pitch -5.0, 0.98 km out; the CCIP read at that snapshot said 18619 (5.5 u). One pass, one kill.
  - **Pass 3, Tank Farm, eastbound, t+155..162: killed, 120 rounds (15 bullets).** A 7 s dive at 420-500 kt, 1180 -> 411 ft, pitch -6..-10. The kill bullet landed at **(18867,14032), 5 units past the record** (inside the 6-unit radius) while the CCIP read for that snapshot said 18892 (20 u short). **Corrects an earlier line here that said to aim short of a farm's record point: there is no evidence for that, the kill was 5 u from the record.** (A farm may still be several 3D objects; one flight does not tell.)
  - **Pass 1's best impact missed by ~9 units**: the game's impacts were 19122-19272 (4-6 km short), 18840 (32 u past), 18925-18930 (53-58 short) and **18859-18863 (9-13 u past: just outside the 6-unit radius)**. So the failed pass was within three units of a kill on its best bullets, after ~136 rounds with the nose level or up and ~64 fired at 8 km.
  - So the gun killed in 2 of 3 passes (n = 3, human-aimed; the model's KILL_P is 0.5). The radar's alert stayed 0 all flight (flags 0x4, not "on"), so **the exposure of a pass was not measured**. A destroyed record has its type word zeroed, so it drops out of `gun_pass`'s site list.
  - **CCIP against the game's impact** (the snapshot's impact record is the latest bullet, fired a second or two before the pose read, so these are rough): the kill bursts read 5.5 u and 12-20 u off by CCIP and landed 1.4 u and 5 u off. At 220-490 kt the pose read lags the bullet by 8-20 units, so a CCIP-miss gate set below that (see GunAttack: fire when miss < max(1.5, radius / 2) = 3 u at Veteran) would have withheld every burst of this flight, kills included, while still blocking the 136 level / nose-up rounds (ccip None) and the 4-6 km-short ones. Impact range moves in steps of 22 units (fs 5) with altitude, so at 100-300 ft the dive has to be tuned in altitude and pitch together.
- The autopilot's two Mavericks at the primary (13.5 km, HUD lock 0, pitch +4; 9.0 km, lock 0, pitch +11) both missed and left no weapon for the secondary ("weapon not loaded / empty: skipped"): both were fired unlocked.
- **Six fighters shot down** (two Yak-38, MiG-25 twice in slot 8, Su-27, MiG-31). **Signature: flag bit 0x20 on the sim-object slot = hit (0x3/0xb/0x488b -> 0x23/0x2b/0x48ab); 5-8 s later the slot reads alt ~65400 (below ground) and flags 0x1 / 0x81 = dead; a later 0x403 at 30+ km is a new aircraft in the freed slot.** A hit fighter keeps flying for those seconds, so keep firing and do not break off on the flag.
- **Range and aim of the hits:** every hit shot was within **7 deg of the nose** (mostly <= 3) and the target's elevation within a few degrees of the plane's pitch, at **1.4-6.7 km** (2.4, 1.9, 5.2, 6.2, 6.7, 6.1, 4.4, 5.7, 5.3, 2.5). The misses: an Su-27 at 5.6-7.6 km, 88 rounds, off-nose -11..+7 deg, from t+253: **beyond ~6.5 km nothing connected** (bullet life ~7 km slant, weapons.md above), and a 24-round burst at 5.6 km with the target 11 deg off the nose.
- **Ammunition:** Tank Farm pass 1 ~296 (all wasted) + radar 32 + Tank Farm pass 3 120 + ~200 for six fighters (about 33 each, some wasted at range). 650 rounds is one sortie's worth for this mix; the failed first pass took almost half, which is why ammo goes in bursts only while the CCIP is inside the site.
- **Bank in air-to-air gunnery:** +-40 to 63 deg at 220-320 kt while the target was held in the sight (the ground passes were nearly straight). The pass model's TURN_BANK_DEG 35 is therefore low for turning attacks.
- **Missile defence, same flight (CM mode):** AA-6, SA-10 x2 hit (damage count 5 -> 8 -> 11, throttle cap 68% -> 56%); every flare / decoy / chaff press was logged "no change after 2 s ... NOT confirmed after 3 taps - given up" (store counts 12, 3, 18, 2). Not investigated: the countermeasure confirmation or the key press itself may be wrong while the user was also on the keyboard.
- Untested: the same on Elite; whether a hit needs the target inside a smaller cone at a longer range (the data has no hit between 6.7 and 7.6 km, nor any burst at 6.7-7.6 km at a target inside 3 deg).

## Photo frames that do not count (2026-10-28)

Established from memlogs (no live test of the fix yet). Six frames that counted (flights 1792542533, 1792546698, 1792603394 x2, 1792609731 and one more) were fired with the photo-score model
(`|e - pitch + 9.74|` + heading error + range, units) at 195-216; two that did not count (1793133230 at about 225-240; Prague 1793212799 at 233, bay open the whole time, the event
list holds no type 10) were fired at the relaxed trigger (score < budget - 20 = 236). The model passes both, so either the game's real window is tighter than `(8 - 2 opp) x 64` by roughly 20-40 units or
the model misses a term; **not established**. Prague also had a 3-4 deg heading error (0.4-0.65 km cross-track at the run-in), worth 35-45 units. Fix in `Attack`: keep pressing Enter every
`FRAME_RETRY_S` (1 s) until the event log shows type 10 for the target (bay stays open), give up at the photo point; `Attack.CONFIRM_PHOTO = False` restores one frame. Untested live.

## Intercept missions (types 5-8): the target is sim-object slot 0 and killing it completes the primary (2026-11-04, EGAME disassembly + live look)

How established: `research/analysis/egame_re/egame_all.asm` 0x76b5-0x7a0a (aircraft-destroyed routine and the objective routine), its two callers
(0x7357 missile hit, 0xb2a3 gun hit), plus a read-only look at a live CE Cold War / Veteran mission (52, Tu-95D Bear; memlog-free, 10 samples, `~/f19-data/dumps/airair/`).
No kill has been made yet: everything below about the kill is from code, not seen in flight.

- **Target = sim-object slot 0** (ds:8854 + 0, the same 0x24-byte table as the fighters). Live: slot 0 was type 15 = **Tu-95** (name table ds:49B0 + 32 x 15; types 14-17 are Yak-38, Tu-95, Mi-24, F-5, which `addresses.AIRCRAFT_TYPES` does not list).
  Escorts were separate slots (a MiG-25 flying beside it, an Su-27 circling near it). The briefing block read `(6, 30)`: type 6, target record 30; the record is not the plane.
- **Kill routine 0x76b5(slot):** ignores a slot whose flag 0x20 is already set; otherwise counts the kill against the type (ds:49CE + 32 x type), undoes a Visual ID if flag 0x800 was set (V--), sets flag **0x20** (destroyed), and records **event type 3**
  with target = aircraft type (+0x80 if flag 0x4000, the network-alerted bit). **If the primary's briefing type (ds:8794) is >= 5 and the slot is 0, it calls the objective routine 0x7974(0) and ORs 0x80 into the event type** (the "objective" bit), so the kill of the intercept target is event `0x83`.
- **Objective routine 0x7974(k)** (k 0 primary, 1 secondary): returns 0 if the done bit (0x4000 >> k in ds:684C) is already set; records event 11 only for block types 3 and 4 (supply / landing), so **an intercept writes the type-3 event and no type-11**; sets ds:684C bit **0x4000 (primary, k=0)** or 0x2000 (secondary), shows the "Primary target" / "Second. target" message, ds:486A = **2 (primary)** / 1 (secondary), and 3 when both bits are set. (CORRECTION 2026-11-04: the first draft of this bullet had the primary and secondary bits swapped; the live kill below shows 0x4000 / 486A = 2 for the primary.)
- **Gun (0xb1aa):** one bullet inside the air hit radius kills outright, no hit points: any sim-object with flag 0x2 set, test as in the Su-27 section above. So slot 0 dies to the first bullet that gets inside `0x17A // (4 fs + 8) // (opp + 1)`.
- **Missile (0x7357):** a player projectile whose class is 7 (air) calls the same routine on its locked slot (bp-0x14). Not traced further: the proximity radius and the lock rules for air targets are still the ones in the Air-to-air entries above; untested on the Tu-95.
- **Score (Cold War, END):** the kill pays 0 (AIR_KILL_POINTS), but the type-3 event carries the primary flag, so the primary bonus applies. Which of END's +140 / +120 / +100 steps type 3 gets was not re-checked here.
- **Live (mission 52):** the Tu-95 flew east toward Tabor at roughly 0.67 of our 355 kt, climbing about 5 ft per game second from 970 ft. Its speed field was not read; this is the ratio of distance moved per tick.
- **Untested / open:** that a gun or AIM kill of slot 0 really ends with event 0x83 and the primary done bit; what the Tu-95 does if hit but not killed or if it is alerted; whether types 7 and 8 use slot 0 as well (the code only tests `ds:8794 >= 5`, so it should); the deadline's effect (types 5/6) on completion, not found in this pass.

### Live confirmation: Tu-95 shot down with one missile (2026-11-04, CE mission 52, Cold War, Veteran; passive watch `~/f19-data/dumps/airair/watch.jsonl`)
- Weapon index 1 (the loadout's first entry, count 3 -> 2), station 0, fired at **5.1 km** range, 10.4k ft, ~300 kt, target ~1000 ft above (11.4k ft), HUD lock 1 for ~1.5 s before the launch (event 4, clock 532).
  Kill 6 s of watch time later at 4.25 km (the plane was closing at ~1 km per 3 s): sim-object slot 0 flags `0x07 -> 0x17 (at launch) -> 0x37` (**0x20 = destroyed**), event list gained `(3, 0x80, 15)`: **type 3, objective bit, target = aircraft type 15 (Tu-95)**, as decoded.
- **ds:684C went 0x0003 -> 0x4003 (primary done) and ds:486A 0 -> 2.** No type-11 event. The prediction above holds; the bit assignment was corrected.
- Not measured: the score/debrief, whether the escort MiG-25 / Su-27 reacted, and the mission end. The Tu-95 flew at 11-12k ft, not the ~1000 ft of the first look: it climbs a long way after it passes the mid-route (971 ft at the first look, 11.4k ft at the kill a few minutes later).
- The ROE is Cold War (ds:4EF2 = 0): the kill itself pays 0 air-kill points, but per the user (2026-11-04) it is not penalised in Cold War and is scored as the primary mission. The debrief was not read.

### Intercept target at mission start: the Tu-95 spawns next to our base (2026-11-04, second run of CE mission 52, Cold War / Veteran; `~/f19-data/dumps/airair/1104_201050/`, passive `research/scripts/watch_target.py`, 189 one-second rows)
- **Slot 0 exists from the first sample (clock 3, mission start).** It spawns at **(7364, 27402), alt ~50 ft, within 1 km of Nurnberg (7360, 27456)** (CE.WLD, cls 318, flags 0x400), 30 km east of our takeoff at Neuberg and **not at the briefed place (Tabor, 162 km east)**. Takeoff-like start: pitch +22.5 deg (0x1000), heading ~354 deg (north), then a right turn through ~30 deg to ~east in the first 30 s, then a nearly straight line east (y 26883-26998 over 1000 units).
- **Speed and climb:** about 0.53 of our speed at the time (455 kt shown) = **~240 kt**; alt 51 ft -> 1583 ft in 134 clock ticks (268 game s), ~6 ft per game s, and it was 11.4k ft in the first run, so it keeps climbing. The deadline (10:45, 30 min after the 10:15 start) over the 162 km straight line from Nurnberg implies only ~175 kt average: START's arrival estimate is not simply distance / the cruise speed we measured (not worked out; open).
- **Raw slot fields (hypotheses, from the hex only):** +6 u32 ~ X in 1/32 units (matches x), +0xA u32 ~ Y in 1/32 units, +0xE u16 heading (0 = north-ish: 0xFC00 at spawn), +0x10 u16 ~320-350 (speed? falls slowly while it climbs), +0x12 u16 pitch (0x1000 climbing). Not verified against the code.
- **Our intercept:** takeoff clock 3 -> missile launch at **clock 128 from 11.5 km** (HUD lock 1 from at least 11.9 km, we at 513 ft, target 1489 ft) -> **kill at clock 137 at 9.8 km** (event `(3, 0x80, 15)`, ds:684C 0x4003, ds:486A 2, as predicted). 125 clock ticks = ~250 game s (~100 real s) from start. The AIM-120 count went 3 -> 2 (loadout entry 1).
- **After the kill:** slot 0 stays visible and falls (alt 1583 -> 1107 -> 724 -> 230), then the slot is cleared (flags 0, alt -39) 4 clock ticks after impact. A **Visual ID of an Su-27 (type 4) was logged 3 ticks after the kill** (event `(6, 0, 4)`, -20 at Cold War): the escorts were in the area.
- **Open:** where the Tu-95 turns for Tabor (it was killed 30 km into a ~160 km route), its route in a run where it is not shot down, and whether types 5/7/8 spawn the same way.

## The loop's first Maverick "miss" was an Ineffective hit (2026-11-07)

Established from memlog 1794021205 (projectile slot 11, target record 2) and the CE .WLD table A; Veteran, CE, the Radom AirPlane.
- Shot 1 at 13.4 km (HUD lock 1, level at 227 ft): the missile stayed locked on record 2, lofted to ~1240 ft and ended **4 units from
  the record at 110 ft with ~300 frames of ttl left**: it reached the target, so it was neither out of range nor unlocked. Target alive:
  the hit lost the matrix roll ("Ineffective"). Shot 2 at 9.0 km ended 0 units from it and killed it.
- **Matrix values in CE (table A column, EGAME matrix):** AirPlane (name id 84) column 2: **Maverick 2** (kill if 2 > random(4):
  ~50 %), gun 4. Tank Farm (id 30) column 10: Maverick 4 (always), gun 5. SAM Radar column 8: Maverick 4, gun 3. Mobile SAM column 7:
  Maverick 3, gun 4. HQ column 5: Maverick 4, gun 2. AirBase column 1: Maverick 0, gun 0 (neither can kill it).
  Computed by `rules.weapons.compat` on `gamedata.wld` table A (name_start - 557), the corrected table above.
- Consequence: an AirPlane primary can take both Mavericks. Rule (user, 2026-11-07): no spare missiles; a Maverick target left alive
  with no Maverick loaded is handed to GunAttack (`Arbiter.gun_fallback`). Checked offline only (the replay of this flight queues the
  Katowice Tank Farm for the gun); not flown.

## Gun value per mission target class (2026-11-11)
Computed with `rules.weapons.gun_value(theater, name)` from .WLD category table A (name_start(full) - 557; not the generator's table C that `gamedata.wld.categories` reads), matrix row 20 mm (index 18). Offline, from the tables only; no gun kill at these classes flown except the radar and Tank Farm passes above.
- **Gun can never kill (value 0): AirBase, Bridge (mission 46), Sub Pen (NC, mission 35)**, and the Cargo Ship/Airstrip-type col 1 names. Every other destroy target has gun >= 2.
- Gun value (kill if the impact is within v*6/(opp+2) units, 64/km; Veteran: v 3 = 4 u ~62 m, v 4 = 6 u, v 5 = 7 u ~109 m): Tank Farm / Refinery / Oil Well / Oil Rig (LB) 5; AirPlane, Depot, Camp, Village, Tower, SA/Mobile SAM 4; SAM Radar, OTH / LPAR Radar, ships (missile boat, destroyer, carrier, Typhoon) 3; HQ, Nuclear Plant, Tank 2; Oil Rig (PG) 4.
- So the hardest gun targets are the radars and ships (v 3). A one-pass gun mission needs the aim inside ~60 m at Veteran.
- `f19.cli.loop --gun` rejects and re-deals missions whose targets the gun can't kill (`loop.gun_blind`).

## Gun passes flown by hand at a Tank Farm (2026-11-12, CE, Veteran, fs 5; memlog 1794536023, nav 1794536011 `--no-keys`)
Five passes at one Tank Farm (record 1, 17216,22064; its 3D object 17216,22080; gun value 5, kill radius 7 u ~110 m at Veteran), each started from a save state
~15-20 km out at 330 kt / ~400-590 ft. **Kill = record 1 word +8 becomes 0x80** (the record's type word stays 61; the scratch record 0 only shows the impact snapped to the farm's object).
Flown by the user with the keyboard; the recorder sent no keys. Memlog is ~1 snapshot/s, so impact points are not resolved (the gun impact is not in the snapshot).

| pass | sens | result | dive set | fired (range, alt) | rounds | min alt | recovery |
|---|---|---|---|---|---|---|---|
| 1 | 1 | miss | -2 -> -5 deg in steps, from 554 ft at 4.0 km | 3.4 -> 0.8 km, 487 -> 87 ft | 152 | 69 ft | +8.5 deg 1 s after |
| 2 | 1 | miss | -0.3 -> -4.2, from 518 ft at 3.7 km | 3.1 -> 0.75 km, 456 -> 117 ft | 120 | 79 ft | +5.6 |
| 3 | 2 | **kill** | one tap to -6.5 deg at 2.7 km, 512 ft | 2.4 -> 1.9 km, 432 -> 333 ft | 40 | 333 ft | +5.3 at 1.6 km |
| 4 | 2 | **kill** | one tap to -4.5 at 3.1 km, 579 ft | 2.8 -> 1.7 km, 519 -> 288 ft | 64 | 258 ft | +2.9 at 1.4 km |
| 5 | 2 | **kill** | level ~430 ft at 290 kt, then -2 -> -5.5 in steps | 2.8 -> 0.9 km, 380 -> 112 ft | 88 | 70 ft | +7.2 at 0.26 km |

- **The regime that kills is shallow and fast, not the 12 deg / 1500 ft dive `GunAttack` is built on:** 330-360 kt, 400-580 ft, -4.5 to -6.5 deg, burst of 40-90 rounds from ~2.5 km, level-out above 250 ft (passes 3, 4) or a low pop-up (5). The CCIP formula in this file holds: pass 3 at 2.14 km, 374 ft, -4.7 deg -> D = 141 u ahead (target 137 u).
- **Sensitivity is the lever (user's finding, supported by the log):** pitch change per second of key: sens 1 held ~3.5 deg/s in a pull, taps 0.8-1.7 deg; sens 2 one tap -5 to -6.3 deg, pop-ups +7-8 deg/s; sens 3 ~8 deg/s (n = 4). At sens 1 you cannot get the nose to -5 and back in the ~1 s the pass allows, which is why passes 1-2 spread 120-150 rounds over 2.5 km and missed. **`GunAttack.PITCH_RATE` = 6 deg/s "UNTESTED at sens 1" is wrong for sens 1 (~1-3.5 deg/s held) and about right only at sens 2.**
- Connection to the 2026-11-11 fatal pass (nav 1794449846): the autopilot's pull assumed a pitch rate it did not have at sens 1 and started it at 481 ft at 291 kt, sink 140 ft/s.
- Open: the impact point of each burst (needs a recorder at game rate or the gun impact in the snapshot), the per-tap step at sens 2/3 in degrees (the 1 Hz samples bound it), and any pass against a radar or at Elite.
- **2026-11-12: `GunAttack` rewritten from these passes** (`pilot/phases/gun_attack.py`; docstring has the state list). Run-in 450 ft / 300 kt at sensitivity 1, `Command.sens = 2` (new field; Loops press Ins, the heading / altitude holds stay off at any level but 1, the arbiter lets a gun pass through at level 2) ~45 u before the push point, one fixed shallow band (k = 2 at fs 5, ~-5 deg, no band steeper than -9 deg), fire while the CCIP impact is 45 u short .. 40 u long and 2 radii across (max 130 rounds a pass), pull at max(280 ft, 250 ft + 1 s of sink) / < 3.5 s to the ground / impact past the target (`Command.guard_off` keeps the SinkGuard out of the dive), back to level 1 in the check state. Tested only on the synthetic closed loop (`test_gun_attack_flies`), the Loops / SinkGuard unit tests and the arbiter gate; **not flown**. Untested live: the Ins 1 -> 2 timing (SENS_LEAD_U), Controls' 6 deg/s tap size at level 2, the pull-up at 300 kt, how the 2 -> 3 -> 1 Ins cycle behaves after a pop-up, and anything with fighters about (FighterWatch heading changes do not work at level 2).

### First autopilot gun pass (2026-11-12, nav 1794539037, memlog 1794539048; same Tank Farm, record 1) - missed, then the plane was shot down
Diagnosis from the memlog (CCIP along / cross vs the target at (17216,22064)) and the nav csv:
- **Pass 1 ran as designed up to the dive:** run-in, Ins 1 -> 2 about 3.7 km out (done in ~1.4 s), dive set, pull-up, Ins 2 -> 3 -> 1 after (1.5 s per press). The Ins cycle works.
- **Why it missed:** (1) the dive was SET late: the pitch went +1.9 -> -6.2 deg over 2.4 s (3 ticks of 0.8 s, taps capped at 0.5 s at Controls' 6 deg/s), so the impact was 18 u long when it arrived; (2) the pull came after ~1 s of fire (16 rounds) at ~340 ft: the trigger counted the sink twice (HARD_FLOOR + 1 s of sink, then the predicted altitude one tick ahead), i.e. it pulled at ~380 ft where the hand-flown passes pulled at 288-333 ft, so the impact never walked back through the target (it needs ~3 s of sink = ~240 ft above the floor: the kill passes dived from 512-579 ft, not 450); (3) heading error: the level-1 hold left +1.0 deg, a constant ~5 u lateral miss with a kill radius of 6 u, and at level 2 nothing corrects it.
- **Why it died:** after the miss the attack sat in extend / turn for 230 s while an Su-27, SA-11 / SA-12 sites and a visual ID were all active (the save state is inside a defended area); damage count 17, throttle cap 32 %, speed 140 kt, SINK GUARD fought the sink into the ground. The gun logic did not fly it into the ground; the combat did, and the phase never gave up.
- **Fixed 2026-11-12 (not flown):** RUN_FT 450 -> 580; push point includes SETTLE_S x speed of closure; level-2 taps sized at 11 deg/s (`Command.pitch_rate`); pull when the altitude one tick ahead is under 260 ft (no double count); heading trim integrator and 1 deg alignment gate at the sensitivity point (1.5 deg at the push); extend / turn give up after 120 s.
