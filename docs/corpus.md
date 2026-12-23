# Comparison Corpus

Inventory of benchmark ROMs, published TASVideos runs, hardware hard cases, extreme runs,
and freely distributable homebrew collected in `tools/compare/corpus/`.

> **Another emulator is not hardware.** Agreement with a reference emulator pins nothing
> and removes no `UNPINNED` mark. Disagreements are leads; hardware tests and documentation
> settle who is right.

## Summary counts

| Manifest | Entries | Details |
| --- | ---: | --- |
| `smb_runs.json` | 50 | 13 current, 37 obsolete; 20 clean `.pad`, 2 `.pad` with issues, 28 legacy skipped |
| `nes_runs.json` | 684 | Current NES publications matched to supported boards (mappers 0, 1, 2, 3, 4, 7) |
| `hard_cases.json` | 107 | From 57 groups on NESdev `Tricky-to-emulate_games`; 95 in index, 74 on supported boards, 47 with TASVideos runs (42 supported; 78 runs fetched: 58 clean `.pad`, 10 `.pad` with issues, 10 legacy skipped, 0 failed) |
| `extreme_runs.json` | 26 | 22 matched to supported boards; 14 clean `.pad`, 12 `.pad` with issues |
| `benchmark_roms.json` | 61 | Entries on NESdev `Emulator_tests` beyond the first set; `tools/fetch-test-roms.sh` now fetches 24 of these and 71 of all entries |
| `homebrew.json` | 9 | Freely distributable homebrew with license sources; 6 fetched, 2 already in `nes-test-roms/other/`, 1 blocked by HTTP 403 |

## 1. Super Mario Bros. published runs (`smb_runs.json`)

All 50 TASVideos publications for `gameId=1` (`Super Mario Bros.`), current and obsolete.
Because TASVideos stores iNES 1.0 full-file hashes for older GoodNES entries while the local
No-Intro archive uses NES 2.0 headers, API-level matching fell back to normalized name for
44 runs (6 are FDS or VS. versions not in the NES cartridge index). Inspection of fetched
FM2 headers (`romChecksum`) confirmed `#1715`'s headerless body MD5 (`8e3630186e35d477231bf8fd50e54cdd`)
matches `Super Mario Bros. (World).nes` exactly.

| ID | Status | Category / Branch | Emulator | Frames | Ext | ROM version | Match | Fetch / Convert |
| ---: | --- | --- | --- | ---: | --- | --- | --- | --- |
| [#12](https://tasvideos.org/12M) | obs->242 | warps | Famtasia 5.1 | 18224 | `.fmv` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fmv) |
| [#13](https://tasvideos.org/13M) | obs->262 | warpless | Famtasia 5.1 | 69996 | `.fmv` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fmv) |
| [#242](https://tasvideos.org/242M) | obs->243 | warps | Famtasia 5.1 | 18076 | `.fmv` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fmv) |
| [#243](https://tasvideos.org/243M) | obs->263 | warps | FCEU 0.98.12 | 17995 | `.fcm` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fcm) |
| [#262](https://tasvideos.org/262M) | obs->275 | warpless | FCEU 0.98.12 | 68357 | `.fcm` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fcm) |
| [#263](https://tasvideos.org/263M) | obs->374 | warps | Famtasia 5.1 | 17976 | `.fmv` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fmv) |
| [#275](https://tasvideos.org/275M) | obs->1106 | warpless | FCEU 0.98.12 | 68264 | `.fcm` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fcm) |
| [#314](https://tasvideos.org/314M) | obs->1088 | warps, walkathon | FCEU 0.98.12 | 25335 | `.fcm` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fcm) |
| [#374](https://tasvideos.org/374M) | obs->1022 | warps | FCEU 0.98.12 | 17996 | `.fcm` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fcm) |
| [#620](https://tasvideos.org/620M) | obs->12 | warps | Famtasia 5.1 | 18354 | `.fmv` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fmv) |
| [#621](https://tasvideos.org/621M) | obs->620 | warps | Famtasia 5.1 | 18458 | `.fmv` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fmv) |
| [#661](https://tasvideos.org/661M) | obs->621 | warps | Famtasia 5.1 | 18477 | `.fmv` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fmv) |
| [#662](https://tasvideos.org/662M) | obs->661 | warps | Famtasia 5.1 | 18510 | `.fmv` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fmv) |
| [#663](https://tasvideos.org/663M) | obs->662 | warps | Famtasia 5.1 | 18783 | `.fmv` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fmv) |
| [#664](https://tasvideos.org/664M) | obs->663 | warps | Famtasia 5.1 | 18936 | `.fmv` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fmv) |
| [#665](https://tasvideos.org/665M) | obs->664 | warps | Famtasia 5.1 | 18939 | `.fmv` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fmv) |
| [#782](https://tasvideos.org/782M) | obs->1023 | -3 stage ending | FCEU 0.98.16 | 10692 | `.fcm` | Super Mario Bros. (1985)(Nintendo).fds | none | skipped legacy (.fcm) |
| [#1022](https://tasvideos.org/1022M) | obs->1080 | warps | FCEU 0.98.12 | 17912 | `.fcm` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fcm) |
| [#1023](https://tasvideos.org/1023M) | obs->1105 | -3 stage ending | FCEU 0.98.16 | 10087 | `.fcm` | Super Mario Bros. (1985)(Nintendo).fds | none | skipped legacy (.fcm) |
| [#1080](https://tasvideos.org/1080M) | obs->1330 | warps | FCEU 0.98.16 | 17891 | `.fcm` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fcm) |
| [#1088](https://tasvideos.org/1088M) | obs->1107 | warps, walkathon | FCEU 0.98.12 | 24911 | `.fcm` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fcm) |
| [#1105](https://tasvideos.org/1105M) | obs->1258 | -3 stage ending | FCEU 0.98.16 | 9981 | `.fcm` | Super Mario Bros. (1985)(Nintendo).fds | none | skipped legacy (.fcm) |
| [#1106](https://tasvideos.org/1106M) | obs->1194 | warpless | FCEU 0.98.16 | 67779 | `.fcm` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fcm) |
| [#1107](https://tasvideos.org/1107M) | obs->1111 | warps, walkathon | FCEU 0.98.16 | 24839 | `.fcm` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fcm) |
| [#1111](https://tasvideos.org/1111M) | obs->1243 | warps, walkathon | FCEU 0.98.16 | 24811 | `.fcm` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fcm) |
| [#1194](https://tasvideos.org/1194M) | obs->1331 | warpless | FCEU 0.98.16 | 67729 | `.fcm` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fcm) |
| [#1243](https://tasvideos.org/1243M) | obs->1332 | warps, walkathon | FCEU 0.98.28 | 24662 | `.fcm` | Super Mario Bros. (W) [!].nes | name | skipped legacy (.fcm) |
| [#1258](https://tasvideos.org/1258M) | obs->1365 | -3 stage ending | FCEU 0.98.28 | 9978 | `.fcm` | Super Mario Bros. (1985)(Nintendo).fds | none | skipped legacy (.fcm) |
| [#1330](https://tasvideos.org/1330M) | obs->1715 | warps | FCEUX 2.0.2 | 17869 | `.fm2` | Super Mario Bros. (W) [!].nes | name | clean (`dropped_frame_soft_reset`) |
| [#1331](https://tasvideos.org/1331M) | obs->1349 | warpless | FCEUX 2.1.1 | 67580 | `.fm2` | Super Mario Bros. (W) [!].nes | name | clean (`dropped_frame_power_cycle`) |
| [#1332](https://tasvideos.org/1332M) | obs->6972 | warps, walkathon | FCEUX 2.2.3 | 24472 | `.fm2` | Super Mario Bros. (W) [!].nes | name | clean (`dropped_frame_soft_reset`) |
| [#1349](https://tasvideos.org/1349M) | obs->1962 | warpless | FCEUX 2.2.3 | 67413 | `.fm2` | Super Mario Bros. (W) [!].nes | name | clean (`dropped_frame_soft_reset`) |
| [#1365](https://tasvideos.org/1365M) | current | -3 stage ending | FCEUX 2.2.3 | 9893 | `.fm2` | Super Mario Bros. (1985)(Nintendo).fds | none | clean (`dropped_frame_soft_reset`) |
| [#1715](https://tasvideos.org/1715M) | current | warps | FCEUX 2.2.3 | 17868 | `.fm2` | Super Mario Bros. (W) [!].nes | name | clean (`dropped_frame_soft_reset`) |
| [#1895](https://tasvideos.org/1895M) | obs->2676 | warpless, walkathon | FCEUX 2.2.3 | 91954 | `.fm2` | Super Mario Bros. (W) [!].nes | name | clean (`dropped_frame_soft_reset`) |
| [#1962](https://tasvideos.org/1962M) | obs->3665 | warpless | FCEUX 2.1.4a | 67204 | `.fm2` | Super Mario Bros. (W) [!].nes | name | clean (`dropped_frame_soft_reset`) |
| [#2676](https://tasvideos.org/2676M) | current | warpless, walkathon | FCEUX 2.2.1 | 91304 | `.fm2` | Super Mario Bros. (W) [!].nes | name | clean |
| [#2977](https://tasvideos.org/2977M) | current | maximum coins | FCEUX 2.2.1 | 94370 | `.fm2` | Super Mario Bros. (W) [!].nes | name | clean |
| [#3648](https://tasvideos.org/3648M) | obs->4313 | all items | FCEUX 2.2.1 | 71520 | `.fm2` | Super Mario Bros. (W) [!].nes | name | clean |
| [#3665](https://tasvideos.org/3665M) | obs->3728 | warpless | FCEUX 2.2.3 | 67158 | `.fm2` | Super Mario Bros. (W) [!].nes | name | clean |
| [#3728](https://tasvideos.org/3728M) | current | warpless | FCEUX 2.2.1 | 67117 | `.fm2` | Super Mario Bros. (W) [!].nes | name | clean (`dropped_frame_soft_reset`) |
| [#4313](https://tasvideos.org/4313M) | current | all items | FCEUX 2.2.3 | 71438 | `.fm2` | Super Mario Bros. (W) [!].nes | name | clean |
| [#4444](https://tasvideos.org/4444M) | current | minimum A presses | FCEUX 2.2.2 | 37525 | `.fm2` | Super Mario Bros. (W) [!].nes | name | clean |
| [#6012](https://tasvideos.org/6012M) | current | arbitrary code execution | BizHawk 2.9.1 | 5788209 | `.bk2` | Super Mario Bros. (W) [!].nes | name | issues (`starts_from_savestate,subframe_input`) |
| [#6313](https://tasvideos.org/6313M) | obs->6785 | minimum presses | FCEUX 2.1.5 | 20917 | `.fm2` | Super Mario Bros. (W) [!].nes | name | clean |
| [#6555](https://tasvideos.org/6555M) | current | maximum score | FCEUX 2.6.4 | 65124 | `.fm2` | Super Mario Bros. (W) [!].nes | name | clean (`dropped_frame_soft_reset`) |
| [#6622](https://tasvideos.org/6622M) | current | warps | FCEUX 2.2.1 | 14760 | `.fm2` | Super Mario Bros. (E) (REVA) [!].nes | name | issues (`pal`) |
| [#6785](https://tasvideos.org/6785M) | current | minimum presses | FCEUX 2.6.6 | 20895 | `.fm2` | Super Mario Bros. (W) [!].nes | name | clean |
| [#6972](https://tasvideos.org/6972M) | current | warps, walkathon | FCEUX 2.6.4 | 24429 | `.fm2` | Super Mario Bros. (W) [!].nes | name | clean |
| [#7167](https://tasvideos.org/7167M) | current | game end glitch | BizHawk 2.11 | 19830 | `.bk2` | Super Mario Bros. (1985)(Nintendo).fds | none | clean (`soft_reset`) |

## 2. Other current NES runs by board (`nes_runs.json`)

Out of 967 current NES publications on TASVideos, **684** matched a ROM in
`RATNES_GAMES_INDEX` on a supported board (115 matched unsupported boards; 168 were
unmatched hacks, pirates, FDS images, or homebrew).

| Mapper | Board | Current runs |
| ---: | --- | ---: |
| 0 | NROM | 75 |
| 1 | MMC1 | 206 |
| 2 | UxROM | 106 |
| 3 | CNROM | 54 |
| 4 | MMC3 | 211 |
| 7 | AxROM | 32 |
| **Total** | | **684** |

Match methods: `name`: 373, `sha1_body`: 16, `sha1_file`: 295.
Movie extensions: `.bk2`: 263, `.bkm`: 2, `.fcm`: 52, `.fm2`: 346, `.fm3`: 10, `.fmv`: 4, `.gbmv`: 1, `.zip`: 6.

The full per-run table (ID, title, emulator, frames, ROM hash, movie URL) lives in
`tools/compare/corpus/nes_runs.json`.

## 3. Hard cases (`hard_cases.json`)

Every game listed on [NESdev: Tricky-to-emulate games](https://www.nesdev.org/wiki/Tricky-to-emulate_games)
(57 entries, 107 unique games).

| Game | Mapper / Support | In index | TASVideos runs | What it depends on |
| --- | --- | --- | --- | --- |
| Abarenbou Tengu (J) | m=4 (yes) | yes | — | These refer to CHR ROM banks outside their size. A CHR ROM of the correct size will wrap the addresses correctly by discarding the most significant bits, as ... |
| Captain Tsubasa 2 (J) | m=4 (yes) | yes | — | These refer to CHR ROM banks outside their size. A CHR ROM of the correct size will wrap the addresses correctly by discarding the most significant bits, as ... |
| Noah's Ark (E) | m=4 (yes) | yes | — | These refer to CHR ROM banks outside their size. A CHR ROM of the correct size will wrap the addresses correctly by discarding the most significant bits, as ... |
| Rampart (U) | m=4 (yes) | yes | — | These refer to CHR ROM banks outside their size. A CHR ROM of the correct size will wrap the addresses correctly by discarding the most significant bits, as ... |
| Zombie Nation (U) | m=4 (yes) | yes | — | These refer to CHR ROM banks outside their size. A CHR ROM of the correct size will wrap the addresses correctly by discarding the most significant bits, as ... |
| Adventures of Lolo 2 | m=4 (yes) | yes | [#3421](https://tasvideos.org/3421M), [#3747](https://tasvideos.org/3747M) | These games rely on proper timing for when the CPU polls for interrupts. When NMI becomes enabled while the vblank flag is already set, the resulting NMI occ... |
| Ms. Pac-Man (Tengen) | m=0 (yes) | yes | — | These games rely on proper timing for when the CPU polls for interrupts. When NMI becomes enabled while the vblank flag is already set, the resulting NMI occ... |
| Spelunker | m=0 (yes) | yes | [#2313](https://tasvideos.org/2313M) | These games rely on proper timing for when the CPU polls for interrupts. When NMI becomes enabled while the vblank flag is already set, the resulting NMI occ... |
| Air Fortress (J) | m=1 (yes) | yes | [#2164](https://tasvideos.org/2164M) | Expects RAM to be enabled at power-up, as it clears WRAM before enabling it ($E000 D4). If MMC1 powers up with RAM disabled, the values written in the init r... |
| Arkista's Ring | m=3 (yes) | yes | — | Crashes after completing the first loop if a read from PPU open bus returns 1 on bit 6, which is 0 unless using a mod such as NESRGB or Hi-Def NES that uses ... |
| Astyanax | m=4 (yes) | yes | [#7490](https://tasvideos.org/7490M) | The round intro screen inadvertently attempts to reload the MMC3 scanline counter with only one timer clock between $C001 writes (due to a palette RAM transf... |
| Balloon Fight | m=0 (yes) | yes | [#4850](https://tasvideos.org/4850M) | These games read the PPU nametables through PPUDATA ($2007). Balloon Fight uses it to determine the current tile of each star in the background when twinklin... |
| Mario Bros. | m=0 (yes) | yes | [#2671](https://tasvideos.org/2671M), [#2732](https://tasvideos.org/2732M), [#6017](https://tasvideos.org/6017M) | These games read the PPU nametables through PPUDATA ($2007). Balloon Fight uses it to determine the current tile of each star in the background when twinklin... |
| Bandit Kings of Ancient China | m=5 (no) | yes | — | Koei's MMC5 RPGs and strategy games use 8×8-pixel attributes and large work RAM. |
| Gemfire | m=5 (no) | yes | — | Koei's MMC5 RPGs and strategy games use 8×8-pixel attributes and large work RAM. |
| L'Empereur | m=5 (no) | yes | [#4065](https://tasvideos.org/4065M) | Koei's MMC5 RPGs and strategy games use 8×8-pixel attributes and large work RAM. |
| Nobunaga's Ambition II | m=5 (no) | yes | — | Koei's MMC5 RPGs and strategy games use 8×8-pixel attributes and large work RAM. |
| Romance of the Three Kingdoms II | m=5 (no) | yes | [#4135](https://tasvideos.org/4135M) | Koei's MMC5 RPGs and strategy games use 8×8-pixel attributes and large work RAM. |
| Uncharted Waters | m=5 (no) | yes | — | Koei's MMC5 RPGs and strategy games use 8×8-pixel attributes and large work RAM. |
| Bases Loaded II | m=1 (yes) | yes | — | The screen glitches after a pitch is thrown (screenshot) if writing $00 then $80 to PPUCTRL during vertical blank does not cause an additional NMI. |
| Batman: Return of the Joker | m=69 (yes) | yes | [#1087](https://tasvideos.org/1087M) | These read level data and control logic from CHR ROM. The $2007 read must take into account not only the 1-byte delay (see entry for Super Mario Bros.) but a... |
| Dragon Quest | m=3 (yes) | yes | [#4064](https://tasvideos.org/4064M), [#5273](https://tasvideos.org/5273M) | These read level data and control logic from CHR ROM. The $2007 read must take into account not only the 1-byte delay (see entry for Super Mario Bros.) but a... |
| Milon's Secret Castle | m=3 (yes) | yes | [#557](https://tasvideos.org/557M) | These read level data and control logic from CHR ROM. The $2007 read must take into account not only the 1-byte delay (see entry for Super Mario Bros.) but a... |
| Battletoads | m=7 (yes) | yes | [#310](https://tasvideos.org/310M), [#3124](https://tasvideos.org/3124M), [#3528](https://tasvideos.org/3528M), [#4267](https://tasvideos.org/4267M), [#4271](https://tasvideos.org/4271M) | Infamous among emulator developers for requiring fairly precise CPU and PPU timing (including the cycle penalty for crossing pages) and a fairly robust sprit... |
| Battletoads & Double Dragon | m=7 (yes) | yes | [#4323](https://tasvideos.org/4323M) | They read from WRAM at $6000–$7FFF despite there being none on the cartridge, relying on the values produced by open bus behavior. Additionally, LGM disables... |
| Low G Man | m=4 (yes) | yes | [#4612](https://tasvideos.org/4612M) | They read from WRAM at $6000–$7FFF despite there being none on the cartridge, relying on the values produced by open bus behavior. Additionally, LGM disables... |
| Bee 52 | m=71 (yes) | yes | — | This needs accurate DMC timing and relies on PPUSTATUS bit 5 (sprite overflow) as well. Also updates the color palette mid-frame. |
| Bill & Ted's Excellent Adventure | m=1 (yes) | yes | — | These depend on the mapper ignoring successive writes; see iNES Mapper 001 (the talk page for that page might be informative too). Bill & Ted also turns off ... |
| Burai Fighter (U) | m=4 (yes) | yes | — | It accesses PPUDATA during rendering to draw the scorebar. Incorrect emulation clips the scorebar to half size. See the notes on accessing PPUDATA during ren... |
| B-Wings | m=185 (no) | yes | — | They write to CHR ROM and expect the writes to have no effect. |
| Fantasy Zone II | m=67 (no) | yes | — | They write to CHR ROM and expect the writes to have no effect. |
| Demon Sword / Fudō Myōō Den | m=1 (yes) | yes | [#6782](https://tasvideos.org/6782M) | They write to CHR ROM and expect the writes to have no effect. |
| Fushigi no Umi no Nadia | m=4 (yes) | yes | — | They write to CHR ROM and expect the writes to have no effect. |
| Krusty's Fun House | m=4 (yes) | yes | — | They write to CHR ROM and expect the writes to have no effect. |
| Trolls in Crazyland | m=4 (yes) | yes | — | They write to CHR ROM and expect the writes to have no effect. |
| Over Horizon | m=4 (yes) | yes | — | They write to CHR ROM and expect the writes to have no effect. |
| Super Xevious: GAMP no Nazo | m=206 (no) | yes | — | They write to CHR ROM and expect the writes to have no effect. |
| Zippy Race | m=0 (yes) | yes | — | They write to CHR ROM and expect the writes to have no effect. |
| Captain Planet | m=4 (yes) | yes | — | Mindscape games which rely on the open bus behavior of controller reads and expects them to return exactly 0x40 or 0x41; see Standard controller. |
| Dirty Harry | m=4 (yes) | yes | — | Mindscape games which rely on the open bus behavior of controller reads and expects them to return exactly 0x40 or 0x41; see Standard controller. |
| Infiltrator | m=4 (yes) | yes | — | Mindscape games which rely on the open bus behavior of controller reads and expects them to return exactly 0x40 or 0x41; see Standard controller. |
| Mad Max | m=4 (yes) | yes | [#2197](https://tasvideos.org/2197M) | Mindscape games which rely on the open bus behavior of controller reads and expects them to return exactly 0x40 or 0x41; see Standard controller. |
| Paperboy | m=3 (yes) | yes | [#749](https://tasvideos.org/749M) | Mindscape games which rely on the open bus behavior of controller reads and expects them to return exactly 0x40 or 0x41; see Standard controller. |
| The Last Starfighter | m=3 (yes) | yes | — | Mindscape games which rely on the open bus behavior of controller reads and expects them to return exactly 0x40 or 0x41; see Standard controller. |
| Cobra Triangle | m=7 (yes) | yes | [#3347](https://tasvideos.org/3347M) | They rely on the dummy read for the sta $4000,X instruction to acknowledge pending APU IRQs. |
| Ironsword: Wizards and Warriors II | m=7 (yes) | yes | [#4839](https://tasvideos.org/4839M) | They rely on the dummy read for the sta $4000,X instruction to acknowledge pending APU IRQs. |
| Crystalis | m=4 (yes) | yes | [#1997](https://tasvideos.org/1997M) | Uses MMC3 scanline IRQs for a moving vertical split to wrap the playfield while accommodating the status bar. Incorrect MMC3 timing will create a moving seam... |
| Fantastic Adventures of Dizzy | m=71 (yes) | yes | — | These do mid-frame palette changes. |
| Fire Hawk | — | no | — | These do mid-frame palette changes. / These need accurate DMC timing because they abuse APU DMC IRQ to split the screen. |
| Indiana Jones and the Last Crusade | m=1 (yes) | yes | [#1915](https://tasvideos.org/1915M), [#3944](https://tasvideos.org/3944M) | These do mid-frame palette changes. |
| StarTropics | m=4 (yes) | yes | [#1034](https://tasvideos.org/1034M) | These do mid-frame palette changes. / Disables rendering at the top of the status bar to change palettes, but also re-enables sprites when rendering comes ba... |
| Super Off Road | m=7 (yes) | yes | [#5294](https://tasvideos.org/5294M) | These do mid-frame palette changes. |
| Cybernoid: The Fighting Machine | m=3 (yes) | yes | [#3282](https://tasvideos.org/3282M) | Relies on bus conflicts and uninitialized RAM state - see the Game bugs page for details. Also uses color $0D and color emphasis. |
| Daydreamin' Davey | m=1 (yes) | yes | — | Changes the background palette color mid-frame; also does an OAM DMA for its sprite-only status bar below the split. (See also: Stunt Kids.) |
| Devil World | m=0 (yes) | yes | — | Writes to PPUADDR and PPUSCROLL mid-frame for scroll splits during gameplay, using a combination of cycle-timed code (for the maze portion) and sprite 0 hit ... |
| Door Door | m=0 (yes) | yes | — | Writes to the PRG-ROM area frequently through a fixed PRG-ROM pointer. Harmless on NROM. Additionally, the game polls controller input multiple tim... |
| Final Fantasy | m=1 (yes) | yes | [#2015](https://tasvideos.org/2015M), [#2079](https://tasvideos.org/2079M), [#4468](https://tasvideos.org/4468M) | Use the semi-random contents of RAM on powerup to seed their RNGs. Emulators often provide fully deterministic emulated powerup state, and these games will s... |
| River City Ransom | m=4 (yes) | yes | [#1013](https://tasvideos.org/1013M), [#2539](https://tasvideos.org/2539M), [#4344](https://tasvideos.org/4344M) | Use the semi-random contents of RAM on powerup to seed their RNGs. Emulators often provide fully deterministic emulated powerup state, and these games will s... |
| Apple Town Story | — | no | — | Use the semi-random contents of RAM on powerup to seed their RNGs. Emulators often provide fully deterministic emulated powerup state, and these games will s... |
| Impossible Mission II | m=34 (yes) | yes | — | Use the semi-random contents of RAM on powerup to seed their RNGs. Emulators often provide fully deterministic emulated powerup state, and these games will s... |
| Mig 29 Soviet Fighter | m=71 (yes) | yes | — | These need accurate DMC timing because they abuse APU DMC IRQ to split the screen. |
| Time Lord | m=7 (yes) | yes | [#4610](https://tasvideos.org/4610M) | These need accurate DMC timing because they abuse APU DMC IRQ to split the screen. / This is sensitive to the power-on state of the NES. The Vblank flag in P... |
| Flight of the Intruder | m=2 (yes) | yes | — | These perform X/Y scroll splits by writing to PPUADDR and PPUSCROLL mid-frame, along with PPUCTRL to switch BG pattern table access in some cases. (Note: Let... |
| Space Shuttle Project | m=1 (yes) | yes | [#7172](https://tasvideos.org/7172M) | These perform X/Y scroll splits by writing to PPUADDR and PPUSCROLL mid-frame, along with PPUCTRL to switch BG pattern table access in some cases. (Note: Let... |
| Galaxian | m=0 (yes) | yes | — | Requires proper handling of bit 4 of the P register for /IRQ. |
| G.I. Joe | m=4 (yes) | yes | [#999](https://tasvideos.org/999M) | These turn sprite display off and leave the background on. Correct timing of MMC3 IRQs requires that the sprite fetches still clock the scanline counter when... |
| Mickey in Letterland | m=4 (yes) | yes | — | These turn sprite display off and leave the background on. Correct timing of MMC3 IRQs requires that the sprite fetches still clock the scanline counter when... |
| Graphic Editor Hokusai | — | no | — | These are unlicensed FDS disk utilities/copiers which operate on arbitrary disks. They also require correct parsing of non-standard disk images and accurate ... |
| Jingorou | — | no | — | These are unlicensed FDS disk utilities/copiers which operate on arbitrary disks. They also require correct parsing of non-standard disk images and accurate ... |
| Kosodate Gokko | — | no | — | These are unlicensed FDS disk utilities/copiers which operate on arbitrary disks. They also require correct parsing of non-standard disk images and accurate ... |
| Quick Hunter | — | no | — | These are unlicensed FDS disk utilities/copiers which operate on arbitrary disks. They also require correct parsing of non-standard disk images and accurate ... |
| Huge Insect | m=3 (yes) | yes | — | Depends on OAM corruption present on PPU revision E and later; see OAMADDR precautions. |
| Ishin no Arashi | m=5 (no) | yes | — | Plays sound effects through MMC5 pulse channels and times them using $5015 reads. |
| Jurassic Park | m=4 (yes) | yes | [#2878](https://tasvideos.org/2878M) | The wobbling OCEAN logo on the title screen is very sensitive to slight delay in the MMC3 IRQ and could have incorrectly scrolled lines if mistimed. |
| Kira Kira Star Night DX | m=4 (yes) | yes | — | Entering the code to access the debug screen gives the CPU slightly less than a single frame to load the entire menu tilemap. If the timing is significantly ... |
| The Legend of Zelda | m=1 (yes) | yes | [#3232](https://tasvideos.org/3232M), [#3289](https://tasvideos.org/3289M), [#4715](https://tasvideos.org/4715M), [#4767](https://tasvideos.org/4767M), [#5187](https://tasvideos.org/5187M) | Writes to PPUADDR midframe to set the coarse Y scroll for vertical scrolling between screens. See the Game bugs page for buggy behavior arising from its impl... |
| The Magic of Scheherazade | m=1 (yes) | yes | [#4151](https://tasvideos.org/4151M) | It maps two non-contiguous PRG ROM pages next to each other, then executes code across the page boundary. Emulators which use pointers to fetch sequential in... |
| Marble Madness | m=7 (yes) | yes | [#4349](https://tasvideos.org/4349M) | These switch CHR banks mid-scanline to draw text boxes (such as at the beginning of each MM level). Getting these to render correctly requires fairly precise... |
| Mother (J) | m=4 (yes) | yes | [#1302](https://tasvideos.org/1302M), [#3992](https://tasvideos.org/3992M) | These switch CHR banks mid-scanline to draw text boxes (such as at the beginning of each MM level). Getting these to render correctly requires fairly precise... |
| Pirates | m=1 (yes) | yes | — | These switch CHR banks mid-scanline to draw text boxes (such as at the beginning of each MM level). Getting these to render correctly requires fairly precise... |
| Micro Machines | m=71 (yes) | yes | [#6341](https://tasvideos.org/6341M) | Requires correct values when reading OAMDATA ($2004) during rendering, and also relies on proper background color selection when rendering is disabled and th... |
| Punch-Out!! | m=9 (no) | yes | [#6563](https://tasvideos.org/6563M) | MMC2 snoops PPU fetches. If the PPU does not fetch the 34th tile, the ring will be glitched. |
| Puzznic | m=3 (yes) | yes | [#1939](https://tasvideos.org/1939M) | These use unofficial opcode $89, which is a two-byte NOP on 6502 and BIT #imm on 65C02. (Puzznic tasvideos discussion) |
| Reflect World (FDS) | — | no | — | These use unofficial opcode $89, which is a two-byte NOP on 6502 and BIT #imm on 65C02. (Puzznic tasvideos discussion) |
| Rollerblade Racer | m=4 (yes) | yes | [#4211](https://tasvideos.org/4211M) | Has an unusual status bar using only sprites with the background disabled. (See also: Daydreamin' Davey.) |
| Shinsenden | m=1 (yes) | yes | — | Depends on the MMC1 reset bit (bit 7) not being ignored on successive writes, unlike the data bit (bit 0). Selecting the 4th option of the command menu ("みる"... |
| Slalom | m=0 (yes) | yes | — | Does a JSR while the stack pointer is 0, so that half of the return address ends up at $0100 and the other half at $01FF. Also executes code from RAM. |
| Solar Jetman | m=7 (yes) | yes | [#7461](https://tasvideos.org/7461M), [#7467](https://tasvideos.org/7467M) | Enables the decimal bit through manipulation of a flag byte pushed to the stack and expects addition to continue to operate in binary. |
| Spot | m=1 (yes) | yes | [#4890](https://tasvideos.org/4890M) | These poll input multiple times per frame, and may not respond to emulated input that can only change at one specific time during the frame. Emulators genera... |
| Quattro Sports | m=232 (no) | yes | — | These poll input multiple times per frame, and may not respond to emulated input that can only change at one specific time during the frame. Emulators genera... |
| Star Trek – 25th Anniversary | m=4 (yes) | yes | — | Forces MMC3 to fire IRQ at scanline 0 which on some MMC3 versions or flashcarts causes glitching during split-screen scenes. |
| Stunt Kids | m=71 (yes) | yes | — | Mid-frame OAM DMA for split-screen gameplay. |
| Sunsoft Tile Editor (Kakeru-kun) | — | no | — | Relies on graphics that are already loaded from the BIOS boot sequence (such as the menu font), and relies on loading and saving of arbitrary disk images, wh... |
| Sunsoft Map Editor (Chizuko-san) | — | no | — | Relies on graphics that are already loaded from the BIOS boot sequence (such as the menu font), and relies on loading and saving of arbitrary disk images, wh... |
| Super Mario Bros. | m=0 (yes) | yes | [#1715](https://tasvideos.org/1715M), [#2676](https://tasvideos.org/2676M), [#2977](https://tasvideos.org/2977M), [#3728](https://tasvideos.org/3728M), [#4313](https://tasvideos.org/4313M), [#4444](https://tasvideos.org/4444M), [#6012](https://tasvideos.org/6012M), [#6555](https://tasvideos.org/6555M), [#6622](https://tasvideos.org/6622M), [#6785](https://tasvideos.org/6785M), [#6972](https://tasvideos.org/6972M) | This is probably the hardest game to emulate among the most popular NROM games, which are generally the first targets against which an emulator author tests ... |
| Super Mario Bros. 3 | m=4 (yes) | yes | [#2835](https://tasvideos.org/2835M), [#3028](https://tasvideos.org/3028M), [#3050](https://tasvideos.org/3050M), [#3922](https://tasvideos.org/3922M), [#4567](https://tasvideos.org/4567M), [#6892](https://tasvideos.org/6892M) | This relies on an interaction between the sprite priority bit and the OAM index to put sprites behind the background. SMB3 uses it for powerups sprouting fro... |
| Mystery World Dizzy | m=71 (yes) | yes | — | This relies on an interaction between the sprite priority bit and the OAM index to put sprites behind the background. SMB3 uses it for powerups sprouting fro... |
| Double Action 53 | — | no | — | This relies on an interaction between the sprite priority bit and the OAM index to put sprites behind the background. SMB3 uses it for powerups sprouting fro... |
| Haunted: Halloween '86: The Curse of Possum Hollow | — | no | — | This relies on an interaction between the sprite priority bit and the OAM index to put sprites behind the background. SMB3 uses it for powerups sprouting fro... |
| Teenage Mutant Ninja Turtles | m=1 (yes) | yes | [#4543](https://tasvideos.org/4543M) | Uses Y scroll values greater than 239, causing the PPU to read the attribute table as nametable data before looping back to the same nametable instead of rol... |
| Tonkachi Editor | — | no | — | This is an unlicensed hex editor which can view and edit files on arbitrary disks (known for bundling the earliest Super Mario Bros. hack commonly referred t... |
| Ultimate Stuntman | m=71 (yes) | yes | — | Ultimate Stuntman plays PCM drum samples on the DMC channel during idle portions of the frame. Skate or Die 2 does it on the title screen. (See also: Battlet... |
| Skate or Die 2 | m=1 (yes) | yes | [#708](https://tasvideos.org/708M) | Ultimate Stuntman plays PCM drum samples on the DMC channel during idle portions of the frame. Skate or Die 2 does it on the title screen. (See also: Battlet... |
| Wario's Woods | m=4 (yes) | yes | — | Uses MMC3 IRQ with unusual configuration of BG using CHR page $1000 and sprites using CHR page $0000. On some CPU-PPU alignments (assigned randomly at reset)... |
| Wizards and Warriors 3 | m=7 (yes) | yes | [#2867](https://tasvideos.org/2867M) | It writes new tile graphics for the sprites at the screen split after the sprites have been drawn, but before the frame has ended. Emulators which draw the s... |
| The Young Indiana Jones Chronicles | m=4 (yes) | yes | [#7246](https://tasvideos.org/7246M) | These access PPUDATA during rendering to perform a glitchy y scroll. Young Indy uses it to make the screen shake when cannonballs hit the ground, and Zelda I... |
| Zelda II: The Adventure of Link | m=1 (yes) | yes | [#3254](https://tasvideos.org/3254M), [#4234](https://tasvideos.org/4234M), [#4367](https://tasvideos.org/4367M), [#4425](https://tasvideos.org/4425M) | These access PPUDATA during rendering to perform a glitchy y scroll. Young Indy uses it to make the screen shake when cannonballs hit the ground, and Zelda I... |

## 4. Extreme runs (`extreme_runs.json`)

Published runs tagged `ace` (arbitrary code execution) or using game-end/save glitches,
total control, subframe controller-read corruption, or multi-game input streams.
Descriptions are taken from each publication's TASVideos page.

| ID | Game / Category | Board | Ext | Frames | Convert | Why extreme (from publication page) |
| ---: | --- | --- | --- | ---: | --- | --- |
| [#6012](https://tasvideos.org/6012M) | Super Mario Bros. — arbitrary code execution | m=0 | `.bk2` | 5788209 | issues (`starts_from_savestate,subframe_input`) | The current Super Mario Bros. speed record executes precise movements for a highly technical title. This movie by OnehundredthCoin achieves total control by setting up modified RAM within Super Mario Bros. 3 in less t... |
| [#3050](https://tasvideos.org/3050M) | Super Mario Bros. 3 — arbitrary code execution, playaround | m=4 | `.fm2` | 29823 | clean | Super Mario Bros. 3 is a very famous and popular game for the NES. There are normally two main ways to beat it: the quick way using warp whistles to skip worlds , and the longer way which goes through all the worlds .... |
| [#4567](https://tasvideos.org/4567M) | Super Mario Bros. 3 — game end glitch | m=4 | `.bk2` | 13 | issues (`subframe_input`) | Super Mario Bros 3 is a very famous game for the NES. There are normally two main ways to beat it: the quick way using warp whistles to skip worlds , and the longer way which goes through all the worlds . This run imp... |
| [#4554](https://tasvideos.org/4554M) | Super Mario Bros. 3 — game end glitch | m=4 | `.bk2` | 19 | issues (`subframe_input`) | Super Mario Bros 3 is a very famous game for the NES. There are normally two main ways to beat it: the quick way using warp whistles to skip worlds , and the longer way which goes through all the worlds . This run imp... |
| [#4032](https://tasvideos.org/4032M) | Super Mario Bros. 3 — game end glitch | m=4 | `.bk2` | 47 | issues (`subframe_input`) | Super Mario Bros 3 is a very famous game for the NES. There are normally two main ways to beat it: the quick way using warp whistles to skip worlds , and the longer way which goes through all the worlds . This run imp... |
| [#2601](https://tasvideos.org/2601M) | Mega Man — game end glitch | m=2 | `.fm2` | 1930 | clean | Mega Man is the first game in the famous series that now comprises games on many different systems as well as several television shows and comic books. While the other run of this game uses lots of tricks to reach the... |
| [#3528](https://tasvideos.org/3528M) | Battletoads — game end glitch | m=7 | `.bk2` | 3345 | clean | Battletoads (1991) is a futuristic beat 'em up game known for its extreme difficulty spread over 16 difficult levels. The mechanics in the game also change drastically from level to level, making the game one of the h... |
| [#6389](https://tasvideos.org/6389M) | Kirby's Adventure — game end glitch | m=4 | `.bk2` | 2044 | clean (`soft_reset`) | Kirby's Adventure is a colorful game that's very long for a NES title. However, a bug was discovered which caused unpredictable results upon using the Stone power while entering water from the side, instead of above a... |
| [#7280](https://tasvideos.org/7280M) | Super Mario Bros. 2 (U) — game end glitch | m=4 | `.bk2` | 2427 | issues (`subframe_input`) | Super Mario Bros. 2 is a platforming game and the sequel to Super Mario Bros. as it was released outside from the Japan. The original Super Mario Bros. 2 for the Famicom Disk System was deemed too similar to the first... |
| [#7461](https://tasvideos.org/7461M) | Solar Jetman: Hunt for the Golden Warpship — game end glitch | m=7 | `.fm2` | 3326 | clean (`soft_reset`) | Solar Jetman: Hunt for the Golden Warpship is a space adventure game by Zippo Games and Rare where the main excitement comes from the physics. In the game, you explore planets with a small pod you fly around, towing f... |
| [#4468](https://tasvideos.org/4468M) | Final Fantasy — game end glitch | m=1 | `.bk2` | 5798 | clean (`soft_reset`) | The world is veiled in darkness. Winds don't blow, the seas are stormy, and the earth rots. All people can hope for is that the ancient prophecy will be finally fulfilled. "When the world is veiled in darkness, four w... |
| [#4521](https://tasvideos.org/4521M) | Final Fantasy II — game end glitch | m=1 | `.fm2` | 16760 | issues (`expansion_device,power_cycle,soft_reset`) | Final Fantasy II is the original Japanese sequel to Final Fantasy . It is not to be confused with Final Fantasy IV for the SNES, which was renamed "Final Fantasy II" in North America. The game introduces Chocobos and ... |
| [#4523](https://tasvideos.org/4523M) | Final Fantasy III — game end glitch | m=4 | `.fm2` | 21316 | clean (`soft_reset`) | Final Fantasy III was the second of two Final Fantasy NES games to be released only in Japan, leading to the fourth game in the series being released to the rest of the world as Final Fantasy II . The game brings back... |
| [#5273](https://tasvideos.org/5273M) | Dragon Warrior — game end glitch | m=3 | `.bk2` | 28092 | issues (`subframe_input`) | Dragon Quest , also known as Dragon Warrior in its initial North American localization, is the first game in the Dragon Quest franchise and one of the first JRPG video games ever created, setting in stone many of the ... |
| [#3930](https://tasvideos.org/3930M) | Shadowgate — game end glitch | m=4 | `.bk2` | 15451 | clean | Shadowgate is a storybook game in which you wake up in front of a big castle and must make your way through it solving a variety of puzzles. This run created by DrD2k9 , Zekna & Randil is an improvement of 23 frames o... |
| [#5765](https://tasvideos.org/5765M) | SWAT: Special Weapons and Tactics — game end glitch | m=2 | `.bk2` | 2041 | issues (`subframe_input`) | SWAT: Special Weapons and Tactics is a role-playing game for the Famicom that was published by Toei Animation's video game division and released only in Japan. It takes the typical terrorist hostage situation American... |
| [#5780](https://tasvideos.org/5780M) | Kaettekita! Gunjin Shougi: Nanya Sore!? — game end glitch | m=1 | `.bk2` | 1881 | issues (`subframe_input`) | Kaettekita! Gunjin Shougi: Nanya Sore!? (帰って来た！軍人将棋なんやそれ!?, lit. It's Back! Japanese Military Chess: What Is That!? ) is a video game adaptation of the board game Gunjin Shougi , which plays more similarly to the West... |
| [#4135](https://tasvideos.org/4135M) | Romance of the Three Kingdoms II — save glitch | m=5 (unsup) | `.bk2` | 9195 | issues (`subframe_input,soft_reset`) | Romance of the Three Kingdoms II is the second in the Romance of the Three Kingdoms series of turn-based strategy games produced by Koei and based on a historical novel. Players choose from one of six scenarios that d... |
| [#4065](https://tasvideos.org/4065M) | L'Empereur — save glitch | m=5 (unsup) | `.bk2` | 6736 | issues (`subframe_input,soft_reset`) | L'Empereur is a military strategy game. The game takes place during the violent aftermath of the French Revolution and follows the rise and fall of Napoleon Bonaparte who became one of the most popular and charismatic... |
| [#6260](https://tasvideos.org/6260M) | Wizardry: Proving Grounds of the Mad Overlord — save glitch | m=1 | `.bk2` | 3012 | issues (`subframe_input,soft_reset`) | Wizardry: Proving Grounds of the Mad Overlord is an early role-playing game that was developed for the Apple II and was ported to numerous systems, including the Commodore 64, PC-98, NES, and Game Boy Color. It later ... |
| [#1834](https://tasvideos.org/1834M) | Wizardry III: Legacy of Llylgamyn — game end glitch | m=4 | `.fm2` | 773 | clean (`soft_reset`) | Although Legacy of Llylgamyn is the third game in the Wizardry series, it was released second for the NES because Knight of Diamonds , the actual second game, was deemed to be too difficult for beginners (though it wa... |
| [#3135](https://tasvideos.org/3135M) | Cosmo Police: Galivan — game end glitch | m=1 | `.fm2` | 11032 | clean (`soft_reset`) | In Cosmo Police: Galivan , the player takes the role of the last remaining member of the Cosmo Police. His comrades died while trying to free the planet Cynep from the evil roaming on it. Now the player is the last ho... |
| [#4546](https://tasvideos.org/4546M) | Hokuto no Ken 3: Shinseiki Souzou: Seiken Retsuden — game end glitch | m=1 | `.bk2` | 4523 | clean | Hokuto no Ken 3: Shinseiki Souzou: Seiken Retsuden (北斗の拳3 新世紀創造 凄拳列伝) is the third Hokuto no Ken game released by Toei for the Famicom. Unlike previous installments, which are beat-em-ups, it is an RPG which focuses o... |
| [#6460](https://tasvideos.org/6460M) | Hokuto no Ken 4: Shichisei Haken Den — Hokuto Shinken no Kanata e — game end glitch | m=1 | `.bk2` | 26114 | clean | Hokuto no Ken 4: Shichisei Haken Den — Hokuto Shinken no Kanata e (北斗の拳4 七星覇拳伝 北斗神拳の彼方へ, Fist of the North Star 4: Legend of the Supreme Fist of the Seven Stars — Beyond the Godly Fist of the Seven Stars ) is a role-p... |
| [#5414](https://tasvideos.org/5414M) | Underground Adventure — game end glitch | unmatched | `.bk2` | 1172 | clean | Underground Adventure is an NES homebrew game made for the 2019 NESmaker Byte-Off Competition. It has a simple setting of two guys finding a cave that leads to an underground maze full of gems and monsters. They must ... |
| [#2636](https://tasvideos.org/2636M) | Super Mario Bros., 2, The Lost Levels & 3 — baseline | unmatched | `.fm2` | 31839 | clean | While decidedly not the same game, the Super Mario Bros. games on the NES are similar enough in game mechanics and controls that all four of them can be played at once with the same input. This second version of the q... |

## 5. Benchmark ROMs beyond the first set (`benchmark_roms.json`)

The entries of [NESdev: Emulator tests](https://www.nesdev.org/wiki/Emulator_tests) that were not
in `tools/fetch-test-roms.sh` when the list was made. Of all its entries that script now fetches
71 and not 37; of those below it fetches 24, and [test-roms.md](test-roms.md) says how they are
judged. Note: `nes-test-roms` contains `sprite_hit_tests_2005.10.05`, which the wiki describes as
an older revision of `ppu_sprite_hit`.

| Category | Name | Board | License | Status | What it tests |
| --- | --- | --- | --- | --- | --- |
| CPU Tests | [cpu_flag_concurrency](http://bisqwit.iki.fi/kala/test1.zip) | NROM (0)? | unknown (bisqwit personal site) | not directly fetchable | Unsure what results are meant to be, see thread for more info. |
| CPU Tests | [coredump](https://forums.nesdev.org/viewtopic.php?p=157782#p157782) | NROM (0) | unknown (NESdev forum post) | not directly fetchable | Coredump tool for displaying contents of RAM |
| CPU Tests | [ram_retain](https://forums.nesdev.org/viewtopic.php?t=13334) | NROM (0) | unknown (NESdev forum post) | not directly fetchable | RAM contents test, for displaying contents of RAM at power-on or after reset |
| PPU Tests | [color_test](https://forums.nesdev.org/viewtopic.php?p=155593#p155593) | NROM (0) | unknown (NESdev forum post) | not directly fetchable | Simple display of any chosen color full-screen |
| PPU Tests | [ntsc_torture](http://forums.nesdev.org/viewtopic.php?f=2&t=15080) | NROM (0) | unknown (NESdev forum post) | not directly fetchable | NTSC Torture Test displays visual patterns to demonstrate NTSC signal artifacts |
| PPU Tests | [palette](https://forums.nesdev.org/viewtopic.php?t=13264) | NROM (0) | unknown (NESdev forum post) | not directly fetchable | Palette display requiring only scanline-based palette changes, intended to demonstrate the full palette even on less advanced emulators |
| APU Tests | [apu_phase_reset](https://forums.nesdev.org/download/file.php?id=7496) | NROM (0) | none; posted on forums.nesdev.org for people to run | fetched by `tools/fetch-test-roms.sh` | Tests the correct square channel behavior when writing to $4003/4007 (reset the duty cycle sequencers but not the clock dividers) |
| APU Tests | [square_timer_div2](http://blargg.8bitalley.com/parodius/nes-tests/older/square_timer_div2.zip) | NROM (0) | blargg freeware (older slack/parodius mirror) | http_404 | Tests the square timer's period |
| APU Tests | [test_apu_2 (1-10) (11)](https://forums.nesdev.org/download/file.php?id=1494) | NROM (0) | none; posted on forums.nesdev.org for people to run | fetched by `tools/fetch-test-roms.sh` | 11 tests that verify a number of behaviors with the APU (including the frame counter) |
| APU Tests | [test_apu_env](http://blargg.8bitalley.com/parodius/nes-tests/older/test_apu_env.zip) | NROM (0) | blargg freeware (parodius mirror) | http_404 | Tests the APU envelope for correctness. |
| APU Tests | [test_apu_sweep](http://blargg.8bitalley.com/parodius/nes-tests/older/test_apu_sweep.zip) | NROM (0) | blargg freeware (parodius mirror) | http_404 | Tests the sweep unit's add, subtract, overflow cutoff, and minimum period behaviors. |
| APU Tests | [test_apu_timers](http://blargg.8bitalley.com/parodius/nes-tests/older/test_apu_timers.zip) | NROM (0) | blargg freeware (parodius mirror) | http_404 | Tests frequency timer of all 5 channels |
| APU Tests | [test_tri_lin_ctr](http://blargg.8bitalley.com/parodius/nes-tests/older/test_tri_lin_ctr.zip) | NROM (0) | blargg freeware (parodius mirror) | http_404 | Tests triangle's linear counter and clocking by the frame counter |
| Mapper-specific Tests | [31_test](https://forums.nesdev.org/viewtopic.php?f=3&t=13120) | Mapper 31 | none; posted on forums.nesdev.org for people to run | fetched by `tools/fetch-test-roms.sh` | Tests for mapper 31 (see thread for ROMs in various PRG sizes) |
| Mapper-specific Tests | [BNTest](https://forums.nesdev.org/download/file.php?id=2253) | BxROM (34) / AxROM (7) | all-permissive or zlib (pinobatch/little-things-nes) | fetched by `tools/fetch-test-roms.sh` | Tests how many PRG banks are reachable in BxROM and AxROM. |
| Mapper-specific Tests | [bxrom_512k_test](https://forums.nesdev.org/viewtopic.php?f=3&t=12085) | BxROM (34) | none; posted on forums.nesdev.org for people to run | fetched by `tools/fetch-test-roms.sh` | Similar to the BxROM test in BNTest above. |
| Mapper-specific Tests | [FDS-Mirroring-Test](https://github.com/TakuikaNinja/FDS-Mirroring-Test/releases/latest/download/FDS-Mirroring-Test.zip) | FDS | GitHub (check repo license) | fetched by `tools/compare/corpus/fetch.py` | Tests the FDS' nametable arrangement/mirroring switching functionality ($4025.D3 write, $4030.D3 read, $4023.D0=0 write) |
| Mapper-specific Tests | [FDS-4023-Test](https://github.com/TakuikaNinja/FDS-4023-Test/releases/latest/download/FDS-4023-Test.zip) | FDS | GitHub (check repo license) | fetched by `tools/compare/corpus/fetch.py` | Displays the state of FDS registers when toggling $4023 bits |
| Mapper-specific Tests | [FDS-Audio-Registers](https://github.com/TakuikaNinja/FDS-Audio-Registers/releases/latest/download/FDS-Audio-Registers.zip) | FDS | GitHub (check repo license) | http_404 | Displays the state of FDS audio registers when toggling $4023.D1 |
| Mapper-specific Tests | [FDS-4030D1-Addr](https://github.com/TakuikaNinja/FDS-4030D1-Addr/releases/latest/download/FDS-4030D1-Addr.zip) | FDS | GitHub (check repo license) | fetched by `tools/compare/corpus/fetch.py` | Visualises IRQs generated by the FDS' DRAM refresh watchdog, reported in $4030.D1 |
| Mapper-specific Tests | [famicom_audio_swap_tests](http://forums.nesdev.org/viewtopic.php?t=8639) | Multiple expansion | unknown (NESdev forum) | not directly fetchable | Hotswap tests for Famicom expansion audio (5B, MMC5, VRC6, VRC7, N163, FDS) |
| Mapper-specific Tests | [fme7acktest-r1](https://forums.nesdev.org/download/file.php?id=2759) | Sunsoft FME-7 (69) | all-permissive or zlib (pinobatch/little-things-nes) | fetched by `tools/fetch-test-roms.sh` | Checks some IRQ acknowledgment behiaviors of Sunsoft FME-7 that emulators were getting wrong in 2015. |
| Mapper-specific Tests | [fme7ramtest-r1](https://forums.nesdev.org/download/file.php?id=2800) | Sunsoft FME-7 (69) | all-permissive or zlib (pinobatch/little-things-nes) | fetched by `tools/fetch-test-roms.sh` | Checks how much work RAM the Sunsoft FME-7 can access |
| Mapper-specific Tests | [Holy Mapperel](https://pineight.com/nes/holydiverbatman-bin-0.01.7z) | Multiple (0,1,2,3,4,7,etc.) | Zlib (github.com/pinobatch/holy-mapperel) | fetched by `tools/fetch-test-roms.sh` | Detects over a dozen mappers and verifies that all PRG ROM and CHR ROM banks are reachable, that PRG RAM and CHR RAM can be written and read back without error, and that nametable mirroring, IRQ, and WRAM protection work. (Formerly Holy Diver Batman) |
| Mapper-specific Tests | [mmc3bigchrram](https://forums.nesdev.org/download/file.php?id=5166) | MMC3 (4), 32K CHR-RAM NES 2.0 | all-permissive or zlib (pinobatch/little-things-nes) | fetched by `tools/fetch-test-roms.sh` | MMC3 test for large 32kb CHR RAM with NES 2.0 headers |
| Mapper-specific Tests | [mmc3irqtest](https://forums.nesdev.org/viewtopic.php?p=261236#p261236) | MMC3 (4) | none; posted on forums.nesdev.org for people to run | fetched by `tools/fetch-test-roms.sh` | MMC3 scanline IRQ test and $C000 glitch investigation. |
| Mapper-specific Tests | [serom](https://forums.nesdev.org/download/file.php?id=3753) | MMC1 SEROM/SHROM/SH1ROM (1) | see LICENSE.txt in the archive | fetched by `tools/fetch-test-roms.sh` | Tests the constraints of SEROM / SHROM / SH1ROM variations of the MMC1 boards. |
| Mapper-specific Tests | [NES 2.0 Submapper Tests](https://forums.nesdev.org/viewtopic.php?t=9350) | Mappers 2, 3, 7, 34 | none; posted on forums.nesdev.org for people to run | fetched by `tools/fetch-test-roms.sh` | 2_test - Mapper 2, Submappers 0, 1 and 2 |
| Mapper-specific Tests | [vrc24test](http://forums.nesdev.org/download/file.php?id=10017) | VRC2/4 (21, 22, 23, 25) | none; posted on forums.nesdev.org for people to run | fetched by `tools/fetch-test-roms.sh` | Detects and tests all VRC 2/4 variants |
| Mapper-specific Tests | [vrc6test](http://www.mediafire.com/download/6hvuj53omv8y3fn/vrc6test.zip) | VRC6 (24, 26) | none; posted on forums.nesdev.org for people to run | fetched by `tools/fetch-test-roms.sh` | VRC6 mirroring tests |
| Mapper-specific Tests | [mmc5ramsize](https://forums.nesdev.org/viewtopic.php?p=244062#p244062) | MMC5 (5) | none; posted on forums.nesdev.org for people to run | fetched by `tools/fetch-test-roms.sh` | MMC5 large PRG-RAM support tests |
| Mapper-specific Tests | [mmc5_pcmread_test](https://github.com/nesdev-org/MesenCE/pull/96#issuecomment-4414330219) | MMC5 (5) | unknown (GitHub PR comment) | not directly fetchable | MMC5 PCM read mode test (requires functional scanline counter) |
| Mapper-specific Tests | [mmc5_5011ignorance](https://drive.google.com/file/d/1dOOsIvBPTMOZuwBZdNqEVLZlVD_LA67v/view?usp=sharing) | MMC5 (5) | unknown (Google Drive) | not directly fetchable | Test for $5011 direct write being ignored in read-mode |
| Mapper-specific Tests | [mmc1atest](https://forums.nesdev.org/viewtopic.php?t=23619) | MMC1A (155) vs MMC1B (1) | zlib | fetched by `tools/fetch-test-roms.sh` | Characterizes behavior of MMC1A vs. MMC1B |
| Mapper-specific Tests | [n163_soundram](https://forums.nesdev.org/viewtopic.php?p=284414#p284414) | Namco 163 (19) | none; posted on forums.nesdev.org for people to run | fetched by `tools/fetch-test-roms.sh` | Test for Namco 163 audio sound RAM read-back. |
| Mapper-specific Tests | [n163_soundram_init](https://forums.nesdev.org/viewtopic.php?p=285135#p285135) | Namco 163 (19) | none; posted on forums.nesdev.org for people to run | fetched by `tools/compare/corpus/fetch.py` | Test for Namco 163 audio sound RAM contents at power-on. |
| Mapper-specific Tests | [n163_addresswrappingtest](https://github.com/HeeminTV/Famicom-Tests/tree/main/n163_addresswrappingtest) | Mapper 0, for a swap to Namco 163 (19) | DBPL v1.1 (HeeminTV/Famicom-Tests) | fetched by `tools/fetch-test-roms.sh` | Test for Namco 163 audio sound RAM port's auto-increment mode ($F800.7) address wrapping behavior |
| Mapper-specific Tests | [n163_rammirroringtest.nes](https://github.com/HeeminTV/Famicom-Tests/tree/main/n163_rammirroringtest) | Namco 163 (19) | DBPL v1.1 (HeeminTV/Famicom-Tests) | fetched by `tools/fetch-test-roms.sh` | INES Mapper 019 RAM mirroring implementation test (+ N163 sound test) |
| Mapper-specific Tests | [n163_pin22_verification](https://drive.google.com/file/d/1yP7W9RoxcRm-v7TA6GfyS0E354DTtU0E/view?usp=sharing) | Namco 163 (19) | unknown (Google Drive) | not directly fetchable | N163 pin 22 behavior test ($5800.7 return value) |
| Mapper-specific Tests | [X1005_mirr_reg_mirr_test](https://drive.google.com/file/d/10jJ1RNAxlelzCy7vN_pHuDPtJGq0VMJE/view?usp=sharing) | Taito X1-005 (80) | unknown (Google Drive) | not directly fetchable | Taito X1-005 $7EF6 register mirror test |
| Input Tests | [allpads](https://github.com/pinobatch/allpads-nes/releases/latest/download/allpads.nes) | NROM (0) | Zlib (github.com/pinobatch/allpads-nes) | fetched by `tools/compare/corpus/fetch.py` | Multiple controller test supporting NES controller, Super NES controller, Famicom microphone, Four Score, Zapper, NES Arkanoid controller, and Super NES Mouse; also has raw 32-bit report mode |
| Input Tests | [dma_sync_test_v2](https://forums.nesdev.org/download/file.php?id=5905) | NROM (0) | none; posted on forums.nesdev.org for people to run | fetched by `tools/fetch-test-roms.sh` | Tests DMC DMA read corruption |
| Input Tests | [vaus](https://forums.nesdev.org/download/file.php?id=21972) | NROM (0), Arkanoid paddle | none; posted on forums.nesdev.org for people to run | fetched by `tools/compare/corpus/fetch.py` | Arkanoid controller 9-bit result test |
| Input Tests | [Zap Ruder](https://github.com/pinobatch/zap-ruder/releases/latest/download/ruder.nes) | NROM (0), Zapper | NOASSERTION / see repo (pinobatch/zap-ruder) | fetched by `tools/compare/corpus/fetch.py` | Test for the Zapper, including dual wield but not the serial Vs. variant |
| Input Tests | [spadtest-nes](https://forums.nesdev.org/download/file.php?id=5356) | NROM (0), SNES pad | unknown (NESdev forum attachment) | http_403 | Super Nintendo controller test (when connected to a NES) |
| Input Tests | [mset](https://forums.nesdev.org/viewtopic.php?p=231608#p231608) | unknown | unknown (see source URL) | not directly fetchable | SNES mouse test |
| Input Tests | [mict](https://forums.nesdev.org/viewtopic.php?f=3&t=18314&p=232358#p232358) | Famicom microphone | none; posted on forums.nesdev.org for people to run | fetched by `tools/compare/corpus/fetch.py` | Famicom microphone test |
| Input Tests | [Telling LYs?](https://forums.nesdev.org/viewtopic.php?f=22&t=18998) | NROM (0) | zlib | fetched by `tools/fetch-test-roms.sh` | Tests whether input can change on any scanline |
| Input Tests | [ctrltest](https://forums.nesdev.org/viewtopic.php?f=2&t=19752) | unknown | unknown (see source URL) | not directly fetchable | Generic log of 16-bit report on all 5 input data lines. |
| Input Tests | [raw pack2](https://forums.nesdev.org/viewtopic.php?p=106954#p106954) | unknown | unknown (see source URL) | not directly fetchable | Immediate state of 32-bit report on all 5x2 input data lines. Immediate state of 64-bit report on all 5x2 input data lines. |
| Input Tests | [zapper tests](https://forums.nesdev.org/viewtopic.php?f=9&t=13021) | unknown | unknown (see source URL) | not directly fetchable | Simple tests for displaying output of zapper reads. |
| Input Tests | [powerpadgesture](https://forums.nesdev.org/viewtopic.php?t=24192) | unknown | unknown (see source URL) | not directly fetchable | Gesture test for Power Pad displaying log of presses and releases. |
| Input Tests | [POWERPAD.NES](https://www.nesdev.org/powerpd.zip) | NROM (0), Power Pad | unknown (nesdev.org archive) | fetched by `tools/compare/corpus/fetch.py` | Old simple test for Power Pad. |
| Input Tests | [d34test](https://forums.nesdev.org/viewtopic.php?p=294558#p294558) | unknown | unknown (see source URL) | not directly fetchable | Generic log of 32-bit report on D3 and D4 data lines, with 16-bit report on D0. |
| Input Tests | [kmbtest](https://forums.nesdev.org/viewtopic.php?p=294558#p294558) | unknown | unknown (see source URL) | not directly fetchable | Input test for a proposed USB Keyboard and Mouse interface. |
| Input Tests | [Hori Tracker](https://github.com/TakuikaNinja/HoriTracker/releases/latest/download/HoriTracker.zip) | NROM (0), Hori Track | GitHub (TakuikaNinja/HoriTracker) | fetched by `tools/compare/corpus/fetch.py` | Input display for the Hori Track . |
| Misc Tests | [characterize-vs](https://forums.nesdev.org/download/file.php?id=1415) | Vs. System (99) | none; posted on forums.nesdev.org for people to run | fetched by `tools/compare/corpus/fetch.py` | VS System tests |
| Misc Tests | [nes-audio-tests](https://github.com/bbbradsmith/nes-audio-tests) | NROM/various/expansion | "may be freely redistributed and modified for any purpose" (readme.md) | fetched by `tools/fetch-test-roms.sh` | NSF and NES ROM tests for expansion audio sound, NSF behaviour, and other various audio related things. |
| Mapper-specific Tests | [FdsIrqTests v7](https://forums.nesdev.org/viewtopic.php?t=16507) | FDS (20) | none; posted on forums.nesdev.org for people to run | fetched by `tools/compare/corpus/fetch.py` | The timer interrupt of the disk system |
| Mapper-specific Tests | [test28](https://github.com/pinobatch/little-things-nes/tree/master/test28) | Action 53 (28) | zlib (pinobatch/little-things-nes) | fetched by `tools/fetch-test-roms.sh` | Banks and mirroring of the Action 53 mapper |
| PPU Tests | [oamtest3](https://forums.nesdev.org/viewtopic.php?p=128842) | NROM (0) | none; posted on forums.nesdev.org for people to run | fetched by `tools/fetch-test-roms.sh` | What a leftover OAMADDR does to the first two sprites |

## 6. Freely distributable homebrew (`homebrew.json`)

| Name | Author | Board | License & source | Status | What it exercises |
| --- | --- | --- | --- | --- | --- |
| [Nova the Squirrel (v1.0.6a)](https://github.com/NovaSquirrel/NovaTheSquirrel) | NovaSquirrel | UNROM/SGROM? (verify header on fetch; check mapper) | GPL-3.0-or-later (code); CC BY-NC-SA 4.0 (assets, non-commercial; see repo README/LICENSE) ([source](https://github.com/NovaSquirrel/NovaTheSquirrel)) | fetched | Full commercial-scale action platformer with scrolling, dynamic CHR-RAM/bank updates, complex enemy AI, sprite multiplexing, and music engine. |
| [RHDE: Furniture Fight (v0.07)](https://github.com/pinobatch/rhde-nes) | Damian Yerrick (tepples) | NROM-256 (mapper 0) | FSF All-Permissive (copying and distribution permitted with or without modification, with notice) ([source](https://raw.githubusercontent.com/pinobatch/rhde-nes/master/LICENSE.txt)) | fetched | Explicitly listed on NESdev Tricky-to-emulate_games (via Double Action 53): relies on sprite priority bit vs OAM index interaction to place characters behind furniture. |
| [Thwaite (v0.04)](https://github.com/pinobatch/thwaite-nes) | Damian Yerrick (tepples) | NROM-128 (mapper 0) | GPL-3.0 ([source](https://github.com/pinobatch/thwaite-nes)) | fetched | Fast action arcade game with simultaneous projectiles, explosion animations, sprite flicker, and optional SNES mouse input. |
| [Concentration Room (v0.02a)](https://github.com/pinobatch/croom-nes) | Damian Yerrick (tepples) | NROM-128 (mapper 0) | GPL-3.0 ([source](https://github.com/pinobatch/croom-nes)) | fetched | Full-screen nametable tile flips, APU audio driver, and NTSC/PAL-aware timing. |
| [robotfindskitten NES (v0.10)](https://github.com/pinobatch/rfk-nes) | Damian Yerrick (tepples) | NROM (mapper 0) | Zlib ([source](https://github.com/pinobatch/rfk-nes)) | fetched | 2-player input, nametable text rendering, PRNG seeded from player timing. |
| [240p Test Suite NES (v0.23)](https://github.com/pinobatch/240p-test-mini) | Damian Yerrick (tepples), after Artemio Urbina | BNROM (34) / UNROM (2) / NROM? (see release archive) | GPL-2.0 ([source](https://github.com/pinobatch/240p-test-mini)) | fetched | Updated v0.23 (nes-test-roms ships v0.22): video timing, overscan, scroll, drop shadow, striped sprite, MDFourier APU test tones, and clock-rate detection. |
| [Blade Buster](https://www.nesworld.com/article.php?system=nes&data=neshomebrew) | High Level Challenge (HLC!) | MMC3 / UxROM (verify; already bundled in nes-test-roms/other/BladeBuster.nes) | Freeware homebrew (author release; verify terms before redistribution outside nes-test-roms) ([source](https://github.com/christopherpow/nes-test-roms/blob/master/other/BladeBuster.nes)) | already in nes-test-roms | Intense bullet-hell caravan shoot-em-up pushing sprite counts, scanline scrolling, and frame-time budgets. |
| [Streemerz (Action 53 bundle)](https://www.fauxgame.com/) | Faux Game Company / Mr. Podunkian | Action 53 (mapper 28, unsupported by ratnes) | Freeware homebrew (already bundled in nes-test-roms/other/Streemerz_bundle.nes; verify license before separate redistribution) ([source](https://github.com/christopherpow/nes-test-roms/blob/master/other/Streemerz_bundle.nes)) | already in nes-test-roms | Vertical grappling platformer with TASVideos published runs (#2422, #2923); tests mapper 28 once supported. |
| [Alter Ego / Chase / Zooming Secretary (Shiru)](https://shiru.untergrund.net/software.shtml) | Shiru (with PinWizz for Zooming Secretary) | NROM (mapper 0) | Freeware with source code (Zooming Secretary under CC-BY; server returned HTTP 403 to automated client during corpus collection) ([source](https://shiru.untergrund.net/software.shtml)) | manual fetch | Classic cc65/neslib NROM games pushing sprite animation, palettes, and FamiTone audio; fetch manually if needed. |

## 7. What was skipped or failed, and source terms

- **Legacy movie formats:** `.fcm` (FCE Ultra), `.fmv` (Famtasia), `.vmv` (VirtuaNES),
  `.bkm` (pre-1.7.2 BizHawk), and `.gbmv` (GameHawk, seen on `#7490`) are listed in the
  manifests and skipped by `movies.py`.
- **Unrepresentable movie features:** `movies.py` flags savestate-anchored runs (`#6012`
  also performs a cartridge swap from SMB3 to SMB), saved RAM, power cycles, Zapper or
  other peripherals, four-player adapters, FDS disk commands, PAL timing (`#6622`),
  expansion devices (`#4521`), and `SubNESHawk` subframe `Reset Cycle` inputs (e.g.,
  `#4032`, `#4554`, `#4567`, `#5273`, `#5765`, `#5780`, `#7280`, `#4065`, `#4135`, `#6260`).
- **Unreachable benchmark / homebrew URLs:**
  - NESdev forum attachments (`forums.nesdev.org/download/file.php`) and
    `shiru.untergrund.net` returned HTTP `403` to the automated client (not bypassed).
  - Legacy `blargg.8bitalley.com/parodius/...` links returned HTTP `404` (including
    `square_timer_div2`, `test_apu_env`, `test_apu_sweep`, `test_apu_timers`,
    `test_tri_lin_ctr`).
  - `FDS-Audio-Registers` latest release link returned HTTP `404`.
- **Terms & licensing:**
  - TASVideos API and movies: non-commercial viewing/verification; credit authors and
    publication IDs (<https://tasvideos.org/TermsOfUse>).
  - Private commercial ROM archives remain exclusively in the local cache and sandbox;
    no ROM bytes are committed or transmitted.
  - Benchmark ROMs and homebrew retain their upstream licenses recorded in
    `benchmark_roms.json` and `homebrew.json`.
