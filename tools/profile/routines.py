"""The routines that build tables for generic code at run time, as the prebuilt compiler links them.

The compiler's real build has antt print them as Rattle constants. There is no antt to run here, but
every executable of that compiler has their machine code, under the names _table_0, _table_1 and so
on. This reads the code from one and writes it as constants, with what each reference in it leads to,
for the routine.rt that counting.patch leaves.
"""
import re
import struct
import subprocess

SETTINGS, OVERFLOW = 256, 257


def symbols(path):
    """Each symbol's address and size."""
    found = {}
    for line in subprocess.check_output(["nm", "-S", path], text=True).splitlines():
        words = line.split()
        if len(words) == 4:
            found[words[3]] = (int(words[0], 16), int(words[1], 16))
        elif len(words) == 3:
            found[words[2]] = (int(words[0], 16), 0)
    return found


def bytes_at(path, start, size):
    """What the file has for these addresses."""
    with open(path, "rb") as file:
        data = file.read()
    table, entry, count = struct.unpack_from("<Q", data, 32)[0], *struct.unpack_from("<HH", data, 54)
    for i in range(count):
        kind, _, offset, address, _, length, _, _ = struct.unpack_from("<IIQQQQQQ", data, table + entry * i)
        if kind == 1 and address <= start and start + size <= address + length:
            return data[offset + start - address:offset + start - address + size]
    raise ValueError(f"nothing is loaded at {start:x}")


def instructions(path, start, size):
    """The address and the bytes of each instruction."""
    text = subprocess.check_output(["objdump", "-d", "--insn-width=16", f"--start-address={start}",
                                    f"--stop-address={start + size}", path], text=True)
    for line in text.splitlines():
        match = re.match(r"^ *([0-9a-f]+):\t((?:[0-9a-f]{2} )+)", line)
        if match:
            yield int(match.group(1), 16), bytes.fromhex(match.group(2))


def reference(code):
    """Where in an instruction a 32-bit distance to its target stands, if it has one."""
    if code[0] in (0xE8, 0xE9) and len(code) == 5:
        return 1
    if code[0] == 0x0F and code[1] & 0xF0 == 0x80 and len(code) == 6:
        return 2
    # `lea` of an address near `rip`.
    if code[0] & 0xF8 == 0x48 and code[1] == 0x8D and code[2] & 0xC7 == 0x05 and len(code) == 7:
        return 3
    return None


def constants(path):
    """The Rattle source of the constants."""
    named = symbols(path)
    count = 0
    while f"_table_{count}" in named:
        count += 1
    targets = {named[f"_table_{i}"][0]: i for i in range(count)}
    for index, name in ((253, "built_in"), (254, "read_variant"), (255, "write_tag")):
        targets[named["_table_" + name][0]] = index
    targets[named["_settings"][0]] = SETTINGS
    targets[named["_overflow"][0]] = OVERFLOW
    code, references = [], []
    for i in range(count):
        start, size = named[f"_table_{i}"]
        found, end = [], start
        for address, instruction in instructions(path, start, size):
            end = address + len(instruction)
            at = reference(instruction)
            if at is None:
                continue
            # A jump that is never taken may lead just past the routine.
            target = end + struct.unpack_from("<i", instruction, at)[0]
            if target in targets:
                found += [address - start + at, targets[target]]
            elif not start <= target <= start + size:
                raise ValueError(f"_table_{i} refers to {target:x}, where nothing is known")
        if end != start + size or size == 0:
            raise ValueError(f"_table_{i} doesn't end with an instruction")
        code.append("&[" + ", ".join(map(str, bytes_at(path, start, size))) + "]")
        references.append("&[" + ", ".join(map(str, found)) + "]")
    built_in = bytes_at(path, *named["_table_built_in"])
    return f"""
pub const COUNT: u8 = {count};
pub const SETTINGS: u32 = {SETTINGS};
pub const OVERFLOW: u32 = {OVERFLOW};
pub const BUILT_IN_BYTES: &[u8] = &[{", ".join(map(str, built_in))}];
pub const CODE: &[&[u8]] = &[{", ".join(code)}];
pub const REFERENCES: &[&[u32]] = &[{", ".join(references)}];
"""
