/*
 * engine.c: the machine as object files of its own, for beam.c, again.c and sense.c, which are compiled with
 * RT_ELSEWHERE and call it from there.
 *
 * A translated game is some megabytes of C, and what a question asks for is a few lines of it (goal.h). So the game is
 * compiled once, by several compilers side by side: part 0 has the machine, the parts from 1 to RT_PARTS - 1 have the
 * blocks. Other formulas, or a search for another goal in the same game, take these files as they are.
 */
#define RT_ENGINE
#include "machine.h"

#if RT_PART == 0
void rt_context_(Ctx *c, const RtRom *rom, RtState *s, u32 pad1, u32 pad2) { rt_context(c, rom, s, pad1, pad2); }
void rt_choose_(Ctx *c, u32 pad1, u32 pad2) { rt_choose(c, pad1, pad2); }
u32 rt_frame_(Ctx *c) { return rt_frame(c); }
#if !(RT_PLAIN && RT_OWN)
void rt_begin_(Ctx *c) { rt_begin(c); }
u32 rt_go_(Ctx *c) { return rt_go(c); }
#endif
#if RT_PLAIN
int rt_hand_in_(RtState *s, const u8 *from, size_t n) { return rt_hand_in(s, from, n); }
#else
void rt_hand_out_(const RtState *s, i32 hits, u8 *to) { rt_hand_out(s, hits, to); }
u32 rt_init_(Ctx *c, const RtRom *rom, RtState *s, const u8 *ram, u32 dot_offset, u32 get_first) { return rt_init(c, rom, s, ram, dot_offset, get_first); }
#endif
#endif
