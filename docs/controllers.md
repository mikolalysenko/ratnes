# Controllers and expansion devices

`ratnes run` accepts a script of switch closures for each device. A game controls
when the reports load and when each bit shifts. For example, hold both outer
switches on the top row of a mat, release them on frame 30, then press the
next two on frame 50.

```sh
ratnes run game.nes --frames 90 --device power-pad2:1+4,30=none,50=5+6
```

Use `--device NAME` for a connected pad with all switches up. Add a colon
and a list of changes to play it. A change takes effect at the start of the
given frame and replaces the whole set of held switches. Frames start at zero
and strictly increase. Only the initial change can omit `0=`. Names are case
sensitive. Quote arguments containing shell metacharacters such as `*`.

| Device name | Socket | Button names |
| --- | --- | --- |
| [`power-pad1`, `power-pad2`](https://www.nesdev.org/wiki/Power_Pad) | Controller 1 or 2 | `1` through `12` in side B order. The two faces use the same switches. |
| [`family-trainer`, `tap-tap`](https://www.nesdev.org/wiki/Power_Pad#Family_Trainer_Mat) | Expansion | `1` through `12` in side B order, from top left to bottom right. |
| [`hyper-shot`](https://www.nesdev.org/wiki/Konami_Hyper_Shot) | Expansion | `RUN1 JUMP1 RUN2 JUMP2` on the Konami controller. |
| [`bandai-shot`](https://www.nesdev.org/wiki/Bandai_Hyper_Shot) | Expansion | Aim at `X/Y` or `away`, then append buttons from `TRIGGER B SELECT START UP DOWN LEFT RIGHT`. |
| [`boxing`](https://www.nesdev.org/wiki/Exciting_Boxing_Punching_Bag) | Expansion | `LHOOK RHOOK LJAB RJAB LEFT RIGHT BODY STRAIGHT` |
| [`mahjong`](https://www.nesdev.org/wiki/Jissen_Mahjong_controller) | Expansion | `A` through `N`, `RON RIICHI CHII PON KAN START SELECT` |
| [`party-tap`](https://www.nesdev.org/wiki/Partytap) | Expansion | `1` through `6` |
| [`top-rider`](https://www.nesdev.org/wiki/Top_Rider_Bike) | Expansion | `TILT-L TILT-R LEFT RIGHT BRAKE HIGH WHEELIE START SELECT`, plus at most one of `SLOW FAST TURBO`. |
| [`network`](https://www.nesdev.org/wiki/Famicom_Network_Controller) | Expansion | `A B SELECT START UP DOWN LEFT RIGHT`, digits `0` through `9` and `* # . C END`. This is the HVC-051 keypad only. |
| [`tablet`](https://www.nesdev.org/wiki/Oeka_Kids_tablet) | Expansion | `X/Y` touches the Oeka Kids tablet. Add `+CLICK` to hold the bar. `CLICK` holds it with no touch. |
| [`pachinko`](https://www.nesdev.org/wiki/Coconuts_Pachinko) | Expansion | Raw dial value, optionally followed by buttons from `A B SELECT START UP DOWN LEFT RIGHT`. |
| [`snes1`, `snes2`](https://www.nesdev.org/wiki/SNES_controller) | Controller 1 or 2 | `B Y SELECT START UP DOWN LEFT RIGHT A X L R` |
| [`vb1`, `vb2`](https://www.nesdev.org/wiki/Virtual_Boy_controller) | Controller 1 or 2 | `A B L R SELECT START UP DOWN LEFT RIGHT R-UP R-DOWN R-LEFT R-RIGHT`. `LOW` sets the battery flag. |
| [`port-test`](https://www.nesdev.org/wiki/Port_test_controller) | Both controller ports | No switches. D3 and D4 tap the alternating test patterns two bits apart. |

Repeat `--device` for different sockets. For example, `--device snes1:L --device
snes2:R` connects two pads. On `--console famicom` the built-in pads stay
attached. The expansion and cartridge sockets are still available. A connected expansion
device can share a register with a standard pad. For example, the Network
Controller reports on $4016 D1 while the first pad reports on D0. Plugging
in a Power Pad replaces the pad in that port, leaving D0 low.

The Family BASIC keyboard uses [`--keyboard`](semantics-nes.md), the Arkanoid
controller uses `--vaus`, and the light gun uses `--zapper`. A movie with
four pads can select `--four-player four-score`, `hori` or `simple`.
`--empty-port` disconnects a pad. The Vs. panel has [separate controls](vs-system.md).
The saved state, state key and movie recording formats do not store these
scripted devices. `--device` rejects `--save-state`, `--save-key`, `--record`
and `--blargg`.

## Tablet and dial

```sh
ratnes run game.nes --console famicom --frames 180 --device tablet:10/17,60=120/120+CLICK,121=none
ratnes run game.nes --console famicom --frames 180 --device pachinko:0,60=70+A,120=4,140=0
```

Coordinates are decimal readings from the tablet, X from 0 to 239 and Y
from 0 to 255, including the toolbar. The tablet answers on $4017 D2 and
D3. Both [keytest](https://github.com/zorchenhimer/keytest/blob/master/tablet.asm)
and [Oeka Kids test](https://github.com/pinobatch/little-things-nes/blob/master/oekakids/src/main.s)
wait for D2 high after writing $01 and low after $03. Some diagrams and comments
reverse the levels. The code follows the branches the drivers actually take.
Each acknowledged $03 presents one inverted bit, starting with the high bit of X.

`tablet@154/110/246` shows the default waits in CPU cycles for the first $01,
subsequent $01 writes and each $03. Use values from 0 to 65535. [Measurements](https://github.com/pinobatch/little-things-nes/tree/master/oekakids)
vary from bit to bit. The model uses fixed waits, holds the previous reply
until each acknowledgement, and samples throughout OUT0 low. These choices,
an interrupted request, zero coordinates without touch and the bits past the
18th are UNPINNED.

The Pachinko dial uses decimal values from 0 to 127. The physical end stop is
usually near 114 to 116. The counter runs even during serial reads. Strobing
copies the last completed conversion into the two shift registers. Returning
the dial to 0, 1 or 2 leaves the old conversion intact. `pachinko@20000/0/0`
shows the defaults for oscillator frequency in Hz, initial counter and initial
conversion. The frequency range is 1 to 1000000 Hz, and both initial values
are seven bits. UNPINNED are the individual oscillator, its starting phase,
the response to a discontinuous turn and an edge coincident with a strobe.
The model omits spring motion, analogue settling and counter ripple.

The [reader code](../crates/nes/src/readers.rt) has a [specification](../crates/nes/specs/Readers.antt).
[Synthetic programs](../tests/test_readers.py) poll both acknowledgement levels,
read each bit twice, and strobe the dial on both sides of a conversion.

## Turbo File

Attach an [ASCII Turbo File](https://www.nesdev.org/wiki/Turbo_File) with its own
battery image. This occupies the expansion socket. The console's controllers
and a cartridge's separate `--save-ram` still work.

```sh
ratnes run game.nes --frames 600 --console famicom --turbo-file teams.sav
ratnes run game.nes --frames 600 --turbo-file league.sav --turbo-bank 3
ratnes run game.nes --frames 600 --turbo-file data.rom --turbo-bank 2 --turbo-protect
```

The first example creates an 8192-byte file if it does not exist. Giving
`--turbo-bank` when creating a file creates a Turbo File II image of
32768 bytes. New images start at zero. Existing images keep their size.
Bank numbers run from 1 through 4, with bank 1 selected by default.
`--turbo-protect` requires an existing image and leaves it untouched.
It also lets a 32 KiB data ROM serve as the selected read-only pack.
Switches stay in the selected positions throughout the run.

The game sees a serial bit on $4017 D2. OUT1 low resets the bit address,
and the falling edge of OUT2 writes OUT0 and advances one bit, least
significant bit first. A game must write a bit back unchanged to seek past
it. Write protection inhibits the store while still advancing. Only the
game knows the directory format and checksums. The emulator saves the
whole raw image at the end of a successful run. As for other scripted
devices, recording, state files, state keys and `--blargg` are unavailable.

See the [counter and memory](../crates/nes/src/turbo.rt), the
[specification](../crates/nes/specs/Turbo.antt) and the [serial tests](../tests/test_turbo_file.py).
The tests include a full wrap within a selected bank. UNPINNED are power-up
data in new SRAM, a simultaneous reset and clock, and data changing at the
clock edge. Neither hot switching nor contact bounce is modelled.

## Bandai Hyper Shot

```sh
ratnes run game.nes --frames 120 --device bandai-shot:128/100+TRIGGER,30=64/90+TRIGGER+B,60=away
```

Space Shadow reads the embedded controller on $4016 D1. Its first bit
is always zero. B throws a grenade. The trigger stays high on $4017 D4
until released. The light sensor on $4017 D3 uses the Zapper's response
curve, UNPINNED for this gun. OUT1 and OUT2 control the motor and
speaker. Their mechanical and audio effects are absent.

## Mice and trackball

```sh
ratnes run game.nes --frames 90 --device snes-mouse2:-5/10+L,7=3/0+L,12=none
ratnes run game.nes --frames 90 --device hori-track@R/LO/2:3/-2+A+START
```

Each event gives signed horizontal and vertical displacements from −127 to
127. Positive values mean right and down. Movement happens once and
accumulates until the game strobes the device. Append `+L` and `+R` for
the mouse buttons. Buttons stay held until the next event, which replaces
the whole set. Use `none` to release them without adding motion.

| Device | Socket | Report |
| --- | --- | --- |
| [`snes-mouse1`, `snes-mouse2`](https://www.nesdev.org/wiki/Super_NES_Mouse) | 1 or 2 | Four bytes. Initial sensitivity is low. Add `@0`, `@1` or `@2` to select low, medium or high. High-strobe reads change sensitivity. Motion uses low-sensitivity counts. |
| `fc-mouse1`, `fc-mouse2` | Expansion | Same mouse, on D1 of $4016 or $4017. A mouse on D0 of the same register sees the same sensitivity changes. |
| [`subor-mouse1`, `subor-mouse2`](https://www.nesdev.org/wiki/Subor_Mouse) | 1 or 2 | One strobe. The first byte doubles as pad buttons. Add `@1` for the variant that always sends extended motion, even at rest. |
| [`yuxing-mouse1`, `yuxing-mouse2`](https://www.nesdev.org/wiki/Yuxing_Mouse) | 1 or 2 | Clock each bit by writing 0 then 1. The inverted nine-bit words carry the header, then Y, then X. Add `@1` for a left button that is active low before inversion. |
| [`macro-mouse`, `mega-mouse`](https://www.nesdev.org/wiki/Macro_Winners_Mouse) | 2 | Macro Winners and Mega Book return one byte for small motion. Larger moves take three strobes, with different positions for the byte number. |
| [`hori-track`](https://www.nesdev.org/wiki/Hori_Track) | Expansion | Pad buttons, inverted signed nibbles and switches on D1 of $4016. The default `@L/HI/1` sets rotation (`L` or `R`), speed (`HI` or `LO`) and ID (`1` or `2`). Use standard pad button names and supply counts after the speed switch. |

The [serial tests](../tests/test_mice.py) cover the [device](../crates/nes/src/mice.rt)
through the CPU. The [specification](../crates/nes/specs/Mice.antt) also
checks example reports and that a new button press cannot change a pending
continuation byte. UNPINNED are clipping on overflow between polls, the
initial state of each controller, reads before a complete strobe and
the unused bits of clone reports. The Hori ID byte has zeroes in the
unknown low nibble. Positive single steps on Macro Winners and Mega Book
use code 1. The SNES model covers the original controller with the usual
sensitivity tables. Rare off-table counts, power-up glitches and the
optical Hyperkin clone's timing are outside this model.

For Yuxing the [diagram](https://www.nesdev.org/wiki/Yuxing_Mouse#Response)
shows the opposite left-button polarity from
[NintendulatorNRS](https://github.com/gmestanley/NintendulatorNRS-DBG/blob/adc6a7436d851f7d11e7254d9cc4cce865759319/src-main/src/c_s_mouse_yuxing.cpp).
The default follows Nintendulator. Reading with OUT2 high reports held
buttons or motion accumulated since the last sample. One more rising edge
after the third stop bit empties the queue. These choices are UNPINNED
on a physical mouse.

## Keyboards

```sh
ratnes run game.fds --fds-bios disksys.rom --frames 120 --device doremikko:20+24+27,40=none
ratnes run game.nes --frames 120 --device subor:SHIFT+A,20=none --device subor-mouse2:2/-3+L
```

Both keyboards occupy the expansion socket. The standard script rules
apply to chords. The host supplies closed switches, and the program
selects each row and column. Use `--keyboard` for Family BASIC.

- [Doremikko](https://www.nesdev.org/wiki/Doremikko_Keyboard) takes key
  numbers 1 through 36, from the lowest F to the highest E. Middle C
  is 20. The two successive reads of $4017 give the two columns,
  with a set bit for each pressed key. OUT1 selects row 0. The default
  `@rise` advances on the rising edge of OUT0, as in
  [MAME](https://github.com/mamedev/mame/blob/master/src/devices/bus/nes_ctrl/dorepiano.cpp).
  Use `doremikko@fall` to try the other edge. UNPINNED are the edge,
  column reset on row change, blank row 7, unused switches and wrap to row 0.
- The [Subor keyboard](https://www.nesdev.org/wiki/NES_2.0#Default_Expansion_Device)
  reads pressed keys low. OUT2 enables it, OUT0 resets the row and the
  falling edge of OUT1 advances to the next of 13 rows. `subor@extended`
  (default) pulls D1 low on the second column of row 9 as in
  [Mesen](https://github.com/SourMesen/Mesen2/blob/2.1.1/Core/NES/Input/SuborKeyboard.h).
  `subor@plain` omits that signal. The [layout](../src/keys.rt) uses
  uppercase letters, digits, `F1` through `F12` and the names below.
  UNPINNED are this identification signal, duplicate contacts for
  `SPACE`, `KP4`, `KP6` and `KP8`, levels with OUT2 low, and differences
  in keypad wiring among clones.

```
ESC TAB CAPS SHIFT CTRL ALT SPACE BACK ENTER PAUSE
INS DEL HOME END PGUP PGDN LEFT RIGHT UP DOWN
MINUS EQUAL GRAVE LBRACKET RBRACKET BACKSLASH SEMI QUOTE COMMA DOT SLASH
NUMLOCK KP0 KP1 KP2 KP3 KP4 KP5 KP6 KP7 KP8 KP9
KPDIV KPMUL KPMINUS KPPLUS KPDOT KPENTER
```

[CPU tests](../tests/test_keys.py) scan every piano key and both halves of
the Subor matrix. The [counter and contacts](../crates/nes/src/keys.rt)
follow the [digital specification](../crates/nes/specs/Keys.antt).
The host does not model key bounce, analogue settling or audio synthesis.

## Barcode readers

```sh
ratnes run datach.nes --frames 240 --device datach:60=96385074,180=4006381333931
ratnes run world.nes --frames 240 --device barcode-battler:60=1234,180=ERROR
```

Each entry starts a new swipe or transmission at the beginning of the
named frame. It replaces any unfinished scan. Both readers advance every
CPU cycle, even during DMA, and return to zero at the end.

The [Datach](https://www.nesdev.org/wiki/INES_Mapper_157) reader is
part of a mapper 157 cartridge. It leaves the expansion socket free.
Enter 8 or 13 digits including the check digit, or 7 or 12 digits to have
the reader calculate it. Keep leading zeros. The emulator draws the
[EAN symbol](https://ref.gs1.org/standards/genspecs/24.0.0/#page=259)
as light and dark stripes. Light raises D3 at $6000–$7FFF. The EEPROMs
continue to drive D4 independently.

Use `datach@1000/128` to specify the CPU cycles per narrow stripe and the
number of light stripes on **each** side. These defaults follow the
[RustyNES model](https://github.com/doublegate/RustyNES/blob/main/crates/rustynes-mappers/src/datach_barcode.rs).
For arbitrary sensor levels, `datach@64/0:bits-11010` supplies five
intervals of 64 cycles with no added margins or checksum. UNPINNED on
hardware are polarity, swipe speed, margins, and the delay to the first edge.

The [Barcode Battler II](https://www.nesdev.org/wiki/Barcode_Battler)
uses the expansion socket. It sends 20 ASCII characters as inverted
1200-baud serial on $4017 D2. Up to 8 digits are padded to 8 with zeros,
then to 13 with spaces. Longer codes are padded to 13 with zeros. No
checksum is added. `ERROR` gives the error message with trailing spaces.
The ID defaults to `EPOCH` and CRLF. `barcode-battler@sunsoft` supplies
the alternate ID the game accepts. The uninterrupted stream and oscillator
tolerance are UNPINNED on hardware.

The [stream clock and serial framing](../crates/nes/src/barcode.rt)
have a [specification](../crates/nes/specs/Barcode.antt). The host
prepares the cards and text. [CPU probes](../tests/test_barcode.py)
sample complete packets on both sides of bit boundaries, every EAN-13
parity row, and light during acknowledgements by each EEPROM.

## IGS Battle Box

```sh
ratnes run game.nes --console famicom --battle-box teams.sav --frames 600
```

The [Battle Box](https://www.nesdev.org/wiki/Battle_Box) occupies the
expansion port. The file holds 512 bytes. Each chip occupies 256 bytes
in increasing word address order, low byte first. The first half is
chip A. The bytes are the bits at the EEPROM, before the console
inverts the output. The games handle formatting, checksums and the
[reordering used in directory entries](https://gist.github.com/TakuikaNinja/9dfb280275690c33801a80376b8456f8).
Use a separate path. A missing file starts erased. A file of any
other length is rejected. Save states, keys and recordings do not
include this device and cannot be requested in the same run.

The [schematic](https://forums.nesdev.org/viewtopic.php?t=22685)
connects OUT0 to both clocks. Read $4017 D4 for the current DI bit.
When the read pulse ends DI inverts. With OUT0 high the same edge
swaps the selected chip, ending its instruction. To send a bit with
OUT0 low, read until D4 differs from that bit, then raise OUT0.
The [TC89102 data sheet](https://www.kontest.ru/datasheet/toshiba/tc89101p.pdf)
shows the address before the command, each field low bit first.
The falling edge of clock 16 puts the first read bit on DO, inverted
at $4017 D3. Each chip has its own E/W enable and busy interval.
The busy monitor follows that interval even with the clock stopped.

Three settings cover UNPINNED values.

- `--battle-start 0..3` sets the two initial flip-flop outputs.
  Bit 0 selects B when set. Bit 1 sets DI. Both default to zero.
- `--battle-blank 0|1` sets the contents of an erased bit and the
  initial fill of a new file. The default is one.
- `--battle-time PROGRAM[/ERASE]` sets the respective busy times in
  CPU cycles. One number sets both. Each defaults to the specified
  20 ms upper bound, rounded up for the region.

[6502 tests](../tests/test_battle_box.py) cover both chips, deselection
partway through a write, protection, polling, read order and reload.
The [model](../crates/nes/src/battle.rt) and [specification](../crates/nes/specs/Battle.antt)
assume stable power, a released DO reading zero at the CPU, and no
additional commands after the end of a packet until deselection.
Finishing a run during a write saves the completed operation. Power
loss, warm-up, pin delays, wear and invalid instructions have no
physical measurements here.

## Miracle Piano

The [Miracle cable](https://www.nesdev.org/wiki/Miracle_Piano) occupies
controller port one. Plug a normal pad into port two. This example queues
a middle C at velocity 100 and releases it at frame 60.

```sh
ratnes run piano.nes --frames 120 --device miracle:903C64,60=903C00 --miracle-out game.bin
```

Each change appends raw MIDI bytes in hexadecimal to the piano's queue.
`--miracle-out` optionally writes the bytes the game sent back, in order,
including System Exclusive messages. These files have no timestamps or MIDI
file header. The queue also answers the [firmware query](https://problemkaputt.de/everynes.htm#controllerspianomiraclepianomidicommands).
A [real-time MIDI byte](https://midi.org/about-midi-part-3midi-messages)
does not interrupt a query. Audio synthesis in the external keyboard is
outside the cable model.

The default is `miracle@1/0/40/0`. The numbers select major and minor
firmware version, minimum high time for a send in CPU cycles, and D0
after the last bit. The last two may be omitted, or just the last.
A short pulse on OUT0 asks for an availability bit followed by eight
inverted bits, MSB first. A long pulse starts a transfer to the keyboard.
The first bit may leave OUT0 high. Reads of the other controller never
clock the cable.

[CPU tests](../tests/test_miracle.py) cover every byte in both directions,
12-cycle polls, 66- and 79-cycle sends, an interrupted query, and a second
controller. **UNPINNED** are the cutoff between short and long pulses,
the trailing level, the firmware version, reply latency, the effect of
aborting a poll (the queue here retains the byte), and the real buffer size.
The queue has no fixed size. See the [cable specification](../crates/nes/specs/Miracle.antt).

## Family BASIC Data Recorder

```sh
ratnes run game.nes --console famicom --frames 900 --tape-in level.wav --tape-start 120
ratnes run game.nes --frames 900 --keyboard 80=RETURN,86=none --tape-out level.fbt
```

Choose playback or recording. The [keyboard](https://www.nesdev.org/wiki/Family_BASIC_Keyboard)
is connected even with no keys pressed. Use `--tape-jack` for a
[passive adapter](https://www.nesdev.org/tapedrv.PNG) without the keyboard.
The motor runs from frame zero or `--tape-start FRAME` until the first cycle
of `--tape-stop FRAME` or the end of the run. The first sample is at startup.
Use a dedicated path. As with other expansion devices, movie recording,
state files, keys and the Blargg runner cannot capture this transport.

[Enri's circuit](http://cmpslv3.stars.ne.jp/Famic/Fcbio.png) connects WRITE to
OUT0 alone. A low OUT2 silences playback at $4016 D1 on the keyboard.
It leaves the motor and WRITE alone. The [digital model](../crates/nes/src/tape.rt)
preserves the emitted bit stream as [NESdev describes](https://www.nesdev.org/wiki/Family_BASIC_Data_Recorder).
`--tape-invert` complements the recorded or played samples. Idle stays low.

| [Format](https://hvc7.dev/notes/famicom-emulator-tape-formats.html) | Samples |
| --- | --- |
| Mesen `.fbt` | Low bit first within each byte. The final byte is padded with zeros. |
| Nintaco `.tape` | Bit count and capacity in the header, then big-endian words filled from bit zero. |
| Nestopia `.tp`, VirtuaNES `.vtp` | Unsigned 32 kHz. Write $70 or $90. Hold the previous bit between $74 and $8C, excluding the endpoints. |
| PCM `.wav` | Read mono or stereo 8, 16, 24 or 32 bit integer samples up to 384 kHz. A positive channel sum is high. Write 48 kHz mono 16 bit. |

The two packed formats default to one bit per 88 CPU cycles.
`--tape-period CYCLES` overrides that interval. Other formats use the
console's exact clock ratio. The [tests](../tests/test_tape.py) read both
sides of sample boundaries, toggle all three OUT lines and round-trip
recordings. The [pin specification](../crates/nes/specs/Tape.antt) and
[clock arithmetic](../crates/nes/specs/Barcode.antt) cover digital sampling.
The host's codecs and transport controls are outside the proof. Analog
filters, comparator offsets, motor speed variation and the phase of a real
recorder are UNPINNED.

## Famicom 3D System

To save both views from a game in its active shutter mode, use

```sh
ratnes run game.nes --movie race.rnm --frames 120 --glasses pair --png race.png
```

The [HVC-032](https://www.nesdev.org/wiki/Famicom_3D_System) opens
the left lens when OUT1 is low and the right lens when OUT1 is high.
The box passes through the expansion port. As on the Famicom, switch
the game to 3D mode with its own controls. The passive red and cyan
modes in some international versions send a different signal.

* `pair` puts the left 256×240 image beside the right one in a 512×240 PNG.
* `left` and `right` select a single view.
* `red-cyan` combines red from the left eye with green and blue from the right.

Each pixel retains its last exposure for that eye, initially black. This
keeps the previous eye's picture when the game repeats a field and handles
changes in the middle of a scanline. `--ntsc` decodes each field before
it reaches the lenses. `--png-every` saves snapshots of both exposures.
Hashes and the machine's pixels are unchanged. The exposure history is
part of the host display and is absent from machine state files.

[Tests](../tests/test_glasses.py) check both eyes, the three colour
channels, changes on GET, a partial field and an expansion controller
behind the box. The formal results cover the pin level including a write
overwritten before GET. The display assumes instant switching after GET.
Actual liquid crystal delay, tint, crosstalk, persistence, and the waveform
generated by the IX0043AE remain unmeasured.

## What is checked

The [device code](../crates/nes/src/devices.rt) has a [digital specification](../crates/nes/specs/Devices.antt).
It takes switch masks, the previous and next OUT levels, and the actual
controller reads. OUT0 through OUT2 follow the last write to $4016 on GET.
Consecutive writes beginning on PUT can hide the first value. Serial devices
shift when the selected /OE pulse ends. On a console with M2 gating, each
read ends a pulse. [The tests](../tests/test_devices.py) run synthetic games
against the ports, including held strobes, independent sockets, identification
bits and switching frames. [Keyboard tests](../tests/test_keyboard.py) also
compare the block runner with single cycles. The parser and the host's choice
of input samples are outside the proof.

The Jissen Mahjong controller reads both letter rows together for row zero
and shifts in ones after the eighth bit. When keys in different rows share
a column, closed switches can connect further columns. The model follows
such paths through all three rows. It assumes ideal contacts.

## Hardware limits

The tests exercise the documented digital protocols. Physical measurements
are still needed for power-up contents before the first strobe, matrix settling
and ghosting with real contact resistance, Boxing polarity, Party Tap timing
and reads after the detection byte, and the Top Rider latch pin and bits past
the eighth read. Top Rider uses OUT0 and the test follows the game's full
3, 1, 0 sequence. The Virtual Boy controller assumes ones after its 16-bit
report. The host supplies switch states directly. It does not simulate
mechanical movement, switch bounce, the motorbike or a network service.
