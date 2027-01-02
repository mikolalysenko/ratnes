/* What both simulated chips share (chip.c, second.c): memory, the way to `launch`, a process for each image, and what it
 * prints. The chip before it gives `load_netlist`, `power_on`, `drive`, `answer`, `pin` and `read_bits`, and the numbers of
 * its nodes: `clk`, `rw`, `fetches`, `phi2`, `data` and `address`.
 */
enum { TARGET = 0x0400, ALONE_AT = 0xFFF2, OWN_LONG = 0xFFF4, SHARED = 0xFFF6, RESULTS = 0x0300 };

static int launch, timed;
static unsigned char mem[65536];

static int read_bits(const int *w, int count) {
    int v = 0;
    for (int i = 0; i < count; i++) v |= pin(w[i]) << i;
    return v;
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
    if (a == 0x3F15 && reads) return 0;        /* the PPU's $2005, which gives what its latch holds: junk here */
    if (a < 0x4000 || (a >= 0x4020 && a < 0x8000)) return 1;
    return reads ? a == 0x4016 || a == 0x4017 : a >= 0x8000;
}

/* Runs one CPU cycle. `*a` is its address, `*first` whether it fetches an opcode. */
static void cycle(int *a, int *first, int *reads, void (*at_rise)(int, int)) {
    int was = pin(phi2);
    for (;;) {
        static int high = 1;
        int value = read_bits(data, 8);
        *reads = pin(rw);
        *first = pin(fetches);
        *a = read_bits(address, 16);
        drive(clk, high);
        high = !high;
        if (pin(phi2) == was) continue;
        was = pin(phi2);
        if (was) {
            int at = read_bits(address, 16);
            at_rise(at, pin(fetches));
            if (!pin(rw)) answer(-1);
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
    mem[0x3F15] = x >> 8;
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
    if (argc < 6) fail("usage: NETLIST LIST JOBS LAUNCH TIMED [CYCLES]");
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
    return 1;
}
