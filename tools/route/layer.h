/*
 * layer.h: one step of the search for one state, for the processor and for the graphics card.
 *
 * `expand` plays one state on with every input and judges what comes out. It keeps no machines: a judged
 * child is 16 bytes, or 20 with `share`, so millions of them fit anywhere. When the best are chosen, `follow` plays those
 * again to have their machines. goal.h (route.py) has what the user wants: seek_score, seek_goal, seek_dead,
 * seek_niche, seek_on, which counts the stages of the way in STAGE, SEEK_HOLD, the number of frames an input is held, and
 * SEEK_SHARE, the question's `share`, or 0.
 */
#ifndef ROUTE_LAYER_H
#define ROUTE_LAYER_H

enum { CHILD_DROP = 1 << 16, CHILD_GOAL = 1 << 17, CHILD_SAME = 1 << 18 /* no extra frame executed */,
       CHILD_WON = 1 << 19 /* it reached the goal and left the race */ };

#ifdef __OPENCL_VERSION__
#define FROM __global const
#define PADS __global const
#define INTO __global
#define COPY(d, s) do { *(d) = *(s); } while (0)
#else
#define FROM const
#define PADS const
#define INTO
#define COPY(d, s) memcpy(d, s, sizeof(RtState))
#endif

#define STAGE(s) (s)->pad_[0] /* how many of the question's stages are behind a state */
#define GONE 255u /* ... or this: the search doesn't go on from it */
#include "goal.h"

/* The niche of a state. For a processor other memory can be given at run time: bytes, each without its lowest bits. */
#ifdef __OPENCL_VERSION__
#define niche_of seek_niche
#else
enum { LENS_BYTES = 8 };
static struct { u32 n, at[LENS_BYTES], less[LENS_BYTES]; } lens;
FN u32 niche_of(const RtState *s, u32 pad) {
    if (!lens.n) return seek_niche(s, pad);
    u32 h = 1;
    for (u32 i = 0; i < lens.n; i++) h = seek_mix(h, (i32)((lens.at[i] < 0x800u ? RAM_AT(lens.at[i]) : WRAM_AT(lens.at[i])) >> lens.less[i]));
    return h;
}
#endif

typedef struct {
    u32 key[2]; /* equal for states that the search takes for the same */
    i32 score;
    u32 info;   /* bits 0-15 the niche, 16-19 above, 24-31 the machine's error */
#if SEEK_SHARE
    u32 niche;  /* all of it: 16 bits tell the niches of a layer apart, but not those of all layers */
#endif
} Child;

FN u32 mixed(u32 h) { h ^= h >> 16; h *= 0x85EBCA6Bu; h ^= h >> 13; h *= 0xC2B2AE35u; return h ^ h >> 16; }

#if SEEK_SHARE
/* `share`: which states go on when a niche counts over all layers. A niche that has given `had` states to earlier layers offers
 * its best ones in levels. Up to level k that are at most quota * 2^k in this layer, and share * 2^k in all layers together.
 * The levels go on one after another until the layer is full. So every niche gets as much as the others, a new one before one
 * that was full long ago, and nobody is shut out while there is room. beam.c and choose.cl have the same rule. */
enum { LEVELS = 32 };
FN u32 offered(u32 had, u32 quota, u32 level) {
    const u64 now = (u64)quota << level, ever = (u64)SEEK_SHARE << level, left = ever > had ? ever - had : 0u, n = now < left ? now : left;
    return n < 0xFFFFFFFFu ? (u32)n : 0xFFFFFFFFu;
}
/* What stands for a niche in the table over all layers: never 0. */
FN u32 niche_key(u32 niche) { return mixed(niche) | 1u; }
#endif

/* 64 bits of the memory that the search looks at, of the board and of the picture's settings. Each 8 bytes are
 * multiplied half by half and added up in one of eight sums, as XXH3 does it, so nothing has to wait for the step
 * before: https://github.com/Cyan4973/xxHash/blob/dev/doc/xxhash_spec.md . goal.h says which bytes count: for a card word by
 * word (SEEK_WORDS), for a processor in rows of 32 bytes. What doesn't count adds nothing, so both have the same sums. */
FN void key_of(const RtState *s, u32 key[2]) {
    u64 h = 0x9E3779B185EBCA87ul, sum[8];
    u32 i;
#ifdef __OPENCL_VERSION__
    u64 s0 = 0, s1 = 0, s2 = 0, s3 = 0, s4 = 0, s5 = 0, s6 = 0, s7 = 0;
#define WORD(area, lane, at, mask, salt) { const u64 w = ((const u64 *)(area))[at] & mask, v = w ^ salt; s##lane += (u64)(u32)v * (u32)(v >> 32) + (w << 32 | w >> 32); }
    SEEK_WORDS
    sum[0] = s0; sum[1] = s1; sum[2] = s2; sum[3] = s3; sum[4] = s4; sum[5] = s5; sum[6] = s6; sum[7] = s7;
#else
    typedef u64 Four __attribute__((vector_size(32)));
    Four two[2] = {{0}, {0}};
#define ROWS(area, name) \
    for (i = 0; i < name##_ROWS; i += 2u) for (u32 k = 0; k < 2u; k++) { \
        Four w, m, v; \
        memcpy(&w, (const u8 *)(area) + 32u * name##_AT[i + k], 32); memcpy(&m, &name##_MASK[4u * (i + k)], 32); memcpy(&v, &name##_SALT[4u * (i + k)], 32); \
        w &= m; v ^= w; \
        two[k] += (v & 0xFFFFFFFFul) * (v >> 32) + (w << 32 | w >> 32); \
    }
    ROWS(s->ram, SEEK_RAM)
#if RT_WRAM
    ROWS(s->wram, SEEK_WRAM)
#endif
#if SEEK_PICTURE && !RT_PLAIN
    ROWS(s->nt, SEEK_NT)
#endif
    memcpy(sum, two, 64);
#endif
    for (i = 0; i < 8u; i++) sum[i] += 0xBE4BA423396CFEB8ul * (2u * i + 1u);
    sum[0] ^= s->b[0] | (u32)s->b[1] << 8 | (u32)s->b[2] << 16 | (u32)s->b[3] << 24;
    sum[1] ^= s->b[4] | (u32)s->b[5] << 8 | (u32)s->ctrl << 16 | (u32)s->mask << 24;
#if RT_BOARD > 8
    for (u32 i = 8; i < RT_BOARD; i++) sum[i & 1u] = (sum[i & 1u] ^ s->b[i]) * 0x01000193u;
#endif
    sum[2] ^= s->pc | (u32)s->s << 16 | (u32)s->nmi << 24;
    sum[3] ^= STAGE(s);
    for (i = 0; i < 8u; i++) { h ^= sum[i]; h ^= h >> 33; h *= 0xC2B2AE3D27D4EB4Ful; h ^= h >> 29; }
    h *= 0x165667B19E3779F9ul;
    h ^= h >> 32;
    key[0] = (u32)h;
    key[1] = (u32)(h >> 32);
}

#if RT_CARD
#ifndef __OPENCL_VERSION__
#define clz(v) (u32)__builtin_clz(v)
#endif
/* The 32nds of a part that `which` names, each of `size` words. */
FN void put_part(RtState *s, const RtState *mid, u32 from, u32 which, u32 size) {
    u32 *to = (u32 *)s + from;
    const u32 *was = (const u32 *)mid + from;
    for (u32 left = which; left; left &= left - 1u) {
        const u32 at = (31u - clz(left & (0u - left))) * size;
        for (u32 i = 0; i < size; i++) to[at + i] = was[at + i];
    }
}
/* What a child wrote: MARK and WIDE. */
typedef struct { u32 ram[2], wide[3]; } Dirt;
/* Makes s what mid is, where only what `d` says differs, the stack, and all that isn't memory of the program or for pictures. */
FN void put_back(RtState *s, const RtState *mid, const Dirt *d) {
    u32 from = 512;
    put_part(s, mid, 0, d->ram[0] | 0xFF00u, 8);
    put_part(s, mid, 256, d->ram[1], 8);
#if RT_WRAM
    put_part(s, mid, from, d->wide[0], RT_WRAM / 128u);
    from += RT_WRAM / 4u;
#endif
#if !RT_PLAIN
#if RT_CHR_RAM
    put_part(s, mid, from, d->wide[1], 64);
    from += 2048;
#endif
    put_part(s, mid, from, d->wide[2], 64);
    from += 512;
#endif
    u32 *to = (u32 *)s;
    const u32 *was = (const u32 *)mid;
    for (u32 i = from; i < sizeof(RtState) / 4u; i++) to[i] = was[i];
}
FN void wrote(Dirt *d, Ctx *c, u32 keep) {
    for (u32 i = 0; i < 2u; i++) d->ram[i] = keep ? d->ram[i] | c->dirty[i] : 0u;
    for (u32 i = 0; i < 3u; i++) d->wide[i] = keep ? d->wide[i] | c->wide[i] : 0u;
}
#endif

/* What became of a winner when the whole program played it. */
enum { CAME_STOPPED = 1 /* an error, or work that doesn't fit into a frame */, CAME_GOAL = 2, CAME_OTHER = 4 /* not as `said` */, CAME_DEAD = 8 };
FN u32 came_out(RtState *s, u32 pad, FROM Child *said) {
    if (STAGE(s) == GONE) return CAME_STOPPED;
    if (seek_dead(s, pad)) { STAGE(s) = GONE; return CAME_OTHER | CAME_DEAD; }
    const u32 goal = seek_goal(s, pad) ? CHILD_GOAL : 0u;
    return (goal ? CAME_GOAL : 0u) | (seek_score(s, pad) != said->score || ((niche_of(s, pad) & 0xFFFFu) | goal) != (said->info & (0xFFFFu | CHILD_GOAL)) ? CAME_OTHER : 0u);
}

/* The children of a state that is gone. */
FN void no_children(u32 n, INTO Child *out) {
    Child v;
    v.key[0] = v.key[1] = 0; v.score = 0; v.info = CHILD_DROP | CHILD_SAME;
#if SEEK_SHARE
    v.niche = 0;
#endif
    for (u32 i = 0; i < n; i++) out[i] = v;
}

FN void judge(const RtState *s, u32 pad, u32 e, INTO Child *out) {
    Child v;
    v.key[0] = v.key[1] = 0; v.score = 0; v.info = CHILD_DROP | e << 24;
#if SEEK_SHARE
    v.niche = 0;
#endif
    if (!e && !seek_dead(s, pad)) {
        key_of(s, v.key);
        v.score = seek_score(s, pad);
        const u32 niche = niche_of(s, pad);
        v.info = (niche & 0xFFFFu) | (seek_goal(s, pad) ? CHILD_GOAL : 0u);
#if SEEK_SHARE
        v.niche = niche;
#endif
    }
    *out = v;
}

#if RT_PLAIN && RT_OWN
/* A lift of one's own knows nothing of forks. */
FN void expand(ROMQ RtRom *rom, FROM RtState *from, RtState *mid, RtState *s, PADS u16 *pads, u32 n, INTO Child *out, INTO RtState *keep) {
    (void)mid;
    if (STAGE(from) == GONE) { if (keep) *keep = *from; else no_children(n, out); return; }
    for (u32 i = 0; i < n; i++) {
        const u32 pad = pads[i];
        u32 e = 0;
        COPY(s, from);
        for (u32 k = 0; k < SEEK_HOLD && !e && (!k || !(seek_goal(s, pad) || seek_dead(s, pad))); k++) {
            Ctx c;
            rt_context(&c, rom, s, pad & 255u, pad >> 8);
            e = rt_frame(&c);
            seek_on(s, pad);
        }
        if (keep) { *keep = *s; if (e) STAGE(keep) = GONE; return; }
        judge(s, pad, e, &out[i]);
    }
}
#else
/* One frame after another from a single place in the code: a graphics card then has one copy of the machine
 * to compile, and its lanes stay together. `mid` and `s` are room for two machines. With `keep`, n is 1 and the
 * child itself goes there, and nothing to `out`. */
FN void expand(ROMQ RtRom *rom, FROM RtState *from, RtState *mid, RtState *s, PADS u16 *pads, u32 n, INTO Child *out, INTO RtState *keep) {
    Ctx c, fork;
    u32 how = RT_FORKED, i = 0, frames = 0, pad = 0, go = 0; /* go: 0 up to the pads, 1 an input's first frame, 2 a later one */
#if RT_CARD
    Dirt dirt; /* what the last child wrote */
    wrote(&dirt, &c, 0);
#endif
    if (STAGE(from) == GONE) { STAGE(s) = GONE; if (keep) *keep = *from; else no_children(n, out); return; }
    /* One child has nothing to share, but it stops there too: a card's lanes meet again where the pads are latched. */
    RtState *first = keep ? s : mid;
    COPY(first, from);
    rt_context(&c, rom, first, 0, 0);
    c.fork = 1;
    rt_begin(&c);
    for (;;) {
#ifdef __OPENCL_VERSION__
        u32 e = rt_go_on(&c, go ? s : first);
#else
        u32 e = rt_go(&c);
#endif
        if (go == 0u) {
            how = e;
#if RT_CARD
            c.dirty[0] = c.dirty[1] = c.wide[0] = c.wide[1] = c.wide[2] = 0;
#endif
            if (!keep) fork = c;
        } else {
#if RT_CARD
            wrote(&dirt, &c, 1);
#endif
            frames++;
            seek_on(s, pad);
            if (!e && frames < SEEK_HOLD && !seek_goal(s, pad) && !seek_dead(s, pad)) go = 2;
            else {
                if (keep) { if (e) STAGE(s) = GONE; *keep = *s; return; }
                judge(s, pad, e, &out[i]); i++; go = 0;
            }
        }
        if (go == 0u) { /* the next input */
            if (i == n) return;
            pad = pads[i];
            frames = 0;
            go = 1;
            if (how == RT_FORKED) {
                if (!keep) {
#if RT_CARD
                    if (i) { put_back(s, mid, &dirt); wrote(&dirt, &c, 0); } else
#endif
                    COPY(s, mid);
                    c = fork;
                    c.s = s;
                }
                rt_choose(&c, pad & 255u, pad >> 8);
                continue;
            }
            if (how == RT_OK && SEEK_HOLD == 1) { /* the machine did not sample any pad */
#if SEEK_PAD
                /* All inputs share the frame, but the question sees each
                 * input. Only seek_on changes state, in the stage byte. */
                if (!keep) {
                    const u32 before = STAGE(first);
                    for (u32 j = 0; j < n; j++) {
                        STAGE(first) = (u8)before;
                        seek_on(first, pads[j]);
                        judge(first, pads[j], 0, &out[j]);
                        if (j) out[j].info |= CHILD_SAME;
                    }
                    return;
                }
#endif
                seek_on(first, pad);
                if (keep) { *keep = *first; return; }
                judge(first, pad, 0, &out[0]);
                no_children(n - 1u, &out[1]);
                return;
            }
            COPY(s, from);
            if (how != RT_OK && how != RT_NO_FORK) {
                if (keep) { STAGE(s) = GONE; *keep = *s; return; }
                for (; i < n; i++) judge(s, pad, how, &out[i]);
                return;
            }
        }
        rt_context(&c, rom, s, pad & 255u, pad >> 8);
        rt_begin(&c);
    }
}

#endif

FN u32 follow(ROMQ RtRom *rom, RtState *s, u32 pad) {
    for (u32 n = 0;;) {
        Ctx c;
        rt_context(&c, rom, s, pad & 255u, pad >> 8);
        const u32 e = rt_frame(&c);
        seek_on(s, pad);
        if (e) STAGE(s) = GONE;
        if (e || ++n >= SEEK_HOLD || seek_goal(s, pad)) return e;
    }
}
#endif
