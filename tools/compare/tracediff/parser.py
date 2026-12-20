"""Streaming parser for nestest-style instruction trace lines."""
from __future__ import annotations

import gzip
import re
from typing import IO, Iterable, Iterator, NamedTuple, Optional, Tuple

# Matches lines emitted by `src/run.rt::trace` and `mesen_exec.lua`:
#   C000  A:00 X:00 Y:00 P:24 SP:FD PPU:  0, 21 CYC:7
# Optional suffixes emitted by mesen_exec.lua:
#   OP:AD,02,20   EA:2002   RD:2002=80   INT:NMI   FRM:0
_LINE_RE = re.compile(
    r"^\s*([0-9A-Fa-f]{4})\s+"
    r"A:([0-9A-Fa-f]{2})\s+"
    r"X:([0-9A-Fa-f]{2})\s+"
    r"Y:([0-9A-Fa-f]{2})\s+"
    r"P:([0-9A-Fa-f]{2})\s+"
    r"SP:([0-9A-Fa-f]{2})\s+"
    r"PPU:\s*(-?\d+),\s*(-?\d+)\s+"
    r"CYC:(\d+)"
    r"(.*)$"
)
_OP_RE = re.compile(r"\bOP:([0-9A-Fa-f]{2}),([0-9A-Fa-f]{2}),([0-9A-Fa-f]{2})")
_EA_RE = re.compile(r"\bEA:([0-9A-Fa-f]{4})")
_RD_RE = re.compile(r"\bRD:([0-9A-Fa-f]{4})=([0-9A-Fa-f]{2})")
_INT_RE = re.compile(r"\bINT:([A-Z]+)")
_FRM_RE = re.compile(r"\bFRM:(\d+)")


class TraceRecord(NamedTuple):
    pc: int
    a: int
    x: int
    y: int
    p: int
    sp: int
    scanline: int
    dot: int
    cyc: int
    ops: Optional[Tuple[int, int, int]] = None
    ea: Optional[int] = None
    reads: Optional[Tuple[Tuple[int, int], ...]] = None
    interrupt: Optional[str] = None
    frame: Optional[int] = None

    def format_short(self) -> str:
        return (
            f"{self.pc:04X}  A:{self.a:02X} X:{self.x:02X} Y:{self.y:02X} "
            f"P:{self.p:02X} SP:{self.sp:02X} PPU:{self.scanline:3d},{self.dot:3d} "
            f"CYC:{self.cyc}"
        )


def parse_trace_line(line: str) -> Optional[TraceRecord]:
    """Parse one trace line, returning None for blank/comment/non-trace lines."""
    m = _LINE_RE.match(line)
    if not m:
        return None
    tail = m.group(10)
    ops = None
    ea = None
    reads = None
    interrupt = None
    frame = None
    if tail:
        om = _OP_RE.search(tail)
        if om:
            ops = (int(om.group(1), 16), int(om.group(2), 16), int(om.group(3), 16))
        em = _EA_RE.search(tail)
        if em:
            ea = int(em.group(1), 16)
        rms = _RD_RE.findall(tail)
        if rms:
            reads = tuple((int(a, 16), int(v, 16)) for a, v in rms)
        im = _INT_RE.search(tail)
        if im:
            interrupt = im.group(1)
        fm = _FRM_RE.search(tail)
        if fm:
            frame = int(fm.group(1))
    return TraceRecord(
        pc=int(m.group(1), 16),
        a=int(m.group(2), 16),
        x=int(m.group(3), 16),
        y=int(m.group(4), 16),
        p=int(m.group(5), 16),
        sp=int(m.group(6), 16),
        scanline=int(m.group(7)),
        dot=int(m.group(8)),
        cyc=int(m.group(9)),
        ops=ops,
        ea=ea,
        reads=reads,
        interrupt=interrupt,
        frame=frame,
    )


def iter_trace(lines: Iterable[str], collapse_dma_stalls: bool = False) -> Iterator[TraceRecord]:
    """Yield parsed TraceRecord objects lazily from any line iterable.

    When `collapse_dma_stalls` is True, consecutive records with identical PC,
    registers, flags, and SP whose cycle count increments by exactly 1 are
    collapsed to the first record (skipping duplicate lines emitted by
    `ratnes --trace` while `nes.cpu.sync()` remains true during a RDY-low
    DMA halt).
    """
    prev: Optional[TraceRecord] = None
    for line in lines:
        rec = parse_trace_line(line)
        if rec is None:
            continue
        if (
            collapse_dma_stalls
            and prev is not None
            and rec.pc == prev.pc
            and rec.cyc == prev.cyc + 1
            and rec.a == prev.a
            and rec.x == prev.x
            and rec.y == prev.y
            and rec.sp == prev.sp
            and rec.p == prev.p
        ):
            prev = rec
            continue
        yield rec
        prev = rec


def open_trace_stream(path: str) -> IO[str]:
    """Open a plain or .gz trace file for streaming text reads."""
    if path.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return open(path, "r", encoding="utf-8", errors="replace")
