/*
 * io.h — Pad file (.pad / .step.pad) and ramtrace-1 (.ramtrace.gz) I/O.
 */

#ifndef LIFT_GAP_IO_H
#define LIFT_GAP_IO_H

#include <stddef.h>
#include <stdint.h>

typedef struct {
    uint8_t p1;
    uint8_t p2;
    uint8_t reset;
} GapPadFrame;

typedef struct {
    GapPadFrame *frames;
    size_t count;
} GapPadMovie;

int gap_pad_load(const char *path, GapPadMovie *out, char *err, size_t errlen);
void gap_pad_free(GapPadMovie *m);
void gap_pad_format(uint8_t v, char out[9]);

int gap_ramtrace_load(const char *path, uint8_t **data_out, size_t *frames_out,
                      char *err, size_t errlen);

#endif /* LIFT_GAP_IO_H */
