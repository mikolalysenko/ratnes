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
import subprocess
import tempfile
import unittest
import zlib

from harness import RATNES, ines, need, ratnes
import host_screen
import screen_pictures
import audio_checks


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


def make_rnm(rom_bytes, frames, extra_headers=None, ram="fill:00", alignment=0, events=None,
             port0="gamepad", port1="none", port2="none", region="ntsc"):
    lines = [
        "rnm 1",
        f"rom-sha256 {hashlib.sha256(rom_bytes).hexdigest()}",
        f"region {region}",
        f"power-on.ram {ram}",
        f"power-on.alignment {alignment}",
        f"port0 {port0}",
        f"port1 {port1}",
        f"port2 {port2}",
    ]
    if extra_headers:
        lines.extend(extra_headers)
    lines.extend(frames)
    if events:
        lines.extend(events)
    return ("\n".join(lines) + "\n").encode("utf-8")


def region_counter_rom(ines_byte9=0, nes2_byte12=None):
    """Counts loop iterations between vblank 1 and vblank 2 into 16-bit $00/$01.
    NTSC (~29781 cycles), PAL (~33248 cycles), and Dendy (~35464 cycles) produce
    strictly increasing, well-separated counts."""
    code = bytearray()
    code.extend((0x78,))             # SEI
    code.extend((0x2C, 0x02, 0x20))  # BIT $2002 (clear stale vblank)
    wait_vbl(code)                   # align to vblank 1
    code.extend((0xA9, 0x00, 0x85, 0x00, 0x85, 0x01))  # clear $00/$01
    count_addr = 0x8000 + len(code)
    code.extend((0xE6, 0x00))        # INC $00
    code.extend((0xD0, 0x02))        # BNE no_hi
    code.extend((0xE6, 0x01))        # INC $01
    code.extend((0x2C, 0x02, 0x20))  # no_hi: BIT $2002
    rel = count_addr - (0x8000 + len(code) + 2)
    code.extend((0x10, rel & 0xFF))  # BPL count
    spin(code)
    rom = bytearray(make_rom(code))
    if nes2_byte12 is not None:
        rom[7] = (rom[7] & 0xF3) | 0x08
        rom[12] = nes2_byte12
    else:
        rom[9] = ines_byte9
    return bytes(rom)


def two_reads_rom():
    """Holds controller strobe high and reads $4016 twice with a known gap.
    Power-on reset occupies cycles 0..6; first opcode fetch at $8000 is cycle 7.
      $8000: LDA #$01      (cycles 7..8)
      $8002: STA $4016     (cycles 9..12)
      $8005: NOP; NOP      (cycles 13..16) -> out_strobe is guaranteed high
      $8007: LDA $4016     (cycles 17..20) -> READ #1 bus access on cycle 20
      $800A: STA $00       (cycles 21..23)
      $800C: 5 x NOP       (cycles 24..33)
      $8011: LDA $4016     (cycles 34..37) -> READ #2 bus access on cycle 37
      $8014: STA $01       (cycles 38..40)
      $8016: JMP $8016
    """
    code = bytearray()
    code.extend((0xA9, 0x01))        # LDA #$01
    code.extend((0x8D, 0x16, 0x40))  # STA $4016
    code.extend((0xEA, 0xEA))        # NOP; NOP
    code.extend((0xAD, 0x16, 0x40))  # LDA $4016 (read #1 on cycle 20)
    code.extend((0x85, 0x00))        # STA $00
    code.extend((0xEA,) * 5)         # 5 NOPs (10 cycles)
    code.extend((0xAD, 0x16, 0x40))  # LDA $4016 (read #2 on cycle 37)
    code.extend((0x85, 0x01))        # STA $01
    spin(code)
    return make_rom(code)


def reset_probe_rom():
    """Distinguishes power-on (RAM cleared) from soft reset (RAM preserved).
    If $10 != $5A: stores $5A -> $10, $33 -> $11, increments $12 (boot count).
    If $10 == $5A: leaves $11 intact, increments $12, stores $77 -> $14.
    """
    code = bytearray()
    code.extend((0xA5, 0x10))        # LDA $10
    code.extend((0xC9, 0x5A))        # CMP #$5A
    code.extend((0xF0, 0x0A))        # BEQ warm (+10 bytes)
    # Cold boot:
    code.extend((0xA9, 0x5A, 0x85, 0x10))  # STA $10
    code.extend((0xA9, 0x33, 0x85, 0x11))  # STA $11
    code.extend((0xE6, 0x12))              # INC $12
    code.extend((0xD0, 0x06))              # BNE done (+6 bytes, always taken since $12 >= 1)
    # Warm boot (soft reset):
    code.extend((0xE6, 0x12))              # INC $12
    code.extend((0xA9, 0x77, 0x85, 0x14))  # STA $14
    # done:
    spin(code)
    return make_rom(code)


def parse_peeks(stdout_bytes):
    out = {}
    for line in stdout_bytes.decode("utf-8").splitlines():
        if line.startswith("peek "):
            k, v = line[5:].split("=", 1)
            out[k] = int(v, 16)
    return out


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

    def test_an_image_for_another_machine_is_named(self):
        """https://www.nesdev.org/wiki/NES_2.0#Extended_Console_Type"""
        for flags7, kind, words in ((0x0B, 6, b"made for a VT02"), (0x0B, 12, b"Famicom Network System"), (0x08, 6, None), (0x0B, 0, None)):
            image = bytearray(ines(b"\x4C\x00\x80"))
            image[7], image[13] = flags7, kind
            with tempfile.TemporaryDirectory() as folder:
                path = os.path.join(folder, "m.nes")
                with open(path, "wb") as f:
                    f.write(image)
                res = ratnes("run", path, "--frames", 1)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(words is None or words in res.stderr, True, res.stderr)
            self.assertEqual(b"made for" in res.stderr, words is not None, res.stderr)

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
        d = ratnes("run", silent_rom, "--cycles", cycles, "--wav", silent_wav, "--sound-filter", "none")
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
        d = ratnes("run", tone_rom, "--cycles", cycles, "--wav", tone_wav, "--sound-filter", "none")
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

    def test_midframe_event_exact_cycle_both_sides(self):
        rom_bytes = two_reads_rom()
        rom_path = self.write("two_reads.nes", rom_bytes)

        # Press A between reads (at cycle 21) -> read #1 sees 0, read #2 sees 1.
        for ev_cyc, want in ((21, (0, 1)), (37, (0, 1)), (38, (0, 0)), (20, (1, 1))):
            mov = self.write(
                f"ev_{ev_cyc}.rnm",
                make_rnm(rom_bytes, ["f . ........ -"], events=[f"e {ev_cyc} . .......A ........"]),
            )
            done = ratnes("run", rom_path, "--movie", mov, "--peek", "0000,0001")
            self.assertEqual(done.returncode, 0, done.stderr)
            peeks = parse_peeks(done.stdout)
            got = (peeks["0000"] & 1, peeks["0001"] & 1)
            self.assertEqual(got, want, f"press A at cycle {ev_cyc}: got {got}, want {want}")

        # Release A (held on frame 0) at read #2 cycle (37) vs one cycle past (38).
        for ev_cyc, want in ((37, (1, 0)), (38, (1, 1)), (20, (0, 0))):
            mov = self.write(
                f"rel_{ev_cyc}.rnm",
                make_rnm(rom_bytes, ["f . .......A -"], events=[f"e {ev_cyc} . ........ ........"]),
            )
            done = ratnes("run", rom_path, "--movie", mov, "--peek", "0000,0001")
            self.assertEqual(done.returncode, 0, done.stderr)
            peeks = parse_peeks(done.stdout)
            got = (peeks["0000"] & 1, peeks["0001"] & 1)
            self.assertEqual(got, want, f"release A at cycle {ev_cyc}: got {got}, want {want}")

    def test_midframe_reset_event_preserves_ram_and_pins_cycle(self):
        rom_bytes = reset_probe_rom()
        rom_path = self.write("rst.nes", rom_bytes)

        # Single mid-frame Reset pulse: RAM ($10/$11) preserved, reset vector re-entered.
        mov = self.write(
            "rst.rnm",
            make_rnm(
                rom_bytes,
                ["f . ........ -"],
                events=[
                    "e 100 r ........ ........",
                    "e 101 . ........ ........",
                ],
            ),
        )
        done = ratnes("run", rom_path, "--movie", mov, "--peek", "0010,0011,0012,0014")
        self.assertEqual(done.returncode, 0, done.stderr)
        p = parse_peeks(done.stdout)
        self.assertEqual((p["0010"], p["0011"], p["0012"], p["0014"]), (0x5A, 0x33, 2, 0x77))

        # Exact cycle of reset vector fetch: edge sampled end of cycle 100,
        # 7-cycle reset sequence on 101..107, first opcode fetch at $8000 on cycle 108.
        tr = ratnes("run", rom_path, "--movie", mov, "--cycles", 130, "--trace")
        self.assertEqual(tr.returncode, 0, tr.stderr)
        entries = [
            int(line.rsplit("CYC:", 1)[1])
            for line in tr.stdout.decode().splitlines()
            if line.startswith("8000  ")
        ]
        self.assertEqual(entries, [7, 108])

        # Holding Reset continuously without releasing does NOT re-trigger on a second 'r' event.
        mov_held = self.write(
            "rst_held.rnm",
            make_rnm(
                rom_bytes,
                ["f . ........ -"],
                events=[
                    "e 100 r ........ ........",
                    "e 200 r ........ ........",
                ],
            ),
        )
        d_held = ratnes("run", rom_path, "--movie", mov_held, "--peek", "0012,0014")
        self.assertEqual(d_held.returncode, 0, d_held.stderr)
        ph = parse_peeks(d_held.stdout)
        self.assertEqual((ph["0012"], ph["0014"]), (2, 0x77))

        # Releasing between two 'r' events DOES trigger a second reset.
        mov_twice = self.write(
            "rst_twice.rnm",
            make_rnm(
                rom_bytes,
                ["f . ........ -"],
                events=[
                    "e 100 r ........ ........",
                    "e 120 . ........ ........",
                    "e 200 r ........ ........",
                ],
            ),
        )
        d_twice = ratnes("run", rom_path, "--movie", mov_twice, "--peek", "0012,0014")
        self.assertEqual(d_twice.returncode, 0, d_twice.stderr)
        pt = parse_peeks(d_twice.stdout)
        self.assertEqual((pt["0012"], pt["0014"]), (3, 0x77))

    def test_midframe_power_and_rp_events(self):
        rom_bytes = reset_probe_rom()
        rom_path = self.write("pwr.nes", rom_bytes)

        for name, flags in (("pwr", "p"), ("rp", "rp")):
            mov = self.write(
                f"{name}.rnm",
                make_rnm(
                    rom_bytes,
                    ["f . ........ -", "f . ........ -"],
                    events=[f"e 100 {flags} ........ ........"],
                ),
            )
            done = ratnes(
                "run", rom_path, "--movie", mov,
                "--peek", "0010,0011,0012,0014", "--time",
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            p = parse_peeks(done.stdout)
            # Power cycle cleared RAM to $00, so boot count is 1 (cold boot, not warm).
            self.assertEqual((p["0010"], p["0011"], p["0012"], p["0014"]), (0x5A, 0x33, 1, 0x00))
            kv = parse_kv(
                "\n".join(l for l in done.stdout.decode().splitlines() if ": " in l).encode()
            )
            self.assertEqual(kv["frames"], "2")
            self.assertGreater(int(kv["cycles"]), 30000)

        # Verify trace shows reset vector re-fetch right after power cycle at cycle 100.
        mov_p = self.write(
            "pwr_tr.rnm",
            make_rnm(rom_bytes, ["f . ........ -"], events=["e 100 p ........ ........"]),
        )
        tr = ratnes("run", rom_path, "--movie", mov_p, "--cycles", 130, "--trace")
        self.assertEqual(tr.returncode, 0, tr.stderr)
        entries = [
            int(line.rsplit("CYC:", 1)[1])
            for line in tr.stdout.decode().splitlines()
            if line.startswith("8000  ")
        ]
        # Second boot resets nes.counters.cycles to 0 at total cycle 100, so trace prints CYC:7 twice.
        self.assertEqual(entries, [7, 7])

    def test_record_then_replay_with_events_and_pure_event_movie(self):
        rom_bytes = two_reads_rom()
        rom_path = self.write("rec_ev.nes", rom_bytes)

        # 1. Mixed movie (f lines + e lines) round-trip identity.
        mixed = self.write(
            "mixed.rnm",
            make_rnm(
                rom_bytes,
                ["f . ........ -", "f . ........ -", "f . .......A -"],
                events=[
                    "e 37 . .......A ........",
                    "e 38 . ........ ........",
                    "e 30000 . .......A ........",
                ],
            ),
        )
        rec_mixed = os.path.join(self.dir.name, "rec_mixed.rnm")
        d1 = ratnes("run", rom_path, "--movie", mixed, "--hash", "--time",
                    "--peek", "0000,0001", "--record", rec_mixed)
        self.assertEqual(d1.returncode, 0, d1.stderr)
        d2 = ratnes("run", rom_path, "--movie", rec_mixed, "--hash", "--time",
                    "--peek", "0000,0001")
        self.assertEqual(d2.returncode, 0, d2.stderr)
        self.assertEqual(d1.stdout, d2.stdout)
        info = parse_kv(ratnes("movie", "info", rec_mixed).stdout)
        self.assertEqual(info["frames"], "3")
        self.assertEqual(info["events"], "3")
        self.assertEqual(info["replayable"], "yes")

        # 2. Pure-event movie (no f lines): runs through last_event.cycle + 1 and round-trips.
        pure = self.write(
            "pure.rnm",
            make_rnm(
                rom_bytes,
                [],
                events=[
                    "e 21 . .......A ........",
                    "e 45 . ........ ........",
                ],
            ),
        )
        rec_pure = os.path.join(self.dir.name, "rec_pure.rnm")
        p1 = ratnes("run", rom_path, "--movie", pure, "--time",
                    "--peek", "0000,0001", "--record", rec_pure)
        self.assertEqual(p1.returncode, 0, p1.stderr)
        p1_kv = parse_kv("\n".join(l for l in p1.stdout.decode().splitlines() if ": " in l).encode())
        self.assertEqual(p1_kv["cycles"], "46")
        self.assertEqual(p1_kv["frames"], "0")
        p1_peeks = parse_peeks(p1.stdout)
        self.assertEqual((p1_peeks["0000"] & 1, p1_peeks["0001"] & 1), (0, 1))

        p2 = ratnes("run", rom_path, "--movie", rec_pure, "--time", "--peek", "0000,0001")
        self.assertEqual(p2.returncode, 0, p2.stderr)
        self.assertEqual(p1.stdout, p2.stdout)
        pinfo = parse_kv(ratnes("movie", "info", rec_pure).stdout)
        self.assertEqual(pinfo["frames"], "0")
        self.assertEqual(pinfo["events"], "2")

        # Pure-event movie holds input across frame boundaries (no f line to reset it).
        ctrl_bytes = controller_log_rom()
        ctrl_path = self.write("ctrl_pure.nes", ctrl_bytes)
        pure_hold = self.write(
            "pure_hold.rnm",
            make_rnm(
                ctrl_bytes,
                [],
                events=[
                    "e 10 . .......A ........",
                    "e 190000 . ........ ........",
                ],
            ),
        )
        ph = ratnes("run", ctrl_path, "--movie", pure_hold, "--frames", 6, "--screen")
        self.assertEqual(ph.returncode, 0, ph.stderr)
        # Frames 2, 3, 4, 5 all see A held across frame boundaries.
        self.assertEqual(ph.stdout.decode().splitlines()[0][:4], "AAAA")

    def test_events_after_last_frame_not_reached_unless_extended(self):
        rom_bytes = controller_log_rom()
        rom_path = self.write("after.nes", rom_bytes)
        # Frames 0..2 end at cycle ~86954; event at 90000 is inside frame 3.
        mov = self.write(
            "after.rnm",
            make_rnm(
                rom_bytes,
                ["f . ........ -"] * 3,
                events=["e 90000 . .......A ........"],
            ),
        )
        rec = os.path.join(self.dir.name, "after_rec.rnm")
        d1 = ratnes("run", rom_path, "--movie", mov, "--time", "--record", rec)
        self.assertEqual(d1.returncode, 0, d1.stderr)
        kv = parse_kv(d1.stdout)
        self.assertEqual(kv["frames"], "3")
        info = parse_kv(ratnes("movie", "info", rec).stdout)
        self.assertEqual(info["events"], "0")

        # Without --frames 4, the event is not reached so press:A does not fire.
        miss = ratnes("run", rom_path, "--movie", mov, "--split", "a=press:A")
        self.assertNotEqual(miss.returncode, 0)
        self.assertIn(b"did not occur", miss.stderr)

        # With --frames 4, frame 3 runs and event at cycle 90000 takes effect.
        d2 = ratnes("run", rom_path, "--movie", mov, "--frames", 4, "--split", "a=press:A")
        self.assertEqual(d2.returncode, 0, d2.stderr)
        self.assertIn(b"split a at=start frame=3 ", d2.stdout)

    def test_movie_refusals_report_feature_and_line_number(self):
        rom_bytes = solid_color_rom(0x12)
        rom_path = self.write("refuse.nes", rom_bytes)
        sha = hashlib.sha256(rom_bytes).hexdigest()

        def rnm(extra_hdrs=(), body=("f . ........ -",), p0="gamepad", p1="none", p2="none"):
            lines = [
                "rnm 1",
                f"rom-sha256 {sha}",
                "region ntsc",
                "power-on.ram fill:00",
                "power-on.alignment 0",
                f"port0 {p0}",
                f"port1 {p1}",
                f"port2 {p2}",
            ]
            lines.extend(extra_hdrs)
            lines.extend(body)
            return ("\n".join(lines) + "\n").encode("utf-8")

        cases = [
            ("fourscore.rnm", rnm(extra_hdrs=["fourscore 1"], body=["f . ........ ........"]), 10, "fourscore"),
            ("fds.rnm", rnm(extra_hdrs=["fds 1"]), 9, "fds"),
            ("savestate.rnm", rnm(extra_hdrs=["savestate abcdef"]), 9, "savestate"),
            ("zapper.rnm", rnm(p1="zapper", body=["f . ........ -"]), 9, "zapper"),
            ("powerpad.rnm", rnm(p1="powerpad", body=["f . ........ -"]), 7, "powerpad"),
            ("arkanoid.rnm", rnm(p0="arkanoid", body=["f . - -"]), 6, "arkanoid"),
            ("other_p0.rnm", rnm(p0="other:99", body=["f . - -"]), 6, "other:99"),
            ("expansion.rnm", rnm(p2="other:2"), 8, "other:2"),
            ("fraw.rnm", rnm(body=["f . ........ -", "fraw 0 - - -"]), 10, "fraw"),
            ("extra_fds_ins.rnm", rnm(body=["f +04 ........ -"]), 9, "FDS disk insert"),
            ("extra_fds_sel.rnm", rnm(body=["f +08 ........ -"]), 9, "FDS disk select"),
            ("extra_vs_coin.rnm", rnm(body=["f +10 ........ -"]), 9, "VS coin"),
            ("extra_hdr_ram.rnm", rnm(extra_hdrs=["extra RAMInitOption 0"]), 9, "RAMInitOption"),
            ("extra_hdr_unk.rnm", rnm(extra_hdrs=["extra overclock 1"]), 9, "overclock"),
            ("ev_unplugged.rnm", rnm(body=["f . ........ -", "e 10 . ........ .......A"]), 10, "port1"),
        ]
        # FM2 refusal cases (including line number skipping lead frame).
        fm2_hdr = "version 3\nport0 1\nport1 0\nport2 0\n"
        cases.extend([
            ("fds.fm2", (fm2_hdr + "FDS 1\n").encode(), 5, "fds"),
            ("ss.fm2", (fm2_hdr + "savestate deadbeef\n").encode(), 5, "savestate"),
            ("unk.fm2", (fm2_hdr + "RAMInitOption 2\n").encode(), 5, "RAMInitOption"),
            ("coin.fm2", (fm2_hdr + "|0|........|||\n|16|........|||\n").encode(), 6, "VS coin"),
        ])

        for name, data, want_line, want_substr in cases:
            with self.subTest(movie=name):
                mp = self.write(name, data)
                run = ratnes("run", rom_path, "--movie", mp, "--force", "--hash")
                self.assertNotEqual(run.returncode, 0, f"{name} should be refused")
                self.assertEqual(run.stdout, b"", f"{name} ran or printed stdout before refusing")
                err = run.stderr.decode("utf-8").splitlines()
                self.assertEqual(len(err), 1, f"{name} stderr should be one line: {err!r}")
                self.assertIn(f"line {want_line}", err[0], err[0])
                self.assertIn(want_substr, err[0], err[0])

                info = ratnes("movie", "info", mp)
                self.assertEqual(info.returncode, 0, info.stderr)
                rep = parse_kv(info.stdout)["replayable"]
                if want_substr == "fds":
                    # Refused above because this game isn't on a disk, which `info` can't know.
                    self.assertEqual(rep, "with a disk")
                    continue
                self.assertTrue(rep.startswith(f"no (line {want_line}:"), rep)
                self.assertIn(want_substr, rep)

    def test_midframe_press_split_timing(self):
        rom_bytes = controller_log_rom()
        rom_path = self.write("split_ev.nes", rom_bytes)
        # Frames 0..8 (~29780 cycles/frame). Place 1-cycle mid-frame events at
        # known interior cycles: frame 4 ~= 130000, frame 5 ~= 160000,
        # frame 6 ~= 190000, frame 7 ~= 220000, frame 8 ~= 250000.
        frames = ["f . ........ -"] * 10
        frames[7] = "f . R....... -"
        frames[8] = "f . R....... -"
        events = [
            "e 130000 . ....T... ........",  # frame 4: 1-cycle Start -> counts
            "e 130001 . ........ ........",
            "e 160000 . ....T... ........",  # frame 5: overwritten at same cycle -> does NOT count
            "e 160000 . ........ ........",
            "e 190000 . ....T... ........",  # frame 6: 2nd rising edge of Start
            "e 190001 . ........ ........",
            "e 220000 . R......A ........",  # frame 7: R+A simultaneously for 1 cycle -> matches press:RA
            "e 220001 . R....... ........",
            "e 250000 . .......A ........",  # frame 8: A replaces R (never simultaneous) -> no press:RA
            "e 250001 . ........ ........",
        ]
        mov = self.write("split_ev.rnm", make_rnm(rom_bytes, frames, events=events))
        done = ratnes(
            "run", rom_path, "--movie", mov,
            "--split", "t1=press:T",
            "--split", "t2=press:T@2",
            "--split", "ra=press:RA",
            "--interval", "t1..t2",
        )
        self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
        lines = done.stdout.decode().splitlines()
        by_key = {}
        for line in lines:
            toks = line.split()
            by_key[toks[1]] = dict(t.split("=", 1) for t in toks[2:] if "=" in t)
        self.assertEqual((by_key["t1"]["at"], by_key["t1"]["frame"]), ("start", "4"))
        self.assertEqual(by_key["t1"]["master"], by_key["t1"]["start_master"])
        self.assertEqual((by_key["t2"]["at"], by_key["t2"]["frame"]), ("start", "6"))
        self.assertEqual((by_key["ra"]["at"], by_key["ra"]["frame"]), ("start", "7"))
        self.assertEqual(by_key["t1..t2"]["frames"], "2")

        # Confirm frame 8 did NOT produce a second rising edge of press:RA.
        miss = ratnes(
            "run", rom_path, "--movie", mov,
            "--split", "ra2=press:RA@2",
        )
        self.assertNotEqual(miss.returncode, 0)
        self.assertIn(b"did not occur", miss.stderr)

    def test_movie_without_events_matches_baseline_hash(self):
        rom_bytes = controller_log_rom()
        rom_path = self.write("base.nes", rom_bytes)
        frames = [
            "f . ........ -",
            "f . ........ -",
            "f . .......A -",
            "f . ........ -",
            "f . .......A -",
        ]
        mov = self.write("base.rnm", make_rnm(rom_bytes, frames))
        done = ratnes("run", rom_path, "--movie", mov, "--hash", "--time")
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = done.stdout.decode().splitlines()
        self.assertEqual(
            lines[0],
            "hash frame=5 cycles=146515 sha256=6d7bd1fa33ee71b2d2c4fc8062f6c4b09804b84449ff73a687fe7cfd568d0625",
        )
        kv = parse_kv("\n".join(lines[1:]).encode())
        self.assertEqual(kv["frames"], "5")
        self.assertEqual(kv["lag"], "2")
        self.assertEqual(kv["cycles"], "146515")
        self.assertEqual(kv["master"], "1758180")
        self.assertEqual(kv["time"], "0:00:00.081")
        self.assertEqual(kv["exact"], "0 + 322333/3937500 s")

    def _run_region_count(self, rom_path, *extra):
        done = ratnes("run", rom_path, "--frames", 3, "--peek", "0000,0001", *extra)
        self.assertEqual(done.returncode, 0, done.stderr)
        p = parse_peeks(done.stdout)
        return p["0000"] | (p["0001"] << 8)

    def test_region_cli_override_and_header_defaults(self):
        untagged = self.write("untagged.nes", region_counter_rom(ines_byte9=0))
        pal_hdr = self.write("pal_hdr.nes", region_counter_rom(ines_byte9=1))
        dendy_hdr = self.write("dendy_hdr.nes", region_counter_rom(nes2_byte12=3))

        c_default = self._run_region_count(untagged)
        c_ntsc = self._run_region_count(untagged, "--region", "ntsc")
        c_pal = self._run_region_count(untagged, "--region", "pal")
        c_dendy = self._run_region_count(untagged, "--region", "dendy")
        self.assertEqual(c_default, c_ntsc)
        self.assertLess(c_ntsc, c_pal)
        self.assertLess(c_pal, c_dendy)

        # Default follows clean iNES 1.0 PAL header and NES 2.0 Dendy header.
        self.assertEqual(self._run_region_count(pal_hdr), c_pal)
        self.assertEqual(self._run_region_count(dendy_hdr), c_dendy)

        # Unknown region name refused on run and pipe.
        bad_run = ratnes("run", untagged, "--frames", 1, "--region", "mars")
        self.assertNotEqual(bad_run.returncode, 0)
        self.assertIn(b"mars", bad_run.stderr)

        bad_pipe = ratnes("pipe", untagged, "--region", "mars")
        self.assertNotEqual(bad_pipe.returncode, 0)
        self.assertIn(b"mars", bad_pipe.stderr)

        # `ratnes info` still prints what the ROM header says.
        info = ratnes("info", untagged)
        self.assertEqual(info.returncode, 0, info.stderr)
        self.assertIn(b"ntsc", info.stdout.lower())

        # `ratnes pipe --region pal` greets as pal and keeps pal across power cycle.
        import subprocess
        from harness import RATNES
        mov = self.write(
            "pwr_pal.rnm",
            make_rnm(
                self.read("untagged.nes"),
                ["f . ........ -", "f p ........ -"],
                region="pal",
            ),
        )
        p = subprocess.run(
            [RATNES, "pipe", untagged, "--region", "pal", "--movie", mov],
            input=b"step_movie\nstep_movie\ntime\nquit\n",
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(p.returncode, 0, p.stderr)
        first_line = p.stdout.splitlines()[0].decode()
        self.assertEqual(first_line, "ok ratnes-pipe 1 pal 256 240 48000")
        # Power-cycled frame 0 runs at PAL master clock (scanline 241 * 341 * 5 = 410905,
        # CPU-cycle aligned to div 16 -> 410928; NTSC frame 0 would be ~328728).
        time_line = [l.decode() for l in p.stdout.splitlines() if l.startswith(b"ok time ")][0]
        master = int(time_line.split()[4])
        self.assertGreater(master, 400_000)
        self.assertEqual(master % 16, 0)

    def test_search_region_agrees_with_replay(self):
        # A free-running counter distinguishes the *first* PAL and NTSC
        # frame already. No timing assumptions about subsequent frames.
        image = make_rom(bytes([0xE6, 0x00, 0xD0, 0xFC, 0xE6, 0x01, 0x4C, 0, 0x80]))
        rom = self.write("clock.nes", image)
        frame = "f . ........ -"
        power = "f p ........ -"
        out = os.path.join(self.dir.name, "out.rnm")
        for frames in ([frame], [frame, power]):
            movie = self.write("pal.rnm", make_rnm(image, frames, region="pal"))
            for option, region in (((), "pal"), (("--region", "ntsc"), "ntsc"),
                                   (("--region", "dendy"), "dendy")):
                with self.subTest(frames=frames, option=option):
                    run = ratnes("run", rom, "--movie", movie, "--peek", "0000,0001", *option)
                    self.assertEqual(run.returncode, 0, run.stderr)
                    ram = parse_peeks(run.stdout)
                    if region in ("pal", "ntsc"):
                        self.assertEqual(ram["0001"], 12 if region == "pal" else 13)
                    base = ("search", rom, "--start-movie", movie, "--start-frames", len(frames),
                            "--buttons", "-", "--max-depth", 0, *option)
                    check = ratnes(*base, "--goal", f"eq:0001:{ram['0001']:02X}",
                                   "--write-movie", out)
                    self.assertEqual(check.returncode, 0, check.stderr + check.stdout)
                    self.assertIn(b"found depth 0 moves\n", check.stdout)
                    self.assertEqual(parse_kv(ratnes("movie", "info", out).stdout)["region"], region)
                    replay = ratnes("run", rom, "--movie", out, "--peek", "0000,0001")
                    self.assertEqual(replay.returncode, 0, replay.stderr)
                    self.assertEqual(parse_peeks(replay.stdout), ram)
                    if region == "pal":
                        neg = ratnes(*base, "--goal", "eq:0001:0D")
                        self.assertEqual(neg.returncode, 1, neg.stderr + neg.stdout)
                        self.assertIn(b"none within depth 0", neg.stdout)

    def test_search_region_mismatch_and_override(self):
        image = region_counter_rom(nes2_byte12=0)
        rom = self.write("tagged.nes", image)
        movie = self.write("other.rnm", make_rnm(image, ["f . ........ -"], region="pal"))
        out = os.path.join(self.dir.name, "corrected.rnm")
        base = ("search", rom, "--start-movie", movie, "--buttons", "-", "--max-depth", 0,
                "--goal", "eq:0001:00", "--write-movie", out)
        run = ratnes("run", rom, "--movie", movie)
        self.assertIn(b"does not match ROM header region", run.stderr)
        for extra in ((), ("--start-frames", 0)):
            bad = ratnes(*base, *extra)
            self.assertNotEqual(bad.returncode, 0)
            self.assertEqual(bad.stderr, run.stderr)
            self.assertFalse(os.path.exists(out))
        bad = ratnes(*base, "--region", "bad")
        self.assertNotEqual(bad.returncode, 0)
        self.assertFalse(os.path.exists(out))
        fixed = ratnes(*base, "--region", "ntsc")
        self.assertEqual(fixed.returncode, 0, fixed.stderr + fixed.stdout)
        self.assertEqual(parse_kv(ratnes("movie", "info", out).stdout)["region"], "ntsc")
        self.assertEqual(ratnes("run", rom, "--movie", out).returncode, 0)

    def test_movie_region_precedence_refusal_and_record_roundtrip(self):
        untagged_bytes = region_counter_rom(ines_byte9=0)
        ntsc_nes2_bytes = region_counter_rom(nes2_byte12=0)
        multi_nes2_bytes = region_counter_rom(nes2_byte12=2)
        pal_ines_bytes = region_counter_rom(ines_byte9=1)

        untagged = self.write("u.nes", untagged_bytes)
        ntsc_nes2 = self.write("n2_ntsc.nes", ntsc_nes2_bytes)
        multi_nes2 = self.write("n2_multi.nes", multi_nes2_bytes)
        pal_ines = self.write("pal_i.nes", pal_ines_bytes)

        c_ntsc = self._run_region_count(untagged, "--region", "ntsc")
        c_pal = self._run_region_count(untagged, "--region", "pal")

        # 1. PAL movie on untagged iNES 1.0 runs as PAL and --record writes `region pal`.
        mov_pal_u = self.write("pal_u.rnm", make_rnm(untagged_bytes, ["f . ........ -"] * 3, region="pal"))
        rec_pal = os.path.join(self.dir.name, "rec_pal.rnm")
        d1 = ratnes("run", untagged, "--movie", mov_pal_u, "--peek", "0000,0001", "--record", rec_pal)
        self.assertEqual(d1.returncode, 0, d1.stderr)
        p1 = parse_peeks(d1.stdout)
        self.assertEqual(p1["0000"] | (p1["0001"] << 8), c_pal)
        self.assertEqual(parse_kv(ratnes("movie", "info", rec_pal).stdout)["region"], "pal")
        # Replay recorded movie keeps PAL.
        d2 = ratnes("run", untagged, "--movie", rec_pal, "--peek", "0000,0001")
        self.assertEqual(d2.returncode, 0, d2.stderr)
        self.assertEqual(d1.stdout, d2.stdout)

        # 2. PAL movie on NES 2.0 multi-region image runs as PAL.
        mov_pal_m = self.write("pal_m.rnm", make_rnm(multi_nes2_bytes, ["f . ........ -"] * 3, region="pal"))
        dm = ratnes("run", multi_nes2, "--movie", mov_pal_m, "--peek", "0000,0001")
        self.assertEqual(dm.returncode, 0, dm.stderr)
        pm = parse_peeks(dm.stdout)
        self.assertEqual(pm["0000"] | (pm["0001"] << 8), c_pal)

        # 3. PAL movie on NES 2.0 image explicitly tagged NTSC is refused (even with --force).
        mov_pal_n = self.write("pal_n.rnm", make_rnm(ntsc_nes2_bytes, ["f . ........ -"] * 3, region="pal"))
        for extra in ((), ("--force",)):
            refused = ratnes("run", ntsc_nes2, "--movie", mov_pal_n, *extra)
            self.assertNotEqual(refused.returncode, 0)
            self.assertEqual(refused.stdout, b"")
            err_lines = refused.stderr.decode("utf-8").splitlines()
            self.assertEqual(len(err_lines), 1, err_lines)
            self.assertIn("pal", err_lines[0])
            self.assertIn("ntsc", err_lines[0])

        # Passing --region resolves the mismatch, and --record writes the region actually run.
        rec_ovr = os.path.join(self.dir.name, "rec_ovr.rnm")
        ovr_pal = ratnes("run", ntsc_nes2, "--movie", mov_pal_n, "--region", "pal", "--peek", "0000,0001")
        self.assertEqual(ovr_pal.returncode, 0, ovr_pal.stderr)
        pp = parse_peeks(ovr_pal.stdout)
        self.assertEqual(pp["0000"] | (pp["0001"] << 8), c_pal)

        ovr_ntsc = ratnes("run", ntsc_nes2, "--movie", mov_pal_n, "--region", "ntsc",
                          "--peek", "0000,0001", "--record", rec_ovr)
        self.assertEqual(ovr_ntsc.returncode, 0, ovr_ntsc.stderr)
        pn = parse_peeks(ovr_ntsc.stdout)
        self.assertEqual(pn["0000"] | (pn["0001"] << 8), c_ntsc)
        self.assertEqual(parse_kv(ratnes("movie", "info", rec_ovr).stdout)["region"], "ntsc")

        # 4. NTSC movie on clean iNES 1.0 image tagged PAL is refused without --region.
        mov_ntsc_p = self.write("ntsc_p.rnm", make_rnm(pal_ines_bytes, ["f . ........ -"] * 3, region="ntsc"))
        ref2 = ratnes("run", pal_ines, "--movie", mov_ntsc_p)
        self.assertNotEqual(ref2.returncode, 0)
        self.assertEqual(ref2.stdout, b"")
        err2 = ref2.stderr.decode("utf-8").splitlines()
        self.assertEqual(len(err2), 1, err2)
        self.assertIn("ntsc", err2[0])
        self.assertIn("pal", err2[0])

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
        # holy-mapperel 6-bit ASCII screen output.
        hm_ok = (
            b"  000 ....                      \n"
            b"  32. ... ...                   \n"
            b"  8. ... ... ..                 \n"
            b"  ........ .... ......: 0000    \n"
        )
        self.assertEqual(host_screen.classify_holy_mapperel(0, hm_ok), "pass")
        hm_hex_fail = (
            b"  001 . ... (...)               \n"
            b"  8. ... ... .. + .......       \n"
            b"  ........ .... ......: 400.    \n"
        )
        self.assertEqual(
            host_screen.classify_holy_mapperel(0, hm_hex_fail),
            "fail code=400. hdr=001 . ... (...)",
        )
        hm_prob = (
            b"  004 . ... (...)               \n"
            b"  8. ... ... .......            \n"
            b"  ........ .... ......: 0000    \n"
        )
        self.assertEqual(
            host_screen.classify_holy_mapperel(0, hm_prob),
            "fail code=0000 problems=8. ... ... ....... hdr=004 . ... (...)",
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

    def test_nmi_sync_pal_finding(self):
        # nmi_sync/readme.txt and demo_pal.s ("PAL NES only. Tested on hardware."): the line at y=121
        # flashes at its left end from frame to frame, and where it begins "will change randomly each
        # time you press reset". The reference line at y=119 begins at "the farthest left it can ever
        # be", x=82, the one at y=123 at "the farthest right", x=84, and the readme's three diagrams
        # show it in each of 82, 83 and 84. So over all the starts that the two dividers can have,
        # those three columns must come up, and no other. This pins how much later in the CPU's cycle
        # a write to $2001 counts than a read freezes the vertical blank flag (`Timing::flag_at` and
        # `byte_at` in crates/nes/src/clock.rt). Until 2026-12-23 this test looked at one start.
        only = [part for part in os.environ.get("RATNES_BLARGG_ONLY", "").split(",") if part]
        if only and not any("nmi_sync/demo_pal.nes".startswith(part) for part in only):
            self.skipTest("excluded by RATNES_BLARGG_ONLY")
        path = need(self, "nes-test-roms", "nmi_sync", "demo_pal.nes")
        starts = [(alignment, dots) for alignment in range(5) for dots in range(4)]
        with ThreadPoolExecutor(os.cpu_count()) as pool:
            ends = dict(zip(starts, pool.map(lambda start: self.left_ends(path, *start), starts)))
        for start, got in ends.items():
            with self.subTest(start=start):
                self.assertEqual(got[:2], got[2:], "the line flashes with a period of two frames")
                self.assertIn(abs(got[0] - got[1]), (1, 2))
                self.assertIn(min(got), (82, 83, 84))
        self.assertEqual({min(got) for got in ends.values()}, {82, 83, 84})

    def left_ends(self, path, alignment, dots):
        """The column in which the line at y=121 begins, in four frames."""
        with open(path, "rb") as source, tempfile.TemporaryDirectory() as td:
            movie = os.path.join(td, "start.rnm")
            with open(movie, "wb") as out:
                out.write(make_rnm(source.read(), ["f . ........ -"] * 123, region="pal", alignment=alignment))
            done = ratnes("run", path, "--region", "pal", "--movie", movie, "--power-on-dot-offset", dots,
                          "--png", os.path.join(td, "f_%d.png"), "--png-every", 1)
            self.assertEqual(done.returncode, 0, done.stderr)
            found = []
            for fr in (120, 121, 122, 123):
                with open(os.path.join(td, f"f_{fr}.png"), "rb") as picture:
                    w, _h, rows = screen_pictures.decode_png(picture.read())
                lines = [[x for x in range(w) if rows[y][x] != screen_pictures.BLACK] for y in (119, 121, 123)]
                self.assertTrue(all(lines), f"frame {fr} missing expected lines")
                self.assertEqual((lines[0][0], lines[2][0]), (82, 84), "the reference lines")
                found.append(lines[1][0])
        return found

    def test_ppu_warmup_option_and_scrolltest_verdicts(self):
        # Synthetic ROM modeled on scrolltest/scroll.s:75-78, 1140-1144:
        # writes $2000 = $80 immediately after reset (~18 cycles, before PPU
        # warm-up completes at pre-render dot 1) and spins waiting for NMIs
        # to increment $00.
        # https://www.nesdev.org/wiki/PPU_power_up_state
        code = bytearray([
            0x78,                   # SEI
            0xA2, 0xFF,             # LDX #$FF
            0x9A,                   # TXS
            0xA9, 0x80,             # LDA #$80
            0x8D, 0x00, 0x20,       # STA $2000 (immediately after reset)
            0xA9, 0x00,             # LDA #$00
            0x8D, 0x01, 0x20,       # STA $2001
        ])
        spin(code)
        nmi = bytes([0xE6, 0x00, 0x40])  # INC $00; RTI
        prg = bytearray([0xEA] * 16384)
        prg[0x0000:len(code)] = code
        prg[0x0100:0x0100 + len(nmi)] = nmi
        prg[0x3FFA:0x4000] = bytes([0x00, 0xC1, 0x00, 0xC0, 0x00, 0xC0])
        rom_bytes = ines(prg)

        with tempfile.TemporaryDirectory() as td:
            rom_path = os.path.join(td, "early_nmi.nes")
            with open(rom_path, "wb") as out:
                out.write(rom_bytes)

            def peek_nmi_count(*extra):
                res = ratnes("run", rom_path, "--frames", 5, "--peek", "0000", *extra)
                self.assertEqual(res.returncode, 0, res.stderr)
                for line in res.stdout.decode().splitlines():
                    if line.startswith("peek 0000="):
                        return int(line.split("=")[1], 16)
                self.fail(f"missing peek 0000 in {res.stdout!r}")

            # Default (`on`) and explicit `--ppu-warmup on`: NES-001 cold boot ignores $2000.
            self.assertEqual(peek_nmi_count(), 0)
            self.assertEqual(peek_nmi_count("--ppu-warmup", "on"), 0)
            # `--ppu-warmup off`: pre-warmed PPU accepts $2000 and fires NMIs.
            self.assertGreaterEqual(peek_nmi_count("--ppu-warmup", "off"), 4)

            # `--ppu-warmup off` survives a power cycle inside a movie.
            mov_path = os.path.join(td, "power.rnm")
            mov_frames = [
                "f . ........ -",
                "f p ........ -",
                "f . ........ -",
                "f . ........ -",
                "f . ........ -",
                "f . ........ -",
            ]
            with open(mov_path, "wb") as out:
                out.write(make_rnm(rom_bytes, mov_frames))
            res_mov = ratnes(
                "run", rom_path, "--movie", mov_path, "--force",
                "--ppu-warmup", "off", "--peek", "0000",
            )
            self.assertEqual(res_mov.returncode, 0, res_mov.stderr)
            cnt_mov = int(
                [l for l in res_mov.stdout.decode().splitlines() if l.startswith("peek 0000=")][0].split("=")[1],
                16,
            )
            self.assertGreaterEqual(cnt_mov, 3)

            bad = ratnes("run", rom_path, "--frames", 1, "--ppu-warmup", "bogus")
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn(b"unknown --ppu-warmup", bad.stderr)

            # `ratnes pipe` takes the option too, and keeps it over the movie's
            # power cycle. A movie has no field for it, so it refuses to record.
            def pipe_nmi_count(*extra):
                pipe = subprocess.run(
                    [RATNES, "pipe", rom_path, "--movie", mov_path, "--force", *extra],
                    input=b"step_movie\n" * 6 + b"peek 0000\nquit\n",
                    capture_output=True, timeout=60,
                )
                self.assertEqual(pipe.returncode, 0, pipe.stderr)
                return int(pipe.stdout[pipe.stdout.rindex(b"end\n") + 4:].split(b"\n")[0].split()[-1], 16)

            self.assertEqual(pipe_nmi_count(), 0)
            self.assertGreaterEqual(pipe_nmi_count("--ppu-warmup", "off"), 3)
            bad = ratnes("pipe", rom_path, "--ppu-warmup", "bogus")
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn(b"unknown --ppu-warmup", bad.stderr)
            bad = ratnes("pipe", rom_path, "--ppu-warmup", "off", "--record", os.path.join(td, "rec.rnm"))
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn(b"--record cannot be used with --ppu-warmup off", bad.stderr)

        # Record both parameter verdicts on the real scrolltest/scroll.nes ROM.
        only = [part for part in os.environ.get("RATNES_BLARGG_ONLY", "").split(",") if part]
        if only and not any("scrolltest/scroll.nes".startswith(part) for part in only):
            return
        scroll_path = need(self, "nes-test-roms", "scrolltest", "scroll.nes")
        self.assertEqual(
            screen_pictures.check_scrolltest(scroll_path, extra_args=()),
            "fail solid blank screen (hung; NMI disabled by warm-up lock)",
        )
        self.assertEqual(
            screen_pictures.check_scrolltest(scroll_path, extra_args=("--ppu-warmup", "on")),
            "fail solid blank screen (hung; NMI disabled by warm-up lock)",
        )
        self.assertEqual(
            screen_pictures.check_scrolltest(scroll_path, extra_args=("--ppu-warmup", "off")),
            "pass",
        )

    def test_power_on_palette_presets(self):
        # Reads all 32 bytes of $3F00-$3F1F via $2007 into $0000-$001F after warm-up.
        code = bytearray()
        code.extend((0x78, 0xD8))        # SEI; CLD
        code.extend((0x2C, 0x02, 0x20))  # BIT $2002
        wait_vbl(code)
        wait_vbl(code)
        code.extend((0xA9, 0x00, 0x8D, 0x00, 0x20, 0x8D, 0x01, 0x20))  # $2000=$2001=0
        set_ppu_addr(code, 0x3F00)
        code.extend((0xA2, 0x00))        # LDX #$00
        loop = 0x8000 + len(code)
        code.extend((0xAD, 0x07, 0x20))  # LDA $2007
        code.extend((0x95, 0x00))        # STA $00,X
        code.append(0xE8)                # INX
        code.extend((0xE0, 0x20))        # CPX #$20
        rel = loop - (0x8000 + len(code) + 2)
        code.extend((0xD0, rel & 0xFF))  # BNE loop
        spin(code)
        rom_bytes = make_rom(code)

        # Table from blargg_ppu_tests_2005.09.15b/source/power_up_palette.asm.
        blargg_table = [
            0x09, 0x01, 0x00, 0x01, 0x00, 0x02, 0x02, 0x0D,
            0x08, 0x10, 0x08, 0x24, 0x00, 0x00, 0x04, 0x2C,
            0x09, 0x01, 0x34, 0x03, 0x00, 0x04, 0x00, 0x14,
            0x08, 0x3A, 0x00, 0x02, 0x00, 0x20, 0x2C, 0x08,
        ]
        peek_arg = ",".join(f"{i:04X}" for i in range(32))

        with tempfile.TemporaryDirectory() as td:
            rom_path = os.path.join(td, "pal_read.nes")
            with open(rom_path, "wb") as out:
                out.write(rom_bytes)

            def read_palette(*extra):
                res = ratnes("run", rom_path, "--frames", 5, "--peek", peek_arg, *extra)
                self.assertEqual(res.returncode, 0, res.stderr)
                vals = []
                for line in res.stdout.decode().splitlines():
                    if line.startswith("peek "):
                        vals.append(int(line.split("=")[1], 16))
                self.assertEqual(len(vals), 32)
                return vals

            self.assertEqual(read_palette(), [0] * 32)
            self.assertEqual(read_palette("--power-on-palette", "zero"), [0] * 32)
            self.assertEqual(read_palette("--power-on-palette", "blargg-nes"), blargg_table)

            # Verify the preset survives a reset and a power cycle inside a movie.
            mov_path = os.path.join(td, "reset_power.rnm")
            mov_frames = [
                "f . ........ -",
                "f r ........ -",
                "f . ........ -",
                "f p ........ -",
                "f . ........ -",
                "f . ........ -",
                "f . ........ -",
                "f . ........ -",
            ]
            with open(mov_path, "wb") as out:
                out.write(make_rnm(rom_bytes, mov_frames))
            res_mov = ratnes(
                "run", rom_path, "--movie", mov_path, "--force",
                "--power-on-palette", "blargg-nes", "--peek", peek_arg,
            )
            self.assertEqual(res_mov.returncode, 0, res_mov.stderr)
            vals_mov = [
                int(line.split("=")[1], 16)
                for line in res_mov.stdout.decode().splitlines()
                if line.startswith("peek ")
            ]
            self.assertEqual(vals_mov, blargg_table)

            bad = ratnes("run", rom_path, "--frames", 1, "--power-on-palette", "bogus")
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn(b"unknown --power-on-palette", bad.stderr)

    def test_power_on_palette_movie_pipe_search(self):
        import subprocess
        from harness import RATNES

        # Reads all 32 bytes of $3F00-$3F1F via $2007 into $0000-$001F after warm-up.
        code = bytearray()
        code.extend((0x78, 0xD8))        # SEI; CLD
        code.extend((0x2C, 0x02, 0x20))  # BIT $2002
        wait_vbl(code)
        wait_vbl(code)
        code.extend((0xA9, 0x00, 0x8D, 0x00, 0x20, 0x8D, 0x01, 0x20))
        set_ppu_addr(code, 0x3F00)
        code.extend((0xA2, 0x00))
        loop = 0x8000 + len(code)
        code.extend((0xAD, 0x07, 0x20))
        code.extend((0x95, 0x00))
        code.append(0xE8)
        code.extend((0xE0, 0x20))
        rel = loop - (0x8000 + len(code) + 2)
        code.extend((0xD0, rel & 0xFF))
        spin(code)
        rom_bytes = make_rom(code)

        blargg_table = [
            0x09, 0x01, 0x00, 0x01, 0x00, 0x02, 0x02, 0x0D,
            0x08, 0x10, 0x08, 0x24, 0x00, 0x00, 0x04, 0x2C,
            0x09, 0x01, 0x34, 0x03, 0x00, 0x04, 0x00, 0x14,
            0x08, 0x3A, 0x00, 0x02, 0x00, 0x20, 0x2C, 0x08,
        ]
        blargg_hex = "".join(f"{b:02X}" for b in blargg_table)
        zero_hex = "00" * 32
        peek_arg = ",".join(f"{i:04X}" for i in range(32))

        def read_peeks(stdout):
            return [
                int(line.split("=")[1], 16)
                for line in stdout.decode().splitlines()
                if line.startswith("peek ")
            ]

        def pipe_peeks(stdout):
            lines = [
                line.decode() for line in stdout.splitlines()
                if line.startswith(b"ok peek ")
            ]
            return [line.split()[-1] for line in lines]

        with tempfile.TemporaryDirectory() as td:
            rom_path = os.path.join(td, "pal_read.nes")
            with open(rom_path, "wb") as out:
                out.write(rom_bytes)

            # 1. `.rnm` record, info, replay without flag, CLI override, default omits key.
            rec_blargg = os.path.join(td, "rec_blargg.rnm")
            rec_zero = os.path.join(td, "rec_zero.rnm")
            r = ratnes("run", rom_path, "--frames", 5, "--power-on-palette", "blargg-nes", "--record", rec_blargg)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(rec_blargg, "r", encoding="utf-8") as src:
                self.assertIn("power-on.palette blargg-nes\n", src.read())
            info = parse_kv(ratnes("movie", "info", rec_blargg).stdout)
            self.assertEqual(info["power-on.palette"], "blargg-nes")

            r_zero = ratnes("run", rom_path, "--frames", 5, "--record", rec_zero)
            self.assertEqual(r_zero.returncode, 0, r_zero.stderr)
            with open(rec_zero, "r", encoding="utf-8") as src:
                self.assertNotIn("power-on.palette", src.read())
            self.assertEqual(parse_kv(ratnes("movie", "info", rec_zero).stdout)["power-on.palette"], "zero")

            replay = ratnes("run", rom_path, "--movie", rec_blargg, "--peek", peek_arg)
            self.assertEqual(replay.returncode, 0, replay.stderr)
            self.assertEqual(read_peeks(replay.stdout), blargg_table)

            override = ratnes("run", rom_path, "--movie", rec_blargg, "--power-on-palette", "zero", "--peek", peek_arg)
            self.assertEqual(override.returncode, 0, override.stderr)
            self.assertEqual(read_peeks(override.stdout), [0] * 32)

            bad_val = os.path.join(td, "bad_val.rnm")
            with open(bad_val, "wb") as out:
                out.write(make_rnm(rom_bytes, ["f . ........ -"], extra_headers=["power-on.palette bogus"]))
            self.assertNotEqual(ratnes("movie", "info", bad_val).returncode, 0)

            dup_key = os.path.join(td, "dup_key.rnm")
            with open(dup_key, "wb") as out:
                out.write(make_rnm(rom_bytes, ["f . ........ -"], extra_headers=[
                    "power-on.palette blargg-nes", "power-on.palette zero",
                ]))
            self.assertNotEqual(ratnes("movie", "info", dup_key).returncode, 0)

            # 2. `ratnes pipe`: CLI preset, power cycle persistence, --record, movie replay, override, unknown.
            pipe_pwr = os.path.join(td, "pipe_pwr.rnm")
            with open(pipe_pwr, "wb") as out:
                out.write(make_rnm(rom_bytes, [
                    "f . ........ -", "f . ........ -", "f . ........ -", "f . ........ -",
                    "f p ........ -",
                    "f . ........ -", "f . ........ -", "f . ........ -", "f . ........ -",
                ]))
            pipe_rec = os.path.join(td, "pipe_rec.rnm")
            pipe_in = b"step_movie\n" * 4 + b"peek 0000 32\n" + b"step_movie\n" * 5 + b"peek 0000 32\nquit\n"
            p = subprocess.run(
                [RATNES, "pipe", rom_path, "--power-on-palette", "blargg-nes", "--movie", pipe_pwr, "--record", pipe_rec],
                input=pipe_in,
                capture_output=True,
                timeout=30,
            )
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(pipe_peeks(p.stdout), [blargg_hex, blargg_hex])
            self.assertEqual(parse_kv(ratnes("movie", "info", pipe_rec).stdout)["power-on.palette"], "blargg-nes")

            p_mov = subprocess.run(
                [RATNES, "pipe", rom_path, "--movie", pipe_rec],
                input=b"step_movie\n" * 4 + b"peek 0000 32\nquit\n",
                capture_output=True,
                timeout=30,
            )
            self.assertEqual(p_mov.returncode, 0, p_mov.stderr)
            self.assertEqual(pipe_peeks(p_mov.stdout), [blargg_hex])

            p_ovr = subprocess.run(
                [RATNES, "pipe", rom_path, "--movie", pipe_rec, "--power-on-palette", "zero"],
                input=b"step_movie\n" * 4 + b"peek 0000 32\nquit\n",
                capture_output=True,
                timeout=30,
            )
            self.assertEqual(p_ovr.returncode, 0, p_ovr.stderr)
            self.assertEqual(pipe_peeks(p_ovr.stdout), [zero_hex])

            bad_pipe = ratnes("pipe", rom_path, "--power-on-palette", "bogus")
            self.assertNotEqual(bad_pipe.returncode, 0)
            self.assertIn(b"unknown --power-on-palette", bad_pipe.stderr)

            # 3. `ratnes search`: CLI preset + --write-movie, start-movie carries key, override, unknown.
            search_out = os.path.join(td, "search_out.rnm")
            s_cli = ratnes(
                "search", rom_path, "--start-movie", rec_zero, "--start-frames", 5,
                "--power-on-palette", "blargg-nes", "--buttons", "-", "--max-depth", 0,
                "--goal", "eq:0000:09", "--write-movie", search_out,
            )
            self.assertEqual(s_cli.returncode, 0, s_cli.stderr + s_cli.stdout)
            self.assertIn(b"found depth 0 moves\n", s_cli.stdout)
            self.assertEqual(parse_kv(ratnes("movie", "info", search_out).stdout)["power-on.palette"], "blargg-nes")

            s_mov = ratnes(
                "search", rom_path, "--start-movie", search_out, "--start-frames", 5,
                "--buttons", "-", "--max-depth", 0, "--goal", "eq:0000:09",
            )
            self.assertEqual(s_mov.returncode, 0, s_mov.stderr + s_mov.stdout)
            self.assertIn(b"found depth 0 moves\n", s_mov.stdout)

            s_ovr = ratnes(
                "search", rom_path, "--start-movie", search_out, "--start-frames", 5,
                "--power-on-palette", "zero", "--buttons", "-", "--max-depth", 0,
                "--goal", "eq:0000:09",
            )
            self.assertEqual(s_ovr.returncode, 1, s_ovr.stderr + s_ovr.stdout)
            self.assertIn(b"none within depth 0", s_ovr.stdout)

            bad_search = ratnes(
                "search", rom_path, "--start-movie", rec_zero, "--start-frames", 5,
                "--power-on-palette", "bogus", "--buttons", "-", "--max-depth", 0,
                "--goal", "eq:0000:00",
            )
            self.assertNotEqual(bad_search.returncode, 0)
            self.assertIn(b"unknown --power-on-palette", bad_search.stderr)


class ScreenList(unittest.TestCase):
    def test_screen_file_accounts_for_every_unjudged_rom(self):
        onscreen = {rel for rel, _ in host_screen.load_expected()}
        pictures = {rel for rel, _, _ in screen_pictures.load_expected()}
        audio = {rel for rel, _, _ in audio_checks.load_expected()}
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
                if rel in onscreen or rel in pictures or rel in audio:
                    self.assertFalse(sep, f"{rel}: judged in onscreen.txt, pictures.txt, or audio.txt, so it needs no reason here")
                else:
                    self.assertTrue(
                        sep and comment.startswith("# ") and len(comment) > 2,
                        f"{rel}: unjudged ROM in screen.txt must have a '\\t# reason' comment",
                    )
        for rel in sorted(onscreen | pictures | audio):
            self.assertIn(rel, seen, f"{rel}: judged from its screen or audio, so screen.txt must list it")


HOLY_MAPPEREL_EXPECTED = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "expected", "holy_mapperel.txt"
)
FAMICOM_TESTS_EXPECTED = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "expected", "famicom_tests.txt"
)


class HolyMapperelMatrix(unittest.TestCase):
    def test_holy_mapperel_file_is_sorted_and_well_formed(self):
        entries = host_screen.load_expected(HOLY_MAPPEREL_EXPECTED)
        self.assertEqual(len(entries), 40)
        rels = [rel for rel, _ in entries]
        self.assertEqual(rels, sorted(rels), "tests/expected/holy_mapperel.txt must be sorted")
        for rel, outcome in entries:
            with self.subTest(rom=rel):
                self.assertTrue(
                    outcome in ("pass", "unsupported", "crash") or outcome.startswith("fail "),
                    f"{rel}: unexpected outcome {outcome!r}",
                )

    def test_holy_mapperel_outcomes_match_expected(self):
        entries = host_screen.load_expected(HOLY_MAPPEREL_EXPECTED)
        only = [part for part in os.environ.get("RATNES_BLARGG_ONLY", "").split(",") if part]
        if only:
            entries = [e for e in entries if any(("holy-mapperel/" + e[0]).startswith(p) for p in only)]
        jobs = [(rel, need(self, "holy-mapperel", *rel.split("/")), want) for rel, want in entries]

        def run_one(job):
            rel, path, want = job
            if want == "unsupported":
                done = ratnes("run", path, "--blargg", "--cycles", 10000)
                text = done.stdout.decode("utf-8", errors="replace")
                got = "unsupported" if done.returncode == 3 and "status: unsupported" in text else f"error rc={done.returncode} out={text!r}"
                return rel, want, got
            done = ratnes("run", path, "--frames", 1200, "--screen")
            got = host_screen.classify_holy_mapperel(done.returncode, done.stdout, done.stderr)
            return rel, want, got

        workers = min(2, os.cpu_count() or 1)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(run_one, jobs))

        for rel, want, got in results:
            with self.subTest(rom=rel):
                self.assertEqual(got, want, f"holy-mapperel/{rel}: expected {want!r}, got {got!r}")


class DemoPictures(unittest.TestCase):
    """Pictures of ROMs that nes-test-roms does not have (tests/expected/demos.txt)."""

    def test_demo_outcomes_match_expected(self):
        entries = screen_pictures.load_expected(
            os.path.join(os.path.dirname(screen_pictures.EXPECTED_PATH), "demos.txt"))
        self.assertEqual([rel for rel, _, _ in entries], sorted(screen_pictures.DEMO_CHECKS))
        only = [part for part in os.environ.get("RATNES_BLARGG_ONLY", "").split(",") if part]
        for rel, want, rule in entries:
            self.assertTrue(rule.strip(), f"{rel}: missing documented rule")
            if only and not any(rel.startswith(part) for part in only):
                continue
            path = need(self, *rel.split("/"))
            with self.subTest(rom=rel):
                self.assertEqual(screen_pictures.DEMO_CHECKS[rel](path), want)


class FamicomTestsMatrix(unittest.TestCase):
    def test_famicom_tests_file_is_sorted_and_well_formed(self):
        entries = host_screen.load_expected(FAMICOM_TESTS_EXPECTED)
        self.assertTrue(entries)
        rels = [rel for rel, _ in entries]
        self.assertEqual(rels, sorted(rels), "tests/expected/famicom_tests.txt must be sorted")

    def test_saxtest_outcomes_match_expected(self):
        # HeeminTV/Famicom-Tests/saxtest/saxtest.asm: custom tile font, so judge via PNG.
        # Writes `write_OK` (2 glyphs at cols 19-20, x=152..167) or `write_FAILED`
        # (6 glyphs at cols 19-24, x=152..199) at rows 13, 15, 17, 19.
        entries = dict(host_screen.load_expected(FAMICOM_TESTS_EXPECTED))
        rel = "saxtest/saxtest.nes"
        only = [part for part in os.environ.get("RATNES_BLARGG_ONLY", "").split(",") if part]
        if only and not any(("Famicom-Tests/" + rel).startswith(p) for p in only):
            self.skipTest("excluded by RATNES_BLARGG_ONLY")
        want = entries[rel]
        path = need(self, "Famicom-Tests", *rel.split("/"))
        with tempfile.TemporaryDirectory() as td:
            png_path = os.path.join(td, "sax.png")
            done = ratnes("run", path, "--frames", 30, "--png", png_path)
            self.assertEqual(done.returncode, 0, done.stderr)
            with open(png_path, "rb") as source:
                _w, _h, rows = screen_pictures.decode_png(source.read())
        tests = (
            ("SAX (zp,X)", 13),
            ("SAX zp", 15),
            ("SAX abs", 17),
            ("SAX zp,Y", 19),
        )
        failed = []
        for label, row in tests:
            y0, y1 = row * 8, row * 8 + 8
            has_verdict = any(
                rows[y][x] != screen_pictures.BLACK for y in range(y0, y1) for x in range(152, 168)
            )
            has_tail = any(
                rows[y][x] != screen_pictures.BLACK for y in range(y0, y1) for x in range(168, 200)
            )
            if not has_verdict:
                failed.append(f"{label}:blank")
            elif has_tail:
                failed.append(f"{label}:FAILED")
        got = "pass" if not failed else "fail " + ", ".join(failed)
        self.assertEqual(got, want, f"Famicom-Tests/{rel}: expected {want!r}, got {got!r}")


if __name__ == "__main__":
    unittest.main()
