"""KeyLog: keys are recorded only while .on (the landing), and still reach the emulator either way."""
from f19.pilot.keylog import KeyLog


class Emu:
    def __init__(self): self.sent = []
    def tap(self, key, hold_secs=0.05): self.sent.append(("tap", key))
    def key_down(self, key): self.sent.append(("down", key))
    def key_up(self, key): self.sent.append(("up", key))
    def scan_tap(self, code, hold_secs=0.5, shift=False): self.sent.append(("scan", code))


class Clock:
    def now(self): return 12.0


def test_logs_only_while_on_and_always_forwards(tmp_path):
    p = tmp_path / "nav" / "1.keys.txt"
    emu = Emu(); k = KeyLog(emu, p, Clock())
    k.tap("down", 0.5); k.note("TICK ignored")
    assert not p.exists()
    k.on = True
    k.note("TICK alt 100"); k.key_down("right"); k.tap("down", 0.5); k.scan_tap(0x0C, 0.2); k.key_up("right")
    lines = p.read_text().splitlines()
    assert lines == ["12.00 TICK alt 100", "12.00 down right", "12.00 tap down 0.50", "12.00 scan 0xc 0.20", "12.00 up right"]
    assert [e[0] for e in emu.sent] == ["tap", "down", "tap", "scan", "up"]
