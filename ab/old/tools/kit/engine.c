/* The quick half of tools/kit/lift.py: runs instructions on sets of bytes for as long as nothing special
 * happens. Whatever isn't plain it leaves undone and hands back, before any of it has changed the state:
 * a read or write outside RAM and ROM, a guarded byte, a value that must be known and isn't, an opcode that it
 * doesn't have. At a branch that can go both ways it stops too, and `kit_fork` then makes two states of one. lift.py is the reference; tests/test_kit_lift.py runs
 * both on random programs and compares every field.
 *
 * A set of bytes is a number: 0 to 255 is the set with just that byte, 256 every byte, and the others are
 * given out in order as they come up. One table serves the process; it isn't safe for threads. */
#include <stdint.h>
#include <string.h>

#include "cpu6502.h"

#if defined(__GNUC__)
#define EXPORT __attribute__((visibility("default")))
#else
#define EXPORT
#endif

typedef uint64_t Set[4];
typedef uint16_t Id;
enum { ALL = 256, MAX_SETS = 65535, NO = 1, YES = 2, BOTH = 3, FULL = 65535 };

/* The fields of lift.py's Machine, in its order. */
typedef struct {
    int32_t lo, hi;             /* cycles, at least and at most */
    int32_t window[4];          /* where $8000, $A000, $C000 and $E000 stand in PRG ROM; -1: not known */
    uint32_t count;             /* instructions done here */
    uint16_t pc, sp, at;
    Id a, x, y;
    uint8_t n, z, c, v, i, d;   /* flags: NO, YES or BOTH */
    /* What is known beside the sets themselves, so that a branch can say more than its flag: Z and N (with
     * SETS_C also C) come from comparing the subject with `than`, and a register is equal to a cell of RAM. */
    uint8_t test, than;         /* the subject: 0 none, 1 a, 2 x, 3 y, or 4 the cell `spot` - 1 */
    uint16_t spot;
    uint16_t twin[3];           /* of a, x, y: 1 + the cell, or 0 */
    uint16_t roof;              /* no pull goes above this, and no store to the three bytes above it */
} Regs;
enum { A, X, Y, CELL = 4, SETS_C = 8 };

enum { STOP, HAND, CEILING, LIMIT, NO_ROOM, FORK };

/* --- the table of sets */

EXPORT uint64_t kit_sets[MAX_SETS][4];
EXPORT uint32_t kit_count;
static uint8_t sign_of[MAX_SETS], zero_of[MAX_SETS];
static Id up_of[MAX_SETS], down_of[MAX_SETS];
static Id find[1 << 18];
/* Results that were asked for before. A collision only costs time: the whole question is kept. */
typedef struct { uint64_t ask; Id r; uint8_t c; } Known;
static Known known[1 << 18];

static uint32_t mix(uint64_t h) { h ^= h >> 31; h *= 0x9E3779B97F4A7C15u; return (uint32_t)(h >> 40); }

EXPORT int kit_intern(const uint64_t s[4]) {
    uint32_t h = mix(s[0] ^ s[1] * 3 ^ s[2] * 0x10001 ^ s[3] * 0x5000000001u) & 0x3FFFF;
    for (; find[h]; h = (h + 1) & 0x3FFFF)
        if (!memcmp(kit_sets[find[h] - 1u], s, 32)) return find[h] - 1;
    if (kit_count == MAX_SETS) return -1;
    uint32_t i = kit_count++;
    memcpy(kit_sets[i], s, 32);
    find[h] = (Id)(i + 1);
    sign_of[i] = (uint8_t)((s[0] | s[1] ? NO : 0) | (s[2] | s[3] ? YES : 0));
    zero_of[i] = (uint8_t)(((s[0] & ~1ull) | s[1] | s[2] | s[3] ? NO : 0) | (s[0] & 1 ? YES : 0));
    up_of[i] = down_of[i] = FULL;
    return (int)i;
}

/* Empties the table but for the sets that are always there. Every number above 256 loses its meaning. */
EXPORT void kit_start(void) {
    kit_count = 0;
    memset(find, 0, sizeof find);
    memset(known, 0, sizeof known);
    for (int i = 0; i < 256; i++) { Set s = {0}; s[i >> 6] = 1ull << (i & 63); kit_intern(s); }
    Set all = {~0ull, ~0ull, ~0ull, ~0ull};
    kit_intern(all);
}

static void add(Set s, unsigned v) { s[v >> 6] |= 1ull << (v & 63); }
static void unite(Set s, Id i) { for (int k = 0; k < 4; k++) s[k] |= kit_sets[i][k]; }

static int members(Id i, uint8_t out[256]) {
    int n = 0;
    for (int k = 0; k < 4; k++)
        for (uint64_t w = kit_sets[i][k]; w; w &= w - 1) out[n++] = (uint8_t)(k * 64 + __builtin_ctzll(w));
    return n;
}

enum { UNITE = 1, ADD, CMP, AND, ORA, EOR, ROL, ROR };

static int combine(int op, Id x, Id y, int carry, Id *r, uint8_t *c) {
    uint64_t ask = (uint64_t)op << 40 | (uint64_t)carry << 36 | (uint64_t)x << 16 | y;
    Known *k = &known[mix(ask) & 0x3FFFF];
    if (k->ask != ask) {
        Set s = {0};
        uint8_t xs[256], ys[256], out = 0;
        int nx = members(x, xs), ny = members(y, ys);
        if (op == UNITE) { unite(s, x); unite(s, y); out = NO; }
        else for (int cy = 0; cy < 2; cy++) {
            if (!(carry >> cy & 1)) continue;
            for (int i = 0; i < nx; i++) for (int j = 0; j < ny; j++) {
                unsigned p = xs[i], q = ys[j], v = 0, k1 = 0;
                switch (op) {
                case ADD: v = p + q + (unsigned)cy; k1 = v > 255; break;
                case CMP: v = p - q; k1 = p >= q; break;
                case AND: v = p & q; break;
                case ORA: v = p | q; break;
                case EOR: v = p ^ q; break;
                case ROL: v = p << 1 | (unsigned)cy; k1 = p >> 7; break;
                default: v = p >> 1 | (unsigned)cy << 7; k1 = p & 1; break;
                }
                add(s, v & 255);
                out |= k1 ? YES : NO;
            }
        }
        int id = kit_intern(s);
        if (id < 0) return 0;
        k->ask = ask; k->r = (Id)id; k->c = out;
    }
    *r = k->r;
    if (c) *c = k->c;
    return 1;
}

static int counted(Id *memo, Id x, int by) {
    if (memo[x] == FULL) {
        Set s = {0};
        uint8_t xs[256];
        int n = members(x, xs);
        for (int i = 0; i < n; i++) add(s, (unsigned)(xs[i] + by) & 255);
        int id = kit_intern(s);
        if (id < 0) return 0;
        memo[x] = (Id)id;
    }
    return 1;
}

/* --- whole memories */

EXPORT int kit_join(Id *to, const Id *from, uint32_t n) {
    int changed = 0;
    for (uint32_t i = 0; i < n; i += 64) {
        uint32_t m = n - i < 64 ? n - i : 64;
        if (!memcmp(to + i, from + i, m * sizeof(Id))) continue;
        for (uint32_t j = i; j < i + m; j++) {
            if (to[j] == from[j]) continue;
            Id r, a = to[j] < from[j] ? to[j] : from[j], b = to[j] < from[j] ? from[j] : to[j];
            if (!combine(UNITE, a, b, NO, &r, 0)) return -1;
            changed += r != to[j];
            to[j] = r;
        }
    }
    return changed;
}

EXPORT int kit_covers(const Id *big, const Id *small, uint32_t n) {
    for (uint32_t i = 0; i < n; i++) {
        if (big[i] == small[i]) continue;
        for (int k = 0; k < 4; k++) if (kit_sets[small[i]][k] & ~kit_sets[big[i]][k]) return 0;
    }
    return 1;
}

/* --- instructions */

typedef struct { uint8_t op, mode, len, cycles, access; } Row;
#define ROW(code, name, mode, len, cycles, cross, access, tail, official) \
    {(official) ? OP_##name : OP_ILL, AM_##mode, len, cycles, ACCESS_##access},
static const Row ROWS[256] = {KIT_OPS(ROW)};

typedef struct {
    Regs *s;
    Id *ram;
    const uint8_t *prg, *guard, *mute;
    uint32_t cells;             /* 2048, or with cartridge RAM 2048 + 8192 */
    uint32_t size;
} Run;

static int bit(const uint8_t *map, uint32_t i) { return map[i >> 3] >> (i & 7) & 1; }

/* Whether an access to a port does nothing that the program could notice: a write is lost, a read gives any
 * byte. `mute` has a bit for each port and direction (lift.py, `mute_ports`). */
static int muted(const Run *r, uint32_t addr, int write) {
    if (addr < 0x2000 || addr >= 0x6000) return 0;
    uint32_t i = addr < 0x4000 ? addr & 7 : addr < 0x4020 ? 8 + (addr & 31) : 40;
    return bit(r->mute, i + (write ? 48 : 0));
}

/* The cell of RAM that an address names, or -1. */
static int32_t cell(const Run *r, uint32_t addr) {
    if (addr < 0x2000) return (int32_t)(addr & 0x7FF);
    if (addr >= 0x6000 && addr < 0x8000 && r->cells > 2048) return (int32_t)(addr - 0x6000 + 2048);
    return -1;
}

/* The set at an address of RAM or ROM, or -1. */
static int32_t peek(const Run *r, uint32_t addr) {
    if (addr >= 0x8000) {
        int32_t w = r->s->window[(addr >> 13) & 3];
        return w < 0 ? -1 : r->prg[((uint32_t)w + (addr & 0x1FFF)) % r->size];
    }
    int32_t c = cell(r, addr);
    return c < 0 ? -1 : r->ram[c];
}

/* The same with the ports that give any byte. */
static int32_t look(const Run *r, uint32_t addr) {
    int32_t v = peek(r, addr);
    return v < 0 && muted(r, addr, 0) ? ALL : v;
}

/* A pointer, whose high byte comes from the same page; -1 unless both bytes are known. */
static int32_t word(const Run *r, uint32_t addr) {
    int32_t lo = peek(r, addr), hi = peek(r, (addr & 0xFF00) | ((addr + 1) & 0xFF));
    return lo < 0 || hi < 0 || lo > 255 || hi > 255 ? -1 : hi << 8 | lo;
}

static void nz(Regs *s, Id v) { s->n = sign_of[v]; s->z = zero_of[v]; }

/* A register gets a value, and the flags with it. */
static void set(Regs *s, int reg, Id v, uint16_t twin) {
    *(reg == A ? &s->a : reg == X ? &s->x : &s->y) = v;
    s->twin[reg] = twin;
    s->test = (uint8_t)(reg + 1); s->than = 0;
    nz(s, v);
}

/* A store that needs the caller's rules. */
static int guarded(const Run *r, int32_t c) {
    uint32_t top = 0x100u + r->s->roof, i = (uint32_t)c;
    return c < 0 || bit(r->guard, i) || (i > top && i <= top + 3 && i < 0x200);
}

static void put(const Run *r, uint32_t c, Id v) {
    Regs *s = r->s;
    r->ram[c] = v;
    for (int k = 0; k < 3; k++) if (s->twin[k] == c + 1) s->twin[k] = 0;
    if ((s->test & 7) == CELL && s->spot == c + 1) s->test = 0;
}

/* Whether a read that the program doesn't mean, on the way to an indexed address, changes nothing; the same rule
 * as `harmless` in lift.py. */
static int harmless(const Run *r, uint32_t addr) {
    return !((addr >= 0x2000 && addr < 0x4000) || (addr >= 0x4014 && addr < 0x4020)) || muted(r, addr, 0);
}

/* What an instruction reads from memory, the cycles that a crossed page costs, and 1 + the cell if it is one
 * certain cell of RAM; -1: not plain. */
static int32_t load(const Run *r, int mode, uint32_t arg, int *least, int *most, uint16_t *twin) {
    const Regs *s = r->s;
    uint32_t mask = 0xFFFF;
    Id index;
    int32_t base = (int32_t)arg;
    *least = *most = 0;
    switch (mode) {
    case AM_ZP: case AM_ABS: *twin = (uint16_t)(cell(r, arg) + 1); return look(r, arg);
    case AM_IZX:
        if (s->x > 255) return -1;
        base = word(r, (arg + s->x) & 0xFF);
        if (base < 0) return -1;
        *twin = (uint16_t)(cell(r, (uint32_t)base) + 1);
        return look(r, (uint32_t)base);
    case AM_ZPX: index = s->x; mask = 0xFF; break;
    case AM_ZPY: index = s->y; mask = 0xFF; break;
    case AM_ABX: index = s->x; break;
    case AM_ABY: index = s->y; break;
    default: index = s->y; base = word(r, arg); break;
    }
    if (base < 0) return -1;
    uint8_t is[256];
    int n = index > 255 ? members(index, is) : (is[0] = (uint8_t)index, 1), cross = 0;
    Set all = {0};
    int32_t v = -1;
    for (int k = 0; k < n; k++) {
        uint32_t at = ((uint32_t)base + is[k]) & mask;
        int over = mask != 0xFF && ((at ^ (uint32_t)base) >> 8);
        if (over && !harmless(r, ((uint32_t)base & 0xFF00) | (at & 0xFF))) return -1;   /* the read before the carry */
        v = n > 1 ? peek(r, at) : look(r, at);
        if (v < 0) return -1;
        cross |= over ? YES : NO;
        if (n > 1) unite(all, (Id)v);
        else *twin = (uint16_t)(cell(r, at) + 1);
    }
    *least = cross == YES;
    *most = cross != NO;
    return n > 1 ? kit_intern(all) : v;
}

/* The RAM cell that a write goes to; -1: not plain, LOST: a mute port. */
enum { LOST = -2 };
static int32_t target(const Run *r, uint32_t addr) {
    int32_t c = cell(r, addr);
    return c < 0 && muted(r, addr, 1) ? LOST : c;
}

static int32_t place(const Run *r, int mode, uint32_t arg) {
    const Regs *s = r->s;
    int32_t base = (int32_t)arg;
    switch (mode) {
    case AM_ZP: case AM_ABS: return target(r, arg);
    case AM_ZPX: return s->x > 255 ? -1 : (int32_t)((arg + s->x) & 0xFF);
    case AM_ZPY: return s->y > 255 ? -1 : (int32_t)((arg + s->y) & 0xFF);
    case AM_IZX:
        if (s->x > 255) return -1;
        base = word(r, (arg + s->x) & 0xFF);
        return base < 0 ? -1 : target(r, (uint32_t)base);
    case AM_IZY: base = word(r, arg); break;
    default: break;
    }
    Id index = mode == AM_ABX ? s->x : s->y;
    if (base < 0 || index > 255) return -1;
    uint32_t at = ((uint32_t)base + index) & 0xFFFF;
    if (!harmless(r, ((uint32_t)base & 0xFF00) | (at & 0xFF))) return -1;    /* the read before the write */
    return target(r, at);
}

static int alu(Regs *s, int op, Id v, uint16_t twin) {
    Id r;
    uint8_t c;
    switch (op) {
    case OP_LDA: set(s, A, v, twin); return 1;
    case OP_LDX: set(s, X, v, twin); return 1;
    case OP_LDY: set(s, Y, v, twin); return 1;
    case OP_CMP: case OP_CPX: case OP_CPY: {
        int reg = op == OP_CMP ? A : op == OP_CPX ? X : Y;
        if (!combine(CMP, reg == A ? s->a : reg == X ? s->x : s->y, v, NO, &r, &c)) return 0;
        s->c = c; nz(s, r);
        s->test = v < 256 ? (uint8_t)((reg + 1) | SETS_C) : 0;
        s->than = v < 256 ? (uint8_t)v : 0;
        return 1;
    }
    case OP_AND: case OP_ORA: case OP_EOR:
        if (!combine(op == OP_AND ? AND : op == OP_ORA ? ORA : EOR, s->a, v, NO, &r, 0)) return 0;
        set(s, A, r, 0);
        return 1;
    case OP_SBC:
        if (!combine(EOR, v, 255, NO, &v, 0)) return 0;
        /* fall through */
    case OP_ADC:
        if (!combine(ADD, s->a, v, s->c, &r, &c)) return 0;
        s->v = s->a < 256 && v < 256 && r < 256 ? ((~(s->a ^ v) & (s->a ^ r) & 0x80) ? YES : NO) : BOTH;
        s->c = c;
        set(s, A, r, 0);
        return 1;
    default: {                                                                  /* BIT */
        if (!combine(AND, s->a, v, NO, &r, 0)) return 0;
        const uint64_t *w = kit_sets[v];
        s->n = sign_of[v];
        s->v = (uint8_t)((w[0] | w[2] ? NO : 0) | (w[1] | w[3] ? YES : 0));
        s->z = zero_of[r];
        s->test = 0;
        return 1;
    }
    }
}

/* What a shift, INC or DEC makes of a byte, with the carry; the caller sets the other flags. */
static int change(Regs *s, int op, Id v, Id *r) {
    if (op == OP_INC || op == OP_DEC) {
        Id *memo = op == OP_INC ? up_of : down_of;
        if (!counted(memo, v, op == OP_INC ? 1 : -1)) return 0;
        *r = memo[v];
    } else {
        int left = op == OP_ASL || op == OP_ROL, through = op == OP_ROL || op == OP_ROR;
        uint8_t c;
        if (!combine(left ? ROL : ROR, v, 0, through ? s->c : NO, r, &c)) return 0;
        s->c = c;
    }
    return 1;
}

static int count_reg(Regs *s, int reg, int up) {
    Id *memo = up ? up_of : down_of, v = reg == X ? s->x : s->y;
    if (!counted(memo, v, up ? 1 : -1)) return 0;
    set(s, reg, memo[v], 0);
    return 1;
}

/* The flag that a branch looks at, and what it has to be for the branch to be taken. */
static uint8_t *looks(Regs *s, int op, int *want) {
    *want = op == OP_BMI || op == OP_BVS || op == OP_BCS || op == OP_BEQ ? YES : NO;
    return op == OP_BPL || op == OP_BMI ? &s->n : op == OP_BVC || op == OP_BVS ? &s->v : op == OP_BCC || op == OP_BCS ? &s->c : &s->z;
}

/* A branch that can go only one way: 1. Both ways: 0. */
static int branch(Regs *s, int op, uint32_t arg, uint32_t next) {
    int want;
    uint8_t f = *looks(s, op, &want);
    if (f == BOTH) return 0;
    if (f != want) { s->pc = (uint16_t)next; return 1; }
    uint32_t to = (next + (arg < 128 ? arg : arg - 256u)) & 0xFFFF;
    int more = 1 + ((to ^ next) >> 8 != 0);
    s->lo += more; s->hi += more;
    s->pc = (uint16_t)to;
    return 1;
}

/* One instruction. HAND leaves the state as it was. */
static int step(const Run *r) {
    Regs *s = r->s, old = *s;
    uint32_t pc = s->pc, arg = 0;
    int32_t b = peek(r, pc);
    if (b < 0 || b > 255 || pc < 0x8000) return HAND;       /* code in RAM can change: not here */
    Row o = ROWS[b];
    if (o.op == OP_ILL) return HAND;
    for (int i = 1; i < o.len; i++) {
        int32_t q = pc + (uint32_t)i > 0xFFFF ? -1 : peek(r, pc + (uint32_t)i);
        if (q < 0) return HAND;
        arg |= (uint32_t)q << (8 * (i - 1));
    }
    uint32_t next = (pc + o.len) & 0xFFFF;
    int least = 0, most = 0, ok = 1;
    switch (o.op) {
    case OP_BPL: case OP_BMI: case OP_BVC: case OP_BVS: case OP_BCC: case OP_BCS: case OP_BNE: case OP_BEQ:
        if (!branch(s, o.op, arg, next)) { *s = old; return FORK; }
        s->at = (uint16_t)pc; s->lo += o.cycles; s->hi += o.cycles;
        return STOP;
    case OP_STA: case OP_STX: case OP_STY: {
        int32_t c = place(r, o.mode, arg);
        if (c == LOST) break;
        if (guarded(r, c)) { *s = old; return HAND; }
        put(r, (uint32_t)c, o.op == OP_STA ? s->a : o.op == OP_STX ? s->x : s->y);
        s->twin[o.op == OP_STA ? A : o.op == OP_STX ? X : Y] = (uint16_t)(c + 1);
        break;
    }
    case OP_ASL: case OP_LSR: case OP_ROL: case OP_ROR: case OP_INC: case OP_DEC: {
        Id v;
        if (o.mode == AM_ACC) { ok = change(s, o.op, s->a, &v); if (ok) set(s, A, v, 0); break; }
        int32_t c = place(r, o.mode, arg);
        if (guarded(r, c)) { *s = old; return HAND; }
        ok = change(s, o.op, r->ram[c], &v);
        if (!ok) break;
        put(r, (uint32_t)c, v);
        s->test = CELL; s->than = 0; s->spot = (uint16_t)(c + 1);
        nz(s, v);
        break;
    }
    case OP_INX: ok = count_reg(s, X, 1); break;
    case OP_INY: ok = count_reg(s, Y, 1); break;
    case OP_DEX: ok = count_reg(s, X, 0); break;
    case OP_DEY: ok = count_reg(s, Y, 0); break;
    case OP_TAX: set(s, X, s->a, s->twin[A]); break;
    case OP_TAY: set(s, Y, s->a, s->twin[A]); break;
    case OP_TXA: set(s, A, s->x, s->twin[X]); break;
    case OP_TYA: set(s, A, s->y, s->twin[Y]); break;
    case OP_TSX: set(s, X, s->sp, 0); break;
    case OP_CLC: s->c = NO; s->test &= 7; break;
    case OP_SEC: s->c = YES; s->test &= 7; break;
    case OP_CLV: s->v = NO; break;
    case OP_CLD: s->d = NO; break;
    case OP_SED: s->d = YES; break;
    case OP_SEI: s->i = YES; break;
    case OP_NOP: break;
    case OP_PHA:
        if (!s->sp) { *s = old; return HAND; }
        put(r, 0x100u + s->sp--, s->a);
        break;
    case OP_PLA:
        if (s->sp >= s->roof) { *s = old; return HAND; }
        s->sp++;
        set(s, A, r->ram[0x100 + s->sp], (uint16_t)(0x101 + s->sp));
        break;
    case OP_JMP:
        if (o.mode == AM_JMP_IND) {
            int32_t w = word(r, arg);
            if (w < 0) { *s = old; return HAND; }
            next = (uint32_t)w;
        } else next = arg;
        break;
    case OP_JSR:
        if (s->sp < 2) { *s = old; return HAND; }
        put(r, 0x100u + s->sp--, (Id)((next - 1) >> 8 & 0xFF));
        put(r, 0x100u + s->sp--, (Id)((next - 1) & 0xFF));
        next = arg;
        break;
    case OP_RTS: {
        if (s->sp + 2 > s->roof) { *s = old; return HAND; }
        Id lo = r->ram[0x101 + s->sp], hi = r->ram[0x102 + s->sp];
        if (lo > 255 || hi > 255) { *s = old; return HAND; }
        s->sp = (uint16_t)(s->sp + 2);
        next = ((uint32_t)hi << 8 | lo) + 1;
        break;
    }
    case OP_ORA: case OP_AND: case OP_EOR: case OP_ADC: case OP_SBC: case OP_CMP: case OP_CPX: case OP_CPY: case OP_BIT:
    case OP_LDA: case OP_LDX: case OP_LDY: {
        uint16_t twin = 0;
        int32_t v = o.mode == AM_IMM ? (int32_t)arg : load(r, o.mode, arg, &least, &most, &twin);
        if (v < 0) { *s = old; return kit_count == MAX_SETS ? NO_ROOM : HAND; }
        ok = alu(s, o.op, (Id)v, twin);
        break;
    }
    default: *s = old; return HAND;                         /* TXS, CLI, PHP, PLP, RTI, BRK */
    }
    if (!ok) { *s = old; return NO_ROOM; }
    s->at = (uint16_t)pc;
    s->pc = (uint16_t)next;
    s->lo += o.cycles + least; s->hi += o.cycles + most;
    return STOP;
}

/* Runs until the program counter is at one of `stops` (after at least one instruction) or at one of `traps`
 * (before the first one too), `hi` reaches the ceiling, or an instruction isn't plain. */
EXPORT int kit_run(Regs *s, Id *ram, uint32_t cells, const uint8_t *prg, uint32_t size, const uint8_t *stops,
                   const uint8_t *traps, const uint8_t *guard, const uint8_t *mute, int32_t ceiling, uint32_t limit) {
    Run r = {s, ram, prg, guard, mute, cells, size};
    s->count = 0;
    while (s->count < limit) {
        if (bit(traps, s->pc)) return HAND;
        int done = step(&r);
        if (done != STOP) return done;
        s->count++;
        if (s->hi >= ceiling) return CEILING;
        if (bit(stops, s->pc)) return STOP;
    }
    return LIMIT;
}

/* The bytes for which a compare with `than` leaves a flag at `value`. */
static void when(Set out, const Regs *s, const uint8_t *flag, int value) {
    memset(out, 0, sizeof(Set));
    for (unsigned v = 0; v < 256; v++) {
        int yes = flag == &s->z ? v == s->than : flag == &s->c ? v >= s->than : (int)((v - s->than) >> 7 & 1);
        if (yes == (value == YES)) add(out, v);
    }
}

/* A flag turns out to be `value`: so does what it was made from, in every place (`know` in lift.py). */
static int know(Regs *s, Id *ram, uint8_t *flag, int value) {
    *flag = (uint8_t)value;
    if (!s->test || flag == &s->v || (flag == &s->c && !(s->test & SETS_C))) return 1;
    int k = (s->test & 7) - 1;
    uint16_t twin = k == CELL - 1 ? s->spot : s->twin[k];
    Id *reg[3] = {&s->a, &s->x, &s->y};
    Set can;
    when(can, s, flag, value);
    for (int i = 0; i < 3; i++)
        if (i == k || (twin && s->twin[i] == twin)) for (int j = 0; j < 4; j++) can[j] &= kit_sets[*reg[i]][j];
    if (twin) for (int j = 0; j < 4; j++) can[j] &= kit_sets[ram[twin - 1]][j];
    if (!(can[0] | can[1] | can[2] | can[3])) return 0;
    int id = kit_intern(can);
    if (id < 0) return 0;
    for (int i = 0; i < 3; i++) if (i == k || (twin && s->twin[i] == twin)) *reg[i] = (Id)id;
    if (twin) ram[twin - 1] = (Id)id;
    uint8_t *all[3] = {&s->n, &s->z, &s->c};
    for (int g = 0; g < (s->test & SETS_C ? 3 : 2); g++) {
        Set yes;
        uint8_t may = 0;
        when(yes, s, all[g], YES);
        for (int j = 0; j < 4; j++) may |= (uint8_t)((can[j] & yes[j] ? YES : 0) | (can[j] & ~yes[j] ? NO : 0));
        *all[g] &= may;
    }
    return 1;
}

/* The branch at which `kit_run` has stopped with FORK: `s` goes along with it, and `other`, a copy of it, doesn't.
 * 0: something is wrong, and both are spoilt. */
EXPORT int kit_fork(Regs *s, Id *ram, Regs *other, Id *others, const uint8_t *prg, uint32_t size) {
    Run r = {s, ram, prg, 0, 0, 2048, size};
    Row o = ROWS[peek(&r, s->pc)];
    uint32_t next = s->pc + 2u;
    int want, arg = peek(&r, s->pc + 1u);
    s->at = other->at = s->pc;
    s->lo += o.cycles; s->hi += o.cycles; other->lo += o.cycles; other->hi += o.cycles;
    other->pc = (uint16_t)next;
    uint8_t *flag = looks(s, o.op, &want), *its = looks(other, o.op, &want);
    if (!know(other, others, its, BOTH ^ want) || !know(s, ram, flag, want)) return 0;
    return branch(s, o.op, (uint32_t)arg, next);
}
