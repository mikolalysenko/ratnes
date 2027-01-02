# The Vs. System

Nintendo's arcade board is close to a home console: the same CPU, an RGB PPU, and on the controller ports a panel with coin slots
and switches. ratnes has the board's own ROM sockets as mapper 99 ([docs/boards.md](boards.md)), the panel, the RGB PPUs, and the
protection chips. `ratnes run` can also run both halves of a mapper 99 DualSystem together.

## The panel

An image whose header names the console gets a panel. `ratnes info` prints what the header says of it.

```sh
ratnes run GAME.nes --panel coin=120,coin=180 --frames 600 --png out.png
ratnes run GAME.nes --panel dip=05,service=60-70 --frames 600
ratnes run GAME.nes --movie IN.fm2 --force                  # command 16 of a frame drops a coin
```

| Item of `--panel` | What it does |
|---|---|
| `dip=HEX` | The eight DIP switches: bit 0 is switch 1, and a set bit a switch that is on. All are off by default |
| `coin=FRAME`, `coin2=FRAME` | A coin falls through the first or the second slot as the frame begins |
| `service=FIRST-LAST` | The service button is held through these frames |
| `left`, `right` | Which stick the first player has, in place of what the header says |
| `main` | The game runs on the board's first CPU |
| `on` | None of these: a panel for an image whose header doesn't ask for one |

**The light gun** is `--zapper 1:...`, as on a home console. It hangs on `$4016` in place of the first stick there and answers through the same shift
register, [with the protocol of a standard controller](https://www.nesdev.org/wiki/Zapper#Output_($4016/$4017_read)): eight bits, of which the last two are the light and the
trigger. That it hangs on `$4016` is how [MAME](https://github.com/mamedev/mame/blob/master/src/mame/nintendo/vsnes.cpp) has it for the three games with a gun; the wiki doesn't say (UNPINNED).
It sees the RGB PPU's colours, not a 2C02's.

It is a device beside the console, like the Arkanoid controller, so a savestate and a recording don't hold it, and `--panel` can't be used
with them. `ratnes pipe` and `serve` have no panel yet: there the ports are a home console's. `search` refuses these images.

## DualSystem

For a NES 2.0 Vs. image with mapper 99 and hardware type 5 or 6 in byte 13, `run` starts both boards.
The normal controls, movie, trace, sound, RAM peeks and picture follow the main side unless
`--vs-side sub` selects the other one.

```sh
ratnes run PAIR.nes --frames 360 --panel coin=60 --peer-panel dip=01,coin=90 \
  --peer-pads 120=01/00,122=00/00 --png main.png --peer-png sub.png
```

- `--peer-panel` sets the other panel's switches, coins, service button and stick order.
  The sockets fix the two panel IDs, regardless of `main` in either panel script.
- `--peer-pads` sets both of the other panel's sticks, each a hex byte with A in bit 0 through
  Right in bit 7. Separate them with a slash. A pair stays in effect until the next frame
  specified. The first pair may omit `0=`. The sticks start released.
- `--peer-png` writes the second screen. Both consoles keep running even without a second picture.
  A movie's reset and power commands reach both. `--save-ram` follows the shared battery memory.

The [NES 2.0 layout](https://www.nesdev.org/wiki/NES_2.0#PRG-ROM_Area) splits the PRG evenly, with
the 40 KiB *Raid on Bungeling Bay* exception (32 KiB main and 8 KiB sub). With 32 KiB of CHR the
two PPUs get 16 KiB each. With 16 KiB both see the same data, with independent bank selects.

Both CPUs and both RGB PPUs [share one clock](https://www.nesdev.org/wiki/Vs._System#Synchronization).
In each CPU cycle the two buses use the same snapshot of the two OUT1 pins. Each pin low requests
an interrupt on the other CPU. Only the main pin steers the 2 KiB RAM at `$6000-$7FFF`. Low gives
it to the sub CPU, high to the main CPU. The other sees open bus. The sub side's watchdog resets both.
[`Link`](../crates/nes/src/dual.rt) and [its specification](../crates/nes/specs/Dual.antt) cover
the requests and transfer of the RAM. The host pairs the cycles in [`src/dual.rt`](../src/dual.rt).

[`tests/test_dualsystem.py`](../tests/test_dualsystem.py) runs two synthetic programs at a time,
including a round trip through shared RAM and both interrupt handlers. UNPINNED on a cabinet are
the initial low pin levels, the precise handoff at a simultaneous access, and the link state across a watchdog
reset. No commercial game has been checked here. The host does not emulate a second gun, mix the two
audio outputs or record the paired inputs. Paired games cannot use single-machine savestates,
`--blargg`, `pipe`, `serve` or `search`. Daughterboards and trainer images are unsupported for a pair.

## PlayChoice-10

The PlayChoice-10 has an RGB PPU too, and runs home games on it. An image whose header says so (console type 2 in byte 7) gets the
2C03 and its colours, and no panel: the ports have home controllers. The cabinet's other CPU, its menu and its clock are not there. `ratnes info` prints `console: playchoice-10`.

## The PPU

Byte 13 of the header names it. All of them make red, green and blue from a table inside the chip, so `--png` writes those colours (`src/rgb.rt`), as
[the wiki has the tables](https://www.nesdev.org/wiki/PPU_palettes#RGB). The four 2C04 have the same colours in four different orders, so that a game only looks right
on its own chip. An emphasis bit drives its colour to the full.

Three more things set them apart from a late 2C02, and the host puts a PPU with all three into the console (`Ppu::set_chip`, `Chip::Rgb`), for an image whose header names
a Vs. System and with `--panel`:

- [None of them leaves out a dot of an odd frame](https://www.nesdev.org/wiki/PPU_variants#RGB), as a 2C02 does with the picture on.
- Their OAM and their palette [can't be read back](https://www.nesdev.org/wiki/PPU_variants#RGB). `$2004` gives what is on the PPU's bus, as a register that can only be
  written does, and `$2007` gives [the memory outside the PPU](https://www.nesdev.org/wiki/PPU_registers#Reading_palette_RAM) also at the palette's addresses, one read late.
- OAMADDR [works as intended](https://www.nesdev.org/wiki/PPU_registers#OAMADDR_precautions): it copies no row of OAM.

`--ppu 2c02g|2c02e|2c03` puts another one in, also into a home console. That changes neither the colours nor a 2C05's registers.

The four 2C05 have the colours of the 2C03. They have [PPUCTRL and PPUMASK the other way round](https://www.nesdev.org/wiki/Vs._System#Registers), and
[an identifier](https://www.nesdev.org/wiki/PPU_registers#2C05_identifier) in the bits of PPUSTATUS that other PPUs leave open. Nobody has read it from the chips: the
values are what the games compare with. For the 2C05-02 that includes bit 5, the sprite overflow flag, so ratnes has that bit always set. The one game known to have a
2C05-01 doesn't look, and `$1E` there is a guess (UNPINNED). The console model itself has none of this: the host gives it to each cycle in `Wires::ppu`.

## The protection chips

Three games by Namco have mapper 206 and beside it a chip that the game asks for numbers before it starts. Byte 13 of the header
names it, and `Cart::fit_chip` puts it on the board (`crates/cart/src/board/paged_key.rt`).

| Hardware type | Game | Chip |
|---|---|---|
| 1 | *Atari R.B.I. Baseball* | Marked 127 |
| 2 | *TKO Boxing* | Marked 126 |
| 3 | *Super Xevious* | Unknown |

The 126 and the 127 are one circuit with different wiring: a shift register of 23 bits, in which bit 4 XOR bit 22 comes in at the bottom. A
read of `$5E00` sets every bit, and a read of `$5E01` returns eight of them and moves the register on. A11 isn't decoded, so `$5600` and
`$5601` do the same.

- The 127 was [measured on a board](https://forums.nesdev.org/viewtopic.php?p=179715#p179715), which gave the polynomial and the addresses. Which
  eight bits come out follows from the numbers: only one choice gives the 272 that we read off the photograph there.
- The 126's eight bits were found in the same way, from the [32 numbers in the game](https://problemkaputt.de/everynes.htm#vssystemprotections). That it has
  the 127's register is an inference, and those 32 numbers bear it out.
- Of the chip in *Super Xevious* nobody knows more than [the game's two questions](https://problemkaputt.de/everynes.htm#vssystemprotections) and the answers it wants.
  **This one is experimental**: ratnes gives those answers, and what it does at any other address or for any other question is made up. `ratnes info`
  says so too.

`UNPINNED`: the register at power-on, which both games set before they use it; that a write to the chip does nothing; whether reads of
`$1E00` and `$1E01` reach it too, since nothing on the 127's board seems to tell it A14.

## What the panel is

`crates/nes/src/vs.rt` makes the levels on the ports' lines, and [`crates/nes/specs/Vs.antt`](../crates/nes/specs/Vs.antt) is its specification.
The bits are those of [the wiki](https://www.nesdev.org/wiki/Vs._System#Registers) and of [Nintendo's circuit diagram](https://nesdev.org/VSSCHEM.pdf).

- Inverting buffers drive all eight lines, so nothing of the bus is left in a read of `$4016` or `$4017`. D1's input is open and reads 0.
- **D7 of `$4016` is 1 on the second CPU**, whose buffer has that input grounded, and 0 on the first. A game for a single CPU runs on the second one:
  [the watchdog listens to it](https://forums.nesdev.org/viewtopic.php?p=127463#p127463), and *Vs. Super Mario Bros.* has a dummy in the first
  one's socket, which ties a pin to ground.
- **The watchdog** resets the board if that CPU doesn't read `$4017` for a while. Six measurements on a board gave
  [1.23 to 1.33 seconds](https://forums.nesdev.org/viewtopic.php?p=127443#p127443). It is `Panel::patience`, 1.28 s.
- **A coin** holds its contact closed for [50 to 80 ms](https://forums.nesdev.org/viewtopic.php?p=127443#p127443), measured with eight coins. It is `Panel::fall`, 65 ms.
- **The sticks** have the shift registers of home controllers, down to the 1 that follows the eighth button. The left one is on `$4017`. Games differ in which one
  the first player has, and byte 15 of the header says it. Then the directions, A and B change places, and
  [the panel's buttons don't](https://forums.nesdev.org/viewtopic.php?p=220654#p220654): button 1, which starts a game, is where Select is, and button 3 where Start is; 2 and 4 are those of `$4017`.

`UNPINNED`: how long the watchdog holds the reset line, which nothing on the board can tell; that the service button doesn't bounce. The
coin counter at `$4020` has no effect that a program could see, and is left out.

`tests/test_vs_panel.py` has programs that try all of this, and `tests/test_board_vs.py` the chips' numbers. No image of a game was at hand, so no game has been run.
