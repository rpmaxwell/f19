"""HeadingHold's bank-tap mode (Command.bank_taps, the landing final, 2026-11-09)."""
from types import SimpleNamespace

from f19.core.types import Command
from f19.pilot.loops import HeadingHold


class Keys:
    def __init__(self): self.log, self.held = [], set()
    def down(self, k): self.held.add(k); self.log.append(("down", k))
    def up(self, k): self.held.discard(k); self.log.append(("up", k))


def _step(h, keys, now, turn, bank, cmd=None, spd=160.0):
    st = SimpleNamespace(heading=0.0, alt_ft=150.0, speed_kt=spd)
    cmd = cmd or Command(heading=turn, rate_cap=0.5, bank_taps=True)
    return h.step(keys, now, st, cmd, turn, 1.0, bank, True, True)[2]


def test_a_heading_error_taps_the_bank_toward_the_command_for_one_tick_only():
    h, k = HeadingHold(), Keys()
    for i in range(6):                                       # settle the rate history (4 points over 1 s needed)
        _step(h, k, i * 0.2, 0.0, 0.0)
    assert not k.log
    evt = _step(h, k, 1.2, 8.0, 0.0)                         # 8 deg right of the heading, wings level: bank right
    assert k.log == [("down", "right")] and evt.startswith("bank")
    _step(h, k, 1.4, 8.0, 0.85)                              # next tick: released (one tick of key-down), no second tap
    assert k.log == [("down", "right"), ("up", "right")]


def test_taps_are_spaced_and_stop_inside_the_deadband():
    h, k = HeadingHold(), Keys()
    _step(h, k, 0.0, 8.0, 0.0); _step(h, k, 0.2, 8.0, 0.0)
    n = sum(1 for e in k.log if e[0] == "down")
    _step(h, k, 0.3, 8.0, 0.0)                               # inside BANK_GAP: nothing
    assert sum(1 for e in k.log if e[0] == "down") == n
    h2, k2 = HeadingHold(), Keys()
    cmd_bank = 0.5 * HeadingHold.BANK_PER_RATE * HeadingHold.BANK_REF_KT / 160.0              # the 0.5 deg/s cap: ~7.8 deg of bank
    _step(h2, k2, 0.0, 8.0, cmd_bank - 0.5)                         # within 0.9 deg of the command
    assert not [e for e in k2.log if e[0] == "down"]


def test_the_bank_is_limited_and_an_extreme_bank_is_taken_out():
    h, k = HeadingHold(), Keys()
    _step(h, k, 0.0, 90.0, 0.5 * HeadingHold.BANK_PER_RATE * HeadingHold.BANK_REF_KT / 160.0)   # at the capped command already: no deeper
    assert not k.log
    h2, k2 = HeadingHold(), Keys()
    _step(h2, k2, 0.0, 0.0, 17.0)                            # past BANK_ABORT: left
    assert k2.log == [("down", "left")]


def test_without_the_flag_the_rate_loop_is_unchanged():
    cmd = Command(heading=8.0)
    held_ticks = 0                                              # the rate loop holds the key at least 0.5 s: several ticks, not one
    h2, k2 = HeadingHold(), Keys()
    for i in range(10):
        _step(h2, k2, i * 0.2, 8.0, 0.0, cmd=cmd)
        held_ticks += "right" in k2.held
    assert held_ticks >= 2
