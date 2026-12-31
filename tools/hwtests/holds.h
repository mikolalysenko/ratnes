/* Holds RDY down, and pulls /IRQ and /NMI, in each cycle of each opcode, and prints what is on the bus. For either chip:
 * `holds.py` puts it in the place of `run.h` (PROGRAM).
 *
 *     holds NETLIST PART PARTS WHAT
 *
 * WHAT is one of these. Each line of the output starts with it and with the numbers of the run.
 *   h  each opcode, four ways (a page is crossed or not, flags clear or set), RDY low from cycle k for 1 to 3 cycles
 *   i  each opcode, the four ways, RDY low for 2 cycles from k or never, /IRQ low in cycle j alone
 *   n  the same with /NMI, which stays low from cycle j on, as a console keeps it
 *   s  /IRQ low from the start, so that its own sequence runs, RDY low from k, /NMI low from m on
 *   t  the same with the two lines changed over
 *   r  random programs in random memory with all three lines changing at random. /NMI keeps each level for 13 cycles or
 *      more: a shorter pulse can be lost during an interrupt's own cycles, and no console makes one there.
 *      LAE ($BB) isn't in them, since two values meet on a bus in it and the second 2A03 gives another result.
 * A run ends before the first access to the chip's own registers. tools/cpucheck/src/holds.rt does the same
 * on ratnes' CPU alone.
 */
#include <string.h>

static unsigned char mem[65536];
static int high = 1;
typedef struct { int a, w, d; } Bus;

static int bits(const int *w, int count) {
    int v = 0;
    for (int i = 0; i < count; i++) v |= pin(w[i]) << i;
    return v;
}

/* From one fall of phi2 to the next. */
static Bus cyc(void) {
    int was = pin(phi2);
    Bus b;
    for (;;) {
        b.d = bits(data, 8);
        b.w = !pin(rw);
        b.a = bits(address, 16);
        drive(clk, high);
        high = !high;
        if (pin(phi2) == was) continue;
        was = pin(phi2);
        if (was) answer(pin(rw) ? mem[bits(address, 16)] : -1);
        else {
            if (b.w) mem[b.a] = b.d;
            answer(-1);
            return b;
        }
    }
}

/* The opcode with an operand that fits it, NOPs behind it and nearly everywhere else, and a few bytes that set the registers
 * before. Bit 0 of the variant: the address, or the branch, leaves its page. Bit 1: the flags are set. Bit 2: a branch goes back
 * to the page before. */
static void program(int op, int variant) {
    int cross = variant & 1, at = variant & 4 ? 0x0600 : cross ? 0x05D0 : 0x0580, low = cross ? 0xE8 : 0x20, kind = op & 0x1F;
    int first[] = {0xA2, 0xF0, 0x9A, 0xA9, 0x77, 0x85, 0x40, 0xA9, variant & 2 ? 0xC7 : 0x00, 0x48, 0xA2, 0x35, 0xA0, 0x35,
                   0xA9, 0x5A, 0x28, 0xEA, 0xEA, 0x4C, at & 255, at >> 8};
    memset(mem, 0xEA, sizeof mem);
    memset(mem, 0, 256);
    for (int i = 0; i < 22; i++) mem[0x0400 + i] = first[i];
    mem[at] = op;
    mem[at + 1] = kind == 0x10 ? (variant & 4 ? 0xC0 : 0x40) : kind == 0x01 || kind == 0x03 || kind == 0x11 || kind == 0x13 ? 0x20 : low;
    mem[at + 2] = 6;
    mem[0x20] = mem[0x55] = low;                                       /* ($20),Y and ($20,X) */
    mem[0x21] = mem[0x56] = 6;
    mem[0x0620] = mem[0x06E8] = 0x90;                                  /* JMP () */
    mem[0x0621] = mem[0x06E9] = 7;
    mem[0x1F0] = mem[0x1F1] = 0x33;                                    /* what a pull finds */
    mem[0x1F2] = 0x90;
    mem[0x1F3] = mem[0x1F4] = 7;
    mem[0xFFFA] = mem[0xFFFC] = mem[0xFFFE] = 0;
    mem[0xFFFB] = 9;
    mem[0xFFFD] = 4;
    mem[0xFFFF] = 8;
}

enum { SHOWN = 26, LONG = 160, RANDOM = 20000, NO = -9, JUMP = 0x0415 };

static void done(void) { fflush(stdout); _exit(0); }

/* A reset, and on to the cycle after the read of `at`. */
static void start(int at) {
    drive(res, 0);
    for (int i = 0; i < 24 * 8; i++) { drive(clk, high); high = !high; }
    drive(res, 1);
    for (int i = 0; i < 400; i++) {
        Bus b = cyc();
        if (b.a == at && !b.w) return;
    }
    printf("never there\n");
    done();
}

/* Prints a cycle, or returns 0 at the chip's own registers. */
static int show(Bus b) {
    if ((b.a & 0xFFE0) == 0x4000) return 0;
    printf(b.w ? " W%04X=%02X" : " R%04X", b.a, b.d);
    return 1;
}

/* Cycle -1 fetches the opcode. RDY is low from cycle k for `len` cycles, /IRQ in cycle i alone or from there on, /NMI likewise. */
static void play(int k, int len, int i, int i_stays, int n, int n_stays) {
    for (int t = -1; t < SHOWN; t++) {
        if (t == k) hold_rdy(1);
        if (t == k + len && k != NO) hold_rdy(0);
        if (t == i) drive(irq, 0);
        if (t == i + 1 && i != NO && !i_stays) drive(irq, 1);
        if (t == n) drive(nmi, 0);
        if (t == n + 1 && n != NO && !n_stays) drive(nmi, 1);
        if (!show(cyc())) break;
    }
    printf("\n");
}

/* Each run is a process of its own, so that the chip starts where its parent stands. */
#define CHILD(...) do { fflush(stdout); if (fork() == 0) { __VA_ARGS__; done(); } wait(0); } while (0)

static void runs(int what, int op, int variant) {
    program(op, variant);
    start(JUMP);
    if (what == 'h') {
        CHILD(printf("h %02X %d %d 0:", op, variant, NO); play(NO, 0, NO, 0, NO, 0));
        for (int k = -1; k < 8; k++) for (int len = 1; len <= 3; len++)
            CHILD(printf("h %02X %d %d %d:", op, variant, k, len); play(k, len, NO, 0, NO, 0));
    } else if (what == 's' || what == 't') {
        for (int len = 1; len <= 2; len++) for (int k = -1; k < 14; k++) for (int m = -1; m < 14; m++)
            CHILD(printf("%c %02X %d %d %d %d:", what, op, variant, k, len, m);
                  what == 's' ? play(k, len, 0, 1, m, 1) : play(k, len, m, 1, 0, 1));
    } else {
        for (int k = -2; k < 8; k++) for (int j = -1; j < 11; j++)
            CHILD(int at = k == -2 ? NO : k; printf("%c %02X %d %d %d:", what, op, variant, at, j);
                  what == 'i' ? play(at, 2, j, 0, NO, 0) : play(at, 2, NO, 0, j, 1));
    }
}

/* The opcodes that stop the CPU, and the two whose result hangs on the single chip (ANE, LXA). */
static int allowed(int op) { return !((op & 0x1F) == 0x12 || (op & 0x9F) == 0x02 || op == 0x8B || op == 0xAB); }

static unsigned seed;
static unsigned any(void) {
    seed ^= seed << 13;
    seed ^= seed >> 17;
    seed ^= seed << 5;
    return seed >> 7;
}

/* n % 4 says which lines move: none, RDY, /IRQ too, /NMI too. */
static void random_run(int n) {
    int code[] = {0xA2, 0, 0x9A, 0xA2, 0, 0xA0, 0, 0xA9, 0, 0x48, 0xA9, 0, 0x28, 0x4C, 0, 0}, holes[] = {1, 4, 6, 8, 11};
    seed = 0x9E3779B9u * (n + 1);
    for (int i = 0; i < 65536; i++) do mem[i] = any() >> 3; while (!allowed(mem[i]) || mem[i] == 0xBB);
    for (int i = 0; i < 5; i++) code[holes[i]] = any() >> 3 & 255;
    int at = 0x0600 + (any() >> 3) % 0x3000, held = 0, i_low = 0, n_low = 0, since = 0;
    code[14] = at & 255;
    code[15] = at >> 8;
    for (int i = 0; i < 16; i++) mem[0x0400 + i] = code[i];
    mem[0xFFFC] = 0;
    mem[0xFFFD] = 4;
    start(at);
    printf("r %d:", n);
    for (int t = 0; t < LONG; t++) {
        unsigned r = any();
        if (held > 0) { if (!--held) hold_rdy(0); }
        else if (n % 4 && !(r & 7)) { held = 1 + (r >> 3 & 3); hold_rdy(1); }
        if (n % 4 > 1 && !(r >> 5 & (i_low ? 3 : 15))) { i_low = !i_low; drive(irq, !i_low); }
        since++;
        if (n % 4 > 2 && !(r >> 9 & (n_low ? 3 : 15)) && since > 12) { n_low = !n_low; since = 0; drive(nmi, !n_low); }
        if (!show(cyc())) break;
    }
    printf("\n");
}

int main(int count, char **v) {
    if (count != 5) fail("holds NETLIST PART PARTS WHAT");
    int part = atoi(v[2]), parts = atoi(v[3]), what = v[4][0];
    static const int BEFORE[] = {0xEA, 0x00, 0xA5, 0x90};              /* what an interrupt's own cycles follow */
    load_netlist(v[1]);
    program(0xEA, 0);
    power_on();
    for (int i = 0; i < 30; i++) cyc();
    if (what == 'r') for (int n = part; n < RANDOM; n += parts) CHILD(random_run(n));
    else if (what == 's' || what == 't') {
        for (int n = part; n < 16; n += parts) CHILD(runs(what, BEFORE[n / 4], n % 4));
    } else for (int n = part; n < 256 * 6; n += parts) {
        int op = n / 6, variant = n % 6;
        if (allowed(op) && (variant < 4 || (op & 0x1F) == 0x10)) CHILD(runs(what, op, variant == 5 ? 6 : variant));
    }
    return 0;
}
