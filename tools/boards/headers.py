#!/usr/bin/env python3
"""What the headers of ROM images leave out, held against NewRisingSun's NES 2.0 database.

An iNES 1.0 header has a mapper number and little else, so it can't tell apart boards that share
a number (https://www.nesdev.org/wiki/NES_2.0_submappers). The database, `nes20db.xml`, names the
board and the RAM of more than 21,000 images by their CRC-32. Its author publishes it at
https://forums.nesdev.org/viewtopic.php?t=19940. It is not part of this repository: give its path.

    headers.py report DB ZIP_OR_NES...            how the images' headers differ from it
    headers.py fix    DB IN.nes OUT.nes           a copy with the NES 2.0 header it gives
    headers.py table  DB [ZIP_OR_NES...] [--also CRC,...]   the rows of src/known.rt

`table` takes every licensed game, and every image given, that an iNES 1.0 header can't describe:
its submapper makes ratnes build another board than it does without one, its mapper number is
above 255, or it has more RAM than the 8 KiB that such a header stands for. --also adds others.
It prints numbers and titles and never ROM bytes.
"""
import argparse
import collections
import html
import os
import sys
import xml.etree.ElementTree
import zipfile
import zlib

# Submappers that change nothing against an iNES 1.0 header in ratnes: bus conflicts on 2 and 3
# and none on 7 are what it takes without one (crates/cart/src/board/{uxrom,cnrom,axrom}.rt).
SAME = {(2, 2), (3, 2), (7, 1)}
Known = collections.namedtuple("Known", "title licensed six seven eight ram chr_ram region mapper submapper more")


def shift(size):
    """The NES 2.0 count for a RAM of `size` bytes, 64 << count, rounded up."""
    count = 0
    while size and 64 << count < size:
        count += 1
    return count if size else 0


def size(game, tag):
    found = game.find(tag)
    return int(found.get("size")) if found is not None else 0


def database(path):
    out = {}
    root = xml.etree.ElementTree.parse(path, xml.etree.ElementTree.XMLParser(
        target=xml.etree.ElementTree.TreeBuilder(insert_comments=True))).getroot()
    for game in root.iter("game"):
        pcb, console, rom = game.find("pcb"), game.find("console"), game.find("rom")
        # Other consoles, trainers and further ROMs need more of the header than is kept here.
        if console.get("type") != "0" or any(game.find(t) is not None for t in ("vs", "trainer", "miscrom")):
            continue
        mapper, submapper = int(pcb.get("mapper")), int(pcb.get("submapper"))
        path = html.unescape(next((c.text for c in game if not isinstance(c.tag, str)), "")).split("; ")[0]
        title = path.split("\\")[-1].strip()
        six = {"H": 0, "V": 1, "4": 8}.get(pcb.get("mirroring"), -1)
        out[rom.get("crc32").upper()] = Known(
            title[:-4] if title.lower().endswith(".nes") else title,
            path.strip().startswith("Licensed"),
            six if six < 0 else six | int(pcb.get("battery")) << 1 | (mapper & 15) << 4,
            mapper & 0xF0 | 8, mapper >> 8 | submapper << 4,
            shift(size(game, "prgram")) | shift(size(game, "prgnvram")) << 4,
            shift(size(game, "chrram")) | shift(size(game, "chrnvram")) << 4,
            int(console.get("region")), mapper, submapper,
            size(game, "prgram") + size(game, "prgnvram") > 8192)
    return out


def images(paths):
    for path in paths:
        if path.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as archive:
                for member in archive.namelist():
                    if member.lower().endswith(".nes"):
                        yield os.path.basename(member), archive.read(member)
        else:
            with open(path, "rb") as image:
                yield os.path.basename(path), image.read()


def is_plain(image):
    """An iNES 1.0 image without a trainer whose sizes its header can say."""
    whole = 16 + image[4] * 16384 + image[5] * 8192 if len(image) >= 16 else -1
    return image[:4] == b"NES\x1a" and image[7] & 0x0C == 0 and not image[6] & 4 and image[4] and len(image) == whole


def crc(image):
    return "%08X" % zlib.crc32(image[16:])


def header(image, known):
    """The image's header in NES 2.0 form; four-screen and one-screen wiring stay as the image has them."""
    six = known.six if known.six >= 0 else image[6] & 0x0B | (known.mapper & 15) << 4
    return bytes([*image[:6], six, known.seven, known.eight, 0, known.ram, known.chr_ram, known.region, 0, 0, 0])


def needed(known):
    return (known.submapper and (known.mapper, known.submapper) not in SAME) or known.mapper > 255 or known.more


def row(crc32, known):
    return "    0x%s, 0x%02X%02X%02X%02X, 0x%02X%02X, // %d.%d %s" % (
        crc32, known.six, known.seven, known.eight, known.ram, known.chr_ram, known.region,
        known.mapper, known.submapper, known.title)


def differences(image, known):
    old = image[:16]
    out = []
    if old[6] >> 4 | old[7] & 0xF0 != known.mapper:
        out.append("mapper %d is %d" % (old[6] >> 4 | old[7] & 0xF0, known.mapper))
    if known.submapper:
        out.append("submapper %d" % known.submapper)
    if known.six >= 0 and (old[6] ^ known.six) & 9:
        out.append("arrangement")
    if known.six >= 0 and (old[6] ^ known.six) & 2:
        out.append("battery")
    if not known.ram:
        out.append("no PRG RAM")
    if (known.region == 1) != bool(old[9] & 1):
        out.append("region %d" % known.region)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["report", "fix", "table"])
    parser.add_argument("db")
    parser.add_argument("images", nargs="*")
    parser.add_argument("--also", default="", help="CRC-32s to put in the table as well")
    args = parser.parse_args()
    known = database(args.db)
    if args.action == "fix":
        source, target = args.images
        with open(source, "rb") as file:
            image = file.read()
        if not is_plain(image) or crc(image) not in known:
            sys.exit("headers.py: not a plain iNES 1.0 image that the database has")
        with open(target, "xb") as file:
            file.write(header(image, known[crc(image)]) + image[16:])
        return
    also = {c.upper() for c in args.also.split(",") if c}
    counts = collections.Counter()
    chosen = {c for c, k in known.items() if c in also or k.licensed and needed(k)}
    for name, image in images(args.images):
        if not is_plain(image):
            counts["not plain iNES 1.0"] += 1
            continue
        entry = known.get(crc(image))
        if entry is None:
            counts["not in the database"] += 1
            continue
        found = differences(image, entry)
        for one in found or ["complete"]:
            counts[one] += 1
        if args.action == "report":
            print("%s %s: %s" % (crc(image), name, ", ".join(found) or "complete"))
        elif needed(entry):
            chosen.add(crc(image))
    if args.action == "table":
        rows = [(k.mapper, k.submapper, k.title, c) for c, k in known.items() if c in chosen and k.six >= 0]
        for mapper, submapper, title, crc32 in sorted(rows):
            print(row(crc32, known[crc32]))
        counts["rows"] = len(rows)
        counts["left out for their wiring"] = len(chosen) - len(rows)
    for what, count in counts.most_common():
        print("%5d %s" % (count, what), file=sys.stderr)


if __name__ == "__main__":
    main()
