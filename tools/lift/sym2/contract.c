/*
 * contract.c — exhaustive check of a local contract for one routine on the exact interpreter.
 *
 * A private SPEC file names a base state (a published run, a step and the routine's entry PC),
 * the routine's exit, the input bytes to enumerate and the contract as RPN expressions over the
 * state before (pre:) and after (post:) the routine. Every combination of the input values is
 * run to the exit and every assertion is evaluated. The tool also reports the RAM bytes the
 * routine read before writing that were not enumerated: the contract is established only for
 * their base values unless that list is empty.
 *
 * SPEC lines:
 *   base PAD STEP PC     state just before PC first executes, at or after step STEP of PAD
 *   exit PC | exit rts   stop at PC, or when an RTS leaves the entry frame
 *   limit N              instruction limit per run (default 100000)
 *   set LOC VAL          fix a byte (LOC: hex RAM address, or A X Y P C)
 *   in LOC LO HI         enumerate LOC over LO..HI (hex)
 *   assert NAME RPN..    must be non-zero for every combination
 *   measure NAME RPN..   report min and max over all combinations
 *   regfree K            every K-th combination, rerun with random unset registers; RAM must match
 *   show N               print up to N failing combinations per assertion (default 5)
 *
 * RPN operands: decimal or 0x hex numbers, pre:LOC, post:LOC (LOC as above, plus S for the
 * stack pointer). Operators: + - * / % & | ^ << >> neg sx8 == != < <= > >= && || ! min max abs
 * and ?: written `c a b ?`.
 */
#include "core.h"
#include "pad.h"

#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

const LiftRom *sym2_rom(void);
const LiftConfig *sym2_lcfg(void);
void sym2_load_rom(const char *p);

enum { L_A = 0x1000, L_X, L_Y, L_P, L_C, L_S };

static int parse_loc(const char *s) {
    if (!strcmp(s, "A")) return L_A;
    if (!strcmp(s, "X")) return L_X;
    if (!strcmp(s, "Y")) return L_Y;
    if (!strcmp(s, "P")) return L_P;
    if (!strcmp(s, "C")) return L_C;
    if (!strcmp(s, "S")) return L_S;
    char *e;
    long v = strtol(s, &e, 16);
    if (e == s || *e || v < 0 || v > 0x7FF) {
        fprintf(stderr, "bad location '%s'\n", s);
        exit(2);
    }
    return (int)v;
}

static int get_loc(const LiftState *st, int loc) {
    switch (loc) {
        case L_A: return st->a;
        case L_X: return st->x;
        case L_Y: return st->y;
        case L_P: return st->p;
        case L_C: return st->p & 1;
        case L_S: return st->s;
        default: return st->ram[loc];
    }
}

static void set_loc(LiftState *st, int loc, int v) {
    switch (loc) {
        case L_A: st->a = (uint8_t)v; break;
        case L_X: st->x = (uint8_t)v; break;
        case L_Y: st->y = (uint8_t)v; break;
        case L_P: st->p = (uint8_t)(v | 0x20); break;
        case L_C: st->p = (uint8_t)((st->p & ~1) | (v & 1)); break;
        case L_S: st->s = (uint8_t)v; break;
        default: st->ram[loc] = (uint8_t)v; break;
    }
}

/* ---- RPN ---- */
enum { T_NUM, T_PRE, T_POST, T_OP };
typedef struct {
    int kind;
    long long v;
    char op[8];
} Tok;

typedef struct {
    char name[64];
    int ntok;
    Tok tok[96];
    int is_assert;
    unsigned long long fails;
    long long mn, mx;
    int shown;
} Expr;

static int numeric(const char *s, int radix, int maximum) {
    char *end;
    long v = strtol(s, &end, radix);
    if (s == end || *end || v < 0 || v > maximum) {
        fprintf(stderr, "invalid value '%s'\n", s);
        exit(2);
    }
    return (int)v;
}

static long long eval(const Expr *e, const LiftState *pre, const LiftState *post, int *ok) {
    long long st[96];
    int sp = 0;
    *ok = 1;
    for (int i = 0; i < e->ntok; i++) {
        const Tok *t = &e->tok[i];
        if (t->kind == T_NUM) { st[sp++] = t->v; continue; }
        if (t->kind == T_PRE) { st[sp++] = get_loc(pre, (int)t->v); continue; }
        if (t->kind == T_POST) { st[sp++] = get_loc(post, (int)t->v); continue; }
        const char *o = t->op;
        if (!strcmp(o, "neg") || !strcmp(o, "sx8") || !strcmp(o, "!") || !strcmp(o, "abs")) {
            if (sp < 1) { *ok = 0; return 0; }
            long long a = st[sp - 1];
            if (a == LLONG_MIN && (!strcmp(o, "neg") || !strcmp(o, "abs"))) goto invalid;
            if (!strcmp(o, "neg")) a = -a;
            else if (!strcmp(o, "sx8")) a = (long long)(int8_t)(uint8_t)a;
            else if (!strcmp(o, "!")) a = !a;
            else a = a < 0 ? -a : a;
            st[sp - 1] = a;
            continue;
        }
        if (!strcmp(o, "?")) {
            if (sp < 3) { *ok = 0; return 0; }
            long long c = st[sp - 3], a = st[sp - 2], b = st[sp - 1];
            sp -= 3;
            st[sp++] = c ? a : b;
            continue;
        }
        if (sp < 2) { *ok = 0; return 0; }
        long long a = st[sp - 2], b = st[sp - 1], r = 0;
        sp -= 2;
        if (!strcmp(o, "+")) { if (__builtin_add_overflow(a, b, &r)) goto invalid; }
        else if (!strcmp(o, "-")) { if (__builtin_sub_overflow(a, b, &r)) goto invalid; }
        else if (!strcmp(o, "*")) { if (__builtin_mul_overflow(a, b, &r)) goto invalid; }
        else if (!strcmp(o, "/") || !strcmp(o, "%")) {
            if (!b || (a == LLONG_MIN && b == -1)) goto invalid;
            r = *o == '/' ? a / b : a % b;
        }
        else if (!strcmp(o, "&")) r = a & b;
        else if (!strcmp(o, "|")) r = a | b;
        else if (!strcmp(o, "^")) r = a ^ b;
        else if (!strcmp(o, "<<")) {
            if (b < 0 || b > 63 || a < 0 || a > (LLONG_MAX >> b)) goto invalid;
            r = a << b;
        }
        else if (!strcmp(o, ">>")) {
            if (b < 0 || b > 63) goto invalid;
            r = a >> b;
        }
        else if (!strcmp(o, "==")) r = a == b;
        else if (!strcmp(o, "!=")) r = a != b;
        else if (!strcmp(o, "<")) r = a < b;
        else if (!strcmp(o, "<=")) r = a <= b;
        else if (!strcmp(o, ">")) r = a > b;
        else if (!strcmp(o, ">=")) r = a >= b;
        else if (!strcmp(o, "&&")) r = a && b;
        else if (!strcmp(o, "||")) r = a || b;
        else if (!strcmp(o, "min")) r = a < b ? a : b;
        else if (!strcmp(o, "max")) r = a > b ? a : b;
        else { *ok = 0; return 0; }
        st[sp++] = r;
    }
    if (sp != 1) *ok = 0;
    return sp ? st[sp - 1] : 0;
invalid:
    *ok = 0;
    return 0;
}

static void parse_expr(Expr *e, char **tok, int n) {
    if (n > 96) { fprintf(stderr, "expression exceeds 96 tokens\n"); exit(2); }
    e->ntok = 0;
    for (int i = 0; i < n && e->ntok < 96; i++) {
        Tok *t = &e->tok[e->ntok++];
        const char *s = tok[i];
        if (!strncmp(s, "pre:", 4)) { t->kind = T_PRE; t->v = parse_loc(s + 4); }
        else if (!strncmp(s, "post:", 5)) { t->kind = T_POST; t->v = parse_loc(s + 5); }
        else if ((s[0] >= '0' && s[0] <= '9') || (s[0] == '-' && s[1] >= '0' && s[1] <= '9')) {
            t->kind = T_NUM;
            char *end;
            errno = 0;
            t->v = strtoll(s, &end, !strncmp(s, "0x", 2) || !strncmp(s, "-0x", 3) ? 0 : 10);
            if (*end || errno) { fprintf(stderr, "bad integer '%s'\n", s); exit(2); }
        } else {
            t->kind = T_OP;
            snprintf(t->op, sizeof t->op, "%s", s);
        }
    }
}

int cmd_contract(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: sym2 contract ROM SPEC\n");
        return 2;
    }
    sym2_load_rom(argv[0]);
    const LiftRom *rom = sym2_rom();
    const LiftConfig *lcfg = sym2_lcfg();
    FILE *f = fopen(argv[1], "r");
    if (!f) { fprintf(stderr, "cannot open %s\n", argv[1]); return 2; }
    char base_pad[1024] = "";
    long base_step = 0;
    int base_pc = -1, exit_pc = -1, nset = 0, nin = 0, nexpr = 0, show = 5;
    long regfree = 0;
    uint32_t limit = 100000;
    int set_loc_v[64], set_val[64], in_loc[16], in_lo[16], in_hi[16];
    static Expr ex[32];
    char line[2048];
    while (fgets(line, sizeof line, f)) {
        char *tok[128];
        int n = 0;
        for (char *t = strtok(line, " \t\r\n"); t && n < 128; t = strtok(NULL, " \t\r\n")) {
            if (t[0] == '#') break;
            tok[n++] = t;
        }
        if (n == 0) continue;
        if (!strcmp(tok[0], "base") && n == 4) {
            snprintf(base_pad, sizeof base_pad, "%s", tok[1]);
            base_step = numeric(tok[2], 10, INT_MAX);
            base_pc = numeric(tok[3], 16, 65535);
        } else if (!strcmp(tok[0], "exit") && n == 2) {
            exit_pc = strcmp(tok[1], "rts") ? numeric(tok[1], 16, 65535) : -1;
        } else if (!strcmp(tok[0], "limit") && n == 2) {
            limit = (uint32_t)numeric(tok[1], 10, INT_MAX);
        } else if (!strcmp(tok[0], "set") && n == 3 && nset < 64) {
            set_loc_v[nset] = parse_loc(tok[1]);
            set_val[nset] = numeric(tok[2], 16, set_loc_v[nset] == L_C ? 1 : 255);
            nset++;
        } else if (!strcmp(tok[0], "in") && n == 4 && nin < 16) {
            in_loc[nin] = parse_loc(tok[1]);
            in_lo[nin] = numeric(tok[2], 16, 255);
            in_hi[nin] = numeric(tok[3], 16, in_loc[nin] == L_C ? 1 : 255);
            if (in_lo[nin] > in_hi[nin]) { fprintf(stderr, "empty input range\n"); return 2; }
            for (int j = 0; j < nin; j++)
                if (in_loc[j] == in_loc[nin]) { fprintf(stderr, "duplicate input\n"); return 2; }
            nin++;
        } else if ((!strcmp(tok[0], "assert") || !strcmp(tok[0], "measure")) && n >= 3 && nexpr < 32) {
            Expr *e = &ex[nexpr++];
            memset(e, 0, sizeof *e);
            snprintf(e->name, sizeof e->name, "%s", tok[1]);
            e->is_assert = tok[0][0] == 'a';
            e->mn = LLONG_MAX;
            e->mx = LLONG_MIN;
            parse_expr(e, tok + 2, n - 2);
        } else if (!strcmp(tok[0], "regfree") && n == 2) {
            regfree = numeric(tok[1], 10, INT_MAX);
        } else if (!strcmp(tok[0], "show") && n == 2) {
            show = numeric(tok[1], 10, INT_MAX);
        } else {
            fprintf(stderr, "spec: bad line '%s'\n", tok[0]);
            return 2;
        }
    }
    fclose(f);
    if (base_pc < 0 || !base_pad[0]) { fprintf(stderr, "spec: no base\n"); return 2; }

    /* base state */
    PadMovie pm;
    char err[256];
    if (pad_load(base_pad, &pm, err, sizeof err) != 0) { fprintf(stderr, "%s\n", err); return 2; }
    LiftState st;
    if (lift_init(rom, lcfg, &st, NULL) != LIFT_OK) return 2;
    long k = 0;
    for (; k < base_step && (size_t)k < pm.count; k++)
        if (lift_step_fast(rom, &st, pm.frames[k].pad1, pm.frames[k].pad2) != LIFT_OK) return 2;
    SymHook h;
    memset(&h, 0, sizeof h);
    int found = 0;
    for (; (size_t)k < pm.count; k++) {
        h.stop_pc = base_pc;
        LiftError e = sym_step(rom, lcfg, &st, pm.frames[k].pad1, pm.frames[k].pad2, &h);
        if (e != LIFT_OK) { fprintf(stderr, "base: error %s\n", lift_error_name(e)); return 2; }
        if (h.stopped) { found = 1; break; }
    }
    if (!found) { fprintf(stderr, "base: PC %04X never reached\n", base_pc); return 2; }
    LiftState base = st;
    printf("base %s step %ld pc %04X A=%02X X=%02X Y=%02X P=%02X S=%02X\n", base_pad, k, base_pc, base.a, base.x,
           base.y, base.p, base.s);
    for (int i = 0; i < nset; i++) set_loc(&base, set_loc_v[i], set_val[i]);

    int fixed_reg[6] = {0};
    for (int i = 0; i < nset; i++) if (set_loc_v[i] >= L_A) fixed_reg[set_loc_v[i] - L_A] = 1;
    for (int i = 0; i < nin; i++) if (in_loc[i] >= L_A) fixed_reg[in_loc[i] - L_A] = 1;

    uint64_t live[32] = {0};
    unsigned long long combos = 0, giveup = 0, errors = 0, regdiff = 0;
    int val[16];
    unsigned long long expected = 1;
    for (int i = 0; i < nin; i++) {
        val[i] = in_lo[i];
        unsigned long long span = (unsigned long long)(in_hi[i] - in_lo[i] + 1);
        if (expected > ULLONG_MAX / span) { fprintf(stderr, "too many input combinations\n"); return 2; }
        expected *= span;
    }
    uint64_t rng = 0x1234567;
    h.stop_pc = -1;
    h.track_live = 1;
    for (;;) {
        LiftState pre = base;
        for (int i = 0; i < nin; i++) set_loc(&pre, in_loc[i], val[i]);
        LiftState post = pre;
        memset(h.written, 0, sizeof h.written);
        memset(h.live_in, 0, sizeof h.live_in);
        int r = sym_run_routine(rom, lcfg, &post, exit_pc, pre.s, limit, &h);
        combos++;
        for (int i = 0; i < 32; i++) live[i] |= h.live_in[i];
        if (r == 1) giveup++;
        else if (r == 2) errors++;
        else {
            for (int j = 0; j < nexpr; j++) {
                Expr *e = &ex[j];
                int ok;
                long long v = eval(e, &pre, &post, &ok);
                if (!ok) { fprintf(stderr, "expression %s is malformed\n", e->name); return 2; }
                if (v < e->mn) e->mn = v;
                if (v > e->mx) e->mx = v;
                if (e->is_assert && !v) {
                    e->fails++;
                    if (e->shown < show) {
                        e->shown++;
                        printf("FAIL %s:", e->name);
                        for (int i = 0; i < nin; i++) printf(" %X=%02X", in_loc[i], val[i]);
                        printf("\n");
                    }
                }
            }
            if (regfree && combos % (unsigned long long)regfree == 0) {
                LiftState pre2 = pre;
                uint64_t x = rng = rng * 6364136223846793005ULL + 1442695040888963407ULL;
                if (!fixed_reg[0]) pre2.a = (uint8_t)(x >> 8);
                if (!fixed_reg[1]) pre2.x = (uint8_t)(x >> 16);
                if (!fixed_reg[2]) pre2.y = (uint8_t)(x >> 24);
                if (!fixed_reg[3]) {
                    pre2.p = (uint8_t)(((x >> 32) & 0xCF) | 0x20);
                    if (fixed_reg[4]) pre2.p = (uint8_t)((pre2.p & 0xFE) | (pre.p & 1));
                }
                SymHook h2;
                memset(&h2, 0, sizeof h2);
                h2.stop_pc = -1;
                LiftState post2 = pre2;
                int r2 = sym_run_routine(rom, lcfg, &post2, exit_pc, pre2.s, limit, &h2);
                if (r2 != 0 || memcmp(post2.ram, post.ram, LIFT_RAM_SIZE)) regdiff++;
            }
        }
        int i = 0;
        for (; i < nin; i++) {
            if (val[i] < in_hi[i]) { val[i]++; break; }
            val[i] = in_lo[i];
        }
        if (i == nin) break;
    }
    printf("combinations %llu giveup %llu errors %llu", combos, giveup, errors);
    if (regfree) printf(" regfree-checked %llu regdiff %llu", combos / (unsigned long long)regfree, regdiff);
    printf("\n");
    if (giveup || errors || combos != expected) {
        fprintf(stderr, "incomplete contract evaluation\n");
        return 1;
    }
    for (int j = 0; j < nexpr; j++) {
        Expr *e = &ex[j];
        if (e->is_assert) printf("assert %s: %s (%llu failing)\n", e->name, e->fails ? "FAILS" : "holds", e->fails);
        else printf("measure %s: [%lld, %lld]\n", e->name, e->mn, e->mx);
    }
    uint64_t inset[32] = {0};
    for (int i = 0; i < nin; i++) if (in_loc[i] < L_A) bits_set(inset, (unsigned)in_loc[i]);
    for (int i = 0; i < nset; i++) if (set_loc_v[i] < L_A) bits_set(inset, (unsigned)set_loc_v[i]);
    printf("live-in not enumerated (base values):");
    int nl = 0;
    for (int a = 0; a < LIFT_RAM_SIZE; a++) {
        if (bits_has(live, (unsigned)a) && !bits_has(inset, (unsigned)a) && (a < 0x100 || a >= 0x200)) {
            printf(" %04X=%02X", a, base.ram[a]);
            nl++;
        }
    }
    printf("%s\n", nl ? "" : " none");
    printf("live-in stack bytes:");
    for (int a = 0x100; a < 0x200; a++) if (bits_has(live, (unsigned)a)) printf(" %04X", a);
    printf("\n");
    return 0;
}
