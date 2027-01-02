"""Tests for the corpus movie converter (tools/compare/corpus/movies.py)."""
import base64
import hashlib
import io
import json
import os
import sys
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORPUS_DIR = os.path.join(ROOT, "tools", "compare", "corpus")
if CORPUS_DIR not in sys.path:
    sys.path.insert(0, CORPUS_DIR)

import build_manifests  # noqa: E402
import movies  # noqa: E402


def make_fm2(extra_headers=None, frames=None, rom_bytes=b"test rom body"):
    md5_b64 = base64.b64encode(hashlib.md5(rom_bytes).digest()).decode("ascii")
    lines = [
        "version 3",
        "emuVersion 22020",
        "rerecordCount 12",
        "palFlag 0",
        "romFilename Example (U).nes",
        f"romChecksum base64:{md5_b64}",
        "guid 452DE2C3-EF43-2FA9-77AC-0677FC51543B",
        "fourscore 0",
        "port0 1",
        "port1 0",
        "port2 0",
        "FDS 0",
    ]
    if extra_headers:
        lines.extend(extra_headers)
    if frames is None:
        frames = [
            "|0|........||| ",
            "|0|R......A|||",
            "|1|.L..T...|||",
            "|0|RLDUTSBA|||",
        ]
    lines.extend(frames)
    return ("\n".join(lines) + "\n").encode("utf-8")


def make_bk2(
    headers=None,
    logkey="LogKey:#Reset|Power|#P1 Up|P1 Down|P1 Left|P1 Right|P1 Start|P1 Select|P1 B|P1 A|",
    frames=None,
    sync_settings=None,
    extra_files=None,
):
    buf = io.BytesIO()
    hdr = {
        "MovieVersion": "BizHawk v2.9.1",
        "Platform": "NES",
        "Core": "NesHawk",
        "GameName": "Example (USA)",
        "SHA1": "0123456789abcdef0123456789abcdef01234567",
    }
    if headers:
        hdr.update(headers)
    if frames is None:
        frames = [
            "|..|........|",
            "|..|...R...A|",
            "|r.|U...T...|",
            "|..|UDLRTSBA|",
        ]
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("Header.txt", "\n".join(f"{k} {v}" for k, v in hdr.items()) + "\n")
        zf.writestr("Input Log.txt", "[Input]\n" + logkey + "\n" + "\n".join(frames) + "\n[/Input]\n")
        if sync_settings is not None:
            zf.writestr("SyncSettings.json", json.dumps(sync_settings))
        if extra_files:
            for name, content in extra_files.items():
                zf.writestr(name, content)
    return buf.getvalue()


class TestFM2Converter(unittest.TestCase):
    def test_basic_fm2_drops_first_frame_and_formats_pad(self):
        raw = make_fm2()
        res = movies.convert_fm2(raw, source="tasvideos:1")
        self.assertEqual(res.format, "fm2")
        self.assertEqual(res.region, "ntsc")
        self.assertEqual(res.raw_frame_count, 4)
        self.assertEqual(res.dropped_leading_frames, 1)
        self.assertEqual(res.rom_md5, hashlib.md5(b"test rom body").hexdigest())
        self.assertEqual(res.pad_lines, ["R......A", ".L..T... reset", "RLDUTSBA"])
        self.assertEqual(res.soft_reset_frames, [1])
        self.assertIn("soft_reset", res.issues)
        self.assertTrue(res.convertible_cleanly)

        pad = movies.format_pad(res, rom_sha1_file="deadbeef")
        self.assertIn("# rom_sha1_file: deadbeef", pad)
        self.assertIn("# source: tasvideos:1", pad)
        self.assertIn("# region: ntsc", pad)
        self.assertIn("# frames: 3", pad)
        self.assertIn("# dropped_leading_frames: 1", pad)
        self.assertTrue(pad.endswith("RLDUTSBA\n"))

    def test_fm2_two_player_and_non_canonical_letters(self):
        raw = make_fm2(
            extra_headers=["port1 1"],
            frames=[
                "|0|........|........||",
                "|0|x......z|..y...q.||",
            ],
        )
        res = movies.convert_fm2(raw)
        self.assertTrue(res.has_p2)
        self.assertEqual(res.pad_lines, ["R......A|..D...B."])

    def test_fm2_binary_input_log(self):
        header = (
            "version 3\nemuVersion 22020\nromFilename Bin.nes\n"
            "fourscore 0\nport0 1\nport1 1\nport2 0\nbinary 1\n|"
        ).encode("utf-8")
        # Frame 0 (dropped): 0, 0, 0
        # Frame 1: cmd=1 (soft reset), p1=R(128)|A(1)=129, p2=T(8)|B(2)=10
        body = bytes([0, 0, 0, 1, 129, 10])
        res = movies.convert_fm2(header + body)
        self.assertEqual(res.pad_lines, ["R......A|....T.B. reset"])
        self.assertEqual(res.soft_reset_frames, [0])

    def test_fm2_reports_unrepresentable_features(self):
        # Savestate + PAL + FDS + Zapper + fourscore + power cycle
        cases = [
            (["savestate 0x0102"], ["|0|........|||"], "starts_from_savestate"),
            (["palFlag 1"], ["|0|........|||"], "pal"),
            (["FDS 1"], ["|0|........|||"], "fds"),
            (["port0 2"], ["|0|010 020 1 0 0|||"], "zapper"),
            (["fourscore 1"], ["|0|........|........|........|........||"], "four_players"),
            ([], ["|0|........|||", "|2|........|||"], "power_cycle"),
            ([], ["|0|........|||", "|4|........|||"], "fds"),
            ([], ["|0|........|||", "|16|........|||"], "vs_system"),
        ]
        for extra, frames, expected_issue in cases:
            with self.subTest(issue=expected_issue):
                res = movies.convert_fm2(make_fm2(extra_headers=extra, frames=frames))
                self.assertIn(expected_issue, res.issues)
                self.assertFalse(res.convertible_cleanly)

    def test_fm2_respects_length_header(self):
        raw = make_fm2(
            extra_headers=["length 2"],
            frames=[
                "|0|........|||",
                "|0|R.......|||",
                "|0|.......A|||",
                "|0|..D.....|||",
            ],
        )
        res = movies.convert_fm2(raw)
        self.assertEqual(res.raw_frame_count, 2)
        self.assertEqual(res.pad_lines, ["R......."])


class TestBK2Converter(unittest.TestCase):
    def test_basic_bk2_maps_logkey_to_rldutsba(self):
        raw = make_bk2()
        res = movies.convert_bk2(raw, source="tasvideos:2")
        self.assertEqual(res.format, "bk2")
        self.assertEqual(res.rom_sha1, "0123456789abcdef0123456789abcdef01234567")
        self.assertEqual(res.raw_frame_count, 4)
        self.assertEqual(res.dropped_leading_frames, 0)
        self.assertEqual(
            res.pad_lines,
            ["........", "R......A", "...UT... reset", "RLDUTSBA"],
        )
        self.assertEqual(res.soft_reset_frames, [2])
        self.assertTrue(res.convertible_cleanly)

    def test_bk2_two_player_and_power_cycle(self):
        logkey = (
            "LogKey:#Reset|Power|"
            "#P1 Up|P1 Down|P1 Left|P1 Right|P1 Start|P1 Select|P1 B|P1 A|"
            "#P2 Up|P2 Down|P2 Left|P2 Right|P2 Start|P2 Select|P2 B|P2 A|"
        )
        frames = [
            "|..|........|........|",
            "|.P|.......A|..L...B.|",
        ]
        res = movies.convert_bk2(make_bk2(logkey=logkey, frames=frames))
        self.assertTrue(res.has_p2)
        self.assertEqual(res.pad_lines, ["........|........", ".......A|.L....B."])
        self.assertIn("power_cycle", res.issues)
        self.assertEqual(res.power_cycle_frames, [1])
        self.assertFalse(res.convertible_cleanly)

    def test_bk2_corestate_detected_even_when_header_false(self):
        raw = make_bk2(
            headers={"StartsFromSavestate": "false"},
            extra_files={"CoreState": b"\x00\x01\x02"},
        )
        res = movies.convert_bk2(raw)
        self.assertIn("starts_from_savestate", res.issues)
        self.assertFalse(res.convertible_cleanly)

    def test_bk2_saveram_fds_pal_zapper_fourscore(self):
        # SaveRam
        r1 = movies.convert_bk2(make_bk2(extra_files={"SaveRam": b"\x00"}))
        self.assertIn("starts_from_saveram", r1.issues)
        self.assertFalse(r1.convertible_cleanly)
        # FDS
        r2 = movies.convert_bk2(make_bk2(headers={"Platform": "FDS"}))
        self.assertIn("fds", r2.issues)
        self.assertFalse(r2.convertible_cleanly)
        # PAL via SyncSettings
        r3 = movies.convert_bk2(make_bk2(sync_settings={"RegionOverride": "PAL"}))
        self.assertEqual(r3.region, "pal")
        self.assertIn("pal", r3.issues)
        self.assertFalse(r3.convertible_cleanly)
        # Zapper in LogKey
        r4 = movies.convert_bk2(
            make_bk2(
                logkey="LogKey:#Reset|Power|#P1 Zapper X|P1 Zapper Y|P1 Fire|",
                frames=["|..|  100,   50,1|"],
            )
        )
        self.assertIn("zapper", r4.issues)
        self.assertIn("analog_input", r4.issues)
        self.assertFalse(r4.convertible_cleanly)
        # Four players
        r5 = movies.convert_bk2(
            make_bk2(
                logkey="LogKey:#Reset|Power|#P1 A|#P2 A|#P3 A|#P4 A|",
                frames=["|..|.|.|.|.|"],
            )
        )
        self.assertIn("four_players", r5.issues)
        self.assertFalse(r5.convertible_cleanly)

    def test_bk2_subneshawk_reset_cycle_and_empty_sync_settings(self):
        logkey = (
            "LogKey:#Reset Cycle|Power|Reset|"
            "#P1 Up|P1 Down|P1 Left|P1 Right|P1 Start|P1 Select|P1 B|P1 A|"
            "#P2 Up|P2 Down|P2 Left|P2 Right|P2 Start|P2 Select|P2 B|P2 A|"
        )
        frames = [
            "|    0,..|........|........|",
            "|    0,..|........|.......A|",
            "|  123,.r|...R....|........|",
        ]
        raw = make_bk2(
            headers={"Core": "SubNESHawk"},
            logkey=logkey,
            frames=frames,
            extra_files={"SyncSettings.json": b"   "},
        )
        res = movies.convert_bk2(raw)
        self.assertEqual(
            res.pad_lines,
            ["........|........", "........|.......A", "R.......|........ reset"],
        )
        self.assertIn("subframe_input", res.issues)
        self.assertNotIn("power_cycle", res.issues)
        self.assertNotIn("analog_input", res.issues)
        self.assertNotIn("unparseable_sync_settings", res.issues)
        self.assertEqual(res.soft_reset_frames, [2])
        self.assertFalse(res.convertible_cleanly)

    def test_bk2_hash_type_detection(self):
        r_md5 = movies.convert_bk2(make_bk2(headers={"SHA1": "0123456789abcdef0123456789abcdef"}))
        self.assertEqual(r_md5.rom_md5, "0123456789abcdef0123456789abcdef")
        self.assertIsNone(r_md5.rom_sha1)
        r_crc = movies.convert_bk2(make_bk2(headers={"SHA1": "deadbeef"}))
        self.assertEqual(r_crc.rom_crc32, "deadbeef")


class TestZipAndLegacy(unittest.TestCase):
    def test_zip_wrapping_fm2(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("run.fm2", make_fm2())
        res = movies.convert_bytes(buf.getvalue(), "archive.zip")
        self.assertEqual(res.format, "fm2")
        self.assertEqual(len(res.pad_lines), 3)

    def test_legacy_formats_skipped(self):
        for ext in (".fcm", ".fmv", ".vmv", ".bkm"):
            with self.subTest(ext=ext):
                with self.assertRaises(movies.UnsupportedFormatError):
                    movies.convert_bytes(b"legacy", "old" + ext)


class TestBuildManifestsMatching(unittest.TestCase):
    def test_supported_mappers_includes_every_board(self):
        # The list is shared with the sweeps (tools/compare/common.py); test_compare.py
        # checks it against `build_board` in crates/cart/src/lib.rt.
        self.assertEqual(
            build_manifests.SUPPORTED_MAPPERS,
            {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23,
             24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44,
             45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63, 64, 65,
             66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85, 86,
             87, 88, 89, 90, 91, 92, 93, 94, 95, 96, 97, 99, 100, 101, 102, 103, 104, 105, 106,
             107, 108, 109, 110, 111, 112, 113, 114, 115, 116, 117, 118, 119, 120, 121, 122, 123,
             125, 126, 127, 128, 129, 130, 131, 132, 133, 134, 135, 136, 137, 138, 139, 140, 141, 142,
             143, 144, 145, 146, 147, 148, 149, 150, 151, 152, 153, 154, 155, 156, 157, 158, 159,
             160, 161, 162, 163, 164, 165, 166, 167, 168, 170, 171, 172, 173, 174, 175, 176, 177,
             178, 179, 180, 181, 182, 183, 184, 185, 186, 187, 188, 189, 190, 191, 192, 193, 194,
             195, 196, 197, 198, 199, 200, 201, 202, 203, 204, 205, 206, 207, 208, 209, 210, 211,
             212, 213, 214, 215, 216, 217, 218, 219, 221, 222, 223, 224, 225, 226, 227, 228, 229,
             230, 231, 232, 233, 234, 235, 236, 237, 238, 239, 240, 241, 242, 243, 244, 245, 246,
             248, 249, 250, 251, 252, 253, 254, 255, 256, 257, 258, 259, 260, 261, 262, 263, 264,
             265, 266, 267, 268, 269, 270, 271, 272, 273, 274, 277, 279, 280, 281, 282, 283, 284,
             285, 286, 287, 288, 289, 290, 291, 292, 293, 294, 295, 297, 298, 299, 300, 301, 302, 303,
             304, 305, 306, 307, 308, 309, 310, 312, 313, 314, 315, 319, 320, 321, 322, 323, 324,
             325, 326, 327, 328, 329, 330, 331, 332, 333, 334, 335, 336, 337, 338, 339, 340, 341,
             342, 343, 344, 345, 346, 347, 348, 349, 350, 351, 352, 353, 354, 355, 356, 357, 358, 359,
             360, 361, 362, 363, 364, 365, 366, 367, 368, 369, 370, 371, 372, 373, 374, 375, 376,
             377, 378, 379, 380, 381, 382, 383, 384, 385, 386, 387, 388, 389, 390, 391, 392, 393,
             394, 395, 396, 397, 398, 399, 400, 401, 402, 403, 404, 406, 408, 409, 410, 411, 412,
             413, 414, 415, 416, 417, 418, 419, 420, 421, 422, 428, 429, 430, 431, 432, 433, 434, 435,
             436, 437, 438, 439, 441, 443, 444, 445, 446, 447, 448, 449, 450, 451, 452, 453, 454,
             455, 456, 457, 458, 459, 460, 461, 462, 463, 464, 465, 466, 467, 468, 470, 471, 472,
             473, 474, 475, 476, 477, 478, 480, 481, 482, 483, 484, 485, 486, 487, 488, 489, 490,
             491, 492, 493, 494, 495, 497, 498, 499, 500, 501, 502, 503, 504, 505, 506, 507, 508,
             509, 510, 511, 512, 513, 514, 515, 516, 517, 518, 519, 520, 521, 522, 523, 524, 525,
             526, 527, 528, 529, 530, 533, 534, 535, 536, 537, 538, 539, 540, 541, 542, 543, 544,
             545, 546, 547, 548, 549, 550, 551, 552, 553, 554, 555, 556, 557, 558, 559, 560, 561,
             562, 563, 564, 565, 566, 567, 568, 569, 570, 571, 572, 573, 574, 575, 576, 577, 578,
             579, 580, 581, 582, 583, 584, 585, 586, 587, 588, 589, 590, 591, 592, 594, 595, 596,
             597, 598, 599, 603, 605, 606, 607, 608, 609, 610, 611, 612, 613, 614, 615, 616, 617,
             618, 619, 620, 621, 622, 623, 624, 625, 626, 627, 628, 629, 630, 631, 632, 633, 634,
             635, 636, 637, 638, 639, 640},
        )

    def test_name_fallback_refuses_cross_region_mismatch(self):
        world_rom = {"file": "Demo (World).nes", "mapper": 0}
        eu_rom = {"file": "Demo (Europe).nes", "mapper": 0}
        jp_rom = {"file": "Demo JP (Japan).nes", "mapper": 69}
        by_norm = {
            "demo": [world_rom],
            "demo eu": [world_rom, eu_rom],
            "demo jp": [jp_rom],
        }
        # PAL-only version must not silently match an NTSC World ROM.
        m, how = build_manifests.match_rom(
            {"name": "Demo (E) [!].nes", "region": "E"},
            {"displayName": "Demo"},
            {},
            {},
            {},
            by_norm,
        )
        self.assertIsNone(m)
        self.assertIsNone(how)

        # PAL-only version picks the Europe candidate when present.
        m2, how2 = build_manifests.match_rom(
            {"name": "Demo EU (E) [!].nes", "region": "E"},
            {"displayName": "Demo EU"},
            {},
            {},
            {},
            by_norm,
        )
        self.assertEqual(m2, eu_rom)
        self.assertEqual(how2, "name")

        # USA-only version must not fall back to a Japan-only ROM.
        m3, how3 = build_manifests.match_rom(
            {"name": "Demo JP (U) [!].nes", "region": "U"},
            {"displayName": "Demo JP"},
            {},
            {},
            {},
            by_norm,
        )
        self.assertIsNone(m3)
        self.assertIsNone(how3)


if __name__ == "__main__":
    unittest.main()
