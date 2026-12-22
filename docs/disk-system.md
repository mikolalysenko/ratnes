# The Famicom Disk System

ratnes has Nintendo's RAM adapter and its disk drive as mapper 20: the memory, the timer, the refresh watchdog, the drive bit
by bit, and the sound. Issue [#39](https://github.com/mikolalysenko/ratnes/issues/39) has what is still missing.

## Running a disk

The adapter starts a program of Nintendo's from 8 KiB of ROM, which ratnes doesn't have and can't give out. You need a copy
of your own.

```sh
ratnes run GAME.fds --fds-bios FILE --frames 600 --png out.png
ratnes run GAME.fds --fds-bios FILE --disk 900=0,960=2     # out at frame 900, side 2 in at 960
ratnes run GAME.fds --fds-bios FILE --movie IN.rnm --save-disk AFTER.fds    # the disk as the game left it
ratnes disk GAME.fds --fds-bios FILE --out GAME.nes        # one file with both, for every other command
```

`--disk FRAME=SIDE[,...]` changes the disk before a frame runs: 1 is the first side of the file, and 0 takes the disk out. A game
that asks for the other side wants to see the drive empty first. The first side is in the drive at power-on.

A movie changes disks by its frames' command bits, as `.fm2` files name them: `4` takes the disk out or puts it in, and `8` goes on to the
next side while the drive is empty. That is how FCEUmm was seen to behave. A movie says `fds 1` (`FDS 1` in an `.fm2`), and `--record` keeps the
commands. The checksum in an `.fm2` is that of another file, so it needs `--force`.

`--save-disk FILE` writes all sides as they are at the end, which can go in again. A power cycle in a movie leaves the disk and what was written
to it as they are. `ratnes pipe` and `ratnes serve` take a `.fds` file with `--fds-bios` too, and `ratnes info` says how many sides one has.

`.fds` files have [65,500 bytes a side](https://www.nesdev.org/wiki/FDS_file_format), with or without a 16-byte header, and
leave out what lies between the blocks. `src/fds.rt` puts it back: 28,300 bits before the first block and 976 between two,
the mark before each block and the CRC after it.

## The image

The converted file is a NES 2.0 image: the program is its PRG ROM, 32 KiB of PRG RAM and 8 KiB of CHR RAM are in the header, and
the drive with its disks is the miscellaneous ROM. 16 bytes come first:

| Byte | What it says |
|---|---|
| 0 | How many sides follow |
| 1 | Bit 0: they are protected from writes. Bit 1: the head goes home as soon as the motor is off, and not from the end of the disk only |
| 2, 3 | How long the drive takes to be ready after the motor starts, in the time of eight bits |
| 4, 5 | How long the head takes to go back, likewise |
| 6, 7 | How much of a side the head passes, in sixteens of bytes |
| 8 | The side in the drive at power-on, or 0 |

Then there are 96 KiB for each side, as the head meets them, with the lowest bit of a byte first. What a program writes to a disk is in
`Cart::vram`, as the difference from that, so a save state has it.

## What the machine does

`crates/cart/src/board/fds.rt` has the adapter, `fds_drive.rt` the drive and the bits between the two, and `fds_sound.rt` the
sound; `specs/Fds.antt` and `specs/FdsSound.antt` say what each step does.

- **Memory.** 32 KiB of RAM at `$6000-$DFFF`, the program at `$E000-$FFFF`, 8 KiB of CHR RAM, and bit 3 of `$4025` for the
  nametables.
- **Timer.** `$4020-$4022` count CPU cycles, once or again and again. The reload value can be written while `$4023` has the disk
  registers off, and stays when the timer stops.
- **Refresh watchdog.** The adapter refreshes a row of its DRAM in cycles in which the CPU leaves the RAM alone. If a program keeps it
  busy for too long, bit 1 of `$4030` is set and it interrupts
  ([measurements](https://forums.nesdev.org/viewtopic.php?t=26359)).
- **Drive.** A bit passes every 56 thirds of a CPU cycle, so a byte takes 149 1/3 cycles. The shift register, the search for a block's mark,
  the CRC and the end of a block work on those bits, for reading and for writing. The head passes the whole side in about
  six seconds and then goes back.
- **`$4023`.** Clearing bit 0 resets the disk registers as [measured](https://forums.nesdev.org/viewtopic.php?t=26313), and bit 1 does it
  for the sound.
- **Sound.** One wave of 64 samples, the table that bends its pitch, both envelopes, `$4089`'s volumes, and
  the readable registers `$4090-$4097`. The volume is a pulse of up to 32 cycles' width. `src/cartsound.rt` makes it 2.4 times
  as loud as one of the console's pulses at the loudest, behind a low-pass filter at 2 kHz, as
  [the wiki](https://www.nesdev.org/wiki/FDS_audio#Mixing) describes them.

## Tests

`tests/test_board_fds.py` needs neither Nintendo's program nor a game. It compares the sound with a second model in Python, checks the
timer, the watchdog and `$4023` against the pages above, reads and writes blocks through the registers, and starts a program of its own that
reads two sides, with a change of disks between them.

No game and no copy of Nintendo's program was at hand, so **no commercial disk has been run**. Nothing here has been compared with a
recording or a capture from hardware.

## Beside other emulators

The programs of the tests also run in Mesen's libretro core, FCEUmm and Nestopia, in place of Nintendo's. Agreement with them pins nothing. Where
ratnes differs, it follows the page named:

| What | ratnes | Others |
|---|---|---|
| `$4030` as a byte arrives | Bit 7, and bit 1 is the watchdog ([wiki](https://www.nesdev.org/wiki/Family_Computer_Disk_System)) | Mesen's core sets bit 1, and has no watchdog |
| Pitch while the bending table is halted | `$4084` and `$4085` still bend it ([wiki](https://www.nesdev.org/wiki/FDS_audio)) | Nestopia does the same; Mesen's core and FCEUmm play the plain pitch |
| `$4091`, `$4093-$4097` | The units' inner state ([wiki](https://www.nesdev.org/wiki/FDS_audio)) | All three give the open bus |
| Loudest square wave of 107 Hz, against a pulse of the console | 7.6 dB louder | Mesen's core 4.5, FCEUmm 7.8, Nestopia 6.4 |
| Low-pass filter | 2 kHz | Mesen's core and FCEUmm have hardly any; Nestopia's is close to it |

## Not known, or not there

- `UNPINNED`: how long a drive takes to be ready and to go back; whether its head goes home as soon as the motor stops; the registers at
  power-on; whether bit 7 of `$4083` has the envelopes run faster or stop; which of the sound's units goes first and in which of 16 cycles;
  the upper half of `$4095`. The headers of the three modules have the rest.
- `.fds` files leave out the CRCs and the gaps, so `--save-disk` loses a CRC that is wrong on purpose. On a side that was written to, a block
  that is out of the usual order ends the side, as it is what is left of an older one.
- `ratnes search` takes the converted image only.
- The expansion connector on the adapter has nothing plugged in.
