/*
 * clock.h: the program and the console's clock, without the picture and without the sound: machine.h with RT_PLAIN and
 * RT_CLOCK. For programs whose memory depends on the time, which plain.h doesn't know: a loop that changes a number until
 * the interrupt comes, a sample whose DMA disturbs the reading of a pad, work that takes longer than a frame.
 *
 * All that takes time is machine.h's own code: the cycles, the vertical blank, the NMI, both kinds of DMA, the sample
 * channel, the counters of the sound chip. Here is what stands in for the picture. Nobody keeps the video memory, so a
 * state is a sixth as long as the whole machine's on a board with character RAM.
 *
 * Of the picture a program can see that sprite 0 is hit. This happens in the same dot of every frame if the sprite lies on
 * a part of the picture that doesn't move, and that is taken for granted: `hits` is how far behind the place of the
 * sprite's corner the whole machine saw the last hit on the way to the start of the search. The flag for too many
 * sprites never shows. Reads of $2007 end the step with RT_UNMODELLED.
 *
 * It is as untrusted as plain.h: route.py compares it with the whole machine before each search.
 */
#ifndef ROUTE_CLOCK_H
#define ROUTE_CLOCK_H

#if RT_MAPPER == 4
#error "the MMC3 counts the lines of the picture, which this lift doesn't have"
#endif

/* The dot of this picture in which sprite 0 is hit if tiles and sprites are on, or one that never comes. */
FN i32 hit_at(const RtState *s) {
    return s->hits && s->sprite[0] < 239u ? s->sprite[0] * (i32)LINE + s->sprite[3] + s->hits : (i32)FRAME_DOTS;
}

/* Follows the picture up to dot `to`, counted from the start of line 0. */
FN void draw_to(Ctx *c, i32 to) {
    RtState *s = c->s;
    if (to <= s->drawn) return;
    if ((s->mask & 0x18u) == 0x18u) { const i32 at = hit_at(s); if (at > s->drawn && at <= to) s->hit = 1; }
    s->drawn = to;
}
FN void draw(Ctx *c, u32 m);

/* The first cycle in which a read of $2002 can give something else than the one before: see machine.h. */
FN u32 status_changes(Ctx *c) {
    const RtState *s = c->s;
    u32 at = RT_NEVER;
    if (!s->frame) return at;
    if (!(s->seen & 1u)) at = cycle_of(s->vbl - FRAME_DOTS + FLAG_END, 2u);
    const i32 hit = hit_at(s);
    if (!s->hit && (s->mask & 0x18u) == 0x18u && hit > s->drawn && hit < (i32)FRAME_DOTS) {
        const u32 then = cycle_of((u32)(hit - 1 - 241 * (i32)LINE + (i32)s->vbl), 2u);
        if (then < at) at = then;
    }
    return at;
}

FN void write_mask(Ctx *c, u32 v, u32 cyc) { draw(c, 12u * cyc + 7u); c->s->mask = (u8)v; }
FN void write_picture(Ctx *c, u32 reg, u32 v, u32 before, u32 cyc) { (void)before; (void)c; (void)reg; (void)v; (void)cyc; }
FN void copy_sprites(Ctx *c, u32 v, u32 cyc) {
    RtState *s = c->s;
    draw(c, 12u * cyc + 7u);
    if (v >= 0x20u) { rt_fail(c, RT_UNMODELLED, 0x4014u); return; }
    for (u32 i = 0; i < 4u; i++) s->sprite[i] = s->ram[(v & 7u) * 256u + i];
    s->bus = s->ram[(v & 7u) * 256u + 255u];
}
FN u32 read_data(Ctx *c, u32 cyc) { (void)cyc; rt_fail(c, RT_UNMODELLED, 0x2007u); return 0; }

#ifndef __OPENCL_VERSION__
/* From the bytes that the whole machine hands over: rt_hand_out. 0 if they are not for this game. */
FN int rt_hand_in(RtState *s, const u8 *from, size_t n) {
    if (n != RT_HAND) return 0;
    const u8 *r = from + 2048 + RT_WRAM;
    memset(s, 0, sizeof *s);
    memcpy(s->ram, from, 2048);
#if RT_WRAM
    memcpy(s->wram, from + 2048, RT_WRAM);
#endif
    s->pc = (u16)(r[0] | r[1] << 8);
    s->a = r[2]; s->x = r[3]; s->y = r[4]; s->s = r[5]; s->p = r[6]; s->ctrl = r[7]; s->mask = r[8];
    s->strobe = r[9]; s->shift[0] = r[10]; s->shift[1] = r[11]; s->quiet = r[12];
    memcpy(s->b, r + 13, RT_BOARD);
    r += 13u + RT_BOARD;
    memcpy(&s->hits, r, 4);
#define RT_TAKE(name) { u32 v_; r += 4; memcpy(&v_, r, 4); s->name = v_; }
    RT_TIMES(RT_TAKE)
#undef RT_TAKE
    s->drawn = TOP;
    return 1;
}
#endif
#endif
