"""F-19 aircraft identification exam: switch the START.EXE check on/off and build a PDF recognition guide.

    python research/scripts/airid_quiz.py status
    python research/scripts/airid_quiz.py enable        # re-instate the exam (original bytes)
    python research/scripts/airid_quiz.py disable       # exam always says "Correct" (the DOSBox-era copy)
    uv run --with reportlab --with pillow python research/scripts/airid_quiz.py guide [--out F.pdf]

Findings are written up in docs/game/start-exe.md (2026-11-16). Self-contained: imports nothing from f19.
Tested only against F-19 v435.04 START.EXE (87061 bytes, EXEPACKed).
"""
import argparse
import os
import struct
import sys
from pathlib import Path

GAME_DIR = Path(os.environ.get("F19_GAME_DIR", "~/Documents/F-19 Stealth Fighter/MPS/F19")).expanduser()
DATA_DIR = Path(os.environ.get("F19_DATA", "~/f19-data")).expanduser()
DS = 0x10000                      # START.EXE data segment starts 0x10000 into the unpacked image
NAME_TABLE = DS + 0x5454          # 20 near pointers to the exam's aircraft names
SPK_OFFSET_TABLE = DS + 0x542C    # 20 offsets of each picture inside AIRID.SPK

# (unpacked-image address, bytes when the exam is ON, bytes when it is bypassed)
PATCHES = [
    (0x918E, bytes([0xE8, 0x57, 0x79]), bytes([0x90, 0x90, 0x90])),  # call menu_select(0x0AE8)  <-> 3 NOPs
    (0x91B9, bytes([0x3B, 0x46, 0xEC]), bytes([0x89, 0x46, 0xEC])),  # cmp ax,[bp-14h]           <-> mov [bp-14h],ax
    (0x91BC, bytes([0x74, 0x03]), bytes([0xEB, 0x03])),              # je correct                <-> jmp correct
]


# ---------------------------------------------------------------- EXEPACK
def unpack(exe: bytes):
    """Return (image, origin) where origin[i] is the packed-file offset of image byte i (literal runs only)."""
    hdr = struct.unpack_from("<14H", exe, 0)
    base = hdr[4] * 16
    cs = hdr[11]
    ep = base + cs * 16
    f = struct.unpack_from("<8H2s", exe, ep)
    if f[8] != b"RB":
        raise SystemExit("START.EXE is not EXEPACKed as expected")
    out = bytearray(f[6] * 16)
    origin = [None] * len(out)
    src = ep - 1
    while exe[src] == 0xFF:
        src -= 1
    dst = len(out)
    while True:
        op = exe[src]; src -= 1
        n = struct.unpack_from("<H", exe, src - 1)[0]; src -= 2
        if op & 0xFE == 0xB0:           # fill
            fb = exe[src]; src -= 1
            dst -= n
            out[dst:dst + n] = bytes([fb]) * n
        elif op & 0xFE == 0xB2:         # literal copy
            src -= n; dst -= n
            out[dst:dst + n] = exe[src + 1:src + 1 + n]
            for i in range(n):
                origin[dst + i] = src + 1 + i
        else:
            raise SystemExit("bad EXEPACK opcode %02x" % op)
        if op & 1:
            return bytes(out), origin


def quiz_state(img: bytes):
    on = all(img[a:a + len(x)] == x for a, x, _ in PATCHES)
    off = all(img[a:a + len(y)] == y for a, _, y in PATCHES)
    return "on" if on else "off" if off else "unknown"


def cmd_status(_a):
    img, _ = unpack((GAME_DIR / "START.EXE").read_bytes())
    print("aircraft ID exam:", {"on": "ENABLED (original code)", "off": "BYPASSED (always Correct)",
                                "unknown": "UNKNOWN (bytes match neither; other version?)"}[quiz_state(img)])


def cmd_set(a, enable):
    path = GAME_DIR / "START.EXE"
    exe = path.read_bytes()
    img, origin = unpack(exe)
    state = quiz_state(img)
    if state == "unknown":
        raise SystemExit("refusing to patch: bytes at the patch sites are not the known on/off forms")
    if state == ("on" if enable else "off"):
        print("already", "enabled" if enable else "bypassed"); return
    backup = path.with_name("START.EXE.before-airid-%s" % ("enable" if enable else "disable"))
    if not backup.exists():
        backup.write_bytes(exe)
    new = bytearray(exe)
    for addr, on, off in PATCHES:
        old, repl = (off, on) if enable else (on, off)
        for i, b in enumerate(repl):
            po = origin[addr + i]
            if po is None or exe[po] != old[i]:
                raise SystemExit("patch site %x is not in a literal EXEPACK block" % (addr + i))
            new[po] = b
    path.write_bytes(new)
    after, _ = unpack(bytes(new))
    assert quiz_state(after) == ("on" if enable else "off")
    print("exam", "ENABLED" if enable else "BYPASSED", "- backup:", backup.name)


# ---------------------------------------------------------------- AIRID.SPK pictures
def lzw_rle(data: bytes, want_pixels: int):
    """START.EXE 0x4c62..0x4e98: ARC-style LZW (9..maxbits, LSB first, no clear code) + RLE90 + 4-bit pixels."""
    hdr = data[0]
    nibble = hdr < 0x80
    maxbits = hdr if nibble else (-hdr) & 0xFF
    pos, nbits = 8, len(data) * 8

    def read(n):
        nonlocal pos
        if pos + n > nbits:
            raise EOFError
        v = 0
        for i in range(n):
            p = pos + i
            v |= ((data[p >> 3] >> (p & 7)) & 1) << i
        pos += n
        return v

    def fresh():
        return [0xFFFF] * 8192, list(range(256)) + [0] * (8192 - 256)

    prefix, suffix = fresh()
    width, mask, dx, prev, first = 9, 0x1FF, 0x100, 0, 0
    need = want_pixels // 2 if nibble else want_pixels
    raw, esc, last = bytearray(), False, 0

    while len(raw) < need:
        try:
            code = read(width) & mask
        except EOFError:
            break
        c, s = (prev if code >= dx else code), bytearray()
        while c != 0xFFFF:
            s.append(suffix[c]); c = prefix[c]
        s.reverse()
        if code >= dx:
            s.append(first)
        cx = dx if code >= dx else code
        first = s[0]
        for b in s:
            if esc:
                esc = False
                if b == 0:
                    raw.append(0x90); last = 0x90
                else:
                    raw.extend(bytes([last]) * (b - 1))
            elif b == 0x90:
                esc = True
            else:
                raw.append(b); last = b
        suffix[dx], prefix[dx] = first, prev
        dx += 1
        if dx > mask:
            width += 1; mask = (mask << 1) | 1
        if width > maxbits:
            width, mask, dx = 9, 0x1FF, 0x100
            prefix, suffix = fresh()
        prev = cx
    raw = bytes(raw[:need])
    if not nibble:
        return raw
    pix = bytearray()
    for b in raw:
        pix += bytes([b & 15, b >> 4])
    return bytes(pix)


def load_exam():
    """-> [(name, 320x200 pixel bytes)] in the exam's list order."""
    img, _ = unpack((GAME_DIR / "START.EXE").read_bytes())
    ptrs = struct.unpack_from("<20H", img, NAME_TABLE)
    names = []
    for p in ptrs:
        raw = img[DS + p:img.index(b"\0", DS + p)]
        names.append(raw.replace(b"\x01", b"I").decode("ascii"))   # the game's font maps glyph 1 to a capital I
    offs = list(struct.unpack_from("<20H", img, SPK_OFFSET_TABLE))
    spk = (GAME_DIR / "AIRID.SPK").read_bytes()
    ends = offs[1:] + [len(spk)]
    return [(n, lzw_rle(spk[o:e], 64000)) for n, o, e in zip(names, offs, ends)]


# ---------------------------------------------------------------- PDF guide
INFO = {  # (side, role, how to tell it apart - read off the exam's own drawings)
    "F-14D Tomcat": ("US Navy", "Fleet fighter", "Swing wings (dashed = forward position), twin tails, wide flat body between the engines."),
    "F-15C Eagle": ("USAF", "Air-superiority fighter", "Big swept wing with clipped tips, twin tails mounted outboard, boxy twin-engine rear."),
    "F-16C Falcon": ("USAF", "Light fighter", "Single engine and tail, small delta-ish wing with wingtip missile rails, wide tailplanes."),
    "F/A-18 Hornet": ("US Navy / USMC", "Fighter-attack", "Trapezoid wing with long root extensions, twin tails, wingtip rails."),
    "AV-8B Harrier": ("USMC / RAF", "VTOL attack", "Outrigger wheels under the wings, mid-body nozzles, single tall tail, narrow tail booms."),
    "EF-111A Raven": ("USAF", "Electronic warfare", "Swing wings, one tall fin, long slim body; no weapons stations."),
    "A-6E Intruder": ("US Navy", "All-weather attack", "Fat nose with side-by-side seats, moderately swept wing, single tall tail."),
    "A-10A Thunderbolt": ("USAF", "Tank killer", "Only straight, unswept wing; twin engine pods and twin tails at the back."),
    "B-1B Bomber": ("USAF", "Strategic bomber", "Swing wings blended into the body, four engines in two pairs, long pointed nose."),
    "E-3C Sentry": ("USAF / NATO", "AWACS radar plane", "Airliner shape with a round rotodome over the fuselage, four engines."),
    "MiG-21 Fishbed": ("Soviet", "Light interceptor", "Small stubby delta wing, round nose intake, a single fin."),
    "MiG-25 Foxbat": ("Soviet", "High-speed interceptor", "Large trapezoid wings, twin tails set outboard, long slim nose."),
    "MiG-23 Flogger": ("Soviet", "Swing-wing fighter", "Swing wings (dashed = forward), single engine, short body with a single fin."),
    "MiG-29 Fulcrum": ("Soviet", "Air-superiority fighter", "Twin tails, wing-root extensions, two close-set engines; looks like a small F-15."),
    "MiG-31 Foxhound": ("Soviet", "Long-range interceptor", "Foxbat family: bigger and longer, twin outboard tails, wing stores."),
    "Su-24 Fencer": ("Soviet", "Swing-wing bomber", "Swing wings (dashed = forward), side-by-side seats, wide tailplane, twin engines."),
    "Yak-38 Forger": ("Soviet Navy", "VTOL fighter", "Long thin body, high-mounted wing, lift-jet vents behind the cockpit (the grille marks)."),
    "Su-27 Flanker": ("Soviet", "Air-superiority fighter", "Very long, blended body; large wing-root extensions; twin tails and twin engines."),
    "Tu-26 Backfire": ("Soviet", "Swing-wing bomber", "Large swing-wing bomber, engines at the rear root, long slim body."),
    "Il-76 Mainstay": ("Soviet", "AWACS radar plane", "Transport airframe with a round rotodome; compare with the E-3C (swept wing, engine pods)."),
}
QUICK = [
    ("Swing wings (dashed outline shows forward sweep)", "F-14D, EF-111A, B-1B, MiG-23, Su-24, Tu-26"),
    ("Rotodome (radar disc on the back)", "E-3C Sentry, Il-76 Mainstay"),
    ("Straight, unswept wings", "A-10A"),
    ("VTOL (outriggers / lift jets)", "AV-8B Harrier, Yak-38 Forger"),
    ("Delta wing", "MiG-21 Fishbed (F-16C is only delta-like)"),
    ("Single tail", "F-16C, AV-8B, A-6E, EF-111A, MiG-21, MiG-23, Su-24, Yak-38"),
    ("Twin tails", "F-14D, F-15C, F/A-18, A-10A, MiG-25, MiG-29, MiG-31, Su-27"),
]


def cmd_guide(a):
    from PIL import Image
    from reportlab.lib.colors import HexColor, black, white
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    exam = load_exam()
    ims = []
    for name, pix in exam:                      # the picture occupies the top-left 160x79 of the 320x200 frame
        im = Image.new("L", (160, 79))
        im.putdata([255 if pix[y * 320 + x] == 15 else 0 for y in range(79) for x in range(160)])
        ims.append(im.resize((640, 316), Image.BICUBIC))

    out = Path(a.out or DATA_DIR / "guides" / "f19-aircraft-id-guide.pdf").expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    W, H = letter
    M = 36
    c = canvas.Canvas(str(out), pagesize=letter)
    c.setTitle("F-19 Stealth Fighter - Aircraft Identification Guide")
    c.setAuthor("f19 project")
    ink, rule = HexColor("#1b1b1b"), HexColor("#9a9a9a")

    def header(title, sub):
        c.setFillColor(ink); c.setFont("Helvetica-Bold", 17); c.drawString(M, H - M - 12, title)
        c.setFont("Helvetica", 9); c.setFillColor(HexColor("#555555")); c.drawString(M, H - M - 25, sub)
        c.setStrokeColor(ink); c.setLineWidth(1.2); c.line(M, H - M - 31, W - M, H - M - 31)

    def footer(n):
        c.setFont("Helvetica", 8); c.setFillColor(HexColor("#777777"))
        c.drawString(M, M - 14, "F-19 Stealth Fighter, Aircraft Identification Exam. Pictures are the exam's own (AIRID.SPK).")
        c.drawRightString(W - M, M - 14, "Page %d" % n)

    colw, imgw = (W - 2 * M) / 2, 2.3 * 72
    imgh = imgw * 316 / 640
    rowh = imgh + 52

    def plate(i, x, y):                          # y = top of the cell
        name = exam[i][0]
        side, role, cue = INFO[name]
        c.drawImage(ImageReader(ims[i]), x, y - imgh, imgw, imgh)
        c.setStrokeColor(rule); c.setLineWidth(0.6); c.rect(x, y - imgh, imgw, imgh, fill=0, stroke=1)
        c.setFillColor(ink); c.setFont("Helvetica-Bold", 11.5); c.drawString(x, y - imgh - 13, "%d. %s" % (i + 1, name))
        c.setFont("Helvetica", 8.2); c.setFillColor(HexColor("#444444"))
        c.drawString(x, y - imgh - 24, "%s  |  %s" % (side, role))
        words, line, ly = cue.split(), "", y - imgh - 34
        for w in words:
            t = (line + " " + w).strip()
            if c.stringWidth(t, "Helvetica-Oblique", 8) > colw - 14:
                c.setFont("Helvetica-Oblique", 8); c.drawString(x, ly, line); ly -= 9; line = w
            else:
                line = t
        c.setFont("Helvetica-Oblique", 8); c.drawString(x, ly, line)

    pages = [("Western and allied aircraft", "Left column of the exam's list - plan view, nose to the right", range(0, 10)),
             ("Soviet aircraft", "Right column of the exam's list - plan view, nose to the right", range(10, 20))]
    for n, (title, sub, rng) in enumerate(pages, 1):
        header("Aircraft Identification Guide - " + title, sub)
        top = H - M - 44
        for k, i in enumerate(rng):
            plate(i, M + (k % 2) * colw, top - (k // 2) * rowh)
        footer(n); c.showPage()

    header("Aircraft Identification Guide - quick key", "Narrow it down by shape, then check the plate")
    y = H - M - 62
    c.setFillColor(ink); c.setFont("Helvetica-Bold", 11); c.drawString(M, y, "Shape"); c.drawString(M + 270, y, "Aircraft")
    c.line(M, y - 5, W - M, y - 5); y -= 22
    for k, v in QUICK:
        c.setFont("Helvetica", 10); c.drawString(M, y, k); c.drawString(M + 270, y, v); y -= 19
    y -= 14
    c.setFont("Helvetica-Bold", 11); c.drawString(M, y, "How the exam works"); y -= 18
    c.setFont("Helvetica", 9.5)
    for t in ["A new pilot sees one of the 20 pictures at random (it animates). Pick its name from the list of 20 and press the",
              "Selector (fire) button. The exam is taken once per pilot. The answer list is in the same order as this guide:",
              "the ten Western aircraft down the left column, the ten Soviet aircraft down the right.",
              "",
              "By START.EXE's code a wrong answer is final: the new pilot's roster entry is wiped (\"Failed ID\")."]:
        c.drawString(M, y, t); y -= 13
    footer(3); c.showPage()
    c.save()
    print("wrote", out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("enable").set_defaults(fn=lambda a: cmd_set(a, True))
    sub.add_parser("disable").set_defaults(fn=lambda a: cmd_set(a, False))
    g = sub.add_parser("guide"); g.add_argument("--out"); g.set_defaults(fn=cmd_guide)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
