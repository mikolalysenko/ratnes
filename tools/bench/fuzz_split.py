#!/usr/bin/env python3
"""Compares the fast path with the slow one on programs that split the screen at random.

    tools/builder.sh run sh -c 'python3 -B tools/bench/fuzz_split.py /work/build/racecheck --rounds 40'

It is `fuzz.py` with another program: the picture stays on, and after a random wait the program
writes the scroll or the address, in all the usual orders and in some unusual ones, moves a sprite,
reads the status register or sets the counter of an MMC3. One program in four also writes to
`$2000`, `$2001`, `$2003` and `$2007` and reads `$2004` and `$2007` while the picture is on. The waits differ by single cycles, so that
in time the writes come in every dot of a line. The seed's hundreds choose the phase of the clocks
(`power` in tools/racecheck); with --phases 48 every round has another one.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fuzz

# 00-02 random state, 13 interrupts since the last step, 14 frames, 18 the bits of $2000 that stay,
# 19 says whether the program also turns the picture's parts on and off and reaches for its memory.
SPLIT = """
start:
    lda #$40
    sta $4017
    ldx #$00
fill:
    jsr rnd
    sta $0200,x
    inx
    bne fill
up1:
    bit $2002
    bpl up1
up2:
    bit $2002
    bpl up2
    lda #$20
    sta $2006
    lda #$00
    sta $2006
    ldy #$08
    ldx #$00
names:
    jsr rnd
    sta $2007
    inx
    bne names
    dey
    bne names
    lda #$3F
    sta $2006
    sty $2006
    ldx #$20
colours:
    jsr rnd
    sta $2007
    dex
    bne colours
    lda #$02
    sta $4014
    jsr rnd
    and #$38
    ora #$80
    sta $18
    sta $2000
    lda #$1E
    sta $2001
    jsr rnd
    sta $19
    cli

step:
    lda #$00
    sta $13
    jsr rnd
    and #$3F
    tax
    inx
s1:
    dex
    bne s1
    lda $01
    lsr a
    bcs s2
s2:
    lsr a
    bcs s3
    nop
s3:
    lda $19
    and #$03
    bne s4
    jsr rnd
    cmp #$40
    bcs s4
    jsr wild
    jmp step
s4:
    jsr rnd
    and #$0F
    ldx $01
    ldy $02
    cmp #$04
    bcs t1
    lda $00
    sta $2005
    stx $2005
    jmp step
t1:
    cmp #$08
    bcs t2
    lda $00
    sta $2006
    stx $2006
    jmp step
t2:
    cmp #$0B
    bcs t3
    lda $00
    sta $2006
    stx $2005
    sty $2005
    stx $2006
    jmp step
t3:
    cmp #$0C
    bcs t4
    lda $2002
    jmp step
t4:
    cmp #$0D
    bcs t5
    lda $01
    and #$03
    ora $18
    sta $2000
    jmp step
t5:
    cmp #$0E
    bcs t6
    stx $2005
    jmp step
t6:
    cmp #$0F
    bcs t7
    ldx #$30
t6a:
    bit $2002
    bvs t6b
    dex
    bne t6a
t6b:
    jmp step
t7:
    lda $00
    sta $0200,x
    tya
    and #$03
    bne t8
    stx $C000
    stx $C001
    stx $E001
t8:
    jmp step

; What a game does less often in the picture.
wild:
    lda $00
    and #$07
    cmp #$02
    bcs w1
    lda $01
    ora #$08
    sta $2001
    rts
w1:
    cmp #$03
    bcs w2
    lda $01
    ora #$80
    sta $2000
    rts
w2:
    cmp #$04
    bcs w3
    lda $2007
    rts
w3:
    cmp #$05
    bcs w4
    lda $01
    sta $2007
    rts
w4:
    cmp #$06
    bcs w5
    lda $2004
    rts
w5:
    cmp #$07
    bcs w6
    lda $01
    sta $2003
    rts
w6:
    lda $01
    ora #$1E
    sta $2001
    rts

rnd:
    lda $00
    asl a
    rol $01
    rol $02
    bcc rnd1
    eor #$2D
rnd1:
    sta $00
    eor $02
    adc $01
    rts

nmi:
    pha
    inc $14
    lda $14
    and #$03
    bne nmi1
    lda $2002
    lda #$02
    sta $4014
nmi1:
    pla
    rti

irq:
    pha
    inc $13
    lda $13
    cmp #$04
    bcs irq1
    lda $4015
    lda $02
    sta $E000
    pla
    rti
irq1:
    lda #$40
    sta $4017
    lda $4015
    pla
    plp
    php
    pla
    ora #$04
    pha
    lda $13
    rti
"""

if __name__ == "__main__":
    fuzz.MAIN = SPLIT
    fuzz.main()
