"""Instruction-level trace alignment, diffing, and classification (ratnes vs Mesen)."""
from __future__ import annotations

from .align import Alignment, align_streams, ppu_linear, ppu_total_dots
from .classify import DiffResult, classify_diff, compare_streams
from .parser import TraceRecord, iter_trace, parse_trace_line

__all__ = [
    "Alignment",
    "DiffResult",
    "TraceRecord",
    "align_streams",
    "classify_diff",
    "compare_streams",
    "iter_trace",
    "parse_trace_line",
    "ppu_linear",
    "ppu_total_dots",
]
