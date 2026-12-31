# Faults that games show on a console

An emulator has to show a game's own faults too. The NESdev wiki lists
[games with faults on consoles](https://www.nesdev.org/wiki/Game_bugs), many of which depend on the
exact dot of a register write, on the PPU's revision, or on what RAM holds at power-on. This page says
which of them were tried on ratnes, and with which settings. The games are not in this repository, and
no test of the suite runs them: these are observations, made on 2026-12-23 and 2026-12-24.

| Game | What the wiki says | What ratnes shows |
| --- | --- | --- |
| *Super Mario Bros.* | "a single scanline gets glitched" in certain CPU/PPU alignments, by a write to `$2000` at the end of the line before | The same, at the flagpole of 1-1: line 108 begins in the wrong nametable. One picture of 4,600, from one of 12 start positions (`alignment` 0, `dot-offset` 1) |
| *Super Mario Bros. 3* | "The first scanline after a scroll split is glitched", above the left side of the status bar | The same, in line 194 |
| *The Lord of King*, *Magic John* | "Will not boot on NES-001 (frontloader)" | A grey screen with `--ppu-warmup on`, which is the front loader; they start with `off`, a Famicom |
| *Micro Machines* | Wrong graphics on PPUs before the 2C02G | A stray line with `--ppu 2c02e`, none with `2c02g` |
| *Terminator 2: Judgment Day* | The copyright screen is skipped if RAM is filled with `$00` | Skipped with `fill:00`, shown with `fill:FF` |
| *Dancing Blocks* | Does not boot with `$FF` in two bytes of RAM | The same with `fill:FF`; boots with `fill:00` |
| *F-1 Race* (beta) | The title is skipped if two bytes of RAM are not zero | Skipped with `fill:FF`, shown with `fill:00` |
| *Famicom Jump II* | Freezes at the first start if the save RAM holds `$00`, and works after a reset | The same |
| *Wario's Woods* | [A flickering line](https://www.nesdev.org/wiki/MMC3#IRQ_Specifics) from the MMC3's counter | At 8 of 12 start positions, since the counter's filter counts three falls of M2 |

One that the wiki doesn't list, found when the whole library was compared with Mesen's pictures (2026-12-31):

- *Mick & Mack as the Global Gladiators* loses two sprites of its status line, mostly the number of lives and a digit of the
  count beside it. The game switches the picture off in the sprite fetches of line 193, writes all sprites anew through `$2004`,
  and the next frame copies row 0 of OAM over the row where the fetches were stopped
  ([Errata](https://www.nesdev.org/wiki/Errata#Video), and item 8 [here](semantics-ppu.md)). The simulated chip does so from
  every dot of the fetches (group `OAM CUTS` of [our ROM `oam`](test-roms.md#test-roms-from-the-chips-themselves)). Mesen 2.1.1
  shows the same digits missing with `enablePpuOamRowCorruption`, which it leaves off. No recording from a console was looked at.

Not confirmed:

- *Super Cars* "flickers on PPU revisions prior to 2C02G". The title screen and the garage are the same with
  `2c02e` and `2c02g`, picture for picture. The game waits for a change of `$2004` in one place, which was not
  reached; a race was not played.
- *Cybernoid* chooses another difficulty by the contents of RAM. The title screen does not show which.
- *Romancia* Rev 1 has "a slightly shaky status bar". Four pictures in a row were equal; it was not looked at for
  longer.

The other games of the wiki's list have not been tried.
