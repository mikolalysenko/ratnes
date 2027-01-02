"""Create a tiny cartridge and a lossless recording for the quickstart."""
import argparse
from pathlib import Path
import subprocess

from tools.video.movie_util import format_pad_str
from tools.video.pipe_client import PipeSession, default_ratnes_cmd, pixels_to_rgb24

START = 7
KEYS = (0, 255, 0xA5, 0x5A, 1, 2, 4, 8, 16, 32, 64, 128)
H = bytes.fromhex


def wait_vbl(buf):
    buf.extend(H("2C 02 20 10 FB"))  # BIT $2002, BPL back to BIT


def write_ppu_byte(buf, addr, val):
    for part in (addr >> 8, addr & 255):
        buf.extend((0xA9, part, 0x8D, 0x06, 0x20))
    buf.extend((0xA9, val, 0x8D, 0x07, 0x20))


def sprite_rom(delayed=False, two_players=False):
    """Eight independent moving sprites, plus a clock sprite to distinguish missing pictures."""
    # https://www.nesdev.org/wiki/PPU_power_up_state
    # https://www.nesdev.org/wiki/PPU_registers
    reset = bytearray(H("78 D8 A2 FF 9A A9 00 85 00 85 01 85 02 2C 02 20"))
    wait_vbl(reset)
    wait_vbl(reset)
    write_ppu_byte(reset, 0x3F00, 0x0F)
    write_ppu_byte(reset, 0x3F11, 0x30)
    reset += H("A2 00 A9 FF 9D 00 02 E8 D0 FA")  # hide every sprite
    reset += H("2C 02 20 A9 80 8D 00 20")        # enable NMI
    idle = len(reset)
    reset += bytes((0x4C, idle, 0x80))

    # https://www.nesdev.org/wiki/Controller_reading
    # Read eight bits from $4016, or the first four from each controller
    # ($4016 and $4017), then optionally use the preceding sample.
    nmi = bytearray(H("A5 00 85 01 A2 01 8E 16 40 CA 8E 16 40"))
    if two_players:
        nmi += H("A2 04 AD 16 40 4A 66 00 CA D0 F7 A2 04 AD 17 40 4A 66 00 CA D0 F7")
    else:
        nmi += H("A2 08 AD 16 40 4A 66 00 CA D0 F7")
    nmi += bytes((0xA5, int(delayed), 0x85, 0x03))
    # https://www.nesdev.org/wiki/PPU_OAM
    # Put each sprite at one of two heights. The ninth moves 4 pixels per NMI.
    for i in range(9):
        base = i * 4
        nmi += H("46 03 A9 40 90 02 A9 60") if i < 8 else H("A9 A0")
        nmi += bytes((0x8D, base, 2, 0xA9, 1, 0x8D, base + 1, 2, 0xA9, 0, 0x8D, base + 2, 2))
        nmi += bytes((0xA9, 20 + i * 30)) if i < 8 else H("E6 02 A5 02 0A 0A")
        nmi += bytes((0x8D, base + 3, 2))
    nmi += H("A9 00 8D 03 20 A9 02 8D 14 40 A9 14 8D 01 20 40")
    prg = bytearray(16384)
    prg[:len(reset)] = reset
    prg[0x100:0x100 + len(nmi)] = nmi
    prg[-6:] = H("00 81 00 80 00 80")
    # One 16 KiB program bank and one 8 KiB pattern bank, mapper 0.
    # https://www.nesdev.org/wiki/INES
    header = H("4E 45 53 1A 01 01") + bytes(10)
    tiles = (bytes(16) + bytes([255]) * 8).ljust(8192, bytes(1))
    return header + prg + tiles


def demo_main(argv):
    parser = argparse.ArgumentParser(prog="sentar demo", description=__doc__)
    parser.add_argument("folder", type=Path, help="new directory for the example files")
    parser.add_argument("--ratnes", help="path to the ratnes executable")
    parser.add_argument("--video", action="store_true", help="also encode lossless clip.mkv with FFmpeg")
    args = parser.parse_args(argv)
    command = [args.ratnes] if args.ratnes else default_ratnes_cmd(str(Path(__file__).resolve().parents[2]))
    folder = args.folder
    if folder.exists():
        parser.error(f"{folder} already exists. Choose a new directory for the example.")
    folder.mkdir(parents=True)
    rom = folder / "dots.nes"
    rom.write_bytes(sprite_rom())
    raw = folder / "clip.rgb"
    with PipeSession(command, str(rom)) as pipe, raw.open("xb") as out:
        pipe.step_n(START)
        for key in KEYS:
            out.write(pixels_to_rgb24(pipe.step(key)[0], pipe.lut))
    (folder / "answers.txt").write_text("".join(format_pad_str(k) + "\n" for k in KEYS), encoding="ascii")
    (folder / "start.pads").write_text("00 00\n" * START, encoding="ascii")
    (folder / "press.txt").write_text(
        "rom = dots.nes\nstart = start.pads\ninputs = - B A\n"
        "score = ram[0]\ngoal = ram[0] == 1\nwidth = 8\nframes = 2\n", encoding="ascii")
    print(f"Wrote {rom}, {raw}, answers.txt, start.pads and press.txt. The clip starts after {START} idle rows.")
    if args.video:
        movie = folder / "clip.mkv"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-n", "-f", "rawvideo", "-pix_fmt", "rgb24",
                        "-s", "256x240", "-r", "60", "-i", str(raw), "-c:v", "ffv1", "-pix_fmt", "bgr0",
                        str(movie)], check=True)
        print(f"Wrote {movie}. Use --fps native for this one-picture-per-input recording.")
    return 0
