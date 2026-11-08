"""The eject gate: Action.EJECT (Shift+F10) goes out by default and is dropped with fly --no-eject. Suppressed, the
flight goes on (no exit, no scancode), and the mission log and banner say so. All offline: a fake reader and a recording
emulator, with a route provider whose on_tick hands back the director's eject Order."""
import dataclasses

from f19.cli import fly
from f19.core.clock import ManualClock
from f19.core.types import Action, Command, Route, RoutePoint
from f19.pilot.controls import F10
from f19.pilot.director import Order

from test_pilot_runner import FakeReader, FakeReads, KeyLog, _state

SCAN_EJECT = ("scan", F10, True, 0.2)


def _runner(argv, order_at):
    """A Runner on a fake plane whose provider returns the eject Order on tick `order_at`."""
    clock = ManualClock(1000.0)
    a = fly.resolve(fly.parser().parse_args(["--hdg", "--alt", "1000"] + argv))
    a.dry_run = True
    fn = lambda n: _state(hdg=0.0)
    reader, emu = FakeReader(fn), KeyLog()
    route = Route((RoutePoint(10000.0, 20000.0, "start"), RoutePoint(10000.0, 10000.0, "WP"), RoutePoint(14000.0, 6000.0, "Landing")))
    r = fly.build(a, reader, emu, clock, fn(0), sleep=lambda s: clock.advance(s), wall=clock.now, say=lambda m: None, route=route)
    r.reads = r.arb.reads = FakeReads(reader)
    ticks = {"n": 0}

    def on_tick(state, dec, ctx, events):
        ticks["n"] += 1
        if ticks["n"] != order_at: return None
        return Order(Command(actions=(Action.EJECT,), banner="  DIRECTOR: BAILING OUT (enemy territory): no landing", done=True),
                     exit="director: ejected in enemy territory (no landing)", events=("EJECT in enemy territory: no landing",))
    r.routes.on_tick = on_tick
    r.reader.gone = False                                                    # END.EXE running: the EGAME scan finds nothing

    def offset(refresh=False):
        if r.reader.gone: raise RuntimeError("F-19 data segment not found - is EGAME running?")
        return 0
    r.reader.offset = offset
    return r, emu


def _until_exit(r, n=200):
    """Tick until the run exits (the game has reached END.EXE): -> the results."""
    out = []
    for _ in range(n):
        out.append(r.tick())
        if out[-1].exit: break
    return out


def test_argument_defaults_on():
    assert fly.parser().parse_args([]).allow_eject is True
    assert fly.parser().parse_args(["--allow-eject"]).allow_eject is True
    assert fly.parser().parse_args(["--no-eject"]).allow_eject is False


def test_eject_is_suppressed_with_no_eject():
    r, emu = _runner(["--no-eject"], order_at=3)
    assert r.allow_eject is False
    results = [r.tick() for _ in range(8)]
    keys = emu.take()
    assert SCAN_EJECT not in keys and not any(e[0] == "scan" and e[1] == F10 for e in keys)
    assert all(res.exit is None for res in results)                          # the flight goes on: no exit at all
    log = results[2].events
    assert any("EJECT in enemy territory" in e.text for e in log) and any("EJECT suppressed" in e.text for e in log)
    assert "WOULD EJECT" in results[2].decision.command.banner and Action.EJECT not in results[2].decision.command.actions
    assert results[2].decision.command.done is None and results[2].decision.exit is None
    assert results[3].decision.command.banner != results[2].decision.command.banner          # only that tick


def test_eject_goes_out_by_default():
    r, emu = _runner([], order_at=3)
    assert r.allow_eject is True
    results = [r.tick() for _ in range(3)]
    keys = emu.take()
    assert keys.count(SCAN_EJECT) == 1                                       # exactly one shifted F10
    assert results[2].exit is None and not emu._held                         # no exit yet: the emulator must run on to the debrief
    assert not any("suppressed" in e.text for e in results[2].events)
    r.reader.gone = True
    more = _until_exit(r)
    assert more[-1].exit.startswith("director: ejected") and len(more) >= 2
    assert not emu.take()                                                    # nothing is sent while waiting


def test_gate_leaves_other_actions_and_commands_alone():
    r, _ = _runner(["--no-eject"], order_at=10 ** 6)
    from f19.pilot.arbiter import Decision
    cmd = Command(actions=(Action.FLARE, Action.EJECT, Action.CHAFF), heading=40.0, done=True)
    dec = Decision(command=cmd, overrides=Command(), want=40.0, route_want=40.0, phase="route", behavior="director",
                   exit="director: ejected")
    out = r._gate_eject(dec)
    assert out.command.actions == (Action.FLARE, Action.CHAFF) and out.command.heading == 40.0 and out.exit is None
    plain = Decision(command=Command(actions=(Action.FLARE,)), overrides=Command(), want=0.0, route_want=0.0, phase="route",
                     behavior="fly_leg")
    before = dataclasses.replace(plain.command)
    assert r._gate_eject(plain).command == before and plain.events == []


# --- dead stick: out of fuel in the air (2026-11-02)

def _dry_runner(argv, fuel, alt=1000):
    from f19.core.types import Systems
    r, emu = _runner(argv, order_at=10 ** 6)
    r.reader.fn = lambda n: dataclasses.replace(_state(alt=alt, hdg=0.0), systems=Systems(flags=0x01, throttle=60, fuel_lb=fuel))
    return r, emu


def test_dead_stick_ejects_after_the_tanks_stay_empty():
    r, emu = _dry_runner([], fuel=0)
    results = []
    for _ in range(40):
        results.append(r.tick())
        if any("EJECT: out of fuel" in e.text for e in results[-1].events): break
    r.reader.gone = True
    results += _until_exit(r)
    assert results[-1].exit == "dead stick: out of fuel - ejected"
    assert emu.take().count(SCAN_EJECT) == 1
    assert any("EJECT: out of fuel" in e.text for res in results for e in res.events)
    assert len(results) > 3                                                  # not on the first empty read: DRY_S first


def test_dead_stick_not_with_fuel_on_the_ground_or_suppressed():
    for argv, fuel, alt in (([], 400, 1000), ([], 0, 20)):
        r, emu = _dry_runner(argv, fuel, alt)
        assert all(r.tick().exit is None for _ in range(40)) and SCAN_EJECT not in emu.take()
    r, emu = _dry_runner(["--no-eject"], 0)
    assert all(r.tick().exit is None for _ in range(40)) and SCAN_EJECT not in emu.take()


# --- the exit tick is logged, and a landing / eject waits for END.EXE (2026-11-02)

class _Bus:
    def __init__(self): self.frames = []
    def publish(self, f): self.frames.append(f)


def test_exit_tick_publishes_its_events():
    r, emu = _runner([], order_at=3)
    r.bus = bus = _Bus()
    results = [r.tick() for _ in range(3)]
    texts = [e.text for f in bus.frames for e in f.events]
    assert any("EJECT in enemy territory" in t for t in texts) and any("EJECT sequence" in t for t in texts)
    assert len(bus.frames) == 3                                              # the ejecting tick has its frame


def test_wait_for_end_exe_needs_two_misses_and_times_out():
    r, emu = _runner([], order_at=1)
    r.tick(); emu.take()                                                     # the eject and the release go out on this tick
    assert r._linger is not None
    n = 0
    while n < 30 and not (res := r.tick()).exit: n += 1                      # EGAME still found: lingers
    assert not res.exit and n == 30 and not emu.take()
    r.reader.gone = True
    seen = [r.tick() for _ in range(40)]
    assert any(x.exit for x in seen)
    r2, _ = _runner([], order_at=1)
    r2.tick(); r2.LINGER_MAX_S = 5.0
    out = _until_exit(r2, 500)
    assert "END.EXE not seen within 5 s" in out[-1].exit and out[-1].exit.startswith("director: ejected")


def test_landed_exit_on_done_exits_at_once():
    """2026-11-07: after a landing the game waits for a key, never for END.EXE by itself - no linger (it froze the game for 180 s)."""
    from f19.pilot.arbiter import Decision
    r, emu = _runner(["--exit-on-done"], order_at=10 ** 6)
    r.exit_on_done = True
    dec = Decision(command=Command(), overrides=Command(), want=0.0, route_want=0.0, phase="landed", behavior="landing", exit=None)
    r.arb.step = lambda state, ctx: dec
    first = r.tick()
    assert first.exit == r.LANDED_EXIT and r._linger is None
