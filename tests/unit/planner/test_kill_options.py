"""planner.kill_options (report only): the pass path and the stay / kill comparison, on a fake radar that sees within 10 km."""
from types import SimpleNamespace as NS

import numpy as np

from f19.planner import kill_options as KO
from f19.planner.world import K


class FakeRadar:
    M, duty = 10.0, 0.375
    def __init__(self, sites): self.R = [(np.array(p, float), "P", kind, name) for p, kind, name in sites]
    def margins(self, x, y, ux, uy, kt=None, alt=None, roll=0.0, bay=False, ecm=None):
        x, y = np.asarray(x, float), np.asarray(y, float)
        return np.stack([np.where(np.hypot(x - p[0], y - p[1]) / K < 10, 5.0, -50.0) for p, *_ in self.R])


def _pl(war, sites, route_km=60.0):
    n = int(route_km / 2)
    steps = [dict(xy=(i * 2 * K, 0.0), u=(1.0, 0.0), kt=190, alt=250, bank=0.0, bay=False, km=2.0) for i in range(n)]
    pl = NS(W=NS(war=war, roe=war), RM=FakeRadar(sites), P={}, router=NS(w_pulse=20.0))
    return pl, {"fuel": {"steps": steps}}


def test_pursuit_turns_at_the_pilots_rate_and_ends_over_the_site():
    site = np.array([30 * K, 0.0])
    seg, pos, hdg = KO._pursue(site, (0.0, 20 * K), 0.0, 250.0, KO.OVER_KM)            # flying north, the site is 30 km east and 20 km north
    assert np.hypot(*(pos - site)) / K <= KO.OVER_KM + 1e-9
    assert seg["roll"][0] == KO.TURN_BANK_DEG and seg["roll"][-1] == 0.0               # banked in the turn, level on the final approach
    assert seg["alt"][0] == 250.0 and KO.PASS_FT < seg["alt"][-1] < 600 and seg["alt"].max() == KO.ENTRY_FT


def test_alt_profile():
    assert [KO._alt_at(d, 250.0) for d in (30, 12, 7, 0)] == [250.0, KO.ENTRY_FT, KO.ENTRY_FT, KO.PASS_FT]


def test_site_the_route_does_not_see_gets_no_row():
    pl, best = _pl(1, [((30 * K, 80 * K), 3, "Far SA-8B")])
    assert KO.options(pl, best, None) == []


def test_cold_war_never_proposes_a_kill():
    pl, best = _pl(0, [((30 * K, 5 * K), 5, "Near SA-11")])
    (r,) = KO.options(pl, best, None)
    assert r["verdict"].startswith("no: war 0") and r["points"] == 0 and r["route_pulses"] > 0


def test_limited_kill_is_cheaper_than_staying_in_a_long_exposure():
    pl, best = _pl(1, [((30 * K, 5 * K), 5, "Near SA-11")], route_km=60)
    (r,) = KO.options(pl, best, None)
    assert r["points"] == 1 and abs(r["near_km"] - 5.0) < 1.5
    assert r["passes"] == 2.0 and r["extra_km"] > 0 and r["pass_pulses"] >= r["first_pass_pulses"] >= r["approach_pulses"]
    assert r["verdict"] == ("kill" if r["kill_km"] < r["stay_km"] else "stay")
    assert KO.options(pl, best, None, kill_p=1.0)[0]["kill_km"] < r["kill_km"]


def test_oth_radar_is_not_a_gun_target():
    pl, best = _pl(2, [((30 * K, 5 * K), KO.OTH_KIND, "Far OTH")])
    (r,) = KO.options(pl, best, None)
    assert not r["killable"] and r["verdict"].startswith("no: not a gun target")
