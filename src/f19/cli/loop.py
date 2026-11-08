"""Fly missions back to back, hands off (plan: mission loop, 2026-10-30; screens: docs/game/menu-screens.md).

LIVE: sends keys. Start it with the game on the arming screen of the first mission, the plane not armed yet (or on the duty
roster with a new mission pending, with --from-roster). Each mission:

    plan -> arm -> Begin Mission -> fly --exit-on-done -> debrief -> roster -> deal the next mission -> arming

Every menu step is checked through memory and anything unexpected stops the loop with the game left where it is. Esc is
never sent (on the roster it erases the pilot). Stop it with SIGINT / SIGTERM: fly gets a SIGINT and releases its keys.

  uv run --group missions python -m f19.cli.loop --missions 2 --no-sa14
"""
import argparse, json, signal, struct, subprocess, sys, time
from pathlib import Path

from f19.cli.gameworld import GameWorld
from f19.core.settings import settings as S
from f19.gamedata.mission_gen import OPPONENTS, Generator, SameTaskSpec, describe, find_seed, select_by_seed, select_from_roster
from f19.memory import MemoryReader
from f19.memory import addresses as A
from f19.memory import mission as M
from f19.rules.loadout import BAYS, MAVERICK, choose_loadout

ARMING_COMPLETE, BEGIN_MISSION, SELECT_NEW_MISSION = 18, 3, 0
SETTLE_S = 3.0                                       # END / START screens: a key too early lands on the next screen
PRESS_CAP = 40                                       # keys through END before giving up (medals pages vary)
FLY_EXITS = {0: "landed", 10: "ejected", 11: "crashed or mission over"}


class LoopStop(Exception):
    """Something unexpected: stop, leave the game as it is, say why."""


def weapon_keys(weapon):
    """Arrow keys from Arming Complete to `weapon`: three columns of six, Arming Complete above the third (`down` enters at 12)."""
    column, row = divmod(weapon, 6)
    return ["down"] * (1 + row) + ["left"] * (2 - column)


def debrief_key(highlight):
    """The key for an END screen, from the debrief map's two highlight words: (1, 0) is the map on Review Mission, where
    `enter` would start the review; everything else (before the map, Exit Debriefing, medals, bar) takes `enter`."""
    return "down" if highlight == (1, 0) else "enter"


class Game:
    """One connection's worth of menu work. The emulator keeps running only while a client is connected, so the waits stay
    inside it."""

    def __init__(self, emu, log):
        self.emu, self.log = emu, log
        self.reader = MemoryReader(emu, GameWorld())
        self.ds = self.reader.start_ds()

    def word(self, off): return struct.unpack("<H", self.emu.peek(self.ds + off, 2))[0]
    def cursor(self): return self.word(A.START_MENU_CURSOR)
    def in_arming(self): return self.word(A.START_ARMING_MENU) == 1
    def at_bay_prompt(self): return self.word(A.START_BAY_PROMPT) == 1

    def wait(self, ok, what, timeout=8.0):
        end = time.time() + timeout
        while time.time() < end:
            if ok(): return
            time.sleep(0.05)
        raise LoopStop(f"timed out waiting for {what}")

    def tap(self, key): self.emu.tap(key, 0.1)

    def comm(self):
        off, seg = struct.unpack("<HH", self.emu.peek(self.ds + A.START_COMM_PTR, 4))
        return seg * 16 + off

    def bays(self): return struct.unpack("<4H", self.emu.peek(self.comm() + A.COMM_BAYS, 2 * BAYS))
    def refused(self, weapon): return self.word(A.START_WEAPON_FLAGS + 2 * weapon) == 1

    def settings(self):
        return Generator(self.reader.memory()).settings()

    def find(self, spec):
        # a fresh search stream per deal (2026-11-07 run 4: find_seed's fixed rng_seed=1 dealt the same mission every time)
        rng_seed = time.time_ns()
        self.log(f"seed search rng {rng_seed}")
        found = find_seed(spec, Generator(self.reader.memory()), tries=5000, rng_seed=rng_seed)
        if found is None: raise LoopStop(f"no seed in 5000 deals: {spec}")
        self.log(f"seed {found[0]:#010x} deals: {describe(found[1])}")
        return found

    def place(self, weapon):
        """Cursor on Arming Complete -> `weapon` into the bay on offer. A refused weapon never opens the prompt."""
        for key in weapon_keys(weapon):
            before = self.cursor(); self.tap(key)
            self.wait(lambda: self.cursor() != before, f"the cursor to move on {key}", 3)
        if self.cursor() != weapon: raise LoopStop(f"cursor on {self.cursor()}, wanted weapon {weapon}")
        self.tap("enter")
        self.wait(self.at_bay_prompt, f"the bay prompt for weapon {weapon}")
        time.sleep(0.4)
        self.tap("enter")
        self.wait(lambda: not self.at_bay_prompt() and self.in_arming() and self.cursor() == ARMING_COMPLETE, "the weapon menu")
        time.sleep(0.5)

    def arm(self, loadout):
        if not self.in_arming() or self.cursor() != ARMING_COMPLETE: raise LoopStop("not on the arming screen at Arming Complete")
        for weapon in loadout.bays: self.place(weapon)
        if self.bays() != loadout.bays: raise LoopStop(f"bays read {self.bays()}, wanted {loadout.bays}")
        self.log(f"armed: bays {self.bays()}")

    def to_options(self):
        """Arming Complete -> the options menu (the cursor lands on Begin Mission)."""
        self.tap("enter")
        self.wait(lambda: not self.in_arming() and self.cursor() == BEGIN_MISSION, "the options menu on Begin Mission")
        time.sleep(0.5)

    def begin(self):
        self.tap("enter")
        end = time.time() + 120
        while time.time() < end:
            try:
                self.reader.offset(refresh=True)
                s = self.reader.snapshot()
                if s.speed_kt <= 900 and (s.pos.x or s.pos.y): self.log("EGAME is up"); return
            except RuntimeError: pass
            time.sleep(0.5)
        raise LoopStop("EGAME did not come up after Begin Mission")

    def egame_up(self):
        try: self.reader.offset(refresh=True); return True
        except RuntimeError: return False

    def through_end(self):
        """After a flight, to the duty roster. Stops pressing the moment START is back."""
        for n in range(PRESS_CAP):
            mem = self.reader.memory()
            self.ds = M.start_ds(mem)
            if self.ds is not None: self.log(f"roster reached after {n} keys"); return
            if self.egame_up(): key = "space"          # the end-of-flight freeze (menu-screens.md)
            else:
                at = mem.find(A.END_REVIEW_TEXT)
                if at < 0: time.sleep(1); continue     # END still loading
                hi = tuple(struct.unpack_from("<H", mem, at + o)[0] for o in (A.END_HIGHLIGHT_REVIEW, A.END_HIGHLIGHT_EXIT))
                key = debrief_key(hi)
            self.log(f"END: {key}")
            self.tap(key)
            end = time.time() + SETTLE_S
            while time.time() < end and self.reader.start_ds() is None: time.sleep(0.3)
        raise LoopStop(f"still not on the roster after {PRESS_CAP} keys")

    def pilot_active(self):
        mem = self.reader.memory()
        return struct.unpack_from("<H", mem, M.pilot_phys(mem, self.ds) + A.PILOT_STATUS)[0] == 0

    def deal_from_roster(self, spec):
        time.sleep(SETTLE_S)
        seed, want = self.find(spec)
        ok, _ = select_from_roster(self.emu, self.reader, seed, want, ds_phys=self.ds, log=self.log)
        self.log("roster seed honoured" if ok else "roster seed NOT honoured: a different mission was dealt")

    def to_arming(self):
        """From a fresh briefing room: three Selectors, checked one at a time."""
        time.sleep(SETTLE_S)
        for _ in range(5):
            if self.in_arming(): break
            self.tap("enter"); time.sleep(2.0)
        if not self.in_arming(): raise LoopStop("the arming screen did not come up")
        time.sleep(1.0)
        if self.cursor() != ARMING_COMPLETE: raise LoopStop(f"arming opened on item {self.cursor()}")

    def redeal_from_arming(self, spec):
        """A mission the loadout can't serve: Arming Complete, up to Select New Mission, deal another, back to arming."""
        self.to_options()
        while self.cursor() != SELECT_NEW_MISSION:
            before = self.cursor(); self.tap("up")
            self.wait(lambda: self.cursor() == before - 1, "the options cursor", 3)
        seed, want = self.find(spec)
        if self.cursor() != SELECT_NEW_MISSION: raise LoopStop("options cursor moved")
        select_by_seed(self.emu, self.reader, seed, want, ds_phys=self.ds, log=self.log)
        self.to_arming()


def make_spec(a, kinds=("photo", "destroy")):
    sa14 = False if a.no_sa14 else None
    return SameTaskSpec(kinds, length=a.length, no_time_limit=True, sa14_primary=sa14, sa14_secondary=sa14)


def choose(game, a):
    """Arming screen: the loadout for the mission in the game, dealing another if it can't be armed. Camera is never refused."""
    for _ in range(3):
        tasks = [t.get("task") for t in game.reader.mission_dict()["targets"]]
        try: loadout = choose_loadout(tasks)
        except ValueError as e:
            game.log(f"mission can't be armed ({e}): dealing another"); game.redeal_from_arming(make_spec(a)); continue
        if loadout.weapon == MAVERICK and game.refused(MAVERICK):
            game.log("Maverick refused this load: dealing a photo mission"); game.redeal_from_arming(make_spec(a, ("photo",))); continue
        return loadout
    raise LoopStop("no armable mission after 3 deals")


def plan(d, settings, loadout, log):
    args = ["--extra-fuel", str(loadout.extra_fuel), "--roe", str(settings["level"]), "--out", str(d),
            "--opponent", OPPONENTS[settings["opponent"]].lower()]
    log(f"planning into {d}")
    with open(d.parent / f"{d.name}.log", "w") as out:
        r = subprocess.run([sys.executable, "-m", "f19.planner.new_plan", *args], stdout=out, stderr=subprocess.STDOUT)
    if r.returncode or not (d / "route.json").exists(): raise LoopStop(f"planner failed (status {r.returncode}): {d.parent / (d.name + '.log')}")
    return d / "route.json"


def fly(route, out_path, log):
    log(f"flying {route}")
    with open(out_path, "w") as out:
        p = subprocess.Popen([sys.executable, "-m", "f19.cli.fly", "--route", str(route), "--auto", "--director", "--memlog",
                              "--exit-on-done", "--plain"], stdout=out, stderr=subprocess.STDOUT)
        try: code = p.wait()
        except KeyboardInterrupt:
            p.send_signal(signal.SIGINT); p.wait(30); raise
    if code not in FLY_EXITS: raise LoopStop(f"fly exited {code}: {out_path}")
    log(f"fly: {FLY_EXITS[code]}")
    return code


def run(a, connect, log, root):
    if a.from_roster:
        with connect() as emu:
            g = Game(emu, log)
            if g.ds is None: raise LoopStop("START is not running")
            if not g.pilot_active(): raise LoopStop("the pilot is not Active")
            g.deal_from_roster(make_spec(a)); g.to_arming()
    for n in range(1, a.missions + 1):
        log(f"=== mission {n} of {a.missions}")
        with connect() as emu:
            g = Game(emu, log)
            if g.ds is None or not g.in_arming(): raise LoopStop("START is not on the arming screen")
            loadout, settings = choose(g, a), g.settings()
            log(f"loadout bays {loadout.bays}; " + json.dumps(settings))
        route = plan(root / f"plan_{n}", settings, loadout, log)
        with connect() as emu:
            g = Game(emu, log)
            g.arm(loadout); g.to_options(); g.begin()
        fly(route, root / f"fly_{n}.log", log)
        with connect() as emu:
            g = Game(emu, log)
            g.through_end()
            if not g.pilot_active(): raise LoopStop("the pilot is not Active")
            if n < a.missions:
                g.deal_from_roster(make_spec(a))
                g.to_arming()
    log("loop finished")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--missions", type=int, default=2)
    ap.add_argument("--length", help="length bucket for the deals: x8 / x9 / x10 / x11, or e.g. x9+")
    ap.add_argument("--no-sa14", action="store_true", help="deal no mission with a target in an SA-14 cell")
    ap.add_argument("--from-roster", action="store_true", help="start on the duty roster (a new mission pending): deal one first")
    a = ap.parse_args(argv)
    from f19.emulator import Emulator
    root = S.logs / "loop" / time.strftime("%m%d_%H%M%S"); root.mkdir(parents=True)
    logf = open(root / "loop.log", "a")
    def log(m):
        line = f"{time.strftime('%H:%M:%S')} {m}"; print(line, flush=True); print(line, file=logf, flush=True)
    def stop(*_): raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    log(f"loop logs in {root}")
    try: run(a, Emulator, log, root)
    except LoopStop as e: log(f"STOPPED: {e}"); return 1
    except KeyboardInterrupt: log("stopped by signal"); return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
