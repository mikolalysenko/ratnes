"""Streaming comparator and first-difference classifier for instruction traces."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field, replace
from typing import Any, Deque, Dict, Iterator, List, Optional, Tuple

from .align import Alignment, align_streams, alignment_covers_dot_offset, ppu_dot_diff, ppu_total_dots
from .opcodes import (
    OPCODES,
    STACK_PULL_OPS,
    classify_bus_region,
    effective_addr,
    format_insn,
    read_result_value,
)
from .parser import TraceRecord

LOOKAHEAD = 64
# How many leading records of either window may be dropped to line the two windows up.
MAX_LEAD_SKEW = 8


@dataclass
class DiffResult:
    classification: str
    index: Optional[int]
    total_compared: int
    alignment: Alignment
    summary: str
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "classification": self.classification,
            "index": self.index,
            "total_compared": self.total_compared,
            "alignment": {
                "region": self.alignment.region,
                "cyc_offset": self.alignment.cyc_offset,
                "dot_offset": self.alignment.dot_offset,
                "p_mask": f"0x{self.alignment.p_mask:02X}",
                "p_bits_differ_mask": f"0x{self.alignment.p_bits_differ_mask:02X}",
                "window_checked": self.alignment.window_checked,
                "cyc_offset_consistent": self.alignment.cyc_offset_consistent,
                "dot_offset_consistent": self.alignment.dot_offset_consistent,
                "skip_a": self.alignment.skip_a,
                "skip_b": self.alignment.skip_b,
            },
            "summary": self.summary,
            "details": self.details,
        }


def _fill_buf(it: Iterator[TraceRecord], buf: Deque[TraceRecord], target: int) -> None:
    while len(buf) < target:
        try:
            buf.append(next(it))
        except StopIteration:
            break


def _regs_equal(a: TraceRecord, b: TraceRecord, p_mask: int) -> bool:
    return (
        a.a == b.a
        and a.x == b.x
        and a.y == b.y
        and ((a.p ^ b.p) & p_mask) == 0
        and a.sp == b.sp
    )


def _straddles_odd_frame_skip(a: TraceRecord, b: TraceRecord, al: Alignment) -> bool:
    """True when one record is just before the pre-render line's last dot and the other just
    after it (scanline 0, first dots), on NTSC.

    With rendering on, an NTSC 2C02 skips dot 340 of the pre-render line on odd frames,
    jumping from dot 339 to (0, 0) (https://www.nesdev.org/wiki/PPU_frame_timing#Even.2FOdd_Frames).
    Flattening positions at 341 dots a line then counts one dot too many between a record
    that has passed the skip and one that has not, although both emulators skipped. The
    next pair, both past the skip, shows a real one-dot drift if there is one."""
    if al.region.lower() != "ntsc":
        return False
    span = abs(al.dot_offset) + 3

    def before(r: TraceRecord) -> bool:
        return r.scanline in (-1, 261) and r.dot >= 340 - span

    def after(r: TraceRecord) -> bool:
        return r.scanline == 0 and r.dot <= span

    delta = al.norm_dot_delta(a, b)
    return (before(a) and after(b) and delta == 1) or (after(a) and before(b) and delta == -1)


def _record_diff_fields(a: TraceRecord, b: TraceRecord, al: Alignment) -> List[str]:
    fields: List[str] = []
    if a.pc != b.pc:
        fields.append("pc")
    if a.a != b.a:
        fields.append("a")
    if a.x != b.x:
        fields.append("x")
    if a.y != b.y:
        fields.append("y")
    if ((a.p ^ b.p) & al.p_mask) != 0:
        fields.append("p")
    if a.sp != b.sp:
        fields.append("sp")
    if (b.cyc - a.cyc) != al.cyc_offset:
        fields.append("cyc")
    if al.norm_dot_delta(a, b) != 0 and not _straddles_odd_frame_skip(a, b, al):
        fields.append("ppu")
    return fields


def _find_pc_in_lookahead(target_pc: int, buf: Deque[TraceRecord], start: int = 1) -> Optional[int]:
    for j in range(start, len(buf)):
        if buf[j].pc == target_pc:
            return j
    return None


def _identify_interrupt_kind(
    prev: Optional[TraceRecord],
    cur: TraceRecord,
    nmi_vec: Optional[int],
    irq_vec: Optional[int],
) -> Optional[str]:
    if cur.interrupt:
        return cur.interrupt
    sp_drop = ((prev.sp - cur.sp) & 0xFF) if prev is not None else 0
    if sp_drop == 3:
        if nmi_vec is not None and cur.pc == nmi_vec:
            return "NMI"
        if irq_vec is not None and cur.pc == irq_vec:
            return "IRQ"
        return "interrupt"
    if nmi_vec is not None and cur.pc == nmi_vec and prev is not None and prev.pc != cur.pc:
        if sp_drop >= 3:
            return "NMI"
    if irq_vec is not None and cur.pc == irq_vec and prev is not None and prev.pc != cur.pc:
        if sp_drop >= 3:
            return "IRQ"
    return None


def _infer_bus_read_details(
    prev_a: TraceRecord,
    prev_b: TraceRecord,
    cur_a: TraceRecord,
    cur_b: TraceRecord,
    al: Alignment,
) -> Optional[Dict[str, Any]]:
    ops = prev_b.ops if prev_b.ops is not None else prev_a.ops
    addr = prev_b.ea if prev_b.ea is not None else prev_a.ea
    mnemonic = None
    is_read_op = False
    insn_text = None

    if ops is not None:
        info = OPCODES[ops[0]]
        mnemonic = info.mnemonic
        is_read_op = info.reads or (info.mnemonic in STACK_PULL_OPS)
        insn_text = format_insn(ops, prev_a.pc)
        if addr is None:
            addr = effective_addr(ops, prev_a.x, prev_a.y, prev_a.sp)
    if prev_b.reads and addr is None:
        # Prefer the last non-instruction read (e.g. effective read over pointer read).
        addr = prev_b.reads[-1][0]
        is_read_op = True

    if not is_read_op and ops is not None:
        return None
    if ops is None:
        # Without opcode bytes we can still recognize a register/flag diff at the same PC & cycle
        # as a probable bus read when A/X/Y or P changed while SP stayed the same.
        if cur_a.sp != cur_b.sp:
            return None

    val_a: Optional[int] = None
    val_b: Optional[int] = None
    if prev_a.reads and addr is not None:
        for ra, rv in reversed(prev_a.reads):
            if ra == addr:
                val_a = rv
                break
    if prev_b.reads and addr is not None:
        for rb, rv in reversed(prev_b.reads):
            if rb == addr:
                val_b = rv
                break

    if mnemonic is not None:
        if val_a is None:
            val_a = read_result_value(
                mnemonic, prev_a.a, prev_a.x, prev_a.y, cur_a.a, cur_a.x, cur_a.y
            )
        if val_b is None:
            val_b = read_result_value(
                mnemonic, prev_b.a, prev_b.x, prev_b.y, cur_b.a, cur_b.x, cur_b.y
            )

    region_name = classify_bus_region(addr)
    return {
        "prev_pc": f"${prev_a.pc:04X}",
        "insn": insn_text or "unknown",
        "addr": f"${addr:04X}" if addr is not None else "unknown",
        "bus_region": region_name,
        "val_a": f"${val_a:02X}" if val_a is not None else None,
        "val_b": f"${val_b:02X}" if val_b is not None else None,
        "ppu_a": [prev_a.scanline, prev_a.dot],
        "ppu_b": [prev_b.scanline, prev_b.dot],
        "cyc_a": prev_a.cyc,
        "cyc_b": prev_b.cyc,
        "after_a": cur_a.format_short(),
        "after_b": cur_b.format_short(),
        "changed_flags": f"P:{cur_a.p:02X}/{cur_b.p:02X}" if ((cur_a.p ^ cur_b.p) & al.p_mask) else None,
    }


def _timing_hint(prev_a: Optional[TraceRecord], prev_b: Optional[TraceRecord], cyc_delta: int, dot_delta: int) -> str:
    if cyc_delta == 0 and dot_delta != 0:
        if abs(dot_delta) == 1:
            return "odd-frame dot skip or 1-dot PPU phase change"
        return f"PPU dot shift ({dot_delta:+d} dots) with identical CPU cycle count"
    abs_c = abs(cyc_delta)
    if abs_c in (513, 514):
        return "OAM DMA stall"
    if abs_c in (3, 4):
        return "DMC DMA stall or interrupt/branch cycle difference"
    if prev_a is not None and prev_b is not None:
        ops = prev_b.ops if prev_b.ops is not None else prev_a.ops
        if ops is not None:
            info = OPCODES[ops[0]]
            if info.is_branch:
                return f"branch taken/page-cross ({info.mnemonic})"
            if info.mode in ("abx", "aby", "izy") and abs_c == 1:
                return f"page-cross / dummy read ({info.mnemonic} {info.mode})"
            if info.reads and abs_c == 1:
                return f"extra read cycle ({info.mnemonic})"
    if abs_c == 1:
        return "single extra cycle (page cross, branch, dummy read, or DMC alignment)"
    return "cycle count diverged"


def classify_diff(
    index: int,
    prev_a: Optional[TraceRecord],
    prev_b: Optional[TraceRecord],
    buf_a: Deque[TraceRecord],
    buf_b: Deque[TraceRecord],
    al: Alignment,
    nmi_vec: Optional[int] = None,
    irq_vec: Optional[int] = None,
) -> DiffResult:
    """Classify the first aligned mismatch at `buf_a[0]` vs `buf_b[0]`."""
    a = buf_a[0]
    b = buf_b[0]
    diff_fields = _record_diff_fields(a, b, al)
    base_details: Dict[str, Any] = {
        "fields": diff_fields,
        "a": a.format_short(),
        "b": b.format_short(),
    }
    if prev_a is not None and prev_b is not None:
        base_details["prev_a"] = prev_a.format_short()
        base_details["prev_b"] = prev_b.format_short()

    # 1. Check interrupt arriving at a different instruction.
    if a.pc != b.pc:
        int_a = _identify_interrupt_kind(prev_a, a, nmi_vec, irq_vec)
        int_b = _identify_interrupt_kind(prev_a if prev_b is None else prev_b, b, nmi_vec, irq_vec)
        if int_a and not int_b:
            j = _find_pc_in_lookahead(a.pc, buf_b, start=1)
            late_cyc = (buf_b[j].cyc - a.cyc - al.cyc_offset) if j is not None else None
            late_dot = al.norm_dot_delta(a, buf_b[j]) if j is not None else None
            base_details.update({
                "interrupt": int_a,
                "first_side": "A",
                "vector": f"${a.pc:04X}",
                "other_jumped_after_insns": j,
                "delta_cycles": late_cyc,
                "delta_dots": late_dot,
            })
            delta_txt = (
                f" (B entered {j} insns / {late_cyc:+d} cyc / {late_dot:+d} dots later)"
                if j is not None
                else " (B did not enter within lookahead)"
            )
            return DiffResult(
                classification="interrupt",
                index=index,
                total_compared=index,
                alignment=al,
                summary=f"{int_a} at ${a.pc:04X} arrived first on A (B at ${b.pc:04X}){delta_txt}",
                details=base_details,
            )
        if int_b and not int_a:
            j = _find_pc_in_lookahead(b.pc, buf_a, start=1)
            late_cyc = (b.cyc - buf_a[j].cyc - al.cyc_offset) if j is not None else None
            late_dot = al.norm_dot_delta(buf_a[j], b) if j is not None else None
            base_details.update({
                "interrupt": int_b,
                "first_side": "B",
                "vector": f"${b.pc:04X}",
                "other_jumped_after_insns": j,
                "delta_cycles": late_cyc,
                "delta_dots": late_dot,
            })
            delta_txt = (
                f" (A entered {j} insns / {late_cyc:+d} cyc / {late_dot:+d} dots later)"
                if j is not None
                else " (A did not enter within lookahead)"
            )
            return DiffResult(
                classification="interrupt",
                index=index,
                total_compared=index,
                alignment=al,
                summary=f"{int_b} at ${b.pc:04X} arrived first on B (A at ${a.pc:04X}){delta_txt}",
                details=base_details,
            )
        # Special case: a branch outcome differed on the previous instruction because of
        # a bus read (e.g. BIT $2002 / BPL) that already changed flags on prev -> cur?
        # Wait: if flags differed at prev+1, we'd have caught it there unless the read
        # didn't match PPUSTATUS. Still fall through cleanly to state_mismatch.
        return DiffResult(
            classification="state_mismatch",
            index=index,
            total_compared=index,
            alignment=al,
            summary=f"PC diverged at insn {index}: A=${a.pc:04X} B=${b.pc:04X}",
            details=base_details,
        )

    # 2. Same PC, registers/flags match, only cycle or PPU dot differs -> timing_drift.
    cyc_delta = (b.cyc - a.cyc) - al.cyc_offset
    dot_delta = al.norm_dot_delta(a, b)
    if _regs_equal(a, b, al.p_mask) and (cyc_delta != 0 or dot_delta != 0):
        # Track growth over lookahead to confirm drift vs single step.
        max_abs_cyc = abs(cyc_delta)
        n_check = min(len(buf_a), len(buf_b))
        matching_pc_after = 0
        for j in range(1, n_check):
            if buf_a[j].pc != buf_b[j].pc:
                break
            matching_pc_after += 1
            cd = (buf_b[j].cyc - buf_a[j].cyc) - al.cyc_offset
            if abs(cd) > max_abs_cyc:
                max_abs_cyc = abs(cd)
        hint = _timing_hint(prev_a, prev_b, cyc_delta, dot_delta)
        where_pc = f"${prev_a.pc:04X}" if prev_a is not None else f"${a.pc:04X}"
        base_details.update({
            "cyc_delta": cyc_delta,
            "dot_delta": dot_delta,
            "max_abs_cyc_delta_lookahead": max_abs_cyc,
            "matching_pc_after": matching_pc_after,
            "hint": hint,
            "trigger_pc": where_pc,
        })
        if prev_a is not None:
            ops = (prev_b.ops if prev_b and prev_b.ops else prev_a.ops)
            if ops is not None:
                base_details["trigger_insn"] = format_insn(ops, prev_a.pc)
        return DiffResult(
            classification="timing_drift",
            index=index,
            total_compared=index,
            alignment=al,
            summary=f"timing drift at {where_pc} (before ${a.pc:04X}): cyc {cyc_delta:+d}, dots {dot_delta:+d} ({hint})",
            details=base_details,
        )

    # 3. Same PC, register/flag differs (usually from the previous instruction's bus read).
    if prev_a is not None and prev_b is not None and (a.sp == b.sp):
        rd = _infer_bus_read_details(prev_a, prev_b, a, b, al)
        if rd is not None:
            base_details["bus_read"] = rd
            val_txt = ""
            if rd["val_a"] is not None or rd["val_b"] is not None:
                val_txt = f" A={rd['val_a'] or '?'} B={rd['val_b'] or '?'}"
            return DiffResult(
                classification="bus_read",
                index=index,
                total_compared=index,
                alignment=al,
                summary=(
                    f"bus read at {rd['prev_pc']} ({rd['insn']}) from {rd['addr']} "
                    f"[{rd['bus_region']}]{val_txt} "
                    f"PPU A=({rd['ppu_a'][0]},{rd['ppu_a'][1]}) B=({rd['ppu_b'][0]},{rd['ppu_b'][1]})"
                ),
                details=base_details,
            )

    return DiffResult(
        classification="state_mismatch",
        index=index,
        total_compared=index,
        alignment=al,
        summary=f"state mismatch at insn {index} PC=${a.pc:04X} fields={','.join(diff_fields)}",
        details=base_details,
    )


def _pc_run(a: List[TraceRecord], b: List[TraceRecord]) -> int:
    n = 0
    for ra, rb in zip(a, b):
        if ra.pc != rb.pc:
            break
        n += 1
    return n


def _lead_skew(head_a: List[TraceRecord], head_b: List[TraceRecord], max_skew: int = MAX_LEAD_SKEW) -> Tuple[int, int]:
    """Leading records to drop from (A, B) so that the windows start on the same instruction.

    Each emulator cuts a window at its own frame boundary, and the two boundaries can fall a few
    dots apart, so one window may begin an instruction or two before the other. When the first
    PCs differ, take the skew whose PC sequences agree the longest (the smaller skew on a tie).
    """
    if not head_a or not head_b or head_a[0].pc == head_b[0].pc:
        return 0, 0
    best = (_pc_run(head_a, head_b), 0, 0)
    for s in range(1, max_skew + 1):
        for skip_a, skip_b in ((s, 0), (0, s)):
            run = _pc_run(head_a[skip_a:], head_b[skip_b:])
            if run > best[0]:
                best = (run, skip_a, skip_b)
    return best[1], best[2]


def compare_streams(
    stream_a: Iterator[TraceRecord],
    stream_b: Iterator[TraceRecord],
    region: str = "ntsc",
    p_mask: int = 0xCF,
    align_window: int = 200,
    nmi_vec: Optional[int] = None,
    irq_vec: Optional[int] = None,
) -> DiffResult:
    """Stream-compare two instruction traces, returning the first aligned difference."""
    head_a: List[TraceRecord] = []
    head_b: List[TraceRecord] = []
    for _ in range(align_window):
        try:
            head_a.append(next(stream_a))
        except StopIteration:
            break
    for _ in range(align_window):
        try:
            head_b.append(next(stream_b))
        except StopIteration:
            break

    skip_a, skip_b = _lead_skew(head_a, head_b)
    head_a = head_a[skip_a:]
    head_b = head_b[skip_b:]
    al = align_streams(head_a, head_b, region=region, p_mask=p_mask, window=align_window)
    if skip_a or skip_b:
        al = replace(al, skip_a=skip_a, skip_b=skip_b)

    # Re-chain head records with remaining iterators so we stream lazily.
    def _chain(head: List[TraceRecord], rest: Iterator[TraceRecord]) -> Iterator[TraceRecord]:
        for r in head:
            yield r
        yield from rest

    it_a = _chain(head_a, stream_a)
    it_b = _chain(head_b, stream_b)
    buf_a: Deque[TraceRecord] = deque()
    buf_b: Deque[TraceRecord] = deque()
    prev_a: Optional[TraceRecord] = None
    prev_b: Optional[TraceRecord] = None
    index = 0

    while True:
        _fill_buf(it_a, buf_a, LOOKAHEAD)
        _fill_buf(it_b, buf_b, LOOKAHEAD)
        if not buf_a and not buf_b:
            break
        if not buf_a or not buf_b:
            side = "A" if not buf_a else "B"
            return DiffResult(
                classification="length_mismatch",
                index=index,
                total_compared=index,
                alignment=al,
                summary=f"stream {side} ended early after {index} matching instructions",
                details={"ended_first": side},
            )
        ra = buf_a[0]
        rb = buf_b[0]
        fields = _record_diff_fields(ra, rb, al)
        if fields:
            return classify_diff(
                index=index,
                prev_a=prev_a,
                prev_b=prev_b,
                buf_a=buf_a,
                buf_b=buf_b,
                al=al,
                nmi_vec=nmi_vec,
                irq_vec=irq_vec,
            )
        prev_a = buf_a.popleft()
        prev_b = buf_b.popleft()
        index += 1

    if al.cyc_offset != 0 or al.dot_offset != 0:
        covers, note = alignment_covers_dot_offset(al.dot_offset, region)
        return DiffResult(
            classification="constant_offset",
            index=None,
            total_compared=index,
            alignment=al,
            summary=(
                f"all {index} instructions identical modulo constant offset "
                f"(cyc {al.cyc_offset:+d}, dots {al.dot_offset:+d}); {note}"
            ),
            details={
                "cyc_offset": al.cyc_offset,
                "dot_offset": al.dot_offset,
                "ratnes_alignment_covers": covers,
                "ratnes_alignment_note": note,
            },
        )
    return DiffResult(
        classification="identical",
        index=None,
        total_compared=index,
        alignment=al,
        summary=f"all {index} instructions identical with zero offset",
        details={},
    )
