#!/usr/bin/env python3
"""Parallel boot/stuck/crash/refusal worker for the builder sandbox.

Runs ratnes via `ratnes pipe` for every job in a JSON manifest using at most
2 concurrent processes (matching builder_parallel.py). Checks for startup
refusals, crashes/signals (e.g. SIGILL), hangs/timeouts, pipe errors, and
whether internal RAM changes after frame 2 (matching
compare_multi.ram_changes_after_frame2).

Writes one flushed JSONL record per ROM to stdout; all progress logs go to
stderr.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import select
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from typing import List, Optional, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
COMPARE_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
if COMPARE_DIR not in sys.path:
    sys.path.insert(0, COMPARE_DIR)

import common  # noqa: E402

_STDOUT_LOCK = threading.Lock()


def _signal_name(rc: Optional[int]) -> Optional[str]:
    if rc is None or rc >= 0:
        return None
    try:
        return signal.Signals(-rc).name
    except ValueError:
        return f"SIG{-rc}"


def _read_stderr_file(path: str, limit: int = 1000) -> str:
    try:
        with open(path, "rb") as f:
            data = f.read(limit)
        return data.decode("utf-8", errors="replace").strip()
    except OSError:
        return ""


def _readline_deadline(fd: int, buf: bytearray, deadline: float) -> Optional[str]:
    """Read one newline-terminated UTF-8 line from fd before deadline.

    Returns the line without trailing CR/LF, "" on EOF, or None on timeout.
    """
    while True:
        nl = buf.find(b"\n")
        if nl != -1:
            line = bytes(buf[:nl])
            del buf[: nl + 1]
            return line.decode("utf-8", errors="replace").rstrip("\r")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        rlist, _, _ = select.select([fd], [], [], min(remaining, 1.0))
        if not rlist:
            continue
        chunk = os.read(fd, 65536)
        if not chunk:
            if buf:
                line = bytes(buf)
                buf.clear()
                return line.decode("utf-8", errors="replace").rstrip("\r")
            return ""
        buf.extend(chunk)


def _header_info(rom_bytes: bytes) -> dict:
    if len(rom_bytes) < 16 or rom_bytes[:4] != b"NES\x1a":
        return {"valid_magic": False, "size": len(rom_bytes)}
    f6 = rom_bytes[6]
    f7 = rom_bytes[7]
    nes2 = (f7 & 0x0C) == 0x08
    if nes2:
        mapper = (f6 >> 4) | (f7 & 0xF0) | ((rom_bytes[8] & 0x0F) << 8)
        submapper = rom_bytes[8] >> 4
    elif (f7 & 0x0C) == 0x00 and rom_bytes[12:16] == b"\x00\x00\x00\x00":
        mapper = (f6 >> 4) | (f7 & 0xF0)
        submapper = 0
    else:
        mapper = f6 >> 4
        submapper = 0
    return {
        "valid_magic": True,
        "size": len(rom_bytes),
        "nes2": nes2,
        "mapper": mapper,
        "submapper": submapper,
        "mirroring_flags6": f6 & 0x09,
        "battery": bool(f6 & 0x02),
        "trainer": bool(f6 & 0x04),
        "region_guess": common.rom_header_region(rom_bytes),
        "b4": rom_bytes[4],
        "b5": rom_bytes[5],
        "b8": rom_bytes[8],
        "b9": rom_bytes[9],
        "b10": rom_bytes[10],
        "b11": rom_bytes[11],
        "b12": rom_bytes[12],
    }


def _run_one(args: Tuple[int, int, dict, List[common.PadFrame], str]) -> dict:
    idx, total, job, pad_frames, ratnes_bin = args
    jid = job["id"]
    rom_spec = job["builder_rom"]
    n_frames = int(job.get("frames", 600))
    timeout = float(job.get("job_timeout", 60))
    t0 = time.monotonic()

    rec = {
        "id": jid,
        "mapper": job.get("mapper"),
        "zip": job.get("zip"),
        "status": "unknown",
        "returncode": None,
        "signal": None,
        "frames_completed": 0,
        "frames_target": n_frames,
        "elapsed_s": 0.0,
        "region": None,
        "ram_changes": None,
        "ram_diff_frames": 0,
        "ram_first_diff_frame": None,
        "ram_frame2_nonzero": None,
        "ram_final_nonzero": None,
        "ram_frame2_sha1": None,
        "ram_final_sha1": None,
        "error": None,
        "stderr": "",
        "header_info": None,
    }

    try:
        rom_bytes, rom_name, _ = common.load_rom_spec(rom_spec)
        rec["header_info"] = _header_info(rom_bytes)
    except Exception as exc:
        rec["status"] = "load_error"
        rec["error"] = f"{type(exc).__name__}: {exc}"
        rec["elapsed_s"] = round(time.monotonic() - t0, 3)
        print(f"[{idx}/{total}] LOAD_ERR {jid}: {rec['error']}", file=sys.stderr, flush=True)
        return rec

    with tempfile.TemporaryDirectory(prefix="ratnes_boot_") as tmp:
        rom_path = os.path.join(tmp, os.path.basename(rom_name) or "game.nes")
        with open(rom_path, "wb") as f:
            f.write(rom_bytes)
        err_path = os.path.join(tmp, "stderr.txt")
        err_f = open(err_path, "wb")
        proc = None
        try:
            proc = subprocess.Popen(
                [ratnes_bin, "pipe", rom_path],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=err_f,
                bufsize=0,
            )
            assert proc.stdin is not None and proc.stdout is not None
            out_fd = proc.stdout.fileno()
            out_buf = bytearray()
            deadline = t0 + timeout

            greeting = _readline_deadline(out_fd, out_buf, deadline)
            if greeting is None:
                proc.kill()
                rc = proc.wait(timeout=10)
                rec["status"] = "timeout"
                rec["returncode"] = rc
                rec["signal"] = _signal_name(rc)
                rec["error"] = "timeout waiting for greeting"
                return rec
            if greeting == "":
                rc = proc.wait(timeout=10)
                err_txt = _read_stderr_file(err_path)
                rec["returncode"] = rc
                rec["signal"] = _signal_name(rc)
                rec["stderr"] = err_txt
                if rc < 0:
                    rec["status"] = "crash"
                    rec["error"] = f"crashed before greeting ({rec['signal'] or rc})"
                elif "ratnes:" in err_txt:
                    rec["status"] = "refused"
                    rec["error"] = err_txt.splitlines()[0]
                else:
                    rec["status"] = "pipe_error"
                    rec["error"] = f"exited {rc} before greeting"
                return rec
            if not greeting.startswith("ok ratnes-pipe "):
                proc.kill()
                rc = proc.wait(timeout=10)
                rec["status"] = "pipe_error"
                rec["returncode"] = rc
                rec["error"] = f"unexpected greeting: {greeting!r}"
                return rec

            gparts = greeting.split(" ")
            if len(gparts) > 3:
                rec["region"] = gparts[3]

            base_ram: Optional[bytes] = None
            last_ram: Optional[bytes] = None
            ram_changes = False
            diff_frames = 0
            first_diff: Optional[int] = None

            for fidx in range(n_frames):
                if time.monotonic() >= deadline:
                    proc.kill()
                    rc = proc.wait(timeout=10)
                    rec["status"] = "timeout"
                    rec["returncode"] = rc
                    rec["signal"] = _signal_name(rc)
                    rec["error"] = f"timeout at frame {fidx}"
                    return rec

                fr = pad_frames[fidx] if fidx < len(pad_frames) else common.PadFrame(0, 0, False)
                step_cmd = "reset" if fr.reset else f"step_n 1 {fr.pad0:02x} {fr.pad1:02x}"
                try:
                    proc.stdin.write(f"{step_cmd}\npeek 0000 2048\n".encode("utf-8"))
                except BrokenPipeError:
                    rc = proc.wait(timeout=10)
                    rec["returncode"] = rc
                    rec["signal"] = _signal_name(rc)
                    rec["status"] = "crash" if rc < 0 else "pipe_error"
                    rec["error"] = f"broken pipe at frame {fidx} ({rec['signal'] or rc})"
                    return rec

                r_step = _readline_deadline(out_fd, out_buf, deadline)
                if r_step is None:
                    proc.kill()
                    rc = proc.wait(timeout=10)
                    rec["status"] = "timeout"
                    rec["returncode"] = rc
                    rec["signal"] = _signal_name(rc)
                    rec["error"] = f"timeout during step at frame {fidx}"
                    return rec
                if r_step == "":
                    rc = proc.wait(timeout=10)
                    rec["returncode"] = rc
                    rec["signal"] = _signal_name(rc)
                    rec["status"] = "crash" if rc < 0 else "pipe_error"
                    rec["error"] = f"EOF during step at frame {fidx} ({rec['signal'] or rc})"
                    return rec
                if not r_step.startswith("ok "):
                    proc.kill()
                    rc = proc.wait(timeout=10)
                    rec["status"] = "pipe_error"
                    rec["returncode"] = rc
                    rec["error"] = f"step error at frame {fidx}: {r_step!r}"
                    return rec

                r_peek = _readline_deadline(out_fd, out_buf, deadline)
                if r_peek is None:
                    proc.kill()
                    rc = proc.wait(timeout=10)
                    rec["status"] = "timeout"
                    rec["returncode"] = rc
                    rec["signal"] = _signal_name(rc)
                    rec["error"] = f"timeout during peek at frame {fidx}"
                    return rec
                if r_peek == "":
                    rc = proc.wait(timeout=10)
                    rec["returncode"] = rc
                    rec["signal"] = _signal_name(rc)
                    rec["status"] = "crash" if rc < 0 else "pipe_error"
                    rec["error"] = f"EOF during peek at frame {fidx} ({rec['signal'] or rc})"
                    return rec
                if not r_peek.startswith("ok peek 0000 "):
                    proc.kill()
                    rc = proc.wait(timeout=10)
                    rec["status"] = "pipe_error"
                    rec["returncode"] = rc
                    rec["error"] = f"peek error at frame {fidx}: {r_peek!r}"
                    return rec

                hex_data = r_peek[len("ok peek 0000 ") :]
                if len(hex_data) != common.RAM_SIZE * 2:
                    proc.kill()
                    rc = proc.wait(timeout=10)
                    rec["status"] = "pipe_error"
                    rec["returncode"] = rc
                    rec["error"] = f"bad peek length {len(hex_data)} at frame {fidx}"
                    return rec

                frame_bytes = bytes.fromhex(hex_data)
                if fidx == 2:
                    base_ram = frame_bytes
                    rec["ram_frame2_nonzero"] = sum(1 for b in base_ram if b != 0)
                    rec["ram_frame2_sha1"] = hashlib.sha1(base_ram).hexdigest()[:12]
                elif fidx >= 3 and base_ram is not None:
                    if frame_bytes != base_ram:
                        ram_changes = True
                        diff_frames += 1
                        if first_diff is None:
                            first_diff = fidx
                last_ram = frame_bytes
                rec["frames_completed"] = fidx + 1

            rec["ram_changes"] = ram_changes
            rec["ram_diff_frames"] = diff_frames
            rec["ram_first_diff_frame"] = first_diff
            if last_ram is not None:
                rec["ram_final_nonzero"] = sum(1 for b in last_ram if b != 0)
                rec["ram_final_sha1"] = hashlib.sha1(last_ram).hexdigest()[:12]

            try:
                proc.stdin.write(b"quit\n")
            except BrokenPipeError:
                pass
            r_quit = _readline_deadline(out_fd, out_buf, min(deadline + 10.0, time.monotonic() + 10.0))
            try:
                rc = proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                rc = proc.wait(timeout=10)
                rec["status"] = "timeout"
                rec["returncode"] = rc
                rec["signal"] = _signal_name(rc)
                rec["error"] = "timeout waiting for quit exit"
                return rec
            rec["returncode"] = rc
            rec["signal"] = _signal_name(rc)
            if rc != 0:
                rec["status"] = "crash" if rc < 0 else "pipe_error"
                rec["error"] = f"exited {rc} ({rec['signal'] or 'nonzero'}) after quit"
            elif r_quit is None or not r_quit.startswith("ok "):
                rec["status"] = "pipe_error"
                rec["error"] = f"bad quit reply: {r_quit!r}"
            else:
                rec["status"] = "ok"
            return rec
        except Exception as exc:
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)
            rec["status"] = "worker_error"
            rec["error"] = f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=3)}"
            return rec
        finally:
            err_f.close()
            if proc is not None:
                for st in (proc.stdin, proc.stdout):
                    if st is not None:
                        try:
                            st.close()
                        except OSError:
                            pass
            rec["stderr"] = rec["stderr"] or _read_stderr_file(err_path)
            rec["elapsed_s"] = round(time.monotonic() - t0, 3)
            tag = rec["status"].upper()
            extra = ""
            if rec["status"] == "ok" and not rec["ram_changes"]:
                tag = "OK_STATIC"
                extra = " (ram unchanged after f2)"
            elif rec["status"] != "ok":
                extra = f" f={rec['frames_completed']} err={rec['error']}"
            if idx % 25 == 0 or idx == total or tag != "OK":
                print(
                    f"[{idx}/{total}] {tag} {jid} m={rec['mapper']} {rec['elapsed_s']}s{extra}",
                    file=sys.stderr,
                    flush=True,
                )


def main(argv: Optional[List[str]] = None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])
    build_fast = False
    if "--build-fast" in args:
        build_fast = True
        args.remove("--build-fast")
    if len(args) < 1:
        print("usage: builder_boot.py [--build-fast] MANIFEST.json [RATNES_BIN]", file=sys.stderr)
        return 2

    manifest_path = args[0]
    ratnes_bin = args[1] if len(args) >= 2 else os.environ.get("RATNES", "/work/build/ratnes-fast")

    if build_fast:
        t0 = time.monotonic()
        print("[builder_boot] building ratnes-fast...", file=sys.stderr, flush=True)
        res = subprocess.run(
            ["make", "-C", "/ratnes", "OUT=/work/build", "RATTLE=/rattle/rattle", "fast"],
            stdout=sys.stderr,
            stderr=sys.stderr,
        )
        dt = round(time.monotonic() - t0, 1)
        print(f"[builder_boot] build rc={res.returncode} in {dt}s", file=sys.stderr, flush=True)
        if res.returncode != 0:
            return res.returncode

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    manifest_dir = os.path.dirname(os.path.abspath(manifest_path))
    pad_path = manifest["pad"]
    if not os.path.isabs(pad_path):
        pad_path = os.path.join(manifest_dir, pad_path)
    pad, _ = common.read_pad_file(pad_path)
    jobs = manifest["jobs"]

    print(f"[builder_boot] starting {len(jobs)} jobs with max_workers=2 bin={ratnes_bin}", file=sys.stderr, flush=True)
    t_all = time.monotonic()
    tasks = [(i + 1, len(jobs), job, pad.frames, ratnes_bin) for i, job in enumerate(jobs)]
    # Strictly 2 concurrent processes inside the builder sandbox.
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        for rec in pool.map(_run_one, tasks):
            line = json.dumps(rec, separators=(",", ":")) + "\n"
            with _STDOUT_LOCK:
                sys.stdout.write(line)
                sys.stdout.flush()

    print(f"[builder_boot] finished {len(jobs)} jobs in {round(time.monotonic() - t_all, 1)}s", file=sys.stderr, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
