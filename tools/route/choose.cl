/*
 * choose.cl: the choice between two layers, on the graphics card. The same rule as choose() in beam.c, and
 * the same winners: no step depends on the order in which the card gets to its work.
 *
 *   look    counts what the host wants to know, and takes goals out of the race
 *   claim   gives each key a slot of a hash table and notes its best score
 *   first   ... and the first child that has that score
 *   unique  who stays: that child, if its key is not in the table of earlier layers
 *   tally, narrow   find the rank that `need` children of a group are above, some bits of it at a time
 *   used    takes winners out of the race, when others have to be found for some of them
 *   above   puts those that are not among the best of their niche behind the others
 *   count, gather   the winners in their order, and their keys into the table of earlier layers
 *   crowd, offer, levels   with `share` (layer.h): how many each niche has, now and in earlier layers; how many all offer up to each
 *           level; how many of each may have that level
 *   note    counts the winners in their niches
 */
typedef __global volatile u32 *Table;
enum { S_NO = 0, S_YES = 1, S_WAITS = 2, S_TWIN = 3, S_OLD = 4, S_WON = 5, S_LOST = 6, S_LAST = 7 /* in the last level that fits */ };
enum { F_FRAMES, F_ERRORS, F_GOALS, F_GOAL_SCORE, F_GOAL_AT, F_TWINS, F_OLD, F_TOP, F_LEFT, F_WON, F_LOST, F_COUNT };
#define BLOCK_SIZE 256u

/* The place in the order: the score, then the upper half of the key. Equal ranks win or lose together. */
static inline u64 rank_at(__global const Child *c) { return (u64)((u32)c->score ^ 0x80000000u) << 32 | c->key[1]; }
static inline u32 spread(__global const Child *c) { return c->key[0] ^ c->key[1] * 0x9E3779B1u; }

__kernel void clear(__global u32 *to, u32 value) { to[get_global_id(0)] = value; }

/* Takes the picks out of the race. */
__kernel void used(__global Child *child, u32 inputs, __global const uint2 *pick) {
    const uint2 p = pick[get_global_id(0)];
    child[(size_t)p.x * inputs + p.y].info |= CHILD_DROP;
}

__kernel void look(__global Child *child, u32 n, Table facts) {
    u32 frames = 0, errors = 0, goals = 0, best = 0;
    for (u32 i = get_global_id(0) * BLOCK_SIZE, k = 0; k < BLOCK_SIZE && i < n; i++, k++) {
        const u32 info = child[i].info;
        frames += !(info & CHILD_SAME);
        errors += (info >> 24) != 0u;
        if ((info & (CHILD_DROP | CHILD_GOAL)) != CHILD_GOAL) continue;
        goals++;
        best = max(best, (u32)child[i].score ^ 0x80000000u);
        child[i].info = info | CHILD_DROP | CHILD_WON;
    }
    atomic_add(facts + F_FRAMES, frames);
    if (errors) atomic_add(facts + F_ERRORS, errors);
    if (goals) { atomic_add(facts + F_GOALS, goals); atomic_max(facts + F_GOAL_SCORE, best); }
}
/* After look: which goal is the first of the best. */
__kernel void goal_at(__global const Child *child, Table facts) {
    const u32 i = get_global_id(0);
    if ((child[i].info & CHILD_GOAL) && !(child[i].info >> 24) && ((u32)child[i].score ^ 0x80000000u) == facts[F_GOAL_SCORE]) atomic_min(facts + F_GOAL_AT, i);
}

/* A slot is 4 words: its child + 1, the best score, the first child that has it. */
__kernel void claim(__global const Child *child, Table table, u32 mask, __global u32 *slot) {
    const u32 i = get_global_id(0);
    if (child[i].info & CHILD_DROP) return;
    const u32 k0 = child[i].key[0], k1 = child[i].key[1];
    u32 p = spread(child + i) & mask;
    for (;;) {
        const u32 old = atomic_cmpxchg(table + 4u * p, 0u, i + 1u);
        if (!old || (child[old - 1u].key[0] == k0 && child[old - 1u].key[1] == k1)) break;
        p = (p + 1u) & mask;
    }
    slot[i] = p;
    atomic_max(table + 4u * p + 1u, (u32)child[i].score ^ 0x80000000u);
}
__kernel void first(__global const Child *child, Table table, __global const u32 *slot) {
    const u32 i = get_global_id(0);
    if (child[i].info & CHILD_DROP) return;
    if (table[4u * slot[i] + 1u] == ((u32)child[i].score ^ 0x80000000u)) atomic_max(table + 4u * slot[i] + 2u, 0xFFFFFFFFu - i);
}
__kernel void unique(__global const Child *child, __global const u32 *table, __global const u32 *slot,
                     __global const u32 *seen, u32 mask, __global uchar *state) {
    const u32 i = get_global_id(0);
    if (child[i].info & CHILD_DROP) { state[i] = S_NO; return; }
    if (mask) {
        const u32 lo = child[i].key[0] | 1u, hi = child[i].key[1];
        for (u32 p = spread(child + i) & mask; seen[2u * p]; p = (p + 1u) & mask)
            if (seen[2u * p] == lo && seen[2u * p + 1u] == hi) { state[i] = S_OLD; return; }
    }
    state[i] = table[4u * slot[i] + 2u] == 0xFFFFFFFFu - i ? S_YES : S_TWIN;
}

/* A group is 4 words: the rank it is cut at, how many are still wanted, and 1 if all of it wins. */
__kernel void tally(__global const Child *child, __global const uchar *state, u32 which, u32 niches, u32 shift, u32 bits,
                    __global const u32 *group, Table bins) {
    const u32 i = get_global_id(0);
    if (state[i] != which) return;
    const u32 g = niches ? child[i].info & 0xFFFFu : 0u;
    if (group[4u * g + 3u]) return;
    const u64 r = rank_at(child + i), cut = (u64)group[4u * g] << 32 | group[4u * g + 1u];
    if (shift + bits < 64u && (r ^ cut) >> (shift + bits)) return;
    atomic_inc(bins + ((g << bits) | ((u32)(r >> shift) & ((1u << bits) - 1u))));
}
__kernel void narrow(u32 shift, u32 bits, __global u32 *group, __global u32 *bins) {
    const u32 g = get_global_id(0);
    __global u32 *mine = bins + (g << bits);
    u32 above = 0, d = 1u << bits;
    if (group[4u * g + 3u]) return;
    while (d && above + mine[d - 1u] <= group[4u * g + 2u]) above += mine[--d];
    group[4u * g + 2u] -= above;
    if (!d) group[4u * g + 3u] = 1;
    else {
        const u64 at = (u64)(d - 1u) << shift;
        group[4u * g] |= (u32)(at >> 32);
        group[4u * g + 1u] |= (u32)at;
    }
    for (u32 i = 0; i < 1u << bits; i++) mine[i] = 0;
}
__kernel void set_groups(__global u32 *group, u32 need) {
    const u32 g = get_global_id(0);
    group[4u * g] = group[4u * g + 1u] = group[4u * g + 3u] = 0;
    group[4u * g + 2u] = need;
}
/* The second choice wants what the first has left. */
__kernel void next_group(__global u32 *group, Table facts, u32 last) {
    if (last) { facts[F_LEFT] = group[2]; return; }
    group[0] = group[1] = group[3] = 0;
}
/* Those at or below their group's cut go from `which` to `below`, the others to `over`. */
__kernel void above(__global const Child *child, __global uchar *state, u32 which, u32 niches, u32 over, u32 below, __global const u32 *group) {
    const u32 i = get_global_id(0);
    if (state[i] != which) return;
    const u32 g = niches ? child[i].info & 0xFFFFu : 0u;
    const u64 cut = (u64)group[4u * g] << 32 | group[4u * g + 1u];
    state[i] = (uchar)(group[4u * g + 3u] || rank_at(child + i) > cut ? over : below);
}

__kernel void count(__global const Child *child, __global const uchar *state, u32 n, __global u32 *won, Table facts) {
    u32 w = 0, lost = 0, twins = 0, old = 0, top = 0;
    for (u32 i = get_global_id(0) * BLOCK_SIZE, k = 0; k < BLOCK_SIZE && i < n; i++, k++) {
        twins += state[i] == S_TWIN;
        old += state[i] == S_OLD;
        lost += state[i] == S_LOST;
        if (state[i] == S_WON) { w++; top = max(top, (u32)child[i].score ^ 0x80000000u); }
    }
    won[get_global_id(0)] = w;
    if (twins) atomic_add(facts + F_TWINS, twins);
    if (old) atomic_add(facts + F_OLD, old);
    if (lost) atomic_add(facts + F_LOST, lost);
    if (w) { atomic_add(facts + F_WON, w); atomic_max(facts + F_TOP, top); }
}
/* won: now where each block's winners begin */
__kernel void gather(__global const Child *child, __global const uchar *state, u32 n, __global const u32 *won, u32 inputs,
                     __global uint2 *picks, Table seen, u32 mask) {
    u32 to = won[get_global_id(0)];
    for (u32 i = get_global_id(0) * BLOCK_SIZE, k = 0; k < BLOCK_SIZE && i < n; i++, k++) {
        if (state[i] != S_WON) continue;
        picks[to++] = (uint2)(i / inputs, i % inputs);
        if (!mask) continue;
        const u32 lo = child[i].key[0] | 1u;
        u32 p = spread(child + i) & mask;
        while (atomic_cmpxchg(seen + 2u * p, 0u, lo)) p = (p + 1u) & mask;
        seen[2u * p + 1u] = child[i].key[1];
    }
}

#if SEEK_SHARE
/* A niche is two words here, by its lower 16 bits: its states in this layer, and those that earlier ones had. */
__kernel void crowd(__global const Child *child, __global const uchar *state, __global const u32 *had, u32 mask, Table niche) {
    const u32 i = get_global_id(0);
    if (state[i] != S_YES) return;
    const u32 key = niche_key(child[i].niche), g = child[i].info & 0xFFFFu;
    u32 p = key >> 4 & mask;
    while (had[2u * p] && had[2u * p] != key) p = (p + 1u) & mask;
    atomic_inc(niche + 2u * g);
    if (had[2u * p]) atomic_max(niche + 2u * g + 1u, had[2u * p + 1u]);
}
__kernel void offer(__global const u32 *niche, u32 quota, Table offers) {
    const u32 g = get_global_id(0), n = niche[2u * g];
    if (n) for (u32 l = 0; l < LEVELS; l++) atomic_add(offers + l, min(n, offered(niche[2u * g + 1u], quota, l)));
}
/* What tally and narrow then look for. A niche whose equal ranks didn't fit below the last level has their places left in it. */
__kernel void levels(__global const u32 *niche, u32 quota, u32 level, u32 again, __global u32 *group) {
    const u32 g = get_global_id(0), had = niche[2u * g + 1u];
    const u32 all = offered(had, quota, level), before = again && level ? offered(had, quota, level - 1u) : 0u, left = again && level ? group[4u * g + 2u] : 0u;
    group[4u * g] = group[4u * g + 1u] = group[4u * g + 3u] = 0;
    group[4u * g + 2u] = all - before + left;
}
/* offers[LEVELS] counts the niches in the table. new_ones: is there room for more? */
__kernel void note(__global const Child *child, __global const uchar *state, Table had, u32 mask, u32 new_ones, Table offers) {
    const u32 i = get_global_id(0);
    if (state[i] != S_WON) return;
    const u32 key = niche_key(child[i].niche);
    for (u32 p = key >> 4 & mask;; p = (p + 1u) & mask) {
        const u32 old = new_ones ? atomic_cmpxchg(had + 2u * p, 0u, key) : had[2u * p];
        if (!old && !new_ones) return;
        if (!old) atomic_inc(offers + LEVELS);
        if (old && old != key) continue;
        atomic_inc(had + 2u * p + 1u);
        return;
    }
}
#endif
