"""Exercise both R1 launch parities on the same synthetic cartridge.

The last write and the second controller's Start latch both depend on the
OAM alignment cycle. The command-line checks use the default launch.
The driver also exercises R1Power.power with get set to true.
https://www.nesdev.org/wiki/DMA
https://www.nesdev.org/wiki/Standard_controller
https://www.nesdev.org/wiki/PPU_frame_timing
"""
from pathlib import Path
import subprocess
import tempfile
import unittest

CLOSE = 27394  # zero-based final CPU cycle of NTSC frame 0
DMA = 26875
COUNTS = (27395, 57175)
PAIR = (0x0620, 2, 0x0621, 7)
TRIPLE = PAIR + ("--also", 0x0622, 3)


def program(request, poll):
    # Seven reset cycles, twelve grants for the pair and six for DMA.
    # The origin never changes, no branches in the delay, no PPU writes.
    head = bytes.fromhex("a902 8d2006 a907 8d2106")
    if poll:
        head += bytes.fromhex("a901 8d1640")  # high strobe before DMA
    delay = request - 7 - 12 - 6 * int(poll) - 5
    if delay & 1:
        head += bytes.fromhex("2400")  # BIT zp takes three
        delay -= 3
    head += b"\xea" * (delay // 2)
    head += bytes.fromhex("a902 8d1440")
    if poll:
        # Lower strobe on the sixth grant. Four spaced reads isolate Start.
        # Complete only if the serial bit is high.
        head += bytes.fromhex("a900 8d1640") + bytes.fromhex("ad1740") * 4
        head += bytes.fromhex("2901 f005")
    head += bytes.fromhex("a903 8d2206")
    idle = 0x8000 + len(head)
    return head + b"\x4c" + idle.to_bytes(2, "little")


def image(request, poll):
    from harness import ines
    code = program(request, poll)
    assert len(code) < 16384 - 6
    prg = bytearray(16384)
    prg[:len(code)] = code
    prg[-6:] = bytes.fromhex("0080 0080 0080")
    return ines(prg, mapper=0)


def commit(request, get_first):
    # One denied read, align to a GET, then 256 GET/PUT pairs.
    first = request + 2
    if bool(first & 1) == get_first:
        first += 1
    return first + 512 + 5


DRIVER = r'''#![dialect(Rust)]
#![targets("x86_64-linux")]

use nes::{Input, Nes, Output, PowerOn};
use std::process::ExitCode;

fn run(boot: &Nes, get: bool, at: u64) -> bool {
    let mut n = boot.clone();
    // R1Power.power varies this field at launch.
    n.apu.odd_cycle = get;
    let mut out = Output::new();
    let mut request = 0u64;
    let mut store = 0u64;
    while n.counters.vblanks < 2 {
        let t = n.counters.cycles;
        if t >= 57175 {
            return false;
        }
        let p = n.cpu.pins();
        if p.write && p.addr == 0x4014 {
            request = t;
        }
        if p.write && store == 0 && (p.addr == 0x0622 || (p.addr == 0x4016 && p.data == 0)) {
            store = t;
        }
        let mut i = Input::none();
        if t == at {
            i.pads[1] = 8;
        }
        let frame = n.counters.vblanks;
        if !nes::watch::cycle(&mut n, i, &mut out) {
            return false;
        }
        if n.counters.vblanks != frame {
            println!("{} {} {} {} {} {} {} {}", get, at, n.counters.cycles,
                request, store, n.ram[0x0620], n.ram[0x0621], n.ram[0x0622]);
            n.ports.polled = false;
        }
    }
    true
}

fn main() -> ExitCode {
    let file = std::env::args().skip(1).next().unwrap();
    let rom = cart::parse(&std::fs::read(&file).unwrap()).unwrap();
    let boot = Nes::power_on(rom, PowerOn::default()).unwrap();
    for get in [false, true] {
        for at in [27394u64, 27395, 27396] {
            if !run(&boot, get, at) {
                return ExitCode::from(1);
            }
        }
    }
    ExitCode::SUCCESS
}
'''


class LaunchParity(unittest.TestCase):
    def test_schedule(self):
        # This arithmetic-only test also runs without the builder.
        self.assertEqual([(commit(t, False), commit(t, True))
                          for t in (DMA - 1, DMA, DMA + 1)],
                         [(27394, 27393), (27394, 27395), (27396, 27395)])
        first = 241 * 341 + 2
        self.assertEqual(tuple((dots + 2) // 3 for dots in (first, first + 262 * 341)),
                         COUNTS)
        for t in (DMA - 1, DMA, DMA + 1):
            for poll in (False, True):
                code = program(t, poll)
                # Decode the fixed delay independently.
                i, count = 0, 7
                while code[i:i+3] != bytes.fromhex("8d1440"):
                    size, cycles = {0xA9: (2, 2), 0x8D: (3, 4), 0xEA: (1, 2),
                                    0x24: (2, 3)}[code[i]]
                    i += size
                    count += cycles
                self.assertEqual(count + 3, t)
                self.assertEqual(int.from_bytes(code[-2:], "little"), 0x8000 + len(code) - 3)
                self.assertLess(len(code), 16378)

    def test_same_image_both_launch_parities(self):
        from test_search import compile_driver, find_rattle_toolchain
        exe, libs = find_rattle_toolchain()
        if exe is None:
            self.skipTest("Rattle test compiler unavailable")
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            src = base / "parity.rt"
            src.write_text(DRIVER, encoding="utf-8")
            driver = base / "parity"
            compile_driver(exe, libs, "parity", src, driver)
            rom = base / "phase.nes"
            for poll in (False, True):
                rom.write_bytes(image(DMA, poll))
                p = subprocess.run([driver, rom], capture_output=True, text=True, timeout=60)
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                expected = []
                for get in (False, True):
                    # The sixth grant is a PUT in both cases. For the poll
                    # variant the low strobe takes effect on the next GET.
                    write = commit(DMA, get)
                    for at in (CLOSE, CLOSE + 1, CLOSE + 2):
                        for elapsed in COUNTS:
                            store = write if write < elapsed else 0
                            hit = bool(store) if not poll else elapsed == COUNTS[1] and at == write + 1
                            expected.append(f"{str(get).lower()} {at} {elapsed} {DMA} "
                                            f"{store} 2 7 {3 if hit else 0}")
                self.assertEqual(p.stdout.splitlines(), expected, f"poll={poll}")

    def test_controller_two_inclusive_charge(self):
        # Reuse the RNM witness/CLI cross-check already in the suite.
        import test_witness
        run = test_witness.CycleTests()
        self.addCleanup(run.doCleanups)
        run.setUp()
        for request, poll in ((DMA, False), (DMA + 1, False), (DMA, True)):
            run.rom.write_bytes(image(request, poll))
            for at in (CLOSE, CLOSE + 1, CLOSE + 2):
                with self.subTest(request=request, poll=poll, at=at):
                    movie = (run.wait * 2 + f"e {at} . ........ ....T...\n"
                             f"e {at+1} . ........ ........\n")
                    pair = run.check(movie, PAIR)
                    self.assertEqual((pair["frames"], pair["billed"]),
                                     ("1", "1" if at == CLOSE else "0"))
                    if poll and at != CLOSE + 1:
                        run.check(movie, TRIPLE, fail=(3, "NoMatch"))
                        continue
                    r = run.check(movie, TRIPLE)
                    last = int(poll or request == DMA + 1)
                    first = int(at > CLOSE)
                    self.assertEqual((r["frames"], r["last"], r["cycles_mod64"]),
                                     (str(last + 1), str(last), str(COUNTS[last])))
                    self.assertEqual((r["start"], r["billed"]),
                                     (str(first) if first <= last else "none",
                                      str(last + 1 - first)))


if __name__ == "__main__":
    unittest.main()
