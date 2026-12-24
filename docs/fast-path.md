# The fast path

`Nes::cycle` is what the console does. It runs one CPU cycle at a time, and three dots of the
picture chip in each, because that is how the parts see each other. Most of the time they don't
look: a program that adds two numbers in RAM neither knows nor cares where the beam is. The crate
`quick` uses that. It gives the same console, frame by frame, without going through the cycles.

[design.md](design.md) allows a faster path only as a function proved equal to `Nes::cycle`. This
page says what is to be proved, in what pieces, and which are done. Until the last one is, `quick`
is a prototype on a branch of its own (`wip/fast-emu`), and the released emulator doesn't call it.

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

## Writes to the picture chip, and stops within a line

Most games write to `$2000`, `$2005` and `$2006` in mid-picture, and a whole catch-up for each
write would cost more than everything else. Three steps make them cheap, in this order:

- **The write waits** (`quick::scroll`). One that only changes the scroll `t` or fine X goes to
  registers that the chip looks at in few places of a line. If no such place comes within the
  write's own dots and a margin, the new value is kept beside the chip (`Scroll`) and put in when
  the chip has got there. The statement: ticks over dots that don't use `t` and fine X commute with
  setting them. The registers follow the bus from the rise of M2, before the CPU's byte is on it,
  so what they hold for that dot (`passing`) counts as a change as well, even if the write itself
  changes nothing.
- **The chip stops at the dot** (`reach`, `single::reached`). It runs to the very dot of the
  access, not to the end of the cycle, and the rest of the cycle's dots are owed with the next
  ones: `ppu_wait` says where in the cycle it stands. `near` does so in the cycles around an event
  too, and there takes the cycle's other dots at once, as the event may be among them.
- **Parts of a fetch group** (`tile::part`). From any dot to any other within the eight.

## The picture

The chip's state goes on without the picture: what a line leaves behind (`line::picture`) needs
only its last columns. With somebody watching, `quick::draw` works out the line's pixels at the
first dot of a fetch group from which nothing is under way, up to the end of the line:

    rest: the pixels that `Ppu::tick` would write from here to dot 260, if no register changes

If the program does change something in mid-line, the pixels that are still in the chip's latches
and those after them are written again from there, by ticks or by another `rest`. So the proof is
that the pixels up to the chip's place are right, whatever stands after them:

    Shown nes out = every pixel before the one that the next dot writes is Nes::cycle's

`rest` itself is about one line: a pixel is what the shift registers give after as many shifts,
the registers' halves are the columns that were fetched, and `mixed` is `pixel::choose` in eight
lanes. `shades` is `palette::read_color` in sixteen, by the library's contract for `swizzle_dyn`.

## The sound

`apu::held::record` is `apu::many::advance` that also tells `Apu::levels` after each cycle, in
runs of equal ones, and `cart::heard::record` the same for `Cart::sound`:

    expand (record n) ≡ the levels after each of the n clocks

From one change to the next only timers run, which `many::run_timers` already covers, so each
channel needs one lemma: its level stays for `lasts` clocks. The host's resampler takes a run at
once (`src/wav.rt`, no part of the machine).

## Landing

Each step lands with its proof and is of use without the next:

1. the many-steps of the three chips and the CPU's blocks (pieces 1 to 4);
2. the console with the picture chip caught up by plain ticks (pieces 2, 3, 6, 8, 9);
3. the picture chip's lines in place of the ticks (pieces 5 and 7);
4. waiting writes and stops within a line;
5. the picture by lines, and the sound in runs.

## Checks that are not proofs

`tools/racecheck` runs a game both ways and compares save states: `compare` and `find` with the
picture, `compare-state` and `find-state` without it, which is what whole lines and jumps need.
`compare-sound` compares the levels of both sound chips in every cycle. `find` compares after every step, by letting a copy catch up. It found what comparing at the end
of each frame could not: the colours of a line's last column are picked after the scroll address
has moved down a row, and nothing is left of them when the next line begins. The passing value of
a write to `$2005` was another: no state shows it at the end of the frame, but a pixel did.

On the branch, `ratnes run`, `serve`, `pipe` and `search` go the fast way too, so that the test
suite, the test ROMs and the replays of whole games check it as well. `tools/bench/fuzz.py` runs
made-up programs on every board, for those that no game is at hand for.
