"""Pure standard-library client, 2C02 palette converter, and WAV writer for `ratnes serve`.

See docs/serve.md for the framed binary protocol specification.
Palette conversion lives here, outside the verified machine semantics.
"""
from __future__ import annotations

import dataclasses
import struct
import subprocess
import wave
from typing import Dict, List, Optional, Tuple

MAGIC = b"RNSV"
PROTOCOL_VERSION = 1
HEADER_STRUCT = struct.Struct("<4sBBHII")
HEADER_LEN = HEADER_STRUCT.size  # 16

FRAME_WIDTH = 256
FRAME_HEIGHT = 240
PIXEL_COUNT = FRAME_WIDTH * FRAME_HEIGHT
VIDEO_BYTES = PIXEL_COUNT * 2
SAMPLE_RATE = 48_000
SLOT_COUNT = 4

MSG_STEP = 0x01
MSG_SAVE = 0x02
MSG_LOAD = 0x03
MSG_QUIT = 0x04

MSG_HELLO = 0x80
MSG_FRAME = 0x81
MSG_ACK = 0x82
MSG_ERROR = 0xFF

ERR_BAD_HEADER = 1
ERR_UNKNOWN_TYPE = 2
ERR_BAD_PAYLOAD = 3
ERR_EMPTY_SLOT = 4
ERR_SAVESTATE = 5
ERR_POWER_CYCLE = 6
ERR_MOVIE_WRITE = 7

# Standard NES controller bit order (matches crates/movie and ratnes serve).
BTN_A = 0x01
BTN_B = 0x02
BTN_SELECT = 0x04
BTN_START = 0x08
BTN_UP = 0x10
BTN_DOWN = 0x20
BTN_LEFT = 0x40
BTN_RIGHT = 0x80

REGION_NAMES: Dict[int, str] = {0: "ntsc", 1: "pal", 2: "dendy"}

# 64-entry 2C02 RGB palette (`2C02G_wiki.pal`).
# Source: https://www.nesdev.org/wiki/PPU_palettes
PALETTE_2C02: Tuple[int, ...] = (
    0x626262, 0x001FB2, 0x2404C8, 0x5200B2, 0x730076, 0x800024, 0x730B00, 0x522800,
    0x244400, 0x005700, 0x005C00, 0x005324, 0x003C76, 0x000000, 0x000000, 0x000000,
    0xABABAB, 0x0D57FF, 0x4B30FF, 0x8A13FF, 0xBC08D6, 0xD2126A, 0xC72E00, 0x9D5400,
    0x687A00, 0x1A9600, 0x00A200, 0x009E35, 0x007CBD, 0x000000, 0x000000, 0x000000,
    0xFFFFFF, 0x55BFFF, 0x948BFF, 0xD365FF, 0xFF4FFF, 0xFF53C6, 0xFF735A, 0xFCA02A,
    0xC6CC00, 0x5EF800, 0x2DEB46, 0x00E4A4, 0x00CCFF, 0x787878, 0x000000, 0x000000,
    0xFFFFFF, 0xBEE8FF, 0xD4D4FF, 0xE8C8FF, 0xFBC4FF, 0xFCC4E9, 0xFCD4C4, 0xFCE4B2,
    0xEFECA8, 0xC4F8B8, 0xB4F8C8, 0xA2F8E2, 0xA2F8FC, 0xC4C4C4, 0x000000, 0x000000,
)

# Emphasis attenuation factor (thousandths), matching src/png.rt.
# Source: https://www.nesdev.org/wiki/NTSC_video#Color_tint_bits
EMPH_NUM = 746
EMPH_DEN = 1000


class ServeError(RuntimeError):
    """Protocol or server-reported error from `ratnes serve`."""

    def __init__(self, message: str, code: Optional[int] = None, seq: Optional[int] = None):
        super().__init__(message)
        self.code = code
        self.seq = seq


@dataclasses.dataclass
class HelloInfo:
    region: str
    width: int
    height: int
    sample_rate: int


@dataclasses.dataclass
class FrameData:
    seq: int
    frame_index: int
    total_cycles: int
    video: bytes
    audio: bytes


@dataclasses.dataclass
class AckData:
    seq: int
    op: int
    slot: int
    state_len: int


def pixel_to_rgb(pixel: int, region: str = "ntsc") -> Tuple[int, int, int]:
    """Convert one 9-bit PPU pixel (bits 0-5 palette index, bits 6-8 emphasis) to `(r, g, b)`."""
    index = pixel & 0x3F
    rgb = PALETTE_2C02[index]
    r = (rgb >> 16) & 0xFF
    g = (rgb >> 8) & 0xFF
    b = rgb & 0xFF

    emph = (pixel >> 6) & 0x07
    if emph != 0 and (index & 0x0F) < 0x0E:
        # On NTSC (2C02), bit 0 = Red, bit 1 = Green, bit 2 = Blue.
        # On PAL (2C07) and Dendy, bits 0 and 1 are swapped.
        if region == "ntsc":
            r_bit, g_bit = 0x01, 0x02
        else:
            r_bit, g_bit = 0x02, 0x01
        b_bit = 0x04
        if emph & (g_bit | b_bit):
            r = (r * EMPH_NUM) // EMPH_DEN
        if emph & (r_bit | b_bit):
            g = (g * EMPH_NUM) // EMPH_DEN
        if emph & (r_bit | g_bit):
            b = (b * EMPH_NUM) // EMPH_DEN
    return (r, g, b)


def build_rgb_lut(region: str = "ntsc") -> List[bytes]:
    """Precompute 512 3-byte RGB entries for all 9-bit PPU pixel values."""
    return [bytes(pixel_to_rgb(p, region)) for p in range(512)]


def frame_to_rgb(video: bytes, lut: List[bytes]) -> bytes:
    """Convert 122,880-byte `u16` LE PPU video buffer to 184,320-byte packed RGB24."""
    if len(video) != VIDEO_BYTES:
        raise ServeError(f"expected {VIDEO_BYTES} video bytes, got {len(video)}")
    out = bytearray(PIXEL_COUNT * 3)
    pos = 0
    for i in range(0, VIDEO_BYTES, 2):
        pixel = (video[i] | (video[i + 1] << 8)) & 0x01FF
        entry = lut[pixel]
        out[pos] = entry[0]
        out[pos + 1] = entry[1]
        out[pos + 2] = entry[2]
        pos += 3
    return bytes(out)


def frame_to_ppm(
    video: bytes,
    lut: List[bytes],
    width: int = FRAME_WIDTH,
    height: int = FRAME_HEIGHT,
) -> bytes:
    """Encode a `ratnes serve` video buffer as binary PPM (`P6`) for tkinter PhotoImage."""
    header = f"P6\n{width} {height}\n255\n".encode("ascii")
    return header + frame_to_rgb(video, lut)


def encode_message(msg_type: int, payload: bytes = b"", seq: int = 0, flags: int = 0) -> bytes:
    """Encode one `RNSV` protocol message."""
    return HEADER_STRUCT.pack(MAGIC, PROTOCOL_VERSION, msg_type, flags, seq, len(payload)) + payload


def decode_header(data: bytes) -> Tuple[bytes, int, int, int, int, int]:
    """Unpack a 16-byte `RNSV` header."""
    if len(data) != HEADER_LEN:
        raise ServeError(f"expected {HEADER_LEN}-byte header, got {len(data)}")
    return HEADER_STRUCT.unpack(data)


def read_exact(stream, count: int) -> bytes:
    """Read exactly `count` bytes from a binary stream, raising ServeError on EOF."""
    buf = bytearray()
    while len(buf) < count:
        chunk = stream.read(count - len(buf))
        if not chunk:
            raise ServeError("unexpected EOF from ratnes serve")
        buf.extend(chunk)
    return bytes(buf)


def read_message(stream, resync: bool = False) -> Tuple[int, int, int, bytes]:
    """Read one framed message `(msg_type, flags, seq, payload)` from `stream`.

    When `resync=True`, scans forward past noise bytes until `RNSV` is found.
    """
    head4 = read_exact(stream, 4)
    if head4 != MAGIC:
        if not resync:
            raise ServeError(f"bad frame magic: {head4!r}")
        window = bytearray(head4)
        while bytes(window) != MAGIC:
            nxt = stream.read(1)
            if not nxt:
                raise ServeError("EOF while resynchronising to RNSV magic")
            window[0] = window[1]
            window[1] = window[2]
            window[2] = window[3]
            window[3] = nxt[0]
        head4 = bytes(window)
    rest = read_exact(stream, HEADER_LEN - 4)
    magic, version, msg_type, flags, seq, payload_len = decode_header(head4 + rest)
    if magic != MAGIC or version != PROTOCOL_VERSION:
        raise ServeError(f"unsupported frame header: magic={magic!r} version={version}")
    payload = read_exact(stream, payload_len) if payload_len > 0 else b""
    return msg_type, flags, seq, payload


def parse_hello(payload: bytes) -> HelloInfo:
    if len(payload) != 16:
        raise ServeError(f"invalid HELLO length: {len(payload)}")
    reg_code, _r1, _r2, _r3, width, height, sample_rate = struct.unpack("<BBBBIII", payload)
    region = REGION_NAMES.get(reg_code)
    if region is None:
        raise ServeError(f"unknown region code {reg_code}")
    return HelloInfo(region=region, width=width, height=height, sample_rate=sample_rate)


def parse_frame_payload(seq: int, payload: bytes) -> FrameData:
    if len(payload) < 24:
        raise ServeError(f"truncated FRAME payload: {len(payload)}")
    frame_index, total_cycles, video_len, audio_len = struct.unpack_from("<QQII", payload, 0)
    if len(payload) != 24 + video_len + audio_len:
        raise ServeError("FRAME payload length mismatch")
    video = payload[24:24 + video_len]
    audio = payload[24 + video_len:]
    return FrameData(
        seq=seq,
        frame_index=frame_index,
        total_cycles=total_cycles,
        video=video,
        audio=audio,
    )


def parse_ack_payload(seq: int, payload: bytes) -> AckData:
    if len(payload) != 8:
        raise ServeError(f"invalid ACK length: {len(payload)}")
    op, slot, _res, state_len = struct.unpack("<BBHI", payload)
    return AckData(seq=seq, op=op, slot=slot, state_len=state_len)


class WavSink:
    """Writes raw mono 16-bit LE PCM samples to a `.wav` file using stdlib `wave`."""

    def __init__(self, path: str, sample_rate: int = SAMPLE_RATE):
        self._wf = wave.open(path, "wb")
        self._wf.setnchannels(1)
        self._wf.setsampwidth(2)
        self._wf.setframerate(sample_rate)

    def write(self, pcm_bytes: bytes) -> None:
        if pcm_bytes:
            self._wf.writeframesraw(pcm_bytes)

    def close(self) -> None:
        self._wf.close()

    def __enter__(self) -> "WavSink":
        return self

    def __exit__(self, _exc_type, _exc, _tb) -> None:
        self.close()


class ServeClient:
    """Client for a `ratnes serve` subprocess."""

    def __init__(
        self,
        ratnes_bin: str,
        rom: str,
        *,
        region: Optional[str] = None,
        movie_out: Optional[str] = None,
    ):
        cmd = [ratnes_bin, "serve", rom]
        if region:
            cmd.extend(["--region", region])
        if movie_out:
            cmd.extend(["--movie-out", movie_out])
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self._seq = 0
        try:
            msg_type, flags, seq, payload = read_message(self.proc.stdout)
            if msg_type != MSG_HELLO:
                raise ServeError(f"expected HELLO (0x80), got 0x{msg_type:02x}", code=flags, seq=seq)
            self.hello = parse_hello(payload)
        except Exception:
            stderr = self.read_stderr()
            self.close()
            raise ServeError(f"failed to start ratnes serve ({stderr})")

    def read_stderr(self) -> str:
        try:
            if self.proc.stderr is not None:
                return self.proc.stderr.read().decode("utf-8", errors="replace").strip()
        except Exception:
            pass
        return ""

    def _next_seq(self) -> int:
        self._seq = (self._seq + 1) & 0xFFFFFFFF
        return self._seq

    def send_raw(self, data: bytes) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def request(self, msg_type: int, payload: bytes = b"", resync: bool = False) -> Tuple[int, int, bytes]:
        seq = self._next_seq()
        self.send_raw(encode_message(msg_type, payload, seq=seq))
        r_type, r_flags, r_seq, r_payload = read_message(self.proc.stdout, resync=resync)
        if r_type == MSG_ERROR:
            text = r_payload.decode("utf-8", errors="replace")
            raise ServeError(text, code=r_flags, seq=r_seq)
        return r_type, r_seq, r_payload

    def step(self, pad0: int = 0, pad1: int = 0, reset: bool = False, power: bool = False) -> FrameData:
        cmd = (1 if reset else 0) | (2 if power else 0)
        payload = struct.pack("<BBBB", pad0 & 0xFF, pad1 & 0xFF, cmd, 0)
        r_type, r_seq, r_payload = self.request(MSG_STEP, payload)
        if r_type != MSG_FRAME:
            raise ServeError(f"expected FRAME (0x81), got 0x{r_type:02x}", seq=r_seq)
        return parse_frame_payload(r_seq, r_payload)

    def save(self, slot: int) -> AckData:
        if not (0 <= slot < SLOT_COUNT):
            raise ValueError(f"slot must be 0..{SLOT_COUNT - 1}")
        r_type, r_seq, r_payload = self.request(MSG_SAVE, bytes([slot]))
        if r_type != MSG_ACK:
            raise ServeError(f"expected ACK (0x82), got 0x{r_type:02x}", seq=r_seq)
        return parse_ack_payload(r_seq, r_payload)

    def load(self, slot: int) -> AckData:
        if not (0 <= slot < SLOT_COUNT):
            raise ValueError(f"slot must be 0..{SLOT_COUNT - 1}")
        r_type, r_seq, r_payload = self.request(MSG_LOAD, bytes([slot]))
        if r_type != MSG_ACK:
            raise ServeError(f"expected ACK (0x82), got 0x{r_type:02x}", seq=r_seq)
        return parse_ack_payload(r_seq, r_payload)

    def quit(self) -> AckData:
        r_type, r_seq, r_payload = self.request(MSG_QUIT, b"")
        if r_type != MSG_ACK:
            raise ServeError(f"expected ACK (0x82), got 0x{r_type:02x}", seq=r_seq)
        return parse_ack_payload(r_seq, r_payload)

    def wait(self, timeout: float = 10.0) -> int:
        return self.proc.wait(timeout=timeout)

    def close(self) -> None:
        try:
            if self.proc.stdin is not None:
                self.proc.stdin.close()
        except Exception:
            pass
        if self.proc.poll() is None:
            try:
                self.proc.wait(timeout=2)
            except Exception:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=2)
                except Exception:
                    self.proc.kill()
        for pipe in (self.proc.stdout, self.proc.stderr):
            try:
                if pipe is not None:
                    pipe.close()
            except Exception:
                pass
