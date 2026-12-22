"""Loadout choice for the mission loop (2026-10-30): one weapon bay for the targets, every other bay Extra Fuel (2026-11-11: or, with
gun=True on a destroy mission, four Extra Fuel bays and the gun for the targets).

Photo and destroy missions only. Both targets photograph -> 1 Camera bay; both destroy -> 1 Maverick bay; the
single bay serves both targets. A mixed mission (one photo, one destroy) would need two weapon bays, so it is
refused: the loop's finder rejects it and re-rolls. Not checked live yet (the arming screen keys are unknown)."""
from dataclasses import dataclass

from f19.core.types import Mission

MAVERICK, CAMERA, EXTRA_FUEL = 5, 16, 17            # loadout weapon indices (docs/game/weapons.md)
BAYS = 4
TASKS = {"photograph": CAMERA, "destroy": MAVERICK}


@dataclass(frozen=True)
class Loadout:
    weapon: int | None                              # the one weapon bay: MAVERICK or CAMERA; None = gun attack, all bays fuel
    extra_fuel: int | None = None                   # every other bay is Extra Fuel (default: all bays that are not the weapon's)

    def __post_init__(self):
        if self.extra_fuel is None: object.__setattr__(self, "extra_fuel", BAYS - (self.weapon is not None))

    @property
    def bays(self): return (() if self.weapon is None else (self.weapon,)) + (EXTRA_FUEL,) * self.extra_fuel
    @property
    def needs_mavericks(self): return self.weapon == MAVERICK


def choose_loadout(tasks, gun=False):
    """tasks: the targets' task strings ("photograph", "destroy"). Raises ValueError for any other task or a mix.
    gun: destroy missions carry no weapon, four Extra Fuel bays, and the pilot's gun attack takes the targets
    (Arbiter.gun_fallback); a photograph target needs the camera, so gun refuses it."""
    kinds = {TASKS.get(t) for t in tasks}
    if not tasks or None in kinds: raise ValueError(f"loop missions are photograph / destroy only, got {sorted(map(str, tasks))}")
    if len(kinds) > 1: raise ValueError("mixed photograph + destroy needs two weapon bays: not supported")
    if gun:
        if kinds != {MAVERICK}: raise ValueError("a gun-attack loadout serves destroy targets only (a photograph target needs the camera)")
        return Loadout(None)
    return Loadout(kinds.pop())


def mission_loadout(mission: Mission): return choose_loadout([t.task for t in mission.targets])
