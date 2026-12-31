/* The second 2A03: runs the tests on the gates that `second.py` makes of emu-russia/breaks. Same use and same output as
 * chip.c, but for the netlist, which is compiled in (second_net.h).
 *
 * ORDER=1 (the default) lets the latches look when all gates are quiet, so that a clock is always faster than the data
 * it takes. ORDER=0 takes every change in the order in which it comes. A test whose bytes depend on that is a race.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

static char s[8192];
static long undecided;
static void set(int x, int v);
#include "second_net.h"

static char inside[PROCESSES];
static int fifo[PROCESSES + 1], head, tail, late[PROCESSES], nlate, slow[PROCESSES], nslow;
static struct { int x, v; } held[2 * PROCESSES + 9];
static int nheld, holding, in_order, rdy_low;

static void fail(const char *why) { fprintf(stderr, "second: %s\n", why); exit(1); }

static void wake(int p) {
    if (inside[p]) return;
    inside[p] = 1;
    if (is_slow[p]) slow[nslow++] = p;
    else if (p >= FIRST_LATCH && !in_order) late[nlate++] = p;
    else { fifo[tail] = p; tail = (tail + 1) % (PROCESSES + 1); }
}

static void set(int x, int v) {
    if (holding) { held[nheld].x = x; held[nheld++].v = v; return; }
    if (x == rdy && rdy_low) v = 0;                 /* holds.h pulls RDY down, as the DMA does from inside */
    if (s[x] == v) return;
    s[x] = v;
    for (int i = first_user[x]; i < first_user[x + 1]; i++) wake(user[i]);
}

static void release(void) {
    holding = 0;
    for (int i = 0; i < nheld; i++) set(held[i].x, held[i].v);
    nheld = 0;
}

static void settle(void) {
    for (long n = 0;; n++) {
        if (n > 400000) fail("the chip doesn't settle");
        if (head != tail) {
            int p = fifo[head];
            head = (head + 1) % (PROCESSES + 1);
            inside[p] = 0;
            holding = p >= FIRST_LATCH;
            evaluate(p);
            holding = 0;
        } else if (nheld) {
            release();
        } else if (nlate) {
            int count = nlate;
            nlate = 0;
            holding = 1;
            for (int i = 0; i < count; i++) { inside[late[i]] = 0; evaluate(late[i]); }
            release();
        } else if (nslow) {
            int count = nslow, now[PROCESSES];
            memcpy(now, slow, sizeof(int) * count);
            nslow = 0;
            for (int i = 0; i < count; i++) { inside[now[i]] = 0; evaluate(now[i]); }
        } else {
            return;
        }
    }
}

static int watched[4096], nwatched = -1;            /* WATCH=net,net,...: their values after every edge of the clock */

static void look(void) {
    static long edge;
    if (nwatched < 0) {
        char *w = getenv("WATCH");
        for (nwatched = 0; w && *w; nwatched++) { watched[nwatched] = strtol(w, &w, 10); if (*w) w++; }
    }
    if (!nwatched) return;
    printf("%5ld ", edge++);
    for (int i = 0; i < nwatched; i++) printf(watched[i] < 0 ? " " : "%d", watched[i] < 0 ? 0 : s[watched[i]]);
    printf("\n");
}

static void drive(int x, int v) { set(x, v); settle(); look(); }

static void answer(int v) {
    set(ext_e, v >= 0);
    for (int i = 0; v >= 0 && i < 8; i++) set(ext[i], v >> i & 1);
    settle();
}

static int pin(int x) { return s[x]; }

/* The netlist is compiled in, so the first argument only stands where chip.c has its file. */
static void load_netlist(const char *unused) {
    (void)unused;
    in_order = getenv("ORDER") && atoi(getenv("ORDER")) == 0;
}

static void power_on(void) {
    s[irq] = s[nmi] = 1;
    for (unsigned i = 0; i < sizeof starts_at_1 / sizeof *starts_at_1; i++) s[starts_at_1[i]] = 1;
    for (int i = 0; i < PROCESSES; i++) wake(i);
    settle();
    for (int i = 0; i < 2 * 96; i++) drive(clk, i & 1);
    drive(res, 1);
}

/* The DMA leaves RDY up here, since nothing asks for it. */
static void hold_rdy(int low) { rdy_low = low; set(rdy, !low); settle(); }

#ifndef PROGRAM
#define PROGRAM "run.h"
#endif
#include PROGRAM
