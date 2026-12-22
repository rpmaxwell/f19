"""Rules of engagement (ROE) and the gun's reach and payoff, from the decoded END / EGAME rules (docs/game/scoring-awards.md, weapons.md).

ROE = ds:4EF2 = gameData+0x3A: 0 Cold War, 1 Limited, 2 Conventional. The mechanics of shooting do not change with the ROE, only the
score does: Cold War pays nothing for a kill and (per the user, not decoded here) penalises it, so the default there is not to engage.
Pure functions, no memory reads. Units: waypoint units (64 per km); angles are not needed here.
"""
COLD_WAR, LIMITED, CONVENTIONAL = 0, 1, 2

# END 0x4258 [roe][category], category = .WLD 100-B table low nibble (docs/game/weapons.md: 2 SAM Radar, 3 Mobile SAM, 6 AirPlane ...).
# Cold War is 0 for every class.
GROUND_KILL_POINTS = {
    LIMITED:      (2, 6, 1, 1, 3, 8, 2, 2, 5, 3, 1, 9, 4, 0, 0, 0),
    CONVENTIONAL: (4, 12, 3, 3, 6, 16, 4, 5, 11, 7, 3, 18, 8, 0, 0, 0),
}
AIR_KILL_POINTS = {COLD_WAR: 0, LIMITED: 3, CONVENTIONAL: 6}     # "up to 12" by aircraft class: not decoded per class

GUN_LIFE_UNITS = 448          # a bullet lives ~4*fs frames at 112/fs units per frame (weapons.md), independent of fs
GUN_AIR_HIT = 0x17A           # air hit test: |dX| + |dY| + |dAlt|/32 < (GUN_AIR_HIT // fs) // (opp + 1)
K = 64                        # units per km


def may_engage(war):
    """True when a kill scores (Limited, Conventional). Cold War: no (kills pay 0 and a penalty applies). Unknown ROE (None): no."""
    return war in (LIMITED, CONVENTIONAL)


def ground_kill_points(war, category):
    """Points for destroying a ground target of this category (0-15) under this ROE (Cold War and unknown: 0)."""
    table = GROUND_KILL_POINTS.get(war)
    return table[category & 15] if table else 0


def air_kill_points(war):
    """Base points for an air kill (some aircraft classes pay more, up to 12; not decoded per class)."""
    return AIR_KILL_POINTS.get(war, 0)


def gun_range_km():
    """Slant range a bullet flies before it expires (~7 km)."""
    return GUN_LIFE_UNITS / K


def gun_air_hit_radius(opp, fs):
    """Octagonal-ish miss (units, alt term /32) under which a bullet damages an aircraft. Veteran (opp 2) at fs 5: 25 u = 0.4 km."""
    return (GUN_AIR_HIT // fs) // (opp + 1)
