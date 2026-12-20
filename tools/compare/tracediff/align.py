"""Constant-offset alignment between two instruction traces."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import List, Optional, Tuple

from .parser import TraceRecord

DOTS_PER_SCANLINE = 341
REGION_SCANLINES = {
    "ntsc": 262,
    "pal": 312,
    "dendy": 312,
}


def ppu_total_dots(region: str = "ntsc") -> int:
    """Nominal dots per frame for a region (NTSC 89,342; PAL/Dendy 106,392)."""
    return DOTS_PER_SCANLINE * REGION_SCANLINES.get(region.lower(), 262)


def ppu_linear(scanline: int, dot: int, region: str = "ntsc") -> int:
    """Flatten (scanline, dot) to a linear dot index within a frame."""
    sl = scanline
    if sl < 0:
        sl = REGION_SCANLINES.get(region.lower(), 262) + sl
    return sl * DOTS_PER_SCANLINE + dot


def ppu_dot_diff(
    a_sl: int,
    a_dot: int,
    b_sl: int,
    b_dot: int,
    region: str = "ntsc",
) -> int:
    """Signed shortest modular difference (b - a) in PPU dots."""
    total = ppu_total_dots(region)
    la = ppu_linear(a_sl, a_dot, region)
    lb = ppu_linear(b_sl, b_dot, region)
    d = (lb - la) % total
    if d > total // 2:
        d -= total
    return d


@dataclass(frozen=True)
class Alignment:
    region: str
    cyc_offset: int
    dot_offset: int
    p_mask: int
    p_bits_differ_mask: int
    window_checked: int
    cyc_offset_consistent: bool
    dot_offset_consistent: bool
    skip_a: int = 0
    skip_b: int = 0

    def norm_cyc_b(self, cyc_b: int) -> int:
        return cyc_b - self.cyc_offset

    def norm_dot_delta(self, a: TraceRecord, b: TraceRecord) -> int:
        """0 when PPU position matches modulo `dot_offset`."""
        total = ppu_total_dots(self.region)
        raw = ppu_dot_diff(a.scanline, a.dot, b.scanline, b.dot, self.region)
        d = (raw - self.dot_offset) % total
        if d > total // 2:
            d -= total
        return d


def align_streams(
    head_a: List[TraceRecord],
    head_b: List[TraceRecord],
    region: str = "ntsc",
    p_mask: int = 0xCF,
    window: int = 200,
) -> Alignment:
    """Estimate constant (cyc_offset, dot_offset) from the first `window` matched instructions.

    Offsets are defined as (B - A):
      cyc_offset = B.cyc - A.cyc
      dot_offset = ppu_dot_diff(A, B)

    Bit 5 (0x20, unused) and bit 4 (0x10, B flag) of P do not exist in hardware
    registers on the 6502, so `p_mask=0xCF` ignores them during comparison while
    recording whether the two emulators differ on those bits.
    """
    n = min(len(head_a), len(head_b), window)
    if n == 0:
        return Alignment(
            region=region,
            cyc_offset=0,
            dot_offset=0,
            p_mask=p_mask,
            p_bits_differ_mask=0,
            window_checked=0,
            cyc_offset_consistent=True,
            dot_offset_consistent=True,
        )

    cyc_counts: Counter[int] = Counter()
    dot_counts: Counter[int] = Counter()
    p_diff_bits = 0
    matched = 0

    for i in range(n):
        ra = head_a[i]
        rb = head_b[i]
        if ra.pc != rb.pc:
            break
        matched += 1
        cyc_counts[rb.cyc - ra.cyc] += 1
        dot_counts[ppu_dot_diff(ra.scanline, ra.dot, rb.scanline, rb.dot, region)] += 1
        p_diff_bits |= (ra.p ^ rb.p) & (~p_mask & 0xFF)

    if matched == 0:
        # Still report the raw offset at index 0 even if PCs differ immediately.
        ra, rb = head_a[0], head_b[0]
        return Alignment(
            region=region,
            cyc_offset=rb.cyc - ra.cyc,
            dot_offset=ppu_dot_diff(ra.scanline, ra.dot, rb.scanline, rb.dot, region),
            p_mask=p_mask,
            p_bits_differ_mask=(ra.p ^ rb.p) & (~p_mask & 0xFF),
            window_checked=0,
            cyc_offset_consistent=False,
            dot_offset_consistent=False,
        )

    cyc_off, cyc_freq = cyc_counts.most_common(1)[0]
    dot_off, dot_freq = dot_counts.most_common(1)[0]
    return Alignment(
        region=region,
        cyc_offset=cyc_off,
        dot_offset=dot_off,
        p_mask=p_mask,
        p_bits_differ_mask=p_diff_bits,
        window_checked=matched,
        cyc_offset_consistent=(cyc_freq == matched),
        dot_offset_consistent=(dot_freq == matched),
    )


def alignment_covers_dot_offset(dot_offset: int, region: str = "ntsc") -> Tuple[bool, str]:
    """Check whether ratnes's `--alignment` (0..ppu_div-1 master clocks) covers `dot_offset`.

    In `crates/nes/src/clock.rt`, `ppu_wait = ppu_div + alignment % ppu_div`.
    Changing `alignment` shifts the CPU-to-PPU divider phase by at most
    `ppu_div - 1` master clocks (0..3 master clocks = < 1 PPU dot on NTSC,
    0..4 master clocks = < 1 PPU dot on PAL/Dendy). It cannot remove an
    integer PPU dot offset.
    """
    if dot_offset == 0:
        return True, "dot offset is already 0"
    ppu_div = 4 if region.lower() == "ntsc" else 5
    return (
        False,
        f"--alignment only shifts sub-dot phase by 0..{ppu_div - 1} master clocks (< 1 dot); "
        f"cannot remove a {dot_offset:+d}-dot constant offset",
    )
