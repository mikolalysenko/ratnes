/* A short Visual 2A03 experiment. Watch the actual OUT pins at the end of
 * every cycle, and the PCM buffer on a DMC fetch that can also enable a
 * controller port. See README.md for reproduction.
 * https://www.nesdev.org/wiki/Visual_2A03
 * https://www.nesdev.org/wiki/DMA#Register_conflicts
 */
#define main run_main
#include "run.h"
#undef main

static const int outputs[] = {10007, 10008, 10005};
static const int pcm[] = {11106, 11138, 11186, 11219, 11264, 11301, 11330, 11352};
static int get, selected;

static void rise(int address_at_rise, int fetch) {
    get = pin(11434); /* apu_clk1 */
    selected = !pin(10006) | ((!pin(10029)) << 1);
}

/* STA $4016 on both phases. INC $4016 has two consecutive writes.
 * BIT $00 changes their parity. Nothing answers on the controller lines.
 * The observed write bytes, including both writes of each INC, are printed.
 */
static void strobes(void) {
    static const unsigned char code[] = {
        0xA9, 7, 0x8D, 0x16, 0x40, 0xA9, 0, 0x8D, 0x16, 0x40, 0x24, 0,
        0xA9, 5, 0x8D, 0x16, 0x40, 0xA9, 2, 0x8D, 0x16, 0x40,
        0xA9, 4, 0x8D, 0x16, 0x40, 0x24, 0, 0xA9, 7, 0x8D, 0x16, 0x40,
        0xEE, 0x16, 0x40, 0x24, 0, 0xEE, 0x16, 0x40,
        0x4C, 0x2A, 0x80
    };
    memcpy(mem + 0x8000, code, sizeof code);
    mem[0xFFFD] = 0x80;
    int written = 0, last = 0, stores = 0;
    for (int c = 0; c < 100; c++) {
        int a, first, reads;
        cycle(&a, &first, &reads, rise);
        int store = !reads && a == 0x4016;
        if (store) {
            written = mem[a] & 7;
            stores++;
        }
        int now = read_bits(outputs, 3);
        if (store || now != last)
            printf("%2d %s %04X %c %02X OUT=%d -> %d\n",
                   c, get ? "GET" : "PUT", a, reads ? 'r' : 'w', mem[a], last, now);
        if (now != (get ? written : last)) fail("OUT timing differs");
        last = now;
    }
    if (stores != 10) fail("missing $4016 store");
}

static void sample(int expected_port, int first_port) {
    for (int c = 0; c < 12000; c++) {
        int a, first, reads;
        cycle(&a, &first, &reads, rise);
        if (!reads || a < 0xC015 || a > 0xC017) continue;
        int pins = read_bits(outputs, 3), byte = read_bits(pcm, 8);
        printf("%d %04X ports=%d OUT=%d ROM=%02X PCM=%02X\n", c, a, selected, pins, mem[a], byte);
        if (first_port) {
            if (a != 0xC016) continue;
            if (pins != 0 || selected != expected_port || byte != mem[a]) fail("unexpected $C016 sample");
            return;
        }
        if (a != 0xC017) continue;
        if (pins != 4 || selected != expected_port || byte != 0x5E) fail("unexpected DMA sample");
        return;
    }
    fail("no controller sample");
}

int main(int argc, char **argv) {
    if (argc != 2 && argc != 4 && argc != 5) fail("usage: portpins NETLIST [PRG EXPECTED_PORT [C016]]");
    if (argc == 5 && strcmp(argv[4], "C016")) fail("expected C016");
    load_netlist(argv[1]);
    if (argc >= 4) load_image(argv[2]);
    power_on();
    if (argc == 2) strobes();
    else sample(atoi(argv[3]), argc == 5);
    return 0;
}
