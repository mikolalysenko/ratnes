"""Abstract states and the RLFT v1 / v3 writer used by the symbolic generator.

Everything here is generic: no address, routine or table of any particular
game appears. The byte layouts are the ones in docs/semantics-lift.md
(section 5 for v1, "RLFT v3 (core)" for the 80-byte potential records).
"""
from pathlib import Path
import struct

from tools.kit import image

TB_FALSE = 0
TB_TRUE = 1
TB_ANY = 2

KIND_ZERO = 0
KIND_UNTIL_NMI = 1
KIND_UNTIL_RTI = 2
KIND_UNTIL_PC = 3
KIND_SPLIT = 4

NO_INPUT_TREE = 0xFFFFFFFF
MIN_TICK_GAP = 20000

REGS = ("a", "x", "y", "s", "p")
FLAGS = ("nmi_enabled", "vblank", "nmi_pending", "nmi_inhibit", "strobe", "dmc_active")

SLOT_NONE = 0
SLOT_BIN = 1
POT_CONST = 0
POT_UP = 1
POT_DOWN = 2
COMB_SINGLE = 0
UNUSED_ADDR = 0xFFFF


def join_byte(a, b):
    """Known-bits join of two (val, mask) bytes."""
    (va, ma), (vb, mb) = a, b
    mask = ma & mb & ~(va ^ vb) & 0xFF
    return (va & mask, mask)


def byte_subsumes(sup, sub):
    """True when every byte allowed by `sub` is allowed by `sup`."""
    (vs, ms), (vb, mb) = sup, sub
    return (ms & mb) == ms and (vs & ms) == (vb & ms)


def join_tb(a, b):
    return a if a == b else TB_ANY


def tb_subsumes(sup, sub):
    return sup == TB_ANY or sup == sub


class AbsState:
    """A known-bits abstract machine state: the fields of an RLFT member."""

    __slots__ = ("regs", "pc_known", "pc", "flags", "shift0", "shift1",
                 "min_until_tick", "ram_val", "ram_mask")

    def __init__(self):
        self.regs = {r: (0, 0) for r in REGS}
        self.pc_known = False
        self.pc = 0
        self.flags = {f: TB_ANY for f in FLAGS}
        self.shift0 = (0, 0)
        self.shift1 = (0, 0)
        self.min_until_tick = 0
        self.ram_val = bytearray(2048)
        self.ram_mask = bytearray(2048)

    def copy(self):
        c = AbsState()
        c.regs = dict(self.regs)
        c.pc_known = self.pc_known
        c.pc = self.pc
        c.flags = dict(self.flags)
        c.shift0 = self.shift0
        c.shift1 = self.shift1
        c.min_until_tick = self.min_until_tick
        c.ram_val = bytearray(self.ram_val)
        c.ram_mask = bytearray(self.ram_mask)
        return c

    def ram(self, addr):
        a = addr & 0x7FF
        return (self.ram_val[a], self.ram_mask[a])

    def set_ram(self, addr, vm):
        a = addr & 0x7FF
        v, m = vm
        self.ram_mask[a] = m & 0xFF
        self.ram_val[a] = v & m & 0xFF

    def join_into(self, other):
        """Joins `other` into self; returns True if self changed."""
        before = self.key_bytes()
        for r in REGS:
            self.regs[r] = join_byte(self.regs[r], other.regs[r])
        if self.pc_known != other.pc_known or self.pc != other.pc:
            self.pc_known = False
            self.pc = 0
        for f in FLAGS:
            self.flags[f] = join_tb(self.flags[f], other.flags[f])
        self.shift0 = join_byte(self.shift0, other.shift0)
        self.shift1 = join_byte(self.shift1, other.shift1)
        self.min_until_tick = min(self.min_until_tick, other.min_until_tick)
        for a in range(2048):
            ma = self.ram_mask[a]
            if ma == 0:
                continue
            m = ma & other.ram_mask[a] & ~(self.ram_val[a] ^ other.ram_val[a]) & 0xFF
            if m != ma:
                self.ram_mask[a] = m
                self.ram_val[a] &= m
        return self.key_bytes() != before

    def subsumes(self, other):
        for r in REGS:
            if not byte_subsumes(self.regs[r], other.regs[r]):
                return False
        if self.pc_known and (not other.pc_known or other.pc != self.pc):
            return False
        for f in FLAGS:
            if not tb_subsumes(self.flags[f], other.flags[f]):
                return False
        if not byte_subsumes(self.shift0, other.shift0):
            return False
        if not byte_subsumes(self.shift1, other.shift1):
            return False
        if self.min_until_tick > other.min_until_tick:
            return False
        for a in range(2048):
            m = self.ram_mask[a]
            if m and not byte_subsumes((self.ram_val[a], m), (other.ram_val[a], other.ram_mask[a])):
                return False
        return True

    def key_bytes(self):
        """A canonical byte string of the whole state (for equality and hashing)."""
        head = bytes(v for r in REGS for v in self.regs[r])
        head += bytes([self.pc_known, self.pc & 0xFF, self.pc >> 8])
        head += bytes(self.flags[f] for f in FLAGS)
        head += bytes([*self.shift0, *self.shift1])
        head += struct.pack("<I", self.min_until_tick)
        return head + bytes(self.ram_val) + bytes(self.ram_mask)

    def ram_records(self):
        return [(a, self.ram_val[a], self.ram_mask[a]) for a in range(2048) if self.ram_mask[a]]


def power_on_state(prg):
    """The power-on state of L (RAM all $00, registers after reset)."""
    st = AbsState()
    st.regs = {"a": (0, 0xFF), "x": (0, 0xFF), "y": (0, 0xFF), "s": (0xFD, 0xFF), "p": (0x24, 0xFF)}
    st.pc_known = True
    st.pc = prg_read(prg, 0xFFFC) | (prg_read(prg, 0xFFFD) << 8)
    st.flags = {f: TB_FALSE for f in FLAGS}
    st.shift0 = (0, 0xFF)
    st.shift1 = (0, 0xFF)
    st.min_until_tick = 0
    st.ram_val = bytearray(2048)
    st.ram_mask = bytearray([0xFF]) * 2048
    return st


def prg_read(prg, addr):
    return prg[(addr - 0x8000) % len(prg)]


def read_ines_prg(path):
    """The PRG ROM of an iNES image (NROM only: 16 or 32 KiB, no trainer)."""
    data = Path(path).read_bytes()
    rom = image.parse(data)
    if rom.mapper or rom.submapper or rom.trainer or rom.region != "ntsc" or len(rom.prg) not in (16384, 32768):
        raise ValueError("expected NTSC NROM with 16 or 32 KiB of PRG and no trainer")
    # Match the image profile in crates/lift/src/witness.rt. The final
    # authority for an individual image and certificate is liftcheck.
    if data[7] & 3 or len(data) != 16 + len(rom.prg) + len(rom.chr):
        raise ValueError("unexpected console or extra ROM data")
    if rom.nes2:
        if data[12] & 0xFC or data[13] or data[14] or data[15] > 1:
            raise ValueError("unsupported NES 2.0 header")
    elif data[7] & 12 or any(data[9:16]):
        raise ValueError("expected a clean iNES header")
    return rom.prg


class Member:
    """One member before packing. `targets` is a list of member indices or the
    string 'shared' (use the certificate's shared target slice)."""

    def __init__(self, h, kind, st=None, started=TB_ANY, stop_pc=0, split=None,
                 targets="shared", pot=None):
        self.h = h
        self.kind = kind
        self.st = st
        self.started = started
        self.stop_pc = stop_pc
        self.split = split          # (selector, bit, child_zero, child_one)
        self.targets = targets
        self.pot = pot              # None (constant) or a dict, see pot_rec_v3


def slot_bin_spec(direction, mul, a1, a2, val_min, val_max, a0=UNUSED_ADDR):
    """A 24-byte SlotSpecV3 for an 8-, 16- or 24-bit binary slot."""
    return struct.pack("<BBBBHHHHHHII", SLOT_BIN, direction, 0, 0, mul, a0, a1, a2,
                       UNUSED_ADDR, 0, val_min, val_max)


def slot_none_spec():
    return bytes(24)


def pot_rec_v3(pot):
    """An 80-byte PotRecV3. `pot` is None for a constant potential, or a dict
    {"dir", "mul", "div", "lim", "a0", "a1", "a2", "min", "max"} for one
    COMB_SINGLE binary slot without grid rounding."""
    if pot is None:
        return bytes(80)
    slot0 = slot_bin_spec(pot["dir"], pot["mul"], pot["a1"], pot.get("a2", UNUSED_ADDR),
                          pot["min"], pot["max"], a0=pot.get("a0", UNUSED_ADDR))
    return struct.pack("<BBHHH", COMB_SINGLE, 0, pot["div"], 0, 0) + slot0 + slot_none_spec() + \
        struct.pack("<IIIHBBHBBBBBB", pot["lim"], 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)


def _member_bytes(m, ram_start, ram_len, dt_len, aux0, aux1):
    st = m.st if m.st is not None else AbsState()
    g = st.regs
    return struct.pack(
        "<IBBHHBB" "BBBBBBBBBBBBBB" "BBBBBB" "IIHHIII",
        m.h, m.kind, 1 if st.pc_known else 0, st.pc if st.pc_known else 0,
        m.stop_pc, m.split[1] if m.split else 0, m.started,
        *g["a"], *g["x"], *g["y"], *g["s"], *g["p"], *st.shift0, *st.shift1,
        *(st.flags[f] for f in FLAGS),
        st.min_until_tick, ram_start, ram_len, dt_len, aux0, aux1, 0,
    )


def input_tree(bits, n_targets):
    """A complete binary input tree over controller bits (0..7 pad 0, 8..15
    pad 1) whose leaves all use the shared target slice (start 0, length
    `n_targets`). Returns (root, records). Splitting on the Start bits makes
    the latched bit known on each leaf, so a path on which Start was never held
    cannot have read it."""
    nodes = []

    def build(depth):
        idx = len(nodes)
        nodes.append(None)
        if depth == len(bits):
            nodes[idx] = (0, 0, n_targets, 0, 0)
        else:
            z = build(depth + 1)
            o = build(depth + 1)
            nodes[idx] = (1, bits[depth], 0, z, o)
        return idx

    root = build(0)
    return root, nodes


def pack(members, goals, bound_t, init_member, all_states_member, shared_targets=(),
         wait_for_start=True, require_dmc_silent=True, max_nodes=65536, prg_len=0,
         version=None, input_bits=()):
    """Serializes RLFT v1 (all potentials constant) or v3. RAM tables that are
    byte-identical are stored once. With `input_bits`, every stepped member
    using the shared slice splits its first controller latch on those bits."""
    if version is None:
        version = 1 if all(m.pot is None for m in members) else 3
    ram_table = []
    ram_index = {}
    target_table = list(shared_targets)
    shared_start, shared_len = 0, len(shared_targets)
    if shared_len > 0xFFFF:
        raise ValueError("shared target slice longer than 65535")
    root, inodes = (input_tree(list(input_bits), shared_len) if input_bits else (NO_INPUT_TREE, []))
    packed = bytearray()
    for m in members:
        recs = m.st.ram_records() if m.st is not None else []
        key = tuple(recs)
        if not recs:
            ram_start = 0
        elif key in ram_index:
            ram_start = ram_index[key]
        else:
            ram_start = len(ram_table)
            ram_index[key] = ram_start
            ram_table.extend(recs)
        if m.kind in (KIND_UNTIL_NMI, KIND_UNTIL_RTI, KIND_UNTIL_PC):
            if m.targets == "shared":
                dt_start, dt_len = shared_start, shared_len
                aux0 = root
            else:
                dt_start, dt_len = len(target_table), len(m.targets)
                target_table.extend(m.targets)
                aux0 = NO_INPUT_TREE
            aux1 = dt_start
        elif m.kind == KIND_SPLIT:
            dt_len, aux0, aux1 = 0, m.split[2], m.split[3]
        else:
            dt_len, aux0, aux1 = 0, 0, 0
        packed += _member_bytes(m, ram_start, len(recs), dt_len, aux0, aux1)
    flags = (1 if wait_for_start else 0) | (2 if require_dmc_silent else 0)
    header = struct.pack(
        "<4sHHIIIIIIIIII16s", b"RLFT", version, flags, bound_t, init_member,
        all_states_member, max_nodes, len(goals), len(members), len(ram_table), len(inodes),
        len(target_table), prg_len, b"\x00" * 16,
    )
    out = bytearray(header)
    out += b"".join(struct.pack("<HBB", a, v, mk) for (a, mk, v) in sorted(goals))
    out += packed
    out += b"".join(struct.pack("<HBB", a, v, mk) for (a, v, mk) in ram_table)
    out += b"".join(struct.pack("<BBHIII", k, sb, tl, f0, f1, 0) for (k, sb, tl, f0, f1) in inodes)
    out += b"".join(struct.pack("<I", t) for t in target_table)
    if version == 3:
        out += b"".join(pot_rec_v3(m.pot) for m in members)
    return bytes(out)


def member_from_record(rec56, ram_triples):
    """(h, started, kind, stop_pc, AbsState) from a 56-byte MemberRec and its RAM
    slice as (addr, val, mask) triples. The slice's table offset in the record is
    ignored: the triples are the slice."""
    if len(rec56) != 56:
        raise ValueError("a MemberRec is 56 bytes")
    f = struct.unpack("<IBBHHBB" "BBBBBBBBBBBBBB" "BBBBBB" "IIHHIII", rec56)
    h, kind, pc_known, pc, stop_pc, _split_bit, started = f[:7]
    regs = f[7:17]
    sh = f[17:21]
    flags = f[21:27]
    mut = f[27]
    st = AbsState()
    st.regs = {r: (regs[2 * i], regs[2 * i + 1]) for i, r in enumerate(REGS)}
    st.pc_known = bool(pc_known)
    st.pc = pc if pc_known else 0
    st.shift0 = (sh[0], sh[1])
    st.shift1 = (sh[2], sh[3])
    st.flags = {name: flags[i] for i, name in enumerate(FLAGS)}
    st.min_until_tick = mut
    last = -1
    for a, v, m in ram_triples:
        if not (last < a < 2048) or m == 0 or (v & ~m & 0xFF):
            raise ValueError("RAM slice must be ascending, in range, canonical and non-empty-masked")
        st.ram_val[a] = v
        st.ram_mask[a] = m
        last = a
    return h, started, kind, stop_pc, st


def read_members(cert):
    """The members of an RLFT v1..v3 file as (56-byte record, RAM triples), so
    that a suffix can take its roots from the exits of another certificate."""
    (magic, _version, _flags, _bound, _init, _alls, _max_nodes, n_goals, n_members, n_ram,
     _n_inodes, _n_targets, _prg_len, _pad) = struct.unpack_from("<4sHHIIIIIIIIII16s", cert, 0)
    if magic != b"RLFT":
        raise ValueError("not an RLFT file")
    m_off = 64 + 4 * n_goals
    r_off = m_off + 56 * n_members
    ram = [struct.unpack_from("<HBB", cert, r_off + 4 * i) for i in range(n_ram)]
    out = []
    for i in range(n_members):
        rec = cert[m_off + 56 * i:m_off + 56 * (i + 1)]
        ram_start, ram_len = struct.unpack_from("<IH", rec, 36)
        out.append((rec, ram[ram_start:ram_start + ram_len]))
    return out


def pack_suffix(roots, inner, goals, max_nodes=65536, prg_len=0,
                wait_for_start=True, require_dmc_silent=True):
    """A suffix table: member 0 is AllStates (and the init member, with
    bound_t = 0), members 1..len(roots) are the roots in the given order, then
    `inner`. Roots keep a constant potential (pot None). Member indices in
    `targets` lists refer to this final layout. Always RLFT v3."""
    for r in roots:
        if r.pot is not None:
            raise ValueError("suffix roots carry a constant potential")
        if r.kind == KIND_ZERO:
            raise ValueError("a root must be stepped or split")
    members = [Member(0, KIND_ZERO, None, started=TB_ANY)] + list(roots) + list(inner)
    return pack(members, goals, 0, 0, 0, max_nodes=max_nodes, prg_len=prg_len, version=3,
                 wait_for_start=wait_for_start, require_dmc_silent=require_dmc_silent)


DUMP_HEAD = 4 + 1 + 4 + 1 + 4 + 10 + 1 + 2 + 6 + 4 + 4
DUMP_REC = DUMP_HEAD + 4096


def parse_dump(data):
    """Successor records written by an oracle: (member, has_cf, cf, has_ct, ct, AbsState)."""
    out = []
    if len(data) % DUMP_REC:
        raise ValueError("truncated successor dump")
    for off in range(0, len(data), DUMP_REC):
        mi, hcf, cf, hct, ct = struct.unpack_from("<IBIBI", data, off)
        p = off + 14
        st = AbsState()
        b = data[p:p + 10]
        st.regs = {r: (b[2 * i], b[2 * i + 1]) for i, r in enumerate(REGS)}
        p += 10
        st.pc_known = bool(data[p])
        st.pc = data[p + 1] | (data[p + 2] << 8)
        p += 3
        st.flags = {f: data[p + i] for i, f in enumerate(FLAGS)}
        p += 6
        st.shift0 = (data[p], data[p + 1])
        st.shift1 = (data[p + 2], data[p + 3])
        p += 4
        st.min_until_tick = struct.unpack_from("<I", data, p)[0]
        p += 4
        st.ram_val = bytearray(data[p:p + 2048])
        st.ram_mask = bytearray(data[p + 2048:p + 4096])
        out.append((mi, bool(hcf), cf, bool(hct), ct, st))
    return out
