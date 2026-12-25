// ai.h: known-bits interpreter of the lifted machine, the same transfer functions as the checker's abs_step (no ticks, no costs).
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
#include <vector>
#include <unordered_map>
typedef uint8_t u8; typedef uint16_t u16;
struct B { u8 v, m; };
static inline B ex(u8 v) { return {v, 255}; } static const B UN = {0, 0};
static inline bool kn(B b) { return b.m == 255; }
static inline B jn(B a, B b) { u8 m = a.m & b.m & ~(a.v ^ b.v); return {(u8)(a.v & m), m}; }
static inline int bit(B b, int i) { return (b.m >> i & 1) ? (b.v >> i & 1) : 2; }
static inline B sb(B b, int i, int t) { u8 k = 1 << i; b.v &= ~k; b.m &= ~k; if (t != 2) { b.m |= k; if (t) b.v |= k; } return b; }
static u8 prg[32768];
struct St { u8 v[2048], m[2048]; B a, x, y, s, p; u16 pc; };
static bool RS[2048], RON = false;
static inline B rd(const St &s, u16 ad) { if (ad < 0x2000) { if (RON) RS[ad & 2047] = true; return {s.v[ad & 2047], s.m[ad & 2047]}; } if (ad >= 0x8000) return ex(prg[ad - 0x8000]); if (ad == 0x4016 || ad == 0x4017) return {0, 0x1E}; return UN; }
static const char *err = nullptr; static u16 errpc;
static inline void wr(St &s, u16 ad, B b) { if (ad < 0x2000) { s.v[ad & 2047] = b.v; s.m[ad & 2047] = b.m; } if (ad == 0x4015 && bit(b, 4) != 0) err = "dmc"; }
static inline B nz(B p, B r) { int z = r.v ? 0 : (r.m == 255 ? 1 : 2); return sb(sb(p, 1, z), 7, bit(r, 7)); }
static B add(B a, B b, int c, int &co, int &ov) {
    B r = UN; for (int i = 0; i < 8; i++) { int x = bit(a, i), y = bit(b, i); int lo = (x == 1) + (y == 1) + (c == 1), hi = (x > 0) + (y > 0) + (c > 0);
        if (lo == hi) r = sb(r, i, lo & 1); int n = lo >= 2 ? 1 : hi < 2 ? 0 : 2; c = n; }
    co = c; int a7 = bit(a, 7), b7 = bit(b, 7), s7 = bit(r, 7); auto X = [](int p, int q) { return p == 2 || q == 2 ? 2 : p ^ q; }; int e = X(a7, b7), f = X(a7, s7); int ne = e == 2 ? 2 : !e;
    ov = (ne == 0 || f == 0) ? 0 : (ne == 2 || f == 2) ? 2 : 1; return r; }
static inline B nt(B b) { return {(u8)(~b.v & b.m), b.m}; }
static inline B orb(B a, B b) { u8 one = a.v | b.v, zero = (a.m & ~a.v) & (b.m & ~b.v); return {one, (u8)(one | zero)}; }
static inline B anb(B a, B b) { u8 one = a.v & b.v, zero = (a.m & ~a.v) | (b.m & ~b.v); return {one, (u8)(one | zero)}; }
static inline B eob(B a, B b) { u8 m = a.m & b.m; return {(u8)((a.v ^ b.v) & m), m}; }
static B cmpp(B p, B l, B v) { int c, o; B d = add(l, nt(v), 1, c, o); return nz(sb(p, 0, c), d); }
// addressing: 0 imm 1 zp 2 zpx 3 zpy 4 abs 5 abx 6 aby 7 izx 8 izy
struct Ea { int kind; u16 ad; B idx; bool wrap; }; // kind 0 exact, 1 masked ram, 2 rom range, 3 any, 4 range, -1 fail
static u16 rlo, rcount;
static Ea ea(const St &s, int mode, bool write) {
    u16 pc = s.pc; u8 b1 = rd(s, pc + 1).v, b2 = rd(s, pc + 2).v; u16 ab = b1 | b2 << 8;
    switch (mode) { case 0: return {0, (u16)(pc + 1), UN, 0}; case 1: return {0, b1, UN, 0}; case 4: return {0, ab, UN, 0};
    case 2: case 3: { B i = mode == 2 ? s.x : s.y; if (kn(i)) return {0, (u8)(b1 + i.v), UN, 0}; return {1, b1, i, true}; }
    case 5: case 6: { B i = mode == 5 ? s.x : s.y; if (kn(i)) return {0, (u16)(ab + i.v), UN, 0}; if (ab < 0x1F00) return {1, ab, i, false}; if (ab >= 0x8000 && ab <= 0xFEFF) return {2, 0, UN, 0}; if (!write && ab >= 0x8000) return {5, ab, i, false}; return {-1, 0, UN, 0}; }
    case 7: { if (!kn(s.x)) return {-1}; B l = rd(s, (u8)(b1 + s.x.v)), h = rd(s, (u8)(b1 + s.x.v + 1)); if (!kn(l) || !kn(h)) return {-1}; return {0, (u16)(l.v | h.v << 8), UN, 0}; }
    default: { B l = rd(s, b1), h = rd(s, (u8)(b1 + 1)); if (!kn(l) || !kn(h)) { if (!write) return {3}; int hm = h.v | (255 - h.m); if (hm >= 0x1F) return {-1}; int lo = h.v * 256 + l.v + s.y.v, hi = hm * 256 + (l.v | (255 - l.m)) + (s.y.v | (255 - s.y.m)); if (hi - lo + 1 > 2048) return {-1}; rlo = lo; rcount = hi - lo + 1; return {4}; }
        u16 b = l.v | h.v << 8; if (kn(s.y)) return {0, (u16)(b + s.y.v), UN, 0}; if (b < 0x1F00) return {1, b, s.y, false}; if (b >= 0x8000 && b <= 0xFEFF) return {2}; if (!write) return {3}; return {-1}; } } }
static B load(const St &s, const Ea &e) { if (e.kind == 0) return rd(s, e.ad); if (e.kind != 1 && e.kind != 5) return UN; bool any = false; B r = UN; for (int k = 0; k < 256; k++) if ((k & e.idx.m) == e.idx.v) { B b = rd(s, e.wrap ? (u8)(e.ad + k) : (u16)(e.ad + k)); r = any ? jn(r, b) : b; any = true; } return r; }
static void store(St &s, const Ea &e, B v) { if (e.kind == 0) wr(s, e.ad, v); else if (e.kind == 1) { for (int k = 0; k < 256; k++) if ((k & e.idx.m) == e.idx.v) { u16 a = (e.wrap ? (u8)(e.ad + k) : (u16)(e.ad + k)) & 2047; B b = jn({s.v[a], s.m[a]}, v); s.v[a] = b.v; s.m[a] = b.m; } } else if (e.kind == 4) for (int k = 0; k < rcount; k++) { s.v[(rlo + k) & 2047] = 0; s.m[(rlo + k) & 2047] = 0; } }
// One instruction. Returns the number of successors (0 = fail, err set).
static int step(const St &c, St *o) {
    err = nullptr; errpc = c.pc; u8 op = rd(c, c.pc).v; u16 pc = c.pc; B v; int co, ov; o[0] = c; St &r = o[0];
    auto push = [&](St &t, B b) { wr(t, 0x100 + t.s.v, b); t.s = ex(t.s.v - 1); };
    static const int len[9] = {2, 2, 2, 2, 3, 3, 3, 2, 2};
    int aaa = op >> 5, bbb = op >> 2 & 7, cc = op & 3;
    if (cc == 1) { static const int md[8] = {7, 1, 0, 4, 8, 2, 6, 5}; int m = md[bbb]; if (op == 0x89) { err = "op"; return 0; } bool w = aaa == 4; Ea e = ea(c, m, w); if (e.kind < 0) { err = "address"; return 0; } r.pc = pc + len[m];
        if (w) { store(r, e, c.a); return err ? 0 : 1; } v = load(c, e);
        switch (aaa) { case 0: r.a = orb(c.a, v); break; case 1: r.a = anb(c.a, v); break; case 2: r.a = eob(c.a, v); break; case 3: r.a = add(c.a, v, bit(c.p, 0), co, ov); r.p = sb(sb(r.p, 0, co), 6, ov); break;
        case 5: r.a = v; break; case 6: r.p = cmpp(r.p, c.a, v); return 1; default: r.a = add(c.a, nt(v), bit(c.p, 0), co, ov); r.p = sb(sb(r.p, 0, co), 6, ov); } r.p = nz(r.p, r.a); return 1; }
    auto shift = [&](int k, B b, B &p) { int c0 = bit(p, 0); B n; int cy; if (k < 2) { cy = bit(b, 7); n = {(u8)(b.v << 1), (u8)(b.m << 1)}; n = sb(n, 0, k ? c0 : 0); } else { cy = bit(b, 0); n = {(u8)(b.v >> 1), (u8)(b.m >> 1)}; n = sb(n, 7, k == 3 ? c0 : 0); } p = nz(sb(p, 0, cy), n); return n; };
    int d;
    if (cc == 2 && (bbb & 1)) { int m = bbb == 1 ? 1 : bbb == 3 ? 4 : bbb == 5 ? ((aaa == 4 || aaa == 5) ? 3 : 2) : (aaa == 5 ? 6 : 5); if (op == 0x9E) { err = "op"; return 0; } bool w = aaa != 5; Ea e = ea(c, m, w); if (e.kind < 0) { err = "address"; return 0; } r.pc = pc + len[m];
        if (aaa == 4) { store(r, e, c.x); return err ? 0 : 1; } v = load(c, e); if (aaa == 5) { r.x = v; r.p = nz(r.p, v); return 1; }
        B n; if (aaa < 4) n = shift(aaa, v, r.p); else { n = add(v, aaa == 7 ? ex(1) : ex(255), 0, d, ov); r.p = nz(r.p, n); } store(r, e, n); return err ? 0 : 1; }
    switch (op) {
    case 0x0A: case 0x2A: case 0x4A: case 0x6A: r.a = shift(aaa, c.a, r.p); r.pc++; return 1;
    case 0xA2: r.x = rd(c, pc + 1); r.p = nz(r.p, r.x); r.pc += 2; return 1; case 0xA0: r.y = rd(c, pc + 1); r.p = nz(r.p, r.y); r.pc += 2; return 1;
    case 0xA4: case 0xAC: case 0xB4: case 0xBC: { int m = op == 0xA4 ? 1 : op == 0xAC ? 4 : op == 0xB4 ? 2 : 5; Ea e = ea(c, m, false); if (e.kind < 0) { err = "address"; return 0; } r.y = load(c, e); r.p = nz(r.p, r.y); r.pc += len[m]; return 1; }
    case 0x84: case 0x8C: case 0x94: { int m = op == 0x84 ? 1 : op == 0x8C ? 4 : 2; Ea e = ea(c, m, true); store(r, e, c.y); r.pc += len[m]; return err ? 0 : 1; }
    case 0xC0: case 0xC4: case 0xCC: case 0xE0: case 0xE4: case 0xEC: { int m = (op & 15) == 0 ? 0 : (op & 15) == 4 ? 1 : 4; r.p = cmpp(r.p, op < 0xE0 ? c.y : c.x, load(c, ea(c, m, false))); r.pc += len[m]; return 1; }
    case 0x24: case 0x2C: { int m = op == 0x24 ? 1 : 4; v = load(c, ea(c, m, false)); B a = anb(c.a, v); int z = a.v ? 0 : a.m == 255 ? 1 : 2; r.p = sb(sb(sb(r.p, 1, z), 6, bit(v, 6)), 7, bit(v, 7)); r.pc += len[m]; return 1; }
    case 0xE8: r.x = add(c.x, ex(1), 0, d, ov); r.p = nz(r.p, r.x); r.pc++; return 1; case 0xCA: r.x = add(c.x, ex(255), 0, d, ov); r.p = nz(r.p, r.x); r.pc++; return 1;
    case 0xC8: r.y = add(c.y, ex(1), 0, d, ov); r.p = nz(r.p, r.y); r.pc++; return 1; case 0x88: r.y = add(c.y, ex(255), 0, d, ov); r.p = nz(r.p, r.y); r.pc++; return 1;
    case 0xAA: r.x = c.a; r.p = nz(r.p, r.x); r.pc++; return 1; case 0x8A: r.a = c.x; r.p = nz(r.p, r.a); r.pc++; return 1; case 0xA8: r.y = c.a; r.p = nz(r.p, r.y); r.pc++; return 1; case 0x98: r.a = c.y; r.p = nz(r.p, r.a); r.pc++; return 1;
    case 0xBA: r.x = c.s; r.p = nz(r.p, r.x); r.pc++; return 1; case 0x9A: r.s = c.x; r.pc++; return 1;
    case 0x18: r.p = sb(r.p, 0, 0); r.pc++; return 1; case 0x38: r.p = sb(r.p, 0, 1); r.pc++; return 1; case 0xB8: r.p = sb(r.p, 6, 0); r.pc++; return 1; case 0xD8: r.p = sb(r.p, 3, 0); r.pc++; return 1; case 0xF8: r.p = sb(r.p, 3, 1); r.pc++; return 1; case 0x78: r.p = sb(r.p, 2, 1); r.pc++; return 1; case 0xEA: r.pc++; return 1;
    case 0x48: if (!kn(c.s)) { err = "stack"; return 0; } push(r, c.a); r.pc++; return 1; case 0x08: push(r, sb(sb(c.p, 5, 1), 4, 1)); r.pc++; return 1;
    case 0x68: r.s = ex(c.s.v + 1); r.a = rd(c, 0x100 + r.s.v); r.p = nz(r.p, r.a); r.pc++; return 1; case 0x28: r.s = ex(c.s.v + 1); r.p = sb(sb(rd(c, 0x100 + r.s.v), 5, 1), 4, 0); r.pc++; return 1;
    case 0x4C: r.pc = rd(c, pc + 1).v | rd(c, pc + 2).v << 8; return 1;
    case 0x6C: { u16 a = rd(c, pc + 1).v | rd(c, pc + 2).v << 8; B l = rd(c, a), h = rd(c, (a & 0xFF00) | (u8)(a + 1)); if (!kn(l) || !kn(h)) { err = "jump"; return 0; } r.pc = l.v | h.v << 8; if (r.pc < 0x8000) { err = "jump"; return 0; } return 1; }
    case 0x20: if (!kn(c.s)) { err = "stack"; return 0; } push(r, ex((pc + 2) >> 8)); push(r, ex((pc + 2) & 255)); r.pc = rd(c, pc + 1).v | rd(c, pc + 2).v << 8; return 1;
    case 0x60: { if (!kn(c.s)) { err = "stack"; return 0; } B l = rd(c, 0x100 + (u8)(c.s.v + 1)), h = rd(c, 0x100 + (u8)(c.s.v + 2)); if (!kn(l) || !kn(h)) { err = "return"; return 0; } r.s = ex(c.s.v + 2); r.pc = (l.v | h.v << 8) + 1; return 1; }
    case 0x40: { B q = rd(c, 0x100 + (u8)(c.s.v + 1)), l = rd(c, 0x100 + (u8)(c.s.v + 2)), h = rd(c, 0x100 + (u8)(c.s.v + 3)); if (!kn(l) || !kn(h)) { err = "return"; return 0; } r.p = sb(sb(q, 5, 1), 4, 0); r.s = ex(c.s.v + 3); r.pc = l.v | h.v << 8; if (bit(r.p, 2) != 1) { err = "irq"; return 0; } return 1; }
    case 0x10: case 0x30: case 0x50: case 0x70: case 0x90: case 0xB0: case 0xD0: case 0xF0: { static const int fb[4] = {7, 6, 0, 1}; int f = fb[op >> 6], w = op >> 5 & 1, t = bit(c.p, f), n = 0; u16 to = pc + 2 + (int8_t)rd(c, pc + 1).v;
        if (t == 2 || t != w) { o[n] = c; o[n].p = sb(c.p, f, !w); o[n].pc = pc + 2; n++; } if (t == 2 || t == w) { o[n] = c; o[n].p = sb(c.p, f, w); o[n].pc = to; n++; } return n; }
    } err = "op"; return 0; }
static bool sub(const St &a, const St &b) { // a inside b
    auto q = [](B x, B y) { return (x.m & y.m) == y.m && (x.v & y.m) == y.v; }; if (a.pc != b.pc || !q(a.a, b.a) || !q(a.x, b.x) || !q(a.y, b.y) || !q(a.s, b.s) || !q(a.p, b.p)) return false;
    const uint64_t *av = (const uint64_t *)a.v, *am = (const uint64_t *)a.m, *bv = (const uint64_t *)b.v, *bm = (const uint64_t *)b.m; for (int i = 0; i < 256; i++) { if ((am[i] & bm[i]) != bm[i] || (av[i] & bm[i]) != bv[i]) return false; } return true; }
static void join(St &a, const St &b) { for (int i = 0; i < 2048; i++) { B r = jn({a.v[i], a.m[i]}, {b.v[i], b.m[i]}); a.v[i] = r.v; a.m[i] = r.m; } a.a = jn(a.a, b.a); a.x = jn(a.x, b.x); a.y = jn(a.y, b.y); a.s = jn(a.s, b.s); a.p = jn(a.p, b.p); }
