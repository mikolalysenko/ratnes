# Super Mario Bros. 1-2: the first two sections underground

Work in progress, 30 December 2026. This folder is about the lower bound for the part after
[1-1](../smb-1-1/). Two sections are checked so far, for every size of Mario: small, big and with
fire. They are not part of the bound for the whole game yet; that one ends at the moment at which
these begin.

## In short

From the first moment at which the player controls Mario underground in 1-2, it takes **at least
32 frames** until the game begins to draw column 32 of the level, whatever is pressed on both
controllers. Until then nothing can happen but ordinary play or Mario's death. This is shown in two
sections, and the proved `liftcheck` of hosted run
[`52809867561`](https://github.com/mikolalysenko/ratnes/actions/runs/52809867561) accepted both.

| Section | From | To | Frames, at least | The picture has moved by then |
| --- | --- | --- | ---: | ---: |
| 1 | first control underground | column 28 | 16 | 96 to 98 pixels |
| 2 | column 28 | column 32 | 16 | 160 to 162 pixels |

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

1. At least 16 frames pass between the start and column 28, and at least 16 more until column 32.
2. There are only two kinds of way out of each section: Mario is alive when the new column begins,
   or he is dying. So no level ends inside these sections, no other level begins, and Mario doesn't
   get out through the floor, the ceiling or the walls.

New in the second section are a brick with several coins, a third goomba, and the first pillars.

## How it was checked

- A program that nobody has to trust wrote a list of all situations that can come up: 472,035
  groups for the first section, 497,788 for the second. Every combination of buttons is allowed in
  every frame, pausing too.
- The checker went through both lists. For each group it confirmed that the next instruction
  of the game leads into another group of the list or to one of the ways out. That took one to
  three minutes for each section.
- As a test, 50 altered versions of each section with one false statement each were sent as well:
  the claim one higher, three small changes to the game's program, wrong starting situations, and
  limits set one too tight. All 100 were refused.
- The sections fit together. The section before has four ways out with Mario in control; each is
  covered by the start of the first section. The first section has 168 ways out that leave Mario
  alive; each is covered by a starting situation of the second. A separate program compared them by the
  checker's rules. The checker itself hasn't gone through all of it in one run yet.

## What is not proved yet

- What follows after a death. Both sections also end where Mario is dying. Before they can count
  for the whole game, each of these ends needs a short proof that the game isn't finished within the
  next 33 frames.
- Anything after column 32.
