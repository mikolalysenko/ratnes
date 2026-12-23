"""Code that takes an exact number of CPU cycles, and small NROM images around it."""
from harness import ines


def _emit_exact_delay(code, cycles):
    """Appends 6502 instructions executing exactly `cycles` CPU cycles
    (for cycles >= 20), guarding every BNE against page crossings.
    Clobbers A, X, Y."""
    assert cycles >= 20, f"delay too small: {cycles}"
    rem = cycles
    while rem >= 1050:
        # Ensure the 10-byte nested loop stays inside a single 256-byte page.
        while ((0xC000 + len(code)) & 0xFF) > 0xF4:
            code.append(0xEA)  # NOP (2 cycles)
            rem -= 2
        n = min(250, (rem - 30) // 1001)
        assert 1 <= n <= 250
        loop_start = 0xC000 + len(code)
        code.extend((
            0xA0, n,      # LDY #n         (2)
            0xA2, 199,    # outer: LDX #199 (2)
            0xCA,         # inner: DEX     (2)
            0xD0, 0xFD,   # BNE inner      (3 taken, 2 last -> 199*5 - 1 = 994)
            0x88,         # DEY            (2)
            0xD0, 0xF8,   # BNE outer      (3 taken, 2 last -> per iter 2+994+2+3=1001)
        ))
        assert (loop_start & 0xFF00) == ((0xC000 + len(code)) & 0xFF00)
        rem -= 1001 * n + 1
    if rem >= 30:
        while ((0xC000 + len(code)) & 0xFF) > 0xF8:
            code.append(0xEA)  # NOP (2 cycles)
            rem -= 2
        k = (rem - 6) // 5
        assert 1 <= k <= 255
        loop_start = 0xC000 + len(code)
        code.extend((
            0xA2, k,      # LDX #k         (2)
            0xCA,         # loop: DEX      (2)
            0xD0, 0xFD,   # BNE loop       (5*k - 1)
        ))
        assert (loop_start & 0xFF00) == ((0xC000 + len(code)) & 0xFF00)
        rem -= 5 * k + 1
    assert 2 <= rem <= 29, f"unexpected tail {rem}"
    while rem >= 5:
        code.extend((0x24, 0x00))  # BIT $00 (3)
        rem -= 3
    if rem == 3:
        code.extend((0x24, 0x00))  # BIT $00 (3)
        rem -= 3
    elif rem == 4:
        code.extend((0xEA, 0xEA))  # 2x NOP (4)
        rem -= 4
    elif rem == 2:
        code.append(0xEA)          # NOP (2)
        rem -= 2
    assert rem == 0, f"leftover {rem}"


def _build_rom(reset_code, nmi_code=b"\x40"):
    prg = bytearray(b"\xEA" * 16384)
    assert len(reset_code) <= 0x0F00
    prg[0x0000:len(reset_code)] = reset_code
    prg[0x1000:0x1000 + len(nmi_code)] = nmi_code
    # NMI -> $D000, RESET -> $C000, IRQ -> $D000
    prg[0x3FFA:0x4000] = bytes([0x00, 0xD0, 0x00, 0xC0, 0x00, 0xD0])
    return ines(prg, mapper=0)


def _parse_peeks(stdout_bytes):
    out = {}
    for line in stdout_bytes.decode("utf-8", errors="replace").splitlines():
        if line.startswith("peek "):
            k, v = line[5:].split("=", 1)
            out[k] = int(v, 16)
    return out
