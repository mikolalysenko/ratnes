# The poster

`build.py` writes "How the NES works" (36 × 24 in, landscape, 1/8 in bleed) as one HTML file;
`render.py` checks its layout and makes the PDF and the 300 dpi images. The border line stands 1/2 in inside the cut
(`LINE` in `build.py`); `render.py` stops if anything but the stripes stands outside it.

```sh
python3 tools/poster/verify.py 300
python3 tools/poster/verify_console.py
python3 tools/poster/verify_chip.py TRACES 10000   # one minute; TRACES is 65x02/nes6502/v1 of SingleStepTests
python3 tools/poster/build.py FONT_DIR OUT_DIR
python3 tools/poster/render.py OUT_DIR --final
```

- `model.py` holds the processor's equations as small expressions. The same expression is typeset and
  evaluated, so what is checked is what is printed. `ADDRESS` and `ACCESS` are the arrows of "One cycle".
- `chip.py` runs the printed processor as a whole: the arrows, the numbered steps of "Interrupts and reset", power-on, and the
  53 opcodes that the Lean files leave out. The timing diagram in section 9 is its output.
- `verify_chip.py` compares that with two things: ratnes' source in `crates/cpu/src`, which `rtpy.py` runs as Python, in
  lockstep on random programs with random rdy, reset, irq and nmi; and the published bus traces, for all 256 opcodes, with
  the grid's cycle counts. No formal specification of the 53 opcodes exists, so for them this is a test and not a comparison
  with something proved. The traces have no interrupts and never hold the chip: those rules, and that SHA, SHX, SHY and TAS store
  normally when their read was held, are checked only against the source.
- `verify.py` evaluates them against the exported Lean files on random inputs, for all 203 opcodes:
  whole instructions, bus traces and single cycles. `leanpy.py` runs the Lean files as Python (only
  the subset that `tools/lean/export.py` writes), so no Lean installation is needed. The 13 definitions that
  state propositions, and the two `BusInstrOk` structures, are not functions: `meaning` in `build.py`
  sets them by hand, so compare them by eye when a spec changes. The same goes for all prose.
- `console.py` holds the rest of the console in the same language: the picture, the PPU's dots and registers,
  the sound chip, the bus, sprite copying, the controllers and seven boards. `verify_console.py` compares it
  with the AnTT specifications in `crates/*/specs`, which `anttpy.py` runs as Python: whole frames dot by dot,
  the sound chip in lockstep under random writes, the other parts on random states. Nothing of this part exists in Lean.
  Not checked: `MIX` (the speaker's formula, from `src/wav.rt`), the frame map and all prose. Left out of the sheet: PPU
  registers used while the picture is drawn, the two-dot delay of mask, OAM corruption, decay of the
  PPU's bus, the bus phases of sample fetches, how PAL and Dendy change the sound chip, and the other 12 boards.
- `facts.py` reads the opcode grid and palette from the repository, and stops if the Lean model and the
  implementation disagree. `build.py` stops if a Lean definition is named nowhere on the sheet.
- `screen.py` holds the example screen as tiles, palettes and sprites.
- `art.py` draws the console and controller. The five stripe colours stand for the five kinds of
  instruction wherever they appear.
- `FONT_DIR` holds OFL fonts: Libertinus Serif (Regular, Italic, Bold) and IBM Plex Sans Condensed
  (Regular, Medium, SemiBold) as `.ttf` from https://github.com/google/fonts, and
  `LibertinusMath-Regular.otf` from https://github.com/alerque/libertinus/releases (the Google copy
  lacks its maths table). The headings are Anybody, two instances of the Google variable font:
  `fonttools varLib.instancer Anybody.ttf wdth=150 wght=900 -o Anybody-ExtraExpandedBlack.ttf` and
  `wdth=125 wght=800 -o Anybody-ExpandedExtraBold.ttf`.
- Needs Python with `fonttools brotli pymupdf pillow latex2mathml`, and Google Chrome.
