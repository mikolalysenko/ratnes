"""Audio-property checks and negative mutation tests for nes-test-roms.

Runs every ROM listed in `tests/expected/audio.txt` against `ratnes run --wav`
(when the ROM corpus is available) and proves every checker accepts valid
variants and rejects every documented wrong rendering — including the
counter-examples from the independent review (`briefs/accreview.md`).
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import audio_checks


def find_roms():
    for candidate in (
        os.environ.get("RATNES_ROMS"),
        os.path.join(audio_checks.ROOT, "roms", "nes-test-roms"),
    ):
        if candidate and os.path.isdir(candidate):
            return candidate
    return None


def _synth_buffer_retained(pulses=4, stretch=1.0, marker=True, start_at=1286.0, trough_dmc=32, hi_dmc=34):
    """Build a synthetic 48 kHz buffer_retained render for mutation tests."""
    sr = audio_checks.SAMPLE_RATE
    base = audio_checks.mix_pcm(0, 0, 15, 0, 32)
    trough = audio_checks.mix_pcm(0, 0, 15, 0, trough_dmc)
    hi = audio_checks.mix_pcm(0, 0, 15, 0, hi_dmc)
    samples = [base] * 5000
    bit = audio_checks.SAMPLES_PER_BIT * stretch
    t = float(start_at)
    for idx in range(pulses):
        p0, p1 = int(round(t)), int(round(t + bit))
        for i in range(p0, p1):
            if i < 4000:
                samples[i] = hi
        if trough_dmc != 32:
            end_t = 4000 if idx == pulses - 1 else int(round(t + 2.0 * bit))
            for i in range(p1, min(4000, end_t)):
                samples[i] = trough
        t += 2.0 * bit
    if marker:
        for i in range(4200, 4600):
            samples[i] = base + 3000
    return sr, tuple(samples)


def _synth_latency(
    latencies=(83, 45, 99, 60),
    num_peds=4,
    muted=False,
    spike_only=False,
    stuck_hi=False,
    ped_dmc=36,
):
    """Build a synthetic 48 kHz latency render matching the 4 pedestals."""
    sr = audio_checks.SAMPLE_RATE
    base = audio_checks.mix_pcm(0, 0, 15, 0, 32)
    p_ped = audio_checks.mix_pcm(0, 0, 15, 0, ped_dmc)
    p38 = audio_checks.mix_pcm(0, 0, 15, 0, 38)
    samples = [base] * 5000
    bit = audio_checks.SAMPLES_PER_BIT
    starts = (1203, 1517, 1830, 2144)[:num_peds]
    for s0, lat in zip(starts, latencies):
        for i in range(s0, s0 + 106):
            samples[i] = p_ped
        if muted:
            continue
        fb = s0 + lat
        if spike_only:
            samples[fb] = p38
        elif stuck_hi:
            for i in range(fb, s0 + 106):
                samples[i] = p38
        else:
            t = float(fb)
            while t < s0 + 106:
                for i in range(int(round(t)), min(s0 + 106, int(round(t + bit)))):
                    samples[i] = p38
                t += 2.0 * bit
    for i in range(3800, 4200):
        samples[i] = base + 3000
    return sr, tuple(samples)


def _synth_status(before=119, after=16, drop=True, glitch=False, trail_dmc=0):
    """Build a synthetic 48 kHz status / status_irq render."""
    sr = audio_checks.SAMPLE_RATE
    v0 = audio_checks.mix_pcm(0, 0, 15, 0, 0)
    v2 = audio_checks.mix_pcm(0, 0, 15, 0, 2)
    v32 = audio_checks.mix_pcm(0, 0, 15, 0, 32)
    v34 = audio_checks.mix_pcm(0, 0, 15, 0, 34)
    v_trail = audio_checks.mix_pcm(0, 0, 15, 0, trail_dmc)
    samples = [v32] * 5000
    bit = audio_checks.SAMPLES_PER_BIT
    t = 1286.0
    for k in range(before):
        lvl = v34 if (k % 2 == 0) else v32
        i0, i1 = int(round(t)), int(round(t + bit))
        for i in range(i0, i1):
            samples[i] = lvl
        t += bit
    drop_idx = int(round(t))
    if drop:
        for i in range(drop_idx, 3800):
            samples[i] = v0
        for k in range(after):
            lvl = v0 if (k % 2 == 0) else v2
            i0, i1 = int(round(t)), int(round(t + bit))
            for i in range(i0, i1):
                samples[i] = lvl
            t += bit
        if trail_dmc != 0:
            for i in range(int(round(t)), 3800):
                samples[i] = v_trail
    else:
        for k in range(after):
            lvl = v32 if (k % 2 == 0) else v34
            i0, i1 = int(round(t)), int(round(t + bit))
            for i in range(i0, i1):
                samples[i] = lvl
            t += bit
    for i in range(3850, 4200):
        samples[i] = v32 + 3000
    if glitch:
        g_val = audio_checks.mix_pcm(0, 0, 15, 0, 24)
        mid = 1286 + int(round(51 * bit))
        samples = samples[:mid] + [g_val] * 200 + samples[mid:]
    return sr, tuple(samples)


def _synth_lfsr_bits(n, short_mode):
    """Deterministic binary pattern: lag-40 periodic (short) vs aperiodic (long)."""
    if short_mode:
        pat = [(i * 17 + 3) % 2 for i in range(40)]
        # Ensure non-trivial variance across the 40-sample period.
        pat[0] = 1
        pat[1] = 0
        return [pat[i % 40] for i in range(n)]
    state = 0x5A3D
    out = []
    for _ in range(n):
        bit = (state ^ (state >> 1)) & 1
        state = (state >> 1) | (bit << 14)
        out.append(state & 1)
    return out


def _synth_volumes(
    p1_scale=1.0,
    p12_linear=False,
    tri_linear=False,
    raw_scale=1.0,
    duty_override=None,
    short_broken=False,
    noise_stuck_15=False,
    tone3_period=48,
    gain=1.0,
    dc=0,
):
    """Build a synthetic 48 kHz volumes.nes render matching sound.s structure."""
    sr = audio_checks.SAMPLE_RATE
    f = audio_checks.SAMPLES_PER_FRAME
    total_frames = 2720
    samples = [0] * int(total_frames * f)
    base_scale = 32_767.0
    duties = (0.125, 0.25, 0.5, 0.75)

    def fill_wave(f0, f1, lo, hi, duty=0.5, period=48):
        s0, s1 = int(f0 * f), int(f1 * f)
        hi_n = max(1, int(round(period * duty)))
        for idx in range(s0, s1):
            samples[idx] = hi if ((idx - s0) % period) < hi_n else lo

    def fill_bits(f0, f1, lo, hi, bits):
        s0, s1 = int(f0 * f), int(f1 * f)
        for k, idx in enumerate(range(s0, s1)):
            samples[idx] = hi if bits[k % len(bits)] else lo

    def fill_const(f0, f1, val):
        s0, s1 = int(f0 * f), int(f1 * f)
        for idx in range(s0, s1):
            samples[idx] = val

    long_bits = _synth_lfsr_bits(int(5 * f), False)
    short_bits = _synth_lfsr_bits(int(5 * f), True)

    cur = 15.0
    for base_dmc in (0, 48, 96):
        held_tri = 8
        bg_init = int(round(audio_checks.tnd_out(15, 0, base_dmc) * base_scale))
        bg_held = int(round(audio_checks.tnd_out(held_tri, 0, base_dmc) * base_scale))
        # Tones 1-4: Pulse 1, 4 duties, vol 15..0 (4 frames each) + 8-frame gap.
        for d_idx, d in enumerate(duties):
            use_d = duty_override if (duty_override is not None and d_idx == 2) else d
            per = tone3_period if d_idx == 2 else 48
            for step in range(16):
                vol = 15 - step
                amp = audio_checks.pulse_out(vol, 0) * base_scale * p1_scale
                fill_wave(cur + step * 4, cur + (step + 1) * 4, bg_init, int(round(bg_init + amp)), use_d, per)
            fill_const(cur + 64, cur + 72, bg_init)
            cur += 72
        # Tones 5-8: Pulse 1+2 unison.
        for d_idx, d in enumerate(duties):
            for step in range(16):
                vol = 15 - step
                amp = (2.0 * audio_checks.pulse_out(vol, 0) if p12_linear else audio_checks.pulse_out(vol, vol)) * base_scale
                fill_wave(cur + step * 4, cur + (step + 1) * 4, bg_init, int(round(bg_init + amp)), d)
            fill_const(cur + 64, cur + 72, bg_init)
            cur += 72
        # Tone 9: Triangle (0..15).
        t_dmc = 0 if tri_linear else base_dmc
        t_lo = int(round(audio_checks.tnd_out(0, 0, t_dmc) * base_scale))
        t_hi = int(round(audio_checks.tnd_out(15, 0, t_dmc) * base_scale))
        fill_wave(cur, cur + 60, t_lo, t_hi, 0.5)
        fill_const(cur + 60, cur + 72, bg_held)
        cur += 72
        # Tones 10-11: Noise long & short LFSR.
        for n_idx in range(2):
            use_short = (n_idx == 1) and not short_broken
            bits = short_bits if use_short else long_bits
            for step in range(16):
                vol = 15 if (noise_stuck_15 and step < 15) else (15 - step)
                n_amp = (
                    audio_checks.tnd_out(held_tri, vol, base_dmc)
                    - audio_checks.tnd_out(held_tri, 0, base_dmc)
                ) * base_scale
                fill_bits(cur + step * 4, cur + (step + 1) * 4, bg_held, int(round(bg_held + n_amp)), bits)
            fill_const(cur + 64, cur + 72, bg_held)
            cur += 72
        # Tone 12: Raw $4011 +30.
        r_hi = int(round(
            bg_held
            + (
                audio_checks.tnd_out(held_tri, 0, base_dmc + 30)
                - audio_checks.tnd_out(held_tri, 0, base_dmc)
            ) * base_scale * raw_scale
        ))
        fill_wave(cur, cur + 60, bg_held, r_hi, 0.5)
        fill_const(cur + 60, cur + 88, bg_held)
        cur += 88
    if gain != 1.0 or dc != 0:
        samples = [int(round(x * gain + dc)) for x in samples]
    return sr, tuple(samples)


class AudioExpectedFile(unittest.TestCase):
    def test_audio_file_is_sorted_and_well_formed(self):
        entries = audio_checks.load_expected()
        self.assertTrue(entries, "tests/expected/audio.txt is empty")
        rels = [rel for rel, _, _ in entries]
        self.assertEqual(rels, sorted(rels), "tests/expected/audio.txt must be sorted")
        for rel, outcome, rule in entries:
            with self.subTest(rom=rel):
                self.assertIn(rel, audio_checks.CHECKS, f"{rel}: missing check function")
                self.assertIn(outcome, ("pass", "fail"), f"{rel}: bad outcome {outcome!r}")
                self.assertTrue(rule.strip(), f"{rel}: missing documented rule")


class AudioCheckerMutations(unittest.TestCase):
    """Verify every audio checker passes good audio and fails corrupted audio."""

    def test_buffer_retained_rejects_bad_renders(self):
        self.assertEqual(audio_checks.check_buffer_retained_samples(*_synth_buffer_retained()), "pass")
        self.assertTrue(audio_checks.check_buffer_retained_samples(*_synth_buffer_retained(pulses=0)).startswith("fail"))
        self.assertTrue(audio_checks.check_buffer_retained_samples(*_synth_buffer_retained(pulses=8)).startswith("fail"))
        self.assertTrue(audio_checks.check_buffer_retained_samples(*_synth_buffer_retained(stretch=1.5)).startswith("fail"))
        # Rate 1 (380 cyc/bit instead of 428 cyc/bit)
        self.assertTrue(audio_checks.check_buffer_retained_samples(*_synth_buffer_retained(stretch=380 / 428)).startswith("fail"))
        # MSB-first shift (32->30 instead of 32->34)
        self.assertTrue(audio_checks.check_buffer_retained_samples(*_synth_buffer_retained(hi_dmc=30)).startswith("fail"))
        self.assertTrue(audio_checks.check_buffer_retained_samples(*_synth_buffer_retained(marker=False)).startswith("fail"))
        # Review counter-examples: troughs drop to 30; pulses too early / too late
        self.assertTrue(audio_checks.check_buffer_retained_samples(*_synth_buffer_retained(trough_dmc=30)).startswith("fail"))
        self.assertTrue(audio_checks.check_buffer_retained_samples(*_synth_buffer_retained(start_at=300.0)).startswith("fail"))
        self.assertTrue(audio_checks.check_buffer_retained_samples(*_synth_buffer_retained(start_at=2200.0)).startswith("fail"))

    def test_latency_rejects_bad_renders(self):
        self.assertEqual(audio_checks.check_latency_samples(*_synth_latency()), "pass")
        # Constant latency (timer reset on enable)
        self.assertTrue(audio_checks.check_latency_samples(*_synth_latency(latencies=(50, 50, 50, 50))).startswith("fail"))
        # Off global 8-bit grid
        self.assertTrue(audio_checks.check_latency_samples(*_synth_latency(latencies=(83, 55, 99, 60))).startswith("fail"))
        # Muted DMC inside pedestals
        self.assertTrue(audio_checks.check_latency_samples(*_synth_latency(muted=True)).startswith("fail"))
        # Missing one pedestal
        self.assertTrue(audio_checks.check_latency_samples(*_synth_latency(num_peds=3)).startswith("fail"))
        # Review counter-examples: 1-sample spike, stuck at 38, pedestal at dmc=34
        self.assertTrue(audio_checks.check_latency_samples(*_synth_latency(spike_only=True)).startswith("fail"))
        self.assertTrue(audio_checks.check_latency_samples(*_synth_latency(stuck_hi=True)).startswith("fail"))
        self.assertTrue(audio_checks.check_latency_samples(*_synth_latency(ped_dmc=34)).startswith("fail"))

    def test_status_rejects_bad_renders(self):
        for label in ("status", "status_irq"):
            with self.subTest(label=label):
                self.assertEqual(audio_checks.check_status_common_samples(*_synth_status(), label), "pass")
                # Flag/IRQ cleared late (1 bit / 1 byte / after playback finished)
                self.assertTrue(audio_checks.check_status_common_samples(*_synth_status(before=120, after=15), label).startswith("fail"))
                self.assertTrue(audio_checks.check_status_common_samples(*_synth_status(before=127, after=8), label).startswith("fail"))
                self.assertTrue(audio_checks.check_status_common_samples(*_synth_status(before=135, after=0), label).startswith("fail"))
                # Flag/IRQ cleared 1 byte too early (after=24)
                self.assertTrue(audio_checks.check_status_common_samples(*_synth_status(before=111, after=24), label).startswith("fail"))
                # No drop at all / truncated sample
                self.assertTrue(audio_checks.check_status_common_samples(*_synth_status(drop=False), label).startswith("fail"))
                self.assertTrue(audio_checks.check_status_common_samples(*_synth_status(before=99, after=16), label).startswith("fail"))
                # Review counter-examples: mid-sample glitch, non-zero trailing level
                self.assertTrue(audio_checks.check_status_common_samples(*_synth_status(glitch=True), label).startswith("fail"))
                self.assertTrue(audio_checks.check_status_common_samples(*_synth_status(trail_dmc=10), label).startswith("fail"))

    def test_volumes_rejects_bad_renders_and_is_dc_gain_invariant(self):
        self.assertEqual(audio_checks.check_volumes_samples(*_synth_volumes()), "pass")
        # Valid DC offset + gain scaling (including collision with mix_pcm(0,0,15,0,0)=8074).
        self.assertEqual(audio_checks.check_volumes_samples(*_synth_volumes(gain=0.5, dc=2000)), "pass")
        self.assertEqual(audio_checks.check_volumes_samples(*_synth_volumes(gain=0.5, dc=5754)), "pass")
        # Wrong renders
        self.assertTrue(audio_checks.check_volumes_samples(*_synth_volumes(p1_scale=0.0)).startswith("fail"))
        self.assertTrue(audio_checks.check_volumes_samples(*_synth_volumes(p12_linear=True)).startswith("fail"))
        self.assertTrue(audio_checks.check_volumes_samples(*_synth_volumes(tri_linear=True)).startswith("fail"))
        self.assertTrue(audio_checks.check_volumes_samples(*_synth_volumes(raw_scale=0.5)).startswith("fail"))
        self.assertTrue(audio_checks.check_volumes_samples(*_synth_volumes(duty_override=0.25)).startswith("fail"))
        # Review counter-examples: short LFSR broken, noise vol stuck, tone 3 at 500 Hz
        self.assertTrue(audio_checks.check_volumes_samples(*_synth_volumes(short_broken=True)).startswith("fail"))
        self.assertTrue(audio_checks.check_volumes_samples(*_synth_volumes(noise_stuck_15=True)).startswith("fail"))
        self.assertTrue(audio_checks.check_volumes_samples(*_synth_volumes(tone3_period=96)).startswith("fail"))


def _mutate_real_buffer_retained(self, sr, s):
    base = s[600]
    tri = audio_checks.infer_tri_for_dmc(base, 32)
    marker = audio_checks.find_marker_beep(s, base)
    ref = {d: audio_checks.mix_pcm(0, 0, tri, 0, d) for d in (30, 32, 34)}
    hi_idx = [i for i in range(200, marker) if s[i] >= base + (ref[34] - ref[32]) * 0.6]
    self.assertEqual(audio_checks.check_buffer_retained_samples(sr, s), "pass")
    # Muted
    muted = tuple(base if 200 <= i < marker else s[i] for i in range(len(s)))
    self.assertTrue(audio_checks.check_buffer_retained_samples(sr, muted).startswith("fail"))
    # Troughs & post-pulse drop to dmc=30
    trough30 = tuple(ref[30] if (hi_idx[0] <= i < marker - 5 and s[i] <= base + 50) else s[i] for i in range(len(s)))
    self.assertTrue(audio_checks.check_buffer_retained_samples(sr, trough30).startswith("fail"))
    # Pulses moved early (sample 300) and late (sample 2200)
    span = hi_idx[-1] - hi_idx[0] + 1
    for dest in (300, 2200):
        moved = list(muted)
        moved[dest:dest + span] = s[hi_idx[0]:hi_idx[0] + span]
        self.assertTrue(audio_checks.check_buffer_retained_samples(sr, tuple(moved)).startswith("fail"))


def _mutate_real_latency(self, sr, s):
    base = s[600]
    tri = audio_checks.infer_tri_for_dmc(base, 32)
    marker = audio_checks.find_marker_beep(s, base)
    ref = {d: audio_checks.mix_pcm(0, 0, tri, 0, d) for d in (32, 34, 36, 38)}
    peds = audio_checks._find_pedestals(s, 200, marker, ref[32], ref[36])
    mid = (ref[36] + ref[38]) * 0.5
    fbs = [(s0, s1, next(i for i in range(s0 + 2, s1) if s[i] >= mid)) for s0, s1 in peds]
    self.assertEqual(audio_checks.check_latency_samples(sr, s), "pass")
    # Pedestal 2 muted inside
    muted = tuple(base if 1560 <= i < 1622 else s[i] for i in range(len(s)))
    self.assertTrue(audio_checks.check_latency_samples(sr, muted).startswith("fail"))
    # 1-sample spike at hit
    w_spike = list(s)
    for s0, s1, hit in fbs:
        for i in range(s0 + 1, s1 - 1):
            w_spike[i] = ref[38] if i == hit else ref[36]
    self.assertTrue(audio_checks.check_latency_samples(sr, tuple(w_spike)).startswith("fail"))
    # Stuck at 38
    w_stuck = list(s)
    for s0, s1, hit in fbs:
        for i in range(s0 + 1, s1 - 1):
            w_stuck[i] = ref[38] if i >= hit else ref[36]
    self.assertTrue(audio_checks.check_latency_samples(sr, tuple(w_stuck)).startswith("fail"))
    # Pedestal at dmc=34 instead of 36
    w_ped34 = list(s)
    for s0, _s1, hit in fbs:
        for i in range(s0 + 1, hit):
            w_ped34[i] = ref[34]
    self.assertTrue(audio_checks.check_latency_samples(sr, tuple(w_ped34)).startswith("fail"))


def _mutate_real_status(self, sr, s, label):
    base = s[600]
    tri = audio_checks.infer_tri_for_dmc(base, 32)
    marker = audio_checks.find_marker_beep(s, base)
    ref = {d: audio_checks.mix_pcm(0, 0, tri, 0, d) for d in (0, 2, 10, 24, 32, 34)}
    drop = next(i for i in range(600, marker) if s[i] < (ref[2] + ref[32]) * 0.5)
    start = next(i for i in range(600, drop) if s[i] >= (ref[32] + ref[34]) * 0.5)
    bseq = audio_checks.extract_plateaus(s, start, drop, {32: ref[32], 34: ref[34]}, tol=30)
    aseq = audio_checks.extract_plateaus(s, drop, marker, {0: ref[0], 2: ref[2]}, tol=30)
    self.assertEqual(audio_checks.check_status_common_samples(sr, s, label), "pass")
    # Flat after drop / no drop
    flat_after = tuple(s[drop] if drop <= i < 3000 else s[i] for i in range(len(s)))
    self.assertTrue(audio_checks.check_status_common_samples(sr, flat_after, label).startswith("fail"))
    no_drop = tuple(base if drop - 2 <= i < 3000 else s[i] for i in range(len(s)))
    self.assertTrue(audio_checks.check_status_common_samples(sr, no_drop, label).startswith("fail"))
    # 200-sample glitch to dmc=24 inserted between bit 50 and bit 51
    mid_idx = bseq[51][1]
    w_glitch = s[:mid_idx] + (ref[24],) * 200 + s[mid_idx:]
    self.assertTrue(audio_checks.check_status_common_samples(sr, w_glitch, label).startswith("fail"))
    # After bit 134, DAC jumps to dmc=10 instead of holding dmc=0
    w_no_trail = list(s)
    for i in range(aseq[-1][1], marker - 1):
        w_no_trail[i] = ref[10]
    self.assertTrue(audio_checks.check_status_common_samples(sr, tuple(w_no_trail), label).startswith("fail"))


def _mutate_real_volumes(self, sr, s):
    self.assertEqual(audio_checks.check_volumes_samples(sr, s), "pass")
    # Valid DC+gain shift that previously collided with tri=15 (8074).
    for gain, dc in ((0.5, 2000), (0.5, 5754), (0.6, 4000)):
        shifted = tuple(int(round(x * gain + dc)) for x in s)
        self.assertEqual(audio_checks.check_volumes_samples(sr, shifted), "pass")
    f = audio_checks.SAMPLES_PER_FRAME
    tone_blocks = [(a, b) for a, b in audio_checks._find_volume_blocks(s) if (b - a) >= 20]
    # Short LFSR broken (replace Tone 11 with Tone 10 long LFSR)
    w_noshort = list(s)
    for p_idx in range(3):
        grp = tone_blocks[p_idx * 12:(p_idx + 1) * 12]
        s0, s1 = int(grp[9][0] * f), int(grp[9][1] * f)
        d0, d1 = int(grp[10][0] * f), int(grp[10][1] * f)
        n = min(s1 - s0, d1 - d0)
        w_noshort[d0:d0 + n] = s[s0:s0 + n]
    self.assertTrue(audio_checks.check_volumes_samples(sr, tuple(w_noshort)).startswith("fail"))
    # Noise volume stuck at 15 for steps 15..1
    w_nvol = list(s)
    for p_idx in range(3):
        grp = tone_blocks[p_idx * 12:(p_idx + 1) * 12]
        for idx in (9, 10):
            b0 = grp[idx][0]
            pat = s[int((b0 + 1) * f):int((b0 + 4) * f)]
            for step in range(1, 15):
                da, db = int((b0 + step * 4) * f), int((b0 + (step + 1) * 4) * f)
                for i in range(da, db):
                    w_nvol[i] = pat[(i - da) % len(pat)]
    self.assertTrue(audio_checks.check_volumes_samples(sr, tuple(w_nvol)).startswith("fail"))
    # Tone 3 at 500 Hz instead of 1000 Hz
    w_freq = list(s)
    for p_idx in range(3):
        b0 = tone_blocks[p_idx * 12 + 2][0]
        for step in range(15):
            a, b = int((b0 + step * 4) * f), int((b0 + (step + 1) * 4) * f)
            for i in range(a, b):
                w_freq[i] = s[a + (i - a) // 2]
    self.assertTrue(audio_checks.check_volumes_samples(sr, tuple(w_freq)).startswith("fail"))


class AudioRoms(unittest.TestCase):
    def test_all_audio_checks_and_real_mutations(self):
        roms = find_roms()
        if roms is None:
            self.skipTest("RATNES_ROMS / roms/nes-test-roms not present")
        entries = dict((rel, want) for rel, want, _rule in audio_checks.load_expected())
        renders = {}
        for rel in ("dmc_tests/buffer_retained.nes", "dmc_tests/latency.nes", "dmc_tests/status.nes", "dmc_tests/status_irq.nes"):
            path = os.path.join(roms, rel)
            if not os.path.isfile(path):
                self.skipTest(f"missing {path}")
            res, err = audio_checks.render_wav(path, frames=12)
            self.assertIsNone(err, f"{rel}: render failed: {err}")
            renders[rel] = res
        vol_path = os.path.join(roms, "volume_tests/volumes.nes")
        if not os.path.isfile(vol_path):
            self.skipTest(f"missing {vol_path}")
        res, err = audio_checks.render_wav(vol_path, movie_lines=audio_checks._volumes_movie_lines())
        self.assertIsNone(err, f"volume_tests/volumes.nes: render failed: {err}")
        renders["volume_tests/volumes.nes"] = res

        self.assertEqual(entries["dmc_tests/buffer_retained.nes"], "pass")
        _mutate_real_buffer_retained(self, *renders["dmc_tests/buffer_retained.nes"])
        self.assertEqual(entries["dmc_tests/latency.nes"], "pass")
        _mutate_real_latency(self, *renders["dmc_tests/latency.nes"])
        self.assertEqual(entries["dmc_tests/status.nes"], "pass")
        _mutate_real_status(self, *renders["dmc_tests/status.nes"], "status")
        self.assertEqual(entries["dmc_tests/status_irq.nes"], "pass")
        _mutate_real_status(self, *renders["dmc_tests/status_irq.nes"], "status_irq")
        self.assertEqual(entries["volume_tests/volumes.nes"], "pass")
        _mutate_real_volumes(self, *renders["volume_tests/volumes.nes"])


if __name__ == "__main__":
    unittest.main()
