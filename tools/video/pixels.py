"""Palette conversion and optional native picture operations in release archives."""
from functools import lru_cache
from pathlib import Path
import sys

COUNT = 256 * 240
MASK = bytes([0, 255]) * 128


class Native:
    def __init__(self, path):
        import ctypes as ct
        self.lib = lib = ct.CDLL(str(path))
        self.buffer = ct.create_string_buffer
        inputs = [ct.c_char_p]  # The inputs are binary buffers with explicit sizes.
        lib.sentar_rgb.argtypes = inputs * 2 + [ct.c_void_p]
        lib.sentar_loss.argtypes = inputs * 4
        lib.sentar_outliers.argtypes = inputs * 4 + [ct.c_int, ct.c_int]
        lib.sentar_luma.argtypes = inputs + [ct.c_void_p, ct.c_size_t]
        lib.sentar_delta.argtypes = inputs * 2 + [ct.c_void_p, ct.c_size_t]
        lib.sentar_rgb.restype = lib.sentar_luma.restype = lib.sentar_delta.restype = None
        lib.sentar_loss.restype = lib.sentar_outliers.restype = ct.c_int

    def rgb(self, video, palette):
        checked(video, COUNT * 2)
        checked(palette, 512 * 3)
        out = self.buffer(COUNT * 3)
        self.lib.sentar_rgb(video, palette, out)
        return out.raw

    def compare(self, video, palette, rgb, mask, tolerance, budget):
        checked(video, COUNT * 2)
        checked(palette, 512 * 3)
        checked(rgb, COUNT * 3)
        if mask is not None:
            checked(mask, COUNT)
        if tolerance is None:
            return self.lib.sentar_loss(video, palette, rgb, mask)
        if not 0 <= tolerance <= 255 or not 0 <= budget <= COUNT:
            raise ValueError("invalid outlier tolerance or budget")
        score = self.lib.sentar_outliers(video, palette, rgb, mask, tolerance, budget)
        return None if score < 0 else score

    def luma(self, rgb):
        if type(rgb) is not bytes or len(rgb) % 3:
            raise ValueError("expected RGB triples")
        size = len(rgb) // 3
        out = self.buffer(size)
        self.lib.sentar_luma(rgb, out, size)
        return out.raw

    def delta(self, a, b):
        checked(a, len(b))
        checked(b, len(a))
        out = self.buffer(len(a))
        self.lib.sentar_delta(a, b, out, len(a))
        return out.raw


def checked(data, length):
    if type(data) is not bytes or len(data) != length:
        raise ValueError(f"expected a bytes object of length {length}")


@lru_cache(maxsize=1)
def native():
    app = Path(__file__).resolve().parents[2]
    if app.name != "app" or not (app / "smoke.py").is_file():
        return None
    suffix = {"win32": ".dll", "darwin": ".dylib"}.get(sys.platform, ".so")
    return Native(app / ("sentar-lift" + suffix))


@lru_cache(maxsize=8)
def channels(palette):
    return [(palette[c:768:3], palette[c + 768::3]) for c in range(3)]


def rgb24(video, palette):
    """Apply all nine palette bits, including mixtures within one frame."""
    kernel = native()
    if kernel and type(video) is bytes:
        return kernel.rgb(video, palette)
    low, high = video[::2], video[1::2]
    out = bytearray(COUNT * 3)
    # Each byte of the selection mask is 0 or 255. Integer operations
    # select whole bytes at once when emphasis changes during the frame.
    mask = None if high.count(0) == COUNT else int.from_bytes(high.translate(MASK), "little")
    for i, (lower, upper) in enumerate(channels(palette)):
        channel = low.translate(lower)
        if mask is not None:
            a = int.from_bytes(channel, "little")
            b = int.from_bytes(low.translate(upper), "little")
            channel = (a ^ ((a ^ b) & mask)).to_bytes(COUNT, "little")
        out[i::3] = channel
    return bytes(out)
