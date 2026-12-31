# Super Mario Bros. 1-2: the first two sections underground

Work in progress, 31 December 2026. This folder is about the lower bound for the part after
[1-1](../smb-1-1/). Two sections are checked so far, for every size of Mario: small, big and with
fire. Both are part of the [checked bound for the whole game](../../docs/optimality.md#the-2051-frame-check).
They now count how far Mario himself is, and all of their 48 frames count there.

## In short

From the first moment at which the player controls Mario underground in 1-2, it takes **at least
48 frames** until the game begins to draw column 32 of the level, whatever is pressed on both
controllers. Until then nothing can happen but ordinary play or Mario's death. This is shown in two
sections, and the proved `liftcheck` of hosted run
[`52875285657`](https://github.com/mikolalysenko/ratnes/actions/runs/52875285657) accepted both as
parts of the proof for the whole game.

| Section | From | To | The picture has moved by then |
| --- | --- | --- | ---: |
| 1 | first control underground | column 28 | 96 to 98 pixels |
| 2 | column 28 | column 32 | 160 to 162 pixels |

**Where the 48 frames come from.** At the first moment of
control Mario is at x 40. When column 32 has been drawn, he is at x 159 at least, because the
picture has moved 160 pixels by then and he can’t fall behind its left edge.
At his highest speed, 2.5 pixels a frame, that takes 48 frames.
An earlier form counted only how far the game has drawn the level, which goes on at up to 4 pixels a frame.
It gave 32 frames.

## How far the next sections are

The sections behind column 32 aren't part of the bound for the whole game yet. State of 31 December
2026, morning:

| Section | From | To | Frames from control, at least | State |
| --- | --- | --- | ---: | --- |
| 3 | column 32 | column 34 | 60 | accepted on its own |
| 4 | column 34 | column 36 | 73 | accepted on its own |
| 5 | column 36 | column 38 | 86 | accepted on its own |
| 6 | column 38 | column 42 | 111 | accepted on its own |
| 7 | column 42 | column 46 | 137 | accepted on its own |
| 8 | column 46 | column 50 | 161 | being written, starts from the real ends of section 7 |

"Accepted on its own" means that the proved `liftcheck` has read the section and found nothing that leads
out of it, whatever is pressed. Each of them starts from all the situations in which the section before it
leaves Mario alive; a program of ours has compared them, and the checker does that again when the
whole chain is put together. What is missing for the bound: every section also ends where Mario is dying,
and a book has to follow him from there. Those for sections 1 to 6 are
accepted and fit. They follow him until the game takes the life, and six shared books go on from there over
the black screen to the new start. The way over the game-over screen still ends at the title; that limits
the whole to about 2,115 frames, whatever the later sections are worth, until the title is linked to the
books for the beginning of the game. The frames in the last line are calculated.

**What a frame is here.** For each picture the game does its work once: it reads the controllers,
moves everything and prepares the next picture, about 60 times a second. We count these rounds of
work. If a round takes longer than a picture lasts, the screen shows the old picture once more and
our count goes up by one only. So the real time can be longer than our number, never shorter.

Columns are 16 pixels wide and are drawn ahead of the picture, on the right.

The numbers are small because the sections are short. They are the first two of about twelve that
are planned for the way underground, and the numbers add up.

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

1. At least 48 frames pass between the start and column 32.
2. There are only two kinds of way out of each section: Mario is alive when the new column begins,
   or he is dying. So no level ends inside these sections, no other level begins, and Mario doesn't
   get out through the floor, the ceiling or the walls.

New in the second section are a brick with several coins, a third goomba, and the first pillars.

## How it was checked

- A program that nobody has to trust wrote a list of all situations that can come up: 825,299
  groups for the first section, 836,040 for the second. Every combination of buttons is allowed in
  every frame, pausing too.
- The checker went through both lists. For each group it confirmed that the next instruction
  of the game leads into another group of the list or to one of the ways out. That took less
  than two minutes for each section.
- As a test, 50 altered versions of each section with one false statement each were sent as well, for the
  form that gave 32 frames:
  the claim one higher, three small changes to the game's program, wrong starting situations, and
  limits set one too tight. All 100 were refused.
  The new form had four such tests in the proof for the whole game.
- The sections fit together. The section before has four ways out with Mario in control; each is
  covered by the start of the first section. The first section has 344 ways out that leave Mario
  alive; each is covered by a starting situation of the second. The checker has compared all of them
  in the run for the whole game.

## What is not proved yet

- What follows after a death, further than 117 frames. Both sections also end where Mario is dying.
  Two more books follow him from there for 117 frames, through most of the fall. That is enough for now:
  that way costs about 54 frames more than the one over the ground.
- Anything after column 32 for the whole game, and anything after column 46 at all.
