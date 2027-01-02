"""Exercise the public MMC1 exploration API on small synthetic programs."""
from pathlib import Path
import subprocess
import tempfile
import unittest

import harness
from test_search import compile_driver, find_rattle_toolchain


DRIVER = r'''#![dialect(Rust)]
#![targets("x86_64-linux")]

use lift::explore::{Aim, Known, Way, explore};
use nes::{Input, Nes, Output, PowerOn};

fn check(path: &str, variant: u8, value: u8) -> bool {
    let rom = cart::parse(&std::fs::read(path).unwrap()).unwrap();
    let mut n = Nes::power_on(rom, PowerOn::default()).unwrap();
    let mut out = Output::new();
    for _ in 0..40 {
        n.cycle(Input::none(), &mut out);
    }
    n.apu.frame.irq_inhibit = variant != 3;
    n.ram[16] = 0;
    n.ram[32] = 0;
    if !n.cart.prg_ram.is_empty() {
        n.cart.prg_ram[0] = 0;
    }
    let mut known = Known {
        ram: vec![255; 2048], work: vec![255; 8192], names: vec![false; 2048],
    };
    // Two independent unknown bits in each candidate source byte.
    known.ram[16] = 0x7E;
    known.work[0] = 0x7E;
    known.ram[32] = 0x7E;
    if variant == 2 {
        known.work.pop();
    }
    let cell = if variant == 4 { 2048 } else { 32 };
    let aim = Aim { cell, value, ticks: 2 };
    let fuel = if variant == 1 { 50 } else { 300000 };
    explore(Way { nes: n, known, ticks: 0 }, &aim, fuel)
}

fn main() {
    let path = std::env::args().skip(1).next().unwrap();
    for value in [0, 1, 128, 129, 2] {
        println!("{}", check(&path, 0, value));
    }
    for variant in 1..5 {
        println!("{}", check(&path, variant, 2));
    }
}
'''


class Exploration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        exe, libs = find_rattle_toolchain()
        if exe is None:
            raise unittest.SkipTest("requires the Rattle sandbox")
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        src = Path(tmp.name) / "explorecheck.rt"
        cls.driver = src.with_suffix("")
        src.write_text(DRIVER)
        compile_driver(exe, libs, "explorecheck", src, cls.driver, include_lift=True)

    def inspect(self, body, mapper=1):
        # Reset at $c000. Warm up on NOPs, execute body once, then spin.
        prg = bytearray([0xEA]) * 32768
        end = 0x4040 + len(body)
        prg[0x4040:end] = body
        prg[end:end + 3] = bytes([0x4C, end & 255, 0xC0])
        prg[-6:] = b"\x00\xc0" * 3
        path = self.driver.with_suffix(".nes")
        path.write_bytes(harness.ines(prg, bytes(8192), mapper=mapper))
        run = subprocess.run([self.driver, path], text=True, capture_output=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        result = run.stdout.splitlines()
        # Short fuel, malformed masks, active IRQs and bad targets fail closed.
        self.assertEqual(result[5:], ["false"] * 4)
        return result[:5]

    def test_splits_both_sources_and_respects_mirrors(self):
        for address in (0x0010, 0x1810, 0x6000):
            with self.subTest(address=address):
                code = bytes([0xAD, address & 255, address >> 8, 0x85, 0x20])
                self.assertEqual(self.inspect(code), ["false"] * 4 + ["true"])

    def test_unknown_goal_and_known_overwrite(self):
        self.assertEqual(self.inspect(b""), ["false"] * 4 + ["true"])
        self.assertEqual(self.inspect(b"\xa9\x01\x85\x20"),
                         ["true", "false", "true", "true", "true"])

    def test_controller_access_and_non_mmc1_are_inconclusive(self):
        self.assertEqual(self.inspect(b"\xad\x16\x40"), ["false"] * 5)
        self.assertEqual(self.inspect(b"", mapper=0), ["false"] * 5)
