#ifndef LIFT_ABS_CERT_GEN_H
#define LIFT_ABS_CERT_GEN_H

#include "cert.h"
#include "rom.h"
#include "state.h"
#include "step.h"
#include <stdbool.h>
#include <stdint.h>

/* Parse a goal clause of the form "eq:0770:02", "ne:0770:00", "ge:071A:01", "le:0057:28". */
bool parse_goal_clause(const char *s, GoalClause *out);

/* Load / save binary KeepMask (2056 bytes). */
bool keep_mask_load(const char *path, KeepMask *out);
bool keep_mask_save(const char *path, const KeepMask *km);

int cmd_gen_cert(int argc, char **argv);
int cmd_part_cert(int argc, char **argv);
int cmd_bfs_abs(int argc, char **argv);

#endif /* LIFT_ABS_CERT_GEN_H */
