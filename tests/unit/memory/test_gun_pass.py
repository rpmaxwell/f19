"""cli.gun_pass: snapshot parsing, engagement grouping and the report, on synthetic snapshots (no game files)."""
import json
import struct

from f19.cli import gun_pass as G
from f19.memory import addresses as A


def _snap(path, t, rounds, px=1000, py=2000, alt=450, hdg=0, sites=(), frame=100, fs=4, opp=2):
    b = bytearray(0xC000)
    def put(off, v, fmt="<H"): struct.pack_into(fmt, b, off - 0x490, v)
    put(0x4EF0, opp); put(0x4EFC, fs); put(0x5520, frame); put(0x94EE, px); put(0x94FE, py); put(0x46E0, alt)
    put(0x46DA, int(hdg / 360 * 65536)); put(0x46DE, 0, "<h"); put(0x7F94, 27 * 190); put(0x551C, 20)
    struct.pack_into("<H", b, 0x40A5C - G.BASE, rounds)
    struct.pack_into("<H", b, A.N_TARGETS - G.BASE, len(sites))
    for k, (x, y, typ, fl, al) in enumerate(sites): struct.pack_into("<HHHHH", b, A.TARGETS - G.BASE + 16 * k + 2, x, y, typ, fl, al)
    path.write_bytes(bytes(b))


def _run(tmp_path, rounds_by_t, site_alerts):
    d = tmp_path / "memlog" / "1"; d.mkdir(parents=True)
    (d / "windows.json").write_text(json.dumps({"offset": 0, "windows": [["egame_data", 0, 1], ["world_CE", 0, 1]]}))
    for i, (t, r) in enumerate(rounds_by_t):
        _snap(d / f"snap_{t}.bin", t, r, py=2000 - 64 * 10 + i * 64, frame=100 + 8 * i, sites=[(1000, 1000, 6, 0x6, site_alerts[i])])
    return d


def test_read_snap_fields(tmp_path):
    d = _run(tmp_path, [(100.0, 650)], [0]); s = G.read_snap(d / "snap_100.0.bin")
    assert (s["rounds"], s["opp"], s["fs"], s["alt"], s["kt"]) == (650, 2, 4, 450, 190)
    assert s["sites"] == [(0, 1000, 1000, 6, 0x6, 0)]


def test_old_layout_snapshot_is_skipped(tmp_path):
    p = tmp_path / "snap_1.0.bin"; p.write_bytes(bytes(0xC000)); assert G.read_snap(p) is None


def test_engagements_merge_close_drops():
    rows = [dict(t=t, rounds=r) for t, r in [(0, 650), (5, 640), (10, 640), (15, 630), (60, 630), (65, 620)]]
    assert G.engagements(rows) == [(1, 3), (5, 5)]


def test_report_lists_the_site_alert_rises_and_the_end_state(tmp_path):
    d = _run(tmp_path, [(0.0, 650), (2.0, 650), (4.0, 640), (6.0, 640)], [0, 64, 128, 128])
    rows = [G.read_snap(f) for f in sorted(d.glob("snap_*.bin"), key=lambda p: float(p.stem[5:]))]
    text = "\n".join(G.report(rows, None, km=15))
    assert "engagement 1: rounds 650 -> 640" in text and "highest alert 128, 2 alert rises" in text and "alive at the end" in text
    assert abs(G.bearing_off(rows[0], rows[0]["sites"][0])) < 1.0               # the site is dead ahead (north) of a plane heading 0


def test_no_rounds_fired(tmp_path):
    d = _run(tmp_path, [(0.0, 650), (2.0, 650)], [0, 0])
    rows = [G.read_snap(f) for f in sorted(d.glob("snap_*.bin"))]
    assert G.report(rows, None) == ["no rounds fired in this run"]
