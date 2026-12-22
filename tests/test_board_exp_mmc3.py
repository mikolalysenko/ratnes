"""Tests for the experimental boards with an MMC3 (`crates/cart/src/board/exp_mmc3.rt`).

Nobody has described these boards, so there is no page to work a row out from. Each line of ROWS is a
chain of register writes and what another emulator, FCEUmm, showed after each: up to 597 its libretro core
ran an image with these writes, but for 475, which needs a reset; 475 and the numbers from 616 up are worked
out by a second reading of its source, and the core showed the same as ratnes for them in images of random
writes. So these rows pin that ratnes does what FCEUmm does. They say nothing about a cartridge.
"""
import re
import subprocess
import unittest

from cart_helpers import BoardCase, info_cmd, nes2, parse_info
from harness import STATECHECK

# The MMC3's RAM on, and its eight registers.
SETUP = ["w A001 80"] + ["w 8000 %02X;w 8001 %02X" % pair
                         for pair in enumerate((0xB4, 0x5A, 0xE7, 0x99, 0x3C, 0xC3, 0x2D, 0x56))]
# After SETUP and after each write: the four 8 KiB pages of PRG at $8000-$FFFF and the eight 1 KiB pages of
# CHR, in hexadecimal, or --- for the RAM, and the nametables: H and V mirroring, 0 and 1 one screen. RST is
# the console's reset. The image has 2 MiB of PRG and 1 MiB of CHR.
ROWS = """
475.0: 40 41 42 43 234 235 25A 25B 267 219 23C 243 V | 6F78=62 48 49 4A 4B 234 235 25A 25B 267 219 23C 243 V |
    6198=71 4C 4D 4E 4F 234 235 25A 25B 267 219 23C 243 V | RST 0D 06 0E 0F 034 035 05A 05B 067 019 03C 043 V |
    6059=29 9D 96 9E 9F 0B4 0B5 0DA 0DB 0E7 099 0BC 0C3 V | 600F=0D 3C 3D 3E 3F 1B4 1B5 1DA 1DB 1E7 199 1BC 1C3 V |
    609E=1D ED E6 EE EF 134 135 15A 15B 167 119 13C 143 V | 8000=C5 EE E6 ED EF 167 119 13C 143 134 135 15A 15B V |
    60C7=C5 34 35 36 37 1E7 199 1BC 1C3 1B4 1B5 1DA 1DB V
478.0: 0D 06 0E 0F 034 035 05A 05B 067 019 03C 043 V | 8001=C5 0D 05 0E 0F 034 035 05A 05B 067 019 03C 043 V |
    6091=D2 4D 45 4E 4F 234 235 25A 25B 267 219 23C 243 V | 60EB=CF AD A5 AE AF 134 135 15A 15B 167 119 13C 143 V |
    6006=F1 1D 15 1E 1F 0B4 0B5 0DA 0DB 0E7 099 0BC 0C3 V | 6F0E=F8 39 39 3A 3B 1D4 1D5 1DA 1DB 1C7 1D9 1DC 1C3 V |
    8001=84 39 38 3A 3B 1D4 1D5 1DA 1DB 1C7 1D9 1DC 1C3 V | A000=01 39 38 3A 3B 1D4 1D5 1DA 1DB 1C7 1D9 1DC 1C3 H |
    60BD=F2 F5 F4 F6 F7 3B4 3B5 3BA 3BB 3A7 3B9 3BC 3A3 H
480.0: 0D 06 0E 0F 034 035 05A 05B 067 019 03C 043 V | 6113=B6 3D 36 3E 3F 1B4 1B5 1DA 1DB 1E7 199 1BC 1C3 V |
    61AB=FF AD B6 BE BF 1B4 1B5 15A 15B 1E7 199 13C 1C3 V | 60CC=59 CD C6 CE CF 234 235 25A 25B 267 219 23C 243 V |
    8001=08 CD C8 CE CF 234 235 25A 25B 267 219 23C 243 V | 6025=04 4D 48 5E 5F 2B4 2B5 25A 25B 2E7 299 23C 2C3 V |
    7789=3F 9D 98 9E 9F 0B4 0B5 0DA 0DB 0E7 099 0BC 0C3 V | 6006=B3 6D 68 6E 6F 334 335 35A 35B 367 319 33C 343 V |
    774F=CC FD F8 FE FF 3B4 3B5 3DA 3DB 3E7 399 3BC 3C3 V
480.1: 0D 06 0E 0F 034 035 05A 05B 067 019 03C 043 V | 60DD=0A DD D6 DE DF 2B4 2B5 2DA 2DB 2E7 299 2BC 2C3 V |
    6119=0B 9D 96 9E 9F 0B4 0B5 05A 05B 0E7 099 03C 0C3 V | 6169=0E 9D 96 9E 9F --- --- --- --- --- --- --- --- V |
    601F=47 ED F6 FE FF 3B4 3B5 3DA 3DB 3E7 399 3BC 3C3 V | 6F52=9F 2D 26 2E 2F 134 135 15A 15B 167 119 13C 143 V |
    8001=E3 2D 23 2E 2F 134 135 15A 15B 167 119 13C 143 V | 8001=AA 2D 2A 2E 2F 134 135 15A 15B 167 119 13C 143 V |
    7019=6C 9D 9A 9E 9F 0B4 0B5 05A 05B 0E7 099 03C 0C3 V
480.2: 0D 06 0E 0F 034 035 05A 05B 067 019 03C 043 V | 604F=37 ED F6 FE FF 3B4 3B5 35A 35B 3E7 399 33C 3C3 V |
    6001=75 1D 16 1E 1F 0B4 0B5 0DA 0DB 0E7 099 0BC 0C3 V | 6083=A7 3D 36 3E 3F 1B4 1B5 15A 15B 1E7 199 13C 1C3 V |
    6070=0F 0C 0D 0E 0F 168 169 0B6 0B7 1CE 1CF 186 187 V | 61CB=9A 00 01 02 03 168 169 0B6 0B7 1CE 1CF 186 187 V |
    8001=3B 00 01 02 03 168 169 0B6 0B7 1CE 1CF 186 187 V | 60CC=63 08 09 0A 0B 168 169 0B6 0B7 1CE 1CF 186 187 V |
    6F82=DF 00 01 02 03 168 169 0B6 0B7 1CE 1CF 186 187 V
484.0: 2D 16 3E 3F 0B4 0B5 05A 05B 0E7 099 03C 0C3 V | A000=01 2D 16 3E 3F 0B4 0B5 05A 05B 0E7 099 03C 0C3 H |
    5013=72 2D 16 3E 3F 0B4 0B5 05A 05B 0E7 099 03C 0C3 H | 8001=6E 2D 2E 3E 3F 0B4 0B5 05A 05B 0E7 099 03C 0C3 H |
    8001=4A 2D 0A 3E 3F 0B4 0B5 05A 05B 0E7 099 03C 0C3 H | 500A=01 2D 0A 3E 3F 0B4 0B5 05A 05B 0E7 099 03C 0C3 H |
    5071=C5 2D 2A 3E 3F 0B4 0B5 05A 05B 0E7 099 03C 0C3 H | 8001=E5 2D 25 3E 3F 0B4 0B5 05A 05B 0E7 099 03C 0C3 H |
    500F=04 2D 25 3E 3F 0B4 0B5 05A 05B 0E7 099 03C 0C3 H
490.0: 00 01 00 01 0B4 0B5 05A 05B 0E7 099 03C 0C3 V | 700C=FF 18 19 18 19 0B4 0B5 05A 05B 0E7 099 03C 0C3 V |
    6010=1E 20 21 20 21 1B4 1B5 15A 15B 1E7 199 13C 1C3 V | 7088=01 10 11 10 11 0B4 0B5 05A 05B 0E7 099 03C 0C3 V |
    700F=9C 1E 1F 1E 1F 0B4 0B5 05A 05B 0E7 099 03C 0C3 V | 7741=50 82 83 82 83 0B4 0B5 05A 05B 0E7 099 03C 0C3 V |
    60A0=04 40 41 42 43 2B4 2B5 25A 25B 2E7 299 23C 2C3 V | 6024=35 48 49 4A 4B 2B4 2B5 25A 25B 2E7 299 23C 2C3 V |
    A000=01 48 49 4A 4B 2B4 2B5 25A 25B 2E7 299 23C 2C3 H
503.0: 00 01 00 01 034 035 05A 05B 067 019 03C 043 V | 6094=0A 28 29 2A 2B 134 135 15A 15B 167 119 13C 143 V |
    6F05=0E 0A 0B 0A 0B 034 035 05A 05B 067 019 03C 043 V | 603B=0F 74 75 76 77 3B4 3B5 3DA 3DB 3E7 399 3BC 3C3 V |
    60EE=A2 DC DD DC DD 2B4 2B5 2DA 2DB 2E7 299 2BC 2C3 V | 60E9=0E D2 D3 D2 D3 2B4 2B5 2DA 2DB 2E7 299 2BC 2C3 V |
    7755=0A A8 A9 AA AB 134 135 15A 15B 167 119 13C 143 V | 61A9=0D 52 53 52 53 2B4 2B5 2DA 2DB 2E7 299 2BC 2C3 V |
    61BF=3C 7C 7D 7E 7F 3B4 3B5 3DA 3DB 3E7 399 3BC 3C3 V
504.0: 0D 16 1E 1F 0B4 0B5 05A 05B 0E7 099 03C 0C3 V | 8001=5B 0D 1B 1E 1F 0B4 0B5 05A 05B 0E7 099 03C 0C3 V |
    610D=08 CD DB DE DF 2B4 2B5 25A 25B 2E7 299 23C 2C3 V | 600F=46 FD FB FE FF 3B4 3B5 3DA 3DB 3E7 399 3BC 3C3 V |
    8000=81 FD FB FE FF 3E7 399 3BC 3C3 3B4 3B5 3DA 3DB V | 6011=08 0D 1B 1E 1F 0E7 099 03C 0C3 0B4 0B5 05A 05B V |
    60C5=51 4D 5B 5E 5F 2E7 299 23C 2C3 2B4 2B5 25A 25B V | 600A=AE AD AB AE AF 167 119 13C 143 134 135 15A 15B V |
    6077=D6 7C 7B 7C 7B 3E7 399 3BC 3C3 3B4 3B5 3DA 3DB V
505.0: FC FD FE FF 0B4 0B5 0DA 0DB 0E7 099 0BC 0C3 V | 8000=C0 FC FD FE FF 0E7 099 0BC 0C3 0B4 0B5 0DA 0DB V |
    6025=0F 3E 36 2D 3F 0E7 099 03C 0C3 0B4 0B5 05A 05B V | 8001=2A 3E 36 2D 3F 0E7 099 03C 0C3 02A 02B 05A 05B V |
    6109=04 1E 16 0D 1F 067 019 03C 043 02A 02B 05A 05B V | 6098=16 84 85 86 87 0E7 099 0BC 0C3 0AA 0AB 0DA 0DB V |
    7712=07 0C 0D 0E 0F 167 119 13C 143 12A 12B 15A 15B V | 7769=03 7E 76 6D 7F 167 119 13C 143 12A 12B 15A 15B V |
    77F9=09 7E 76 6D 7F 1E7 199 1BC 1C3 1AA 1AB 1DA 1DB V
506.0: 0D 06 0E 0F 0B4 0B5 05A 05B 0E7 099 03C 0C3 V | 6029=23 2D 26 2E 2F 034 035 05A 05B 067 019 03C 043 V |
    7756=F9 1D 16 1E 1F 1B4 1B5 1DA 1DB 1E7 199 1BC 1C3 V | A000=01 1D 16 1E 1F 1B4 1B5 1DA 1DB 1E7 199 1BC 1C3 H |
    8001=92 1D 12 1E 1F 1B4 1B5 1DA 1DB 1E7 199 1BC 1C3 H | 6F5D=8D 2D 22 2E 2F 034 035 05A 05B 067 019 03C 043 H |
    61FB=8A 2D 32 3E 3F 134 135 15A 15B 167 119 13C 143 H | 6037=DB 2D 32 3E 3F 134 135 15A 15B 167 119 13C 143 H |
    6184=08 0D 02 0E 0F 0B4 0B5 05A 05B 0E7 099 03C 0C3 H
507.0: 0D 16 1E 1F 0B4 0B5 05A 05B 0E7 099 03C 0C3 V | 8001=FC 0D 1C 1E 1F 0B4 0B5 05A 05B 0E7 099 03C 0C3 V |
    700F=22 2D 2C 2E 2F 134 135 15A 15B 167 119 13C 143 V | 8000=C4 2E 2C 2D 2F 167 119 13C 143 134 135 15A 15B V |
    61C7=4F 5E 5C 4D 5F 2E7 299 23C 2C3 2B4 2B5 25A 25B V | 6F22=6A 6E 6C 6D 6F 367 319 33C 343 334 335 35A 35B V |
    8000=01 6D 6C 6E 6F 334 335 35A 35B 367 319 33C 343 V | 61C7=DD CD DC DE DF 2B4 2B5 25A 25B 2E7 299 23C 2C3 V |
    7702=79 7D 7C 7E 7F 3B4 3B5 3DA 3DB 3E7 399 3BC 3C3 V
508.0: 1E 1F 1E 1F 000 001 002 003 004 005 006 007 V | 6087=0D 1A 1B 1A 1B 000 001 002 003 004 005 006 007 V |
    6F0B=E7 6D 76 7E 7F 000 001 002 003 004 005 006 007 V | 704C=69 30 31 32 33 000 001 002 003 004 005 006 007 V |
    619E=56 2C 2D 2C 2D 000 001 002 003 004 005 006 007 V | 8001=13 2C 2D 2C 2D 000 001 002 003 004 005 006 007 V |
    6000=FF 6D 73 7E 7F 000 001 002 003 004 005 006 007 V | 6009=51 22 23 22 23 000 001 002 003 004 005 006 007 V |
    6009=36 0C 0D 0E 0F 000 001 002 003 004 005 006 007 V
509.0: 00 01 00 01 034 035 05A 05B 067 019 03C 043 V | 700B=0A 14 15 16 17 0B4 0B5 0DA 0DB 0E7 099 0BC 0C3 V |
    61CD=EA 98 99 9A 9B 0B4 0B5 0DA 0DB 0E7 099 0BC 0C3 V | 6F89=08 12 13 12 13 0B4 0B5 0DA 0DB 0E7 099 0BC 0C3 V |
    6F53=FB A4 A5 A6 A7 1B4 1B5 15A 15B 1E7 199 13C 1C3 V | 61AD=0F 5D 56 5E 5F 2B4 2B5 2DA 2DB 2E7 299 2BC 2C3 V |
    8001=4C 5D 5C 5E 5F 2B4 2B5 2DA 2DB 2E7 299 2BC 2C3 V | 8001=3B 5D 5B 5E 5F 2B4 2B5 2DA 2DB 2E7 299 2BC 2C3 V |
    600B=7A 5D 5B 5E 5F 2B4 2B5 2DA 2DB 2E7 299 2BC 2C3 V
510.0: 0D 16 1E 1F 034 035 05A 05B 067 019 03C 043 V | 61FD=B5 0D 06 0E 0F 1B4 1B5 15A 15B 1E7 199 13C 1C3 V |
    70C2=F1 0D 06 0E 0F 1B4 1B5 15A 15B 1E7 199 13C 1C3 V | 7004=05 0D 06 0E 0F 1B4 1B5 15A 15B 1E7 199 13C 1C3 V |
    8001=4F 0D 0F 0E 0F 1B4 1B5 15A 15B 1E7 199 13C 1C3 V | 6077=0C 0D 0F 0E 0F 1B4 1B5 15A 15B 1E7 199 13C 1C3 V |
    770C=08 0D 0F 0E 0F 1B4 1B5 15A 15B 1E7 199 13C 1C3 V | 6006=00 0D 0F 0E 0F 1B4 1B5 15A 15B 1E7 199 13C 1C3 V |
    7756=0E 0D 0F 0E 0F 1B4 1B5 15A 15B 1E7 199 13C 1C3 V
511.0: 0D 06 0E 0F 0B4 0B5 05A 05B 0E7 099 03C 0C3 V | 7001=36 1D 16 1E 1F 0B4 0B5 05A 05B 0E7 099 03C 0C3 V |
    706D=50 DC D5 DE D7 2B4 2B5 25A 25B 2E7 299 23C 2C3 V | 6067=FA 7C 77 7C 77 3B4 3B5 35A 35B 3E7 399 33C 3C3 V |
    6116=05 6C 67 6C 67 3B4 3B5 35A 35B 3E7 399 33C 3C3 V | 6F08=62 8D 86 8E 8F 0B4 0B5 05A 05B 0E7 099 03C 0C3 V |
    70E3=A0 3D 36 3E 3F 1B4 1B5 15A 15B 1E7 199 13C 1C3 V | 702E=C3 EC E7 EC E7 3B4 3B5 35A 35B 3E7 399 33C 3C3 V |
    6F6C=62 CC C5 CE C7 2B4 2B5 25A 25B 2E7 299 23C 2C3 V
511.1: 0D 06 0E 0F 034 035 05A 05B 067 019 03C 043 V | 600E=05 EC E7 EC E7 334 335 35A 35B 367 319 33C 343 V |
    7024=0E 4C 45 4E 47 234 235 25A 25B 267 219 23C 243 V | 700A=C6 AD A6 AE AF 134 135 15A 15B 167 119 13C 143 V |
    A000=01 AD A6 AE AF 134 135 15A 15B 167 119 13C 143 H | 70C2=1A 2D 26 2E 2F 134 135 15A 15B 167 119 13C 143 H |
    8001=6E 2D 2E 2E 2F 134 135 15A 15B 167 119 13C 143 H | 6104=D6 4C 4D 4E 4F 234 235 25A 25B 267 219 23C 243 H |
    8001=A8 4C 49 4E 4B 234 235 25A 25B 267 219 23C 243 H
566.0: 0D 16 1E 1F 0B4 0B5 05A 05B 0E7 099 03C 0C3 V | 6068=2C ED F6 FE FF 2B4 2B5 25A 25B 2E7 299 23C 2C3 V |
    704E=83 AD A6 AE AF 034 035 05A 05B 067 019 03C 043 V | 6F9F=C5 3D 36 3E 3F 1B4 1B5 1DA 1DB 1E7 199 1BC 1C3 1 |
    6002=09 0D 16 1E 1F 034 035 05A 05B 067 019 03C 043 V | 6FD5=58 9D 96 9E 9F 1B4 1B5 15A 15B 1E7 199 13C 1C3 1 |
    7074=F4 CD C6 CE CF 3B4 3B5 35A 35B 3E7 399 33C 3C3 V | 60FD=33 FD F6 FE FF 3B4 3B5 35A 35B 3E7 399 33C 3C3 1 |
    7098=45 2D 36 3E 3F 1B4 1B5 15A 15B 1E7 199 13C 1C3 1
567.0: 0D 06 0E 0F 034 035 05A 05B 067 019 03C 043 V | 6F08=98 8C 85 8E 87 034 035 05A 05B 067 019 03C 043 V |
    7707=CC 7D 76 7E 7F 3B4 3B5 3DA 3DB 3E7 399 3BC 3C3 V | 6F03=08 3D 36 3E 3F 1B4 1B5 1DA 1DB 1E7 199 1BC 1C3 V |
    8001=22 3D 32 3E 3F 1B4 1B5 1DA 1DB 1E7 199 1BC 1C3 V | 6F0F=10 FD F2 FE FF 168 169 0B6 0B7 1CE 1CF 186 187 V |
    619A=09 AD A2 AE AF 134 135 15A 15B 167 119 13C 143 V | 6021=39 1D 12 1E 1F 0B4 0B5 0DA 0DB 0E7 099 0BC 0C3 V |
    7008=89 8C 81 8E 83 034 035 05A 05B 067 019 03C 043 V
568.0: 0D 06 0E 0F 034 035 05A 05B 067 019 03C 043 V | 7702=38 0C 0D 0C 0D 034 035 05A 05B 067 019 03C 043 V |
    6042=04 8C 8D 8C 8D 034 035 05A 05B 067 019 03C 043 V | 776B=E0 CC CD CE CF 2B4 2B5 25A 25B 2E7 299 23C 2C3 V |
    8000=C4 DC DD DE DF 2E7 299 23C 2C3 2B4 2B5 25A 25B V | 60BE=B4 7E 7F 7E 7F 3E7 399 33C 3C3 3B4 3B5 35A 35B V |
    8000=80 6C 6D 6C 6D 3E7 399 33C 3C3 3B4 3B5 35A 35B V | 709D=0B 3D 36 3E 3F 1E7 199 1BC 1C3 1B4 1B5 1DA 1DB V |
    70FD=0A ED F6 FE FF 3E7 399 33C 3C3 3B4 3B5 35A 35B V
568.1: 0D 06 0E 0F 034 035 05A 05B 067 019 03C 043 V | 7710=35 0D 06 0E 0F 0B4 0B5 0DA 0DB 0E7 099 0BC 0C3 V |
    8000=83 0D 06 0E 0F 0E7 099 0BC 0C3 0B4 0B5 0DA 0DB V | 77D2=8E 0C 0D 0C 0D 0E7 099 0BC 0C3 0B4 0B5 0DA 0DB V |
    70DE=04 1C 1D 1C 1D 0E7 099 0BC 0C3 0B4 0B5 0DA 0DB V | 6F05=6F 0D 06 0E 0F 067 019 03C 043 034 035 05A 05B V |
    60D7=25 0C 0D 0E 0F 0E7 099 0BC 0C3 0B4 0B5 0DA 0DB V | 6006=F8 0C 0D 0C 0D 067 019 03C 043 034 035 05A 05B V |
    6F6A=01 3C 3D 3C 3D 167 119 13C 143 134 135 15A 15B V
569.0: 0D 06 0E 0F 034 035 05A 05B 067 019 03C 043 V | 60D5=64 5D 56 5E 5F 368 369 2B6 2B7 3CE 3CF 386 387 V |
    8000=C7 5E 56 5D 5F 3CE 3CF 386 387 368 369 2B6 2B7 V | 7708=AD 8C 8D 8E 8F 067 019 03C 043 034 035 05A 05B V |
    61CA=0F AC AD AE AF 1E7 199 13C 1C3 1B4 1B5 15A 15B V | A000=01 AC AD AE AF 1E7 199 13C 1C3 1B4 1B5 15A 15B H |
    60FE=09 EC ED EE EF 3CE 3CF 386 387 368 369 2B6 2B7 H | 6150=4A 0E 06 0D 0F 067 019 03C 043 034 035 05A 05B H |
    60D1=DC 1E 16 1D 1F 0E7 099 0BC 0C3 0B4 0B5 0DA 0DB H
572.0: 0D 16 1E 1F 034 035 05A 05B 067 019 03C 043 V | 8000=44 1E 16 0D 1F 034 035 05A 05B 067 019 03C 043 V |
    60F2=93 5E 56 4D 5F 134 135 15A 15B 167 119 13C 143 V | 6043=BA 7E 76 6D 7F 1B4 1B5 1DA 1DB 1E7 199 1BC 1C3 V |
    8001=A8 7E 76 6D 7F 1B4 1B5 1DA 1DB 1E7 199 1A8 1C3 V | 8001=BD 7E 76 6D 7F 1B4 1B5 1DA 1DB 1E7 199 1BD 1C3 V |
    8001=36 7E 76 6D 7F 1B4 1B5 1DA 1DB 1E7 199 1B6 1C3 V | 615F=58 FE F6 ED FF 3B4 3B5 3DA 3DB 3E7 399 3B6 3C3 V |
    8001=67 FE F6 ED FF 3B4 3B5 3DA 3DB 3E7 399 3E7 3C3 V
578.0: 0D 06 0E 0F 034 035 05A 05B 067 019 03C 043 V | 606B=07 6D 76 7E 7F 3B4 3B5 35A 35B 3E7 399 33C 3C3 V |
    8000=46 7E 76 6D 7F 3B4 3B5 35A 35B 3E7 399 33C 3C3 V | 6106=EE FE F6 ED FF 3B4 3B5 35A 35B 3E7 399 33C 3C3 V |
    6086=D1 1E 16 1D 1F 0B4 0B5 0DA 0DB 0E7 099 0BC 0C3 V | 8001=CB 1E 16 1B 1F 0B4 0B5 0DA 0DB 0E7 099 0BC 0C3 V |
    602B=0C CE C6 CB CF 234 235 25A 25B 267 219 23C 243 V | 60F4=8D DE D6 DB DF 2B4 2B5 2DA 2DB 2E7 299 2BC 2C3 V |
    6154=4E FE F6 EB FF 3B4 3B5 35A 35B 3E7 399 33C 3C3 V
596.0: 0D 06 0E 0F 034 035 05A 05B 067 019 03C 043 V | 8000=84 0D 06 0E 0F 067 019 03C 043 034 035 05A 05B V |
    6F9B=32 2D 26 2E 2F 167 119 13C 143 134 135 15A 15B V | 8000=44 2E 26 2D 2F 134 135 15A 15B 167 119 13C 143 V |
    6F07=04 5E 56 4D 5F 234 235 25A 25B 267 219 23C 243 V | 8000=07 4D 56 5E 5F 234 235 25A 25B 267 219 23C 243 V |
    6025=03 3D 36 3E 3F 1B4 1B5 1DA 1DB 1E7 199 1BC 1C3 V | 6F08=8A AD A6 AE AF 134 135 15A 15B 167 119 13C 143 V |
    8000=C1 AE A6 AD AF 167 119 13C 143 134 135 15A 15B V
597.0: 0D 06 0E 0F 034 035 05A 05B 067 019 03C 043 V | 600D=0D DC DD DE DF 1B4 1B5 15A 15B 1E7 199 13C 1C3 V |
    770F=D6 FC FD FE FF 0B4 0B5 05A 05B 0E7 099 03C 0C3 V | 6100=06 0D 06 0E 0F 034 035 05A 05B 067 019 03C 043 V |
    6159=0E 9D 96 9E 9F 1B4 1B5 15A 15B 1E7 199 13C 1C3 V | 6022=00 2D 26 2E 2F 0B4 0B5 0DA 0DB 0E7 099 0BC 0C3 V |
    709D=44 DC DD DC DD 1B4 1B5 15A 15B 1E7 199 13C 1C3 V | 8000=40 DE DF DE DF 1B4 1B5 15A 15B 1E7 199 13C 1C3 V |
    6024=CC 4C 4D 4E 4F 034 035 05A 05B 067 019 03C 043 V
616.0: 0D 06 0E 0F 034 035 05A 05B 067 019 03C 043 V | 60FE=95 ED E6 EE EF --- --- --- --- --- --- --- --- V |
    8000=C6 EE E6 ED EF --- --- --- --- --- --- --- --- V | 600C=F3 CE C6 CD CF --- --- --- --- --- --- --- --- V |
    6093=00 3E 36 3D 3F 1E7 199 1BC 1C3 1B4 1B5 1DA 1DB V | 8001=19 3E 36 39 3F 1E7 199 1BC 1C3 1B4 1B5 1DA 1DB V |
    7037=04 7E 76 79 7F --- --- --- --- --- --- --- --- V | 77F0=F7 0E 06 09 0F 067 019 03C 043 034 035 05A 05B V |
    6109=14 9E 96 99 9F 0E7 099 0BC 0C3 0B4 0B5 0DA 0DB V
618.0: 2D 26 2E 2F 368 369 36A 36B 3CE 3CF 332 333 V | 6002=04 10 11 12 13 1B4 1B5 15A 15B 1E7 199 13C 1C3 V |
    6F01=A4 10 11 12 13 368 369 36A 36B 3CE 3CF 332 333 V | 6F5D=0A 0D 06 0E 0F 0B4 0B5 05A 05B 0E7 099 03C 0C3 V |
    6125=04 10 11 12 13 1B4 1B5 15A 15B 1E7 199 13C 1C3 V | 6195=0E 1D 16 1E 1F 1B4 1B5 15A 15B 1E7 199 13C 1C3 V |
    6101=A9 08 09 0A 0B 368 369 36A 36B 3CE 3CF 332 333 V | 6F22=6A 2D 26 2E 2F 0B4 0B5 05A 05B 0E7 099 03C 0C3 V |
    770F=71 2C 2D 2E 2F 0B4 0B5 05A 05B 0E7 099 03C 0C3 V
618.1: 3D 36 3E 3F 368 369 36A 36B 3CE 3CF 332 333 V | 6FE4=0D DD D6 DE DF 0B4 0B5 05A 05B 0E7 099 03C 0C3 V |
    8000=C5 DE D6 DD DF 0E7 099 03C 0C3 0B4 0B5 05A 05B V | 7716=0B BE B6 BD BF 1E7 199 13C 1C3 1B4 1B5 15A 15B V |
    8001=99 BE B6 BD BF 1E7 199 13C 199 1B4 1B5 15A 15B V | 703F=00 0E 06 0D 0F 0E7 099 03C 099 0B4 0B5 05A 05B V |
    606D=06 6E 66 6D 6F 1E7 199 13C 199 1B4 1B5 15A 15B V | 609C=7C CE C6 CD CF 0E7 099 03C 099 0B4 0B5 05A 05B V |
    8001=55 CE C6 CD CF 0E7 099 03C 055 0B4 0B5 05A 05B V
618.2: 0D 06 0E 0F 034 035 05A 05B 067 019 03C 043 V | 7799=AA 1D 16 1E 1F 174 175 15A 15B 167 159 17C 143 1 |
    8000=C5 1E 16 1D 1F 167 159 17C 143 174 175 15A 15B 1 | 6037=62 10 11 12 13 0E7 099 03C 0C3 0B4 0B5 05A 05B V |
    60FA=4B 1E 16 1D 1F 1E7 199 1BC 1C3 1B4 1B5 1DA 1DB 1 | 60EE=EB 18 19 1A 1B 1E7 199 13C 1C3 1B4 1B5 15A 15B 1 |
    8001=11 18 19 1A 1B 1E7 199 13C 111 1B4 1B5 15A 15B 1 | 604C=3D 2C 2D 2E 2F 1E7 199 13C 111 1B4 1B5 15A 15B 1 |
    6F89=B6 3E 36 3D 3F 067 059 07C 051 074 075 05A 05B 1
620.0: 10 11 10 11 0B4 0B5 0DA 0DB 0E7 099 0BC 0C3 V | 71C1=5E 14 15 14 15 0B4 0B5 0DA 0DB 0E7 099 0BC 0C3 V |
    614A=BA 0C 0D 0E 0F 034 035 05A 05B 067 019 03C 043 V | A000=01 0C 0D 0E 0F 034 035 05A 05B 067 019 03C 043 H |
    41C5=29 08 09 0A 0B 034 035 05A 05B 067 019 03C 043 H | 8000=C7 08 09 0A 0B 067 019 03C 043 034 035 05A 05B H |
    510B=F9 1E 1F 1E 1F 0E7 099 0BC 0C3 0B4 0B5 0DA 0DB H | 4127=E9 1A 1B 1A 1B 0E7 099 0BC 0C3 0B4 0B5 0DA 0DB H |
    7106=3C 0C 0D 0E 0F 067 019 03C 043 034 035 05A 05B H
629.0: 0D 06 0E 0F 034 035 05A 05B 067 019 03C 043 V | 8000=85 0D 06 0E 0F 067 019 03C 043 034 035 05A 05B V |
    6001=FA 0D 06 0E 0F 067 019 03C 043 034 035 05A 05B V | RST 1C 1D 1E 1F 0E7 099 0BC 0C3 0B4 0B5 0DA 0DB V |
    77E2=09 10 11 12 13 0E7 099 0BC 0C3 0B4 0B5 0DA 0DB V | 8001=00 10 11 12 13 0E7 099 0BC 080 0B4 0B5 0DA 0DB V |
    6073=8B 10 11 12 13 0E7 099 0BC 080 0B4 0B5 0DA 0DB V | 7718=FE 1C 1D 1E 1F 0E7 099 0BC 080 0B4 0B5 0DA 0DB V |
    8001=7F 1C 1D 1E 1F 0E7 099 0BC 0FF 0B4 0B5 0DA 0DB V
630.0: 0D 06 0E 0F 034 035 05A 05B 067 019 03C 043 V | 6005=9E 2E 27 2E 27 134 135 15A 15B 167 119 13C 143 V |
    6003=04 1D 16 1E 1F 0B4 0B5 0DA 0DB 0E7 099 0BC 0C3 V | 6FDA=B9 DC D5 DE D7 2B4 2B5 2DA 2DB 2E7 299 2BC 2C3 V |
    61F7=28 BE B7 BE B7 1B4 1B5 1DA 1DB 1E7 199 1BC 1C3 V | 6F07=00 3E 37 3E 37 1B4 1B5 1DA 1DB 1E7 199 1BC 1C3 V |
    8001=BB 3E 3B 3E 3B 1B4 1B5 1DA 1DB 1E7 199 1BC 1C3 V | A000=01 3E 3B 3E 3B 1B4 1B5 1DA 1DB 1E7 199 1BC 1C3 H |
    6004=F9 2C 29 2C 29 134 135 15A 15B 167 119 13C 143 H
631.0: 0D 06 0E 0F 034 035 05A 05B 067 019 03C 043 V | 61DE=02 0D 06 0E 0F 134 135 15A 15B 167 119 13C 143 V |
    8000=80 0D 06 0E 0F 167 119 13C 143 134 135 15A 15B V | 7708=92 2D 26 2E 2F 1E7 199 13C 1C3 1B4 1B5 15A 15B V |
    610D=27 0D 06 0E 0F 1E7 1D9 1FC 1C3 1F4 1F5 1DA 1DB V | 700B=0D 0D 06 0E 0F 0E7 099 0BC 0C3 0B4 0B5 0DA 0DB V |
    7003=41 1D 16 1E 1F 0E7 099 0BC 0C3 0B4 0B5 0DA 0DB V | 60AE=4E 1D 16 1E 1F 167 119 13C 143 134 135 15A 15B V |
    601C=37 0D 06 0E 0F 1E7 199 13C 1C3 1B4 1B5 15A 15B V
"""
KINDS = [tuple(map(int, line.split(":")[0].split("."))) for line in ROWS.strip().split("\n") if line[0] != " "]
NAMETABLES = {"H": "1 1 3 3", "V": "2 3 2 3", "0": "3 3 3 3", "1": "3 3 3 3"}
READ_PRG = ["r 8100", "r A100", "r C100", "r E100"]
READ_CHR = ["pr %04X" % (0x400 * i + j) for i in range(8) for j in (1, 0)]
READS = READ_PRG + READ_CHR + ["pr 2000", "pr 2400", "pr 2800", "pr 2C00", "ci 0"]
# RAM that answers whatever the MMC3 says, and an MMC3 with its usual RAM.
RAM, USUAL_RAM = {509, 510, 596}, {484}
# Open pads at $6000-$7FFF.
PADS = {505, 507, 508}
# The MMC3 must have its RAM on before these take a write to $6000-$7FFF. The others take it unless the RAM
# is protected, but 475, 478 and 480, which always do, and 484, whose register is at $5000.
NEEDS_ENABLE = {567, 569, 597, 616, 618, 629, 630, 631}
ALWAYS = {475, 478, 480}


def pages(count, size, at):
    """`count` pages of 1s, each with its number at `at`, low byte first."""
    out = bytearray(b"\xFF") * (count * size)
    for page in range(count):
        out[page * size + at] = page & 0xFF
        out[page * size + at + 1] = page >> 8
    return bytes(out)


PRG, CHR = pages(256, 8192, 0x100), pages(1024, 1024, 0)


def image(mapper, submapper=0, **more):
    if (mapper, submapper) in ((480, 1), (616, 0)):
        more.setdefault("chr_ram_shift", 7)
    return nes2(PRG, CHR, mapper=mapper, submapper=submapper, **more)


def lines():
    for line in re.sub(r"\n +", " ", ROWS.strip()).split("\n"):
        head, rest = line.split(":")
        mapper, submapper = map(int, head.split("."))
        yield mapper, submapper, [cell.split() for cell in rest.split("|")]


def command(step):
    return "rst 0" if step == "RST" else "w %s %s" % tuple(step.split("="))


def steps(cells):
    return [command(cell[0]) for cell in cells if len(cell) == 14]


class ExpMmc3Tests(BoardCase):
    def outer(self, mapper, submapper=0):
        """The first write of the board's line that goes below $8000 and changes a bank."""
        for m, sub, cells in lines():
            if (m, sub) == (mapper, submapper):
                for before, cell in zip(cells, cells[1:]):
                    if cell[0] != "RST" and int(cell[0][:4], 16) < 0x8000 and cell[1:] != before[-13:]:
                        return command(cell[0])
        raise AssertionError((mapper, submapper))

    def test_banks(self):
        for mapper, submapper, cells in lines():
            commands, marks = list(SETUP), []
            for cell in cells:
                commands += steps([cell])
                mark = 4 * (len(commands) // len(READS) % 8)
                marks.append(mark)
                commands += ["pw %04X %02X" % (0x2000 + 0x400 * i, mark + i) for i in range(4)]
                commands += READS
            got = self.run_cmds(image(mapper, submapper), commands)
            self.assertEqual(len(got), 25 * len(cells))
            for n, cell in enumerate(cells):
                with self.subTest(mapper=mapper, submapper=submapper, step=n, write=cell[0]):
                    seen, wanted = got[25 * n : 25 * n + 25], cell[-13:]
                    self.assertEqual(seen[:4], wanted[:4])
                    tiles = ["".join(seen[4 + 2 * i : 6 + 2 * i])[1:] for i in range(8)]
                    if wanted[4] != "---":
                        self.assertEqual(tiles, wanted[4:12])
                    else:
                        self.assertEqual(seen[4:20], ["00"] * 16)
                    self.assertEqual(" ".join(str(int(x, 16) - marks[n]) for x in seen[20:24]), NAMETABLES[wanted[12]])
                    if wanted[12] in "01":
                        self.assertEqual(int(seen[24], 16) - marks[n] == 3, wanted[12] == "0")

    def test_what_lets_a_write_through(self):
        """The MMC3's $A001 switches its RAM on and protects it, and these boards take that for their register."""
        for mapper, submapper in KINDS:
            rom, write = image(mapper, submapper), self.outer(mapper, submapper)
            # 620 also hears $4020-$5FFF, where the MMC3 has no say.
            free = mapper in ALWAYS or int(write[2:6], 16) < 0x6000
            # The lines that a write to 629 moves are of no use before a reset.
            first = SETUP + (["rst 0"] if mapper == 629 else [])
            write = "w 6000 10" if mapper == 629 else write
            still, moved = [self.run_cmds(rom, first + extra + READ_PRG + READ_CHR) for extra in ([], [write])]
            for value, passes in (("80", True), ("00", free or mapper not in NEEDS_ENABLE), ("C0", free), ("40", free)):
                with self.subTest(mapper=mapper, submapper=submapper, value=value):
                    got = self.run_cmds(rom, first + ["w A001 " + value, write] + READ_PRG + READ_CHR)
                    self.assertNotEqual(still, moved)
                    self.assertEqual(got, moved if passes else still)

    def test_620_hears_half_of_what_is_below_6000(self):
        for address, heard in (("4100", 1), ("5FFF", 1), ("4020", 0), ("5EFF", 0), ("6100", 1), ("6000", 0)):
            with self.subTest(address=address):
                got = self.run_cmds(image(620), ["w %s 10" % address, "r 8100"])
                # It starts with 16 KiB bank 8 twice.
                self.assertEqual(got, ["04" if heard else "10"])
        self.assertEqual(self.run_cmds(image(620), SETUP + ["w A001 C0", "w 4100 10", "r 8100", "w 6100 20", "r 8100"]), ["04", "04"])

    def test_484_has_its_register_at_5000(self):
        for address, heard in (("5000", 1), ("5FFF", 1), ("4FFF", 0), ("6000", 0)):
            with self.subTest(address=address):
                self.assertEqual(self.run_cmds(image(484), ["w %s 80" % address, "r E100"]), ["1F" if heard else "3F"])

    def test_locks(self):
        for mapper, lock, other in ((509, "w 6031 00", "w 6000 00"), (510, "w 6000 44", "w 6000 00"),
                                    (572, "w 6009 00", "w 6000 00"), (596, "w 6000 09", "w 6000 02"),
                                    (484, "w 5000 81", "w 5000 00")):
            with self.subTest(mapper=mapper):
                reads = READ_PRG + READ_CHR
                got = self.run_cmds(image(mapper), SETUP + [lock] + reads + [other] + reads)
                self.assertEqual(got[:20], got[20:])
                self.assertNotEqual(got[:20], self.run_cmds(image(mapper), SETUP + [other] + reads))
                if mapper != 484:
                    opened = self.run_cmds(image(mapper), SETUP + [lock, "rst 0", other] + reads)
                    self.assertEqual(opened, self.run_cmds(image(mapper), SETUP + [other] + reads))

    def test_578_and_478_take_writes_from_the_mmc3(self):
        # 578: $8002 is the board's, and $8000 is not.
        got = self.run_cmds(image(578), SETUP + ["w 8002 06", "r E100", "w 8000 46", "r E100", "r 8100"])
        self.assertEqual(got, ["7F", "7F", "7E"])
        # 478: with D7 of its second register low, any write picks two lines of the tiles' banks.
        got = self.run_cmds(image(478), SETUP + ["w 6000 60", "w C123 01"] + READ_CHR[1::2])
        self.assertEqual(got, ["2C", "2D", "4A", "4B", "6F", "09", "2C", "4B"])
        # With D5 and D6 low too it hears nothing at $6000 any more.
        self.assertEqual(self.run_cmds(image(478), ["w 6004 00", "r E100", "w 6008 F0", "r E100"]), ["1F", "1F"])

    def test_one_screen(self):
        for mapper, submapper, write in ((566, 0, "w 6080 00"), (618, 2, "w 6009 00")):
            for bank, wanted in (("7F", "03"), ("80", "02"), ("FF", "02"), ("00", "03")):
                with self.subTest(mapper=mapper, bank=bank):
                    marks = ["pw %04X %02X" % (0x2000 + 0x400 * i, i) for i in range(4)]
                    setup = marks + SETUP + [write, "w 8000 00", "w 8001 " + bank]
                    got = self.run_cmds(image(mapper, submapper), setup + ["pw 2400 03", "pr 2000", "pr 2C00", "ci 0"])
                    self.assertEqual(got, ["03", "03", wanted])

    def test_pads_take_the_place_of_address_lines(self):
        # Two lines of the address are read from open pads for 503 and 511, one for 490 and 597, four for 568.
        for mapper, submapper, on, off, held in ((490, 0, "80", "00", 1), (597, 0, "20", "00", 1), (503, 0, "20", "00", 3),
                                                 (511, 0, "08", "00", 3), (511, 1, "08", "00", 3), (568, 0, "40", "00", 15)):
            for line in (1, 2, 4, 8, 16):
                for low, wanted in ((on, line & ~held), (off, line)):
                    with self.subTest(mapper=mapper, submapper=submapper, line=line, low=low):
                        # The page's number is at $x100 and $x101 and 1s follow. The last page has $0F in it.
                        got = self.run_cmds(image(mapper, submapper), SETUP + ["w 60%s 00" % low, "r E100", "r %04X" % (0xE100 + line)])
                        self.assertEqual(got[1], {0: got[0], 1: "00"}.get(wanted, "FF"))
        self.assertEqual(self.run_cmds(image(568, 1), SETUP + ["w 6040 00", "r E10F"]), ["FF"])

    def test_what_is_at_6000(self):
        for mapper, submapper in KINDS:
            rom = image(mapper, submapper, prg_ram_shift=7)
            commands = ["w A001 80", "w 6123 45", "r 6123", "w A001 00", "r 6123", "w A001 C0", "w 6123 67", "r 6123"]
            if mapper in RAM:
                wanted = ["45", "45", "45"]
            elif mapper in USUAL_RAM:
                wanted = ["45", "--", "45"]
            else:
                wanted = ["00" if mapper in PADS else "--"] * 3
            with self.subTest(mapper=mapper, submapper=submapper):
                self.assertEqual(self.run_cmds(rom, commands), wanted)

    def test_ram_for_tiles_beside_the_rom(self):
        for mapper, submapper, ram, rom in ((480, 1, "w 6020 00", "w 6000 00"), (616, 0, "w 6004 00", "w 6000 00")):
            with self.subTest(mapper=mapper):
                commands = SETUP + ["pr 0000", "pw 0000 AB", "pr 0000", ram, "pw 0000 CD", "pw 1FFF EF", "pr 0000", "pr 1FFF",
                                    rom, "pr 0000", ram, "pr 0000"]
                got = self.run_cmds(image(mapper, submapper), commands)
                self.assertEqual(got, ["34", "34", "CD", "EF", "34", "CD"])

    def test_interrupts(self):
        rise = ["pa 0000", "clk 20", "pa 1000"]
        for mapper, submapper in KINDS:
            with self.subTest(mapper=mapper, submapper=submapper):
                start = ["w C000 02", "w C001 00", "w E001 00"]
                got = self.run_cmds(image(mapper, submapper), start + rise * 2 + ["irq"] + rise + ["irq", "w E000 00", "irq"])
                self.assertEqual(got, ["0", "1", "0"])

    def test_reset(self):
        """A reset gives the board's register what it has at power-on, and leaves the MMC3 alone."""
        for mapper, submapper, cells in lines():
            if mapper in (475, 478, 484, 629):
                continue
            with self.subTest(mapper=mapper, submapper=submapper):
                rom, writes = image(mapper, submapper), steps(cells[1:])
                chip = [w for w in writes if int(w[2:6], 16) >= 0x8000 and not (mapper == 578 and int(w[2:6], 16) & 2)]
                after = READ_PRG + READ_CHR + [self.outer(mapper, submapper)] + READ_PRG + READ_CHR
                self.assertEqual(self.run_cmds(rom, SETUP + writes + ["rst 0"] + after), self.run_cmds(rom, SETUP + chip + after))
        # 484 keeps its register, and its lock. 478 takes writes to $6000 again.
        self.assertEqual(self.run_cmds(image(484), ["w 5000 80", "rst 0", "w 5000 00", "r E100"]), ["1F"])
        self.assertEqual(self.run_cmds(image(478), ["w 6004 00", "rst 0", "r E100", "w 6008 F0", "r E100"]), ["0F", "2F"])
        # 475 and 629 show their other half, and then the first again.
        self.assertEqual(self.run_cmds(image(475), ["r 8100", "rst 0", "r E100", "rst 1", "r 8100"]), ["40", "0F", "40"])
        self.assertEqual(self.run_cmds(image(629), ["r C100", "rst 0", "r C100", "rst 0", "r C100"]), ["0E", "12", "0E"])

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
                self.assertEqual((facts["experimental"], facts["board"]), ("yes", "MMC3 with a register beside it"))


if __name__ == "__main__":
    unittest.main()
