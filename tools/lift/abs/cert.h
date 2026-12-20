#ifndef LIFT_ABS_CERT_H
#define LIFT_ABS_CERT_H

/*
 * Binary certificate format ("RATABS01") for docs/optimality.md section 3.
 *
 * Fixed-size header followed by `n_members` fixed-size CertRecord entries.
 * All structs have explicit zeroed padding and _Static_assert size checks so
 * files are portable between macOS arm64 and x86-64 Linux (and easy for the
 * proved Rattle checker in crates/lift/ to parse).
 */

#include "state.h"
#include "step.h"

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define ABS_CERT_MAGIC_LEN 8u
static const uint8_t ABS_CERT_MAGIC[ABS_CERT_MAGIC_LEN] = {
    'R', 'A', 'T', 'A', 'B', 'S', '0', '1'
};
#define ABS_CERT_VERSION 1u

typedef enum {
    CERT_CLOCK_ALL_STEPS   = 0, /* every step from power-on has cost c = 1 */
    CERT_CLOCK_AFTER_START = 1  /* c = 0 before Start seen (phase 0), c = 1 on/after Start (phase 1) */
} CertClockMode;

/* Fixed-size file header. All multi-byte integers are little-endian on disk. */
typedef struct {
    uint8_t  magic[8];          /* "RATABS01" */
    uint32_t version;           /* ABS_CERT_VERSION (1) */
    uint32_t bound_T;           /* claimed lower bound T */
    uint32_t n_members;         /* number of CertRecord entries following header */
    uint32_t init_index;        /* index of member covering post-reset idle state(s) */
    uint32_t clock_mode;        /* CertClockMode */
    uint8_t  ram_fill;          /* power-on RAM fill byte (default 0x00) */
    uint8_t  _pad0[3];          /* always 0 */

    uint8_t  rom_sha1[20];      /* SHA-1 of entire iNES file */
    uint8_t  prg_sha1[20];      /* SHA-1 of canonical 32 KiB PRG-ROM */

    /* Step configuration limits used when generating & checking the certificate. */
    uint32_t read_limit;
    uint32_t write_limit;
    uint32_t jump_limit;
    uint32_t max_paths;
    uint32_t max_instrs;
    uint32_t max_exits;
    uint64_t max_total_instrs;

    GoalSpec goal;              /* 36 bytes */
    uint32_t _pad1;             /* align KeepMask to 8 bytes (always 0) */
    KeepMask keep;              /* 2056 bytes (generator forget-set record) */
} AbsCertHeader;

_Static_assert(sizeof(AbsCertHeader) == 2200, "AbsCertHeader must be 2200 bytes");

/* Fixed-size member record: one abstract state + lower bound h + clock phase. */
typedef struct {
    AbsState state;             /* 4120 bytes */
    uint32_t h;                 /* lower bound on steps remaining */
    uint8_t  phase;             /* 0 = before Start / single-phase; 1 = after Start */
    uint8_t  _pad[3];           /* always 0 */
} AbsCertRecord;

_Static_assert(sizeof(AbsCertRecord) == 4128, "AbsCertRecord must be 4128 bytes");

static inline bool abs_state_is_canonical(const AbsState *st) {
    if (st->is_top > 1u) return false;
    if (st->_pad0 != 0u) return false;
    for (size_t i = 0; i < sizeof(st->_pad1); i++) {
        if (st->_pad1[i] != 0u) return false;
    }
    if ((st->a.val & (uint8_t)~st->a.mask) != 0u) return false;
    if ((st->x.val & (uint8_t)~st->x.mask) != 0u) return false;
    if ((st->y.val & (uint8_t)~st->y.mask) != 0u) return false;
    if ((st->s.val & (uint8_t)~st->s.mask) != 0u) return false;
    if ((st->p.val & (uint8_t)~st->p.mask) != 0u) return false;
    if ((st->p.mask & 0x30u) != 0x30u) return false;
    if ((st->p.val  & 0x30u) != 0x20u) return false;
    if ((st->shift[0].val & (uint8_t)~st->shift[0].mask) != 0u) return false;
    if ((st->shift[1].val & (uint8_t)~st->shift[1].mask) != 0u) return false;
    if (st->strobe < 1u || st->strobe > 3u) return false;
    for (uint32_t i = 0; i < RAM_WORDS; i++) {
        if ((st->ram_val.w[i] & ~st->ram_mask.w[i]) != 0ull) return false;
    }
    if (st->is_top) {
        if (st->pc != 0u || st->a.mask != 0u || st->x.mask != 0u ||
            st->y.mask != 0u || st->s.mask != 0u || st->p.mask != 0x30u ||
            st->shift[0].mask != 0u || st->shift[1].mask != 0u || st->strobe != AF_UNK) {
            return false;
        }
        for (uint32_t i = 0; i < RAM_WORDS; i++) {
            if (st->ram_mask.w[i] != 0ull) return false;
        }
    }
    return true;
}

static inline StepConfig cert_header_step_config(const AbsCertHeader *hdr) {
    StepConfig cfg = step_config_default();
    cfg.read_limit = hdr->read_limit;
    cfg.write_limit = hdr->write_limit;
    cfg.jump_limit = hdr->jump_limit;
    cfg.max_paths = hdr->max_paths;
    cfg.max_instrs = hdr->max_instrs;
    cfg.max_total_instrs = hdr->max_total_instrs;
    cfg.max_exits = hdr->max_exits;
    cfg.merge_one_byte = true;
    cfg.strict_side_cond = true;
    cfg.goal = &hdr->goal;
    return cfg;
}

/* Write certificate header + records (little-endian host layout). */
static inline bool cert_write_file(
    const char *path,
    const AbsCertHeader *hdr,
    const AbsCertRecord *recs,
    char *err, size_t err_len
) {
    FILE *f = fopen(path, "wb");
    if (!f) {
        snprintf(err, err_len, "cannot open certificate for writing: %s", path);
        return false;
    }
    if (fwrite(hdr, sizeof(AbsCertHeader), 1, f) != 1) {
        fclose(f);
        snprintf(err, err_len, "failed to write certificate header");
        return false;
    }
    if (hdr->n_members > 0u) {
        if (fwrite(recs, sizeof(AbsCertRecord), hdr->n_members, f) != hdr->n_members) {
            fclose(f);
            snprintf(err, err_len, "failed to write %u certificate records", hdr->n_members);
            return false;
        }
    }
    if (fclose(f) != 0) {
        snprintf(err, err_len, "failed to close certificate file");
        return false;
    }
    return true;
}

/* Read certificate header + allocate records array (caller frees *out_recs). */
static inline bool cert_read_file(
    const char *path,
    AbsCertHeader *hdr,
    AbsCertRecord **out_recs,
    char *err, size_t err_len
) {
    *out_recs = NULL;
    FILE *f = fopen(path, "rb");
    if (!f) {
        snprintf(err, err_len, "cannot open certificate file: %s", path);
        return false;
    }
    if (fseek(f, 0, SEEK_END) != 0) {
        fclose(f);
        snprintf(err, err_len, "fseek failed");
        return false;
    }
    long fsz = ftell(f);
    rewind(f);
    if (fsz < (long)sizeof(AbsCertHeader)) {
        fclose(f);
        snprintf(err, err_len, "certificate file truncated (%ld bytes)", fsz);
        return false;
    }
    if (fread(hdr, sizeof(AbsCertHeader), 1, f) != 1) {
        fclose(f);
        snprintf(err, err_len, "failed to read certificate header");
        return false;
    }
    if (memcmp(hdr->magic, ABS_CERT_MAGIC, ABS_CERT_MAGIC_LEN) != 0) {
        fclose(f);
        snprintf(err, err_len, "invalid certificate magic");
        return false;
    }
    if (hdr->version != ABS_CERT_VERSION) {
        fclose(f);
        snprintf(err, err_len, "unsupported certificate version %u", hdr->version);
        return false;
    }
    uint64_t expected = (uint64_t)sizeof(AbsCertHeader) +
                        (uint64_t)hdr->n_members * (uint64_t)sizeof(AbsCertRecord);
    if ((uint64_t)fsz != expected) {
        fclose(f);
        snprintf(err, err_len, "certificate size mismatch: file=%ld expected=%llu",
                 fsz, (unsigned long long)expected);
        return false;
    }
    if (hdr->n_members == 0u || hdr->n_members > 1000000u) {
        fclose(f);
        snprintf(err, err_len, "invalid member count %u", hdr->n_members);
        return false;
    }
    AbsCertRecord *recs = (AbsCertRecord *)malloc((size_t)hdr->n_members * sizeof(AbsCertRecord));
    if (!recs) {
        fclose(f);
        snprintf(err, err_len, "out of memory allocating %u records", hdr->n_members);
        return false;
    }
    if (fread(recs, sizeof(AbsCertRecord), hdr->n_members, f) != hdr->n_members) {
        free(recs);
        fclose(f);
        snprintf(err, err_len, "short read on certificate records");
        return false;
    }
    fclose(f);
    *out_recs = recs;
    return true;
}

#endif /* LIFT_ABS_CERT_H */
