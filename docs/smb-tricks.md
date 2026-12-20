# Super Mario Bros. tricks against the optimality proof plan

This document holds the optimality proof plan in [optimality.md](optimality.md) (issue #25) against
every known speedrunning trick, glitch, and engine exploit in *Super Mario Bros.* (NES), collected
from the public record and measured against the RAM trace of the fastest published run for this
cartridge ([TASVideos 1715M](https://tasvideos.org/1715M)).

This is research and measurement, not proof. Every claim from the public record carries its source
URL; every RAM address and frame number in §2–§3 is a measured fact with how it was measured.

## Sources surveyed

- **TASVideos Game Resources**: [GameResources/NES/SuperMarioBros](https://tasvideos.org/GameResources/NES/SuperMarioBros).
- **TASVideos published runs (all current branches + key predecessors)**:
  - Warps (NTSC): [1715M](https://tasvideos.org/1715M) ([2964S](https://tasvideos.org/2964S)),
    preceded by [1330M](https://tasvideos.org/1330M) ([2362S](https://tasvideos.org/2362S)),
    [1080M](https://tasvideos.org/1080M) ([1891S](https://tasvideos.org/1891S)),
    [1022M](https://tasvideos.org/1022M) ([1796S](https://tasvideos.org/1796S)).
  - Warpless (NTSC): [3728M](https://tasvideos.org/3728M) ([5975S](https://tasvideos.org/5975S)),
    preceded by [3665M](https://tasvideos.org/3665M) ([5862S](https://tasvideos.org/5862S)).
  - Walkathon (no B button): warps [6972M](https://tasvideos.org/6972M) ([10180S](https://tasvideos.org/10180S)),
    warpless [2676M](https://tasvideos.org/2676M) ([4409S](https://tasvideos.org/4409S)).
  - Arbitrary code execution (NTSC, cart swap): [6012M](https://tasvideos.org/6012M) ([8991S](https://tasvideos.org/8991S)).
  - Famicom Disk System branches: `-3` stage ending [1365M](https://tasvideos.org/1365M) ([2426S](https://tasvideos.org/2426S));
    game end glitch (FDS ACE) [7167M](https://tasvideos.org/7167M) ([10297S](https://tasvideos.org/10297S)).
  - PAL warps: [6622M](https://tasvideos.org/6622M) ([5617S](https://tasvideos.org/5617S)).
  - Alternative NTSC goals: maximum coins [2977M](https://tasvideos.org/2977M) ([4834S](https://tasvideos.org/4834S)),
    all items [4313M](https://tasvideos.org/4313M) ([6913S](https://tasvideos.org/6913S)),
    minimum A presses [4444M](https://tasvideos.org/4444M) ([7094S](https://tasvideos.org/7094S)),
    maximum score / `000000` rollover [6555M](https://tasvideos.org/6555M) ([9705S](https://tasvideos.org/9705S)),
    minimum presses [6785M](https://tasvideos.org/6785M) ([9955S](https://tasvideos.org/9955S)).
  - General TASVideos SMB1 forum: [Topic 1337](https://tasvideos.org/Forum/Topics/1337).
- **Speedrun.com guides and glossaries**:
  [General Game Mechanics (`pbl9d`)](https://www.speedrun.com/smb1/guides/pbl9d),
  [Useful Glitches (`09v5d`)](https://www.speedrun.com/smb1/guides/09v5d),
  [Any% Strategy (`frxdu`)](https://www.speedrun.com/smb1/guides/frxdu),
  [Lightning 4-2 Explanation (`elaz6`)](https://www.speedrun.com/smb1/guides/elaz6),
  [4-2 0 Blazit Guide (`iwf5g`)](https://www.speedrun.com/smb1/guides/iwf5g),
  [Versions (`v5oa1`)](https://www.speedrun.com/smb1/guides/v5oa1),
  [Flagpole Glitch PAL (`p51v6`)](https://www.speedrun.com/smb1/guides/p51v6),
  [Minus World Ending (`pqty4`)](https://www.speedrun.com/smb1/guides/pqty4).
- **Technical reverse-engineering & disassembly commentary**:
  doppelganger's SMB1 disassembly (`SMBDIS`, rendered at [6502disassembly.com](https://6502disassembly.com/nes-smb/SuperMarioBros.html)),
  [-7's SMB1 bugs and mechanics explained](https://negative-seven.github.io/smb1explained/),
  [SMBpedia Movement](https://simplistic6502.github.io/smb1_tll/smbpedia_movement.html),
  [MarioWiki: List of Super Mario Bros. glitches](https://www.mariowiki.com/List_of_Super_Mario_Bros._glitches),
  [NESdev: Tricky-to-emulate games](https://www.nesdev.org/wiki/Tricky-to-emulate_games).

Note on other branches requested: TASVideos has no separate "2 players" or non-rollover "lowest
score" publication for `Super Mario Bros.` (`gameId=1`). The [6555M / 9705S](https://tasvideos.org/9705S)
authors explain that beating the game with `000000` points requires rolling the score over past
`9,999,950` (a conventional lowest-score run ends at 400 points by waiting out the timer and was
not published). Two-player mode (Luigi via `Select`) is used in [7167M / 10297S](https://tasvideos.org/10297S)
specifically so `CurrentPlayer` (`$0753`) holds `1` instead of `0` during an FDS-only ACE jump.

---

## 1. Catalogue of known tricks and exploits

Versions are abbreviated **NTSC** (`Super Mario Bros. (W) [!]`, the target NROM cartridge),
**PAL** (`Super Mario Bros. (E) (REVA) [!]`), **FDS** (`Super Mario Bros. (1985)(Nintendo).fds`),
and **SMAS** (SNES *Super Mario All-Stars*). Variable names follow doppelganger's disassembly
([6502disassembly.com](https://6502disassembly.com/nes-smb/SuperMarioBros.html)).

### 1.1 Movement and physics tricks

| Trick | Player's view | Machine mechanism | Savings & use in 1715M | Versions |
|---|---|---|---|---|
| **Fast acceleration (L+R and backwards-jump)** | Reach max speed faster from standstill, pipe exit, or walljump by briefly facing opposite the travel direction (or holding Left+Right). | When `PlayerFacingDir` (`$0033`) `!= Player_MovingDir` (`$0045`), `FrictionAdderLow`/`High` (`[$E4,$98,$D0]`) is shifted left by 1 (doubled acceleration). Holding Left+Right copies bits 0–1 to `PlayerFacingDir = 3`, which never equals `Player_MovingDir` (`1` or `2`), giving permanent double acceleration and disabling skidding ([SMBpedia](https://simplistic6502.github.io/smb1_tll/smbpedia_movement.html); [-7](https://negative-seven.github.io/smb1explained/)). | Saves ~3–10 frames per acceleration; used at every level/room start and turnaround in 1715M (85 L+R frames total). | All (L+R requires non-standard pad/emulator; backwards-jump works on stock pad). |
| **L+R quick turnaround / braking** | Brake from running speed to walking/reverse speed much faster than normal skidding. | Setting `PlayerFacingDir = 3` guarantees `PlayerFacingDir != Player_MovingDir`, doubling deceleration regardless of direction and bypassing skid animation ([-7](https://negative-seven.github.io/smb1explained/); [TASVideos](https://tasvideos.org/GameResources/NES/SuperMarioBros)). | Saves 1 frame in 8-4 Room 3 in 1715M (the sole time save over [1330M](https://tasvideos.org/2362S); [2964S](https://tasvideos.org/2964S)). | NTSC, PAL, FDS (L+R). |
| **Subspeed manipulation / freezing** | Releasing directional inputs in midair or tapping Down+Right on a 1-frame landing freezes subspeed to hit faster acceleration thresholds or avoid scrolling on pipe entry. | `Player_X_MoveForce` (`$0705`) is not updated when no directional input is held in midair; Down+Right on ground counts as no direction ([SMBpedia](https://simplistic6502.github.io/smb1_tll/smbpedia_movement.html); [elaz6](https://www.speedrun.com/smb1/guides/elaz6)). | Saves subpixels/frames in tight segments (e.g. 4-2, 8-4); used throughout 1715M and warpless [3728M](https://tasvideos.org/5975S). | NTSC, PAL, FDS. |
| **Moonwalking (walking in place)** | Mario shakes in place (`+1`/`-1` speed) while scrolling the screen slowly forward without inputs. | On ground with L+R deceleration > 1 subpx/f², `Player_X_Speed` alternates `1, -1, 1, -1`; fractional position wraps from `0` to `240` (`-16`), oscillating X and nudging screen scroll ([TASVideos](https://tasvideos.org/GameResources/NES/SuperMarioBros); [-7](https://negative-seven.github.io/smb1explained/)). | Used in walkathon ([1332M](https://tasvideos.org/1332M)); not used for speed in 1715M. | NTSC, PAL, FDS (L+R). |
| **Walljump** | Jump off a vertical solid wall (brick, pipe, staircase) in midair. | With horizontal speed toward the wall (`>= 17` or `<= -17` subpx/f), Mario embeds `>= 1–2` px into a tile at a 16-px vertical boundary. Tile collision runs a floor check before/during wall ejection, setting `Player_State` (`$001D`) `= 0` for 1 frame so A initiates a jump ([TASVideos](https://tasvideos.org/GameResources/NES/SuperMarioBros); [-7](https://negative-seven.github.io/smb1explained/); [09v5d](https://www.speedrun.com/smb1/guides/09v5d)). | Used in 1715M in 8-2 (3 walljumps while timing BBG) and 8-4 Room 2 (pipe walljump, saving multiple seconds). | All. |
| **Double walljump** | Chain two walljumps on the same vertical wall using an L+R frame to stay embedded without fully clipping. | Same mechanism as walljump, preserving Y alignment and minimal embedding ([TASVideos](https://tasvideos.org/GameResources/NES/SuperMarioBros)). | Not used in 1715M; used in romhacks/specialized runs. | NTSC, PAL, FDS. |
| **Wall clips & wall ejection (brick/pipe/ceiling/floor clips)** | Embed Mario inside solid blocks (below a ceiling, below a floor/pipe, or into a bare wall) and ride wall ejection horizontally through the obstacle without scrolling the screen. | `ImpedePlayerMove` (`$DF4B`) zeroes `Player_X_Speed` (`$0057`), sets `SideCollisionTimer` (`$0785`) `= $10` (freezing screen scroll for 16 frames), and adds `+1` or `-1` pixel/frame to `Player_X_Position` (`$0086`) depending on collision side and facing/steering ([6502disassembly](https://6502disassembly.com/nes-smb/SuperMarioBros.html); [TASVideos](https://tasvideos.org/GameResources/NES/SuperMarioBros); [09v5d](https://www.speedrun.com/smb1/guides/09v5d)). Steering opposite the wall while airborne reverses ejection, pulling Mario deeper in; once embedded past the left edge, standing ejection pushes Mario rightward `+1` px/frame while `ScreenLeft_X_Pos` stays fixed. Big Mario can duck-jump directly into a wall/ceiling corner. | Used in 1715M in **1-2** (ceiling brick clip to reach Warp Zone) and **4-2** (bottom brick clip to push `relX` right for Wrong Warp). Saves multiple seconds/framerules. | NTSC, PAL, FDS (partially altered in SMAS). |
| **Off-screen wall climbing** | Wedge Mario between the left screen edge and a wall/hole to climb vertically or enter the wall. | Left-edge clamping (`KeepOnscr`, `$B013`) prevents Mario moving left offscreen while wall ejection/floor checks allow repeated jumps upward ([TASVideos](https://tasvideos.org/GameResources/NES/SuperMarioBros); [09v5d](https://www.speedrun.com/smb1/guides/09v5d)). | Not used in 1715M. | NTSC, PAL, FDS. |
| **Block bump / screen-position push (Fast / Lightning 4-2)** | Bump the left edge of a block/pipe backwards to shift Mario rightward relative to the screen (`+10` or `+11` px per bump). | `ImpedePlayerMove` sets `SideCollisionTimer = $10`, temporarily halting screen scrolling while Mario re-accelerates right (faster when facing left), advancing `Player_Rel_XPos` (`$03AD`) relative to `ScreenLeft_X_Pos` ([elaz6](https://www.speedrun.com/smb1/guides/elaz6); [3665M / 5862S](https://tasvideos.org/5862S)). | RTA equivalent of 4-2 clip; 1715M uses the faster 4-2 wall clip instead. | All. |
| **Low-gravity ("floating") Mario** | Walk off a ledge after starting a level or exiting a pipe without jumping first to fall at low gravity (`$28`). | Screen transitions set `VerticalForceDown` (`$070A`) to `$28`, and it is only overwritten when Mario jumps/swims (not on enemy bounces) ([SMBpedia](https://simplistic6502.github.io/smb1_tll/smbpedia_movement.html); [4444M / 7094S](https://tasvideos.org/7094S)). | Key to minimum A presses ([4444M](https://tasvideos.org/7094S)); not faster in 1715M. | All. |
| **Power-up midair jump / air running speed** | Jump again in midair (or gain `RunningTimer` in air) immediately after collecting a mushroom/fire flower. | Collecting a power-up shares code with death and sets `Player_State` (`$001D`) `= 0` for 1 frame after the transformation finishes, allowing a buffered jump or ground acceleration in midair ([-7](https://negative-seven.github.io/smb1explained/); [SMBpedia](https://simplistic6502.github.io/smb1_tll/smbpedia_movement.html); [3728M / 5975S](https://tasvideos.org/5975S)). | Saves 21 frames in 1-4 of warpless ([3728M](https://tasvideos.org/5975S)); not used in 1715M (no power-ups collected). | All. |
| **Ducking while swimming / falling** | Retain small-Mario hitbox while swimming or falling as Big Mario. | Holding Down before sliding off ground or starting a swim keeps crouch hitbox without resetting until landing without Down ([09v5d](https://www.speedrun.com/smb1/guides/09v5d); [3665M / 5862S](https://tasvideos.org/5862S)). | Used in warpless 2-2 ([3665M](https://tasvideos.org/5862S)); not used in 1715M (Small Mario). | All. |
| **Underground ground clip (enemy / Cheep-Cheep / lift / PAL fall)** | Clip downward into solid ground to jump from below floor level (enabling Full FPG or skipping jumps). | Bouncing off a Koopa, Cheep-Cheep, Bullet Bill, or lift at exact Y/subpixel coordinates embeds Mario inside the floor tiles so ejection/jumps move him horizontally underground. On **PAL**, the broken vertical speed cap (`SprObject_Y_Speed >= 2 && SprObject_Y_MoveForce >= $80` misses `Speed > 2 && MoveForce < $80`) lets Mario exceed terminal velocity and fall straight into the floor off a lift alone ([SMBpedia](https://simplistic6502.github.io/smb1_tll/smbpedia_movement.html); [6622M / 5617S](https://tasvideos.org/5617S); [3728M / 5975S](https://tasvideos.org/5975S); [4444M / 7094S](https://tasvideos.org/7094S)). | Saves 21–105 frames per level in warpless (2-1, 2-3, 3-2, 7-3) and 18 frames in PAL 1-2 ([6622M](https://tasvideos.org/5617S)); not used in NTSC 1715M. | NTSC/FDS (via enemy/lift); PAL (also via vertical speed cap). |
| **Springboard ceiling clip** | Clip upward through a solid ceiling after bouncing off a red springboard. | High upward speed (`-12` px/f when holding A on spring) skips ceiling collision checks ([4313M / 6913S](https://tasvideos.org/6913S); [SMBpedia](https://simplistic6502.github.io/smb1_tll/smbpedia_movement.html)). | Used in all-items 8-2 ([4313M](https://tasvideos.org/6913S)); not used in 1715M. | NTSC, PAL, FDS. |
| **Vertical speed cap bypass** | Exceed intended downward terminal velocity (`$04`/`$02` px/f) via subspeed manipulation. | Cap check requires both `Y_Speed >= cap` and `Y_MoveForce >= $80`; jumping over `$80` to `< $80` with higher integer speed bypasses the cap ([SMBpedia](https://simplistic6502.github.io/smb1_tll/smbpedia_movement.html)). | Useless for speed on NTSC; enables floor clips in PAL 1-2 ([6622M / 5617S](https://tasvideos.org/5617S)). | NTSC, PAL, FDS. |
| **Whirlpool horizontal boost** | Gain ~1–2 pixels in water levels with whirlpools by aligning entry/exit with the whirlpool center. | `CheckForWhirlpool` (`$B80A`) adds `+1` px (left half) or `-1` px (right half) directly to `Player_X_Position` every odd `FrameCounter` ([6502disassembly](https://6502disassembly.com/nes-smb/SuperMarioBros.html); [3665M / 5862S](https://tasvideos.org/5862S)). | Not enough for a frame in warpless 2-2; 1715M skips 2-2/7-2 (8-4 water has no whirlpool). | All. |
| **Sliding on one foot ("ice skating")** | Visual slide with Fiery Mario by holding B during level start / pipe exit jump. | Purely cosmetic animation quirk ([TASVideos](https://tasvideos.org/GameResources/NES/SuperMarioBros)). | Entertainment only in warpless/max-coins. | All. |

### 1.2 Level-end, flagpole, and routing tricks

| Trick | Player's view | Machine mechanism | Savings & use in 1715M | Versions |
|---|---|---|---|---|
| **Half Flagpole Glitch (FPG)** | Clip into the flagpole base block so Mario skips sliding down the flagpole and immediately walks to the castle (awarding 100 pts). | `FlagpoleSlide` (`GameEngineSubroutine == 4`) immediately exits to `EndOfLevel` (`5`) if `Player_Y_Position` (`$00CE`) `>= $A2`. Clipping into the base block lets Mario touch the flagpole shaft (low nybble of X in `6..9`) at `Y = $A4`, skipping the slide animation completely ([3665M / 5862S](https://tasvideos.org/5862S); [1022M / 1796S](https://tasvideos.org/1796S)). | Saves ~19 frames (1 framerule where aligned) over top-of-pole grab. Used in 1715M in **1-1**, **4-1**, and **8-1** (explicitly skipped in 8-3 to avoid 3 fireworks). | NTSC, PAL, FDS (fixed in SMAS). |
| **Full Flagpole Glitch (Bullet Bill Glitch / Shell Glitch / Ground-Clip FPG / Screen-Wrap FPG)** | Skip BOTH the flagpole slide AND the ~126-frame walk into the castle. | `EndOfLevel` (`GameEngineSubroutine == 5`, `StarFlagTaskControl == 0`) ends the castle walk as soon as Mario hits a solid tile on his right (normally a solid block inside the castle). If Mario touches the flagpole at `Y >= $A5`, he is deep enough inside the base block that the base block itself triggers the side collision on the very next frame, jumping `StarFlagTaskControl` (`$0746`) `0 -> 2` immediately ([3665M / 5862S](https://tasvideos.org/5862S); [09v5d](https://www.speedrun.com/smb1/guides/09v5d)). On NTSC, standard ground jumps cannot reach `Y >= $A5`, so Mario needs a Bullet Bill stomp (8-2, 5-1), shell/Koopa/Cheep-Cheep bounce or floor clip (warpless 2-1, 2-3, 3-1, 3-2, 6-2, 7-1, 7-3), or screen-wrap (`relX = 237..238`, 6-2 in [4313M](https://tasvideos.org/6913S)). On **PAL**, altered speeds allow Full FPG directly from a normal jump in every flagpole level ([6622M / 5617S](https://tasvideos.org/5617S); [p51v6](https://www.speedrun.com/smb1/guides/p51v6)). | Saves 42 frames (2 framerules) in **8-2** of 1715M via Bullet Bill Glitch ([1080M](https://tasvideos.org/1891S), [1330M](https://tasvideos.org/2362S)); up to 105 frames in warpless levels ([3728M](https://tasvideos.org/5975S)). | NTSC, FDS (needs enemy/clip/wrap); PAL (direct in every flagpole stage); fixed in SMAS. |
| **Standing inside vines / flagpole** | Pass through or stand inside the flagpole/vine tile without grabbing it. | `HandleClimbing` (`$DE2E`) only triggers climb/flagpole collision when the low nybble of X is `6, 7, 8, 9`, leaving a 12-pixel gap per tile; climbable tiles are excluded from floor and side collision ([-7](https://negative-seven.github.io/smb1explained/); [6502disassembly](https://6502disassembly.com/nes-smb/SuperMarioBros.html)). | Used in specialized setups (e.g., jumping over flagpole or passing behind it); not needed for speed in 1715M. | NTSC, PAL, FDS. |
| **Avoiding fireworks** | Deliberately delay touching the flagpole (or skip FPG) so the game timer's last digit is not `1`, `3`, or `6`. | When `StarFlagTaskControl` reaches `3`, `1`/`3`/`6` remaining-time last digits spawn 1/3/6 fireworks (~21 frames each; 1 firework often costs only 1 frame because the next phase starts when the last firework launches, while 3 or 6 cost 2+ framerules) ([TASVideos](https://tasvideos.org/GameResources/NES/SuperMarioBros); [3665M / 5862S](https://tasvideos.org/5862S)). | Used in **8-3** of 1715M (skips FPG to finish at `244` instead of `243`, avoiding 3 fireworks). | NTSC, PAL, FDS (SMB2J uses coin-digit match). |
| **Wrong Warp (Alternate Pipe Glitch)** | Enter a pipe and arrive at the destination of a *different* pipe or vine on the same level (earlier or later). | The engine stores only **one** global pipe/vine destination (`AreaPointer` `$0750` + `EntrancePage` `$0751` / `AltEntranceControl` `$0752`) updated as the screen scrolls past area-data room-change objects. Pushing Mario far right on screen (via wall clip, block bumps, or vine teleport) keeps the *previous* destination loaded when reaching a later pipe (e.g. **4-2**: entering the bonus pipe before the coin-room destination loads sends Mario to the vine's Warp Zone `$2F`, skipping the vine completely; also enables infinite coin loops in 4-2 and 6-2 in [2977M](https://tasvideos.org/4834S)). Scrolling past an earlier pipe and running back left loads the *next* pipe's destination into the earlier pipe (e.g. **8-4 Room 3**: scrolling to `scrX = $0D11` loads `$02` water room, then turning back to enter the earlier pipe) ([TASVideos](https://tasvideos.org/GameResources/NES/SuperMarioBros); [09v5d](https://www.speedrun.com/smb1/guides/09v5d)). | Crucial in 1715M: **4-2** (skips vine -> saves multiple seconds) and **8-4 Room 3** (skips lava-pit pipe -> saves ~1+ second). | All (NTSC, PAL, FDS, SMAS). |
| **Vine teleporting glitch (edge & L+R)** | Touch a vine near the left edge (or while holding L+R) to teleport horizontally across the screen. | `SetVXPl` (`$DEA1`) computes `Player_X_Position = (col << 4) + ClimbXPosAdder-1,y` indexed by `Y = PlayerFacingDir` (`$0033`). Intended `Y ∈ {1,2}` reads `$F9, $07`. Pressing L+R on a vine flips bits 0–1 to `Y = 0` (or enters with `Y = 3`), reading out-of-bounds ROM bytes `$DE24 = $8A` (`+138` px) or `$DE27 = $FF` (`-1` px), and for page-column 0 (`$06 == 0`) reads `ClimbPLocAdder-1,y` out of bounds (`$DE26 = $07` or `$DE29 = $18`), which `KeepOnscr` clamps to the extreme left/right screen edge (up to ~240 px jump in 1 frame!) ([-7](https://negative-seven.github.io/smb1explained/); [6502disassembly](https://6502disassembly.com/nes-smb/SuperMarioBros.html); [3665M / 5862S](https://tasvideos.org/5862S)). | Used in warpless 6-2 ([3728M](https://tasvideos.org/5975S)) and max coins 3-1 ([2977M](https://tasvideos.org/4834S)); slower than 4-2 wall clip in 1715M. | NTSC, PAL, FDS. |
| **Minus World (`World -1`)** | Clip through the brick wall at the end of 1-2 and enter the Warp Zone pipe before the Warp Zone scroll trigger loads, warping to `World 36-1` (displayed as ` -1`). | `WarpZoneObject` hasn't initialized the 3 pipe destination worlds (`WarpZoneControl` / `$06D6` defaults to tile `$24` = blank = decimal 36) because the screen hasn't scrolled to the Warp Zone trigger. On **NTSC/PAL**, World 36-1 loads an uncompletable looping copy of 2-2 (dead end). On **FDS**, out-of-bounds level tables load completable stages (`-1` underwater 1-3, `-2` 7-3, `-3` underground 4-4) whose completion ends the game and unlocks Second Quest ([TASVideos](https://tasvideos.org/GameResources/NES/SuperMarioBros); [09v5d](https://www.speedrun.com/smb1/guides/09v5d); [1365M](https://tasvideos.org/2426S)). | Dead end on NTSC; fastest completion on FDS ([1365M](https://tasvideos.org/2426S), 9,893 frames) and gateway to FDS ACE ([7167M](https://tasvideos.org/10297S)). | NTSC/PAL (uncompletable loop); FDS (completable ending). |
| **Broken warp zone scroll stop** | Screen briefly jitters instead of staying locked before 1-2 / 4-2 warp zones. | Warp zone object `#34` tests `(Player_Y_Position & Player_Y_HighPos) == 0` instead of `OR`, unlocking scroll on any even Y pixel ([-7](https://negative-seven.github.io/smb1explained/)). | Minor camera behavior; does not enable an extra skip. | NTSC, PAL, FDS. |
| **Castle 32-frame rule & scroll-aligned Bowser walk** | Castle bridge collapse / victory walk duration varies by up to 31 frames (bridge) or 2 frames (scroll alignment) depending on when Bowser loaded and `ScreenLeft_X_Pos`. | `BridgeCollapse` (`$CFEC`) decrements `BowserFeetCounter` (`$0364`) before collapsing bridge tiles, and `PlayerVictoryWalk` (`$83BD`) scrolls at 1.5 px/f (`ScrollFractional += $80`) to `DestinationPageLoc` ([2676M / 4409S](https://tasvideos.org/4409S); [3665M / 5862S](https://tasvideos.org/5862S); [6502disassembly](https://6502disassembly.com/nes-smb/SuperMarioBros.html)). | Relevant to castles 1-4..7-4 in warpless/walkathon; **irrelevant in warps** because 8-4 ends the clock on touching the axe (`$0770 == 2`). | NTSC, PAL, FDS. |

### 1.3 Enemy, hitbox, and combat tricks

| Trick | Player's view | Machine mechanism | Savings & use in 1715M | Versions |
|---|---|---|---|---|
| **Every-other-frame enemy hitboxes & start-frame parity** | Run/jump through Piranha Plants, Bowser flames, or hammers without taking damage; exact stomp windows depend on frame parity. | Player-to-enemy collision is checked only on alternating frames (and ducking on the second frame prevents taking damage); Firebars are an exception and check distance every frame ([TASVideos](https://tasvideos.org/GameResources/NES/SuperMarioBros); [3665M / 5862S](https://tasvideos.org/5862S); [pbl9d](https://www.speedrun.com/smb1/guides/pbl9d)). | Used throughout 1715M (e.g., jumping through Piranha Plants, Hammer Bros hammers, Bowser flames). | NTSC, PAL, FDS. |
| **Lip jumps & pipe entry through Piranha Plant** | Stand/jump on the 1–2 px outer lip of a pipe with a plant, or hold Down early to enter a pipe safely through a rising plant. | Pipe collision width exceeds Piranha Plant hitbox; pipe entry triggers before fatal enemy check on matching frames ([TASVideos](https://tasvideos.org/GameResources/NES/SuperMarioBros); [pbl9d](https://www.speedrun.com/smb1/guides/pbl9d)). | Used in 1715M (e.g. 1-2, 4-2, 8-4 pipes). | All. |
| **Stomping from below / moustache stomp / high Paratroopa bounce** | Kill an enemy by touching its bottom while moving downward (`Y_Speed >= 1`), or bounce high off airborne Paratroopas even while rising. | Stomp vs hurt checks `Player_Y_Speed` sign/threshold rather than relative vertical overlap; Paratroopas have a special top-contact branch ([TASVideos](https://tasvideos.org/GameResources/NES/SuperMarioBros); [3665M / 5862S](https://tasvideos.org/5862S)). | Used in warpless/ABC/1715M enemy hops. | All. |
| **5-enemy sprite cap / enemy despawning & Double Bullet Bills** | Prevent enemies, platforms, Piranha Plants, or even Bowser (SMB2J 4-4) from spawning by keeping all 5 enemy slots (`$0F..$13`) occupied; or force a Bullet Bill into slot 5 (power-up slot). | Only 5 normal enemy slots exist (`0..4`); living/dying enemies, platforms, vines, and the flagpole flag all consume slots. Bullet cannons check slots `0..2` ([pbl9d](https://www.speedrun.com/smb1/guides/pbl9d); [3728M / 5975S](https://tasvideos.org/5975S)). | Used in 1715M (8-1/8-2 enemy slot management for Bullet Bill cannon timers; 8-4 Room 1 Piranha Plant vanish). | NTSC, PAL, FDS. |
| **Inherited enemy-slot state (uninitialized hitbox / Y-speed / Y-subpixel / Firebar angle)** | Shoot Piranha Plants, Bullet Bills, or Bowser flames on their 1st spawn frame at a *previous* enemy's position; make a Paratroopa sink into the floor and fly backwards; control moving platform Y-subpixel or 6-4 Firebar starting angle via earlier enemies in that slot. | Spawning code does not clear all fields of the reused enemy slot (`EnemyBoundingBoxCoord`, `EnemyOffscrBitsMasked`, `Enemy_Y_Speed`, Y-subpixel, Firebar angle). First-frame fireball hits use stale bounding boxes ([-7](https://negative-seven.github.io/smb1explained/); [3665M / 5862S](https://tasvideos.org/5862S); [3728M / 5975S](https://tasvideos.org/5975S)). | Huge impact on **S1** (enemy slots carry hidden cross-screen state!). Used in warpless 2-1, 3-3, 4-4, 6-4, max coins 8-4; not needed for speed in 1715M. | NTSC, PAL, FDS. |
| **Enemy change bug (Spiny -> Koopa)** | Hitting a Spiny/enemy from underneath near the left edge of the screen transforms it into a Green or Red Koopa. | `ChkToStunEnemies` runs twice on block hits; the second call compares the enemy's screen X coordinate (`9, 13, 14, 15, 16`) instead of its ID against Paratroopa IDs and ANDs with `1` ([-7](https://negative-seven.github.io/smb1explained/); [4444M / 7094S](https://tasvideos.org/7094S)). | Used in ABC 4-1 ([4444M](https://tasvideos.org/7094S)); not faster in 1715M. | NTSC, PAL, FDS. |
| **Vertical screen wrap ("parallel universe" stomp/item grab)** | Stomp an underground Koopa or grab a fallen power-up by jumping *above* the top of the screen. | Enemy/item hitbox collision checks only 8-bit `Y_Position` (`$00CE` vs `$00CF,x`), ignoring `Y_HighPos` (`$00B5`), so hitboxes repeat every 256 vertical pixels ([4444M / 7094S](https://tasvideos.org/7094S); [MarioWiki](https://www.mariowiki.com/List_of_Super_Mario_Bros._glitches)). | Used in ABC 1-2 ([4444M](https://tasvideos.org/7094S)); not faster in 1715M. | NTSC, PAL, FDS. |
| **Koopa / Buzzy Beetle walking in midair (underground)** | Stomp a falling shell in the bottom two tile rows so it stops falling and walks horizontally through solid ground/air. | Shell vertical movement stops at bottom screen rows, allowing horizontal walking through tiles ([TASVideos](https://tasvideos.org/GameResources/NES/SuperMarioBros); [4444M / 7094S](https://tasvideos.org/7094S)). | Used extensively in ABC ([4444M](https://tasvideos.org/7094S)); not faster in 1715M. | NTSC, PAL, FDS. |
| **Double-damage Bowser fireball & L+R double-speed fireballs** | Kill Bowser in 3–4 fireballs instead of 5 (hitting both of Bowser's enemy slots in one frame); shoot fireballs left at 2× speed via L+R (`PlayerFacingDir = 3` OOB fireball speed lookup). | Bowser occupies 2 enemy slots; L+R sets `PlayerFacingDir = 3`, indexing past the 2-entry fireball X speed table ([-7](https://negative-seven.github.io/smb1explained/); [3665M / 5862S](https://tasvideos.org/5862S); [TASVideos](https://tasvideos.org/GameResources/NES/SuperMarioBros)). | Used in warpless/all-items to avoid lag and save time on castles 1-4..7-4; 1715M has no Fire Flower. | NTSC, PAL, FDS. |
| **Small Fiery Mario (size/status desync)** | Hit Bowser and the axe on the same frame as Big/Fire Mario to desync sprite size from power-up state. | Damage sets `PlayerStatus` (`$0756`) `= 0` immediately, but flipping `PlayerSize` (`$0754`) is delayed until `TimerControl` (`$0747`) reaches `$F0`. Touching the axe switches `OperMode` to `2`, skipping the flip; subsequent power-ups XOR `PlayerSize` with 1 ([-7](https://negative-seven.github.io/smb1explained/); [TASVideos](https://tasvideos.org/GameResources/NES/SuperMarioBros)). | Used in Small Fire Warpless categories; not used in 1715M. | NTSC, PAL, FDS (fixed in SMAS). |
| **6-frame shell stomp loop & 21-frame coin-brick timer** | Farm up to 327.3 pts/frame to roll score to `000000`, or time first coin-brick hit to `IntervalTimerControl` for 16 coins per brick. | `BrickCoinTimer` (`$079D`) is an interval timer clocked by `$077F` ([2977M / 4834S](https://tasvideos.org/4834S)); shell stomp combo resets on a 6-frame cadence ([6555M / 9705S](https://tasvideos.org/9705S)). | Score/coin categories only; irrelevant to fastest completion. | NTSC, PAL, FDS. |

### 1.4 Memory corruption and arbitrary code execution (ACE)

| Trick / Exploit | Player's view | Machine mechanism | Applicability to target cartridge & theorem | Versions |
|---|---|---|---|---|
| **VRAM buffer overflow (`$0300 -> $0444`)** | Triggering many score/coin/block/palette updates while scrolling right overflows `VRAM_Buffer1` into `VRAM_Buffer2` and then into `$0363–$0444`, causing garbled HUD tiles, Sprite-0 softlock, or `BowserGfxFlag` corruption (drawing all sprites as Bowser). | `VRAM_Buffer1` (`$0301–$033F`, 63 bytes) and `VRAM_Buffer2` (`$0341–$0362`, 35 bytes) sit adjacent in RAM. `VRAM_Buffer2` (tile column draws) has priority over `VRAM_Buffer1`, so scrolling lets `VRAM_Buffer1` accumulate >63 bytes across frames, overwriting `VRAM_Buffer2_Offset` (`$0340`) and then `$0363–$0444` (graphics tables and `FirebarSpinSpeed`). Overwriting the HUD coin tile prevents Sprite 0 hit, hanging NMI forever ([-7](https://negative-seven.github.io/smb1explained/)). | **Works on NTSC NROM from power-on RAM `$00` without Reset!** Does not reach `$075F`/`$0770` or PC, so no known speedup — **but directly attacks S1** (VRAM buffers cannot be abstracted as dead graphics state without bounding offsets!). | NTSC, PAL, FDS. |
| **`DuplicateEnemyObj` out-of-bounds write (`$000F+`)** | Spawning a 2-slot enemy (Long Firebar or Bowser) when all 5 enemy slots are full scans past `Enemy_Flag` (`$000F–$0013`) and writes `$80–$84` into the first zero byte in zero page (`$0014+`, including `Enemy_ID` `$0016–$001A` and `Player_State` `$001D`). | `DuplicateEnemyObj` (`$C575`) loops `iny; lda Enemy_Flag,y; bne FSLoop` with **no upper bound check** ([6502disassembly](https://6502disassembly.com/nes-smb/SuperMarioBros.html)). Writing `$84` to `Player_State` (`$001D`) indexes past `PlayerMovementSubs` jump table and jumps PC to `$2060` (PPUCTRL mirror), executing PPU open bus / `$2004` OAMDATA! | **Code exists in NTSC NROM**, but **no known trigger on NTSC NROM** reaches ACE: (1) FDS [7167M](https://tasvideos.org/10297S) needs FDS Minus World `-1` (multiple Bowsers + Second Quest Buzzy Beetle; NTSC `-1` is looping 2-2); (2) FDS writes `$08` (`PHP`) to `$9C9D` via unofficial `SHY $9C9C,X` in **writable FDS PRG-RAM** — on NROM `$9C9D` is read-only PRG-ROM! Still, **any proof must prove `DuplicateEnemyObj` never overflows on NTSC NROM**. | Code in NTSC/PAL/FDS; ACE only demonstrated on **FDS** ([7167M](https://tasvideos.org/10297S)). |
| **Cartridge-swap ACE (`6012M`, World `N` -> Object `$C9` -> Open Bus `$53AE` -> `$1181`)** | Start SMB1 in World `N` (world 23), kill Bowser in `N-2` with fireballs -> game executes custom payload in stack RAM (`$1181` = mirror of `$0181`), plays *Bad Apple!!* via 5.8M subframe controller reads, then writes 8-4 axe RAM to finish in `04:52.65` (axe at frame 17,656 from SMB3 boot). | Pre-populates RAM via a 47-frame SMB3 ACE + hot cartridge swap so `$07FF = $A5` and valid high-score digits make SMB1 take the warm-boot path (`$8029`), preserving `$07FD = $16` (World `N` via A+Start) and preserving `$0160–$01FF` (never cleared by `InitializeMemory` `$90CC`). Killing Bowser in World `N` reads past the 8-entry Bowser disguise table -> enemy ID `$C9` -> OOB jump table -> `$D007` -> increments `OperMode_Task` (`$0772`) to `4` -> OOB jump to unmapped `$53AE` -> open bus executes unofficial `$53` (`SRE ($53),Y`) on `$000A` (`$80 -> $40`) -> executes `$40` (`RTI`) -> jumps to `$1181` ([6012M / 8991S](https://tasvideos.org/8991S)). | **Excluded by `Power-on RAM = all $00` (and single cartridge)** — see §3.2 for an error in [optimality.md](optimality.md) attributing 6012M to mid-frame Reset! | NTSC cartridge (requires pre-populated RAM / cart swap from another game). |

---

## 2. Measurement of `1715M` in the console RAM trace

All measurements below were taken directly from the `ratnes` RAM trace of [TASVideos 1715M](https://tasvideos.org/1715M)
(`format: ramtrace-1`, 17,868 records of 2,048 bytes sampled at the end of `Nes::run_frame` — start
of vblank, scanline 241, dot 1, before NMI — with `power_on.ram = fill:00`, `region = ntsc`,
`alignment = 0`) paired with `1715.pad` (`17,867` input lines, `RLDUTSBA` per port).

- **Start frame**: Frame `40` is the first (and only) frame with Start held (`....T...|........`).
  Controller 2 and Select are never pressed (`[]`).
- **End frame**: Frame `17,865` is the first frame whose end state has `$0770 == 2` (`OperMode == Victory`)
  and `$075F == 7` (`WorldNumber == 7`, i.e., World 8).
- **Clock duration (both ends inclusive)**: `17,865 - 40 + 1 = 17,826` frames.
- **Built-in area-load lag frames**: Exactly `19` frames in the entire run fail to advance
  `FrameCounter` (`$0009`), `PseudoRandomBitReg` (`$07A7–$07AD`), and `IntervalTimerControl` (`$077F`):
  frames `5, 6` (boot init) and the `17` frames immediately following every `OperMode_Task` `0 -> 1`
  screen initialization (`42, 612, 926, 1944, 2443, 3814, 6042, 6541, 7220, 7771, 10813, 12956, 15057, 15795, 16232, 16597, 17467`),
  because `InitScreen` (`$858B`) calls `InitializeNameTables` (`$8E19`), which overruns one VBlank.
  **Zero gameplay lag frames** occur in `1715M`.

### 2.1 Level-by-level timing and frame-rule slack in `1715M`

Every level begins active loading (`OperMode_Task == 2`) at the exact same interval-timer phase
`IntervalTimerControl ($077F) == 4` (after `ScreenTimer` `$07A0` counts down from `7` to `0` on
`$077F` wraps `0 -> 20`). Slack is the number of frames later the level could have finished while
still catching the same 21-frame bus; shortfall is `21 - slack` (frames needed to catch the previous bus).

| Segment | Frames (`task=0`..end) | Play start (`eng=8`) | Key tricks measured | Wait trigger & `$077F` at trigger | Slack / Shortfall (frames) |
|---|---:|---:|---|---|---|
| **Title -> 1-1** | `40..190` (`151`f) | `194` | Start pressed on `f=40` (`$077F=7`) — optimal phase | `f=48`: `$07A0=7` set at `$077F=0` -> decrements on `f=49` | **0f wasted** (theoretical min; `f=33` wastes 7f) |
| **1-1** | `191..1941` | `194` | L+R fast accel (`f=195`), bonus pipe (`f=610..950`), **Half FPG** (`f=1286`, `Y=$A4`, timer `370`) | `f=1815`: `$0746=4`, `$0796=6` set at `$077F=20` (1f after `f=1814` `$077F=0`!) | `20`f slack / **1f shortfall** |
| **1-2 -> 4-1** | `1942..3811` | `2484` | L+R fast accel, **ceiling wall clip** (`f=3569..3583`), Warp Zone pipe (`f=3764`, `$06D6=4`) | `f=3820`: `$07A0=7` set at `$077F=13` | `13`f slack / `8`f shortfall |
| **4-1** | `3812..6039` | `3979` | L+R fast accel (`f=3980`), **Half FPG** (`f=5422`, `Y=$A4`, timer `340`) | `f=5921`: `$0746=4`, `$0796=6` set at `$077F=12` | `12`f slack / `9`f shortfall |
| **4-2 -> 8-1** | `6040..7768` | `6582` | L+R fast accel, **bottom wall clip** (`f=6784..6801`), **Wrong Warp** pipe (`f=7170..7218`, `$0750=$2F`), Warp Zone pipe (`f=7721`, `$06D6=6`) | `f=7777`: `$07A0=7` set at `$077F=8` | `8`f slack / `13`f shortfall (`2`f w/ top clip) |
| **8-1** | `7769..10810` | `7931` | L+R fast accel (`f=7932`), **Half FPG** (`f=10342`, `Y=$A4`, timer `200`) | `f=10701`: `$0746=4`, `$0796=6` set at `$077F=3` | **`3`f slack** / `18`f shortfall |
| **8-2** | `10811..12953` | `10977` | L+R fast accel, 3 walljumps (`f=12338,12360,12382`), **Bullet Bill Glitch / Full FPG** (`f=12469..12474`, `Y=$A5`, timer `338`) | `f=12845`: `$0746=4`, `$0799=6` set at `$077F=2` | **`2`f slack** / `19`f shortfall |
| **8-3** | `12954..15054` | `13120` | L+R fast accel (`f=13121`), **FPG skipped** to avoid 3 fireworks (normal top grab `f=14487`, `Y=$11`, timer `244`) | `f=14937`: `$0746=4`, `$0796=6` set at `$077F=11` | `11`f slack / `10`f shortfall |
| **8-4** | `15055..17865` | `15221` | Room 1 loop-back (`f=15739`), Room 2 **walljump** (`f=16161..16162`), Room 3 **Wrong Warp + L+R turnaround** (`f=16505..16547`), Room 4 L+R swim, Room 5 full-speed Bowser/axe (`f=17865`) | Ends on axe (`$0770=2, $075F=7`), no frame-rule wait | Every frame counts (`2,811`f total) |

### 2.2 Per-trick trace verification

1. **Title-screen Start phase (`f=40`)**: At `f=33`, the title screen is already interactive (`$0770=0, $0772=3, $000E=8, $077F=14`), but `1715M` holds Start on `f=40` (`$077F=7`). After `InitScreen` (including its 1-frame overrun at `f=42` where `$077F` holds at `6`), `ScreenTimer` (`$07A0`) is set to `7` on `f=48` at the exact frame `$077F == 0`, so it decrements to `6` on `f=49` (`$077F=20`). Pressing Start on `f=33` instead still yields `ScreenTimer=6` on `f=49`, costing 7 extra frames on a Start-to-axe clock; pressing on `f=41` misses the `f=48` wrap and costs 20 extra frames.
2. **L+R Fast Acceleration (85 frames total)**: E.g., 1-1 start (`f=195..212`): holding `RL` on `f=195` sets `PlayerFacingDir ($0033) = 3` and `Player_MovingDir ($0045) = 1`; jumping on `f=196` (`R+A`) preserves `face=3` in midair, advancing `Player_X_Speed ($0057)` by `+1.19` subpx/f (`+1, +2, +3, +4, +5, +7, ..., +21` by `f=212`, reaching max `+40` at `f=226`). Used similarly at every room start (`4-1 f=3980`, `8-1 f=7932`, `8-2 f=10978`, `8-3 f=13121`, `8-4 f=15222, 16173..16179, 16718..16746, 17588`).
3. **Half Flagpole Glitch (1-1 `f=1286`, 4-1 `f=5422`, 8-1 `f=10342`)**: In all three levels, Mario clips into the flagpole base block for 2–3 frames of wall ejection (`f=1281..1283` in 1-1, `f=5417..5419` in 4-1, `f=10337..10339` in 8-1: `dx = +1, +1, -1` with `spd = 0`), then jumps inside the block (`f=1284` in 1-1) so `GameEngineSubroutine ($000E)` transitions directly `8 -> 5` (`EndOfLevel`, completely bypassing `4` `FlagpoleSlide`) at `Player_Y_Position ($00CE) == $A4` (`X` snaps `+3` px on contact).
   - *Frame-rule check*: In **8-1**, slack is only `3` frames (`$077F = 3` at `f=10701`), and a normal flagpole slide costs ~19+ net frames -> Half FPG **definitely saves 1 framerule (21 frames)** in 8-1. In **4-1** (slack `12`f), skipping Half FPG would lose `~7` frames past `$077F=0` -> **saves 1 framerule** in 4-1. In **1-1** (slack `20`f, 1f shortfall), skipping Half FPG (~19f slower) is right on the 20-frame boundary (and Half FPG fails by 1 single frame to beat the earlier bus at `f=1814`).
4. **1-2 Ceiling Wall Clip (`f=3569..3583`)**: Jumping into the ceiling bricks facing left (`face=2, mdir=2`) at `f=3569` (`X=0A74, Y=$36, spd=0`) and tapping `RL` on `f=3570` engages wall ejection (`dx = +1` px/frame while `spd = 0` and `scrX` stays frozen at `0A03`), pulling Mario from `X=0A74` (`relX=113`) to `X=0A7E` (`relX=123`) over 14 frames with two 1-frame `A` hops (`f=3577, 3581`), placing him onto the ceiling run to the Warp Zone (`f=3764`).
5. **4-2 Bottom Wall Clip & Wrong Warp (`f=6730..7218`)**: At `f=6730`, scrolling loads the vine's Warp Zone destination into `AreaPointer ($0750) = $2F`. At `f=6784..6801`, Mario clips into the bottom brick wall (`spd=0, scrX=0165` frozen), riding `+1` px/frame wall ejection (`01D6 -> 01E1`, `relX: 113 -> 124`) with two `A` hops (`f=6791, 6795`). He then reaches the bonus pipe at `X=0544` with `scrX=04C0` (`relX=132`, 20 px right of normal `112`), preventing the screen from loading the coin-room `AreaPointer`. Entering the pipe at `spd=+15, face=3` (`f=7170..7218`) does not scroll the screen, so `$0750` stays `$2F` and warps straight to the Warp Zone room!
   - *Frame-rule check*: 4-2 enters World 8 with `8` frames slack (`13` frames short of the earlier rule). HappyLee noted ([2964S](https://tasvideos.org/2964S)) that the faster top-brick clip is still 2 frames short of the next 21-frame boundary — consistent with top clip saving ~11 frames out of the 13 needed.
6. **8-2 Bullet Bill Glitch / Full Flagpole Glitch (`f=12222..12474`)**:
   - The cannon at `0B:F0` spawns the Bullet Bill (`Enemy_ID = $33`, slot 0) at `f=12222` when Mario is at `0C:1D` (`$2D = 45` px past the cannon, just 2 frames after Mario cleared its `±$28 = ±40` px exclusion zone at `f=12220`).
   - Because the Bullet Bill flies at `1.5` px/frame (`$18` subpx/f) while Mario runs at `2.5` px/frame, Mario burns ~140 frames around the staircase (including 3 walljumps at `f=12338, 12360, 12382`) waiting for the bullet to reach `0D:62`.
   - At `f=12469`, Mario stomps the Bullet Bill (`0D:6C, Y=$AD -> yspd = -3`), rises into the flagpole base block, and on `f=12473` snaps **`+6` pixels** (`0D:73 -> 0D:79`) onto the flagpole at **`Y = $A5`** (`eng: 8 -> 5`, skipping `eng=4`).
   - On the very next frame (`f=12474`), wall ejection pushes Mario left (`0D:79 -> 0D:78`), triggering castle-door collision and jumping `StarFlagTaskControl ($0746)` directly `0 -> 2` (skipping the entire ~126-frame walk to the castle!).
   - *Frame-rule check*: `sf=4` starts at `f=12845` with **`$077F = 2`** (only 2 frames slack; 19 frames short of the previous rule). This confirms the notes of [1080M](https://tasvideos.org/1891S) and [1330M](https://tasvideos.org/2362S): BBG saves **2 framerules (42 frames)** over Half FPG (`~126` frames saved minus ~84 net frames spent waiting for the bullet), and [1330M](https://tasvideos.org/2362S)'s 21-frame improvement over [1080M](https://tasvideos.org/1891S) barely clears the boundary with 2 frames to spare.
7. **8-3 Fireworks Avoidance (`f=14487..15054`)**: Touches the top of the flagpole normally (`f=14487, Y=$11, eng=4` for 61 frames, castle walk 112 frames) with timer `244` (0 fireworks), leaving `11` frames slack. Doing Half FPG would hit timer `243` (3 fireworks = +42+ frames) as noted in [1022M](https://tasvideos.org/1796S).
8. **8-4 Room-by-Room (`f=15221..17865`)**:
   - *Room 1 (`f=15221..15745`)*: L+R fast accel, then constant `+40` speed. At **`f=15739`**, while jumping onto the first pipe at `X=05:02`, `ExecGameLoopback` (`$C08C`) subtracts **4 pages (`-1024` px)** from both `Player_PageLoc` and `ScreenLeft_PageLoc` (`X: 0502 -> 0105`, `scrX: 0492 -> 0095`, `dx = dsx = -1021` in one frame!).
   - *Room 2 (`f=15817..16182`)*: Walljump off the tall pipe (`f=16161` `X=0973, Y=$60, spd: 38->0, st=0`; `f=16162` `X=0972, yspd=-5` facing left for double right acceleration), followed by 7 frames of L+R (`f=16173..16179`) to enter the pipe at `f=16182`.
   - *Room 3 (`f=16255..16547`)*: **Wrong Warp + L+R Turnaround** (the 1-frame save of `1715M` over `1330M`, [2964S](https://tasvideos.org/2964S)). At `f=16513`, Mario reaches `X=0D81, scrX=0D11`, updating `AreaPointer ($0750)` from `$65` to `$02` (Room 4 water). Holding Left with `face=3` brakes at double rate (`+15 -> 0` at `f=16514`, `-24` at `f=16529`), then taps `R` (`f=16531`) to set `face=1` while moving left (`mdir=2`), accelerating to `-40` by `f=16539` and entering the earlier pipe at `0D4C` on `f=16547`.
   - *Room 4 (`f=16717..17413`)*: L+R fast accel underwater (`f=16718..16746`, `spd: 0 -> +24`), then constant `+24` max swimming speed with zero ground slowdowns.
   - *Room 5 (`f=17588..17865`)*: L+R fast accel (`f=17588`), then constant `+40` speed straight over Hammer Bro, Podoboo, and Bowser to touch the axe at `X=12:C5, Y=$6E` on `f=17865` (`$0770 = 2, $075F = 7`).

**Global kinematic extremes measured in `1715M`** (during normal gameplay `$0770=1, $0772=3, $000E=8`):
- `Player_X` delta per frame: `max = +3` px (regular `+40` running), `min = -1021` px (`f=15739` castle loopback); excluding loopback, `min = -3` px; on `eng=8 -> 5` flagpole contact (`f=12473`), `+6` px snap.
- `ScreenLeft_X` delta per frame: `max = +3` px, `min = -1021` px (`f=15739` castle loopback).
- `Player_X_Speed` (`$0057`): `[-40, +40]` subpx/f; max single-frame speed drop `40 -> 0` (`f=1280`, wall bonk).

---

## 3. Holding `docs/optimality.md` against the list

### 3.1 Progress per step and screen monotonicity (S5)

[optimality.md](optimality.md) S5 hypothesizes: *"Progress is bounded: the screen scrolls right
only, at a bounded rate"*, and `lift-common.md` states as believed that `$071A:$071C` *"never
decreases within an area"*. **Multiple real mechanisms attack naive versions of S5:**

1. **Castle maze loopback (`ExecGameLoopback`, `$C08C`)**: In castle mazes (4-4, 7-4, 8-4),
   crossing a failed loop check — and **even on the intended optimal route in 8-4 Room 1**
   (measured at `f=15739` in `1715M`) — subtracts 4 pages (`-1024` px) from `Player_PageLoc`,
   `ScreenLeft_PageLoc`, `ScreenRight_PageLoc`, `CurrentPageLoc`, and `AreaObjectPageLoc` *within
   the same area*. Thus `$071A:$071C` **can decrease** within an area (always backward, which helps
   a lower bound on reaching the end, except in 8-4 Room 1 where the target pipe is *after* the
   `-4` page shift and must be modelled cleanly).
2. **Vine teleport with Left+Right (`SetVXPl`, `$DEA1`)**: Because the theorem allows all 256
   button combinations including Left+Right, touching any vine with `PlayerFacingDir ∈ {0, 3}`
   reads out-of-bounds ROM bytes (`$DE24 = $8A` = `+138` px; `$DE27 = $FF` = `+255` mod 256; and
   at page-column 0 adds `$07` or `$18` pages before `KeepOnscr` clamps Mario to the screen edge).
   This moves `Player_X_Position` by **up to ~240 pixels in a single step** (within the current
   screen). Importantly, `ScrollScreen` (`$AFC4`) still scrolls `ScreenLeft_X_Pos` only by
   `Player_X_Scroll` (`$06FF`, derived from Mario's movement speed/platform scroll, NOT from direct
   `Player_X_Position` writes!), so **screen scroll per step does NOT jump by 240 px**, though
   Mario jumping to the right edge of the screen changes when `Player_Pos_ForScroll >= $70` and
   changes `AreaPointer` / pipe reachability!
3. **Wall ejection (`ImpedePlayerMove`, `$DF4B`)**: Moves `Player_X_Position` by `±1` px/step even
   when `Player_X_Speed == 0` (and freezes `ScreenLeft_X_Pos` for 16 frames via `SideCollisionTimer`).
   It never exceeds regular running speed (`2.5` px/step), so a screen-progress bound survives it,
   **except** it lets Mario pass through solid walls (1-2 ceiling, 4-2 bricks, flagpole base block)
   and push `relX` up to the right edge of the screen to trigger Wrong Warps and Full FPG!
4. **Flagpole snap (`PutPlayerOnVine`, `$DE88`)**: Snaps `Player_X_Position` to `(col << 4) ± 7`
   in 1 step (`+6` px measured at `f=12473` in 1715M), only on entering climb/flagpole state.
5. **Whirlpool (`$B80A`) and Horizontal Moving Platforms (`$D614`)**: Add `±1` px every 2nd frame
   (whirlpool) or platform velocity (moving platform, which also writes `Platform_X_Scroll` `$03A1`
   into `ScrollScreen`!). A bound on screen advance per step must include `Platform_X_Scroll` in
   areas with horizontal platforms (and `PlayerVictoryWalk`'s `1.5` px/f scroll).
6. **L+R double acceleration (`FrictionData << 1`) and speed-cap quirks**: Double acceleration
   (`$1C8` subpx/f²) reaches max speed `±40` subpx/f (`±2.5` px/f -> `±3` px/step) faster, and
   soft caps (`±24` walk, `±16` water ground) can be exceeded in air/water transitions, but the hard
   horizontal speed cap `±40` (`±24` in water) is never broken by normal physics.

**Verdict on S5**: A bound purely on *Mario's* `X` advance per step fails unless it includes
vine teleport (up to ~240 px within-screen), flagpole snap (`+6` px), wall ejection (`±1` px),
whirlpool (`±1` px/2f), and platform carry. A bound on **`ScreenLeft_X_Pos` (`$071A:$071C`)** is
much stronger — it never jumps by vine teleport or wall ejection — **provided** it accounts for
`Platform_X_Scroll`, `ExecGameLoopback` (`-4` pages in castle mazes), and the fact that Mario's
`relX` (`Player_X - ScreenLeft_X`) can reach up to `~240` px (so Mario can reach a flagpole, pipe,
or axe up to ~128 px ahead of the usual `relX = 112` scroll center!).

### 3.2 Route graph, memory corruption, and ACE (S6)

[optimality.md](optimality.md) S6 hypothesizes: *"worlds and levels change only at level ends,
warp pipes and the title screen."*

- **Area-level routing IS broken by Wrong Warp**: Within a level, pipes and vines do **not**
  necessarily lead where the level data's pipe location suggests. Because only a single global
  `AreaPointer` (`$0750`) / `EntrancePage` (`$0751`) / `AltEntranceControl` (`$0752`) exists in
  RAM, any pipe can take Mario to the destination of *any* area-change object whose load trigger
  was active when the pipe was entered (4-2 bonus pipe -> Warp Zone `$2F`; 8-4 Room 3 pipe ->
  water `$02`; 4-2/6-2 infinite loops; 1-2 warp room before trigger -> World `36-1` Minus World).
  S6's route graph must therefore include **all area pointers reachable on the same level via
  arbitrary `relX ∈ [0, 240]`**, not just the intended pipe-to-destination edges!
- **World-level routing (`WorldNumber`, `$075F`) on NTSC NROM**: Auditing every write to `$075F`
  in [6502disassembly.com](https://6502disassembly.com/nes-smb/SuperMarioBros.html) shows only
  three instructions ever modify `$075F`:
  1. `GoContinue` (`$830E`, title screen A+Start continue / B world select — locked at World `0`
     from power-on RAM `$00` unless the game has already been beaten or ContinueWorld updated).
  2. `PlayerEndWorld` (`$8478`: `inc WorldNumber`, after beating a castle `X-4`).
  3. `WarpZone` (`$DF26`: `sty WorldNumber`, entering a warp pipe — in 1-2 to Worlds 2, 3, 4, or
     uninitialized `36` Minus World; in 4-2 to Worlds 5, 6, 7, 8, or `36`).
  There is **no known way** on `Super Mario Bros. (W) [!]` with power-on RAM all `$00` and no Reset
  to reach World 8 without going through the warp zones' own code (1-2 -> 4-1 -> 4-2 -> 8-1) or
  beating worlds sequentially.
- **Memory corruption on NTSC NROM (no Reset, RAM `$00`)**:
  - **VRAM buffer overflow (`$0300 -> $0444`)** *does* occur on NTSC NROM ([-7](https://negative-seven.github.io/smb1explained/)).
    It can corrupt `$0340–$0444` (including `BowserGfxFlag`, `FirebarSpinSpeed`, and HUD tiles
    causing a Sprite-0 infinite hang), so **S1 cannot freely ignore score/coin/VRAM buffer state**
    without proving the buffer offsets stay in-bounds (`VRAM_Buffer1_Offset <= $3F`, `VRAM_Buffer2_Offset <= $22`),
    or tracking that an overflow cannot reach gameplay routing variables (`$0750–$0772`).
  - **`DuplicateEnemyObj` (`$C575`)** *does* exist on NTSC NROM (`InitLongFirebar`, `InitBowser`)
    with an unbounded zero-page scan past `Enemy_Flag` (`$000F–$0013`). No known NTSC NROM setup
    exploits it for ACE — the only published SMB1 non-cart-swap ACE ([7167M / 10297S](https://tasvideos.org/10297S))
    requires **FDS** for both FDS Minus World `-1` (multiple Bowsers + Second Quest Buzzy Beetle)
    and **writable FDS PRG-RAM** (`SHY $9C9C,X` overwriting `$9C9D` in code, which is read-only
    PRG-ROM on NROM, plus soft Reset to choose 3-1). Nevertheless, a *sound* certificate for S6
    must prove `DuplicateEnemyObj` never overflows `Enemy_Flag` in any reachable NTSC NROM state
    (otherwise an abstract state with unknown enemy slots cannot prove `Player_State` / `Enemy_ID`
    stay within their jump-table bounds!).
- **Exact role of Reset in `6012M` (correction to `docs/optimality.md`)**:
  [optimality.md](optimality.md) states that [TASVideos 6012M](https://tasvideos.org/6012M)
  *"resets the console in the middle of frames to corrupt memory and execute data as code"*.
  According to [6012M's submission notes (8991S)](https://tasvideos.org/8991S), that is **not**
  what `6012M` does:
  - `6012M` begins from a **savestate representing a hot cartridge swap from *Super Mario Bros. 3***
    (which takes 47 frames in SMB3 to write arbitrary RAM, then swaps cartridges to SMB1 while
    keeping power on — using Reset on console only to boot the swapped SMB1 cartridge without
    wiping RAM).
  - Specifically, SMB3 pre-populates `$07FF = $A5` and valid top-score digits so SMB1's reset
    routine takes the warm-boot branch (`$8029`), preserving `$07FD = $16` (World `N`) and leaving
    `$0160–$01FF` (which `InitializeMemory` `$90CC` *never* clears) containing a controller-reading
    bootstrap payload at `$016B`/`$0181` (mirrored at `$1181`).
  - Once SMB1 starts in World `N` (via A+Start), `6012M` never presses Reset again: beating `N-1`
    with Fire Mario and fireballing Bowser in `N-2` indexes past the Bowser disguise table -> enemy
    ID `$C9` -> jump table OOB `$D007` -> `OperMode_Task = 4` -> OOB jump to open bus `$53AE` ->
    unofficial opcode `$53` (`SRE ($53),Y`) -> `$40` (`RTI`) -> `$1181` -> 5.8M subframe controller
    reads!
  - Thus `6012M` is actually excluded by the **`Power-on RAM = all $00` (and single cartridge)**
    premise — **and** it proves that [optimality.md](optimality.md)'s concern about undefined
    power-on RAM is even worse than "start in world 8": undefined power-on RAM yields **full ACE**
    on an unmodified SMB1 cartridge without Reset!

### 3.3 The frame rule (S4)

- **Transitions that WAIT for the 21-step `IntervalTimerControl` (`$077F`) counter**:
  1. Title screen -> 1-1 (`ScreenTimer` `$07A0 = 7`, decremented when `$077F` wraps `0 -> 20`).
  2. Flagpole level end -> next level (`StarFlagTaskControl == 4` sets `$0796`/`$0799 = 6`, an interval timer).
  3. Warp Zone pipe -> target world's `X-1` (48-frame pipe descent, then `ScreenTimer = 7`).
  4. Castle end (`1-4..7-4`) -> next world (`WorldEndTimer` `$07A1`, plus `ScreenTimer = 7`).
  5. Death / Game Over -> level reload or title screen (`ScreenTimer`).
  *(Also: `BrickCoinTimer` `$079D`, `InjuryTimer` `$079E`, `StarInvincibleTimer` `$079F`, `DemoTimer` `$07A2`, and enemy wake timers are interval timers; `StarInvincibleTimer == 4` also checks `$077F == 0` at `$AF4A` to restore area music.)*
- **Transitions that do NOT wait for `$077F`**:
  1. **All intra-level pipe and vine transitions**: 1-1 bonus room (`f=610..636` and `f=924..950` in `1715M`), 1-2 and 4-2 intro pipe (`f=2441..2466`, `f=6539..6564`), 4-2 Wrong Warp pipe into the Warp Zone room (`f=7218..7243`), and **all four pipe transitions inside 8-4** (`f=15793..15817`, `16230..16255`, `16595..16620`, `17465..17490`).
  2. **Touching the 8-4 axe** (`$0770` becomes `2` immediately on contact, ending the theorem's clock before any timer wait).
- **Ways to change `$077F`'s phase during play** (verified at `$80F0–$811B` in [6502disassembly.com](https://6502disassembly.com/nes-smb/SuperMarioBros.html)):
  1. **Pausing (`GamePauseStatus` `$0776` bit 0)**: Branches directly to `PauseSkip` (`$811B`), **freezing `$077F`**, all timers, and `FrameCounter` while **still stepping PRNG** (`GamePauseTimer` `$0777 = $2B` imposes a 43-frame cooldown before unpausing).
  2. **Power-up / damage / death (`TimerControl` `$0747 != 0`)**: Decrements `TimerControl` and branches to `NoDecTimers` (`$8119`), **freezing `$077F`** and all timers while still incrementing `FrameCounter` and stepping PRNG.
  3. **Lag / NMI overrun**: Misses a VBlank, freezing `$077F`, `FrameCounter`, and PRNG for the dropped frame.
  4. **Never accelerated**: No instruction in the ROM ever decrements `$077F` more than once per NMI step or reloads it to a value `< $14` (20). Every phase-shifting event only *delays* `$077F` in console frames, which is sound for a lower bound — **but S4 must track `$077F` (mod 21), `TimerControl`, and `GamePauseStatus`, and must NOT apply a 21-frame rule to intra-level pipes or to 8-4**.

### 3.4 The random number generator as a function of time (S3)

- **Mechanism**: 7-byte (56-bit) LFSR at `PseudoRandomBitReg` (`$07A7–$07AD`), seeded to `$A5, 00, 00, 00, 00, 00, 00` on boot (`$8039`). Every NMI step at `PauseSkip` (`$811B`), bit 1 of `$07A7` XOR bit 1 of `$07A8` is shifted into bit 7 of `$07A7` and rotated right across all 7 bytes. After 39 steps it enters a single cycle of length `2^15 - 1 = 32,767` ([-7](https://negative-seven.github.io/smb1explained/)).
- **Everything that reads it** (all 22 read sites in [6502disassembly.com](https://6502disassembly.com/nes-smb/SuperMarioBros.html)):
  underwater bubbles, underwater & flying Cheep-Cheeps, Bullet Bill cannons, Hammer Bro & Bowser
  hammers, Lakitu Spinies, Bowser flames (offscreen and mouth), Podoboo jump timing, Hammer Bro
  movement, Blooper movement, and Bowser movement ([-7](https://negative-seven.github.io/smb1explained/)).
- **Do fastest runs manipulate it?**
  - **Yes — indirectly via enemy slots and (in RTA) title-screen waiting.** In `1715M` (where Start is pinned to `f=40` by TAS timing), 8-2 manipulates enemy slots `0..2` so the `0B:F0` cannon fires on `f=12222` (2 frames after clearing the 40-px exclusion zone); warpless [3728M](https://tasvideos.org/5975S) and ABC [4444M](https://tasvideos.org/7094S) heavily manipulate enemy slots and pauses for Bullet Bills (5-1, 8-2) and Cheep-Cheeps (2-3, 7-3, 8-4). In RTA Any%, runners wait specific framerules on the title screen to select favorable 8-2 Bullet Bill and 8-3 Hammer Bro RNG ([frxdu](https://www.speedrun.com/smb1/guides/frxdu)).
- **Critique of S3 as written in `docs/optimality.md`**:
  1. PRNG is **not** a function of console *frame number*: `InitScreen` (`17` times in `1715M`) and gameplay lag frames drop an NMI, so PRNG does not step on lag frames! However, in the **lifted machine L**, `PauseSkip` (`$811B`) executes unconditionally on *every* NMI step (including paused frames and `TimerControl != 0` frames), so PRNG **is** an exact deterministic function of `(PRNG at Start, L-steps since Start)`.
  2. Because waiting on the title screen is free under the theorem's clock — and letting the title-screen demo Mario die on the first Goomba triggers 1 frame of `TimerControl = $FF` (`$D94E`), advancing PRNG while freezing `$077F` — the player can choose **any of the 32,767 cycle PRNG states** even while keeping the optimal Start phase `$077F = 7`! Thus at Start, a sound certificate must either cover all 32,767 PRNG states (or leave `$07A7–$07AD` unknown wherever RNG is read, forking on the few bits actually masked by cannons/Cheep-Cheeps/Bowser).

### 3.5 Lag and the lifted machine L

- **When the NMI handler overruns a frame**:
  1. **Always during `InitScreen` (`$858B` -> `InitializeNameTables` `$8E19`)**: writes ~2,048 bytes to PPU VRAM, overrunning 1 VBlank on *every* level and sub-area load (measured: `17` times during gameplay in `1715M`, plus `2` at boot).
  2. **During heavy gameplay**: multiple sprites + Bowser hammers + player fireballs (e.g., 6-4 Bowser fight in [3665M / 5862S](https://tasvideos.org/5862S) and [4313M / 6913S](https://tasvideos.org/6913S); 1-1 shell kicking multiple Goombas in [2977M / 4834S](https://tasvideos.org/4834S); 5-4 fireballs in [4313M](https://tasvideos.org/6913S)).
- **What happens on overrun**: `NonMaskableInterrupt` (`$8082`) immediately clears PPUCTRL bit 7 (`$808C`), reads `PPUSTATUS` (`$2002`) at `$80A6`, runs the full frame logic, reads `PPUSTATUS` (`$2002`) again at `$8178` (clearing any VBlank flag latched during an overrun!), and only re-enables NMI at `$817E` immediately before `RTI` (`$8181`) ([6502disassembly](https://6502disassembly.com/nes-smb/SuperMarioBros.html)).
  - **Every normal path satisfies L's one-NMI-per-tick side condition** (reads `$2002` between disabling and re-enabling NMI). An overrun simply consumes `>= 2` console ticks for `1` L-step, so lower bounds on L-steps remain sound lower bounds on console frames.
  - **Subtle caveat**: If VRAM buffer overflow corrupts the HUD coin tile, `Sprite0Hit` (`$8150`) spins forever (infinite console ticks; in L, `PPUSTATUS` is an oracle so L could still exit the loop, which is an over-approximation and therefore sound for a lower bound!). Conversely, if any OOB jump (such as `DuplicateEnemyObj`) escaped ROM, it could execute an unofficial opcode (stopping L) or write `$2000` without reading `$2002` — which the certificate must rule out.

### 3.6 The clock: Start, title screen, demo, Controller 2, Select

Measured from `GameMenuRoutine` (`$8245`) and `ReadJoypads` (`$8E5C`) in [6502disassembly.com](https://6502disassembly.com/nes-smb/SuperMarioBros.html):

- **Start timing**: `GameMenuRoutine` ORs `SavedJoypad1Bits` (`$06FC`) and `SavedJoypad2Bits` (`$06FD`) and starts the game only when the result is **exactly `$10` (Start alone)** or **`$90` (A+Start)** *and* `DemoTimer` (`$07A2`) `!= 0`. (Note: holding Start + any other button such as Right or B on the title screen is **ignored** by `GameMenuRoutine`, even though the theorem's clock starts on the *first* frame Start is held! That only penalizes the player and is sound.)
- **Waiting at the title screen**: Free before Start is held. As measured in §2.1, `1715M` (Start at `f=40`, `$077F = 7`) **already achieves the minimum possible Start-to-1-1-start delay (`151` frames)** because `ScreenTimer = 7` is loaded on `f=48` at `$077F == 0`. Waiting `21k` frames (plus optional demo-death cycles) cannot reduce the 1-1 intro below `151` frames, nor shift `$077F` inside 1-1 (since 1-1 always starts at `$077F = 4`), **but it CAN select any of the 32,767 PRNG states for free**.
- **Demo**: If `DemoTimer` reaches `0`, the attract-mode demo runs `GameCoreRoutine` on World 1-1. Pressing Start during the demo jumps to `ResetTitle` (`$82C9`), reloading the title screen instead of starting gameplay (strictly slower on the Start-to-axe clock). Letting the demo end naturally (Mario dying on the Goomba) reloads the title screen and shifts `PRNG` relative to `$077F` by 1 step (via 1 frame of `TimerControl = $FF`), decoupling PRNG from `$077F` before Start is pressed.
- **Select**: On the title screen (when `DemoTimer != 0` and `SelectTimer == 0`), pressing Select alone toggles `NumberOfPlayers` (`$077A`, 1P vs 2P), resets `DemoTimer = $18` (letting a player wait indefinitely on the title screen without entering the demo!), and can skip one blinking palette frame on a specific frame ([-7](https://negative-seven.github.io/smb1explained/)). In 2P mode, Mario (`CurrentPlayer == 0`) still plays first with identical physics; Luigi (`CurrentPlayer == 1`) only plays after Mario dies or completes 8-4, which cannot beat a 1P completion.
- **Controller 2**: Polled every frame (`$8E69`). OR'd with Controller 1 on the title screen (`$824A`) and victory screen (`$848A`). During gameplay (`GameCoreRoutine` `$AEEA`), `ldx CurrentPlayer` selects Controller 1 for Mario and Controller 2 only for Luigi. Thus in 1P gameplay Controller 2 is completely ignored (validating S2 for port 2 once `OperMode == 1` and `CurrentPlayer == 0`).

---

## 4. What a proof must therefore contain (most dangerous first)

Ranked from most dangerous to the proof plan (capable of falsifying a simplification or breaking
soundness of the certificate) to least dangerous:

1. **S6 & L — Memory-safety invariants against OOB writes (`DuplicateEnemyObj` and `VRAM_Buffer1`/`2`)**
   - *Danger*: `DuplicateEnemyObj` (`$C575`) has an unbounded zero-page scan that causes real ACE on FDS ([7167M](https://tasvideos.org/10297S)), and `VRAM_Buffer1` (`$0301–$033F`) really overflows into `$0340–$0444` on NTSC NROM ([-7](https://negative-seven.github.io/smb1explained/)). If S1 abstracts enemy slots or VRAM buffer offsets/contents as completely unknown (`⊤`), the abstract step cannot prove `DuplicateEnemyObj` stays in-bounds or `VRAM_Buffer` never corrupts gameplay state, and the abstract PC will escape into jump tables / unofficial opcodes (failing R1/R3!).
   - *Required side condition*: Every coarse abstract state must preserve invariants proving (a) `VRAM_Buffer1_Offset <= $3F` and `VRAM_Buffer2_Offset <= $22` (or bound the write range to `$0300–$0444` and track `FirebarSpinSpeed` / `BowserGfxFlag`), and (b) whenever `InitLongFirebar` or `InitBowser` can execute, at least one enemy slot `0..4` is free (or `Enemy_Flag` slots `0..4` are tracked precisely enough to exclude overflow into `$0014+`), and `OperMode`, `OperMode_Task`, `GameEngineSubroutine`, `Player_State`, `Enemy_ID[0..4]` remain within valid jump-table bounds.
2. **S6 — Wrong-warp-complete area graph (single global `AreaPointer`)**
   - *Danger*: Assuming pipes lead only to the destination associated with their tile column is **false** (breaks 4-2, 8-4 Room 3, 1-2 Minus World, 4-2/6-2 loops).
   - *Required side condition*: Track `AreaPointer` (`$0750`), `EntrancePage` (`$0751`), `AltEntranceControl` (`$0752`), and `WarpZoneControl` (`$06D6`) explicitly in the route graph; allow any pipe/vine in an area to transition to *any* `AreaPointer` that can be loaded while `ScreenLeft_X_Pos` is within `240` px left of (or past) that pipe. For world changes, prove `$075F` (`WorldNumber`) only changes via `PlayerEndWorld` or `WarpZone` (so from power-on RAM `$00`, World 8 requires either `1-2 -> 4-1 -> 4-2 -> 8-1` or beating intermediate worlds; note that entering Minus World `World 36` in 1-2 must be shown unable to reach `World 8` — in NTSC it loops `2-2` forever).
3. **S5 — Progress bound via `ScreenLeft_X_Pos` + `relX` envelope (not naive `Player_X` or monotonic screen)**
   - *Danger*: Naive bounds on `Player_X` advance per step are broken by **vine teleport with L+R** (up to ~240 px in 1 step!), flagpole snap (`+6` px), wall ejection (`±1` px at zero speed), whirlpool (`±1` px/2f), and horizontal platforms. Naive screen monotonicity (`ScreenLeft` never decreases) is broken by **`ExecGameLoopback`** (`-4` pages in 4-4, 7-4, and *on the optimal route* in 8-4 Room 1 at `f=15739`!). Wall clips and Full FPG also allow crossing solid walls and skipping the ~126-frame castle walk.
   - *Required side condition*: Bound progress using `ScreenLeft_X_Pos` (`$071A:$071C`) rather than `Player_X` alone, with per-step scroll bounded by `max(|Player_X_Speed| -> 3 px) + max(Platform_X_Scroll)` (explicitly allowing `-4` pages on `ExecGameLoopback` in maze areas), and allow Mario's screen-relative X (`$03AD`) to span the entire `[0, 240]` screen width (so a coarse state cannot assume Mario is at `relX <= 112` when bounding time to touch a pipe, flagpole, or axe). Do **not** assume castle walk or flagpole slide occurs in any flagpole level unless proven unreachable (`Y < $A2` / `Y < $A5` and no enemy/clip/screen-wrap can reach `Y >= $A5`).
4. **S3 & Title-Screen Clock — All 32,767 PRNG states reachable at optimal Start phase**
   - *Danger*: S3 in [optimality.md](optimality.md) treats PRNG as a function of frame number and Start frame. In reality, `InitScreen` and gameplay lag frames skip stepping PRNG in console frames, and waiting through a title-screen demo death decouples PRNG from `$077F`, making **all 32,767 cycle PRNG states** reachable at the optimal `$077F = 7` Start phase at zero cost on the Start-to-axe clock.
   - *Required side condition*: Either (a) express S3 in **L-steps** (where PRNG steps unconditionally once per step) quantified over all 32,767 initial PRNG states at Start, or (b) leave `$07A7–$07AD` unknown (`⊤`) in the certificate and fork only on the bits read when RNG affects speed (primarily 8-2 Bullet Bill cannon timers and 8-4 Cheep-Cheeps / Podoboo / Hammer Bro / Bowser — where an abstract `⊤` RNG over-approximates all 32,767 title-screen waits automatically and soundly!).
5. **S4 — Frame rule exceptions, phase-freezing states, and L-step vs console-frame accounting**
   - *Danger*: Intra-level pipes (1-1 bonus, 1-2/4-2 intro, 4-2 wrong-warp, all four 8-4 pipes) and the 8-4 axe do **not** wait on `$077F`. Pausing (`$0776` bit 0) and `TimerControl` (`$0747 != 0`) freeze `$077F` during play.
   - *Required side condition*: Apply the 21-step `$077F` boundary only at the transitions that genuinely wait on an interval timer (`ScreenTimer`, `StarFlagTaskControl == 4` -> `$0796`/`$0799`, `WorldEndTimer`). Track `$077F ∈ [0, 20]`, `$0747`, and `$0776` in the coarse state; note that freezing `$077F` only delays transitions (never advances them), so counting L-steps remains a sound lower bound on console frames even under pauses, transformations, and lag.
6. **S1 — Hidden state carried across enemies in reused enemy slots**
   - *Danger*: Treating "inactive" enemy-slot fields (`EnemyBoundingBoxCoord`, `EnemyOffscrBitsMasked`, `Enemy_Y_Speed`, Y-subpixel, Firebar spin angle) as dead/zero is **false** — newly spawned enemies inherit previous slot contents (enabling first-frame fireball kills, backward Paratroopas, platform subpixel alignment, and 6-4 Firebar angles).
   - *Required side condition*: Abstracting enemy slots as `⊤` is **sound** (it over-approximates every inherited value), **provided** the memory-safety invariant (#1 above) still holds; never assume newly spawned enemies have zeroed fields unless the code writes them.
7. **S2 — Exact input sensitivities (`Left+Right`, `Down+Right`, Title Screen Controller 2 / Select)**
   - *Danger*: Collapsing `Left+Right` into `Left` or `Right` is **unsound** (it enables double acceleration, vine teleport, moonwalk, fast fireballs). Ignoring Controller 2 or `Select` before `OperMode == 1` is unsound (Start on P2 starts the game; Select toggles 2P mode and resets `DemoTimer`).
   - *Required side condition*: Keep all 4 D-pad horizontal combinations (`none, R, L, L+R`) distinct during gameplay; only abstract Controller 2 to `⊤` once `OperMode == 1 && CurrentPlayer == 0`.
8. **Theorem Statement & `docs/optimality.md` clarification**
   - `Power-on RAM = all $00` is **load-bearing** (without it, [6012M](https://tasvideos.org/8991S) gets full ACE via World `N` + `$0181` without Reset).
   - The description of `6012M` in [optimality.md](optimality.md) ("resets the console in the middle of frames to corrupt memory") should be corrected: `6012M` relies on pre-populated RAM from an SMB3 cartridge swap, not mid-frame Reset.

### Open questions / could not determine

- **8-4 optimality vs `1715M` (L+R allowed)**: Publicly, no L+R run faster than `1715M` (17,826 frames from Start; `4:54.032` RTA-timed) has been published on TASVideos since 2011, and MrWint's movement solver ([3665M / 5862S](https://tasvideos.org/5862S)) reported finding no single-frame save over `1715M` (noting the 8-4 Room 2 pipe entry after the walljump fell 1 subpixel short of a 1-frame save). Maru's 2019 1-frame save in 8-4 Room 3 (`4:54.265`) was for the *No-L+R* RTA-rules TAS, not L+R. We did not exhaustively search 8-4 with L+R + arbitrary title-screen PRNG seeds, so whether a 1-frame micro-optimization exists in 8-4 (or whether an undiscovered trick breaks the 1-frame shortfall in 1-1 or the 2-frame top-clip shortfall in 4-2) remains open — that is precisely what the certificate will settle.
- **Reachability of `DuplicateEnemyObj` overflow on NTSC NROM**: While we confirmed no public exploit triggers `DuplicateEnemyObj` overflow on NTSC NROM (all known exploits use FDS Minus World `-1` or SMB2J), we did not formally prove that no obscure enemy/firebar/Bowser slot combination in NTSC castles `1-4..8-4` can fill all 5 slots before `InitLongFirebar` or `InitBowser` runs. The certificate must check this directly.
- **Reachability of useful gameplay effects from `VRAM_Buffer1` overflow (`$0363–$0444`)**: [-7](https://negative-seven.github.io/smb1explained/) notes that `$0363–$0444` contains `FirebarSpinSpeed` and graphics variables and that there is *"no certainty"* whether any write in that range has a speedrun use. We did not exhaustively test all possible overflow payloads in `$0363–$0444` (none can directly touch `$075F` or `$0770`).
