/*
 * again: the whole program for beam.c, as a library. A reduced program (reduce.c) only says which children are worth
 * keeping. Those are played by this one, so every state that the search goes on from is right.
 */
#include "machine.h"
#include "layer.h"

/* Plays the state on and says what became of it (came_out in layer.h). `said` is the reduced program's word on it. */
#ifdef _WIN32
__declspec(dllexport)
#else
__attribute__((visibility("default")))
#endif
u32 play_again(const RtRom *rom, RtState *s, u32 pad, const Child *said);
u32 play_again(const RtRom *rom, RtState *s, u32 pad, const Child *said) {
    follow(rom, s, pad);
    return came_out(s, pad, said);
}
