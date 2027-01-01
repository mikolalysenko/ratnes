# What is known about each game

One folder for each game, all of the same form. What any game can use is in [`tools/kit`](../docs/toolkit.md); a folder
here holds only what is true of one game.

| Game | Folder | What is checked |
|---|---|---|
| A made-up one | [`example`](example/) | 44 frames at least to the goal, and a run that takes as many |
| Karnov (USA) | [`karnov`](karnov/) | No ending within 222 frames of Start, whatever is pressed; 3,639 frames at least by the ordinary way through stage 9; a run of 1,485 that jumps from stage 3 to the ending, and one of 4,889 by the ordinary way. Tested, not proved |
| Mike Tyson's Punch-Out!! (Japan, USA) (Rev 1) | [`punchout`](punchout/) | The staff credits in frame 926, by their password, and no input gets there sooner; Tyson beaten in frame 5,856, without a lower bound so far |
| Castlevania III (USA) | [`castlevania3`](castlevania3/) | A run of 13,758 frames that jumps from the Clock Tower to the staff credits, in 1 of 24 power-on phases (one of 15,889 frames works in 4). Tested, not proved; no lower bound so far |

*Super Mario Bros.* 1-1 is older than this form and has a folder of its own, [`wip/smb-1-1`](../wip/smb-1-1/README.md). The
fastest runs of all games are in [`runs`](../runs/README.md).

## Run the checks

```sh
python3 games/example/make.py game.nes                  # writes the made-up game
python3 -m tools.kit check games/example                # lists the checks, with the results that they expect
python3 -m tools.kit check games/example game.nes       # runs the quick ones
python3 -m tools.kit check games/example game.nes bound # runs one, a slow one too; --all runs them all
```

A check has passed only if it finds exactly what the table expects. So a bound that gets better is noticed as well as
one that breaks. `skipped` means that it didn't run: it is slow, or needs `ratnes` or the Rattle compiler, which
[`tools/builder.sh`](../tools/builder.sh) has. `tests/test_games.py` runs the quick checks of every folder whose image it finds.

## What is in a folder

| File | Contents |
|---|---|
| `README.md` | The question, the results, and which premises each of them has |
| `profile.json` | The image by its SHA-256, names for bytes, goals, where a search starts: [the profile](../docs/toolkit.md#a-new-game-step-by-step) |
| `checks.py` | `CHECKS`, the table of what can be checked: a name, a function, the result expected, one line on what it says |
| `rules.py` | The game's frame loop as a subclass of `tools.kit.console.Console`, if there are bounds for all inputs |
| anything else | Modules with the checks, drivers in Rattle, movies |

Start with a copy of `example`. No image, no listing and no level data of a published game belongs here
([CONTRIBUTING.md](../CONTRIBUTING.md)). `check` takes any path, so a folder that isn't public can be somewhere else and
have the same form.

A result that covers all inputs, one that holds only for the ordinary way through, and one that was only tried are three
different things. Say in the README which one it is, and name the premises.
