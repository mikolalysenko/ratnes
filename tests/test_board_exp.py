"""Tests for the experimental boards that are a latch (`crates/cart/src/board/exp_latch.rt`).

Nobody has described these boards, so there is no page to work a row out from. Each line of ROWS is a
chain of register writes and what another emulator, FCEUmm, showed after each: up to 592 and for 599 and
603 its libretro core ran an image with these writes; the others (466, and 606 and up) are worked out by a
second reading of its source, and the core showed the same as ratnes for all of them but 466, on which
it crashes, in 180 images of random writes. So these rows pin that ratnes does what FCEUmm does. They say
nothing about a cartridge.
"""
import re
import subprocess
import unittest

from cart_helpers import BoardCase, info_cmd, nes2, parse_info
from harness import STATECHECK

# The banks before any write and after each one: the 16 KiB of PRG at $8000 and at $C000 and the 8 KiB of
# CHR, in hexadecimal, or -- for nothing (for CHR, the RAM), and the nametables: H and V mirroring, 0 and 1
# one screen, L all alike but the last. The image has 2 MiB of PRG and 512 KiB of CHR.
ROWS = """
459.0: 00 07 00 V | 8743=A9 74 77 00 H | 808B=CA 08 0F 0B V | 8445=0B 44 45 00 V | 85EC=4C 5E 5F 08 H |
    8201=CE 20 27 00 V | 861B=99 60 67 07 V | C46C=7F 46 47 00 V | 818F=FA 18 19 0B H | 8386=43 38 39 08 H |
    8415=2C 40 41 00 V
462.0: 00 07 00 H | 835A=AD 05 07 00 H | ABB7=65 1A 1B 00 0 | 845B=98 10 11 00 1 | B360=CE 30 31 00 1 |
    8066=3E 3C 3D 00 1 | 876D=61 32 33 00 0 | AA0B=BB 29 2F 00 V | BA24=33 09 0F 00 V | 8599=AE 0E 0F 00 V |
    B028=0C 06 07 00 H
463.0: 00 01 00 V | 5A9C=36 00 00 00 V | 5FB2=12 00 00 12 V | 8053=5C 00 00 12 V | 56AF=54 00 00 12 V |
    C85E=F0 00 00 12 V | B9C7=97 00 00 12 V | 5D18=DB 00 01 12 H | 51D8=3C 00 00 12 V | 5D6F=68 00 00 12 V |
    8E5D=06 00 00 12 V
464.0: 00 00 00 V | 83D2=75 06 07 12 V | 857F=38 0A 0B 1F H | F224=FD 64 64 04 H | ADD4=29 5A 5B 14 V |
    871B=07 0E 0E 1B V | 83F3=6B 06 07 13 H | 810F=C6 02 02 0F V | BF9D=AD 7F 7F 1D V | 841D=72 08 08 1D V |
    84B2=90 09 09 12 H
465.0: 00 00 00 V | 98B2=13 0C 0C 00 H | E1E4=C3 19 19 00 V | EC58=A8 36 36 00 V | 89BA=5F 0E 0E 00 H |
    A4F3=41 3C 3D 00 H | C572=E4 3C 3C 00 H | F895=77 04 05 00 V | 88C8=0A 12 12 00 V | 8BDF=B2 10 17 00 H |
    B4BB=17 17 17 00 H
466.0: 00 07 00 V | D24A=EB 03 07 00 V | 54A7=72 0B 0F 00 H | 5B8F=1C 6B 6F 00 H | 5324=8D 6B 6F 00 V |
    5662=FE 64 65 00 V | A0FC=A0 64 65 00 V | B9E6=CD 64 65 00 V | 57E1=CF 62 63 00 H | 50DD=1B 7A 7A 00 H |
    559B=B5 75 77 00 H
476.0: 00 00 00 V | 5CF8=8F 0F 0F 00 V | 567C=EE 1E 1F 00 V | 5CA0=ED 5A 5B 00 V | 5048=F8 70 71 00 V |
    5811=0C 18 19 00 V | 83D9=ED 18 19 00 V | 5AB4=EB 0C 0C 00 H | 579A=33 0C 0C 00 H | 507A=44 44 44 00 H |
    5C0B=55 55 55 00 H
477.0: 00 01 00 H | CE54=D1 50 51 11 H | CAAD=9B 7F 1B 1B H | E89C=23 7F 2F 2F H | 9DDF=14 7F 1F 1F H |
    9ACA=C8 7F 4F 0F H | DC4A=77 7F 7F 3F H | CFE9=1F 7F 1F 1F H | CD72=C6 7F 4F 0F H | DDAE=B0 7F 3F 3F H |
    EA64=53 7F 5F 1F H
482.0: 00 01 00 V | 9F19=80 00 00 00 V | 86F4=67 26 27 00 H | FBC1=04 04 05 00 V | EC66=DE 1E 1E 00 H |
    A2D4=8E 0E 0E 00 V | 85C7=24 00 00 00 V | 9688=0D 0C 0D 00 V | 8553=DC 00 00 00 H | 85F9=59 18 19 00 H |
    B82B=FB 00 00 00 H
485.0: 00 01 00 0 | FA89=EB 0B 0B 00 1 | 578E=DF 6B 6B 00 1 | FA4A=0C 6C 6D 00 0 | 8411=87 66 67 00 H |
    AF2D=3A 7A 7A 00 0 | 8F76=53 72 73 00 V | B366=7E 7E 7E 00 V | 5311=52 5E 5E 00 V | 834E=C5 44 45 00 1 |
    8571=F5 55 55 00 1
488.0: 00 00 00 H | 97F4=37 68 69 34 H | 8884=4D 08 09 04 H | 86EC=D4 58 59 2C H | 8728=CA 50 50 28 H |
    9D1C=62 38 39 1C H | 8038=23 71 71 38 H | 8650=6C 21 21 10 H | 9A99=43 33 33 19 H | 83CD=9E 1A 1B 0D H |
    829B=38 37 37 1B H
489.0: 00 00 00 L | 8592=16 16 16 16 L | F295=32 32 32 32 L | 82DD=62 62 63 22 V | FF6A=F5 75 75 35 1 |
    A769=B0 30 30 30 H | 97F8=AC 2C 2C 2C H | 84A1=2A 2A 2A 2A L | 8118=83 03 03 03 H | D66E=02 02 03 02 L |
    8C12=1A 1A 1A 1A L
491.0: 00 01 00 V | 851E=DE 1E 1E 1E H | D872=7B 72 73 3B H | B58F=57 0F 0F 17 V | E504=C5 04 05 05 V |
    D094=07 14 15 07 H | 8600=8B 00 01 0B V | A625=0A 24 25 0A V | 81E4=E8 64 65 28 V | EB07=53 06 07 13 V |
    CA54=B5 54 55 35 H
492.0: 00 00 00 V | 847A=1F 0E 0F 0D V | 80FB=9C 1E 1F 0D H | 9635=AC 46 47 0E H | D3AC=4A 74 75 0A V |
    C239=7E 46 47 0C H | 854F=17 29 29 03 H | F7DE=F9 7B 7B 07 V | 8770=65 6E 6F 0C V | AD11=09 22 22 04 H |
    8947=F5 28 28 03 H
494.0: 00 07 00 V | 806D=F5 1B 1F 03 V | C6FC=C9 3F 3F 0F V | 8681=CB 20 27 04 V | F5AD=CE 6B 6B 05 V |
    DE29=F8 0A 0F 01 V | 8277=07 1D 1F 0B H | 8273=FF 1C 1F 0B H | FD96=F1 64 65 0C H | C9BF=89 6F 6F 0D H |
    FB75=FC 5D 5D 0B V
564.0: 00 01 00 V | 8552=1C 38 39 00 H | DB34=8D 1A 1B 00 V | 816E=5A 34 35 00 H | 8418=0A 14 15 00 V |
    868C=B9 72 73 00 1 | C507=2A 54 55 00 0 | 8600=77 7E 7F 00 1 | 82F4=1D 7A 7B 00 1 | 800D=FC 78 79 00 1 |
    951F=8B 56 57 00 0
573.0: 00 07 00 H | 800E=E9 19 1F 00 H | 8004=AA 02 07 00 H | 800D=61 09 0F 00 H | 8006=83 13 1F 00 H |
    8005=C6 0E 0F 00 H | 8003=8B 1B 1F 00 H | 800C=8B 03 07 00 H | 8009=57 0F 0F 00 H | 800F=CE 1E 1F 00 H |
    800B=D5 15 1F 00 H
574.0: 00 01 00 V | 894D=D1 22 23 00 1 | 9D36=A3 1E 1F 00 0 | CB79=A2 34 35 00 0 | CC12=6B 0C 0D 00 V |
    D769=47 3E 3F 00 0 | D55C=74 28 29 00 1 | EA55=79 22 23 00 1 | F27B=69 32 33 00 0 | FB5C=AE 2C 2D 00 0 |
    B388=57 40 41 00 H
575.0: 00 00 00 V | 8521=DB 21 21 21 V | A16E=AD 6E 6F 2E H | C9B0=13 30 30 30 V | BCC8=D2 48 48 08 H |
    87E6=5D 66 67 26 V | 9B5E=68 5E 5F 1E H | 80D8=5F 58 58 18 H | 80FE=A9 7E 7F 3E H | 85B4=A4 34 34 34 V |
    826F=15 6E 6F 2F H
576.0: 00 01 00 V | 8008=AC 00 01 08 V | 8331=82 33 33 31 H | A719=02 71 71 19 H | B572=B4 57 57 32 V |
    824C=FD 24 25 0C H | CED6=36 6C 6D 16 H | CF7E=DE 77 77 3E H | 911C=E9 11 11 1C V | A579=8D 57 57 39 V |
    BCED=07 4E 4F 2D V
577.0: 00 00 00 H | 947D=AF 7D 7D 3E H | 995C=FE 5C 5C 2E H | 8660=62 60 60 30 H | 83F0=F6 70 70 38 H |
    81C2=62 42 42 21 H | B085=B4 05 05 02 H | 86C9=7D 49 49 24 H | C6E1=95 61 61 30 H | 86AD=D0 2D 2D 16 H |
    80C7=6A 47 47 23 H
579.0: 00 00 00 V | C589=B2 02 03 00 V | D44C=C3 13 13 00 V | C99E=2A 07 07 00 H | 81EE=5B 1B 1B 00 H |
    E7FF=D4 1F 1F 00 H | D4DA=31 1E 1F 00 H | A770=58 1C 1F 00 H | CE54=8B 1D 1F 00 H | A13A=CE 1E 1F 00 H |
    C60E=FB 1B 1F 00 H
580.0: 00 00 00 V | 8739=01 72 73 26 V | 866B=6F 66 67 0E H | A0E1=97 0E 0F 1C V | F5F3=9D 5E 5F 3C H |
    86F2=E7 6F 6F 1E H | CB57=F6 34 35 29 H | 811F=D8 10 11 23 H | 8B1A=41 31 31 22 H | C6C8=57 6C 6C 18 V |
    8304=A8 30 30 21 V
581.0: 00 07 00 V | AD57=F7 17 17 00 V | 913D=5A 1C 1D 00 V | A28F=C9 0F 0F 00 H | C12D=EC 0C 0D 00 H |
    8377=34 16 17 00 H | BEB2=73 12 13 00 H | F4CB=82 2B 2F 00 H | C455=FC 35 37 00 H | 902D=E8 2C 2D 00 H |
    C452=E5 32 37 00 V
582.0: 7F 7F 00 H | B086=FA 57 7F 00 H | E149=50 57 07 00 H | FF90=11 57 0F 00 H | A2F0=01 0F 0F 00 H |
    9923=DD 0D 0F 00 H | D5DA=C5 0D 0D 00 H | BF69=86 35 0D 00 H | 817A=D7 37 0D 00 H | E52A=D5 37 2D 00 H |
    E8CD=AE 37 75 00 H
583.0: 00 07 00 V | 8218=AE 06 07 00 V | 8637=E7 07 07 00 V | 80DD=22 5A 5B 00 H | E374=28 58 5B 00 H |
    8157=78 58 5B 00 H | B264=41 59 5B 00 H | B5EA=09 59 5B 00 H | A1FA=CF 5B 5B 00 H | 838B=61 59 5B 00 H |
    8389=FD 59 5B 00 H
584.0: 00 00 00 H | 5198=62 62 63 00 H | 41EC=C2 42 42 00 H | 717B=43 42 42 03 H | 4150=51 51 51 03 H |
    613A=78 51 51 38 V | 7169=49 51 51 09 H | 419D=C5 45 45 09 H | 41C9=10 10 10 09 H | 7171=DB 10 10 1B H |
    5111=B1 30 31 1B H
585.0: 00 00 00 H | 8303=E0 00 01 01 H | FFCE=D2 67 67 27 H | 8433=EF 18 19 19 V | 818A=5D 45 45 05 H |
    9591=1B 48 49 08 V | E2EB=D6 74 75 35 H | 8F41=CC 20 21 20 H | D178=E1 3C 3C 3C V | A377=44 3A 3B 3B V |
    874B=3E 24 25 25 H
586.0: 00 01 00 H | 878B=BE 0B 0B 0B V | D587=01 06 07 07 H | 8054=7F 54 55 14 H | 80C5=AB 44 45 05 H |
    8685=AB 04 05 05 H | 8416=24 16 17 16 H | 916C=53 6C 6C 2C V | A95D=71 5D 5D 1D V | EFE3=65 62 63 23 H |
    EC7F=D5 7F 7F 3F V
589.0: 10 10 00 V | BA49=BB 10 10 00 V | AF3B=32 0A 0F 00 H | 9A99=2E 0E 0F 00 H | 92A9=31 01 07 00 H |
    8357=56 06 07 00 H | D1E1=AC 04 07 00 H | DE92=B7 11 11 00 V | 9B35=CC 11 11 00 V | A958=E2 14 14 00 V |
    86D6=8D 14 14 00 V
590.0: 00 00 00 H | 87CD=CC 4C 4D 0C H | A6D9=F8 78 79 38 H | 9874=5C 5C 5D 1C H | 8333=3B 3A 3B 3B H |
    9346=C2 42 42 02 H | 823C=18 18 19 18 H | 87BC=13 13 13 13 H | 81DF=97 17 17 17 H | D2B7=1E 1E 1F 1E H |
    A9F9=75 75 75 35 H
591.0: 00 00 00 H | 8717=41 0B 0B 17 H | 848A=63 45 45 0A V | 841F=AE 0E 0F 1F V | 828C=1C 46 47 0C V |
    F8BD=53 5E 5F 3D V | 8D4B=86 25 25 0B V | 8105=FC 02 02 05 H | AD8D=C1 46 47 0D V | BCA8=A2 54 54 28 V |
    ACC3=85 61 61 03 H
592.0: 00 00 00 V | A95C=21 21 21 21 V | 852C=70 70 70 30 V | DA3C=92 12 12 12 V | E699=F6 76 76 36 V |
    D2A1=10 10 10 10 V | B38B=D5 55 55 15 V | 85F8=5B 5B 5B 1B H | B824=8B 0B 0B 0B H | 8001=11 11 11 11 V |
    80E9=54 54 54 14 V
592.1: 00 01 00 V | A95C=21 42 43 21 V | 852C=70 60 61 30 V | DA3C=92 24 25 12 V | E699=F6 6C 6D 36 V |
    D2A1=10 20 21 10 V | B38B=D5 2A 2B 15 V | 85F8=5B 36 37 1B H | B824=8B 16 17 0B H | 8001=11 22 23 11 V |
    80E9=54 28 29 14 V
599.0: 00 00 -- V | 9D09=F2 22 20 36 V | ADFD=BE 26 27 36 V | 9E69=91 22 20 39 V | 8008=22 02 00 -- V |
    A315=E5 05 00 -- V | FC8E=AD 23 23 31 H | CF39=E7 23 23 33 H | B955=09 23 23 31 H | E5FF=5C 23 23 30 H |
    D3E2=DF 23 23 33 H
603.0: 00 00 00 H | F205=04 01 01 05 H | 874D=1F 53 53 0D H | 868B=5E 22 22 0B H | 83F7=5A 7D 7D 37 H |
    8030=03 0C 0C 30 H | 82E0=95 38 38 20 H | CB57=11 55 55 17 H | B8EE=87 3B 3B 2E H | 8792=70 64 64 12 H |
    8466=A0 19 19 26 H
606.0: 00 07 00 V | 85B7=45 05 07 00 V | 82A2=C6 06 07 00 V | 6BF2=AC 14 15 00 0 | 6CA3=24 16 17 00 V |
    AC75=AD 15 17 00 V | 6DE1=E9 1A 1B 00 0 | 6838=AE 12 13 00 0 | C433=F9 12 13 00 1 | 784E=8F 02 03 00 1 |
    7CED=61 19 1F 00 H
607.0: 00 01 00 V | C868=F0 00 01 00 V | 6DC2=86 -- -- 00 V | 6D72=11 08 0F 00 V | 6D60=73 18 1F 00 H |
    99B0=71 19 1F 00 H | 8654=13 1B 1F 00 H | 6B15=A1 02 03 00 H | 6973=62 02 03 00 H | 8541=DC 04 05 00 H |
    686D=12 14 17 00 V
608.0: 00 07 00 H | 81AC=98 60 67 00 V | 8708=E7 47 47 00 H | 80A2=35 45 47 00 H | 880B=5D 5D 5F 00 H |
    85E8=EB 43 47 00 H | 81AE=F0 70 77 00 V | E139=E4 74 77 00 V | B63E=FB 73 77 00 V | B135=B7 77 77 00 V |
    8757=3D 75 77 00 V
610.0: 00 01 00 V | 96DD=AE 00 01 02 V | 87D9=65 00 01 01 V | 5F9E=CD 1A 1B 35 H | 8177=8F 1A 1B 37 H |
    BA14=44 1A 1B 34 H | 5A69=F6 6C 6C 18 V | 5F47=6F 5E 5F 3C H | 501D=23 46 47 0C V | 52B2=37 6E 6E 1C V |
    52FD=EE 5C 5D 38 H
611.0: 00 00 00 H | ED95=2E 65 65 01 H | 9621=50 08 08 01 H | 8654=95 15 15 00 H | B7AC=DC 6A 6B 04 H |
    839E=C2 66 67 06 H | F917=ED 45 45 03 H | 8784=E1 61 61 00 H | 8468=78 1A 1A 04 H | 8029=E2 0A 0A 05 H |
    BB15=66 45 45 01 H
612.0: 00 07 00 H | 8380=EA 02 07 00 H | AD19=CF 07 07 00 H | AAEA=DE 06 07 00 H | 8259=3C 04 07 00 H |
    C10B=D9 01 07 00 H | BC40=75 05 07 00 H | F363=B2 02 07 00 H | 8038=1B 03 07 00 H | 83F2=C9 01 07 00 H |
    81E6=99 01 07 00 H
619.0: 00 01 00 V | 8790=5C 1E 1F 10 V | 823B=39 08 09 3B V | 86CE=19 1A 1B 0E V | D5CD=B6 57 57 0D V |
    EE02=46 38 39 02 H | 9E9A=51 7A 7A 1A V | 82D6=F6 0A 0B 16 V | F5E7=40 57 57 27 H | F79D=9F 5E 5E 1D H |
    8195=39 06 07 15 V
622.0: 00 00 00 V | 8446=C0 06 06 06 V | A8C3=99 03 03 03 V | 844A=86 02 02 02 H | BA6B=7E 0B 0B 0B H |
    C47F=BF 0E 0F 0F H | 864F=42 07 07 07 H | 8658=1E 00 01 00 H | D997=2B 06 07 07 V | F868=EA 08 08 08 H |
    B3C4=84 04 04 04 V
623.0: 00 01 00 H | D916=28 28 29 00 H | BD90=1E 1E 1F 00 H | 86F0=08 08 09 00 H | 5315=0D 08 0F 00 H |
    9B0B=9B 0B 0F 00 H | 8077=99 09 0F 00 H | B1B1=48 08 0F 00 H | 85EF=F4 04 07 00 H | 57CC=F7 74 75 00 H |
    A918=11 10 11 00 H
624.0: 00 01 00 H | 83E5=6D 72 72 32 H | D795=9E 4A 4A 0A V | E2DB=F3 6D 6D 2D V | BB5F=CD 2F 2F 2F V |
    CAFC=11 7E 7F 3E V | 83BF=09 5F 5F 1F V | DD24=DC 12 13 12 H | AA5C=6D 2E 2F 2E V | F66E=36 36 37 37 H |
    D358=BD 2C 2D 2C V
625.0: 00 01 00 H | 8CC5=9B 5A 5B 00 H | CE07=B9 59 59 00 H | D864=4D 0C 0D 00 V | C623=9B 5A 5B 00 H |
    A623=56 36 37 00 V | 9C5A=99 79 7F 00 H | 970F=96 7E 7F 00 H | E524=1D 7D 7F 00 H | E406=B3 7B 7F 00 H |
    8A0A=C4 7C 7F 00 H
626.0: 00 00 00 V | BBFE=54 7C 7D 00 H | AB16=A8 2C 2D 00 V | 813E=9B 7D 7D 00 V | 977C=D7 78 79 00 V |
    8558=D3 31 31 00 V | E931=05 63 63 00 V | E2E7=19 4E 4F 00 H | 801A=57 34 34 00 V | DECF=7C 1E 1F 00 H |
    F5E2=8E 45 45 00 H
627.0: 00 00 00 V | 8206=73 01 01 02 V | 81C2=D7 70 71 02 H | 871D=63 47 47 0D V | AA74=51 1C 1D 18 V |
    9272=35 1C 1D 1A V | F67A=8C 1E 1F 1E V | B69C=84 27 27 0C H | E439=83 0E 0E 1D V | CA50=1A 14 15 08 V |
    A5E2=86 78 79 12 H
628.0: 00 07 00 V | 81D0=EF 74 77 06 V | 870A=F3 42 43 04 H | AF97=DD 65 65 04 H | 85B7=99 6D 6F 05 H |
    8307=E9 41 41 04 H | 8615=89 05 05 00 V | 80B8=12 2E 2F 01 V | BD4A=AF 52 57 06 H | BB19=AD 46 46 04 V |
    8718=5C 46 47 04 V
632.0: 00 07 00 H | CA30=45 05 07 00 H | CE25=FE 06 07 00 H | CD84=E9 01 07 00 H | 9E0D=27 07 07 00 H |
    CAF0=D6 7E 7F 00 H | DDDB=B8 78 7F 00 H | A899=39 79 7F 00 H | FAE7=6D 7D 7F 00 H | DC82=7E 7E 7F 00 H |
    FC5B=CB 7B 7F 00 H
633.0: 00 07 00 V | 8DCF=06 06 07 00 V | 85D5=5A 2A 2F 00 V | 9522=35 1D 1F 00 H | 873C=32 1A 1B 00 H |
    81B3=CA 62 67 00 V | 8665=B5 5D 5F 00 H | 8055=37 1F 1F 00 H | D653=C4 64 67 00 V | C2BF=DF 6F 6F 00 V |
    8281=5F 2F 2F 00 V
634.0: 10 11 00 V | 803A=E1 1C 1D 21 H | 825D=C2 18 19 02 V | 8637=92 12 13 12 V | 80F1=B1 16 17 31 H |
    87AC=61 06 06 21 H | F108=16 01 01 16 V | D887=6C 06 06 2C V | FEB7=EF 1C 1D 2F H | 857E=A8 14 15 28 V |
    8799=BC 16 17 3C V
639.0: 00 01 00 V | E7EA=F2 56 57 2A V | 807B=74 56 57 28 V | 81CE=49 50 51 29 V | C734=0F 50 51 2B V |
    809F=E3 54 55 2B V | 80A0=5D 52 53 29 V | 8252=33 56 57 2B V | E475=C4 50 51 28 V | 868A=94 52 53 28 V |
    D7A5=F5 56 57 29 V
"""
KINDS = [tuple(map(int, line.split(":")[0].split("."))) for line in ROWS.strip().split("\n") if line[0] != " "]
NAMETABLES = {"2 2 4 4": "H", "3 4 3 4": "V", "3 3 3 4": "L"}
# The boards that leave the nametables as the header has them.
WIRED = {477, 488, 573, 577, 582, 590, 603, 611, 612, 623, 632}
READ_BANKS = ["r 8100", "r A100", "r C100", "r E100", "pr 0100", "pr 1100"]


def pages(count, size):
    """`count` pages of 1s, each with its number at $100."""
    out = bytearray(b"\xFF") * (count * size)
    for page in range(count):
        out[page * size + 0x100] = page & 0xFF
    return bytes(out)


def image(mapper, submapper=0, prg=256, chr_banks=128, **more):
    if mapper == 599:
        more.setdefault("chr_ram_shift", 7)
    return nes2(pages(prg, 8192), pages(chr_banks, 4096), mapper=mapper, submapper=submapper, **more)


def write(step):
    return "w %s %s" % tuple(step.split("="))


class ExpLatchTests(BoardCase):
    def cells(self, line):
        head, rest = line.split(":")
        mapper, submapper = map(int, head.split("."))
        return mapper, submapper, [cell.split() for cell in rest.split("|")]

    def test_banks(self):
        for line in re.sub(r"\n +", " ", ROWS.strip()).split("\n"):
            mapper, submapper, cells = self.cells(line)
            commands = []
            for n, cell in enumerate(cells):
                commands += [write(cell[0])] if "=" in cell[0] else []
                commands += ["pw %04X %02X" % (0x2000 + 0x400 * i, 8 * n + i + 1) for i in range(4)]
                commands += READ_BANKS + ["pr 2000", "pr 2400", "pr 2800", "pr 2C00", "ci 0"]
            got = self.run_cmds(image(mapper, submapper), commands)
            self.assertEqual(len(got), 11 * len(cells))
            for n, cell in enumerate(cells):
                with self.subTest(mapper=mapper, submapper=submapper, step=n, write=cell[0]):
                    seen, (low, high, chr_bank, tables) = got[11 * n : 11 * n + 11], cell[-4:]
                    # 482's switches answer in place of the ROM.
                    pads = mapper == 482 and n and int(cell[0][:4], 16) & 3 == 3
                    wanted = []
                    for bank in (low, high):
                        half = 0 if pads else 1
                        wanted += ["--"] * 2 if bank == "--" else ["%02X" % (2 * int(bank, 16) + i * half) for i in (0, 1)]
                    if chr_bank == "--":
                        wanted += ["00", "00"]
                    else:
                        wanted += ["%02X" % (2 * int(chr_bank, 16) + i) for i in (0, 1)]
                    self.assertEqual(seen[:6], wanted)
                    values = [int(value, 16) - 8 * n for value in seen[6:10]]
                    one = "0" if int(seen[10], 16) - 8 * n == 4 else "1"
                    self.assertEqual("one" if values == [4] * 4 else NAMETABLES[" ".join(map(str, values))],
                                     "one" if tables in "01" else tables)
                    if tables in "01":
                        self.assertEqual(one, tables)

    def test_nametables_as_the_header_has_them(self):
        fill = ["pw %04X %02X" % (0x2000 + 0x400 * i, i) for i in range(4)] + ["pr 2000", "pr 2400", "pr 2800", "pr 2C00"]
        for mapper in sorted(WIRED):
            for mirroring, wanted in ((0, "01 01 03 03"), (1, "02 03 02 03")):
                with self.subTest(mapper=mapper, mirroring=mirroring):
                    self.assertEqual(self.run_cmds(image(mapper, mirroring=mirroring), fill), wanted.split())

    def test_chr_ram_can_be_protected(self):
        def ram(mapper, lock):
            rom = nes2(pages(16, 8192), b"", mapper=mapper, chr_ram_shift=7)
            return self.run_cmds(rom, ["pw 0123 45", lock, "pw 0123 67", "pr 0123", "w 8000 00", "pw 1FFF 89", "pr 1FFF"])

        self.assertEqual(ram(579, "w 8080 00"), ["45", "89"])
        self.assertEqual(ram(579, "w 8040 00"), ["67", "89"])
        self.assertEqual(ram(581, "w 8020 00"), ["45", "89"])
        self.assertEqual(ram(581, "w 8040 00"), ["67", "89"])

    def test_599_has_ram_and_rom_for_tiles(self):
        got = self.run_cmds(image(599), ["pw 0100 AB", "pr 0100", "w 8400 01", "pr 0100", "pw 0100 CD", "w 8000 00", "pr 0100"])
        # A6 to A15 are lines of the tiles' bank too: 8 KiB bank $11 of this image, or 4 KiB bank $22.
        self.assertEqual(got, ["AB", "22", "AB"])

    def test_599_with_a_smaller_first_chip(self):
        # 256 and 128 KiB: the second chip is at bank 16, and at bank 32 in the larger image.
        small = image(599, prg=48)
        self.assertEqual(self.run_cmds(small, ["w 803C 00"] + READ_BANKS[:4]), ["1E", "1F", "00", "01"])
        self.assertEqual(self.run_cmds(small, ["w 8408 00"] + READ_BANKS[:4]), ["24", "25", "20", "21"])
        self.assertEqual(self.run_cmds(image(599, prg=80), ["w 8408 00"] + READ_BANKS[:4]), ["44", "45", "40", "41"])

    def test_pads_take_the_place_of_address_lines(self):
        # The page's number is at $x100, and 1s are in the 15 bytes that follow.
        self.assertEqual(self.run_cmds(image(488), ["w 8002 00", "r 810F", "w 8102 00", "r 810F", "r 8110"]), ["FF", "08", "FF"])
        self.assertEqual(self.run_cmds(image(624), ["w 8004 00", "r 810F", "w 8024 00", "r 810F", "r 8110"]), ["FF", "24", "FF"])

    def test_chips_that_are_not_there(self):
        self.assertEqual(self.run_cmds(image(573, prg=16), ["w 8010 00", "r 8100"]), ["00"])
        self.assertEqual(self.run_cmds(image(573, prg=32), ["w 8010 00", "r 8100"]), ["--"])
        self.assertEqual(self.run_cmds(image(466, prg=128), ["w 5801 00", "r 8100"]), ["40"])
        self.assertEqual(self.run_cmds(image(466, prg=64), ["w 5801 00", "r 8100"]), ["--"])
        self.assertEqual(self.run_cmds(image(466, prg=64), ["w 5802 00", "r 8100"]), ["00"])
        for value, wanted in (("04", "--"), ("08", "--"), ("10", "00")):
            self.assertEqual(self.run_cmds(image(607), ["w 6000 12", "w 7FFF " + value, "r 8100"]), [wanted])

    def test_the_rom_takes_part_in_a_write(self):
        # At $8100 the ROM has the number of its page there, 0, and at $E100 that of the last one.
        for mapper in (573, 632):
            with self.subTest(mapper=mapper):
                self.assertEqual(self.run_cmds(image(mapper), ["w 8000 05", "r 8100"]), ["0A"])
                self.assertEqual(self.run_cmds(image(mapper), ["w 8100 05", "r 8100"]), ["00"])
                self.assertEqual(self.run_cmds(image(mapper), ["w E100 F5", "r 8100"]), ["0A"])
                self.assertEqual(self.run_cmds(image(mapper), ["w E100 F0", "r 8100"]), ["00"])
        # 477: while its D3 is 0 a 0 of either wins, and after that the ROM's lower half does.
        self.assertEqual(self.run_cmds(image(477), ["w 8100 FE", "r C100"]), ["02"])
        self.assertEqual(self.run_cmds(image(477), ["w 8000 08", "r C100", "w 8000 00", "r C100"]), ["10", "1E"])

    def test_ram_where_the_header_has_some(self):
        for mapper, submapper in KINDS:
            with self.subTest(mapper=mapper, submapper=submapper):
                got = self.run_cmds(image(mapper, submapper, prg_ram_shift=7), ["w 6123 45", "r 6123"])
                self.assertEqual(got, ["--" if mapper in (584, 606, 607) else "45"])
                self.assertEqual(self.run_cmds(image(mapper, submapper), ["w 6123 45", "r 6123"]), ["--"])
        # 2 KiB show four times.
        self.assertEqual(self.run_cmds(image(627, prg_ram_shift=5), ["w 6123 45", "r 6923", "r 7923"]), ["45", "45"])

    def test_reset(self):
        """A reset gives each board what it has at power-on, but 462 and 612."""
        for line in re.sub(r"\n +", " ", ROWS.strip()).split("\n"):
            mapper, submapper, cells = self.cells(line)
            if mapper in (462, 612):
                continue
            with self.subTest(mapper=mapper, submapper=submapper):
                rom = image(mapper, submapper)
                for steps in (cells[1:2], cells[1:5], cells[1:]):
                    writes = [write(cell[0]) for cell in steps]
                    # Then a write that a lock would keep out.
                    after = READ_BANKS + ["w 8011 01", "w 5011 01"] + READ_BANKS
                    self.assertEqual(self.run_cmds(rom, writes + ["rst 0"] + after), self.run_cmds(rom, after))
        # 462 keeps the game's bank and shows the first outer one.
        self.assertEqual(self.run_cmds(image(462), ["w A000 20", "w 8000 03", "r 8100", "rst 0", "r 8100"]), ["16", "06"])
        # 612 shows the next 128 KiB.
        self.assertEqual(self.run_cmds(image(612), ["w 8000 03", "r 8100", "rst 0", "r 8100", "r E100", "rst 1", "r 8100"]),
                         ["06", "10", "1F", "20"])

    def test_states(self):
        """Every kind goes through a savestate and back."""
        for mapper, submapper in KINDS:
            with self.subTest(mapper=mapper, submapper=submapper):
                path = self.rom(image(mapper, submapper))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_info_says_that_they_are_experimental(self):
        def said(mapper, submapper=0):
            done = info_cmd(self.rom(nes2(bytes(32768), bytes(8192), mapper=mapper, submapper=submapper)))
            facts = dict(parse_info(done.stdout))
            return facts["experimental"], facts["board"] != "unknown"

        for mapper, submapper in KINDS + [(m, 0) for m in (53, 127, 170, 175, 204, 238, 258, 259, 377, 419, 420, 421, 428, 500, 501, 502, 636)]:
            with self.subTest(mapper=mapper):
                self.assertEqual(said(mapper, submapper), ("yes", True))
        for mapper in (0, 1, 4, 5, 20, 99, 268, 355, 458, 460, 461):
            with self.subTest(mapper=mapper):
                self.assertEqual(said(mapper), ("no", True))
        self.assertEqual(said(98), ("no", False))


if __name__ == "__main__":
    unittest.main()
