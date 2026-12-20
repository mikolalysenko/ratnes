"""Observe granted fetches and compare both paths with plain run_frame."""
import subprocess
import tempfile
import unittest
from pathlib import Path

import harness
from test_search import compile_driver, find_rattle_toolchain


DRIVER = r'''#![dialect(Rust)]
#![targets("x86_64-linux")]

use cpu::monitor::{official, supported};
use nes::{Input, Nes, Output, PowerOn};
use std::process::ExitCode;

// The observer must be transparent on both acceptance and failure.
fn equal(n: &mut Nes, i: Input, expected: bool) -> bool {
    let mut a = n.clone();
    let mut x = Output::new();
    let mut y = Output::new();
    x.want_audio = true;
    y.want_audio = true;
    a.run_frame(i, &mut x);
    let ok = nes::watch::frame(n, i, &mut y);
    if ok != expected || a != *n || x.audio != y.audio {
        return false;
    }
    x.video.frames == y.video.frames && x.video.pixels == y.video.pixels
}

fn fetch(boot: &Nes) -> Nes {
    let mut n = boot.clone();
    let mut o = Output::new();
    while !n.cpu.sync() {
        n.cycle(Input::none(), &mut o);
    }
    n.cpu.jump(0);
    // The next cycle is the whole remaining prefix. In particular
    // the opcode that ends a frame must also pass the guard.
    n.ppu.scanline = 241;
    n.ppu.dot = 0;
    n
}

fn opcodes(base: &Nes) -> bool {
    let mut count = 0;
    for k in 0..256 {
        let mut n = base.clone();
        n.ram[0] = k as u8;
        let ok = official(n.ram[0]);
        n.internal_bus = if ok { 2 } else { 0xea };
        if !equal(&mut n, Input::none(), ok) || n.counters.cycles != base.counters.cycles + 1 {
            println!("bad opcode {}", k);
            return false;
        }
        if ok {
            count += 1;
            if !supported(&n.cpu) {
                return false;
            }
        }
    }
    count == 151
}

fn held(base: &Nes) -> bool {
    // An ungranted fetch of $02 is allowed. Both the held address
    // and the old data bus contain $02. The following frame must
    // still reject when that same fetch is finally granted.
    let mut n = base.clone();
    n.dma.start_oam(2);
    n.internal_bus = 2;
    n.ram[0] = 2;
    let i = Input::none();
    if !equal(&mut n, i, true) || !n.cpu.sync() || !equal(&mut n, i, false) {
        return false;
    }
    !supported(&n.cpu) && equal(&mut n, i, false)
}

fn main() -> ExitCode {
    let file = std::env::args().skip(1).next().unwrap();
    let rom = cart::parse(&std::fs::read(&file).unwrap()).unwrap();
    let mut n = Nes::power_on(rom, PowerOn::default()).unwrap();
    let edge = fetch(&n);
    if !opcodes(&edge) { return ExitCode::from(1); }
    if !held(&edge) { return ExitCode::from(2); }

    let i = Input { pads: [0x93, 0x6c], reset: false };
    if !equal(&mut n, i, true) || !equal(&mut n, i, true) {
        return ExitCode::from(3);
    }
    if !equal(&mut n, Input { pads: [0, 0], reset: true }, false) {
        return ExitCode::from(4);
    }
    if supported(&n.cpu) || !equal(&mut n, i, false) || !equal(&mut n, i, true) {
        return ExitCode::from(5);
    }
    // An unofficial two-byte NOP can finish and leave the CPU in
    // an ordinary loop. The failure must remain sticky for this frame.
    let mut u = edge.clone();
    u.ram[0] = 0x80;
    u.ram[1] = 2;
    u.ram[2] = 0x4c;
    u.ram[3] = 0;
    u.ram[4] = 0x80;
    u.ppu.scanline = 230;
    if !equal(&mut u, i, false) || !equal(&mut u, i, true) {
        return ExitCode::from(6);
    }
    println!("ok");
    ExitCode::SUCCESS
}
'''


class WatchTests(unittest.TestCase):
    def test_monitor(self):
        exe, libs = find_rattle_toolchain()
        if exe is None:
            self.skipTest("Rattle test compiler unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            src = directory / "observe.rt"
            src.write_text(DRIVER, encoding="utf-8")
            out = directory / "observe"
            compile_driver(exe, libs, "observe", src, out)
            # DMC loop, repeated OAM DMA, high and low controller reads.
            init = "a94f 8d1040 a902 8d1340 a910 8d1540"
            loop = "a901 8d1640 ad1640 a940 8d1440 a900 8d1640 ad1740 4c0f80"
            self.assertEqual(len(bytes.fromhex(init)), 15)
            prg = bytearray(16384)
            code = bytes.fromhex(init + " " + loop)
            prg[:len(code)] = code
            prg[-6:] = bytes.fromhex("0080 0080 0080")
            rom = directory / "both.nes"
            rom.write_bytes(harness.ines(prg, mapper=0))
            result = subprocess.run([out, rom], capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.strip(), "ok")


# The same program reads both status flags before the first real
# vblank. Later it reads nametable RAM, OAM and palette memory
# while rendering is disabled on the model's NTSC PPU.
# https://www.nesdev.org/wiki/PPU_power_up_state
# https://www.nesdev.org/wiki/PPU_registers
PICTURE = r'''#![dialect(Rust)]
#![targets("x86_64-linux")]

use nes::{Input, Nes, Output, PowerOn};
use ppu::Ppu;
use std::process::ExitCode;

fn run(boot: &Nes, bits: u8, memory: u8, odd: bool, sprite: u8, color: u8) -> bool {
    let mut n = boot.clone();
    n.ppu = Ppu::power_on_with_flags(n.region, bits & 0x80 != 0, bits & 0x20 != 0);
    n.ppu.ciram[0] = memory;
    n.ppu.ciram[1] = !memory;
    n.ppu.oam[0] = sprite;
    n.ppu.power_on_oam[0] = sprite;
    n.ppu.palette[0] = color;
    n.ppu.power_on_palette[0] = color;
    n.apu.odd_cycle = odd;
    n.bus = !memory;
    n.internal_bus = memory;
    let mut out = Output::new();
    let i = Input::none();
    if n.ppu.nmi() || !nes::watch::frame(&mut n, i, &mut out) {
        return false;
    }
    // The attempted control write could not enable NMI. CPU status
    // reads still saw the actual bits. Only the first saw initial VBL.
    if !n.ppu.warming_up || n.ppu.ctrl != 0 || !n.ppu.vblank || n.ppu.nmi()
        || n.ram[0] & 0xe0 != bits || n.ram[1] & 0xe0 != bits & 0x20 {
        return false;
    }
    if !nes::watch::frame(&mut n, i, &mut out) || !nes::watch::frame(&mut n, i, &mut out) {
        return false;
    }
    n.ram[2] == memory && n.counters.vblanks == 3
        && n.ram[3] == sprite && (n.ram[4] & 0x3f) == (color & 0x3f)
}

fn main() -> ExitCode {
    let file = std::env::args().skip(1).next().unwrap();
    let rom = cart::parse(&std::fs::read(&file).unwrap()).unwrap();
    let boot = Nes::power_on(rom, PowerOn::default()).unwrap();
    for bits in [0u8, 32, 128, 160] {
        for odd in [false, true] {
            for memory in [0x39u8, 0xb6] {
                for sprite in [0x4du8, 0x81] {
                    for color in [0x16u8, 0xec] {
                        if !run(&boot, bits, memory, odd, sprite, color) {
                            println!("status {} memory {} odd {} sprite {} color {}",
                                bits, memory, odd, sprite, color);
                            return ExitCode::from(1);
                        }
                    }
                }
            }
        }
    }
    println!("64 launches checked");
    ExitCode::SUCCESS
}
'''


class PowerFlagTests(unittest.TestCase):
    def test_power_flags_and_nametable(self):
        exe, libs = find_rattle_toolchain()
        if exe is None:
            self.skipTest("Rattle test compiler unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            src = directory / "initial.rt"
            src.write_text(PICTURE, encoding="utf-8")
            out = directory / "initial"
            compile_driver(exe, libs, "initial", src, out)
            # Try PPUCTRL while warming, read PPUSTATUS twice. A delay
            # takes us past warm-up before setting PPUADDR and reading
            # PPUDATA twice (the first read returns the old buffer).
            start = "a980 8d0020 ad0220 8500 ad0220 8501"
            delay = "a240 a000 88 d0fd ca d0f8"
            read = "a920 8d0620 a900 8d0620 ad0720 ad0720 8502"
            code = bytes.fromhex(start + delay + read)
            self.assertEqual(len(code), 0x2b)
            # Read OAMDATA at address 0, then the first palette
            # address. The six palette bits bypass the read buffer.
            code += bytes.fromhex("ad0420 8503 a93f 8d0620 a900 8d0620 ad0720 8504")
            self.assertEqual(len(code), 0x3f)
            prg = bytearray(16384)
            prg[:len(code)+3] = code + bytes.fromhex("4c3f80")
            prg[-6:] = bytes.fromhex("0080 0080 0080")
            rom = directory / "flags.nes"
            rom.write_bytes(harness.ines(prg, mapper=0))
            done = subprocess.run([out, rom], capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertEqual(done.stdout.strip(), "64 launches checked")
