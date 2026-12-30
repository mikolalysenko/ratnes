/* The kernels of the search. route.py puts spec.h, machine.h, goal.h and layer.h in place. */
#include "machine.h"
#include "layer.h"

/* Two things in one kernel, so that there is one copy of the machine to compile. With again = 0: the children of every
 * state. With again = 1: only the child picks[i] = (the parent, the number of its input), and its state goes to next. With
 * again = 2, this being the whole program and `out` what the reduced one said, came[i] says what became of it. */
__kernel void play_all(__global const RtRom *rom, __global const RtState *states, __global const u16 *pads, u32 n,
                       __global Child *out, u32 again, __global const uint2 *picks, __global RtState *next, __global u32 *came) {
    const size_t i = get_global_id(0);
    RtState mid, s;
    size_t from = i;
    __global const Child *said = 0;
    if (again == 2u) said = out + (size_t)picks[i].x * n + picks[i].y;
    if (again) { from = picks[i].x; pads += picks[i].y; n = 1; out = 0; } else { out += i * n; next = 0; }
    expand(rom, states + from, &mid, &s, pads, n, out, next ? next + i : 0);
    if (said) {
        COPY(&s, next + i);
        came[i] = came_out(&s, pads[0], said);
        STAGE(next + i) = STAGE(&s);
    }
}

#include "choose.cl"
