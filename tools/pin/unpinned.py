#!/usr/bin/env python3
"""List UNPINNED hardware constants in crates/ and run batched mutation checks.

Usage examples:
  # List every UNPINNED site in crates/
  python3 tools/pin/unpinned.py list
  python3 tools/pin/unpinned.py list --crate apu --json

  # Run a mutation batch on an unproved (e.g. toy) file
  python3 tools/pin/unpinned.py mutate --select toy.rt:3 --tests tests/test_toy.py

  # Run a mutation batch inside the shared builder sandbox on real proved files
  tools/builder.sh run python3 -B tools/pin/unpinned.py mutate \
      --force-unproved \
      --select crates/apu/src/frame.rt:79 \
      --select crates/apu/src/frame.rt:164 \
      --select crates/ppu/src/lib.rt:598 \
      --tests tests/test_pin_apu.py tests/test_apu.py tests/test_pin_ppu.py

  # Check which proofs a mutant breaks on a proof-carrying file (does not run tests)
  python3 tools/pin/unpinned.py mutate --allow-proved --select crates/ppu/src/lib.rt:73

All mutations are applied exclusively to a copy of the source tree under the
work directory (default: /work/unpin when /work exists and is writable, else a
temporary directory). The source tree is never modified.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Iterable, Sequence

# Crate -> transitive crate dependencies (keep in step with Makefile).
CRATE_DEPS: dict[str, set[str]] = {
    "cart": set(),
    "cpu": set(),
    "ppu": {"cart"},
    "apu": set(),
    "nes": {"cart", "cpu", "ppu", "apu"},
    "hash": set(),
    "movie": set(),
    "search": {"hash"},
    "exact": {"cart", "cpu", "ppu", "apu", "nes", "hash", "search"},
    "quick": {"cart", "cpu", "ppu", "apu", "nes"},
    "lift": {"cart", "cpu", "ppu", "apu", "nes", "movie"},
}

# Makefile build target -> crates compiled into that executable.
TARGET_CRATES: dict[str, set[str]] = {
    "apucheck": {"apu"},
    "cpucheck": {"cpu"},
    "cartcheck": {"cart"},
    "ppucheck": {"cart", "ppu"},
    "statecheck": {"cart", "cpu", "ppu", "apu", "nes", "hash", "search"},
    "liftcheck": {"cart", "cpu", "ppu", "apu", "nes", "hash", "movie", "lift"},
    "dev": {"cart", "cpu", "ppu", "apu", "nes", "hash", "movie", "search", "exact", "quick"},
    "fast": {"cart", "cpu", "ppu", "apu", "nes", "hash", "movie", "search", "exact", "quick"},
}

TARGET_OUTPUTS: dict[str, tuple[str, str]] = {
    "dev": ("RATNES", "ratnes-dev"),
    "fast": ("RATNES", "ratnes-fast"),
    "cpucheck": ("CPUCHECK", "cpucheck"),
    "cartcheck": ("CARTCHECK", "cartcheck"),
    "ppucheck": ("PPUCHECK", "ppucheck"),
    "apucheck": ("APUCHECK", "apucheck"),
    "statecheck": ("STATECHECK", "statecheck"),
    "liftcheck": ("LIFTCHECK", "liftcheck"),
}

EXCLUDED_NAMES = {".git", "build", "__pycache__"}
EXCLUDED_PREFIXES = ("bazel-",)
EXCLUDED_SUFFIXES = (".nes",)

PROOF_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"#!\[total\]", "file:#![total]"),
    (r"#\[total\]", "file:#[total]"),
    (r"\bensures\b", "file:ensures"),
    (r"\brequires\b", "file:requires"),
    (r"\bghost\b", "file:ghost"),
    (r"\binvariant\b", "file:invariant"),
)

INT_LIT_RE = re.compile(r"(?<![A-Za-z0-9_])(0[xX][0-9A-Fa-f_]+|\d[\d_]*)(?![A-Za-z0-9_])")
CONST_SCALAR_RE = re.compile(
    r"^\s*(?:pub(?:\([^)]*\))?\s+)?const\s+([A-Za-z_][A-Za-z0-9_]*)\s*:\s*[^=]+=\s*(0[xX][0-9A-Fa-f_]+|\d[\d_]*|true|false)\s*;"
)
CONST_ARRAY_RE = re.compile(
    r"^\s*(?:pub(?:\([^)]*\))?\s+)?const\s+([A-Za-z_][A-Za-z0-9_]*)\s*:\s*\[\s*[^;]+;\s*\d+\s*\]\s*=\s*(.*)$"
)
LET_SCALAR_RE = re.compile(
    r"^\s*let\s+(?:mut\s+)?([A-Za-z_][A-Za-z0-9_]*)(?:\s*:\s*[^=]+)?\s*=\s*(0[xX][0-9A-Fa-f_]+|\d[\d_]*|true|false)\s*;"
)
IF_ELSE_INT_RE = re.compile(
    r"^(.*?)\bif\s+([^{]+?)\s*\{\s*(0[xX][0-9A-Fa-f_]+|\d[\d_]*)\s*\}\s*else\s*\{\s*(0[xX][0-9A-Fa-f_]+|\d[\d_]*)\s*\}(.*)$"
)
MATCH_ARM_INT_RE = re.compile(r"^\s*(0[xX][0-9A-Fa-f_]+|\d[\d_]*)\s*=>")
RANGE_RE = re.compile(
    r"\b([A-Za-z_][A-Za-z0-9_.]*)\s*>=\s*(0[xX][0-9A-Fa-f_]+|\d[\d_]*)\s*&&\s*\1\s*<=\s*(0[xX][0-9A-Fa-f_]+|\d[\d_]*)"
)
CMP_INT_RE = re.compile(
    r"\b([A-Za-z_][A-Za-z0-9_.]*)\s*(==|!=|>=|<=|>|<)\s*(0[xX][0-9A-Fa-f_]+|\d[\d_]*)"
)
BOOL_ASSIGN_RE = re.compile(r"^\s*(\*?[A-Za-z_][A-Za-z0-9_.]*)\s*=\s*(true|false)\s*;")
FIELD_INIT_RE = re.compile(
    r"([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(0[xX][0-9A-Fa-f_]+|\d[\d_]*|true|false)\b"
)
FIELD_DECL_RE = re.compile(
    r"^\s*(?:pub(?:\([^)]*\))?\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*:\s*([A-Za-z0-9_<>\[\],\s]+),?\s*$"
)
REGION_ARM_RE = re.compile(r"^\s*(Region::[A-Za-z0-9_]+)\s*=>")
COMMENT_RE = re.compile(r"^\s*(///|//!|//|--)")


@dataclass(frozen=True)
class Site:
    index: int
    file: str
    comment_line: int
    line: int
    constant: str
    value: str
    kind: str
    code_line: str
    comment: str
    has_proofs: bool
    proof_reasons: tuple[str, ...] = ()
    extra_line: int | None = None
    extra_text: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "index": self.index,
            "file": self.file,
            "comment_line": self.comment_line,
            "line": self.line,
            "constant": self.constant,
            "value": self.value,
            "kind": self.kind,
            "has_proofs": self.has_proofs,
            "proof_reasons": list(self.proof_reasons),
            "code_line": self.code_line.strip(),
            "comment": self.comment,
        }


@dataclass(frozen=True)
class Mutant:
    site: Site
    label: str
    line: int
    old_text: str
    new_text: str


@dataclass
class MutantResult:
    mutant: Mutant
    status: str
    killed_by: list[str] = field(default_factory=list)
    broken_proofs: list[str] = field(default_factory=list)
    duration_s: float = 0.0
    detail: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "file": self.mutant.site.file,
            "line": self.mutant.line,
            "constant": self.mutant.site.constant,
            "current_value": self.mutant.site.value,
            "mutant": self.mutant.label,
            "status": self.status,
            "killed_by": self.killed_by,
            "broken_proofs": self.broken_proofs,
            "duration_s": round(self.duration_s, 3),
            "detail": self.detail,
        }


def strip_code_comments(text: str) -> str:
    """Remove // line comments and double-quoted string contents."""
    out_lines: list[str] = []
    for line in text.splitlines():
        out: list[str] = []
        i = 0
        n = len(line)
        in_str = False
        while i < n:
            ch = line[i]
            if in_str:
                if ch == "\\" and i + 1 < n:
                    i += 2
                    continue
                if ch == '"':
                    in_str = False
                    out.append('"')
                i += 1
                continue
            if ch == "/" and i + 1 < n and line[i + 1] == "/":
                break
            if ch == '"':
                in_str = True
                out.append('"')
                i += 1
                continue
            out.append(ch)
            i += 1
        out_lines.append("".join(out))
    return "\n".join(out_lines)


def detect_proofs(file_path: Path, repo_root: Path) -> tuple[str, ...]:
    """Return proof-indicator reasons for a file, empty tuple if unproved."""
    reasons: list[str] = []
    if file_path.suffix == ".antt":
        reasons.append("antt-file")
        return tuple(reasons)

    try:
        raw = file_path.read_text(encoding="utf-8")
    except OSError:
        return tuple(reasons)

    stripped = strip_code_comments(raw)
    for pattern, label in PROOF_PATTERNS:
        if re.search(pattern, stripped):
            reasons.append(label)

    try:
        rel = file_path.resolve().relative_to(repo_root.resolve())
    except ValueError:
        rel = None
    if rel is not None and len(rel.parts) >= 3 and rel.parts[0] == "crates":
        crate_dir = repo_root / "crates" / rel.parts[1]
        lib_rt = crate_dir / "src" / "lib.rt"
        if lib_rt.is_file():
            try:
                lib_stripped = strip_code_comments(lib_rt.read_text(encoding="utf-8"))
                if re.search(r"#!\[total\]", lib_stripped):
                    reasons.append(f"crate:{rel.parts[1]}:#![total]")
            except OSError:
                pass
        proofs_dir = crate_dir / "proofs"
        if proofs_dir.is_dir() and any(proofs_dir.glob("*.antt")):
            reasons.append(f"crate:{rel.parts[1]}:proofs/")

    dedup: list[str] = []
    for r in reasons:
        if r not in dedup:
            dedup.append(r)
    return tuple(dedup)


def parse_int_literal(tok: str) -> tuple[int, str, int, bool]:
    """Parse decimal/hex integer literal preserving style info.

    Returns (value, style, hex_digits, has_underscores).
    style is one of: 'dec', 'hex_lower', 'hex_upper'.
    """
    has_underscores = "_" in tok
    if tok.startswith(("0x", "0X")):
        digits = tok[2:].replace("_", "")
        style = "hex_upper" if any(c in "ABCDEF" for c in digits) else "hex_lower"
        return int(digits, 16), style, len(digits), has_underscores
    return int(tok.replace("_", ""), 10), "dec", 0, has_underscores


def format_int_literal(value: int, style: str, hex_digits: int, has_underscores: bool) -> str:
    """Format an integer back using the original literal's style."""
    if style == "hex_upper":
        return f"0x{value:0{hex_digits}X}"
    if style == "hex_lower":
        return f"0x{value:0{hex_digits}x}"
    if has_underscores and value >= 1000:
        return f"{value:_d}"
    return str(value)


def _strip_comment_prefix(line: str) -> str:
    return re.sub(r"^\s*(///|//!|//|--)\s?", "", line).strip()


def _parse_code_site(
    lines: list[str],
    code_idx: int,
    fallback_name: str,
) -> tuple[int, str, str, str, int | None, str]:
    """Extract (line_no, constant, value, kind, extra_line, extra_text)."""
    line_no = code_idx + 1
    raw = lines[code_idx]
    code = strip_code_comments(raw).strip()

    m = CONST_SCALAR_RE.match(raw)
    if m:
        name, val = m.group(1), m.group(2)
        kind = "const_bool" if val in ("true", "false") else "const_int"
        return line_no, name, val, kind, None, ""

    m = CONST_ARRAY_RE.match(raw)
    if m:
        name, rest = m.group(1), m.group(2).strip()
        if "]" in rest:
            val = rest.split("]", 1)[0] + "]"
            return line_no, name, val.strip(), "const_array", None, ""
        # Scan a few lines forward for single-row element list before closing `]`.
        for offset in range(1, min(6, len(lines) - code_idx)):
            cand = lines[code_idx + offset]
            stripped = strip_code_comments(cand).strip()
            if not stripped:
                continue
            if INT_LIT_RE.search(stripped):
                elems = stripped.rstrip("];,").strip()
                return line_no + offset, name, f"[{elems}]", "const_array", line_no, raw
            if "]" in stripped:
                break
        return line_no, name, rest, "const_array", None, ""

    m = IF_ELSE_INT_RE.match(code)
    if m:
        lhs = m.group(1).strip().rstrip("=").strip()
        lhs_name = lhs.split()[-1] if lhs else fallback_name
        a, b = m.group(3), m.group(4)
        return line_no, lhs_name, f"{a}/{b}", "if_else_pair", None, ""

    m = LET_SCALAR_RE.match(raw)
    if m:
        name, val = m.group(1), m.group(2)
        kind = "const_bool" if val in ("true", "false") else "const_int"
        return line_no, name, val, kind, None, ""

    m = MATCH_ARM_INT_RE.match(code)
    if m:
        return line_no, fallback_name or f"arm_{m.group(1)}", m.group(1), "match_arm", None, ""

    m = RANGE_RE.search(code)
    if m:
        return line_no, m.group(1), f"{m.group(2)}..={m.group(3)}", "range_bounds", None, ""

    m = CMP_INT_RE.search(code)
    if m:
        # Prefer naming `let name = var == N;` after `name` if present.
        assign_m = re.match(r"^\s*let\s+(?:mut\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", code)
        name = assign_m.group(1) if assign_m else m.group(1)
        return line_no, name, f"{m.group(2)} {m.group(3)}", "comparison", None, ""

    m = BOOL_ASSIGN_RE.match(code)
    if m:
        return line_no, m.group(1), m.group(2), "bool_assign", None, ""

    m = REGION_ARM_RE.match(code)
    if m:
        return line_no, m.group(1), "struct", "expr", None, ""

    # Field initializer with literal on its own line (e.g. `control: 0x0C,`).
    if re.match(r"^\s*[A-Za-z_][A-Za-z0-9_]*\s*:\s*(?:0[xX][0-9A-Fa-f_]+|\d[\d_]*|true|false)\s*,?\s*$", code):
        fm = FIELD_INIT_RE.search(code)
        if fm:
            return line_no, fm.group(1), fm.group(2), "field_init", None, ""

    m = FIELD_DECL_RE.match(code)
    if m:
        return line_no, m.group(1), m.group(2).strip(), "field_decl", None, ""

    return line_no, fallback_name or "-", code[:60] if code else "-", "expr", None, ""


def _guess_name_from_comment(comment: str) -> str:
    m = re.search(r"`([A-Za-z_][A-Za-z0-9_.:]*)`", comment)
    if m:
        return m.group(1)
    return ""


def scan_file(file_path: Path, repo_root: Path, start_index: int = 1) -> list[Site]:
    """Find every UNPINNED site in a single source or spec file."""
    rel = file_path.resolve().relative_to(repo_root.resolve()).as_posix()
    lines = file_path.read_text(encoding="utf-8").splitlines()
    proof_reasons = detect_proofs(file_path, repo_root)
    has_proofs = bool(proof_reasons)
    is_antt = file_path.suffix == ".antt"

    sites: list[Site] = []
    seen_targets: set[tuple[str, int, str]] = set()
    idx = start_index
    for i, line in enumerate(lines):
        if "UNPINNED" not in line:
            continue
        comment_line = i + 1
        comment_text = _strip_comment_prefix(line)
        fallback_name = _guess_name_from_comment(comment_text)

        if is_antt:
            sites.append(
                Site(
                    index=idx,
                    file=rel,
                    comment_line=comment_line,
                    line=comment_line,
                    constant=fallback_name or "spec",
                    value="-",
                    kind="spec",
                    code_line=line,
                    comment=comment_text,
                    has_proofs=True,
                    proof_reasons=proof_reasons,
                )
            )
            idx += 1
            continue

        is_comment_line = bool(COMMENT_RE.match(line))
        if is_comment_line:
            j = i + 1
            block = [comment_text]
            while j < len(lines) and COMMENT_RE.match(lines[j]):
                block.append(_strip_comment_prefix(lines[j]))
                j += 1
            full_comment = " ".join(part for part in block if part)
            if j < len(lines) and lines[j].strip():
                lno, name, val, kind, extra_line, extra_text = _parse_code_site(
                    lines, j, fallback_name
                )
                key = (rel, lno, name)
                if key in seen_targets:
                    continue
                seen_targets.add(key)
                sites.append(
                    Site(
                        index=idx,
                        file=rel,
                        comment_line=comment_line,
                        line=lno,
                        constant=name,
                        value=val,
                        kind=kind,
                        code_line=lines[lno - 1],
                        comment=full_comment,
                        has_proofs=has_proofs,
                        proof_reasons=proof_reasons,
                        extra_line=extra_line,
                        extra_text=extra_text,
                    )
                )
            else:
                sites.append(
                    Site(
                        index=idx,
                        file=rel,
                        comment_line=comment_line,
                        line=comment_line,
                        constant=fallback_name or "-",
                        value="-",
                        kind="note",
                        code_line=line,
                        comment=full_comment,
                        has_proofs=has_proofs,
                        proof_reasons=proof_reasons,
                    )
                )
        else:
            lno, name, val, kind, extra_line, extra_text = _parse_code_site(
                lines, i, fallback_name
            )
            sites.append(
                Site(
                    index=idx,
                    file=rel,
                    comment_line=comment_line,
                    line=lno,
                    constant=name,
                    value=val,
                    kind=kind,
                    code_line=lines[lno - 1],
                    comment=comment_text,
                    has_proofs=has_proofs,
                    proof_reasons=proof_reasons,
                    extra_line=extra_line,
                    extra_text=extra_text,
                )
            )
        idx += 1
    return sites


def scan_sites(repo_root: Path, scan_dir: str = "crates") -> list[Site]:
    """Scan all .rt and .antt files under `repo_root/scan_dir` for UNPINNED."""
    base = repo_root / scan_dir
    if not base.exists():
        return []
    sites: list[Site] = []
    paths: list[Path] = []
    for root, dirs, files in os.walk(base):
        dirs[:] = sorted(
            d for d in dirs if d not in EXCLUDED_NAMES and not d.startswith(EXCLUDED_PREFIXES)
        )
        for fname in sorted(files):
            if fname.endswith((".rt", ".antt")):
                paths.append(Path(root) / fname)
    for path in sorted(paths):
        sites.extend(scan_file(path, repo_root, start_index=len(sites) + 1))
    return sites


def make_site_for_target(repo_root: Path, file_rel: str, line_no: int, name: str = "") -> Site:
    """Create a Site directly for an explicit file:line[:NAME] target."""
    path = repo_root / file_rel
    if not path.is_file():
        raise FileNotFoundError(f"target file not found: {file_rel}")
    lines = path.read_text(encoding="utf-8").splitlines()
    if line_no < 1 or line_no > len(lines):
        raise ValueError(f"line {line_no} out of range for {file_rel} (1..{len(lines)})")
    proof_reasons = detect_proofs(path, repo_root)
    raw = lines[line_no - 1]
    if name:
        fm = re.search(
            rf"\b{re.escape(name)}\s*:\s*(0[xX][0-9A-Fa-f_]+|\d[\d_]*|true|false)\b",
            raw,
        )
        if fm:
            val = fm.group(1)
            kind = "const_bool" if val in ("true", "false") else "field_init"
            return Site(
                index=0,
                file=Path(file_rel).as_posix(),
                comment_line=line_no,
                line=line_no,
                constant=name,
                value=val,
                kind=kind,
                code_line=raw,
                comment="",
                has_proofs=bool(proof_reasons),
                proof_reasons=proof_reasons,
            )
    lno, parsed_name, val, kind, extra_line, extra_text = _parse_code_site(
        lines, line_no - 1, name
    )
    return Site(
        index=0,
        file=Path(file_rel).as_posix(),
        comment_line=line_no,
        line=lno,
        constant=name or parsed_name,
        value=val,
        kind=kind,
        code_line=lines[lno - 1],
        comment="",
        has_proofs=bool(proof_reasons),
        proof_reasons=proof_reasons,
        extra_line=extra_line,
        extra_text=extra_text,
    )


def _replace_span(text: str, start: int, end: int, repl: str) -> str:
    return text[:start] + repl + text[end:]


def _int_neighbors(tok: str, deltas: Sequence[int] = (-1, 1)) -> list[tuple[str, str]]:
    """Return [(label, formatted_new_tok), ...] for each delta."""
    val, style, digits, underscores = parse_int_literal(tok)
    out: list[tuple[str, str]] = []
    for d in deltas:
        nv_int = val + d
        if nv_int < 0:
            continue
        nv = format_int_literal(nv_int, style, digits, underscores)
        out.append((nv, nv))
    return out


def generate_mutants(
    site: Site,
    alts: Sequence[str] | None = None,
    alt_exprs: Sequence[tuple[str, str]] | None = None,
    array_indices: Sequence[int] | None = None,
    all_elements: bool = False,
    deltas: Sequence[int] = (-1, 1),
) -> list[Mutant]:
    """Generate Mutant edits for a single Site."""
    raw = site.code_line
    mutants: list[Mutant] = []

    if alt_exprs:
        for old, new in alt_exprs:
            if old not in raw:
                raise ValueError(f"{site.file}:{site.line}: pattern {old!r} not found in line: {raw!r}")
            mutants.append(
                Mutant(
                    site=site,
                    label=f"{old}->{new}",
                    line=site.line,
                    old_text=raw,
                    new_text=raw.replace(old, new, 1),
                )
            )
        return mutants

    if site.kind == "const_int":
        m = CONST_SCALAR_RE.match(raw) or LET_SCALAR_RE.match(raw)
        if not m:
            return []
        s, e = m.span(2)
        tok = m.group(2)
        pairs = [(a, a) for a in alts] if alts else _int_neighbors(tok, deltas)
        for label, repl in pairs:
            mutants.append(Mutant(site, label, site.line, raw, _replace_span(raw, s, e, repl)))
        return mutants

    if site.kind in ("const_bool", "bool_assign"):
        m = CONST_SCALAR_RE.match(raw) or LET_SCALAR_RE.match(raw) or BOOL_ASSIGN_RE.match(raw)
        if not m:
            fm = re.search(rf"\b{re.escape(site.constant)}\s*:\s*(true|false)\b", raw)
            if not fm:
                return []
            s, e = fm.span(1)
            tok = fm.group(1)
        else:
            s, e = m.span(2)
            tok = m.group(2)
        values = list(alts) if alts else ["false" if tok == "true" else "true"]
        for repl in values:
            mutants.append(Mutant(site, repl, site.line, raw, _replace_span(raw, s, e, repl)))
        return mutants

    if site.kind == "if_else_pair":
        m = IF_ELSE_INT_RE.match(raw)
        if not m:
            return []
        s1, e1 = m.span(3)
        s2, e2 = m.span(4)
        a_tok, b_tok = m.group(3), m.group(4)
        pairs_ab: list[tuple[str, str]] = []
        if alts:
            for item in alts:
                if "/" not in item:
                    raise ValueError(f"if_else_pair alternative must look like A/B, got {item!r}")
                pa, pb = item.split("/", 1)
                pairs_ab.append((pa.strip(), pb.strip()))
        else:
            a_val, a_style, a_dig, a_us = parse_int_literal(a_tok)
            b_val, b_style, b_dig, b_us = parse_int_literal(b_tok)
            for d in deltas:
                if a_val + d >= 0 and b_val + d >= 0:
                    pairs_ab.append((
                        format_int_literal(a_val + d, a_style, a_dig, a_us),
                        format_int_literal(b_val + d, b_style, b_dig, b_us),
                    ))
        for na, nb in pairs_ab:
            # Replace second span first so first span offsets remain valid.
            line_new = _replace_span(raw, s2, e2, nb)
            line_new = _replace_span(line_new, s1, e1, na)
            mutants.append(Mutant(site, f"{na}/{nb}", site.line, raw, line_new))
        return mutants

    if site.kind == "match_arm":
        m = MATCH_ARM_INT_RE.match(raw)
        if not m:
            return []
        s, e = m.span(1)
        tok = m.group(1)
        pairs = [(a, a) for a in alts] if alts else _int_neighbors(tok, deltas)
        for label, repl in pairs:
            mutants.append(Mutant(site, label, site.line, raw, _replace_span(raw, s, e, repl)))
        return mutants

    if site.kind == "range_bounds":
        m = RANGE_RE.search(raw)
        if not m:
            return []
        s1, e1 = m.span(2)
        s2, e2 = m.span(3)
        lo_tok, hi_tok = m.group(2), m.group(3)
        if alts:
            for item in alts:
                if "..=" in item:
                    nlo, nhi = item.split("..=", 1)
                    line_new = _replace_span(raw, s2, e2, nhi.strip())
                    line_new = _replace_span(line_new, s1, e1, nlo.strip())
                    mutants.append(Mutant(site, item, site.line, raw, line_new))
                elif item.startswith("lo="):
                    val = item[3:].strip()
                    mutants.append(Mutant(site, item, site.line, raw, _replace_span(raw, s1, e1, val)))
                elif item.startswith("hi="):
                    val = item[3:].strip()
                    mutants.append(Mutant(site, item, site.line, raw, _replace_span(raw, s2, e2, val)))
                else:
                    raise ValueError(f"range_bounds alt must be LO..=HI, lo=N, or hi=N: {item!r}")
            return mutants
        for label, repl in _int_neighbors(lo_tok, deltas):
            mutants.append(Mutant(site, f"lo={label}", site.line, raw, _replace_span(raw, s1, e1, repl)))
        for label, repl in _int_neighbors(hi_tok, deltas):
            mutants.append(Mutant(site, f"hi={label}", site.line, raw, _replace_span(raw, s2, e2, repl)))
        return mutants

    if site.kind == "comparison":
        m = CMP_INT_RE.search(raw)
        if not m:
            return []
        s, e = m.span(3)
        tok = m.group(3)
        pairs = [(a, a) for a in alts] if alts else _int_neighbors(tok, deltas)
        for label, repl in pairs:
            mutants.append(Mutant(site, label, site.line, raw, _replace_span(raw, s, e, repl)))
        return mutants

    if site.kind == "field_init":
        m = re.search(
            rf"\b{re.escape(site.constant)}\s*:\s*(0[xX][0-9A-Fa-f_]+|\d[\d_]*|true|false)\b",
            raw,
        )
        if not m:
            return []
        s, e = m.span(1)
        tok = m.group(1)
        if tok in ("true", "false"):
            values = list(alts) if alts else ["false" if tok == "true" else "true"]
            for repl in values:
                mutants.append(Mutant(site, repl, site.line, raw, _replace_span(raw, s, e, repl)))
        else:
            pairs = [(a, a) for a in alts] if alts else _int_neighbors(tok, deltas)
            for label, repl in pairs:
                mutants.append(Mutant(site, label, site.line, raw, _replace_span(raw, s, e, repl)))
        return mutants

    if site.kind == "const_array":
        code_only = strip_code_comments(raw)
        matches = list(INT_LIT_RE.finditer(code_only))
        # If the array is on the same line as `const NAME: [T; N] = [ ... ]`,
        # skip literals inside the type/declaration before `= [`.
        if "=" in code_only:
            eq_pos = code_only.index("=")
            matches = [m for m in matches if m.start() > eq_pos]
        if not matches:
            return []
        if array_indices is not None:
            chosen = [i for i in array_indices if 0 <= i < len(matches)]
        elif all_elements:
            chosen = list(range(len(matches)))
        else:
            mid = len(matches) // 2
            chosen = sorted({0, mid, len(matches) - 1})
        for elem_idx in chosen:
            m = matches[elem_idx]
            s, e = m.span(1)
            tok = m.group(1)
            pairs = [(a, a) for a in alts] if alts else _int_neighbors(tok, deltas)
            for label, repl in pairs:
                mutants.append(
                    Mutant(
                        site=site,
                        label=f"[{elem_idx}]={label}",
                        line=site.line,
                        old_text=raw,
                        new_text=_replace_span(raw, s, e, repl),
                    )
                )
        return mutants

    return []


def select_sites(sites: Sequence[Site], selectors: Sequence[str]) -> list[Site]:
    """Match sites by index, file:line, file:comment_line, file, or constant name."""
    selected: list[Site] = []
    seen: set[tuple[str, int, int]] = set()
    for sel in selectors:
        matched: list[Site] = []
        if sel.isdigit():
            target_idx = int(sel)
            matched = [s for s in sites if s.index == target_idx]
        elif ":" in sel:
            fpart, lpart = sel.rsplit(":", 1)
            fpart = Path(fpart).as_posix()
            if lpart.isdigit():
                lno = int(lpart)
                matched = [
                    s for s in sites
                    if s.file == fpart and (s.line == lno or s.comment_line == lno)
                ]
            else:
                matched = [s for s in sites if s.file == fpart and s.constant == lpart]
        else:
            matched = [
                s for s in sites
                if s.constant == sel or s.file == sel or s.file.endswith("/" + sel)
            ]
        if not matched:
            raise ValueError(f"selector matched no UNPINNED site: {sel!r}")
        for s in matched:
            key = (s.file, s.line, s.comment_line)
            if key not in seen:
                seen.add(key)
                selected.append(s)
    return selected


def load_manifest(
    repo_root: Path,
    manifest_path: Path,
) -> list[tuple[Site, list[Mutant]]]:
    """Load explicit mutation specs from a JSON manifest file."""
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("manifest must be a JSON array of target objects")
    out: list[tuple[Site, list[Mutant]]] = []
    for entry in data:
        file_rel = entry["file"]
        line_no = int(entry["line"])
        name = entry.get("name", "")
        site = make_site_for_target(repo_root, file_rel, line_no, name=name)
        mutants: list[Mutant] = []
        if "mutants" in entry:
            for mdef in entry["mutants"]:
                old = mdef["old"]
                new = mdef["new"]
                if old not in site.code_line:
                    raise ValueError(
                        f"{file_rel}:{line_no}: manifest old text {old!r} not found in line"
                    )
                label = mdef.get("label", f"{old}->{new}")
                mutants.append(
                    Mutant(site, label, site.line, site.code_line, site.code_line.replace(old, new, 1))
                )
        else:
            if "kind" in entry:
                site = Site(
                    index=site.index,
                    file=site.file,
                    comment_line=site.comment_line,
                    line=site.line,
                    constant=site.constant,
                    value=site.value,
                    kind=entry["kind"],
                    code_line=site.code_line,
                    comment=site.comment,
                    has_proofs=site.has_proofs,
                    proof_reasons=site.proof_reasons,
                    extra_line=site.extra_line,
                    extra_text=site.extra_text,
                )
            alts = entry.get("alts")
            deltas = tuple(int(d) for d in entry.get("deltas", (-1, 1)))
            mutants = generate_mutants(
                site,
                alts=alts,
                array_indices=entry.get("array_indices"),
                all_elements=bool(entry.get("all_elements", False)),
                deltas=deltas,
            )
        out.append((site, mutants))
    return out


def default_work_dir() -> Path:
    """Use /work/unpin when /work exists and is writable (sandbox), else tempdir."""
    work_root = Path("/work")
    if work_root.is_dir() and os.access(work_root, os.W_OK):
        return work_root / "unpin"
    return Path(tempfile.mkdtemp(prefix="ratnes_unpin_"))


def copy_source_tree(src_root: Path, dst_root: Path) -> None:
    """Copy source tree into dst_root, excluding VCS, build outputs, and ROMs."""
    if dst_root.exists():
        shutil.rmtree(dst_root)
    dst_root.mkdir(parents=True, exist_ok=True)
    for root, dirs, files in os.walk(src_root):
        rel_root = Path(root).relative_to(src_root)
        dirs[:] = sorted(
            d for d in dirs
            if d not in EXCLUDED_NAMES and not d.startswith(EXCLUDED_PREFIXES)
        )
        target_dir = dst_root / rel_root
        target_dir.mkdir(parents=True, exist_ok=True)
        for fname in sorted(files):
            if fname.endswith(EXCLUDED_SUFFIXES):
                continue
            src_file = Path(root) / fname
            if src_file.is_symlink():
                continue
            shutil.copy2(src_file, target_dir / fname)


def infer_crate(file_rel: str) -> str | None:
    parts = Path(file_rel).parts
    if len(parts) >= 2 and parts[0] == "crates":
        return parts[1]
    return None


def affected_crates(crate: str) -> set[str]:
    """Return `crate` plus every crate that transitively depends on it."""
    hit = {crate}
    changed = True
    while changed:
        changed = False
        for name, deps in CRATE_DEPS.items():
            if name not in hit and (deps & hit):
                hit.add(name)
                changed = True
    return hit


def infer_build_targets(tests: Sequence[str]) -> list[str]:
    """Pick minimal Makefile targets covering the requested test files."""
    if not tests:
        return ["dev"]
    targets: list[str] = []
    def add(t: str) -> None:
        if t not in targets:
            targets.append(t)
    for spec in tests:
        low = spec.lower()
        if "pin_apu" in low or "test_apu" in low:
            add("apucheck")
        elif "pin_ppu" in low or "test_ppu" in low:
            add("ppucheck")
        elif "test_cpu" in low:
            add("cpucheck")
        elif "test_cart" in low or "test_board" in low:
            add("cartcheck")
        elif "test_state" in low:
            add("statecheck")
        elif "test_lift" in low:
            add("liftcheck")
        else:
            add("dev")
    return targets


def targets_needing_rebuild(targets: Sequence[str], file_rel: str) -> list[str]:
    crate = infer_crate(file_rel)
    if crate is None:
        return list(targets)
    dirty = affected_crates(crate)
    return [t for t in targets if t not in TARGET_CRATES or bool(TARGET_CRATES[t] & dirty)]


def parse_unittest_failures(output: str) -> list[str]:
    """Extract failing/erroring test identifiers from Python unittest output."""
    found: list[str] = []
    for line in output.splitlines():
        m = re.match(r"^(?:FAIL|ERROR):\s+(.+?)\s*$", line)
        if m:
            ident = m.group(1).strip()
            if ident not in found:
                found.append(ident)
    return found


def parse_proof_failures(output: str) -> list[str]:
    """Extract broken proof goal/obligation names from prover output."""
    found: list[str] = []
    patterns = (
        re.compile(r"(?:could not prove|failed to prove|unproved goal|open goal)[:\s]+([^\s,;:]+)", re.I),
        re.compile(r"\bgoal\s+([A-Za-z0-9_.:-]+)\s*:", re.I),
        re.compile(r"\b(needs\.[A-Za-z0-9_.-]+)\b"),
        re.compile(r"\b([A-Za-z0-9_]+-returns-clause-[A-Za-z0-9_-]+)\b"),
        re.compile(r"(crates/[A-Za-z0-9_./-]+\.antt:\d+)"),
    )
    for line in output.splitlines():
        for pat in patterns:
            for m in pat.finditer(line):
                name = m.group(1).strip()
                if name and name not in found:
                    found.append(name)
    return found


def _tail_line(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return lines[-1][:140] if lines else ""


def _resolve_unittest_args(tests: Sequence[str], src_dir: Path) -> list[str]:
    """Convert test file paths or dotted names to `python3 -m unittest` args."""
    args: list[str] = []
    for t in tests:
        if t.endswith(".py"):
            rel = Path(t)
            if rel.parts and rel.parts[0] == "tests":
                mod = ".".join(rel.with_suffix("").parts[1:])
                args.append(mod)
            else:
                args.append(t)
        elif t.startswith("tests."):
            args.append(t[len("tests."):])
        else:
            args.append(t)
    return args


def _build_env(base_env: dict[str, str], out_dir: Path, src_dir: Path) -> dict[str, str]:
    env = dict(base_env)
    for target, (var, exe) in TARGET_OUTPUTS.items():
        candidate = out_dir / exe
        if candidate.exists():
            env[var] = str(candidate)
    # Also ensure unittest imports resolve against the mutated/working copy's tests dir.
    tests_dir = str(src_dir / "tests")
    old_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{tests_dir}:{old_pp}" if old_pp else tests_dir
    return env


def _run_shell(cmd: str, cwd: Path, env: dict[str, str], timeout: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["sh", "-c", cmd],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _run_build(
    src_dir: Path,
    out_dir: Path,
    targets: Sequence[str],
    build_cmd: str | None,
    rattle_path: str,
    timeout: int,
) -> tuple[bool, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    if build_cmd:
        cmd = build_cmd.format(src=str(src_dir), out=str(out_dir), targets=" ".join(targets))
        res = _run_shell(cmd, src_dir, dict(os.environ), timeout)
    else:
        cmd_list = ["make", f"OUT={out_dir}", f"RATTLE={rattle_path}", *targets]
        res = subprocess.run(
            cmd_list,
            cwd=str(src_dir),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    if res.returncode == 0:
        return True, ""
    combined = (res.stdout or "") + "\n" + (res.stderr or "")
    return False, _tail_line(combined) or f"build exit {res.returncode}"


def _run_tests(
    src_dir: Path,
    out_dir: Path,
    tests: Sequence[str],
    test_cmd: str | None,
    timeout: int,
) -> tuple[bool, list[str], str]:
    env = _build_env(dict(os.environ), out_dir, src_dir)
    if test_cmd:
        cmd = test_cmd.format(src=str(src_dir), out=str(out_dir))
        res = _run_shell(cmd, src_dir, env, timeout)
    else:
        uargs = _resolve_unittest_args(tests, src_dir)
        cmd_list = [sys.executable, "-B", "-m", "unittest", *uargs]
        res = subprocess.run(
            cmd_list,
            cwd=str(src_dir / "tests") if (src_dir / "tests").is_dir() else str(src_dir),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    combined = (res.stdout or "") + "\n" + (res.stderr or "")
    if res.returncode == 0:
        return True, [], ""
    fails = parse_unittest_failures(combined)
    if not fails:
        detail = _tail_line(combined) or f"test exit {res.returncode}"
        return False, [], detail
    return False, fails, ""


def _run_prover(
    src_dir: Path,
    out_dir: Path,
    mutant: Mutant,
    prover_cmd: str | None,
    timeout: int,
) -> tuple[str, list[str], str]:
    crate = infer_crate(mutant.site.file) or ""
    if prover_cmd:
        cmd = prover_cmd.format(src=str(src_dir), out=str(out_dir), crate=crate, file=mutant.site.file)
        res = _run_shell(cmd, src_dir, dict(os.environ), timeout)
    else:
        bazel = shutil.which("bazel")
        if not bazel:
            raise RuntimeError(
                "no prover available (bazel not found on PATH); pass --prover-cmd to check proofs "
                "or run via tools/prove.sh"
            )
        target = f"//crates/{crate}" if crate else "//:ratnes"
        res = subprocess.run(
            [bazel, "build", target],
            cwd=str(src_dir),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    combined = (res.stdout or "") + "\n" + (res.stderr or "")
    if res.returncode == 0:
        return "PROVED", [], ""
    broken = parse_proof_failures(combined)
    if broken:
        return "PROOF_BROKEN", broken, ""
    return "PROOF_ERROR", [], _tail_line(combined) or f"prover exit {res.returncode}"


def apply_line_edit(path: Path, line_no: int, old_text: str, new_text: str) -> None:
    raw = path.read_text(encoding="utf-8")
    ends_nl = raw.endswith("\n")
    lines = raw.splitlines()
    if line_no < 1 or line_no > len(lines):
        raise ValueError(f"{path}: line {line_no} out of range")
    if lines[line_no - 1] != old_text:
        raise ValueError(
            f"{path}:{line_no}: line mismatch (expected {old_text!r}, got {lines[line_no - 1]!r})"
        )
    lines[line_no - 1] = new_text
    path.write_text("\n".join(lines) + ("\n" if ends_nl else ""), encoding="utf-8")


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_batch(
    repo_root: Path,
    mutants: Sequence[Mutant],
    *,
    work_dir: Path,
    tests: Sequence[str],
    targets: Sequence[str],
    proof_mode: bool,
    build_cmd: str | None = None,
    test_cmd: str | None = None,
    prover_cmd: str | None = None,
    rattle_path: str = "/rattle/rattle",
    timeout: int = 300,
    run_baseline: bool = True,
    json_out: Path | None = None,
    progress: bool = False,
) -> list[MutantResult]:
    """Copy source tree under work_dir, run all mutants in one batch, return results."""
    resolved_root = repo_root.resolve()
    resolved_work = work_dir.resolve()
    try:
        resolved_work.relative_to(resolved_root)
    except ValueError:
        pass
    else:
        raise ValueError(f"work directory {resolved_work} must be outside source tree {resolved_root}")

    src_dir = resolved_work / "src"
    out_dir = resolved_work / "build"
    copy_source_tree(resolved_root, src_dir)

    orig_bytes: dict[str, bytes] = {}
    orig_shas: dict[str, str] = {}
    for m in mutants:
        if m.site.file not in orig_bytes:
            p = resolved_root / m.site.file
            data = p.read_bytes()
            orig_bytes[m.site.file] = data
            orig_shas[m.site.file] = hashlib.sha256(data).hexdigest()

    if not proof_mode:
        if targets or build_cmd:
            ok, err = _run_build(src_dir, out_dir, targets, build_cmd, rattle_path, timeout)
            if not ok:
                raise RuntimeError(f"baseline build failed: {err}")
        if run_baseline and (tests or test_cmd):
            passed, fails, detail = _run_tests(src_dir, out_dir, tests, test_cmd, timeout)
            if not passed:
                what = ", ".join(fails) if fails else detail
                raise RuntimeError(f"baseline tests failed before mutating: {what}")

    results: list[MutantResult] = []
    # Track targets whose compiled binary still reflects a previous mutant's
    # source file after restoration, so switching crates rebuilds them cleanly.
    dirty_targets: set[str] = set()
    total = len(mutants)
    for idx, m in enumerate(mutants, 1):
        t0 = time.monotonic()
        target_path = src_dir / m.site.file
        curr_targets = targets_needing_rebuild(targets, m.site.file) if not build_cmd else list(targets)
        try:
            apply_line_edit(target_path, m.line, m.old_text, m.new_text)
            if proof_mode:
                status, broken, detail = _run_prover(src_dir, out_dir, m, prover_cmd, timeout)
                results.append(
                    MutantResult(
                        mutant=m,
                        status=status,
                        broken_proofs=broken,
                        duration_s=time.monotonic() - t0,
                        detail=detail,
                    )
                )
            else:
                if build_cmd:
                    rebuild = list(targets)
                else:
                    needed = set(curr_targets) | dirty_targets
                    rebuild = [t for t in targets if t in needed]
                if rebuild:
                    ok, berr = _run_build(src_dir, out_dir, rebuild, build_cmd, rattle_path, timeout)
                    if not ok:
                        results.append(
                            MutantResult(
                                mutant=m,
                                status="BUILD_ERROR",
                                duration_s=time.monotonic() - t0,
                                detail=berr,
                            )
                        )
                        continue
                    dirty_targets.difference_update(rebuild)
                passed, fails, detail = _run_tests(src_dir, out_dir, tests, test_cmd, timeout)
                if passed:
                    results.append(
                        MutantResult(
                            mutant=m,
                            status="SURVIVED",
                            duration_s=time.monotonic() - t0,
                        )
                    )
                else:
                    results.append(
                        MutantResult(
                            mutant=m,
                            status="KILLED",
                            killed_by=fails,
                            duration_s=time.monotonic() - t0,
                            detail=detail,
                        )
                    )
        except subprocess.TimeoutExpired:
            results.append(
                MutantResult(
                    mutant=m,
                    status="TIMEOUT",
                    duration_s=time.monotonic() - t0,
                    detail=f"timed out after {timeout}s",
                )
            )
        finally:
            target_path.write_bytes(orig_bytes[m.site.file])
            if not proof_mode and not build_cmd:
                dirty_targets.update(curr_targets)
            if results:
                last = results[-1]
                if progress:
                    print(
                        f"[{idx}/{total}] {m.site.file}:{m.line} {m.site.constant} {m.label} "
                        f"-> {last.status} ({last.duration_s:.1f}s)",
                        file=sys.stderr,
                        flush=True,
                    )
                if json_out is not None:
                    json_out.parent.mkdir(parents=True, exist_ok=True)
                    json_out.write_text(
                        json.dumps([r.to_dict() for r in results], indent=2) + "\n",
                        encoding="utf-8",
                    )

    # Verify original source files were never touched.
    for rel, sha in orig_shas.items():
        if _file_sha256(resolved_root / rel) != sha:
            raise RuntimeError(f"source file unexpectedly changed: {rel}")

    return results


def format_sites_table(sites: Sequence[Site]) -> str:
    if not sites:
        return "No UNPINNED sites found."
    rows: list[tuple[str, str, str, str, str, str]] = []
    for s in sites:
        val = s.value if len(s.value) <= 32 else s.value[:29] + "..."
        proof = "yes" if s.has_proofs else "no"
        rows.append((str(s.index), f"{s.file}:{s.line}", s.constant, val, s.kind, proof))
    headers = ("#", "File:Line", "Constant", "Value", "Kind", "Proofs")
    widths = [len(h) for h in headers]
    for r in rows:
        for i, col in enumerate(r):
            widths[i] = max(widths[i], len(col))
    fmt = "  ".join(f"{{:{w}}}" for w in widths)
    out = [fmt.format(*headers), fmt.format(*("-" * w for w in widths))]
    for r in rows:
        out.append(fmt.format(*r))
    out.append(f"\nTotal: {len(sites)} UNPINNED site(s)")
    return "\n".join(out)


def _short_test_name(name: str) -> str:
    # `test_foo (module.Class.test_foo)` or `test_foo (module.Class) (subtest)`
    m = re.match(r"^([A-Za-z0-9_]+)\s+\(([^)]+)\)", name)
    if m:
        method, owner = m.group(1), m.group(2)
        if owner.endswith("." + method):
            return owner
        return f"{owner}.{method}"
    return name


def format_results_table(results: Sequence[MutantResult], proof_mode: bool = False) -> str:
    if not results:
        return "No mutants run."
    col_name = "Proofs Broken / Detail" if proof_mode else "Killed By / Detail"
    headers = ("File:Line", "Constant", "Mutant", "Status", col_name, "Time")
    rows: list[tuple[str, str, str, str, str, str]] = []
    for r in results:
        loc = f"{r.mutant.site.file}:{r.mutant.line}"
        if proof_mode:
            info = ", ".join(r.broken_proofs) if r.broken_proofs else (r.detail or "-")
        else:
            names: list[str] = []
            for t in r.killed_by:
                s = _short_test_name(t)
                if s not in names:
                    names.append(s)
            info = ", ".join(names) if names else (r.detail or "-")
        rows.append((loc, r.mutant.site.constant, r.mutant.label, r.status, info, f"{r.duration_s:.1f}s"))
    widths = [len(h) for h in headers]
    for row in rows:
        for i, col in enumerate(row):
            widths[i] = max(widths[i], len(col))
    fmt = "  ".join(f"{{:{w}}}" for w in widths)
    lines = [fmt.format(*headers), fmt.format(*("-" * w for w in widths))]
    for row in rows:
        lines.append(fmt.format(*row))
    counts: dict[str, int] = {}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
    summary = ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
    lines.append(f"\nSummary ({len(results)} mutant(s)): {summary}")
    return "\n".join(lines)


def _parse_alt_expr(spec: str) -> tuple[str, str]:
    if "=>" not in spec:
        raise argparse.ArgumentTypeError(f"--alt-expr must be OLD=>NEW, got {spec!r}")
    old, new = spec.split("=>", 1)
    return old, new


def _parse_target(repo_root: Path, spec: str) -> tuple[Site, list[str] | None]:
    # Format: file:line[:NAME][=alt1,alt2,...]
    alts: list[str] | None = None
    body = spec
    if "=" in spec:
        body, alt_str = spec.split("=", 1)
        alts = [a.strip() for a in alt_str.split(",") if a.strip()]
    parts = body.split(":")
    if len(parts) == 2:
        file_rel, line_s = parts
        name = ""
    elif len(parts) == 3:
        file_rel, line_s, name = parts
    else:
        raise ValueError(f"--target must be file:line[:NAME][=a,b], got {spec!r}")
    return make_site_for_target(repo_root, file_rel, int(line_s), name=name), alts


def cmd_list(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    sites = scan_sites(repo_root, scan_dir=args.scan_dir)
    if args.crate:
        crates = set(args.crate)
        sites = [s for s in sites if infer_crate(s.file) in crates]
    if args.file:
        sites = [s for s in sites if any(sub in s.file for sub in args.file)]
    if args.grep:
        pat = re.compile(args.grep, re.I)
        sites = [s for s in sites if pat.search(s.constant) or pat.search(s.comment) or pat.search(s.code_line)]
    if args.json:
        print(json.dumps([s.to_dict() for s in sites], indent=2))
    else:
        print(format_sites_table(sites))
    return 0


def cmd_mutate(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    all_sites = scan_sites(repo_root, scan_dir=args.scan_dir)

    selected_pairs: list[tuple[Site, list[Mutant]]] = []
    alts = [a.strip() for a in args.alts.split(",")] if args.alts else None
    alt_exprs = [_parse_alt_expr(s) for s in (args.alt_expr or ())]
    arr_indices = (
        [int(x.strip()) for x in args.array_indices.split(",") if x.strip()]
        if args.array_indices
        else None
    )

    if args.select:
        for site in select_sites(all_sites, args.select):
            mutants = generate_mutants(
                site,
                alts=alts,
                alt_exprs=alt_exprs or None,
                array_indices=arr_indices,
                all_elements=args.all_elements,
            )
            selected_pairs.append((site, mutants))

    if args.target:
        for tspec in args.target:
            site, talts = _parse_target(repo_root, tspec)
            mutants = generate_mutants(
                site,
                alts=talts if talts is not None else alts,
                alt_exprs=alt_exprs or None,
                array_indices=arr_indices,
                all_elements=args.all_elements,
            )
            selected_pairs.append((site, mutants))

    if args.manifest:
        selected_pairs.extend(load_manifest(repo_root, Path(args.manifest)))

    if not selected_pairs:
        print("unpinned: no targets selected (use --select, --target, or --manifest)", file=sys.stderr)
        return 2

    # Refuse to mutate files that carry proofs unless explicitly asked.
    proved_sites = [s for s, _ in selected_pairs if s.has_proofs]
    if proved_sites and not args.allow_proved and not args.force_unproved:
        print("unpinned: refusing to mutate proof-carrying file(s):", file=sys.stderr)
        seen_files: set[str] = set()
        for s in proved_sites:
            if s.file in seen_files:
                continue
            seen_files.add(s.file)
            print(f"  {s.file} ({', '.join(s.proof_reasons)})", file=sys.stderr)
        print(
            "Pass --allow-proved to report which proofs each mutant breaks (without running tests),\n"
            "or --force-unproved to run an unproved test batch anyway.",
            file=sys.stderr,
        )
        return 2

    proof_mode = bool(args.allow_proved)
    if proof_mode and args.force_unproved:
        print("unpinned: pass only one of --allow-proved or --force-unproved", file=sys.stderr)
        return 2

    if not proof_mode and not args.tests and not args.test_cmd and not args.dry_run:
        print("unpinned: specify --tests or --test-cmd (or --dry-run)", file=sys.stderr)
        return 2

    mutants: list[Mutant] = []
    for site, site_mutants in selected_pairs:
        if not site_mutants:
            print(
                f"unpinned: skipping {site.file}:{site.line} ({site.constant}): "
                f"no automatic mutant for kind={site.kind!r}; pass --target or --alt-expr",
                file=sys.stderr,
            )
        mutants.extend(site_mutants)

    if not mutants:
        print("unpinned: no mutants generated", file=sys.stderr)
        return 2

    if args.dry_run:
        for m in mutants:
            print(f"{m.site.file}:{m.line}  [{m.site.constant}]  {m.label}")
            print(f"  - {m.old_text}")
            print(f"  + {m.new_text}")
        print(f"\nTotal: {len(mutants)} mutant(s) (dry run; no files changed)")
        return 0

    work_dir = Path(args.work) if args.work else default_work_dir()
    if proof_mode:
        targets: list[str] = []
    elif args.build_targets == "auto":
        targets = infer_build_targets(args.tests)
    elif args.build_targets == "none":
        targets = []
    else:
        targets = [t.strip() for t in args.build_targets.split(",") if t.strip()]

    json_out = Path(args.json_out) if args.json_out else None
    try:
        results = run_batch(
            repo_root,
            mutants,
            work_dir=work_dir,
            tests=args.tests,
            targets=targets,
            proof_mode=proof_mode,
            build_cmd=args.build_cmd,
            test_cmd=args.test_cmd,
            prover_cmd=args.prover_cmd,
            rattle_path=args.rattle,
            timeout=args.timeout,
            run_baseline=not args.no_baseline,
            json_out=json_out,
            progress=args.progress,
        )
    except Exception as exc:
        print(f"unpinned: {exc}", file=sys.stderr)
        return 2

    if json_out is not None:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(
            json.dumps([r.to_dict() for r in results], indent=2) + "\n",
            encoding="utf-8",
        )
    print(format_results_table(results, proof_mode=proof_mode))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="unpinned.py",
        description="List UNPINNED sites in crates/ and run batched mutation checks.",
    )
    p.add_argument("--repo-root", default=".", help="repository root (default: .)")
    p.add_argument("--scan-dir", default="crates", help="subdirectory to scan (default: crates)")
    sub = p.add_subparsers(dest="command", required=True)

    pl = sub.add_parser("list", help="list UNPINNED sites")
    pl.add_argument("--crate", action="append", default=[], help="filter by crate name")
    pl.add_argument("--file", action="append", default=[], help="filter by file substring")
    pl.add_argument("--grep", default="", help="regex filter on constant/comment/code")
    pl.add_argument("--json", action="store_true", help="emit JSON")
    pl.set_defaults(func=cmd_list)

    pm = sub.add_parser("mutate", help="build and check mutants in a scratch copy under /work")
    pm.add_argument("--select", action="append", default=[], help="UNPINNED site selector (#, file:line, constant)")
    pm.add_argument("--target", action="append", default=[], help="explicit target file:line[:NAME][=alt1,alt2]")
    pm.add_argument("--manifest", help="JSON manifest of explicit targets and mutants")
    pm.add_argument("--alts", help="comma-separated alternative values for selected targets")
    pm.add_argument("--alt-expr", action="append", default=[], help="explicit OLD=>NEW replacement on selected line")
    pm.add_argument("--array-indices", help="comma-separated element indices for const arrays")
    pm.add_argument("--all-elements", action="store_true", help="mutate every element of const arrays")
    pm.add_argument("--tests", nargs="*", default=[], help="unittest test files or dotted names")
    pm.add_argument("--build-targets", default="auto", help="make targets (auto, none, or comma-separated)")
    pm.add_argument("--build-cmd", help="custom build command ({src}, {out}, {targets})")
    pm.add_argument("--test-cmd", help="custom test command ({src}, {out})")
    pm.add_argument("--prover-cmd", help="custom prover command ({src}, {out}, {crate}, {file})")
    pm.add_argument("--rattle", default="/rattle/rattle", help="RATTLE path passed to make")
    pm.add_argument("--work", help="scratch work dir outside source tree (default: /work/unpin or tempdir)")
    pm.add_argument("--timeout", type=int, default=300, help="per-command timeout in seconds")
    pm.add_argument("--no-baseline", action="store_true", help="skip running tests before mutating")
    pm.add_argument("--allow-proved", action="store_true", help="allow proof-carrying files and report broken proofs instead of running tests")
    pm.add_argument("--force-unproved", action="store_true", help="explicitly run unproved test builds on proof-carrying files")
    pm.add_argument("--dry-run", action="store_true", help="print mutants without building or testing")
    pm.add_argument("--progress", action="store_true", help="print per-mutant progress lines to stderr")
    pm.add_argument("--json-out", help="write results JSON to path")
    pm.set_defaults(func=cmd_mutate)

    return p


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
