# Static Invariant Analysis of NROM Images (Issue #25)

This document records the static abstract-interpretation (Value-Set Analysis) study of the lifted
machine **L** ([docs/optimality.md](optimality.md)), implemented under `tools/lift/vsa/` with tests
in `tests/test_lift_vsa.py`. All tools read any NROM cartridge image at run time and contain no
game-specific tables, physics, or hard-coded addresses; every address below was measured from the
target image (`Super Mario Bros. (W) [!]`) via the analyser, standalone checker, and console traces.

## 1. Executive Summary: Does a Whole-Game Invariant Exist?

**Short answer:** No non-trivial **whole-game** invariant exists in a per-byte value-set domain
(even with live state-machine partitioning, call-string context sensitivity, affine register-RAM
aliases, backward ROM-table inverse refinement, paired 16-bit pointers, and counted-loop
specialization). The reason is not a missing local 6502 transfer rule: the game's own code
contains **three unguarded mutating operations** whose memory safety relies on global/relational
properties (cross-slot cardinality, ROM level-layout non-overlap, and once-only linear tile
consumption). One of the three—`VRAM_Buffer1` overflowing into `VRAM_Buffer2_Offset`—**actually
occurs on real hardware** in the published world-record TAS run (`1715`).

At the same time, **useful weaker invariants *are* provable and independently certificate-checked**:

| Target | Init | Scope | Status | Fixpoint time | Nodes | Idle parts (in / exit) | Bounded RAM bytes (joined **I**) | Standalone `check` | Soundness (trace & random) |
|---|---|---|---|---:|---:|---:|---:|---:|---|
| Reset + Title Screen | Power-on all-`$00` RAM | `$0770=00`, `$0772!=03` (up to Start or Demo) | **CONVERGED_CLEAN** | 44.8 s | 3,970 | 27 (26 / 1) | 1,729 / 2,048 (1,538 const, 191 bounded, 319 top) | `CERT_OK` (0.65 s, 125,047 steps, 4,090 inclusions) | 26/26 non-lag `1715` step boundaries inside **I** (frames 4–5 are mid-NMI lag frames); 2,000/2,000 random concrete states pass |
| World 8-4 Bowser Room | Concrete level-entry RAM (`fr17850`) + arbitrary idle registers/flags | `$0770=01`, `$0772=03`, `$075F=07`, `$075C=03` (up to Victory or death) | **CONVERGED_CLEAN** | 98.2 s | 33,802 | 12 (3 / 9) | 1,698 / 2,048 (751 const, 947 bounded, 350 top) | `CERT_OK` (3.36 s, 160,101 steps, 45,295 inclusions) | 15/15 `1715` frames `17850..17864` inside **I**; 2,000/2,000 random concrete states pass |
| Whole Game (unrestricted) | Power-on all-`$00` RAM | None | **ABORTED at iter 77** (Obstacle 1) | 199.8 s | 146,610 | 107 | 1,453 / 2,048 before abort (6,229 PCs, 12/18 JumpEngine sites reached, 11/12 locked clean) | — | Hits `$0300 -> $0340 -> $03E4 -> $06CB -> $C27F` |

### The Three Structural Obstacles Blocking a Whole-Game Per-Byte Invariant

1. **SO #1 — Unguarded `VRAM_Buffer1` (`$0300`) overflowing into `VRAM_Buffer2_Offset` (`$0340`) and `Block_Buffer` (`$03E4..$03EE`):**
   - **Routines:** `PrintStatusBarNumbers` (`$8F06`, called via `AddToScore` `$BC27`, appends `+14` bytes with no bounds check), `WriteBlockMetatile` (`$8A88` tail-calling `$863F`, appends `+10` bytes with no bounds check), `GetPlayerColors` (`$85F1`, `+7`, unguarded), `$D53B` (`+10`, unguarded), and NMI buffer clear (`$80C8..$80D8`). By contrast, `$89E7` explicitly guards its writes with `CPX #$31`.
   - **Why the game's own code cannot bound `$0300`:**
     - *Single-frame sum:* `FloateyNumbersCore` (`$84C3..$8500`) iterates `X = 0..5` (6 slots) and calls `AddToScore` (`+14` bytes) whenever `$0110,X != 0` and `$012C,X == $2B`. Without a cross-slot cardinality bound `# {X : $012C[X] == $2B} <= 3`, one frame starting from `$0300 = 0` writes `6 * 14 + 2 * 10 = 104` bytes (`$68 > $3F`), immediately overwriting `$0340` (`VRAM_Buffer2_Offset`).
     - *Cross-frame accumulation when `$0773 == 6`:* NMI (`$80C8..$80D5`) clears `$0300` **only** when `$0773 != 6`; when `$0773 == 6`, NMI flushes and clears `$0340` while leaving `$0300` intact. Both `AreaParserTaskHandler` (`$92B0`, tasks `6, 5, 2, 1, 0`) and `RemoveCoin_Axe` (`$8A4D`, triggered by touching any `$C2` floating coin or bumping a block with `$C2` above it) set `$0773 = 6`. Without linear (once-only) erasure of `$C2` tiles in `$0500..$069F`, `$0773` can remain `6` across arbitrarily many consecutive frames, letting `$0300` grow mod 256 over all of `$0300..$03FF`.
     - *Real-hardware empirical confirmation (measurement on `1715` console RAM trace):* In published run `1715`, `$0300` **actually overflows `$033F` to `$43` (`67 > 63`)** on two real frames—frame 5552 (World 4-1, overwriting `$0340` with score digit `$02`) and frame 12479 (World 8-2, overwriting `$0340` with `$07`)—during three consecutive `$0773 == 6` scrolling frames (`$0300`: `00 -> 0F -> 25 -> 34 -> 43`). Those two runs did not crash only because `$071F` reached `0` before the next `RenderAreaGraphics` call (`$AF8C` reset `$0340 = 0`).
     - *Cascade:* Once `$0340` holds a corrupted offset while `$071F != 0`, `RenderAreaGraphics` (`$88B5: LDY $0340; $88FD: STA $0344,X`, +29 bytes, unguarded) overwrites `$03E4..$03EE` (`Block_Buffer_Offset` and `Block_RepFlag`). From there, `$BEF4` writes metatiles into `$06CB` (`EnemyFrenzyBuffer`), sending `$C27F` out of ROM (observed in full Power-On Reset iter 77), and `$BCF0: LDX $03EE` feeds an unbounded zero-page index to `$BE48`, corrupting `$0016..$001B` (`Enemy_ID`) and sending `$C88F` out of ROM (observed in World 1-1 entry iter 18).
     - *Why World 8-4 converged cleanly anyway:* In the World 8-4 Bowser room (`fr17850`), horizontal scrolling is locked (`$073F == $EC`, `$071F == 0`), so even though `$0300` reached `$78` and overwrote `$0340`, `RenderAreaGraphics` never executed to propagate `$0340` into `$03E4..$03EE`.

2. **SO #2 — `StaircaseObject` (`$9AB7..$9AD0`): unguarded `DEC $0734` (`$9AC1`):**
   - **Value:** `$0734` (`StaircaseCounter`), indexing the 9-byte ROM table `$9AAE..$9AB6`.
   - **Why the game's own code cannot bound it:** `$9AC1: DEC $0734` executes unconditionally for any active staircase slot (`$0730[X] != $FF`) with no zero check. Safety depends on (i) relational equality `$0734 == $0730[X]` for the active staircase slot, and (ii) a global property of ROM level layouts: no two staircase objects overlap within 9 columns. Merging columns in any level containing a staircase (including World 1-1) merges `$0734 == 0` with an active slot or allows two active staircase slots in one column parse, underflowing `$0734` (`0 -> $FF`). `$9AC7` then reads `$9AAE + $FF = $9BAD` (`$BB`), and `$9B9D: STA $06A1,X` writes `$61` to `$06A1 + $BB = $075C` (`LevelNumber`), `$075F` (`WorldNumber`), `$0770`, and `$0772`.
   - **What bounds it:** Indexing `AreaParser` by `(area=$0750, page=$0725, col=$0726)`—which is already part of S5's coarse state ("this area, scrolled to X"). Because `AreaParser` is a deterministic function of `(area, page, col)`, `$0734` is a constant at every column.

3. **SO #3 — `Setup_Vine` (`$B91E..$B948`) and `VineObjectHandler` (`$B94B..$B99A`): unguarded `INC $0398` (`$B941`):**
   - **Value:** `$0398` (`Vine_FlagOffset`), indexing the 2-byte arrays `$039A..$039B` (`$B93E: STA $039A,Y`) and `$B949..$B94A`.
   - **Why the game's own code cannot bound it:** `$B941: INC $0398` has no upper-bound check. Safety relies on *once-only linear tile consumption*: bumping a vine metatile (`$56` or `$5B`, present in Worlds 2-1, 3-1, 4-2, 5-2, 6-2, 7-1) replaces that cell in `$0500..$069F` with `$C4`, and each level contains at most 1–2 vine blocks. In any non-linear per-byte invariant over `$0500..$069F` containing `$56`/`$5B`, repeated bumps grow `$0398 >= 2`, causing `$B93E` to overwrite RAM and `$B98B -> $C9A0: STA $0110,X` to corrupt the CPU stack `$0100..$01FF`.
   - **What bounds it:** In levels with no vine metatiles (e.g., World 1-1), our backward ROM-table inverse refinement on `$BDF8: CMP $BDE8,Y` proves `$BDBD` only takes `{00, 01}`, making `$BDDF -> $B91E` unreachable. In levels with vine blocks, a 1-bit linear flag ("vine block already bumped") bounds `$0398 <= 1`.

---

## 2. The Abstract Domain and Why Each Feature Exists

The analyser (`tools/lift/vsa/vsa.c`) and standalone checker (`tools/lift/vsa/check.c`) share only
the instruction decoder (`cpu6502.h`), NROM loader and generic JumpEngine recognizer (`rom.h`),
value-set domain (`domain.h`), single-instruction transfer functions (`abs_step.h`), and binary
certificate serialization (`cert.h`).

| Feature | Representation | Why the code needs it |
|---|---|---|
| **Exact 256-bit byte value-set `Val`** | `uint64_t w[4]` per register (`A,X,Y,S`) and per RAM byte (`ram[2048]`) | Intervals + known bits lose precision on sparse non-contiguous sets produced by tables and dispatchers (e.g., `Enemy_ID` `{00, 05, 06, 0B}`, JumpEngine index `{00, 1A}`, metatile sets `{00, 23, 51, 54, C0, C1, C4}`). Exact 256-bit sets give exact transfer functions on all 151 official 6502 opcodes with fast bitwise `join`/`meet`/`subset`. |
| **Per-bit flag lattice** | `p_can0, p_can1` (`uint8_t`) | Separates known-0, known-1, and unknown for each flag (`N,V,D,I,Z,C`), enabling exact single-direction branch elimination and carry-exact `ADC`/`SBC`/`ROL`/`ROR`. |
| **Machine L side-condition state** | `(nmi_en, nmi_disabled, vbl_cleared, in_reset)` | Checks `docs/optimality.md` §2 directly: every path through the NMI handler must disable NMI (`$2000` bit 7 = 0) and read `$2002` before re-enabling NMI (`$2000` bit 7 = 1). |
| **Exact `(lo + Y)` carry/no-carry split on `AM_IZY`** | Split `Y` into `lo + Y < 256` vs `>= 256` per `lo` | Prevents `STA ($06),Y` (`$94F7`) from smearing across page boundary `$06A0` (PL #3). |
| **Affine register-RAM aliases** | `reg_alias[3]`, `reg_alias_off[3]` (`reg == (ram[a] + off) mod 256`) | Propagates branch/compare refinements back to RAM even after `TAX/TYA/INX/DEX/SBC #$14` (PL #14: `$C88D: SBC #$14` before `$C88F` -> `$C987`). |
| **Branch refinement (`CMP`/`CPX`/`CPY`, `AND #m`, `BIT`, `NZ`, `LSR/ASL`, `ADC/SBC` carry-split `c_split_0/1`)** | `Provenance` fields, dropped on disagreeing join | Bounds compare-guarded indices (`CMP #n; BCS`), masked bit tests, and carry-wrapped offsets like `SpriteShuffler` (`$81C6..$81E6`, PL #9). |
| **Backward ROM-table inverse index refinement (with shift/mask/add & `CMP rom,X/Y`)** | `rom_*` and `cmp_rhs_rom_*` in `Provenance` | Correlates multi-byte ROM records in `AreaParser` (`$959F..$9664`, PL #4), `EnemyData` (`ASL x4` at `$C1DB`, PL #15), and proves vine metatiles unreachable in World 1-1 via `$BDF8: CMP $BDE8,Y` (PL #13). |
| **Spilled RAM-to-RAM ROM provenance (`srom_*`)** | Secondary ROM provenance surviving intermediate register/ROM reads | Preserves the link between `$00` (spilled object type) and `$072D+X` across intermediate `($E7),Y` reads in `DecodeAreaData`, bounding `CastleObject` (`$9806`, PL #18). |
| **Paired 16-bit ZP pointer sets (`Ptr16Slot`)** | Up to 8 ZP pairs × 64 sorted `uint16_t` bases | Prevents cross-product corruption when two 16-bit pointers' low and high bytes are joined independently. |
| **Generic JumpEngine recognition** | Bytecode pattern matcher `nrom_is_jump_engine()` (no hard-coded address) | Auto-detects `$8E04` in SMB (and any equivalent routine at any address in synthetic ROMs) and dispatches only through table entries selected by `A`. |
| **Call-string context sensitivity** | `CallCtx` (caller return PCs + local loop tag, depth <= 12) | Chosen over summaries because NES 6502 code is non-recursive and heavily shares low-level helpers (`PrintStatusBarNumbers`, `MoveObjectHoriz`, `BlockBufferChk`, `WriteBufferToScreen`) with caller-specific ZP temporaries and loop indices (`$00..$08`). |
| **Live partitioning** | CLI `--partition` on up to 16 RAM bytes | Keeps small state-machine / phase / buffer-control bytes correlated across merge points without relational RAM invariants. For SMB, code and traces identify: `$0770` (`OperMode`), `$0772` (`OperMode_Task`), `$073C` (`ScreenRoutineTask`), `$071E` (`ColumnSets`), `$06E0` (`SprShuffleAmtOffset`, period-3 phase), `$0756` (`PlayerStatus`), `$0773` (`VRAM_Buffer_AddrCtrl`), `$071F` (`AreaParserTaskNum`, 8-step cycle). |
| **Generic counted-loop specialization & deterministic-branch unrolling** | Auto-detected `STX-zp`, `DEC-zp`, `DEC-abs`, `LDA-abs`, `INC-abs-JMP`, `INY-CPY`, `INX-INY-BNE`, `ADC-zp; JSR JumpEngine`, plus return-flag correlation at shared `RTS` and pre-dispatch separation at `JSR JumpEngine` | Strongly zeroes RAM in `InitializeMemory` (`$90CC..$90E6`, PL #1, #16), preserves loop-slot identity (`$08` enemy slot, PL #10), keeps `C=1/C=0` returns separate across shared `RTS` (`$BE01`, PL #11), and avoids spurious OAM/VRAM wraps. |
| **`(-call_depth, pc)` min-heap worklist** | Binary min-heap in `vsa.c` (not needed by `check.c`) | Converges inner loops and depth-0 timer loops (`$8107..$810F`) before re-popping the 54k-node gameplay body, cutting iteration time by >4× (PL #20). |

---

## 3. Chronological Log of Precision Losses and Fixes

| # | Program point(s) | Symptom / precision loss | Root cause | Fix |
|---|---|---|---|---|
| PL #1 | `$90CC..$90E6` (`InitializeMemory`) | Write hit active stack `$0100..$01FF` | Non-concrete loop page `X` in RAM-clear loop | Bounded `--spec-x` + `STX-zp` loop detection |
| PL #2 | `$8215`, `$8234`, `$93FC` | `$E7:$E8 = $0000` joined with `$A690` | Unpartitioned `OperMode` (`$0770`) and `OperMode_Task` (`$0772`) | Live partitioning `--partition 0770,0772` |
| PL #3 | `$94F7` (`STA ($06),Y`) | Spurious write to `$06A0` | Coarse `(lo + Y)` carry joined `lo=00` with carry `1` | Exact `(lo + Y)` carry/no-carry split in `AM_IZY` |
| PL #4 | `$959F..$95DF -> $9664` (`AreaParser`) | Spurious JumpEngine indices from cross-product of 2-byte ROM records | `($E7),Y` offset `Y` not narrowed after branching on byte 0 | Backward ROM-table inverse index refinement (`abs_refine_rom_idx`) |
| PL #5 | `$9664` (`ADC $07; JSR JumpEngine`) | Independent join of `$00` and `$07` exceeded table | Branch-specific `$07` offset merged before `ADC $07` | Generic `ADC zp; JSR JumpEngine` local specialization |
| PL #6 | `$9AB7..$9AD0` (`StaircaseObject`) | `$0734` underflowed `0 -> $FF`, `$9B9D` wrote `$075C/$075F/$0770` | **Structural (SO #2):** unguarded `DEC $0734`; requires `(area, page, col)` or relational `$0734 == $0730[X]` + non-overlapping ROM staircases | Documented as SO #2; avoided where staircases are not merged across columns |
| PL #7 | `$E6F7..$E706` (`DrawPlayer`) | OAM offset wrapped into `$0300` | Unspecialized `DEC $07; BPL` 4-row sprite loop | Generic `DEC-zp` loop detector + caller `sloc` tag in `CallCtx` |
| PL #8 | `$89EF..$89FB` (`WriteBlockMetatileToVRAM`) | Spurious wide `Y` loop | Unspecialized `INY; CPY #$08; BCC` | Generic `INY-CPY` loop detector (`k <= 32`) |
| PL #9 | `$81C6..$81E6` (`SpriteShuffler`) | OAM offset wrapped into `$0300` | `ADC` carry-branch didn't split wrapped vs unwrapped values; `$06E0` phase unpartitioned | `ADC`/`SBC` carry-split refinement (`c_split_0/1`) + partition on `$06E0` |
| PL #10 | `$AF03..$AF10` (enemy loop) | Spilled enemy slot `$08` widened to `0..5` | `STX $08` spilled across calls | Generic `STX-zp` spilled-loop detector + `CallCtx` tag |
| PL #11 | `$BDF6..$BE01 -> $BDBD` (`BlockBumpedChk`) | `$BDBD` received `$FA` (out of table) | `C=1, Y=0..13` and `C=0, Y=$FF` merged at shared `$BE01: RTS` before caller's `BCC` | Return-flag correlation (`sloc = 200/201`) at conditional branches & shared `RTS` returning to branches |
| PL #12 | `$C88F -> $C907` | `$C907` received `$2E, $2F` | `BCC $C88F` (`A=0`) merged with `TYA; SBC #$14` (`A=1A/1B`) right before `JSR JumpEngine` | Pre-dispatch separation (`sloc = 300+A`) at `JSR JumpEngine` for concrete `A < 64` |
| PL #13 | `$BDF8` (`CMP $BDE8,Y`) -> `$BDBD` | Spurious `$BDDF` (`Setup_Vine`) reached in World 1-1 | `CMP rom_table,Y` didn't inverse-refine `Y` | Backward ROM-table inverse refinement on `CMP/CPX/CPY rom,X/Y`; `$BDBD` locked to `{00, 01}` in 1-1 |
| PL #14 | `$C88D` (`SBC #$14`) -> `$C987` | `$C987` received `$F7, $FF` | `SBC #$14` killed `reg_alias[A] = $16+X` | Affine `reg_alias_off[3]` (`reg == (ram + off) mod 256`) |
| PL #15 | `$C1DB..$C1E5 -> $C27F` (`EnemyData`) | `$C27F` received `$3F` (misaligned 3-byte `$0E` record) | `ASL A` ×4 killed `rom_val_reg` provenance | Shift-aware `rom_shift` in `Provenance`; `$C27F` locked to `{00, 05, 06, 0B}` |
| PL #16 | `$90DC` (`InitializeMemory`) & `$8820..$882C` (`WriteGameText`) | `$06E0` stayed `{0,1,2}` after reset; `$8827` collapsed `X` at 16 < 44 -> `$EBC9` wrote `$F8` to `$0300` | Weak update in `InitializeMemory`; `INX; INY; BNE` unspecialized | Deterministic conditional-branch straight-line unrolling + in-place concrete partition updates + `INX-INY-BNE` loop detector |
| PL #17 | `$85F1` (`GetPlayerColors`) + `$0300` | `$0300` reached `$9C`, hitting `$0398` (`Vine_FlagOffset`) | Unpartitioned `PlayerStatus` (`$0756`) allowed palette write on every enemy slot | Partition on `$0756` (`{0, 1, 2}`) |
| PL #18 | `$9806` (`CastleObject`) | `$06A1,X` overflowed into `$0733` (`$9743` out of ROM) | `$959D` merged `Y=$072C` with `Y=$072D+X`; `$9616: STA $00` spilled `A`; intermediate `LDA ($E7),Y` clobbered single ROM provenance | `keep_y_alias` in `ADC-zp` rule + separate spilled RAM-to-RAM ROM provenance (`srom_*`) + JumpEngine inverse refinement; `$9806` locked to exact offset `$60` |
| PL #19 | `$86E6..$86FE` (`RenderAreaGraphics`) | Title screen looped past Page 0 onto Page 8 | Unspecialized `LDA $071F; BNE $86E9` and unpartitioned `$073C, $071E` | Generic `LDA-abs; BNE/BPL` loop detector + partition on `$073C, $071E` |
| PL #20 | `$8107..$810F` (36 timers), `$C750`, `$C0CC`, `$E10A` | Worklist thrashing (70–120 s per run) | FIFO depth queues re-popped 54k-node gameplay body on every timer-loop iteration | `(-call_depth, pc)` binary min-heap + `DEC-abs` / `INC-abs-JMP` loop detectors + `--spec-x 40` |
| PL #21 | `$80C8..$80D5` (NMI clear) vs `$88B5` | `$0340` accumulated across frames and hit `$03EE` | Unpartitioned `$0773` (`VRAM_Buffer_AddrCtrl`) broke `($0340 != 0) => ($0773 == 6)` | Partition on `$0773` (bumped `MAX_PART_BYTES` from 6 to 16) |
| PL #22 | `$92B0..$92DA` (`AreaParserTaskHandler`) | Tasks 6/5/2/1 merged without cycling to task 0 | Unpartitioned `$071F` (`AreaParserTaskNum`, 8-step cycle) | Partition on `$071F` |
| PL #23 | `$01FD` (pushed `P` on NMI entry) with `--init-ram` | 10/15 frames of `1715` World 8-4 differed on `$01FD` alone (`$A5` vs `$24`) | `--init-ram` seeded `P` as power-on `$24` instead of arbitrary `P` | Seed arbitrary idle `A,X,Y,P` (`p_can0 = ~FLAG_U, p_can1 = ~FLAG_B`) in both `vsa.c` and `check.c` -> 15/15 exact match |
| **SO #1** | `$8F06`, `$8A88->$863F`, `$85F1`, `$84C3`, `$80C8` | `$0300` overflows `$033F` into `$0340` -> `$03E4..$03EE` -> `$06CB`/`$0016` -> `$C27F`/`$C88F` out of ROM | **Structural (also occurs in TAS #1715 at frames 5552 & 12479!)**: unguarded `$0300` writes + 6 independent `FloateyNumbers` slots + cross-frame `$0773 == 6` accumulation | Root cause of whole-game non-convergence; bounded in scrolling-locked World 8-4 Bowser room & Title Screen |
| **SO #3** | `$B91E..$B948` (`Setup_Vine`) | Unguarded `INC $0398` -> stack smash at `$C9A0` | **Structural:** once-only linear vine block consumption in `$0500..$069F` | Proved unreachable in World 1-1 & 8-4; needs 1-bit linear flag for vine levels |

---

## 4. Facts Required for the Lower Bound (S3–S6 and Oracle Dependence)

Status labels:
- **Certified (`smb_title.cert` / `smb_w84.cert`)**: checked directly by `vsa --query-*` over the converged CFG and re-validated by `check`.
- **Full-ROM static + trace measured**: verified across the full 32 KiB ROM instruction decoding and corroborated against the `1715` console trace (17,868 frames) and 18 published `(W)` runs; not yet proved by a single whole-game certificate due to SO #1–#3.

### S5: Horizontal Progress, Speed Bounds, and Non-Speed Position Writes

1. **Range of Player Horizontal Speed (`$0057`, signed 1/16 px/frame):**
   - **Certified in World 8-4 (`smb_w84.cert`)**: `$0057` takes **exactly 81 values**, `[-40..+40]` (`$D8..$28`).
   - Clamping sites confirmed directly by `--query-writes 0057`: `$B5F7` clamps positive speed to `MaxRightXSpdData` (`$B443..$B446`: `{+$28, +$18, +$10, +$0C}` = `{+40, +24, +16, +12}`); `$B615` clamps negative speed to `MaxLeftXSpdData` (`$B440..$B442`: `{-$28, -$18, -$10}` = `{-40, -24, -16}`); `$B02C`, `$B5C0`, `$D958`, `$DE8E`, `$DF6D` zero `$57`; `$DE1A` sets `+$18` (coin/pipe); `$B221/$B22B` set `+$08/$00` (auto-walk).
   - **Measured on `1715` console trace**: signed range `[-40..+40]`, exact 81 distinct values.

2. **Maximum 1-step advance of the left edge of the screen (`$071A:$071C`) in a level:**
   - **Full-ROM static + trace measured** (in `smb_w84.cert`, scrolling is locked at `$073F = $EC` so advance is `0`):
   - All in-level writes to `$071A` (`ScreenLeft_PageLoc`) and `$071C` (`ScreenLeft_X_Pos`) occur in `ScrollScreen` (`$AF93..$AFDF`, writes at `$AFD4` and `$AFDF`), plus level initialization (`$8FFE`) and Castle Loop Maze rewind (`$C0A2`, which **decreases** `$071A` by 4 pages—a nuance on the `lift-common.md` hint that `$071A:$071C` never decreases within an area: it never decreases *except* when looping back in castle mazes 4-4/7-4/8-4 at `$C0A2`!).
   - `ScrollScreen` (`$AF93..$AFDF`) adds `Y <= $06FF` to `$071A:$071C`, where `$06FF` is the sum of:
     - `MovePlayerHoriz` (`$BF09`, stored at `$B369` and `$B3B6`): integer pixel step of `$57 ∈ [-40..+40]` plus subpixel carry from `$0400`, which is **at most `+3` px/frame** (`floor((40 + 15) / 16) = 3`);
     - plus `$03A1` (`$AF97: ADC $03A1`), the horizontal moving platform delta written at `$D62A` (`MovePlayerWithPlatform`, nonzero only in levels with horizontal moving platforms, adding up to `+1` px/frame; zeroed at `$B030` on screen clamp).
   - Therefore: **at most `3` px/frame** in areas without horizontal moving platforms (measured max on `1715`: `3` px/frame at frame 259), and **up to `4` px/frame** when riding a rightward-moving horizontal platform!

3. **Every write site changing Player X position (`$006D` page, `$0086` pixel) other than own speed (`$BF40/$BF46`):**
   - **Certified sites reachable in World 8-4 (`smb_w84.cert`)** plus **Full-ROM static audit** (9 total write pairs, 8 other than speed):
     - *Own speed (normal physics):* `$BF40 / $BF46` (`MoveObjectHoriz`, `X == 0`).
     - *Level / area entry initialization:* `$9134 / $9168` (`PlayerEntrance`, triggered when `$0E == 0` entering an area).
     - *Screen-edge horizontal clamp (certified in `smb_w84`):* `$B01A / $B021` (`CheckPlayerBounds`, clamps player inside `[ScreenLeft, ScreenRight]`).
     - *Vine side-switch (certified in `smb_w84` CFG):* `$B410 / $B417` (`ClimbVine`, offsets player `±6` px when switching vine sides).
     - *Underwater whirlpool pull:* `$B81F / $B833 / $B839` (Worlds 2-2, 7-2; pulls player `±1` px on alternate frames `$09 & 1`).
     - *Castle loop maze rewind:* `$C091` (Worlds 4-4, 7-4, 8-4; subtracts `4` pages from `$6D`, `$071A`, `$071B`, `$0725` on wrong maze path).
     - *Horizontal moving platform carry:* `$D619 / $D628` (`MovePlayerWithPlatform`, triggered when standing on a horizontal moving platform).
     - *Solid-block / wall-clip ejection (certified in `smb_w84`):* `$DEAD / $DEBA` (`BlockBufferColli`, snaps player X to a metatile boundary upon horizontal solid-tile collision).
     - *Wall collision pushback (certified in `smb_w84`):* `$DF79 / $DF7F` (`ImpedePlayerMove`, shifts player `±1` px and clears `$57 = 0`).

### S6: Route Graph (Every Write to World `$075F`, Level `$075C`, Area `$0760`, AreaPointer `$0750`)

- **Certified in `smb_w84.cert`:** zero writes to `$075F`, `$075C`, or `$0760` during active World 8-4 gameplay; only `$9C06` loads `$0750` on area exit/reload.
- **Full-ROM static audit of every write site in the 32 KiB image:**
  1. **Title Screen / Game Start (`$830E`, `$8316`):** writes `$075F = A` (world `0`, or selected world when `$07FC != 0` hard-mode/world-select unlock—which is `$00` from power-on all-`$00` RAM) and `$0760 = 0`; `$90CC` resets `$075C = 0`.
  2. **End of Normal Level / Flagpole (`$B2FD`, `$B315`):** reached when `OperMode == 1`, `OperMode_Task == 3`, `StarFlagTaskControl ($0746) == 5`. Increments `$075C` (`LevelNumber`) and `$0760` (`AreaNumber`), then calls `$9C03` (`$9C06: STA $0750`) and `$B213` (`$0772 = 0`). (Sub-area exit via `$B098: JMP $B315` increments `$0760` without incrementing `$075C`.)
  3. **End of Castle / Victory of Worlds 1-4..7-4 (`$846F`, `$8472`, `$8478`):** reached in Victory Mode (`$0770 == 2`) when `$07A1 == 0` (`WorldEndTimer`) and `$075F < 7` (`CPY #$07; BCS $8487`). Sets `$0760 = 0`, `$075C = 0`, increments `$075F` (`WorldNumber`), calls `$9C03` (`$0750`), sets `$0770 = 1, $0772 = 0`. (When `$075F == 7`, i.e., World 8-4, `$846B` branches to `$8487`—ending the game, which is the Clock End condition `$0770 == 2 && $075F == 7`.)
  4. **Warp Zone Pipe (`$DF26`, `$DF2F`, `$DF3B`, `$DF3E`):** reached when entering a pipe with `WarpZoneControl ($06D6) != 0`. Indexes `$87F2` (`WarpZoneNumbers = [4,3,2,0, 36,5,36,0, 8,7,6,0]`) by `((($06D6 & 3) << 2) + pipe_slot)` (where `pipe_slot ∈ {0,1,2}` is chosen by player X `$86` against `$60` and `$A0`), writes `$075F = entry - 1`, `$075C = 0`, `$0760 = 0`, and loads `$0750` from `$9CBC[$9CB4[Y]]`.
     - **Important S6 route-graph edge (Minus World):** When `($06D6 & 3) == 1` and `pipe_slot ∈ {0, 2}` (reachable in World 1-2 via wall-clip before the Warp Zone text loads, or World 4-2), `$87F2` yields `$24` (`36`, blank tile), setting `$075F = $23` (`35`, World 36-1), which reads past the 8-byte `WorldAddrOffsets` table `$9CB4..$9CBB` into the looping underwater Minus World. Any S6 route-graph proof must account for `$06D6` and either include the dead-end Minus World node or prove it cannot reach World 8-4.
  5. **Sub-area / Pipe Entry AreaPointer (`$C242: STA $0750`):** reached from `EnemyData` area-change records (`row == $0E`, 3-byte records) to load sub-area pointers without modifying `$075F` or `$075C`.

### S4: Timers Gating Level Changes and the 21-Step Counter (`$077F`)

- **Timer architecture (full-ROM static, `$80FB..$8117`):**
  - When unpaused (`$0776 == 0`), `$8102: DEC $077F` counts down 21 NMI steps (`$14` down to `$00`, underflowing to `$FF` and reloading `$14` at `$8107..$8109`).
  - Short timers `$0780..$0794` decrement every unpaused NMI step.
  - Long timers `$0795..$07A3` decrement **only** on the 1-in-21 step when `$077F` reloads.
  - **Pause nuance (`$80FB..$80FE`):** When paused (`$0776 != 0`), `$80FE: BNE $8119` skips the entire timer loop (halting `$077F` and `$0780..$07A3`), whereas the RNG (`$811B..$8136`) still steps! Pausing only increases frame count, so this remains sound for a lower bound.
- **Does every way of leaving a level wait on the 21-step counter `$077F`?**
  - **Every inter-level / inter-world transition before World 8-4 Victory: YES.**
    - *Flagpole -> next level (`$B2FD`):* gated **twice** by `$077F`—first by `$0796,X` (set to `$06` at `$D39B`, polled at `$D3A5` before incrementing `$0746` to `5`), then by `ScreenTimer` (`$07A0`, set to `$07` at `$88A7` when `$0769 == 0`, polled at `$889D`).
    - *Castle Axe 1-4..7-4 -> next world (`$8478`):* gated **twice** by `$077F`—first by `WorldEndTimer` (`$07A1`, set at `$845A`, polled at `$8461`), then by `ScreenTimer` (`$07A0` at `$889D`).
    - *Warp Zone pipe -> next world (`$DF26`):* pipe walk-in uses 1-frame counter `$06DE` (`$B20B`), leaves `$0769 == 0`, and enters `ScreenRoutine`, which **waits on `$07A0` (`$889D`, 21-step timer)**.
  - **Two exceptions that do NOT wait on `$077F`:**
    1. *World 8-4 Victory (`$0770 = 2, $075F = 7`):* triggered immediately on the frame Mario touches the 8-4 Axe—so the final level is **not** quantized to the 21-frame rule.
    2. *Intra-level sub-area transitions (bonus pipes, 1-2/2-2/4-2/7-2 pipes, vines):* `$B095: INC $0769` sets `DisableIntermediate`, causing `ScreenRoutine` (`$86BD: LDA $0769; BNE $86E0`) to **skip `$07A0` completely** and draw the sub-area immediately.

### S3: Random Number Generator (`$07A7..$07AD`)

- **Writes to `$07A7..$07AD`:**
  - **Certified in both `smb_title.cert` and `smb_w84.cert`, and confirmed by full-ROM static scan:**
    - In Reset: `$8039` (`STA $07A7`, seeding bit 7 `$A5`). (`InitializeMemory` `$90CC` stops below `$0770` and does not touch `$07A7..$07AD`.)
    - In the NMI handler: **ONLY `$8131` (`ROR $07A7,X`, looped `X = 0..6` at `$811B..$8136`)** writes `$07A7..$07AD`! Nothing else in the entire NMI handler writes any byte of `$07A7..$07AD`.
    - Because `$80FE: BNE $8119` jumps directly to `$8119` (`INC $09`) -> `$811B` (RNG loop), the RNG steps **unconditionally once per NMI handler**, even when paused (`$0776 != 0`).
- **Reads of `$07A7..$07AD`:**
  - *Self-stepping (certified):* `$811F` (`$07A7`), `$8126` (`$07A8`), `$8131` (`$07A7,X`).
  - *Certified gameplay reads in World 8-4 (`smb_w84.cert`):* `$B9C9` (`$07A8,X`), `$BA94` (`$07A8`), `$BA9B` (`$07A8`), `$C5CC` (`$07A7,X`), `$C601` (`$07A7,X`), `$D0DE` (`$07A7,X`), `$D12D` (`$07A7,X`).
  - *Additional gameplay reads across all worlds (full-ROM static scan):* `$B6F9` (`$07A8,X`), `$C378`, `$C407`, `$C427`, `$C4B0`, `$C4CA`, `$C4EA`, `$C4F1`, `$C6AC`, `$C6D1`, `$C9B8`, `$CA2E`, `$CA41`, `$CA51`, `$CB92` (enemies: Hammer Bros, Cheep-Cheeps, Bloopers, Bullet Bills, Lakitu, Spiny, Bowser, bubbles/fireworks).
  - *Dummy-read skip-trick instructions (full-ROM static):* `$996A` and `$997B` (`BIT $07A9`, used to skip 2-byte `LDA #$07`; flags overwritten immediately without branching on `$07A9`).

### Oracle Dependence (Hardware Register Reads `$2000..$7FFF` Excluding Controllers)

- **Certified in `smb_title.cert` & `smb_w84.cert`, and confirmed by full-ROM static scan:**
  - **Reset (`$800A`, `$800F`, `$8E19`):** `$2002` VBL polling (`BPL`) and PPU latch reset; value discarded.
  - **NMI handler (`$80A6`, `$8EDD`, `$8E19`, `$8178`):** `LDX $2002` / `LDA $2002` to clear PPU address latch / VBL flag; register immediately overwritten without reaching RAM.
  - **NMI sprite-0 hit wait (`$813D`, `$8150`):** `LDA $2002; AND #$40; BNE/BEQ` waits for bit 6 clear then bit 6 set; `A` is immediately overwritten (`LDA $0776`) on exit. No RAM byte depends on `$2002`.
  - **Title Screen CHR-ROM RLE read (`$8716`, `$8719`):** The **only** oracle read in the entire game that reaches RAM. `$8716` is the dummy PPU `$2007` read; `$8719` (`LDA $2007; STA ($00),Y`) copies CHR-ROM title-screen nametable data into `$0300..$03FF` (`VRAM_Buffer1`) on a single frame during Title Screen init (`$0770 == 0, $0772 == 1, $073C == 13`). It is flushed to VRAM and zeroed on the next NMI and never affects gameplay, physics, timers, or RNG.
  - **Controller ports (`$8E6D: LDA $4016,X`):** Reads both ports 8 times; `$8E72..$8E77` extracts `(bit0 | bit1)` and discards open-bus bits 2..7.
  - *(Note on `smb_w84.cert` query output:* `$8EE2/$8E96/$8E9C/$8EB9` (`WriteBufferToScreen`, PPU `$2007` writes only) and `$F743..$F83A` (sound engine data pointers) showed un-paired `Ptr16` reads touching `$7FFF/$7CFB`, writing only to PPU/APU registers or audio RAM, never affecting gameplay state.)*

---

## 5. Soundness Testing

1. **Exact concrete L interpreter (`tools/lift/vsa/exact.c`) vs console trace (`smb.ratnes.ramtrace.gz`, TASVideos 1715):**
   - Reset RAM matched trace frame 3 on **2,048 / 2,048 bytes**.
   - Across all 17,868 frames, `exact` matched **17,844 / 17,846** non-lag step boundaries on all **2,048 / 2,048 bytes** bit-for-bit. The **only** 2 differing frames were frames 28–29 (`DrawTitleScreen` `$8719` reading CHR-ROM via `$2007`, which is an oracle in L).
2. **Certified invariants vs console RAM trace (`1715`) and all 18 valid `(W)` published `.pad` runs:**
   - `smb_title.cert`: **26 / 26** non-lag step-boundary frames in scope of `1715` (`fr = 3, 6..30`, including frames 28–29 where `$2007` oracle read occurs!) are strictly inside **I**. (Frames 4–5 are verified mid-NMI lag frames during `InitializeGame`, stack `$01F8:$01F9 = $8FD3`.) Across all **18 / 18** valid published `(W)` runs replayed with `exact`, **468 / 468** in-scope step boundaries are strictly inside `smb_title.cert` (`0` outside).
   - `smb_w84.cert`: **15 / 15** World 8-4 gameplay frames (`fr = 17850..17864`) of `1715` are strictly inside **I** (all 2,048 bytes).
3. **Random concrete state soundness (`exact sample-cert`):**
   - `smb_title.cert`: **2,000 / 2,000** random concrete states drawn from in-scope idle partitions, stepped one full NMI handler with random P1/P2 inputs (`0..255`) and random oracle bytes (`use_rng_oracle = true`), landed inside **I** (`1,917` stayed in-scope, `83` exited cleanly) with **0 failures** and **0 side-condition violations**.
   - `smb_w84.cert`: **2,000 / 2,000** random concrete states stepped with random P1/P2 inputs and random oracle bytes landed inside **I** (`1,681` stayed in-scope, `319` exited cleanly) with **0 failures** and **0 side-condition violations**.
4. **Exhaustive single-instruction transfer tests (`tools/lift/vsa/test_transfer.c`) & synthetic ROMs (`tests/test_lift_vsa.py`):**
   - Exhaustive `65,536 × 9` binary ALU pairs (`ORA, AND, EOR, ADC/SBC C∈{0,1}, CMP, BIT`), `512 × 24` unary/transfer/stack ops, exhaustive `256`-case branch/ROM-inverse/carry-split refinement checks, and `AM_IZY` carry-split tests all pass.
   - Synthetic NROM images via `tests/harness.py` verify masked indices, compare-bounded indices, auto-detected JumpEngine dispatchers, unbounded write/JumpEngine error reporting, `$2002`/NMI side-condition rejection, and 5 distinct certificate-tampering rejections.

---

## 6. Certificate Format and What a Proved Rattle Checker Must Implement

The standalone checker (`tools/lift/vsa/check.c`, ~640 lines of C) shares **zero** fixpoint,
worklist, call-string, loop-detection, or partitioning logic with `vsa.c`. A proved Rattle checker
in `crates/lift/` needs to implement only the following `#[total]` components:

1. **Data types (`domain.h` + `abs_step.h`):**
   - `Val` (`[u64; 4]`) with `join` (`|`), `meet` (`&`), `subset` (`(a & ~b) == 0`), and `is_bot`.
   - `AbsState`: 4 registers (`Val`), 2 flag bitmasks (`p_can0, p_can1`), `ram: [Val; 2048]`, 4 side-condition bytes `(nmi_en, nmi_disabled, vbl_cleared, in_reset)`, lightweight `Provenance` predicates, and `Ptr16Slot` (optional if pointers are partitioned).
2. **One proved sound single-instruction transfer function** `abs_step_instr` over the 151 official 6502 opcodes (plus `abs_nmi_entry`, `abs_refine_branch`, and `abs_step_jump_engine` gated by a proved `nrom_is_jump_engine` bytecode check against the ROM). Every diagnostic (`illegal_op`, `out_of_rom`, `side_cond_fail`, `stack_corrupt`, `unbounded_write`, `unbounded_rts`, `indirect_jmp`) rejects the certificate.
3. **One linear verification pass** over the certificate file (`cert.h` format `RATVSA01`):
   - Verify ROM hash and initial-state inclusion (`init_st ⊑ nodes[init_node_id]`).
   - For every in-scope idle node, verify `abs_nmi_entry(state) ⊑ nodes[nmi_target]`.
   - For every body node, replay `straight_steps` straight-line / deterministic-branch instructions, execute the terminal instruction (or re-verified JumpEngine dispatch), exhaustively case-split on any declared partition RAM byte(s) `split_addrs` (sound because `⋃_{v ∈ ram[a]} γ(S|_{ram[a]=v}) = γ(S)`), and check `leaf ⊑ nodes[t]` for some declared target `t`.
   - Verify every node was checked (or, for a scoped level invariant, every unchecked idle node provably satisfies the exit predicate `¬P`).

### What the Domain Needs Next for Whole-Level / Whole-Game S5 Invariants

To close arbitrary scrolling levels (like World 1-1 through World 8-3) for S5 without hitting SO #1–#3, the domain needs **three small, targeted relational extensions** (all compatible with a small Rattle checker):

1. **Per-column `(area, page, col)` indexing for `AreaParser` (eliminates SO #2):** already required by S5's coarse state ("this area, scrolled to X"). At a fixed `($0750, $0725, $0726)`, `$0734` (`StaircaseCounter`) and `$072D..$0732` are concrete constants.
2. **1-bit linear flags for once-only level mutations (eliminates SO #3 and cross-frame coin `$0773 == 6` in SO #1):** one bit per vine block (`vine_bumped ∈ {0, 1}` -> cell != `$56/$5B` once bumped) and a finite counter/cooldown bounding consecutive `$0773 == 6` frames from `$C2` coin pickups (e.g., player speed `<= 4 px/frame` vs 16 px tile spacing means at most one `$C2` pickup every 4 frames, or linear per-column coin masks).
3. **A small sum/cardinality invariant for `VRAM_Buffer1` (`$0300`) and `$0340` (addresses SO #1):** track the cardinality `# {X ∈ 0..5 : $0110[X] != 0 && $012C[X] == $2B}` alongside the exact `(area_task=$071F, vram_ctrl=$0773, $0300, $0340)` tuple. Because `$0300` *really* reaches `$43` and overwrites `$0340` in TAS #1715 (frames 5552 and 12479), any sound whole-game proof cannot assume `$0300 <= $3F`; it must track `$0300` accurately past `$3F` and prove that whenever `$0300` touches `$0340`, either `$071F == 0` (so `$AF8C` clears `$0340` before the next `RenderAreaGraphics`) or the overwritten `$0340` byte stays small enough (`< $90`) that `RenderAreaGraphics` never reaches `$03E4..$03EE`.
