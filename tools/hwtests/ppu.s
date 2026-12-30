; The part of the PPU's test ROM that stays at $C000-$FFFF. As runner.s, but a test starts in one known dot of the
; picture, and what it left is compared with the answers of four chips.
;
; The CPU takes a cycle for three dots, and a console wakes with the two in one of four places against each other, a
; quarter of a dot apart. What a register does in the dot of an access can depend on that, so a test has up to four
; right answers. The console has to stay with one of the four places in all the tests.
; https://www.nesdev.org/wiki/PPU_frame_timing#CPU-PPU_Clock_Alignment
;
; A test starts in a vertical blank, with rendering off, after a frame that was rendered from the memory it finds. The
; next frame is one that leaves out a dot if it is rendered. The CPU's read and write cycles are known too. It leaves up
; to 32 bytes at $0300, jumps to `done`, and may use any RAM below $0400 and any of the PPU's memory.

; What the runner keeps. The names are those of runner.s where they mean the same.
target  = $0400
record  = $0406
bank    = $0408
left    = $0409
number  = $040B
count   = $040D
flags   = $040E         ; bit 1: four answers, and in bits 4 and 5 where the test starts: `offset`
expect  = $0410
group   = $0412
failed  = $0413
mask    = $0415         ; the places whose answer fits
offset  = $0416
node    = $0417
nmi_to  = $0418
irq_to  = $041A
skips   = $041C         ; the bits that the search for the dot finds
halves  = $041D
place   = $041E         ; the best of the four places
totals  = $0430
state   = $0440         ; "HWT", 1 while running and 2 at the end, failed, number, the place
passes  = $0450         ; for each group four bytes, a place each
fits    = $0490         ; how many tests fit each place, two bytes each
first   = 1             ; the bank of the first test
result  = $0500         ; four bits for each test, and at the end two as in runner.s

        .org $C000
        jmp reset
; Pages for the tests to read. `build.py` fills them with fixed numbers.
        .fill $1EFD,0
template:
        .fill $100,0
        .include screen

        .org $F000
; What the tests call stays in front, so that a change behind it doesn't move it.
; Takes 292 + A + 256 * X cycles with the `jsr` and two cycles each for the loads of A and X.
        .align 64
pause:  inx
pa_1:   ldy #50
pa_2:   dey
        bne pa_2
        dex
        bne pa_1
        lsr a
        bcs pa_3
pa_3:   lsr a
        bcc pa_4
        bit $00
pa_4:   lsr a
        bcc pa_5
        bit $00
        nop
pa_5:   tax
        beq pa_7
pa_6:   bit $00
        dex
        bne pa_6
        nop
pa_7:   rts
nothing: rts            ; `jsr nothing` takes 12 cycles and leaves everything as it is

; Checksums of what the PPU keeps, with rendering off: each byte is folded into a sum that turns by a bit before, so none
; is forgotten. OAM: its first half comes back in Y, the other in A.
oam_sum:
        ldx #0
        txa
os1:    stx $2003
        cmp #$80
        rol a
        eor $2004
        inx
        bpl os1
        tay
        lda #0
os2:    stx $2003
        cmp #$80
        rol a
        eor $2004
        inx
        bne os2
        rts
; The palettes, in A.
colour_sum:
        ldx #$3F
        ldy #$00
        jsr at_xy
        ldx #32
        lda #0
cs1:    cmp #$80
        rol a
        eor $2007
        dex
        bne cs1
        rts
; Both nametables, in A. Takes 27,000 cycles.
name_sum:
        ldx #$20
        ldy #$00
        jsr at_xy
        bit $2007
        ldy #8
        lda #0
        tax
ns1:    cmp #$80
        rol a
        eor $2007
        inx
        bne ns1
        dey
        bne ns1
        rts
; The next access through $2007 goes to X (high) and Y (low).
at_xy:  bit $2002
        stx $2006
        sty $2006
        rts
        .align 256
done:   jmp ended

reset:  sei
        cld
        ldx #$FF
        txs
        lda #$40
        sta $4017
        lda #0
        sta $4010
        sta $4015
        sta $2000
        sta $2001
        lda single
        bmi clear       ; the simulated chips are awake already
w1:     bit $2002
        bpl w1
w2:     bit $2002
        bpl w2
clear:  lda #0
        tax
c1:     sta $00,x
        sta $0100,x
        sta $0200,x
        sta $0300,x
        sta $0400,x
        sta $0500,x
        sta $0600,x
        sta $0700,x
        inx
        bne c1
        lda #<ignore
        sta nmi_to
        sta irq_to
        lda #>ignore
        sta nmi_to+1
        sta irq_to+1
        lda #$48        ; "HWT"
        sta state
        lda #$57
        sta state+1
        lda #$54
        sta state+2
        lda #1
        sta state+3
        lda single
        bpl many
        lda single+1
        sta offset
        jmp prepare
many:   jsr screen
        ldy #120        ; two seconds to read it
c2:     jsr blank
        dey
        bne c2
        lda #1          ; bank 0 is what the PPU's memory gets
        sta bank

next_bank:
        ldx bank
        cpx banks
        bne nb1
        jmp finish
nb1:    txa
        sta numbers,x
        lda $8000
        sta left
        lda $8001
        sta left+1
        lda #$02
        sta record
        lda #$80
        sta record+1
next_test:
        lda left
        ora left+1
        bne nt1
        inc bank
        jmp next_bank
nt1:    lda left
        bne nt2
        dec left+1
nt2:    dec left
        ldx bank
        txa
        sta numbers,x
        lda record
        sta $00
        lda record+1
        sta $01
        ldy #0
nt3:    lda ($00),y
        ldx fields,y
        sta $0400,x
        iny
        cpy #9
        bne nt3
        ldx group
        inc totals,x
        lda flags
        lsr a
        lsr a
        lsr a
        lsr a
        sta offset
        jmp prepare
fields: .byte $00,$01,$10,$11,$0D,$0E,$1F,$1F,$12

; ---- before a test ----
prepare:
        lda #0
        sta $2000
        sta $2001
        sta $4015
        sta $4010
        lda #$40
        sta $4017
        lda #0
        sta numbers
        ldx #$FF
        txs
        bit $2002
        sta $2006
        sta $2006
        sta $00
        lda #$80
        sta $01
        ldy #0
        ldx #$28        ; the pattern tables and two nametables
pr1:    lda ($00),y
        sta $2007
        iny
        bne pr1
        inc $01
        dex
        bne pr1
        lda #$3F
        sta $2006
        ldx #0
        stx $2006
pr2:    lda $A800,x     ; the palettes
        sta $2007
        inx
        cpx #32
        bne pr2
        ldx #0
pr3:    lda template,x
        sta $00,x
        sta $0100,x
        lda $A900,x     ; OAM
        sta $0200,x
        lda #0
        sta $0300,x
        inx
        bne pr3
        ldx bank
        txa
        sta numbers,x
        jmp sync

; Every wait here is `pause` with a number of cycles that its line explains. A look at $2002 after W cycles comes 3 W dots
; later, and a frame has 89,342 dots with rendering off. "Behind" counts from the first dot in which a look finds the flag.
        .align 256
sync:   bit $2002
sy1:    bit $2002
        bpl sy1         ; the look that ends this was 0 to 20 dots behind
        ldx #1
        stx node
sy2:    ldy node        ; build.py makes these tables (hunt.py): six looks from now it is -2 dots behind
        ldx highs,y
        lda lows,y
        jsr pause
        lda $2002
        asl a
        rol node
        lda node
        cmp #64
        bcc sy2
; Does the next frame leave out a dot? With rendering on, 29,781 cycles later the look is -1 dots behind, or 0 if so.
        lda #$1E
        sta $2001
        lda #<29457
        ldx #>29457
        jsr pause
        lda #0
        sta $2001
        lda $2002
        asl a
        rol skips
; Does the sprite DMA wait one cycle or two? 29,780 cycles later, or 29,781 if it waits two: 2 dots earlier, or 1 later.
        lda #2
        sta $4014
        lda #<28957
        ldx #>28957
        jsr pause
        lda $2002
        asl a
        rol halves
; If the frame left out a dot: 29,780 cycles more, with rendering on. The frame after the next one is of this kind too,
; so that is a dot less, and now all ways are at one dot, and the next frame is one that doesn't leave out any.
        lda skips
        and #1
        beq sy3
        lda #$1E
        sta $2001
        lda #<29477
        ldx #>29477
        jsr pause
        lda #0
        sta $2001
; If the DMA waited two cycles: 59,560 more, with rendering on. That is two frames, of which one leaves out a dot, less
; three dots. The number is even, so the CPU's reads and writes stay as the DMA put them.
sy3:    lda halves
        and #1
        beq sy4
        lda #$1E
        sta $2001
        lda #<59257
        ldx #>59257
        jsr pause
        lda #0
        sta $2001
; Where the test starts: 119,122 cycles are four frames less two dots, and 59,562 are two frames and two dots.
sy4:    lda offset
        lsr a
        bcc sy5
        lda #<59269
        ldx #>59269
        jsr pause
        lda #<59270
        ldx #>59270
        jsr pause
sy5:    lda offset
        and #2
        beq sy6
        lda #<59271
        ldx #>59271
        jsr pause
; A whole frame with rendering, so that no register inside the chip still has something of the test before.
sy6:    bit $2002
        lda #0
        sta $2003
        sta $2005
        sta $2005
        sta $2000
        lda #$1E
        sta $2001
        lda #<29500
        ldx #>29500
        jsr pause
        lda #0
        sta $2001
        sta $2003
        lda #2
        sta $4014
        bit $2002
        lda #$20
        sta $2006
        lda #0
        sta $2006
        lda $2007       ; the read buffer
        lda #0
        sta $2006
        sta $2006
        sta $2005
        sta $2005
        sta $2000
launch: ldx #0
        ldy #0
        clv
        clc
        jmp (target)

; ---- after a test ----
ended:  sei
        cld
        ldx #$FF
        txs
        lda #0
        sta $2001
        sta $2000
        lda #<ignore
        sta nmi_to
        sta irq_to
        lda #>ignore
        sta nmi_to+1
        sta irq_to+1
        lda expect
        sta $00
        lda expect+1
        sta $01
        lda #0
        sta mask
        ldx #0          ; the place
ju1:    ldy count
ju2:    dey
        bmi ju3
        lda ($00),y
        cmp $0300,y
        beq ju2
        bne ju4
ju3:    lda bits,x
        ora mask
        sta mask
        txa             ; one more for this place, in all and in the group
        asl a
        tay
        lda fits,y
        clc
        adc #1
        sta fits,y
        bcc ju5
        lda fits+1,y
        adc #0
        sta fits+1,y
ju5:    lda group
        asl a
        asl a
        sta $02
        txa
        ora $02
        tay
        lda passes,y
        clc
        adc #1
        sta passes,y
ju4:    lda flags
        and #2
        beq ju6         ; one answer for all
        lda $00
        clc
        adc count
        sta $00
        bcc ju6
        inc $01
ju6:    inx
        cpx #4
        bne ju1
; Four bits at result + number / 2.
        lda number+1
        sta $01
        lda number
        lsr $01
        ror a
        sta $00
        lda $01
        clc
        adc #>result
        sta $01
        lda number
        and #1
        beq ju7
        lda mask
        asl a
        asl a
        asl a
        asl a
        sta mask
ju7:    ldy #0
        lda ($00),y
        ora mask
        sta ($00),y
        inc number
        bne ju8
        inc number+1
ju8:    clc
        lda record
        adc #12
        sta record
        bcc ju9
        inc record+1
ju9:    jmp next_test
bits:   .byte 1,2,4,8

; The place that most tests fit is the console's. A test is right if it fits there.
collect:
        lda #0
        sta place
        ldx #2
co1:    lda place
        asl a
        tay
        lda fits,y      ; less than the next one's?
        cmp fits,x
        lda fits+1,y
        sbc fits+1,x
        bcs co2
        txa
        lsr a
        sta place
co2:    inx
        inx
        cpx #8
        bne co1
        lda place
        sta state+8
        asl a
        tay
        sec
        lda number
        sbc fits,y
        sta failed
        lda number+1
        sbc fits+1,y
        sta failed+1
        ldx place
        lda bits,x
        sta mask
        lda #<result    ; four bits for a test become two, from the front on
        sta $00
        sta $02
        lda #>result
        sta $01
        sta $03
        lda #0
        sta $05
        sta $06
co3:    ldy #0
        lda ($00),y
        jsr two
        ldy #1
        lda ($00),y
        jsr two
        ldy #0
        lda $04
        sta ($02),y
        clc
        lda $00
        adc #2
        sta $00
        bcc co4
        inc $01
co4:    inc $02
        bne co5
        inc $03
co5:    lda $01
        cmp #$08
        bne co3
        jsr screen
        lda #0
        sta group
co6:    lda group
        asl a
        asl a
        ora place
        tay
        lda passes,y
        pha
        jsr blank
        pla
        jsr tally
        jsr show
        inc group
        lda group
        cmp groups
        bne co6
        jsr blank
        lda #21
        jsr line
        lda #<where
        ldx #>where
        jsr text
        lda place
        clc
        adc #$31
        sta $2007
        rts

; The two tests in A, as two bits each, come into $04 from above.
two:    ldx #2
tw1:    pha
        and #$0F
        beq tw3         ; nothing fits, or there is no such test
        and mask
        beq tw3
        lda #1
        bne tw4
tw3:    lda $05         ; how many tests came before
        cmp number
        lda $06
        sbc number+1
        lda #0
        bcs tw4
        lda #2
tw4:    lsr a
        ror $04
        lsr a
        ror $04
        inc $05
        bne tw5
        inc $06
tw5:    pla
        lsr a
        lsr a
        lsr a
        lsr a
        dex
        bne tw1
        rts
where:  .byte "CLOCK POSITION ",0

ignore: rti
nmi:    jmp (nmi_to)
irq:    jmp (irq_to)
