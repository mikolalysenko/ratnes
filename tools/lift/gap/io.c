/*
 * io.c — Pad file (.pad / .step.pad) and ramtrace-1 (.ramtrace.gz) loader.
 *
 * Pad bit order: RLDUTSBA -> 0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01.
 */

#include "io.h"
#include "lifted.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>

static int parse_pad_token(const char *s, size_t len, uint8_t *out) {
    if (len < 8) return -1;
    uint8_t v = 0;
    static const char chars[8] = {'R', 'L', 'D', 'U', 'T', 'S', 'B', 'A'};
    static const uint8_t bits[8] = {0x80u, 0x40u, 0x20u, 0x10u, 0x08u, 0x04u, 0x02u, 0x01u};
    for (int i = 0; i < 8; i++) {
        char c = s[i];
        if (c == '.' || c == ' ') continue;
        if (c == chars[i] || c == (char)tolower((unsigned char)chars[i])) {
            v |= bits[i];
        } else {
            return -1;
        }
    }
    *out = v;
    return 0;
}

void gap_pad_format(uint8_t v, char out[9]) {
    static const char chars[8] = {'R', 'L', 'D', 'U', 'T', 'S', 'B', 'A'};
    static const uint8_t bits[8] = {0x80u, 0x40u, 0x20u, 0x10u, 0x08u, 0x04u, 0x02u, 0x01u};
    for (int i = 0; i < 8; i++) out[i] = (v & bits[i]) ? chars[i] : '.';
    out[8] = '\0';
}

int gap_pad_load(const char *path, GapPadMovie *out, char *err, size_t errlen) {
    FILE *f = fopen(path, "r");
    if (!f) {
        if (err) snprintf(err, errlen, "cannot open pad '%s'", path);
        return -1;
    }
    size_t cap = 4096, count = 0;
    GapPadFrame *arr = (GapPadFrame *)malloc(cap * sizeof(GapPadFrame));
    if (!arr) {
        fclose(f);
        if (err) snprintf(err, errlen, "out of memory");
        return -1;
    }
    char line[256];
    while (fgets(line, sizeof(line), f)) {
        char *p = line;
        while (*p && (*p == ' ' || *p == '\t')) p++;
        if (*p == '\0' || *p == '\n' || *p == '\r' || *p == '#') continue;
        size_t len = strlen(p);
        while (len > 0 && (p[len - 1] == '\n' || p[len - 1] == '\r' || p[len - 1] == ' ')) len--;
        if (len < 8) continue;

        GapPadFrame fr = {0, 0, 0};
        if (parse_pad_token(p, 8, &fr.p1) != 0) {
            free(arr);
            fclose(f);
            if (err) snprintf(err, errlen, "bad pad line: '%s'", p);
            return -1;
        }
        if (len >= 17 && p[8] == '|') {
            if (parse_pad_token(p + 9, 8, &fr.p2) != 0) {
                free(arr);
                fclose(f);
                if (err) snprintf(err, errlen, "bad p2 in pad line: '%s'", p);
                return -1;
            }
            if (len >= 19 && p[17] == '|' && (p[18] == 'R' || p[18] == '1')) {
                fr.reset = 1;
            }
        }
        if (count == cap) {
            cap *= 2;
            GapPadFrame *na = (GapPadFrame *)realloc(arr, cap * sizeof(GapPadFrame));
            if (!na) {
                free(arr);
                fclose(f);
                if (err) snprintf(err, errlen, "out of memory");
                return -1;
            }
            arr = na;
        }
        arr[count++] = fr;
    }
    fclose(f);
    out->frames = arr;
    out->count = count;
    return 0;
}

void gap_pad_free(GapPadMovie *m) {
    free(m->frames);
    m->frames = NULL;
    m->count = 0;
}

int gap_ramtrace_load(const char *path, uint8_t **data_out, size_t *frames_out,
                      char *err, size_t errlen) {
    gzFile gz = gzopen(path, "rb");
    if (!gz) {
        if (err) snprintf(err, errlen, "cannot open trace '%s'", path);
        return -1;
    }
    size_t cap = 16 * 1024 * 1024;
    size_t len = 0;
    uint8_t *buf = (uint8_t *)malloc(cap);
    if (!buf) {
        gzclose(gz);
        if (err) snprintf(err, errlen, "out of memory");
        return -1;
    }
    for (;;) {
        if (len + 65536 > cap) {
            cap *= 2;
            uint8_t *nb = (uint8_t *)realloc(buf, cap);
            if (!nb) {
                free(buf);
                gzclose(gz);
                if (err) snprintf(err, errlen, "out of memory");
                return -1;
            }
            buf = nb;
        }
        int n = gzread(gz, buf + len, (unsigned)(cap - len));
        if (n < 0) {
            int zerr = 0;
            const char *msg = gzerror(gz, &zerr);
            if (err) snprintf(err, errlen, "gzread error: %s", msg ? msg : "unknown");
            free(buf);
            gzclose(gz);
            return -1;
        }
        if (n == 0) break;
        len += (size_t)n;
    }
    gzclose(gz);
    if (len % GAP_RAM_SIZE != 0) {
        if (err) snprintf(err, errlen, "trace length %zu not multiple of %d", len, GAP_RAM_SIZE);
        free(buf);
        return -1;
    }
    *data_out = buf;
    *frames_out = len / GAP_RAM_SIZE;
    return 0;
}
