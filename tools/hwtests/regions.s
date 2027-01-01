; What a program can measure of the clocks inside a PAL console or a Dendy, and of an NTSC console to compare. It shows
; numbers and judges nothing. regions.py makes the ROM and has the table of what each number means.
;
; Everything is timed from F, the first cycle in which a read of $2002 finds the vertical blank flag. Dots and cycles don't
; fit evenly into each other, so F falls on another instant in each frame: two in turn on PAL, three on NTSC, one on a Dendy.
; The program does each measurement in all of them. https://www.nesdev.org/wiki/Cycle_reference_chart

region = $20            ; 0 NTSC, 1 PAL, 2 Dendy
kinds  = $21            ; how many frames make a whole number of cycles
kind   = $22            ; which of them is measured, 1 to kinds
step   = $23            ; the distance that is measured now
count  = $24            ; interrupts seen
where  = $25            ; the low byte of the address that the last one came back to
got    = $26
left   = $27            ; vertical blanks until the next first frame
body   = $28            ; the program that measures, two bytes
rest   = $2A            ; a whole period without what sync and waitp need themselves
goal   = $2C            ; the same for the way to a measurement
back   = $35            ; and for the way from there to the next first frame
frames = $2E            ; table of ways, two bytes
to     = $30            ; where the next result goes
text   = $32
last   = $34

results = $0300

        .org $8000
; 256 * X + A + 30 cycles with JSR and RTS. No branch here may cross a page.
wait:   cpx #0
        beq wa2
        dex
        ldy #48
wa1:    dey
        bne wa1
        nop
        nop
        nop
        jmp wait
wa3:    sbc #7
wa2:    cmp #7
        bcs wa3
        lsr a
        bcs wa4
wa4:    beq wa5
        lsr a
        beq wa6
        bcc wa6
wa5:    bne wa6
wa6:    rts

; 27048 cycles and what `rest` says.
waitp:  lda #<(27000-34)
        ldx #>(27000-34)
        jsr wait
        lda rest
        ldx rest+1
        jsr wait
        rts

; The same with `goal`.
reach:  lda #<(27000-34)
        ldx #>(27000-34)
        jsr wait
        lda goal
        ldx goal+1
        jsr wait
        rts

; The same with `back`.
home:    lda #<(27000-34)
        ldx #>(27000-34)
        jsr wait
        lda back
        ldx back+1
        jsr wait
        rts

; Goes to the next frame of the first kind, `left` frames on, and looks for the flag. A read just before the flag goes up hides it for
; that frame, and a program that only waits for flags would lose count of the frames. So the way there goes by the clock, and
; where no flag is found it goes there again, a cycle earlier. Then it reads $2002 a cycle earlier in each period until the flag isn't there. The next
; instruction after it begins nine cycles after F.
sync:   lda left
        asl a
        tay
        sec
        lda (frames),y
        sbc #<330
        sta back
        iny
        lda (frames),y
        sbc #>330
        sta back+1
        jsr home
look:   bit $2002
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        bit $2002
        bmi sy5
        jmp sy6
sy5:    jmp sy2
sy6:
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        bit $2002
        bmi sy2
        sec             ; 264 cycles after the first look: there again a cycle earlier in the next period
        lda rest
        sbc #<276
        sta back
        lda rest+1
        sbc #>276
        sta back+1
        jsr home
        jmp look
sy2:    jsr waitp
        jmp sy3
sy3:    bit $2002
        bpl sy4
        jsr waitp
        jmp sy3
sy4:    rts

        .align 256
; Turns the interrupt on, and off again with a write 6 cycles before F to 5 cycles after it.
off:    lda #$80
        sta $2000
        lda #0
        nop
        nop
        nop
        nop
        nop
        nop
        nop
        nop
        nop
        nop
        bit $00
        sta $2000
        nop
        nop
        nop
        nop
        nop
        nop
        lda count
        jmp done

; Reads the flag 4 cycles before F to 3 cycles after it, with the interrupt on.
race:   lda #$80
        sta $2000
        nop
        nop
        nop
        nop
        nop
        nop
        nop
        nop
        nop
        nop
        nop
        nop
        bit $00
        lda $2002
        sta got
        nop
        nop
        nop
        nop
        nop
        nop
        lda got
        asl a
        lda count
        rol a
        jmp done

; How many NOPs run before the interrupt.
slide:  lda #$80
        sta $2000
sl1:    .fill 60,$EA
        lda count
        beq sl2
        lda where
        sec
        sbc #<sl1
        jmp done
sl2:    lda #$FF
        jmp done

nmi:    pha
        txa
        pha
        inc count
        tsx
        lda $0104,x
        sta where
        pla
        tax
        pla
irq:    rti

; One measurement: `body` at distance `step` in the frame `kind`.
measure: lda kind
        asl a
        tay
        lda (frames),y
        clc
        adc step
        sta goal
        iny
        lda (frames),y
        adc #0
        sta goal+1
        lda #0
        sta count
        jsr sync
        jsr reach
        jmp (body)
done:   ldy #0
        sta (to),y
        inc to
        lda #0
        sta $2000
        sec
        lda kinds
        sbc kind
        bne do1
        lda kinds
do1:    sta left
        rts

; The measurements X in `kind`, one for each step below A.
series: sta got
        sta last
        lda bodies,x
        sta body
        lda bodies+1,x
        sta body+1
        lda #0
        sta step
se1:    jsr measure
        inc step
        lda step
        cmp last
        bne se1
        rts
bodies: .word off,race,slide

; The flag again, and one vertical blank more.
blank:  bit $2002
bl1:    bit $2002
        bpl bl1
        rts

start:  sei
        cld
        ldx #$40
        stx $4017
        ldx #$FF
        txs
        inx
        stx $2000
        stx $2001
        stx $4010
        stx $4015
        txa
st1:    sta $00,x
        sta $0300,x
        inx
        bne st1
        jsr blank
        jsr blank
st5:    jsr blank
        ; 12 cycles for each turn, so 9, 10 or 11 times 256 of them in a frame
        ldx #0
        ldy #0
st2:    inx
        bne st3
        iny
st3:    bit $2002
        bpl st2
        tya
        sec
        sbc #9
        cmp #3
        bcs st5         ; a flag was missed
        sta region
        sta results
        asl a
        tax
        lda periods,x
        sta rest
        lda periods+1,x
        sta rest+1
        lda ways,x
        sta frames
        lda ways+1,x
        sta frames+1
        ldx region
        lda kindss,x
        sta kinds
        lda #<(results+32)
        sta to
        lda #>results
        sta to+1
        lda kinds
        sta left
        lda #1
        sta kind
        jsr blank
st4:    ldx #0
        lda #12
        jsr series
        ldx #2
        lda #8
        jsr series
        ldx #4
        lda #2
        jsr series
        inc kind
        lda kinds
        cmp kind
        bcs st4
        jsr extra
        lda #0
        ldx #2
        jsr sprites
        lda #$20
        ldx #10
        jsr sprites
        jsr lines
        jsr show
        lda #$A5
        sta results+31
stop:   jmp stop

kindss: .byte 3,2,1
ways:   .word wayn,wayp,wayd
periods: .word 89342-10-27048, 66495-10-27048, 35464-10-27048
; From the instruction after sync to a body that begins 40 cycles before F of the frame: 27057 cycles go by in sync and
; reach, and 5 in the jump.
wayn:   .word 0, 29780-27062-40, 59561-27062-40, 89342-27062-40
wayp:   .word 0, 33247-27062-40, 66495-27062-40
wayd:   .word 0, 35464-27062-40

; 4096 reads of $2007 while samples are fetched: how many more the PPU saw.
extra:  jsr blank
        lda #$20
        sta $2006
        lda #0
        sta $2006
        ldy #16
        tax
ex1:    stx $2007
        inx
        bne ex1
        dey
        bne ex1
        lda #$0F
        sta $4010
        lda #0
        sta $4012
        lda #$FF
        sta $4013
        lda #$10
        sta $4015
        jsr blank
        lda #$20
        sta $2006
        ldx #0
        stx $2006
        ldy #16
ex2:    lda $2007
        nop
        dex
        bne ex2
        dey
        bne ex2
        sty $4015
        ldx $2007
        inx
        stx results+1
        rts

; A picture drawn with OAMADDR at A when it begins, and the first eight bytes of sprite memory afterwards at results+X.
sprites: sta got
        txa
        pha
        jsr fill
        lda got
        sta $2003
        lda #$1E
        sta $2001
        jsr blank
        lda #0
        sta $2001
        pla
        tax
        ldy #0
sp1:    sty $2003
        lda $2004
        sta results,x
        inx
        iny
        cpy #8
        bne sp1
        rts

; The numbers from 0 on in sprite memory.
fill:   ldx #0
fi1:    txa
        sta $0200,x
        inx
        bne fi1
        jsr blank
        lda #0
        sta $2003
        lda #2
        sta $4014
        rts

; A write to sprite memory in each of ten lines, from the 20th after the vertical blank's first on, with the picture off.
lines:  jsr fill
        lda #<(1480-34)
        ldx #>(1480-34)
        jsr wait
        lda #0
        sta step
li1:    lda step
        asl a
        asl a
        ora #$40
        sta $2003
        lda #$C3
        sta $2004
        lda #<(66-34)
        ldx #>(66-34)
        jsr wait
        inc step
        lda step
        cmp #10
        bne li1
        jsr blank
        ldx #0
        ldy #$40
li2:    sty $2003
        lda $2004
        cmp #$C3
        beq li3
        clc
li3:    lda #0
        rol a
        sta results+18,x
        iny
        iny
        iny
        iny
        inx
        cpx #10
        bne li2
        rts

; The line A of the screen, third column.
place:  ldy #0
        sty got
        asl a
        asl a
        asl a
        asl a
        rol got
        asl a
        rol got
        ora #2
        tax
        lda got
        ora #$20
        sta $2006
        stx $2006
        rts

; The text at X (low) and Y (high).
print:  stx text
        sty text+1
        ldy #0
pr1:    lda (text),y
        beq pr2
        sta $2007
        iny
        bne pr1
pr2:    rts

hex:    pha
        lsr a
        lsr a
        lsr a
        lsr a
        jsr digit
        pla
digit:  and #15
        ora #$30
        cmp #$3A
        bcc di1
        adc #6
di1:    sta $2007
        rts

; The digits of the results from Y on, X of them.
digits: lda results,y
        jsr digit
        iny
        dex
        bne digits
        rts

; The same as whole bytes.
bytes:  lda results,y
        jsr hex
        iny
        dex
        bne bytes
        rts

; The row A of the table below, and then its numbers for each kind of frame: X of them from place Y on.
rows:   stx last
        sty step
        lda #1
        sta kind
ro1:    ldy step
        ldx last
        jsr digits
        lda #$20
        sta $2007
        lda step
        clc
        adc #22
        sta step
        inc kind
        lda kinds
        cmp kind
        bcs ro1
        rts

show:   jsr blank
        lda #$20
        sta $2006
        lda #0
        sta $2006
        ldx #4
        tay
        lda #$20
sh1:    sta $2007
        iny
        bne sh1
        dex
        bne sh1
        lda #$23        ; one palette for all
        sta $2006
        lda #$C0
        sta $2006
        lda #0
        ldx #64
sh2:    sta $2007
        dex
        bne sh2
        ldx #$3F
        stx $2006
        sta $2006
        ldx #8
sh3:    lda #$0F
        sta $2007
        lda #$30
        sta $2007
        sta $2007
        sta $2007
        dex
        bne sh3
        lda #2
        jsr place
        ldx #<t0
        ldy #>t0
        jsr print
        lda region
        asl a
        asl a
        asl a
        adc #<names
        tax
        ldy #>names
        jsr print
        lda #5
        jsr place
        ldx #<t1
        ldy #>t1
        jsr print
        jsr offs
        lda #11
        jsr place
        ldx #<t2
        ldy #>t2
        jsr print
        lda #12
        jsr place
        ldx #8
        ldy #44
        jsr rows
        lda #14
        jsr place
        ldx #<t3
        ldy #>t3
        jsr print
        lda #1
        sta kind
        lda #52
        sta step
sh4:    ldy step
        ldx #2
        jsr bytes
        lda #$20
        sta $2007
        lda step
        clc
        adc #22
        sta step
        inc kind
        lda kinds
        cmp kind
        bcs sh4
        lda #16
        jsr place
        ldx #<t4
        ldy #>t4
        jsr print
        lda results+1
        jsr hex
        lda #18
        jsr place
        ldx #<t5
        ldy #>t5
        jsr print
        lda #19
        jsr place
        ldx #8
        ldy #2
        jsr bytes
        lda #20
        jsr place
        ldx #8
        ldy #10
        jsr bytes
        lda #22
        jsr place
        ldx #<t6
        ldy #>t6
        jsr print
        ldx #10
        ldy #18
        jsr digits
        jsr blank
        lda #0
        sta $2005
        sta $2005
        sta $2000
        lda #$0A
        sta $2001
        rts

; Twelve digits for each kind of frame, a line for each.
offs:   lda #1
        sta kind
        lda #32
        sta step
of1:    lda kind
        clc
        adc #5
        jsr place
        ldx #12
        ldy step
        jsr digits
        lda step
        clc
        adc #22
        sta step
        inc kind
        lda kinds
        cmp kind
        bcs of1
        rts

t0:     .byte "CLOCKS OF THE CONSOLE: ",0
t1:     .byte "NMI OFF AGAIN, -6 TO 5",0
t2:     .byte "FLAG READ, -4 TO 3",0
t3:     .byte "NMI NOPS ",0
t4:     .byte "READS BY DMA ",0
t5:     .byte "SPRITES FROM 00 AND FROM 20",0
t6:     .byte "WRITES IN LINE 20 ",0
        .align 256
names:  .byte "NTSC",0,0,0,0
        .byte "PAL",0,0,0,0,0
        .byte "DENDY",0,0,0
        .org $FFFA
        .word nmi,start,irq
