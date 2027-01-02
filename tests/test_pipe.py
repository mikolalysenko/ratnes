"""Tests for `ratnes pipe` (docs/pipe-protocol.md) and `tools/play/play.py`."""
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request

from harness import RATNES, ines, ratnes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLAY_PY = os.path.join(ROOT, "tools", "play", "play.py")

WIDTH = 256
HEIGHT = 240
PIXEL_COUNT = WIDTH * HEIGHT
VIDEO_BYTES = PIXEL_COUNT * 2
PALETTE_BYTES = 512 * 3


def make_rom(code):
    size = 16384
    prg = bytearray(b"\xEA" * size)
    prg[:len(code)] = code
    prg[size - 4] = 0x00
    prg[size - 3] = 0x80
    return ines(prg)


def wait_vbl(buf):
    loop = 0x8000 + len(buf)
    buf.extend((0x2C, 0x02, 0x20))  # BIT $2002
    rel = loop - (0x8000 + len(buf) + 2)
    buf.extend((0x10, rel & 0xFF))  # BPL loop


def set_ppu_addr(buf, addr):
    buf.extend((0xA9, (addr >> 8) & 0xFF, 0x8D, 0x06, 0x20))
    buf.extend((0xA9, addr & 0xFF, 0x8D, 0x06, 0x20))


def write_ppu_byte(buf, addr, val):
    set_ppu_addr(buf, addr)
    buf.extend((0xA9, val, 0x8D, 0x07, 0x20))


def solid_color_rom(color_index, mask=0x00):
    """Sets universal background colour `$3F00` to `color_index` and spins."""
    code = bytearray()
    code.extend((0x78, 0xD8))        # SEI; CLD
    code.extend((0x2C, 0x02, 0x20))  # clear stale vblank
    wait_vbl(code)
    wait_vbl(code)
    write_ppu_byte(code, 0x3F00, color_index)
    set_ppu_addr(code, 0x3F00)
    code.extend((0xA9, mask, 0x8D, 0x01, 0x20))  # STA $2001
    spin = 0x8000 + len(code)
    code.extend((0x4C, spin & 0xFF, (spin >> 8) & 0xFF))
    return make_rom(code)


def pad_color_rom():
    """Each frame: polls controller 1 into $00, writes $00 + $01 to $3F00,
    and increments $01 (frame counter) so every frame and button differs."""
    code = bytearray()
    code.extend((0x78, 0xD8))        # SEI; CLD
    code.extend((0xA9, 0x00, 0x85, 0x00, 0x85, 0x01))  # $00=0, $01=0
    code.extend((0x2C, 0x02, 0x20))  # clear stale vblank
    wait_vbl(code)
    wait_vbl(code)

    loop = 0x8000 + len(code)
    # Strobe controller 1: write 1 then 0 to $4016
    code.extend((0xA9, 0x01, 0x8D, 0x16, 0x40))
    code.extend((0xA9, 0x00, 0x8D, 0x16, 0x40))
    # Read 8 bits LSB-first into $00 (matching A=bit0 .. Right=bit7)
    code.extend((0x85, 0x00))        # STA $00 (0)
    code.extend((0xA2, 0x08))        # LDX #$08
    read_loop = 0x8000 + len(code)
    code.extend((0xAD, 0x16, 0x40))  # LDA $4016
    code.extend((0x4A,))             # LSR A -> carry
    code.extend((0x66, 0x00))        # ROR $00
    code.extend((0xCA,))             # DEX
    rel = read_loop - (0x8000 + len(code) + 2)
    code.extend((0xD0, rel & 0xFF))  # BNE read_loop

    # Wait for vblank, increment $01, paint colour ($00 ^ $01) & $3F
    wait_vbl(code)
    code.extend((0xE6, 0x01))        # INC $01
    code.extend((0xA5, 0x00))        # LDA $00
    code.extend((0x45, 0x01))        # EOR $01
    code.extend((0x29, 0x3F))        # AND #$3F
    code.extend((0xAA,))             # TAX
    set_ppu_addr(code, 0x3F00)
    code.extend((0x8E, 0x07, 0x20))  # STX $2007
    set_ppu_addr(code, 0x3F00)
    code.extend((0xA9, 0x00, 0x8D, 0x01, 0x20))  # STA $2001 (rendering off)
    code.extend((0x4C, loop & 0xFF, (loop >> 8) & 0xFF))
    return make_rom(code)


class PipeSession:
    def __init__(self, rom_path, extra_args=()):
        self.proc = subprocess.Popen(
            [RATNES, "pipe", rom_path, *extra_args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.greeting = self.readline()

    def readline(self):
        raw = self.proc.stdout.readline()
        if not raw:
            raise AssertionError("ratnes pipe closed stdout unexpectedly")
        return raw.decode("utf-8").rstrip("\r\n")

    def read_exact(self, n):
        buf = bytearray()
        while len(buf) < n:
            chunk = self.proc.stdout.read(n - len(buf))
            if not chunk:
                raise AssertionError(f"short read: wanted {n}, got {len(buf)}")
            buf.extend(chunk)
        return bytes(buf)

    def send_raw(self, data):
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def send(self, line):
        self.send_raw((line + "\n").encode("utf-8"))

    def cmd(self, line):
        self.send(line)
        return self.readline()

    def step(self, pad0=0, pad1=0):
        self.send(f"step {pad0:02x} {pad1:02x}")
        return self._read_frame()

    def step_movie(self):
        self.send("step_movie")
        return self._read_frame()

    def _read_frame(self):
        header = self.readline()
        parts = header.split(" ")
        if parts[0] != "frame" or len(parts) != 5:
            raise AssertionError(f"expected frame header, got {header!r}")
        frames, cycles, vlen, alen = map(int, parts[1:])
        video = self.read_exact(vlen)
        audio = self.read_exact(alen)
        trailer = self.read_exact(4)
        if trailer != b"end\n":
            raise AssertionError(f"expected b'end\\n', got {trailer!r}")
        return frames, cycles, video, audio

    def palette(self):
        return self.binary("palette")

    def binary(self, command):
        self.send(command)
        header = self.readline()
        parts = header.split(" ")
        if parts[0] != "data" or len(parts) != 2:
            raise AssertionError(f"expected data header, got {header!r}")
        data = self.read_exact(int(parts[1]))
        trailer = self.read_exact(4)
        if trailer != b"end\n":
            raise AssertionError(f"expected b'end\\n', got {trailer!r}")
        return data

    def quit(self):
        reply = self.cmd("quit")
        self.proc.wait(timeout=10)
        return reply

    def close(self):
        if self.proc.poll() is None:
            try:
                self.proc.stdin.close()
            except Exception:
                pass
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            if stream is not None and not stream.closed:
                stream.close()


def parse_run_hash(stdout):
    m = re.search(rb"hash frame=(\d+) cycles=(\d+) sha256=([0-9a-f]{64})", stdout)
    if not m:
        raise AssertionError(f"no hash line in {stdout!r}")
    return int(m.group(1)), int(m.group(2)), m.group(3).decode()


class PipeTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def rom(self, image, name="test.nes"):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as f:
            f.write(image)
        return path

    def open_pipe(self, rom_path, extra_args=()):
        s = PipeSession(rom_path, extra_args)
        self.addCleanup(s.close)
        return s

    def test_greeting_frame_size_and_palette_color(self):
        rom_path = self.rom(solid_color_rom(0x12))
        s = self.open_pipe(rom_path)
        self.assertEqual(s.greeting, "ok ratnes-pipe 1 ntsc 256 240 48000")

        pal = s.palette()
        self.assertEqual(len(pal), PALETTE_BYTES)
        # Entry 0x12 in 2C02G_wiki.pal (src/png.rt): 0x4B30FF.
        r, g, b = pal[0x12 * 3 : 0x12 * 3 + 3]
        self.assertEqual((r, g, b), (0x4B, 0x30, 0xFF))

        # Step past PPU warmup and palette write.
        for _ in range(5):
            frames, cycles, video, audio = s.step(0, 0)
            self.assertEqual(len(video), VIDEO_BYTES)
            self.assertGreater(len(audio), 0)
            self.assertEqual(len(audio) % 2, 0)
        self.assertEqual(frames, 5)
        self.assertGreater(cycles, 0)

        pixels = struct.unpack(f"<{PIXEL_COUNT}H", video)
        self.assertEqual(pixels[0], 0x12)
        self.assertTrue(all(p == 0x12 for p in pixels), "expected solid colour 0x12 frame")

        self.assertEqual(s.quit(), "ok bye")
        self.assertEqual(s.proc.returncode, 0)

    def test_determinism_same_commands_give_same_bytes(self):
        rom_path = self.rom(pad_color_rom())
        inputs = [0x00, 0x01, 0x09, 0x80, 0x42, 0xFF]

        def run_once():
            s = self.open_pipe(rom_path)
            out = []
            for p0 in inputs:
                out.append(s.step(p0, 0x00))
            self.assertEqual(s.quit(), "ok bye")
            return out

        run_a = run_once()
        run_b = run_once()
        self.assertEqual(run_a, run_b)

    def test_save_and_load_continues_identically(self):
        rom_path = self.rom(pad_color_rom())
        state_path = os.path.join(self.dir.name, "slot with space.state")

        s = self.open_pipe(rom_path)
        for p0 in (0x00, 0x00, 0x00, 0x01):
            s.step(p0, 0x00)
        save_reply = s.cmd(f"save {state_path}")
        self.assertTrue(save_reply.startswith("ok saved "), save_reply)

        # Reference branch after save point
        expected_hashes = []
        for p0 in (0x02, 0x80, 0x09, 0x40):
            _, _, video, _ = s.step(p0, 0x00)
            expected_hashes.append(hashlib.sha256(video).hexdigest())

        # Diverge with different input, then reload and verify identical hashes
        s.step(0xFF, 0x00)
        s.step(0xAA, 0x00)
        load_reply = s.cmd(f"load {state_path}")
        self.assertTrue(load_reply.startswith("ok loaded 4 "), load_reply)

        reloaded_hashes = []
        for p0 in (0x02, 0x80, 0x09, 0x40):
            _, _, video, _ = s.step(p0, 0x00)
            reloaded_hashes.append(hashlib.sha256(video).hexdigest())

        self.assertEqual(reloaded_hashes, expected_hashes)
        self.assertEqual(s.quit(), "ok bye")

    def test_step_n_equals_single_steps(self):
        rom_path = self.rom(pad_color_rom())

        single = self.open_pipe(rom_path)
        for _ in range(7):
            single.step(0x09, 0x00)
        h_single = single.cmd("hash")
        t_single = single.cmd("time")
        p_single = single.cmd("peek 00 2")
        single.quit()

        batched = self.open_pipe(rom_path)
        reply = batched.cmd("step_n 7 09 00")
        self.assertTrue(reply.startswith("ok stepped 7 7 "), reply)
        h_batch = batched.cmd("hash")
        t_batch = batched.cmd("time")
        p_batch = batched.cmd("peek 00 2")
        batched.quit()

        self.assertEqual(h_batch, h_single)
        self.assertEqual(t_batch, t_single)
        self.assertEqual(p_batch, p_single)
        # Button byte 0x09 should be latched in $00 by pad_color_rom.
        self.assertTrue(p_single.startswith("ok peek 0000 09"), p_single)

    def test_video_trials_equal_step_and_file_states(self):
        rom = self.rom(pad_color_rom())
        ref = self.open_pipe(rom)
        branch = self.open_pipe(rom)
        cold = branch.binary("snapshot 0")
        self.assertEqual(branch.cmd("step_n 6 00 00"), ref.cmd("step_n 6 00 00"))
        parent = branch.binary("snapshot 255")
        path = os.path.join(self.dir.name, "parent")
        self.assertEqual(ref.cmd("save " + path), f"ok saved {len(parent)}")
        with open(path, "rb") as f:
            self.assertEqual(f.read(), parent)
        branch.send("trial 255 41 82")
        n, cycles, video, audio = branch._read_frame()
        self.assertEqual((n, cycles, video), ref.step(0x41, 0x82)[:3])
        self.assertEqual(audio, b"")
        child = branch.binary("snapshot 1")
        self.assertEqual(child, ref.binary("snapshot 1"))
        # The same pictures can have different successors. A short reply
        # must still run the frame, including all its controller reads.
        self.assertEqual(branch.cmd("trial 255 41 82"), f"ok same {n} {cycles}")
        self.assertEqual(branch.binary("snapshot 1"), child)
        self.assertEqual(branch.cmd("recall 255"), ref.cmd("load " + path))
        self.assertEqual(branch.binary("snapshot 1"), parent)
        self.assertEqual(branch.step(0x19, 0x22), ref.step(0x19, 0x22))
        self.assertEqual(branch.cmd("recall 0"), "ok loaded 0 0")
        self.assertEqual(branch.binary("snapshot 1"), cold)
        fresh = self.open_pipe(rom)
        self.assertEqual(branch.step(), fresh.step())

    def test_parallel_video_children_are_independent_and_ordered(self):
        rom = self.rom(pad_color_rom())
        pipe = self.open_pipe(rom)
        reference = self.open_pipe(rom)
        pads = [(b, 255 - b) for b in (0, 1, 2, 4, 8, 16, 0, 0)] * 8
        pairs = "".join(f"{a:02x}{b:02x}" for a, b in pads)
        for delay in (0, 7):
            if delay:
                pipe.cmd(f"step_n {delay} 00 00")
                reference.cmd(f"step_n {delay} 00 00")
            parent = pipe.binary("snapshot 2")
            self.assertEqual(reference.binary("snapshot 2"), parent)
            expected = []
            for a, b in pads:
                reference.cmd("recall 2")
                video = reference.step(a, b)[2]
                expected.append((reference.binary("snapshot 1"), video))
            reference.cmd("recall 2")
            for workers in (1, 3, 16):
                command = f"branches 2 {workers} {pairs}"
                self.assertEqual(pipe.cmd(command), f"branches {len(pads)}")
                picture = None
                for want in expected:
                    token, byte_count, offset, pixels = pipe.readline().split()
                    self.assertEqual(token, "child")
                    state = pipe.read_exact(int(byte_count))
                    start, size = int(offset), int(pixels)
                    if picture is None:
                        self.assertEqual((start, size), (0, 256 * 240 * 2))
                        picture = b""
                    picture = picture[:start] + pipe.read_exact(size) + picture[start + size:]
                    self.assertEqual(pipe.readline(), "end")
                    self.assertEqual((state, picture), want)
                self.assertEqual(pipe.binary("snapshot 3"), parent)
                self.assertEqual(pipe.cmd("recall 2"), reference.cmd("recall 2"))
        self.assertEqual(pipe.step(), reference.step())

    def test_video_trial_errors_preserve_machine_and_recording(self):
        rom = self.rom(pad_color_rom())
        s = self.open_pipe(rom)
        s.step()
        state = s.binary("snapshot 255")
        for bad in ("snapshot", "snapshot 256", "snapshot 0 1", "recall 256", "recall 254",
                    "trial 0 00 00", "trial 255 00 GG", "trial", "trial 255 XX 00", "trial 1 2 3 4",
                    "branches", "branches 0 1 0000", "branches 255 0 0000", "branches 255 17 0000",
                    "branches 255 1 000g", "branches 255 1 000", "branches 255 1 " + "0000" * 65):
            with self.subTest(command=bad):
                self.assertTrue(s.cmd(bad).startswith("err "))
                self.assertEqual(s.binary("snapshot 1"), state)
        recording = self.open_pipe(rom, ["--record", os.path.join(self.dir.name, "record.rnm")])
        for command in ("snapshot 0", "recall 0", "trial 00 00", "branches 0 1 0000"):
            self.assertTrue(recording.cmd(command).startswith("err "))
        self.assertEqual(recording.step()[0], 1)

    def test_malformed_commands_return_errors_and_continue(self):
        rom_path = self.rom(solid_color_rom(0x05))
        s = self.open_pipe(rom_path)

        bad_lines = [
            b"\n",
            b"bogus\n",
            b"step 00\n",
            b"step zz 00\n",
            b"step 0 00\n",
            b"step  00 00\n",
            b" step 00 00\n",
            b"step 00 00 \n",
            b"step_n abc 00 00\n",
            b"step_cycles\n",
            b"step_cycles abc 00 00\n",
            b"step_cycles 10 00 00 bogus\n",
            b"step_subframe\n",
            b"step_subframe 00\n",
            b"step_subframe zzzz\n",
            b"ppu extra\n",
            b"step_movie\n",
            b"peek\n",
            b"peek 0800\n",
            b"peek 07ff 2\n",
            b"peek 0000 0\n",
            b"save\n",
            b"load\n",
            b"load /nonexistent/ratnes/missing.state\n",
            b"bad\x00byte\n",
            b"bad\rbyte\n",
            b"\xff\xfe\n",
            b"x" * 5000 + b"\n",
        ]
        for payload in bad_lines:
            s.send_raw(payload)
            reply = s.readline()
            self.assertTrue(reply.startswith("err "), f"for {payload[:24]!r}, got {reply!r}")

        # Process must still be alive and healthy.
        frames, _, video, _ = s.step(0, 0)
        self.assertEqual(frames, 1)
        self.assertEqual(len(video), VIDEO_BYTES)
        self.assertEqual(s.cmd("movie"), "ok movie 0 0")
        self.assertEqual(s.quit(), "ok bye")
        self.assertEqual(s.proc.returncode, 0)

    def test_record_replays_to_same_run_hash(self):
        rom_path = self.rom(pad_color_rom())
        movie_path = os.path.join(self.dir.name, "recorded.rnm")

        s = self.open_pipe(rom_path, ("--record", movie_path))
        s.step(0x00, 0x00)
        s.step(0x00, 0x00)
        s.step(0x00, 0x00)
        s.step(0x01, 0x00)
        s.step_n_reply = s.cmd("step_n 3 09 02")
        self.assertTrue(s.step_n_reply.startswith("ok stepped 3 7 "), s.step_n_reply)
        s.cmd("reset")
        s.step(0x80, 0x00)
        frames, cycles, video, _ = s.step(0x40, 0x00)
        pipe_hash = hashlib.sha256(video).hexdigest()
        self.assertEqual(s.quit(), "ok bye")

        run_done = ratnes("run", rom_path, "--movie", movie_path, "--hash")
        self.assertEqual(run_done.returncode, 0, run_done.stderr)
        r_frames, r_cycles, r_hash = parse_run_hash(run_done.stdout)
        self.assertEqual(r_frames, frames)
        self.assertEqual(r_cycles, cycles)
        self.assertEqual(r_hash, pipe_hash)

    def test_step_movie_replays_and_stops_at_end(self):
        rom_path = self.rom(pad_color_rom())
        movie_path = os.path.join(self.dir.name, "short.rnm")

        rec = self.open_pipe(rom_path, ("--record", movie_path))
        expected = []
        for p0 in (0x00, 0x01, 0x09, 0x80):
            _, _, video, _ = rec.step(p0, 0x00)
            expected.append(hashlib.sha256(video).hexdigest())
        self.assertEqual(rec.quit(), "ok bye")

        play = self.open_pipe(rom_path, ("--movie", movie_path))
        self.assertEqual(play.cmd("movie"), "ok movie 0 4")
        replayed = []
        for _ in range(4):
            _, _, video, _ = play.step_movie()
            replayed.append(hashlib.sha256(video).hexdigest())
        self.assertEqual(replayed, expected)
        self.assertEqual(play.cmd("movie"), "ok movie 4 4")
        self.assertEqual(play.cmd("step_movie"), "err end of movie")
        self.assertEqual(play.quit(), "ok bye")

    def test_step_cycles_ppu_and_step_subframe(self):
        rom_path = self.rom(pad_color_rom())

        s = self.open_pipe(rom_path)
        p0 = s.cmd("ppu")
        self.assertEqual(p0, "ok ppu 0 6 0 0 0000")

        # Hold pads for 100 CPU cycles and verify PPU advances (300 dots on NTSC, from dot 6).
        r_cyc = s.cmd("step_cycles 100 00 00")
        parts = r_cyc.split(" ")
        self.assertEqual(parts[:3], ["ok", "cycles", "100"])
        self.assertEqual(int(parts[4]), 100)
        self.assertEqual(int(parts[5]), 0)
        self.assertEqual(int(parts[6]), 306)

        p1 = s.cmd("ppu")
        ppu_parts = p1.split(" ")
        self.assertEqual(ppu_parts[:5], ["ok", "ppu", "0", "306", "0"])
        self.assertEqual(int(ppu_parts[5]), 100)
        self.assertEqual(len(ppu_parts[6]), 4)

        # step_subframe should stop at vblank when the ROM has not yet strobed.
        r_sf = s.cmd("step_subframe 00000000")
        sf_parts = r_sf.split(" ")
        self.assertEqual(sf_parts[:4], ["ok", "subframe", "1", "1"])
        self.assertEqual(int(sf_parts[5]), 1)
        self.assertEqual(s.quit(), "ok bye")

    def test_play_server_serves_page_and_frame(self):
        rom_path = self.rom(solid_color_rom(0x16))
        state_path = os.path.join(self.dir.name, "play.state")
        proc = subprocess.Popen(
            [
                sys.executable,
                PLAY_PY,
                rom_path,
                "--ratnes",
                RATNES,
                "--host",
                "127.0.0.1",
                "--port",
                "0",
                "--state",
                state_path,
                "--region",
                "pal",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        stderr_text = ""
        try:
            ready = proc.stdout.readline().strip()
            m = re.match(r"^ratnes play: (http://127\.0\.0\.1:\d+/)$", ready)
            self.assertIsNotNone(m, f"unexpected startup line: {ready!r}")
            base = m.group(1).rstrip("/")

            with urllib.request.urlopen(base + "/", timeout=10) as resp:
                html = resp.read().decode("utf-8")
                self.assertEqual(resp.status, 200)
                self.assertIn("<canvas", html)
                self.assertNotIn("http://", html)
                self.assertNotIn("https://", html)

            with urllib.request.urlopen(base + "/api/info", timeout=10) as resp:
                info = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(info["region"], "pal")
                self.assertEqual(info["width"], WIDTH)
                self.assertEqual(info["height"], HEIGHT)
                self.assertEqual(len(info["palette"]), PALETTE_BYTES)

            req = urllib.request.Request(
                base + "/api/step",
                data=json.dumps({"pad0": 0, "pad1": 0}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                frame_bytes = resp.read()
                self.assertEqual(resp.status, 200)
                self.assertEqual(len(frame_bytes), VIDEO_BYTES)
                self.assertEqual(resp.headers.get("X-Ratnes-Frame"), "1")

            # Save and load state endpoints
            save_req = urllib.request.Request(base + "/api/save", method="POST")
            with urllib.request.urlopen(save_req, timeout=10) as resp:
                saved = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(saved["ok"])
                self.assertGreater(saved["bytes"], 0)
            load_req = urllib.request.Request(base + "/api/load", method="POST")
            with urllib.request.urlopen(load_req, timeout=10) as resp:
                loaded = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(loaded["ok"])
                self.assertEqual(loaded["frame"], 1)

            # Audio streaming, Gamepad API presence, and numbered savestate slots (0-9).
            self.assertIn("AudioContext", html)
            self.assertIn("getGamepads", html)
            self.assertIn("slotBar", html)
            self.assertNotIn("Video only", html)

            # Save slot 2 at frame 1, advance with audio to frame 4, save slot 7.
            save2 = urllib.request.Request(
                base + "/api/save",
                data=json.dumps({"slot": 2}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(save2, timeout=10) as resp:
                s2 = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(s2["ok"])
                self.assertEqual(s2["slot"], 2)
                self.assertTrue(s2["slots"][2])

            audio_bytes_total = 0
            for expected_frame in (2, 3, 4):
                step_audio = urllib.request.Request(
                    base + "/api/step",
                    data=json.dumps({"pad0": 0, "pad1": 0, "audio": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(step_audio, timeout=10) as resp:
                    payload = resp.read()
                    self.assertEqual(resp.status, 200)
                    vl = int(resp.headers["X-Ratnes-Video-Len"])
                    al = int(resp.headers["X-Ratnes-Audio-Len"])
                    sr = int(resp.headers["X-Ratnes-Sample-Rate"])
                    self.assertEqual(vl, VIDEO_BYTES)
                    self.assertEqual(sr, info["sampleRate"])
                    self.assertGreater(al, 0)
                    self.assertEqual(al % 2, 0)
                    self.assertEqual(len(payload), vl + al)
                    self.assertEqual(int(resp.headers["X-Ratnes-Frame"]), expected_frame)
                    audio_bytes_total += al
            self.assertGreater(audio_bytes_total, 0)

            save7 = urllib.request.Request(
                base + "/api/save",
                data=json.dumps({"slot": 7}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(save7, timeout=10) as resp:
                s7 = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(s7["slot"], 7)
                self.assertTrue(s7["slots"][2])
                self.assertTrue(s7["slots"][7])

            # Load slot 2 -> frame 1; load slot 7 -> frame 4.
            for slot, want_frame in ((2, 1), (7, 4)):
                lreq = urllib.request.Request(
                    base + "/api/load",
                    data=json.dumps({"slot": slot}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(lreq, timeout=10) as resp:
                    ld = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(ld["ok"])
                    self.assertEqual(ld["slot"], slot)
                    self.assertEqual(ld["frame"], want_frame)

            # Out-of-range slot is rejected with HTTP 400.
            bad_slot = urllib.request.Request(
                base + "/api/save",
                data=json.dumps({"slot": 10}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(bad_slot, timeout=10)
            self.assertEqual(ctx.exception.code, 400)
            ctx.exception.close()
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
            stderr_text = proc.stderr.read() if proc.stderr is not None else ""
            if proc.stdout is not None:
                proc.stdout.close()
            if proc.stderr is not None:
                proc.stderr.close()
        self.assertEqual(proc.returncode, 0, stderr_text)


if __name__ == "__main__":
    unittest.main()
