"""Cycle branching and verified state reuse on synthetic controller reads."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_search
from test_host import make_rom, spin, wait_vbl


STORAGE_CHECK = r"""
// Private test entry in the temporary module. Check the actual queue
// representation and every restored field on the same synthetic image.
pub fn compact_round_trip(nes: &Nes) -> bool {
    let stored = compact(copy(nes, 73));
    let rom = &stored.nes.cart.rom;
    if !rom.prg.is_empty() || !rom.chr.is_empty() || !rom.trainer.is_empty() {
        return false;
    }
    let full = restore(&stored, nes);
    full.left == 73 && crate::compare::equal(&full.nes, nes)
}
"""


DRIVER = r"""
#![dialect(Rust)]
#![targets("x86_64-linux")]
use std::process::ExitCode;
use nes::{Nes, Output, PowerOn};
use exact::dag::exclude;
use exact::rules::{CmpOp, Cond};

fn machine(path: &str) -> Nes {
    let rom = cart::parse(&std::fs::read(path).unwrap()).unwrap();
    Nes::power_on(rom, PowerOn::default()).unwrap()
}

fn main() -> ExitCode {
    let mut args = std::env::args().skip(1);
    let mut dead = machine(&args.next().unwrap());
    let live = machine(&args.next().unwrap());
    let delayed = machine(&args.next().unwrap());
    let wasted = machine(&args.next().unwrap());
    let observed = machine(&args.next().unwrap());
    let mut out = Output::new();
    let both = [Cond { op: CmpOp::Eq, addrs: vec![17], value: 1 }];
    let impossible = [Cond { op: CmpOp::Eq, addrs: vec![17], value: 2 }];
    let next = [Cond { op: CmpOp::Eq, addrs: vec![18], value: 1 }];

    if !exact::dag::compact_round_trip(&dead) { return ExitCode::from(16); }
    dead.counters.vblanks = !0u64;
    dead.ppu.vblanks = !0u64;
    if !exclude(&dead, &mut out, &[], 0, 0, 0, 0) { return ExitCode::from(2); }
    if exclude(&dead, &mut out, &[], 1, 256, 1, 1024) { return ExitCode::from(3); }
    if exclude(&dead, &mut out, &both, 1, 0, 1, 1024) { return ExitCode::from(4); }
    if exclude(&dead, &mut out, &both, 1, 1, 1, 1024) { return ExitCode::from(5); }
    if exclude(&dead, &mut out, &both, 1, 256, 0, 1024) { return ExitCode::from(6); }
    // Sixteen live reads would make 65,536 paths without a merge.
    if !exclude(&dead, &mut out, &both, 2, 256, 1, 1024) { return ExitCode::from(7); }

    // Both A buttons can be down. Keeping a single branch is unsound.
    if exclude(&live, &mut out, &impossible, 1, 256, 1, 1024) { return ExitCode::from(8); }
    if !exclude(&live, &mut out, &impossible, 1, 256, 8, 1024) { return ExitCode::from(9); }
    if exclude(&live, &mut out, &both, 1, 256, 8, 1024) { return ExitCode::from(10); }

    // Check a goal arising strictly between the first two vblanks.
    if !exclude(&delayed, &mut out, &next, 1, 64, 1, 1024) { return ExitCode::from(11); }
    if exclude(&delayed, &mut out, &next, 2, 64, 1, 1024) { return ExitCode::from(12); }
    if !exclude(&delayed, &mut out, &impossible, 2, 64, 1, 1024) { return ExitCode::from(13); }
    // The low strobe lasts longer than one edge. Distinct shift
    // registers cannot merge until that strobe returns high.
    if !exclude(&wasted, &mut out, &impossible, 1, 12000, 1, 2) { return ExitCode::from(14); }
    // Reading either port before the next rise forbids this shortcut.
    if exclude(&observed, &mut out, &impossible, 1, 12000, 1, 2) { return ExitCode::from(15); }
    println!("exact DAG passed");
    ExitCode::SUCCESS
}
"""


def sources():
    high = bytes.fromhex("a9 01 8d 16 40")
    discarded = bytearray(high + bytes.fromhex("ad 16 40 a9 00 ad 17 40 a9 00") * 8)
    spin(discarded)
    saved = bytearray(high + bytes.fromhex("ad 16 40 29 01 85 10 ad 17 40 29 01 25 10 85 11"))
    spin(saved)
    delayed = bytearray.fromhex("2c 02 20")
    wait_vbl(delayed)
    delayed.extend(bytes.fromhex("a9 01 85 12"))
    spin(delayed)
    low = bytes.fromhex("a9 00 8d 16 40")
    wasted = bytearray(high + low + high + low + high)
    spin(wasted)
    observed = bytearray(high + low + bytes.fromhex("ad 17 40 29 01 85 11") + high)
    spin(observed)
    return [make_rom(discarded, prg_banks=2, chr_data=bytes(8192))] + [make_rom(x) for x in (saved, delayed, wasted, observed)]


def driver(exe, libs, tmp):
    # Expose just this module in a temporary copy for the test driver.
    actual = Path(test_search.ROOT) / "crates"
    crates = tmp / "crates"
    crates.mkdir()
    for name in ("cart", "cpu", "ppu", "apu", "nes", "movie", "hash", "search", "quick"):
        (crates / name).symlink_to(actual / name, target_is_directory=True)
    exact = crates / "exact" / "src"
    shutil.copytree(actual / "exact" / "src", exact)
    dag = exact / "dag.rt"
    dag.write_text(dag.read_text() + STORAGE_CHECK)
    root = exact / "lib.rt"
    source = root.read_text()
    assert source.count("\nmod dag;\n") == 1
    root.write_text(source.replace("\nmod dag;\n", "\npub mod dag;\n"))
    src, out = tmp / "dagtest.rt", tmp / "dagtest"
    src.write_text(DRIVER)
    with patch.object(test_search, "ROOT", str(tmp)):
        test_search.compile_driver(exe, libs, "dagtest", str(src), str(out))
    return out


class CycleDag(unittest.TestCase):
    def test_frontier(self):
        exe, libs = test_search.find_rattle_toolchain()
        if not exe:
            self.skipTest("unproved driver requires the build sandbox")
        with tempfile.TemporaryDirectory() as where:
            tmp = Path(where)
            out = driver(exe, libs, tmp)
            files = []
            for i, data in enumerate(sources()):
                p = tmp / f"input{i}.nes"
                p.write_bytes(data)
                files.append(p)
            result = subprocess.run([out, *files], text=True, capture_output=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("exact DAG passed", result.stdout)
