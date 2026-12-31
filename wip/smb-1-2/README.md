# Super Mario Bros. 1-2: the first six sections underground

Work in progress, 31 December 2026. This folder is about the lower bound for the part after
[1-1](../smb-1-1/). Six sections are checked so far, for every size of Mario: small, big and with
fire. They are part of the [checked bound for the whole game](../../docs/optimality.md#the-2115-frame-check),
and all of their 112 frames count there.

## In short

From the first moment at which the player controls Mario underground in 1-2, it takes **at least
112 frames** until the game begins to draw column 42 of the level, whatever is pressed on both
controllers. Until then nothing can happen but ordinary play or Mario's death. This is shown in six
sections, and the proved `liftcheck` of hosted run
[`52926439037`](https://github.com/mikolalysenko/ratnes/actions/runs/52926439037) accepted them as
parts of the proof for the whole game.

| Section | From | To | The picture has moved by then | Frames from control, at least |
| --- | --- | --- | ---: | ---: |
| 1 | first control underground | column 28 | 96 to 98 pixels | – |
| 2 | column 28 | column 32 | 160 to 162 pixels | 48 |
| 3 | column 32 | column 34 | 192 to 194 pixels | 61 |
| 4 | column 34 | column 36 | 224 to 226 pixels | 74 |
| 5 | column 36 | column 38 | 256 to 258 pixels | 86 |
| 6 | column 38 | column 42 | 320 to 322 pixels | 112 |

**Where the 112 frames come from.** At the first
moment of control Mario is at x 40. When column 42 has been drawn, he is at x 319 at least, because the
picture has moved 320 pixels by then and he can’t fall behind its left edge. At his highest speed, 2.5
pixels a frame, that takes 112 frames.
An early form counted only how far the game has drawn the level, which goes on at up to 4 pixels a frame.
It gave 32 frames for the first two sections; they give 48 now.

**How far the next sections are.** The sections behind column 42 aren't part of the bound for the whole
game yet. State of 31 December 2026:

| Section | From | To | Frames from control, at least | State |
| --- | --- | --- | ---: | --- |
| 7 | column 42 | column 46 | 138 | accepted on its own |
| 8 | column 46 | column 50 | 162 | accepted on its own |

"Accepted on its own" means that the proved `liftcheck` has read the section and found nothing that leads
out of it, whatever is pressed. Each starts from all the situations in which the section before it leaves
Mario alive. For these sections to count, the title screen after the last lost life has to be linked to the
books for the beginning of the game. That link is accepted on its own too. What is missing is the
calculation and the check of the whole.

**What a frame is here.** For each picture the game does its work once: it reads the controllers,
moves everything and prepares the next picture, about 60 times a second. We count these rounds of
work. If a round takes longer than a picture lasts, the screen shows the old picture once more and
our count goes up by one only. So the real time can be longer than our number, never shorter.

Columns are 16 pixels wide and are drawn ahead of the picture, on the right.

The numbers are small because the sections are short. They add up, section by section.

## Where it starts

- 1-2, underground: Mario at x 40, y 48, falling. The picture stands at the left end, the clock
  shows 400, the level is drawn up to column 23, two goombas wait at x 247 and 263.
- Mario is small, big or has fire.
- This is the last situation of the section before, which leads from the request for 1-2 to this
  moment. That one is accepted too: see
  [from the flagpole to control in 1-2](../smb-1-1/castle/pole-to-1-2.md).
- Memory that isn't known at this moment stays open: 736 of the 2,048 bytes may hold any value,
  the random numbers among them.

**No condition is left.** Earlier versions assumed that Mario is small, and that each digit of the
scores holds a number from 0 to 15. The first isn't needed any more, and the second is now part of
what the section before proves.

## What is proved

1. At least 112 frames pass between the start and column 42.
2. There are only two kinds of way out of each section: Mario is alive when the new column begins,
   or he is dying. So no level ends inside these sections, no other level begins, and Mario doesn't
   get out through the floor, the ceiling or the walls.

New in the second section are a brick with several coins, a third goomba, and the first pillars. In the
third section that goomba walks between two pillars, and the books have to know that it stays there.

## How it was checked

- A program that nobody has to trust wrote a list of all situations that can come up: 823,201 groups
  for the first section, 1,110,764 for the second, 1,020,280 for the third, 782,083 for the fourth,
  1,237,629 for the fifth and 964,772 for the sixth. Every combination of buttons is allowed in
  every frame, pausing too.
- The checker went through all of these lists. For each group it confirmed that the next instruction
  of the game leads into another group of the list or to one of the ways out. That took less
  than four minutes for each section.
- As a test, 50 altered versions of each of the first two sections with one false statement each were sent
  as well, for the form that gave 32 frames: the claim one higher, three small changes to the game's
  program, wrong starting situations, and limits set one too tight. All 100 were refused.
  The new form has such tests in the proof for the whole game.
- The sections fit together. The section before has four ways out with Mario in control; each is
  covered by the start of the first section. Every way out of a section that leaves Mario alive is
  covered by a starting situation of the next one. The checker has compared all of them
  in the run for the whole game.

## What is not proved yet

- What follows after a lost life, further than the black screen before the new start, and what
  follows after the last life, further than the title screen. The second is a way that limits this
  proof as well: it comes to hardly more than the one over the ground. For a higher number the title
  has to be linked to the books for the beginning of the game.
- Anything after column 42.
