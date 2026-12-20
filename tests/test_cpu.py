"""Hardware bus trace tests for the 6502 core using SingleStepTests nes6502 v1."""
import json
import os
import struct
import subprocess
import tempfile
import unittest

from harness import CPUCHECK, need

TRACE_DIR = ("65x02", "nes6502", "v1")
HEADER = struct.Struct("<4sB3x")
HEADER_BYTES = HEADER.pack(b"CCHK", 1)
CACHE_DIR = "/work/cpucheck-cache"


def _case_limit():
    raw = os.environ.get("RATNES_CPU_CASES", "300").strip().lower()
    if raw == "all":
        return None
    n = int(raw)
    if n < 0:
        raise ValueError("RATNES_CPU_CASES must be non-negative or 'all'")
    return n


def _iter_json_objects(path, limit):
    """Stream top-level objects from a JSON array file without reading the whole file."""
    decoder = json.JSONDecoder()
    count = 0
    buf = ""
    pos = 0
    started = False
    chunk_size = 65536
    with open(path, "r", encoding="utf-8") as f:
        while True:
            if limit is not None and count >= limit:
                return
            if pos >= len(buf) - 1024:
                chunk = f.read(chunk_size)
                if chunk:
                    buf = buf[pos:] + chunk
                    pos = 0
                elif pos >= len(buf):
                    return
            # Skip whitespace and list delimiters.
            while pos < len(buf) and buf[pos] in " \t\r\n,[":
                if buf[pos] == "[":
                    started = True
                pos += 1
            if pos >= len(buf):
                chunk = f.read(chunk_size)
                if not chunk:
                    return
                buf = chunk
                pos = 0
                continue
            if started and buf[pos] == "]":
                return
            try:
                obj, end = decoder.raw_decode(buf, pos)
            except json.JSONDecodeError:
                chunk = f.read(chunk_size)
                if not chunk:
                    raise
                buf = buf[pos:] + chunk
                pos = 0
                continue
            pos = end
            count += 1
            yield obj


def _encode_case(opcode, obj):
    name = obj.get("name", "").encode("ascii", "replace")[:255]
    ini = obj["initial"]
    fin = obj["final"]
    init_ram = ini["ram"]
    final_ram = fin["ram"]
    cycles = obj["cycles"]

    out = bytearray()
    out.append(opcode)
    out.append(len(name))
    out.extend(name)
    out.extend(
        struct.pack(
            "<HBBBBB",
            ini["pc"],
            ini["s"],
            ini["a"],
            ini["x"],
            ini["y"],
            ini["p"],
        )
    )
    out.extend(
        struct.pack(
            "<HBBBBB",
            fin["pc"],
            fin["s"],
            fin["a"],
            fin["x"],
            fin["y"],
            fin["p"],
        )
    )
    out.extend(struct.pack("<H", len(init_ram)))
    for addr, val in init_ram:
        out.extend(struct.pack("<HB", addr, val))
    out.extend(struct.pack("<H", len(final_ram)))
    for addr, val in final_ram:
        out.extend(struct.pack("<HB", addr, val))
    out.extend(struct.pack("<H", len(cycles)))
    for addr, data, direction in cycles:
        out.extend(struct.pack("<HBB", addr, data, 1 if direction == "write" else 0))
    return bytes(out)


def _load_binary(opcode, path, limit):
    tag = "all" if limit is None else str(limit)
    use_cache = os.path.isdir("/work") and os.access("/work", os.W_OK)
    if use_cache:
        os.makedirs(CACHE_DIR, exist_ok=True)
        cache_path = os.path.join(CACHE_DIR, f"{opcode:02x}_{tag}.bin")
        if os.path.exists(cache_path) and os.path.getmtime(cache_path) >= os.path.getmtime(path):
            with open(cache_path, "rb") as cf:
                return cf.read()

    buf = bytearray(HEADER_BYTES)
    for obj in _iter_json_objects(path, limit):
        buf.extend(_encode_case(opcode, obj))
    payload = bytes(buf)

    if use_cache:
        tmp = cache_path + ".tmp"
        with open(tmp, "wb") as cf:
            cf.write(payload)
        os.replace(tmp, cache_path)
    return payload


class ClockTests(unittest.TestCase):
    def test_sync_and_rdy_drop(self):
        """Characterize the phase and held-read guards used by the CPU proof."""
        from test_search import compile_driver, find_rattle_toolchain

        exe, libs = find_rattle_toolchain()
        if exe is None:
            self.skipTest("Rattle test compiler unavailable")
        with tempfile.TemporaryDirectory() as folder:
            src = os.path.join(folder, "clockcheck.rt")
            out = os.path.join(folder, "clockcheck")
            with open(src, "w", encoding="utf-8") as f:
                f.write(r'''#![dialect(Rust)]
#![targets("x86_64-linux")]

use std::process::ExitCode;
use cpu::{Cpu, Lines, state};

fn bytes(c: &Cpu) -> Vec<u8> {
    let mut data = Vec::new();
    state::save(c, &mut data);
    data
}

fn lines(rdy: bool, reset: bool) -> Lines {
    Lines { irq: false, nmi: false, rdy, reset }
}

// The public codec accepts these sequencer states. They need not
// all be reachable from the RESET vector.
fn check(mode: u8, op: u8, step: u8, phase: u8, mask: u8) -> bool {
    let mut data = bytes(&Cpu::power_on());
    data[7] = 0xC3;
    data[8] = 0x17;
    data[9] = phase;
    data[11] = mode;
    data[12] = op;
    data[13] = step;
    data[26] = mask & 1;
    data[27] = (mask >> 1) & 1;
    let mut c = match state::load(&data) {
        Ok(pair) => pair.0,
        Err(_) => return false,
    };
    let rdy = mask & 4 != 0;
    let reset = mask & 8 != 0;
    let held = !rdy && !c.pins().write;
    let dummy = phase == 1 && (((mode == 14 || mode == 17) && step == 3)
        || (mode == 23 && step == 4));
    let drop = if reset && data[26] == 0 {
        false
    } else if held {
        dummy || data[27] != 0
    } else {
        phase != 0 && !dummy && data[27] != 0
    };
    if c.sync() != (phase == 0) {
        return false;
    }
    c.clock(0xEA, lines(rdy, reset));
    let next = bytes(&c);
    c.ane_const == 0xC3 && c.lxa_const == 0x17 && (next[27] != 0) == drop
        && (next[26] != 0) == reset && c.sync() == (next[9] == 0)
}

// Real instruction streams. Check the actual data and address pins,
// including the page-cross address on the four unstable store families.
// https://www.nesdev.org/wiki/CPU_unofficial_opcodes
fn store(opcode: u8, cross: bool, stall: bool) -> bool {
    let mut c = Cpu::power_on();
    let go = lines(true, false);
    let hold = lines(false, false);
    for _ in 0..7 {
        if c.sync() { return false; }
        c.clock(0, go);
    }
    c.a = 0xFF;
    c.x = 0x5A;
    c.y = 0x5A;
    c.clock(0x02, hold);
    if !c.sync() { return false; }
    c.clock(opcode, go);
    if opcode == 0x91 || opcode == 0x93 { c.clock(0, go); }
    c.clock(if cross { 0xFC } else { 8 }, go);
    c.clock(0x20, go);
    let read = c.pins();
    if read.write || c.sync() { return false; }
    if stall {
        for _ in 0..2 {
            c.clock(0x02, hold);
            if c.pins().addr != read.addr || bytes(&c)[27] != 1 { return false; }
        }
    }
    c.clock(0, go);
    let pin = c.pins();
    let sta = opcode == 0x91 || opcode == 0x99 || opcode == 0x9D;
    let value: u8 = if sta { 0xFF } else if stall { 0x5A } else { 0 };
    let address: u16 = if !cross { 0x2062 } else if sta || stall { 0x2156 } else { 0x0056 };
    if !pin.write || pin.addr != address || pin.data != value || bytes(&c)[27] != 0 {
        return false;
    }
    c.clock(pin.data, hold);
    c.sync()
}

fn main() -> ExitCode {
    for phase in 0..4u8 {
        for mode in 0..35u8 {
            for op in [0u8, 33, 39] {
                for step in 0..8u8 {
                    for mask in 0..16u8 {
                        if !check(mode, op, step, phase, mask) {
                            eprintln!("bad transition mode={} op={} step={} phase={} mask={}", mode, op, step, phase, mask);
                            return ExitCode::FAILURE;
                        }
                    }
                }
            }
        }
    }
    for op in [0x91u8, 0x93, 0x99, 0x9B, 0x9C, 0x9D, 0x9E, 0x9F] {
        for control in 0..4u8 {
            if !store(op, control & 1 != 0, control & 2 != 0) {
                eprintln!("bad store opcode={:02X} control={}", op, control);
                return ExitCode::FAILURE;
            }
        }
    }
    println!("53760 transitions and 32 indexed stores passed");
    ExitCode::SUCCESS
}
''')
            compile_driver(exe, libs, "clockcheck", src, out)
            done = subprocess.run([out], capture_output=True, text=True, timeout=30)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn("53760 transitions and 32 indexed stores passed", done.stdout)


class SingleStepCpuTests(unittest.TestCase):
    def test_all_opcodes(self):
        limit = _case_limit()
        # Check the directory exists first so missing ROMs skip cleanly.
        need(self, *TRACE_DIR)
        for opcode in range(256):
            with self.subTest(opcode=f"{opcode:02x}"):
                path = need(self, *TRACE_DIR, f"{opcode:02x}.json")
                payload = _load_binary(opcode, path, limit)
                done = subprocess.run(
                    [CPUCHECK],
                    input=payload,
                    capture_output=True,
                    timeout=120,
                )
                msg = (done.stdout + done.stderr).decode("utf-8", "replace").strip()
                self.assertEqual(done.returncode, 0, f"opcode {opcode:02x}: {msg}")
                # A run that checked nothing must not count as a pass.
                want = 10000 if limit is None else limit
                self.assertIn(f"passed {want}/{want} cases", msg, f"opcode {opcode:02x}")


if __name__ == "__main__":
    unittest.main()
