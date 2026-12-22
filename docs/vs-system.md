# The Vs. System

Nintendo's arcade board is close to a home console: the same CPU, an RGB PPU, and on the controller ports a panel with coin slots
and switches. ratnes has the board's own ROM sockets as mapper 99 ([docs/boards.md](boards.md)), the panel, and the RGB PPUs. The
protection chips and a second CPU are still missing: issue [#38](https://github.com/mikolalysenko/ratnes/issues/38).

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

It is a device beside the console, like the Arkanoid controller, so a savestate and a recording don't hold it, and `--panel` can't be used
with them. `ratnes pipe`, `serve` and `search` have no panel yet: there the ports are a home console's.

## The PPU

Byte 13 of the header names it. All of them make red, green and blue from a table inside the chip, so `--png` writes those colours (`src/rgb.rt`), as
[the wiki has the tables](https://www.nesdev.org/wiki/PPU_palettes#RGB). The four 2C04 have the same colours in four different orders, so that a game only looks right
on its own chip. An emphasis bit drives its colour to the full.

[None of them leaves out a dot of an odd frame](https://www.nesdev.org/wiki/PPU_variants#RGB), as a 2C02 does with the picture on: `vs::cycle` in `crates/nes/src/vs.rt` makes every frame an even
one. Their OAM and their palette [can't be read back](https://www.nesdev.org/wiki/PPU_variants#RGB). ratnes still reads them as a late 2C02 does.

The four 2C05 have the colours of the 2C03. They have [PPUCTRL and PPUMASK the other way round](https://www.nesdev.org/wiki/Vs._System#Registers), and
[an identifier](https://www.nesdev.org/wiki/PPU_registers#2C05_identifier) in the bits of PPUSTATUS that other PPUs leave open. Nobody has read it from the chips: the
values are what the games compare with. For the 2C05-02 that includes bit 5, the sprite overflow flag, so ratnes has that bit always set. The one game known to have a
2C05-01 doesn't look, and `$1E` there is a guess (UNPINNED). The console model itself has none of this: the host gives it to each cycle in `Wires::ppu`.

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

`tests/test_vs_panel.py` has programs that try all of this. No image of a game was at hand, so no game has been run.
