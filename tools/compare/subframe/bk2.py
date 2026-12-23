#!/usr/bin/env python3
"""Parse and convert BizHawk SubNESHawk (.bk2) movies and Core.bin savestates.

SubNESHawk format (BizHawk 2.9.1):
  - SubNESHawk.IEmulator.cs:11-92: each input log line is one FrameAdvance call.
    DoFrame loops one PPU dot per iteration via NES.do_single_step, ending when
    either a VBlank starts (frame_is_done, PPU.run.cs:1032/1065) or $4016.0 falls
    from 1 to 0 (controller_was_latched, NES.Core.cs:848-854).
  - If Reset is asserted on a line, SoftReset() fires when current_cycle
    (PPU dots since VBlank start / power-on / last SoftReset) equals
    floor(Reset Cycle) (SubNESHawk.IEmulator.cs:79-84, SubNESHawk.cs:62-70).
  - Power-on RAM: SyncSettings.InitialWRamStatePattern if non-empty, else
    stripes (0x00 if (i & 4) == 0 else 0xFF; NES.Core.cs:230-252).
  - If StartsFromSavestate is True, Core.bin is a zstd-compressed binary state
    containing NES.SyncState (NES.IStatable.cs:8-85), whose 2048-byte `ram`
    array follows the MOS6502X section (length-prefixed with uint32 2048).

Compact binary format (`RNSF` v1) used to stream large movies to the replay driver:
  Header:
    4 bytes: b"RNSF"
    uint8:   version = 1
    uint8:   flags (bit 0: has_initial_ram, bit 1: ram_stripes, bit 2: has_events)
    uint16:  reserved (0)
    uint32:  record_count
    uint32:  vblank_count (from Header.txt, or 0)
  Optional 2048 bytes: initial internal RAM (if flags & 1)
  If (flags & 4) == 0 (fast path: no Power/Reset/ResetCycle in any record):
    record_count * 2 bytes: (pad0, pad1) per record
  Else:
    record_count * 8 bytes: struct "<IBBBx" -> (reset_cycle, flags_pr, pad0, pad1)
      where flags_pr bit 0 = Power, bit 1 = Reset
"""
from __future__ import annotations

import argparse
import gzip
import io
import json
import os
import struct
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

# BizHawk ControllerNES button names -> ratnes bitmasks (A=0 .. Right=7).
BIZHAWK_BUTTON_MASK: Dict[str, int] = {
    "A": 0x01,
    "B": 0x02,
    "Select": 0x04,
    "Start": 0x08,
    "Up": 0x10,
    "Down": 0x20,
    "Left": 0x40,
    "Right": 0x80,
}

RNSF_MAGIC = b"RNSF"
RNSF_VERSION = 1
RNSF_FLAG_HAS_RAM = 0x01
RNSF_FLAG_RAM_STRIPES = 0x02
RNSF_FLAG_HAS_EVENTS = 0x04

RNST_MAGIC = b"RNST"
RNST_VERSION = 16  # nes::FORMAT_VERSION; the CONS section's layout below is unchanged since 6
RNST_RAM_OFFSET_IN_CONS = 1 + 8 + 32  # region(1) + ppu_wait(8) + 4*u64 counters(32)


@dataclass
class SubframeRecord:
    reset_cycle: int
    power: bool
    reset: bool
    pad0: int
    pad1: int


@dataclass
class Bk2Metadata:
    header: Dict[str, str]
    sync_settings: dict
    log_key: str
    starts_from_savestate: bool
    initial_ram_mode: str  # "savestate", "stripes", or "pattern:<hex>"
    initial_ram: Optional[bytes]
    vblank_count: int
    cycle_count: int


def _open_bk2_zip(path: str) -> zipfile.ZipFile:
    """Opens either a `.bk2` file or a `.zip` wrapping a single `.bk2`."""
    z = zipfile.ZipFile(path, "r")
    names = z.namelist()
    if "Input Log.txt" in names:
        return z
    bk2_members = [n for n in names if n.lower().endswith(".bk2")]
    if len(bk2_members) != 1:
        z.close()
        raise ValueError(f"Expected Input Log.txt or 1 .bk2 member in {path}, found {names}")
    inner = z.read(bk2_members[0])
    z.close()
    return zipfile.ZipFile(io.BytesIO(inner), "r")


def parse_header_txt(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = line.split(" ", 1)
        out[parts[0]] = parts[1].strip() if len(parts) > 1 else ""
    return out


def extract_core_bin_ram(core_bin: bytes) -> Tuple[bytes, dict]:
    """Decompresses BizHawk Core.bin (zstd) and extracts NES 2 KiB internal RAM.

    Layout from BizHawk 2.9.1:
      - NES.IStatable.cs:10-18:
          int32 version (4)
          int32 Frame
          int32 Lag
          bool  IsLag
          MOS6502X.SyncState:
            byte A, X, Y, P (4)
            uint16 PC (2)
            byte S (1)
            bool NMI, IRQ, RDY (3)
            int32 TotalExecutedCycles (4)
            int32 opcode (4)
            byte opcode2, opcode3 (2)
            uint16 ea (2)
            int32 alu_temp (4)
            int32 mi (4)
            bool iflag_pending, interrupt_pending, branch_irq_hack, rdy_freeze (4)
            int32 ext_ppu_cycle (4)
          Wait: MOS6502X.SyncState total = 4+2+1+3+4+4+2+2+4+4+4+4 = 38 bytes?
          Actually int/long/bool sizes in BizHawk Serializer vary slightly if
          TotalExecutedCycles is int64 (8) or opcode is int32. We parse the exact
          verified 2.9.1 layout (13 header + 44 CPU + 4 length = offset 61) and
          validate the length prefix == 2048 right before RAM and == 2048 right
          after RAM (CIRAM).
    """
    if core_bin[:4] == b"\x28\xb5\x2f\xfd":
        proc = subprocess.run(["zstd", "-d", "-c"], input=core_bin, capture_output=True, check=True)
        raw = proc.stdout
    else:
        raw = core_bin

    if len(raw) < 13 + 44 + 4 + 2048 + 4 + 2048:
        raise ValueError(f"Decompressed Core.bin too short: {len(raw)} bytes")

    version, frame, lag, is_lag = struct.unpack_from("<iii?", raw, 0)
    if version != 4:
        raise ValueError(f"Unsupported BizHawk NES state version {version} (expected 4)")

    # Locate the 2048-byte RAM array followed immediately by the 2048-byte CIRAM array.
    # In BizHawk 2.9.1 MOS6502X.SyncState is 44 bytes (offset 13..57), followed by
    # uint32(2048) at offset 57..61, then 2048 bytes RAM at 61..2109, then uint32(2048) at 2109..2113.
    ram_len_off = 57
    ram_len = struct.unpack_from("<I", raw, ram_len_off)[0]
    ciram_len = struct.unpack_from("<I", raw, ram_len_off + 4 + 2048)[0]
    if ram_len != 2048 or ciram_len != 2048:
        raise ValueError(
            f"Unexpected RAM/CIRAM length prefixes in Core.bin: {ram_len}, {ciram_len}"
        )

    a, x, y, p, pc, s, nmi, irq, rdy = struct.unpack_from("<BBBBHB???", raw, 13)
    ram = raw[ram_len_off + 4 : ram_len_off + 4 + 2048]
    ciram = raw[ram_len_off + 4 + 2048 + 4 : ram_len_off + 4 + 2048 + 4 + 2048]
    info = {
        "nes_state_version": version,
        "frame": frame,
        "lag": lag,
        "is_lag": is_lag,
        "cpu": {"A": a, "X": x, "Y": y, "P": p, "PC": pc, "S": s, "NMI": nmi, "IRQ": irq, "RDY": rdy},
        "ram_nonzero": sum(1 for b in ram if b != 0),
        "ciram_nonzero": sum(1 for b in ciram if b != 0),
        "decompressed_bytes": len(raw),
    }
    return ram, info


def parse_log_key(log_key_line: str) -> Tuple[List[int], List[int]]:
    """Parses `LogKey:...` into per-column button masks for P1 and P2."""
    if not log_key_line.startswith("LogKey:"):
        raise ValueError(f"Expected LogKey line, got {log_key_line!r}")
    sections = [s for s in log_key_line[len("LogKey:"):].split("#") if s]
    # Section 0: Reset Cycle|Power|Reset|
    p1_masks: List[int] = []
    p2_masks: List[int] = []
    for sec in sections[1:]:
        cols = [c for c in sec.split("|") if c]
        if not cols:
            continue
        if cols[0].startswith("P1 "):
            for col in cols:
                btn = col.split(" ", 1)[1]
                p1_masks.append(BIZHAWK_BUTTON_MASK[btn])
        elif cols[0].startswith("P2 "):
            for col in cols:
                btn = col.split(" ", 1)[1]
                p2_masks.append(BIZHAWK_BUTTON_MASK[btn])
    return p1_masks, p2_masks


def parse_input_line(
    line: str, p1_masks: Sequence[int], p2_masks: Sequence[int]
) -> SubframeRecord:
    """Parses one SubNESHawk `Input Log.txt` record line."""
    parts = line.split("|")
    # Format: |<reset_cycle>,<P><r>|<P1 buttons>|[<P2 buttons>|]
    if len(parts) < 4:
        raise ValueError(f"Malformed SubNESHawk input line: {line!r}")
    sys_field = parts[1]
    rc_str, pr_str = sys_field.split(",", 1)
    reset_cycle = int(rc_str.strip())
    power = len(pr_str) > 0 and pr_str[0] != "."
    reset = len(pr_str) > 1 and pr_str[1] != "."

    p1_str = parts[2]
    pad0 = 0
    for ch, mask in zip(p1_str, p1_masks):
        if ch != ".":
            pad0 |= mask

    pad1 = 0
    if p2_masks and len(parts) >= 5:
        p2_str = parts[3]
        for ch, mask in zip(p2_str, p2_masks):
            if ch != ".":
                pad1 |= mask

    return SubframeRecord(reset_cycle=reset_cycle, power=power, reset=reset, pad0=pad0, pad1=pad1)


def parse_bk2_text_log(lines: Iterable[str]) -> Tuple[List[int], List[int], List[SubframeRecord]]:
    """Parses an in-memory SubNESHawk Input Log.txt line iterable."""
    it = iter(lines)
    first = next(it).strip()
    if first != "[Input]":
        raise ValueError(f"Expected [Input], got {first!r}")
    log_key = next(it).strip()
    p1_masks, p2_masks = parse_log_key(log_key)
    records: List[SubframeRecord] = []
    for raw in it:
        line = raw.strip()
        if not line or line == "[/Input]":
            break
        records.append(parse_input_line(line, p1_masks, p2_masks))
    return p1_masks, p2_masks, records


def read_bk2_metadata(bk2_path: str) -> Tuple[Bk2Metadata, Optional[dict]]:
    """Reads Header.txt, SyncSettings.json, LogKey, and optional Core.bin RAM."""
    with _open_bk2_zip(bk2_path) as bz:
        header = parse_header_txt(bz.read("Header.txt").decode("utf-8", errors="replace"))
        sync_settings = {}
        if "SyncSettings.json" in bz.namelist():
            sync_settings = json.loads(bz.read("SyncSettings.json").decode("utf-8"))
        with bz.open("Input Log.txt") as f:
            _ = f.readline()
            log_key = f.readline().decode("utf-8").strip()

        starts_from_state = header.get("StartsFromSavestate", "").lower() == "true"
        core_info = None
        initial_ram: Optional[bytes] = None
        if starts_from_state and "Core.bin" in bz.namelist():
            initial_ram, core_info = extract_core_bin_ram(bz.read("Core.bin"))
            ram_mode = "savestate"
        else:
            pat = sync_settings.get("o", {}).get("InitialWRamStatePattern")
            if pat:
                pat_bytes = bytes(int(b) & 0xFF for b in pat)
                initial_ram = bytes(pat_bytes[i % len(pat_bytes)] for i in range(2048))
                ram_mode = "pattern:" + pat_bytes.hex()
            else:
                ram_mode = "stripes"

        meta = Bk2Metadata(
            header=header,
            sync_settings=sync_settings,
            log_key=log_key,
            starts_from_savestate=starts_from_state,
            initial_ram_mode=ram_mode,
            initial_ram=initial_ram,
            vblank_count=int(header.get("vblankCount", "0") or 0),
            cycle_count=int(header.get("CycleCount", "0") or 0),
        )
        return meta, core_info


def convert_bk2_to_rnsf(bk2_path: str, out_path: str) -> dict:
    """Converts a SubNESHawk .bk2 (or .bk2.zip) to compact RNSF (optionally .gz)."""
    meta, core_info = read_bk2_metadata(bk2_path)
    p1_masks, p2_masks = parse_log_key(meta.log_key)

    # Fast byte-level parsing for multi-million-line logs.
    p1_count = len(p1_masks)
    p2_count = len(p2_masks)
    dot = ord(".")

    has_events = False
    pads_buf = bytearray()
    events_buf = bytearray()
    count = 0
    power_count = 0
    reset_count = 0
    nonzero_rc_count = 0

    with _open_bk2_zip(bk2_path) as bz:
        with bz.open("Input Log.txt") as f:
            f.readline()  # [Input]
            f.readline()  # LogKey:...
            for raw in f:
                if raw.startswith(b"[/Input]"):
                    break
                if not raw.startswith(b"|"):
                    continue
                parts = raw.split(b"|")
                sys_part = parts[1]
                comma = sys_part.find(b",")
                rc = int(sys_part[:comma])
                pr = sys_part[comma + 1 :]
                pw = 1 if (len(pr) > 0 and pr[0] != dot) else 0
                rs = 2 if (len(pr) > 1 and pr[1] != dot) else 0
                if rc != 0:
                    nonzero_rc_count += 1
                if pw:
                    power_count += 1
                if rs:
                    reset_count += 1

                p1_bytes = parts[2]
                pad0 = 0
                for j in range(p1_count):
                    if p1_bytes[j] != dot:
                        pad0 |= p1_masks[j]

                pad1 = 0
                if p2_count:
                    p2_bytes = parts[3]
                    for j in range(p2_count):
                        if p2_bytes[j] != dot:
                            pad1 |= p2_masks[j]

                if not has_events and (rc != 0 or pw != 0 or rs != 0):
                    # Upgrade already-collected pad records into event records.
                    has_events = True
                    for idx in range(0, len(pads_buf), 2):
                        events_buf.extend(struct.pack("<IBBBx", 0, 0, pads_buf[idx], pads_buf[idx + 1]))
                    pads_buf.clear()

                if has_events:
                    events_buf.extend(struct.pack("<IBBBx", rc, pw | rs, pad0, pad1))
                else:
                    pads_buf.append(pad0)
                    pads_buf.append(pad1)
                count += 1

    flags = 0
    if meta.initial_ram is not None:
        flags |= RNSF_FLAG_HAS_RAM
    if meta.initial_ram_mode == "stripes":
        flags |= RNSF_FLAG_RAM_STRIPES
    if has_events:
        flags |= RNSF_FLAG_HAS_EVENTS

    header_bytes = struct.pack(
        "<4sBBHII",
        RNSF_MAGIC,
        RNSF_VERSION,
        flags,
        0,
        count,
        meta.vblank_count,
    )
    body = bytes(events_buf if has_events else pads_buf)

    opener = gzip.open if out_path.endswith(".gz") else open
    with opener(out_path, "wb") as out:
        out.write(header_bytes)
        if meta.initial_ram is not None:
            out.write(meta.initial_ram)
        out.write(body)

    return {
        "records": count,
        "vblank_count": meta.vblank_count,
        "cycle_count": meta.cycle_count,
        "has_events": has_events,
        "power_count": power_count,
        "reset_count": reset_count,
        "nonzero_reset_cycle_count": nonzero_rc_count,
        "initial_ram_mode": meta.initial_ram_mode,
        "core_info": core_info,
        "out_path": out_path,
        "out_bytes": os.path.getsize(out_path),
    }


def read_rnsf(path: str) -> Tuple[int, int, Optional[bytes], bool, bytes]:
    """Reads an RNSF file (.rnsf or .rnsf.gz).

    Returns (flags, vblank_count, initial_ram, has_events, payload_bytes).
    """
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rb") as f:
        data = f.read()
    return parse_rnsf_bytes(data)


def parse_rnsf_bytes(data: bytes) -> Tuple[int, int, Optional[bytes], bool, bytes]:
    if len(data) < 16:
        raise ValueError("RNSF truncated header")
    magic, version, flags, _res, count, vblank_count = struct.unpack_from("<4sBBHII", data, 0)
    if magic != RNSF_MAGIC or version != RNSF_VERSION:
        raise ValueError(f"Bad RNSF header: magic={magic!r}, version={version}")
    off = 16
    initial_ram = None
    if flags & RNSF_FLAG_HAS_RAM:
        initial_ram = data[off : off + 2048]
        if len(initial_ram) != 2048:
            raise ValueError("RNSF truncated initial RAM")
        off += 2048
    has_events = bool(flags & RNSF_FLAG_HAS_EVENTS)
    rec_size = 8 if has_events else 2
    payload = data[off:]
    if len(payload) != count * rec_size:
        raise ValueError(f"RNSF payload size {len(payload)} != {count} * {rec_size}")
    return flags, vblank_count, initial_ram, has_events, payload


def patch_ratnes_savestate_ram(
    state_bytes: bytes,
    ram_2048: Optional[bytes] = None,
    *,
    ppu_dot: Optional[int] = None,
    apu_odd_cycle: Optional[bool] = None,
) -> bytes:
    """Patches internal RAM and optional power-on PPU dot / APU parity in an RNST savestate."""
    if ram_2048 is not None and len(ram_2048) != 2048:
        raise ValueError(f"Expected 2048 RAM bytes, got {len(ram_2048)}")
    if len(state_bytes) < 14 or state_bytes[:4] != RNST_MAGIC:
        raise ValueError("Not a valid RNST savestate")
    version = struct.unpack_from("<H", state_bytes, 4)[0]
    if version != RNST_VERSION:
        raise ValueError(f"Unsupported RNST version {version} (expected {RNST_VERSION})")
    out = bytearray(state_bytes)
    pos = 6
    found_cons = False
    while pos + 8 <= len(out):
        tag = bytes(out[pos : pos + 4])
        sec_len = struct.unpack_from("<I", out, pos + 4)[0]
        sec_start = pos + 8
        sec_end = sec_start + sec_len
        if sec_end > len(out):
            raise ValueError(f"Truncated RNST section {tag!r}")
        if tag == b"CONS":
            found_cons = True
            if ram_2048 is not None:
                if RNST_RAM_OFFSET_IN_CONS + 2048 > sec_len:
                    raise ValueError("CONS section too short for 2048-byte RAM")
                ram_start = sec_start + RNST_RAM_OFFSET_IN_CONS
                out[ram_start : ram_start + 2048] = ram_2048
        elif tag == b"PPU\x00" and ppu_dot is not None:
            if not (0 <= ppu_dot < 341):
                raise ValueError(f"Invalid ppu_dot: {ppu_dot}")
            struct.pack_into("<H", out, sec_start + 3, ppu_dot)
        elif tag == b"APU\x00" and apu_odd_cycle is not None:
            out[sec_start + 1] = 1 if apu_odd_cycle else 0
        pos = sec_end
    if not found_cons:
        raise ValueError("Missing CONS section in RNST savestate")
    return bytes(out)


def records_to_pipe_commands(
    records: Sequence[SubframeRecord],
    *,
    batch_size: int = 1000,
    reset_hold_cycles: int = 1,
    dots_per_cpu_cycle: int = 3,
) -> List[str]:
    """Converts a sequence of SubframeRecords into ratnes pipe commands.

    Non-reset records are grouped into `step_subframe <hex_pairs>` commands.
    Records with `reset=True` emit `step_cycles` up to `reset_cycle // dots_per_cpu_cycle`
    CPU cycles followed by `step_cycles <reset_hold_cycles> <p0> <p1> reset`.
    """
    cmds: List[str] = []
    batch: List[str] = []

    def flush_batch() -> None:
        if batch:
            cmds.append("step_subframe " + "".join(batch))
            batch.clear()

    for rec in records:
        if rec.power or rec.reset:
            flush_batch()
            if rec.reset:
                pre_cycles = rec.reset_cycle // dots_per_cpu_cycle
                if pre_cycles > 0:
                    cmds.append(f"step_cycles {pre_cycles} {rec.pad0:02x} {rec.pad1:02x}")
                cmds.append(
                    f"step_cycles {reset_hold_cycles} {rec.pad0:02x} {rec.pad1:02x} reset"
                )
        else:
            batch.append(f"{rec.pad0:02x}{rec.pad1:02x}")
            if len(batch) >= batch_size:
                flush_batch()

    flush_batch()
    return cmds


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Convert a BizHawk SubNESHawk .bk2 to RNSF.")
    p.add_argument("bk2", help="Input .bk2 or .bk2.zip path")
    p.add_argument("-o", "--out", required=True, help="Output .rnsf or .rnsf.gz path")
    args = p.parse_args(argv)
    info = convert_bk2_to_rnsf(args.bk2, args.out)
    print(json.dumps(info, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
