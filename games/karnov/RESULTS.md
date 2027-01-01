# What was run

[README.md](README.md) says what each result covers. The programs in Rattle are built without proofs.

## The checks

Run on 2026-12-30, `jump` and `phases` on 2026-12-31: `prefix` and `route` on a Mac, the others on the builder. The bounds are those that this folder had first
found with a processor, sets and console rules of its own, before it was moved onto `tools/kit`. `ends` lists the settings
that work, as dot-offset/get-first/alignment.
`jump` and `phases` were run again on 2027-01-01, on the emulator as of `5daf3d51`, with the same result.

```text
passed   route      mode_calls=22 camera=2496 setup=14 live=376 death=544 after_load=3430 frames=3639
passed   replay     start=64 end=6262 text=6332 frames=6199 clocks=2215311840
passed   ordinary   start=64 end=4952 text=5022 frames=4889 clocks=1747162380
passed   jump       start=64 end=1548 text=1618 frames=1485 clocks=530688516
passed   phases     tried=24 ends=0/0/0 0/0/1 0/0/2 0/0/3 1/0/0 1/0/1 1/0/2 1/0/3 1/1/0 1/1/1 1/1/2 1/1/3 2/0/0 2/0/1 2/0/2 2/0/3 2/1/0 2/1/1 2/1/2 2/1/3
passed   trace      camera=2496 init=5235 setup=14 live=470 death=544 nmi=13 sprite=20315 hit=23964 wait=28376 ram=5ad16a95e99894c9
passed   openings   openings=6 starts=54
passed   prefix     frames=222 power_on=270 first_input=210 states=118027
```

The checks also have to object when the game is changed. With one byte altered so that play starts in the ending's mode, `prefix`
refused it at the two places that stage 9 comes to within 212 frames; two others lie on ways that aren't reached by then. It
refused a changed loop at each of the two waits, and `route` refused a boss that dies after 9 hits or into another mode.

`replay` on its own prints the time as `0:01:43.146`, from the first Start to the ending. The hash of the RAM in all 6,400
frames is `5ad16a95e99894c998e830d0e0c42d56248e31c2f42cc0947191e9c6ddea272f`; `trace` compares the start of it.

## Searches by trial

These are samples. The first ones, below, looked at stage 9 and found no early ending. A later one found the jump from
stage 3, so a search without a result says little.

A stress search used a local extension of `tools/clocked`. It first simulated 5,807,503 frames across nine stage openings.
The final stage-9 sample was then enlarged by 2,652,179 frames.

```text
stage=9 max_before=26781 f=1789 max_wait=29528 f=2060 late=53 unusual=0 errors=0 frames=5807503 cpu=110.71s
stage=9 max_before=24829 f=2063 max_wait=29703 f=1896 late=8 unusual=0 errors=0 frames=2652179 cpu=40.96s
```

The second search's eight late cases were in `$DF61..$DF66`, the sprite wait.
Two cases were replayed on ratnes through ten more frames. Both stayed in
ordinary gameplay mode `$0B`.

For a stage-9 state at frame 2120 whose next update returned near the
vertical blank, a search tested all 65,536 pairs of held controller
bytes on the next frame. Its final output was

```text
root 2121 pc=c069 mode=b
best=29750 pad=1d02 late=0 end=0 dispatch=0
```

This exhaustive one-frame check applies to that one reached state only.
Inputs that change during the frame and other earlier histories remain open.

## The jump from stage 3

Found with a simulator in C that counts every cycle. It isn't in the repository; what counts is the replay on `ratnes`. The
first run, of 2,855 frames, is from 2026-12-30. On 2026-12-31 came three more, of 2,743, 1,943 and 1,485 frames; the last is
the present one.

- With Mesen 2.1.1 the present run enters the ending in frame 1,548, as on `ratnes`, from Mesen's own start and with `ratnes`'s
  clocks. With all inputs one frame later it works from Mesen's own start only.
- With both starts all of RAM outside the stack page is the same as on `ratnes` in all 1,748 frames compared. The run of 1,943
  frames differed in some counters with `ratnes`'s clocks, from frame 1,420 on. Which of the two is right there is open.
- On `ratnes` the program stops in frame 1,804, 186 frames after the last text, as it did with the three older runs. The ordinary
  run goes on for at least 1,500 frames after its end.
- FCEUmm and QuickNES don't get to the ending with this run. QuickNES does with a slower variant of 2,133 frames.
- The run of 2,743 frames held left and right, or up and down, together in nine frames. The search had let that in by mistake.
  The present run has no such frame.
- Whether a variant works depends on a few cycles. Of 510 variants of the present run that reached the ending in 7 of the 8
  settings of the simulator, 360 did so on Mesen from both starts, 108 from one of them, and 42 from neither. Of 150 variants of
  the run of 1,943 frames only 9 did from both.
- An ending in the mode byte isn't enough. One run of the simulator set `$0010` to `$10` in frame 2,385, on `ratnes` and Mesen
  too, and then hung before the text: a sprite byte had let in an interrupt of the sound unit that nobody answers. So the
  checks ask for the text as well.

## A second jump, not finished

On 2027-01-01 we looked at another jump from stage 3. It would end the game after about 1,245 to 1,310 frames instead of 1,485.
**No inputs are known that do it.** What follows comes from the simulator in C; none of it was replayed on `ratnes` or Mesen.

In the first frame of an upward scroll the table jump at `$C835` runs several times. The present run is interrupted in one of
them and lands in the stack page. In a later one, about 1,140 cycles on, an interrupt leads to `$068B` instead. There the
program runs through the table of the first large creature, which has six parts: the entries of its last two parts at `$0690`
and `$06A0`, the mask of living parts at `$06B9`, and the place that it attacks, at `$06BC` to `$06BE`. With `A2 41 81` there,
followed by zeros, the program does `LDX #$41` and `STA ($00,X)`. `$0041` points to `$0010`, so A becomes the mode. This way
needs neither the second creature nor an item.

What it takes:

- the second touch of a creature in the frame before the scroll starts, with the camera in row 14;
- again 29,779 to 29,786 cycles from one interrupt to the jump. Frames with such a touch took about 29,200 to 30,200;
- the player on the floor when the creature attacks, and far enough to the right. The creature keeps that place, the camera
  moves on, and at the jump it has to stand at X = `$A2`. That gives the three bytes;
- the last two parts in one of the places that leave the right value in A. With the parts put there by hand the simulator
  gets to the last text. We know 1,159 such places, counting each distance between the two parts on its own:

| Parts destroyed, counted from 0 | `$06B9` | Places |
|---|---|---:|
| 1 | `2F` | 865 |
| 0 | `1F` | 103 |
| 0 and 3 | `1B` | 103 |
| 0 and 1 | `0F` | 85 |
| 3 | `3B` | 3 |

Part 5 leads. Part 4 stands 14 pixels to its left and 6 to 14 above it, by how far the camera went down between the arrivals
of the two. Our first maps took 10 pixels for granted, so what they seemed to rule out was open again.

Where the searches ended:

- At the creature's first attack: 9,434 moments with a second touch, all with fewer than 26,000 cycles, and no ending.
- At its second attack: a planner takes a real play up to the creature's turn and tries the camera's ways from there. The
  nearest plans, with the frame of play of the jump:

| `$06B9` | Part 5 needed | Part 5 in the plan | Still wrong | Jump |
|---|---|---|---|---:|
| `0F` | `7D,73` | `7B,73` | 2 pixels to the side, 1 in the distance between the parts; part 0 has to be shot as well | 1,034 |
| `2F` | `6D,7F` | `6D,7F` | 2 pixels in the distance between the parts | 1,064 |
| `2F` | `7B,7B` | `7D,7B` | 2 pixels to the side; from a play in which part 0 was destroyed instead of part 1 | 1,098 |

- The last plan was tried with buttons. With its order of scrolls the player comes down two frames too late.
- The search was stopped while it was making more plays to plan from. These searches are samples, so they rule nothing out.

The next step is the planner on more plays with part 1 destroyed and part 0 alive, then the buttons for a plan that fits, and
last the number of cycles.

## Open

- A shorter run. The present one jumps after 1,275 frames of play. Two creatures and the first hit can be had after 920, and the
  second jump above might work from about 1,034 on.
- A jump that works at every power-on phase, and one after which the program doesn't stop.
- The jump without the stage select, and any test on a console.
- A bound for all inputs above 222, and a proof of any of the bounds. No proof was run for this folder, and no proved crate was
  changed.
