"""Hardware bus trace tests for the 6502 core using SingleStepTests nes6502 v1."""
import json
import os
import struct
import subprocess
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
        """Characterize the phase and held-read guards used by the CPU proof (tools/cpucheck/src/clock.rt)."""
        done = subprocess.run([CPUCHECK, "clock"], capture_output=True, text=True, timeout=60)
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
