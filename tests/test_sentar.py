"""Recover held-out pad sequences from images, with no commercial ROMs or input movies."""
from __future__ import annotations

import base64
from hashlib import sha256
import io
from itertools import product
import json
from pathlib import Path
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from harness import RATNES
from test_pipe import solid_color_rom
from tools.sentar.capture import Capture, RGB_SIZE, centered_crop, decode
from tools.sentar.cli import arguments, pads
from tools.sentar.demo import H, sprite_rom
from tools.sentar.refine import Sweep
from tools.sentar.replay import unpack_rom
from tools.sentar.review import Gallery
from tools.sentar.search import Node, Search, Solution, Trace
from tools.sentar.vision import View, Observation, Renderer, packed, _HIGH
from tools.sentar.worker import receive_inputs, stage_inputs
from tools.video.movie_util import format_pad_str
from tools.video.pipe_client import PipeSession, pixels_to_rgb24

SENTAR = ROOT / "tools" / "sentar"


def frames(rom, keys, start=7):
    with PipeSession([RATNES], str(rom)) as pipe:
        pipe.step_n(start)
        return [pixels_to_rgb24(pipe.step(key)[0], pipe.lut) for key in keys]


class SentarReplay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.rom = self.folder / "game.nes"
        self.rom.write_bytes(sprite_rom())

    def run_clip(self, pictures, *args, code=0, start=7):
        video = self.folder / "screen.rgb"
        video.write_bytes(b"".join(pictures))
        movie = self.folder / "out.rnm"
        cmd = [sys.executable, "-B", str(SENTAR), str(self.rom), str(video), "--raw",
               "--ratnes", RATNES, "--start", str(start), "-o", str(movie), *map(str, args)]
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        self.assertEqual(done.returncode, code, done.stderr + done.stdout)
        self.assertEqual(movie.exists(), code == 0)
        if code == 2:
            self.assertFalse(movie.with_suffix(".json").exists())
            return done.stderr
        return json.loads(movie.with_suffix(".json").read_text())

    def test_all_bits_and_fresh_movie(self):
        keys = [0xA5, 0x5A, 0xFF, 0]
        pictures = frames(self.rom, keys)
        self.assertEqual(len(set(pictures)), 4)
        report = self.run_clip(pictures, "--pads", "all", "--exhaustive", 0)
        self.assertEqual(report["histories"], "1")
        self.assertEqual(report["summary"]["exact_pictures"], len(keys))
        self.assertEqual([r["possible"] for r in report["inputs"]], [[format_pad_str(k)] for k in keys])
        with PipeSession([RATNES], str(self.rom), movie=str(self.folder / "out.rnm")) as pipe:
            self.assertEqual(pipe.skip_movie(7), 7)
            for picture in pictures:
                self.assertEqual(pixels_to_rgb24(pipe.step_movie()[0], pipe.lut), picture)
            self.assertIsNone(pipe.step_movie())

    def test_zip_uses_the_cartridge_for_movie_binding(self):
        pictures = frames(self.rom, [0, 1])
        image = self.rom.read_bytes()
        archive = self.folder / "cartridge.ZIP"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as dest:
            dest.writestr("info.txt", "example")
            dest.writestr("__MACOSX/._game.nes", b"metadata")
            dest.writestr("nested/actual.nes", image)
        self.rom = archive
        report = self.run_clip(pictures, "--pads", ".,A", "--exhaustive", 0)
        self.assertEqual(report["rom_sha256"], sha256(image).hexdigest())
        self.assertEqual(report["rom_archive_sha256"], sha256(archive.read_bytes()).hexdigest())
        self.assertIn("rom-sha256 " + report["rom_sha256"], (self.folder / "out.rnm").read_text())
        self.assertFalse((self.folder / "nested").exists())

    def test_two_player_pairs_survive_joint_search_and_replay(self):
        pairs = [(1, 2), (2, 0), (0, 3), (1, 8)]
        # The one-player test cartridge provides an independent reference for
        # the expected positions of all eight sprites in the two-player one.
        pictures = frames(self.rom, [a | b << 4 for a, b in pairs])
        self.rom.write_bytes(sprite_rom(two_players=True))
        output = self.folder / "duo.html"
        report = self.run_clip(pictures, "--pads", ".,A,B", "--pads2", ".,B,BA,T",
                               "--exhaustive", 0, "--review", output)
        self.assertEqual(report["players"], 2)
        self.assertEqual(report["histories"], "1")
        self.assertEqual(len(report["pads"]), 12)
        for row, (a, b) in zip(report["inputs"], pairs):
            token = format_pad_str(a) + "/" + format_pad_str(b)
            self.assertEqual(row["possible"], [token])
            self.assertEqual(row["common"], token)
        self.assertIn("f . .......A ......B.", (self.folder / "out.rnm").read_text())

    def test_opposition_on_second_controller_counts_once_for_joint_row(self):
        self.rom.write_bytes(solid_color_rom(0x22))
        report = self.run_clip(frames(self.rom, [0, 0]), "--pads", ".,RL", "--pads2", ".,UD",
                               "--exhaustive", 0)
        self.assertEqual(report["histories"], "16")
        self.assertEqual(report["constraints"]["histories_without_opposites"], "1")
        self.assertEqual(report["constraints"]["max_opposing_frames"], 2)
        self.assertEqual(report["inputs"][0]["common"], "??....../..??....")

    def test_joint_beam_retains_a_late_candidate_across_memory_batches(self):
        pictures = frames(self.rom, [0x31, 0x12, 0x23])
        self.rom.write_bytes(sprite_rom(two_players=True))
        report = self.run_clip(pictures, "--pads", ".,A,B,BA", "--pads2", ".,A,B,BA",
                               "--beam", 2, "--max-states", 5, "--lookahead", 0, "--audit")
        self.assertGreater(report["search"]["batch_prunes"], 0)
        self.assertLessEqual(report["search"]["peak_states"], 5)
        self.assertEqual(report["summary"]["exact_pictures"], 3)
        self.assertEqual([r["pad"] for r in report["inputs"]], [
            ".......A/......BA", "......B./.......A", "......BA/......B."])
        flips = report["inputs"][0]["flips"]
        self.assertEqual(set(flips), {"P1.A", "P1.B", "P2.A", "P2.B"})
        self.assertEqual(flips["P2.B"]["first_sampled_change"], 7)

    def test_parallel_inputs_reproduce_serial_folds_forecasts_and_movie(self):
        movie = self.folder / "out.rnm"
        pictures = frames(self.rom, [0x11, 0x22, 0x33])
        self.rom.write_bytes(sprite_rom(two_players=True))
        for args in (("--exhaustive", 0, "--fold-final"),
                     ("--beam", 3, "--max-states", 8, "--lookahead", 2)):
            records = []
            for count in (1, 4):
                report = self.run_clip(pictures, "--pads", ".,A,B,BA", "--pads2", ".,A,B,BA",
                                       "--threads", count, *args)
                records.append((movie.read_bytes(), report["inputs"], report["summary"],
                                report.get("histories"), report["search"]))
                movie.unlink()
                movie.with_suffix(".json").unlink()
            self.assertEqual(records[0], records[1])

    def test_parallel_inputs_keep_ambiguous_cold_histories(self):
        self.rom.write_bytes(solid_color_rom(0x22))
        cold = frames(self.rom, [0], start=0)
        report = self.run_clip(cold, "--pads", "all", "--threads", 3, "--exhaustive", 0,
                               "--fold-final", start=0)
        self.assertEqual(report["histories"], "256")
        self.assertEqual(len(report["inputs"][0]["possible"]), 256)

    def test_review_contains_aligned_capture_and_replay(self):
        output = self.folder / "review.html"
        pictures = frames(self.rom, [1, 2])
        report = self.run_clip(pictures, "--review", output, "--pads", ".,A,B", "--exhaustive", 0)
        html = output.read_text()
        payload = html.split('<script id="model" type="application/json">')[1].split("</script>")[0]
        model = json.loads(payload)
        self.assertEqual(model["movie_sha256"], report["movie_sha256"])
        self.assertEqual(model["inputs"], report["inputs"])
        self.assertEqual(model["observations"], [[0], [1]])
        self.assertEqual(len(model["samples"]), 2)
        for i, sample in enumerate(model["samples"]):
            self.assertEqual(sample["row"], report["inputs"][i])
            self.assertEqual(sample["picture"], report["pictures"][i])
            a, b, diff = sample["images"]
            self.assertEqual(a, b)
            self.assertNotEqual(a, diff)
            self.assertTrue(base64.b64decode(a.split(",")[1]).startswith(b"\x89PNG\r\n"))

    def test_lookahead_and_invisible_tail(self):
        self.rom.write_bytes(sprite_rom(delayed=True))
        keys = [1, 2, 0, 1, 0, 1]
        report = self.run_clip(frames(self.rom, keys), "--pads", ".,A,B", "--beam", 1, "--lookahead", 1)
        self.assertEqual([p["pad"] for p in report["inputs"][:-1]], [format_pad_str(k) for k in keys[:-1]])
        self.assertGreater(report["search"]["pruned"], 0)
        self.assertEqual(report["summary"]["exact_pictures"], len(keys))

    def test_exact_ambiguity_survives_state_merges(self):
        self.rom.write_bytes(solid_color_rom(0x22))
        report = self.run_clip(frames(self.rom, [0, 1, 0, 2]), "--pads", ".,A,B", "--exhaustive", 0)
        self.assertEqual(report["histories"], "81")
        self.assertEqual(report["summary"]["ambiguous_inputs"], 4)
        self.assertEqual(report["search"]["peak_states"], 1)

    def test_opposing_directions_do_not_disappear_when_all_states_merge(self):
        self.rom.write_bytes(solid_color_rom(0x22))
        report = self.run_clip(frames(self.rom, [0] * 4), "--pads", "RL,UD,RLUD,A,.", "--exhaustive", 0)
        self.assertEqual(report["search"]["peak_states"], 1)
        self.assertEqual(report["histories"], "625")
        self.assertEqual(report["constraints"]["histories_without_opposites"], "16")
        self.assertEqual(report["constraints"]["max_opposing_frames"], 4)
        self.assertEqual(report["constraints"]["min_opposing_frames"], 0)
        self.assertEqual(report["constraints"]["forced_opposing_rows"], [])
        self.assertEqual(report["inputs"][0]["common"], "????...?")

    def test_minimum_per_picture_tolerance_across_input_restrictions(self):
        # Swapping one bit moves a solid eight by eight sprite. Both its old
        # and new locations differ, so it costs 128 pixels to hide the change.
        pictures = frames(self.rom, [0xC0, 0xC0])
        report = self.run_clip(pictures, "--pads", ".,R,RL", "--exhaustive", 0, "--outliers", 128)
        self.assertEqual(report["histories"], "4")
        self.assertEqual(report["summary"]["exact_pictures"], 2)
        self.assertEqual(report["constraints"], dict(
            minimum_outliers=0, minimum_outliers_without_opposites=128,
            histories_without_opposites="1", min_opposing_frames=0, max_opposing_frames=2,
            forced_opposing_rows=[]))
        self.assertEqual(report["inputs"][0]["common"], "R?......")

    def test_all_histories_must_use_both_directions(self):
        review = self.folder / "required.html"
        report = self.run_clip(frames(self.rom, [0xC0, 0]), "--pads", ".,R,RL",
                               "--exhaustive", 0, "--outliers", 127, "--review", review)
        self.assertEqual(report["histories"], "1")
        self.assertEqual(report["constraints"]["forced_opposing_rows"], [7])
        self.assertIsNone(report["constraints"]["minimum_outliers_without_opposites"])
        self.assertEqual(report["constraints"]["histories_without_opposites"], "0")
        self.assertEqual(report["constraints"]["min_opposing_frames"], 1)
        payload = review.read_text().split('<script id="model" type="application/json">')[1].split("</script>")[0]
        self.assertEqual(json.loads(payload)["constraints"], report["constraints"])

    def test_repeated_observations_need_the_maximum_pixel_budget(self):
        picture = frames(self.rom, [0])[0]
        changed = [b"\x90" * i + picture[i:] for i in (3, 6)]
        report = self.run_clip(changed, "--fps", 240, "--pads", ".", "--exhaustive", 0, "--outliers", 5)
        self.assertEqual(report["summary"]["repeated_pictures"], 1)
        self.assertEqual(report["constraints"]["minimum_outliers"], 2)
        self.assertEqual(report["constraints"]["minimum_outliers_without_opposites"], 2)

    def test_no_match_does_not_emit_a_movie(self):
        report = self.run_clip(frames(self.rom, [0, 1]), "--pads", ".", "--exhaustive", 0, code=1)
        self.assertEqual(report["status"], "no_match")
        self.assertEqual(report["search"]["stopped_at_step"], 1)
        self.assertEqual(report["search"]["movie_frame"], 8)
        self.assertEqual(report["search"]["video_frames"], [1])

    def test_backtracking_revisits_an_earlier_hidden_choice(self):
        self.rom.write_bytes(sprite_rom(delayed=True))
        keys = [1, 0, 2, 2]
        report = self.run_clip(frames(self.rom, keys), "--pads", ".,A,B", "--backtrack", 0)
        self.assertGreater(report["search"]["backtracks"], 0)
        self.assertEqual(report["history_scope"], "first_match")
        self.assertEqual(report["summary"]["exact_pictures"], 4)
        self.assertEqual([row["pad"] for row in report["inputs"][:-1]],
                         [format_pad_str(k) for k in keys[:-1]])

    def test_backtracking_limit_is_not_a_negative_result(self):
        report = self.run_clip(frames(self.rom, [2]), "--pads", ".,A,B", "--backtrack", 0,
                               "--max-trials", 1, code=3)
        self.assertEqual(report["status"], "trial_limit")
        self.assertEqual(report["search"]["trials"], 1)

    def test_backtracking_reports_incomplete_stack(self):
        report = self.run_clip(frames(self.rom, [0, 0]), "--pads", ".", "--backtrack", 0,
                               "--max-states", 1, code=3)
        self.assertEqual(report["status"], "state_limit")
        self.assertEqual(report["search"]["deepest"], 1)

    def test_backtracking_accepts_a_shift_with_a_masked_overlay(self):
        picture = frames(self.rom, [1])[0]
        moved = bytearray(bytes(3) + picture[:-3])
        moved[:3 * 256 * 8] = bytes([70]) * (3 * 256 * 8)
        review = self.folder / "single.html"
        report = self.run_clip([moved], "--pads", ".,A", "--backtrack", 0,
                               "--shift", 1, "--ignore", "0,0,256,8", "--review", review)
        self.assertEqual(report["pictures"][0]["shift"], [1, 0])
        self.assertEqual(report["summary"]["worst_tile_mae"], 0)
        self.assertEqual(report["inputs"][0]["pad"], ".......A")
        self.assertIn('"tile_limit": 0', review.read_text())

    def test_backtracking_uses_only_visible_pixels_in_partial_tiles(self):
        picture = frames(self.rom, [0])[0]
        picture = bytes(k ^ 128 for k in picture[:3]) + picture[3:]
        # Four columns are masked. The error is 128/32 = 4 in this tile.
        report = self.run_clip([picture], "--pads", ".", "--backtrack", 3,
                               "--ignore", "4,0,4,8", code=1)
        self.assertEqual(report["status"], "no_match")

    def test_backtracking_failed_states_and_local_tolerance(self):
        self.rom.write_bytes(solid_color_rom(0x22))
        pictures = frames(self.rom, [0, 0, 0])
        # One pixel changes by 128/channel, exactly two levels averaged over
        # its tile but far below one level averaged over the whole picture.
        pictures[-1] = bytes(k ^ 128 for k in pictures[-1][:3]) + pictures[-1][3:]
        report = self.run_clip(pictures, "--pads", ".,A,B", "--backtrack", 1, code=1)
        self.assertEqual(report["status"], "no_match")
        self.assertEqual(report["search"]["stopped_at_step"], 2)
        self.assertGreater(report["search"]["cached_failures"], 0)

    def test_backtracking_accepts_equality_at_local_tolerance(self):
        photo = frames(self.rom, [2])[0]
        photo = bytes(k ^ 128 for k in photo[:3]) + photo[3:]
        report = self.run_clip([photo], "--pads", ".,A,B", "--backtrack", 2, "--audit")
        self.assertEqual(report["summary"]["worst_tile_mae"], 2)
        self.assertEqual(report["inputs"][0]["pad"], "......B.")
        self.assertEqual(report["history_scope"], "single_edits")

    def test_repair_looks_beyond_a_pruned_choice_and_checks_alternatives(self):
        self.rom.write_bytes(sprite_rom(delayed=True))
        keys = [1, 0, 0, 2, 0, 0]
        report = self.run_clip(frames(self.rom, keys), "--pads", ".,A,B", "--beam", 1,
                               "--lookahead", 0, "--refine", 3)
        repair = report["refinement"]
        self.assertGreater(repair["loss_before"], 0)
        self.assertEqual(repair["loss_after"], 0)
        self.assertEqual([(row["frame"], row["first_changed_frame"]) for row in repair["edits"]],
                         [(7, 8), (10, 11)])
        self.assertEqual([r["pad"] for r in report["inputs"]], [format_pad_str(k) for k in keys])
        self.assertEqual(report["histories"], "3")
        self.assertEqual(report["history_scope"], "single_edits")
        self.assertEqual(report["summary"]["ambiguous_inputs"], 1)
        self.assertEqual(report["inputs"][0]["flips"]["A"], dict(first_change=8, first_sampled_change=8))
        self.assertEqual(report["inputs"][-1]["flips"]["A"],
                         dict(first_change=None, first_sampled_change=None))

    def test_audit_from_cold_start_after_a_bright_picture(self):
        self.rom.write_bytes(solid_color_rom(0x22))
        pictures = frames(self.rom, [0] * 6, start=0)
        self.assertNotEqual(pictures[0][:3], pictures[-1][:3])
        report = self.run_clip(pictures, "--pads", ".,A", "--audit", start=0)
        self.assertEqual(report["summary"]["exact_pictures"], 6)
        self.assertEqual(report["histories"], "7")

    def test_audit_counts_individual_substitutions(self):
        self.rom.write_bytes(solid_color_rom(0x22))
        report = self.run_clip(frames(self.rom, [0] * 4), "--pads", ".,A,B", "--audit")
        self.assertEqual(report["histories"], "9")
        self.assertEqual(report["summary"]["ambiguous_inputs"], 4)
        self.assertEqual(report["refinement"]["edits"], [])

    def test_state_limit_is_inconclusive(self):
        self.rom.write_bytes(sprite_rom(delayed=True))
        report = self.run_clip(frames(self.rom, [0]), "--pads", ".,A", "--exhaustive", 0,
                               "--max-states", 1, code=3)
        self.assertEqual(report["status"], "state_limit")

    def test_delayed_input_only_last_is_ambiguous(self):
        self.rom.write_bytes(sprite_rom(delayed=True))
        keys = [0, 1, 2, 0]
        report = self.run_clip(frames(self.rom, keys), "--pads", ".,A,B", "--exhaustive", 0)
        self.assertEqual(report["histories"], "3")
        for row, key in zip(report["inputs"][:-1], keys):
            self.assertEqual(row["possible"], [format_pad_str(key)])
        self.assertEqual(report["inputs"][-1]["possible"], [format_pad_str(i) for i in range(3)])

    def test_noise_occlusion_and_jitter(self):
        keys = [0, 1, 1, 2, 2, 2, 0, 1]
        clean = frames(self.rom, keys)
        order = [0, 1, 1, 2, 3, 5, 6, 7]
        noisy = []
        rng = random.Random(51)
        for index in order:
            pic = bytearray(clean[index])
            for _ in range(3000):
                pic[rng.randrange(RGB_SIZE)] = rng.randrange(256)
            pic[:3 * 256 * 16] = b"\x80" * (3 * 256 * 16)
            noisy.append(pic)
        report = self.run_clip(noisy, "--pads", ".,A,B", "--jitter", 1, "--ignore", "0,0,256,16")
        self.assertEqual([r["movie_frame"] - 7 for r in report["pictures"]], order)
        self.assertEqual([r["pad"] for r in report["inputs"]], [format_pad_str(k) for k in keys])
        self.assertEqual(report["summary"]["missing_pictures"], 1)
        self.assertEqual(report["summary"]["repeated_pictures"], 1)
        self.assertLess(report["summary"]["mean_mae"], 3)

    def test_bounded_color_error_and_translation(self):
        keys = [1, 0, 3]
        shifted = []
        for picture in frames(self.rom, keys):
            moved = bytes(3) + picture[:-3]
            shifted.append(moved.translate(bytes(min(255, i + 4) for i in range(256))))
        report = self.run_clip(shifted, "--pads", ".,A,AB", "--shift", 1, "--exhaustive", 4)
        self.assertEqual(report["histories"], "1")
        self.assertEqual([r["shift"] for r in report["pictures"]], [[1, 0]] * len(keys))
        self.assertEqual([r["max_error"] for r in report["pictures"]], [4] * len(keys))

    def test_three_changed_channels_count_as_one_outlier(self):
        pictures = [b"\x90\x90\x90" + p[3:] for p in frames(self.rom, [0, 1, 0])]
        report = self.run_clip(pictures, "--pads", ".,A", "--exhaustive", 0, "--outliers", 1)
        self.assertEqual(report["histories"], "1")
        self.assertEqual([p["outliers"] for p in report["pictures"]], [1, 1, 1])

    def opening(self, keys):
        prefix = self.folder / "opening.rnm"
        header = ("rnm 1\nregion ntsc\npower-on.ram fill:00\npower-on.alignment 0\n"
                  "port0 gamepad\nport1 gamepad\nport2 none\n")
        rows = "".join(f"f . {format_pad_str(a)} {format_pad_str(b)}\n" for a, b in keys)
        prefix.write_text(header + "f . ........ ........\n" * 7 + rows)
        return prefix

    def test_prefix_is_cut_before_the_unknown_rows(self):
        prefix = self.opening([(2, 0)] * 5)
        report = self.run_clip(frames(self.rom, [1, 0]), "--prefix", prefix, "--exhaustive", 0,
                               "--pads", ".,A,B")
        self.assertEqual(report["start_frame"], 7)
        self.assertEqual([r["pad"] for r in report["inputs"]], [".......A", "........"])
        self.assertNotIn("......B.", (self.folder / "out.rnm").read_text())

    def test_candidate_scores_the_supplied_rows_even_when_they_disagree(self):
        candidate = self.opening([(255, 1), (0, 0), (2, 0)])
        actual = frames(self.rom, [255, 1])
        report = self.run_clip(actual, "--candidate", candidate)
        self.assertEqual(report["candidate_sha256"], sha256(candidate.read_bytes()).hexdigest())
        self.assertEqual(report["mode"], "candidate")
        self.assertEqual(report["history_scope"], "candidate")
        self.assertEqual(report["search"], dict(trials=0, candidate_steps=2))
        self.assertEqual(report["summary"]["exact_pictures"], 1)
        self.assertEqual(report["players"], 2)
        self.assertEqual([row["pad"] for row in report["inputs"]],
                         ["RLDUTSBA/.......A", "......../........"])
        self.assertNotIn("......B.", (self.folder / "out.rnm").read_text())

    def test_candidate_refinement_can_fix_a_single_row(self):
        movie = self.opening([(0, 0), (0, 0), (2, 0)])
        report = self.run_clip(frames(self.rom, [0, 1, 2]), "--candidate", movie,
                               "--pads", ".,A,B", "--refine", 1)
        self.assertEqual(report["search"]["trials"], 0)
        self.assertEqual(report["history_scope"], "single_edits")
        self.assertEqual(report["refinement"]["edits"][0]["frame"], 8)
        self.assertEqual(report["summary"]["exact_pictures"], 3)
        self.assertNotIn(".......A", movie.read_text())

    def test_candidate_consumes_the_missing_steps_too(self):
        movie = self.opening([(0, 0), (1, 0), (0, 0)])
        report = self.run_clip(frames(self.rom, [0, 1, 0])[::2], "--candidate", movie,
                               "--fps", "30", "--pads", ".,A", "--audit")
        self.assertEqual(report["search"]["candidate_steps"], 3)
        self.assertEqual(report["history_scope"], "sampled_edits")
        self.assertEqual(report["inputs"][1]["pad"], ".......A")
        self.assertEqual(report["inputs"][1]["raw_possible"], [".......A"])
        self.assertEqual(report["inputs"][1]["possible"], ["........", ".......A"])

    def test_candidate_rejects_missing_rows_or_choices(self):
        movie = self.opening([(0, 1)])
        pictures = frames(self.rom, [0, 0])
        error = self.run_clip(pictures, "--candidate", movie, code=2)
        self.assertIn("candidate ends before", error)
        error = self.run_clip(pictures[:1], "--candidate", movie, "--audit", code=2)
        self.assertIn("include all candidate inputs", error)

    def test_search_for_idle_opening(self):
        report = self.run_clip(frames(self.rom, [0] * 10), "--pads", ".", "--find-start", 10, start=0)
        self.assertEqual(report["start_frame"], 7)
        self.assertEqual(report["start_offset"]["ties"], 1)
        self.assertEqual(report["summary"]["exact_pictures"], 10)

    def test_low_rate_missing_input_is_unknown(self):
        pictures = frames(self.rom, [1, 0, 1])[::2]
        report = self.run_clip(pictures, "--fps", 30, "--pads", ".,A", "--exhaustive", 0)
        self.assertEqual(report["histories"], "2")
        self.assertEqual([r["movie_frame"] for r in report["pictures"]], [7, 9])
        self.assertEqual(report["inputs"][1]["possible"], ["........", ".......A"])

    def test_low_rate_audit_distinguishes_unrecorded_effects(self):
        pictures = frames(self.rom, [1, 0, 1])[::2]
        output = self.folder / "audit.html"
        report = self.run_clip(pictures, "--fps", 30, "--pads", ".,A", "--audit", "--review", output)
        self.assertEqual(report["history_scope"], "sampled_edits")
        self.assertEqual(report["histories"], "2")
        self.assertEqual(report["refinement"]["raw_histories"], 1)
        missing = report["inputs"][1]
        self.assertEqual(missing["possible"], ["........", ".......A"])
        self.assertEqual(missing["raw_possible"], [missing["pad"]])
        self.assertEqual(missing["common"], ".......?")
        self.assertEqual(missing["flips"]["A"], dict(first_change=8, first_sampled_change=None))
        payload = output.read_text().split('<script id="model" type="application/json">')[1].split("</script>")[0]
        self.assertEqual(json.loads(payload)["observations"], [[0], [], [1]])


class SentarVideo(unittest.TestCase):
    def options(self, *args):
        return arguments().parse_args(["game.nes", "screen.mkv", "-o", "out.rnm", *args])

    def test_reject_inconsistent_requests_without_writing_files(self):
        with tempfile.TemporaryDirectory() as folder:
            movie = Path(folder, "out.rnm")
            for extra in (["--corners", "0,0,30,0,30,30,0,30"], ["--pads", "X"],
                          ["--exhaustive", "0", "--jitter", "1"], ["--outliers", "1"],
                          ["--backtrack", "256"], ["--backtrack", "0", "--refine", "1"],
                          ["--backtrack", "1", "--exhaustive", "1"],
                          ["--backtrack", "0", "--max-trials", "0"],
                          ["--candidate", "x", "--prefix", "y"], ["--builder", "--send-candidate"],
                          ["--candidate", "x", "--backtrack", "0"], ["--candidate", "x", "--jitter", "1"],
                          ["--send-rom"], ["--builder", "--send-prefix"],
                          ["--report", str(movie)], ["--review", str(movie)]):
                cmd = [sys.executable, "-B", str(SENTAR), "x", "y", "-o", str(movie), *extra]
                done = subprocess.run(cmd, capture_output=True, text=True)
                self.assertEqual(done.returncode, 2)
                self.assertIn("sentar: error:", done.stderr)
                self.assertEqual(list(Path(folder).iterdir()), [])
            movie.write_text("prior work")
            done = subprocess.run(cmd[:7], capture_output=True, text=True)
            self.assertEqual(done.returncode, 2)
            self.assertIn("choose a new file", done.stderr)
            self.assertEqual(movie.read_text(), "prior work")

    def test_builder_transfers_only_selected_inputs_and_checks_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "opening.fm2"
            source.write_bytes(b"example")
            options = self.options("--builder", "--prefix", str(source))
            payload = io.BytesIO()
            self.assertEqual(stage_inputs(options, payload), {})
            self.assertEqual(payload.getvalue(), b"")
            options.send_prefix = True
            options.attachments = stage_inputs(options, payload)
            self.assertEqual(set(options.attachments), {"prefix"})
            self.assertEqual(payload.getvalue(), source.read_bytes())
            for bad in (b"wrong!!", b"exa"):
                with tempfile.TemporaryDirectory(dir=folder) as dst, self.assertRaises(ValueError):
                    receive_inputs(options, io.BytesIO(bad), dst)
            payload.write(b"next")
            payload.seek(0)
            receive_inputs(options, payload, folder)
            self.assertEqual(payload.read(), b"next")
            self.assertEqual(Path(options.prefix).read_bytes(), b"example")
            self.assertEqual(Path(options.prefix).suffix, ".fm2")
            self.assertEqual(options.rom, "game.nes")

    def test_zip_rejects_multiple_or_missing_roms(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "example.zip")
            target = Path(folder, "target.nes")
            for entries in ([], ["x.nes", "y.nes"]):
                with zipfile.ZipFile(source, "w") as dest:
                    for name in entries:
                        dest.writestr(name, b"test")
                with self.assertRaisesRegex(ValueError, "exactly one"):
                    unpack_rom(source, target)
                self.assertFalse(target.exists())

    def test_channel_loss_and_emphasis(self):
        lut = [bytes([i >> 8, i & 255, i % 79]) for i in range(512)]
        renderer = Renderer(lut)
        for pixel in (b"\xff\0", b"\x03\x01"):
            frame = pixel * (256 * 240)
            self.assertEqual(renderer.rgb(frame), pixels_to_rgb24(frame, lut))
        actual = bytes(range(256)) * 720
        reference = actual[::-1]
        observation = Observation(View(self.options()), reference)
        score, _ = observation.compare(actual, packed(actual, _HIGH), None)
        self.assertEqual(score, sum(min(56, abs(a // 2 - b // 2)) for a, b in zip(actual, reference)))

    def test_exhaustive_against_brute_force_with_merges_and_different_budgets(self):
        # This machine forgets the entire input except for one hidden flag.
        # Its picture reports both the previous flag and the new byte.
        class TwoStates:
            state = 0

            def save(self):
                return self.state

            def branch(self, previous, pad):
                self.state = pad & 1
                return bytes([previous, pad])

        class Images:
            groups = [[i] for i in range(5)]

            def compare(self, i, picture):
                previous, pad = picture
                if i == 4 and not previous:
                    return None
                return abs((pad >> 6) - (i % 4))

        options = self.options("--pads", ".,A,R,RL,RLA", "--exhaustive", "0", "--outliers", "3")
        search = Search(TwoStates(), Images(), options)
        solution = Solution.extract(search.run(), True)
        # Enumerate strings without any deduplication or use of the graph.
        paths = [p for p in product(options.pads, repeat=5) if p[3] & 1]
        self.assertEqual(solution.histories, len(paths))
        self.assertEqual(solution.possible, [set(p[i] for p in paths) for i in range(5)])
        counts = [sum(k >= 192 for k in p) for p in paths]
        self.assertEqual(solution.directions.minimum, min(counts))
        self.assertEqual(solution.directions.maximum, max(counts))
        self.assertEqual(solution.directions.without, counts.count(0))

        def budget(path):
            return max(abs(k // 64 - i % 4) for i, k in enumerate(path))

        best = min(map(budget, paths))
        self.assertEqual(solution.loss, best)
        self.assertEqual(budget(solution.pads), best)
        self.assertEqual(solution.directions.budget_without,
                         min(budget(p) for p, c in zip(paths, counts) if c == 0))

    def test_cached_trials_preserve_first_difference_and_score(self):
        class Machine:
            def save(self):
                return bytes((self.index, self.flag))

            def restore(self, state):
                self.index, self.flag = state

            def play(self, pad):
                self.index += 1
                self.flag |= bool(pad)
                return bytes((self.flag if self.index > 3 else 0,))

        class Matcher:
            groups = [[i] for i in range(6)]

            def compare(self, step, video):
                return 1 - video[0]

        class Movie:
            pads = [0] * 6
            alignment = list(range(6))

        sweep = Sweep(Machine(), bytes(2), Matcher(), Movie(), self.options())
        self.assertEqual(sweep.baseline()[2], 6)
        self.assertEqual(sweep.trial(0, 1, 6), (3, 3, 3))
        self.assertEqual(sweep.trial(1, 2, 6), (3, 3, 3))
        self.assertEqual(sweep.trial(4, 2, 6), (4, 4, 4))
        self.assertEqual(sweep.reused, 2)
        self.assertEqual(sweep.steps, 8)
        self.assertEqual(sweep.baseline()[2], 6)
        self.assertEqual(len(sweep.cache), 0)
        self.assertIsNone(sweep.trial(0, 1, 0))
        self.assertFalse(sweep.cache)

    def test_early_forecast_stop_agrees_with_full_stable_sort(self):
        rng = random.Random(152)

        class Forecast:
            groups = [[]] * 5

            def restore(self, state):
                self.state = state

            def play(self, pad):
                return self.state

            def compare(self, i, video):
                return video[i]

        source = Forecast()
        params = self.options("--beam", "5", "--lookahead", "4")
        search = Search(source, source, params)
        for repeat in range(10):
            nodes = [Node(bytes(rng.randrange(3) for _ in range(5)), Trace(0),
                          loss=rng.randrange(5), pad=i % 3) for i in range(30)]
            for node in nodes:
                node.forecast = sum(node.state[i] / 2 ** i for i in range(1, 5))
            expected = sorted(nodes, key=Node.rank)[:params.beam]
            for node in nodes:
                node.forecast = 0
            self.assertEqual(search.prune(nodes, 0), expected)
            self.assertTrue(all(node.forecast == 0 for node in nodes))
        self.assertLess(search.stats["forecast_steps"], 10 * 30 * 4)

    def test_gallery_covers_every_interval_and_retains_the_global_peak(self):
        gallery = Gallery(201)
        for i in range(201):
            gallery.consider(i, b"test", {"worst_tile_mae": 255 if i == 32 else i, "shift": [0, 0]})
        self.assertEqual(len(gallery.samples), 16)
        self.assertEqual(max(gallery.samples)[1], 32)
        self.assertEqual(gallery.samples[-1][1], 200)

    def test_gallery_keeps_distinct_luma_rgb_and_late_scanline_peaks(self):
        gallery = Gallery(240)
        for i in range(240):
            gallery.consider(i, b"test", dict(worst_tile_mae=50 if i == 120 else 1,
                                              worst_luma_mae=45 if i == 121 else 1,
                                              over_limit_lines=[9, 10] if i == 122 else [9],
                                              shift=[0, 0]))
        self.assertEqual(max(gallery.samples)[1], 120)
        self.assertEqual(max(gallery.luma)[1], 121)
        self.assertEqual(gallery.lines[1], 122)
        self.assertEqual(len(gallery.marked), 12)

    def test_centered_crop_keeps_dark_in_game_borders(self):
        self.assertEqual(centered_crop((126, 32, 620, 448), 854, 480, 0), (106, 0, 640, 480))
        self.assertEqual(centered_crop((8, 16, 248, 224), 256, 240, 0), (0, 0, 256, 240))
        self.assertEqual(centered_crop((16, 20, 496, 428), 512, 448, 8), (0, 0, 512, 448))
        # Preserve deliberate nonstandard, off-center and already native crops.
        for box in ((128, 36, 544, 392), (12, 10, 460, 358), (110, 0, 640, 480)):
            self.assertEqual(centered_crop(box, 854, 480, 0), box)

    def test_rate_and_truncation(self):
        capture = Capture(io.BytesIO())
        for seconds in (0.0, 0.005, 0.04, 0.05):
            capture.append(seconds, bytes(RGB_SIZE))
        self.assertEqual(capture.timeline("ntsc"), [[0, 1], [], [2], [3]])
        with self.assertRaisesRegex(ValueError, "truncated"):
            capture.append(1.0, b"x")
        with self.assertRaisesRegex(ValueError, "truncated"):
            Capture(io.BytesIO()).receive(io.BytesIO(capture.file.getvalue()[:-1]))
        self.assertEqual(pads(".,A,RA,T,S,AB"), [0, 1, 129, 8, 4, 3])
        self.assertEqual(len(set(pads("common"))), 46)
        self.assertEqual(self.options().pads, pads("common"))
        self.assertEqual(len(pads("no-opposites")), 144)
        self.assertTrue({0, 3, 0xAF}.issubset(pads("no-opposites")))
        self.assertTrue({0xC0, 0x30, 0xFF}.isdisjoint(pads("no-opposites")))

    def test_builder_receives_the_same_pictures_and_timestamps(self):
        capture = Capture(io.BytesIO())
        capture.append(0.125, b"\xd2" * RGB_SIZE)
        expected = sha256(struct.pack("<d", 0.125) + b"\xd2" * RGB_SIZE).hexdigest()
        self.assertEqual(capture.signature.hexdigest(), expected)
        remote = Capture(io.BytesIO())
        data = capture.file.getvalue()
        remote.receive(io.BytesIO(data))
        self.assertEqual(remote.signature.hexdigest(), expected)
        self.assertEqual(remote.picture(0), capture.picture(0))
        bad = bytearray(data)
        bad[-1] ^= 1
        with self.assertRaisesRegex(ValueError, "compressed RGB"):
            Capture(io.BytesIO()).receive(io.BytesIO(bad))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_lossless_recording_crop_timestamps_and_skip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "recording with spaces.mkv")
            data = [bytes([i * 60, 50, 40]) * (256 * 240) for i in range(4)]
            cmd = ["ffmpeg", "-nostdin", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                   "-s", "256x240", "-framerate", "30", "-i", "pipe:0", "-vf",
                   "scale=512:480:flags=neighbor,pad=600:500:44:10", "-c:v", "ffv1",
                   "-pix_fmt", "bgr0", str(path)]
            subprocess.run(cmd, input=b"".join(data), check=True)
            options = self.options("--crop", "44,10,512,480", "--skip", "1", "--frames", "2")
            options.video = path
            capture = Capture(io.BytesIO())
            decode(capture, options)
            self.assertEqual(capture.timeline("ntsc"), [[0], [], [1]])
            self.assertEqual([capture.picture(i) for i in range(2)], data[1:3])
            left = Capture(io.BytesIO(), preceding=True)
            decode(left, options)
            self.assertEqual(left.previous, data[0])
            self.assertEqual(left.signature.digest(), capture.signature.digest())
            self.assertEqual(left.origin, capture.origin)
            self.assertEqual(left.timeline("ntsc"), capture.timeline("ntsc"))
            options.crop = "auto"
            capture = Capture(io.BytesIO())
            decode(capture, options)
            self.assertEqual(options.crop, (44, 10, 512, 480))
            self.assertEqual([capture.picture(i) for i in range(2)], data[1:3])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_perspective_and_overscan_restore_screen_coordinates(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "screen.mkv")
            white = b"\xff" * 3
            black = bytes(3)
            # Three squares with asymmetric positions make corner ordering visible.
            dots = [(32, 39), (203, 57), (178, 198)]
            frame = bytearray(256 * 224 * 3)
            for x, y in dots:
                for j in range(y - 5, y + 5):
                    start = ((j - 8) * 256 + x - 5) * 3
                    frame[start:start + 30] = white * 10
            corners = "58,24,724,40,42,510,731,497"
            warp = "perspective=" + corners.replace(",", ":") + ":sense=destination"
            command = ["ffmpeg", "-nostdin", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                       "-s", "256x224", "-i", "pipe:0", "-vf", "scale=768:540:flags=neighbor," + warp,
                       "-c:v", "ffv1", "-pix_fmt", "bgr0", str(path)]
            subprocess.run(command, input=frame, check=True)
            options = self.options("--corners", corners, "--overscan", "8")
            options.video = path
            capture = Capture(io.BytesIO())
            decode(capture, options)
            normalized = capture.picture(0)
            view = View(options)
            self.assertEqual(view.pixels, 256 * 224)
            self.assertEqual(normalized[:8 * 256 * 3], black * (256 * 8))
            for x, y in dots:
                start = (y * 256 + x) * 3
                self.assertGreater(min(normalized[start:start + 3]), 245)
                self.assertLess(max(normalized[start + 24:start + 27]), 10)
