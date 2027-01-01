# Best Runs

These tool-assisted runs combine [earlier TAS research](../README.md#tas-research-and-credits)
with searches and replay checks in `ratnes`. The [publication credits](#publication-credits)
link each reference movie to its authors.

- Standard whole-frame runs that work across emulators without extra power-on settings are stored in **FCEUX `.fm2`** format (`<game>-<frames>.fm2`).
- Runs that require **sub-frame controller changes** (cycle-stamped `e` events) or an explicit **power-on clock phase** are stored in native **`ratnes` `.rnm`** format (`<game>-<frames>.rnm`, see [docs/movie-format.md](../docs/movie-format.md)).
- No ROM images are distributed here; bring your own cartridge dump matching the hashes below.

## Summary

| Game | File | Frames | Time (NTSC) | Category / Scope | Format & Notes |
| --- | --- | ---: | ---: | --- | --- |
| **Super Mario Bros.** (World, NROM) | [`mario-3416.fm2`](mario-3416.fm2) | **3,416** | `0:56.839` | Credits warp in World 1-2 (first Start to victory) | Standard `.fm2`. Verified on `ratnes`, Mesen (`4,976/4,976` identical RAM frames), FCEUX (old & new PPU), and all `26/26` power-on states. |
| **The Legend of Zelda** (USA, Collector's Edition, MMC1) | [`zelda-160.rnm`](zelda-160.rnm) | **160** | `0:02.662` | Staff credits & final screen (skips text pages), chosen power-on clock | Sub-frame `.rnm` (`10,644` `e` events, `11,298` latches), `0/0/1` clock phase. Verified on `ratnes` and Mesen 2.1.1. |
| **The Legend of Zelda** (USA, Collector's Edition, MMC1) | [`zelda-161.rnm`](zelda-161.rnm) | **161** | `0:02.679` | Staff credits & final screen (skips text pages), default power-on clock | Sub-frame `.rnm` (`10,720` `e` events, `11,375` latches), `0/0/0` clock phase. Verified on `ratnes` and Mesen 2.1.1. |
| **The Legend of Zelda** (USA, Collector's Edition, MMC1) | [`zelda-181.rnm`](zelda-181.rnm) | **181** | `0:03.012` | Whole ending (text pages + staff credits + final screen) | Sub-frame `.rnm` (`11,179` `e` events), `0/0/0` clock phase. Verified on `ratnes` and Mesen 2.1.1. |
| **The Legend of Zelda** (USA, Collector's Edition, MMC1) | [`zelda-191.rnm`](zelda-191.rnm) | **191** | `0:03.178` | Whole ending, returns cleanly to game main loop | Sub-frame `.rnm` (`12,361` `e` events), `0/0/0` clock phase, no open-bus execution after last input. Verified on `ratnes` and Mesen 2.1.1. |
| **Battletoads** (USA, AxROM) | [`battletoads-3349.rnm`](battletoads-3349.rnm) | **3,348** | `0:55.708` | Power-on to closing scene & text | Native `.rnm` recording required `power-on.dot-offset 1` (`get-first 0`). Verified on proof-checked `ratnes` (`run 51672481983`) and `tools/clocked`. |
| **Contra** (USA, UNROM) | [`contra-4598.rnm`](contra-4598.rnm) | **4,598** | `1:16.51` | Two-player Stage 1 warp to the full ending | [Requires a specific power-on phase](#4-contra). Verified in `ratnes`, `tools/clocked` and Mesen 2.1.1 with matching clocks. |
| **Karnov** (USA, mapper 206) | [`karnov-1485.rnm`](karnov-1485.rnm) | **1,485** | `0:24.709` | Stage select to stage 3, then a jump to the ending (first Start to ending) | [Works in 20 of 24 power-on phases](#5-karnov). Verified in `ratnes` and Mesen 2.1.1. |
| **Mike Tyson's Punch-Out!!** (Japan, USA, Rev 1, MMC2) | [`punchout-926.rnm`](punchout-926.rnm) | **926** | `0:15.408` | Staff credits by their password (power-on to credits) | [Proved to be the fastest](#6-mike-tysons-punch-out). Works in all 24 power-on phases. Verified in `ratnes` and Mesen 2.1.1. |
| **Mike Tyson's Punch-Out!!** (Japan, USA, Rev 1, MMC2) | [`punchout-5856.rnm`](punchout-5856.rnm) | **5,856** | `1:37.440` | Tyson beaten, by his password (power-on to the win) | [Works in all 24 power-on phases](#6-mike-tysons-punch-out). Verified in `ratnes` and Mesen 2.1.1. |
| **Castlevania III: Dracula's Curse** (USA, MMC5) | [`castlevania3-13758.rnm`](castlevania3-13758.rnm) | **13,758** | `3:48.923` | Clock Tower to the staff credits (first Start to credits) | [Works in 1 of 24 power-on phases](#7-castlevania-iii-draculas-curse). Verified in `ratnes`. Still being shortened. |

---

## Visual Previews

<table>
  <tr>
    <td align="center" width="25%">
      <img src="media/mario-3416.gif" alt="Super Mario Bros. 3,416 frames credits warp in World 1-2" width="210"><br>
      <b><a href="mario-3416.fm2">mario-3416.fm2</a></b><br>
      Super Mario Bros. — 3,416f (<code>0:56.839</code>)
    </td>
    <td align="center" width="25%">
      <img src="media/zelda-181.gif" alt="The Legend of Zelda 181 frames full ending from name screen" width="210"><br>
      <b><a href="zelda-160.rnm">zelda-160.rnm</a></b> · <a href="zelda-181.rnm">181</a><br>
      The Legend of Zelda — 160–191f (<code>2.66–3.18 s</code>)
    </td>
    <td align="center" width="25%">
      <img src="media/battletoads-3349.gif" alt="Battletoads 3,348 frames ending warp" width="210"><br>
      <b><a href="battletoads-3349.rnm">battletoads-3349.rnm</a></b><br>
      Battletoads — 3,348f (<code>0:55.708</code>)
    </td>
    <td align="center" width="25%">
      <img src="media/contra-4598.gif" alt="Contra 4,598 frames Stage 1 credits warp" width="210"><br>
      <b><a href="contra-4598.rnm">contra-4598.rnm</a></b><br>
      Contra — 4,598f (<code>1:16.51</code>)
    </td>
  </tr>
  <tr>
    <td align="center" width="25%">
      <img src="media/karnov-1485.gif" alt="Karnov from stage 3 to the ending in 1,485 frames" width="210"><br>
      <b><a href="karnov-1485.rnm">karnov-1485.rnm</a></b><br>
      Karnov — 1,485f (<code>0:24.709</code>)
    </td>
    <td align="center" width="25%">
      <img src="media/punchout-926.gif" alt="Mike Tyson's Punch-Out!! staff credits in 926 frames" width="210"><br>
      <b><a href="punchout-926.rnm">punchout-926.rnm</a></b><br>
      Punch-Out!!, credits — 926f (<code>0:15.408</code>)
    </td>
    <td align="center" width="25%">
      <img src="media/punchout-5856.gif" alt="Mike Tyson beaten in frame 5,856, three times as fast as played" width="210"><br>
      <b><a href="punchout-5856.rnm">punchout-5856.rnm</a></b><br>
      Punch-Out!!, Tyson — 5,856f (<code>1:37.440</code>)
    </td>
    <td align="center" width="25%">
      <img src="media/castlevania3-13758.gif" alt="Castlevania III from the Clock Tower to the staff credits, scenes from a run of 13,758 frames" width="210"><br>
      <b><a href="castlevania3-13758.rnm">castlevania3-13758.rnm</a></b><br>
      Castlevania III — 13,758f (<code>3:48.923</code>)
    </td>
  </tr>
</table>

---

## Per-Game Details & Replay Commands

### 1. Super Mario Bros. — `mario-3416.fm2` (`3,416` frames, `0:56.839`)

[Elián’s 3,389-frame run](../docs/optimality.md#the-3389-frame-replay)
is 27 frames faster. That recording is private. The download, images
and verification results here describe `mario-3416.fm2`.

- **Clock:** Counted from the first Start press (frame `40`) to the first victory frame in World 8 (frame `3,455`), matching the standard TAS clock (`17,826` frames for the Axe route). The `.fm2` includes trailing idle frames (`6,056` total) so the entire closing text finishes on screen.
- **What happens:** Triggers memory execution inside World 1-2 from power-on (zero savestates, zero planted bytes) and displays the full closing text (`THANK YOU MARIO! YOUR QUEST IS OVER. WE PRESENT YOU A NEW QUEST. PUSH BUTTON B TO SELECT A WORLD`).
- **World 1-1 through the bonus room** follows [HappyLee’s warps route, TASVideos #1715](https://tasvideos.org/1715M) ([CC BY 2.0](https://creativecommons.org/licenses/by/2.0/)).
- **From the 1-1 side pipe to the flag** we used a movie someone made from an earlier run of ours. We still need the author’s name. If you know the original movie, [please send a link and the name to credit](https://github.com/mikolalysenko/ratnes/issues/new).
- **World 1-2** uses a mushroom pickup found with [MrWint’s `smb-opt`](https://github.com/MrWint/smb-opt). We searched for the remaining inputs here.
- **Verification:** Replays identically in `ratnes` and Mesen 2.1.1 (`4,976 / 4,976` frames matching across all 2,048 bytes of RAM), reaches the full closing text in FCEUX (both old and new PPU), and finishes in exactly `3,416` frames across all `26 / 26` tested power-on states (all 24 clock phases plus `fill:FF` and `stripes`). We have no confirmed hardware playback for this exact file. [Alyosha](https://www.youtube.com/watch?v=Vf9L45ai1jU) and [GameLiveJP](https://x.com/GameLiveJP/status/2136812797719916593) reported console tests whose exact inputs we have yet to match.
- **ROM:** `Super Mario Bros. (W) [!].nes` (PRG+CHR MD5 `8e3630186e35d477231bf8fd50e54cdd`).
- **Replay & export:**
  ```sh
  ratnes run smb.nes --movie runs/mario-3416.fm2 \
    --split start=press-any:T --split end=ram:eq:0770:02,eq:075F:07 \
    --interval start..end --time

  ./tools/clip.sh export smb.nes -m runs/mario-3416.fm2 -o mario-3416.mp4 --hud pad1,frame,time,ratnes
  ```

<details>
<summary>Keyframe contact sheet (<code>mario-3416-sheet.png</code>)</summary>

![Super Mario Bros. 3,416 frames contact sheet](media/mario-3416-sheet.png)

</details>

---

### 2. The Legend of Zelda — `zelda-160.rnm`, `zelda-161.rnm`, `zelda-181.rnm`, `zelda-191.rnm`

- **Clock:** Last nonzero button frame from power-on (`160` = `2.662 s`, `161` = `2.679 s`, `181` = `3.012 s`, `191` = `3.178 s`); after the last input nothing is pressed and the game plays its ending by itself. (`zelda-160.rnm` and `zelda-161.rnm` supersede the earlier `162`-frame staff-credits run.)
- **How it works:** Uses rapid sub-frame controller changes during the game's poll-until-equal controller routine (the same family of sub-frame tricks pioneered on *Super Mario Bros. 3* by Masterjun, ais523, OnehundredthCoin, and TASBot). Extending the routine past vertical blank nests frame handlers until the stack wraps and transfers control into the ending sequence.
  - **`zelda-160.rnm` (`160` frames, `0:02.662`):** Staff credits and final screen (skips text pages) using chosen power-on clock phase `alignment 0`, `get-first 0`, `dot-offset 1` (encoded in the `.rnm` header); `10,644` `e` events (`11,298` latches), the final screen stands from frame `1,360` on, as `ratnes` counts, and past frame `1,700`; waits in open bus after last input.
  - **`zelda-161.rnm` (`161` frames, `0:02.679`):** Staff credits and final screen (skips text pages) at default power-on clock phase `0/0/0`; `10,720` `e` events (`11,375` latches), the final screen stands from frame `1,361` on, as `ratnes` counts, and past frame `1,700`; waits in open bus after last input.
  - **`zelda-181.rnm` (`181` frames, `0:03.012`):** Whole ending sequence (intro, text pages, staff credits, final screen by frame `3,828`) at default `0/0/0` clock phase; waits in open bus after last input.
  - **`zelda-191.rnm` (`191` frames, `0:03.178`):** Whole ending sequence returning cleanly to the game's own main loop at default `0/0/0` clock phase (no open-bus execution — strongest candidate for real hardware).
- **Verification:** Each `.rnm` uses native cycle-stamped `e` lines replayed directly by `ratnes run` with the power-on clock settings encoded in its header (`0/0/1` for `zelda-160.rnm`; default `0/0/0` for `zelda-161.rnm`, `zelda-181.rnm`, and `zelda-191.rnm`, all `fill:00`) and matches Mesen 2.1.1 across all 2,048 bytes of RAM through the final screen (`1,500`+ steps, `0` RAM diffs; Mesen `dot 28, cycle 9` for `160` and default `dot 24, cycle 8` for `161`/`181`/`191`). Requires the matching power-on clock phase (`1` of `6`) and a sub-frame replay device on real hardware; not yet tested on a real console. On the final screen, a few tiles in the small emblem above `NINTENDO` differ from a normally played ending.
- **ROM:** `Legend of Zelda, The (USA) (Collector's Edition).nes` (whole-file SHA-256 `a968f14e8099b3c1ead3d38f843b47946eeb9fa6c4d1cff98989e2be9df6a5e5`).
- **Replay:**
  ```sh
  ratnes run zelda.nes --movie runs/zelda-160.rnm --frames 1700 --time
  ratnes run zelda.nes --movie runs/zelda-161.rnm --frames 1700 --time
  ratnes run zelda.nes --movie runs/zelda-181.rnm --frames 3900 --time
  ratnes run zelda.nes --movie runs/zelda-191.rnm --frames 3950 --time
  ```

<details>
<summary>Keyframe contact sheet — staff credits (<code>zelda-160-sheet.png</code>)</summary>

![The Legend of Zelda 160 frames staff credits contact sheet](media/zelda-160-sheet.png)

</details>

<details>
<summary>Keyframe contact sheet — whole ending (<code>zelda-181-sheet.png</code>)</summary>

![The Legend of Zelda 181 frames contact sheet](media/zelda-181-sheet.png)

</details>

---

### 3. Battletoads — `battletoads-3349.rnm` (`3,348` frames, `0:55.708`)

- **Clock:** Power-on to last button (`3,348` frames; counted from 0, the last button is in frame `3,347`). After the last input, the closing scene is set up in frame `3,373` and the ending text stands by frame `3,406`. The file name still has the count that was given first, one too many.
- **How it works & credits:** Builds on [TASVideos #3528 by MESHUGGAH, feos and Koh1fds](https://tasvideos.org/3528M) up to the Level 3 restart (Level 1 hidden warp into Turbo Tunnel, death before checkpoint), followed by a new `ratnes`-searched 30-frame ending sequence from frame `3,319`. Holds opposite directions (`L+R` or `U+D`) on `18` frames.
- **Verification:** Verified on the proof-checked `ratnes` binary (hosted run `51672481983`) and `tools/clocked` (`4,047 / 4,048` identical RAM frames; the lone post-ending bit difference at frame `3,691` is the PPU sprite-overflow flag unmodelled by `tools/clocked`). Requires `power-on.dot-offset 1`, `power-on.get-first 0` (encoded directly in the `.rnm` header). Note: diverges on Mesen 2.1.1 at frame `416` due to Mesen's taken-branch NMI timing difference ([docs/compare-sweep.md](../docs/compare-sweep.md)); executes open-bus memory and has not yet been tested on a real console.
- **ROM:** `Battletoads (USA).nes` (whole-file SHA-256 `2cc2a9afae9b9e875f0fd2f36affb615d81ce4301dbf530336fc23add999e63d`).
- **Replay & export:**
  ```sh
  ratnes run battletoads.nes --movie runs/battletoads-3349.rnm --frames 3420 --time
  ./tools/clip.sh export battletoads.nes -m runs/battletoads-3349.rnm -o battletoads-3349.mp4 --hud pad1,frame,time,ratnes
  ```

<details>
<summary>Keyframe contact sheet (<code>battletoads-3349-sheet.png</code>)</summary>

![Battletoads 3,348 frames contact sheet](media/battletoads-3349-sheet.png)

</details>

---

### 4. Contra

[**Download `contra-4598.rnm`**](contra-4598.rnm) · USA, NTSC · Two players · Last input on frame **4,598** (`1:16.51`)

**Keep `power-on.dot-offset 0` and `power-on.get-first 0`.** The movie sets the dot offset
and uses the default GET/PUT parity, so no command-line overrides are needed. It records
`power-on.alignment 0` and `power-on.ram fill:00`.

We tested all 24 NTSC [clock combinations](../docs/nondeterminism.md) in `ratnes` with
zero-filled RAM. **Four reached the ending and returned to Stage 1.** All four used dot
offset 0 and get-first 0, one for each sub-dot alignment (0–3). The other 20 missed the
warp. At the recorded clock settings, `fill:ff` and `stripes` also passed the replay checks.

From the repository root, use your own US cartridge dump as `contra.nes`. Continue past
the last input to see the ending and the start of the second loop.

```sh
ratnes run contra.nes --movie runs/contra-4598.rnm --frames 4605 --peek 0018,0019
ratnes run contra.nes --movie runs/contra-4598.rnm --frames 10500 --peek 0018,0019
```

The first command should report `0018=06`, `0019=01` during the ending. The second should
report `0018=05`, `0019=05` after the credits.

**Timing and route.** Frame 0 is power-on, so the file contains 4,599 input frames. The
players enter the Konami Code, select two-player mode and use spread shots to
[warp from the Stage 1 boss to the ending](../docs/second-game.md#contra-credits-warp).
Both controllers stay idle after frame 4,598. The helicopter escape, island explosion and
staff credits run for 5,900 frames (4,599–10,498). Stage 1 starts again on frame 10,499.

**Verification.** `ratnes` and `tools/clocked` agreed on all 2,048 bytes of RAM at each of
11,099 frame boundaries. The inputs never press opposite directions together. The warp uses
unofficial CPU instructions. Mesen 2.1.1 reached the same ending and second loop with
[`--mesen-start ratnes`](../tools/compare/mesen_trace.py), even though its RAM first
differed at `$0034` on frame 48. Mesen's own startup timing missed the warp.
Original NES hardware remains untested. The faster 4,292-frame search
has yet to produce a verified ending. See [issue #55](https://github.com/mikolalysenko/ratnes/issues/55).

**ROM identification**

- Whole-file SHA-256 `1f4a9b3f04e2f828688512c0b83611a87c3fc1bd4f85ed91da1b19abc5816d73`
- PRG SHA-1 `979494e7869ac7ab4815fdbd1dc99f893f713fbf`

**Video export.** The clip tool stops at the end of the input file. Record a copy with
idle frames first to include the credits and the start of the second loop.

```sh
ratnes run contra.nes --movie runs/contra-4598.rnm --frames 10650 --record contra-ending.rnm
./tools/clip.sh export contra.nes -m contra-ending.rnm -o contra-4598.mp4 --hud pad1,pad2,frame,time,ratnes
```

<details>
<summary>Keyframe contact sheet (<code>contra-4598-sheet.png</code>)</summary>

![Contra 4,598 frames Stage 1 credits warp contact sheet](media/contra-4598-sheet.png)

</details>

---

### 5. Karnov

[**Download `karnov-1485.rnm`**](karnov-1485.rnm) · USA, NTSC · Start to ending in **1,485** frames (`0:24.709`)

The run selects stage 3 on the title screen with both controllers, plays for 1,275 frames, and
[jumps from there to the real ending](../docs/second-game.md#karnov-a-jump-to-the-ending),
`CONGRATULATIONS!! THE END`. The rest of the game is skipped.

```sh
ratnes run karnov.nes --movie runs/karnov-1485.rnm --frames 1800 \
  --split start=press-any:T --split end=ram:eq:0010:10 \
  --split text=ram:eq:0010:11 --interval start..end --time
```

This should report the start in frame 64, the ending in frame 1,548 and its text in frame 1,618.

**Clock.** Frame 0 is power-on. The count runs from the first frame that holds Start to the first
one that ends with `$10` in the byte `$0010`, both included. The last buttons are pressed in frame 1,547.

**Controllers.** Both are used: on the title screen for the stage select, and the second one again in the last four
frames. There its buttons do nothing in the game, but reading them takes up to five cycles more or less, and the jump
needs the right number. No frame holds left and right, or up and down, at the same time.

**Power-on phase.** The jump needs an interrupt to come within a few CPU cycles, so it depends on
how the clocks stand at power-on. The movie sets `alignment 0`, `get-first 0` and `dot-offset 0`.

We tried all 24 NTSC [clock combinations](../docs/nondeterminism.md) in `ratnes` with zero-filled RAM.
**20 reach the ending:** all but the four with get-first 1 and dot offset 0. Other contents of RAM at power-on
haven't been tried.

**Verification: replayed, not proved.** Mesen 2.1.1 enters the ending in the same frame as `ratnes`, from its own
startup timing as well as with [`--mesen-start ratnes`](../tools/compare/mesen_trace.py). In both cases all of RAM outside
the stack page is equal to that of `ratnes` in all 1,748 frames that we compared, from power-on on. Four things don't
work or are open:

- FCEUmm and QuickNES don't reach the ending with these inputs.
- It hasn't been tried on a console.
- It uses the stage select. A version that plays stages 1 and 2 first hasn't been tried.
- The program stops in frame 1,804, 186 frames after the last text appeared. The text stays on the screen. After the
  ordinary ending the game keeps running.

**Without the jump** the fastest run we have plays stage 9 to its end in 4,889 frames (`1:21.349`):
[`ordinary.rnm`](../games/karnov/ordinary.rnm). FCEUmm and QuickNES reach the ending with it too, in the
same frame as `ratnes`. [games/karnov](../games/karnov/README.md) has the lower bounds and the checks.

The inputs of both runs were found by search. We used no published movie, and we don't know whether this
fault of the game was known before. If you do, [please tell us](https://github.com/mikolalysenko/ratnes/issues/new).

**ROM:** `Karnov (USA).nes` (whole-file SHA-256 `226ab55b61cfa56beb9e707e9aeebf7f8306bcd4f5466e194240a2917bbc015e`).

<details>
<summary>Keyframe contact sheet (<code>karnov-1485-sheet.png</code>)</summary>

![Karnov 1,485 frames contact sheet](media/karnov-1485-sheet.png)

</details>

### 6. Mike Tyson's Punch-Out!!

[**Download `punchout-926.rnm`**](punchout-926.rnm) · staff credits in frame **926** (`0:15.408`)<br>
[**Download `punchout-5856.rnm`**](punchout-5856.rnm) · Tyson beaten in frame **5,856** (`1:37.440`)

Both are for the Japanese and US cartridge, Rev 1, NTSC. Frames are counted from 0 at power-on.

```sh
ratnes run punchout.nes --movie runs/punchout-926.rnm --frames 1700 --split credits=ram:eq:04B0:F6
ratnes run punchout.nes --movie runs/punchout-5856.rnm --frames 9960 \
  --split win=ram:eq:0000:FC,eq:0001:0D --split the-end=ram:eq:0001:0E,eq:04B0:F5
```

This should report the credits in frame 926, the win in frame 5,856 and `THE END` in frame 9,779.

**The credits** have a password of their own, 106 113 0120, and A, B and Select behind it. The run enters it as soon as the
screen takes buttons, with the last ones in frame 695. **It is proved that no input gets there sooner**, whatever is pressed
on both controllers, in any cycle, and however the clocks stand at power-on. [games/punchout](../games/punchout/README.md)
says what the proof covers and what it takes for granted.

**The fight.** The password 007 373 5963 leads straight to Tyson. He is knocked down three times in round 1, at 1:58 on the
clock. Start and Select do nothing in the fight, but the random numbers depend on them, so the run presses them to choose his
attacks. Behind the win it only presses Start, up to `THE END`. No lower bound is proved for this run so far; by
[a computation](../games/punchout/README.md#the-fight) it is the fastest with three knockdowns in round 1.

**Verification.** Each run was replayed on `ratnes` in all 24 NTSC [clock combinations](../docs/nondeterminism.md) with zero-filled
RAM, always with the same frames as above, and Mesen 2.1.1 reaches the credits, the win and `THE END` in these frames too. Neither
was tried on a console. No frame holds left and right, or up and down, at the same time.

The inputs were found by search, and we used no published movie. If someone was faster, or found the same before,
[please tell us](https://github.com/mikolalysenko/ratnes/issues/new).

**ROM:** `Mike Tyson's Punch-Out!! (Japan, USA) (Rev 1).nes` (whole-file SHA-256
`e1e7ea03309e370240e90ad80815b484e1c537107d8620e2479f8169cf237c8f`).

<details>
<summary>Keyframe contact sheet — credits (<code>punchout-926-sheet.png</code>)</summary>

![Punch-Out!! staff credits contact sheet](media/punchout-926-sheet.png)

</details>

<details>
<summary>Keyframe contact sheet — Tyson (<code>punchout-5856-sheet.png</code>)</summary>

![Punch-Out!! Tyson fight contact sheet](media/punchout-5856-sheet.png)

</details>

### 7. Castlevania III: Dracula's Curse

[**Download `castlevania3-13758.rnm`**](castlevania3-13758.rnm) · USA, NTSC · Start to the staff credits in **13,758** frames (`3:48.923`)

The run starts in the Clock Tower with the game's own password for a game with ten lives, and goes from there straight
to the staff credits. No other stage is played, and neither is Dracula.

```sh
ratnes run castlevania3.nes --movie runs/castlevania3-13758.rnm --frames 19400 \
  --split start=press-any:T --split credits=ram:eq:0018:0D --interval start..credits --time
```

The first Start is held in frame 5, and the credits begin in frame 13,762. They run by themselves to their last screen,
`PRESENTED BY KONAMI`. The program takes its last step in frame 17,991, and the picture stays.

**Clock.** Frame 0 is power-on. The count runs from the first frame that holds Start to the first one that ends with `$0D`
in the byte `$0018`, both included. The last buttons are pressed in that same frame.

**How it works.** In the Clock Tower the player can leave the top of the picture at a place where the program doesn't
expect it, and climb on through rooms that the game never made: what it takes for rooms is other data. The lists of
enemies there are garbage too, and one of them puts the number `$70` where the number of the second weapon belongs. No
such weapon exists. Who throws it makes the program look up its routine behind the end of a table, and it goes on in
RAM, where the heights of the player and of the objects are. With the player at height `$4C`, a falling object at `$F0` or close to it
and no second object that is a jump to there. The next bytes that matter are the buttons of the two controllers, and
with the right ones they read "combine with the byte `$0008`, store as the state of the game".

Three things have to come together in one frame:

- the heights, so the throw has to fit the jump and the fall to the frame;
- `$08` or `$09` in the byte `$0008`, through which the status bar passes the numbers that it draws. Here it is the hearts: the run has 13, and the throw costs 4;
- the sound driver's bytes, which the program runs through next. At most moments it gets lost there. In this one it returns
  as if nothing had happened.

The 13 hearts come from four candles in the first room. With them the throw doesn't depend on the clock, for which our
earlier run of 15,889 frames waited. What is left is a wait for the music: the run stands on a step for about 1,700 frames
until a note comes whose remaining length, read as an instruction, is a return. One pause of 5 frames sets the phase.

**Controllers.** Both are used, the second one only in the last two frames. No frame holds left and right, or up and down,
at the same time.

**Power-on phase.** The made-up rooms contain what the program left on its stack, so the way through them depends on how the
clocks stand at power-on. The movie sets `alignment 0`, `get-first 0` and `dot-offset 0`.
We tried all 24 NTSC [clock combinations](../docs/nondeterminism.md) in `ratnes` with zero-filled RAM. **Only this one reaches
the credits.** In the other 23 the game is still in play at frame 13,800. Our earlier run,
[`castlevania3-15889.rnm`](castlevania3-15889.rnm), is 2,131 frames slower and works in four: get-first 0 and dot offset 0, with each
of the four alignments. Other contents of RAM at power-on haven't been tried.

**Verification: replayed, not proved.** [games/castlevania3](../games/castlevania3/README.md) has the instructions that run, and the
checks. Open are:

- **It can be faster.** About 1,700 frames of it only wait for the music. Earlier movies of ours took 15,889 and 17,306 frames.
- Mesen 2.1.1 starts with its clocks in another phase, in which this movie takes another way. A movie for that phase
  hasn't been made.
- It hasn't been tried on a console.
- The same jump can open a stage select that the makers left in the program. That works on `ratnes` too, and play then
  starts in the last stage. This run doesn't need it.

The inputs were found by search. A published tool-assisted run leaves the picture in another stage and comes to the last one
that way; that trick isn't used here, and nothing of that movie is in this one. If you know of this jump from before,
[please tell us](https://github.com/mikolalysenko/ratnes/issues/new).

<details>
<summary>Keyframe contact sheet (<code>castlevania3-13758-sheet.png</code>)</summary>

![Castlevania III contact sheet: password, Clock Tower, rooms that don't exist, credits](media/castlevania3-13758-sheet.png)

</details>

**ROM:** `Castlevania III - Dracula's Curse (USA).nes` (whole-file SHA-256 `085ec6395681c7ebfda19c2986069c21a3d27738cc61ada76249de70a07ed7d3`).

---

## Publication credits

Thank you to everyone who published a movie, documented a route or preserved an
earlier run. These are the author credits in our [Mario](../tools/compare/corpus/smb_runs.json)
and [NES](../tools/compare/corpus/nes_runs.json) catalogs for the first four games above;
there is no Karnov, Punch-Out!! or Castlevania III movie in them.
Each number links to the original TASVideos publication. We include earlier movies
even when a later run improved the time. The per-game notes above identify which
parts we used directly. [Comparison results](../docs/compare-sweep.md) record which
movies we tested.

### Super Mario Bros. publications

| Category | Authors | Movies |
| --- | --- | --- |
| FDS · -3 stage ending | Phil | [#782](https://tasvideos.org/782M), [#1023](https://tasvideos.org/1023M) |
| FDS · -3 stage ending | HappyLee | [#1105](https://tasvideos.org/1105M), [#1258](https://tasvideos.org/1258M), [#1365](https://tasvideos.org/1365M) |
| FDS · game end glitch | threecreepio, OnehundredthCoin, HappyLee, Simplistic6502 & Kosmic | [#7167](https://tasvideos.org/7167M) |
| NES · arbitrary code execution (cartridge swap) | OnehundredthCoin | [#6012](https://tasvideos.org/6012M) |
| PAL · warps | HappyLee | [#6622](https://tasvideos.org/6622M) |
| all items | Mars608, chatterbox & HappyLee | [#3648](https://tasvideos.org/3648M) |
| all items | DaSmileKat, HappyLee & Mars608 | [#4313](https://tasvideos.org/4313M) |
| maximum coins | TEHH_083, HappyLee & CuteQt | [#2977](https://tasvideos.org/2977M) |
| maximum score | HappyLee, DaSmileKat, Kzwbz, Asumeh & Kosmic | [#6555](https://tasvideos.org/6555M) |
| minimum A presses | HappyLee, Kriller37, DaSmileKat, Kosmic & periwinkle | [#4444](https://tasvideos.org/4444M) |
| minimum presses | Brandon | [#6313](https://tasvideos.org/6313M) |
| minimum presses | OmerAras55 & Brandon | [#6785](https://tasvideos.org/6785M) |
| warpless | Yy | [#13](https://tasvideos.org/13M) |
| warpless | Phil & Genisto | [#262](https://tasvideos.org/262M), [#275](https://tasvideos.org/275M) |
| warpless | HappyLee | [#1106](https://tasvideos.org/1106M), [#1194](https://tasvideos.org/1194M), [#1349](https://tasvideos.org/1349M), [#1962](https://tasvideos.org/1962M) |
| warpless | adelikat, klmz & andrewg | [#1331](https://tasvideos.org/1331M) |
| warpless | MrWint | [#3665](https://tasvideos.org/3665M) |
| warpless | HappyLee & Mars608 | [#3728](https://tasvideos.org/3728M) |
| warpless, walkathon | Mars608 | [#1895](https://tasvideos.org/1895M) |
| warpless, walkathon | Mars608 & HappyLee | [#2676](https://tasvideos.org/2676M) |
| warps | Michael_Fried | [#12](https://tasvideos.org/12M), [#620](https://tasvideos.org/620M), [#661](https://tasvideos.org/661M), [#662](https://tasvideos.org/662M) |
| warps | Mana. | [#242](https://tasvideos.org/242M) |
| warps | Phil & Genisto | [#243](https://tasvideos.org/243M) |
| warps | pom | [#263](https://tasvideos.org/263M), [#374](https://tasvideos.org/374M) |
| warps | Ryosuke | [#621](https://tasvideos.org/621M) |
| warps | Bisqwit | [#663](https://tasvideos.org/663M), [#664](https://tasvideos.org/664M), [#665](https://tasvideos.org/665M) |
| warps | klmz | [#1022](https://tasvideos.org/1022M), [#1080](https://tasvideos.org/1080M), [#1330](https://tasvideos.org/1330M) |
| warps | HappyLee | [#1715](https://tasvideos.org/1715M) |
| warps, walkathon | Bisqwit | [#314](https://tasvideos.org/314M), [#1088](https://tasvideos.org/1088M) |
| warps, walkathon | HappyLee | [#1107](https://tasvideos.org/1107M), [#1111](https://tasvideos.org/1111M), [#1243](https://tasvideos.org/1243M), [#1332](https://tasvideos.org/1332M) |
| warps, walkathon | Mars608 & HappyLee | [#6972](https://tasvideos.org/6972M) |

### The Legend of Zelda publications

| Category | Authors | Movies |
| --- | --- | --- |
| 2nd quest | chatterbox | [#4715](https://tasvideos.org/4715M) |
| 2nd quest, all items | chatterbox | [#5187](https://tasvideos.org/5187M) |
| Swordless Challenge | Lord Tom | [#3289](https://tasvideos.org/3289M) |
| all items | chatterbox | [#4767](https://tasvideos.org/4767M) |
| baseline | Lord Tom | [#3232](https://tasvideos.org/3232M) |

### Battletoads publications

| Category | Authors | Movies |
| --- | --- | --- |
| game end glitch | MESHUGGAH, feos & Koh1fds | [#3528](https://tasvideos.org/3528M) |
| warpless, 1 player | feos, Alyosha & Samsara | [#3124](https://tasvideos.org/3124M) |
| warpless, 2 players | Lobsterzelda | [#4267](https://tasvideos.org/4267M) |
| warps, 1 player | Phil & Genisto | [#310](https://tasvideos.org/310M) |
| warps, 2 players | Lobsterzelda | [#4271](https://tasvideos.org/4271M) |

### Contra publications

| Category | Authors | Movies |
| --- | --- | --- |
| 1 player | Mars608 & aiqiyou | [#4623](https://tasvideos.org/4623M) |
| 1 player, pacifist | Soig & zyr2288 | [#1926](https://tasvideos.org/1926M) |
| 2 players | Mars608 & aiqiyou | [#4746](https://tasvideos.org/4746M) |
| 2 players, low% | Mars608 & aiqiyou | [#6496](https://tasvideos.org/6496M) |
| 2 players, pacifist | Mars608 & aiqiyou | [#4753](https://tasvideos.org/4753M) |

### Other reference movies

Sentar used [klmz’s #1080](https://tasvideos.org/1080M)
([CC BY 2.0](https://creativecommons.org/licenses/by/2.0/)) as the reference for the
[Badabun comparison](../tools/docs/sentar/badabun.md). We converted the original inputs to
RNM and used reference prefixes for six separately searched rooms. We also compared
[darbian’s video](https://www.youtube.com/watch?v=j8CHsUFsi1A) and studied recordings by
[Niftski](https://www.youtube.com/watch?v=gWerwfLe-MU&t=25s) and
[LeKukie](https://www.youtube.com/watch?v=VuWItDgjX5I&t=30s).

For the separate *Ghosts ’n Goblins* comparison, [Arc and Koh1fds’ movie](https://toolassisted.run/runs/M3173/)
provided the reference. The [recording notes](../tools/sentar/recordings.md#a-slow-motion-repeat)
describe that comparison and its limits.

If we missed a collaborator or used the wrong credit, please
[send the publication or recording and the correction](https://github.com/mikolalysenko/ratnes/issues/new).
