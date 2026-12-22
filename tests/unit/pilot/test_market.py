"""The final-approach market (pilot/market.py, 2026-11-11): pitch outbids roll when the ground is near; roll mixes with no pitch tap;
go-around only for an imminent crash. The crash states are from nav 1794336570 / 1794275486 (2026-11-09/10)."""
from types import SimpleNamespace

from f19.core.types import Command
from f19.pilot import market as M
from f19.pilot.controls import Controls
from f19.pilot.loops import HeadingHold


def test_pitch_outbids_roll_in_the_second_crash_sink():
    # 4692.56: 190 ft, sinking ~-25 ft/s, pitch +1.7 against a commanded ~+5; bank -2.6 against a target near 0, on the centreline
    p = M.pitch_bid(3.3, 0.4, 190, -25.0)
    r = M.roll_bid(-2.6, 0.0, 0.0, 0.0, 8.0, 190)
    assert M.award(p, r).axis == "pitch"


def test_pitch_outbids_roll_in_the_first_crash_overspeed_dive():
    # 4373: 58 ft, -16 ft/s, bank -7.4 -> -2.8
    assert M.award(M.pitch_bid(8.0, 0.4, 58, -16.0), M.roll_bid(-7.4, -2.8, 0.0, 0.0, 8.0, 58)).axis == "pitch"


def test_roll_wins_when_the_lateral_gate_is_closing_and_the_ground_is_far():
    p = M.pitch_bid(0.6, 0.4, 300, 0.0)                       # a small pitch error at 300 ft, level
    r = M.roll_bid(0.0, 8.0, 6.0, 1.5, 8.0, 300)              # 6 units right and drifting out at 1.5 units/s: the gate in 1.3 s
    assert M.award(p, r).axis == "roll"


def test_a_bank_past_the_abort_limit_near_the_ground_gets_the_tick():
    assert M.award(M.pitch_bid(1.0, 0.4, 120, -2.0), M.roll_bid(17.0, 0.0, 0.0, 0.0, 8.0, 120)).axis == "roll"


def test_go_around_is_prohibitive_unless_the_crash_is_imminent():
    assert M.go_around_bid(300, -8.0).value == 0                  # a normal descent
    assert M.go_around_bid(140, -22.0).value == 0                 # 6.4 s to the ground: the pitch can still fix it
    assert M.go_around_bid(10, -20.0).value == 0                  # in the flare
    assert M.go_around_bid(160, -70.0).value == M.GA_BID          # 2.3 s: imminent
    assert M.award(M.go_around_bid(160, -70.0), M.pitch_bid(8, 0.4, 160, -70.0), M.roll_bid(0, 5, 0, 0, 8, 160)).axis == "go-around"


def test_no_bids_no_winner():
    assert M.award(M.Bid("pitch", 0.0), M.Bid("roll", 0.0)) is None


class Emu:
    def __init__(self): self.log = []
    def tap(self, k, hold=0.05): self.log.append(("tap", k))
    def key_down(self, k): self.log.append(("down", k))
    def key_up(self, k): self.log.append(("up", k))
    def scan_tap(self, *a, **kw): pass


def test_roll_lock_releases_a_held_roll_key_before_the_pitch_tap():
    emu = Emu(); c = Controls(emu)
    c.down("right")
    st = SimpleNamespace(ts=1.0, att=SimpleNamespace(pitch=1.0))
    ctx = SimpleNamespace(now=lambda: 0.0, toggled={})
    c.apply(Command(pitch_deg=9.0, pitch_tol=0.4, roll_lock=True), st, ctx, 0.0)
    assert emu.log == [("down", "right"), ("up", "right"), ("tap", "down")]


def test_the_bank_tap_is_never_pressed_in_the_tick_it_was_released():
    h, emu = HeadingHold(), Emu(); c = Controls(emu)
    st = SimpleNamespace(heading=0.0, alt_ft=150.0, speed_kt=160.0)
    cmd = Command(heading=8.0, rate_cap=0.5, bank_taps=True)
    h.step(c, 0.0, st, cmd, 8.0, 1.0, 0.0, True, True)             # tap: key down
    h.step(c, 0.6, st, cmd, 8.0, 1.0, 0.85, True, True)            # a tick later: released, and NOT pressed again this tick
    assert emu.log == [("down", "right"), ("up", "right")]
    h.step(c, 1.2, st, cmd, 8.0, 1.0, 0.85, True, True)            # the next tick may press again
    assert emu.log[-1] == ("down", "right")


def test_roll_lock_stops_the_heading_hold_pressing():
    h, emu = HeadingHold(), Emu(); c = Controls(emu)
    st = SimpleNamespace(heading=0.0, alt_ft=150.0, speed_kt=160.0)
    h.step(c, 0.0, st, Command(heading=8.0, rate_cap=0.5, bank_taps=True, roll_lock=True), 8.0, 1.0, 0.0, True, True)
    assert emu.log == []
