"""Tests for the multicarts of `crates/cart/src/board/menu.rt` and `outer.rt`.

Each row gives register writes and what they must select, worked out from the register tables of
the wiki pages listed in those files. They pin the wiki's text, not a console.
"""
import os
import subprocess
import tempfile
import unittest

from cart_helpers import nes2, run_cartcheck
from harness import STATECHECK
from test_board_multi import H, HEADER, READ_PRG, V, chr_rom, halves, twice, wide
from test_board_paged import prg_rom

LOW, HIGH = "first nametable", "second nametable"

# (mapper, submapper, 8 KiB pages of PRG ROM, 8 KiB banks of CHR ROM, writes, pages seen, CHR bank, mirroring)
MENU = [
    (29, 0, 16, 4, "w 8000 0D", halves(3, 7), 1, HEADER),
    (29, 0, 16, 4, "w FFFF E7", halves(1, 7), 3, HEADER),
    # 63: A9-A2 the bank, A1 the 32 KiB mode, A0 the mirroring.
    (63, 0, 256, 0, "", twice(0), 0, V),
    (63, 0, 256, 0, "w 8015 00", twice(5), 0, H),
    (63, 0, 256, 0, "w 8016 FF", wide(2), 0, V),
    (63, 0, 256, 0, "w 81FD 00", twice(127), 0, H),
    (63, 1, 256, 0, "w 81FD 00", twice(127), 0, H),
    (81, 0, 8, 4, "", halves(0, 3), 0, HEADER),
    (81, 0, 8, 4, "w 8009 00", halves(2, 3), 1, HEADER),
    (81, 0, 8, 4, "w FFF6 FF", halves(1, 3), 2, HEADER),
    (174, 0, 16, 8, "w FF5B 00", twice(5), 5, H),
    # 214 has 16 KiB of PRG and 8 of CHR to a game, 217 32 KiB of PRG and one more CHR line.
    (214, 0, 8, 4, "", twice(0), 0, HEADER),
    (214, 0, 8, 4, "w 8004 FF", twice(1), 1, HEADER),
    (214, 0, 8, 4, "w FFFB 00", twice(2), 2, HEADER),
    (214, 0, 8, 4, "w 800C 00", twice(3), 3, HEADER),
    (217, 0, 16, 8, "", wide(0), 0, HEADER),
    (217, 0, 16, 8, "w 8005 FF", wide(1), 5, HEADER),
    (217, 0, 16, 8, "w FFFA 00", wide(2), 2, HEADER),
    (217, 0, 16, 8, "w 800F 00", wide(3), 7, HEADER),
    (217, 0, 16, 8, "w 7FFF 00", wide(0), 0, HEADER),
    (174, 0, 16, 8, "w FFD6 00", wide(2), 3, V),
    # 277: UNROM in the first 128 KiB, NROM in the second, where bit 5 locks the byte.
    (277, 0, 32, 0, "", wide(4), 0, V),
    (277, 0, 32, 0, "w 8000 C5", halves(5, 7), 0, V),
    (277, 0, 32, 0, "w FFFF 17", twice(7), 0, H),
    (277, 0, 32, 0, "w 8000 1C", wide(6), 0, H),
    (277, 0, 32, 0, "w 8000 0B", twice(11), 0, V),
    (277, 0, 32, 0, "w 8000 2B;w 8000 15", twice(11), 0, V),
    (277, 0, 32, 0, "w 8000 25;w 8000 19", twice(9), 0, H),
    # Page 16's number is at $8100 then.
    (277, 0, 32, 0, "w 8100 FF", halves(0, 7), 0, H),
    # 280: UNROM in the last 128 KiB; a reset changes to the other 512, with a latch of the address.
    (280, 0, 80, 0, "", halves(32, 39), 0, V),
    (280, 0, 80, 0, "w 8002 03", halves(35, 39), 0, V),
    (280, 0, 80, 0, "w C100 FF", halves(38, 39), 0, V),
    (280, 0, 80, 0, "rst 0", twice(0), 0, V),
    (280, 0, 80, 0, "rst 0;w 8014 07", halves(5, 0), 0, V),
    (280, 0, 80, 0, "rst 0;w FF57 00", halves(20, 16), 0, H),
    (280, 0, 80, 0, "rst 0;w 80D4 00", twice(21), 0, V),
    (280, 0, 80, 0, "rst 0;w 80D7 00", wide(10), 0, H),
    (280, 0, 80, 0, "w 8000 03;rst 0;w 80D6 05;rst 0", halves(32, 39), 0, V),
    # 235: chips 0 and 2 are the image's two MiB.
    (235, 0, 256, 0, "", wide(0), 0, H),
    (235, 0, 256, 0, "w 8005 00", wide(5), 0, H),
    (235, 0, 256, 0, "w A205 00", wide(37), 0, V),
    (235, 0, 256, 0, "w B80A 00", twice(21), 0, V),
    (235, 0, 256, 0, "w 8A03 00", twice(70), 0, H),
    (235, 0, 256, 0, "w 8401 00", wide(1), 0, LOW),
    (235, 0, 256, 0, "w A401 00", wide(1), 0, LOW),
    (261, 0, 32, 16, "w 82B3 00", twice(11), 3, H),
    (261, 0, 32, 16, "w 82C5 00", wide(5), 5, V),
    # 265: A9, A8, A6 and A5 the outer bank, A7 no fixed bank, A0 PRG A14, A13 the lock.
    (265, 0, 256, 0, "w 8122 05", halves(45, 47), 0, H),
    (265, 0, 256, 0, "w 8121 05", halves(44, 47), 0, V),
    (265, 0, 256, 0, "w 83E0 02", twice(122), 0, V),
    (265, 0, 256, 0, "w 83E1 05", wide(62), 0, V),
    (265, 0, 256, 0, "w A120 01;w 83E0 03", halves(43, 47), 0, V),
    (271, 0, 16, 16, "w 8000 1B", wide(1), 11, H),
    (271, 0, 16, 16, "w 8000 2C", wide(2), 12, V),
    # The ROM drives page 0's number at $8100, page 7's at $E100.
    (271, 0, 16, 16, "w 8100 FF", wide(0), 0, H),
    (271, 0, 16, 16, "w 8000 10;w E100 3F", wide(0), 7, H),
    (285, 0, 64, 0, "w 8000 1D", halves(29, 31), 0, V),
    (285, 0, 64, 0, "w 8000 6A", wide(5), 0, H),
    (285, 0, 64, 0, "w 8000 82", halves(2, 7), 0, LOW),
    (285, 0, 64, 0, "w 8000 A2", halves(2, 7), 0, HIGH),
    (285, 1, 64, 0, "w 8000 1D", halves(13, 15), 0, H),
    (285, 1, 64, 0, "w 8000 35", halves(29, 31), 0, V),
    (285, 1, 64, 0, "w 8000 56", wide(7), 0, V),
    (285, 1, 64, 0, "w 8000 B1", halves(25, 31), 0, HIGH),
    (285, 1, 64, 0, "w 8000 89", halves(1, 7), 0, LOW),
    (288, 0, 16, 8, "w 803D 00", wide(3), 5, H),
    (288, 0, 16, 8, "w 8013 00", wide(2), 3, V),
    (299, 0, 16, 16, "w 8000 A3", wide(2), 11, V),
    (299, 0, 16, 16, "w 8000 11", wide(1), 5, H),
    (300, 0, 16, 8, "w 8015 00", twice(5), 5, H),
    (300, 0, 16, 8, "w 801A 00", twice(6), 6, V),
    (338, 0, 32, 16, "w 800B 00", twice(11), 11, V),
    (338, 0, 32, 16, "w 8005 00", twice(5), 5, H),
    # 340: horizontal only for A5, A2 and A0 together.
    (340, 0, 64, 0, "w 802D 02", twice(13), 0, H),
    (340, 0, 64, 0, "w 8018 02", halves(26, 31), 0, V),
    (340, 0, 64, 0, "w 8030 07", twice(16), 0, V),
    (341, 0, 16, 8, "w 8502 00", twice(5), 5, H),
    (341, 0, 16, 8, "w 8300 00", twice(3), 3, V),
    (349, 0, 128, 0, "w 80CD 00", twice(13), 0, H),
    (349, 0, 128, 0, "w 800D 00", wide(6), 0, V),
    (349, 0, 128, 0, "w 880D 00", halves(13, 15), 0, V),
    (349, 0, 128, 0, "w 884C 00", halves(13, 15), 0, V),
    # 375: A10, A8, A6 and A5 the outer bank; A11 locks the lines and takes the bank from the byte.
    (375, 0, 256, 0, "w 8000 05", twice(0), 0, V),
    (375, 0, 256, 0, "w 8234 05", halves(13, 15), 0, V),
    (375, 0, 256, 0, "w 8235 05", halves(12, 15), 0, V),
    (375, 0, 256, 0, "w 8556 00", halves(117, 112), 0, H),
    (375, 0, 256, 0, "w 84B5 00", wide(38), 0, V),
    (375, 0, 256, 0, "w 84B4 00", twice(77), 0, V),
    (375, 0, 256, 0, "w 8A20 03;w 8000 05", halves(13, 15), 0, V),
    # 378: an AxROM game, or two UNROM games.
    (378, 0, 64, 0, "w 8003 00", wide(3), 0, LOW),
    (378, 0, 64, 0, "w 8017 00", wide(7), 0, HIGH),
    (378, 0, 64, 0, "w 802E 00", halves(29, 31), 0, H),
    (378, 0, 64, 0, "w 8021 00", halves(18, 23), 0, V),
    (379, 0, 16, 4, "w 8000 0E", wide(2), 3, HEADER),
    (380, 0, 64, 0, "", halves(0, 7), 0, V),
    (380, 0, 64, 0, "w 8056 00", halves(21, 23), 0, H),
    (380, 0, 64, 0, "w 8254 00", wide(10), 0, V),
    (380, 0, 64, 0, "w 8255 00", twice(21), 0, V),
    (380, 0, 64, 0, "w 8154 00", halves(21, 23), 0, V),
    (380, 1, 64, 0, "w 8154 00", halves(21, 31), 0, V),
    (380, 1, 64, 0, "w 8104 00", halves(1, 15), 0, V),
    (380, 1, 64, 0, "w 8004 00", halves(1, 7), 0, V),
    (380, 1, 64, 0, "w 8354 00", wide(10), 0, V),
    # 381: every reset changes to the other half.
    (381, 0, 64, 0, "w 8000 15", halves(11, 15), 0, HEADER),
    (381, 0, 64, 0, "rst 0", halves(16, 31), 0, HEADER),
    (381, 0, 64, 0, "rst 1;w 8000 03", halves(22, 31), 0, HEADER),
    (381, 0, 64, 0, "rst 0;rst 0;w 8000 03", halves(6, 15), 0, HEADER),
    (381, 0, 64, 0, "w A100 17", halves(2, 15), 0, HEADER),
    (382, 0, 128, 0, "w 8003 05", halves(29, 31), 0, V),
    (382, 0, 128, 0, "w 801B 02", wide(14), 0, H),
    (382, 0, 128, 0, "w 8022 01;w 801D 04", halves(20, 23), 0, V),
    (382, 0, 128, 0, "w C100 07", halves(6, 7), 0, V),
    (385, 0, 16, 0, "w 800B 00", twice(5), 0, H),
    (385, 0, 16, 0, "w 8004 00", twice(2), 0, V),
    (402, 0, 64, 0, "w 84CB 00", twice(11), 0, H),
    (402, 0, 64, 0, "w 848B 00", wide(5), 0, H),
    (402, 0, 64, 0, "w 841E 00", wide(15), 0, V),
    (409, 0, 64, 0, "w C01D 00", halves(29, 31), 0, HEADER),
    (409, 0, 64, 0, "w CFFE 00", halves(30, 31), 0, HEADER),
    (414, 0, 8, 4, "w A105 02", wide(1), 2, H),
    (414, 0, 8, 4, "w 8102 03", twice(1), 3, V),
    (414, 0, 8, 4, "w E100 02", wide(0), 0, V),
    # 429 starts in bank 1.
    (429, 0, 64, 4, "", wide(1), 0, HEADER),
    (429, 0, 64, 4, "w 8000 B6", wide(13), 2, HEADER),
    (429, 1, 64, 4, "", wide(1), 0, LOW),
    (429, 1, 64, 4, "w 8000 B6", wide(13), 2, HIGH),
    (429, 1, 64, 4, "w 8000 36", wide(13), 2, LOW),
    (429, 2, 16, 8, "", wide(0), 0, HEADER),
    (429, 2, 16, 8, "w 8000 0E", wide(3), 6, HEADER),
    (429, 2, 16, 8, "w 8000 0A", wide(2), 2, HEADER),
    (429, 2, 16, 8, "w E100 0F", wide(0), 3, HEADER),
    (435, 0, 256, 0, "", halves(0, 7), 0, V),
    (435, 0, 256, 0, "w 8556 00", halves(117, 119), 0, H),
    (435, 0, 256, 0, "w 8734 00", wide(54), 0, V),
    (435, 0, 256, 0, "w 8735 00", twice(109), 0, V),
    (438, 0, 64, 32, "w 802B 17", wide(10), 11, H),
    (438, 0, 64, 32, "w 802A 28", twice(21), 20, V),
    (449, 0, 128, 4, "", halves(0, 7), 0, V),
    (449, 0, 128, 4, "w 8156 02", halves(53, 55), 2, H),
    (449, 0, 128, 4, "w 81D4 01", twice(53), 1, V),
    (449, 0, 128, 4, "w 81D5 03", wide(26), 3, V),
    # 453: once either of D6 and D5 is set, both stay.
    (453, 0, 64, 0, "w 8000 05", halves(5, 7), 0, V),
    (453, 0, 64, 0, "w 8000 33", halves(11, 15), 0, H),
    (453, 0, 64, 0, "w 8000 43", wide(11), 0, LOW),
    (453, 0, 64, 0, "w 8000 56", wide(14), 0, HIGH),
    (453, 0, 64, 0, "w 8000 23;w 8000 55", halves(13, 15), 0, H),
    (453, 0, 64, 0, "w 8000 43;w 8000 05", wide(13), 0, LOW),
    # 454: the byte counts only after A8 has closed the lines' latch.
    (454, 0, 128, 0, "", twice(0), 0, V),
    (454, 0, 128, 0, "w 8076 07", halves(29, 0), 0, H),
    (454, 0, 128, 0, "w 80F4 07", twice(29), 0, V),
    (454, 0, 128, 0, "w 80F5 07", wide(14), 0, V),
    (454, 0, 128, 0, "w 8140 05", halves(48, 55), 0, V),
    (454, 0, 128, 0, "w 8140 05;w 8002 03", halves(51, 55), 0, V),
    (454, 0, 128, 0, "w 8141 05;w 8002 03", halves(50, 55), 0, V),
    (481, 0, 32, 0, "w 8000 85", halves(13, 15), 0, HEADER),
    (481, 0, 32, 0, "w 8000 05", halves(5, 7), 0, HEADER),
    (519, 0, 128, 128, "w 808D 95", twice(13), 21, H),
    (519, 0, 128, 128, "w 800D 15", wide(6), 21, V),
    (519, 0, 128, 128, "w 818D 95;w 8002 6A", twice(13), 22, H),
    # 541 hears $C000-$FFFF.
    (541, 0, 128, 0, "", wide(0), 0, H),
    (541, 0, 128, 0, "w C0B7 00", twice(45), 0, V),
    (541, 0, 128, 0, "w C0B4 00", wide(22), 0, H),
    (541, 0, 128, 0, "w C0B7 00;w 80B4 00", twice(45), 0, V),
    # Second numbers of boards elsewhere.
    (39, 0, 16, 0, "w 8000 03", wide(3), 0, HEADER),
    (54, 0, 16, 4, "w 8002 00", wide(2), 2, HEADER),
    (129, 0, 16, 8, "w 80DA 00", twice(2), 3, H),
    (301, 0, 64, 0, "w 8096 00", twice(5), 0, H),
]
OUTER = [
    # 166 and 167: XOR of two registers, and a fixed bank of $20, 7 or $1F.
    (167, 0, 128, 0, "", halves(0, 32), 0, V),
    (167, 0, 128, 0, "w 8000 11;w C000 15;w E000 06", halves(51, 32), 0, H),
    (167, 0, 128, 0, "w A000 14;w C000 03", halves(31, 35), 0, V),
    (167, 0, 128, 0, "w 8000 10;w BFFF 18;w DFFF 05", halves(5, 4), 0, V),
    (167, 0, 128, 0, "w A000 0C;w C000 02", halves(3, 2), 0, V),
    (166, 0, 128, 0, "", halves(0, 7), 0, V),
    (166, 0, 128, 0, "w A000 04;w C000 03", halves(31, 3), 0, V),
    (166, 0, 128, 0, "w A000 08;w C000 05", halves(4, 5), 0, V),
    (236, 0, 32, 16, "w 8025 00;w C005 00", halves(5, 7), 5, H),
    (236, 0, 32, 16, "w 800A 00;w C02D 00", wide(6), 10, V),
    (236, 0, 32, 16, "w C03D 00", twice(13), 0, V),
    (236, 0, 32, 16, "w C01A 00", halves(10, 15), 0, V),
    (236, 0, 128, 0, "w 8023 00;w C005 00", halves(29, 31), 0, H),
    (236, 0, 128, 0, "w 8002 00;w C026 00", wide(11), 0, V),
    (390, 0, 32, 16, "w 8025 00;w C005 00", halves(5, 7), 5, H),
    (390, 0, 128, 0, "w 8023 00;w C005 00", halves(29, 31), 0, H),
    (237, 0, 128, 0, "", halves(0, 7), 0, H),
    (237, 0, 128, 0, "w 8000 3D", halves(29, 31), 0, V),
    (237, 0, 128, 0, "w 8004 8A", twice(42), 0, H),
    (237, 0, 128, 0, "w 8004 CB", wide(21), 0, H),
    (237, 0, 128, 0, "w 8000 45", halves(4, 7), 0, H),
    (237, 0, 128, 0, "w 8002 88;w 8004 37", twice(15), 0, H),
    # 274 without its extra ROM; `test_274_extra_rom` has one.
    (274, 0, 256, 0, "", twice(0), 0, V),
    (274, 0, 256, 0, "w 8000 15;w A000 23", halves(37, 35), 0, H),
    (274, 0, 256, 0, "w 9FFF 05;w FFFF F3", halves(117, 115), 0, V),
    (286, 0, 16, 0, "", [15] * 4, 0, V),
    (286, 0, 16, 0, "w A012 00;w A414 00;w A816 00;w AC18 00", [2, 4, 6, 8], 0, V),
    # Its second pad isn't connected.
    (286, 0, 16, 0, "w A012 00;w A023 00;w C001 00", [2, 15, 15, 15], 0, H),
    (289, 0, 256, 0, "w 6001 2D", twice(45), 0, V),
    (289, 0, 256, 0, "w 6001 2D;w 6000 09", wide(22), 0, H),
    (289, 0, 256, 0, "w 7FFF 2D;w 7FFE 02;w 8000 03", halves(43, 47), 0, V),
    (289, 0, 256, 0, "w 6001 2D;w 6000 0B;w 8000 03", twice(47), 0, H),
    # 293: the first register is at $8000 and $C000, the second at $8000 and $A000.
    (293, 0, 128, 0, "w C000 05", halves(5, 7), 0, V),
    (293, 0, 128, 0, "w A000 A1", halves(48, 55), 0, H),
    (293, 0, 128, 0, "w A000 40;w C000 05", halves(4, 7), 0, V),
    (293, 0, 128, 0, "w A000 10;w C000 0D", twice(13), 0, V),
    (293, 0, 128, 0, "w A000 50;w C000 0D", wide(6), 0, V),
    (293, 0, 128, 0, "w 8000 0C", twice(4), 0, V),
    (293, 0, 128, 0, "w E000 FF", halves(0, 7), 0, V),
    (294, 0, 256, 0, "w 4100 15;w 8000 03", halves(43, 47), 0, H),
    (294, 0, 256, 0, "w 5FFF 0A;w FFFF 06", halves(86, 87), 0, V),
    (294, 0, 256, 0, "w 4000 15;w 4200 15", halves(0, 7), 0, V),
    (310, 0, 256, 4, "", wide(0), 0, V),
    (310, 0, 256, 4, "w 8000 4B;w C001 02", halves(11, 15), 2, H),
    (310, 0, 256, 4, "w 8000 8B;w C006 01", [151] * 4, 1, V),
    (310, 0, 256, 4, "w 8000 0B;w C007 03", twice(75), 3, V),
    (310, 0, 256, 4, "w BFFF 0B;w C000 00", wide(5), 0, V),
    # 314 starts in bank 7 of 16 KiB.
    (314, 0, 256, 64, "", twice(7), 0, V),
    (314, 0, 256, 64, "w 5001 8B", wide(11), 0, V),
    (314, 0, 256, 64, "w 5000 A4;w 5002 05;w 5001 45", twice(11), 22, H),
    (314, 0, 256, 64, "w 5000 00;w 5001 05;w 8000 03", halves(11, 15), 0, V),
    (319, 0, 16, 16, "", twice(0), 0, H),
    (319, 0, 16, 16, "w 6004 B8", twice(7), 0, V),
    (319, 0, 16, 16, "w 6004 28;w 6000 B0", twice(3), 11, H),
    (319, 0, 16, 16, "w 7FFF 50;w 7FFB 70", wide(2), 7, H),
    # 320: with A4 low the byte has four bits of bank.
    (320, 0, 256, 0, "", halves(0, 15), 0, HEADER),
    (320, 0, 256, 0, "w 8000 0B", halves(11, 15), 0, HEADER),
    (320, 0, 256, 0, "w F0F3 0D", halves(29, 31), 0, HEADER),
    (320, 0, 256, 0, "w F0E4 0B", halves(43, 47), 0, HEADER),
    (320, 0, 256, 0, "w F0F3 05;w F1F0 02", halves(26, 31), 0, HEADER),
    # 324: the outer bank goes in when D7 rises, until D3 went in with one.
    (324, 0, 128, 0, "w 8000 35", halves(5, 7), 0, HEADER),
    (324, 0, 128, 0, "w 8000 B5", halves(29, 31), 0, HEADER),
    (324, 0, 128, 0, "w 8000 B5;w 8000 C2", halves(26, 31), 0, HEADER),
    (324, 0, 128, 0, "w 8000 B5;w 8000 00;w 8000 C2", halves(34, 39), 0, HEADER),
    (324, 0, 128, 0, "w 8000 BD;w 8000 00;w 8000 C2", halves(26, 31), 0, HEADER),
    (324, 0, 128, 0, "w A100 FF", halves(1, 7), 0, HEADER),
    (324, 0, 128, 0, "w 8000 BD;rst 0", halves(5, 7), 0, HEADER),
    (324, 0, 128, 0, "w 8000 BD;rst 0;w 8000 00;w 8000 C2", halves(34, 39), 0, HEADER),
    (332, 0, 32, 16, "", wide(0), 0, V),
    (332, 0, 32, 16, "w 6000 1D;w 6001 31;w 8000 02", twice(5), 1, H),
    (332, 0, 32, 16, "w 6000 45;w 6001 06;w 8000 01", wide(6), 13, V),
    (332, 0, 32, 16, "w 6001 22;w 8000 01", wide(0), 3, V),
    (335, 0, 32, 16, "w C000 3D;w 8000 0B", twice(11), 11, H),
    (335, 0, 32, 16, "w C000 05", wide(5), 0, V),
    (335, 0, 32, 16, "w C000 5A;w 8000 03;w C000 00", twice(5), 0, V),
    (336, 0, 128, 0, "w 8000 2D", halves(45, 47), 0, H),
    (336, 0, 128, 0, "w 8000 15", halves(21, 23), 0, V),
    (336, 2, 128, 0, "w 8000 2D", halves(45, 47), 0, H),
    (336, 2, 128, 0, "w 8000 25", halves(37, 39), 0, V),
    # Submapper 1: D3 is the ROM's: 1 at $8000, 0 in page 1's number, 1 in page 26's.
    (336, 1, 128, 0, "w 8000 05", halves(13, 15), 0, V),
    (336, 1, 128, 0, "w A100 0D", halves(1, 7), 0, V),
    (336, 1, 128, 0, "w 8000 05;w 8100 02", halves(10, 15), 0, V),
    (337, 0, 64, 0, "w 8000 38;w C000 05", twice(29), 0, H),
    (337, 0, 64, 0, "w 8000 48;w C000 05", wide(6), 0, V),
    (337, 0, 64, 0, "w 8000 90;w C000 03", halves(19, 23), 0, V),
    (337, 0, 64, 0, "w 8000 D0;w C000 03", halves(19, 23), 0, V),
    # 350: the second 512 KiB in one UNROM mode only.
    (350, 0, 128, 0, "w 8000 98;w C000 05", twice(29), 0, H),
    (350, 0, 128, 0, "w 8000 28;w C000 05", wide(6), 0, V),
    (350, 0, 128, 0, "w 8000 48;w C000 05", halves(13, 15), 0, V),
    (350, 0, 128, 0, "w 8000 68;w C000 05", halves(45, 47), 0, V),
    (389, 0, 64, 32, "w 8029 00", wide(5), 0, H),
    (389, 0, 64, 32, "w 8028 00;w 902A 00;w A006 00", halves(9, 11), 22, V),
    (389, 0, 64, 32, "w 8028 00;w 9028 00;w FFF6 00", wide(5), 22, V),
    (396, 0, 128, 0, "w A000 45;w 8000 03", halves(43, 47), 0, H),
    (396, 0, 128, 0, "w A000 25;w 8000 03", halves(43, 47), 0, H),
    (396, 0, 128, 0, "w A000 05;w C000 03", halves(43, 47), 0, V),
    (396, 1, 128, 0, "w A000 45;w 8000 03", halves(43, 47), 0, H),
    (396, 1, 128, 0, "w A000 25;w E000 03", halves(43, 47), 0, V),
    (396, 2, 128, 0, "w A000 25;w 8000 03", halves(43, 47), 0, H),
    (396, 2, 128, 0, "w A000 45;w 8000 03", halves(43, 47), 0, V),
    (396, 3, 128, 0, "w 8000 25;w C000 03", halves(43, 47), 0, H),
    (396, 3, 128, 0, "w A000 05;w E000 03", halves(43, 47), 0, V),
    (403, 0, 128, 4, "w 4100 2A", wide(10), 0, V),
    (403, 0, 128, 4, "w 5FFC 2A;w 5FFE 11;w 5FFD 02", twice(21), 2, H),
    (403, 0, 128, 4, "w 4102 04;w 8000 03", wide(0), 3, V),
    (403, 0, 128, 4, "w 8000 03;w 4103 03;w 4000 2A", wide(0), 0, V),
    (434, 0, 128, 0, "", halves(0, 7), 0, H),
    (434, 0, 128, 0, "w 6000 25;w 8000 03", halves(43, 47), 0, V),
    (434, 0, 128, 0, "w A100 07", halves(1, 7), 0, H),
    (437, 0, 128, 0, "w 500D 00;w 8000 03", halves(43, 47), 0, H),
    (437, 0, 128, 0, "w 5FF2 FF", halves(16, 23), 0, V),
    # 439: $6001 says which outer lines come from $6000; D7 keeps the mirroring.
    (439, 0, 128, 0, "w 8000 9D", halves(29, 63), 0, H),
    (439, 0, 128, 0, "w 6000 20;w 6001 70;w 8000 05", halves(21, 23), 0, V),
    (439, 0, 128, 0, "w 7FFE 50;w 7FFF 10;w 8000 22", halves(42, 63), 0, V),
    (439, 0, 128, 0, "w 6000 20;w 6001 10;w 8000 2A", halves(34, 55), 0, V),
    (439, 0, 128, 0, "w 8000 85;w 6001 80;w 8000 02", halves(2, 63), 0, H),
    (470, 0, 256, 0, "w 5000 01;w 8000 13", wide(11), 0, HIGH),
    (470, 0, 256, 0, "w 5FFF 03;w 8000 05", wide(29), 0, LOW),
    (470, 0, 256, 0, "w 5000 01;w 8000 13;rst 0", wide(3), 0, HIGH),
    # 487: the first 512 KiB of each ROM with the NINA-03's register, the rest with Color Dreams'.
    (487, 0, 192, 192, "w 4180 87", wide(7), 28, H),
    (487, 0, 192, 192, "w 4180 45;w 4100 0A", wide(5), 18, V),
    (487, 0, 192, 192, "w 5FFF 65;w 8000 51", wide(21), 85, V),
    (487, 0, 192, 192, "w 4180 45;w 8000 71", wide(4), 16, V),
    (487, 0, 192, 192, "w 4180 65;w 4100 0F", wide(20), 80, V),
    (487, 0, 192, 192, "w 4180 3F", wide(47), 188, V),
    (493, 0, 128, 128, "w 6000 05;w 8000 31", wide(11), 43, HEADER),
    (493, 0, 128, 128, "w A100 71", wide(1), 0, HEADER),
    # 521: a second ROM of 16 KiB in the upper half.
    (521, 0, 34, 0, "", halves(0, 16), 0, HEADER),
    (521, 0, 34, 0, "w 5020 05;w 5030 03;w 5000 02", halves(5, 16), 0, HEADER),
    (521, 0, 34, 0, "w 5FEF 0F", halves(15, 16), 0, HEADER),
    # 533: the latch answers at $E000-$EFFF in the ROM byte's low half, so its last page shows it.
    (533, 0, 4, 2, "w 8000 10", [0, 1, 2, 1], 1, HEADER),
    (533, 0, 4, 2, "w A100 F0", [0, 1, 2, 0], 0, HEADER),
]
ROWS = MENU + OUTER
MARKS = ["pw 2000 11", "pw 2400 22", "pw 2800 33", "pw 2C00 44"]
SEEN = ["pr 2000", "pr 2400", "pr 2800", "pr 2C00"]


def commands(writes):
    return [w for w in writes.split(";") if w]


def board_image(mapper, submapper, prg, chr_banks, header=0, **more):
    more.setdefault("chr_ram_shift", 0 if chr_banks else 9)
    return nes2(prg_rom(prg), chr_rom(chr_banks), mapper=mapper, submapper=submapper, mirroring=header, **more)


# 279's bank at $8000, its bank at $C000 and whether its mirroring is vertical, for each value of its
# register: the table of http://krzysiobal.com/carts/?action=view&id=29, read off the board's gates.
LOWER_279 = bytes.fromhex(
    "000102030405060708090A0B0E0F0C0D101112131415161718191A1B1C1D1E1E000102030405060708090A0B0E0F0C0D"
    "101112131415161718191A1B1C1D1E1E000002020404060608080A0A0E0E0C0C101012121414161618181A1A1C1D1E1E"
    "000002020404060608080A0A0E0E0C0C101012121414161618181A1A1C1D1E1E")
UPPER_279 = bytes.fromhex(
    "000102030405060708090A0B0E0F0C0D101112131415161718191A1B1C1D1F1F000102030405060708090A0B0E0F0C0D"
    "101112131415161718191A1B1C1D1F1F010103030505070709090B0B0F0F0D0D111113131515171719191B1B1D1D1F1F"
    "010103030505070709090B0B0F0F0D0D111113131515171719191B1B1D1D1F1F")
VERTICAL_279 = (
    "0000000000000000000000000000001111111111111111111111111111111011"
    "0000000000000000000000000000001111111111111111111111111111111011")


class MenuBoard(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def rom(self, image):
        path = os.path.join(self.dir.name, "menu.nes")
        with open(path, "wb") as out:
            out.write(image)
        return path

    def run_cmds(self, image, cmds):
        done = run_cartcheck(self.rom(image), "\n".join(cmds) + "\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii").split()

    def test_banks(self):
        for mapper, submapper, prg, chr_banks, writes, pages, chr_bank, _ in ROWS:
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                got = self.run_cmds(board_image(mapper, submapper, prg, chr_banks),
                                    commands(writes) + READ_PRG + ["pr 0000", "pr 0001", "pr 1C00", "pr 1C01"])
                got = [int(v, 16) for v in got]
                chr_got = [got[4] | got[5] << 8, got[6] | got[7] << 8]
                # 286's 2 KiB pages have a test of their own.
                self.assertEqual((got[:4], chr_got), (pages, [chr_bank] * 2))

    def test_mirroring(self):
        seen = {("33", "44", "33", "44"): V, ("22", "22", "44", "44"): H, ("44",) * 4: "single"}
        for mapper, submapper, prg, chr_banks, writes, _, _, wanted in ROWS:
            for header, name in ((0, H), (1, V)):
                with self.subTest(mapper=mapper, submapper=submapper, writes=writes, header=name):
                    got = self.run_cmds(board_image(mapper, submapper, prg, chr_banks, header),
                                        commands(writes) + MARKS + SEEN)
                    self.assertEqual(seen[tuple(got)], "single" if wanted in (LOW, HIGH) else wanted or name)

    def test_279(self):
        image = board_image(279, 0, 64, 32)
        for first in range(0, 128, 8):
            cmds, wanted = [], []
            for value in range(first, first + 8):
                cmds += ["w 7%03X %02X" % (value * 31, value)] + READ_PRG + ["pr 0000"] + MARKS + SEEN
                lower, upper = LOWER_279[value] * 2, UPPER_279[value] * 2
                wanted += ["%02X" % n for n in (lower, lower + 1, upper, upper + 1, value & 31)]
                wanted += ["33", "44", "33", "44"] if VERTICAL_279[value] == "1" else ["22", "22", "44", "44"]
            self.assertEqual(self.run_cmds(image, cmds), wanted)
        # Bit 7 locks it, a reset doesn't open it, and no other address reaches it.
        got = self.run_cmds(image, ["w 6FFF 05", "w 8000 05", "r 8100", "w 7000 83", "w 7000 05", "rst 0", "w 7FFF 05", "r 8100"])
        self.assertEqual(got, ["00", "06"])

    def test_which_single_nametable(self):
        """What one screen shows is still there in the other mode's half of the video memory."""
        for mapper, submapper, prg, low, high in (
            (285, 0, 64, "w 8000 80", "w 8000 A0"), (285, 1, 64, "w 8000 80", "w 8000 A0"),
            (378, 0, 64, "w 8000 00", "w 8010 00"), (429, 1, 64, "w 8000 00", "w 8000 80"),
            (470, 0, 256, "w 8000 00", "w 8000 10"),
        ):
            with self.subTest(mapper=mapper, submapper=submapper):
                got = self.run_cmds(board_image(mapper, submapper, prg, 0),
                                    [low, "pw 2000 11", high, "pw 2000 22", low, "pr 2C00", high, "pr 2C00"])
                self.assertEqual(got, ["11", "22"])
        # The first is the one at $2000 with either mirroring, the second the one at $2C00.
        for mapper, prg, two, one, wanted in (
            (285, 64, "w 8000 00", "w 8000 80", "11"), (285, 64, "w 8000 00", "w 8000 A0", "44"),
            (378, 64, "w 8020 00", "w 8000 00", "11"), (378, 64, "w 8020 00", "w 8010 00", "44"),
            (235, 256, "w A000 00", "w A400 00", "11"),
            (453, 64, "w 8000 00", "w 8000 40", "11"), (453, 64, "w 8000 00", "w 8000 50", "44"),
        ):
            with self.subTest(mapper=mapper, one=one):
                got = self.run_cmds(board_image(mapper, 0, prg, 0),
                                    [two, "pw 2000 11", "pw 2C00 44", one, "pr 2400"])
                self.assertEqual(got, [wanted])

    def test_chr_ram_protection(self):
        for mapper, submapper, prg, writes, wanted in (
            (63, 0, 256, "w 8400 00", False), (63, 0, 256, "w 8200 00", True), (63, 0, 256, "", True),
            (63, 1, 256, "w 8200 00", False), (63, 1, 256, "w 8400 00", True),
            (375, 0, 256, "w 8080 00", False), (375, 0, 256, "w 877F 00", True),
            (380, 0, 64, "w 8080 00", False), (380, 0, 64, "w 837F 00", True), (380, 1, 64, "w 8080 00", False),
            (402, 0, 64, "", False), (402, 0, 64, "w 8400 00", True), (402, 0, 64, "w 8BFF 00", False),
            (280, 0, 80, "w 8080 00", True), (280, 0, 80, "rst 0;w 8080 00", False), (280, 0, 80, "rst 0;w 8000 00", True),
            (435, 0, 256, "w 8800 00", False), (435, 0, 256, "w 87FF 00", True),
            (289, 0, 256, "w 6000 04", False), (289, 0, 256, "w 6000 FB", True),
            (310, 0, 256, "", False), (310, 0, 256, "w C001 00", True), (310, 0, 256, "w C002 00", True),
            (310, 0, 256, "w C003 00", False),
            (337, 0, 64, "w 8000 00", False), (337, 0, 64, "w 8000 40", False), (337, 0, 64, "w 8000 80", True),
            (337, 0, 64, "w 8000 C0", True), (337, 0, 64, "w 8000 80;w E000 00", False),
            (337, 0, 64, "w 8000 80;w E000 00;w C000 00", True),
            (350, 0, 128, "w 8000 20", False), (350, 0, 128, "w 8000 40", True), (350, 0, 128, "w 8000 60;w E000 00", True),
            (449, 0, 128, "w 8080 00", True), (396, 0, 128, "w A000 FF", True),
        ):
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                got = self.run_cmds(board_image(mapper, submapper, prg, 0), commands(writes) + ["pw 0123 5A", "pr 0123"])
                self.assertEqual(got[-1] == "5A", wanted)

    def test_reads(self):
        """What answers besides ROM banks and RAM. `--` is an open bus."""
        for mapper, submapper, pages, cmds, wanted in (
            # 63's menu looks for banks that aren't there.
            (63, 0, 64, "w 807C 00;r 8100;r C100;w 8080 00;r 8100;r C100;w 8000 00;r 8100", "3E 3E -- -- 00"),
            (63, 1, 64, "w 8080 00;r 8100", "--"),
            # 235's empty sockets: the second and fourth, and with 1 MiB the third too.
            (235, 0, 256, "w 8100 00;r 8100;w 8300 00;r C100;w 8200 00;r 8100", "-- -- 80"),
            (235, 0, 128, "w 8200 00;r 8100;w 8000 00;r 8100", "-- 00"),
            # 402: $E000-$FFFF at $6000.
            (402, 0, 64, "r 6100;w 8804 00;r 6100;r E100", "-- 0B 0B"),
            # No pad of 414 is connected.
            (414, 0, 8, "w 80F0 00;r C100", "00"),
            # Pads, all closed, in place of the lowest address lines.
            (380, 0, 64, "r 810F;w 8100 00;r 810F;r C105", "FF 00 0E"), (380, 1, 64, "w 8100 00;r 810F", "FF"),
            (449, 0, 128, "r 810F;w 8200 00;r 810F", "FF 00"), (519, 0, 128, "w 8040 00;r 810F", "00"),
            (236, 0, 32, "w C000 00;r 810F;w C010 00;r 810F;w C020 00;r 810F", "FF 00 FF"),
            # 237's A0 holds the ROM's A1.
            (237, 0, 128, "r 8100;w 8001 80;r 8100;r 8202;r 8200", "00 FF E2 E2"),
            # What the bus still holds, with pads in the lowest two bits, or in D6.
            (289, 0, 64, "r 6000;r 7FFF;r 5FFF", "60 7C --"), (319, 0, 16, "r 5FF0;r 5000;r 4FF0;r 6000", "1F 10 -- --"),
            # The second 8 KiB of the ROM at $6000.
            (337, 0, 64, "w C000 03;r 6100;r 7FFC", "01 00"), (350, 0, 128, "r 6100", "01"),
            (533, 0, 4, "w 8000 A0;r E000;r E100;r F000;r D000;r C100", "FA 0A FF FF 02"),
            (332, 0, 32, "w 6001 C0;r 8100;r 6000", "00 --"), (434, 0, 128, "r 6000", "--"),
            (439, 0, 128, "r 6000", "--"), (493, 0, 128, "r 6000", "--"),
        ):
            with self.subTest(mapper=mapper, submapper=submapper, cmds=cmds):
                image = board_image(mapper, submapper, pages, 4, prg_ram_shift=7)
                self.assertEqual(self.run_cmds(image, cmds.split(";")), wanted.split())

    def test_prg_ram(self):
        for mapper in (29, 167, 237, 294, 385):
            with self.subTest(mapper=mapper):
                got = self.run_cmds(board_image(mapper, 0, 64, 0, prg_ram_shift=7),
                                    ["w 6000 A1", "w 7FFF A2", "r 6000", "r 7FFF"])
                self.assertEqual(got, ["A1", "A2"])

    def test_274_extra_rom(self):
        """16 or 64 KiB behind the main 2 MiB, in the lower half until a write to $C000-$FFFF."""
        main = prg_rom(256)
        for extra in (2, 8):
            image = nes2(main + bytes([0xE0 + n for n in range(extra) for _ in range(8192)]), mapper=274, chr_ram_shift=7)
            got = self.run_cmds(image, ["r 8100", "r A100", "r C100", "w 8000 03", "r 8100", "w A000 12", "r 8100",
                                        "r C100", "w C000 12", "r 8100", "r C100", "rst 0", "r 8100"])
            high = "E0" if extra == 2 else "E6"
            self.assertEqual(got, ["E0", "E1", "00", high, high, "24", "26", "24", "E0"])

    def test_31_banks_of_4k(self):
        image = nes2(b"".join(bytes([n]) * 4096 for n in range(32)), mapper=31, chr_ram_shift=7)
        reads = ["r %X123" % n for n in range(8, 16)]
        self.assertEqual(self.run_cmds(image, reads), ["00"] * 7 + ["1F"])
        writes = ["w 5FF%X %02X" % (8 + n, 0x40 + 3 * n + 1) for n in range(8)]
        wanted = ["%02X" % (3 * n + 1) for n in range(8)]
        self.assertEqual(self.run_cmds(image, writes + reads), wanted)
        # Any address of $5000-$5FFF, and no other; a reset changes nothing.
        writes = ["w 500%X %02X" % (n, 3 * n + 1) for n in range(8)] + ["w 4FF8 09", "w 6000 09", "w 8000 09", "rst 0"]
        self.assertEqual(self.run_cmds(image, writes + reads), wanted)

    def test_122_banks_of_4k(self):
        chars = b"".join(bytes([n]) * 4096 for n in range(8))
        image = nes2(prg_rom(4), chars, mapper=122)
        got = self.run_cmds(image, ["w 8000 0B", "w FFFF 0E", "pr 0123", "pr 0FFF", "pr 1000", "pr 1ABC"] + READ_PRG)
        self.assertEqual(got, ["03", "03", "06", "06", "00", "01", "02", "03"])

    def test_286_pages_of_2k(self):
        chars = b"".join(bytes([n]) * 2048 for n in range(16))
        image = nes2(prg_rom(16), chars, mapper=286)
        got = self.run_cmds(image, ["w 8005 00", "w 8406 00", "w 8807 00", "w 9FFB 00", "pr 0123", "pr 0923", "pr 1123", "pr 1923"])
        self.assertEqual(got, ["05", "06", "07", "0B"])

    def test_reset(self):
        """A reset clears the registers of the boards whose pages say so, and of no other."""
        cleared = {235, 375, 380, 435, 449, 301, 237, 274, 310, 332, 439}
        partly = {280, 381, 324, 470}  # in the rows above
        reads = READ_PRG + ["pr 0000", "pr 0001"] + MARKS + SEEN
        for mapper, submapper, prg, chr_banks, writes, _, _, _ in ROWS:
            if not writes or mapper in partly:
                continue
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                image = board_image(mapper, submapper, prg, chr_banks)
                wanted = self.run_cmds(image, ([] if mapper in cleared else commands(writes)) + reads)
                for lockout in "01":
                    self.assertEqual(self.run_cmds(image, commands(writes) + ["rst " + lockout] + reads), wanted)

    def test_reset_opens_the_latches(self):
        for mapper, prg, chr_banks, writes, pages in (
            (375, 256, 0, "w 8A20 03;rst 0;w 8234 00", halves(13, 15)), (237, 128, 0, "w 8002 88;rst 0;w 8004 8A", twice(42)),
            (439, 128, 0, "w 8000 85;w 6001 F0;rst 0;w 8000 1D", halves(29, 63)),
        ):
            with self.subTest(mapper=mapper):
                got = self.run_cmds(board_image(mapper, 0, prg, chr_banks), commands(writes) + READ_PRG)
                self.assertEqual([int(v, 16) for v in got], pages)

    def test_state_round_trip(self):
        kinds = {(row[0], row[1], row[2], row[3] != 0) for row in ROWS} | {(31, 0, 16, False), (122, 0, 4, True), (279, 0, 64, True)}
        for mapper, submapper, pages, has_chr in sorted(kinds):
            with self.subTest(mapper=mapper, submapper=submapper, pages=pages):
                image = nes2(prg_rom(pages), chr_rom(8 if has_chr else 0), mapper=mapper, submapper=submapper,
                             chr_ram_shift=0 if has_chr else 7)
                done = subprocess.run([STATECHECK, "roundtrip", self.rom(image), "200", "3"],
                                      capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
