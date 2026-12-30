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

enum { RISE = 6, LATE = 40, STEPS = 900, SLOW = 80, TARGET = 0x0400, ALONE_AT = 0xFFF2, OWN_LONG = 0xFFF4, SHARED = 0xFFF6, RESULTS = 0x0300 };

typedef struct { int gate, a, b; char on, late; } Switch;

static int nodes, switches, ground, power, launch, timed;
static Switch *sw;
static char *state, *up, *down, *queued, *lag;
static int **gates, *ngates, **ends, *nends;      /* the switches that a node opens, and those that touch it */
static int *waiting, nwaiting, *now, *next, nnext, *group, ngroup, *mark, stamp, *wake, nwake, step;
static int slow[SLOW], nslow, delay[SLOW], data[8], address[16];
static int clk, res, irq, nmi, so, rw, fetches, phi2, latch_clock, latch_a, latch_b;
static Switch *latch;
static unsigned char mem[65536];

static void fail(const char *why) { fprintf(stderr, "chip: %s\n", why); exit(1); }

static void queue(int x) {
    if (x == ground || x == power || queued[x]) return;
    queued[x] = 1;
    next[nnext++] = x;
}

static int saw_ground, saw_power;

static void collect(int x) {
    if (mark[x] == stamp) return;
    mark[x] = stamp;
    group[ngroup++] = x;
    if (x == ground) { saw_ground = 1; return; }
    if (x == power) { saw_power = 1; return; }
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

static int read_bits(const int *w, int count) {
    int v = 0;
    for (int i = 0; i < count; i++) v |= state[w[i]] << i;
    return v;
}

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

static void load_image(const char *path) {
    FILE *f = fopen(path, "rb");
    if (!f || fread(mem + 0x8000, 1, 0x8000, f) != 0x8000) fail("no image of 32 KiB");
    fclose(f);
}

static int in_ram(int a) { return a < 0x2000 ? a & 0x7FF : a; }

/* A place that only a whole console can answer for (the PPU, the controllers, the board), or the runner's memory. */
static int outside(int a, int reads) {
    if (a < 0x2000) return !reads && (a & 0x7FF) >= 0x400 && (a & 0x7FF) < 0x600 && (a & 0x7F8) != 0x418;
    if (a == 0x2004 && !reads) return 0;       /* the sprite DMA writes there, and nothing comes back */
    if (a < 0x4000 || (a >= 0x4020 && a < 0x8000)) return 1;
    return reads ? a == 0x4016 || a == 0x4017 : a >= 0x8000;
}

/* Runs one CPU cycle. `*a` is its address, `*first` whether it fetches an opcode. */
static void cycle(int *a, int *first, int *reads, void (*at_rise)(int, int)) {
    int was = state[phi2];
    for (;;) {
        static int high = 1;
        int value = read_bits(data, 8);
        *reads = state[rw];
        *first = state[fetches];
        *a = read_bits(address, 16);
        drive(clk, high);
        high = !high;
        if (state[phi2] == was) continue;
        was = state[phi2];
        if (was) {
            int at = read_bits(address, 16);
            at_rise(at, state[fetches]);
            if (!state[rw]) answer(-1);
            else if (at < 0x4000 || at >= 0x4020) answer(mem[in_ram(at)]);
        } else {
            if (!*reads && *a < 0x8000) mem[in_ram(*a)] = value;
            answer(-1);         /* memory lets go of the bus before the CPU may write */
            return;
        }
    }
}

static char **images;
static int count, jobs, mine = -1, launched;

/* Junk in what the runner keeps in $0400 to $05FF, but for the words that a test may set. build.py gives each test
 * twice, at two addresses and with other junk around it in ROM: a test whose result depends on that is no good. */
static void spoil(void) {
    unsigned x = 12345 + 678 * mine;
    for (int a = 0x0400; a < 0x0600; a++) {
        x = x * 1103515245 + 12345;
        if (a != 0x0402 && a != 0x0403 && (a < 0x0418 || a >= 0x041C)) mem[a] = x >> 16;
    }
}

static int word(int a) { return mem[a] | mem[a + 1] << 8; }

/* A read of a byte that isn't the same in each ROM: another test's code, the end of the runner, or what it keeps in RAM.
 * build.py asks for this check with a length at OWN_LONG, for tests that nobody has thought through. */
static int foreign(int a, int reads) {
    if (!word(OWN_LONG) || !reads) return 0;
    if (a < 0x2000) {
        a = in_ram(a);
        return a >= 0x0400 && a < 0x0600 && a != 0x0402 && a != 0x0403 && (a < 0x0418 || a >= 0x041C);
    }
    if (a >= 0x8000 && a < 0xC000) return a < word(ALONE_AT) || a >= word(ALONE_AT) + word(OWN_LONG);
    return a >= word(SHARED) && a < 0xFFFA;
}

/* At the first look at `launch` each image gets a process. */
static void at_rise(int a, int first) {
    if (launched || !first || a != launch) return;
    launched = 1;
    for (int i = 0, busy = 0; i < count; i++, busy++) {
        if (busy >= jobs) { wait(0); busy--; }
        fflush(stdout);
        pid_t child = fork();
        if (child < 0) fail("no process");
        if (!child) { mine = i; break; }
    }
    if (mine < 0) {
        while (wait(0) > 0) {}
        exit(0);
    }
    load_image(images[mine]);
    mem[TARGET] = mem[ALONE_AT];
    mem[TARGET + 1] = mem[ALONE_AT + 1];
}

int main(int argc, char **argv) {
    if (argc < 6) fail("usage: chip NETLIST LIST JOBS LAUNCH TIMED [CYCLES]");
    load_netlist(argv[1]);
    FILE *f = fopen(argv[2], "r");
    char line[1024];
    while (f && fgets(line, sizeof line, f)) {
        line[strcspn(line, "\n")] = 0;
        images = realloc(images, sizeof(char *) * (count + 1));
        images[count++] = strdup(line);
    }
    if (!count) fail("no images");
    jobs = atoi(argv[3]);
    launch = strtol(argv[4], 0, 16);
    timed = strtol(argv[5], 0, 16);
    long most = argc > 6 ? atol(argv[6]) : 20000, passed = 0;
    int begun = 0;
    int trace = getenv("TRACE") != 0;
    load_image(images[0]);
    power_on();
    for (long i = 0; launched || i < 100000; i++) {
        int a, first, reads;
        cycle(&a, &first, &reads, at_rise);
        if (!launched) continue;
        if (trace) printf("%ld %04X %02X %c%s\n", passed, a, read_bits(data, 8), reads ? 'r' : 'W', first ? " *" : "");
        if (!begun && first && a == word(ALONE_AT)) { begun = 1; spoil(); }
        if (first && a == timed) {
            printf("%d %ld ", mine, passed);
            for (int k = 0; k < 32; k++) printf("%02X", mem[RESULTS + k]);
            printf("\n");
            return 0;
        }
        if (begun && foreign(a, reads)) { printf("%d stopped by a read of $%04X\n", mine, a); return 0; }
        if (outside(a, reads)) { printf("%d stopped at %04X\n", mine, a); return 0; }
        if (++passed > most) { printf("%d stopped after %ld cycles\n", mine, passed); return 0; }
    }
    fail("the start never came to `launch`");
}
