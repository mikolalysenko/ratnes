# Static Invariant Analysis of NROM Images (Issue #25)

This document records the static abstract-interpretation (Value-Set Analysis) study of the lifted
machine **L** ([docs/optimality.md](optimality.md)), implemented under `tools/lift/vsa/` with tests
in `tests/test_lift_vsa.py`. All tools read any NROM cartridge image at run time and contain no
game-specific tables, physics, or hard-coded addresses; every address below was measured from the
target image (`Super Mario Bros. (W) [!]`) via the analyser, standalone checker, and console traces.

> **Withdrawn, 2026-12-20: nothing on this page is a checked bound.** A read-only review of
> `check.c` and the step it shares with the analyser
> ([#32](https://github.com/mikolalysenko/ratnes/issues/32)) found that the checker accepts
> false certificates, and every one of its scripts was rerun on a clean build of this folder.
> The plainest: a hand-built certificate of one node, whose only edge executes no instruction
> and returns to its own node, is accepted for any program with any bound. Others: the
> recogniser for jump-table dispatch keeps one target of several; a compare against a table at
> the top of ROM whose index wraps is evaluated against the wrong memory; a push with a
> multi-valued stack pointer bypasses the relational budget; an interrupt taken in the reset
> code's window or in a long handler is not modelled; the dummy reads of indexed modes and the
> first write of a read-modify-write are missing. Read every "certified" and "checked" below as
> "accepted by `check`". What the analysis observed about the game (where its code stays in
> bounds only by facts relating several bytes, and the two overflows that are real) stands as
> observation; both overflows were confirmed on the console ([lift-attack.md](lift-attack.md)).
> The repair is in progress, with each of the reviewer's programs as a test.

## Round 2 in brief

What the second round added, in words; the measurements behind each line are in sections 7 to 9,
and everything that names this game's code or data is in the private work folder.

- **A first bound from power-on, on the tool's own model.** The standalone checker accepts a
  certificate that, from power-on with RAM all `$00`, however long the title screen and the
  demonstration are left to run and whatever both controllers do, the end condition of
  [optimality.md](optimality.md) is not met within **173 steps after the first step on which
  Start is held**. It is the first result here that passes through the whole title and
  demonstration loop, which is unbounded in time, and into play: 153 steps of fixed screens and
  20 steps of the first level.
- **It is not yet a bound for the theorem.** It is a statement about this tool's C model of the
  game's code, checked by a C program, and the conditions that program enforces are the tool's
  own: no undocumented opcode, no jump or return outside the cartridge, no write through an
  unbounded index, no write onto the live stack, and the vertical-blank flag read between
  disabling and re-enabling the interrupt. They are not the safety check of Theorem R1, which
  also requires the interrupt flag to stay set and forbids a read-modify-write at the controller
  port. Section 6 lists what would have to change.
- **It stops at 174 because the display buffer really overflows.** Of the four places where the
  game's code stays in bounds only because of facts that relate several bytes, two are real
  overflows from the theorem's starting conditions (the display buffer, and the scan for a free
  object slot), shown on the tool's model by two new input sequences; the attack campaign had
  already confirmed both kinds on the console ([lift-attack.md](lift-attack.md)). The other
  two (a staircase counter and a vine counter) would be discharged by two small relational
  domains added this round, which are tested on synthetic images only: nothing about those two
  counters is certified on this game.
- **The first level does not close.** With both relational domains switched on, an invariant
  scoped to the first level aborts after 5.4 seconds on the display buffer alone. An invariant
  for this game therefore has to bound what the overflow can damage, not exclude it.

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
| **Conditional partitioning** | `--partition`, up to 24 rules: a byte; a byte under a condition on other bytes; a byte modulo a number; a byte split afresh on every step | Keeps phase and state-machine bytes correlated only where it matters (during a recorded demonstration, or during a fixed wait), so that a split needed in one part of the game does not multiply the rest. |
| **Ghost step counter and controller model** | `ghost_tick` in `0` (before Start), `1..N-1`, `N` (saturated); `start_mode` in `{0, 1}`; the strobe and the two ports' shift counters | Counts steps since the first step on which Start can be seen, saturating at `--bound N`. Before Start, every idle node has two edges: Start low on both ports, or anything on both. Start is constrained only where the code has provably strobed and is reading the bit that carries it; any other read of `$4016`/`$4017` is unconstrained. |
| **Modular difference of two bytes (`RelDiff`)** | `--rel-diff A-B`, up to 4 pairs: the exact set of `(ram[a] - ram[b]) mod 256` | Keeps two counters that move together related across paired decrements and sign tests, without splitting on either. |
| **Linear budget (`RelBudget`)** | `--rel-budget CTR:LO-HI:W1[/W2]`, up to 2: `ram[ctr] + #{k in [lo..hi] : ram[k] in {w1, w2}} <= sum`, with alias tracking through `(zp),Y` | States that each marked cell can be consumed once and that the counter counts the consumed ones, across a read, a compare, an overwrite and an increment. |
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

## 6. Certificate format and what a proved checker would need

The standalone checker (`tools/lift/vsa/check.c`, about 1,070 lines of C) shares no fixpoint,
worklist, call-string, loop-detection or partitioning logic with `vsa.c`. Format `RATVSA02`
stores abstract RAM as content-addressed chunks of 32 × 64 bytes (the 173-step certificate's
5.68 million nodes take 1.7 GB instead of more than 300 GB), has a header for a bounded
certificate (`bound_n`, the goal clauses, the idle edges), and an optional section for the two
relational domains.

The proved checker is `crates/lift`, with its own format; this is how the
two relate, measured against section 3 of [optimality.md](optimality.md).

1. **Counter and potential.** That section labels each member with a lower bound `h` on the
   steps remaining. The forward counter `g` here corresponds to `h = N - g`: `g = 0` (before
   Start) has `h = N`, a step costs nothing before Start and one after, and the saturated
   member `g = N` is the member with `h = 0` that contains everything.
2. **Before Start.** The certificate folds any state that returns to the title screen after
   Start into the `g = 0` member. That is sound because `g = 0` is checked to be free of the
   goal and `h` is at most `N` everywhere.
3. **The side conditions are not R1's.** `check.c` rejects an undocumented opcode, a jump or
   return outside the cartridge, a write through an index it cannot bound, a write onto the
   live stack, an indirect jump it cannot resolve, and a missing read of `$2002` between
   disabling and re-enabling the interrupt. Theorem R1's check is four conditions: the program
   counter in `$8000..$FFFD`, the interrupt flag set, no `BRK`, no read-modify-write whose
   effective address is `$4016`. The tool tracks the interrupt flag but raises nothing when it
   may be clear, does not reject `BRK` everywhere (the step function models it as a jump through
   the vector), and has no rule for the fourth.
   Until those four are enforced at every instruction, a certificate in this format says
   nothing about the console.
4. **What a proved checker would take from this.** Flat slices and no IO inside `crates/`;
   an explicit `h` per member and explicit edges tagged by input class, tied to the proved
   controller model; and no replay of the analyser's refinements inside the checker: either each
   transfer rule is proved once, or the certificate carries explicit split edges at branches and
   table lookups so that the checker verifies only set transfers, inclusions, the side
   conditions and the inequalities on `h`. The 173-step certificate uses neither relational
   domain.

## 7. The 173-step certificate

### 7.1 Why the counter is sound

`ghost_tick` counts runs of the interrupt handler since the first one that can see Start held
on either controller.

1. **No instruction reads the counter.** Only a read of a controller port consults
   `start_mode`, and only on the bit that carries Start, and only when the strobe and shift
   counters are concrete. With `start_mode = 0` that bit is low on both ports; with
   `start_mode = 1` every bit of both ports is free. Together the two edges cover every pair of
   controller bytes.
2. **Every transition keeps it.** Power-on lands in `g = 0`. From `g = 0`, Start low stays at
   `0` and anything else goes to `1` (or stays at `0`, by the folding above). From `1 <= g < N`
   the next step is `g + 1` (or `0`), never further. `g = N` is a sink that needs no check.
3. **The goal is excluded between steps too.** The checker tests the goal clauses at every idle
   node with `g < N` and at every instruction boundary inside every body node with `g < N`,
   because a console frame can end in the middle of a handler that overran.
4. **A step is at least a frame.** Every body node with `g < N` passes the `$2002` condition,
   so each handler run consumes at least one vertical blank, and the step that first reads
   Start is no earlier than the frame on which it is first held.

### 7.2 Closing the game before Start

Left alone, the game waits on the title screen, then plays a recorded demonstration of the
first level and returns to the title. A bound that starts at the first Start press has to
contain all of it, for any length of wait.

The demonstration ignores the controllers except for Start. Merged across frames, the
analysis loses the demonstration player's position and then sees it run into anything. Split,
during the demonstration only, on the frame counter modulo four, on a three-phase counter the
game keeps for sprites, and on the two bytes that index the recorded input, it resolves into
**12 exact trajectories** that all return to the title screen's idle set: 13,419 idle
partitions before Start, 2,213,748 nodes, no diagnostic.

### 7.3 The 173 steps, and what stops the 174th

- Steps 1 to 153: from Start through the screens before the first level, with no step of play.
  The game keeps a counter with a period of 21 steps; splitting on it during these screens
  keeps all 21 phases at which Start can arrive exact.
- Steps 154 to 166: the first 13 steps of play, before the screen begins to scroll. The
  display buffer is emptied on every step.
- Steps 167 to 173: the screen scrolls. While it does, the game leaves the first display
  buffer unemptied from one step to the next.

At the entry to play the 21 phases merge. From then on, in the abstract state, two routines
that append to the first display buffer can both do so on consecutive scrolling steps. At step
173 its offset passes the end of the buffer and the byte after it, which is the second buffer's
offset, is overwritten. At step 174 the writes indexed by that byte reach a byte that another
routine uses as an index into the zero page, an object-type byte is overwritten there, and a
dispatch on it leaves the cartridge. Whether a real input sequence does this at that point is
not known; the abstract state cannot exclude it, and section 8.1 shows that the first link of
the chain is real elsewhere in the game.

Splitting further does not help: the certificate already grows by about 120,000 nodes a step
there (5.68 million in all; 982 s and 3.6 GB to compute, 109 s and 1.8 GB to check), and the
two splits that would keep the phases apart multiply that by 8 or by 21 without touching the
cause.

The analyser's command line (its partition rules and goal clauses are parameters of this
game) and its log are in the private work folder, with the certificate's SHA-256.

### 7.4 Tests on the certificate

1. **Console traces.** On 20 RAM traces from the console, among them one of 40,100 idle frames
   covering 25 rounds of the demonstration and one of 5,000 frames with Select pressed, every one of the 48,695 idle boundaries that is not a lag frame lies inside
   the certificate, and no frame of the 1,031,180 meets the goal before the bound. 801 frames
   are lag frames, recognised by the game's random-number bytes not having moved.
2. **Random states.** 2,000 of 2,000 concrete states drawn from the 17,257 unsaturated idle
   partitions, stepped once with random controller bytes and random bytes for the hardware
   reads the model leaves open, land inside the certificate.
3. **Tampering.** Seven changes to the certificate are each rejected: the bound raised by one;
   an active node's counter raised, and lowered; a pre-Start node's counter raised; the last
   node dropped; the last idle edge dropped; a byte of the image's hash flipped.
4. **Rechecked at intake** with the checker rebuilt from the committed source: accepted, same
   counts.

## 8. The four places, and the first level

### 8.1 The display buffer: a real overflow

In the published run this project times against, the first display buffer's offset passes
the end of the buffer twice, both times at a flagpole, and the next five bytes are
overwritten. Nothing comes of it there: the routine that would use the overwritten offset
does not run before the next area is set up, which clears the page.

A constructed input sequence makes it matter. It is 5,042 steps from power-on: a published
run with 12 neutral frames inserted at the entry to one level, which shifts the alignment
between scrolling and score updates. On one step the offset passes the end of the buffer,
another routine stores a value into the overwritten second-buffer offset, and in the same
handler run the routine that fills the second buffer writes 28 bytes beyond it. One of those
bytes is a flag that the sprite code branches on. It is read 28 times over the next steps, and
ordinary enemies are drawn through the branch meant for one particular boss.

This sequence was run on the tool's model only. The attack campaign replayed an overflow of
the same buffer, with the second buffer's offset overwritten and then used, on the console.

### 8.2 The staircase counter: a domain that would discharge it

A counter is decremented with no test for zero; it is safe because it moves in step with
another byte and because of how staircases are laid out in the level data. `RelDiff` keeps the
difference of the two bytes exact, and a sign test on one then excludes zero on the other
before the decrement.

Tested exhaustively at the level of single instructions and end to end on a synthetic image
(without the option the analysis aborts on an underflow; with it, it converges, the checker
accepts and 300 of 300 random states pass). Not certified on this game: the level-data
property was checked by a scan of the image, and no certificate here uses the domain.

### 8.3 The vine counter: a domain that would discharge it

A counter is incremented with no upper test; it is safe because each block that triggers the
increment is replaced when it is hit, so each can be consumed once. `RelBudget` states that as
a conserved sum, with the alias tracking that the read-compare-overwrite sequence needs.

Tested the same way on a synthetic image (300 of 300). Not certified on this game.

### 8.4 The scan for a free object slot: a real overflow

[smb-tricks.md](smb-tricks.md) left open whether this one can be reached on the unmodified
cartridge. On the tool's model it can: an input sequence of 39,744 steps from power-on, which
leaves a published warpless run inside a castle, has all five ordinary object slots occupied
when the game looks for a free one. The scan runs on into the sixth slot, which belongs to
power-ups; a flag and then an object type are written there, and the power-up handler and the
sprite dispatch both act on them.

Run on the tool's model only. The attack campaign replayed the same overflow, in another
castle, on the console.

### 8.5 The first level does not close

With both relational domains on, the analysis was scoped to the first level and started
from a state of the published run in which the screen is scrolling. It aborts after 5.4
seconds (45,975 nodes, 76 partitions) on the display buffer alone: in the abstract state the
writes beyond the second buffer reach a byte that an object handler uses as an index, and its
next write lands on the live stack.

So the remaining obstacle to a level-wide invariant in this domain is one mechanism. Because
it is real, the invariant has to bound it: how far the first buffer's offset can go, which
values can land in the second buffer's offset, which bytes the writes beyond it can reach, and
that every later read of those bytes is safe for every value they can then hold.

## 9. What is certified, and what is measured

| Statement | Status | How |
|---|---|---|
| The goal is not met within 173 steps of Start, from power-on, on the tool's model | **Checked by the C checker** | `check` accepts; 48,695 of 48,695 console boundaries inside; 2,000 of 2,000 random states; seven tamperings rejected. Not R1's safety check, not the proved checker |
| Invariants of the title screen and of the last room | **Checked by the C checker** | As in section 1 |
| The two relational domains | **Tested** | Exhaustive transfer tests; synthetic images end to end |
| The two overflows reaching further (8.1, 8.4) | **Exhibited on the model** | Stepped from power-on on `exact`; not yet replayed on the console |
| The staircase and vine counters on this game | **Not certified** | A scan of the image for the first; nothing for the second |
| The first level | **Does not close** | Section 8.5 |
