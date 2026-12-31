/* The 2A03 itself, transistor by transistor: runs the test ROM's tests and says what each left behind.
 *
 *     chip NETLIST LIST JOBS [CYCLES]
 *
 * NETLIST is what `netlist.py` makes of the Visual 2A03 (https://www.nesdev.org/wiki/Visual_2A03), which is not
 * in this repository. LIST names one image of 32 KiB of ROM in a line. The way to `launch` is the same in all, so
 * it is run once, and each image goes on from there in a process of its own. For each one a line:
 *
 *     NUMBER CYCLES BYTES   from `launch` to `timed` (runner.s), and the 32 bytes at $0300
 *     NUMBER stopped WHY    a bus access that only a whole console can answer, or no end
 *
 * A transistor is a switch and a node is 0 or 1, as in the original's simulator: a node takes ground before power
 * before a pull-up before what one of its group held. Four things need time, or the result depends on the
 * order of the list:
 *
 *   - The four long buses of the data path take RISE steps to go from 0 to 1. With that, ANC, ASR, ARR and LAE,
 *     which put two values on one bus, do what consoles do. From 2 to 20 steps the results are the same.
 *   - The strobes that open a register for a write come LATE, after the data. Otherwise the register sees the last
 *     byte on the bus for a moment, and the $40 of `sta $4017` clears the frame counter's interrupt flag. On
 *     consoles a write of $00 or $80 leaves it alone (blargg's apu_test, 3-irq_flag).
 *   - The switches that give the address bus to its next user open last of all. Otherwise two of them have it for a
 *     moment, and the sample channel's address counter loses bits during a sprite DMA. No game with samples would
 *     sound right.
 *   - The latch that reports a fetched sample byte closes a little after its clock. AccuracyCoin's "Interrupt
 *     flag latency" shows that on consoles (docs/pinning.md, "The cycle in which the DMC's interrupt flag
 *     reaches the CPU").
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

enum { RISE = 6, LATE = 40, STEPS = 900, SLOW = 80 };

typedef struct { int gate, a, b; char on, late; } Switch;

static int nodes, switches, ground, power;
static Switch *sw;
static char *state, *up, *down, *queued, *lag;
static int **gates, *ngates, **ends, *nends;      /* the switches that a node opens, and those that touch it */
static int *waiting, nwaiting, *now, *next, nnext, *group, ngroup, *mark, stamp, *wake, nwake, step;
static int slow[SLOW], nslow, delay[SLOW], data[8], address[16];
static int clk, res, irq, nmi, so, rw, fetches, phi2, latch_clock, latch_a, latch_b;
static Switch *latch;

static void fail(const char *why) { fprintf(stderr, "chip: %s\n", why); exit(1); }

static void queue(int x) {
    if (x == ground || x == power || queued[x]) return;
    queued[x] = 1;
    next[nnext++] = x;
}

static int saw_ground, saw_power;
enum { RDY = 10758 };
static int rdy_low;               /* holds.h pulls RDY down, as the DMA does from inside */

static void collect(int x) {
    if (mark[x] == stamp) return;
    mark[x] = stamp;
    group[ngroup++] = x;
    if (x == ground) { saw_ground = 1; return; }
    if (x == power) { saw_power = 1; return; }
    if (x == RDY && rdy_low) saw_ground = 1;
    for (int i = 0; i < nends[x]; i++) {
        Switch *s = sw + ends[x][i];
        if (s->on) collect(s->a == x ? s->b : s->a);
    }
}

static int level(void) {
    if (saw_ground) return 0;
    if (saw_power) return 1;
    for (int i = 0; i < ngroup; i++) {
        int y = group[i];
        if (up[y]) return 1;
        if (down[y]) return 0;
        if (state[y]) return 1;
    }
    return 0;
}

/* Whether a slow node in the group has to rise and its time isn't over. */
static int rising(int v) {
    int wait = 0;
    for (int i = 0; i < ngroup; i++) {
        int y = group[i];
        if (!lag[y] || !v || state[y]) continue;
        if (!wake[y]) { wake[y] = step + lag[y]; nwake++; }
        if (wake[y] > step) wait = 1;
    }
    if (wait) return 1;
    for (int i = 0; i < ngroup; i++) {
        int y = group[i];
        if (lag[y] && wake[y]) { wake[y] = 0; nwake--; }
    }
    return 0;
}

static void update(int x) {
    if (x == ground || x == power) return;
    stamp++;
    ngroup = saw_ground = saw_power = 0;
    collect(x);
    int v = level();
    if (rising(v)) return;
    for (int i = 0; i < ngroup; i++) {
        int y = group[i];
        if (y == ground || y == power || state[y] == v) continue;
        state[y] = v;
        for (int k = 0; k < ngates[y]; k++) {
            Switch *s = sw + gates[y][k];
            if (s->on == v) continue;
            if (v && s->late) { waiting[nwaiting++] = s - sw; continue; }
            s->on = v;
            queue(s->a);
            if (!v) queue(s->b);
        }
    }
}

/* Opens the switches that had to wait until all else is quiet. */
static void open_late(void) {
    for (int i = 0; i < nwaiting; i++) {
        Switch *s = sw + waiting[i];
        if (s->on || !state[s->gate]) continue;
        s->on = 1;
        queue(s->a);
        queue(s->b);
    }
    nwaiting = 0;
}

static void settle(void) {
    for (int turn = 0; nnext || nwake || nwaiting; turn++) {
        if (turn > STEPS) fail("the chip doesn't settle");
        if (!nnext && !nwake) open_late();
        step++;
        if (nwake) {
            int first = 0;
            for (int i = 0; i < nslow; i++) {
                int w = wake[slow[i]];
                if (w && (!first || w < first)) first = w;
            }
            if (!nnext && step < first) step = first;
            for (int i = 0; i < nslow; i++)
                if (wake[slow[i]] && wake[slow[i]] <= step) queue(slow[i]);
        }
        int *t = now, count = nnext;
        now = next;
        next = t;
        nnext = 0;
        for (int i = 0; i < count; i++) queued[now[i]] = 0;
        for (int i = 0; i < count; i++) update(now[i]);
    }
}

static void drive(int x, int v) {
    up[x] = v;
    down[x] = !v;
    queue(x);
    settle();
    if (latch->on != state[latch_clock]) {
        latch->on = state[latch_clock];
        queue(latch->a);
        queue(latch->b);
        settle();
    }
}

/* What memory puts on the data bus, or nothing for a value below 0. */
static void answer(int v) {
    for (int i = 0; i < 8; i++) {
        int x = data[i];
        up[x] = v >= 0 && (v >> i & 1);
        down[x] = v >= 0 && !up[x];
        queue(x);
    }
    settle();
}

static int pin(int x) { return state[x]; }

static int *take(FILE *f, const char *name, int count, int *into) {
    char word[64];
    if (fscanf(f, "%63s", word) != 1 || strcmp(word, name)) fail("the netlist file isn't netlist.py's");
    for (int i = 0; i < count; i++)
        if (fscanf(f, "%d", into + i) != 1) fail("the netlist file is cut off");
    return into;
}

static void append(int ***table, int **counts, int x, int value) {
    (*table)[x] = realloc((*table)[x], sizeof(int) * ((*counts)[x] + 1));
    (*table)[x][(*counts)[x]++] = value;
}

static void load_netlist(const char *path) {
    FILE *f = fopen(path, "r");
    if (!f) fail("no netlist");
    int head[4], pins[11], users[4], pulled;
    take(f, "size", 4, head);
    nodes = head[0]; switches = head[1]; ground = head[2]; power = head[3];
    take(f, "pins", 11, pins);
    clk = pins[0]; res = pins[1]; irq = pins[2]; nmi = pins[3]; so = pins[4]; rw = pins[5]; fetches = pins[6];
    phi2 = pins[7]; latch_clock = pins[8]; latch_a = pins[9]; latch_b = pins[10];
    take(f, "data", 8, data);
    take(f, "address", 16, address);
    take(f, "slow", 1, &nslow);
    if (nslow > SLOW) fail("too many slow nodes");
    for (int i = 0; i < nslow; i++)
        if (fscanf(f, "%d %d", slow + i, delay + i) != 2) fail("the netlist file is cut off");
    state = calloc(nodes, 1); up = calloc(nodes, 1); down = calloc(nodes, 1);
    queued = calloc(nodes, 1); lag = calloc(nodes, 1);
    now = calloc(nodes, sizeof(int)); next = calloc(nodes, sizeof(int)); group = calloc(nodes, sizeof(int));
    mark = calloc(nodes, sizeof(int)); wake = calloc(nodes, sizeof(int));
    ngates = calloc(nodes, sizeof(int)); nends = calloc(nodes, sizeof(int));
    gates = calloc(nodes, sizeof(int *)); ends = calloc(nodes, sizeof(int *));
    sw = calloc(switches, sizeof(Switch));
    waiting = calloc(switches, sizeof(int));
    for (int i = 0; i < nslow; i++) lag[slow[i]] = delay[i] ? LATE : RISE;
    take(f, "users", 4, users);
    take(f, "pulled", 1, &pulled);
    for (int i = 0, x; i < pulled; i++) {
        if (fscanf(f, "%d", &x) != 1) fail("the netlist file is cut off");
        if (x != ground && x != power) up[x] = 1;
    }
    for (int i = 0; i < switches; i++) {
        if (fscanf(f, "%d %d %d", &sw[i].gate, &sw[i].a, &sw[i].b) != 3) fail("the netlist file is cut off");
        int held = sw[i].gate == latch_clock && ((sw[i].a == latch_a && sw[i].b == latch_b)
                                                 || (sw[i].a == latch_b && sw[i].b == latch_a));
        if (held && !latch) latch = sw + i;           /* `drive` moves this one, after everything else */
        else append(&gates, &ngates, sw[i].gate, i);
        for (int k = 0; k < 4; k++)
            if (sw[i].gate == users[k] && sw[i].b != ground) sw[i].late = 1;
        append(&ends, &nends, sw[i].a, i);
        append(&ends, &nends, sw[i].b, i);
    }
    fclose(f);
    if (!latch) fail("the latch of the sample byte's report isn't there");
}

static void power_on(void) {
    state[power] = 1;
    for (int i = 0; i < switches; i++) sw[i].on = sw[i].gate == power;
    drive(clk, 0);
    for (int i = 0; i < 6; i++) { drive(clk, 1); drive(clk, 0); }
    drive(res, 0); drive(so, 0); drive(irq, 1); drive(nmi, 1);
    for (int i = 0; i < nodes; i++) if (nends[i] || ngates[i]) queue(i);
    settle();
    for (int i = 0; i < 96; i++) { drive(clk, 1); drive(clk, 0); }
    drive(res, 1);
}

static void hold_rdy(int low) { rdy_low = low; queue(RDY); settle(); }

#ifndef PROGRAM
#define PROGRAM "run.h"
#endif
#include PROGRAM
