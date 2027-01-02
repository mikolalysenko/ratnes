"""Differential replay tests for lifted controller traces. No game images needed."""
from __future__ import annotations

from io import BytesIO
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

from test_sentar import H, RATNES, SENTAR, frames, solid_color_rom, sprite_rom
from tools.sentar import game_lift, lift
from tools.sentar.emulator import Machine
from tools.sentar.search import Directions, opposing


class SentarVideoLift(unittest.TestCase):
    def test_cached_branches_equal_file_replay_after_eviction(self):
        with tempfile.TemporaryDirectory() as folder:
            rom, movie = Path(folder, "game.nes"), Path(folder, "initial.rnm")
            rom.write_bytes(sprite_rom())
            movie.write_text("rnm 1\nregion ntsc\npower-on.ram fill:00\npower-on.alignment 0\n"
                             "port0 gamepad\nport1 gamepad\nport2 none\n")
            with Machine([RATNES], str(rom), movie, folder) as m:
                pid = m.proc.pid
                first = m.branch(m.cold, 0)
                self.assertIs(first, m.branch(m.cold, 0))
                self.assertEqual(pid, m.proc.pid)
                m._capacity = 3
                m.step_n(6)
                parent = m.save()
                video = m.branch(parent, 0x0881)
                child = m.save()
                self.assertFalse(m.source.exists() or m.target.exists())
                m.play(0x01)
                m.save()  # evicts parent
                self.assertEqual(m.branch(parent, 0x0881), video)
                self.assertTrue(m.source.exists())
                self.assertEqual(m.save(), child)
                self.assertEqual(m.branch(m.cold, 0), first)
                self.assertEqual(pid, m.proc.pid)

    def test_profiles_bind_a_single_cartridge_and_only_nominate_ram(self):
        config = game_lift.profile("smb")
        self.assertNotEqual(config["rom_sha256"], game_lift.profile("smb-combo")["rom_sha256"])
        config.pop("sha256")
        game_lift.validate(config)
        for key, value in (("script", "unexpected"), ("version", True), ("name", "<script>"),
                           ("rom_sha256", "*"), ("ram", []), ("ram", config["ram"] * 2),
                           ("ram", [{"address": "0800", "keep": "11"}]),
                           ("ram", [{"address": "0240", "keep": "ff"}])):
            with self.assertRaises(ValueError):
                game_lift.validate(dict(config, **{key: value}))

    def test_projection_preserves_every_other_bit_and_rejects_foreign_versions(self):
        data = bytearray(game_lift.MAGIC + bytes(2200))
        i = game_lift.RAM + 17
        data[i] = 3
        other = bytearray(data)
        other[i] = 7
        cells = [(17, 3)]
        self.assertEqual(game_lift.key(data, cells), game_lift.key(other, cells))
        other[i - 1] = 255
        self.assertNotEqual(game_lift.key(data, cells), game_lift.key(other, cells))
        with self.assertRaises(ValueError):
            game_lift.key(b"RKEY" + bytes(data[4:]), cells)
        with self.assertRaises(ValueError):
            game_lift.key(b"RNST\0\0" + bytes(data[6:]), cells)
        self.assertEqual(game_lift.carry((17,), data, other, data)[i], 7)
        with self.assertRaises(ValueError):
            game_lift.carry((17,), data, other, other)

    def test_projection_fits_the_saves_that_ratnes_writes(self):
        """VERSION and RAM fit a savestate that ratnes has just written. This needs no compiler."""
        with tempfile.TemporaryDirectory() as folder:
            rom, movie = Path(folder, "game.nes"), Path(folder, "start.rnm")
            rom.write_bytes(sprite_rom())
            movie.write_text("rnm 1\nregion ntsc\npower-on.ram fill:00\npower-on.alignment 0\n"
                             "port0 gamepad\nport1 gamepad\nport2 none\n")
            with Machine([RATNES], str(rom), movie, folder) as machine:
                for _ in range(8):
                    machine.play(0x85)
                state, ram = machine.save(), machine.peek(0, 2048)
        self.assertEqual(ram[0], 0x85)
        self.assertEqual(state[game_lift.RAM:game_lift.RAM + 2048], ram)
        expected = bytearray(state)
        expected[game_lift.RAM] = 0x05
        self.assertEqual(game_lift.key(state, [(0, 0x0f)]), bytes(expected))

    def test_explicit_membership_handles_adaptive_polling(self):
        # One path only needs A, the other asks for two more buttons.
        parts = lift.Partition(list(range(16)))
        self.assertEqual(parts.group(0, 1), tuple(range(0, 16, 2)))
        self.assertEqual(parts.group(1, 7), (1, 9))
        self.assertEqual(parts.group(3, lift.FULL), (3,))
        self.assertEqual(parts.group(5, 7), (5, 13))
        self.assertEqual(parts.group(7, 1), (7, 11, 15))
        self.assertFalse(parts.remaining)

    def test_opposition_bounds_count_every_label_on_both_ports(self):
        pads = list(range(65536))
        result = Directions().append_group(pads, 2)
        self.assertEqual((result.minimum, result.maximum), (0, 1))
        self.assertEqual(result.without, 144 ** 2)
        self.assertEqual(result.budget_without, 2)
        self.assertEqual(result.append_group([0x3000, 0xc0], 3), Directions(1, 2, 0, None))
        self.assertEqual(result.append_group(pads, 0).without, 144 ** 4)
        self.assertEqual(sum(not opposing(p) for p in pads), result.without)

    def test_reject_invalid_masks_and_truncated_observer(self):
        for reply in (b"", b"ok 33 34 0 0 0 0 0 0 0\n", b"ok 0 1 1 0 1 1 0 0 0\n",
                      b"ok 0 1 0 0 0 0 0 0 1\n", b"ok 0 65536 0 0 0 0 0 0 0\n"):
            probe = lift.Probe(SimpleNamespace(stdin=BytesIO(), stdout=BytesIO(reply)), "probe")
            with self.assertRaises(ValueError):
                probe.check(b"from", 3, b"to", bytes(122880), False)

    def test_refusal_preserves_every_candidate(self):
        probe = lift.Probe(SimpleNamespace(stdin=BytesIO(), stdout=BytesIO(b"skip observer\n")), "p")
        guard = probe.check(b"from", 1, b"to", bytes(122880), True)
        self.assertEqual(guard.choose(False, False), lift.FULL)
        self.assertEqual(guard.choose(True, True), lift.FULL)
        self.assertEqual(probe.stats["fallbacks"], {"observer": 1})

    def test_backtracking_only_skips_after_resuming_parent(self):
        probe = lift.Probe(SimpleNamespace(stdin=BytesIO(), stdout=BytesIO(b"ok 1 255 1 1 1 0 0 0 0\n")), "p")
        choices = lift.Alternatives(iter([0, 2, 3, 1]), probe)
        self.assertEqual(next(choices), 0)
        choices.observe(b"s", 0, b"t", bytes(122880), True, True)
        self.assertEqual(probe.stats["accepted_skips"], 0)
        self.assertEqual(next(choices), 3)
        self.assertEqual(probe.stats["accepted_skips"], 1)
        self.assertEqual(next(choices), 1)


def polling(kind):
    """Vary only the poll order in the test game's NMI."""
    # https://www.nesdev.org/wiki/Standard_controller
    # https://www.nesdev.org/wiki/Controller_reading
    rom = sprite_rom()
    latch = H("A2 01 8E 16 40 CA 8E 16 40")
    read = H("A2 08 AD 16 40 4A 66 00 CA D0 F7")
    assert rom.count(latch + read) == 1
    if kind == "previous":
        return rom.replace(latch + read, read + latch)
    if kind == "high":
        return rom.replace(latch + read, latch[:-3] + H("EA EA EA") + read)
    if kind == "unofficial":
        return rom.replace(latch + read, latch[:-3] + H("04 00 EA") + read)
    raise ValueError("unknown test fixture")


def masked_history():
    """Keep last Start for a delayed sprite and discard every other old button."""
    # A read at the $0800 mirror of $0000. LDA #8, AND $0800,
    # STA $01, LDA #0, STA $00 before collecting the next poll.
    # https://www.nesdev.org/wiki/CPU_memory_map
    # https://www.nesdev.org/wiki/Instruction_reference
    image = bytearray(sprite_rom(delayed=True))
    start = 16 + 0x100
    assert image[start:start + 4] == H("A5 00 85 01")
    image[start:start + 4] = H("A9 08 2D 00 08 85 01 A9 00 85 00")
    del image[start + 0x300:start + 0x307]
    return image


class SentarLiftReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        toolchain = Path(os.environ.get("RATTLE", "/rattle/rattle"))
        if not os.environ.get("SENTAR_PROBE") and not (toolchain / "build/rattle").is_file():
            raise unittest.SkipTest("requires the builder's Rattle toolchain")
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.program = lift.executable(temp.name)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.rom = self.folder / "game.nes"
        self.rom.write_bytes(sprite_rom())

    def run_search(self, name, pictures, *args, code=0, start=7):
        video = self.folder / "take.rgb"
        video.write_bytes(b"".join(pictures))
        movie = self.folder / (name + ".rnm")
        command = [sys.executable, "-B", str(SENTAR), str(self.rom), str(video), "--raw", "--ratnes",
                   RATNES, "--start", str(start), "-o", str(movie), *map(str, args)]
        done = subprocess.run(command, capture_output=True, text=True, timeout=90,
                              env=dict(os.environ, SENTAR_PROBE=str(self.program)))
        self.assertEqual(done.returncode, code, done.stderr + done.stdout)
        self.assertEqual(movie.exists(), code == 0)
        if code == 2:
            return done.stderr
        return json.loads(movie.with_suffix(".json").read_bytes())

    def compare(self, pictures, *args, start=7):
        args = (*args, "--exhaustive", 0)
        ordinary = self.run_search("ordinary", pictures, *args, start=start)
        lifted = self.run_search("lifted", pictures, *args, "--lift", start=start)
        for key in ("histories", "history_scope", "constraints", "inputs", "loss", "pictures", "summary",
                    "replay_chain_sha256", "movie_sha256"):
            self.assertEqual(ordinary[key], lifted[key], key)
        info = lifted["search"]["lift"]
        self.assertFalse(info["fallbacks"])
        self.assertLess(lifted["search"]["trials"], ordinary["search"]["trials"])
        return lifted

    def profile(self, address, keep):
        path = self.folder / "custom.json"
        config = dict(version=1, name="demo", rom_sha256=sha256(self.rom.read_bytes()).hexdigest(),
                      ram=[dict(address=address, keep=keep)])
        path.write_text(json.dumps(config))
        return path

    def test_game_lift_checks_masked_reads_and_replays_the_best_path(self):
        self.rom.write_bytes(masked_history())
        pictures = frames(self.rom, [8, 0, 8, 8])
        args = ("--pads", ".,A,T,TA,RL,RLT", "--exhaustive", 0, "--fold-final")
        ref = self.run_search("full", pictures, *args)
        report = self.run_search("project", pictures, *args, "--game-lift", self.profile("0000", "08"))
        for key in ("inputs", "histories", "constraints", "movie_sha256", "replay_chain_sha256"):
            self.assertEqual(ref[key], report[key], key)
        game = report["search"]["lift"]["game"]
        self.assertGreater(game["shared_actions"], 0)
        self.assertGreater(game["varying_reads"], 0)
        self.assertEqual(game["refusals"], {})
        self.assertLess(report["search"]["trials"], ref["search"]["trials"])
        self.assertEqual(ref["search"]["trials"], report["search"]["lift"]["logical_trials"])
        # Wrong profile tries to hide Start itself. Unshared parents
        # must still be searched when the representative fails.
        broad = self.run_search("broad", pictures, *args, "--game-lift", self.profile("0000", "00"))
        self.assertGreater(broad["search"]["lift"]["game"]["refusals"]["cpu"], 0)
        for key in ("inputs", "histories", "constraints", "movie_sha256", "replay_chain_sha256"):
            self.assertEqual(ref[key], broad[key], key)

    def test_game_lift_carries_untouched_bytes_and_declines_oam_dma(self):
        movie = self.run_search("initial", frames(self.rom, [0]), "--exhaustive", 0, "--pads", ".")
        with Machine([RATNES], str(self.rom), self.folder / "initial.rnm", self.folder) as machine:
            machine.skip_movie(7)
            state = machine.save()
            picture = machine.play(1)
            after = machine.save()
            with subprocess.Popen([str(self.program), str(self.rom)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE) as proc:
                probe = lift.Probe(proc, "test", dict(rom_sha256=movie["rom_sha256"]))
                spare = ((0x400, 0xff), (0x700, 0x7f))
                mask = probe.check(state, 1, after, picture, True, spare)
                self.assertTrue(mask.shared)
                self.assertEqual(mask.retained, (0x400, 0x700))
                # $0224 is copied by the OAM DMA, beyond the nine sprites
                # written in this NMI. https://www.nesdev.org/wiki/DMA
                dma = probe.check(state, 1, after, picture, True, [(0x224, 0xff)])
                self.assertFalse(dma.shared)
                self.assertEqual(probe.stats["game"]["refusals"], dict(dma=1))

    def test_game_lift_rejects_a_foreign_rom_even_when_video_would_match(self):
        result = self.run_search("badrom", frames(self.rom, [0]), "--exhaustive", 0, "--game-lift", "smb", code=2)
        self.assertIn("cartridge SHA-256", result)

    def test_game_lift_refuses_ambiguous_bus_after_a_masked_read(self):
        # LDA #8 / AND $0800 ignores every varying bit. The following
        # opcode, STA ($85), happens to equal the representative's $00.
        # We cannot use a changed bus to witness a driven cartridge read.
        # https://www.nesdev.org/wiki/Open_bus_behavior
        self.rom.write_bytes(masked_history())
        movie = self.run_search("initial", frames(self.rom, [0]), "--exhaustive", 0, "--pads", ".")
        with Machine([RATNES], str(self.rom), self.folder / "initial.rnm", self.folder) as machine:
            machine.skip_movie(7)
            machine.play(0x85)
            state = machine.save()
            self.assertEqual(state[game_lift.RAM], 0x85)
            picture = machine.play(0)
            after = machine.save()
            with subprocess.Popen([str(self.program), str(self.rom)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE) as proc:
                probe = lift.Probe(proc, "test", dict(rom_sha256=movie["rom_sha256"]))
                mask = probe.check(state, 0, after, picture, True, [(0, 0xf7)])
                self.assertFalse(mask.shared)
                self.assertEqual(probe.stats["game"]["refusals"], dict(bus=1))

    def test_two_silent_ports_preserve_first_start_and_all_histories(self):
        self.rom.write_bytes(solid_color_rom(0x22))
        digits = ".,T,A,R,RL"
        report = self.compare(frames(self.rom, [0] * 4), "--pads", digits, "--pads2", digits)
        self.assertEqual(report["histories"], str(25 ** 4))
        self.assertEqual(report["constraints"]["histories_without_opposites"], str(16 ** 4))
        self.assertTrue(all(len(row["possible"]) == 25 for row in report["inputs"]))
        self.assertEqual(report["search"]["trials"], 4)
        self.assertEqual(report["search"]["lift"]["logical_trials"], 100)

    def test_partial_reads_on_both_ports_forward_all_unused_labels(self):
        pictures = frames(self.rom, [1, 32, 33])
        self.rom.write_bytes(sprite_rom(two_players=True))
        report = self.compare(pictures, "--pads", ".,A,R,RA,RL,RLA", "--pads2", ".,B,UD,UDB", "--fold-final")
        self.assertEqual(report["histories"], str(6 ** 3))
        self.assertEqual(report["search"]["peak_states"], 1)
        self.assertGreater(report["search"]["lift"]["overwrites"], 0)
        self.assertGreater(report["search"]["lift"]["rejected_skips"], 0)
        self.assertGreater(report["search"]["lift"]["accepted_skips"], 0)

    def test_latched_buttons_read_next_frame_are_not_erased(self):
        self.rom.write_bytes(polling("previous"))
        report = self.compare(frames(self.rom, [1, 2, 0]), "--pads", ".,A,B,BA", "--fold-final")
        self.assertEqual(report["histories"], "4")
        self.assertEqual(report["search"]["peak_states"], 4)
        self.assertEqual(report["search"]["lift"]["overwrites"], 0)
        self.assertEqual([len(r["possible"]) for r in report["inputs"]], [1, 1, 4])

    def test_continuous_high_strobe_reads_only_a(self):
        self.rom.write_bytes(polling("high"))
        report = self.compare(frames(self.rom, [1, 2]), "--pads", ".,A,B,BA,RL,RLA", "--fold-final")
        self.assertEqual(report["histories"], "9")
        self.assertEqual(report["search"]["trials"], 4)
        self.assertGreater(report["search"]["lift"]["high_reads"], 0)

    def test_reject_silent_row_once_even_with_backtracking_trial_limit(self):
        self.rom.write_bytes(solid_color_rom(0x22))
        pictures = frames(self.rom, [0, 0])
        pictures[1] = bytes([255]) * len(pictures[1])
        report = self.run_search("fail", pictures, "--pads", "all", "--backtrack", 0, "--lift",
                                 "--max-trials", 2, code=1)
        self.assertEqual(report["status"], "no_match")
        self.assertEqual(report["search"]["lift"]["accepted_skips"], 255)
        self.assertEqual(report["search"]["lift"]["rejected_skips"], 255)

    def test_unofficial_opcode_forces_full_enumeration(self):
        self.rom.write_bytes(polling("unofficial"))
        report = self.run_search("fallback", frames(self.rom, [0]), "--exhaustive", 0, "--pads", ".,A,B",
                                 "--lift", "--fold-final")
        self.assertEqual(report["search"]["trials"], 3)
        self.assertEqual(report["search"]["lift"]["fallbacks"], dict(observer=1))

    def test_check_representative_state_and_pixels_before_using_masks(self):
        self.run_search("initial", frames(self.rom, [0]), "--exhaustive", 0, "--pads", ".")
        with Machine([RATNES], str(self.rom), self.folder / "initial.rnm", self.folder) as machine:
            machine.skip_movie(7)
            state = machine.save()
            picture = machine.play(1)
            after = machine.save()
            with subprocess.Popen([str(self.program), str(self.rom)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE) as proc:
                probe = lift.Probe(proc, "test")
                guard = probe.check(state, 1, after, picture, True)
                self.assertEqual(guard.picture, 255)
                self.assertTrue(guard.erased)
                self.assertEqual(probe.check(state, 1, state, picture, True), lift.Masks())
                self.assertEqual(probe.check(state, 1, after, bytes(len(picture)), True), lift.Masks())
                self.assertEqual(probe.stats["fallbacks"], {"replay": 2})
