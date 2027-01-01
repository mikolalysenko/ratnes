# Super Mario Bros. 1-2: the first nine sections underground

Work in progress, 1 January 2027. This folder is about the lower bound for the part after
[1-1](../smb-1-1/). Nine sections are checked so far, for every size of Mario: small, big and with
fire. They are part of the [checked bound for the whole game](../../docs/optimality.md#the-2275-frame-check),
and all of their 213 frames count there.

## In short

From the first moment at which the player controls Mario underground in 1-2, it takes **at least
213 frames** until he is at x 512 in the level, whatever is pressed on both
controllers. Until then nothing can happen but ordinary play or Mario's death. This is shown in nine
sections, and the proved `liftcheck` of hosted run
[`53159992409`](https://github.com/mikolalysenko/ratnes/actions/runs/53159992409) accepted them as
parts of the proof for the whole game.

| Section | From | To | The picture has moved by then | Frames from control, at least |
| --- | --- | --- | ---: | ---: |
| 1 | first control underground | Mario has landed, or stands at the left edge | none | – |
| 2 | there | column 28 | 96 to 98 pixels | – |
| 3 | column 28 | column 32 | 160 to 162 pixels | 72 |
| 4 | column 32 | column 34 | 192 to 194 pixels | 85 |
| 5 | column 34 | column 36 | 224 to 226 pixels | 97 |
| 6 | column 36 | column 38 | 256 to 258 pixels | 110 |
| 7 | column 38 | column 42 | 320 to 322 pixels | 136 |
| 8 | column 42 | column 46 | 384 to 386 pixels | 161 |
| 9 | column 46 | x 512 | less than 446 pixels | 213 |

**Where the 213 frames come from.** At the first
moment of control Mario is at x 40, at rest and at the top of the picture. First he falls, whatever is
pressed, and in the air he can hardly speed up: in the first 33 frames he moves at most 21 pixels. The
451 pixels that are left until x 512 take 180 frames at his highest speed, 2.5 pixels a frame. The first
section is new since the proof of 2,275 frames; before, it counted his highest speed from the first frame on
and came to 189.
An early form counted only how far the game has drawn the level, which goes on at up to 4 pixels a frame.
It gave 32 frames up to column 32; now it is 72.

**What comes next.** The next stretch would lead to x 608, at least 251 frames after the first moment
of control. That is about 38 frames more. The proof has to know there that the first two goombas of the
level are gone, whatever Mario does. They walk up and down on the left of the pillar in column 17 until the
picture leaves them behind. So limits for them have to go through all the sections from the start of 1-2 on.

We tried this in another form first, with the time since control as the count. The checker has accepted
fifteen of its seventeen sections, each on its own (1 January). But now that the start from rest counts, that
form would bring only about 15 frames more. So it rests, and we are writing the sections again in today's
form with the limits for the goombas added. Until they are joined to the whole proof, the 213 frames above
are what counts.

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

1. At least 213 frames pass between the start and x 512.
2. There are only two kinds of way out of each section: Mario is alive when the new column begins
   or when he is at x 512, or he is dying. So no level ends inside these sections, no other level begins, and Mario doesn't
   get out through the floor, the ceiling or the walls.

New in the third section are a brick with several coins, a third goomba, and the first pillars. In the
fourth section that goomba walks between two pillars, and the books have to know that it stays there.

## How it was checked

- A program that nobody has to trust wrote a list of all situations that can come up: 2,299,167 groups
  for the first section, 823,201 for the second, 1,110,764 for the third, 1,020,280 for the fourth,
  782,083 for the fifth, 1,237,629 for the sixth, 978,882 for the seventh, 571,168 for the eighth and
  736,542 for the ninth. Every combination of buttons is allowed in every frame, pausing too.
- The checker went through all of these lists. For each group it confirmed that the next instruction
  of the game leads into another group of the list or to one of the ways out. That took less
  than four minutes for each section.
- As a test, 50 altered versions of each of today’s second and third sections with one false statement each
  were sent as well, for the form that gave 32 frames: the claim one higher, three small changes to the game's
  program, wrong starting situations, and limits set one too tight. All 100 were refused.
  The new form has such tests in the proof for the whole game.
- The sections fit together. Every way out of the section before that leaves Mario in control is
  covered by the start of the first section. Every way out of a section that leaves Mario alive is
  covered by a starting situation of the next one. The checker has compared all of them
  in the run for the whole game.

## What is not proved yet

- What follows after a lost life in 1-2, once the player controls Mario again, and a fall there that isn’t
  over 254 frames after the hit. That way comes to 2,324 frames and would limit a longer proof.
- Anything behind x 512.
