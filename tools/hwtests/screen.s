; What a person sees: a line for each group with how many of its tests came out right, and at the end the names of
; those that didn't, page by page.

font:   .fill 768,0     ; the signs $20 to $7F, a byte for each of their eight lines

title:  .byte "NES CHIP TESTS",0
wait1:  .byte "RUNNING",0
good:   .byte "ALL RIGHT",0
some:   .byte "WRONG. A BUTTON SHOWS WHICH",0
late:   .byte " (TIME)",0

; Waits for a vertical blank, in which the lines below write.
; https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS
blank:  bit $2002
bl1:    bit $2002
        bpl bl1
        rts

; The place for the next signs: line A, column 2.
line:   ldy #0
        sty $01
        asl a
        asl a
        asl a
        asl a
        rol $01
        asl a
        rol $01
        ora #2
        sta $00
        lda $01
        ora #$20
        bit $2002
        sta $2006
        lda $00
        sta $2006
        rts

; The text at A (low) and X (high), up to a zero.
text:   sta $00
        stx $01
        ldy #0
te1:    lda ($00),y
        beq te2
        sta $2007
        iny
        bne te1
te2:    rts

; A (low) and X (high) as three digits, or 999 if it's more.
digits: ldy #$30
        cpx #4
        bcc di0
        lda #$E7        ; 999
        ldx #3
di0:    cpx #0
        bne di5
di1:    cmp #100
        bcc di2
        sbc #100
        iny
        bne di1
di5:    sec
        sbc #100
        iny
        bcs di0
        dex
        jmp di0
di2:    sty $2007
        ldy #$30
di3:    cmp #10
        bcc di4
        sbc #10
        iny
        bne di3
di4:    sty $2007
        ora #$30
        sta $2007
        rts

show:   lda #0
        sta $2005
        sta $2005
        sta $2000
        lda #$0A        ; the background alone, so sprites from the tests can't be seen
        sta $2001
        rts

; An empty screen, which is off while it is made.
wipe:   jsr blank
        lda #0
        sta $2001
        sta $2000
        lda #$20
        sta $2006
        lda #0
        sta $2006
        ldx #4
        tay
wi1:    sta $2007
        iny
        bne wi1
        dex
        bne wi1
        rts

screen: jsr blank
        lda #0
        sta $2001
        sta $2006       ; the letters
        sta $2006
        ldx #0
        ldy #0
sc0:    sta $2007       ; the signs below $20 are empty
        inx
        bne sc0
        iny
        cpy #2
        bne sc0
        lda #<font
        sta $00
        lda #>font
        sta $01
        ldx #96
sc1:    ldy #0
sc2:    lda ($00),y
        sta $2007
        iny
        cpy #8
        bne sc2
        lda #0
sc3:    sta $2007
        dey
        bne sc3
        lda $00
        clc
        adc #8
        sta $00
        bcc sc4
        inc $01
sc4:    dex
        bne sc1
        jsr wipe
        lda #$3F
        sta $2006
        lda #0
        sta $2006
        ldx #8
sc5:    lda #$0F
        sta $2007
        lda #$30
        sta $2007
        lda #$10
        sta $2007
        sta $2007
        dex
        bne sc5
        lda #2
        jsr line
        lda #<title
        ldx #>title
        jsr text
        ldx #0
sc6:    cpx groups      ; the names of the groups
        beq sc7
        stx $02
        txa
        clc
        adc #4
        jsr line
        lda $02
        jsr group_name
        ldx $02
        inx
        bne sc6
sc7:    jsr blank
        jmp show

; Writes the name of group A.
group_name:
        asl a
        tax
        lda group_at,x
        pha
        lda group_at+1,x
        tax
        pla
        jmp text

; A of the tests of `group` were right, of `totals` that there are.
tally:  pha
        lda group
        clc
        adc #4
        jsr line
        lda $00
        clc
        adc #20
        tax
        lda $01
        ora #$20
        sta $2006
        stx $2006
        pla
        ldx #0
        jsr digits
        lda #$2F
        sta $2007
        ldx group
        lda totals,x
        ldx #0
        jmp digits

; The runner's `collect` puts two bits for each test at `result` and what is wrong into `failed`, and leaves a screen.
finish: jsr collect
        lda failed
        sta state+4
        lda failed+1
        sta state+5
        lda number
        sta state+6
        lda number+1
        sta state+7
        lda #2
        sta state+3
        jsr blank
        lda #22
        jsr line
        lda failed
        ora failed+1
        bne fi1
        lda #<good
        ldx #>good
        jsr text
        jsr blank
        jsr show
fi0:    jmp fi0
fi1:    lda failed
        ldx failed+1
        jsr digits
        lda #$20
        sta $2007
        lda #<some
        ldx #>some
        jsr text
        jsr blank
        jsr show

; The names, page by page. A button shows the next.
        jsr button
        lda #first
        sta bank
        lda #0
        sta number
        sta number+1
pages:  jsr wipe
        lda #2
        sta $04         ; the line
pa1:    ldx bank
        cpx banks
        bne pa0
        jmp pa6
pa0:
        txa
        sta numbers,x
        lda $8000
        sta left
        lda $8001
        sta left+1
        lda #$02
        sta record
        lda #$80
        sta record+1
pa2:    lda left
        ora left+1
        bne pa3
        inc bank
        jmp pa1
pa3:    lda left
        bne pa4
        dec left+1
pa4:    dec left
        jsr verdict_of
        cmp #2
        bcc pa5
        sta $05
        lda $04
        jsr line
        lda record
        sta $02
        lda record+1
        sta $03
        ldy #10
        lda ($02),y
        tax
        dey
        lda ($02),y
        jsr text
        lda $05
        cmp #3
        bne pa7
        lda #<late
        ldx #>late
        jsr text
pa7:    inc $04
        lda $04
        cmp #28
        bne pa5
        lda bank        ; the page is full
        pha
        jsr blank
        jsr show
        jsr button
        jsr wipe
        lda #2
        sta $04
        pla
        sta bank
pa5:    clc
        lda record
        adc #12
        sta record
        bcc pa8
        inc record+1
pa8:    inc number
        bne pa2
        inc number+1
        jmp pa2
pa6:    jsr blank
        jsr show
fi2:    jmp fi2

; What `result` has for the test `number`.
verdict_of:
        lda number+1
        sta $07
        lda number
        lsr $07
        ror a
        lsr $07
        ror a
        sta $06
        clc
        lda $07
        adc #>result
        sta $07
        lda number
        and #3
        tax
        ldy #0
        lda ($06),y
ve1:    dex
        bmi ve2
        lsr a
        lsr a
        jmp ve1
ve2:    and #3
        rts

; Waits until no button is down, and then until one is.
; https://www.nesdev.org/wiki/Controller_reading_code
button: jsr pads
        bne button
bu1:    jsr pads
        beq bu1
        rts
pads:   jsr blank
        ldx #1
        stx $4016
        dex
        stx $4016
        ldy #8
        lda #0
        sta $06
pa9:    lda $4016
        and #3
        ora $06
        sta $06
        dey
        bne pa9
        lda $06
        rts
