"""Tests for the experimental boards with a VRC2 or a VRC4 (`crates/cart/src/board/exp_vrc.rt`).

Nobody has described these boards, so there is no page to work a row out from. Each line of ROWS is a
chain of register writes and what a second reading of another emulator's source, FCEUmm's, shows after
each. Its libretro core showed the same as that reading in 256 images of random writes. So these rows pin
that ratnes does what FCEUmm does. They say nothing about a cartridge.
"""
import re
import subprocess
import unittest

from cart_helpers import BoardCase, info_cmd, nes2, parse_info
from harness import STATECHECK
from test_board_exp_mmc3 import CHR, PRG, READ_CHR, READ_PRG, command

# At power-on and after each write: the four 8 KiB pages of PRG at $8000-$FFFF; the eight 1 KiB pages of CHR;
# and the nametables: H and V mirroring, 0 and 1 one screen, or for 559 the page of each. The image has 2 MiB
# of PRG and 1 MiB of CHR.
ROWS = """
559.0: 00 00 1E 1F 000 000 000 000 000 000 000 000 0011 |
    9C01=D8 00 00 18 1F 000 000 000 000 000 000 000 000 0011 |
    9C00=EC 00 00 0C 1F 000 000 000 000 000 000 000 000 0011 |
    A800=E8 00 08 0C 1F 000 000 000 000 000 000 000 000 0011 |
    E405=B6 00 08 0C 1F 000 000 000 000 000 000 0B0 000 0011 |
    B804=46 00 08 0C 1F 000 006 000 000 000 000 0B0 000 0011 |
    9C07=0A 00 08 0C 1F 000 006 000 000 000 000 0B0 000 0010 |
    B807=50 00 08 0C 1F 000 000 000 000 000 000 0B0 000 0010 |
    9C03=BD 00 08 1D 1F 000 000 000 000 000 000 0B0 000 0010 |
    C804=78 00 08 1D 1F 000 000 000 008 000 000 0B0 000 0010 |
    D004=8D 00 08 1D 1F 000 000 000 008 00D 000 0B0 000 0010 |
    E405=2F 00 08 1D 1F 000 000 000 008 00D 000 020 000 0010
563.0: 00 00 1E 1F 000 000 000 000 000 000 000 000 V | C000=0F 00 00 1E 1F 000 000 00F 000 000 000 000 000 V |
    F000=0B 00 00 1E 1F 000 000 00F 000 000 000 000 000 V |
    D007=A8 00 00 1E 1F 000 000 00F 000 000 080 000 000 V |
    F018=87 60 60 7E 7F 300 300 30F 300 300 380 300 300 V |
    A008=8E 60 6E 7E 7F 300 300 30F 300 300 380 300 300 V |
    F01A=09 80 8E 9E 9F 000 000 00F 000 000 080 000 000 V |
    E006=E2 80 8E 9E 9F 000 000 00F 000 000 080 000 002 V |
    B001=5D 80 8E 9E 9F 0D0 000 00F 000 000 080 000 002 V |
    C004=0B 80 8E 9E 9F 0D0 000 00B 000 000 080 000 002 V |
    9008=17 80 8E 9E 9F 0D0 000 00B 000 000 080 000 002 H | A00F=0B 80 8B 9E 9F 0D0 000 00B 000 000 080 000 002 H
563.1: 00 00 0E 0F 000 000 000 000 000 000 000 000 V | 9005=A8 00 00 0E 0F 000 000 000 000 000 000 000 000 V |
    D000=8A 00 00 0E 0F 000 000 000 000 00A 000 000 000 V |
    C00E=88 00 00 0E 0F 000 000 000 008 00A 000 000 000 V |
    B000=53 00 00 0E 0F 003 000 000 008 00A 000 000 000 V |
    F018=01 10 10 1E 1F 083 080 080 088 08A 080 080 080 V |
    F018=25 50 50 5E 5F 283 280 280 288 28A 280 280 280 V |
    9002=D8 50 50 5E 5F 283 280 280 288 28A 280 280 280 V |
    F01A=04 40 40 4E 4F 203 200 200 208 20A 200 200 200 V |
    B00D=B3 40 40 4E 4F 233 200 200 208 20A 200 200 200 V |
    B00C=E5 40 40 4E 4F 235 200 200 208 20A 200 200 200 V | F01A=03 20 20 3E 3F 135 100 100 108 10A 100 100 100 V
565.0: 00 00 1E 1F 000 000 000 000 000 000 000 000 V | C00C=1F 00 00 1E 1F 000 000 000 1F0 000 000 000 000 V |
    B005=F5 00 00 1E 1F 000 005 000 1F0 000 000 000 000 V |
    F018=02 00 00 1E 1F 000 005 000 1F0 000 000 000 000 V |
    8004=B9 19 00 1E 1F 000 005 000 1F0 000 000 000 000 V |
    F018=BE 19 00 1E 1F 000 005 000 1F0 000 000 000 000 V |
    D00D=EB 19 00 1E 1F 000 005 000 1F0 000 0B0 000 000 V |
    C00B=31 19 00 1E 1F 000 005 110 1F0 000 0B0 000 000 V |
    B00E=BF 19 00 1E 1F 000 1F5 110 1F0 000 0B0 000 000 V |
    D002=37 19 00 1E 1F 000 1F5 110 1F0 007 0B0 000 000 V |
    F018=FB 19 00 1E 1F 000 1F5 110 1F0 007 0B0 000 000 V | F008=59 19 00 1E 1F 000 1F5 110 1F0 007 0B0 000 000 V
570.0: 00 00 0E 0F 000 000 000 000 000 000 000 000 V | 8009=1C 0C 00 0E 0F 000 000 000 000 000 000 000 000 V |
    800D=BC 0C 00 0E 0F 000 000 000 000 000 000 000 000 V |
    B00E=C7 0C 00 0E 0F 000 007 000 000 000 000 000 000 V |
    C003=1B 0C 00 0E 0F 000 007 000 1B0 000 000 000 000 V |
    B007=FC 0C 00 0E 0F 000 1C7 000 1B0 000 000 000 000 V |
    513A=99 AC A0 AE AF 300 3C7 300 3B0 300 300 300 300 V |
    5114=B7 4C 40 4E 4F 000 1C7 000 1B0 000 000 000 000 V |
    C009=44 4C 40 4E 4F 000 1C7 040 1B0 000 000 000 000 V |
    8007=4D 4D 40 4E 4F 000 1C7 040 1B0 000 000 000 000 V |
    C003=01 4D 40 4E 4F 000 1C7 040 010 000 000 000 000 V | 5009=74 9D 90 9E 9F 200 2C7 240 210 200 200 200 200 V
570.0: 00 00 0E 0F 000 000 000 000 000 000 000 000 V | A007=F7 00 07 0E 0F 000 000 000 000 000 000 000 000 V |
    5F23=EB 30 37 3E 3F 300 300 300 300 300 300 300 300 V |
    5019=8F 90 97 9E 9F 200 200 200 200 200 200 200 200 V |
    5F22=6F 20 27 2E 2F 300 300 300 300 300 300 300 300 V |
    B005=84 20 27 2E 2F 340 300 300 300 300 300 300 300 V |
    5101=DC 10 17 1E 1F 240 200 200 200 200 200 200 200 V |
    9005=A6 10 17 1E 1F 240 200 200 200 200 200 200 200 0 |
    501B=66 B0 B7 BE BF 340 300 300 300 300 300 300 300 0 |
    5F1C=9B C0 C7 CE CF 040 000 000 000 000 000 000 000 0 |
    E008=4D C0 C7 CE CF 040 000 000 000 000 000 00D 000 0 | 5F07=6A 70 77 7E 7F 340 300 300 300 300 300 30D 300 0
571.0: 00 01 00 01 000 000 000 000 000 000 000 000 V | D006=DD 00 01 00 01 000 000 000 000 050 000 000 000 V |
    6010=71 20 21 20 21 100 100 100 100 1D0 100 100 100 V |
    C00B=DA 20 21 20 21 100 100 1A0 100 1D0 100 100 100 V |
    D00A=15 20 21 20 21 100 100 1A0 100 150 100 100 100 V |
    7036=7B 60 60 7E 7F 300 300 3A0 300 350 300 300 300 V |
    E001=F2 60 60 7E 7F 300 300 3A0 300 350 300 302 300 V |
    7026=FD 40 40 4E 4F 200 200 220 200 250 200 202 200 V |
    6005=86 08 09 0A 0B 000 000 020 000 050 000 002 000 V |
    9005=3E 08 09 0A 0B 000 000 020 000 050 000 002 000 0 |
    9007=7A 08 09 0A 0B 000 000 020 000 050 000 002 000 0 | 7050=45 08 09 0A 0B 000 000 020 000 050 000 002 000 0
571.0: 00 01 00 01 000 000 000 000 000 000 000 000 V | D00A=4A 00 01 00 01 000 000 000 000 000 00A 000 000 V |
    7016=15 2C 2D 2E 2F 100 100 100 100 100 10A 100 100 V |
    E003=9D 2C 2D 2E 2F 100 100 100 100 100 10A 10D 100 V |
    9005=3B 2C 2D 2E 2F 100 100 100 100 100 10A 10D 100 V |
    7FE0=2A CE C0 C0 CF 200 200 200 200 200 20A 20D 200 V |
    6002=AB 04 05 06 07 000 000 000 000 000 00A 00D 000 V |
    B00B=B1 04 05 06 07 000 001 000 000 000 00A 00D 000 V |
    B00B=06 04 05 06 07 000 006 000 000 000 00A 00D 000 V |
    D008=AF 04 05 06 07 000 006 000 000 000 00F 00D 000 V |
    C000=51 04 05 06 07 000 006 001 000 000 00F 00D 000 V | 70C0=A6 80 81 80 81 000 006 001 000 000 00F 00D 000 V
571.1: 00 01 00 01 000 000 000 000 000 000 000 000 V | 7F56=7E AC AD AE AF 100 100 100 100 100 100 100 100 V |
    6202=4E 04 05 04 05 000 000 000 000 000 000 000 000 V |
    7F5A=7E B4 B5 B4 B5 100 100 100 100 100 100 100 100 V |
    6070=BD E0 E0 FE FF 300 300 300 300 300 300 300 300 V |
    C006=29 E0 E0 FE FF 300 300 300 309 300 300 300 300 V |
    7F20=FE 40 40 4E 4F 200 200 200 209 200 200 200 200 V |
    600F=81 1C 1D 1E 1F 080 080 080 089 080 080 080 080 V |
    C007=CB 1C 1D 1E 1F 080 080 0B0 089 080 080 080 080 V |
    D00C=5D 1C 1D 1E 1F 080 080 0B0 089 080 0D0 080 080 V |
    7FF2=C3 1C 1D 1E 1F 080 080 0B0 089 080 0D0 080 080 V | B002=C1 1C 1D 1E 1F 081 080 0B0 089 080 0D0 080 080 V
571.1: 00 01 00 01 000 000 000 000 000 000 000 000 V | C00A=D7 00 01 00 01 000 000 000 007 000 000 000 000 V |
    D00D=84 00 01 00 01 000 000 000 007 000 040 000 000 V |
    8007=A0 00 01 00 01 000 000 000 007 000 040 000 000 V |
    62B0=D8 60 60 7E 7F 300 300 300 307 300 340 300 300 V |
    C00A=01 60 60 7E 7F 300 300 310 307 300 340 300 300 V |
    B003=4F 60 60 7E 7F 30F 300 310 307 300 340 300 300 V |
    E009=5E 60 60 7E 7F 30F 300 310 307 300 340 3E0 300 V |
    7004=A3 08 09 08 09 00F 000 010 007 000 040 060 000 V |
    9002=F3 08 09 08 09 00F 000 010 007 000 040 060 000 1 |
    622F=52 50 50 5E 5F 28F 280 290 287 280 2C0 2E0 280 1 | 7050=8C 50 50 5E 5F 28F 280 290 287 280 2C0 2E0 280 1
571.2: 00 01 02 03 000 000 000 000 000 000 000 000 V | 729F=DE 3C 3D 3E 3F 100 100 100 100 100 100 100 100 V |
    D001=71 3C 3D 3E 3F 100 100 100 100 101 100 100 100 V |
    E006=05 3C 3D 3E 3F 100 100 100 100 101 100 100 105 V |
    C00B=76 3C 3D 3E 3F 100 100 160 100 101 100 100 105 V |
    8005=83 3C 3D 3E 3F 100 100 160 100 101 100 100 105 V |
    72F4=79 E3 E0 FE FF 300 300 360 300 301 300 300 305 V |
    8000=6C EC E0 FE FF 300 300 360 300 301 300 300 305 V |
    7F44=4C 88 89 8A 8B 000 000 060 000 001 000 000 005 V |
    B00E=E5 88 89 8A 8B 000 050 060 000 001 000 000 005 V |
    7204=CE 08 09 0A 0B 000 050 060 000 001 000 000 005 V | 7F6F=47 DC D0 DE DF 280 2D0 2E0 280 281 280 280 285 V
571.2: 00 01 02 03 000 000 000 000 000 000 000 000 V | 72A0=96 40 40 4E 4F 200 200 200 200 200 200 200 200 V |
    D009=A5 40 40 4E 4F 200 200 200 200 200 205 200 200 V |
    8000=F3 43 40 4E 4F 200 200 200 200 200 205 200 200 V |
    7F0F=A6 1C 1D 1E 1F 080 080 080 080 080 085 080 080 V |
    D005=46 1C 1D 1E 1F 080 080 080 080 0E0 085 080 080 V |
    9009=A4 1C 1D 1E 1F 080 080 080 080 0E0 085 080 080 V |
    C006=24 1C 1D 1E 1F 080 080 0C0 080 0E0 085 080 080 V |
    C000=31 1C 1D 1E 1F 080 080 0C1 080 0E0 085 080 080 V |
    7F10=B5 20 21 22 23 100 100 141 100 160 105 100 100 V |
    C007=B3 20 21 22 23 100 100 141 103 160 105 100 100 V | 7004=11 08 09 0A 0B 000 000 041 003 060 005 000 000 V
617.0: 00 00 0E 0F 000 000 000 000 000 000 000 000 V | E000=05 00 00 0E 0F 000 000 000 000 000 000 005 000 V |
    7F00=34 00 00 0E 0F 000 000 000 000 000 000 005 000 V |
    E002=5D 00 00 0E 0F 000 000 000 000 000 000 005 00D V |
    6003=56 30 30 3E 3F 180 180 180 180 180 180 185 18D V |
    7004=85 40 40 5E 5F 200 200 200 200 200 200 205 20D V |
    D008=0E 40 40 5E 5F 200 200 200 200 200 20E 205 20D V |
    7040=DE 00 00 0E 0F 000 000 000 000 000 00E 005 00D V |
    6002=F5 20 20 2E 2F 100 100 100 100 100 10E 105 10D V |
    E003=D9 20 20 2E 2F 100 100 100 100 100 10E 105 11D V |
    C005=EE 20 20 2E 2F 100 100 160 100 100 10E 105 11D V | 7024=67 40 40 5E 5F 200 200 2E0 200 200 20E 205 29D V
617.0: 00 00 0E 0F 000 000 000 000 000 000 000 000 V | B006=94 00 00 0E 0F 000 040 000 000 000 000 000 000 V |
    C003=C5 00 00 0E 0F 000 040 000 050 000 000 000 000 V |
    C009=26 00 00 0E 0F 000 040 000 060 000 000 000 000 V |
    7F01=9F 10 10 1E 1F 000 040 000 060 000 000 000 000 V |
    9003=51 10 10 1E 1F 000 040 000 060 000 000 000 000 V |
    6000=5F 00 00 0E 0F 000 040 000 060 000 000 000 000 V |
    62E2=03 20 20 2E 2F 100 140 100 160 100 100 100 100 V |
    6050=42 00 00 0E 0F 000 040 000 060 000 000 000 000 V |
    6050=5B 00 00 0E 0F 000 040 000 060 000 000 000 000 V |
    C00F=C1 00 00 0E 0F 000 040 000 010 000 000 000 000 V | A00C=50 00 00 0E 0F 000 040 000 010 000 000 000 000 V
617.1: 00 00 0E 0F 000 000 000 000 000 000 000 000 V | E005=DD 00 00 0E 0F 000 000 000 000 000 000 0D0 000 V |
    6030=E6 00 00 0E 0F 000 000 000 000 000 000 0D0 000 V |
    7036=1A 60 60 7E 7F 000 000 000 000 000 000 0D0 000 V |
    C003=55 60 60 7E 7F 000 000 000 050 000 000 0D0 000 V |
    B005=83 60 60 7E 7F 030 000 000 050 000 000 0D0 000 V |
    6004=C6 40 40 4E 4F 030 000 000 050 000 000 0D0 000 V |
    7F37=93 60 60 7E 7F 1B0 180 180 1D0 180 180 1D0 180 V |
    D002=E9 60 60 7E 7F 1B0 180 180 1D0 180 189 1D0 180 V |
    6022=89 20 20 3E 3F 030 000 000 050 000 009 0D0 000 V |
    7044=F6 40 40 4E 4F 030 000 000 050 000 009 0D0 000 V | 6000=02 00 00 0E 0F 030 000 000 050 000 009 0D0 000 V
617.1: 00 00 0E 0F 000 000 000 000 000 000 000 000 V | 6280=2D 00 00 0E 0F 000 000 000 000 000 000 000 000 V |
    A00C=BE 00 0E 0E 0F 000 000 000 000 000 000 000 000 V |
    8001=61 01 0E 0E 0F 000 000 000 000 000 000 000 000 V |
    6204=03 41 4E 4E 4F 000 000 000 000 000 000 000 000 V |
    900E=23 41 4E 4E 4F 000 000 000 000 000 000 000 000 V |
    D00E=20 41 4E 4E 4F 000 000 000 000 000 000 000 000 V |
    C002=85 41 4E 4E 4F 000 000 000 005 000 000 000 000 V |
    8007=FC 4C 4E 4E 4F 000 000 000 005 000 000 000 000 V |
    D00A=3F 4C 4E 4E 4F 000 000 000 005 000 00F 000 000 V |
    8007=A9 49 4E 4E 4F 000 000 000 005 000 00F 000 000 V | 6021=AC 19 1E 1E 1F 100 100 100 105 100 10F 100 100 V
635.0: 00 00 0E 0F 000 000 000 000 000 000 000 000 V | 7F02=4F 10 10 1E 1F 080 080 080 080 080 080 080 080 V |
    B009=A3 10 10 1E 1F 080 0B0 080 080 080 080 080 080 V |
    B002=06 10 10 1E 1F 080 0B6 080 080 080 080 080 080 V |
    A007=D4 10 14 1E 1F 080 0B6 080 080 080 080 080 080 V |
    E00E=EC 10 14 1E 1F 080 0B6 080 080 080 080 080 0C0 V |
    7F44=DB 20 74 7E 7F 100 136 100 100 100 100 100 140 V |
    6000=C7 00 04 0E 0F 000 036 000 000 000 000 000 3C0 V |
    900C=28 00 04 0E 0F 000 036 000 000 000 000 000 3C0 V |
    A003=74 00 04 0E 0F 000 036 000 000 000 000 000 3C0 V |
    6032=8E 90 94 9E 9F 080 0B6 080 080 080 080 080 0C0 V | C002=C4 90 94 9E 9F 080 0B6 080 084 080 080 080 0C0 V
635.0: 00 00 0E 0F 000 000 000 000 000 000 000 000 V | 7F60=9C 00 00 0E 0F 000 000 000 000 000 000 000 000 V |
    E009=05 00 00 0E 0F 000 000 000 000 000 000 000 050 V |
    C002=6E 00 00 0E 0F 000 000 3E0 000 000 000 000 050 V |
    E00D=42 00 00 0E 0F 000 000 3E0 000 000 000 000 020 V |
    62E6=C8 30 30 3E 3F 180 180 1E0 180 180 180 180 1A0 V |
    B004=DF 30 30 3E 3F 180 18F 1E0 180 180 180 180 1A0 V |
    C00A=1F 30 30 3E 3F 180 18F 1F0 180 180 180 180 1A0 V |
    D008=51 30 30 3E 3F 180 18F 1F0 180 190 180 180 1A0 V |
    6010=A6 80 80 8E 8F 000 00F 3F0 000 010 000 000 020 V |
    7026=D0 30 30 3E 3F 180 18F 1F0 180 190 180 180 1A0 V | 9006=69 30 30 3E 3F 180 18F 1F0 180 190 180 180 1A0 V
"""
KINDS = ((559, 0), (563, 0), (563, 1), (565, 0), (570, 0), (571, 0), (571, 1), (571, 2), (617, 0), (617, 1), (635, 0))
TABLES = {"H": "0011", "V": "0101", "0": "0000", "1": "1111"}


def image(mapper, submapper=0, **more):
    return nes2(PRG, CHR, mapper=mapper, submapper=submapper, **more)


def lines():
    for line in re.sub(r"\n +", " ", ROWS.strip()).split("\n"):
        head, rest = line.split(":")
        mapper, submapper = map(int, head.split("."))
        yield mapper, submapper, [cell.split() for cell in rest.split("|")]


def writes(text):
    return [command(write) for write in text.split()]


class ExpVrcTests(BoardCase):
    def pages(self, mapper, text, submapper=0, **more):
        """The pages of PRG after the writes of `text`."""
        return " ".join(self.run_cmds(image(mapper, submapper, **more), writes(text) + READ_PRG))

    def first_tile(self, mapper, text, submapper=0):
        got = self.run_cmds(image(mapper, submapper), writes(text) + READ_CHR[:2])
        return "".join(got)[1:]

    def test_banks(self):
        for mapper, submapper, cells in lines():
            commands, names = [], [None] + [cell[0] for cell in cells[1:]]
            for name in names:
                commands += [command(name)] if name else []
                # `ci` reads the console's RAM itself, so the board says which page a nametable is.
                commands += READ_PRG + READ_CHR
                for i in range(4):
                    commands += ["pw %04X 0%d" % (0x2000 + 0x400 * i, i + 1), "ci 0", "ci 400", "pw %04X 00" % (0x2000 + 0x400 * i)]
            got = self.run_cmds(image(mapper, submapper), commands)
            self.assertEqual(len(got), 28 * len(cells))
            for n, cell in enumerate(cells):
                with self.subTest(mapper=mapper, submapper=submapper, step=n, write=names[n]):
                    seen, wanted = got[28 * n : 28 * n + 28], cell[1:] if n else cell
                    self.assertEqual(seen[:4], wanted[:4])
                    self.assertEqual(["".join(seen[4 + 2 * i : 6 + 2 * i])[1:] for i in range(8)], wanted[4:12])
                    tables = "".join("0" if seen[20 + 2 * i] == "0%d" % (i + 1) else "1" for i in range(4))
                    self.assertEqual(tables, TABLES.get(wanted[12], wanted[12]))

    def test_the_lines_of_the_chip(self):
        """The chip's register 1, the high half of a CHR bank, is where its A0 says."""
        for mapper, submapper, before, high in ((559, 0, "", "B400=20"), (563, 0, "", "B001=02"), (565, 0, "", "B008=02"),
                                                (570, 0, "", "B001=02"), (571, 0, "", "B004=02"), (571, 0, "6010=00", "B008=02"),
                                                (571, 2, "7010=00", "B008=02"), (617, 0, "", "B001=02"), (617, 0, "", "B004=02"),
                                                (635, 0, "", "B004=02"), (635, 0, "6020=00", "B008=02"), (635, 0, "6030=00", "B004=02")):
            with self.subTest(mapper=mapper, submapper=submapper, before=before):
                low, both = self.first_tile(mapper, before, submapper), self.first_tile(mapper, before + " " + high, submapper)
                self.assertEqual(int(both, 16) - int(low, 16), 0x20)

    def test_where_the_registers_are(self):
        """A write to each of these addresses changes the pages, or doesn't."""
        for mapper, submapper, low, heard, unheard in ((570, 0, 0x02, (0x5000, 0x5F00), (0x4F00, 0x6000, 0x7F00)),
                                                       (571, 0, 0x02, (0x6000, 0x7F00), (0x5F00,)),
                                                       (571, 2, 0x02, (0x7000, 0x7F00), (0x5F00, 0x6F00)),
                                                       (617, 0, 0x02, (0x6000, 0x7F00), (0x5F00,)),
                                                       (635, 0, 0x02, (0x6000, 0x7F00), (0x5F00,)),
                                                       (563, 0, 0x18, (), (0x5F00, 0x6000, 0x7F00))):
            still = self.pages(mapper, "", submapper)
            for page in heard + unheard:
                with self.subTest(mapper=mapper, submapper=submapper, page="%04X" % page):
                    got = self.pages(mapper, "%04X=02" % (page | low), submapper)
                    self.assertEqual(got != still, page in heard)

    def test_locks(self):
        for mapper, submapper, lock in ((571, 0, "6001"), (571, 1, "6001"), (617, 0, "6008"), (617, 1, "6008"), (635, 0, "6001")):
            with self.subTest(mapper=mapper, submapper=submapper):
                locked = self.pages(mapper, lock + "=00", submapper)
                self.assertEqual(self.pages(mapper, lock + "=00 6022=00", submapper), locked)
                self.assertNotEqual(self.pages(mapper, "6022=00", submapper), locked)
                got = self.run_cmds(image(mapper, submapper), writes(lock + "=00") + ["rst 0"] + writes("6022=00") + READ_PRG)
                self.assertEqual(" ".join(got), self.pages(mapper, "6022=00", submapper))

    def test_571_switches_its_register_off_with_its_ram(self):
        # Bit 0 of the chip's register at $9008, whose A1 is the CPU's A3.
        self.assertEqual(self.pages(571, "9008=00 6004=00"), self.pages(571, ""))
        self.assertNotEqual(self.pages(571, "9008=01 6004=00"), self.pages(571, ""))
        got = self.run_cmds(image(571, prg_ram_shift=5), writes("6123=45") + ["r 6123", "r 6923"] + writes("9008=00") + ["r 6123"])
        self.assertEqual(got, ["45", "45", "--"])

    def test_ram(self):
        for mapper, submapper in KINDS:
            with self.subTest(mapper=mapper, submapper=submapper):
                # A VRC2 without RAM has a latch of one bit at $6000-$6FFF, and open bus above it: the
                # high byte of the address. https://www.nesdev.org/wiki/VRC2_and_VRC4
                got = self.run_cmds(image(mapper, submapper), writes("6123=45") + ["r 6123", "r 7123"])
                self.assertEqual(got, ["61" if mapper in (563, 565) else "--", "--"])
                # 8 KiB of RAM answer whatever the VRC4's switch says.
                off = "9800=00" if mapper == 559 else "9002=00" if mapper in (563, 570) else "9008=00" if mapper in (571, 617, 635) else "9004=00"
                got = self.run_cmds(image(mapper, submapper, prg_ram_shift=7), writes("6123=45 7123=67 " + off) + ["r 6123", "r 7123"])
                self.assertEqual(got, ["45", "00" if (mapper, submapper) == (571, 2) else "67"])

    def test_563_interrupts_every_sixteenth_fall_of_a12(self):
        fall = ["pa 1000", "pa 0000"]
        got = self.run_cmds(image(563), writes("F008=00") + fall * 15 + ["irq"] + fall + ["irq"])
        self.assertEqual(got, ["0", "1"])
        # Any write there takes the interrupt back; $F01C starts the count again and $F00C stops the interrupts.
        got = self.run_cmds(image(563), writes("F008=00") + fall * 16 + writes("F000=00") + ["irq"] + fall * 15 + ["irq"] + fall + ["irq"])
        self.assertEqual(got, ["0", "0", "1"])
        got = self.run_cmds(image(563), writes("F008=00") + fall * 9 + writes("F01C=00") + fall * 15 + ["irq"] + fall + ["irq"])
        self.assertEqual(got, ["0", "1"])
        self.assertEqual(self.run_cmds(image(563), writes("F008=00 F00C=00") + fall * 16 + ["irq"]), ["0"])
        self.assertEqual(self.run_cmds(image(563), writes("F008=00") + fall * 16 + ["rst 0", "irq"] + fall * 16 + ["irq"]), ["0", "0"])

    def test_565_counts_lines_of_112_cycles(self):
        # From 254 the second count, 64 cycles into the second line, gives 0.
        got = self.run_cmds(image(565), writes("F000=FE F004=01") + ["clk 175", "irq", "clk 1", "irq"])
        self.assertEqual(got, ["0", "1"])
        got = self.run_cmds(image(565), writes("F000=FE F004=01") + ["clk 176"] + writes("F000=FF") + ["irq", "clk 63", "irq", "clk 1", "irq"])
        self.assertEqual(got, ["0", "0", "1"])
        # Switched off, it takes the interrupt back in the next cycle.
        got = self.run_cmds(image(565), writes("F000=FF F004=01") + ["clk 64", "irq"] + writes("F004=00") + ["clk 1", "irq"])
        self.assertEqual(got, ["1", "0"])

    def test_the_vrc4_interrupts(self):
        # Cycle mode, from 254: the second cycle interrupts.
        for mapper, submapper, setup in ((559, 0, "F000=0E F400=F0 F800=06"), (570, 0, "F000=0E F001=0F F002=06"),
                                         (571, 0, "F000=0E F004=0F F008=06"), (617, 0, "F000=0E F001=0F F002=06"),
                                         (635, 0, "F000=0E F004=0F F008=06")):
            with self.subTest(mapper=mapper):
                got = self.run_cmds(image(mapper, submapper), writes(setup) + ["clk 1", "irq", "clk 1", "irq"])
                self.assertEqual(got, ["0", "1"])

    def test_reset(self):
        """A reset clears the register beside the chip, but not 559's, and leaves the chip alone."""
        for mapper, submapper, text, wanted in ((559, 0, "8000=05 9C00=03", "05 00 03 1F"), (563, 0, "8000=05 F018=02", "05 00 1E 1F"),
                                                (570, 0, "8000=05 5001=00", "05 00 0E 0F"), (617, 0, "8000=05 6001=00", "05 00 0E 0F"),
                                                (571, 0, "8000=05 6004=00", "00 01 00 01"), (635, 0, "8000=05 6002=00", "05 00 0E 0F")):
            with self.subTest(mapper=mapper):
                got = " ".join(self.run_cmds(image(mapper, submapper), writes(text) + ["rst 0"] + READ_PRG))
                if mapper == 635:
                    # The chip's banks come from the last game's half there.
                    self.assertEqual(got, self.pages(635, "8000=05"))
                else:
                    self.assertEqual(got, wanted)

    def test_states(self):
        """Every kind goes through a savestate and back."""
        for mapper, submapper in KINDS:
            with self.subTest(mapper=mapper, submapper=submapper):
                path = self.rom(image(mapper, submapper))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_info_says_that_they_are_experimental(self):
        for mapper, submapper in KINDS:
            with self.subTest(mapper=mapper):
                done = info_cmd(self.rom(nes2(bytes(32768), bytes(8192), mapper=mapper, submapper=submapper)))
                facts = dict(parse_info(done.stdout))
                self.assertEqual(facts["experimental"], "yes")
                self.assertNotEqual(facts["board"], "unknown")


if __name__ == "__main__":
    unittest.main()
