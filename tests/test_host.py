"""Tests for host features: PNG output, frame hashes, screen text, WAV audio,
movie playback/recording, ROM hash verification, lag frames, exact timing,
and `ane_magic` / `lxa_magic` in `.rnm` movies."""
import base64
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
import hashlib
import os
import re
import struct
import tempfile
import unittest
import zlib

from harness import ines, need, ratnes
import host_screen
import screen_pictures


# Matches 2C02G_wiki.pal entry $12 (0x4B30FF) from src/png.rt.
COLOR_12 = (0x4B, 0x30, 0xFF)
COLOR_05 = (0x80, 0x00, 0x24)
NTSC_HZ = Fraction(236_250_000, 11)
NTSC_CPU_HZ = NTSC_HZ / 12


def make_rom(code, prg_banks=1, chr_data=b"", mapper=0, flags6=0):
    size = 16384 * prg_banks
    prg = bytearray(b"\xEA" * size)
    prg[:len(code)] = code
    prg[size - 4] = 0x00
    prg[size - 3] = 0x80
    return ines(prg, chr_data=chr_data, mapper=mapper, flags6=flags6)


def wait_vbl(buf):
    """Emits: loop: BIT $2002; BPL loop (waits until vblank flag sets)."""
    loop = 0x8000 + len(buf)
    buf.extend((0x2C, 0x02, 0x20))
    rel = loop - (0x8000 + len(buf) + 2)
    buf.extend((0x10, rel & 0xFF))


def set_ppu_addr(buf, addr):
    buf.extend((0xA9, (addr >> 8) & 0xFF, 0x8D, 0x06, 0x20))
    buf.extend((0xA9, addr & 0xFF, 0x8D, 0x06, 0x20))


def write_ppu_bytes(buf, addr, data):
    set_ppu_addr(buf, addr)
    for b in data:
        buf.extend((0xA9, b, 0x8D, 0x07, 0x20))


def spin(buf):
    addr = 0x8000 + len(buf)
    buf.extend((0x4C, addr & 0xFF, (addr >> 8) & 0xFF))


def solid_color_rom(color_index, mask=0x00):
    """Waits past PPU warmup, writes `color_index` to $3F00, points v to
    $3F00 (backdrop hack when rendering is off), sets PPUMASK = `mask`."""
    code = bytearray()
    code.extend((0x78, 0xD8))  # SEI; CLD
    code.extend((0x2C, 0x02, 0x20))  # clear stale vblank
    wait_vbl(code)
    wait_vbl(code)
    write_ppu_bytes(code, 0x3F00, [color_index])
    set_ppu_addr(code, 0x3F00)
    code.extend((0xA9, mask, 0x8D, 0x01, 0x20))
    spin(code)
    return make_rom(code)


def screen_text_rom(data):
    """Writes `data` starting at nametable $2000 after warmup."""
    code = bytearray()
    code.extend((0x78, 0xD8))
    code.extend((0x2C, 0x02, 0x20))
    wait_vbl(code)
    wait_vbl(code)
    write_ppu_bytes(code, 0x2000, data)
    spin(code)
    return make_rom(code)


def controller_log_rom():
    """Polls controller 0 every frame after warmup and stores bit 0 (A) as
    'A' or '.' into consecutive nametable bytes starting at $2000.
    Also polls before warmup finishes so frame 0 may or may not lag."""
    code = bytearray()
    code.extend((0x78, 0xD8))
    code.extend((0xA2, 0x00))  # LDX #$00 (byte index)
    code.extend((0x2C, 0x02, 0x20))
    wait_vbl(code)
    wait_vbl(code)
    # Main per-frame loop:
    loop = 0x8000 + len(code)
    # Strobe controller 0
    code.extend((0xA9, 0x01, 0x8D, 0x16, 0x40))
    code.extend((0xA9, 0x00, 0x8D, 0x16, 0x40))
    # Read A button
    code.extend((0xAD, 0x16, 0x40))
    code.extend((0x29, 0x01))        # AND #$01
    code.extend((0xF0, 0x04))        # BEQ released (+4 bytes)
    code.extend((0xA9, ord('A')))    # LDA #'A'
    code.extend((0xD0, 0x02))        # BNE store (+2 bytes)
    code.extend((0xA9, ord('.')))    # LDA #'.'
    # Store A to $2000 + X
    code.extend((0xA8,))             # TAY
    code.extend((0xA9, 0x20, 0x8D, 0x06, 0x20))
    code.extend((0x8E, 0x06, 0x20))  # STX $2006
    code.extend((0x8C, 0x07, 0x20))  # STY $2007
    code.extend((0xE8,))             # INX
    # Wait for next vblank
    wait_vbl(code)
    code.extend((0x4C, loop & 0xFF, (loop >> 8) & 0xFF))
    return make_rom(code)


def always_poll_rom():
    """Tightly polls $4016 in a loop so zero frames are lag frames."""
    code = bytearray()
    code.extend((0x78, 0xD8))
    loop = 0x8000 + len(code)
    code.extend((0xAD, 0x16, 0x40))
    code.extend((0x4C, loop & 0xFF, (loop >> 8) & 0xFF))
    return make_rom(code)


def oam_dma_rom():
    """Starts an OAM DMA, then spins: the fetch after the write to $4014 is
    held for 513 or 514 cycles."""
    code = bytearray()
    code.extend((0x78, 0xD8))
    code.extend((0xA9, 0x02, 0x8D, 0x14, 0x40))  # LDA #$02; STA $4014
    code.extend((0xA2, 0x55))                    # LDX #$55
    spin(code)
    return make_rom(code)


def pulse_tone_rom():
    """Enables pulse 1 at constant volume 15, period 200, then spins."""
    code = bytearray()
    code.extend((0x78, 0xD8))
    code.extend((0xA9, 0x01, 0x8D, 0x15, 0x40))  # Enable pulse 1
    code.extend((0xA9, 0xBF, 0x8D, 0x00, 0x40))  # 50% duty, halt length, const vol 15
    code.extend((0xA9, 0xC8, 0x8D, 0x02, 0x40))  # Timer low = 200
    code.extend((0xA9, 0x08, 0x8D, 0x03, 0x40))  # Timer high = 0, length load
    spin(code)
    return make_rom(code)


def magic_rom(opcode):
    """Runs unstable `opcode` ($8B ANE or $AB LXA) with A=0, X=$FF, imm=$FF,
    and writes the resulting A byte to $2000."""
    code = bytearray()
    code.extend((0x78, 0xD8))
    code.extend((0x2C, 0x02, 0x20))
    wait_vbl(code)
    wait_vbl(code)
    code.extend((0xA2, 0xFF))        # LDX #$FF
    code.extend((0xA9, 0x00))        # LDA #$00
    code.extend((opcode, 0xFF))      # ANE #$FF or LXA #$FF
    code.extend((0xAA,))             # TAX (save result)
    set_ppu_addr(code, 0x2000)
    code.extend((0x8E, 0x07, 0x20))  # STX $2007
    spin(code)
    return make_rom(code)


def parse_png_and_verify(data):
    """Parses PNG strictly in Python, verifies CRCs, decodes stored DEFLATE
    blocks manually, verifies Adler-32, and returns (width, height, rgb_rows)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise AssertionError("bad PNG signature")
    pos = 8
    chunks = []
    while pos < len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        crc_got = struct.unpack(">I", data[pos + 8 + length:pos + 12 + length])[0]
        crc_want = zlib.crc32(kind + body) & 0xFFFFFFFF
        if crc_got != crc_want:
            raise AssertionError(f"bad CRC for {kind!r}: got {crc_got:#x}, want {crc_want:#x}")
        chunks.append((kind, body))
        pos += 12 + length
        if kind == b"IEND":
            break
    assert pos == len(data), "trailing bytes after IEND"
    assert chunks[0][0] == b"IHDR"
    assert chunks[-1][0] == b"IEND"
    w, h, depth, ctype, comp, flt, inter = struct.unpack(">IIBBBBB", chunks[0][1])
    assert (w, h, depth, ctype, comp, flt, inter) == (256, 240, 8, 2, 0, 0, 0)

    zstream = b"".join(body for kind, body in chunks if kind == b"IDAT")
    assert zstream[:2] == b"\x78\x01", f"unexpected zlib header {zstream[:2]!r}"
    assert ((zstream[0] << 8) | zstream[1]) % 31 == 0

    # Decode stored DEFLATE blocks manually.
    zp = 2
    raw = bytearray()
    while True:
        header = zstream[zp]
        zp += 1
        bfinal = header & 1
        btype = (header >> 1) & 3
        assert btype == 0, f"expected stored block (btype=0), got {btype}"
        blen, bnlen = struct.unpack("<HH", zstream[zp:zp + 4])
        zp += 4
        assert (blen ^ bnlen) == 0xFFFF, "bad stored block NLEN"
        raw.extend(zstream[zp:zp + blen])
        zp += blen
        if bfinal:
            break
    adler_got = struct.unpack(">I", zstream[zp:zp + 4])[0]
    assert zp + 4 == len(zstream)
    adler_want = zlib.adler32(raw) & 0xFFFFFFFF
    assert adler_got == adler_want, f"bad Adler-32: {adler_got:#x} != {adler_want:#x}"
    assert bytes(raw) == zlib.decompress(zstream)

    stride = 1 + w * 3
    assert len(raw) == h * stride
    rows = []
    for y in range(h):
        row = raw[y * stride:(y + 1) * stride]
        assert row[0] == 0
        rows.append([(row[1 + x * 3], row[2 + x * 3], row[3 + x * 3]) for x in range(w)])
    return w, h, rows


def parse_kv(stdout_bytes):
    out = {}
    for line in stdout_bytes.decode("utf-8").splitlines():
        k, v = line.split(": ", 1)
        out[k] = v
    return out


def parse_hash_line(line):
    m = re.match(r"^hash frame=(\d+) cycles=(\d+) sha256=([0-9a-f]{64})$", line)
    if not m:
        raise AssertionError(f"bad hash line: {line!r}")
    return int(m.group(1)), int(m.group(2)), m.group(3)


def make_rnm(rom_bytes, frames, extra_headers=None, ram="fill:00", alignment=0):
    lines = [
        "rnm 1",
        f"rom-sha256 {hashlib.sha256(rom_bytes).hexdigest()}",
        "region ntsc",
        f"power-on.ram {ram}",
        f"power-on.alignment {alignment}",
        "port0 gamepad",
        "port1 none",
        "port2 none",
    ]
    if extra_headers:
        lines.extend(extra_headers)
    lines.extend(frames)
    return ("\n".join(lines) + "\n").encode("utf-8")


def prg_chr_md5(rom_bytes):
    # iNES header is 16 bytes; no trainer in our synthetic ROMs.
    return hashlib.md5(rom_bytes[16:]).digest()


class HostTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write(self, name, data):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def read(self, name):
        path = os.path.join(self.dir.name, name)
        with open(path, "rb") as f:
            return f.read()

    def test_png_valid_and_matches_palette_and_emphasis(self):
        rom_path = self.write("c12.nes", solid_color_rom(0x12, mask=0x00))
        png_path = os.path.join(self.dir.name, "out.png")
        done = ratnes("run", rom_path, "--frames", 4, "--png", png_path)
        self.assertEqual(done.returncode, 0, done.stderr)
        w, h, rows = parse_png_and_verify(self.read("out.png"))
        self.assertEqual((w, h), (256, 240))
        self.assertEqual(rows[120][128], COLOR_12)
        self.assertEqual(rows[0][0], COLOR_12)

        # With red emphasis (PPUMASK bit 5 = $20): R unchanged, G/B * 746 // 1000.
        emph_rom = self.write("c12_r.nes", solid_color_rom(0x12, mask=0x20))
        emph_png = os.path.join(self.dir.name, "emph.png")
        done = ratnes("run", emph_rom, "--frames", 4, "--png", emph_png)
        self.assertEqual(done.returncode, 0, done.stderr)
        _, _, erows = parse_png_and_verify(self.read("emph.png"))
        expected = (COLOR_12[0], (COLOR_12[1] * 746) // 1000, (COLOR_12[2] * 746) // 1000)
        self.assertEqual(erows[120][128], expected)

    def test_png_series_and_refusals(self):
        rom_path = self.write("c05.nes", solid_color_rom(0x05))
        pattern = os.path.join(self.dir.name, "shot_%d.png")
        done = ratnes("run", rom_path, "--frames", 4, "--png", pattern, "--png-every", 2)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.dir.name, "shot_2.png")))
        self.assertTrue(os.path.exists(os.path.join(self.dir.name, "shot_4.png")))
        self.assertFalse(os.path.exists(os.path.join(self.dir.name, "shot_1.png")))
        _, _, rows = parse_png_and_verify(self.read("shot_4.png"))
        self.assertEqual(rows[100][100], COLOR_05)

        bad1 = ratnes("run", rom_path, "--frames", 2, "--png", os.path.join(self.dir.name, "no_pct.png"), "--png-every", 1)
        self.assertNotEqual(bad1.returncode, 0)
        bad2 = ratnes("run", rom_path, "--frames", 2, "--png-every", 1)
        self.assertNotEqual(bad2.returncode, 0)
        bad3 = ratnes("run", rom_path, "--frames", 2, "--png", pattern, "--png-every", 0)
        self.assertNotEqual(bad3.returncode, 0)

    def test_hashes_stable_differ_and_every(self):
        rom_a = self.write("a.nes", solid_color_rom(0x12))
        rom_b = self.write("b.nes", solid_color_rom(0x05))

        d1 = ratnes("run", rom_a, "--frames", 4, "--hash")
        d2 = ratnes("run", rom_a, "--frames", 4, "--hash")
        d3 = ratnes("run", rom_b, "--frames", 4, "--hash")
        self.assertEqual(d1.returncode, 0, d1.stderr)
        self.assertEqual(d2.returncode, 0, d2.stderr)
        self.assertEqual(d3.returncode, 0, d3.stderr)
        h1 = parse_hash_line(d1.stdout.decode().strip())
        h2 = parse_hash_line(d2.stdout.decode().strip())
        h3 = parse_hash_line(d3.stdout.decode().strip())
        self.assertEqual(h1, h2)
        self.assertEqual(h1[0], 4)
        self.assertNotEqual(h1[2], h3[2])

        de = ratnes("run", rom_a, "--frames", 6, "--hash-every", 2)
        self.assertEqual(de.returncode, 0, de.stderr)
        lines = de.stdout.decode().splitlines()
        self.assertEqual(len(lines), 3)
        frames = [parse_hash_line(line)[0] for line in lines]
        self.assertEqual(frames, [2, 4, 6])

    def test_screen_text(self):
        msg = b"HELLO WORLD!\x01END"
        rom_path = self.write("msg.nes", screen_text_rom(msg))
        done = ratnes("run", rom_path, "--frames", 4, "--screen")
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = done.stdout.decode().splitlines()
        self.assertEqual(len(lines), 30)
        for line in lines:
            self.assertEqual(len(line), 32)
        self.assertTrue(lines[0].startswith("HELLO WORLD!.END"))

    def test_wav_silence_tone_and_sample_count(self):
        silent_rom = self.write("silent.nes", make_rom(b"\x4C\x00\x80"))
        silent_wav = os.path.join(self.dir.name, "silent.wav")
        cycles = 178_977  # ~0.1 s NTSC
        d = ratnes("run", silent_rom, "--cycles", cycles, "--wav", silent_wav)
        self.assertEqual(d.returncode, 0, d.stderr)
        data = self.read("silent.wav")
        self.assertEqual(data[:4], b"RIFF")
        self.assertEqual(data[8:16], b"WAVEfmt ")
        fmt_size, audio_fmt, channels, rate, byte_rate, block_align, bits = struct.unpack(
            "<IHHIIHH", data[16:36]
        )
        self.assertEqual((fmt_size, audio_fmt, channels, rate, byte_rate, block_align, bits),
                         (16, 1, 1, 48000, 96000, 2, 16))
        self.assertEqual(data[36:40], b"data")
        data_len = struct.unpack("<I", data[40:44])[0]
        self.assertEqual(len(data), 44 + data_len)
        samples = struct.unpack(f"<{data_len // 2}h", data[44:])
        expected_count = int(cycles * 48000 / NTSC_CPU_HZ)
        self.assertEqual(len(samples), expected_count)
        # At power-on, triangle's sequencer sits at step 0 (DAC output 15) while
        # pulse1/pulse2/noise/dmc are 0: exact NESdev tnd_out(15, 0, 0) ~= 8074.
        tnd_15 = 159.79 / (1.0 / (15.0 / 8227.0) + 100.0)
        pulse_15 = 95.88 / (8128.0 / 15.0 + 100.0)
        want_idle = int(tnd_15 * 32767)
        want_peak = int((tnd_15 + pulse_15) * 32767)
        self.assertTrue(all(abs(s - want_idle) <= 1 for s in samples),
                        f"expected constant ~{want_idle}, got [{min(samples)}, {max(samples)}]")

        tone_rom = self.write("tone.nes", pulse_tone_rom())
        tone_wav = os.path.join(self.dir.name, "tone.wav")
        d = ratnes("run", tone_rom, "--cycles", cycles, "--wav", tone_wav)
        self.assertEqual(d.returncode, 0, d.stderr)
        tdata = self.read("tone.wav")
        tlen = struct.unpack("<I", tdata[40:44])[0]
        tsamples = struct.unpack(f"<{tlen // 2}h", tdata[44:])
        self.assertLessEqual(abs(min(tsamples) - want_idle), 2)
        self.assertLessEqual(abs(max(tsamples) - want_peak), 2)

    def test_movie_inputs_arrive_in_right_frames_and_stops_at_end(self):
        rom_bytes = controller_log_rom()
        rom_path = self.write("pad.nes", rom_bytes)
        # Frames 0,1 are warmup/init; loop polls on frame 2, 3, 4, 5, 6.
        frames = [
            "f . ........ -",  # frame 0
            "f . ........ -",  # frame 1
            "f . .......A -",  # frame 2 -> A
            "f . ........ -",  # frame 3 -> .
            "f . .......A -",  # frame 4 -> A
            "f . .......A -",  # frame 5 -> A
            "f . ........ -",  # frame 6 -> .
        ]
        mov_path = self.write("pad.rnm", make_rnm(rom_bytes, frames))
        done = ratnes("run", rom_path, "--movie", mov_path, "--screen", "--time")
        self.assertEqual(done.returncode, 0, done.stderr)
        text = done.stdout.decode()
        self.assertNotIn("sync", text.lower())
        lines = text.splitlines()
        self.assertEqual(lines[0][:5], "A.AA.")
        kv = parse_kv("\n".join(lines[30:]).encode())
        self.assertEqual(kv["frames"], "7")

    def test_record_then_replay_matches_hash(self):
        rom_bytes = controller_log_rom()
        rom_path = self.write("rec.nes", rom_bytes)
        in_frames = [
            "f . ........ -",
            "f . ........ -",
            "f . .......A -",
            "f . ........ -",
            "f . .......A -",
        ]
        in_mov = self.write("in.rnm", make_rnm(rom_bytes, in_frames))
        rec_mov = os.path.join(self.dir.name, "out.rnm")

        d1 = ratnes("run", rom_path, "--movie", in_mov, "--hash", "--record", rec_mov)
        self.assertEqual(d1.returncode, 0, d1.stderr)
        h1 = parse_hash_line(d1.stdout.decode().strip())

        d2 = ratnes("run", rom_path, "--movie", rec_mov, "--hash")
        self.assertEqual(d2.returncode, 0, d2.stderr)
        h2 = parse_hash_line(d2.stdout.decode().strip())
        self.assertEqual(h1, h2)

        # Also works without --movie (empty inputs).
        rec_empty = os.path.join(self.dir.name, "empty.rnm")
        d3 = ratnes("run", rom_path, "--frames", 4, "--hash", "--record", rec_empty)
        self.assertEqual(d3.returncode, 0, d3.stderr)
        d4 = ratnes("run", rom_path, "--movie", rec_empty, "--hash")
        self.assertEqual(d4.returncode, 0, d4.stderr)
        self.assertEqual(parse_hash_line(d3.stdout.decode().strip()),
                         parse_hash_line(d4.stdout.decode().strip()))

    def test_rom_hash_mismatch_refused_unless_force(self):
        rom_bytes = solid_color_rom(0x12)
        rom_path = self.write("real.nes", rom_bytes)
        bad_sha = "00" * 32
        rnm_path = self.write(
            "bad_sha.rnm",
            "\n".join([
                "rnm 1",
                f"rom-sha256 {bad_sha}",
                "region ntsc",
                "power-on.ram fill:00",
                "power-on.alignment 0",
                "port0 gamepad",
                "port1 none",
                "port2 none",
                "f . ........ -",
            ]).encode() + b"\n",
        )
        refused = ratnes("run", rom_path, "--movie", rnm_path)
        self.assertNotEqual(refused.returncode, 0)
        forced = ratnes("run", rom_path, "--movie", rnm_path, "--force")
        self.assertEqual(forced.returncode, 0, forced.stderr)

        bad_b64 = base64.b64encode(b"\x11" * 16).decode("ascii")
        fm2_bad = self.write(
            "bad_md5.fm2",
            f"version 3\nromChecksum base64:{bad_b64}\nport0 1\nport1 0\nport2 0\n|0|........|||\n|0|........|||\n".encode(),
        )
        refused_fm2 = ratnes("run", rom_path, "--movie", fm2_bad)
        self.assertNotEqual(refused_fm2.returncode, 0)
        forced_fm2 = ratnes("run", rom_path, "--movie", fm2_bad, "--force")
        self.assertEqual(forced_fm2.returncode, 0, forced_fm2.stderr)
        self.assertNotIn(b"sync", forced_fm2.stdout.lower())

        good_b64 = base64.b64encode(prg_chr_md5(rom_bytes)).decode("ascii")
        fm2_good = self.write(
            "good_md5.fm2",
            f"version 3\nromChecksum base64:{good_b64}\nport0 1\nport1 0\nport2 0\n|0|........|||\n|0|........|||\n".encode(),
        )
        ok_fm2 = ratnes("run", rom_path, "--movie", fm2_good)
        self.assertEqual(ok_fm2.returncode, 0, ok_fm2.stderr)
        self.assertNotIn(b"sync", ok_fm2.stdout.lower())

    def test_fm2_playback_drops_lead_frame_and_reports_count(self):
        rom_bytes = controller_log_rom()
        rom_path = self.write("fm2pad.nes", rom_bytes)
        b64 = base64.b64encode(prg_chr_md5(rom_bytes)).decode("ascii")
        fm2_lines = [
            "version 3",
            f"romChecksum base64:{b64}",
            "port0 1",
            "port1 0",
            "port2 0",
            "|2|........|||",  # power-on lead frame: dropped
            "|0|........|||",  # our frame 0
            "|0|........|||",  # our frame 1
            "|0|.......A|||",  # our frame 2 -> A
            "|0|........|||",  # our frame 3 -> .
            "|0|.......A|||",  # our frame 4 -> A
        ]
        fm2_path = self.write("fm2pad.fm2", ("\n".join(fm2_lines) + "\n").encode())
        done = ratnes("run", rom_path, "--movie", fm2_path, "--screen", "--time")
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = done.stdout.decode().splitlines()
        self.assertEqual(lines[0][:3], "A.A")
        kv = parse_kv("\n".join(lines[30:]).encode())
        self.assertEqual(kv["frames"], "5")

    def test_peek_ram_and_refusals(self):
        code = bytearray()
        code.extend((0xA9, 0x02, 0x8D, 0x70, 0x07))  # STA $0770
        code.extend((0xA9, 0x07, 0x8D, 0x5F, 0x07))  # STA $075F
        code.extend((0xA9, 0xAB, 0x85, 0x10))        # STA $10
        spin(code)
        rom_path = self.write("peek.nes", make_rom(code))
        done = ratnes("run", rom_path, "--cycles", 200, "--peek", "0770,075f,0010")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            done.stdout.decode(),
            "peek 0770=02\npeek 075F=07\npeek 0010=AB\n",
        )
        for bad in ("0800", "FFFF", "0770,0800", "", "zzzz", "0770,"):
            d = ratnes("run", rom_path, "--cycles", 10, "--peek", bad)
            self.assertNotEqual(d.returncode, 0, f"--peek {bad!r} should be refused")

    def test_trace_has_one_line_per_instruction_across_a_dma(self):
        # The fetch that follows a write to $4014 is held for the 513 or 514
        # cycles of the OAM DMA: it is one instruction, and one trace line.
        rom_path = self.write("dma.nes", oam_dma_rom())
        done = ratnes("run", rom_path, "--cycles", 700, "--trace")
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = [l for l in done.stdout.decode().splitlines() if " CYC:" in l]
        pcs = [l.split()[0] for l in lines]
        cycles = [int(l.rsplit("CYC:", 1)[1]) for l in lines]
        # SEI, CLD, LDA #, STA $4014, LDX #, then the spin loop.
        self.assertEqual(pcs[:5], ["8000", "8001", "8002", "8004", "8007"])
        self.assertEqual(pcs.count("8007"), 1)
        # The DMA is charged to the instruction after the write.
        self.assertIn(cycles[5] - cycles[4], (2 + 513, 2 + 514))
        # No two lines in a row are for the same cycle count apart by one
        # with the same program counter: that was the stall being repeated.
        for a, b in zip(lines, lines[1:]):
            pa, pb = a.split()[0], b.split()[0]
            ca, cb = int(a.rsplit("CYC:", 1)[1]), int(b.rsplit("CYC:", 1)[1])
            self.assertFalse(pa == pb and cb - ca == 1, (a, b))

    def test_lag_frames_and_exact_time(self):
        idle_rom = self.write("idle.nes", make_rom(b"\x4C\x00\x80"))
        d_idle = ratnes("run", idle_rom, "--frames", 5, "--time")
        self.assertEqual(d_idle.returncode, 0, d_idle.stderr)
        kv = parse_kv(d_idle.stdout)
        self.assertEqual(kv["frames"], "5")
        self.assertEqual(kv["lag"], "5")

        poll_rom = self.write("poll.nes", always_poll_rom())
        d_poll = ratnes("run", poll_rom, "--frames", 5, "--time")
        self.assertEqual(d_poll.returncode, 0, d_poll.stderr)
        pkv = parse_kv(d_poll.stdout)
        self.assertEqual(pkv["frames"], "5")
        self.assertEqual(pkv["lag"], "0")

        cycles = 12345
        d_cyc = ratnes("run", idle_rom, "--cycles", cycles, "--time")
        self.assertEqual(d_cyc.returncode, 0, d_cyc.stderr)
        ckv = parse_kv(d_cyc.stdout)
        self.assertEqual(ckv["cycles"], str(cycles))
        master = cycles * 12
        self.assertEqual(ckv["master"], str(master))
        exact_frac = Fraction(master, 1) / NTSC_HZ
        secs = int(exact_frac)
        rem = exact_frac - secs
        if rem == 0:
            want_exact = f"{secs} + 0/1 s"
        else:
            want_exact = f"{secs} + {rem.numerator}/{rem.denominator} s"
        self.assertEqual(ckv["exact"], want_exact)
        ms = int(rem * 1000)
        self.assertEqual(ckv["time"], f"0:00:{secs:02d}.{ms:03d}")

    def test_rnm_power_on_magic_keys_and_defaults(self):
        base = "\n".join([
            "rnm 1",
            "region ntsc",
            "power-on.ram fill:00",
            "power-on.alignment 0",
            "port0 gamepad",
            "port1 none",
            "port2 none",
        ]) + "\n"
        p_def = self.write("def.rnm", base.encode())
        info = ratnes("movie", "info", p_def)
        self.assertEqual(info.returncode, 0, info.stderr)
        kv = parse_kv(info.stdout)
        self.assertEqual(kv["power-on.ane-magic"], "ee")
        self.assertEqual(kv["power-on.lxa-magic"], "ff")

        # Default values are omitted on write.
        p_out = os.path.join(self.dir.name, "def_out.rnm")
        self.assertEqual(ratnes("movie", "convert", p_def, p_out).returncode, 0)
        self.assertNotIn(b"ane-magic", self.read("def_out.rnm"))
        self.assertNotIn(b"lxa-magic", self.read("def_out.rnm"))

        # Non-default values round-trip and refuse bad inputs.
        custom = base + "power-on.ane-magic aa\npower-on.lxa-magic 55\n"
        p_cus = self.write("cus.rnm", custom.encode())
        cinfo = ratnes("movie", "info", p_cus)
        self.assertEqual(cinfo.returncode, 0, cinfo.stderr)
        ckv = parse_kv(cinfo.stdout)
        self.assertEqual(ckv["power-on.ane-magic"], "aa")
        self.assertEqual(ckv["power-on.lxa-magic"], "55")
        p_cus_out = os.path.join(self.dir.name, "cus_out.rnm")
        self.assertEqual(ratnes("movie", "convert", p_cus, p_cus_out).returncode, 0)
        text = self.read("cus_out.rnm").decode()
        self.assertIn("power-on.ane-magic aa\n", text)
        self.assertIn("power-on.lxa-magic 55\n", text)

        for bad in ("power-on.ane-magic zz\n", "power-on.lxa-magic 1\n",
                    "power-on.ane-magic ee\npower-on.ane-magic ff\n"):
            bp = self.write("bad_magic.rnm", (base + bad).encode())
            bd = ratnes("movie", "info", bp)
            self.assertNotEqual(bd.returncode, 0)
            self.assertGreaterEqual(bd.returncode, 0)

        # Verify magic values actually reach Nes::power_on during playback.
        for opcode, key in ((0xAB, "power-on.lxa-magic"), (0x8B, "power-on.ane-magic")):
            rom_bytes = magic_rom(opcode)
            rp = self.write(f"mag_{opcode:x}.nes", rom_bytes)
            m_a = self.write(
                f"mag_{opcode:x}_a.rnm",
                make_rnm(rom_bytes, ["f . ........ -"] * 4, [f"{key} 41"]),
            )
            m_b = self.write(
                f"mag_{opcode:x}_b.rnm",
                make_rnm(rom_bytes, ["f . ........ -"] * 4, [f"{key} 42"]),
            )
            da = ratnes("run", rp, "--movie", m_a, "--screen")
            db = ratnes("run", rp, "--movie", m_b, "--screen")
            self.assertEqual(da.returncode, 0, da.stderr)
            self.assertEqual(db.returncode, 0, db.stderr)
            self.assertTrue(da.stdout.decode().startswith("A"), f"opcode {opcode:#x} A")
            self.assertTrue(db.stdout.decode().startswith("B"), f"opcode {opcode:#x} B")

    def test_host_screen_classifier(self):
        self.assertEqual(host_screen.classify_screen(0, b"....$01....\n"), "pass")
        self.assertEqual(host_screen.classify_screen(0, b"....$06....\n"), "fail $06")
        self.assertEqual(host_screen.classify_screen(0, b"..TEST..PASSED..\n"), "pass")
        self.assertEqual(
            host_screen.classify_screen(0, b"..MY TEST..\n..FAILED #3..\n"),
            "fail MY TEST | FAILED #3",
        )
        self.assertEqual(host_screen.classify_screen(-4, b""), "crash")
        self.assertTrue(host_screen.classify_screen(0, b"....\n").startswith("error "))
        self.assertTrue(host_screen.classify_screen(0, b"..HELLO WORLD..\n").startswith("error "))
        self.assertTrue(host_screen.classify_screen(1, b"PASSED\n").startswith("error "))

        # Documented CRC outputs for dmc_dma_during_read4.
        self.assertEqual(
            host_screen.classify_screen(
                0, b"11 22\n5E3DF9C4\n", rel="dmc_dma_during_read4/dma_2007_read.nes"
            ),
            "pass",
        )
        self.assertTrue(
            host_screen.classify_screen(
                0, b"22 33\nD84F6815\n", rel="dmc_dma_during_read4/double_2007_read.nes"
            ).startswith("fail ")
        )
        # blargg_nes_cpu_test5 checks All tests complete with no failed opcode lines.
        cpu5_ok = (
            b"Running tests...\n---\n01-implied\n02-immediate\n---\nAll tests complete\n"
        )
        self.assertEqual(
            host_screen.classify_screen(0, cpu5_ok, rel="blargg_nes_cpu_test5/cpu.nes"),
            "pass",
        )
        cpu5_bad = (
            b"Running tests...\n---\n01-implied\n09 ORA #n\n---\nAll tests complete\n"
        )
        self.assertTrue(
            host_screen.classify_screen(0, cpu5_bad, rel="blargg_nes_cpu_test5/cpu.nes").startswith("fail ")
        )
        # read_joy3 conflict/error counters (trailing '-' tolerated on scrolling screen).
        self.assertEqual(
            host_screen.classify_screen(0, b"Conflicts: 50/1000-\n", rel="read_joy3/count_errors.nes"),
            "pass",
        )
        self.assertEqual(
            host_screen.classify_screen(0, b"Errors: 10/1000\n", rel="read_joy3/count_errors_fast.nes"),
            "pass",
        )
        self.assertTrue(
            host_screen.classify_screen(0, b"Errors: 0/1000\n", rel="read_joy3/count_errors_fast.nes").startswith("fail ")
        )
        # nestest checks every menu line reports OK.
        nt_lines = "\n".join([f"  OK Test {i}" for i in range(10)] + ["Start: run test"]) + "\n"
        self.assertEqual(
            host_screen.classify_screen(0, nt_lines.encode(), rel="other/nestest.nes"),
            "pass",
        )
        nt_bad = nt_lines.replace("OK Test 3", "04 Test 3")
        self.assertTrue(
            host_screen.classify_screen(0, nt_bad.encode(), rel="other/nestest.nes").startswith("fail ")
        )


class OnscreenMatrix(unittest.TestCase):
    def test_onscreen_file_is_sorted_and_well_formed(self):
        entries = host_screen.load_expected()
        self.assertTrue(entries, "tests/expected/onscreen.txt is empty")
        rels = [rel for rel, _ in entries]
        self.assertEqual(rels, sorted(rels), "tests/expected/onscreen.txt must be sorted")
        for rel, outcome in entries:
            with self.subTest(rom=rel):
                self.assertTrue(
                    outcome == "pass" or outcome == "crash" or outcome.startswith("fail "),
                    f"{rel}: unexpected outcome {outcome!r}",
                )

    def test_onscreen_rom_outcomes_match_expected(self):
        entries = host_screen.load_expected()
        only = [part for part in os.environ.get("RATNES_BLARGG_ONLY", "").split(",") if part]
        if only:
            entries = [entry for entry in entries if any(entry[0].startswith(part) for part in only)]
        jobs = []
        for rel, want in entries:
            path = need(self, "nes-test-roms", *rel.split("/"))
            jobs.append((rel, path, want, host_screen.frames_for(rel)))

        workers = min(2, os.cpu_count() or 1)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(
                pool.map(
                    lambda job: (
                        job[0],
                        job[2],
                        host_screen.run_rom(job[1], job[3], rel=job[0]),
                    ),
                    jobs,
                )
            )

        for rel, want, res in results:
            with self.subTest(rom=rel):
                got = res["outcome"]
                self.assertEqual(got, want, f"{rel}: expected {want!r}, got {got!r}")


class PictureMatrix(unittest.TestCase):
    def test_pictures_file_is_sorted_and_well_formed(self):
        entries = screen_pictures.load_expected()
        self.assertTrue(entries, "tests/expected/pictures.txt is empty")
        rels = [rel for rel, _, _ in entries]
        self.assertEqual(rels, sorted(rels), "tests/expected/pictures.txt must be sorted")
        for rel, outcome, rule in entries:
            with self.subTest(rom=rel):
                self.assertIn(rel, screen_pictures.CHECKS, f"{rel}: missing check function")
                self.assertTrue(
                    outcome == "pass" or outcome == "crash" or outcome.startswith("fail "),
                    f"{rel}: unexpected outcome {outcome!r}",
                )
                self.assertTrue(rule.strip(), f"{rel}: missing documented rule")

    def test_picture_rom_outcomes_match_expected(self):
        entries = screen_pictures.load_expected()
        only = [part for part in os.environ.get("RATNES_BLARGG_ONLY", "").split(",") if part]
        if only:
            entries = [entry for entry in entries if any(entry[0].startswith(part) for part in only)]
        jobs = []
        for rel, want, _rule in entries:
            path = need(self, "nes-test-roms", *rel.split("/"))
            jobs.append((rel, path, want))

        workers = min(2, os.cpu_count() or 1)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(
                pool.map(lambda job: (job[0], job[2], screen_pictures.run_check(job[0], job[1])), jobs)
            )

        for rel, want, res in results:
            with self.subTest(rom=rel):
                got = res["outcome"]
                self.assertEqual(got, want, f"{rel}: expected {want!r}, got {got!r}")


class ScreenList(unittest.TestCase):
    def test_screen_file_accounts_for_every_unjudged_rom(self):
        onscreen = {rel for rel, _ in host_screen.load_expected()}
        pictures = {rel for rel, _, _ in screen_pictures.load_expected()}
        screen_path = host_screen.SCREEN_LIST_PATH
        with open(screen_path, encoding="utf-8") as source:
            lines = [raw.rstrip("\n") for raw in source if raw.strip()]
        self.assertEqual(lines, sorted(lines, key=lambda l: l.partition("\t")[0]), "tests/expected/screen.txt must be sorted")
        seen = set()
        for line in lines:
            rel, sep, comment = line.partition("\t")
            with self.subTest(rom=rel):
                self.assertNotIn(rel, seen, f"{rel}: duplicate entry in screen.txt")
                seen.add(rel)
                if rel in onscreen or rel in pictures:
                    self.assertFalse(sep, f"{rel}: judged in onscreen.txt or pictures.txt, so it needs no reason here")
                else:
                    self.assertTrue(
                        sep and comment.startswith("# ") and len(comment) > 2,
                        f"{rel}: unjudged ROM in screen.txt must have a '\\t# reason' comment",
                    )
        for rel in sorted(onscreen | pictures):
            self.assertIn(rel, seen, f"{rel}: judged from its screen, so screen.txt must list it")


if __name__ == "__main__":
    unittest.main()
