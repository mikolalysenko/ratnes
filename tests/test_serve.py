"""Tests for `ratnes serve` (docs/serve.md) and `tools/play/serve_client.py`."""
import hashlib
import io
import os
import re
import struct
import sys
import tempfile
import unittest
import wave

from harness import RATNES, ines, ratnes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLAY_DIR = os.path.join(ROOT, "tools", "play")
if PLAY_DIR not in sys.path:
    sys.path.insert(0, PLAY_DIR)

import serve_client as sc  # noqa: E402


def build_color_pad_rom():
    """Synthetic NROM ROM that changes universal backdrop color based on pad1/pad2/NMI.

    - Warmup loop ensures PPU ignores no writes.
    - Each NMI polls $4016 (pad1 -> $00) and $4017 (pad2 -> $01), increments $02,
      and writes palette $3F00 = (pad1 ^ pad2 ^ $02) & $3F so different frames,
      inputs, resets, and power cycles visibly change the rendered picture.
    - Also enables pulse 1 tone slightly so audio samples are non-zero.
    """
    prg = bytearray([0xEA] * 16384)
    reset = bytearray([
        0x78,             # SEI
        0xD8,             # CLD
        0xA2, 0xFF,       # LDX #$FF
        0x9A,             # TXS
        # Brief pulse 1 setup (APU square 1 at moderate volume).
        0xA9, 0x01, 0x8D, 0x15, 0x40,
        0xA9, 0xBF, 0x8D, 0x00, 0x40,
        0xA9, 0xFD, 0x8D, 0x02, 0x40,
        0xA9, 0x08, 0x8D, 0x03, 0x40,
        # Warmup loop (~60000+ cycles).
        0xA0, 0x40,       # LDY #$40
        0xA2, 0x00,       # inner: LDX #$00
        0xCA,             # loop_x: DEX
        0xD0, 0xFD,       # BNE loop_x
        0x88,             # DEY
        0xD0, 0xF8,       # BNE inner
        0xAD, 0x02, 0x20, # LDA $2002
        0xA9, 0x80,       # LDA #$80
        0x8D, 0x00, 0x20, # STA $2000
    ])
    spin_addr = 0xC000 + len(reset)
    reset.extend([0x4C, spin_addr & 0xFF, (spin_addr >> 8) & 0xFF])
    prg[0x0000:len(reset)] = reset

    nmi = bytes([
        0x48, 0x8A, 0x48,             # PHA; TXA; PHA
        0xE6, 0x02,                   # INC $02
        0xA9, 0x01, 0x8D, 0x16, 0x40, # strobe 1
        0xA9, 0x00, 0x8D, 0x16, 0x40, # strobe 0
        0xA2, 0x08,                   # LDX #$08
        # loop (15 bytes total -> BNE offset -15 = 0xF1):
        0xAD, 0x16, 0x40,             # LDA $4016
        0x4A,                         # LSR A
        0x66, 0x00,                   # ROR $00
        0xAD, 0x17, 0x40,             # LDA $4017
        0x4A,                         # LSR A
        0x66, 0x01,                   # ROR $01
        0xCA,                         # DEX
        0xD0, 0xF1,                   # BNE loop
        # Update universal background color $3F00 = ($00 ^ $01 ^ $02) & $3F.
        0xAD, 0x02, 0x20,             # LDA $2002 (reset latch)
        0xA9, 0x3F, 0x8D, 0x06, 0x20, # PPUADDR high
        0xA9, 0x00, 0x8D, 0x06, 0x20, # PPUADDR low
        0xA5, 0x00,                   # LDA $00
        0x45, 0x01,                   # EOR $01
        0x45, 0x02,                   # EOR $02
        0x29, 0x3F,                   # AND #$3F
        0x8D, 0x07, 0x20,             # PPUDATA
        0x68, 0xAA, 0x68, 0x40,       # PLA; TAX; PLA; RTI
    ])
    prg[0x0100:0x0100 + len(nmi)] = nmi
    prg[0x3FFA:0x4000] = bytes([0x00, 0xC1, 0x00, 0xC0, 0x00, 0xC0])
    return ines(prg)


class ServeClientUnitTests(unittest.TestCase):
    """Non-GUI unit tests for `tools/play/serve_client.py`."""

    def test_header_roundtrip_and_resync(self):
        msg = sc.encode_message(sc.MSG_STEP, b"\x81\x42\x01\x00", seq=77)
        stream = io.BytesIO(b"NOISE!" + msg)
        m_type, flags, seq, payload = sc.read_message(stream, resync=True)
        self.assertEqual((m_type, flags, seq, payload), (sc.MSG_STEP, 0, 77, b"\x81\x42\x01\x00"))

        # 3-byte noise prefix overlapping the boundary before RNSV.
        stream2 = io.BytesIO(b"bad" + msg)
        m_type2, _, seq2, _ = sc.read_message(stream2, resync=True)
        self.assertEqual((m_type2, seq2), (sc.MSG_STEP, 77))

        # Without resync, bad magic raises ServeError.
        with self.assertRaises(sc.ServeError):
            sc.read_message(io.BytesIO(b"XXXX" + msg), resync=False)

    def test_palette_emphasis_and_ppm(self):
        # Index 0x20 is white (0xFFFFFF) with no emphasis.
        self.assertEqual(sc.pixel_to_rgb(0x20, "ntsc"), (0xFF, 0xFF, 0xFF))
        # Red emphasis (bit 6 = 0x40) attenuates G and B on NTSC, R and B on PAL.
        r_n, g_n, b_n = sc.pixel_to_rgb(0x20 | 0x40, "ntsc")
        r_p, g_p, b_p = sc.pixel_to_rgb(0x20 | 0x40, "pal")
        self.assertEqual(r_n, 0xFF)
        self.assertLess(g_n, 0xFF)
        self.assertLess(b_n, 0xFF)
        self.assertEqual(g_p, 0xFF)
        self.assertLess(r_p, 0xFF)
        self.assertLess(b_p, 0xFF)
        # Black palette entries ($0E/$0F) are never modified by emphasis.
        self.assertEqual(sc.pixel_to_rgb(0x0F | 0x1C0, "ntsc"), (0, 0, 0))

        lut = sc.build_rgb_lut("ntsc")
        self.assertEqual(len(lut), 512)
        video = struct.pack("<H", 0x20) * sc.PIXEL_COUNT
        ppm = sc.frame_to_ppm(video, lut)
        header = b"P6\n256 240\n255\n"
        self.assertTrue(ppm.startswith(header))
        self.assertEqual(len(ppm), len(header) + sc.PIXEL_COUNT * 3)
        self.assertEqual(ppm[len(header):len(header) + 3], b"\xFF\xFF\xFF")

    def test_wav_sink(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav_path = os.path.join(tmp, "out.wav")
            samples = struct.pack("<4h", 0, 1000, -1000, 32767)
            with sc.WavSink(wav_path, 48_000) as sink:
                sink.write(samples)
            with wave.open(wav_path, "rb") as wf:
                self.assertEqual(wf.getnchannels(), 1)
                self.assertEqual(wf.getsampwidth(), 2)
                self.assertEqual(wf.getframerate(), 48_000)
                self.assertEqual(wf.getnframes(), 4)
                self.assertEqual(wf.readframes(4), samples)


class ServeProtocolTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def _save(self, name, data):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_frames_and_movie_out_match_ratnes_run(self):
        rom_path = self._save("color.nes", build_color_pad_rom())
        movie_out = os.path.join(self.dir.name, "session.rnm")

        client = sc.ServeClient(RATNES, rom_path, movie_out=movie_out)
        self.addCleanup(client.close)
        self.assertEqual(client.hello.region, "ntsc")
        self.assertEqual(client.hello.width, 256)
        self.assertEqual(client.hello.height, 240)
        self.assertEqual(client.hello.sample_rate, 48_000)

        inputs = [
            (0x00, 0x00, False, False),
            (0x00, 0x00, False, False),
            (0x00, 0x00, False, False),
            (sc.BTN_A | sc.BTN_RIGHT, 0x00, False, False),
            (0x00, sc.BTN_B | sc.BTN_LEFT, False, False),
            (0x00, 0x00, True, False),   # soft reset
            (0x00, 0x00, False, False),
            (sc.BTN_START, 0x00, False, True),  # power cycle
            (0x00, 0x00, False, False),
            (0x00, 0x00, False, False),
        ]

        serve_hashes = []
        audio_total = 0
        wav_path = os.path.join(self.dir.name, "session.wav")
        with sc.WavSink(wav_path, client.hello.sample_rate) as sink:
            for idx, (p0, p1, rst, pwr) in enumerate(inputs, 1):
                fd = client.step(p0, p1, reset=rst, power=pwr)
                self.assertEqual(fd.frame_index, idx)
                self.assertEqual(len(fd.video), sc.VIDEO_BYTES)
                self.assertEqual(len(fd.audio) % 2, 0)
                self.assertGreater(len(fd.audio), 0)
                audio_total += len(fd.audio) // 2
                sink.write(fd.audio)
                serve_hashes.append(hashlib.sha256(fd.video).hexdigest())

        ack = client.quit()
        self.assertEqual(ack.op, sc.MSG_QUIT)
        self.assertEqual(client.wait(), 0)

        with wave.open(wav_path, "rb") as wf:
            self.assertEqual(wf.getnframes(), audio_total)

        # Recorded .rnm must be replayable without --force and match every frame hash.
        info = ratnes("movie", "info", movie_out)
        self.assertEqual(info.returncode, 0, info.stderr.decode(errors="replace"))
        self.assertIn(b"replayable: yes", info.stdout)

        run = ratnes("run", rom_path, "--movie", movie_out, "--hash-every", 1)
        self.assertEqual(run.returncode, 0, run.stderr.decode(errors="replace"))
        run_hashes = re.findall(r"^hash frame=\d+ cycles=\d+ sha256=([0-9a-f]{64})$",
                                run.stdout.decode("utf-8"), re.M)
        self.assertEqual(run_hashes, serve_hashes)

    def test_savestate_slots_roundtrip_and_movie_truncation(self):
        rom_path = self._save("color.nes", build_color_pad_rom())
        movie_out = os.path.join(self.dir.name, "slots.rnm")
        client = sc.ServeClient(RATNES, rom_path, movie_out=movie_out)
        self.addCleanup(client.close)

        # Loading an empty slot must return ERR_EMPTY_SLOT without crashing.
        with self.assertRaises(sc.ServeError) as ctx:
            client.load(0)
        self.assertEqual(ctx.exception.code, sc.ERR_EMPTY_SLOT)

        # Step 4 frames, then save slot 0.
        prefix_hashes = []
        for _ in range(4):
            fd = client.step(0, 0)
            prefix_hashes.append(hashlib.sha256(fd.video).hexdigest())
        s0 = client.save(0)
        self.assertGreater(s0.state_len, 1000)

        # Take a throwaway branch (3 frames), then save slot 1 on that branch.
        branch_seq = [(sc.BTN_A, 0), (sc.BTN_B, 0), (sc.BTN_RIGHT, sc.BTN_LEFT)]
        branch_a = []
        for p0, p1 in branch_seq:
            fd = client.step(p0, p1)
            branch_a.append((fd.frame_index, fd.total_cycles, fd.video))
        client.save(1)

        # Load slot 0 and replay the exact same inputs -> identical frames, cycles, video.
        l0 = client.load(0)
        self.assertEqual(l0.state_len, s0.state_len)
        branch_b = []
        for p0, p1 in branch_seq:
            fd = client.step(p0, p1)
            branch_b.append((fd.frame_index, fd.total_cycles, fd.video))
        self.assertEqual(branch_a, branch_b)

        # Also test slot 1 restores cleanly to frame 7.
        client.load(1)
        f8_from_slot1 = client.step(sc.BTN_START, 0)
        self.assertEqual(f8_from_slot1.frame_index, 8)

        # Roll back to slot 0 and step a single final frame; movie_out should contain 5 frames.
        client.load(0)
        last = client.step(sc.BTN_UP, 0)
        self.assertEqual(last.frame_index, 5)
        final_hash = hashlib.sha256(last.video).hexdigest()
        client.quit()
        self.assertEqual(client.wait(), 0)

        run = ratnes("run", rom_path, "--movie", movie_out, "--hash-every", 1)
        self.assertEqual(run.returncode, 0, run.stderr.decode(errors="replace"))
        run_hashes = re.findall(r"^hash frame=\d+ cycles=\d+ sha256=([0-9a-f]{64})$",
                                run.stdout.decode("utf-8"), re.M)
        self.assertEqual(run_hashes, prefix_hashes + [final_hash])

    def test_malformed_frames_and_resync_without_crash(self):
        rom_path = self._save("color.nes", build_color_pad_rom())
        client = sc.ServeClient(RATNES, rom_path)
        self.addCleanup(client.close)

        # Bad slot number.
        with self.assertRaises(sc.ServeError) as ctx:
            client.request(sc.MSG_SAVE, bytes([4]))
        self.assertEqual(ctx.exception.code, sc.ERR_BAD_PAYLOAD)

        # Bad STEP payload length.
        with self.assertRaises(sc.ServeError) as ctx:
            client.request(sc.MSG_STEP, b"\x00\x00")
        self.assertEqual(ctx.exception.code, sc.ERR_BAD_PAYLOAD)

        # Invalid STEP cmd bits and non-zero reserved byte.
        with self.assertRaises(sc.ServeError) as ctx:
            client.request(sc.MSG_STEP, b"\x00\x00\x04\x00")
        self.assertEqual(ctx.exception.code, sc.ERR_BAD_PAYLOAD)
        with self.assertRaises(sc.ServeError) as ctx:
            client.request(sc.MSG_STEP, b"\x00\x00\x00\x01")
        self.assertEqual(ctx.exception.code, sc.ERR_BAD_PAYLOAD)

        # Unknown message type.
        with self.assertRaises(sc.ServeError) as ctx:
            client.request(0x42, b"")
        self.assertEqual(ctx.exception.code, sc.ERR_UNKNOWN_TYPE)

        # Unsupported version header (payload drained safely).
        bad_ver = sc.HEADER_STRUCT.pack(sc.MAGIC, 99, sc.MSG_STEP, 0, 123, 4) + b"\x00\x00\x00\x00"
        client.send_raw(bad_ver)
        t, fl, seq, _ = sc.read_message(client.proc.stdout)
        self.assertEqual((t, fl, seq), (sc.MSG_ERROR, sc.ERR_BAD_HEADER, 123))

        # Oversized payload_len refused without allocating/crashing.
        huge_hdr = sc.HEADER_STRUCT.pack(sc.MAGIC, sc.PROTOCOL_VERSION, sc.MSG_STEP, 0, 124, 2000)
        client.send_raw(huge_hdr)
        t, fl, seq, _ = sc.read_message(client.proc.stdout)
        self.assertEqual((t, fl, seq), (sc.MSG_ERROR, sc.ERR_BAD_PAYLOAD, 124))

        # Garbage bytes followed immediately by a valid STEP frame:
        # server emits ERR_BAD_HEADER, resynchronises to RNSV, and answers with FRAME.
        step_msg = sc.encode_message(sc.MSG_STEP, b"\x00\x00\x00\x00", seq=555)
        client.send_raw(b"junk" + step_msg)
        t1, fl1, _, _ = sc.read_message(client.proc.stdout)
        self.assertEqual((t1, fl1), (sc.MSG_ERROR, sc.ERR_BAD_HEADER))
        t2, fl2, seq2, p2 = sc.read_message(client.proc.stdout)
        self.assertEqual((t2, fl2, seq2), (sc.MSG_FRAME, 0, 555))
        fd = sc.parse_frame_payload(seq2, p2)
        self.assertEqual(fd.frame_index, 1)

        # Clean QUIT still succeeds after all errors.
        ack = client.quit()
        self.assertEqual(ack.op, sc.MSG_QUIT)
        self.assertEqual(client.wait(), 0)

    def test_region_override_and_eof_flushes_movie(self):
        rom_path = self._save("color.nes", build_color_pad_rom())
        movie_out = os.path.join(self.dir.name, "eof.rnm")
        client = sc.ServeClient(RATNES, rom_path, region="pal", movie_out=movie_out)
        self.assertEqual(client.hello.region, "pal")
        fd = client.step(sc.BTN_A, 0)
        self.assertEqual(fd.frame_index, 1)
        # Close stdin without QUIT; server must still exit 0 and write movie_out.
        client.proc.stdin.close()
        self.assertEqual(client.wait(), 0)
        client.close()
        with open(movie_out, "r", encoding="utf-8") as f:
            text = f.read()
        self.assertIn("region pal\n", text)
        self.assertIn("f . .......A ........\n", text)

    def test_cli_refusals(self):
        rom_path = self._save("color.nes", build_color_pad_rom())
        bad_ext = ratnes("serve", rom_path, "--movie-out", os.path.join(self.dir.name, "out.fm2"))
        self.assertNotEqual(bad_ext.returncode, 0)
        bad_reg = ratnes("serve", rom_path, "--region", "secam")
        self.assertNotEqual(bad_reg.returncode, 0)
        missing = ratnes("serve", os.path.join(self.dir.name, "missing.nes"))
        self.assertNotEqual(missing.returncode, 0)


if __name__ == "__main__":
    unittest.main()
