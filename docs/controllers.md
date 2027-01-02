# Controllers and expansion devices

`ratnes run` accepts a script of switch closures for each device. A game controls
when the reports load and when each bit shifts. For example, hold both outer
switches on the top row of a mat, release them on frame 30, then press the
next two on frame 50.

```sh
ratnes run game.nes --frames 90 --device power-pad2:1+4,30=none,50=5+6
```

Use `--device NAME` for a connected device with all switches up. Add a colon
and a list of changes to play it. A change takes effect at the start of the
given frame and replaces the whole set of held switches. Frames start at zero
and strictly increase. Only the initial change can omit `0=`. Names are case
sensitive. Quote arguments containing shell metacharacters such as `*`.

| Device name | Socket | Button names |
| --- | --- | --- |
| [`power-pad1`, `power-pad2`](https://www.nesdev.org/wiki/Power_Pad) | Controller 1 or 2 | `1` through `12` in side B order. The two faces use the same switches. |
| [`family-trainer`, `tap-tap`](https://www.nesdev.org/wiki/Power_Pad#Family_Trainer_Mat) | Expansion | `1` through `12` in side B order, from top left to bottom right. |
| [`hyper-shot`](https://www.nesdev.org/wiki/Konami_Hyper_Shot) | Expansion | `RUN1 JUMP1 RUN2 JUMP2` on the Konami controller. |
| [`boxing`](https://www.nesdev.org/wiki/Exciting_Boxing_Punching_Bag) | Expansion | `LHOOK RHOOK LJAB RJAB LEFT RIGHT BODY STRAIGHT` |
| [`mahjong`](https://www.nesdev.org/wiki/Jissen_Mahjong_controller) | Expansion | `A` through `N`, `RON RIICHI CHII PON KAN START SELECT` |
| [`party-tap`](https://www.nesdev.org/wiki/Partytap) | Expansion | `1` through `6` |
| [`top-rider`](https://www.nesdev.org/wiki/Top_Rider_Bike) | Expansion | `TILT-L TILT-R LEFT RIGHT BRAKE HIGH WHEELIE START SELECT`, plus at most one of `SLOW FAST TURBO`. |
| [`network`](https://www.nesdev.org/wiki/Famicom_Network_Controller) | Expansion | `A B SELECT START UP DOWN LEFT RIGHT`, digits `0` through `9` and `* # . C END`. This is the HVC-051 keypad only. |
| [`snes1`, `snes2`](https://www.nesdev.org/wiki/SNES_controller) | Controller 1 or 2 | `B Y SELECT START UP DOWN LEFT RIGHT A X L R` |
| [`vb1`, `vb2`](https://www.nesdev.org/wiki/Virtual_Boy_controller) | Controller 1 or 2 | `A B L R SELECT START UP DOWN LEFT RIGHT R-UP R-DOWN R-LEFT R-RIGHT`. `LOW` sets the battery flag. |
| [`port-test`](https://www.nesdev.org/wiki/Port_test_controller) | Both controller ports | No switches. D3 and D4 tap the alternating test patterns two bits apart. |

Repeat `--device` for different sockets. For example, `--device snes1:L --device
snes2:R` connects two pads. On `--console famicom` the built-in pads stay
attached, and only the expansion socket is available. A connected expansion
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
