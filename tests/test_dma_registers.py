"""What the sample channel gets when its fetch hits one of the 2A03's own registers.

While a DMA unit reads, the registers at $4000-$401F still look at the 6502's address for its upper bits, and at
the unit's for the lower five. So a fetch from $C015 while the processor waits at $4000 reads $4015 as well, and
one from $C016 or $C017 shifts a controller, which drives its bits onto the bus.
https://www.nesdev.org/wiki/DMA#Register_conflicts

The bytes for $C015 are from the Visual 2A03, transistor by transistor: the program of `image`, run on it for one round
of the sample, with the eight nodes of the sample buffer (pcm_buf0 to pcm_buf7) read after each fetch. The byte on the
pins was $FF, and the buffer got $11: a pulse plays, a sample plays, and bit 5 is that of the byte before, $40. Where
bit 5 was 1 in the buffer and 0 on the undriven line, the simulator gives 1, because it knows no charges; ratnes keeps
the line's. UNPINNED."""
import os
import tempfile
import unittest

from harness import ines, ratnes

# What the program does before it starts the sample: 0, 2, 3 and 5 cycles, which are the four places that the loads of
# $4000 can have against the fetches.
PADS = ([], [0xEA], [0xA5, 0x00], [0xEA, 0xA5, 0x00])
PLACES = (0, 2, 3, 1)
# On the chip the processor waited at $4000 in the fetches of $C015 and $C017 in one of the four places, in that of $C016
# in the place two cycles on, and in the other two at none.
WAITS = {0: (True, False, True), 2: (False, True, False), 1: (False,) * 3, 3: (False,) * 3}
DMC = 97        # where the sample channel begins in the state's part `APU` (docs/savestate-format.md)


def image(pad, at_c015, keyboard=False):
    """A looped sample of 33 bytes at $C000 at the fastest rate, a pulse, and nothing but loads of $4000."""
    code = [0xA9, 0x01, 0x8D, 0x15, 0x40, 0xA9, 0x08, 0x8D, 0x03, 0x40]
    code += [0xA9, 0x4F, 0x8D, 0x10, 0x40, 0xA9, 0, 0x8D, 0x12, 0x40, 0xA9, 2, 0x8D, 0x13, 0x40]
    if keyboard:
        # Energize row 0 of a Family BASIC keyboard, then let the lines settle
        # for thousands of cycles. NOP keeps the offset a multiple of four.
        code += [0xA9, 4, 0x8D, 0x16, 0x40, 0xEA]
    code += PADS[pad] + [0xA9, 0x11, 0x8D, 0x15, 0x40]
    loop = 0x8000 + len(code)
    code += [0xAD, 0x00, 0x40] * 7 + [0x4C, loop & 0xFF, loop >> 8]
    prg = bytearray(0x8000)
    prg[:len(code)] = bytes(code)
    prg[0x4014:0x4018] = bytes([0x00, at_c015, 0xFF, 0x5A])
    prg[0x7FFA:] = b"\0\x80\0\x80\0\x80"
    if keyboard:
        # D0 = 0 and D1-D4 = 1 from the keyboard with every key up. Have
        # the ROM agree on all five bits so no driver strength is assumed.
        prg[0x4017] = 0x5E
        rom = bytearray(ines(prg))
        rom[7], rom[11], rom[15] = 8, 7, 0x23
        return bytes(rom)
    return ines(prg)


class SampleFromRegisters(unittest.TestCase):
    def channel(self, rom, folder, first, cycles, *options):
        """The address of the next fetch, and the byte in the buffer."""
        state = os.path.join(folder, "state")
        res = ratnes("run", rom, "--power-on-get-first", first, "--cycles", cycles, "--save-state", state, *options)
        self.assertEqual(res.returncode, 0, res.stderr)
        with open(state, "rb") as f:
            data = f.read()
        dmc = data[data.index(b"APU\0") + 8 + DMC:]
        return int.from_bytes(dmc[12:14], "little"), dmc[17] if dmc[16] else None

    def fetched(self, rom, folder, first, address, *options):
        """The byte that the buffer gets from the first fetch at `address`."""
        low, high = 60, 12000
        while low < high:
            middle = (low + high) // 2
            if self.channel(rom, folder, first, middle, *options)[0] > address:
                high = middle
            else:
                low = middle + 1
        return self.channel(rom, folder, first, low, *options)[1]

    def test_open_lines_have_the_rom_byte_during_dma(self):
        """The console has no driver on these lines, so the ROM drives them
        during $C016. The last bus value ($40) would leave them all clear.
        https://www.nesdev.org/wiki/Controller_reading#Unconnected_data_lines_and_open_bus
        https://www.nesdev.org/wiki/DMA#Register_conflicts
        """
        with tempfile.TemporaryDirectory() as folder:
            rom = os.path.join(folder, "pins.nes")
            for console, bits in (("famicom", 0x18), ("av-famicom", 0x18), ("nes-101", 4)):
                with self.subTest(console=console):
                    fetched = []
                    for pad in range(4):
                        program = bytearray(image(pad, 0xFF))
                        program[16 + 0x4016] = 0xE0 | bits
                        with open(rom, "wb") as f:
                            f.write(program)
                        fetched.append(self.fetched(rom, folder, 0, 0xC016, "--console", console) & 0xFE)
                    self.assertEqual(fetched, [0xE0 | bits] * 4)

    def test_the_buffer_gets_what_the_registers_say(self):
        """Which place is the one of $C015 depends on where the sample's timer stood after the reset, which isn't
        pinned (docs/pinning.md, "What a reset leaves of the APU")."""
        with tempfile.TemporaryDirectory() as folder:
            for first in (0, 1):
                got = {}
                for pad, place in enumerate(PLACES):
                    rom = os.path.join(folder, "%d.nes" % pad)
                    with open(rom, "wb") as f:
                        f.write(image(pad, 0xFF if pad & 1 else 0x20))
                    got[place] = [self.fetched(rom, folder, first, 0xC015 + i) for i in range(3)]
                with self.subTest(first=first, got=got):
                    starts = [place for place in got if got[place][0] == 0x11]
                    self.assertEqual(len(starts), 1)
                    for turn, waits in WAITS.items():
                        place = (starts[0] + turn) % 4
                        memory = (0xFF if PLACES.index(place) & 1 else 0x20, 0xFF, 0x5A)
                        # A controller answers with its last bit in bit 0.
                        answers = ((0x11,), (0xE0, 0xE1), (0x40, 0x41))
                        for i in range(3):
                            self.assertIn(got[place][i], answers[i] if waits[i] else (memory[i],), (place, i))

    def test_sample_hears_the_expansion_port(self):
        """A read of $C017 that selects $4017 must sample the actual data pins.
        https://www.nesdev.org/wiki/Family_BASIC_Keyboard
        https://www.nesdev.org/wiki/DMA#Register_conflicts
        """
        with tempfile.TemporaryDirectory() as folder:
            rom = os.path.join(folder, "keyboard.nes")
            for first in (0, 1):
                status, samples = [], []
                for pad in range(4):
                    with open(rom, "wb") as f:
                        f.write(image(pad, 0xFF, keyboard=True))
                    status.append(self.fetched(rom, folder, first, 0xC015))
                    samples.append(self.fetched(rom, folder, first, 0xC017))
                # $C015 identifies the phase that really selected $4017, even
                # if the power-on phase of the timer changes in the future.
                self.assertEqual(sorted(status), [0x11, 0xFF, 0xFF, 0xFF])
                self.assertEqual(samples, [0x5E] * 4, (first, status, samples))


if __name__ == "__main__":
    unittest.main()
