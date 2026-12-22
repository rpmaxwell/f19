"""The final-approach market (2026-11-11): who gets the keyboard this tick.

Why: on a landing final pitch, roll and speed all want keys, and the keyboard is one channel. Measured in the key log of loop run 1110_134746
(nav 1794336570): a nose-up tap raises the pitch ~2.3 deg when no roll key is down and ~-0.2 deg when one is (14 taps), and the bank taps were
holding a roll key almost continuously (the ~0.6 s tick is longer than the 0.5 s tap gap, so the key was re-pressed in the tick it was released).
Two landings sank into the ground with 14 deg of nose-up commanded and no pitch change.

The rule it encodes: a pitch tap and a roll key are mutually exclusive in a tick (Command.roll_lock); throttle presses are scancodes, not stick keys, and
do not conflict. Each contender bids  need x (U0 + 1 / time_to_its_limit): how far its error is from acceptable, scaled by how soon its own cliff
arrives. The higher bid gets the tick. Pitch's cliff is the ground (alt / sink rate), roll's is the lateral go-around gate and the bank limit.

Go-around is a bidder too, but priced prohibitively: it only bids when the crash is imminent (a hard sink close to the ground); an approach
that is not viable is still ended by the Landing's own gates (stable gate, centreline, too high to release).

Pure functions, no I/O: tests/unit/pilot/test_market.py replays the two crash states."""
import math
from dataclasses import dataclass

U0 = 0.05                                   # baseline urgency (a 20 s horizon): an axis with no cliff in sight still gets served
# bank law shared with loops.HeadingHold (2026-11-09, docs/game/landing-takeoff.md "Lateral flown with bank taps")
BANK_PER_RATE, BANK_REF_KT, BANK_LIM, BANK_DEAD, BANK_ABORT = 12.5, 200.0, 10.0, 0.9, 16.0
GA_SINK_FPS, GA_TTC_S, GA_MIN_ALT, GA_MAX_ALT = 15.0, 2.5, 15.0, 200.0     # imminent crash: sinking this fast, this soon, in this band of height
GA_BID = 1000.0                                                            # prohibitive: only an imminent crash reaches it


@dataclass(frozen=True)
class Bid:
    axis: str
    value: float
    why: str = ""


def bank_cmd(turn_err_deg, rate_cap, kt, h_gain=0.1):
    """The bank (deg) that gives the wanted turn rate: rate = h_gain x error capped at rate_cap, 12.5 deg per deg/s at 200 kt (scales 1/kt)."""
    w = max(-rate_cap, min(rate_cap, h_gain * turn_err_deg))
    return max(-BANK_LIM, min(BANK_LIM, w * BANK_PER_RATE * BANK_REF_KT / max(100.0, kt)))


def time_to_ground(alt_ft, vs_fps):
    """Real seconds to the ground at the current sink (vs in ft per real s, negative = sinking); inf when not sinking."""
    return alt_ft / -vs_fps if vs_fps is not None and vs_fps < -1.0 else math.inf


def pitch_bid(err_deg, tol_deg, alt_ft, vs_fps):
    """need = how many tolerances off; urgency = 1 / seconds to the ground (at least 1 s)."""
    ttc = time_to_ground(alt_ft, vs_fps)
    urg = U0 + (0.0 if math.isinf(ttc) else 1.0 / max(1.0, ttc))
    return Bid("pitch", abs(err_deg) / max(0.1, tol_deg) * urg, f"{err_deg:+.1f} deg off, {ttc:.1f} s to the ground")


def roll_bid(bank, bank_target, xt_units, drift_units_s, ga_xtrack_units, alt_ft):
    """need = bank error in dead-bands; urgency = the soonest of: the lateral go-around gate (margin / outward drift), a bank past the abort
    limit near the ground (1 s)."""
    need = abs(bank_target - bank) / BANK_DEAD
    ttc = math.inf
    outward = drift_units_s * math.copysign(1.0, xt_units) if xt_units else 0.0
    if outward > 0.01: ttc = min(ttc, max(0.0, ga_xtrack_units - abs(xt_units)) / outward)
    if abs(bank) > BANK_ABORT and alt_ft < 300: ttc = min(ttc, 1.0)
    urg = U0 + (0.0 if math.isinf(ttc) else 1.0 / max(1.0, ttc))
    return Bid("roll", need * urg, f"bank {bank:+.1f} -> {bank_target:+.1f}, lateral gate in {ttc:.1f} s")


def go_around_bid(alt_ft, vs_fps):
    """0 unless the crash is imminent: sinking harder than GA_SINK_FPS, under GA_TTC_S from the ground, in the height band where a pull-up still
    helps (above GA_MIN_ALT: below it the plane is in the flare / touchdown)."""
    ttc = time_to_ground(alt_ft, vs_fps)
    if GA_MIN_ALT < alt_ft < GA_MAX_ALT and vs_fps is not None and vs_fps < -GA_SINK_FPS and ttc < GA_TTC_S:
        return Bid("go-around", GA_BID, f"imminent: {alt_ft:.0f} ft, {vs_fps:+.0f} ft/s, {ttc:.1f} s to the ground")
    return Bid("go-around", 0.0)


def award(*bids):
    """The winning bid (ties go to the earlier argument: list pitch first). None when nobody bids."""
    live = [b for b in bids if b.value > 0]
    return max(live, key=lambda b: b.value) if live else None
