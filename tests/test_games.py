"""The folders of games/: each has the form that games/README.md describes, and its quick checks find what they found
before. That needs the game's image, by its title from the profile in $RATNES_GAMES/nes-zips, and is skipped without
it. The example makes its own."""
import importlib.util
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [p for p in (ROOT, HERE) if p not in sys.path]
from harness import RATNES  # noqa: E402
from tools.kit import checks, image  # noqa: E402

GAMES = os.path.join(ROOT, "games")
FOLDERS = sorted(d for d in os.listdir(GAMES) if os.path.exists(os.path.join(GAMES, d, "profile.json")))


class Games(unittest.TestCase):
    def find(self, folder):
        if os.path.basename(folder.path) == "example":
            spec = importlib.util.spec_from_file_location("make", os.path.join(folder.path, "make.py"))
            make = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(make)
            return image.parse(make.image())
        path = os.path.join(os.environ.get("RATNES_GAMES", "games"), "nes-zips", folder.game.title + ".zip")
        if not os.path.exists(path):
            self.skipTest("no image of " + folder.game.title)
        return folder.game.image(path)

    def test_every_folder_says_what_it_checks(self):
        self.assertIn("example", FOLDERS)
        with open(os.path.join(GAMES, "README.md")) as f:
            table = f.read()
        for name in FOLDERS:
            with self.subTest(name):
                folder = checks.load(os.path.join(GAMES, name))
                self.assertTrue(folder.checks and folder.game.title)
                self.assertIn("(%s/" % name, table)
                self.assertFalse([f for f in os.listdir(folder.path) if f.lower().endswith((".nes", ".zip", ".fds"))])

    def results(self, name):
        folder = checks.load(os.path.join(GAMES, name))
        out = list(checks.run(folder, self.find(folder)))
        self.assertEqual([row for row in out if row[1] == "failed"], [])
        return {check: state for check, state, _ in out}

    def test_the_example(self):
        found = self.results("example")
        self.assertEqual(found, {"speed": "passed", "bound": "passed", "run": "passed" if os.path.isfile(RATNES) else "skipped"})
        folder = checks.load(os.path.join(GAMES, "example"))
        with tempfile.TemporaryDirectory() as d:        # what the first lines of games/README.md do
            rom = os.path.join(d, "game.nes")
            with open(rom, "wb") as f:
                f.write(self.find(folder).data)
            self.assertEqual(folder.game.image(rom).sha256, folder.game.sha256)

    @unittest.skipUnless(os.path.isfile(RATNES), "needs ratnes")
    def test_only_one_optional_split_may_be_missing(self):
        folder = checks.load(os.path.join(GAMES, "example"))
        with checks.files(self.find(folder)) as (_, rom):
            args = ("run", rom, "--frames", "3", "--split", "credits=press-any:T")
            self.assertIsNone(checks.ratnes(*args, optional_split="credits"))
            with self.assertRaises(checks.Rejected):
                checks.ratnes(*args)
            with self.assertRaises(checks.Rejected):
                checks.ratnes(*args, optional_split="another")
            with self.assertRaises(checks.Rejected):
                checks.ratnes(*args, "--split", "start=press-any:A", optional_split="credits")
            out = checks.ratnes("run", rom, "--frames", "3", "--split", "credits=ram:eq:0000:00",
                                optional_split="credits")
            self.assertIn("split credits ", out)


def _add(name):
    def test(self):
        self.assertIn("passed", self.results(name).values())
    setattr(Games, "test_" + name, test)


for _name in FOLDERS:
    if _name != "example":
        _add(_name)

if __name__ == "__main__":
    unittest.main()
