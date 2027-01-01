/*
 * ckrun: replays a file of controller inputs on the machine of clocked.c.
 *
 *   ckrun ROM PADS [--dot-offset N] [--get-first 0|1] [--trace OUT] [--compare TRACE] [--save FRAME FILE] [--show N] [--ram-code]
 *         [--unofficial] [--open-bus] [--watch LO-HI] [--reach B:AAAA[,B:AAAA]..] [--cover FILE]
 *
 * PADS has one line a frame, "p1 p2" in hex, A in bit 0 to Right in bit 7. A trace has 2,048 bytes of
 * RAM a frame, as `ratnes` has them at the start of each vertical blank (tools/compare/run.py).
 * With --ram-code the program may run code in RAM, with --unofficial also opcodes outside the official 151.
 * With --open-bus it may also run code at 4020 to 7FFF, where these boards have nothing.
 * With --compare it ends with status 1 at the first frame that differs, and says where.
 * --watch prints every write that changes a byte of this part of RAM: frame, bank and address of the instruction, address, old and new
 * value. --reach prints the first frame in which the instruction at each of these places is run. --cover writes every place
 * where one has run, for `python3 -m tools.kit list`.
 */
#include "clocked.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define PLACES 32

static CkRom rom;
static uint32_t ran[CK_MAX_PRG];
static uint8_t page[CK_MAX_PRG];
static long frame;

static void changed(void *user, const CkState *s, uint16_t pc, uint16_t addr, uint8_t old, uint8_t val) {
    (void)user;
    unsigned bank = rom.mapper != 5 ? s->bank : pc < 0x8000u ? 0 : ck_place(&rom, s, pc) / 0x2000u;
    if (old != val) printf("frame %ld %X:%04X %04X %02X>%02X\n", frame, bank, pc, addr, old, val);
}

/* The offset in PRG ROM of B:AAAA. Banks have the size that the board switches, 8 KiB for the MMC5; a fixed part is written as the last bank. */
static long offset(const CkRom *r, unsigned bank, unsigned addr) {
    uint32_t size = r->mapper == 5 ? 0x2000u : r->mapper == 2 ? 0x4000u : 0x8000u;
    if (r->mapper == 9) { /* clocked.h says how its banks are laid out */
        if (addr < 0x8000u || bank > 15u || (addr >= 0xA000u && bank != 9u + (addr >> 13))) return -1;
        return (long)(addr >= 0xC000u ? 0x40000u + (addr & 0x3FFFu) : (addr >= 0xA000u ? 0u : bank * 0x4000u) + (addr & 0x3FFFu));
    }
    if (r->mapper == 0 || r->mapper == 3) return addr < 0x8000u ? -1 : (long)((addr - 0x8000u) % r->prg_len);
    return addr < 0x8000u || (bank + 1u) * size > r->prg_len ? -1 : (long)(bank * size + (addr & (size - 1u)));
}

/* Writes each place in ROM where an instruction has run, and how often, as tools/banked does. */
static int covered(const char *path) {
    FILE *f = path ? fopen(path, "w") : 0;
    if (!f) { if (path) fprintf(stderr, "cannot write %s\n", path); return !path; }
    if (rom.mapper == 9) {
        for (uint32_t p = 0; p < 0x20000u; p++) {
            uint32_t b = p >> 13, low = p & 0x1FFFu, n = 0;
            if (b < 13u) n = ran[b * 0x4000u + low];
            else if (b > 13u) n = ran[0x40000u + (b - 14u) * 0x2000u + low];
            else for (uint32_t k = 0; k < 16u; k++) n += ran[k * 0x4000u + 0x2000u + low];
            if (n) fprintf(f, "%02X:%04X %u\n", b, (unsigned)((b < 13u ? 0x8000u : b * 0x2000u - 0x10000u) + low), n);
        }
        return !fclose(f);
    }
    uint32_t unit = rom.mapper == 5 ? 0x2000u : rom.mapper == 7 ? 0x8000u : 0x4000u;
    for (uint32_t p = 0; p < rom.prg_len; p++) {
        unsigned base = rom.mapper == 5 ? page[p] * 0x2000u : unit == 0x4000u && p + unit >= rom.prg_len ? 0xC000u : 0x8000u;
        if (ran[p]) fprintf(f, "%02X:%04X %u\n", p / unit, base + p % unit, ran[p]);
    }
    return !fclose(f);
}

int main(int argc, char **argv) {
    const char *trace = 0, *compare = 0, *save = 0, *reach = 0, *cover = 0;
    struct { unsigned bank, addr; long at; } place[PLACES];
    int places = 0;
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
        else if (!strcmp(argv[i], "--open-bus")) run.open_bus = 1;
        else if (!strcmp(argv[i], "--reach") && more) reach = argv[++i];
        else if (!strcmp(argv[i], "--cover") && more) cover = argv[++i];
        else if (!strcmp(argv[i], "--watch") && more) {
            unsigned lo, hi;
            if (sscanf(argv[++i], "%x-%x", &lo, &hi) != 2 || lo > hi || hi >= CK_RAM) { fprintf(stderr, "bad range\n"); return 2; }
            run.watch = changed, run.watch_lo = (uint16_t)lo, run.watch_hi = (uint16_t)hi;
        }
        else if (!strcmp(argv[i], "--save") && more > 1) { save_at = atol(argv[++i]); save = argv[++i]; }
        else { fprintf(stderr, "bad option %s\n", argv[i]); return 2; }
    }
    char err[200];
    if (ck_load(argv[1], &rom, err, sizeof err)) { fprintf(stderr, "%s\n", err); return 2; }
    for (const char *p = reach; p && *p; p += strcspn(p, ","), p += *p == ',') {
        if (places == PLACES || sscanf(p, "%x:%x", &place[places].bank, &place[places].addr) != 2
            || (place[places].at = offset(&rom, place[places].bank, place[places].addr)) < 0) { fprintf(stderr, "bad place\n"); return 2; }
        places++;
    }
    if (places || cover) run.exec = ran, run.exec_page = page;
    FILE *pads = fopen(argv[2], "r"), *out = trace ? fopen(trace, "wb") : 0, *ref = compare ? fopen(compare, "rb") : 0;
    if (!pads || (trace && !out) || (compare && !ref)) { fprintf(stderr, "cannot open a file\n"); return 2; }
    static CkState s;
    unsigned p1, p2;
    long same = 0;
    int bad = 0;
    clock_t began = clock();
    while (!bad && fscanf(pads, "%x %x", &p1, &p2) == 2) {
        CkError e = frame ? ck_frame(&rom, &run, &s, (uint8_t)p1, (uint8_t)p2) : ck_init(&rom, &run, &s, phase, 0);
        if (e) {
            printf("frame %ld: %s at %04X (%04X)\n", frame, ck_error(e), run.err_pc, run.err_addr);
            return covered(cover) ? 3 : 2;
        }
        for (int i = 0; i < places; i++) {
            if (place[i].at < 0 || !ran[place[i].at]) continue;
            printf("frame %ld runs %X:%04X\n", frame, place[i].bank, place[i].addr);
            place[i].at = -1;
        }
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
    if (run.opened) printf(", %llu of them where nothing is connected", (unsigned long long)run.opened);
    if (ref) printf(", %ld frames equal", same);
    printf("\n");
    return covered(cover) ? bad : 2;
}
