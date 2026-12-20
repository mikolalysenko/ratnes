#ifndef LIFT_ABS_CERT_GEN_H
#define LIFT_ABS_CERT_GEN_H

#include "cert.h"
#include "rom.h"
#include "state.h"
#include "step.h"
#include <stdbool.h>
#include <stdint.h>

/* Parse a goal clause of the form "eq:0010:02", "ne:0010:00", "ge:0011:01", "le:0012:08". */
bool parse_goal_clause(const char *s, GoalClause *out);

/* Load / save binary KeepMask (2056 bytes). */
bool keep_mask_load(const char *path, KeepMask *out);
bool keep_mask_save(const char *path, const KeepMask *km);

/* Optional watch list of RAM addresses (loaded from --watch FILE, one hex address per line). */
#define WATCH_MAX_ADDRS 64u
typedef struct {
    uint16_t addr[WATCH_MAX_ADDRS];
    uint32_t len;
} WatchList;

bool watch_list_load(const char *path, WatchList *out);
void watch_list_print_abs(const WatchList *w, const AbsState *st);
void watch_list_print_ram(const WatchList *w, const uint8_t *ram);

int cmd_gen_cert(int argc, char **argv);
int cmd_part_cert(int argc, char **argv);
int cmd_close_region(int argc, char **argv);
int cmd_bfs_abs(int argc, char **argv);

#endif /* LIFT_ABS_CERT_GEN_H */
