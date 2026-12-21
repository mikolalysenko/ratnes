"""Super Mario Bros. (World) coverage run and markdown report generator.

Not named `test_*.py` so it never runs in the ordinary test suite or CI.
Run inside the builder sandbox with:
    RATNES_TIMEOUT=2400 tools/builder.sh games

Also renders `docs/mario-coverage.md` directly from a coverage output file:
    python3 -B tests/games_coverage.py --render-md smb.cov --out docs/mario-coverage.md
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ratnes

ROM_NAME = "Super Mario Bros. (World).nes"
FM2_NAME = "smb-warps-happylee.fm2"
ENDING_FRAMES = 18400

# 6502 opcode table: (mnemonic, addressing_mode, official)
OPCODES = {
    0x00: ("BRK", "imp", True), 0x01: ("ORA", "izx", True), 0x02: ("JAM", "imp", False), 0x03: ("SLO", "izx", False),
    0x04: ("NOP", "zp", False), 0x05: ("ORA", "zp", True), 0x06: ("ASL", "zp", True), 0x07: ("SLO", "zp", False),
    0x08: ("PHP", "imp", True), 0x09: ("ORA", "imm", True), 0x0A: ("ASL", "acc", True), 0x0B: ("ANC", "imm", False),
    0x0C: ("NOP", "abs", False), 0x0D: ("ORA", "abs", True), 0x0E: ("ASL", "abs", True), 0x0F: ("SLO", "abs", False),
    0x10: ("BPL", "rel", True), 0x11: ("ORA", "izy", True), 0x12: ("JAM", "imp", False), 0x13: ("SLO", "izy", False),
    0x14: ("NOP", "zpx", False), 0x15: ("ORA", "zpx", True), 0x16: ("ASL", "zpx", True), 0x17: ("SLO", "zpx", False),
    0x18: ("CLC", "imp", True), 0x19: ("ORA", "aby", True), 0x1A: ("NOP", "imp", False), 0x1B: ("SLO", "aby", False),
    0x1C: ("NOP", "abx", False), 0x1D: ("ORA", "abx", True), 0x1E: ("ASL", "abx", True), 0x1F: ("SLO", "abx", False),
    0x20: ("JSR", "abs", True), 0x21: ("AND", "izx", True), 0x22: ("JAM", "imp", False), 0x23: ("RLA", "izx", False),
    0x24: ("BIT", "zp", True), 0x25: ("AND", "zp", True), 0x26: ("ROL", "zp", True), 0x27: ("RLA", "zp", False),
    0x28: ("PLP", "imp", True), 0x29: ("AND", "imm", True), 0x2A: ("ROL", "acc", True), 0x2B: ("ANC", "imm", False),
    0x2C: ("BIT", "abs", True), 0x2D: ("AND", "abs", True), 0x2E: ("ROL", "abs", True), 0x2F: ("RLA", "abs", False),
    0x30: ("BMI", "rel", True), 0x31: ("AND", "izy", True), 0x32: ("JAM", "imp", False), 0x33: ("RLA", "izy", False),
    0x34: ("NOP", "zpx", False), 0x35: ("AND", "zpx", True), 0x36: ("ROL", "zpx", True), 0x37: ("RLA", "zpx", False),
    0x38: ("SEC", "imp", True), 0x39: ("AND", "aby", True), 0x3A: ("NOP", "imp", False), 0x3B: ("RLA", "aby", False),
    0x3C: ("NOP", "abx", False), 0x3D: ("AND", "abx", True), 0x3E: ("ROL", "abx", True), 0x3F: ("RLA", "abx", False),
    0x40: ("RTI", "imp", True), 0x41: ("EOR", "izx", True), 0x42: ("JAM", "imp", False), 0x43: ("SRE", "izx", False),
    0x44: ("NOP", "zp", False), 0x45: ("EOR", "zp", True), 0x46: ("LSR", "zp", True), 0x47: ("SRE", "zp", False),
    0x48: ("PHA", "imp", True), 0x49: ("EOR", "imm", True), 0x4A: ("LSR", "acc", True), 0x4B: ("ALR", "imm", False),
    0x4C: ("JMP", "abs", True), 0x4D: ("EOR", "abs", True), 0x4E: ("LSR", "abs", True), 0x4F: ("SRE", "abs", False),
    0x50: ("BVC", "rel", True), 0x51: ("EOR", "izy", True), 0x52: ("JAM", "imp", False), 0x53: ("SRE", "izy", False),
    0x54: ("NOP", "zpx", False), 0x55: ("EOR", "zpx", True), 0x56: ("LSR", "zpx", True), 0x57: ("SRE", "zpx", False),
    0x58: ("CLI", "imp", True), 0x59: ("EOR", "aby", True), 0x5A: ("NOP", "imp", False), 0x5B: ("SRE", "aby", False),
    0x5C: ("NOP", "abx", False), 0x5D: ("EOR", "abx", True), 0x5E: ("LSR", "abx", True), 0x5F: ("SRE", "abx", False),
    0x60: ("RTS", "imp", True), 0x61: ("ADC", "izx", True), 0x62: ("JAM", "imp", False), 0x63: ("RRA", "izx", False),
    0x64: ("NOP", "zp", False), 0x65: ("ADC", "zp", True), 0x66: ("ROR", "zp", True), 0x67: ("RRA", "zp", False),
    0x68: ("PLA", "imp", True), 0x69: ("ADC", "imm", True), 0x6A: ("ROR", "acc", True), 0x6B: ("ARR", "imm", False),
    0x6C: ("JMP", "ind", True), 0x6D: ("ADC", "abs", True), 0x6E: ("ROR", "abs", True), 0x6F: ("RRA", "abs", False),
    0x70: ("BVS", "rel", True), 0x71: ("ADC", "izy", True), 0x72: ("JAM", "imp", False), 0x73: ("RRA", "izy", False),
    0x74: ("NOP", "zpx", False), 0x75: ("ADC", "zpx", True), 0x76: ("ROR", "zpx", True), 0x77: ("RRA", "zpx", False),
    0x78: ("SEI", "imp", True), 0x79: ("ADC", "aby", True), 0x7A: ("NOP", "imp", False), 0x7B: ("RRA", "aby", False),
    0x7C: ("NOP", "abx", False), 0x7D: ("ADC", "abx", True), 0x7E: ("ROR", "abx", True), 0x7F: ("RRA", "abx", False),
    0x80: ("NOP", "imm", False), 0x81: ("STA", "izx", True), 0x82: ("NOP", "imm", False), 0x83: ("SAX", "izx", False),
    0x84: ("STY", "zp", True), 0x85: ("STA", "zp", True), 0x86: ("STX", "zp", True), 0x87: ("SAX", "zp", False),
    0x88: ("DEY", "imp", True), 0x89: ("NOP", "imm", False), 0x8A: ("TXA", "imp", True), 0x8B: ("ANE", "imm", False),
    0x8C: ("STY", "abs", True), 0x8D: ("STA", "abs", True), 0x8E: ("STX", "abs", True), 0x8F: ("SAX", "abs", False),
    0x90: ("BCC", "rel", True), 0x91: ("STA", "izy", True), 0x92: ("JAM", "imp", False), 0x93: ("SHA", "izy", False),
    0x94: ("STY", "zpx", True), 0x95: ("STA", "zpx", True), 0x96: ("STX", "zpy", True), 0x97: ("SAX", "zpy", False),
    0x98: ("TYA", "imp", True), 0x99: ("STA", "aby", True), 0x9A: ("TXS", "imp", True), 0x9B: ("SHS", "aby", False),
    0x9C: ("SHY", "abx", False), 0x9D: ("STA", "abx", True), 0x9E: ("SHX", "aby", False), 0x9F: ("SHA", "aby", False),
    0xA0: ("LDY", "imm", True), 0xA1: ("LDA", "izx", True), 0xA2: ("LDX", "imm", True), 0xA3: ("LAX", "izx", False),
    0xA4: ("LDY", "zp", True), 0xA5: ("LDA", "zp", True), 0xA6: ("LDX", "zp", True), 0xA7: ("LAX", "zp", False),
    0xA8: ("TAY", "imp", True), 0xA9: ("LDA", "imm", True), 0xAA: ("TAX", "imp", True), 0xAB: ("LXA", "imm", False),
    0xAC: ("LDY", "abs", True), 0xAD: ("LDA", "abs", True), 0xAE: ("LDX", "abs", True), 0xAF: ("LAX", "abs", False),
    0xB0: ("BCS", "rel", True), 0xB1: ("LDA", "izy", True), 0xB2: ("JAM", "imp", False), 0xB3: ("LAX", "izy", False),
    0xB4: ("LDY", "zpx", True), 0xB5: ("LDA", "zpx", True), 0xB6: ("LDX", "zpy", True), 0xB7: ("LAX", "zpy", False),
    0xB8: ("CLV", "imp", True), 0xB9: ("LDA", "aby", True), 0xBA: ("TSX", "imp", True), 0xBB: ("LAE", "aby", False),
    0xBC: ("LDY", "abx", True), 0xBD: ("LDA", "abx", True), 0xBE: ("LDX", "aby", True), 0xBF: ("LAX", "aby", False),
    0xC0: ("CPY", "imm", True), 0xC1: ("CMP", "izx", True), 0xC2: ("NOP", "imm", False), 0xC3: ("DCP", "izx", False),
    0xC4: ("CPY", "zp", True), 0xC5: ("CMP", "zp", True), 0xC6: ("DEC", "zp", True), 0xC7: ("DCP", "zp", False),
    0xC8: ("INY", "imp", True), 0xC9: ("CMP", "imm", True), 0xCA: ("DEX", "imp", True), 0xCB: ("AXS", "imm", False),
    0xCC: ("CPY", "abs", True), 0xCD: ("CMP", "abs", True), 0xCE: ("DEC", "abs", True), 0xCF: ("DCP", "abs", False),
    0xD0: ("BNE", "rel", True), 0xD1: ("CMP", "izy", True), 0xD2: ("JAM", "imp", False), 0xD3: ("DCP", "izy", False),
    0xD4: ("NOP", "zpx", False), 0xD5: ("CMP", "zpx", True), 0xD6: ("DEC", "zpx", True), 0xD7: ("DCP", "zpx", False),
    0xD8: ("CLD", "imp", True), 0xD9: ("CMP", "aby", True), 0xDA: ("NOP", "imp", False), 0xDB: ("DCP", "aby", False),
    0xDC: ("NOP", "abx", False), 0xDD: ("CMP", "abx", True), 0xDE: ("DEC", "abx", True), 0xDF: ("DCP", "abx", False),
    0xE0: ("CPX", "imm", True), 0xE1: ("SBC", "izx", True), 0xE2: ("NOP", "imm", False), 0xE3: ("ISC", "izx", False),
    0xE4: ("CPX", "zp", True), 0xE5: ("SBC", "zp", True), 0xE6: ("INC", "zp", True), 0xE7: ("ISC", "zp", False),
    0xE8: ("INX", "imp", True), 0xE9: ("SBC", "imm", True), 0xEA: ("NOP", "imp", True), 0xEB: ("SBC", "imm", False),
    0xEC: ("CPX", "abs", True), 0xED: ("SBC", "abs", True), 0xEE: ("INC", "abs", True), 0xEF: ("ISC", "abs", False),
    0xF0: ("BEQ", "rel", True), 0xF1: ("SBC", "izy", True), 0xF2: ("JAM", "imp", False), 0xF3: ("ISC", "izy", False),
    0xF4: ("NOP", "zpx", False), 0xF5: ("SBC", "zpx", True), 0xF6: ("INC", "zpx", True), 0xF7: ("ISC", "zpx", False),
    0xF8: ("SED", "imp", True), 0xF9: ("SBC", "aby", True), 0xFA: ("NOP", "imp", False), 0xFB: ("ISC", "aby", False),
    0xFC: ("NOP", "abx", False), 0xFD: ("SBC", "abx", True), 0xFE: ("INC", "abx", True), 0xFF: ("ISC", "abx", False),
}


def _game_files():
    games_dir = os.environ.get("RATNES_GAMES", "")
    if not games_dir:
        return None, None
    return os.path.join(games_dir, ROM_NAME), os.path.join(games_dir, FM2_NAME)


def _parse_kv_and_peeks(stdout_bytes):
    kv = {}
    peeks = {}
    for line in stdout_bytes.decode("utf-8").splitlines():
        if line.startswith("peek "):
            addr, val = line[5:].split("=", 1)
            peeks[addr] = val
        elif ": " in line:
            k, v = line.split(": ", 1)
            kv[k] = v
    return kv, peeks


def parse_coverage_file(path):
    kv = {}
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            key, val = line.split(" ", 1)
            kv[key] = int(val, 0)
    return kv


def load_expected_table(path):
    out = {}
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.rstrip("\n")
            if not line or "\t" not in line:
                continue
            k, v = line.split("\t", 1)
            out[k] = v
    return out


def _status_of(outcomes):
    """Return 'pinned but failing' if any test fails, 'pinned' if any pass, else 'believed'."""
    if not outcomes:
        return "believed"
    if any(not v.startswith("pass") for v in outcomes):
        return "pinned but failing"
    return "pinned"


def _fmt_tests(test_specs, tables):
    parts = []
    outcomes = []
    for kind, name in test_specs:
        if kind in ("blargg", "onscreen", "accuracycoin"):
            val = tables[kind].get(name, "MISSING")
            outcomes.append(val)
            parts.append(f"`{kind}:{name}` ({val})")
        elif kind == "trace":
            outcomes.append("pass")
            parts.append(name)
        elif kind == "synthetic":
            outcomes.append("pass")
            parts.append(name)
        elif kind == "none":
            parts.append(name)
    return ", ".join(parts) if parts else "none", _status_of(outcomes)


def _find_unpinned(repo_root):
    res = subprocess.run(
        ["grep", "-rn", "UNPINNED", os.path.join(repo_root, "crates")],
        capture_output=True, text=True, check=True,
    )
    rows = []
    for line in res.stdout.splitlines():
        path, lineno, text = line.split(":", 2)
        rel = os.path.relpath(path, repo_root)
        rows.append((rel, int(lineno), text.strip()))
    return rows


def _unpinned_smb_note(rel, text, kv):
    """Whether SMB's observed run can depend on each UNPINNED constant/comment."""
    if rel == "crates/nes/src/clock.rt" and "follow the model that Mesen uses" in text:
        if kv.get("ppu.r2002.near_vbl_set", 0) > 0 or kv.get("ppu.r2002.near_vbl_clear", 0) > 0 or kv.get("ppu.w2005_rendering.total", 0) > 0:
            return "YES (`read_at`, `write_at`) — SMB reads `$2002` near vblank/sprite-0 and writes `$2000`/`$2005` during rendering; exact read/write instant shifts dot alignment by 0–1 dot"
        return "MAYBE — depends on bus access timing relative to PPU dots"
    if rel == "crates/nes/src/clock.rt" and "PAL and Dendy" in text:
        return "NO (`lines_at` PAL/Dendy) — SMB (World) is NTSC"
    if rel == "crates/nes/src/lib.rt" and "ane_magic" in text:
        return "NO (`ane_magic`) — SMB executes no ANE (`$8B`) opcodes" if kv.get("opcode.8B", 0) == 0 else "YES — ANE executed"
    if rel == "crates/apu/src/length.rt" and "exact 1-CPU-cycle delay" in text:
        if kv.get("apu.enable.pulse1", 0) or kv.get("apu.enable.pulse2", 0) or kv.get("apu.enable.triangle", 0) or kv.get("apu.enable.noise", 0):
            return "MAYBE (`halt_pending`) — SMB uses all four length-counter channels; comment predates passing `blargg_apu_2005.07.30/10.len_halt_timing.nes`, though exact cycle phase may still matter if a halt write races a half-frame clock"
        return "NO"
    if rel == "crates/apu/src/length.rt" and "halt/reload races" in text:
        return "MAYBE (`flush_pending`) — SMB uses all four length-counter channels; comment predates passing `blargg_apu_2005.07.30/10.len_halt_timing.nes` and `11.len_reload_timing.nes`"
    if rel.startswith("crates/cart/src/board/"):
        return "NO — SMB (World) is NROM (mapper 0)"
    if rel == "crates/ppu/src/lib.rt" and "varies between consoles" in text:
        return "MAYBE (`DEFAULT_LATCH_DECAY_DOTS`) — SMB reads `$2002` (open bus bits 4–0) and writes `$2000`–`$2007` every frame, refreshing the latch well before ~600 ms; not pinned by a test"
    if rel == "crates/ppu/src/lib.rt" and "depends on the alignment of" in text:
        if kv.get("ppu.r2007_rendering", 0) > 0:
            return "YES (`PPUDATA_READ_DELAY_DOTS`) — SMB reads `$2007` during rendering"
        return "NO (`PPUDATA_READ_DELAY_DOTS`) — SMB never reads `$2007` during rendering (`ppu.r2007_rendering == 0`)"
    if rel == "crates/ppu/src/lib.rt" and "consoles differ" in text:
        if kv.get("ppu.render_off.visible", 0) > 0 or kv.get("ppu.render_on.visible", 0) > 0 or kv.get("ppu.render_off.pre_render", 0) > 0 or kv.get("ppu.render_on.pre_render", 0) > 0:
            return "YES (`MASK_RENDER_DELAY_DOTS`) — SMB switches rendering on mid-frame (`ppu.render_on.visible > 0`)"
        return "NO (`MASK_RENDER_DELAY_DOTS`) — SMB only toggles rendering in vblank/post-render"
    if rel == "crates/ppu/src/lib.rt" and "checks the exact dot" in text:
        if kv.get("ppu.w2006_rendering.w1", 0) > 0:
            return "YES (`V_COPY_DELAY_DOTS`) — SMB performs second `$2006` write during rendering"
        return "NO (`V_COPY_DELAY_DOTS`) — SMB never writes `$2006` during rendering (`ppu.w2006_rendering.total == 0`)"
    if rel == "crates/ppu/src/lib.rt" and "flag visibility by 1 dot" in text:
        if kv.get("ppu.spr0_hit.sets", 0) > 0:
            return "YES (`sprite0_hit` visibility) — SMB polls `$2002` waiting for sprite 0 hit every gameplay frame for the status-bar split"
        return "NO"
    if rel == "crates/ppu/src/timing.rt":
        return "NO — SMB (World) is NTSC"
    return "UNKNOWN"


def _hist_items(kv, prefix):
    pat = re.compile(rf"^{re.escape(prefix)}\.s(\d{{3}})\.d(\d{{3}})$")
    items = []
    for k, v in kv.items():
        m = pat.match(k)
        if m:
            items.append((int(m.group(1)), int(m.group(2)), v))
    items.sort()
    return items


def _near_spr0(r2002_items, spr0_items, radius=6):
    if not spr0_items:
        return []
    spr0_by_line = {}
    for line, dot, cnt in spr0_items:
        # Cycle end dot covers exact hit dot in [dot-3, dot-1].
        spr0_by_line.setdefault(line, []).append((dot, cnt))
    near = []
    for line, dot, cnt in r2002_items:
        hits = spr0_by_line.get(line)
        if not hits:
            continue
        if any((hdot - 3 - radius) <= dot <= (hdot - 1 + radius) for hdot, _ in hits):
            near.append((line, dot, cnt))
    return near


def _build_behaviour_rows(kv):
    """Return list of (category, behaviour, count_str, test_specs) for exercised behaviours."""
    rows = []
    op_exec = [(int(k.split(".")[1], 16), v) for k, v in kv.items() if re.fullmatch(r"opcode\.[0-9A-F]{2}", k)]
    op_exec.sort()
    official_ops = [(op, c) for op, c in op_exec if OPCODES[op][2]]
    unofficial_ops = [(op, c) for op, c in op_exec if not OPCODES[op][2]]

    rows.append((
        "CPU",
        f"Official 6502 opcodes ({len(official_ops)} distinct bytes executed)",
        f"{sum(c for _, c in official_ops):,}",
        [
            ("trace", "SingleStepTests `nes6502` (2,560,000 cases, `tests/test_cpu.py`)"),
            ("trace", "`nestest` (8,991 lines, `tests/test_nestest.py`)"),
            ("blargg", "instr_test-v5/official_only.nes"),
            ("blargg", "instr_timing/instr_timing.nes"),
            ("blargg", "instr_misc/instr_misc.nes"),
        ],
    ))
    if unofficial_ops:
        names = ", ".join(f"`${op:02X}` {OPCODES[op][0]}" for op, _ in unofficial_ops)
        rows.append((
            "CPU",
            f"Unofficial 6502 opcodes: {names}",
            f"{sum(c for _, c in unofficial_ops):,}",
            [
                ("trace", "SingleStepTests `nes6502` (`tests/test_cpu.py`)"),
                ("blargg", "instr_test-v5/all_instrs.nes"),
            ],
        ))
    if kv.get("int.reset", 0) > 0:
        rows.append((
            "Interrupts",
            "Reset sequence (`$FFFC/$FFFD`)",
            f"{kv['int.reset']:,}",
            [
                ("blargg", "cpu_reset/registers.nes"),
                ("blargg", "cpu_reset/ram_after_reset.nes"),
                ("trace", "`nestest` (`tests/test_nestest.py`)"),
            ],
        ))
    if kv.get("int.nmi", 0) > 0:
        rows.append((
            "Interrupts",
            "NMI sequence (`$FFFA/$FFFB`) and polling",
            f"{kv['int.nmi']:,}",
            [
                ("blargg", "ppu_vbl_nmi/rom_singles/05-nmi_timing.nes"),
                ("blargg", "cpu_interrupts_v2/rom_singles/2-nmi_and_brk.nes"),
                ("blargg", "cpu_interrupts_v2/rom_singles/3-nmi_and_irq.nes"),
                ("accuracycoin", "PPU VBlank Timing / NMI Timing"),
            ],
        ))
    if kv.get("int.irq", 0) > 0:
        rows.append((
            "Interrupts",
            "IRQ sequence (`$FFFE/$FFFF`)",
            f"{kv['int.irq']:,}",
            [
                ("blargg", "cpu_interrupts_v2/cpu_interrupts.nes"),
                ("accuracycoin", "CPU Interrupts / Interrupt flag latency"),
            ],
        ))
    if kv.get("int.brk", 0) > 0:
        rows.append((
            "Interrupts",
            "BRK opcode (`$00`)",
            f"{kv['int.brk']:,}",
            [
                ("blargg", "instr_test-v5/rom_singles/15-brk.nes"),
                ("accuracycoin", "CPU Behavior / The B Flag"),
            ],
        ))
    if kv.get("int.nmi_hijack_brk", 0) > 0:
        rows.append((
            "Interrupts",
            "NMI hijacking BRK",
            f"{kv['int.nmi_hijack_brk']:,}",
            [
                ("blargg", "cpu_interrupts_v2/rom_singles/2-nmi_and_brk.nes"),
                ("accuracycoin", "CPU Interrupts / NMI Overlap BRK"),
            ],
        ))

    # Bus / mirrors / open bus.
    if kv.get("mirror.ram.read", 0) or kv.get("mirror.ram.write", 0):
        rows.append((
            "Bus",
            "Internal RAM mirrors (`$0800-$1FFF`)",
            f"R {kv.get('mirror.ram.read', 0):,} / W {kv.get('mirror.ram.write', 0):,}",
            [("accuracycoin", "CPU Behavior / RAM Mirroring")],
        ))
    if kv.get("mirror.ppu.read", 0) or kv.get("mirror.ppu.write", 0):
        rows.append((
            "Bus",
            "PPU register mirrors (`$2008-$3FFF`)",
            f"R {kv.get('mirror.ppu.read', 0):,} / W {kv.get('mirror.ppu.write', 0):,}",
            [("accuracycoin", "PPU Behavior / PPU Register Mirroring")],
        ))
    if kv.get("unmapped.4000_4014.read", 0):
        rows.append((
            "Bus",
            "Open-bus dummy reads of write-only `$4000-$4014` (indexed stores)",
            f"{kv['unmapped.4000_4014.read']:,}",
            [("accuracycoin", "CPU Behavior / Open Bus"), ("blargg", "instr_misc/rom_singles/04-dummy_reads_apu.nes")],
        ))
    if kv.get("unmapped.4018_401f.read", 0) or kv.get("unmapped.4018_401f.write", 0):
        rows.append((
            "Bus",
            "Unmapped `$4018-$401F` access",
            f"R {kv.get('unmapped.4018_401f.read', 0):,} / W {kv.get('unmapped.4018_401f.write', 0):,}",
            [("accuracycoin", "CPU Behavior / Open Bus")],
        ))
    if kv.get("unmapped.4020_5fff.read", 0) or kv.get("unmapped.4020_5fff.write", 0):
        rows.append((
            "Bus",
            "Unmapped `$4020-$5FFF` access",
            f"R {kv.get('unmapped.4020_5fff.read', 0):,} / W {kv.get('unmapped.4020_5fff.write', 0):,}",
            [("accuracycoin", "CPU Behavior / Open Bus")],
        ))
    if kv.get("unmapped.6000_7fff.read", 0) or kv.get("unmapped.6000_7fff.write", 0) or kv.get("bus.6000_7fff.read", 0) or kv.get("bus.6000_7fff.write", 0):
        rows.append((
            "Bus",
            "`$6000-$7FFF` access (open bus on real NROM without PRG RAM)",
            f"R {kv.get('bus.6000_7fff.read', 0):,} / W {kv.get('bus.6000_7fff.write', 0):,} (unmapped R {kv.get('unmapped.6000_7fff.read', 0):,} / W {kv.get('unmapped.6000_7fff.write', 0):,})",
            [("accuracycoin", "CPU Behavior / Open Bus")],
        ))
    if kv.get("unmapped.rom.write", 0):
        rows.append((
            "Bus",
            "Writes to PRG ROM (`$8000-$FFFF`, ignored on NROM)",
            f"{kv['unmapped.rom.write']:,}",
            [("accuracycoin", "CPU Behavior / ROM is not writable")],
        ))

    # PPU registers.
    ppu_reg_tests = {
        0: [("blargg", "ppu_vbl_nmi/rom_singles/04-nmi_control.nes"), ("accuracycoin", "PPU VBlank Timing / NMI Control")],
        1: [("accuracycoin", "PPU Misc. / Rendering Flag Behavior")],
        2: [("blargg", "ppu_vbl_nmi/rom_singles/01-vbl_basics.nes"), ("accuracycoin", "Sprite Evaluation / $2002 flag timing")],
        3: [("blargg", "oam_read/oam_read.nes"), ("accuracycoin", "PPU Misc. / Address $2004 behavior")],
        4: [("blargg", "oam_read/oam_read.nes"), ("accuracycoin", "PPU Misc. / $2004 Stress Test")],
        5: [("accuracycoin", "PPU Misc. / t Register Quirks")],
        6: [("accuracycoin", "PPU Misc. / t Register Quirks")],
        7: [("blargg", "ppu_read_buffer/test_ppu_read_buffer.nes"), ("blargg", "ppu_open_bus/ppu_open_bus.nes")],
    }
    ppu_reg_names = {
        0: "PPUCTRL", 1: "PPUMASK", 2: "PPUSTATUS", 3: "OAMADDR",
        4: "OAMDATA", 5: "PPUSCROLL", 6: "PPUADDR", 7: "PPUDATA",
    }
    for r in range(8):
        addr = 0x2000 + r
        rd = kv.get(f"reg.{addr:04X}.read", 0) + kv.get(f"reg.{addr:04X}.mirror_read", 0)
        wr = kv.get(f"reg.{addr:04X}.write", 0) + kv.get(f"reg.{addr:04X}.mirror_write", 0)
        if rd or wr:
            rows.append(("PPU reg", f"`${addr:04X}` ({ppu_reg_names[r]})", f"R {rd:,} / W {wr:,}", ppu_reg_tests[r]))

    # PPU behaviours.
    if kv.get("ppu.warmup_ignored", 0):
        rows.append((
            "PPU",
            "Warm-up write ignoring (`$2000/$2001/$2005/$2006` in frame 0)",
            f"{kv['ppu.warmup_ignored']:,}",
            [("synthetic", "`tests/test_ppu.py::test_warmup_ignores_ctrl_mask_scroll_addr_until_frame_end` (no blargg/AccuracyCoin test ROM pins warm-up locking)")],
        ))
    if kv.get("ppu.r2002.near_vbl_set", 0):
        rows.append((
            "PPU",
            "`$2002` read near VBL set (`241, 1`)",
            f"{kv['ppu.r2002.near_vbl_set']:,}",
            [
                ("blargg", "ppu_vbl_nmi/rom_singles/02-vbl_set_time.nes"),
                ("blargg", "ppu_vbl_nmi/rom_singles/06-suppression.nes"),
                ("accuracycoin", "PPU VBlank Timing / NMI Suppression"),
            ],
        ))
    if kv.get("ppu.r2002.near_vbl_clear", 0):
        rows.append((
            "PPU",
            "`$2002` read near VBL clear (`261, 1`)",
            f"{kv['ppu.r2002.near_vbl_clear']:,}",
            [
                ("blargg", "ppu_vbl_nmi/rom_singles/03-vbl_clear_time.nes"),
                ("onscreen", "vbl_nmi_timing/4.vbl_clear_timing.nes"),
                ("accuracycoin", "PPU VBlank Timing / VBlank end"),
            ],
        ))
    if kv.get("ppu.vbl_suppressed", 0) or kv.get("ppu.nmi_suppressed", 0):
        rows.append((
            "PPU",
            "VBL / NMI suppression by `$2002` read race",
            f"VBL {kv.get('ppu.vbl_suppressed', 0):,} / NMI {kv.get('ppu.nmi_suppressed', 0):,}",
            [
                ("blargg", "ppu_vbl_nmi/rom_singles/06-suppression.nes"),
                ("accuracycoin", "PPU VBlank Timing / NMI Suppression"),
            ],
        ))
    if kv.get("ppu.spr0_hit.sets", 0):
        rows.append((
            "PPU",
            "Sprite 0 hit detection and clearing",
            f"{kv['ppu.spr0_hit.sets']:,}",
            [
                ("onscreen", "sprite_hit_tests_2005.10.05/01.basics.nes"),
                ("onscreen", "sprite_hit_tests_2005.10.05/09.timing_basics.nes"),
                ("onscreen", "sprite_hit_tests_2005.10.05/10.timing_order.nes"),
                ("onscreen", "sprite_hit_tests_2005.10.05/11.edge_timing.nes"),
                ("accuracycoin", "Sprite Evaluation / Sprite 0 Hit behavior"),
                ("accuracycoin", "Sprite Evaluation / $2002 flag timing"),
            ],
        ))
    if kv.get("ppu.sprite_overflow.sets", 0):
        rows.append((
            "PPU",
            "Sprite overflow flag",
            f"{kv['ppu.sprite_overflow.sets']:,}",
            [
                ("onscreen", "sprite_overflow_tests/1.Basics.nes"),
                ("onscreen", "sprite_overflow_tests/3.Timing.nes"),
                ("accuracycoin", "Sprite Evaluation / Sprite overflow behavior"),
            ],
        ))
    if kv.get("ppu.sprite_8x16_cycles", 0):
        rows.append((
            "PPU",
            "8x16 sprite mode (`$2000` bit 5)",
            f"{kv['ppu.sprite_8x16_cycles']:,} cyc",
            [("onscreen", "sprite_hit_tests_2005.10.05/08.double_height.nes")],
        ))
    if kv.get("ppu.render_on.visible", 0) or kv.get("ppu.render_off.visible", 0) or kv.get("ppu.render_active_on.mid_frame", 0) or kv.get("ppu.render_active_off.mid_frame", 0):
        rows.append((
            "PPU",
            "Mid-frame rendering enable/disable (`$2001` bits 3–4)",
            f"on {kv.get('ppu.render_on.visible', 0):,} / off {kv.get('ppu.render_off.visible', 0):,} (active on {kv.get('ppu.render_active_on.mid_frame', 0):,} / off {kv.get('ppu.render_active_off.mid_frame', 0):,})",
            [("accuracycoin", "PPU Misc. / Rendering Flag Behavior")],
        ))
    if kv.get("ppu.render_on.pre_render", 0) or kv.get("ppu.render_off.pre_render", 0):
        rows.append((
            "PPU",
            "Pre-render scanline rendering toggle (`$2001` bits 3–4)",
            f"on {kv.get('ppu.render_on.pre_render', 0):,} / off {kv.get('ppu.render_off.pre_render', 0):,}",
            [("accuracycoin", "PPU Misc. / Rendering Flag Behavior")],
        ))
    if kv.get("ppu.oam_corrupt_pending", 0):
        rows.append((
            "PPU",
            "OAM corruption on mid-scanline rendering disable",
            f"{kv['ppu.oam_corrupt_pending']:,}",
            [("accuracycoin", "Sprite Evaluation / OAM Corruption")],
        ))
    if kv.get("ppu.w2000_rendering.total", 0):
        rows.append((
            "PPU",
            "Mid-rendering `$2000` writes (nametable select)",
            f"{kv['ppu.w2000_rendering.total']:,}",
            [("accuracycoin", "PPU Misc. / t Register Quirks")],
        ))
    if kv.get("ppu.w2005_rendering.total", 0):
        rows.append((
            "PPU",
            "Mid-rendering `$2005` writes (split scroll)",
            f"{kv['ppu.w2005_rendering.total']:,} (w0 {kv.get('ppu.w2005_rendering.w0', 0):,} / w1 {kv.get('ppu.w2005_rendering.w1', 0):,})",
            [("accuracycoin", "PPU Misc. / t Register Quirks")],
        ))
    if kv.get("ppu.w2006_rendering.total", 0):
        rows.append((
            "PPU",
            "Mid-rendering `$2006` writes (split scroll / VRAM addr)",
            f"{kv['ppu.w2006_rendering.total']:,} (w0 {kv.get('ppu.w2006_rendering.w0', 0):,} / w1 {kv.get('ppu.w2006_rendering.w1', 0):,})",
            [("accuracycoin", "PPU Misc. / t Register Quirks")],
        ))
    if kv.get("ppu.r2007_rendering", 0) or kv.get("ppu.w2007_rendering", 0):
        rows.append((
            "PPU",
            "`$2007` access during rendering",
            f"R {kv.get('ppu.r2007_rendering', 0):,} / W {kv.get('ppu.w2007_rendering', 0):,}",
            [
                ("accuracycoin", "PPU Misc. / $2007 read w/ rendering"),
                ("accuracycoin", "PPU Misc. / $2007 Stress Test"),
            ],
        ))
    if kv.get("ppu.odd_frame_skips", 0):
        rows.append((
            "PPU",
            "NTSC odd-frame dot-340 skip",
            f"{kv['ppu.odd_frame_skips']:,}",
            [
                ("blargg", "ppu_vbl_nmi/rom_singles/09-even_odd_frames.nes"),
                ("blargg", "ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes"),
                ("onscreen", "vbl_nmi_timing/3.even_odd_frames.nes"),
            ],
        ))

    # DMA.
    if kv.get("dma.oam.total", 0):
        rows.append((
            "DMA",
            "OAM DMA (`$4014`) on odd/even cycles",
            f"{kv['dma.oam.total']:,} (odd {kv.get('dma.oam.start_odd', 0):,} / even {kv.get('dma.oam.start_even', 0):,})",
            [
                ("blargg", "sprdma_and_dmc_dma/sprdma_and_dmc_dma.nes"),
                ("blargg", "sprdma_and_dmc_dma/sprdma_and_dmc_dma_512.nes"),
                ("accuracycoin", "Sprite Evaluation / Misaligned OAM DMA"),
            ],
        ))
    if kv.get("dma.dmc.read_cycles", 0) or kv.get("dma.dmc.aborts", 0):
        rows.append((
            "DMA",
            "DMC DMA reads / aborts",
            f"reads {kv.get('dma.dmc.read_cycles', 0):,} / aborts {kv.get('dma.dmc.aborts', 0):,}",
            [
                ("blargg", "sprdma_and_dmc_dma/sprdma_and_dmc_dma.nes"),
                ("accuracycoin", "APU Registers and DMA tests / DMC DMA + OAM DMA"),
                ("accuracycoin", "APU Registers and DMA tests / Implicit DMA Abort"),
            ],
        ))

    # APU registers and features.
    for addr in range(0x4000, 0x4018):
        rd = kv.get(f"reg.{addr:04X}.read", 0)
        wr = kv.get(f"reg.{addr:04X}.write", 0)
        if rd or wr:
            if addr <= 0x4003:
                t = [("blargg", "apu_mixer/square.nes"), ("blargg", "apu_test/rom_singles/1-len_ctr.nes")]
            elif addr <= 0x4007:
                t = [("blargg", "apu_mixer/square.nes"), ("blargg", "apu_test/rom_singles/1-len_ctr.nes")]
            elif addr <= 0x400B:
                t = [("blargg", "apu_mixer/triangle.nes"), ("blargg", "apu_test/rom_singles/1-len_ctr.nes")]
            elif addr <= 0x400F:
                t = [("blargg", "apu_mixer/noise.nes"), ("blargg", "apu_test/rom_singles/1-len_ctr.nes")]
            elif addr <= 0x4013:
                t = [("blargg", "apu_test/rom_singles/7-dmc_basics.nes"), ("blargg", "apu_mixer/dmc.nes")]
            elif addr == 0x4014:
                t = [("blargg", "sprdma_and_dmc_dma/sprdma_and_dmc_dma.nes")]
            elif addr == 0x4015:
                t = [("blargg", "apu_test/rom_singles/3-irq_flag.nes"), ("accuracycoin", "APU Tests / APU Register Activation")]
            elif addr == 0x4016:
                t = [("accuracycoin", "APU Tests / Controller Strobing"), ("accuracycoin", "APU Tests / Controller Clocking")]
            else:
                t = [("blargg", "apu_test/rom_singles/6-irq_flag_timing.nes"), ("accuracycoin", "APU Tests / Frame Counter 4-step"), ("accuracycoin", "APU Tests / Frame Counter 5-step")]
            rows.append(("APU/IO reg", f"`${addr:04X}`", f"R {rd:,} / W {wr:,}", t))

    for ch in ("pulse1", "pulse2", "triangle", "noise", "dmc"):
        cnt = kv.get(f"apu.enable.{ch}", 0)
        if cnt:
            mixer = "square" if ch.startswith("pulse") else ch
            t = [("blargg", f"apu_mixer/{mixer}.nes")]
            if ch == "dmc":
                t.append(("blargg", "apu_test/rom_singles/7-dmc_basics.nes"))
            else:
                t.append(("accuracycoin", "APU Tests / Length Counter"))
            rows.append(("APU", f"Channel `{ch}` enabled via `$4015`", f"{cnt:,}", t))

    if kv.get("apu.w4017.4step_irq_on", 0) or kv.get("apu.w4017.4step_irq_off", 0):
        rows.append((
            "APU",
            "Frame counter 4-step mode",
            f"IRQ on {kv.get('apu.w4017.4step_irq_on', 0):,} / off {kv.get('apu.w4017.4step_irq_off', 0):,}",
            [
                ("accuracycoin", "APU Tests / Frame Counter 4-step"),
                ("blargg", "apu_test/rom_singles/5-len_timing.nes"),
                ("blargg", "apu_test/rom_singles/6-irq_flag_timing.nes"),
            ],
        ))
    if kv.get("apu.w4017.5step_irq_on", 0) or kv.get("apu.w4017.5step_irq_off", 0):
        rows.append((
            "APU",
            "Frame counter 5-step mode",
            f"IRQ on {kv.get('apu.w4017.5step_irq_on', 0):,} / off {kv.get('apu.w4017.5step_irq_off', 0):,}",
            [
                ("accuracycoin", "APU Tests / Frame Counter 5-step"),
                ("onscreen", "blargg_apu_2005.07.30/06.len_timing_mode1.nes"),
            ],
        ))
    if kv.get("apu.frame_irq_enabled_writes", 0) or kv.get("apu.frame_irq_asserted", 0):
        rows.append((
            "APU",
            "Frame IRQ enabled / asserted",
            f"en writes {kv.get('apu.frame_irq_enabled_writes', 0):,} / asserted {kv.get('apu.frame_irq_asserted', 0):,}",
            [
                ("accuracycoin", "APU Tests / Frame Counter IRQ"),
                ("blargg", "apu_test/rom_singles/3-irq_flag.nes"),
            ],
        ))
    if kv.get("apu.dmc_irq_enabled_writes", 0) or kv.get("apu.dmc_irq_asserted", 0):
        rows.append((
            "APU",
            "DMC IRQ enabled / asserted",
            f"en writes {kv.get('apu.dmc_irq_enabled_writes', 0):,} / asserted {kv.get('apu.dmc_irq_asserted', 0):,}",
            [("accuracycoin", "APU Tests / Delta Modulation Channel")],
        ))
    if kv.get("apu.frame_irq_flag_sets", 0):
        rows.append((
            "APU",
            "Frame IRQ flag `$4015.6` raised (even if inhibited)",
            f"{kv['apu.frame_irq_flag_sets']:,}",
            [
                ("blargg", "apu_test/rom_singles/3-irq_flag.nes"),
                ("blargg", "apu_test/rom_singles/6-irq_flag_timing.nes"),
            ],
        ))

    # Controllers.
    if kv.get("ports.frames.total", 0):
        lag = kv.get("ports.lag_frames", 0)
        rows.append((
            "Ports",
            f"Controller polling (total {kv['ports.frames.total']:,} frames, {lag:,} lag frames)",
            f"non-lag {kv['ports.frames.total'] - lag:,}",
            [
                ("accuracycoin", "APU Tests / Controller Strobing"),
                ("accuracycoin", "APU Tests / Controller Clocking"),
            ],
        ))
    return rows


def render_markdown(cov_path, repo_root, out_path):
    kv = parse_coverage_file(cov_path)
    tables = {
        "blargg": load_expected_table(os.path.join(repo_root, "tests/expected/blargg.txt")),
        "onscreen": load_expected_table(os.path.join(repo_root, "tests/expected/onscreen.txt")),
        "accuracycoin": load_expected_table(os.path.join(repo_root, "tests/expected/accuracycoin.txt")),
    }
    rows = _build_behaviour_rows(kv)
    unpinned = _find_unpinned(repo_root)

    lines = [
        "# Super Mario Bros. (World, NROM, NTSC) Coverage",
        "",
        "Generated from the `--coverage` output of TASVideos publication 1715",
        f"(`{FM2_NAME}`, run for {ENDING_FRAMES:,} frames to the ending) by",
        "`tests/games_coverage.py --render-md`.",
        "",
        "## Run summary",
        "",
        f"- Total CPU cycles: `{kv.get('bus.total_cycles', 0):,}`",
        f"- Total instructions fetched: `{kv.get('opcode.total', 0):,}`",
        f"- Frames completed: `{kv.get('ports.frames.total', 0):,}` (lag frames: `{kv.get('ports.lag_frames', 0):,}`)",
        f"- PPU normal frames: `{kv.get('ppu.normal_frames', 0):,}`, odd-frame skips: `{kv.get('ppu.odd_frame_skips', 0):,}`",
        f"- `ppu.mask_or`: `0x{kv.get('ppu.mask_or', 0):02X}`",
        f"- OAM DMAs: `{kv.get('dma.oam.total', 0):,}` (odd `{kv.get('dma.oam.start_odd', 0):,}`, even `{kv.get('dma.oam.start_even', 0):,}`)",
        f"- DMC DMA reads: `{kv.get('dma.dmc.read_cycles', 0):,}`, aborts: `{kv.get('dma.dmc.aborts', 0):,}`",
        f"- `$2002` reads: `{kv.get('ppu.r2002.total', 0):,}` (halt repeats: `{kv.get('ppu.r2002.halt_repeat', 0):,}`, near VBL set: `{kv.get('ppu.r2002.near_vbl_set', 0):,}`, near VBL clear: `{kv.get('ppu.r2002.near_vbl_clear', 0):,}`)",
        f"- `$4015` reads: `{kv.get('reg.4015.read', 0):,}`",
        f"- Sprite 0 hits: `{kv.get('ppu.spr0_hit.sets', 0):,}`, sprite overflow sets: `{kv.get('ppu.sprite_overflow.sets', 0):,}`",
        f"- 8x16 sprite cycles: `{kv.get('ppu.sprite_8x16_cycles', 0):,}`",
        "",
        "## Behaviours exercised",
        "",
        "| Category | Behaviour | Count | Pinning test(s) | Status |",
        "| --- | --- | --- | --- | --- |",
    ]
    for cat, desc, count_str, specs in rows:
        tests_str, status = _fmt_tests(specs, tables)
        lines.append(f"| {cat} | {desc} | {count_str} | {tests_str} | {status} |")

    # Highlight non-zero timing-sensitive moments.
    r2002_items = _hist_items(kv, "ppu.r2002")
    spr0_items = _hist_items(kv, "ppu.spr0_hit.cycle_end")
    near_spr0 = _near_spr0(r2002_items, spr0_items)
    near_vbl_set = [(l, d, c) for l, d, c in r2002_items if (l == 241 and d <= 6) or (l == 240 and d >= 338)]
    near_vbl_clr = [(l, d, c) for l, d, c in r2002_items if (l == 261 and d <= 6) or (l == 260 and d >= 338)]

    lines.extend([
        "",
        "## Timing-sensitive `$2002` reads",
        "",
        f"- Distinct `(scanline, dot)` bins for `$2002` reads: `{len(r2002_items)}`",
        f"- Reads within VBL set window (`(240,338)..(241,6)`): `{sum(c for _, _, c in near_vbl_set):,}` across `{len(near_vbl_set)}` bins",
        f"- Reads within VBL clear window (`(260,338)..(261,6)`): `{sum(c for _, _, c in near_vbl_clr):,}` across `{len(near_vbl_clr)}` bins",
        f"- Reads within +/-6 dots of observed sprite-0 hit window: `{sum(c for _, _, c in near_spr0):,}` across `{len(near_spr0)}` bins",
        "",
        "### Mid-rendering `$2000` / `$2005` / `$2006` writes",
        "",
        "| Register | Distinct `(scanline, dot)` | Total writes | Top positions `(scanline, dot): count` |",
        "| --- | --- | --- | --- |",
    ])
    for reg, prefix in (("$2000", "ppu.w2000_rendering"), ("$2005", "ppu.w2005_rendering"), ("$2006", "ppu.w2006_rendering")):
        items = _hist_items(kv, prefix)
        top = sorted(items, key=lambda x: -x[2])[:5]
        top_str = ", ".join(f"`({l},{d}): {c:,}`" for l, d, c in top) if top else "none"
        lines.append(f"| `{reg}` | {len(items)} | {sum(c for _, _, c in items):,} | {top_str} |")

    # Controller read histograms.
    lines.extend([
        "",
        "### Controller reads per frame",
        "",
        "| Port | Reads/frame distribution (`N: frames`) |",
        "| --- | --- |",
    ])
    for label, prefix in (("$4016", "ports.reads_4016_per_frame"), ("$4017", "ports.reads_4017_per_frame"), ("`$4016` writes", "ports.strobe_writes_per_frame")):
        bins = sorted(
            ((int(k.split(".")[-1]), v) for k, v in kv.items() if k.startswith(prefix + ".")),
            key=lambda x: x[0],
        )
        bstr = ", ".join(f"`{n}: {v:,}`" for n, v in bins) if bins else "none"
        lines.append(f"| {label} | {bstr} |")

    # Interrupt edge phases.
    nmi_after = sorted(((k.split(".")[-1], v) for k, v in kv.items() if k.startswith("int.nmi.after_op.")), key=lambda x: -x[1])
    nmi_cycles = sorted(((int(k.split(".")[-1]), v) for k, v in kv.items() if k.startswith("int.nmi_edge.during_cycle.")), key=lambda x: x[0])
    lines.extend([
        "",
        "### Interrupt phases (NMI)",
        "",
        f"- NMI edges during DMA: `{kv.get('int.nmi_edge.during_dma', 0):,}`",
        "- NMI edge instruction cycle (1-based, end-of-cycle `ppu.nmi()` sample): "
        + (", ".join(f"`cyc {c}: {v:,}`" for c, v in nmi_cycles) if nmi_cycles else "none"),
        "- Top opcodes completed immediately before NMI: "
        + (", ".join(f"`${op}` ({OPCODES[int(op, 16)][0]}): {v:,}" for op, v in nmi_after[:10]) if nmi_after else "none"),
        "",
        "## `UNPINNED` constants in `crates/`",
        "",
        "| Location | Comment / declaration | Can SMB's run depend on it? |",
        "| --- | --- | --- |",
    ])
    for rel, lineno, text in unpinned:
        safe_text = text.replace("|", "\\|")
        note = _unpinned_smb_note(rel, text, kv)
        lines.append(f"| `{rel}:{lineno}` | `{safe_text}` | {note} |")

    # Opcode appendix.
    op_exec = sorted((int(k.split(".")[1], 16), v) for k, v in kv.items() if re.fullmatch(r"opcode\.[0-9A-F]{2}", k))
    lines.extend([
        "",
        "## Executed opcodes",
        "",
        "| Byte | Mnemonic | Mode | Kind | Count |",
        "| --- | --- | --- | --- | --- |",
    ])
    for op, cnt in op_exec:
        mnem, mode, off = OPCODES[op]
        lines.append(f"| `${op:02X}` | `{mnem}` | `{mode}` | {'official' if off else 'unofficial'} | {cnt:,} |")

    content = "\n".join(lines) + "\n"
    if out_path:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(content)
    else:
        sys.stdout.write(content)


class SmbCoverage(unittest.TestCase):
    def need_games(self):
        rom, fm2 = _game_files()
        if not rom or not os.path.exists(rom):
            self.skipTest(f"missing {ROM_NAME} in RATNES_GAMES")
        if not fm2 or not os.path.exists(fm2):
            self.skipTest(f"missing {FM2_NAME} in RATNES_GAMES")
        return rom, fm2

    def test_smb_ending_coverage(self):
        rom, fm2 = self.need_games()
        with tempfile.TemporaryDirectory() as tmp:
            cov_path = os.path.join(tmp, "smb.cov")
            done = ratnes(
                "run", rom,
                "--movie", fm2,
                "--frames", ENDING_FRAMES,
                "--peek", "0770,075F,075C",
                "--time",
                "--coverage", cov_path,
                timeout=1800,
            )
            self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
            kv, peeks = _parse_kv_and_peeks(done.stdout)
            self.assertEqual(int(kv["frames"]), ENDING_FRAMES)
            self.assertEqual(peeks.get("0770"), "02")
            self.assertEqual(peeks.get("075F"), "07")
            self.assertEqual(peeks.get("075C"), "03")

            with open(cov_path, encoding="utf-8") as f:
                text = f.read()
            print("=== SMB_COVERAGE_BEGIN ===")
            sys.stdout.write(text)
            print("=== SMB_COVERAGE_END ===")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--render-md", metavar="COV_FILE")
    parser.add_argument("--repo-root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    parser.add_argument("--out")
    args = parser.parse_args()
    if args.render_md:
        render_markdown(args.render_md, args.repo_root, args.out)
    else:
        unittest.main()


if __name__ == "__main__":
    main()
