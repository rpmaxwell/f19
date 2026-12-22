# START.EXE: the aircraft identification exam (2026-11-16)

F-19's copy-protection check: a new pilot is shown a picture of one of 20 aircraft and must pick its name from a list
(the manual had the silhouettes). The F-19 v435.04 install we run (`START.EXE`, 87061 bytes) had the check **bypassed**: it
always scored "Correct". It is re-instated with `research/scripts/airid_quiz.py enable`; the PDF guide is made by
`airid_quiz.py guide` (output `~/f19-data/guides/f19-aircraft-id-guide.pdf`).

**How it was established:** static disassembly of the EXEPACK-unpacked START.EXE (the unpacker is in the script).
Not yet tested in a live game (no flight or new pilot was run after the patch). Difficulty is irrelevant to the exam.

## Where the code is (unpacked image addresses; DS = image + 0x10000)

- Exam routine: `0x8f12`. Pilot record pointer `[0xd066]`; if `rec+0x22 == 1` the exam is skipped (already passed), so
  **it runs once per pilot**, not once per game start. Answer = `rand(20)` (`call 0x40ae`), stored at `bp-0x18`.
- Picture: `airid.spk` entry `table[0x542c + 2*answer]` (20 word offsets), loaded by `0x4acb`, decoded by `0x4c62`.
- Names: 20 near pointers at DS:0x5454; the list is drawn in two columns of 10 (x=0x2e and x=0x9f). Index = answer.
  Order: F-14D, F-15C, F-16C, F/A-18, AV-8B, EF-111A, A-6E, A-10A, B-1B, E-3C | MiG-21, MiG-25, MiG-23, MiG-29, MiG-31,
  Su-24, Yak-38, Su-27, Tu-26, Il-76 (the game's font prints byte 0x01 as "I").
- Choice read by `call 0x0ae8` (the menu-select routine used by every START menu: 5 args, returns the index in AX).
- Correct: `rec+0x22 = 1`. Wrong (`0x9259`): the pilot's record fields are zeroed and its name set to "Failed ID" (the new
  pilot is discarded; read from the code, not seen live).

## The bypass (3 sites; ON = original, OFF = as shipped in our copy)

| address | ON | OFF |
|---|---|---|
| `0x918e` | `E8 57 79` call 0x0ae8 | `90 90 90` (AX is left over, the call is gone) |
| `0x91b9` | `3B 46 EC` cmp ax,[bp-14h] | `89 46 EC` mov [bp-14h],ax (choice := answer) |
| `0x91bc` | `74 03` je | `EB 03` jmp (always "Correct") |

The patched bytes all sit in literal EXEPACK blocks, so they can be changed in place in the packed file. The OFF bytes are
what was found in the shipped file: it is not a DOSBox-X change (the fork's source has nothing about it).
Backups: `START.EXE.nocheck-20261116` (the bypassed original) in the game dir.

## AIRID.SPK picture format

20 entries (offsets above), each ~520-780 bytes: byte 0 = max code width (>= 0x80 = no 4-bit expansion; here 0x0b),
then an ARC-style LZW stream (9..11 bits, LSB first, no clear code, table reset when the width would pass the maximum),
then RLE90 (`0x90 n` repeats the last byte n-1 more times, `0x90 0` is a literal 0x90), then each byte is two 4-bit
pixels (low nibble first). 320x200; the plan-view drawing is the top-left 160x79 (colour 15 = paper, 5 = ink and the
rest of the frame).
