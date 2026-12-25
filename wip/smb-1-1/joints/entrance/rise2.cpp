// chain ROM OUT END ENTRY...: members of the reload / game-over chains, cut inside every frame. See RELOAD.md.
#include "ai.h"
#include <set>
#include <deque>
#include <algorithm>
#include <functional>
struct Piece { St st; std::set<int> hs; int kind, stop, bitn; std::vector<int> to; int c0 = -1, c1 = -1; int slot; };
struct Head { std::vector<int> key; St st; int start; bool term = false, zero = false; std::string name; std::vector<Piece> pc; std::set<int> succ; int h = -1; bool dirty = true; long nodes = 0; int changed = 0, maxn = 0; };
static std::vector<Head> H; static std::map<std::vector<int>, int> idx; static int END = 0, TT = -1, TC = -1; static int full = 0; static long LIM = 120000; static bool SOFT = false; static std::set<int> keepx; static bool KEEPALL = false, FULLK = false;
static void setc(St &s, int a, int v, int m = 255) { s.v[a] = v; s.m[a] = m; }
static int K(const St &s, int a) { return s.m[a] == 255 ? s.v[a] : -1; }
static bool waiting(const St &s) { return K(s, 0x770) == 1 && K(s, 0x772) == 1 && K(s, 0x73C) == 7; }
static bool usef = false, needc[2048];
static bool title(const St &s) { return K(s, 0x770) == 0; }
static int J = 0; static bool PH = false; static bool track(const St &s) { return PH && (title(s) || K(s, 0x770) == 3); }
static int JM = -1, TD = -1, LIMK = 14; // frames of the title menu that are followed
static bool byplayer(const St &s) { return FULLK && (K(s, 0x770) == 1 || K(s, 0x770) == 3) && K(s, 0x772) == 1 && K(s, 0x73C) == 3; }
static const char *ONE = getenv("ONE"); static const bool RISE = getenv("RISE");
static void toentry(St &s) { if (!ONE || K(s, 0x770) != 1 || K(s, 0x772) != 3 || K(s, 0x0E) != 0) return; static unsigned char b[4124]; static bool rd1 = false; if (!rd1) { FILE *f = fopen(ONE, "rb"); if (fread(b, 1, 4124, f) != 4124) exit(9); fclose(f); rd1 = true; }
    for (int a = 0; a < 2048; a++) if (a < 0x1FD || a > 0x1FF) { s.v[a] = b[14 + a] & b[2062 + a]; s.m[a] = b[2062 + a]; } }
static bool play_(const St &s) { return RISE && K(s, 0x770) == 1 && K(s, 0x772) == 3; }
// the step in which he gets control looks at the clock (07F8-07FA) for the first time: 100 + i = bit i is the first that is 1, 99 = the clock is at 000, i < 24 = the first i bits are 0 and bit i isn't known, -9 = not that step
static int clock_(const St &s) { if (!play_(s) || K(s, 0x0E) != 7 || K(s, 0xCE) < 0x30) return -9; for (int i = 0; i < 24; i++) { int b = bit(rd(s, 0x7F8 + i / 8), 7 - i % 8); if (b == 1) return 100 + i; if (b == 2) return i; } return 99; }
static std::vector<int> keyof(const St &s) {
    std::vector<int> k = {K(s, 0x770), K(s, 0x772), -9, -9, -9, -9, -9, -9, -9, -9, -9}; if (track(s)) { k[8] = K(s, 0x77F); k[9] = title(s) ? K(s, 0x7A2) : -9; } if (title(s) && K(s, 0x772) == 3) { k[10] = JM >= 0 ? K(s, 0x09) : K(s, 0x0E); if (!PH) { k[8] = K(s, 0x7A2) == 0; k[9] = K(s, 0x717) < 0 || K(s, 0x718) < 0 ? -1 : K(s, 0x717) << 8 | K(s, 0x718); } }
    if (K(s, 0x772) == 1 || K(s, 0x772) == -1) k[2] = K(s, 0x73C); if (title(s) || FULLK) k[7] = bit(rd(s, 0x776), 0);
    if (waiting(s)) { k[3] = K(s, 0x7A0); k[4] = K(s, 0x77F); }
    if ((title(s) || FULLK) && K(s, 0x772) == 1 && K(s, 0x73C) == 8) { k[5] = K(s, 0x71E); k[6] = K(s, 0x71F); }
    if (FULLK) { k[8] = k[9] = k[10] = -9; if (RISE && K(s, 0x770) == 1 && K(s, 0x772) == 3) { k[10] = K(s, 0x0E); k[3] = K(s, 0xCE); k[4] = K(s, 0x1D); k[5] = K(s, 0x433); k[6] = K(s, 0x9F); k[8] = K(s, 0x416); { B f = rd(s, 9); k[9] = f.m & 7 ? (f.m & 7) * 8 + (f.v & f.m & 7) : -9; } } if (ONE && K(s, 0x770) == 1 && K(s, 0x772) == 3) k[10] = K(s, 0x0E) != 0; if (byplayer(s)) k[5] = bit(rd(s, 0x753), 0); if (waiting(s) && !getenv("PHASE")) k[4] = -9; if (title(s) && K(s, 0x772) > 0) { k[8] = K(s, 0x7A2); if (K(s, 0x772) == 3) { k[9] = k[8] >= 0 && k[8] <= LIMK ? K(s, 0x77F) : -9; k[10] = K(s, 0x0E); } } }
    return k; }
static int S_25C_, S_276_;
static bool dropt[2048]; static bool noise(int a) { return (a >= 0xF0 && a < 0x100) || (a >= 0x7B0 && a < 0x7D0) || (a >= 0x100 && a < 0x1E0 && !(a < 0x160)) || (a >= 0x7A7 && a < 0x7AE); }
static bool keep(const St &s, int a, int slot) {
    if (FULLK && usef && title(s) && K(s, 0x772) == 3 && a < 0x74C && !needc[a] && !(a >= 0x1E0 && a < 0x200)) return false; if (FULLK) return !noise(a) && !(dropt[a] && title(s) && K(s, 0x772) == 3);
    if (!PH && a == 0x7A2) return title(s) && (slot == S_25C_ || slot == S_276_ || K(s, a) == 0);
    if (!PH && a == 0x77F && title(s)) return false;
    if (a >= 0x1E0 && a < 0x200) return true;
    if (track(s) && (a == 0x77F || (a == 0x7A2 && title(s)))) return true;
    if (a == 0x770 || a == 0x772 || a == 0x73C || a == 0x778) return true;
    if (keepx.count(a)) return true;
    if (a == 0x752 || a == 0x769 || a == 0x722 || (a == 0x7FC && (title(s) || K(s, 0x770) == 3))) return true;
    if (waiting(s)) return a == 0x7A0 || a == 0x77F;
    if (title(s) && a == 0x776) return true; if (title(s) && usef) return needc[a]; if (title(s)) return KEEPALL && a < 0x7B0 && !(a >= 0x200 && a < 0x300) && !(a >= 0x7A7 && a < 0x7B0) && !(a >= 0xF0 && a < 0x100);
    return false; }
static void project(St &s, int slot) { St t = s; for (int a = 0; a < 2048; a++) if (!keep(t, a, slot)) s.v[a] = s.m[a] = 0; }
// Cut points. A split slot has two children at the same place: bit = 0 and bit = 1 of the flag named in SPL.
enum { S0, S_EDD, S_EE0, S_EE4, S_EE4a, S_EE4b, S_EB6, S_EBF, S_EBFa, S_EBFb, S_F2D0, S_F2E6, S_E6P, S_E6R, S_F2EC, S_ECR, S_ECP, S_F34E, S_F351, S_F354, S_F357, S_80E7, S_80F0, S_811B, S_13B, S_13Ba, S_13Bb, S_8144, S_8150, S_8157, S_8168, S_8173, S_73a, S_73b, S_8E1C, S_24F, S_24Fa, S_24Fb, S_253, S_253a, S_253b, S_25A, S_25Aa, S_25Ab, S_25C, S_276, S_2C0, NS };
static const int S_LAST = NS;
static const int PC[NS] = {0x8082, 0x8EDD, 0x8EE0, 0x8EE4, 0x8EE4, 0x8EE4, 0x8EB6, 0x8EBF, 0x8EBF, 0x8EBF, 0xF2D0, 0xF2E6, 0xF2E6, 0xF2E6, 0xF2EC, 0xF2EC, 0xF2EC, 0xF34E, 0xF351, 0xF354, 0xF357, 0x80E7, 0x80F0, 0x811B, 0x813B, 0x813B, 0x813B, 0x8144, 0x8150, 0x8157, 0x8168, 0x8173, 0x8173, 0x8173, 0x8E1C, 0x824F, 0x824F, 0x824F, 0x8253, 0x8253, 0x8253, 0x825A, 0x825A, 0x825A, 0x825C, 0x8276, 0x82C0};
static bool menu(const St &s) { return title(s) && K(s, 0x772) == 3; }
static int split(int s) { return s == S_13B || s == S_24F || s == S_253 || s == S_25A || s == S_EE4 || s == S_EBF || s == S_F2E6 || s == S_F2EC ? 1 : s == S_8173 ? 0 : -1; }
static int nextslot(int s, const St &st) { switch (s) { case S0: return S_EDD; case S_EDD: return S_EE0; case S_EE0: return S_EE4; case S_EE4a: return S_EB6; case S_EE4b: return S_F2D0; case S_EB6: return S_EBF; case S_EBFa: return S_EB6; case S_EBFb: return S_EDD;
    case S_F2D0: return K(st, 0x770) == 0 ? S_80E7 : S_F2E6; case S_E6P: case S_ECP: return S_80E7; case S_E6R: return S_F2EC; case S_ECR: return S_F34E;
    case S_F34E: return S_F351; case S_F351: return S_F354; case S_F354: return S_F357; case S_F357: return S_80E7; case S_80E7: return S_80F0; case S_80F0: return S_811B; case S_811B: return S_13B; case S_13Ba: return S_8144; case S_13Bb: return S_8168; case S_8144: return S_8150; case S_8150: return S_8157; case S_8157: return S_8168; case S_8168: return S_8173;
    case S_73a: if (menu(st)) return S_24F; return K(st, 0x772) == 1 && K(st, 0x73C) == 0 ? S_8E1C : -1; case S_24Fa: return S_253; case S_253a: return S_25A; case S_25Aa: return S_25C; case S_25Ab: return S_276; case S_25C: return S_2C0; case S_276: return K(st, 0x7A2) == 0 ? -1 : S_2C0; } return -1; }
static int lowbit3(B c) { for (int b = 0; b < 3; b++) if (!(c.m >> b & 1)) return b; return -1; }
static int lowbit(B c) { for (int b = 0; b < 3; b++) { if (!(c.m >> b & 1)) return b; if (c.v >> b & 1) return -1; } return -1; }
static bool skipt[64]; static bool skipped[64]; static int lastn = 0;
static int nextcut(int s, const St &st) { int n = nextslot(s, st); if (FULLK && menu(st)) { while (n >= 0 && skipt[n]) n = n == S_EDD || n == S_EE0 || n == S_EE4 ? S_F2D0 : n == S_13B ? S_8168 : n == S_8173 ? S_24F : n == S_24F ? S_253 : n == S_253 ? S_25A : nextslot(n, st); return n; } if (!FULLK || (K(st, 0x770) == 1 && K(st, 0x772) == 1 && K(st, 0x73C) == 5) || K(st, 0x770) != 1 || K(st, 0x772) == 0 || bit(rd(st, 0x776), 0) != 0 || K(st, 0x722) != 0) return n;
    while (n >= 0 && skipped[n]) n = n == S_EDD || n == S_EE0 || n == S_EE4 ? S_F2D0 : n == S_13B ? S_8168 : n == S_8173 ? (K(st, 0x772) == 1 && K(st, 0x73C) == 0 ? S_8E1C : -1) : nextslot(n, st); return n; }
static bool run(const St &seed, int stop, std::vector<St> &out, long &nodes, const char *who) {
    std::deque<St> wl; std::unordered_map<int, std::vector<int>> by; wl.push_back(seed); by[seed.pc].push_back(0); static St o[2][2]; long steps = 0;
    for (size_t i = 0; i < wl.size(); i++) { int w = 0; const St *c = &wl[i];
        for (;;) { int n = step(*c, o[w]); steps++; if (!n) { printf("0E=%02X/%02X 1D=%02X/%02X 16=%02X/%02X 0F=%02X/%02X 718=%02X 773=%02X/%02X 300=%02X/%02X 04=%02X/%02X 05=%02X/%02X\n", c->v[0xE], c->m[0xE], c->v[0x1D], c->m[0x1D], c->v[0x16], c->m[0x16], c->v[0xF], c->m[0xF], c->v[0x718], c->v[0x773], c->m[0x773], c->v[0x300], c->m[0x300], c->v[4], c->m[4], c->v[5], c->m[5]); printf("!! %s: %s at %04X A %02X/%02X X %02X/%02X Y %02X/%02X\n", who, err, errpc, c->a.v, c->a.m, c->x.v, c->x.m, c->y.v, c->y.m); return false; }
            u16 from = c->pc; bool go = false; for (int k = 0; k < n; k++) { St &t = o[w][k]; if (t.pc == (stop ? stop : 0x8057)) { out.push_back(t); continue; }
                if (n == 1 && t.pc > from) { go = true; break; }
                auto &b = by[t.pc]; bool seen = false; for (int j : b) if (sub(t, wl[j])) { seen = true; break; } if (seen) continue;
                if ((long)wl.size() >= LIM) { std::map<int, int> hot; for (auto &q : by) hot[-(int)q.second.size()] = q.first; printf("!! %s: over %ld nodes; most at", who, LIM); int z = 0; for (auto &q : hot) { printf(" %04X:%d", q.second, -q.first); if (++z > 7) break; } printf("\n"); return false; }
                b.push_back(wl.size()); wl.push_back(t); }
            if (!go) break; c = &o[w][0]; w ^= 1; } }
    nodes += steps; if ((int)wl.size() > lastn) lastn = wl.size(); return true; }
static int addhead(St s, const char *nm, int start) {
    if (start == S0) project(s, 0); std::vector<int> k = start == S0 ? keyof(s) : std::vector<int>{-100, start, (int)s.pc, K(s, 0x770)};
    auto it = idx.find(k); if (it == idx.end()) { Head h; h.key = k; h.st = s; if (start == S0) toentry(h.st); h.start = start; h.name = nm; h.term = start == S0 && FULLK ? (K(s, 0x770) == 1 && K(s, 0x772) == 3 && !(ONE && K(s, 0x0E) == 0) && !(RISE && (K(s, 0x0E) == 0 || K(s, 0x0E) == 7))) || (title(s) && K(s, 0x772) == 3 && K(s, 0x7A2) == 0) : start == S0 && ((waiting(s) && K(s, 0x7A0) == END) || (K(s, 0x770) == 1 && K(s, 0x772) == 1 && K(s, 0x73C) == 8) || (TT >= 0 && title(s) && K(s, 0x772) == TT && (TC < 0 || K(s, 0x73C) == TC)) || (JM >= 0 && title(s) && K(s, 0x772) == 3 && K(s, 0x09) == JM) || (TD >= 0 && title(s) && K(s, 0x772) == 3 && K(s, 0x7A2) == TD)); H.push_back(h); idx[k] = H.size() - 1; return H.size() - 1; }
    Head &h = H[it->second]; if (!sub(s, h.st)) { St was = h.st; join(h.st, s); if (getenv("DIFF") && K(s, 0x770) == 1 && K(s, 0x772) == 3) { fprintf(stderr, "join head %d (%d,%d):", it->second, h.key[8], h.key[9]); int z = 0; for (int a = 0; a < 2048; a++) if (was.m[a] != h.st.m[a] && z++ < 24) fprintf(stderr, " %03X=%02X/%02X+%02X/%02X", a, was.v[a], was.m[a], s.v[a], s.m[a]); fprintf(stderr, "\n"); } if (start == S0) { project(h.st, 0); toentry(h.st); } h.dirty = true; h.changed++; } return it->second; }
typedef std::vector<int> Cls;
static Cls clsof(const St &s, int slot) { if (RISE && slot >= S_80F0 && K(s, 0x770) == 1 && K(s, 0x772) == 3) return {slot, bit(rd(s, 0x776), 0), K(s, 0x0E), K(s, 0xCE)}; if (FULLK && title(s) && slot >= S_811B) { int k = K(s, 0x7A2), f = K(s, 0x300); B c = rd(s, 9); return {slot, k, k >= 0 && k <= LIMK ? K(s, 0x77F) : -9, f, slot == S_2C0 ? (c.m & 7) << 3 | (c.v & 7) : -9}; } if (slot == S_2C0) return {slot, K(s, 0x7A2) == 0, K(s, 0x300)}; if (slot >= S_811B && track(s)) return {slot, K(s, 0x77F), title(s) ? K(s, 0x7A2) : -9}; if (slot >= S_811B && waiting(s)) return {slot, K(s, 0x7A0), K(s, 0x77F)}; return {slot}; }
static bool process(int id) {
    lastn = 0;    RON = title(H[id].st); Head h = H[id]; h.dirty = false; h.pc.clear(); h.succ.clear(); h.nodes = 0; std::map<Cls, St> sl; std::map<Cls, int> at; std::map<Cls, Cls> alias; bool ok = true;
    if (h.start == S0) sl[{S0}] = h.st;
    auto fin = [&](std::vector<St> &o) { for (St &e : o) { St t = e; if (!kn(t.s) || t.s.v != 0xFF) { printf("!! %s: idle with S %02X/%02X\n", h.name.c_str(), t.s.v, t.s.m); ok = false; continue; }
            t.v[0x1FF] = 0x80; t.v[0x1FE] = 0x57; t.m[0x1FF] = t.m[0x1FE] = 255; B p = sb(sb(t.p, 5, 1), 4, 0); t.v[0x1FD] = p.v; t.m[0x1FD] = p.m; t.s = ex(0xFC); t.p = {4, 4}; t.a = t.x = t.y = UN; t.pc = 0x8082; if (ONE && K(h.st, 0x770) == 1 && K(h.st, 0x772) == 3) for (auto q : {std::pair<int, int>{0x770, 1}, {0x772, 3}, {0x0E, 0x55}, {0x776, 0}}) { t.v[q.first] = q.second; t.m[q.first] = 255; } h.succ.insert(addhead(t, "frame", S0)); } };
    if (h.start != S0 && PH && h.st.m[0x77F] != 255) { // split tree on 77F, then one member a phase
        std::function<int(St, int)> tree = [&](St x, int b) { int me = h.pc.size(); Piece p; p.st = x; p.slot = b == 7 ? -1 : -2; p.stop = p.bitn = 0; p.kind = 1; h.pc.push_back(p); while (b >= 0 && bit(rd(x, 0x77F), b) != 2) b--;
            if (b < 0) { std::vector<St> o; if (x.pc == 0x8057) o.push_back(x); else ok = run(x, 0, o, h.nodes, h.name.c_str()) && ok; int before = 0; (void)before; std::set<int> keepsucc = h.succ; h.succ.clear(); fin(o); for (int t : h.succ) h.pc[me].to.push_back(-1000 - t); h.succ.insert(keepsucc.begin(), keepsucc.end()); return me; }
            h.pc[me].kind = 4; h.pc[me].stop = 0x77F; h.pc[me].bitn = b; St y = x; B q = sb(rd(x, 0x77F), b, 0); setc(y, 0x77F, q.v, q.m); int c0 = tree(y, b - 1); q = sb(rd(x, 0x77F), b, 1); setc(y, 0x77F, q.v, q.m); int c1 = tree(y, b - 1); h.pc[me].c0 = c0; h.pc[me].c1 = c1; return me; };
        tree(h.st, 7); }
    else if (h.start != S0) { Piece p; p.st = h.st; p.kind = 1; p.stop = p.bitn = 0; p.slot = -1; std::vector<St> o; if (h.st.pc == 0x8057) o.push_back(h.st); else ok = run(h.st, 0, o, h.nodes, h.name.c_str()); h.pc.push_back(p); fin(o); }
    else { std::map<Cls, Piece> pcs; std::map<Cls, std::vector<Cls>> tos; std::set<Cls> todo = {{S0}};
        auto put = [&](Cls k, St e) { project(e, k[0]); e.p = {(u8)(e.p.v & 0x87), (u8)(e.p.m & 0x87)}; if (k[0] == S_EDD || k[0] == S_EB6 || k[0] == S_80E7) e.a = e.x = e.y = UN; auto it = sl.find(k); if (it == sl.end()) { sl[k] = e; todo.insert(k); } else if (!sub(e, it->second)) { join(it->second, e); todo.insert(k); } };
        while (!todo.empty() && ok) { Cls me = *todo.begin(); todo.erase(todo.begin()); St cur = sl[me]; int s = me[0]; char who[200]; snprintf(who, 200, "head %d key %d.%d.%d (%d,%d) slot %d pc %04X", id, h.key[0], h.key[1], h.key[2], h.key[3], h.key[4], s, PC[s]);
            Piece p; p.slot = s; p.st = cur; p.stop = p.bitn = 0; p.kind = 3; tos[me].clear(); alias.erase(me); pcs.erase(me); int f = split(s);
            if ((s == S_25C || s == S_276) && K(cur, 0x7A2) == -1 && (me.size() == 1 || me[1] < 200)) { int b = me.size() == 1 ? 7 : 107 - me[1]; p.kind = 4; p.bitn = b; p.stop = 0x7A2; Cls t0 = {s, b ? 107 - (b - 1) : 300}, t1 = {s, 200 + b}; for (int q = 0; q < 2; q++) { St x = cur; B z = sb(rd(cur, 0x7A2), b, q); setc(x, 0x7A2, z.v, z.m); put(q ? t1 : t0, x); } pcs[me] = p; tos[me] = {t0, t1}; continue; }
            if (s == S_73a && clock_(cur) >= 0 && clock_(cur) < 24) { // the game's own part of the step of control: one member for every place of the clock's first 1, one for 000
                int q = clock_(cur), a = 0x7F8 + q / 8, b = 7 - q % 8; p.kind = 4; p.bitn = b; p.stop = a; std::vector<Cls> ts; for (int z = 0; z < 2; z++) { St x = cur; B y = sb(rd(cur, a), b, z); setc(x, a, y.v, y.m); Cls k = me; k.resize(4); k.push_back(clock_(x)); ts.push_back(k); put(k, x); }
                pcs[me] = p; tos[me] = ts; continue; }
            if (FULLK && s == S_2C0 && title(cur) && lowbit(rd(cur, 9)) >= 0) { int b = lowbit(rd(cur, 9)); p.kind = 4; p.bitn = b; p.stop = 9; std::vector<Cls> ts; for (int q = 0; q < 2; q++) { St x = cur; B z = sb(rd(cur, 9), b, q); setc(x, 9, z.v, z.m); Cls t = clsof(x, S_2C0); ts.push_back(t); put(t, x); } pcs[me] = p; tos[me] = ts; continue; }
            int sc = s != S0 ? 0 : (title(cur) || FULLK) && bit(rd(cur, 0x776), 0) == 2 ? 0x776 : byplayer(cur) && bit(rd(cur, 0x753), 0) == 2 ? 0x753 : 0; int sbit = 0; if (!sc && s == S0 && RISE && K(cur, 0x770) == 1 && K(cur, 0x772) == 3 && lowbit3(rd(cur, 9)) >= 0) { sc = 9; sbit = lowbit3(rd(cur, 9)); }
            if (sc) { p.kind = 4; p.bitn = sbit; p.stop = sc; h.zero = true; int hs[2]; for (int q = 0; q < 2; q++) { St x = cur; B b = sb(rd(cur, sc), sbit, q); setc(x, sc, b.v, b.m); hs[q] = addhead(x, "frame", S0); h.succ.insert(hs[q]); } p.c0 = -1000 - hs[0]; p.c1 = -1000 - hs[1]; pcs[me] = p; continue; }
            if (f >= 0) { int z = bit(cur.p, f); Cls t0 = me, t1 = me; t0[0] = s + 1; t1[0] = s + 2; St x = cur; x.p = sb(cur.p, f, 0); if (z != 1) put(t0, x); x.p = sb(cur.p, f, 1); if (z != 0) put(t1, x); if (z != 2) { alias[me] = z ? t1 : t0; continue; } p.kind = 4; p.bitn = f; p.stop = 0x1004; pcs[me] = p; tos[me] = {t0, t1}; continue; }
            int n = nextcut(s, cur); std::vector<St> o; if (n < 0) { p.kind = 1; ok = run(cur, 0, o, h.nodes, who); std::set<int> was = h.succ; h.succ.clear(); fin(o); p.hs = h.succ; h.succ.insert(was.begin(), was.end()); pcs[me] = p; continue; }      // hs: where this piece itself goes
            p.stop = PC[n]; ok = run(cur, p.stop, o, h.nodes, who); std::set<Cls> ts; for (St &e : o) { Cls k = clsof(e, n); ts.insert(k); put(k, e); } pcs[me] = p; tos[me] = std::vector<Cls>(ts.begin(), ts.end()); }
        int n = 0; for (auto &q : pcs) at[q.first] = n++; auto res = [&](Cls k) { while (alias.count(k)) k = alias[k]; return at[k]; };
        if (ok) for (auto &q : pcs) { Piece p = q.second; auto &t = tos[q.first]; if (p.kind == 4) { if (p.c0 > -1000) { p.c0 = res(t[0]); p.c1 = res(t[1]); } } else for (auto &k : t) p.to.push_back(res(k)); h.pc.push_back(p); } }
    h.maxn = lastn; bool d = H[id].changed != h.changed; h.dirty = d; h.changed = H[id].changed; if (d) h.st = H[id].st; H[id] = h; return ok; }
static St blank() { St s; memset(&s, 0, sizeof s); return s; }
int main(int c, char **v) {
    FILE *f = fopen(v[1], "rb"); fseek(f, 16, 0); if (fread(prg, 1, 32768, f) != 32768) return 1; fclose(f); END = atoi(v[3]);
    std::vector<int> entry; S_25C_ = S_25C; S_276_ = S_276; if (getenv("TT")) TT = atoi(getenv("TT")); if (getenv("KEEPF")) { usef = true; FILE *q = fopen(getenv("KEEPF"), "r"); int a; while (fscanf(q, "%x", &a) == 1) needc[a] = true; fclose(q); } if (getenv("FULLK")) FULLK = true; if (getenv("DROPT")) { char *p = getenv("DROPT"); while (*p) { int a = strtol(p, &p, 16), b = a; if (*p == '-') b = strtol(p + 1, &p, 16); while (a <= b) dropt[a++] = true; if (*p) p++; } } if (getenv("LIMK")) LIMK = atoi(getenv("LIMK")); if (getenv("TD")) TD = atoi(getenv("TD")); if (getenv("PH")) PH = true; if (getenv("JM")) JM = atoi(getenv("JM")); if (getenv("SKIPT")) { char *p = getenv("SKIPT"); while (*p) { int a = strtol(p, &p, 16); for (int k = 0; k < NS; k++) if (PC[k] == a) skipt[k] = true; if (*p) p++; } } if (getenv("SKIP")) { char *p = getenv("SKIP"); while (*p) { int a = strtol(p, &p, 16); for (int k = 0; k < NS; k++) if (PC[k] == a) skipped[k] = true; if (*p) p++; } } if (getenv("TC")) TC = atoi(getenv("TC")); if (getenv("KEEPALL")) KEEPALL = true; if (getenv("LIM")) LIM = atol(getenv("LIM")); if (getenv("KEEPX")) { char *p = getenv("KEEPX"); while (*p) { keepx.insert(strtol(p, &p, 16)); if (*p) p++; } }
    int maxheads = getenv("MAXH") ? atoi(getenv("MAXH")) : 400;
    for (int k = 4; k < c; k++) { // PC:S:cell=val,...
        St s = blank(); char *p = v[k]; s.pc = strtol(p, &p, 16); p++; s.s = ex(strtol(p, &p, 16)); s.p = {4, 4}; while (*p) { p++; int a = strtol(p, &p, 16); p++; int x = strtol(p, &p, 16), m = 255; if (*p == '/') m = strtol(p + 1, &p, 16); setc(s, a, x, m); }
        entry.push_back(addhead(s, v[k], S_LAST + 1 + k)); }
    bool ok = true; for (bool more = true; more && ok;) { more = false; for (size_t i = 0; i < H.size() && ok; i++) if (H[i].dirty && !H[i].term) { more = true; ok = process(i); if (getenv("V")) { fprintf(stderr, "%zu/%zu nodes %ld key", i, H.size(), H[i].nodes); for (int k : H[i].key) fprintf(stderr, " %d", k); fprintf(stderr, " to"); for (int k : H[i].succ) fprintf(stderr, " %d", k); fprintf(stderr, "\n"); } if ((int)H.size() > maxheads) { printf("too many heads\n"); ok = false; } } }
    if (getenv("READS")) { FILE *q = fopen(getenv("READS"), "w"); for (int a = 0; a < 2048; a++) if (RS[a]) fprintf(q, "%03X\n", a); fclose(q); }
    if (getenv("DUMPH")) { FILE *q = fopen(getenv("DUMPH"), "wb"); for (auto &h : H) { int32_t w[12] = {0}; for (size_t k = 0; k < h.key.size() && k < 11; k++) w[k] = h.key[k]; w[11] = h.st.pc; fwrite(w, 4, 12, q); fwrite(h.st.v, 1, 2048, q); fwrite(h.st.m, 1, 2048, q); } fclose(q); }
    // distances
    int HE = getenv("HE") ? atoi(getenv("HE")) : 0, CAP = getenv("CAP") ? atoi(getenv("CAP")) : 1000; for (auto &h : H) h.h = h.term ? (K(h.st, 0x770) == 1 ? HE : 0) : 1 << 20; for (bool ch = true; ch;) { ch = false; for (auto &h : H) if (!h.term) for (int t : h.succ) if (H[t].h + !h.zero < h.h) { h.h = H[t].h + !h.zero; ch = true; } } for (auto &h : H) if (h.h > CAP) h.h = CAP;
    long tot = 0, np = 0; for (size_t i = 0; i < H.size(); i++) { auto &h = H[i]; tot += h.nodes; np += h.pc.size(); int nf = 0; for (int a = 0; a < 2048; a++) nf += h.st.m[a] != 0; int mx = h.maxn; printf("%zu maxpiece %d key", i, mx); for (int k : h.key) printf(" %d", k); printf(" h %d facts %d nodes %ld pieces %zu to", h.h, nf, h.nodes, h.pc.size()); for (int t : h.succ) printf(" %d", t); printf("%s\n", h.term ? " END" : ""); }
    printf("heads %zu pieces %ld nodes %ld %s\n", H.size(), np, tot, ok ? "ok" : "FAILED"); if (!ok) return 1;
    if (getenv("ENDF")) { FILE *q = fopen(getenv("ENDF"), "wb"); for (auto &h : H) if (h.term) { fwrite(h.st.v, 1, 2048, q); fwrite(h.st.m, 1, 2048, q); } fclose(q); }
    // output: one line a member
    f = fopen(v[2], "w"); std::vector<int> base(H.size()); int n = 0; for (size_t i = 0; i < H.size(); i++) { base[i] = n; n += H[i].term ? 0 : H[i].pc.size(); }
    for (size_t i = 0; i < H.size(); i++) if (!H[i].term) for (auto &p : H[i].pc) { const St &s = p.st; fprintf(f, "%zu %d %d %d %d %d %d ", i, p.slot, H[i].h, p.kind, s.pc, p.stop, p.bitn); for (B b : {s.a, s.x, s.y, s.s, s.p}) fprintf(f, "%d,%d ", b.v, b.m);
        if (p.kind == 4 && p.c0 <= -1000) fprintf(f, "%d,%d ", base[-1000 - p.c0], base[-1000 - p.c1]); else if (p.kind == 4) fprintf(f, "%d,%d ", base[i] + p.c0, base[i] + p.c1); else if (p.kind == 1) { std::string t; std::vector<int> ss(H[i].succ.begin(), H[i].succ.end()); if (p.hs.size()) ss.assign(p.hs.begin(), p.hs.end()); if (p.to.size()) { ss.clear(); for (int q : p.to) ss.push_back(-1000 - q); } for (int q : ss) { if (t.size()) t += ","; t += std::to_string(H[q].term ? -1 - (int)std::count_if(H.begin(), H.begin() + q, [](const Head &z) { return z.term; }) : base[q]); } fprintf(f, "%s ", t.c_str()); } else { for (size_t q = 0; q < p.to.size(); q++) fprintf(f, "%s%d", q ? "," : "", base[i] + p.to[q]); fprintf(f, " "); }
        bool any = false; for (int a = 0; a < 2048; a++) if (s.m[a]) { fprintf(f, "%s%d:%d:%d", any ? "," : "", a, s.v[a], s.m[a]); any = true; } fprintf(f, "\n"); }
    fclose(f); return 0; }
