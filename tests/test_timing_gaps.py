"""Tests for speedrun timing additions (issue #7):
- lag frame counts (total with --time and per interval via interval-lag)
- `last-input` event (frame of the last change of effective input)
- `pc=HEX[@N]` split event (first frame fetching an instruction at HEX)
- `--splits FILE` (splits and intervals loaded from a file with comments)
"""
import os
import re
import tempfile
import unittest

from harness import ines, ratnes

SPLIT_RE = re.compile(
    r"^split (\S+) at=(start|end) frame=(\d+) "
    r"start_master=(\d+) end_master=(\d+) master=(\d+) "
    r"time=(\d+:\d{2}:\d{2}\.\d{3}) exact=(\d+) \+ (\d+)/(\d+) s$"
)
INTERVAL_RE = re.compile(
    r"^interval (\S+)\.\.(\S+) from=(\S+):(start|end)@(\d+) to=(\S+):(start|end)@(\d+) "
    r"frames=(\d+) master=(\d+) time=(\d+:\d{2}:\d{2}\.\d{3}) exact=(\d+) \+ (\d+)/(\d+) s$"
)
INTERVAL_LAG_RE = re.compile(r"^interval-lag interval=(\S+)\.\.(\S+) lag=(\d+)$")


def parse_kv(stdout_bytes):
    kv = {}
    for line in stdout_bytes.decode("utf-8").splitlines():
        if ": " in line:
            k, v = line.split(": ", 1)
            kv[k] = v
    return kv


def parse_timing(stdout_bytes):
    splits = {}
    intervals = {}
    lags = {}
    for line in stdout_bytes.decode("utf-8").splitlines():
        m = SPLIT_RE.match(line)
        if m:
            splits[m.group(1)] = {
                "at": m.group(2),
                "frame": int(m.group(3)),
                "start_master": int(m.group(4)),
                "end_master": int(m.group(5)),
                "master": int(m.group(6)),
                "time": m.group(7),
                "secs": int(m.group(8)),
                "rem_num": int(m.group(9)),
                "rem_den": int(m.group(10)),
            }
            continue
        m = INTERVAL_RE.match(line)
        if m:
            key = f"{m.group(1)}..{m.group(2)}"
            intervals[key] = {
                "from_name": m.group(3),
                "from_at": m.group(4),
                "from_frame": int(m.group(5)),
                "to_name": m.group(6),
                "to_at": m.group(7),
                "to_frame": int(m.group(8)),
                "frames": int(m.group(9)),
                "master": int(m.group(10)),
                "time": m.group(11),
                "secs": int(m.group(12)),
                "rem_num": int(m.group(13)),
                "rem_den": int(m.group(14)),
            }
            continue
        m = INTERVAL_LAG_RE.match(line)
        if m:
            lags[f"{m.group(1)}..{m.group(2)}"] = int(m.group(3))
    return splits, intervals, lags


def build_selective_poll_rom():
    """NROM ROM with predictable per-NMI controller polling and a subroutine at $C200.

    On each NMI, $00 is incremented (1-based NMI index):
      - NMI 1, 2, 5, 9: strobe $4016, read $4016 8 bits into $01.
        If pad1 bit 0 (A) is set, JSR $C200 (which does INC $02; RTS).
      - NMI 6: read $4017 once (port 2 only; must count as non-lag).
      - NMI 7: strobe $4016 (write 1 then 0) WITHOUT reading either port (lag!).
      - All other NMIs (3, 4, 8, 10, ...): read neither port (lag!).
    """
    prg = bytearray([0xEA] * 16384)

    reset = bytearray([
        0x78,             # SEI
        0xD8,             # CLD
        0xA2, 0xFF,       # LDX #$FF
        0x9A,             # TXS
        0xA9, 0x00,       # LDA #$00
        0x85, 0x00,       # STA $00
        0x85, 0x01,       # STA $01
        0x85, 0x02,       # STA $02
        # Warm up past the NTSC PPU ignore window (~29658 cycles).
        0xA0, 0x40,       # LDY #$40
        0xA2, 0x00,       # inner: LDX #$00
        0xCA,             # loop_x: DEX
        0xD0, 0xFD,       # BNE loop_x
        0x88,             # DEY
        0xD0, 0xF8,       # BNE inner
        0xAD, 0x02, 0x20, # LDA $2002
        0xA9, 0x80,       # LDA #$80
        0x8D, 0x00, 0x20, # STA $2000
    ])
    spin_addr = 0xC000 + len(reset)
    reset.extend([0x4C, spin_addr & 0xFF, (spin_addr >> 8) & 0xFF])
    prg[0x0000:len(reset)] = reset

    # Small label-based emitter for NMI at $C100.
    base = 0xC100
    code = bytearray()
    labels = {}
    fixups = []

    def here():
        return base + len(code)

    def label(name):
        labels[name] = here()

    def emit(*bs):
        code.extend(bs)

    def branch(op, target):
        emit(op, 0x00)
        fixups.append((len(code) - 1, target))

    emit(0x48)             # PHA
    emit(0x8A)             # TXA
    emit(0x48)             # PHA
    emit(0xE6, 0x00)       # INC $00
    emit(0xA5, 0x00)       # LDA $00
    for n in (1, 2, 5, 9):
        emit(0xC9, n)      # CMP #n
        branch(0xF0, "poll_p1")
    emit(0xC9, 6)          # CMP #6
    branch(0xF0, "poll_p2")
    emit(0xC9, 7)          # CMP #7
    branch(0xF0, "strobe_only")
    branch(0xD0, "done")   # unconditional here (A != 7)

    label("poll_p1")
    emit(0xA9, 0x01, 0x8D, 0x16, 0x40) # LDA #$01; STA $4016
    emit(0xA9, 0x00, 0x8D, 0x16, 0x40) # LDA #$00; STA $4016
    emit(0xA2, 0x08)                   # LDX #$08
    label("read_loop")
    emit(0xAD, 0x16, 0x40)             # LDA $4016
    emit(0x4A)                         # LSR A
    emit(0x66, 0x01)                   # ROR $01
    emit(0xCA)                         # DEX
    branch(0xD0, "read_loop")
    emit(0xA5, 0x01, 0x29, 0x01)       # LDA $01; AND #$01
    branch(0xF0, "done")
    emit(0x20, 0x00, 0xC2)             # JSR $C200
    emit(0x4C, 0x00, 0x00)             # JMP done
    jmp_done_pos = len(code) - 2

    label("poll_p2")
    emit(0xAD, 0x17, 0x40)             # LDA $4017
    emit(0x4C, 0x00, 0x00)             # JMP done
    jmp_done_pos2 = len(code) - 2

    label("strobe_only")
    emit(0xA9, 0x01, 0x8D, 0x16, 0x40) # LDA #$01; STA $4016
    emit(0xA9, 0x00, 0x8D, 0x16, 0x40) # LDA #$00; STA $4016

    label("done")
    emit(0x68, 0xAA, 0x68, 0x40)       # PLA; TAX; PLA; RTI

    for pos, target in fixups:
        rel = labels[target] - (base + pos + 1)
        assert -128 <= rel <= 127, (target, rel)
        code[pos] = rel & 0xFF
    done_addr = labels["done"]
    code[jmp_done_pos:jmp_done_pos + 2] = bytes([done_addr & 0xFF, (done_addr >> 8) & 0xFF])
    code[jmp_done_pos2:jmp_done_pos2 + 2] = bytes([done_addr & 0xFF, (done_addr >> 8) & 0xFF])

    prg[0x0100:0x0100 + len(code)] = code
    # Subroutine at $C200: INC $02; RTS
    prg[0x0200:0x0203] = bytes([0xE6, 0x02, 0x60])
    # Vectors: NMI=$C100, RESET=$C000, IRQ=$C000
    prg[0x3FFA:0x4000] = bytes([0x00, 0xC1, 0x00, 0xC0, 0x00, 0xC0])
    return ines(prg)


def build_always_poll_pc_rom():
    """NROM ROM that polls $4016 on every NMI and calls $C200 when A is held."""
    prg = bytearray([0xEA] * 16384)
    reset = bytearray([
        0x78, 0xD8, 0xA2, 0xFF, 0x9A,
        0xA9, 0x00, 0x85, 0x00, 0x85, 0x01, 0x85, 0x02,
        0xA0, 0x40, 0xA2, 0x00, 0xCA, 0xD0, 0xFD, 0x88, 0xD0, 0xF8,
        0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20,
    ])
    spin_addr = 0xC000 + len(reset)
    reset.extend([0x4C, spin_addr & 0xFF, (spin_addr >> 8) & 0xFF])
    prg[0x0000:len(reset)] = reset

    nmi = bytes([
        0x48, 0x8A, 0x48,
        0xE6, 0x00,
        0xA9, 0x01, 0x8D, 0x16, 0x40,
        0xA9, 0x00, 0x8D, 0x16, 0x40,
        0xA2, 0x08,
        0xAD, 0x16, 0x40, 0x4A, 0x66, 0x01, 0xCA, 0xD0, 0xF7,
        0xA5, 0x01, 0x29, 0x01, 0xF0, 0x03,
        0x20, 0x00, 0xC2,
        0x68, 0xAA, 0x68, 0x40,
    ])
    prg[0x0100:0x0100 + len(nmi)] = nmi
    prg[0x0200:0x0203] = bytes([0xE6, 0x02, 0x60])
    prg[0x3FFA:0x4000] = bytes([0x00, 0xC1, 0x00, 0xC0, 0x00, 0xC0])
    return ines(prg)


def write_rnm(path, frame_lines, events=(), port1="none"):
    lines = [
        "rnm 1",
        "region ntsc",
        "power-on.ram fill:00",
        "power-on.alignment 0",
        "port0 gamepad",
        f"port1 {port1}",
        "port2 none",
    ]
    lines.extend(frame_lines)
    lines.extend(events)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


class TimingGaps(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def _save(self, name, data):
        path = os.path.join(self.dir.name, name)
        mode = "wb" if isinstance(data, (bytes, bytearray)) else "w"
        with open(path, mode) as f:
            f.write(data)
        return path

    def _movie(self, name, frame_lines, events=(), port1="none"):
        path = os.path.join(self.dir.name, name)
        write_rnm(path, frame_lines, events=events, port1=port1)
        return path

    def test_lag_frames_total_and_per_interval(self):
        rom = self._save("poll.nes", build_selective_poll_rom())
        mov = self._movie("poll.rnm", ["f . ........ -"] * 18)
        args = ["run", rom, "--movie", mov, "--force", "--time"]
        for n in range(1, 10):
            args.extend(["--split", f"n{n}=ram:eq:0000:{n:02X}"])
        pairs = [
            ("n1", "n2"), ("n2", "n3"), ("n3", "n4"), ("n4", "n5"),
            ("n5", "n6"), ("n6", "n7"), ("n7", "n8"), ("n8", "n9"),
            ("n1", "n4"), ("n4", "n9"), ("n1", "n9"),
        ]
        for a, b in pairs:
            args.extend(["--interval", f"{a}..{b}"])
        done = ratnes(*args)
        self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))

        kv = parse_kv(done.stdout)
        splits, intervals, lags = parse_timing(done.stdout)

        # NMI 2: polled $4016 (0), NMI 3: neither (1), NMI 4: neither (1),
        # NMI 5: polled $4016 (0), NMI 6: polled $4017 only (0),
        # NMI 7: strobe write only without read (1), NMI 8: neither (1),
        # NMI 9: polled $4016 (0).
        self.assertEqual(lags["n1..n2"], 0)
        self.assertEqual(lags["n2..n3"], 1)
        self.assertEqual(lags["n3..n4"], 1)
        self.assertEqual(lags["n4..n5"], 0)
        self.assertEqual(lags["n5..n6"], 0)
        self.assertEqual(lags["n6..n7"], 1)
        self.assertEqual(lags["n7..n8"], 1)
        self.assertEqual(lags["n8..n9"], 0)
        self.assertEqual(lags["n1..n9"], 4)
        self.assertEqual(intervals["n1..n9"]["frames"], 8)
        # Additivity across contiguous intervals.
        self.assertEqual(lags["n1..n4"] + lags["n4..n9"], lags["n1..n9"])

        # Total lag = warmup frames before NMI 1 + 4 lag NMIs (NMI 3,4,7,8) + trailing lag NMIs (10..).
        total_frames = int(kv["frames"])
        total_lag = int(kv["lag"])
        self.assertEqual(total_frames, 18)
        # All warmup frames before NMI 1 are lag; NMI 1,2,5,6,9 polled (5 non-lag frames).
        self.assertEqual(total_lag, total_frames - 5)

    def test_lag_same_frame_press_to_ram(self):
        rom = self._save("poll.nes", build_selective_poll_rom())
        mov = self._movie("poll.rnm", ["f . ........ -"] * 12)
        # Frame 0 is during warmup (lag); press T on frame 0 and match $00==00 on frame 0.
        done = ratnes(
            "run", rom, "--movie", mov, "--force",
            "--split", "p0=press:T",
            "--split", "r0=ram:eq:0000:00",
            "--interval", "p0..r0",
        )
        # Frame 0 had no T, so use ram only for warmup check via a frame-0 T movie.
        self.assertNotEqual(done.returncode, 0)

        frames = ["f . ....T... -"] + ["f . ........ -"] * 11
        mov2 = self._movie("poll2.rnm", frames)
        d2 = ratnes(
            "run", rom, "--movie", mov2, "--force",
            "--split", "p0=press:T",
            "--split", "r0=ram:eq:0000:00",
            "--interval", "p0..r0",
        )
        self.assertEqual(d2.returncode, 0, d2.stderr.decode(errors="replace"))
        _, ivs, lags = parse_timing(d2.stdout)
        self.assertEqual(ivs["p0..r0"]["frames"], 1)
        self.assertEqual(lags["p0..r0"], 1)

        # Now same-frame press->ram on a polled frame (NMI 1).
        d_probe = ratnes("run", rom, "--movie", mov, "--force", "--split", "n1=ram:eq:0000:01")
        self.assertEqual(d_probe.returncode, 0, d_probe.stderr.decode(errors="replace"))
        n1_frame = parse_timing(d_probe.stdout)[0]["n1"]["frame"]
        frames3 = ["f . ........ -"] * 12
        frames3[n1_frame] = "f . ....T... -"
        mov3 = self._movie("poll3.rnm", frames3)
        d3 = ratnes(
            "run", rom, "--movie", mov3, "--force",
            "--split", "p=press:T",
            "--split", "n1=ram:eq:0000:01",
            "--interval", "p..n1",
        )
        self.assertEqual(d3.returncode, 0, d3.stderr.decode(errors="replace"))
        _, ivs3, lags3 = parse_timing(d3.stdout)
        self.assertEqual(ivs3["p..n1"]["frames"], 1)
        self.assertEqual(lags3["p..n1"], 0)

    def test_last_input_frame_movies(self):
        rom = self._save("pc.nes", build_always_poll_pc_rom())

        # Case 1: trailing idle frames after release -> release frame (4) is last change.
        frames_rel = [
            "f . ........ -",  # 0
            "f . ....T... -",  # 1: change (. -> T)
            "f . ....T... -",  # 2: unchanged
            "f . .......A -",  # 3: change (T -> A)
            "f . ........ -",  # 4: change (A -> .)
            "f . ........ -",  # 5: unchanged
            "f . ........ -",  # 6: unchanged
        ]
        m1 = self._movie("rel.rnm", frames_rel)
        r1 = ratnes(
            "run", rom, "--movie", m1, "--force",
            "--split", "start=press:T",
            "--split", "last=last-input",
            "--interval", "start..last",
        )
        self.assertEqual(r1.returncode, 0, r1.stderr.decode(errors="replace"))
        s1, iv1, _ = parse_timing(r1.stdout)
        self.assertEqual(s1["last"]["at"], "end")
        self.assertEqual(s1["last"]["frame"], 4)
        self.assertEqual(iv1["start..last"]["frames"], 4)

        # Case 2: ending while button still held -> frame where hold began (2).
        frames_hold = [
            "f . ........ -",
            "f . ....T... -",
            "f . .......A -",  # 2: change
            "f . .......A -",  # 3: unchanged
            "f . .......A -",  # 4: unchanged
        ]
        m2 = self._movie("hold.rnm", frames_hold)
        r2 = ratnes("run", rom, "--movie", m2, "--force", "--split", "last=last-input")
        self.assertEqual(r2.returncode, 0, r2.stderr.decode(errors="replace"))
        self.assertEqual(parse_timing(r2.stdout)[0]["last"]["frame"], 2)

        # Case 3: button held from frame 0 with no later changes -> frame 0.
        m3 = self._movie("f0.rnm", ["f . ....T... -"] * 3)
        r3 = ratnes(
            "run", rom, "--movie", m3, "--force",
            "--split", "start=press:T",
            "--split", "last=last-input",
            "--interval", "start..last",
        )
        self.assertEqual(r3.returncode, 0, r3.stderr.decode(errors="replace"))
        s3, iv3, _ = parse_timing(r3.stdout)
        self.assertEqual(s3["last"]["frame"], 0)
        self.assertEqual(iv3["start..last"]["frames"], 1)

        # Case 4: reset and power flags count as input changes.
        m4 = self._movie("rst.rnm", [
            "f . ........ -",
            "f r ........ -",  # 1: reset asserted
            "f . ........ -",  # 2: reset released
            "f p ........ -",  # 3: power cycle
            "f . ........ -",  # 4: unchanged after power cycle
        ])
        r4 = ratnes("run", rom, "--movie", m4, "--force", "--split", "last=last-input")
        self.assertEqual(r4.returncode, 0, r4.stderr.decode(errors="replace"))
        self.assertEqual(parse_timing(r4.stdout)[0]["last"]["frame"], 3)

        # Case 5: all-blank movie -> last-input did not occur.
        m5 = self._movie("blank.rnm", ["f . ........ -"] * 4)
        r5 = ratnes("run", rom, "--movie", m5, "--force", "--split", "last=last-input")
        self.assertNotEqual(r5.returncode, 0)
        self.assertIn(b"last", r5.stderr)
        self.assertIn(b"did not occur", r5.stderr)

        # Case 6: last-input rejects @N.
        r6 = ratnes("run", rom, "--movie", m2, "--force", "--split", "last=last-input@2")
        self.assertNotEqual(r6.returncode, 0)

    def test_last_input_cycle_events_and_overwrite(self):
        rom = self._save("pc.nes", build_always_poll_pc_rom())
        # Frame 0..3 all blank; cycle event at cycle 100 (in frame 0) sets A and
        # a second event at cycle 100 immediately overwrites it back to blank.
        m_over = self._movie(
            "over.rnm",
            ["f . ........ ........"] * 4,
            events=[
                "e 100 . .......A ........",
                "e 100 . ........ ........",
            ],
            port1="gamepad",
        )
        r_over = ratnes("run", rom, "--movie", m_over, "--force", "--split", "last=last-input")
        self.assertNotEqual(r_over.returncode, 0)
        self.assertIn(b"did not occur", r_over.stderr)

        # Cycle event at cycle 40000 (in frame 1) sets and clears A within frame 1.
        m_ev = self._movie(
            "ev.rnm",
            ["f . ........ ........"] * 4,
            events=[
                "e 40000 . .......A ........",
                "e 40001 . ........ ........",
            ],
            port1="gamepad",
        )
        r_ev = ratnes("run", rom, "--movie", m_ev, "--force", "--split", "last=last-input")
        self.assertEqual(r_ev.returncode, 0, r_ev.stderr.decode(errors="replace"))
        self.assertEqual(parse_timing(r_ev.stdout)[0]["last"]["frame"], 1)

    def test_pc_split_and_occurrence(self):
        rom = self._save("pc.nes", build_always_poll_pc_rom())
        # First probe which frame NMI 1 lands on, then press A on two separated frames.
        probe_mov = self._movie("probe.rnm", ["f . ........ -"] * 12)
        dp = ratnes("run", rom, "--movie", probe_mov, "--force", "--split", "n1=ram:eq:0000:01")
        self.assertEqual(dp.returncode, 0, dp.stderr.decode(errors="replace"))
        n1_frame = parse_timing(dp.stdout)[0]["n1"]["frame"]

        frames = ["f . ........ -"] * (n1_frame + 8)
        frames[n1_frame + 1] = "f . .......A -"
        frames[n1_frame + 2] = "f . .......A -"  # still true (same rising edge)
        frames[n1_frame + 4] = "f . .......A -"  # 2nd rising edge
        mov = self._movie("pc.rnm", frames)

        done = ratnes(
            "run", rom, "--movie", mov, "--force",
            "--split", "pc_hi=pc=C200",
            "--split", "pc_lo=pc=c200",
            "--split", "pc2=pc=C200@2",
            "--split", "ram1=ram:eq:0002:01",
            "--split", "ram3=ram:eq:0002:03",
            "--split", "press1=press:A",
            "--interval", "press1..pc_hi",
            "--interval", "pc_hi..pc2",
        )
        self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
        splits, ivs, lags = parse_timing(done.stdout)
        self.assertEqual(splits["pc_hi"]["at"], "end")
        self.assertEqual(splits["pc_hi"]["frame"], n1_frame + 1)
        self.assertEqual(splits["pc_lo"]["frame"], splits["pc_hi"]["frame"])
        self.assertEqual(splits["pc_hi"]["frame"], splits["ram1"]["frame"])
        self.assertEqual(splits["pc2"]["frame"], n1_frame + 4)
        self.assertEqual(splits["pc2"]["frame"], splits["ram3"]["frame"])
        self.assertEqual(ivs["press1..pc_hi"]["frames"], 1)
        self.assertEqual(ivs["pc_hi..pc2"]["frames"], 3)
        self.assertEqual(lags["press1..pc_hi"], 0)
        self.assertEqual(lags["pc_hi..pc2"], 0)

        # Verify PC split works with --pc entry override.
        d_entry = ratnes(
            "run", rom, "--movie", mov, "--force", "--pc", "C000",
            "--split", "hit=pc=C200",
        )
        self.assertEqual(d_entry.returncode, 0, d_entry.stderr.decode(errors="replace"))
        self.assertEqual(parse_timing(d_entry.stdout)[0]["hit"]["frame"], n1_frame + 1)

        # Missing PC split and syntax errors.
        miss = ratnes("run", rom, "--movie", mov, "--force", "--split", "nope=pc=DEAD")
        self.assertNotEqual(miss.returncode, 0)
        self.assertIn(b"nope", miss.stderr)
        self.assertIn(b"did not occur", miss.stderr)

        for bad in ("a=pc=", "a=pc=ZZZZ", "a=pc=10000", "a=pc=C200@0"):
            err = ratnes("run", rom, "--movie", mov, "--force", "--split", bad)
            self.assertNotEqual(err.returncode, 0, f"expected failure for {bad}")

    def test_splits_file_and_cli_mixing(self):
        rom = self._save("pc.nes", build_always_poll_pc_rom())
        probe_mov = self._movie("probe.rnm", ["f . ........ -"] * 12)
        dp = ratnes("run", rom, "--movie", probe_mov, "--force", "--split", "n1=ram:eq:0000:01")
        self.assertEqual(dp.returncode, 0, dp.stderr.decode(errors="replace"))
        n1_frame = parse_timing(dp.stdout)[0]["n1"]["frame"]

        frames = ["f . ........ -"] * (n1_frame + 6)
        frames[n1_frame] = "f . ....T... -"
        frames[n1_frame + 2] = "f . .......A -"
        mov = self._movie("file.rnm", frames)

        # Include CRLF, full-line comments, indented comments, inline comments,
        # blank lines, and an interval listed before the splits it references.
        splits_txt = "\r\n".join([
            "# header comment",
            "   # indented comment",
            "",
            "start..sub   # forward reference",
            "start=press-any:T # inline comment",
            "sub=pc=C200",
            "last=last-input",
            "start..last",
            "sub..cli_end",
            "",
        ])
        sfile = self._save("run.splits", splits_txt)

        done = ratnes(
            "run", rom, "--movie", mov, "--force",
            "--splits", sfile,
            "--split", "cli_end=ram:eq:0002:01",
            "--interval", "start..cli_end",
        )
        self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
        splits, ivs, lags = parse_timing(done.stdout)
        self.assertEqual(splits["start"]["frame"], n1_frame)
        self.assertEqual(splits["sub"]["frame"], n1_frame + 2)
        self.assertEqual(splits["last"]["frame"], n1_frame + 3)  # A released back to idle
        self.assertEqual(ivs["start..sub"]["frames"], 3)
        self.assertEqual(ivs["start..last"]["frames"], 4)
        self.assertEqual(ivs["sub..cli_end"]["frames"], 0)
        self.assertEqual(ivs["start..cli_end"]["frames"], 3)
        self.assertEqual(lags["start..last"], 0)

        # Multiple --splits files.
        sf1 = self._save("part1.splits", "p_start=press:T\n")
        sf2 = self._save("part2.splits", "p_end=last-input\np_start..p_end\n")
        d_multi = ratnes("run", rom, "--movie", mov, "--force", "--splits", sf1, "--splits", sf2)
        self.assertEqual(d_multi.returncode, 0, d_multi.stderr.decode(errors="replace"))
        self.assertEqual(parse_timing(d_multi.stdout)[1]["p_start..p_end"]["frames"], 4)

        # Comments-only file succeeds.
        sf_empty = self._save("empty.splits", "# nothing here\n   \n")
        d_empty = ratnes("run", rom, "--movie", mov, "--force", "--splits", sf_empty)
        self.assertEqual(d_empty.returncode, 0, d_empty.stderr.decode(errors="replace"))

        # Error cases.
        sf_bad = self._save("bad.splits", "# line 1\nnot_a_split_or_interval\n")
        d_bad = ratnes("run", rom, "--movie", mov, "--force", "--splits", sf_bad)
        self.assertNotEqual(d_bad.returncode, 0)
        self.assertIn(b":2:", d_bad.stderr)

        sf_dup = self._save("dup.splits", "start=press:T\n")
        d_dup = ratnes("run", rom, "--movie", mov, "--force", "--splits", sf_dup, "--split", "start=press:A")
        self.assertNotEqual(d_dup.returncode, 0)
        self.assertIn(b"duplicate", d_dup.stderr)

        sf_nospace = self._save("nospace.splits", "a=press:T#bad\n")
        d_nospace = ratnes("run", rom, "--movie", mov, "--force", "--splits", sf_nospace)
        self.assertNotEqual(d_nospace.returncode, 0)

        d_missing = ratnes("run", rom, "--movie", mov, "--force", "--splits", os.path.join(self.dir.name, "nope.splits"))
        self.assertNotEqual(d_missing.returncode, 0)

        d_blargg = ratnes("run", rom, "--blargg", "--splits", sf_empty)
        self.assertNotEqual(d_blargg.returncode, 0)


if __name__ == "__main__":
    unittest.main()
