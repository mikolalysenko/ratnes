/*
 * pad.c — .pad file parser and .ramtrace.gz loader.
 */

#include "pad.h"
#include "lift.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>

static int parse_pad_byte(const char *s, uint8_t *out) {
    static const char chars[8] = {'R', 'L', 'D', 'U', 'T', 'S', 'B', 'A'};
    static const uint8_t bits[8] = {0x80u, 0x40u, 0x20u, 0x10u, 0x08u, 0x04u, 0x02u, 0x01u};
    uint8_t v = 0;
    for (int i = 0; i < 8; i++) {
        if (s[i] == chars[i]) {
            v |= bits[i];
        } else if (s[i] != '.') {
            return -1;
        }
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

    size_t cap = 4096;
    PadFrame *arr = (PadFrame *)malloc(cap * sizeof(PadFrame));
    if (!arr) {
        fclose(f);
        if (errbuf) snprintf(errbuf, errlen, "out of memory");
        return -1;
    }

    char line[256];
    size_t lineno = 0;
    size_t count = 0;
    while (fgets(line, sizeof(line), f)) {
        lineno++;
        size_t len = strlen(line);
        while (len > 0 && (line[len - 1] == '\n' || line[len - 1] == '\r')) {
            line[--len] = '\0';
        }
        if (len == 0 || line[0] == '#') continue;

        uint8_t reset = 0;
        if (len >= 6 && strcmp(line + len - 6, " reset") == 0) {
            reset = 1;
            len -= 6;
            line[len] = '\0';
        }

        uint8_t p1 = 0, p2 = 0;
        if (len == 8) {
            if (parse_pad_byte(line, &p1) != 0) {
                if (errbuf) snprintf(errbuf, errlen, "%s:%zu: bad pad1 '%s'", path, lineno, line);
                free(arr);
                fclose(f);
                return -1;
            }
        } else if (len == 17 && line[8] == '|') {
            if (parse_pad_byte(line, &p1) != 0 || parse_pad_byte(line + 9, &p2) != 0) {
                if (errbuf) snprintf(errbuf, errlen, "%s:%zu: bad pad line '%s'", path, lineno, line);
                free(arr);
                fclose(f);
                return -1;
            }
        } else {
            if (errbuf) snprintf(errbuf, errlen, "%s:%zu: unexpected line '%s'", path, lineno, line);
            free(arr);
            fclose(f);
            return -1;
        }

        if (count == cap) {
            cap *= 2;
            PadFrame *tmp = (PadFrame *)realloc(arr, cap * sizeof(PadFrame));
            if (!tmp) {
                free(arr);
                fclose(f);
                if (errbuf) snprintf(errbuf, errlen, "out of memory");
                return -1;
            }
            arr = tmp;
        }
        arr[count].pad1 = p1;
        arr[count].pad2 = p2;
        arr[count].reset = reset;
        count++;
    }

    fclose(f);
    out->frames = arr;
    out->count = count;
    return 0;
}

void pad_free(PadMovie *m) {
    free(m->frames);
    m->frames = NULL;
    m->count = 0;
}

int ramtrace_load(const char *path, uint8_t **data_out, size_t *frames_out, char *errbuf, size_t errlen) {
    gzFile gz = gzopen(path, "rb");
    if (!gz) {
        if (errbuf) snprintf(errbuf, errlen, "cannot open ramtrace '%s'", path);
        return -1;
    }

    size_t cap = 4u * 1024u * 1024u;
    size_t len = 0;
    uint8_t *buf = (uint8_t *)malloc(cap);
    if (!buf) {
        gzclose(gz);
        if (errbuf) snprintf(errbuf, errlen, "out of memory");
        return -1;
    }

    for (;;) {
        if (len + 65536u > cap) {
            cap *= 2u;
            uint8_t *tmp = (uint8_t *)realloc(buf, cap);
            if (!tmp) {
                free(buf);
                gzclose(gz);
                if (errbuf) snprintf(errbuf, errlen, "out of memory");
                return -1;
            }
            buf = tmp;
        }
        int n = gzread(gz, buf + len, 65536u);
        if (n < 0) {
            int zerr = 0;
            const char *msg = gzerror(gz, &zerr);
            if (errbuf) snprintf(errbuf, errlen, "gzread error on '%s': %s", path, msg ? msg : "?");
            free(buf);
            gzclose(gz);
            return -1;
        }
        if (n == 0) break;
        len += (size_t)n;
    }
    gzclose(gz);

    if (len % LIFT_RAM_SIZE != 0) {
        if (errbuf) snprintf(errbuf, errlen, "ramtrace '%s' length %zu not a multiple of 2048", path, len);
        free(buf);
        return -1;
    }
    *data_out = buf;
    *frames_out = len / LIFT_RAM_SIZE;
    return 0;
}
