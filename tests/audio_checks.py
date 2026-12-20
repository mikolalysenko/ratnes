"""Audio-property checks for nes-test-roms judged by ear or waveform.

Every rule checked here comes from the ROM's own documentation, assembly
source, or disassembly in nes-test-roms and the NESdev wiki pages it relies on
(https://www.nesdev.org/wiki/APU_DMC, https://www.nesdev.org/wiki/APU_Mixer),
never from another emulator. Results are ratcheted in
`tests/expected/audio.txt` as `path<TAB>outcome<TAB>rule`.
"""
import os
import struct
import subprocess
import tempfile
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPECTED_PATH = os.path.join(ROOT, "tests", "expected", "audio.txt")
DEFAULT_WALL_TIMEOUT = 300

SAMPLE_RATE = 48_000
NTSC_CPU_HZ = 39_375_000.0 / 22.0
NTSC_FRAME_HZ = NTSC_CPU_HZ / (341.0 * 262.0 / 3.0 - 0.5)
SAMPLES_PER_FRAME = SAMPLE_RATE / NTSC_FRAME_HZ

# https://www.nesdev.org/wiki/APU_DMC — rate index 0 on NTSC is 428 CPU cycles per bit.
DMC_RATE0_CYCLES = 428
SAMPLES_PER_BIT = DMC_RATE0_CYCLES * SAMPLE_RATE / NTSC_CPU_HZ
SAMPLES_PER_BYTE = 8.0 * SAMPLES_PER_BIT

# $E104 delay(A) in dmc_tests/*.nes: 179 * A - 1 + 12 (JSR+RTS) CPU cycles.
# $E0EE calls delay($FA) = 44,761 CPU cycles (~1200.45 samples at 48 kHz).
DMC_PRE_DELAY_SAMPLES = (179 * 0xFA - 1 + 12) * SAMPLE_RATE / NTSC_CPU_HZ
# latency.nes $E12E calls delay($16) = 3,949 cycles (+STA $4015/DMA ~3,971 cycles).
DMC_PEDESTAL_SAMPLES = (179 * 0x16 - 1 + 12 + 22) * SAMPLE_RATE / NTSC_CPU_HZ

MIX_SCALE = 1_000_000
TND_A = 8227
TND_B = 12241
TND_C = 22638
TND_ABC = TND_A * TND_B * TND_C


def ratnes_bin():
    return os.environ.get("RATNES", "build/ratnes-dev")


def pulse_out(pulse1, pulse2):
    """Non-linear pulse mixer output in [0, 1]. https://www.nesdev.org/wiki/APU_Mixer"""
    s = pulse1 + pulse2
    if s == 0:
        return 0.0
    return 95.88 / ((8128.0 / s) + 100.0)


def tnd_out(triangle, noise, dmc):
    """Non-linear TND mixer output in [0, 1]. https://www.nesdev.org/wiki/APU_Mixer"""
    denom = triangle / 8227.0 + noise / 12241.0 + dmc / 22638.0
    if denom == 0.0:
        return 0.0
    return 159.79 / (1.0 / denom + 100.0)


def mix_pcm(pulse1, pulse2, triangle, noise, dmc):
    """Exact integer 16-bit PCM matching src/wav.rt and NESdev APU_Mixer."""
    ps = pulse1 + pulse2
    po = 0 if ps == 0 else (9588 * ps * MIX_SCALE) // (812_800 + 10_000 * ps)
    tn = (
        triangle * (TND_B * TND_C)
        + noise * (TND_A * TND_C)
        + dmc * (TND_A * TND_B)
    )
    to = 0 if tn == 0 else (15_979 * tn * MIX_SCALE) // (100 * TND_ABC + 10_000 * tn)
    return min(32_767, ((po + to) * 32_767) // MIX_SCALE)


def read_wav(path):
    """Read a mono 16-bit PCM WAV file and return (sample_rate, tuple_of_i16)."""
    with wave.open(path, "rb") as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError(
                f"unexpected WAV format: ch={w.getnchannels()} width={w.getsampwidth()}"
            )
        sr = w.getframerate()
        n = w.getnframes()
        raw = w.readframes(n)
    return sr, struct.unpack(f"<{n}h", raw)


def render_wav(rom_path, frames=None, movie_lines=None, wall_timeout=DEFAULT_WALL_TIMEOUT):
    """Render `rom_path` to 48 kHz mono PCM via `ratnes run --wav`."""
    with tempfile.TemporaryDirectory() as td:
        wav_path = os.path.join(td, "out.wav")
        args = [ratnes_bin(), "run", rom_path, "--wav", wav_path]
        if movie_lines is not None:
            mov_path = os.path.join(td, "in.fm2")
            with open(mov_path, "w", encoding="utf-8") as f:
                f.write("\n".join(movie_lines) + "\n")
            args.extend(["--movie", mov_path, "--force"])
        if frames is not None:
            args.extend(["--frames", str(frames)])
        done = subprocess.run(args, capture_output=True, timeout=wall_timeout)
        if done.returncode < 0:
            return None, "crash"
        if done.returncode != 0:
            return None, f"error rc={done.returncode}"
        return read_wav(wav_path), None


def infer_tri_for_dmc(level, dmc, max_err=40):
    """Infer held triangle DAC value (0..15) matching `level` at the given `dmc`."""
    best_t = min(range(16), key=lambda t: abs(mix_pcm(0, 0, t, 0, dmc) - level))
    if abs(mix_pcm(0, 0, best_t, 0, dmc) - level) > max_err:
        return None
    return best_t


def find_marker_beep(samples, base_val, start=100, min_jump=1000):
    """Locate the pulse-1 marker beep at the end of a dmc_tests ROM."""
    for i in range(start, len(samples)):
        if samples[i] > base_val + min_jump:
            return i
    return None


def extract_plateaus(samples, start, end, ref_levels, tol=25):
    """Collapse samples within `tol` of `ref_levels` ({label: pcm}) into runs.

    Returns list of `(label, first_sample_index, length_in_samples)`.
    Single-sample boxcar averages across edges that fall outside `tol` of every
    reference level are skipped.
    """
    seq = []
    labels = list(ref_levels.keys())
    for i in range(start, end):
        v = samples[i]
        best = min(labels, key=lambda k: abs(ref_levels[k] - v))
        if abs(ref_levels[best] - v) <= tol:
            if not seq or seq[-1][0] != best:
                seq.append([best, i, 1])
            else:
                seq[-1][2] += 1
    return [(k, idx, ln) for k, idx, ln in seq]


def _check_plateaus_contiguous(seq, start, end, max_gap=2):
    """Verify plateaus cover [start, end) with at most `max_gap` edge samples."""
    if not seq:
        return "empty plateau sequence"
    if seq[0][1] - start > max_gap:
        return f"leading gap of {seq[0][1] - start} samples before first plateau"
    for k in range(len(seq) - 1):
        prev_end = seq[k][1] + seq[k][2]
        gap = seq[k + 1][1] - prev_end
        if gap > max_gap:
            return f"gap of {gap} out-of-tolerance samples at sample {prev_end}"
    tail_end = seq[-1][1] + seq[-1][2]
    if end - tail_end > max_gap:
        return f"trailing gap of {end - tail_end} samples after last plateau"
    return None


def _check_span_near(samples, start, end, ref_val, tol, label):
    """Verify every sample in [start, end) lies within `tol` of `ref_val`."""
    for i in range(start, end):
        if abs(samples[i] - ref_val) > tol:
            return f"{label} drifted at sample {i}: {samples[i]} != {ref_val} (tol={tol})"
    return None


def check_buffer_retained_samples(sr, samples):
    """dmc_tests/buffer_retained.nes (disassembly $E0C0-$E14B, sample $E040=$55):

    Sets $4011=$20 (32), delays #$FA ($E0EE: 44,761 cyc ~= 1,200.45 samples),
    then enables DMC ($4015=$10, rate 0 = 428 cyc/bit, 17-byte $55 sample) and
    disables it 6 cycles later ($4015=$00). Per NESdev APU_DMC, DMA fetches
    byte 0 into the sample buffer within 3-4 cycles and disabling clears only
    bytes_remaining, NOT the sample buffer — so exactly 1 byte (8 alternating
    1/0 bits = 4 upward +2 pulses from dmc=32 to dmc=34) plays starting [1, 9]
    bit periods after $4015=$10, with dmc=32 held before, between, and after
    until the pulse-1 marker beep.
    """
    if sr != SAMPLE_RATE or len(samples) < 3000:
        return f"fail unexpected wav sr={sr} len={len(samples)}"
    base_val = samples[600]
    tri = infer_tri_for_dmc(base_val, 32)
    if tri is None:
        return f"fail unexpected baseline={base_val} (does not match dmc=32)"
    marker = find_marker_beep(samples, base_val)
    if marker is None:
        return "fail missing marker beep"
    ref = {d: mix_pcm(0, 0, tri, 0, d) for d in (30, 32, 34, 36)}
    hi = ref[34]
    amp_want = hi - ref[32]
    # Find upward excursions matching dmc=32 -> 34 between init and marker beep.
    pulses = []
    i = 200
    while i < marker:
        if samples[i] >= base_val + amp_want * 0.6:
            p_start = i
            while i < marker and samples[i] >= base_val + amp_want * 0.6:
                i += 1
            p_end = i
            peak = max(samples[p_start:p_end])
            if abs((peak - base_val) - amp_want) > 35:
                return f"fail pulse amplitude {peak - base_val} != expected {amp_want}"
            pulses.append((p_start, p_end - p_start))
        else:
            i += 1
    if len(pulses) != 4:
        return f"fail expected 4 upward pulses (1 byte of $55), got {len(pulses)}"
    # Timing window: $E0EE #$FA delay + [1, 9] bit periods per APU_DMC.
    earliest = DMC_PRE_DELAY_SAMPLES + SAMPLES_PER_BIT - 3.0
    latest = DMC_PRE_DELAY_SAMPLES + 5.0 + 9.0 * SAMPLES_PER_BIT + 3.0
    if not (earliest <= pulses[0][0] <= latest):
        return (
            f"fail first pulse at {pulses[0][0]} outside "
            f"[{earliest:.1f}, {latest:.1f}]"
        )
    bit_s = SAMPLES_PER_BIT
    for idx, (_s, width) in enumerate(pulses):
        if not (bit_s - 2.0 <= width <= bit_s + 2.0):
            return f"fail pulse {idx} width={width} outside [{bit_s - 2:.1f}, {bit_s + 2:.1f}]"
    for idx in range(1, len(pulses)):
        gap = pulses[idx][0] - pulses[idx - 1][0]
        if not (2 * bit_s - 2.5 <= gap <= 2 * bit_s + 2.5):
            return f"fail pulse gap {idx}={gap} outside [{2 * bit_s - 2.5:.1f}, {2 * bit_s + 2.5:.1f}]"
    # Verify baseline, inter-pulse troughs, and post-pulse span stay at dmc=32.
    err = _check_span_near(samples, 200, pulses[0][0] - 1, ref[32], 30, "pre-pulse baseline")
    if err:
        return f"fail {err}"
    for idx in range(len(pulses) - 1):
        t0 = pulses[idx][0] + pulses[idx][1] + 1
        t1 = pulses[idx + 1][0] - 1
        err = _check_span_near(samples, t0, t1, ref[32], 30, f"trough {idx}")
        if err:
            return f"fail {err}"
    last_end = pulses[-1][0] + pulses[-1][1]
    err = _check_span_near(samples, last_end + 2, marker - 2, ref[32], 30, "post-pulse baseline")
    if err:
        return f"fail {err}"
    return "pass"


def _find_pedestals(samples, start, end, low_ref, high_ref):
    mid = (low_ref + high_ref) * 0.5
    peds = []
    i = start
    while i < end:
        if samples[i] >= mid:
            s0 = i
            while i < end and samples[i] >= mid:
                i += 1
            if i - s0 >= 60:
                peds.append((s0, i))
        else:
            i += 1
    return peds


def _check_latency_pedestal(samples, idx, s0, s1, ref):
    """Verify pedestal height (dmc=36), duration, latency, and post-hit $55 oscillation."""
    width = s1 - s0
    if not (DMC_PEDESTAL_SAMPLES - 3.5 <= width <= DMC_PEDESTAL_SAMPLES + 3.5):
        return None, (
            f"fail pedestal {idx} width={width} outside "
            f"[{DMC_PEDESTAL_SAMPLES - 3.5:.1f}, {DMC_PEDESTAL_SAMPLES + 3.5:.1f}]"
        )
    mid_36_38 = (ref[36] + ref[38]) * 0.5
    hit = None
    for i in range(s0 + 2, s1):
        if samples[i] >= mid_36_38:
            hit = i
            break
    if hit is None:
        return None, f"fail pedestal {idx} missing first +2 bit (36->38)"
    err = _check_span_near(samples, s0 + 2, hit - 1, ref[36], 30, f"pedestal {idx} pre-bit")
    if err:
        return None, f"fail {err}"
    lat = hit - s0
    lo_lat = SAMPLES_PER_BIT - 1.5
    hi_lat = 9.0 * SAMPLES_PER_BIT + 1.5
    if not (lo_lat <= lat <= hi_lat):
        return None, f"fail pedestal {idx} latency={lat} outside [{lo_lat:.1f}, {hi_lat:.1f}]"
    # Verify post-hit $55 oscillation between dmc=38 and dmc=36 at 428 cyc/bit.
    end_pos = s1 - 1
    peak = max(samples[hit:end_pos])
    if abs(peak - ref[38]) > 30:
        return None, f"fail pedestal {idx} peak={peak} != ref[38]={ref[38]}"
    plats = extract_plateaus(samples, hit, end_pos, {36: ref[36], 38: ref[38]}, tol=30)
    cerr = _check_plateaus_contiguous(plats, hit, end_pos, max_gap=2)
    if cerr:
        return None, f"fail pedestal {idx} post-hit: {cerr}"
    if plats[0][0] != 38:
        return None, f"fail pedestal {idx} first post-hit plateau={plats[0][0]}, expected 38"
    for k in range(1, len(plats)):
        want = 38 if (k % 2 == 0) else 36
        if plats[k][0] != want:
            return None, f"fail pedestal {idx} plateau {k}={plats[k][0]}, expected {want}"
    if (end_pos - hit) >= 2 * SAMPLES_PER_BIT and len(plats) < 2:
        return None, f"fail pedestal {idx} did not oscillate after first +2 bit"
    for k, (_lvl, _pos, plen) in enumerate(plats):
        if k < len(plats) - 1:
            if not (SAMPLES_PER_BIT - 2.0 <= plen <= SAMPLES_PER_BIT + 2.0):
                return None, f"fail pedestal {idx} bit {k} len={plen} outside 428 cyc/bit"
        elif plen > SAMPLES_PER_BIT + 2.0:
            return None, f"fail pedestal {idx} trailing bit len={plen} too long (stuck?)"
    if len(plats) == 1 and (end_pos - hit) >= 4 and plats[0][2] < end_pos - hit - 3:
        return None, f"fail pedestal {idx} post-hit pulse too short (spike?)"
    return hit, None


def check_latency_samples(sr, samples):
    """dmc_tests/latency.nes (disassembly $E0C0-$E146, sample $E040=$55):

    Loops 4 times: raises $4011 from $20 (32) to $24 (36), enables DMC
    ($4015=$10, rate 0 = 428 cyc/bit), holds #$16 (~3,971 cyc = 106.5 samples),
    then drops $4011 back to $20 and disables DMC ($4015=$00). Per NESdev
    APU_DMC, the output unit's 8-bit timer runs continuously (period 8*428 =
    3,424 cycles = 91.83 samples at 48 kHz), so on each pedestal the first +2
    bit (36 -> 38) arrives within [1, 9] bit periods, oscillates 38 <-> 36 at
    428 cyc/bit, and stays phase-locked modulo 1 byte with non-constant latency.
    """
    if sr != SAMPLE_RATE or len(samples) < 4000:
        return f"fail unexpected wav sr={sr} len={len(samples)}"
    base_val = samples[600]
    tri = infer_tri_for_dmc(base_val, 32)
    if tri is None:
        return f"fail unexpected baseline={base_val} (does not match dmc=32)"
    marker = find_marker_beep(samples, base_val)
    if marker is None:
        return "fail missing marker beep"
    ref = {d: mix_pcm(0, 0, tri, 0, d) for d in (30, 32, 34, 36, 38)}
    peds = _find_pedestals(samples, 200, marker, ref[32], ref[36])
    if len(peds) != 4:
        return f"fail expected 4 pedestals of dmc=36, got {len(peds)}"
    first_bits = []
    latencies = []
    for idx, (s0, s1) in enumerate(peds):
        hit, err = _check_latency_pedestal(samples, idx, s0, s1, ref)
        if err:
            return err
        first_bits.append(hit)
        latencies.append(hit - s0)
    if len(set(latencies)) < 2:
        return f"fail latencies are constant {latencies} (timer reset on enable)"
    anchor = first_bits[0]
    for idx, fb in enumerate(first_bits[1:], 1):
        delta = fb - anchor
        nearest = round(delta / SAMPLES_PER_BYTE) * SAMPLES_PER_BYTE
        if abs(delta - nearest) > 2.0:
            return (
                f"fail pedestal {idx} first bit {fb} off global 8-bit grid "
                f"(delta={delta}, nearest={nearest:.2f})"
            )
    return "pass"


def check_status_common_samples(sr, samples, label):
    """dmc_tests/status.nes and status_irq.nes (disassembly $E0C0-$E154):

    Plays a 17-byte ($4013=$01) $55 sample (136 bits at rate 0 = 428 cyc/bit)
    starting from $4011=$20 (32). At bit 119 (end of byte 14), byte 15 moves
    into the shift register and byte 16 (the 17th byte) is fetched into the
    sample buffer, clearing bytes_remaining to 0: $4015 bit 4 clears (status.nes)
    or DMC IRQ fires (status_irq.nes), and the ROM writes $4011=$00 within <1
    sample. Thus 119 bits (0..118) play at dmc=32/34 before the drop and 16
    visible bits (119..134) plus trailing bit 135 play at dmc=0/2 after the
    drop (68 ones + 68 zeros = 136 bits total) before the marker beep.
    """
    if sr != SAMPLE_RATE or len(samples) < 4000:
        return f"fail {label}: unexpected wav sr={sr} len={len(samples)}"
    base_val = samples[600]
    tri = infer_tri_for_dmc(base_val, 32)
    if tri is None:
        return f"fail {label}: unexpected baseline={base_val} (does not match dmc=32)"
    marker = find_marker_beep(samples, base_val)
    if marker is None:
        return f"fail {label}: missing marker beep"
    ref = {d: mix_pcm(0, 0, tri, 0, d) for d in (0, 2, 32, 34)}
    drop_thr = (ref[2] + ref[32]) * 0.5
    drop = None
    for i in range(600, marker):
        if samples[i] < drop_thr:
            drop = i
            break
    if drop is None:
        return f"fail {label}: missing drop from dmc=32 to dmc=0"
    # Start at the first +2 (dmc=34) sample (bit 0 of byte 0).
    start = None
    mid_32_34 = (ref[32] + ref[34]) * 0.5
    for i in range(600, drop):
        if samples[i] >= mid_32_34:
            start = i
            break
    if start is None:
        return f"fail {label}: no DMC oscillation before drop"
    # Byte 14's last bit (bit 119, -2) triggers byte 16 DMA -> bytes_remaining=0
    # -> $4011=0 executes within ~12-20 cycles (<1 sample) of bit 119:
    #   before drop: bits 0..118   = 119 plateaus (60 x dmc=34, 59 x dmc=32)
    #   after  drop: bits 119..134 =  16 plateaus (8 x dmc=0, 8 x dmc=2)
    #   final held : bit 135       = trailing dmc=0 returning to rest
    # Total: 68 ones + 68 zeros = 136 bits (17 bytes of $55).
    before_seq = extract_plateaus(samples, start, drop, {32: ref[32], 34: ref[34]}, tol=30)
    after_seq = extract_plateaus(samples, drop, marker, {0: ref[0], 2: ref[2]}, tol=30)
    if not before_seq or before_seq[0][0] != 34:
        return f"fail {label}: before_seq must start at dmc=34"
    if not after_seq or after_seq[0][0] != 0:
        return f"fail {label}: after_seq must start at dmc=0"
    if after_seq[-1][0] != 0 or after_seq[-1][2] < 500:
        return f"fail {label}: missing trailing held dmc=0 silence after bit 134"
    cerr = _check_plateaus_contiguous(before_seq, start, drop, max_gap=2)
    if cerr:
        return f"fail {label}: before drop: {cerr}"
    # after_seq ends where $E0FE restores $4011=$20 (32) before the marker beep.
    tail_end = after_seq[-1][1] + after_seq[-1][2]
    cerr = _check_plateaus_contiguous(after_seq, drop, tail_end, max_gap=2)
    if cerr:
        return f"fail {label}: after drop: {cerr}"
    err = _check_span_near(samples, tail_end + 2, marker - 2, ref[32], 30, "post-restore baseline")
    if err:
        return f"fail {label}: {err}"
    after_bits = after_seq[:-1]
    n_before = len(before_seq)
    n_after = len(after_bits)
    total = n_before + n_after + 1  # +1 for trailing bit 135 merged into held 0
    if n_before != 119 or n_after != 16 or total != 136:
        return (
            f"fail {label}: expected before=119 after=16 (+1 trailing = 136 bits), "
            f"got before={n_before} after={n_after} total={total}"
        )
    # Verify bit period on both halves matches 428 CPU cycles/bit.
    for half_name, seq in (("before", before_seq), ("after", after_bits)):
        for idx, (_lvl, _pos, ln) in enumerate(seq):
            if not (SAMPLES_PER_BIT - 2.0 <= ln <= SAMPLES_PER_BIT + 2.0):
                return (
                    f"fail {label}: {half_name} bit {idx} len={ln} "
                    f"outside [{SAMPLES_PER_BIT - 2:.1f}, {SAMPLES_PER_BIT + 2:.1f}]"
                )
    return "pass"


def _find_volume_blocks(samples):
    nf = int(len(samples) / SAMPLES_PER_FRAME)
    blocks = []
    i = 0
    while i < nf:
        s0 = int(i * SAMPLES_PER_FRAME)
        s1 = int((i + 1) * SAMPLES_PER_FRAME)
        if max(samples[s0:s1]) != min(samples[s0:s1]):
            start = i
            j = i
            while j < nf:
                a0 = int(j * SAMPLES_PER_FRAME)
                a1 = int((j + 1) * SAMPLES_PER_FRAME)
                if max(samples[a0:a1]) == min(samples[a0:a1]):
                    break
                j += 1
            blocks.append((start, j))
            i = j
        else:
            i += 1
    return blocks


def _window_minmax(samples, f0, f1):
    s0 = int(f0 * SAMPLES_PER_FRAME)
    s1 = int(f1 * SAMPLES_PER_FRAME)
    seg = samples[s0:s1]
    return min(seg), max(seg), seg


def _check_rel_amp(got, ref, expected, tol, label):
    ratio = got / ref
    if abs(ratio - expected) > tol:
        return f"fail {label}: ratio={ratio:.4f} expected={expected:.4f} (tol={tol})"
    return None


def _check_duty(seg, expected_duty, label):
    mid = (min(seg) + max(seg)) * 0.5
    hi_frac = sum(1 for x in seg if x > mid) / len(seg)
    if abs(hi_frac - expected_duty) > 0.03:
        return f"fail {label}: duty={hi_frac:.3f} expected={expected_duty:.3f}"
    return None


def _estimate_freq(seg, sr):
    """Estimate fundamental frequency via upward crossings of the segment midpoint."""
    mid = (min(seg) + max(seg)) * 0.5
    cross = [i for i in range(1, len(seg)) if seg[i - 1] <= mid < seg[i]]
    if len(cross) < 2:
        return 0.0
    avg_period = (cross[-1] - cross[0]) / (len(cross) - 1)
    return sr / avg_period


def _check_freq(seg, sr, expected_hz, label):
    got = _estimate_freq(seg, sr)
    if abs(got - expected_hz) > expected_hz * 0.05:
        return f"fail {label}: freq={got:.1f} Hz expected={expected_hz:.1f} Hz (+/-5%)"
    return None


def _autocorr(seg, lag):
    """Normalized autocorrelation of `seg` at sample lag `lag`."""
    mean = sum(seg) / len(seg)
    xs = [x - mean for x in seg]
    denom = sum(x * x for x in xs)
    if denom == 0.0 or lag >= len(xs):
        return 0.0
    return sum(xs[i] * xs[i + lag] for i in range(len(xs) - lag)) / denom


def _check_volume_pass(sr, samples, group, base_dmc, ref_amp, p1_unit):
    """Verify all 12 tones for one $4011 base level against README.txt, sound.s, APU_Mixer."""
    tag = f"dmc={base_dmc}"
    duties = (0.125, 0.25, 0.5, 0.75)
    # sound.s:162-164 (pulse 111), sound.s:212-214 (tri 55), sound.s:237-263 (raw 896+896)
    # all produce ~998.76 Hz on NTSC (README.txt:39: "as close to 1000 Hz as the NES allows").
    exp_hz = NTSC_CPU_HZ / 1792.0
    # Tones 1-4: Pulse 1, four duty cycles.
    for d_idx, exp_duty in enumerate(duties):
        b0 = group[d_idx][0]
        mn, mx, _ = _window_minmax(samples, b0 + 1.5, b0 + 3.5)
        err = _check_rel_amp(mx - mn, ref_amp, 1.0, 0.02, f"{tag} p1 d{d_idx}")
        if err:
            return err
        _, _, seg_d = _window_minmax(samples, b0 + 4.5, b0 + 7.5)
        err = _check_duty(seg_d, exp_duty, f"{tag} p1 d{d_idx}") or _check_freq(seg_d, sr, exp_hz, f"{tag} p1 d{d_idx}")
        if err:
            return err
    # Pulse 1 nonlinear volume staircase on duty 1/2 (tone 3, sound.s:169-188).
    s_b0 = group[2][0]
    for vol in (10, 5, 1):
        step = 15 - vol
        mn, mx, _ = _window_minmax(samples, s_b0 + step * 4 + 1.5, s_b0 + step * 4 + 3.5)
        err = _check_rel_amp(mx - mn, ref_amp, pulse_out(vol, 0) / p1_unit, 0.03, f"{tag} p1 vol={vol}")
        if err:
            return err
    # Tones 5-8: Pulse 1+2 unison (nonlinear compression: 1.7302x, not 2.0x).
    exp_p12 = pulse_out(15, 15) / p1_unit
    for d_idx, exp_duty in enumerate(duties):
        b0 = group[4 + d_idx][0]
        mn, mx, _ = _window_minmax(samples, b0 + 1.5, b0 + 3.5)
        err = _check_rel_amp(mx - mn, ref_amp, exp_p12, 0.02, f"{tag} p1+p2 d{d_idx}")
        if err:
            return err
        _, _, seg_d = _window_minmax(samples, b0 + 4.5, b0 + 7.5)
        err = _check_duty(seg_d, exp_duty, f"{tag} p1+p2 d{d_idx}") or _check_freq(seg_d, sr, exp_hz, f"{tag} p1+p2 d{d_idx}")
        if err:
            return err
    # Pulse 1+2 nonlinear volume staircase on duty 1/2 (tone 7, sound.s:169-188).
    p12_b0 = group[6][0]
    for vol in (10, 5, 1):
        step = 15 - vol
        mn, mx, _ = _window_minmax(samples, p12_b0 + step * 4 + 1.5, p12_b0 + step * 4 + 3.5)
        err = _check_rel_amp(mx - mn, ref_amp, pulse_out(vol, vol) / p1_unit, 0.03, f"{tag} p1+p2 vol={vol}")
        if err:
            return err
    # Tone 9: Triangle wave (0..15) attenuated by $4011.
    t_b0, t_b1 = group[8]
    mn, mx, seg_t = _window_minmax(samples, t_b0 + 2.0, t_b1 - 2.0)
    exp_tri = (tnd_out(15, 0, base_dmc) - tnd_out(0, 0, base_dmc)) / p1_unit
    err = _check_rel_amp(mx - mn, ref_amp, exp_tri, 0.02, f"{tag} tri") or _check_freq(seg_t, sr, exp_hz, f"{tag} tri")
    if err:
        return err
    # Infer held_tri strictly from DC- and gain-invariant delta above tone 9 trough
    # (volume_tests/README.txt:25-31). Never compare absolute PCM levels.
    base_idx = int((group[9][0] - 1.0) * SAMPLES_PER_FRAME)
    delta_norm = (samples[base_idx] - mn) / ref_amp
    held_tri = min(
        range(16),
        key=lambda t: abs((tnd_out(t, 0, base_dmc) - tnd_out(0, 0, base_dmc)) / p1_unit - delta_norm),
    )
    best_err = abs((tnd_out(held_tri, 0, base_dmc) - tnd_out(0, 0, base_dmc)) / p1_unit - delta_norm)
    if best_err > 0.03:
        return f"fail {tag} baseline does not match any tri in 0..15"
    # Tones 10-11: Noise long & short LFSR (README.txt:50-51, sound.s:165-167).
    # Period index 2 = 16 cyc/step; short LFSR = 93 * 16 = 1,488 cyc ~= 39.91 samples.
    for n_idx, n_name, want_short in ((9, "noise_long", False), (10, "noise_short", True)):
        n_b0 = group[n_idx][0]
        mn_n, mx_n, seg_n = _window_minmax(samples, n_b0 + 1.5, n_b0 + 3.5)
        exp_n15 = (tnd_out(held_tri, 15, base_dmc) - tnd_out(held_tri, 0, base_dmc)) / p1_unit
        err = _check_rel_amp(mx_n - mn_n, ref_amp, exp_n15, 0.03, f"{tag} {n_name}")
        if err:
            return err
        ac40 = _autocorr(seg_n, 40)
        if want_short and ac40 <= 0.70:
            return f"fail {tag} {n_name}: lag-40 autocorr={ac40:.3f} <= 0.70 (not short LFSR)"
        if not want_short and ac40 >= 0.25:
            return f"fail {tag} {n_name}: lag-40 autocorr={ac40:.3f} >= 0.25 (not long LFSR)"
        # Intermediate noise volume steps (sound.s:169-188).
        for vol in (10, 5, 1):
            step = 15 - vol
            mn_v, mx_v, _ = _window_minmax(samples, n_b0 + step * 4 + 1.5, n_b0 + step * 4 + 3.5)
            exp_v = (tnd_out(held_tri, vol, base_dmc) - tnd_out(held_tri, 0, base_dmc)) / p1_unit
            err = _check_rel_amp(mx_v - mn_v, ref_amp, exp_v, 0.04, f"{tag} {n_name} vol={vol}")
            if err:
                return err
    # Tone 12: Raw $4011 amplitude +30 above base_dmc (README.txt:52-57).
    r_b0, r_b1 = group[11]
    mn_r, mx_r, seg_r = _window_minmax(samples, r_b0 + 10.0, r_b1 - 10.0)
    exp_raw = (tnd_out(held_tri, 0, base_dmc + 30) - tnd_out(held_tri, 0, base_dmc)) / p1_unit
    return _check_rel_amp(mx_r - mn_r, ref_amp, exp_raw, 0.02, f"{tag} raw_4011") or _check_freq(seg_r, sr, exp_hz, f"{tag} raw_4011")


def check_volumes_samples(sr, samples):
    """volume_tests/volumes.nes (README.txt, src/sound.s, src/hello.s):

    After pressing A on controller 1, plays 12 tones (~1000 Hz) three times with
    $4011 at 0, 48, and 96 (separated by two short ramp blocks):
      1-4:  Pulse 1, duties 1/8, 1/4, 1/2, 3/4 (vol 15..0, 4 frames each)
      5-8:  Pulse 1+2 unison, duties 1/8, 1/4, 1/2, 3/4 (vol 15..0)
      9:    Triangle (0..15)
      10-11: Noise long & short LFSR (vol 15..0)
      12:   Raw $4011 (base -> base + 30)
    Checks relative peak-to-peak amplitudes normalized to Pulse 1 vol 15 (DC-
    and gain-invariant, per README.txt:25-31) against https://www.nesdev.org/wiki/APU_Mixer.
    """
    if sr != SAMPLE_RATE or len(samples) < int(2600 * SAMPLES_PER_FRAME):
        return f"fail unexpected wav sr={sr} len={len(samples)}"
    blocks = _find_volume_blocks(samples)
    # 12 tones * 3 passes + 2 ramp blocks = 38 active blocks.
    tone_blocks = [(s, e) for s, e in blocks if (e - s) >= 20]
    if len(tone_blocks) != 36:
        return f"fail expected 36 tone blocks (12 x 3 passes), got {len(tone_blocks)}"
    # Reference Pulse 1 vol 15 amplitude from pass 0, tone 1 (skipping step 0's
    # 1-frame $4004/$400C envelope transient written by sound.s).
    p1_b0 = tone_blocks[0][0]
    p1_min, p1_max, _ = _window_minmax(samples, p1_b0 + 1.5, p1_b0 + 3.5)
    ref_amp = p1_max - p1_min
    if ref_amp <= 0:
        return "fail pulse 1 reference amplitude is zero"
    p1_unit = pulse_out(15, 0)
    for p_idx, base_dmc in enumerate((0, 48, 96)):
        err = _check_volume_pass(sr, samples, tone_blocks[p_idx * 12:(p_idx + 1) * 12], base_dmc, ref_amp, p1_unit)
        if err:
            return err
    return "pass"


def _volumes_movie_lines():
    lines = ["version 3", "port0 1", "port1 0", "port2 0"]
    for i in range(2750):
        lines.append("|0|.......A|||" if i == 5 else "|0|........|||")
    return lines


def check_buffer_retained(path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    res, err = render_wav(path, frames=12, wall_timeout=wall_timeout)
    return err if err else check_buffer_retained_samples(*res)


def check_latency(path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    res, err = render_wav(path, frames=12, wall_timeout=wall_timeout)
    return err if err else check_latency_samples(*res)


def check_status(path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    res, err = render_wav(path, frames=12, wall_timeout=wall_timeout)
    return err if err else check_status_common_samples(*res, "status")


def check_status_irq(path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    res, err = render_wav(path, frames=12, wall_timeout=wall_timeout)
    return err if err else check_status_common_samples(*res, "status_irq")


def check_volumes(path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    res, err = render_wav(path, movie_lines=_volumes_movie_lines(), wall_timeout=wall_timeout)
    return err if err else check_volumes_samples(*res)


CHECKS = {
    "dmc_tests/buffer_retained.nes": check_buffer_retained,
    "dmc_tests/latency.nes": check_latency,
    "dmc_tests/status.nes": check_status,
    "dmc_tests/status_irq.nes": check_status_irq,
    "volume_tests/volumes.nes": check_volumes,
}


def load_expected(path=EXPECTED_PATH):
    entries = []
    with open(path, encoding="utf-8") as source:
        for raw in source:
            line = raw.rstrip("\n")
            if not line:
                continue
            parts = line.split("\t")
            if len(parts) != 3:
                raise ValueError(f"bad audio.txt line: {line!r}")
            entries.append((parts[0], parts[1], parts[2]))
    return entries


def run_check(rel, path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    return CHECKS[rel](path, wall_timeout)
