"""Registry and builder for ratnes hardware comparison probe ROMs."""

from . import apu_probes, bus_probes, ppu_probes
from .common import DONE_HI, DONE_LO, DONE_MAGIC, OUT_BASE

# Each entry defines:
#   name:     short probe id
#   title:    human-readable title
#   docs:     list of NESdev wiki URLs
#   frames:   frame count generous enough for the probe to finish in every emulator
#   ranges:   list of (label, start_addr, length) slices under $0300..$03FD to dump
#   builder:  callable returning iNES bytes
PROBES = [
    {
        "name": "p01_vbl_set",
        "title": "$2002 read around VBL set (241, 1) and NMI suppression",
        "docs": [
            "https://www.nesdev.org/wiki/PPU_frame_timing",
            "https://www.nesdev.org/wiki/NMI",
        ],
        "frames": 120,
        "ranges": [
            ("2002", 0x0300, 14),
            ("nmi", 0x0310, 14),
        ],
        "builder": ppu_probes.build_p01_vbl_set,
    },
    {
        "name": "p02_vbl_clear",
        "title": "$2002 read around VBL/S0/OVF clear (pre-render 261, 1)",
        "docs": ["https://www.nesdev.org/wiki/PPU_frame_timing"],
        "frames": 120,
        "ranges": [("2002", 0x0300, 14)],
        "builder": ppu_probes.build_p02_vbl_clear,
    },
    {
        "name": "p03_sprite0_hit",
        "title": "Sprite 0 hit first visible dot/cycle (pixel 40, scanline 41)",
        "docs": ["https://www.nesdev.org/wiki/PPU_OAM#Sprite_zero_hits"],
        "frames": 120,
        "ranges": [("2002", 0x0300, 24)],
        "builder": ppu_probes.build_p03_sprite0_hit,
    },
    {
        "name": "p04_ppumask_on",
        "title": "Mid-line $2001 rendering ON delay (sprite 0 pixel 120, scanline 41)",
        "docs": ["https://www.nesdev.org/wiki/PPU_registers#PPUMASK"],
        "frames": 120,
        "ranges": [("2002", 0x0300, 24)],
        "builder": ppu_probes.build_p04_ppumask_on,
    },
    {
        "name": "p04_ppumask_off",
        "title": "Mid-line $2001 rendering OFF delay (sprite 0 pixel 120, scanline 41)",
        "docs": ["https://www.nesdev.org/wiki/PPU_registers#PPUMASK"],
        "frames": 120,
        "ranges": [("2002", 0x0300, 24)],
        "builder": ppu_probes.build_p04_ppumask_off,
    },
    {
        "name": "p05_nmi_enable_delay",
        "title": "$2000 NMI enable/disable while VBL set and 1-instruction delay",
        "docs": ["https://www.nesdev.org/wiki/NMI"],
        "frames": 180,
        "ranges": [
            ("delay", 0x0300, 6),
            ("on_pre", 0x0310, 14),
            ("off_vbl", 0x0320, 14),
        ],
        "builder": ppu_probes.build_p05_nmi_enable_delay,
    },
    {
        "name": "p06_odd_frame",
        "title": "Odd-frame skipped dot (off, on, and toggled near pre-render dot 338)",
        "docs": ["https://www.nesdev.org/wiki/PPU_frame_timing#Even/Odd_Frames"],
        "frames": 2400,
        "ranges": [
            ("off_12f", 0x0300, 8),
            ("on_12f", 0x0308, 8),
            ("d338_on", 0x0310, 12),
            ("d338_off", 0x0320, 12),
        ],
        "builder": ppu_probes.build_p06_odd_frame,
    },
    {
        "name": "p07_frame_irq_inhibit",
        "title": "Frame counter $4015.6 around step 4 with inhibit bit set vs clear",
        "docs": ["https://www.nesdev.org/wiki/APU_Frame_Counter"],
        "frames": 120,
        "ranges": [
            ("inh_A", 0x0300, 12),
            ("inh_B", 0x0310, 12),
            ("en_A", 0x0320, 12),
            ("irq", 0x0330, 3),
        ],
        "builder": apu_probes.build_p07_frame_irq_inhibit,
    },
    {
        "name": "p08_4017_parity",
        "title": "$4017 write delay on even vs odd CPU cycle (first length clock)",
        "docs": ["https://www.nesdev.org/wiki/APU_Frame_Counter"],
        "frames": 60,
        "ranges": [
            ("imm_A", 0x0300, 4),
            ("imm_B", 0x0304, 4),
            ("hf_A", 0x0310, 8),
            ("hf_B", 0x0320, 8),
        ],
        "builder": apu_probes.build_p08_4017_parity,
    },
    {
        "name": "p09_scroll_write_at",
        "title": "$2005 fine_x 0->1 write effective dot relative to sprite 0 hit",
        "docs": ["https://www.nesdev.org/wiki/PPU_scrolling"],
        "frames": 120,
        "ranges": [("hit", 0x0300, 20)],
        "builder": ppu_probes.build_p09_scroll_write_at,
    },
    {
        "name": "p09b_scroll_write_off",
        "title": "$2005 fine_x 1->0 write effective dot relative to sprite 0 hit",
        "docs": ["https://www.nesdev.org/wiki/PPU_scrolling"],
        "frames": 120,
        "ranges": [("hit", 0x0300, 20)],
        "builder": ppu_probes.build_p09b_scroll_write_off,
    },
    {
        "name": "p10_open_bus",
        "title": "Open bus ($2002 low 5, $4015 bit 5, unmapped addresses)",
        "docs": ["https://www.nesdev.org/wiki/Open_bus_behavior"],
        "frames": 20,
        "ranges": [("res", 0x0300, 16)],
        "builder": bus_probes.build_p10_open_bus,
    },
    {
        "name": "p11_controllers",
        "title": "Controller ports $4016/$4017 open bus (bits 5-7) and strobe",
        "docs": [
            "https://www.nesdev.org/wiki/Standard_controller",
            "https://www.nesdev.org/wiki/Open_bus_behavior",
        ],
        "frames": 20,
        "ranges": [
            ("bus", 0x0300, 8),
            ("p1", 0x0310, 10),
            ("p2", 0x0320, 10),
            ("strb1", 0x0330, 4),
        ],
        "builder": bus_probes.build_p11_controllers,
    },
    {
        "name": "p12_nrom_prgram",
        "title": "PRG RAM at $6000-$7FFF on iNES 1.0 NROM with no RAM declared",
        "docs": [
            "https://www.nesdev.org/wiki/NROM",
            "https://www.nesdev.org/wiki/INES",
        ],
        "frames": 20,
        "ranges": [("res", 0x0300, 6)],
        "builder": bus_probes.build_p12_nrom_prgram,
    },
    {
        "name": "p13_len_halt_reload",
        "title": "Length counter halt/reload races with a half-frame clock",
        "docs": ["https://www.nesdev.org/wiki/APU_Length_Counter"],
        "frames": 120,
        "ranges": [
            ("ld0", 0x0300, 8),
            ("ld1", 0x0310, 8),
            ("h1", 0x0320, 8),
            ("h0", 0x0330, 8),
        ],
        "builder": apu_probes.build_p13_len_halt_reload,
    },
    {
        "name": "p14_v_copy_delay",
        "title": "Second $2006 write t->v copy delay during rendering",
        "docs": ["https://www.nesdev.org/wiki/PPU_scrolling#Register_controls"],
        "frames": 120,
        "ranges": [("hit", 0x0300, 24)],
        "builder": ppu_probes.build_p14_v_copy_delay,
    },
    {
        "name": "p15_irq_clear_parity",
        "title": "Deferred $4015 IRQ flag clear on PUT vs GET cycles",
        "docs": ["https://www.nesdev.org/wiki/APU_Frame_Counter"],
        "frames": 120,
        "ranges": [
            ("rd_A", 0x0300, 4),
            ("rd_B", 0x0304, 4),
            ("cli_A", 0x0310, 4),
            ("cli_B", 0x0314, 4),
        ],
        "builder": apu_probes.build_p15_irq_clear_parity,
    },
    {
        "name": "p16_smb_sprite0_poll",
        "title": "SMB-style sprite 0 split polling loop and alignment sensitivity",
        "docs": [
            "https://www.nesdev.org/wiki/PPU_OAM#Sprite_zero_hits",
            "https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS",
        ],
        "frames": 200,
        "ranges": [
            ("set_iter", 0x0300, 9),
            ("clr_iter", 0x0310, 7),
            ("align", 0x0320, 4),
        ],
        "builder": ppu_probes.build_p16_smb_sprite0_poll,
    },
    {
        "name": "p17_mid_2000_nt",
        "title": "Mid-rendering $2000 nametable select write near horizontal copy (dot 257)",
        "docs": ["https://www.nesdev.org/wiki/PPU_scrolling#At_dot_257_of_each_scanline"],
        "frames": 120,
        "ranges": [("hit", 0x0300, 20)],
        "builder": ppu_probes.build_p17_mid_2000_nt,
    },
    {
        "name": "p18_io_latch_decay",
        "title": "PPU I/O latch decay duration (~0..1000 ms)",
        "docs": ["https://www.nesdev.org/wiki/PPU_registers"],
        "frames": 120,
        "ranges": [("latch", 0x0300, 11)],
        "builder": ppu_probes.build_p18_io_latch_decay,
    },
]

PROBES_BY_NAME = {p["name"]: p for p in PROBES}


def build_probe(name):
    return PROBES_BY_NAME[name]["builder"]()


def peek_addrs(probe):
    addrs = []
    for _, start, length in probe["ranges"]:
        addrs.extend(range(start, start + length))
    addrs.extend([DONE_LO, DONE_HI])
    return addrs


def extract_ranges(probe, ram):
    """Returns dict {label: list[int]} and done_ok bool from a 2048-byte RAM image."""
    done = (ram[DONE_LO], ram[DONE_HI]) == DONE_MAGIC
    data = {}
    for label, start, length in probe["ranges"]:
        data[label] = [ram[start + i] for i in range(length)]
    return data, done
