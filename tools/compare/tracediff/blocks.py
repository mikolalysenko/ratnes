"""Block digests: find the first instruction where two long traces part without storing them.

Each block covers BLOCK_INSNS consecutive instructions from power-on and digests, per
instruction, the PC, A, X, Y, P (bits 4 and 5 ignored), SP and the number of CPU cycles since
the previous instruction began. None of these depends on how an emulator numbers cycles or
dots, so ratnes's and Mesen's digests of the same execution are equal, and the first block
whose digests differ holds the first differing instruction. `mesen_exec.lua` computes the same
digest inside Mesen (RATNES_TRACE_BLOCKS_OUT); keep the two in step.

`fields="pc"` digests the PC alone. Mesen then needs no `emu.getState()` per instruction, which
makes it several times faster; the first differing block is then the first change of control
flow, which a timing difference reaches within a few instructions (an interrupt entered one
instruction apart) or at the next polling loop. A window at that block shows the instruction.
"""
from __future__ import annotations

from typing import Iterable, List, Optional, Tuple

from .parser import TraceRecord

BLOCK_INSNS = 4096
FIELDS = ("full", "pc")

# One block: (index, frame at its first instruction, 16 hex digits).
Block = Tuple[int, int, str]


class BlockDigest:
    def __init__(self, block_insns: int = BLOCK_INSNS, fields: str = "full") -> None:
        if block_insns < 1:
            raise ValueError("block_insns must be positive")
        if fields not in FIELDS:
            raise ValueError(f"fields must be one of {FIELDS}, got {fields!r}")
        self.block_insns = block_insns
        self.pc_only = fields == "pc"
        self.blocks: List[Block] = []
        self._n = 0
        self._index = 0
        self._frame = 0
        self._last_cyc: Optional[int] = None
        self._reset_hash()

    def _reset_hash(self) -> None:
        self._h1 = 0x811C9DC5
        self._h2 = 0x9E3779B9

    def _mix(self, v: int) -> None:
        self._h1 = ((self._h1 ^ (v & 0xFFFFFFFF)) * 0x01000193) & 0xFFFFFFFF
        self._h2 = ((self._h2 ^ ((v + 0x9E37) & 0xFFFFFFFF)) * 0x85EBCA6B) & 0xFFFFFFFF

    def add(self, pc: int, a: int, x: int, y: int, p: int, sp: int, cyc: int, frame: int) -> None:
        delta = 0 if self._last_cyc is None else cyc - self._last_cyc
        self._last_cyc = cyc
        if self._n == 0:
            self._frame = frame
        self._mix(pc)
        if not self.pc_only:
            self._mix((a << 24) | (x << 16) | (y << 8) | (p & 0xCF))
            self._mix(sp)
            self._mix(delta)
        self._n += 1
        if self._n == self.block_insns:
            self.blocks.append((self._index, self._frame, f"{self._h1:08x}{self._h2:08x}"))
            self._index += 1
            self._n = 0
            self._reset_hash()


def digest_records(records: Iterable[TraceRecord], block_insns: int = BLOCK_INSNS,
                   fields: str = "full") -> List[Block]:
    """Digest records in order; a record without a frame counts as frame 0. Only whole
    blocks are kept."""
    d = BlockDigest(block_insns, fields)
    for r in records:
        d.add(r.pc, r.a, r.x, r.y, r.p, r.sp, r.cyc, r.frame or 0)
    return d.blocks


def format_blocks(blocks: Iterable[Block]) -> str:
    return "".join(f"{i} {f} {h}\n" for i, f, h in blocks)


def parse_blocks(text: str) -> List[Block]:
    out: List[Block] = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 3:
            out.append((int(parts[0]), int(parts[1]), parts[2]))
    return out


def first_differing_block(a: List[Block], b: List[Block]) -> Optional[Tuple[int, int, int]]:
    """(block index, frame on side a, frame on side b) of the first block whose digests
    differ, or None when every block both sides have is equal."""
    for (ia, fa, ha), (ib, fb, hb) in zip(a, b):
        if ia != ib:
            raise ValueError(f"block lists out of step at {ia} / {ib}")
        if ha != hb:
            return ia, fa, fb
    return None
