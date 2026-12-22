from f19.core.types import GameState
from f19.rules import engagement as E


def test_may_engage_only_when_kills_score():
    assert [E.may_engage(w) for w in (0, 1, 2, None)] == [False, True, True, False]


def test_ground_kill_points_match_end_table():
    assert E.ground_kill_points(E.LIMITED, 2) == 1 and E.ground_kill_points(E.CONVENTIONAL, 2) == 3     # SAM Radar
    assert E.ground_kill_points(E.CONVENTIONAL, 11) == 18 and E.ground_kill_points(E.COLD_WAR, 11) == 0
    assert E.ground_kill_points(None, 2) == 0


def test_air_kill_points():
    assert [E.air_kill_points(w) for w in (0, 1, 2)] == [0, 3, 6]


def test_gun_reach_and_air_hit_radius():
    assert E.gun_range_km() == 7.0
    assert E.gun_air_hit_radius(2, 5) == 25          # the 2026-11-03 Su-27 kill: Veteran, fs 5 (weapons.md)
    assert E.gun_air_hit_radius(3, 5) == 18 and E.gun_air_hit_radius(0, 4) == 94


def test_game_state_carries_war():
    s = GameState.from_dicts(dict(x=0, y=0, alt=0, spd=0, hdg=0), flight=dict(opp=2, war=1))
    assert (s.opp, s.war) == (2, 1)
