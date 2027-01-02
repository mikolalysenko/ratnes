"""The output switch must not affect what the machine does or its next picture."""
from pathlib import Path
import subprocess
import tempfile
import unittest

import harness
import test_frames_mmc5 as mmc5
from test_far_looks import oam_midline_rom, prerender_rom
from test_frames_sound import restless_rom
from test_search import compile_driver, find_rattle_toolchain


DRIVER = r'''#![dialect(Rust)]
#![targets("x86_64-linux")]

use nes::{Input, Nes, Output, PowerOn};
use std::process::ExitCode;

fn check(base: &Nes, fast: bool) -> bool {
    let mut a = base.clone();
    let mut b = base.clone();
    let mut x = Output::new();
    let mut y = Output::new();
    if x.video.blind || y.video.blind {
        return false;
    }
    let mut quick = quick::Quick::new();
    for frame in 0..16 {
        let skip = frame < 2 || (frame >= 4 && frame < 12);
        let i = Input { pads: [frame as u8, 0], reset: false };
        a.run_frame(i, &mut x);
        y.video.blind = skip;
        if skip {
            y.video.pixels = [0xCAFE; 61440];
        }
        if fast {
            quick::run_frame(&mut b, &mut quick, i, &mut y);
        } else {
            b.run_frame(i, &mut y);
        }
        if a != b || x.video.frames != y.video.frames || y.video.blind != skip {
            return false;
        }
        if skip {
            if y.video.pixels != [0xCAFE; 61440] {
                return false;
            }
        } else if x.video.pixels != y.video.pixels {
            return false;
        }
    }
    true
}

fn main() -> ExitCode {
    let path = std::env::args().skip(1).next().unwrap();
    let rom = cart::parse(&std::fs::read(&path).unwrap()).unwrap();
    let n = Nes::power_on(rom, PowerOn::default()).unwrap();
    if !check(&n, false) { return ExitCode::from(1); }
    if !check(&n, true) { return ExitCode::from(2); }
    ExitCode::SUCCESS
}
'''


class VideoOutput(unittest.TestCase):
    def test_sparse_hashes_and_pictures_match_continuous_drawing(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            rom = folder / "program.nes"
            movie = folder / "movie.rnm"
            frame = "f . R.....BA -\n"
            for region in ("ntsc", "pal", "dendy"):
                rom.write_bytes(prerender_rom(3, region))
                header = ("rnm 1\nregion " + region + "\npower-on.ram fill:00\npower-on.alignment 0\n"
                          "port0 gamepad\nport1 none\nport2 none\n")
                for flag, extra in ((".", []), ("p", ["--frames", 19]), ("r", ["--frames", 12]),
                                    (".", ["--cycles", 185123]), (".", ["--frames", 7])):
                    with self.subTest(region=region, command=flag, extra=extra):
                        movie.write_text(header + frame * 6 + f"f {flag} ....T... -\n" + frame * 9)
                        for series in ([], ["--png-every", 5]):
                            name = "image%d.png" if series else "image.png"
                            args = ["run", rom, "--movie", movie, "--region", region,
                                    "--hash-every", 3, "--hash", "--png", folder / name, *series, *extra]
                            outputs = []
                            for mode in ([], ["--draw-all"]):
                                p = harness.ratnes(*args, *mode)
                                self.assertEqual(p.returncode, 0, p.stderr)
                                pictures = {f.name: f.read_bytes() for f in folder.glob("image*.png")}
                                self.assertTrue(pictures)
                                self.assertIn(b"sha256=", p.stdout)
                                outputs.append((p.stdout, pictures))
                                for f in pictures:
                                    (folder / f).unlink()
                            self.assertEqual(outputs[0], outputs[1])

    def test_resume_and_keep_pixels(self):
        exe, libs = find_rattle_toolchain()
        if exe is None:
            self.skipTest("Rattle test compiler unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            src, program = folder / "display.rt", folder / "display"
            src.write_text(DRIVER, encoding="utf-8")
            compile_driver(exe, libs, "display", src, program)
            for name, image in [
                ("restless", restless_rom()),
                ("MMC3", oam_midline_rom(0)),
                ("MC-ACC", prerender_rom(3, "pal")),
                ("MMC5", mmc5.image(mmc5.MODES + mmc5.BANKS + mmc5.NAMES)),
            ]:
                with self.subTest(name=name):
                    path = folder / "program.nes"
                    path.write_bytes(image)
                    p = subprocess.run([program, path], capture_output=True, timeout=90)
                    self.assertEqual(p.returncode, 0, p.stderr)

    def test_output_does_not_change_state_or_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / "program.nes"
            movie = folder / "power.rnm"
            path.write_bytes(restless_rom())
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(region=region):
                    movie.write_text("rnm 1\nregion " + region + "\npower-on.ram fill:00\npower-on.alignment 0\nport0 gamepad\nport1 none\nport2 none\n"
                                     + "f . ........ -\n" * 9 + "f p ....T... -\n" + "f . R.....BA -\n" * 14)
                    files = [folder / f for f in ("state", "key", "audio.wav")]
                    args = ["run", path, "--region", region, "--movie", movie, "--time", "--lag-frames",
                            "--save-state", files[0], "--save-key", files[1], "--wav", files[2]]
                    a = harness.ratnes(*args)
                    self.assertEqual(a.returncode, 0, a.stderr)
                    data = [f.read_bytes() for f in files]
                    for file in files:
                        file.unlink()
                    b = harness.ratnes(*args, "--hash-every", 1)
                    self.assertEqual(b.returncode, 0, b.stderr)
                    self.assertEqual(24, b.stdout.count(b"sha256="))
                    self.assertEqual(a.stdout.splitlines(), [s for s in b.stdout.splitlines() if b"sha256=" not in s])
                    for f, expected in zip(files, data):
                        self.assertEqual(expected, f.read_bytes(), f.name)
                        f.unlink()
