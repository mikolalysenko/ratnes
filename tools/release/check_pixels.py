"""Check the shipped picture library against scalar formulas without using a ROM."""
from pathlib import Path
import sys


def check(kernel):
    size = 256 * 240
    palette = bytes((i * 17 + (i >> 6)) & 255 for i in range(512 * 3))
    video = b"".join(i.to_bytes(2, "little") for i in range(512)) * (size // 512)
    expected = palette * (size // 512)
    actual = kernel.rgb(video, palette)
    if actual != expected:
        raise AssertionError("wrong colors or emphasis")
    y = bytes((77*r + 150*g + 29*b + 128) >> 8 for r, g, b in zip(actual[::3], actual[1::3], actual[2::3]))
    if kernel.luma(actual) != y:
        raise AssertionError("wrong brightness")
    other = expected[::-1]
    delta = bytes(abs(x-y) for x, y in zip(expected, other))
    if kernel.delta(expected, other) != delta:
        raise AssertionError("wrong channel differences")
    mask = bytes(i % 3 != 0 for i in range(size))
    for flags in (mask, None):
        offsets = [i * 3 for i in range(size) if flags is None or flags[i]]
        loss = sum(min(56, abs(expected[i+c] // 2 - other[i+c] // 2)) for i in offsets for c in range(3))
        if kernel.compare(video, palette, other, flags, None, 0) != loss:
            raise AssertionError("wrong loss")
        count = sum(max(delta[i:i+3]) > 39 for i in offsets)
        for limit, wanted in ((count - 1, None), (count, count)):
            if kernel.compare(video, palette, other, flags, 39, limit) != wanted:
                raise AssertionError("wrong outlier count")
    one = expected[:-1] + bytes([expected[-1] ^ 1])
    if kernel.compare(video, palette, one, None, None, 0) != 1:
        raise AssertionError("a low-bit difference must change the score")
    if kernel.compare(video, palette, one, None, 0, 0) is not None:
        raise AssertionError("missed a difference at the last pixel")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from tools.video.pixels import native
    check(native())
    print("Checked 512 colors, masks, brightness, loss and outliers.")
