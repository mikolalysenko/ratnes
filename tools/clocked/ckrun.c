/*
 * ckrun: replays a file of controller inputs on the machine of clocked.c.
 *
 *   ckrun ROM PADS [--dot-offset N] [--get-first 0|1] [--trace OUT] [--compare TRACE] [--save FRAME FILE] [--show N] [--ram-code] [--unofficial]
 *
 * PADS has one line a frame, "p1 p2" in hex, A in bit 0 to Right in bit 7. A trace has 2,048 bytes of
 * RAM a frame, as `ratnes` has them at the start of each vertical blank (tools/compare/run.py).
 * With --ram-code the program may run code in RAM, with --unofficial also opcodes outside the official 151. With --compare it ends with status 1 at the first frame that differs, and says where.
 */
#include "clocked.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static CkRom rom;

int main(int argc, char **argv) {
    const char *trace = 0, *compare = 0, *save = 0;
    long save_at = -1, show = 12;
    CkPhase phase = {0, 0};
    CkRun run = {0};
    if (argc < 3) { fprintf(stderr, "usage: ckrun ROM PADS [options]; see ckrun.c\n"); return 2; }
    for (int i = 3; i < argc; i++) {
        int more = argc - i - 1;
        if (!strcmp(argv[i], "--dot-offset") && more) phase.dot_offset = (uint8_t)atoi(argv[++i]);
        else if (!strcmp(argv[i], "--get-first") && more) phase.get_first = (uint8_t)atoi(argv[++i]);
        else if (!strcmp(argv[i], "--trace") && more) trace = argv[++i];
        else if (!strcmp(argv[i], "--compare") && more) compare = argv[++i];
        else if (!strcmp(argv[i], "--show") && more) show = atol(argv[++i]);
        else if (!strcmp(argv[i], "--ram-code")) run.allow_ram_code = 1;
        else if (!strcmp(argv[i], "--unofficial")) run.unofficial = 1;
        else if (!strcmp(argv[i], "--save") && more > 1) { save_at = atol(argv[++i]); save = argv[++i]; }
        else { fprintf(stderr, "bad option %s\n", argv[i]); return 2; }
    }
    char err[200];
    if (ck_load(argv[1], &rom, err, sizeof err)) { fprintf(stderr, "%s\n", err); return 2; }
    FILE *pads = fopen(argv[2], "r"), *out = trace ? fopen(trace, "wb") : 0, *ref = compare ? fopen(compare, "rb") : 0;
    if (!pads || (trace && !out) || (compare && !ref)) { fprintf(stderr, "cannot open a file\n"); return 2; }
    static CkState s;
    unsigned p1, p2;
    long frame = 0, same = 0;
    int bad = 0;
    clock_t began = clock();
    while (!bad && fscanf(pads, "%x %x", &p1, &p2) == 2) {
        CkError e = frame ? ck_frame(&rom, &run, &s, (uint8_t)p1, (uint8_t)p2) : ck_init(&rom, &run, &s, phase, 0);
        if (e) { printf("frame %ld: %s at %04X (%04X)\n", frame, ck_error(e), run.err_pc, run.err_addr); return 3; }
        uint8_t now[CK_RAM], want[CK_RAM];
        ck_sample(&run, &s, now);
        if (out) fwrite(now, 1, CK_RAM, out);
        if (ref) {
            if (fread(want, 1, CK_RAM, ref) != CK_RAM) break;
            if (memcmp(now, want, CK_RAM)) {
                long n = 0;
                printf("frame %ld differs (pc %04X, cycle %llu):", frame, s.pc, (unsigned long long)s.cyc);
                for (int i = 0; i < CK_RAM; i++) if (now[i] != want[i] && n++ < show) printf(" %04X=%02X/%02X", i, now[i], want[i]);
                printf(" (%ld bytes, mine/theirs)\n", n);
                bad = 1;
            } else same++;
        }
        if (frame == save_at) { FILE *f = fopen(save, "wb"); if (!f || fwrite(&s, sizeof s, 1, f) != 1) { fprintf(stderr, "cannot save\n"); return 2; } fclose(f); }
        frame++;
    }
    double sec = (double)(clock() - began) / CLOCKS_PER_SEC;
    if (out) fclose(out);
    printf("%ld frames, %llu instructions, %.3f s", frame, (unsigned long long)run.instrs, sec);
    if (ref) printf(", %ld frames equal", same);
    printf("\n");
    return bad;
}
