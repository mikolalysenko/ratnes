/*
 * members.h — Sample-driven abstract member hulls, concrete fixpoint widening,
 *             RLFT-mapped text I/O, and one-step abstract closure analysis.
 *
 * Game-agnostic: reads any .phi potential spec and NROM image, and links
 * tools/lift/abs's sound known-bits NMI step (read-only) for closure checks.
 */

#ifndef LIFT_GAP_MEMBERS_H
#define LIFT_GAP_MEMBERS_H

int cmd_members(int argc, char **argv);
int cmd_abs_close(int argc, char **argv);

#endif /* LIFT_GAP_MEMBERS_H */
