/* The sound unit's levels: runs each image from the end of the reset for a number of cycles and writes IMAGE.chip, with
 * N the noise's shift register at the start (bit 14 last), and then, each with its CPU cycle,
 * W the writes to $4000-$4017, S the sample bytes and L the five levels (two pulses, triangle, noise, samples) when they change.
 *     chip NETLIST LIST JOBS CYCLES      (sound.py builds it, on chip.c or second.c)
 */
#define main run_main
#include "run.h"
#undef main
static const int out[5][7] = { OUTS };
static const int wide[5] = { 4, 4, 4, 4, 7 };
static int sample = -1;
static const int lfsr[15] = { NOISE };
static void rise(int a, int first) { sample = (SAMPLE) && a >= 0x8000 ? a : -1; }

int main(int argc, char **argv) {
    if (argc != 5) fail("usage: NETLIST LIST JOBS CYCLES");
    load_netlist(argv[1]);
    FILE *f = fopen(argv[2], "r");
    char line[1024];
    while (f && fgets(line, sizeof line, f)) {
        line[strcspn(line, "\n")] = 0;
        images = realloc(images, sizeof(char *) * (count + 1));
        images[count++] = strdup(line);
    }
    jobs = atoi(argv[3]);
    long most = atol(argv[4]);
    power_on();
    for (int i = 0, busy = 0; i < count; i++, busy++) {
        if (busy >= jobs) { wait(0); busy--; }
        pid_t child = fork();
        if (child < 0) fail("no process");
        if (!child) { mine = i; break; }
    }
    if (mine < 0) { while (wait(0) > 0) {} return 0; }
    load_image(images[mine]);
    char name[1100];
    snprintf(name, sizeof name, "%s.chip", images[mine]);
    FILE *o = fopen(name, "w");
    fprintf(o, "N -1 %04X\n", read_bits(lfsr, 15));
    int was[5] = { -1, -1, -1, -1, -1 };
    for (long c = 0; c < most; c++) {
        int a, first, reads;
        cycle(&a, &first, &reads, rise);
        if (!reads && a >= 0x4000 && a < 0x4018) fprintf(o, "W %ld %04X %02X\n", c, a, mem[a]);
        if (sample >= 0) fprintf(o, "S %ld %04X %02X\n", c, sample, mem[sample]);
        int now5[5], other = 0;
        for (int k = 0; k < 5; k++) { now5[k] = read_bits(out[k], wide[k]); other |= now5[k] != was[k]; was[k] = now5[k]; }
        if (other) fprintf(o, "L %ld %d %d %d %d %d\n", c, was[0], was[1], was[2], was[3], was[4]);
    }
    fclose(o);
    return 0;
}
