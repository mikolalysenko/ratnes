"""Stdlib `ratnes pipe` client supporting all console options, RAM peeking, and exact time."""
from __future__ import annotations

import dataclasses
import os
import shlex
import struct
import subprocess
from typing import Dict, List, Optional, Sequence, Tuple

from . import pixels

FRAME_WIDTH = 256
FRAME_HEIGHT = 240
PIXEL_COUNT = FRAME_WIDTH * FRAME_HEIGHT
VIDEO_BYTES = PIXEL_COUNT * 2
_FRAME_STRUCT = struct.Struct(f"<{PIXEL_COUNT}H")


class PipeClientError(RuntimeError):
    pass


@dataclasses.dataclass(frozen=True)
class ConsoleOptions:
    region: Optional[str] = None
    ppu: Optional[str] = None
    ppu_warmup: Optional[str] = None
    power_on_palette: Optional[str] = None
    power_on_get_first: Optional[str] = None
    power_on_dot_offset: Optional[str] = None
    oam_addr_copies: Optional[str] = None
    reset_wiring: Optional[str] = None
    fds_bios: Optional[str] = None
    save_ram: Optional[str] = None
    force: bool = False

    def to_pipe_args(self) -> List[str]:
        args: List[str] = []
        pairs = (
            ("--region", self.region),
            ("--ppu", self.ppu),
            ("--ppu-warmup", self.ppu_warmup),
            ("--power-on-palette", self.power_on_palette),
            ("--power-on-get-first", self.power_on_get_first),
            ("--power-on-dot-offset", self.power_on_dot_offset),
            ("--oam-addr-copies", self.oam_addr_copies),
            ("--reset-wiring", self.reset_wiring),
            ("--fds-bios", self.fds_bios),
            ("--save-ram", self.save_ram),
        )
        for flag, val in pairs:
            if val is not None:
                args.extend([flag, str(val)])
        if self.force:
            args.append("--force")
        return args


@dataclasses.dataclass(frozen=True)
class TimeInfo:
    frames: int
    cycles: int
    master: int
    hms_ms: str
    seconds: int
    rem_num: int
    rem_den: int


def default_ratnes_cmd(repo_root: Optional[str] = None) -> List[str]:
    """Find default `ratnes` invocation (checking $RATNES, build/ratnes-dev, or PATH)."""
    env = os.environ.get("RATNES")
    if env:
        return [env]
    if repo_root:
        for rel in ("build/ratnes-dev", "build/ratnes-fast", "build/ratnes"):
            cand = os.path.join(repo_root, rel)
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                return [cand]
    return ["ratnes"]


def parse_ratnes_cmd(ratnes_bin: Optional[str], ratnes_cmd: Optional[str], repo_root: Optional[str] = None) -> List[str]:
    if ratnes_cmd:
        parts = shlex.split(ratnes_cmd)
        if not parts:
            raise ValueError("--ratnes-cmd cannot be empty")
        return parts
    if ratnes_bin:
        return [ratnes_bin]
    return default_ratnes_cmd(repo_root)


def build_rgb_lut_from_palette(palette_bytes: bytes) -> List[bytes]:
    """Convert 1536-byte `ratnes pipe` `palette` reply into 512 3-byte RGB entries."""
    if len(palette_bytes) != 512 * 3:
        raise PipeClientError(f"expected 1536 palette bytes, got {len(palette_bytes)}")
    return [palette_bytes[i * 3:(i + 1) * 3] for i in range(512)]


def pixels_to_rgb24(video_u16_le: bytes, lut: Sequence[bytes]) -> bytes:
    """Convert 122,880-byte u16 LE 9-bit PPU frame into 184,320-byte packed RGB24."""
    if len(video_u16_le) != VIDEO_BYTES:
        raise PipeClientError(f"expected {VIDEO_BYTES} video bytes, got {len(video_u16_le)}")
    if len(lut) == 512 and isinstance(video_u16_le, bytes):
        return pixels.rgb24(video_u16_le, b"".join(lut))
    indices = _FRAME_STRUCT.unpack(video_u16_le)
    try:
        return b"".join(map(lut.__getitem__, indices))
    except IndexError:
        return b"".join(lut[p & 0x01FF] for p in indices)


class PipeSession:
    """Synchronous client around `ratnes pipe` for deterministic frame/audio extraction."""

    def __init__(
        self,
        ratnes_cmd: Sequence[str],
        rom: str,
        *,
        movie: Optional[str] = None,
        console: Optional[ConsoleOptions] = None,
    ):
        cmd = list(ratnes_cmd) + ["pipe", rom]
        if movie:
            cmd.extend(["--movie", movie])
        if console is not None:
            cmd.extend(console.to_pipe_args())

        self.cmd = cmd
        try:
            self.proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            raise PipeClientError(
                f"ratnes executable not found: {cmd[0]!r}. Build it (`make dev` on Linux), "
                "set RATNES=/path/to/ratnes, pass --ratnes PATH, or pass "
                "--ratnes-cmd 'docker exec -i ... /path/to/ratnes'."
            ) from exc
        self.frame = 0
        self.cycles = 0
        self.movie_cursor = 0
        self.movie_total = 0

        try:
            greeting = self._readline()
            parts = greeting.split(" ")
            if len(parts) != 7 or parts[0] != "ok" or parts[1] != "ratnes-pipe" or parts[2] != "1":
                raise PipeClientError(f"unexpected pipe greeting: {greeting!r}")
            self.region = parts[3]
            self.width = int(parts[4])
            self.height = int(parts[5])
            self.sample_rate = int(parts[6])
            self.palette_bytes = self._fetch_palette()
            self.lut = build_rgb_lut_from_palette(self.palette_bytes)
            self._refresh_movie()
        except Exception as exc:
            stderr = self._read_stderr()
            self.close()
            if stderr:
                raise PipeClientError(f"{exc} ({stderr})") from exc
            raise

    def _read_stderr(self) -> str:
        try:
            if self.proc.stderr is not None:
                return self.proc.stderr.read().decode("utf-8", errors="replace").strip()
        except Exception:
            pass
        return ""

    def _readline(self) -> str:
        assert self.proc.stdout is not None
        raw = self.proc.stdout.readline()
        if not raw:
            raise PipeClientError("ratnes pipe closed stdout unexpectedly")
        return raw.decode("utf-8").rstrip("\r\n")

    def _read_exact(self, n: int) -> bytes:
        assert self.proc.stdout is not None
        # A blocking buffered pipe normally returns all n bytes. Avoid
        # copying a full picture twice, while still supporting short reads.
        first = self.proc.stdout.read(n)
        if len(first) == n:
            return first
        buf = bytearray(first)
        while len(buf) < n:
            chunk = self.proc.stdout.read(n - len(buf))
            if not chunk:
                raise PipeClientError("ratnes pipe truncated binary reply")
            buf.extend(chunk)
        return bytes(buf)

    def _send(self, line: str) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write((line + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def _read_trailer(self) -> None:
        trailer = self._read_exact(4)
        if trailer != b"end\n":
            raise PipeClientError(f"bad binary trailer: {trailer!r}")

    def _fetch_palette(self) -> bytes:
        self._send("palette")
        line = self._readline()
        parts = line.split(" ")
        if len(parts) != 2 or parts[0] != "data":
            raise PipeClientError(f"palette failed: {line!r}")
        data = self._read_exact(int(parts[1]))
        self._read_trailer()
        return data

    def _refresh_movie(self) -> None:
        self._send("movie")
        line = self._readline()
        parts = line.split(" ")
        if len(parts) == 4 and parts[0] == "ok" and parts[1] == "movie":
            self.movie_cursor = int(parts[2])
            self.movie_total = int(parts[3])

    def step(self, pad0: int = 0, pad1: int = 0) -> Tuple[bytes, bytes]:
        self._send(f"step {pad0 & 0xFF:02x} {pad1 & 0xFF:02x}")
        return self._read_frame_reply()

    def step_movie(self) -> Optional[Tuple[bytes, bytes]]:
        self._send("step_movie")
        line = self._readline()
        if line == "err end of movie":
            return None
        if line.startswith("err "):
            raise PipeClientError(line[4:])
        self.movie_cursor += 1
        return self._finish_frame_reply(line)

    def skip_movie(self, count: int) -> int:
        """Plays up to `count` movie frames without their pictures and sound; returns how many there were."""
        self._send(f"skip_movie {count}")
        line = self._readline()
        if line == "err unknown command":
            # A `ratnes` from before this command.
            done = 0
            while done < count and self.step_movie() is not None:
                done += 1
            return done
        if line == "err end of movie":
            return 0
        parts = line.split(" ")
        if len(parts) != 6 or parts[:2] != ["ok", "skipped"]:
            raise PipeClientError(f"skip_movie failed: {line!r}")
        self.movie_cursor = int(parts[3])
        self.frame = int(parts[4])
        self.cycles = int(parts[5])
        return int(parts[2])

    def step_n(self, count: int, pad0: int = 0, pad1: int = 0) -> None:
        if count <= 0:
            return
        self._send(f"step_n {count} {pad0 & 0xFF:02x} {pad1 & 0xFF:02x}")
        line = self._readline()
        parts = line.split(" ")
        if len(parts) != 5 or parts[0] != "ok" or parts[1] != "stepped":
            raise PipeClientError(f"step_n failed: {line!r}")
        self.frame = int(parts[3])
        self.cycles = int(parts[4])

    def _read_frame_reply(self) -> Tuple[bytes, bytes]:
        line = self._readline()
        if line.startswith("err "):
            raise PipeClientError(line[4:])
        return self._finish_frame_reply(line)

    def _finish_frame_reply(self, line: str) -> Tuple[bytes, bytes]:
        parts = line.split(" ")
        if len(parts) != 5 or parts[0] != "frame":
            raise PipeClientError(f"unexpected frame reply: {line!r}")
        self.frame = int(parts[1])
        self.cycles = int(parts[2])
        video_len = int(parts[3])
        audio_len = int(parts[4])
        video = self._read_exact(video_len)
        audio = self._read_exact(audio_len) if audio_len else b""
        self._read_trailer()
        return video, audio

    def peek(self, addr: int, count: int = 1) -> bytes:
        self._send(f"peek {addr:04x} {count}")
        line = self._readline()
        parts = line.split(" ")
        if len(parts) != 4 or parts[0] != "ok" or parts[1] != "peek":
            raise PipeClientError(f"peek failed: {line!r}")
        return bytes.fromhex(parts[3])

    def time(self) -> TimeInfo:
        self._send("time")
        line = self._readline()
        parts = line.split(" ")
        if len(parts) != 9 or parts[0] != "ok" or parts[1] != "time":
            raise PipeClientError(f"time failed: {line!r}")
        return TimeInfo(
            frames=int(parts[2]),
            cycles=int(parts[3]),
            master=int(parts[4]),
            hms_ms=parts[5],
            seconds=int(parts[6]),
            rem_num=int(parts[7]),
            rem_den=int(parts[8]),
        )

    def close(self) -> None:
        if self.proc.poll() is None:
            try:
                self._send("quit")
                self.proc.stdout.readline()
            except Exception:
                pass
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            if stream is not None and not stream.closed:
                stream.close()

    def __enter__(self) -> "PipeSession":
        return self

    def __exit__(self, _et, _ev, _tb) -> None:
        self.close()
