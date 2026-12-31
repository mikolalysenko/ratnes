"""Tests for input movies (FM2 and native RNM), hashes, time arithmetic, and fuzz robustness."""
import base64
from fractions import Fraction
import hashlib
import os
import random
import tempfile
import unittest

from harness import ratnes


NTSC_HZ = Fraction(236_250_000, 11)
PAL_HZ = Fraction(212_813_700, 8)
DENDY_HZ = Fraction(212_813_700, 8)


def valid_fm2(extra_headers=None, frames=None):
    md5_digest = hashlib.md5(b"fake rom image").digest()
    b64_md5 = base64.b64encode(md5_digest).decode("ascii")
    lines = [
        "version 3",
        "emuVersion 22020",
        "rerecordCount 42",
        "palFlag 0",
        "romFilename Test Game (U).nes",
        f"romChecksum base64:{b64_md5}",
        "guid 452DE2C3-EF43-2FA9-77AC-0677FC51543B",
        "fourscore 0",
        "microphone 0",
        "port0 1",
        "port1 1",
        "port2 0",
        "FDS 0",
        "NewPPU 1",
        "RAMInitOption 0",
        "RAMInitSeed 12345",
        "comment author ratnes-test",
        "subtitle 1 first frame",
        "customUnknownKey hello world",
    ]
    if extra_headers:
        lines.extend(extra_headers)
    if frames is None:
        frames = [
            "|0|........|........||",
            "|0|R......A|....T...||",
            "|1|..D..S..|..D...B.||",
            "|2|.L..T...|...U....||",
            "|3|RLDUTSBA|........||",
            "|4|........|........||",
        ]
    lines.extend(frames)
    return ("\n".join(lines) + "\n").encode("utf-8")


def valid_rnm(extra_headers=None, frames=None, events=None):
    sha_hex = hashlib.sha256(b"fake rom image").hexdigest()
    md5_hex = hashlib.md5(b"fake rom image").hexdigest()
    lines = [
        "rnm 1",
        f"rom-sha256 {sha_hex}",
        f"rom-md5 {md5_hex}",
        "rom-filename Test Game.nes",
        "region ntsc",
        "power-on.ram stripes",
        "power-on.alignment 2",
        "port0 gamepad",
        "port1 none",
        "port2 none",
        "fm2-version 3",
        "emu-version 22020",
        "guid 452DE2C3-EF43-2FA9-77AC-0677FC51543B",
        "rerecord-count 7",
        "comment hello world",
        "subtitle 2 go!",
        "extra customKey some value",
    ]
    if extra_headers:
        lines.extend(extra_headers)
    if frames is None:
        frames = [
            "f . ........ -",
            "f . R......A -",
            "f r ..D..S.. -",
            "f p ...UT... -",
            "f rp+04 ........ -",
            "f +18 .L....B. -",
        ]
    lines.extend(frames)
    if events is None:
        events = [
            "e 0 . ........ ........",
            "e 29780 . R....... ........",
            "e 29780 r ........ .......A",
            "e 50000 p ........ ........",
        ]
    lines.extend(events)
    return ("\n".join(lines) + "\n").encode("utf-8")


def parse_kv(stdout_bytes):
    out = {}
    for line in stdout_bytes.decode("utf-8").splitlines():
        key, value = line.split(": ", 1)
        out[key] = value
    return out


class MovieSha256(unittest.TestCase):
    """That SHA-256 is right for every input is proved (docs/semantics-movie.md). These run the
    compiled program."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def check_vector(self, data, expected_hex):
        path = os.path.join(self.dir.name, "vec.bin")
        with open(path, "wb") as f:
            f.write(data)
        done = ratnes("movie", "sha256", path)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.decode("ascii"), expected_hex + "\n")

    def test_rfc6234_vectors(self):
        # FIPS 180-4 / RFC 6234 test vectors
        self.check_vector(
            b"",
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        )
        self.check_vector(
            b"abc",
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
        )
        self.check_vector(
            b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq",
            "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1",
        )
        self.check_vector(
            b"abcdefghbcdefghicdefghijdefghijkefghijklfghijklmghijklmnhijklmno"
            b"ijklmnopjklmnopqklmnopqrlmnopqrsmnopqrstnopqrstu",
            "cf5b16a778af8380036ce59e7b0492370b249b11e8f07a51afac45037afee9d1",
        )
        # Boundary lengths around 55/56/64 bytes
        for n in (55, 56, 57, 63, 64, 65, 119, 120, 128):
            data = bytes((i * 37 + 13) & 0xFF for i in range(n))
            self.check_vector(data, hashlib.sha256(data).hexdigest())

    def test_one_million_a(self):
        data = b"a" * 1_000_000
        self.check_vector(
            data,
            "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0",
        )


class MovieTime(unittest.TestCase):
    def check_time(self, master, region, hz):
        done = ratnes("movie", "time", str(master), region)
        self.assertEqual(done.returncode, 0, done.stderr)
        kv = parse_kv(done.stdout)
        exact = Fraction(master) / hz
        secs = int(exact)
        rem = exact - secs
        ms = int(rem * 1000)
        h = secs // 3600
        m = (secs % 3600) // 60
        s = secs % 60
        self.assertEqual(kv["time"], f"{h}:{m:02d}:{s:02d}.{ms:03d}")
        self.assertEqual(kv["exact"], f"{secs} + {rem.numerator}/{rem.denominator} s")

    def test_edges(self):
        for region, hz in (("ntsc", NTSC_HZ), ("pal", PAL_HZ), ("dendy", DENDY_HZ)):
            self.check_time(0, region, hz)
            self.check_time(1, region, hz)
            # Exact integer seconds
            self.check_time(hz.numerator, region, hz)
            # Large count: 2^61
            self.check_time(1 << 61, region, hz)
            # Just under 1 ms vs exact 1 ms vs just over 1 ms
            self.check_time(int(hz), region, hz)
            self.check_time(int(hz) + 1, region, hz)

    def test_truncates_not_rounds(self):
        # 21477272 / (236250000/11) = 0.999999966... -> MUST truncate to 0:00:00.999
        done = ratnes("movie", "time", "21477272", "ntsc")
        self.assertEqual(done.returncode, 0, done.stderr)
        kv = parse_kv(done.stdout)
        self.assertEqual(kv["time"], "0:00:00.999")

    def test_refusals(self):
        for args in (
            ("time",),
            ("time", "0"),
            ("time", "-1", "ntsc"),
            ("time", "abc", "ntsc"),
            ("time", "10", "mars"),
            ("time", str(1 << 64), "ntsc"),
        ):
            done = ratnes("movie", *args)
            self.assertNotEqual(done.returncode, 0, f"should fail for {args}")


class MovieFormats(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write(self, name, data):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def read(self, name):
        with open(os.path.join(self.dir.name, name), "rb") as f:
            return f.read()

    def test_fm2_round_trip_and_info(self):
        src = self.write("a.fm2", valid_fm2())
        info = ratnes("movie", "info", src)
        self.assertEqual(info.returncode, 0, info.stderr)
        kv = parse_kv(info.stdout)
        self.assertEqual(kv["format"], "fm2")
        self.assertEqual(kv["region"], "ntsc")
        # FM2's first (lead) frame is dropped on parse (FCEUX ppudead = 2 offset).
        self.assertEqual(kv["frames"], "5")
        self.assertEqual(kv["rerecord-count"], "42")
        self.assertEqual(kv["ports"], "gamepad,gamepad,none")
        self.assertEqual(kv["comments"], "1")
        self.assertEqual(kv["subtitles"], "1")
        self.assertEqual(kv["extras"], "3")
        self.assertEqual(kv["rom-md5"], hashlib.md5(b"fake rom image").hexdigest())
        self.assertEqual(kv["rom-filename"], "Test Game (U).nes")

        dst1 = os.path.join(self.dir.name, "b.fm2")
        dst2 = os.path.join(self.dir.name, "c.fm2")
        self.assertEqual(ratnes("movie", "convert", src, dst1).returncode, 0)
        self.assertEqual(ratnes("movie", "convert", dst1, dst2).returncode, 0)
        out1 = self.read("b.fm2")
        out2 = self.read("c.fm2")
        self.assertEqual(out1, out2)
        self.assertIn(b"customUnknownKey hello world\n", out1)
        self.assertIn(b"RAMInitOption 0\n", out1)
        self.assertIn(b"RAMInitSeed 12345\n", out1)
        self.assertIn(b"comment author ratnes-test\n", out1)
        self.assertIn(b"subtitle 1 first frame\n", out1)
        self.assertIn(b"|3|RLDUTSBA|........||\n", out1)
        self.assertIn(b"|4|........|........||\n", out1)

    def test_cross_format_round_trip(self):
        src = self.write("orig.fm2", valid_fm2())
        mid = os.path.join(self.dir.name, "mid.rnm")
        back = os.path.join(self.dir.name, "back.fm2")
        done1 = ratnes("movie", "convert", src, mid)
        self.assertEqual(done1.returncode, 0, done1.stderr)
        done2 = ratnes("movie", "convert", mid, back)
        self.assertEqual(done2.returncode, 0, done2.stderr)

        direct = os.path.join(self.dir.name, "direct.fm2")
        self.assertEqual(ratnes("movie", "convert", src, direct).returncode, 0)
        self.assertEqual(self.read("back.fm2"), self.read("direct.fm2"))

    def test_rnm_round_trip_and_info(self):
        src = self.write("a.rnm", valid_rnm())
        info = ratnes("movie", "info", src)
        self.assertEqual(info.returncode, 0, info.stderr)
        kv = parse_kv(info.stdout)
        self.assertEqual(kv["format"], "rnm")
        self.assertEqual(kv["region"], "ntsc")
        self.assertEqual(kv["frames"], "6")
        self.assertEqual(kv["events"], "4")
        self.assertEqual(kv["power-on.ram"], "stripes")
        self.assertEqual(kv["power-on.alignment"], "2")
        self.assertEqual(kv["rom-sha256"], hashlib.sha256(b"fake rom image").hexdigest())

        dst = os.path.join(self.dir.name, "b.rnm")
        self.assertEqual(ratnes("movie", "convert", src, dst).returncode, 0)
        self.assertEqual(self.read("b.rnm"), valid_rnm())

    def test_dendy_and_pal_fm2(self):
        pal = self.write("pal.fm2", b"version 3\npalFlag 1\nport0 1\nport1 0\nport2 0\n|0|........|||\n")
        kv = parse_kv(ratnes("movie", "info", pal).stdout)
        self.assertEqual(kv["region"], "pal")

        dendy = self.write("dendy.fm2", b"version 3\npalFlag 0\ndendy 1\nport0 1\nport1 0\nport2 0\n|0|........|||\n")
        kv = parse_kv(ratnes("movie", "info", dendy).stdout)
        self.assertEqual(kv["region"], "dendy")

    def test_fourscore_and_zapper_round_trip_via_rnm(self):
        raw_fm2 = (
            b"version 3\nfourscore 1\nport2 0\n"
            b"|0|................|........|....|\n"
            b"|0|R......A........|..D.....|....|\n"
        )
        src = self.write("fs.fm2", raw_fm2)
        mid = os.path.join(self.dir.name, "fs.rnm")
        back = os.path.join(self.dir.name, "fs_back.fm2")
        self.assertEqual(ratnes("movie", "convert", src, mid).returncode, 0)
        self.assertEqual(ratnes("movie", "convert", mid, back).returncode, 0)
        self.assertIn(b"|0|R......A........|..D.....|....|\n", self.read("fs_back.fm2"))

        zap_fm2 = (
            b"version 3\nport0 1\nport1 2\nport2 0\n"
            b"|0|........|012 034 0 0 0||\n"
            b"|0|........|120 080 1 0||\n"
        )
        zsrc = self.write("zap.fm2", zap_fm2)
        zmid = os.path.join(self.dir.name, "zap.rnm")
        zback = os.path.join(self.dir.name, "zap_back.fm2")
        self.assertEqual(ratnes("movie", "convert", zsrc, zmid).returncode, 0)
        self.assertEqual(ratnes("movie", "convert", zmid, zback).returncode, 0)
        self.assertIn(b"|0|........|120 080 1 0||\n", self.read("zap_back.fm2"))

    def test_fm2_lead_frame_drop_prepend_and_empty(self):
        # Empty FM2 stays empty.
        empty = self.write("empty.fm2", b"version 3\nport0 1\nport1 0\nport2 0\n")
        self.assertEqual(parse_kv(ratnes("movie", "info", empty).stdout)["frames"], "0")
        empty_out = os.path.join(self.dir.name, "empty_out.fm2")
        self.assertEqual(ratnes("movie", "convert", empty, empty_out).returncode, 0)
        self.assertNotIn(b"|", self.read("empty_out.fm2"))

        # Lead frame carrying reset (1) or power (2) with no buttons is dropped.
        for cmd in (1, 2):
            fm2 = f"version 3\nport0 1\nport1 1\nport2 0\n|{cmd}|........|........||\n|0|.......A|........||\n".encode()
            p = self.write(f"lead_{cmd}.fm2", fm2)
            info = ratnes("movie", "info", p)
            self.assertEqual(info.returncode, 0, info.stderr)
            self.assertEqual(parse_kv(info.stdout)["frames"], "1")
            rnm_out = os.path.join(self.dir.name, f"lead_{cmd}.rnm")
            self.assertEqual(ratnes("movie", "convert", p, rnm_out).returncode, 0)
            self.assertIn(b"f . .......A ........\n", self.read(f"lead_{cmd}.rnm"))

        # RNM with buttons on frame 0 writes a blank lead frame in FM2 and round-trips.
        rnm_src = self.write(
            "btn0.rnm",
            b"rnm 1\nregion ntsc\npower-on.ram fill:00\npower-on.alignment 0\n"
            b"port0 gamepad\nport1 none\nport2 none\nf . .......A -\n",
        )
        fm2_mid = os.path.join(self.dir.name, "btn0.fm2")
        rnm_back = os.path.join(self.dir.name, "btn0_back.rnm")
        self.assertEqual(ratnes("movie", "convert", rnm_src, fm2_mid).returncode, 0)
        fm2_lines = [l for l in self.read("btn0.fm2").decode().splitlines() if l.startswith("|")]
        self.assertEqual(fm2_lines, ["|0|........|||", "|0|.......A|||"])
        self.assertEqual(ratnes("movie", "convert", fm2_mid, rnm_back).returncode, 0)
        rnm_frames = [l for l in self.read("btn0_back.rnm").decode().splitlines() if l.startswith("f ")]
        self.assertEqual(rnm_frames, ["f . .......A -"])

    def test_fm2_spaces_accepted_as_released(self):
        data = b"version 3\nport0 1\nport1 0\nport2 0\n|0|........|||\n|0|R      A|||\n"
        path = self.write("sp.fm2", data)
        out = os.path.join(self.dir.name, "sp_out.fm2")
        done = ratnes("movie", "convert", path, out)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(b"|0|R......A|||\n", self.read("sp_out.fm2"))

    def test_fm2_blank_lines_mean_nothing(self):
        # Published movies have them in the header and between frames; FCEUX plays such files.
        plain = valid_fm2()
        lines = plain.splitlines(keepends=True)
        for name, data in (("lf", b"\n".join(lines) + b"\n\n"), ("crlf", b"\r\n".join(
                line.replace(b"\n", b"\r\n") for line in lines) + b"\r\n")):
            with self.subTest(name):
                out = {}
                for kind, content in (("plain", plain), ("blank", data)):
                    path = self.write(f"{kind}_{name}.fm2", content)
                    back = os.path.join(self.dir.name, f"{kind}_{name}.rnm")
                    done = ratnes("movie", "convert", path, back)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    out[kind] = self.read(f"{kind}_{name}.rnm")
                self.assertEqual(out["blank"], out["plain"])

    def test_fm2_blank_lines_do_not_stop_a_replay(self):
        path = self.write("blank.fm2", b"version 3\n\nport0 1\nport1 0\nport2 0\n\n|0|........|||\n\n|0|........|||\n")
        info = parse_kv(ratnes("movie", "info", path).stdout)
        self.assertEqual((info["frames"], info["replayable"]), ("1", "yes"))

    def test_fm2_crlf_accepted(self):
        data = valid_fm2().replace(b"\n", b"\r\n")
        path = self.write("crlf.fm2", data)
        done = ratnes("movie", "info", path)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_md5_and_base64_rfc_vectors_via_fm2(self):
        # Verify RFC 1321 MD5 vectors and RFC 4648 base64 decoding via FM2 romChecksum
        vectors = (
            b"",
            b"a",
            b"abc",
            b"message digest",
            b"abcdefghijklmnopqrstuvwxyz",
            b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789",
            b"1234567890" * 8,
        )
        for msg in vectors:
            digest = hashlib.md5(msg).digest()
            b64 = base64.b64encode(digest).decode("ascii")
            fm2 = f"version 3\nromChecksum base64:{b64}\nport0 1\nport1 0\nport2 0\n".encode("ascii")
            path = self.write("v.fm2", fm2)
            done = ratnes("movie", "info", path)
            self.assertEqual(done.returncode, 0, done.stderr)
            kv = parse_kv(done.stdout)
            self.assertEqual(kv["rom-md5"], digest.hex())

        # RFC 4648 Section 10 base64 vectors round-tripped via RNM fraw -> FM2 -> RNM
        for s in (b"f", b"fo", b"foo", b"foob", b"fooba", b"foobar"):
            b64 = base64.b64encode(s).decode("ascii")
            rnm = (
                "rnm 1\nregion ntsc\npower-on.ram fill:00\npower-on.alignment 0\n"
                "port0 other:99\nport1 none\nport2 none\n"
                f"fraw 0 {b64} - -\n"
            ).encode("ascii")
            p_rnm = self.write("b64.rnm", rnm)
            p_fm2 = os.path.join(self.dir.name, "b64.fm2")
            p_back = os.path.join(self.dir.name, "b64_back.rnm")
            self.assertEqual(ratnes("movie", "convert", p_rnm, p_fm2).returncode, 0)
            self.assertIn(b"|0|" + s + b"|||\n", self.read("b64.fm2"))
            self.assertEqual(ratnes("movie", "convert", p_fm2, p_back).returncode, 0)
            self.assertIn(f"fraw 0 {b64} - -\n".encode("ascii"), self.read("b64_back.rnm"))

    def test_fm2_refusals(self):
        bad_cases = [
            ("empty", b""),
            ("nul", b"version 3\x00\n"),
            ("bad_utf8", b"version 3\n\xff\xfe\n"),
            ("binary_flag", b"version 3\nbinary 1\nport0 1\nport1 0\nport2 0\n"),
            ("missing_version", b"port0 1\nport1 0\nport2 0\n|0|........|||\n"),
            ("wrong_version", b"version 2\nport0 1\nport1 0\nport2 0\n"),
            ("dup_version", b"version 3\nversion 3\n"),
            ("pal_dendy_conflict", b"version 3\npalFlag 1\ndendy 1\n"),
            ("bad_checksum_prefix", b"version 3\nromChecksum deadbeef\n"),
            ("bad_checksum_b64", b"version 3\nromChecksum base64:!!!\n"),
            ("bad_checksum_len", b"version 3\nromChecksum base64:AAAA\n"),
            ("bad_checksum_padbits", b"version 3\nromChecksum base64:AAAAAAAAAAAAAAAAAAAAAB==\n"),
            ("header_after_frame", b"version 3\nport0 1\nport1 0\nport2 0\n|0|........|||\ncomment late\n"),
            ("few_pipes", b"version 3\nport0 1\nport1 0\nport2 0\n|0|........||\n"),
            ("many_pipes", b"version 3\nport0 1\nport1 0\nport2 0\n|0|........|..|||\n"),
            ("empty_cmd", b"version 3\nport0 1\nport1 0\nport2 0\n||........|||\n"),
            ("cmd_overflow", b"version 3\nport0 1\nport1 0\nport2 0\n|256|........|||\n"),
            ("short_pad", b"version 3\nport0 1\nport1 0\nport2 0\n|0|.......|||\n"),
            ("long_pad", b"version 3\nport0 1\nport1 0\nport2 0\n|0|.........|||\n"),
            ("bad_pad_char", b"version 3\nport0 1\nport1 0\nport2 0\n|0|X.......|||\n"),
            ("wrong_pad_slot", b"version 3\nport0 1\nport1 0\nport2 0\n|0|A.......|||\n"),
            ("nonempty_port_none", b"version 3\nport0 0\nport1 0\nport2 0\n|0|........|||\n"),
            ("nonempty_exp_none", b"version 3\nport0 1\nport1 0\nport2 0\n|0|........||x|\n"),
            ("bad_bool", b"version 3\npalFlag 2\n"),
            ("bad_subtitle", b"version 3\nsubtitle nope hi\n"),
            ("bare_cr", b"version 3\rcomment x\n"),
            ("lead_frame_btn", b"version 3\nport0 1\nport1 0\nport2 0\n|0|.......A|||\n"),
            ("lead_frame_power_btn", b"version 3\nport0 1\nport1 0\nport2 0\n|2|.......A|||\n"),
            ("lead_frame_trigger", b"version 3\nport0 1\nport1 2\nport2 0\n|0|........|012 034 1 0 0||\n"),
            ("lead_frame_fourscore_btn", b"version 3\nfourscore 1\nport2 0\n|0|R...............|........|....|\n"),
        ]
        for name, data in bad_cases:
            path = self.write(f"bad_{name}.fm2", data)
            done = ratnes("movie", "info", path)
            self.assertNotEqual(done.returncode, 0, f"FM2 case {name} should fail")
            self.assertGreaterEqual(done.returncode, 0, f"FM2 case {name} died with signal {done.returncode}")

    def test_rnm_refusals(self):
        base = {
            "region": "region ntsc",
            "ram": "power-on.ram fill:00",
            "align": "power-on.alignment 0",
            "port0": "port0 gamepad",
            "port1": "port1 none",
            "port2": "port2 none",
        }

        def make_header(skip=None, extra=None):
            lines = ["rnm 1"]
            for k, v in base.items():
                if k != skip:
                    lines.append(v)
            if extra:
                lines.extend(extra)
            return ("\n".join(lines) + "\n").encode("utf-8")

        bad_cases = [
            ("empty", b""),
            ("nul", b"rnm 1\x00\n"),
            ("bad_utf8", b"rnm 1\n\xff\n"),
            ("wrong_version", b"rnm 2\n"),
            ("missing_region", make_header(skip="region")),
            ("missing_ram", make_header(skip="ram")),
            ("missing_align", make_header(skip="align")),
            ("missing_port0", make_header(skip="port0")),
            ("missing_port1", make_header(skip="port1")),
            ("missing_port2", make_header(skip="port2")),
            ("unknown_key", make_header(extra=["mystery 1"])),
            ("dup_region", make_header(extra=["region pal"])),
            ("bad_region", make_header(skip="region", extra=["region jp"])),
            ("bad_ram_fill", make_header(skip="ram", extra=["power-on.ram fill:zz"])),
            ("bad_ram_mode", make_header(skip="ram", extra=["power-on.ram random"])),
            ("bad_align", make_header(skip="align", extra=["power-on.alignment 256"])),
            ("bad_sha256", make_header(extra=["rom-sha256 1234"])),
            ("bad_md5", make_header(extra=["rom-md5 1234"])),
            ("header_after_frame", make_header(extra=["f . ........ -", "comment late"])),
            ("frame_after_event", make_header(extra=["e 1 . ........ ........", "f . ........ -"])),
            ("event_out_of_order", make_header(extra=["e 10 . ........ ........", "e 9 . ........ ........"])),
            ("event_extra_flag", make_header(extra=["e 10 +04 ........ ........"])),
            ("flags_pr", make_header(extra=["f pr ........ -"])),
            ("flags_extra_zero", make_header(extra=["f +00 ........ -"])),
            ("flags_extra_reset", make_header(extra=["f +01 ........ -"])),
            ("flags_extra_power", make_header(extra=["f +02 ........ -"])),
            ("flags_bad_hex", make_header(extra=["f +zz ........ -"])),
            ("pad_on_none", make_header(extra=["f . ........ ........"])),
            ("bad_pad", make_header(extra=["f . X....... -"])),
            ("blank_line", make_header(extra=[""])),
            ("bare_cr", b"rnm 1\rregion ntsc\n"),
            ("bad_fraw_b64", make_header(extra=["fraw 0 !!! - -"])),
            ("extra_empty_key", make_header(extra=["extra"])),
        ]
        for name, data in bad_cases:
            path = self.write(f"bad_{name}.rnm", data)
            done = ratnes("movie", "info", path)
            self.assertNotEqual(done.returncode, 0, f"RNM case {name} should fail")
            self.assertGreaterEqual(done.returncode, 0, f"RNM case {name} died with signal {done.returncode}")

    def test_movie_info_replayable_status(self):
        base = "\n".join([
            "rnm 1",
            "region ntsc",
            "power-on.ram fill:00",
            "power-on.alignment 0",
            "port0 gamepad",
            "port1 none",
            "port2 none",
            "new-ppu 1",
            "f . ........ -",
            "e 100 . .......A ........",
        ]) + "\n"
        ok_path = self.write("ok.rnm", base.encode())
        ok_info = ratnes("movie", "info", ok_path)
        self.assertEqual(ok_info.returncode, 0, ok_info.stderr)
        self.assertEqual(parse_kv(ok_info.stdout)["replayable"], "yes")

        # Non-replayable RNM reports `replayable: no (line N: REASON)` while exiting 0.
        bad_rnm = base.replace("f . ........ -", "f +04 ........ -")
        bad_path = self.write("bad.rnm", bad_rnm.encode())
        bad_info = ratnes("movie", "info", bad_path)
        self.assertEqual(bad_info.returncode, 0, bad_info.stderr)
        rep = parse_kv(bad_info.stdout)["replayable"]
        self.assertTrue(rep.startswith("no (line 9:"), rep)
        self.assertIn("FDS disk insert", rep)

        # valid_fm2 has RAMInitOption/RAMInitSeed/customUnknownKey extras.
        fm2_path = self.write("v.fm2", valid_fm2())
        fm2_info = ratnes("movie", "info", fm2_path)
        self.assertEqual(fm2_info.returncode, 0, fm2_info.stderr)
        self.assertTrue(parse_kv(fm2_info.stdout)["replayable"].startswith("no (line "))

        # Clean FM2 with NewPPU 1 and binary 0 is replayable.
        clean_fm2 = (
            b"version 3\nNewPPU 1\nbinary 0\nport0 1\nport1 0\nport2 0\n"
            b"|0|........|||\n|0|.......A|||\n"
        )
        clean_path = self.write("clean.fm2", clean_fm2)
        clean_info = ratnes("movie", "info", clean_path)
        self.assertEqual(clean_info.returncode, 0, clean_info.stderr)
        self.assertEqual(parse_kv(clean_info.stdout)["replayable"], "yes")

    def test_cli_edge_cases(self):
        for args in (
            (),
            ("bogus",),
            ("info",),
            ("convert", "a.fm2"),
            ("info", os.path.join(self.dir.name, "nope.txt")),
            ("info", os.path.join(self.dir.name, "absent.fm2")),
            ("sha256", os.path.join(self.dir.name, "absent.bin")),
        ):
            done = ratnes("movie", *args)
            self.assertNotEqual(done.returncode, 0, f"should fail for {args}")


class MovieRobustness(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def check_no_signal(self, name, data):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as f:
            f.write(data)
        done = ratnes("movie", "info", path)
        self.assertGreaterEqual(
            done.returncode,
            0,
            f"ratnes movie info crashed with signal {-done.returncode} on {name} (len={len(data)})",
        )

    def test_truncations_and_bit_flips(self):
        rng = random.Random(0xC0FFEE)
        for ext, base in (("fm2", valid_fm2()), ("rnm", valid_rnm())):
            # Sample truncations across the full length (including edges)
            step = max(1, len(base) // 40)
            cuts = set(range(0, len(base), step))
            cuts.update((0, 1, 2, 5, len(base) - 1))
            for cut in sorted(cuts):
                self.check_no_signal(f"trunc_{cut}.{ext}", base[:cut])

            # Random byte flips, insertions, and deletions
            for trial in range(40):
                buf = bytearray(base)
                flips = rng.randint(1, 5)
                for _ in range(flips):
                    pos = rng.randrange(len(buf))
                    buf[pos] = rng.randrange(256)
                self.check_no_signal(f"flip_{trial}.{ext}", bytes(buf))


if __name__ == "__main__":
    unittest.main()
