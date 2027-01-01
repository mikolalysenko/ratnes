"""Exercise every NTSC power-on phase on the same synthetic cartridge.

The last write and the second controller's Start latch both depend on the
OAM alignment cycle. The command-line checks use the default launch.
The driver boots through `Nes::power_on` with each `get_first`, `dot_offset`
and `alignment`, so `get_first = true` is the APU clocked once, with the frame
counter where a reset on a GET cycle puts it (`Apu::power_on_with_phase`, the
launch `R1Power.power` uses), never the power-on APU with only `odd_cycle`
flipped.
https://www.nesdev.org/wiki/DMA
https://www.nesdev.org/wiki/Standard_controller
https://www.nesdev.org/wiki/PPU_frame_timing
https://www.nesdev.org/wiki/PPU_frame_timing#CPU-PPU_Clock_Alignment
"""
from pathlib import Path
import subprocess
import tempfile
import unittest

CLOSE = 27392  # zero-based final CPU cycle of NTSC frame 0 at the default launch
DMA = 26873
COUNTS = (27393, 57173)  # cycles at the first two vblanks at the default launch
PAIR = (0x0620, 2, 0x0621, 7)
TRIPLE = PAIR + ("--also", 0x0622, 3)

# The launch matrix: every value of each NTSC power-on phase parameter.
GETS = (False, True)
DOT_OFFSETS = (0, 1, 2)
ALIGNMENTS = (0, 1, 2, 3)

# NTSC (clock::timing): 12 master clocks per CPU cycle, 4 per PPU dot.
CPU_DIV, PPU_DIV = 12, 4
# clock::RELEASE_LEAD: the dots of the two cycles before the CPU's reset sequence.
# https://www.nesdev.org/wiki/PPU_power_up_state
RELEASE_LEAD = 6
# The program writes no PPU register, so rendering stays off and no frame
# skips its last dot: every frame is 262 lines of 341 dots.
FRAME_DOTS = 262 * 341
# The PPU sets the vblank flag at dot 1 of scanline 241.
# https://www.nesdev.org/wiki/PPU_frame_timing
VBL_DOT = 241 * 341 + 1
# Cycles from the strobe-low write to the $0622 store in the poll variant:
# four LDA abs, AND #, BEQ not taken, LDA #, and the STA abs write cycle.
POLL_TAIL = 4 * 4 + 2 + 2 + 2 + 4
# The driver gives up on a launch that has not begun its second vblank by
# this cycle: the latest second vblank in the matrix (`test_phase_schedule`
# pins it).
GUARD = 57174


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


def lead_dots(dot_offset):
    # clock::lead_dots: whole dots by which the PPU leads, `dot_offset` modulo
    # the dots that begin in one CPU cycle, rounded up (3 on NTSC).
    return RELEASE_LEAD + dot_offset % -(-CPU_DIV // PPU_DIV)


def first_wait(alignment):
    # Clock::power_on: master clocks into the CPU's first cycle at which the
    # PPU's first dot completes.
    return PPU_DIV + alignment % PPU_DIV


def vblank_counts(dot_offset, alignment):
    """`Counters.cycles` as each of the first two vblanks begins.

    The PPU powers on at (0, lead) (`nes::ppu_power_on_ahead`), and each tick
    runs the dot it is on, then advances. So the vblank dot of frame `f`,
    linear dot `VBL_DOT + f * FRAME_DOTS` from (0, 0), is the PPU's dot number
    `VBL_DOT + f * FRAME_DOTS - lead` counted from 0. Dot `n` completes `n`
    dots after the first, at master clock `first_wait + PPU_DIV * n`. CPU
    cycle `c`, counted from 0, runs the dots that complete in master clocks
    (12c, 12c + 12]: `run_ppu` ticks while `ppu_wait <= cpu_div`, so a dot
    that completes on a cycle's last master clock belongs to it. After that
    cycle `Counters.cycles` is `c + 1`, the ceiling of the master clock / 12.
    """
    lead = lead_dots(dot_offset)
    counts = []
    for frame in (0, 1):
        n = VBL_DOT + frame * FRAME_DOTS - lead
        master = first_wait(alignment) + PPU_DIV * n
        counts.append(-(-master // CPU_DIV))
    return tuple(counts)


def stepped_counts(dot_offset, alignment):
    # The same, one CPU cycle at a time with `dots_in_cycle` and `next_wait`
    # from crates/nes/specs/Clock.antt.
    wait = first_wait(alignment)
    want = [VBL_DOT + frame * FRAME_DOTS - lead_dots(dot_offset) + 1 for frame in (0, 1)]
    ran, cycles, counts = 0, 0, []
    while len(counts) < 2:
        dots = 0 if CPU_DIV < wait else (CPU_DIV - wait) // PPU_DIV + 1
        wait = wait + dots * PPU_DIV - CPU_DIV
        ran += dots
        cycles += 1
        if ran >= want[len(counts)]:
            counts.append(cycles)
    return tuple(counts)


def boot_row(get, dot_offset, alignment):
    # The machine as `Nes::power_on` leaves it, before its first cycle. The
    # APU (odd_cycle, frame.cycle, dmc.timer_counter) is the power-on APU,
    # (false, 0, 1023), clocked once when the first cycle is a GET: the parity
    # flips and the DMC timer counts down. The frame counter then stands at 2,
    # as after a reset (`Apu::power_on_with_phase`, spec `apu_power_on_phase`;
    # docs/pinning.md, "What a reset leaves of the APU"). Then the clock's
    # `ppu_wait` and the PPU's scanline and dot.
    apu = (True, 2, 1022) if get else (False, 0, 1023)
    fields = apu + (first_wait(alignment), 0, lead_dots(dot_offset))
    text = " ".join(str(f).lower() for f in fields)
    return f"boot {str(get).lower()} {dot_offset} {alignment} {text}"


def launch_rows(poll, get, dot_offset, alignment):
    """The lines the driver prints at one vblank each, for one launch.

    The pulses sit on the launch's own frame-0 close and the two cycles after
    it. The CPU's schedule, so the DMA request, depends on none of the phase
    parameters, and the GET/PUT schedule only on `get`: `commit` holds at
    every (dot_offset, alignment). In the poll variant the low strobe is a
    PUT write that takes effect on the next GET, which latches the pads held
    on that cycle; the $0622 store comes `POLL_TAIL` cycles after the strobe
    write, and only if Start was latched.
    """
    counts = vblank_counts(dot_offset, alignment)
    close = counts[0] - 1
    write = commit(DMA, get)
    done = write + POLL_TAIL if poll else write
    rows = []
    for at in (close, close + 1, close + 2):
        for elapsed in counts:
            store = write if write < elapsed else 0
            hit = done < elapsed and (not poll or at == write + 1)
            rows.append(f"{str(get).lower()} {dot_offset} {alignment} {at} {elapsed} {DMA} "
                        f"{store} 2 7 {3 if hit else 0}")
    return rows


def default_rows(poll):
    # The expectations from before the phase parameters, at the default
    # (dot_offset, alignment) = (0, 0). `test_phase_schedule` checks that
    # `launch_rows` still gives exactly these.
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
    return expected


def without_phase(row):
    # Drops the dot_offset and alignment fields from a driver line.
    fields = row.split()
    return " ".join(fields[:1] + fields[3:])


# (odd_cycle, frame.cycle, dmc.timer_counter) with only odd_cycle flipped, as
# this test once set it by hand: a state no launch reaches.
OLD_FLIPPED = ("true", "0", "1023")


def boot_apu(row):
    return tuple(row.split()[4:7])


def launch_key(row):
    # (get, dot_offset, alignment) of a boot line or a vblank line.
    fields = row.split()
    if fields[0] == "boot":
        fields = fields[1:]
    return (fields[0] == "true", int(fields[1]), int(fields[2]))


DRIVER = r'''#![dialect(Rust)]
#![targets("x86_64-linux")]

use nes::{Input, Nes, Output, PowerOn};
use std::process::ExitCode;

// The latest second vblank of any launch in the matrix, from the test's
// derivation. A launch still short of it here has gone wrong.
const GUARD: u64 = 57174;

// The zero-based last cycle of frame 0 for this launch, with no input.
fn close(boot: &Nes) -> Option<u64> {
    let mut n = boot.clone();
    let mut out = Output::new();
    while n.counters.vblanks == 0 {
        if n.counters.cycles >= GUARD {
            return None;
        }
        if !nes::watch::cycle(&mut n, Input::none(), &mut out) {
            return None;
        }
    }
    Some(n.counters.cycles - 1)
}

fn run(boot: &Nes, get: bool, dot: u8, align: u8, at: u64) -> bool {
    let mut n = boot.clone();
    let mut out = Output::new();
    let mut request = 0u64;
    let mut store = 0u64;
    while n.counters.vblanks < 2 {
        let t = n.counters.cycles;
        if t >= GUARD {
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
            println!("{} {} {} {} {} {} {} {} {} {}", get, dot, align, at, n.counters.cycles,
                request, store, n.ram[0x0620], n.ram[0x0621], n.ram[0x0622]);
            n.ports.polled = false;
        }
    }
    true
}

fn launch(rom: &cart::Rom, get: bool, dot: u8, align: u8) -> bool {
    let base = PowerOn::default();
    let config = PowerOn { get_first: get, dot_offset: dot, alignment: align, ..base };
    let boot = Nes::power_on(rom.clone(), config).unwrap();
    println!("boot {} {} {} {} {} {} {} {} {}", get, dot, align, boot.apu.odd_cycle,
        boot.apu.frame.cycle, boot.apu.dmc.timer_counter, boot.clock.ppu_wait,
        boot.ppu.scanline, boot.ppu.dot);
    let last = match close(&boot) {
        Some(c) => c,
        None => return false,
    };
    for at in [last, last + 1, last + 2] {
        if !run(&boot, get, dot, align, at) {
            return false;
        }
    }
    true
}

fn main() -> ExitCode {
    let file = std::env::args().skip(1).next().unwrap();
    let rom = cart::parse(&std::fs::read(&file).unwrap()).unwrap();
    for get in [false, true] {
        for dot in [0u8, 1, 2] {
            for align in [0u8, 1, 2, 3] {
                if !launch(&rom, get, dot, align) {
                    return ExitCode::from(1);
                }
            }
        }
    }
    ExitCode::SUCCESS
}
'''


def expected_launches(poll):
    # In the driver's order: the boot line, then two lines per pulse.
    return {(get, d, a): [boot_row(get, d, a)] + launch_rows(poll, get, d, a)
            for get in GETS for d in DOT_OFFSETS for a in ALIGNMENTS}


class LaunchParity(unittest.TestCase):
    def test_schedule(self):
        # This arithmetic-only test also runs without the builder.
        self.assertEqual([(commit(t, False), commit(t, True))
                          for t in (DMA - 1, DMA, DMA + 1)],
                         [(27392, 27391), (27392, 27393), (27394, 27393)])
        first = 241 * 341 + 2 - RELEASE_LEAD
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

    def test_phase_schedule(self):
        # Arithmetic only, like test_schedule.
        self.assertEqual(vblank_counts(0, 0), COUNTS)
        self.assertEqual(vblank_counts(0, 0)[0] - 1, CLOSE)
        table = {(d, a): vblank_counts(d, a) for d in DOT_OFFSETS for a in ALIGNMENTS}
        self.assertEqual(table, {
            (0, 0): (27393, 57173), (0, 1): (27393, 57174),
            (0, 2): (27393, 57174), (0, 3): (27393, 57174),
            (1, 0): (27392, 57173), (1, 1): (27393, 57173),
            (1, 2): (27393, 57173), (1, 3): (27393, 57173),
            (2, 0): (27392, 57173), (2, 1): (27392, 57173),
            (2, 2): (27392, 57173), (2, 3): (27392, 57173),
        })
        for (d, a), counts in table.items():
            self.assertEqual(stepped_counts(d, a), counts, (d, a))
        # Together the two parameters give all 12 NTSC master-clock phases of
        # a dot against the CPU clock (docs/nondeterminism.md).
        phases = {(first_wait(a) - PPU_DIV * lead_dots(d)) % CPU_DIV
                  for d in DOT_OFFSETS for a in ALIGNMENTS}
        self.assertEqual(phases, set(range(CPU_DIV)))
        # NTSC has three dots per CPU cycle: offset 3 is offset 0.
        self.assertEqual(lead_dots(3), RELEASE_LEAD)
        self.assertEqual(GUARD, max(counts[1] for counts in table.values()))
        self.assertIn(f"const GUARD: u64 = {GUARD};", DRIVER)
        # The poll variant's tail, decoded from the program.
        code = program(DMA, True)
        i = code.index(bytes.fromhex("a900 8d1640")) + 5
        count = 0
        while True:
            size, cycles = {0xA9: (2, 2), 0x8D: (3, 4), 0xAD: (3, 4), 0x29: (2, 2),
                            0xF0: (2, 2)}[code[i]]
            count += cycles
            if code[i:i+3] == bytes.fromhex("8d2206"):
                break
            i += size
        self.assertEqual(count, POLL_TAIL)
        # In every launch the poll variant's $0622 store, if any, falls in
        # frame 1, so only the second vblank can see it.
        for get in GETS:
            for counts in table.values():
                self.assertTrue(counts[0] <= commit(DMA, get) + POLL_TAIL < counts[1])
        # At the default phase the expectations are exactly those from before
        # the phase parameters, for both values of get.
        for poll in (False, True):
            rows = [without_phase(row)
                    for get in GETS for row in launch_rows(poll, get, 0, 0)]
            self.assertEqual(rows, default_rows(poll), f"poll={poll}")
            for lines in expected_launches(poll).values():
                self.assertNotEqual(boot_apu(lines[0]), OLD_FLIPPED)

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
                p = subprocess.run([driver, rom], capture_output=True, text=True, timeout=600)
                self.assertEqual(p.returncode, 0, p.stdout[-2000:] + p.stderr)
                lines = p.stdout.splitlines()
                got = {}
                for row in lines:
                    got.setdefault(launch_key(row), []).append(row)
                expected = expected_launches(poll)
                self.assertEqual(list(got), list(expected), f"poll={poll}")
                for launch, rows in expected.items():
                    with self.subTest(poll=poll, launch=launch):
                        # The old hand-flipped APU is never built.
                        self.assertNotEqual(boot_apu(got[launch][0]), OLD_FLIPPED)
                        self.assertEqual(got[launch], rows)
                # The default launch prints what it printed before the
                # phase parameters.
                default = [without_phase(row) for get in GETS
                           for row in got[(get, 0, 0)][1:]]
                self.assertEqual(default, default_rows(poll), f"poll={poll}")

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
