"""Set a KIA (or Retired) pilot back to Active, in ROSTER.FIL and in the running game's memory.

  python scripts/revive_pilot.py                 # list the pilots and their status, change nothing
  python scripts/revive_pilot.py SIMON           # SIMON -> Active (file + memory)
  python scripts/revive_pilot.py SIMON --file-only

ROSTER.FIL (F19_GAME_DIR) is 802 bytes: a u16 header, then 10 records of 0x50 (name at +2, status u16 at +0x4E:
0 Active, 1 Retired, 2 KIA; scripts/build_roster.py). The file is backed up to F19_DATA/saves/ before it is written.

The game keeps its own copies of the roster in memory (START's pilot block and a second copy; 2026-11-07 two were
found), and END rewrites the file from memory, so editing the file alone is undone by the next debrief while START
is running. Unless --file-only, the script connects to the automation socket (one client at a time: stop the loop /
fly first), finds every in-memory record with this name and a non-Active status, and pokes the status to 0. It only
writes those status words and sends no keys. Best used with the game on the duty roster.
"""
import argparse, shutil, struct, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from f19.core.settings import settings as S  # noqa: E402

PILOTS, RECORD, HEADER, NAME_AT, STATUS_AT = 10, 0x50, 2, 2, 0x4E
STATUS = {0: "Active", 1: "Retired", 2: "KIA"}
RAM = 0xA0000                       # conventional memory: where DOS programs live


def name_of(rec): return rec[NAME_AT:NAME_AT + 30].split(b"\0")[0].decode("latin-1")


def records(data):
    for i in range(PILOTS):
        off = HEADER + i * RECORD
        yield i, off, data[off:off + RECORD]


def revive_memory(name, quiet=False):
    from f19.emulator.automation import connect
    want = name.encode("latin-1") + b"\0"
    with connect() as emu:
        mem = b"".join(emu.peek(a, 0x10000) for a in range(0, RAM, 0x10000))
        hits, i = [], -1
        while (i := mem.find(want, i + 1)) >= 0:
            rec = i - NAME_AT
            if rec < 0 or rec + RECORD > len(mem): continue
            st = struct.unpack_from("<H", mem, rec + STATUS_AT)[0]
            if st in (1, 2):                         # a roster record with this name, not Active: the status word
                emu.poke(rec + STATUS_AT, b"\0\0"); hits.append((rec, st))
        for rec, st in hits: print(f"  memory {rec:#07x}: {STATUS[st]} -> Active")
        if not hits: print("  memory: no non-Active record with that name (already Active, or the game is not in START/END)")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("name", nargs="?", help="pilot name as on the roster (case-insensitive); omit to list")
    ap.add_argument("--file-only", action="store_true", help="edit ROSTER.FIL only, don't touch the running game")
    ap.add_argument("--memory-only", action="store_true", help="poke the running game only, leave ROSTER.FIL")
    a = ap.parse_args()
    path = S.game_dir / "ROSTER.FIL"
    data = bytearray(path.read_bytes())
    if len(data) != HEADER + PILOTS * RECORD: sys.exit(f"{path}: {len(data)} bytes, expected {HEADER + PILOTS * RECORD}")
    for i, _, rec in records(data):
        if name_of(rec): print(f"  {i}: {name_of(rec):<20} {STATUS.get(struct.unpack_from('<H', rec, STATUS_AT)[0], '?')}")
    if not a.name: return
    match = [(i, off, rec) for i, off, rec in records(data) if name_of(rec).upper() == a.name.upper()]
    if not match: sys.exit(f"no pilot named {a.name!r} in {path}")
    name = name_of(match[0][2])
    if not a.memory_only:
        changed = [(i, off) for i, off, rec in match if struct.unpack_from("<H", rec, STATUS_AT)[0] != 0]
        if changed:
            backup = S.saves / f"ROSTER.FIL.before-revive-{time.strftime('%Y%m%d_%H%M%S')}"
            backup.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(path, backup)
            for i, off in changed: struct.pack_into("<H", data, off + STATUS_AT, 0); print(f"  file: slot {i} {name} -> Active")
            path.write_bytes(data); print(f"  backup: {backup}")
        else: print(f"  file: {name} is already Active")
    if not a.file_only:
        try: revive_memory(name)
        except (OSError, ConnectionError) as e: print(f"  memory: not changed (no game on the automation socket: {e})")


if __name__ == "__main__":
    main()
