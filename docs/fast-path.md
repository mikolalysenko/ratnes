# The fast path

`Nes::cycle` is what the console does. It runs one CPU cycle at a time, and three dots of the
picture chip in each, because that is how the parts see each other. Most of the time they don't
look: a program that adds two numbers in RAM neither knows nor cares where the beam is. The crate
`quick` uses that. It gives the same console, frame by frame, without going through the cycles.

[design.md](design.md) allows a faster path only as a function proved equal to `Nes::cycle`. This
page says what is to be proved, in what pieces, and which are done. Until the last one is, `quick`
is a prototype and nothing in the emulator calls it.

## The theorem

    pub fn run_frame(nes: &mut Nes, quick: &mut Quick, input: Input, out: &mut Output)
        ensures sem { specs.nes_run_frame_post nes.old nes.new out.old out' input }

`nes_run_frame_post` is the postcondition of `Nes::run_frame`: some number of cycles, the last of
them the first to count a new vertical blank. `out'` is what `Nes::run_frame` would have shown;
`out.new` is the same when `quick.draw` is on, and otherwise says nothing about the picture, which
no part of the console reads (`nes_cycle_body_indep_out`).

## What stays behind

| Part | Stays behind by | Catches up before |
| --- | --- | --- |
| Picture chip, and what the board counts on its bus | `owed` cycles | an access to `$2000`-`$3FFF`, a write that changes what it reads, NMI or the board's interrupt may move |
| Console's sound chip | `behind` cycles | an access to `$4000`-`$401F`, its interrupt or the DMC's request may move |
| Sound chip on the cartridge | `late` cycles | an access to it |

Everything else is where `Nes::cycle` would have it: the CPU, RAM, the program's banks, the
board's timers, DMA, the ports, the counters of cycles.

The invariant of the whole path says so. With `real` the console that `Nes::cycle` would have:

    Behind owed behind late real nes =
        real ≡ picture owed (record nes { apu = apu_clocks behind nes.apu; cart.vram = .. late .. })

`picture k` runs the picture chip through `k` cycles in which nobody accesses it: for each, the
dots that are due (`run_ppu_spec`), then the part of the board's clock that has to do with the
chip's bus (MMC3's filter, MMC5's idle count). It touches `ppu`, `clock.ppu_wait`, the counters
of frames and blanks, and of the cartridge only what the chip's bus moves.

## The pieces

Each is a statement about one part, proved in that part's crate and imported from its `specs/`.

1. **CPU** (`cpu::block::run`). A run of whole instructions is `steps`: the processor's clock,
   cycle by cycle, on a memory where every access is plain (RAM, program ROM, cartridge RAM, and
   `$2002` while its value is known). `steps_each` gives every cycle's state and access.
2. **Sound chip** (`apu::many`). `advance n` is `n` clocks. `quiet` gives a number of cycles in
   which the interrupt line, the DMC's request and its buffer stay.
3. **Cartridge** (`cart::many`). `clock n` is `n` clocks of the board. `quiet` gives a number of
   cycles in which its interrupt line stays.
4. **Picture chip, nothing fetched** (`ppu::many`). `blank`, `dark` and `decay` are as many ticks.
5. **Picture chip, a line** (`quick::{tile, run, line, jump}`). Eight dots, many columns, a line
   and many lines are as many ticks, for a cartridge whose pages are in `Pages`.
6. **Pages** (`quick::pages`). A byte read through the tables is the byte that the board gives,
   for the program and for the picture. A write that keeps the banks keeps the tables.
7. **Watching boards** (`quick::{clocks, rises}`, `cart::watch`). What MMC3's counter, MMC5's
   detector and the latches of MMC2 and MMC4 see in those dots.
8. **When something happens** (`quick::{quiet, status}`). For the number of cycles given, NMI,
   the board's interrupt and the value of `$2002` stay.
9. **Console** (`quick::{lib, lag, single, copy}`). Each step of `advance` keeps `Behind` and moves
   `real` by as many cycles as it says.

Pieces 1 to 4 and 6 don't need each other. Piece 9 needs only the statements of the others.

## How piece 9 goes

One cycle at a time. A cycle is *hidden* if DMA is idle, the CPU's access is plain or goes to a
register of the cartridge that the picture chip doesn't feel, and piece 2's and 8's bounds have a
cycle left. For a hidden cycle `nes_cycle_body` falls apart:

    cycle (picture k nes) ≡ picture (k + 1) (side nes)

where `side` is the access, the CPU's clock, the ports, the counters and the timers. That needs
two facts about each board: the chip's bus leaves alone what `side` reads, and `side` leaves alone
what the chip reads. A block is then `n` hidden cycles, by `steps_each`. A cycle that isn't hidden
is `Nes::cycle` itself, after everything has caught up, with the chip's dots run through piece 5.

## Landing

Each step lands with its proof and is of use without the next:

1. the many-steps of the three chips and the CPU's blocks (pieces 1 to 4);
2. the console with the picture chip caught up by plain ticks (pieces 2, 3, 6, 8, 9);
3. the picture chip's lines in place of the ticks (pieces 5 and 7).

## Checks that are not proofs

`tools/racecheck` runs a game both ways and compares save states: `compare` and `find` with the
picture, `compare-state` and `find-state` without it, which is what whole lines and jumps need.
`find` compares after every step, by letting a copy catch up. It found what comparing at the end
of each frame could not: the colours of a line's last column are picked after the scroll address
has moved down a row, and nothing is left of them when the next line begins.
