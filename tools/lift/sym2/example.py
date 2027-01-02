"""Write an original NROM demo, its step pad and a local routine check."""
import argparse
from pathlib import Path


def build_rom(clear_overflow=False):
    """Assemble the synthetic program at $C000 and return (image, labels)."""
    code = bytearray()
    labels = {}
    fix = []

    def pc():
        return 0xC000 + len(code)

    def label(n):
        labels[n] = pc()

    def emit(*b):
        code.extend(b)

    def abs_(op, n):
        emit(op)
        fix.append(("abs", len(code), n))
        emit(0, 0)

    def rel(op, n):
        emit(op)
        fix.append(("rel", len(code), n))
        emit(0)

    label("reset")
    emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)            # SEI CLD LDX #$FF TXS
    emit(0xA9, 0x00, 0x85, 0x12, 0x85, 0x13, 0x85, 0x14)
    label("w1")
    emit(0x2C, 0x02, 0x20)                        # BIT $2002
    rel(0x10, "w1")
    label("w2")
    emit(0x2C, 0x02, 0x20)
    rel(0x10, "w2")
    emit(0xA9, 0x80, 0x8D, 0x00, 0x20)            # enable NMI
    if clear_overflow:
        # Discard V from the last BIT $2002. The lifted PPU abstracts bit 6.
        emit(0xB8)                                # CLV
    label("idle")
    abs_(0x4C, "idle")

    label("nmi")
    emit(0xA9, 0x00, 0x8D, 0x00, 0x20)            # disable NMI
    emit(0xAD, 0x02, 0x20)                        # LDA $2002
    emit(0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40)
    emit(0xA2, 0x08)
    label("rd")
    emit(0xAD, 0x16, 0x40, 0x4A, 0x26, 0x20, 0xCA)  # LDA $4016 LSR ROL $20 DEX
    rel(0xD0, "rd")
    emit(0xA5, 0x20, 0x29, 0x03, 0xC9, 0x03)      # LDA $20 AND #3 CMP #3
    rel(0xD0, "notlr")
    abs_(0x20, "tele")
    abs_(0x4C, "done")
    label("notlr")
    emit(0xA5, 0x20, 0x29, 0x01)                  # Right is bit 0 of $20
    rel(0xF0, "done")
    abs_(0x20, "move")
    label("done")
    emit(0xA5, 0x12, 0xC5, 0x14)                  # LDA $12 CMP $14
    rel(0xF0, "same")
    label("area_store")
    emit(0x85, 0x14)                              # STA $14
    label("same")
    emit(0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40)      # enable NMI, RTI

    label("move")
    emit(0x18, 0xA5, 0x13, 0x69, 0x02)
    label("move_lo")
    emit(0x85, 0x13, 0xA5, 0x12, 0x69, 0x00)
    label("move_hi")
    emit(0x85, 0x12, 0x60)
    label("move_end")
    label("tele")
    emit(0x18, 0xA5, 0x13, 0x69, 0x0A)
    label("tele_lo")
    emit(0x85, 0x13, 0xA5, 0x12, 0x69, 0x00)
    label("tele_hi")
    emit(0x85, 0x12, 0x60)

    for kind, at, n in fix:
        t = labels[n]
        if kind == "abs":
            code[at] = t & 0xFF
            code[at + 1] = t >> 8
        else:
            off = t - (0xC000 + at + 1)
            code[at] = off & 0xFF
    prg = bytearray(code) + bytearray(0x4000 - len(code))
    for i, n in enumerate(("nmi", "reset", "reset")):
        prg[0x3FFA + 2 * i] = labels[n] & 0xFF
        prg[0x3FFB + 2 * i] = labels[n] >> 8
    return b"NES\x1a\x01" + bytes(11) + prg, labels


def pad_line(p1):
    s = "".join(c if p1 & (0x80 >> i) else "." for i, c in enumerate("RLDUTSBA"))
    return s + "|........"


def example(folder):
    image, labels = build_rom(clear_overflow=True)
    folder.mkdir(parents=True)
    (folder / "move.nes").write_bytes(image)
    (folder / "move.pad").write_text(
        "".join(pad_line(0x80 if i >= 20 else 0) + "\n" for i in range(220)), encoding="ascii")
    (folder / "move.cfg").write_text("pos 0012 0013\nkey 0014\narea 0014\n", encoding="ascii")
    (folder / "move.spec").write_text(
        f"base move.pad 30 {labels['move']:04X}\nexit rts\nin 0013 00 FF\nin 0012 00 FF\n"
        "assert add2 post:12 256 * post:13 + pre:12 256 * pre:13 + 2 + 65536 % ==\n",
        encoding="ascii")
    print(f"Generated move.nes, move.pad, move.cfg and move.spec in {folder}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="new folder to create")
    try:
        example(parser.parse_args().folder)
    except OSError as exc:
        parser.error(str(exc))
