# Replaying TASVideos 6012M (Super Mario Bros. arbitrary code execution)

This note documents the format, behaviour, and `ratnes` replay of
[TASVideos publication 6012M](https://tasvideos.org/6012M) (*Super Mario Bros.* "arbitrary code
execution" by OnehundredthCoin, [submission 8991S](https://tasvideos.org/8991S), console-verified,
published time 4:52.651), and what it means for the optimality theorem in
[docs/optimality.md](optimality.md). Tracked in issues #21 and #25.

**Another emulator is not hardware.** Agreement or disagreement with BizHawk or Mesen 2.1.1 pins
no hardware fact on its own; hardware behaviour is cited to the NESdev wiki and to tests in
`tests/`.

---

## 1. Crucial finding: what 6012M actually uses (no mid-frame Reset in SMB1)

Before reading the movie, [docs/optimality.md](optimality.md) assumed that 6012M *"resets the
console in the middle of frames to corrupt memory"*. Inspecting all 5,788,209 input records of
`6012_onehundredthcoin-smb-ace.bk2` and its companion SMB3 setup verification
movie shows something different:

- **`6012_onehundredthcoin-smb-ace.bk2` contains zero `Power` presses, zero `Reset` presses, and
  zero non-zero `Reset Cycle` values.**
- Instead, the console-verified run is a **two-cartridge hot-swap**:
  1. On hardware (verified separately in the companion SMB3 setup movie, 47 vertical blanks / 3,320
     SubNESHawk records on *Super Mario Bros. 3 (U) (PRG1) [!]*, SHA-1
     `6BD518E85EB46A4252AF07910F61036E84B020D1`, also with zero soft resets), SMB3 subframe
     controller ACE writes a small 6502 loader and SMB1 warm-boot markers into the NES's 2 KiB
     internal RAM.
  2. The player hot-swaps the cartridge to *Super Mario Bros. (W) [!]* (iNES 1.0 SHA-1
     `EA343F4E445A9050D4B4FBAC2C77D0693B1D0922`, ROM body SHA-1
     `FACEE9C577A5262DBE33AC4930BB0B58C8C037F7`) and resets the console. RAM survives reset.
  3. Because BizHawk does not emulate cartridge hot-swapping natively, the published `6012M` `.bk2`
     is recorded with **`StartsFromSavestate True`** and embeds a `Core.bin` savestate (497 bytes
     zstd-compressed, 6,805 bytes uncompressed). That savestate is a fresh reset state of SMB1
     (`Frame = 0`, `TotalExecutedCycles = 0`, `PC = $0000`, CPU queued on `VOP_RESET`, CIRAM all
     zeros) whose only non-zero memory is the 2 KiB internal RAM left behind by the SMB3 setup
     (417 non-zero bytes).

The 417 non-zero bytes in `Core.bin`'s 2 KiB RAM carry three payloads that SMB1 reads:

| RAM range | Contents | Purpose in SMB1 |
|---|---|---|
| Warm-boot signature & score bytes | signature `$A5` with 6 valid score digits (`$00`) | SMB1 warm-boot signature; makes the reset routine skip clearing the top 41 bytes of internal RAM |
| Continue-world byte | `$16` | World-select / continue world (`World 'N'`, 0-indexed world 22) unlocked on the title screen |
| 62-byte stack-page loader | controller-read helper and setup loop | Initial ACE bootloader executed once SMB1 jumps into RAM |

This loader sits in the upper stack page, which the reset routine preserves during a warm boot.

---

## 2. The BizHawk 2.9.1 SubNESHawk `.bk2` format

Source citations below are to [TASEmulators/BizHawk](https://github.com/TASEmulators/BizHawk) tag
`2.9.1` (the `emuVersion Version 2.9.1` recorded in `Header.txt`).

### Archive contents (`6012_onehundredthcoin-smb-ace.bk2`)

- `Header.txt`: `Core SubNESHawk`, `Platform NES`, `BoardName NROM`, `StartsFromSavestate True`,
  `CycleCount 523778658`, `rerecordCount 2021`, `vblankCount 17588`,
  `SHA1 EA343F4E445A9050D4B4FBAC2C77D0693B1D0922`.
- `SyncSettings.json`:
  - `RegionOverride: 0` (Default/NTSC), `AllowMoreThanEightSprites: false`,
    `ClipLeftAndRight: false`, `DispBackground: true`, `DispSprites: true`.
  - `InitialWRamStatePattern: null` — when not starting from a savestate, `NES.Core.cs:230-252`
    falls back to 4-byte stripes (`(i & 4) == 0 ? 0x00 : 0xFF`, matching `ratnes`'s
    `RamInit::Stripes`). Because `StartsFromSavestate` is `True`, `Core.bin` overwrites the entire
    2 KiB RAM at cycle 0.
- `Core.bin`: zstd-compressed `Serializer` binary stream (`NES.IStatable.cs:11-57`,
  `SubNESHawk.IStatable.cs:13-22`). The 2 KiB internal RAM array (`"ram"`) sits directly inside
  this stream.
- `Input Log.txt`: 5,788,209 input lines with `LogKey`:
  ```text
  #Reset Cycle|Power|Reset|#P1 Up|P1 Down|P1 Left|P1 Right|P1 Start|P1 Select|P1 B|P1 A|
  ```
  (The SMB3 verification movie also includes `#P2 Up|...|P2 A|`.)
  - Button order in the text line is `U D L R S s B A` (8 characters; `.` = released, letter =
    pressed).
  - Serial shift order on the NES (`NESControllers.cs:221-224, 241-251, 272-292`,
    [Standard controller](https://www.nesdev.org/wiki/Standard_controller)) is bit 0..7 =
    `A, B, Select, Start, Up, Down, Left, Right` — identical to `ratnes`'s `Input.pads` bitmask.

### What one SubNESHawk record means

1. **Stepping granularity:** Each movie line is one `SubNESHawk.FrameAdvance` call
   (`SubNESHawk.IEmulator.cs:11-57`), which loops `DoFrame` (`SubNESHawk.IEmulator.cs:76-92`),
   calling `NES.do_single_step` (`NES.Core.cs:403-430`) once per **PPU dot** (NTSC CPU steps every
   3 PPU dots: `cpu_sequence_NTSC = {3, 3, 3, 3, 3}`, `NES.Core.cs:438`, `PPU.cs:407-415`).
2. **When a record ends:** Inside `DoFrame`, the loop terminates as soon as either flag becomes
   true (`SubNESHawk.IEmulator.cs:88-89`):
   - `pass_new_input` (`controller_was_latched`): set when the CPU writes bit 0 of `$4016` from
     `1` to `0` (`NES.Core.cs:848-854`).
   - `pass_a_frame` (`frame_is_done`): set when the PPU reaches the start of vertical blank
     (`PPU.run.cs:1032` in `TickPPU_preVBL`, `PPU.run.cs:1065` in `NewDeadPPU`). When
     `pass_a_frame` ends a record, `SubNESHawk` resets `current_cycle = 0`
     (`SubNESHawk.IEmulator.cs:41-46`) and increments the vblank/frame counter.
   - Note: if both `pass_new_input` and `pass_a_frame` become true on the exact same PPU dot, one
     record ends both events simultaneously.
3. **What `Reset Cycle` counts:** An integer in `0..500000` (`NES.Core.cs:120`), floored by
   `SubNESHawk.IEmulator.cs:33-34`, counting **PPU dots** (`current_cycle++` per `do_single_step`,
   `SubNESHawk.IEmulator.cs:86`) measured from `current_cycle = 0` — which is zeroed at power-on
   (`SubNESHawk.cs:19`), on every `SoftReset()` (`SubNESHawk.cs:68`), and at the start of every
   vertical blank (`SubNESHawk.IEmulator.cs:44`). When `Reset` is pressed on a record,
   `SoftReset()` fires immediately before `do_single_step` when `current_cycle == reset_cycle_int`
   (`SubNESHawk.IEmulator.cs:79-84`).
4. **Power-on PPU/CPU alignment in BizHawk:** `PPU.cs:353-362` initializes `ppudead = 1`,
   `idleSynch = true`, and `start_up_offset = 4`. `NewDeadPPU` (`PPU.run.cs:1042-1067`) executes
   `241 * 341 - 4 = 82,177` PPU dots before setting `frame_is_done` for VBlank 1, whereas `ratnes`
   starts the PPU at `(0, 0)` (`241 * 341 + 1 = 82,182` dots to VBlank 1, placing the PPU at
   `(0, 21)` at `CYC:7` to match `nestest.log`) — a **5-dot startup offset** between the two
   emulators.

---

## 3. Step-by-step account of what 6012M does to the machine

1. **Title screen & World `'N'` entry (frames 0–193, records 0–379):**
   SMB1 boots from `Core.bin`'s RAM, sees the warm-boot signature and valid score digits, and keeps
   the continue-world byte set to world 22. On **frame 32** (record 58), `Start + A` is held on controller 1. SMB1 enters
   game mode in World `'N'` (world index 22, level index 0) on frame 33. Normal
   gameplay uses 2 records per frame (one strobe during NMI's joypad read, one VBlank record).
2. **World N-1 & N-2 glitch setup (frames 193–4389, records 379–8770):**
   In World N-1, Mario collects a Fire Flower and performs a flagpole glitch into World N-2
   (frame 2315, level index 1), an underground castle-style area containing Bowser. On frame 4389,
   Mario kills Bowser with fireballs in a state that spawns a corrupted enemy ID (`$C9`, a
   fireball/Bowser-death interaction that increments the game's mode-task byte to `$04`,
   beyond the valid jump table range).
3. **Control-flow hijack into RAM (frame 4390, records 8771–8925):**
   Jumping through the out-of-bounds task entry sends the CPU to an unmapped open-bus address
   in `$4020–$5FFF`. The data bus holds the high byte `$53` (open bus,
   [Open bus behavior](https://www.nesdev.org/wiki/Open_bus_behavior)), which the 6502 executes as
   the unofficial instruction `SRE ($53),Y` (`$53`, shift right and EOR memory). The open-bus
   slide reaches `$40` (`RTI`), popping a crafted address from the stack into the mirrored
   stack page (a mirror of `$0100–$01FF`), where the SMB3 payload placed its setup loop. Frame 4390
   immediately begins subframe controller reads (155 records in one frame).
4. **Stage 2 loader (frames 4390–4399, records 8926–10,133):**
   The setup loop in stack RAM calls its controller-read helper in a tight loop — strobing `$4016` roughly
   every 170 CPU cycles (~150–175 times per frame) — to stream the stage-2 setup and then the entire
   video playback loop and lookup tables into 1,251 contiguous bytes of internal RAM (overwriting SMB1's
   level/mode state bytes with code and table data). At frame 4399 (record 10,133), the
   CPU enters the video loop inside internal RAM with NMI disabled.
5. **The *Bad Apple!!* payload (frames 4400–17,424, records 10,134–5,783,575):**
   For 13,025 consecutive frames (~3.5 minutes), the video loop streams arbitrary video tiles and
   25.2 kHz 7-bit PCM audio (`$4011` DMC DAC) directly from controller 1 using ~444 subframe
   strobes per frame (~5.78 million strobes total), double-buffering the two nametables. Because
   NMI is disabled, each frame synchronizes to VBlank by polling `$2002` and inserts
   author-precomputed 1-cycle branch timing nudges so the `$2002` read
   never lands on scanline 241, dot 0 (which would suppress the VBlank flag).
6. **Restoration & SMB1 ending (frames 17,425–17,608, records 5,783,576–5,788,209):**
   After the video finishes, the video loop jumps back to the stack-page setup loop to stream a post-video
   routine (frames 17,425–17,433). It displays a spoofed `WORLD 8-4` black transition screen
   (frames 17,434–17,573), writes the World 8-4 castle nametable, palette, OAM, and full SMB1
   RAM state (world 7, level 1, gameplay mode, active task, score `9999990`, time
   `399`) into memory, re-enables NMI, and jumps to SMB1's ROM idle loop at frame
   17,588 — the final record of the movie (5,788,209/5,788,209, `CycleCount = 523,778,658`, exact
   NTSC time `0:04:52.650`). With zero input after the movie ends, Mario falls onto the World 8-4
   axe, entering the end condition of [docs/optimality.md](optimality.md) at **frame 17,608** and displaying
   `THANK YOU MARIO!` beside Princess Toadstool.

---

## 4. Pipe additions and converter (`tools/compare/subframe/`)

To drive subframe movies without adding movie logic to `crates/`, three minimal commands were
added to `src/pipe.rt` (documented in [docs/pipe-protocol.md](pipe-protocol.md)):

- `step_cycles <count> <pad0> <pad1> [reset]` — steps `<count>` CPU cycles via `Nes::cycle` with
  optional mid-frame reset assertion, returning `(count, frames, cycles, scanline, dot)`.
- `step_subframe <hex_pairs>` — steps 1..1000 contiguous `<pad0><pad1>` records via `Nes::cycle`
  until each record hits either a `ports.out_strobe` falling edge or a vertical blank (`frames`
  advancing), stopping at the first VBlank or end of batch, returning `(consumed, vblank,
  stepped_cycles, frames, cycles, scanline, dot, PC)`.
- `ppu` — reports `(scanline, dot, frames, cycles, PC)` without stepping.

Outside the emulator, `tools/compare/subframe/` contains:

- `bk2.py`: parses BizHawk `.bk2`/`.bk2.zip` files, decompresses `Core.bin` via Python's
  `zstandard` (or `zstd` CLI) to extract the 2 KiB RAM, converts movies into a compact binary
  `RNSF` format (`bk2.py convert`), formats pipe commands, and patches `ratnes` `RNST`
  savestates with `Core.bin`'s RAM (plus optional diagnostic PPU dot / APU parity offsets).
- `replay.py`: drives `ratnes pipe` from `.rnsf`/`.bk2` with a hard frame budget (default
  `vblankCount + 1200` / `18,500`), an automatic desync detector (stops after `N` consecutive
  1-record zero-strobe frames once subframe mode has started), 600-frame progress lines, memory
  watches, end-condition tracking, post-movie frame stepping, and raw pixel/RAM dumps.
- `render.py`: pure-Python PNG writer for `ratnes` raw 9-bit video frames and palette tables.

### Libretro cores check

None of the libretro cores in [docs/compare-libretro.md](compare-libretro.md) (`mesen`,
`nestopia`, `fceumm`, `quicknes`) can replay SubNESHawk movies or mid-frame resets: libretro's
`retro_run()` advances one whole frame per call, `retro_reset()` can only be invoked between
`retro_run()` calls, and the input callback provides one state per frame rather than per
`$4016` strobe.

---

## 5. What `ratnes` did with 6012M

### A. Unmodified default power-on (`alignment=0`, `init_ppu_dot=0`, `Core.bin` RAM loaded at cycle 0)

With `Core.bin`'s 2 KiB RAM patched into a fresh `ratnes` savestate at cycle 0 and no other
changes, `ratnes` stays in exact lockstep with the movie through the entire SMB1 gameplay
segment, the open-bus hijack into RAM, the entire Stage 2 loader, and the first frame of *Bad
Apple!!*:

| Frame | Record | CPU cycles | PC region | Mode state (world/level/mode/task) | Event |
|---:|---:|---:|---|---|---|
| 32 | 58 | 954,016 | ROM idle loop | `00 00 00 00` | First `Start` press (`Start + A`) on title screen |
| 33 | 60 | 983,796 | ROM idle loop | `16 00 01 00` | Enters World `'N'` (world index 22) |
| 193 | 379 | 5,748,686 | ROM idle loop | `16 00 01 03` | World N-1 gameplay begins |
| 2,315 | 4,623 | 68,940,393 | ROM idle loop | `16 01 01 03` | World N-2 after flagpole glitch |
| 4,389 | 8,770 | 130,704,242 | ROM idle loop | `16 01 01 04` | Bowser fireball kill -> corrupted object -> task byte = `$04` |
| 4,390 | 8,925 | 130,734,022 | stack RAM | `16 01 01 04` | **PC leaves ROM -> open bus -> `SRE` -> `RTI` -> mirrored stack RAM** (155 subframe records) |
| 4,391–4,398 | 8,926–10,126 | 130,972,268 | stack RAM | overwritten | Stage-2 loader streams the video playback loop into internal RAM |
| 4,399 | 10,133 | 131,002,048 | internal RAM | overwritten | Enters the video playback loop |
| 4,400 | 10,142 | 131,031,828 | internal RAM | overwritten | First *Bad Apple!!* frame completes cleanly (9 records) |
| **4,401** | **10,143** | **131,061,607** | **internal RAM** | **overwritten** | **First divergence:** `$2002` VBlank poll hits the suppression race |

**Cause of the first divergence (frame 4401):**
The video loop polls `$2002` with NMI disabled. At `init_ppu_dot = 0`, `ratnes` reaches VBlank 1
after `82,182` dots (`PPU:(0,21)` at `CYC:7`), whereas BizHawk's `start_up_offset = 4` reaches
VBlank 1 after `82,177` dots — **5 dots earlier**. That 5-dot phase difference shifts the loop's
`$2002` read onto scanline 241, dot 0 on frame 4401, where reading `$2002` returns bit 7 = 0 and
suppresses the VBlank flag for the entire frame
([PPU registers — VBL race](https://www.nesdev.org/wiki/PPU_registers#VBL_flag_timing)).
The loop spins for an extra frame (1 record consumed, 0 strobes), desynchronizing the byte stream
on frame 4402 and crashing into the NMI vector `$FFFA` by frame 4404.

**Hardware verdict:** Nothing settles the power-on CPU/PPU dot offset between `ratnes` and
BizHawk. Neither [PPU power up state](https://www.nesdev.org/wiki/PPU_power_up_state) nor
[CPU power up state](https://www.nesdev.org/wiki/CPU_power_up_state) fixes where the PPU stands
when the CPU leaves reset; real consoles vary across power cycles and chips.
[docs/nondeterminism.md](nondeterminism.md) and [docs/compare-trace.md](compare-trace.md) already
identify this startup dot offset as an unparameterized `PowerOn` gap (`--alignment` only shifts
the sub-dot divider phase by 0..3 master clocks, i.e., `< 1` dot: `alignment=1` hits the same
frame-4401 race, while `alignment=2,3` shifts SMB1's boot `$2002` wait by a full frame so
frame 32 misses the title screen).

**Independent cross-check (Mesen 2.1.1 & real hardware):**
Running the same converted stream in local Mesen 2.1.1 (whose power-on `PPU:(0,25)` at `CYC:7` is
1 dot from BizHawk's VBlank 1) likewise syncs through frame 4405 and hits the exact same `$2002`
VBlank suppression race at **frame 4406** (inside the playback loop, `sl = -1, dot = 0`). In submission
`8991S`, the author reports that real-hardware console verification hit this exact PPU-phase
`$2002` race about 10 seconds into playback before adding phase-tuning adjustments.

### B. Matching BizHawk's power-on PPU dot offset (`init_ppu_dot = 5`, `init_apu_odd = false`)

Advancing the savestate's initial PPU dot by 5 at cycle 0 (`82,177` dots to VBlank 1, matching
BizHawk) **eliminates every single `$2002` VBlank race across all 13,025 frames of *Bad Apple!!***
(frames 4400–17,424; 5,783,442 subframe controller strobes; 518.9 million CPU cycles).

Two residual ~2-CPU-cycle VBlank/strobe boundary mismatches remain, both inside the
unsynchronized stack-page controller-read loops (where the loader does not poll `$2002`, so
VBlank falls arbitrarily inside a tight strobe loop):

1. **Frame 4396 (record 9729, inside stack-page loader):** VBlank 4396 falls ~2 CPU cycles after the
   `$4016` write, swapping 1 byte out of 1,177 loaded into internal RAM: the high byte
   of an instruction reading `$4016` inside one of the interlace routines becomes `$00` instead of `$40`.
   Frames 4400–4518 only use the other interlace mode and run cleanly; frame 4519 is the first
   frame using that mode, where the misdirected zero-page read corrupts memory and jumps to a
   `JAM` opcode in internal RAM, halting the CPU.
2. **Frame 17,427 (record 5,784,021, inside stack-page loader):** In BizHawk, the `$4016` write for record
   `5,784,021` (a byte inside the post-video sprite lookup table) lands on the exact VBlank dot
   (`sl = 240, dot = 340`), so `SubNESHawk` merges strobe + VBlank into one record; in `ratnes`,
   VBlank 17,427 arrives ~2 CPU cycles earlier, consuming `5,784,021` on VBlank
   before the `$4016` write and shifting the post-video jump target into zero page.

Both 2-cycle shifts arise from tiny cumulative CPU/PPU timing differences between `ratnes`'s
cycle-accurate GET/PUT `$4016` strobe timing (`ports.out_strobe` updates on GET->PUT,
[Standard controller](https://www.nesdev.org/wiki/Standard_controller)) and BizHawk's immediate
write-cycle `controller_was_latched` latch (`NES.Core.cs:848-854`), plus `NES.Core.cs`'s
3-dots-per-CPU-cycle stepping vs `ratnes`'s master-clock `read_at`/`write_at` offsets
(`crates/nes/src/clock.rt:17`, marked `UNPINNED`).

### C. Diagnostic continuation through the end of the movie

Applying those two targeted 1-byte / 1-record boundary diagnostics at frames 4399 (restoring the
swapped high byte to `$40`) and 17,427 (repeating record `5,784,021` once across the merged
VBlank/strobe dot), `ratnes` replays **all 5,788,209 / 5,788,209 records** to completion:

- **End of movie (frame 17,588):**
  - Records consumed: `5,788,209 / 5,788,209`.
  - CPU cycles: `523,778,658` (exact match to `Header.txt`'s `CycleCount 523778658`!).
  - Master clocks: `6,285,343,896` -> NTSC time **`0:04:52.650`** (matches TASVideos' published
    `4:52.651` within 1 ms).
  - CPU PC: back inside SMB1's ROM idle loop after the post-video routine jumped there.
  - Game mode bytes: World 8, area 8-4, gameplay mode, game engine active.
- **Axe touch / Victory mode (frame 17,608, 20 zero-input post-frames later):**
  - First frame at whose end **the end condition of [docs/optimality.md](optimality.md)** holds.
  - CPU cycles: `524,372,673`; master clocks: `6,292,472,076`; NTSC time **`0:04:52.982`**.
  - Picture at frame 17,608: World 8-4 castle bridge over lava with the axe already cleared,
    chain on the right ledge, HUD reading `MARIO 9999990`, coin `0x00`, `WORLD 8-4`, `TIME 399`.
- **Ending screen (frame 17,940, after 352 post-frames):**
  - Victory mode, victory-message task, World 8.
  - Picture at frame 17,940: World 8-4 castle room with `THANK YOU MARIO!` centered above Small
    Mario standing beside Princess Toadstool, HUD reading `MARIO 9999990`, `WORLD 8-4`, `TIME 399`.

---

## 6. Measurement on the project's clock & implications for `docs/optimality.md`

### Project clock (`docs/optimality.md`)

| Metric | Value | Notes |
|---|---:|---|
| First frame with `Start` held on either controller | **Frame 32** | Record 58 (`Start + A` on P1) |
| Last frame of movie input | **Frame 17,588** | Record 5,788,209 (`523,778,658` cycles, `0:04:52.650`) |
| First frame at whose end the end condition holds | **Frame 17,608** | 20 zero-input frames after movie end (`524,372,673` cycles, `0:04:52.982`) |
| **Elapsed frames on project clock (both ends included)** | **17,577 frames** | `17,608 - 32 + 1` (SMB1 phase only); **249 frames faster** than published warps run 1715M (`17,826` frames) |
| Including SMB3 setup + cart hot-swap (`8991S`) | **~17,656 frames** | +47 vblanks in the companion SMB3 setup movie + hot-swap (~71 frames faster than 1715M from power-on) |

### What this means for `docs/optimality.md`

1. **The Reset-button row in `docs/optimality.md` misattributes how 6012M works.**
   6012M does **not** press Reset in the middle of frames during SMB1. Even with Reset forbidden
   during SMB1, 6012M executes from cycle 0 without a single Reset press.
2. **What actually rules out 6012M in `docs/optimality.md` is `Power-on RAM = All $00` (and
   secondarily the frame-level controller model).**
   - Without the 417 non-zero RAM bytes planted by the SMB3 hot-swap (the warm-boot signature,
     continue-world byte, and the 62-byte stack-page loader), SMB1 never enters World `'N'`, never
     spawns the corrupted enemy object, and has no bootloader in the stack page.
   - Furthermore, the lifted machine **L** in `docs/optimality.md` models `$4016` strobes with
     arbitrary controller input on every strobe (so **L** already over-approximates subframe
     inputs!). Therefore, keeping `Power-on RAM = All $00` is essential for Theorem R1/R3 to
     exclude 6012M, and the Reset-button row in `docs/optimality.md` should be updated to reflect
     that 6012M uses a cross-cartridge hot-swap + pre-populated RAM rather than mid-frame Reset
     inside SMB1.
3. **Sensible end condition for ACE runs:**
   The end condition of [docs/optimality.md](optimality.md) is easy for arbitrary code to game:
   during *Bad Apple!!* (frames 4393–17,585), ACE overwrites the game's mode/world bytes with
   arbitrary table bytes, and a minimal ACE payload could write those two bytes directly on
   frame 4390 (over 13,000 frames earlier) without ever showing an ending screen. 6012M only
   triggers the end condition legitimately after restoring SMB1 and letting Mario touch
   the 8-4 axe (frame 17,608). For an ACE category, a sensible end condition requires either:
   - **Observable-output end condition:** reaching the genuine victory picture (e.g. `THANK YOU
     MARIO!` + Princess Toadstool nametable/sprite state, or returning execution to SMB1 ROM with
     NMI enabled and letting ROM code itself transition the game into victory mode on the 8-4
     axe), rather than an arbitrary RAM write while PC is in RAM; or
   - **Input-end / hardware-observed convention** (TASVideos' rule): the final input after which
     the game reaches the genuine ending screen with no further controller input (frame 17,588
     here, with victory reached at frame 17,608 and `THANK YOU MARIO!` shown by frame 17,940).
4. **Missing `PowerOn` parameter (`crates/nes` finding, not edited here):**
   Confirming [docs/compare-trace.md](compare-trace.md) and [docs/nondeterminism.md](nondeterminism.md),
   replaying 6012M exposes that `PowerOn` currently has no parameter for the initial PPU dot phase
   at CPU reset release (or initial APU GET/PUT parity). Adding `init_ppu_dot` and
   `init_apu_odd` to `PowerOn` in `crates/nes` would let `ratnes` reproduce BizHawk's and Mesen's
   power-on PPU phases without patching savestates.

---

## 7. Hardware behaviours this replay depends on: pinned vs. unpinned

| Hardware behaviour | NESdev wiki reference | Status in repository tests |
|---|---|---|
| Power-on CPU/PPU dot phase (`PPU:(0,21)` vs BizHawk `82,177` dots) | [PPU power up state](https://www.nesdev.org/wiki/PPU_power_up_state) | **UNPINNED** (not fixed by hardware docs; not yet a `PowerOn` field; `docs/compare-trace.md`) |
| Exact `read_at` / `write_at` master-clock offsets inside a CPU cycle | [CPU pinout and signals](https://www.nesdev.org/wiki/CPU_pin_out_and_signal_description) | `UNPINNED` when this was written; since pinned for the PPU's registers on NTSC ([pinning.md](pinning.md#the-cpus-cycle-among-the-dots)) |
| Power-on APU GET/PUT (`odd_cycle`) parity | [APU](https://www.nesdev.org/wiki/APU) | **UNPINNED** (arbitrary on hardware; not yet a `PowerOn` field; `docs/nondeterminism.md`) |
| `$2002` VBlank flag suppression on scanline 241, dot 0 | [PPU registers](https://www.nesdev.org/wiki/PPU_registers#VBL_flag_timing) | Pinned (`ppu_vbl_nmi/06-suppression.nes`, `vbl_nmi_timing/5.nmi_suppression.nes`, AccuracyCoin `NMI Suppression`) |
| Odd-frame skipped dot with rendering enabled | [PPU frame timing](https://www.nesdev.org/wiki/PPU_frame_timing) | Pinned (`ppu_vbl_nmi/09-even_odd_frames.nes`, `10-even_odd_timing.nes`) |
| Open-bus instruction fetch at unmapped `$4020..$5FFF` returning the high byte | [Open bus behavior](https://www.nesdev.org/wiki/Open_bus_behavior) | Pinned for data reads (`AccuracyCoin / CPU Behavior / Open Bus`, `tests/test_coverage.py`); **execution from open bus (`PC` in unmapped `$4020..$5FFF`) is UNPINNED** by a dedicated test |
| Unofficial opcode `$53` (`SRE ($53),Y`) | [CPU unofficial opcodes](https://www.nesdev.org/wiki/CPU_unofficial_opcodes) | Pinned (`AccuracyCoin / Unofficial Instructions: SRE / $53 SRE indirect,Y`) |
| Executing instructions from mirrored internal RAM (`$1000..$1FFF` -> `$0000..$07FF`) | [CPU memory map](https://www.nesdev.org/wiki/CPU_memory_map) | **UNPINNED** by a dedicated test (RAM mirroring on data reads/writes is exercised; executing code via `$1000..$1FFF` mirrors is not directly tested) |
| Controller `$4016` OUT0 strobing on GET->PUT parity and multiple strobes per frame | [Standard controller](https://www.nesdev.org/wiki/Standard_controller) | Pinned (`AccuracyCoin / Controller Strobing`, `Controller Clocking`, `tests/test_console.py::test_controller_strobe_depends_on_get_put_parity`, `tests/test_subframe.py`) |
| `$4016` upper 3 bits open bus (`0x40` from `$4016` high byte) | [Standard controller](https://www.nesdev.org/wiki/Standard_controller) | Pinned (`AccuracyCoin / CPU Behavior / Open Bus`; `docs/nondeterminism.md` notes upper-3-bit open bus is fixed to common console) |
| `$4011` 7-bit DMC DAC direct writes at ~25 kHz | [APU DMC](https://www.nesdev.org/wiki/APU_DMC) | Pinned for register level (`tests/test_apu.py`); ultrasonic 25 kHz DAC audio fidelity is **UNPINNED** |
| Mid-frame Reset preserving 2 KiB RAM and jumping through reset vector | [CPU interrupts](https://www.nesdev.org/wiki/CPU_interrupts) | Pinned (`cpu_reset/ram_after_reset.nes`, `cpu_reset/registers.nes`, `tests/test_subframe.py::test_midframe_reset_preserves_ram_and_restarts_at_vector`) |
| Exact CPU/PPU cycle alignment & PPU warmup/register state across mid-frame Reset | [PPU power up state](https://www.nesdev.org/wiki/PPU_power_up_state) | **UNPINNED** for exact sub-frame dot of reset release (6012M does not press Reset inside SMB1; `tests/test_subframe.py` pins RAM retention and reset vector jump) |
