/* keys.h: lists of RAM bytes and conditions on them, as walk.c and layers.c read them from the command line. */
#ifndef KEYS_H
#define KEYS_H

#include "banked.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define KEYS_MAX 64
typedef struct { uint16_t a[KEYS_MAX]; uint8_t v[KEYS_MAX]; int n; } Keys;

static inline int keys_list(char *t, Keys *k) { /* HEX[:MASK],.. ; v holds the masks */
    for (char *p = strtok(t, ","); p; p = strtok(0, ",")) {
        char *end;
        unsigned long a = strtoul(p, &end, 16), m = *end == ':' ? strtoul(end + 1, &end, 16) : 0xFFu;
        if (k->n == KEYS_MAX || *end || end == p || a >= BK_RAM || m > 0xFFu) return 0;
        k->a[k->n] = (uint16_t)a;
        k->v[k->n++] = (uint8_t)m;
    }
    return k->n > 0;
}
static inline void keys_take(const Keys *k, const uint8_t *m, uint8_t *b) { for (int i = 0; i < k->n; i++) b[i] = m[k->a[i]] & k->v[i]; }
static inline int keys_conditions(char *t, Keys *k) { /* ADDR=VAL,.. */
    for (char *p = strtok(t, ","); p; p = strtok(0, ",")) {
        unsigned a, v;
        if (k->n == KEYS_MAX || sscanf(p, "%x=%x", &a, &v) != 2 || a >= BK_RAM) return 0;
        k->a[k->n] = (uint16_t)a;
        k->v[k->n++] = (uint8_t)v;
    }
    return k->n > 0;
}
static inline int keys_hold(const Keys *k, const uint8_t *m) {
    for (int i = 0; i < k->n; i++) if (m[k->a[i]] != k->v[i]) return 0;
    return 1;
}
static inline int keys_any(const Keys *k, const uint8_t *m) {
    for (int i = 0; i < k->n; i++) if (m[k->a[i]] == k->v[i]) return 1;
    return 0;
}
static inline uint64_t keys_hash_bytes(const uint8_t *b, int n) {
    uint64_t h = 1469598103934665603ull;
    for (int i = 0; i < n; i++) { h ^= b[i]; h *= 1099511628211ull; h ^= h >> 29; }
    return h ? h : 1;
}
static inline int keys_load_state(const char *path, BkState *s) {
    FILE *f = fopen(path, "rb");
    if (!f) return 0;
    int ok = fread(s, 1, sizeof *s, f) == sizeof *s && fgetc(f) == EOF;
    fclose(f);
    return ok;
}
#endif
