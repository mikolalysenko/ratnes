/*
 * padload.c — the .pad / .step.pad reader of ../exact/pad.c without its zlib trace reader, so
 * that sym2 builds where zlib headers are absent (the builder sandbox).
 * Format: docs/compare.md; bit order RLDUTSBA = 0x80 .. 0x01.
 */
#include "pad.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int parse_byte(const char *s, uint8_t *out) {
    static const char c[8] = {'R', 'L', 'D', 'U', 'T', 'S', 'B', 'A'};
    uint8_t v = 0;
    for (int i = 0; i < 8; i++) {
        if (s[i] == c[i]) v |= (uint8_t)(0x80u >> i);
        else if (s[i] != '.') return -1;
    }
    *out = v;
    return 0;
}

int pad_load(const char *path, PadMovie *out, char *errbuf, size_t errlen) {
    memset(out, 0, sizeof(*out));
    FILE *f = fopen(path, "r");
    if (!f) {
        if (errbuf) snprintf(errbuf, errlen, "cannot open pad file '%s'", path);
        return -1;
    }
    size_t cap = 4096, n = 0;
    PadFrame *arr = (PadFrame *)malloc(cap * sizeof(PadFrame));
    char line[256];
    size_t lineno = 0;
    while (arr && fgets(line, sizeof line, f)) {
        lineno++;
        size_t len = strlen(line);
        while (len > 0 && (line[len - 1] == '\n' || line[len - 1] == '\r')) line[--len] = 0;
        if (len == 0 || line[0] == '#') continue;
        uint8_t p1 = 0, p2 = 0;
        /* The lifted step has no reset input. Refuse the suffix instead of losing it. */
        int bad = 0;
        if (len == 8) bad = parse_byte(line, &p1);
        else if (len == 17 && line[8] == '|') bad = parse_byte(line, &p1) | parse_byte(line + 9, &p2);
        else bad = 1;
        if (bad) {
            if (errbuf) snprintf(errbuf, errlen, "%s:%zu: bad line '%s'", path, lineno, line);
            free(arr);
            fclose(f);
            return -1;
        }
        if (n == cap) {
            cap *= 2;
            arr = (PadFrame *)realloc(arr, cap * sizeof(PadFrame));
            if (!arr) break;
        }
        arr[n].pad1 = p1;
        arr[n].pad2 = p2;
        arr[n].reset = 0;
        n++;
    }
    fclose(f);
    if (!arr) {
        if (errbuf) snprintf(errbuf, errlen, "out of memory");
        return -1;
    }
    out->frames = arr;
    out->count = n;
    return 0;
}

void pad_free(PadMovie *m) {
    free(m->frames);
    m->frames = NULL;
    m->count = 0;
}
