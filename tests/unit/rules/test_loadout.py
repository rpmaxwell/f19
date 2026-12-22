import pytest

from f19.rules.loadout import CAMERA, EXTRA_FUEL, MAVERICK, choose_loadout


def test_both_destroy_is_one_maverick_bay_and_three_tanks():
    lo = choose_loadout(["destroy", "destroy"])
    assert lo.bays == (MAVERICK, EXTRA_FUEL, EXTRA_FUEL, EXTRA_FUEL) and lo.needs_mavericks


def test_both_photo_is_one_camera_bay_and_three_tanks():
    lo = choose_loadout(["photograph", "photograph"])
    assert lo.bays == (CAMERA, EXTRA_FUEL, EXTRA_FUEL, EXTRA_FUEL) and not lo.needs_mavericks


@pytest.mark.parametrize("tasks", [["photograph", "destroy"], ["supply drop", "destroy"], []])
def test_unsupported(tasks):
    with pytest.raises(ValueError): choose_loadout(tasks)


def test_gun_attack_is_four_tanks_and_no_weapon():
    lo = choose_loadout(["destroy", "destroy"], gun=True)
    assert lo.bays == (EXTRA_FUEL,) * 4 and lo.extra_fuel == 4 and lo.weapon is None and not lo.needs_mavericks


@pytest.mark.parametrize("tasks", [["photograph", "photograph"], ["photograph", "destroy"]])
def test_gun_refuses_photo_targets(tasks):
    with pytest.raises(ValueError): choose_loadout(tasks, gun=True)


def test_gun_blind_targets():
    from f19.cli.loop import gun_blind
    t = lambda th, *objs: dict(theater=th, targets=[dict(object=o) for o in objs])
    assert gun_blind(t("CE", "SAM Radar", "Tank Farm")) is None
    assert gun_blind(t("NC", "TankFarm", "SAM Radar")) is None
    assert gun_blind(t("CE", "Bridge")) == "Bridge"
    assert gun_blind(t("NC", "Sub Pen")) == "Sub Pen"
