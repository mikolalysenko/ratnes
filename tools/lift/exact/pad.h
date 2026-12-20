/*
 * pad.h — .pad input file parser and .ramtrace.gz reader for tools/lift/exact.
 *
 * Format specification: docs/compare.md, tools/compare/common.py.
 * Pad bit order: RLDUTSBA -> 0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01.
 */

#ifndef LIFT_PAD_H
#define LIFT_PAD_H

#include <stddef.h>
#include <stdint.h>

typedef struct {
    uint8_t pad1;
    uint8_t pad2;
    uint8_t reset;
} PadFrame;

typedef struct {
    PadFrame *frames;
    size_t count;
} PadMovie;

int pad_load(const char *path, PadMovie *out, char *errbuf, size_t errlen);
void pad_free(PadMovie *m);

/* Load a ramtrace-1 .ramtrace.gz (or uncompressed binary) file into a flat buffer of N*2048 bytes. */
int ramtrace_load(const char *path, uint8_t **data_out, size_t *frames_out, char *errbuf, size_t errlen);

#endif /* LIFT_PAD_H */
