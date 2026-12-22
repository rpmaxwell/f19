"""f19.cli.loop's menu steps on a fake START / END (the screens as recorded live, docs/game/menu-screens.md)."""
import struct

import pytest

from f19.cli import loop
from f19.cli.loop import Game, LoopStop, debrief_key, weapon_keys
from f19.memory import addresses as A
from f19.rules.loadout import CAMERA, EXTRA_FUEL, MAVERICK, Loadout

DS, COMM = 0x1000, 0x20000
# the graph walked live on 2026-11-06: down / left per item (up and right are its inverse)
DOWN = {18: 12, **{i: i + 1 for i in (0, 1, 2, 3, 4, 6, 7, 8, 9, 10, 12, 13, 14, 15, 16)}}
LEFT = {i: i - 6 for i in range(6, 18)}


class FakeArming:
    def __init__(self, refused=()):
        self.mem = bytearray(0x30000); self.keys = []; self.bay = 0; self.refused = refused
        self.set(A.START_MENU_CURSOR, 18); self.set(A.START_ARMING_MENU, 1)
        struct.pack_into("<HH", self.mem, DS + A.START_COMM_PTR, 0, COMM >> 4)

    def set(self, off, v): struct.pack_into("<H", self.mem, DS + off, v)
    def get(self, off): return struct.unpack_from("<H", self.mem, DS + off)[0]
    def peek(self, addr, n): return bytes(self.mem[addr:addr + n])

    def tap(self, key, hold):
        self.keys.append(key); c = self.get(A.START_MENU_CURSOR)
        if key == "down": self.set(A.START_MENU_CURSOR, DOWN.get(c, c))
        elif key == "left": self.set(A.START_MENU_CURSOR, LEFT.get(c, c))
        elif key == "enter" and self.get(A.START_BAY_PROMPT):
            struct.pack_into("<H", self.mem, COMM + A.COMM_BAYS + 2 * self.bay, c)
            self.bay = (self.bay + 1) % 4
            self.set(A.START_BAY_PROMPT, 0); self.set(A.START_MENU_CURSOR, 18)
        elif key == "enter" and c not in self.refused: self.set(A.START_BAY_PROMPT, 1)


def game(emu):
    g = Game.__new__(Game); g.emu, g.log, g.ds, g.reader = emu, lambda m: None, DS, None
    return g


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    clock = iter(range(10 ** 7))
    monkeypatch.setattr(loop.time, "sleep", lambda s: None)
    monkeypatch.setattr(loop.time, "time", lambda: next(clock))


@pytest.mark.parametrize("weapon", range(18))
def test_weapon_keys_reach_every_weapon_on_the_recorded_graph(weapon):
    c = 18
    for k in weapon_keys(weapon): c = (DOWN if k == "down" else LEFT)[c]
    assert c == weapon


def test_weapon_keys_as_flown():
    assert weapon_keys(CAMERA) == ["down"] * 5
    assert weapon_keys(EXTRA_FUEL) == ["down"] * 6
    assert weapon_keys(MAVERICK) == ["down"] * 6 + ["left"] * 2


def test_arm_fills_the_bays_in_order():
    emu = FakeArming(); g = game(emu)
    g.arm(Loadout(MAVERICK))
    assert g.bays() == (MAVERICK, EXTRA_FUEL, EXTRA_FUEL, EXTRA_FUEL)
    assert emu.keys.count("enter") == 8 and "esc" not in emu.keys


def test_refused_weapon_stops_the_loop():
    with pytest.raises(LoopStop, match="bay prompt"): game(FakeArming(refused={MAVERICK})).arm(Loadout(MAVERICK))


def test_arm_refuses_to_start_off_the_arming_screen():
    emu = FakeArming(); emu.set(A.START_ARMING_MENU, 0)
    with pytest.raises(LoopStop): game(emu).arm(Loadout(CAMERA))
    assert emu.keys == []


@pytest.mark.parametrize("highlight,key", [((0, 0), "enter"), ((1, 0), "down"), ((0, 1), "enter")])
def test_debrief_never_enters_on_review_mission(highlight, key):
    assert debrief_key(highlight) == key


def test_tasks_flag_limits_the_deal():
    import argparse
    from f19.cli.loop import make_spec
    ns = lambda **kw: argparse.Namespace(**{"length": None, "no_sa14": False, "tasks": "both", **kw})
    assert make_spec(ns()).kinds == ("photo", "destroy")
    assert make_spec(ns(tasks="photo")).kinds == ("photo",)
    s = make_spec(ns(tasks="destroy", length="x10+", no_sa14=True))
    assert s.kinds == ("destroy",) and s.buckets == {"x10", "x11"}
    assert make_spec(ns(tasks="destroy"), ("photo",)).kinds == ("photo",)      # an explicit override still wins


def test_plan_verdict():
    from f19.cli.loop import plan_verdict
    ok = "expected (duty cycle 38%)         : max alert 0, network alert 0%, launch possible 0%\nrating estimate (x): base 367, score 2014-2021 (y)\n"
    assert plan_verdict(ok, 1800) is None
    assert "under 2100" in plan_verdict(ok, 2100)
    assert "SA-14" in plan_verdict("!! PREDICTED SA-14 launch: 4 min\n" + ok, 1800)
    assert "network alert 100%" in plan_verdict(ok.replace("alert 0%", "alert 100%"), 1800)
    four = ok.replace("network alert 0%", "network alert 4%")
    assert "network alert 4%" in plan_verdict(four, 1800)
    assert plan_verdict(four, 1800, max_alert=10) is None
    assert plan_verdict("nothing", 1800) == "no rating estimate in the report"
