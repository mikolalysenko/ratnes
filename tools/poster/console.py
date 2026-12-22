"""The rest of the console as the poster prints it: picture, sound, bus, DMA, controllers, cartridges.

Strings in the language of model.py. `verify_console.py` compares them with the AnTT specifications.
Extra notation: bit(x, k) is x_k, bit k of x; vv.X is a field of the scroll register v; 2 ** k a power.
Every state variable is a number; flags are 0 or 1.
"""

# ================================================================ the picture, as a function of (x, y)
# SX, SY: the scroll position. VRAM is indexed by PPU address, CHR too, PAL by 0..31, OAM by 0..255.
SCROLLED = ("256 * tt.N0 + 8 * tt.X + z", "240 * tt.N1 + 8 * tt.Y + tt.y")  # SX, SY, if the game leaves t alone
SCROLL = "u = (x + SX) % 512; w = (y + SY) % 480"
TILE = "X = u // 8 % 32; Y = w // 8 % 30; n = u // 256 + 2 * (w // 240)"
NAME = "VRAM[0x2000 + 1024 * n + 32 * Y + X]"
ATTR = "VRAM[0x23C0 + 1024 * n + 8 * (Y // 4) + X // 4] // 2 ** (2 * (X // 2 % 2) + 4 * (Y // 2 % 2)) % 4"
PATT = "4096 * bit(ctrl, 4) + 16 * T + w % 8"
SHAPE = "bit(CHR[b], 7 - u % 8) + 2 * bit(CHR[b + 8], 7 - u % 8)"
# a sprite's four bytes are Yi, Ti, Ai, Xi; H is 8 or 16
HEIGHT = "8 + 8 * bit(ctrl, 5)"
ROW = "y - 1 - Yi"
FLIP_R = "H - 1 - (y - 1 - Yi) if bit(Ai, 7) else y - 1 - Yi"
FLIP_Q = "x - Xi if bit(Ai, 6) else 7 - (x - Xi)"
SPR8 = "4096 * bit(ctrl, 3) + 16 * Ti + r"
SPR16 = "4096 * (Ti % 2) + 16 * (Ti - Ti % 2 + r // 8) + r % 8"
SPRITE = "bit(CHR[bi], q) + 2 * bit(CHR[bi + 8], q)"
MUX = [("PAL[16 + 4 * (Ai % 4) + s]", "s != 0 and (bit(Ai, 5) == 0 or c == 0)"), ("PAL[4 * a + c]", "c != 0"), ("PAL[0]", None)]
HIT = "s != 0 and c != 0 and x != 255"  # for sprite 0
MIRROR = dict(horizontal="1024 * (n // 2)", vertical="1024 * (n % 2)", lower="0", upper="1024")
PALIDX = "i - 16 if i >= 16 and i % 4 == 0 else i"

# ================================================================ one dot
# v and t: 15 bits, fields X (5), Y (5), N (2, N0 across, N1 down), y (3)
NTA = "0x2000 + vv % 4096"
ATA = "0x23C0 + 1024 * vv.N + 8 * (vv.Y // 4) + vv.X // 4"
PTA = "4096 * bit(ctrl, 4) + 16 * T + vv.y"
RIGHT = "if vv.X == 31: vv.X = 0; vv.N0 = 1 - vv.N0\nelse: vv.X = vv.X + 1"
DOWN = "if vv.y < 7: vv.y = vv.y + 1\nelse:\n vv.y = 0\n if vv.Y == 29: vv.Y = 0; vv.N1 = 1 - vv.N1\n else: vv.Y = (vv.Y + 1) % 32"
SHIFT = "p0 = 2 * p0 % 65536; p1 = (2 * p1 + 1) % 65536; a0 = (2 * a0 + a0 % 2) % 65536; a1 = (2 * a1 + a1 % 2) % 65536"
FETCH = [(2, "T = BUS[NT]"), (4, "a = BUS[AT] // 2 ** (2 * (vv.X // 2 % 2) + 4 * (vv.Y // 2 % 2)) % 4"), (6, "lo = BUS[PT]"), (0, "hi = BUS[PT + 8]; load; right")]
LOAD = "p0 = p0 - p0 % 256 + lo; p1 = p1 - p1 % 256 + hi; a0 = a0 - a0 % 256 + 255 * bit(a, 0); a1 = a1 - a1 % 256 + 255 * bit(a, 1)"
COPYX, COPYY = "vv.X = tt.X; vv.N0 = tt.N0", "vv.Y = tt.Y; vv.N1 = tt.N1; vv.y = tt.y"
DOTC, DOTA = "bit(p0, 15 - z) + 2 * bit(p1, 15 - z)", "bit(a0, 15 - z) + 2 * bit(a1, 15 - z)"
BLANK, PRE = "VB = 1", "VB = 0; S0 = 0; OV = 0"
NMI = "VB == 1 and bit(ctrl, 7) == 1"

# registers, outside rendering: reads give (value, change), writes only a change. d is the byte written
STATUS = ("128 * VB + 64 * S0 + 32 * OV + io % 32", "VB = 0; ww = 0")
PREG = {0: "ctrl = d; tt.N = d % 4", 1: "mask = d", 3: "o = d", 4: "OAM[o] = d; o = (o + 1) % 256",
        5: ("tt.X = d // 8; z = d % 8; ww = 1", "tt.Y = d // 8; tt.y = d % 8; ww = 0"),
        6: ("tt = tt % 256 + 256 * (d % 64); ww = 1", "tt = tt - tt % 256 + d; vv = tt; ww = 0"),
        7: "BUS[vv % 16384] = d; vv = (vv + 1 + 31 * bit(ctrl, 2)) % 32768"}
READ7 = "buf = BUS[vv % 16384]; vv = (vv + 1 + 31 * bit(ctrl, 2)) % 32768"

# ================================================================ sound
LEN = (10, 254, 20, 2, 40, 4, 80, 6, 160, 8, 60, 10, 14, 12, 26, 14, 12, 16, 24, 18, 48, 20, 96, 22, 192, 24, 72, 26, 16, 28, 32, 30)
NOISE = (4, 8, 16, 32, 64, 96, 128, 160, 202, 254, 380, 508, 762, 1016, 2034, 4068)
RATE = (428, 380, 340, 320, 286, 254, 226, 214, 190, 160, 142, 128, 106, 84, 72, 54)
DUTY = (0, 1, 0, 0, 0, 0, 0, 0, 0, 1, 1, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 0, 0, 0, 1, 0, 0, 1, 1, 1, 1, 1)
# length counter n; e: enabled; k: a value waiting to be loaded; h1: the halt flag waiting
LENGTH_H = "n0 = n; n = max(n - 1, 0) if h == 0 else n"
LENGTH_END = "if k != 0 and e and (not half or n0 == 0): n = k"
LENGTH_END2 = "k = 0; h = h1"
LENGTH_LOAD = "if e: k = LEN[d // 8]"
LENGTH_ON = "e = bit(d, i); n = n if e else 0; k = k if e else 0"
ENV_Q = "if start: start = 0; g = 15; D = V\nelif D > 0: D = D - 1\nelse: D = V; g = g - 1 if g > 0 else 15 * loop"
ENV_OUT = "V if const else g"
SWEEP_T = "max(P - P // 2 ** s - one, 0) if neg else P + P // 2 ** s"
SWEEP_M = "P < 8 or R > 2047"
SWEEP_H = ["if D == 0 and on and s != 0 and not mute: P = R", "if D == 0 or reload: D = p; reload = 0\nelse: D = D - 1"]
PULSE = "if C == 0: C = P; j = (j + 1) % 8\nelse: C = C - 1"
PULSE_OUT = "0 if n == 0 or mute or DUTY[8 * duty + j] == 0 else E"
TRI = "if C == 0: C = P; j = (j + (n > 0 and l > 0)) % 32\nelse: C = C - 1"
TRI_Q = "l = r if reload else max(l - 1, 0); reload = reload and h1"
TRI_OUT = "15 - j if j < 16 else j - 16"
NOISE_C = "if C == 0: C = NOISE[p] - 1; s = s // 2 + 2 ** 14 * (bit(s, 0) ^ bit(s, 1 + 5 * mode))\nelse: C = C - 1"
NOISE_OUT = "0 if n == 0 or bit(s, 0) == 1 else E"
DMC_C = "if C == 0: C = RATE[r] - 1; output\nelse: C = C - 1"
DMC_OUT = ["if quiet: pass\nelif bit(s, 0) == 1 and l <= 125: l = l + 2\nelif bit(s, 0) == 0 and l >= 2: l = l - 2", "s = s // 2; c = c - 1",
           "if c == 0 and b == None: c = 8; quiet = 1\nelif c == 0: c = 8; quiet = 0; s = b; b = None"]
DMC_ASK = "b == None and R > 0"
DMC_GOT = ["b = d; R = R - 1", "A = 0x8000 if A == 0xFFFF else A + 1", "if R == 0 and loop: A = A0; R = L\nelif R == 0 and ien: irq = 1"]
# registers: byte offset -> change; `load` is LENGTH_LOAD
PER = "P = P - P % 256 + d"
PERHI = "P = 256 * (d % 8) + P % 256; load"
AREG = {
    "pulse": {0: "duty = d // 64; loop = bit(d, 5); h1 = bit(d, 5); const = bit(d, 4); V = d % 16", 1: "on = bit(d, 7); p = d // 16 % 8; neg = bit(d, 3); s = d % 8; reload = 1", 2: PER, 3: PERHI + "; j = 0; start = 1"},
    "tri": {0: "h1 = bit(d, 7); r = d % 128", 2: PER, 3: PERHI + "; reload = 1"},
    "noise": {0: "loop = bit(d, 5); h1 = bit(d, 5); const = bit(d, 4); V = d % 16", 2: "mode = bit(d, 7); p = d % 16", 3: "load; start = 1"},
    "dmc": {0: "ien = bit(d, 7); irq = irq and ien; loop = bit(d, 6); r = d % 16", 1: "l = d % 128", 2: "A0 = 0xC000 + 64 * d", 3: "L = 16 * d + 1"}}
DMC_ON = "irq = 0; A = A0 if on and R == 0 else A; R = 0 if not on else L if R == 0 else R"
FRAME = [(7457, "1", 0), (14913, "1", 1), (22371, "1", 0)]  # cycle, quarter, half; both modes
FRAME4 = [(29828, 0, 0, "firq = 1"), (29829, 1, 1, "firq = 1"), (29830, 0, 0, "firq = 1 - inh; c = 0")]
FRAME5 = [(37281, 1, 1, ""), (37282, 0, 0, "c = 0")]
FRAME_W = "inh = bit(d, 6); firq = firq and not inh"
APU_IRQ = "firq and not inh or irq"
STATUS15 = "16 * (R > 0) + 64 * firq + 128 * irq"  # and bit i for length counter i; then firq is cleared at the next even cycle

# ================================================================ bus, DMA, controllers
MAP_R = [(0x0000, 0x1FFF, "RAM[a % 2048]"), (0x2000, 0x3FFF, "PPU, register a % 8"), (0x4015, 0x4015, "sound status"), (0x4016, 0x4017, "controllers"), (0x4020, 0xFFFF, "cartridge")]
PAD = "s = s // 2 + 128"   # after a read of $4016, whose bit 0 is s mod 2
DMA_LEN = "513 + odd"

# ================================================================ cartridges
# pick(ROM, k, b, a) is byte a of bank b, banks of k bytes. A write is to a >= 0x8000
PICK = "ROM[b % (SIZE // K) * K + a % K]"
SIMPLE = {  # state, write, PRG bank size and bank, CHR bank size and bank, mirroring
    "NROM": (0, "", 16384, "a // 16384 % 2", 8192, "0", None),
    "UxROM": (2, "b = d", 16384, "b if a < 0xC000 else LAST", 8192, "0", None),
    "CNROM": (3, "b = d", 16384, "a // 16384 % 2", 8192, "b", None),
    "AxROM": (7, "b = d % 8; g = bit(d, 4)", 32768, "b", 8192, "0", "g"),
    "GxROM": (66, "b = d // 16 % 4; c = d % 4", 32768, "b", 8192, "c", None),
    "MMC1": (1, None, 16384, None, 4096, None, None), "MMC3": (4, None, 8192, None, 1024, None, None)}
MMC1_W = "if bit(d, 7): s = 0; k = 0; f[0] = f[0] | 12\nelse: s = s // 2 + 16 * (d % 2); k = k + 1"
MMC1_5 = "if k == 5: f[a // 8192 % 4] = s; s = 0; k = 0"
MMC1_PRG = [("f[3] % 16 - f[3] % 2 + a // 16384 % 2", "bit(f0, 3) == 0"), ("f[3] % 16 if a >= 0xC000 else 0", "bit(f0, 2) == 0"), ("f[3] % 16 if a < 0xC000 else LAST", None)]
MMC1_CHR = [("f[1] - f[1] % 2 + a // 4096", "bit(f0, 4) == 0"), ("f[1 + a // 4096]", None)]
MMC3_W = {(0, 0): "sel = d", (0, 1): "f[sel % 8] = d", (1, 0): "mir = d % 2", (1, 1): "ram = bit(d, 7); prot = bit(d, 6)", (2, 0): "latch = d", (2, 1): "cnt = 0; reload = 1", (3, 0): "on = 0; irq = 0", (3, 1): "on = 1"}
MMC3_PRG = ("f[6]", "f[7]", "LAST - 1", "LAST")          # slot (a - 0x8000) // 8192, slots 0 and 2 exchanged if sel_6
MMC3_CHR = ("f[0] - f[0] % 2", "f[0] - f[0] % 2 + 1", "f[1] - f[1] % 2", "f[1] - f[1] % 2 + 1", "f[2]", "f[3]", "f[4]", "f[5]")  # slot a // 1024 ^ 4 sel_7
MMC3_IRQ = ["if cnt == 0 or reload: cnt = latch; reload = 0\nelse: cnt = cnt - 1", "if cnt == 0 and on: irq = 1"]
MIX = r"\frac{95.88}{8128/(p_1+p_2)+100}+\frac{159.79}{1/(t/8227+n/12241+d/22638)+100}"
