"""Tests for `tools/video` (social-media NES clip recorder & exporter)."""
from __future__ import annotations

from fractions import Fraction
import io
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS_DIR)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)

from tools.video import exporter, hud, movie_util, pipe_client, presets

FFMPEG_BIN = shutil.which("ffmpeg")
FFPROBE_BIN = shutil.which("ffprobe")
VIDEO_PKG = os.path.join(ROOT, "tools", "video")

try:
    from harness import RATNES, ines
except Exception:
    RATNES = ""
    ines = None


# Minimal mock `ratnes pipe` executable written to a temp file for end-to-end ffmpeg tests.
# Speaks `ratnes-pipe 1` verbatim, draws a crisp animated pixel-art frame, and synthesizes
# a clean 48 kHz mono 16-bit square wave so both video and audio muxing are tested for real.
MOCK_PIPE_SCRIPT = r'''#!/usr/bin/env python3
import math
import struct
import sys

WIDTH = 256
HEIGHT = 240
SAMPLE_RATE = 48000
SAMPLES_PER_FRAME = 799  # ~48000 / 60.0988

PAD_ORDER = "RLDUTSBA"
PAD_BITS = {"R": 0x80, "L": 0x40, "D": 0x20, "U": 0x10, "T": 0x08, "S": 0x04, "B": 0x02, "A": 0x01}


def parse_pad(tok):
    if not tok or tok == "-":
        return 0
    m = 0
    for ch, b in zip(tok, PAD_ORDER):
        if ch not in (".", " ", "-"):
            m |= PAD_BITS[b]
    return m


def load_movie(path):
    pads = []
    lead = 0
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if s.startswith("f "):
                parts = s.split()
                pads.append((parse_pad(parts[2]), parse_pad(parts[3])))
            elif s.startswith("|"):
                segs = s.split("|")
                pads.append((parse_pad(segs[2]), parse_pad(segs[3])))
                lead = 1  # FCEUX's power-on frame, which ratnes drops
    return pads[lead:]


def make_palette():
    pal = bytearray(512 * 3)
    colors = {
        0: (92, 148, 252),   # NES sky blue
        1: (200, 76, 12),    # brick / ground
        2: (252, 188, 176),  # highlight
        3: (0, 168, 0),      # pipe / bush green
        4: (216, 40, 0),     # hero red
        5: (252, 216, 168),  # skin / coin
        6: (252, 252, 252),  # cloud white
        7: (20, 20, 20),     # outline black
    }
    for idx, rgb in colors.items():
        pal[idx * 3:idx * 3 + 3] = bytes(rgb)
    for idx in range(8, 512):
        pal[idx * 3:idx * 3 + 3] = bytes(((idx * 37) & 255, (idx * 73) & 255, (idx * 19) & 255))
    return bytes(pal)


def render_frame(frame_idx, pad0):
    # Fast scanline-built 256x240 u16 LE pixel frame with sky, clouds, hills, ground, and runner
    sky_row = struct.pack("<H", 0) * WIDTH
    ground_row = struct.pack("<H", 1) * WIDTH
    rows = [bytearray(sky_row) for _ in range(HEIGHT)]

    def rect(x0, y0, w, h, col):
        px = struct.pack("<H", col)
        x1 = min(WIDTH, x0 + w)
        x0c = max(0, x0)
        if x0c >= x1:
            return
        seg = px * (x1 - x0c)
        for y in range(max(0, y0), min(HEIGHT, y0 + h)):
            rows[y][x0c * 2:x1 * 2] = seg

    # Scrolling clouds
    shift = (frame_idx * 2) % WIDTH
    for cx in (40, 150, 220):
        x = (cx - shift) % WIDTH
        rect(x, 34, 28, 10, 6)
        rect(x + 6, 28, 16, 6, 6)

    # Green pipe
    px_pipe = (200 - shift) % WIDTH
    rect(px_pipe, 164, 26, 44, 3)
    rect(px_pipe - 2, 160, 30, 8, 3)

    # Ground bricks
    for y in range(208, HEIGHT):
        rows[y][:] = ground_row
    for gx in range(0, WIDTH, 16):
        rect((gx - shift) % WIDTH, 208, 1, 32, 7)
    rect(0, 224, WIDTH, 1, 7)

    # Runner sprite moving right and jumping when A is held
    rx = 40 + (frame_idx * 3) % 160
    ry = 176 - (24 if (pad0 & 0x01) else 0)
    rect(rx, ry, 14, 16, 4)
    rect(rx + 2, ry + 16, 10, 16, 5)
    rect(rx + 10, ry + 4, 3, 3, 7)

    return b"".join(bytes(r) for r in rows)


def render_audio(frame_idx, pad0):
    freq = 660.0 if (pad0 & 0x01) else 440.0
    amp = 6000
    samples = []
    base = frame_idx * SAMPLES_PER_FRAME
    for i in range(SAMPLES_PER_FRAME):
        phase = ((base + i) * freq / SAMPLE_RATE) % 1.0
        samples.append(amp if phase < 0.5 else -amp)
    return struct.pack(f"<{SAMPLES_PER_FRAME}h", *samples)


def main():
    args = sys.argv[1:]
    if not args or args[0] != "pipe":
        sys.stderr.write("expected pipe subcommand\n")
        return 2
    movie_path = None
    region = "ntsc"
    i = 2
    while i < len(args):
        if args[i] == "--movie" and i + 1 < len(args):
            movie_path = args[i + 1]
            i += 2
        elif args[i] == "--region" and i + 1 < len(args):
            region = args[i + 1]
            i += 2
        elif args[i] == "--force":
            i += 1
        else:
            i += 2 if i + 1 < len(args) and not args[i + 1].startswith("--") else 1

    movie = load_movie(movie_path) if movie_path else []
    cursor = 0
    frames = 0
    cycles = 0
    last_pad0 = 0
    pal = make_palette()

    out = sys.stdout.buffer
    out.write(f"ok ratnes-pipe 1 {region} {WIDTH} {HEIGHT} {SAMPLE_RATE}\n".encode("ascii"))
    out.flush()

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split()
        cmd = parts[0]
        if cmd == "palette":
            out.write(f"data {len(pal)}\n".encode("ascii"))
            out.write(pal)
            out.write(b"end\n")
        elif cmd == "movie":
            out.write(f"ok movie {cursor} {len(movie)}\n".encode("ascii"))
        elif cmd == "step":
            pad0 = int(parts[1], 16)
            last_pad0 = pad0
            frames += 1
            cycles += 29780
            vid = render_frame(frames, pad0)
            aud = render_audio(frames, pad0)
            out.write(f"frame {frames} {cycles} {len(vid)} {len(aud)}\n".encode("ascii"))
            out.write(vid)
            out.write(aud)
            out.write(b"end\n")
        elif cmd == "step_movie":
            if not movie:
                out.write(b"err no movie loaded\n")
            elif cursor >= len(movie):
                out.write(b"err end of movie\n")
            else:
                pad0, _pad1 = movie[cursor]
                cursor += 1
                last_pad0 = pad0
                frames += 1
                cycles += 29780
                vid = render_frame(frames, pad0)
                aud = render_audio(frames, pad0)
                out.write(f"frame {frames} {cycles} {len(vid)} {len(aud)}\n".encode("ascii"))
                out.write(vid)
                out.write(aud)
                out.write(b"end\n")
        elif cmd == "skip_movie":
            n = min(int(parts[1]), len(movie) - cursor)
            if n <= 0:
                out.write(b"err end of movie\n")
            else:
                cursor += n
                last_pad0 = movie[cursor - 1][0]
                frames += n
                cycles += n * 29780
                out.write(f"ok skipped {n} {cursor} {frames} {cycles}\n".encode("ascii"))
        elif cmd == "step_n":
            n = int(parts[1])
            frames += n
            cycles += n * 29780
            out.write(f"ok stepped {n} {frames} {cycles}\n".encode("ascii"))
        elif cmd == "peek":
            addr = int(parts[1], 16)
            count = int(parts[2]) if len(parts) > 2 else 1
            # Deterministic synthetic RAM bytes that evolve with frames
            data = bytearray()
            for k in range(count):
                a = addr + k
                if a == 0x006D:
                    data.append((frames >> 6) & 0xFF)
                elif a == 0x0086:
                    data.append((frames * 3) & 0xFF)
                else:
                    data.append((a ^ frames ^ last_pad0) & 0xFF)
            out.write(f"ok peek {addr:04X} {data.hex().upper()}\n".encode("ascii"))
        elif cmd == "time":
            total_ms = int(frames * 1000 * 655171 // 39375000)
            ms = total_ms % 1000
            sec_total = total_ms // 1000
            secs = sec_total % 60
            mins = (sec_total // 60) % 60
            hrs = sec_total // 3600
            hms = f"{hrs}:{mins:02d}:{secs:02d}.{ms:03d}"
            out.write(f"ok time {frames} {cycles} {cycles * 12} {hms} {sec_total} 0 1\n".encode("ascii"))
        elif cmd == "quit":
            out.write(b"ok bye\n")
            out.flush()
            return 0
        else:
            out.write(f"err unknown command {cmd}\n".encode("ascii"))
        out.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def _ffprobe_json(path: str) -> dict:
    assert FFPROBE_BIN is not None
    proc = subprocess.run(
        [
            FFPROBE_BIN, "-v", "error",
            "-show_entries", "stream=codec_type,codec_name,width,height,pix_fmt,nb_frames,r_frame_rate",
            "-show_entries", "format=duration,size",
            "-of", "json",
            path,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    return json.loads(proc.stdout.decode("utf-8"))


def _make_sample_bk2_bytes(frame_count: int = 30) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("Header.txt", "Platform NES\nCore NesHawk\nGameName Demo\n")
        lines = [
            "[Input]",
            "LogKey:#Reset|Power|#P1 Up|P1 Down|P1 Left|P1 Right|P1 Start|P1 Select|P1 B|P1 A|",
        ]
        for i in range(frame_count):
            if i == 5:
                lines.append("|..|....S...|")
            elif i > 5:
                lines.append("|..|...R...A|")
            else:
                lines.append("|..|........|")
        lines.append("[/Input]")
        zf.writestr("Input Log.txt", "\n".join(lines) + "\n")
    return buf.getvalue()


class TestPresets(unittest.TestCase):
    def test_region_fps_exact_rationals(self):
        self.assertEqual(presets.region_fps("ntsc"), Fraction(39_375_000, 655_171))
        self.assertEqual(presets.region_fps("pal"), Fraction(53_203_425, 1_063_920))
        self.assertEqual(presets.region_fps("dendy"), Fraction(53_203_425, 1_063_920))
        self.assertEqual(presets.region_fps_str("ntsc"), "39375000/655171")
        with self.assertRaises(ValueError):
            presets.region_fps("secam")

    def test_resolve_preset_aliases_and_extensions(self):
        self.assertEqual(presets.resolve_preset("twitter").name, "x")
        self.assertEqual(presets.resolve_preset("bluesky").name, "x")
        self.assertEqual(presets.resolve_preset("shorts").name, "vertical")
        self.assertEqual(presets.resolve_preset("1080p").name, "youtube")
        self.assertEqual(presets.resolve_preset("vp9").name, "webm")
        self.assertEqual(presets.resolve_preset("raw").name, "lossless")
        self.assertEqual(presets.resolve_preset(None, "clip.gif").name, "gif")
        self.assertEqual(presets.resolve_preset(None, "clip.webm").name, "webm")
        self.assertEqual(presets.resolve_preset(None, "archive.mkv").name, "lossless")
        self.assertEqual(presets.resolve_preset(None, "clip.mp4").name, "x")
        with self.assertRaises(ValueError):
            presets.resolve_preset("nonexistent")

    def test_compute_scaled_size(self):
        self.assertEqual(presets.compute_scaled_size(256, 240, 4, "square"), (1024, 960))
        # 256 * 4 * 8 / 7 = 1170.285 -> even 1170
        self.assertEqual(presets.compute_scaled_size(256, 240, 4, "4:3"), (1170, 960))
        # Fits inside vertical 1080x1920 when 4:3 would exceed 1080
        w, h = presets.compute_scaled_size(256, 240, 4, "4:3", canvas=(1080, 1920))
        self.assertLessEqual(w, 1080)
        self.assertLessEqual(h, 1920)
        self.assertEqual(w % 2, 0)
        self.assertEqual(h % 2, 0)

    def test_video_filters_and_commands(self):
        x = presets.resolve_preset("x")
        vf = presets.build_video_filter(256, 240, x, overscan=True)
        self.assertIn("crop=256:224:0:8", vf)
        self.assertIn("scale=1024:896:flags=neighbor", vf)
        self.assertIn("scale=1170:896:flags=lanczos", vf)
        self.assertIn("fps=60", vf)
        self.assertIn("setsar=1", vf)

        gif = presets.resolve_preset("gif")
        cmd_gif = presets.build_ffmpeg_command(
            "ffmpeg", src_w=256, src_h=240, in_fps="60/1", output_path="out.gif", preset=gif
        )
        self.assertIn("-filter_complex", cmd_gif)
        fc = cmd_gif[cmd_gif.index("-filter_complex") + 1]
        self.assertIn("palettegen=stats_mode=diff", fc)
        self.assertIn("paletteuse=dither=none", fc)

        lossless = presets.resolve_preset("lossless")
        vf_ll = presets.build_video_filter(256, 240, lossless)
        self.assertNotIn("fps=", vf_ll)

        mux = presets.build_mux_command("ffmpeg", "v.mp4", "a.wav", "out.mp4", x)
        self.assertIn("-c:v", mux)
        self.assertEqual(mux[mux.index("-c:v") + 1], "copy")
        self.assertIn("+faststart", mux)


class TestMovieUtil(unittest.TestCase):
    def test_pad_roundtrip(self):
        for bit in range(8):
            mask = 1 << bit
            txt = movie_util.format_pad_str(mask)
            self.assertEqual(len(txt), 8)
            self.assertEqual(movie_util.parse_pad_str(txt), mask)
        self.assertEqual(movie_util.parse_pad_str("-"), 0)
        self.assertEqual(movie_util.parse_pad_str("........"), 0)
        self.assertEqual(movie_util.parse_pad_str("R..UT..A"), 0x80 | 0x10 | 0x08 | 0x01)

    def test_inspect_and_trim_rnm(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "run.rnm")
            dst = os.path.join(d, "trimmed.rnm")
            content = "\n".join([
                "rnm 1",
                "region ntsc",
                "power-on.ram fill:00",
                "port0 gamepad",
                "port1 none",
                "f . ........ -",
                "f . ........ -",
                "f . ....T... -",
                "f . R......A -",
                "f r R.....BA -",
            ]) + "\n"
            with open(src, "w", encoding="utf-8") as f:
                f.write(content)

            info = movie_util.inspect_movie(src)
            self.assertEqual(info.fmt, "rnm")
            self.assertEqual(info.region, "ntsc")
            self.assertEqual(info.frame_count, 5)
            self.assertEqual(info.first_start_frame, 2)
            self.assertEqual(info.resets, 1)
            self.assertEqual(info.pads[3], (0x81, 0))

            orig, kept = movie_util.trim_rnm(src, dst, start=0, end=4)
            self.assertEqual((orig, kept), (5, 4))
            info2 = movie_util.inspect_movie(dst)
            self.assertEqual(info2.frame_count, 4)
            self.assertEqual(info2.headers.get("power-on.ram"), "fill:00")

    def test_inspect_fm2_and_bk2(self):
        with tempfile.TemporaryDirectory() as d:
            fm2 = os.path.join(d, "run.fm2")
            with open(fm2, "w", encoding="utf-8") as f:
                f.write("version 3\npalFlag 1\n|0|........|........||\n|0|....T...|........||\n")
            info = movie_util.inspect_movie(fm2)
            self.assertEqual(info.fmt, "fm2")
            self.assertEqual(info.region, "pal")
            # The first line of an .fm2 is FCEUX's power-on frame, which the console doesn't have.
            self.assertEqual(info.frame_count, 1)
            self.assertEqual(info.first_start_frame, 0)

            bk2 = os.path.join(d, "run.bk2")
            with open(bk2, "wb") as f:
                f.write(_make_sample_bk2_bytes(20))
            binfo = movie_util.inspect_movie(bk2)
            self.assertEqual(binfo.fmt, "bk2")
            self.assertEqual(binfo.frame_count, 20)
            self.assertEqual(binfo.first_start_frame, 5)

    @unittest.skipUnless(RATNES and os.path.exists(RATNES), "needs a built ratnes")
    def test_fm2_pads_line_up_with_the_emulator(self):
        """The overlay's pads for an `.fm2` are the ones `ratnes` plays, frame by frame."""
        header = "version 3\nport0 1\nport1 1\nport2 0\n"
        lines = ["|1|........|........||"]
        for k in range(1, 40):
            pad = "".join(ch if (k * 37 >> n) & 1 else "." for n, ch in enumerate(movie_util.PAD_ORDER))
            lines.append(f"|{int(k == 7)}|{pad}|{pad if k % 3 == 0 else '........'}||")
        with tempfile.TemporaryDirectory() as d:
            fm2, rnm = os.path.join(d, "run.fm2"), os.path.join(d, "run.rnm")
            with open(fm2, "w", encoding="utf-8") as f:
                f.write(header + "\n".join(lines) + "\n")
            done = subprocess.run([RATNES, "movie", "convert", fm2, rnm], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            ours, played = movie_util.inspect_movie(fm2), movie_util.inspect_movie(rnm)
            self.assertEqual(ours.pads, played.pads)
            self.assertEqual((ours.resets, ours.power_cycles), (played.resets, played.power_cycles))
            self.assertEqual(ours.first_start_frame, played.first_start_frame)

            with open(fm2, "w", encoding="utf-8") as f:
                f.write(header + "|0|R.......|........||\n")
            with self.assertRaises(movie_util.MovieUtilError):
                movie_util.inspect_movie(fm2)
            refused = subprocess.run([RATNES, "movie", "convert", fm2, rnm], capture_output=True, text=True)
            self.assertNotEqual(refused.returncode, 0)

    def test_parse_position_and_resolve_range(self):
        fps = presets.region_fps("ntsc")
        self.assertEqual(movie_util.parse_position("180", fps), 180)
        self.assertEqual(movie_util.parse_position("180f", fps), 180)
        self.assertEqual(movie_util.parse_position("1s", fps), 60)
        self.assertEqual(movie_util.parse_position("0:02.0", fps), 120)
        self.assertEqual(movie_util.parse_position("0:01:00.0", fps), 3606)

        self.assertEqual(
            movie_util.resolve_frame_range(600, fps, from_start=True, duration="2s", first_start=45),
            (45, 165),
        )
        self.assertEqual(
            movie_util.resolve_frame_range(600, fps, last="3s"),
            (420, 600),
        )
        with self.assertRaises(movie_util.MovieUtilError):
            movie_util.resolve_frame_range(600, fps, start="10", from_start=True)
        with self.assertRaises(movie_util.MovieUtilError):
            movie_util.resolve_frame_range(None, fps, last="5s")


class TestHud(unittest.TestCase):
    def test_watch_and_hud_parsers(self):
        w = hud.parse_watch_spec("X=006D:0086")
        self.assertEqual(w.label, "X")
        self.assertEqual(w.addrs, (0x006D, 0x0086))
        w2 = hud.parse_watch_spec("W=$075F")
        self.assertEqual(w2.addrs, (0x075F,))
        with self.assertRaises(ValueError):
            hud.parse_watch_spec("BAD=0800")
        with self.assertRaises(ValueError):
            hud.parse_watch_spec("NOEQUALS")

        self.assertEqual(hud.parse_hud_items("frame,pad,time,ratnes"), ("frame", "pad1", "time", "ratnes"))
        with self.assertRaises(ValueError):
            hud.parse_hud_items("frame,bogus")

    def test_compose_frame_preserves_nes_viewport_and_lights_buttons(self):
        raw_nes = bytes((i % 251) for i in range(256 * 240 * 3))
        empty = hud.HudConfig()
        self.assertEqual(hud.compose_frame(raw_nes, 256, 240, empty), raw_nes)

        cfg = hud.HudConfig(
            title="WORLD 1-1 · 358F",
            items=("frame", "time", "pad1", "ratnes"),
            watches=(hud.parse_watch_spec("X=006D:0086"),),
        )
        self.assertEqual(cfg.output_size(256, 240), (256, 280))

        idle = hud.compose_frame(
            raw_nes, 256, 240, cfg, frame_num=123, time_str="00:02.046",
            pad0=0, watch_values={"X": "01A4"},
        )
        pressed = hud.compose_frame(
            raw_nes, 256, 240, cfg, frame_num=123, time_str="00:02.046",
            pad0=hud.BTN_A | hud.BTN_RIGHT, watch_values={"X": "01A4"},
        )
        self.assertEqual(len(idle), 256 * 280 * 3)
        # Original 256x240 viewport sits verbatim at rows [14..254)
        stride = 256 * 3
        self.assertEqual(idle[14 * stride:254 * stride], raw_nes)
        self.assertEqual(pressed[14 * stride:254 * stride], raw_nes)
        # Active controller input changes pixels in the bottom bar
        self.assertNotEqual(idle[254 * stride:], pressed[254 * stride:])


@unittest.skipUnless(FFMPEG_BIN and FFPROBE_BIN, "ffmpeg/ffprobe not installed")
class TestEndToEndMockFfmpeg(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="ratnes-video-test-")
        cls.tmp_dir = cls._tmp.name
        cls.mock_pipe = os.path.join(cls.tmp_dir, "mock_ratnes.py")
        with open(cls.mock_pipe, "w", encoding="utf-8") as f:
            f.write(MOCK_PIPE_SCRIPT)
        cls.rom_path = os.path.join(cls.tmp_dir, "dummy.nes")
        with open(cls.rom_path, "wb") as f:
            f.write(b"NES\x1a" + b"\x00" * 16)
        cls.movie_path = os.path.join(cls.tmp_dir, "demo.rnm")
        lines = ["rnm 1", "region ntsc", "port0 gamepad", "port1 none"]
        for i in range(60):
            if i == 10:
                lines.append("f . ....T... -")
            elif i > 10 and (i % 8) < 4:
                lines.append("f . R......A -")
            elif i > 10:
                lines.append("f . R....... -")
            else:
                lines.append("f . ........ -")
        with open(cls.movie_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        cls.ratnes_cmd = [sys.executable, cls.mock_pipe]

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_export_mp4_with_audio_hud_and_from_start(self):
        out = os.path.join(self.tmp_dir, "social.mp4")
        cfg = hud.HudConfig(
            title="SMB 1-1 · TEST",
            items=("frame", "time", "pad1", "ratnes"),
            watches=(hud.parse_watch_spec("X=006D:0086"),),
        )
        res = exporter.export_clip(
            rom=self.rom_path,
            output_path=out,
            ratnes_cmd=self.ratnes_cmd,
            movie=self.movie_path,
            preset_name="x",
            from_start=True,
            duration="30f",
            hud=cfg,
        )
        self.assertEqual(res.frames, 30)
        self.assertTrue(res.has_audio)
        self.assertGreater(res.size_bytes, 1000)

        meta = _ffprobe_json(out)
        streams = {s["codec_type"]: s for s in meta["streams"]}
        self.assertIn("video", streams)
        self.assertIn("audio", streams)
        self.assertEqual(streams["video"]["codec_name"], "h264")
        self.assertEqual(streams["video"]["pix_fmt"], "yuv420p")
        # 256x280 at 4x 4:3 -> 1170x1120
        self.assertEqual(streams["video"]["width"], 1170)
        self.assertEqual(streams["video"]["height"], 1120)
        self.assertEqual(streams["audio"]["codec_name"], "aac")

    def test_export_gif_overscan_and_last(self):
        out = os.path.join(self.tmp_dir, "clip.gif")
        res = exporter.export_clip(
            rom=self.rom_path,
            output_path=out,
            ratnes_cmd=self.ratnes_cmd,
            movie=self.movie_path,
            preset_name="gif",
            overscan=True,
            last="20f",
        )
        self.assertEqual(res.frames, 20)
        self.assertFalse(res.has_audio)
        with open(out, "rb") as f:
            self.assertTrue(f.read(6) in (b"GIF89a", b"GIF87a"))
        meta = _ffprobe_json(out)
        v = meta["streams"][0]
        # 256x224 at 2x square -> 512x448
        self.assertEqual((v["width"], v["height"]), (512, 448))

    def test_export_vertical_shorts(self):
        out = os.path.join(self.tmp_dir, "short.mp4")
        cfg = hud.HudConfig(title="SHORT CLIP", items=("pad1", "time"))
        res = exporter.export_clip(
            rom=self.rom_path,
            output_path=out,
            ratnes_cmd=self.ratnes_cmd,
            movie=self.movie_path,
            preset_name="vertical",
            start="10f",
            duration="15f",
            hud=cfg,
        )
        self.assertEqual(res.frames, 15)
        meta = _ffprobe_json(out)
        streams = {s["codec_type"]: s for s in meta["streams"]}
        self.assertEqual((streams["video"]["width"], streams["video"]["height"]), (1080, 1920))
        self.assertEqual(streams["audio"]["codec_name"], "aac")

    def test_export_webm_and_lossless_mkv(self):
        webm_out = os.path.join(self.tmp_dir, "clip.webm")
        res_w = exporter.export_clip(
            rom=self.rom_path,
            output_path=webm_out,
            ratnes_cmd=self.ratnes_cmd,
            duration="10f",
            preset_name="webm",
        )
        self.assertEqual(res_w.frames, 10)
        meta_w = _ffprobe_json(webm_out)
        streams_w = {s["codec_type"]: s for s in meta_w["streams"]}
        self.assertEqual(streams_w["video"]["codec_name"], "vp9")
        self.assertEqual(streams_w["audio"]["codec_name"], "opus")

        mkv_out = os.path.join(self.tmp_dir, "archive.mkv")
        res_m = exporter.export_clip(
            rom=self.rom_path,
            output_path=mkv_out,
            ratnes_cmd=self.ratnes_cmd,
            duration="10f",
            preset_name="lossless",
        )
        self.assertEqual(res_m.frames, 10)
        meta_m = _ffprobe_json(mkv_out)
        streams_m = {s["codec_type"]: s for s in meta_m["streams"]}
        self.assertEqual((streams_m["video"]["width"], streams_m["video"]["height"]), (256, 240))
        self.assertEqual(streams_m["audio"]["codec_name"], "pcm_s16le")

        # Re-encode 1x lossless archive -> crisp social MP4 and GIF
        mp4_from_mkv = os.path.join(self.tmp_dir, "from_archive.mp4")
        exporter.encode_video(input_path=mkv_out, output_path=mp4_from_mkv, preset_name="discord")
        meta_d = _ffprobe_json(mp4_from_mkv)
        sd = {s["codec_type"]: s for s in meta_d["streams"]}
        # 1x 256x240 auto-scales with discord preset (3x 4:3 -> 878x720)
        self.assertEqual((sd["video"]["width"], sd["video"]["height"]), (878, 720))

        # Re-encode already-upscaled MP4 -> GIF without blowing up dimensions
        gif_from_mp4 = os.path.join(self.tmp_dir, "from_mp4.gif")
        exporter.encode_video(input_path=mp4_from_mkv, output_path=gif_from_mp4, preset_name="gif")
        meta_g = _ffprobe_json(gif_from_mp4)
        vg = meta_g["streams"][0]
        self.assertEqual((vg["width"], vg["height"]), (878, 720))

    def test_export_bk2_transparent_conversion(self):
        bk2_path = os.path.join(self.tmp_dir, "run.bk2")
        with open(bk2_path, "wb") as f:
            f.write(_make_sample_bk2_bytes(25))
        out = os.path.join(self.tmp_dir, "from_bk2.mp4")
        res = exporter.export_clip(
            rom=self.rom_path,
            output_path=out,
            ratnes_cmd=self.ratnes_cmd,
            movie=bk2_path,
            from_start=True,
            no_audio=True,
        )
        self.assertEqual(res.frames, 20)  # 25 total - 5 before Start
        self.assertFalse(res.has_audio)

    def test_cli_subcommands(self):
        p_pre = subprocess.run(
            [sys.executable, VIDEO_PKG, "presets"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True,
        )
        self.assertIn("vertical", p_pre.stdout)
        self.assertIn("lossless", p_pre.stdout)

        p_info = subprocess.run(
            [sys.executable, VIDEO_PKG, "info", self.movie_path],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True,
        )
        self.assertIn("Frames:      60", p_info.stdout)
        self.assertIn("First Start: 10", p_info.stdout)

        trimmed = os.path.join(self.tmp_dir, "cli_trim.rnm")
        subprocess.run(
            [sys.executable, VIDEO_PKG, "trim", self.movie_path, "-o", trimmed, "--end", "20f"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True,
        )
        self.assertEqual(movie_util.inspect_movie(trimmed).frame_count, 20)

        out = os.path.join(self.tmp_dir, "cli_out.mp4")
        cmd_str = f"{sys.executable} {self.mock_pipe}"
        p_exp = subprocess.run(
            [
                sys.executable, VIDEO_PKG, "export", self.rom_path,
                "-m", self.movie_path, "-o", out,
                "--ratnes-cmd", cmd_str,
                "--preset", "discord", "--duration", "12f",
                "--hud", "frame,pad1,ratnes", "-q",
            ],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True,
        )
        self.assertIn("12 frames", p_exp.stdout)
        self.assertTrue(os.path.isfile(out))

    def test_record_and_export_flow(self):
        fake_play = os.path.join(self.tmp_dir, "fake_play.py")
        argv_log = os.path.join(self.tmp_dir, "play_argv.json")
        with open(fake_play, "w", encoding="utf-8") as f:
            f.write(
                "import json, sys\n"
                f"with open({argv_log!r}, 'w') as lf: json.dump(sys.argv[1:], lf)\n"
                "out = None\n"
                "for flag in ('--record', '--movie-out'):\n"
                "    if flag in sys.argv:\n"
                "        out = sys.argv[sys.argv.index(flag) + 1]\n"
                "lines = ['rnm 1', 'region ntsc', 'port0 gamepad', 'port1 none']\n"
                "for i in range(24):\n"
                "    lines.append('f . R......A -' if i >= 4 else 'f . ....T... -')\n"
                "with open(out, 'w', encoding='utf-8') as mf:\n"
                "    mf.write('\\n'.join(lines) + '\\n')\n"
            )

        out_clip = os.path.join(self.tmp_dir, "recorded.mp4")
        saved_rnm = os.path.join(self.tmp_dir, "kept.rnm")
        orig_play = exporter.PLAY_SCRIPT
        exporter.PLAY_SCRIPT = fake_play
        try:
            res, movie_kept = exporter.record_and_export(
                rom=self.rom_path,
                output_path=out_clip,
                ratnes_cmd=self.ratnes_cmd,
                save_movie=saved_rnm,
                port=8765,
                preset_name="discord",
                last="12f",
                hud=hud.HudConfig(title="REPLAY", items=("frame", "pad1")),
            )
        finally:
            exporter.PLAY_SCRIPT = orig_play

        self.assertEqual(res.frames, 12)
        self.assertEqual(movie_kept, os.path.abspath(saved_rnm))
        self.assertTrue(os.path.isfile(saved_rnm))
        self.assertTrue(os.path.isfile(out_clip))
        with open(argv_log, "r", encoding="utf-8") as f:
            play_argv = json.load(f)
        self.assertIn("--record", play_argv)
        self.assertIn("8765", play_argv)
        meta = _ffprobe_json(out_clip)
        streams = {s["codec_type"]: s for s in meta["streams"]}
        self.assertEqual(streams["video"]["codec_name"], "h264")
        self.assertEqual(streams["audio"]["codec_name"], "aac")

    def test_clip_sh_wrapper_and_default_output_names(self):
        from tools.video import cli

        self.assertEqual(cli._default_export_output("smb.nes", "world1.rnm", None), "world1.mp4")
        self.assertEqual(cli._default_export_output("smb.nes", "world1.rnm", "gif"), "world1.gif")
        self.assertEqual(cli._default_export_output("smb.nes", None, "webm"), "smb.webm")
        self.assertEqual(cli._default_encode_output("raw.mkv", "discord"), "raw_discord.mp4")
        self.assertEqual(cli._default_trim_output("run.rnm"), "run_trimmed.rnm")

        clip_sh = os.path.join(ROOT, "tools", "clip.sh")
        p = subprocess.run(
            [clip_sh, "presets"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True,
        )
        self.assertIn("vertical", p.stdout)

        with self.assertRaises(pipe_client.PipeClientError) as ctx:
            pipe_client.PipeSession(["definitely-not-a-ratnes-binary-xyz"], self.rom_path)
        self.assertIn("--ratnes-cmd", str(ctx.exception))


@unittest.skipUnless(
    RATNES and os.path.exists(RATNES) and FFMPEG_BIN and FFPROBE_BIN and ines is not None,
    "requires built ratnes binary and ffmpeg/ffprobe",
)
class TestRealRatnesExport(unittest.TestCase):
    def test_export_synthetic_rom_with_real_ratnes(self):
        size = 16384
        prg = bytearray(b"\xEA" * size)
        # SEI; CLD; JMP $8002
        prg[0:5] = bytes((0x78, 0xD8, 0x4C, 0x02, 0x80))
        prg[size - 4] = 0x00
        prg[size - 3] = 0x80
        rom_bytes = ines(prg)

        with tempfile.TemporaryDirectory(prefix="ratnes-real-vid-") as d:
            rom_path = os.path.join(d, "spin.nes")
            out_path = os.path.join(d, "spin.mp4")
            with open(rom_path, "wb") as f:
                f.write(rom_bytes)
            res = exporter.export_clip(
                rom=rom_path,
                output_path=out_path,
                ratnes_cmd=[RATNES],
                duration="10f",
                preset_name="discord",
                hud=hud.HudConfig(title="REAL RATNES", items=("frame", "time")),
            )
            self.assertEqual(res.frames, 10)
            self.assertTrue(res.has_audio)
            meta = _ffprobe_json(out_path)
            streams = {s["codec_type"]: s for s in meta["streams"]}
            self.assertEqual(streams["video"]["codec_name"], "h264")
            self.assertEqual(streams["audio"]["codec_name"], "aac")


if __name__ == "__main__":
    unittest.main()
