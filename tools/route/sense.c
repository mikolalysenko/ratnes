/*
 * sense: which bytes of memory decide how the score comes out? For `niche = auto` in route.py.
 *
 *   sense ROM.bin START WAYS PADS THREADS [--place] < ADDRESSES
 *
 * It stops every few frames on the ways in the file WAYS and plays some random inputs from there. Then it does the same
 * with one byte of memory 1 larger, and 1 smaller, for each address (hexadecimal, on stdin), and looks whether the score at
 * the end is another, or whether only one of the two gets that far. For each address it prints in how many of a thousand such
 * pairs it was, and whether the byte was the same at all stops: then it can't tell two states apart, and isn't tried. The number
 * of frames goes to stderr.
 *
 * --place asks something else, for `share`: which byte tells states apart that have come equally far? Eight random runs go on from each
 * stop. The first line printed is a step of the score: a third of what the best tenth of them gain, so what a good run gains in 8
 * frames. Then for each address: in how many of a thousand pairs of runs, at the same time and in the same step of the score, it differs
 * by an eighth of its range or more; how many of a thousand of its changes are by 16 or less; how many different values it had.
 *
 * START is the --hand file of beam.c with RT_PLAIN, else the inputs from power-on.
 */
#include "machine.h"
#include "layer.h"
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { AHEAD = 24, TRIES = 4, STOPS = 128, MOST_ = 1 << 20, BYTES_ = 1 << 14 };

static RtRom rom;
static u16 pads[256];
static u32 inputs, bytes, next_job;
static u32 at[BYTES_], changed[BYTES_], varies[BYTES_], pairs;
static RtState *stop;
static u32 stops;
static pthread_mutex_t one = PTHREAD_MUTEX_INITIALIZER;

static u8 *byte_at(RtState *s, u32 a) {
#if RT_WRAM
    if (a >= 0x6000u) return &RT_WRAM_AT(s, a);
#endif
    return &s->ram[a & 0x7FFu];
}
static u32 play(RtState *s, u32 pad) {
    Ctx c;
    rt_context(&c, &rom, s, pad & 255u, pad >> 8);
    const u32 e = rt_frame(&c);
    seek_on(s, pad);
    return e;
}
/* The score after the inputs. 0 if the run ends before. */
static int comes_to(RtState s, const u16 *way, i32 *score) {
    for (u32 i = 0; i < AHEAD; i++) if (play(&s, way[i]) || seek_dead(&s, way[i])) return 0;
    *score = seek_score(&s, way[AHEAD - 1]);
    return 1;
}
/* ---- --place */
enum { WALKS = 8 };
static i32 gain[(STOPS + 1) * WALKS];
static u32 values[BYTES_], steps[BYTES_], small[BYTES_], apart[BYTES_];
static int by_size(const void *a, const void *b) { const i32 x = *(const i32 *)a, y = *(const i32 *)b; return x < y ? -1 : x > y; }
static i32 step_of(i32 score, i32 step) { return score / step - (score % step < 0); } /* down, as goal.h divides */
static void places(void) {
    static u8 v[WALKS][AHEAD][BYTES_], had[BYTES_][256], old[BYTES_];
    static i32 score[WALKS][AHEAD];
    u32 far[WALKS], gains = 0, equal = 0;
    i32 step = 1;
    for (u32 round = 0; round < 2u; round++) { /* the same runs twice: first for the step and the ranges, then for the pairs */
        for (u32 k = 0; k < stops; k++) {
            for (u32 t = 0; t < WALKS; t++) {
                RtState s = stop[k];
                const i32 from = seek_score(&s, 0);
                u32 h = mixed(k * WALKS + t + 1u), left = 0, pad = 0, *i = &far[t];
                for (u32 b = 0; b < bytes; b++) old[b] = *byte_at(&s, at[b]);
                for (*i = 0; *i < AHEAD; ++*i, left--) {
                    if (!left) { h = mixed(h + 0x9E3779B9u); pad = pads[(h >> 8) % inputs]; left = 1u + (h >> 20) % 12u; }
                    if (play(&s, pad) || seek_dead(&s, pad)) break;
                    score[t][*i] = seek_score(&s, pad);
                    for (u32 b = 0; b < bytes; b++) {
                        const u8 x = v[t][*i][b] = *byte_at(&s, at[b]);
                        if (round || x == old[b]) continue;
                        const u8 up = (u8)(x - old[b]);
                        steps[b]++; small[b] += up <= 16u || up >= 240u;
                        had[b][x] = 1; old[b] = x;
                    }
                }
                if (!round && *i == AHEAD) gain[gains++] = score[t][AHEAD - 1] > from ? score[t][AHEAD - 1] - from : 0;
            }
            if (round) for (u32 x = 0; x < WALKS; x++) for (u32 y = 0; y < x; y++) for (u32 i = 0; i < far[x] && i < far[y]; i++) {
                if (step_of(score[x][i], step) != step_of(score[y][i], step)) continue;
                equal++;
                for (u32 b = 0; b < bytes; b++) { const u8 up = (u8)(v[x][i][b] - v[y][i][b]); apart[b] += values[b] && 8u * (up < 128u ? up : 256u - up) >= values[b]; }
            }
        }
        if (round) break;
        qsort(gain, gains, sizeof *gain, by_size);
        if (gains && gain[gains * 9u / 10u] > 3) step = gain[gains * 9u / 10u] / 3;
        for (u32 b = 0; b < bytes; b++) for (u32 x = 0; x < 256u; x++) values[b] += had[b][x];
    }
    printf("%d\n", step);
    for (u32 b = 0; b < bytes; b++) printf("%X %u %u %u\n", at[b], equal ? (u32)(1000ull * apart[b] / equal) : 0u, steps[b] ? (u32)(1000ull * small[b] / steps[b]) : 0u, values[b]);
}
static void *work(void *arg) {
    u32 *mine = calloc(bytes + 1, 4), n = 0;
    (void)arg;
    if (!mine) exit(2);
    for (;;) {
        const u32 job = __atomic_fetch_add(&next_job, 1, __ATOMIC_RELAXED);
        if (job >= stops * TRIES) break;
        u32 seed = job * 2654435761u + 12345u, left = 0, pad = 0;
        u16 way[AHEAD];
        for (u32 i = 0; i < AHEAD; i++, left--) {
            if (!left) { seed = seed * 1664525u + 1013904223u; pad = pads[(seed >> 8) % inputs]; left = 1u + (seed >> 20) % 12u; }
            way[i] = (u16)pad;
        }
        i32 with, without;
        if (!comes_to(stop[job / TRIES], way, &without)) continue; /* it says nothing */
        n++;
        for (u32 k = 0; k < bytes; k++) for (u32 less = 0; varies[k] && less < 2u; less++) {
            RtState s = stop[job / TRIES];
            *byte_at(&s, at[k]) += less ? 255u : 1u;
            mine[k] += !comes_to(s, way, &with) || with != without;
        }
    }
    pthread_mutex_lock(&one);
    for (u32 k = 0; k < bytes; k++) changed[k] += mine[k];
    pairs += 2u * n;
    pthread_mutex_unlock(&one);
    free(mine);
    return 0;
}

int main(int argc, char **argv) {
    static RtState begin, s;
    static u16 way[MOST_];
    static u32 first[4096 + 1];
    const int place = argc == 7 && !strcmp(argv[6], "--place");
    if (argc != 6 && !place) { fprintf(stderr, "usage: see sense.c\n"); return 2; }
    FILE *f = fopen(argv[1], "rb");
    if (!f || fread(&rom, sizeof rom, 1, f) != 1 || !(f = fopen(argv[2], "r"))) { fprintf(stderr, "sense: cannot read a file\n"); return 2; }
#if RT_PLAIN
    static u8 given[RT_HAND + 1];
    if (!rt_hand_in(&begin, given, fread(given, 1, sizeof given, f))) { fprintf(stderr, "sense: the start is not for this game\n"); return 2; }
#else
    static Ctx c;
    unsigned a, b;
    if (rt_init(&c, &rom, &begin, 0, RT_DOT_OFFSET, RT_GET_FIRST)) return 2;
    for (int skip = 1; fscanf(f, "%x %x", &a, &b) == 2; skip = 0) if (!skip && play(&begin, a | b << 8)) { fprintf(stderr, "sense: the start stops\n"); return 2; }
#endif
    fclose(f);
    if (!(f = fopen(argv[3], "r"))) { fprintf(stderr, "sense: cannot read the ways\n"); return 2; }
    char line[64];
    u32 ways = 0, n = 0;
    while (fgets(line, sizeof line, f)) {
        unsigned x, y;
        if (!strncmp(line, "way", 3)) { if (ways == 4096u) break; first[ways++] = n; }
        else if (ways && n < MOST_ && sscanf(line, "%x %x", &x, &y) == 2) way[n++] = (u16)(x | y << 8);
    }
    fclose(f);
    first[ways] = n;
    for (char *t = strtok(argv[4], ","); t && inputs < 256; t = strtok(0, ",")) pads[inputs++] = (u16)strtoul(t, 0, 16);
    const u32 threads = (u32)atoi(argv[5]);
    while (bytes < BYTES_ && scanf("%x", &at[bytes]) == 1) bytes++;
    if (!inputs || !threads || threads > 256 || !n) return 2;
    /* the stops, evenly over all ways */
    const u32 step = n / STOPS + 1u;
    stop = malloc((STOPS + 1u) * sizeof *stop);
    if (!stop) return 2;
    for (u32 w = 0; w < ways; w++) {
        s = begin;
        for (u32 i = first[w]; i < first[w + 1u]; i++) {
            if (i % step == step / 2u && stops < STOPS) stop[stops++] = s;
            if (play(&s, way[i])) break;
        }
    }
    if (place) { places(); return 0; }
    for (u32 k = 0; k < bytes; k++) for (u32 i = 1; i < stops; i++) varies[k] |= *byte_at(&stop[i], at[k]) != *byte_at(&stop[0], at[k]);
    pthread_t t[256];
    for (u32 i = 0; i < threads; i++) if (pthread_create(&t[i], 0, work, 0)) return 2;
    for (u32 i = 0; i < threads; i++) pthread_join(t[i], 0);
    u64 tried = 0;
    for (u32 k = 0; k < bytes; k++) tried += varies[k];
    fprintf(stderr, "%llu\n", (unsigned long long)(tried * pairs * AHEAD)); /* the frames, or a few less if some runs ended before */
    for (u32 k = 0; k < bytes; k++) printf("%X %u %u\n", at[k], pairs ? (u32)(1000ull * changed[k] / pairs) : 0u, varies[k]);
    return 0;
}
