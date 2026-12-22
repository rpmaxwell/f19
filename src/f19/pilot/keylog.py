"""KeyLog: a pass-through wrapper around the Emulator's key API that records every key sent while the landing phase flies
(2026-11-10: the first bank-tap landing crashed with the pitch never following its commands, and nothing recorded which pitch keys went out).

Lines go to logs/nav/<id>.keys.txt: `t kind key hold` for each key event, and `t TICK ...` once per landing tick (state and the
Command's pitch / heading fields), so keys and effects line up. Off (and no file) outside the landing."""
from pathlib import Path


class KeyLog:
    def __init__(self, emu, path, clock):
        self.emu, self.path, self.clock, self.on, self._f = emu, Path(path), clock, False, None

    def __getattr__(self, name): return getattr(self.emu, name)         # held, release_arrows, close, ... pass through

    def _w(self, line):
        try:
            if self._f is None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self._f = self.path.open("a", buffering=1)
            self._f.write(f"{self.clock.now():.2f} {line}\n")
        except OSError: pass                                            # a log must never break a flight

    def note(self, line):
        if self.on: self._w(line)

    def tap(self, key, hold_secs=0.05):
        if self.on: self._w(f"tap {key} {hold_secs:.2f}")
        return self.emu.tap(key, hold_secs)

    def scan_tap(self, code, hold_secs=0.5, shift=False):
        if self.on: self._w(f"scan {code:#x} {hold_secs:.2f}{' shift' if shift else ''}")
        return self.emu.scan_tap(code, hold_secs, shift=shift)

    def key_down(self, key):
        if self.on: self._w(f"down {key}")
        return self.emu.key_down(key)

    def key_up(self, key):
        if self.on: self._w(f"up {key}")
        return self.emu.key_up(key)

    def __enter__(self): return self
    def __exit__(self, *a): return False
