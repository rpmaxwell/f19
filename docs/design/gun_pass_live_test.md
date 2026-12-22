# Live test: measure a gun pass at a radar site (planned 2026-11-03, not flown)

Why: `planner/kill_options.py` prices a gun attack from the radar rule applied to a flown path. No recorded pass has site alerts
([weapons.md, "Gun passes against radar"](../game/weapons.md)), so three inputs are guesses: the pilot's turn rate and bank in a pass
(`TURN_RATE_DEG_S` 3, `TURN_BANK_DEG` 35), the kill chance per pass (`KILL_P` 0.5) and the exposure itself (pulse radars unseen head-on,
seen side-on; doppler the reverse). Veteran is the default; Elite is untested.

Rules for this test (CLAUDE.md): the user asks for each flight and watches it; nothing sends keys until then; stop key-sending runs with SIGINT.
The automation port serves one client, so no HUD or probe while `fly` is connected.

## Stage 0: passive recording of a pass flown by hand (no keys sent)
`uv run python -m f19.cli.fly --route <plan>/route.json --no-keys --memlog` while the user flies the pass. It reads and logs only. This gives the real
turn path, the real site alerts and the kill with zero automation risk, and it is the cheapest way to settle the three guesses.
- Site pair: the Kolobrzeg plan (`ce_kolobrzeg_1102_2127`) passes **Cottbus SA-11** (pulse) at 13 km and **Grossenhaim SA-10** (doppler) at 13 km.
  One mission, one of each type. Check with `python -m f19.cli.read_mission` that both are live records before the flight.
- Use a **training** mission if its sites are live (not checked), else any mission: the test needs the game's mechanics, and a kill costs nothing
  in Cold War beyond the score. Veteran.
- The user flies: one pass at the pulse site, one at the doppler site; if the first misses, re-attack (that is the second-pass data).
- Record by hand: what the user did (turn tightness, sensitivity setting) and whether the site died.

## Stage 1: the autopilot's pass (only once stage 0 has run and the replay is clean)
1. Offline: `fly --replay <a recorded route flight> --dry-run --strafe nearest --quiet`: the queue, the entry geometry, no keys.
2. The two UNTESTED items in `GunAttack` first, on the ground or in a level hold: pitch rate per held key at sensitivity 1, and whether a held Backspace
   repeats through the socket (the phase falls back to a fresh press per cycle).
3. Live from a save state airborne ~40 km before the site: `fly --route R --auto --hdg --alt 450 --strafe <record> --memlog --missile-watch act`.
   Abort and take over if the alert goes above 0xC0 (launch possible), a held key does not release, or the plane is under 450 ft nose-down.

## What to read out afterwards
Per pass, from the memlog (site record alert +0x0A, player pose, rounds ds:40A5C) and the nav csv:
- site alert and pulse count through the pass, and the model's margin at each snapshot (`site_return`): do the pulses match the aspect rule?
- turn rate (deg/s) and bank in the turn onto the site, the turn back and the exit; the pass speed; the slant range at the first and last bullet;
- rounds used, bullets in the kill radius, killed on which pass, time from first turn to exit.
`python -m f19.cli.memlog_checks gun-pass <run> [--km=15 --before=40 --after=15]` (built 2026-11-03, `cli/gun_pass.py`) prints exactly this per snapshot around
each rounds drop: range, alt, speed, bank, turn rate, the site's bearing off the nose, its alert and the alert rises, the model margin, rounds; then a
summary per site (highest alert, alert rises, snapshots the model calls seen, dead or alive). Checked on the 2026-11-02 Su-27 flight (memlog 1793668947).

## What changes afterwards
- Replace the placeholder turn rate / bank / pass speed in `kill_options.py` with the measured ones and put the numbers in `weapons.md`.
- Replace `KILL_P` with the measured kill rate (n is small: say so).
- If the measured exposure matches the model, wire the avoid-versus-kill choice into the router (phase 4 proper); if not, fix the model first.
