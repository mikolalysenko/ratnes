#!/usr/bin/env python3
"""Replay a SubNESHawk (.bk2 or .rnsf/.rnsf.gz) movie on `ratnes pipe`.

Drives `ratnes pipe` with `step_subframe`, `step_cycles`, `ppu`, `peek`,
`save`/`load` (to apply Core.bin initial RAM when present), `time`, and `hash`.
All movie interpretation and observation stay here in Python.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
from typing import Dict, List, Optional, Sequence, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import bk2  # noqa: E402

START = 0x08


def _has_start(pad0: int, pad1: int) -> bool:
    return bool((pad0 | pad1) & START)


def _batch_len(pads: Sequence[Tuple[int, int]]) -> int:
    """How many of the records `pads` to send in one `step_subframe` while no
    Start has been seen to drive the console: those before the first record
    that holds Start, or that record alone if it comes first.

    A strobe that ends as a vertical blank starts ends two records, the second
    after zero cycles (docs/pipe-protocol.md). A longer batch does not show
    which record that was; a record sent alone reports `stepped_cycles` 0
    exactly when it was. So a record with Start is never sent with others.
    """
    for j, (p0, p1) in enumerate(pads):
        if _has_start(p0, p1):
            return max(j, 1)
    return len(pads)


def _make_rnm_power_on(
    region: str,
    ram_mode: str,
    alignment: int,
    ane_magic: int,
    lxa_magic: int,
) -> str:
    lines = [
        "rnm 1",
        f"region {region}",
        f"power-on.ram {ram_mode}",
        f"power-on.alignment {alignment}",
    ]
    if ane_magic != 0xEE:
        lines.append(f"power-on.ane-magic {ane_magic:02x}")
    if lxa_magic != 0xFF:
        lines.append(f"power-on.lxa-magic {lxa_magic:02x}")
    lines.extend(["port0 gamepad", "port1 gamepad", "port2 none"])
    return "\n".join(lines) + "\n"


def _extract_rom_to_tmp(rom_spec: str, tmpdir: str) -> str:
    if rom_spec.lower().endswith(".zip") and os.path.isfile(rom_spec):
        with zipfile.ZipFile(rom_spec, "r") as z:
            nes_names = [n for n in z.namelist() if n.lower().endswith(".nes")]
            if not nes_names:
                raise ValueError(f"No .nes member found in {rom_spec}")
            data = z.read(nes_names[0])
        out = os.path.join(tmpdir, os.path.basename(nes_names[0]))
        with open(out, "wb") as f:
            f.write(data)
        return out
    return rom_spec


class PipeDriver:
    def __init__(self, ratnes_bin: str, rom_path: str, movie_path: Optional[str] = None):
        cmd = [ratnes_bin, "pipe", rom_path]
        if movie_path is not None:
            cmd.extend(["--movie", movie_path, "--force"])
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.greeting = self.readline()
        if not self.greeting.startswith("ok ratnes-pipe "):
            raise RuntimeError(f"Unexpected greeting: {self.greeting!r}")

    def readline(self) -> str:
        assert self.proc.stdout is not None
        raw = self.proc.stdout.readline()
        if not raw:
            err = ""
            if self.proc.stderr is not None:
                err = self.proc.stderr.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"ratnes pipe closed stdout unexpectedly: {err}")
        return raw.decode("utf-8").rstrip("\r\n")

    def read_exact(self, n: int) -> bytes:
        assert self.proc.stdout is not None
        buf = bytearray()
        while len(buf) < n:
            chunk = self.proc.stdout.read(n - len(buf))
            if not chunk:
                raise RuntimeError(f"Short read: wanted {n}, got {len(buf)}")
            buf.extend(chunk)
        return bytes(buf)

    def cmd(self, line: str) -> str:
        assert self.proc.stdin is not None
        self.proc.stdin.write((line + "\n").encode("utf-8"))
        self.proc.stdin.flush()
        return self.readline()

    def send_batch(self, lines: Sequence[str]) -> List[str]:
        assert self.proc.stdin is not None
        self.proc.stdin.write(("\n".join(lines) + "\n").encode("utf-8"))
        self.proc.stdin.flush()
        return [self.readline() for _ in lines]

    def step_frame_video(self, pad0: int = 0, pad1: int = 0) -> Tuple[int, int, bytes]:
        assert self.proc.stdin is not None
        self.proc.stdin.write(f"step {pad0:02x} {pad1:02x}\n".encode("utf-8"))
        self.proc.stdin.flush()
        hdr = self.readline()
        parts = hdr.split(" ")
        if parts[0] != "frame" or len(parts) != 5:
            raise RuntimeError(f"Expected frame reply, got {hdr!r}")
        frames, cycles, vlen, alen = map(int, parts[1:])
        video = self.read_exact(vlen)
        _audio = self.read_exact(alen)
        trailer = self.read_exact(4)
        if trailer != b"end\n":
            raise RuntimeError(f"Bad frame trailer: {trailer!r}")
        return frames, cycles, video

    def palette(self) -> bytes:
        assert self.proc.stdin is not None
        self.proc.stdin.write(b"palette\n")
        self.proc.stdin.flush()
        hdr = self.readline()
        parts = hdr.split(" ")
        if parts[0] != "data" or len(parts) != 2:
            raise RuntimeError(f"Expected data reply, got {hdr!r}")
        data = self.read_exact(int(parts[1]))
        trailer = self.read_exact(4)
        if trailer != b"end\n":
            raise RuntimeError(f"Bad data trailer: {trailer!r}")
        return data

    def quit(self) -> None:
        try:
            r = self.cmd("quit")
            if not r.startswith("ok "):
                raise RuntimeError(f"quit failed: {r!r}")
            self.proc.wait(timeout=15)
        finally:
            self.close()

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        for s in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            if s is not None and not s.closed:
                s.close()


def _parse_watch_addrs(spec: str) -> List[int]:
    if not spec:
        return []
    return [int(tok.strip(), 16) for tok in spec.split(",") if tok.strip()]


def _parse_end_cond(spec: str) -> List[Tuple[int, int]]:
    """Parses e.g. '0770=02,075f=07' into [(0x0770, 0x02), (0x075F, 0x07)]."""
    if not spec:
        return []
    out: List[Tuple[int, int]] = []
    for item in spec.split(","):
        item = item.strip()
        if not item:
            continue
        addr_s, val_s = item.split("=", 1)
        out.append((int(addr_s, 16), int(val_s, 16)))
    return out


def replay(
    *,
    ratnes_bin: str,
    rom_spec: str,
    input_path: str,
    watch_addrs: Sequence[int] = (),
    end_cond: Sequence[Tuple[int, int]] = (),
    alignment: int = 0,
    ane_magic: int = 0xEE,
    lxa_magic: int = 0xFF,
    init_ppu_dot: Optional[int] = None,
    init_apu_odd: Optional[bool] = None,
    ram_override: Optional[str] = None,
    no_core_ram: bool = False,
    reset_hold_cycles: int = 1,
    batch_size: int = 900,
    max_vblanks: Optional[int] = None,
    max_records: Optional[int] = None,
    post_frames: int = 0,
    sample_interval: int = 1,
    progress_interval: int = 600,
    desync_vblanks: int = 15,
    trace_vblanks: Optional[Tuple[int, int]] = None,
    dump_final_ram: Optional[str] = None,
    dump_final_pixels: Optional[str] = None,
    dump_ram_at: Optional[Sequence[int]] = None,
    verbose: bool = False,
) -> dict:
    t0 = time.monotonic()

    if input_path == "-":
        raw = sys.stdin.buffer.read()
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        flags, expected_vblanks, initial_ram, has_events, payload = bk2.parse_rnsf_bytes(raw)
    elif input_path.endswith(".rnsf") or input_path.endswith(".rnsf.gz"):
        flags, expected_vblanks, initial_ram, has_events, payload = bk2.read_rnsf(input_path)
    else:
        # Convert .bk2 directly in a temp file.
        with tempfile.TemporaryDirectory(prefix="subf_conv_") as ctmp:
            tmp_rnsf = os.path.join(ctmp, "movie.rnsf")
            bk2.convert_bk2_to_rnsf(input_path, tmp_rnsf)
            flags, expected_vblanks, initial_ram, has_events, payload = bk2.read_rnsf(tmp_rnsf)

    rec_size = 8 if has_events else 2
    total_records = len(payload) // rec_size
    if max_records is not None:
        total_records = min(total_records, max_records)
    if max_vblanks is None:
        # Hard frame budget: movie's own vblank count plus margin, or 18,500.
        max_vblanks = (expected_vblanks + 1200) if expected_vblanks > 0 else 18500

    if no_core_ram:
        initial_ram = None

    # Determine PowerOn RAM mode for ratnes startup.
    if ram_override is not None:
        power_ram_mode = ram_override
        initial_ram = None
    elif flags & bk2.RNSF_FLAG_RAM_STRIPES:
        power_ram_mode = "stripes"
    else:
        power_ram_mode = "fill:00"

    use_rnm = not (
        power_ram_mode == "fill:00"
        and alignment == 0
        and ane_magic == 0xEE
        and lxa_magic == 0xFF
    )

    dump_ram_targets = set(dump_ram_at or ())
    watch_list = sorted(set(watch_addrs) | {a for a, _ in end_cond})
    # Compute minimal contiguous peek span covering watch_list if non-empty.
    peek_start = min(watch_list) if watch_list else 0
    peek_len = (max(watch_list) - peek_start + 1) if watch_list else 0

    with tempfile.TemporaryDirectory(prefix="ratnes_subf_") as tmp:
        rom_path = _extract_rom_to_tmp(rom_spec, tmp)
        rnm_path = None
        if use_rnm:
            rnm_path = os.path.join(tmp, "poweron.rnm")
            with open(rnm_path, "w", encoding="utf-8") as f:
                f.write(_make_rnm_power_on("ntsc", power_ram_mode, alignment, ane_magic, lxa_magic))

        drv = PipeDriver(ratnes_bin, rom_path, rnm_path)
        try:
            # Apply Core.bin initial RAM and/or power-on PPU dot / APU parity via save -> patch -> load.
            ram_applied = "power_on:" + power_ram_mode
            if initial_ram is not None or init_ppu_dot is not None or init_apu_odd is not None:
                st_path = os.path.join(tmp, "init.state")
                r_save = drv.cmd(f"save {st_path}")
                if not r_save.startswith("ok saved "):
                    raise RuntimeError(f"Initial save failed: {r_save!r}")
                with open(st_path, "rb") as sf:
                    st_bytes = sf.read()
                patched = bk2.patch_ratnes_savestate_ram(
                    st_bytes,
                    initial_ram,
                    ppu_dot=init_ppu_dot,
                    apu_odd_cycle=init_apu_odd,
                )
                with open(st_path, "wb") as sf:
                    sf.write(patched)
                r_load = drv.cmd(f"load {st_path}")
                if not r_load.startswith("ok loaded "):
                    raise RuntimeError(f"Patched load failed: {r_load!r}")
                if initial_ram is not None:
                    ram_applied = "core_bin_2048"

            cursor = 0
            vblanks_done = 0
            total_stepped_cycles = 0
            frames = 0
            cycles = 0
            scanline = 0
            dot = 0
            pc = 0

            # The first record holding Start that was consumed, and the first
            # that drove at least one cycle; each with the vblanks observed
            # before the frame it belongs to.
            first_start_vblank: Optional[int] = None
            first_start_record: Optional[int] = None
            first_effective_start_vblank: Optional[int] = None
            first_effective_start_record: Optional[int] = None
            first_pc_below_rom: Optional[dict] = None
            first_pc_in_ram: Optional[dict] = None
            first_end_cond: Optional[dict] = None
            watch_transitions: List[dict] = []
            prev_watch: Optional[Tuple[int, ...]] = None
            dumped_rams: Dict[int, str] = {}
            vblank_trace: List[dict] = []
            max_records_in_one_frame = 0
            cur_frame_records = 0
            cur_frame_cycles = 0
            entered_subframe_mode = False
            consecutive_single_rec_frames = 0
            desync_detected: Optional[dict] = None
            last_multi_rec_frame: Optional[dict] = None

            def note_start(rec_idx: int, pad0: int, pad1: int, cur_vbl: int, drove: bool) -> None:
                nonlocal first_start_vblank, first_start_record
                nonlocal first_effective_start_vblank, first_effective_start_record
                if not _has_start(pad0, pad1):
                    return
                if first_start_record is None:
                    first_start_record = rec_idx
                    first_start_vblank = cur_vbl
                if drove and first_effective_start_record is None:
                    first_effective_start_record = rec_idx
                    first_effective_start_vblank = cur_vbl

            def note_subframe_starts(first_rec: int, pads: Sequence[Tuple[int, int]], stepped: int) -> None:
                """Bills Start on the records one `step_subframe` consumed, while
                no Start has driven the console."""
                for j, (p0, p1) in enumerate(pads):
                    if not _has_start(p0, p1):
                        continue
                    # _batch_len sent this record alone. With no cycle stepped
                    # it is the one the last vblank ended after zero cycles,
                    # and belongs to the frame that vblank ended.
                    if stepped == 0:
                        note_start(first_rec + j, p0, p1, vblanks_done - 1, False)
                    else:
                        note_start(first_rec + j, p0, p1, vblanks_done, True)
                    return

            def sample_at_vblank(cur_frames: int, cur_cycles: int, cur_pc: int) -> None:
                nonlocal prev_watch, first_pc_below_rom, first_pc_in_ram, first_end_cond
                if first_pc_below_rom is None and cur_pc < 0x8000 and cur_frames > 0:
                    first_pc_below_rom = {
                        "frame": cur_frames,
                        "cycles": cur_cycles,
                        "record": cursor,
                        "pc": f"{cur_pc:04X}",
                    }
                if first_pc_in_ram is None and cur_pc < 0x2000 and cur_frames > 0:
                    first_pc_in_ram = {
                        "frame": cur_frames,
                        "cycles": cur_cycles,
                        "record": cursor,
                        "pc": f"{cur_pc:04X}",
                    }

                if watch_list and (cur_frames % sample_interval == 0):
                    r_pk = drv.cmd(f"peek {peek_start:04x} {peek_len}")
                    if not r_pk.startswith("ok peek "):
                        raise RuntimeError(f"peek failed: {r_pk!r}")
                    hex_str = r_pk.split(" ")[3]
                    raw_mem = bytes.fromhex(hex_str)
                    vals = tuple(raw_mem[a - peek_start] for a in watch_list)
                    if vals != prev_watch:
                        prev_watch = vals
                        entry = {
                            "frame": cur_frames,
                            "cycles": cur_cycles,
                            "record": cursor,
                            "pc": f"{cur_pc:04X}",
                            "values": {f"{a:04X}": f"{v:02X}" for a, v in zip(watch_list, vals)},
                        }
                        watch_transitions.append(entry)
                        if verbose:
                            print(
                                f"  [f={cur_frames} rec={cursor} cyc={cur_cycles} pc={cur_pc:04X}] "
                                + " ".join(f"{a:04X}={v:02X}" for a, v in zip(watch_list, vals)),
                                file=sys.stderr,
                                flush=True,
                            )
                    if end_cond and first_end_cond is None:
                        val_map = dict(zip(watch_list, vals))
                        if all(val_map[a] == expected for a, expected in end_cond):
                            first_end_cond = {
                                "frame": cur_frames,
                                "cycles": cur_cycles,
                                "record": cursor,
                                "pc": f"{cur_pc:04X}",
                            }

                if cur_frames in dump_ram_targets:
                    r_all = drv.cmd("peek 0000 2048")
                    dumped_rams[cur_frames] = r_all.split(" ")[3]

            # Main replay loop.
            while cursor < total_records:
                if max_vblanks is not None and vblanks_done >= max_vblanks:
                    break

                if not has_events:
                    end = min(total_records, cursor + batch_size)
                    if first_effective_start_record is None:
                        end = cursor + _batch_len(
                            [(payload[k * 2], payload[k * 2 + 1]) for k in range(cursor, end)]
                        )
                    chunk = payload[cursor * 2 : end * 2]
                    hex_chunk = chunk.hex()
                    reply = drv.cmd(f"step_subframe {hex_chunk}")
                    if not reply.startswith("ok subframe "):
                        raise RuntimeError(f"step_subframe failed at rec {cursor}: {reply!r}")
                    parts = reply.split(" ")
                    consumed = int(parts[2])
                    hit_vbl = int(parts[3])
                    stepped = int(parts[4])
                    frames = int(parts[5])
                    cycles = int(parts[6])
                    scanline = int(parts[7])
                    dot = int(parts[8])
                    pc = int(parts[9], 16)

                    if first_effective_start_record is None:
                        note_subframe_starts(
                            cursor, [(chunk[j * 2], chunk[j * 2 + 1]) for j in range(consumed)], stepped
                        )

                    cursor += consumed
                    cur_frame_records += consumed
                    cur_frame_cycles += stepped
                    total_stepped_cycles += stepped

                    if first_pc_below_rom is None and pc < 0x8000 and frames > 0:
                        first_pc_below_rom = {
                            "frame": frames,
                            "cycles": cycles,
                            "record": cursor,
                            "pc": f"{pc:04X}",
                        }
                    if first_pc_in_ram is None and pc < 0x2000 and frames > 0:
                        first_pc_in_ram = {
                            "frame": frames,
                            "cycles": cycles,
                            "record": cursor,
                            "pc": f"{pc:04X}",
                        }

                    if hit_vbl:
                        if cur_frame_records > max_records_in_one_frame:
                            max_records_in_one_frame = cur_frame_records
                        if cur_frame_records > 10:
                            entered_subframe_mode = True
                            consecutive_single_rec_frames = 0
                            last_multi_rec_frame = {
                                "frame": frames,
                                "record": cursor,
                                "recs_in_frame": cur_frame_records,
                                "cycles": cycles,
                                "pc": f"{pc:04X}",
                            }
                        elif entered_subframe_mode and cur_frame_records == 1 and cursor < total_records:
                            consecutive_single_rec_frames += 1
                        else:
                            consecutive_single_rec_frames = 0

                        if trace_vblanks and trace_vblanks[0] <= frames <= trace_vblanks[1]:
                            r100 = drv.cmd("peek 0100 1").split(" ")[3]
                            vblank_trace.append(
                                {
                                    "frame": frames,
                                    "record": cursor,
                                    "recs_in_frame": cur_frame_records,
                                    "cyc_in_frame": cur_frame_cycles,
                                    "cycles": cycles,
                                    "sl": scanline,
                                    "dot": dot,
                                    "pc": f"{pc:04X}",
                                    "ram_0100": r100,
                                }
                            )
                        prev_recs = cur_frame_records
                        cur_frame_records = 0
                        cur_frame_cycles = 0
                        vblanks_done += 1
                        sample_at_vblank(frames, cycles, pc)
                        if verbose and progress_interval > 0 and (frames % progress_interval == 0):
                            w_str = ""
                            if watch_list and prev_watch is not None:
                                w_str = " " + " ".join(
                                    f"{a:04X}={v:02X}" for a, v in zip(watch_list, prev_watch)
                                )
                            print(
                                f"  [progress f={frames} rec={cursor} (+{prev_recs}) cyc={cycles} pc={pc:04X}{w_str}]",
                                file=sys.stderr,
                                flush=True,
                            )
                        if (
                            desync_vblanks > 0
                            and consecutive_single_rec_frames >= desync_vblanks
                        ):
                            desync_detected = {
                                "frame": frames,
                                "record": cursor,
                                "cycles": cycles,
                                "pc": f"{pc:04X}",
                                "consecutive_no_strobe_frames": consecutive_single_rec_frames,
                                "last_multi_rec_frame": last_multi_rec_frame,
                            }
                            if verbose:
                                print(
                                    f"  [DESYNC STOPPED f={frames} rec={cursor} cyc={cycles} pc={pc:04X} "
                                    f"no_strobe_run={consecutive_single_rec_frames}]",
                                    file=sys.stderr,
                                    flush=True,
                                )
                            break
                else:
                    # Event-aware path: group contiguous non-power/non-reset records.
                    rc, pr_flags, p0, p1 = struct.unpack_from("<IBBBx", payload, cursor * 8)
                    if pr_flags != 0:
                        drove = 0
                        if pr_flags & 2:  # Reset
                            # Convert PPU dot reset_cycle to CPU cycles (NTSC 3 dots/cycle).
                            r_ppu = drv.cmd("ppu").split(" ")
                            cur_sl, cur_dot = int(r_ppu[2]), int(r_ppu[3])
                            # PPU dots elapsed since VBlank start (scanline 241, dot 1):
                            if cur_sl >= 241:
                                cur_vbl_dots = (cur_sl - 241) * 341 + cur_dot
                            else:
                                cur_vbl_dots = (262 - 241 + cur_sl) * 341 + cur_dot
                            delta_dots = max(0, rc - cur_vbl_dots)
                            pre_cyc = delta_dots // 3
                            if pre_cyc > 0:
                                drv.cmd(f"step_cycles {pre_cyc} {p0:02x} {p1:02x}")
                                total_stepped_cycles += pre_cyc
                            r_rst = drv.cmd(
                                f"step_cycles {reset_hold_cycles} {p0:02x} {p1:02x} reset"
                            )
                            parts = r_rst.split(" ")
                            frames = int(parts[3])
                            cycles = int(parts[4])
                            scanline = int(parts[5])
                            dot = int(parts[6])
                            total_stepped_cycles += reset_hold_cycles
                            drove = pre_cyc + reset_hold_cycles
                        else:
                            # A power record steps nothing here. Like the
                            # step_cycles of a reset record, this drops a
                            # record owed by the last vblank
                            # (docs/pipe-protocol.md).
                            r_drop = drv.cmd(f"step_cycles 0 {p0:02x} {p1:02x}")
                            if not r_drop.startswith("ok cycles "):
                                raise RuntimeError(f"step_cycles failed at rec {cursor}: {r_drop!r}")
                        note_start(cursor, p0, p1, vblanks_done, drove > 0)
                        cursor += 1
                    else:
                        pads: List[Tuple[int, int]] = []
                        j = cursor
                        while j < total_records and len(pads) < batch_size:
                            _, pr_f, b0, b1 = struct.unpack_from("<IBBBx", payload, j * 8)
                            if pr_f != 0:
                                break
                            pads.append((b0, b1))
                            j += 1
                        if first_effective_start_record is None:
                            pads = pads[: _batch_len(pads)]
                        reply = drv.cmd(
                            "step_subframe " + "".join(f"{b0:02x}{b1:02x}" for b0, b1 in pads)
                        )
                        if not reply.startswith("ok subframe "):
                            raise RuntimeError(f"step_subframe failed at rec {cursor}: {reply!r}")
                        parts = reply.split(" ")
                        consumed = int(parts[2])
                        hit_vbl = int(parts[3])
                        stepped = int(parts[4])
                        frames = int(parts[5])
                        cycles = int(parts[6])
                        scanline = int(parts[7])
                        dot = int(parts[8])
                        pc = int(parts[9], 16)
                        if first_effective_start_record is None:
                            note_subframe_starts(cursor, pads[:consumed], stepped)
                        cursor += consumed
                        cur_frame_records += consumed
                        total_stepped_cycles += stepped
                        if hit_vbl:
                            if cur_frame_records > max_records_in_one_frame:
                                max_records_in_one_frame = cur_frame_records
                            cur_frame_records = 0
                            vblanks_done += 1
                            sample_at_vblank(frames, cycles, pc)

            # Optional trailing zero-input frames after the movie's last input record
            # (TASVideos movies stop at the last input, before Mario touches the axe).
            post_done = 0
            while post_done < post_frames and desync_detected is None and cursor >= total_records:
                r_sn = drv.cmd("step_n 1 00 00")
                if not r_sn.startswith("ok stepped "):
                    raise RuntimeError(f"post step_n failed: {r_sn!r}")
                r_ppu = drv.cmd("ppu").split(" ")
                frames = int(r_ppu[4])
                cycles = int(r_ppu[5])
                pc = int(r_ppu[6], 16)
                vblanks_done += 1
                post_done += 1
                sample_at_vblank(frames, cycles, pc)

            r_time = drv.cmd("time")
            r_hash = drv.cmd("hash")
            r_ppu_end = drv.cmd("ppu")
            final_ram_hex = drv.cmd("peek 0000 2048").split(" ")[3]
            if dump_final_ram:
                with open(dump_final_ram, "wb") as f:
                    f.write(bytes.fromhex(final_ram_hex))

            final_frame_info = None
            if dump_final_pixels:
                # Capture one final frame with zero input to read full 256x240 9-bit pixels + palette.
                pal = drv.palette()
                f_fr, f_cy, vid = drv.step_frame_video(0, 0)
                with open(dump_final_pixels, "wb") as f:
                    f.write(pal)
                    f.write(vid)
                final_frame_info = {"frame": f_fr, "cycles": f_cy, "bytes": len(pal) + len(vid)}

            drv.quit()
        except Exception:
            drv.close()
            raise

    elapsed = round(time.monotonic() - t0, 3)
    return {
        "records_total": total_records,
        "records_consumed": cursor,
        "vblanks_expected": expected_vblanks,
        "vblanks_observed": vblanks_done,
        "max_records_in_one_frame": max_records_in_one_frame,
        "ram_applied": ram_applied,
        "alignment": alignment,
        "init_ppu_dot": init_ppu_dot,
        "init_apu_odd": init_apu_odd,
        "ane_magic": f"{ane_magic:02x}",
        "lxa_magic": f"{lxa_magic:02x}",
        "time_reply": r_time,
        "hash_reply": r_hash,
        "ppu_end_reply": r_ppu_end,
        "first_start_vblank": first_start_vblank,
        "first_start_record": first_start_record,
        "first_effective_start_vblank": first_effective_start_vblank,
        "first_effective_start_record": first_effective_start_record,
        "first_pc_below_rom": first_pc_below_rom,
        "first_pc_in_ram": first_pc_in_ram,
        "first_end_cond": first_end_cond,
        "desync_detected": desync_detected,
        "watch_transitions": watch_transitions,
        "vblank_trace": vblank_trace,
        "final_watch": {
            f"{a:04X}": final_ram_hex[a * 2 : a * 2 + 2] for a in watch_list
        },
        "dumped_rams_frames": sorted(dumped_rams.keys()),
        "final_frame_info": final_frame_info,
        "elapsed_seconds": elapsed,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Replay a SubNESHawk movie on ratnes pipe.")
    p.add_argument("rom", help="Path to .nes or .zip containing .nes")
    p.add_argument("input", help="Path to .bk2, .bk2.zip, .rnsf, .rnsf.gz, or '-' for stdin")
    p.add_argument(
        "--ratnes",
        default=os.environ.get("RATNES", "/work/build/ratnes-fast"),
        help="Path to ratnes binary",
    )
    p.add_argument("--watch", default="", help="Comma-separated hex RAM addresses to log on change")
    p.add_argument("--end-cond", default="", help="Comma-separated ADDR=VAL hex end condition")
    p.add_argument("--alignment", type=int, default=0)
    p.add_argument("--init-ppu-dot", type=int, default=None)
    p.add_argument("--init-apu-odd", type=int, choices=[0, 1], default=None)
    p.add_argument("--ane-magic", default="ee")
    p.add_argument("--lxa-magic", default="ff")
    p.add_argument("--ram-override", default=None, help="Override RAM init (e.g. fill:00, stripes)")
    p.add_argument("--no-core-ram", action="store_true", help="Ignore Core.bin initial RAM")
    p.add_argument("--reset-hold-cycles", type=int, default=1)
    p.add_argument("--batch-size", type=int, default=900)
    p.add_argument("--max-vblanks", type=int, default=None)
    p.add_argument("--max-records", type=int, default=None)
    p.add_argument("--post-frames", type=int, default=0)
    p.add_argument("--sample-interval", type=int, default=1)
    p.add_argument("--progress-interval", type=int, default=600)
    p.add_argument("--desync-vblanks", type=int, default=15)
    p.add_argument("--trace-vblanks", default=None, help="START:END inclusive vblank trace")
    p.add_argument("--dump-final-ram", default=None)
    p.add_argument("--dump-final-pixels", default=None)
    p.add_argument("--verbose", action="store_true")
    p.add_argument("--out-json", default=None)
    args = p.parse_args(argv)

    tv = None
    if args.trace_vblanks:
        s_str, e_str = args.trace_vblanks.split(":", 1)
        tv = (int(s_str), int(e_str))

    res = replay(
        ratnes_bin=args.ratnes,
        rom_spec=args.rom,
        input_path=args.input,
        watch_addrs=_parse_watch_addrs(args.watch),
        end_cond=_parse_end_cond(args.end_cond),
        alignment=args.alignment,
        init_ppu_dot=args.init_ppu_dot,
        init_apu_odd=(None if args.init_apu_odd is None else bool(args.init_apu_odd)),
        ane_magic=int(args.ane_magic, 16),
        lxa_magic=int(args.lxa_magic, 16),
        ram_override=args.ram_override,
        no_core_ram=args.no_core_ram,
        reset_hold_cycles=args.reset_hold_cycles,
        batch_size=args.batch_size,
        max_vblanks=args.max_vblanks,
        max_records=args.max_records,
        post_frames=args.post_frames,
        sample_interval=args.sample_interval,
        progress_interval=args.progress_interval,
        desync_vblanks=args.desync_vblanks,
        trace_vblanks=tv,
        dump_final_ram=args.dump_final_ram,
        dump_final_pixels=args.dump_final_pixels,
        verbose=args.verbose,
    )
    txt = json.dumps(res, indent=2)
    if args.out_json:
        with open(args.out_json, "w", encoding="utf-8") as f:
            f.write(txt + "\n")
    print(txt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
