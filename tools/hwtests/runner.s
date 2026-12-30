; The part of the test ROM that stays at $C000-$FFFF: it brings the chips to a known state, runs a test
; from the bank at $8000, and compares what the test left with what the table says.
;
; A test starts with the CPU, the APU and the DMC in one state, the same on each run and in each bank:
; the DMC silent and its output unit's next turn a known number of cycles away, the frame counter reset a
; known number of cycles ago. It leaves up to 32 bytes at $0300, jumps to `done`, and may use any RAM but
; $0400-$05FF. How many cycles it took is a result as well: the flag of the frame counter rises 29,828 cycles
; after its reset, so `done` waits for that moment less what the test should have taken, and looks.
; A look one cycle earlier must find the flag clear.
; https://www.nesdev.org/wiki/APU_Frame_Counter

; What the runner keeps.
target  = $0400         ; where the test is
wait_lo = $0402         ; cycles from `done` to the look at the flag
wait_hi = $0403
early   = $0404         ; 1 on the run that looks a cycle early
looked  = $0405         ; $4015 at the look
record  = $0406         ; the test's record in the bank
bank    = $0408
left    = $0409         ; tests left in the bank, and its high byte
number  = $040B         ; the test's number in the whole ROM
count   = $040D         ; how many bytes it leaves
flags   = $040E         ; of the record: 1 if its time counts
bad     = $040F         ; 1 if a byte is wrong, 2 if the time is, 3 for both
expect  = $0410
group   = $0412
failed  = $0413         ; how many tests failed, two bytes
nmi_to  = $0418         ; where interrupts go; a test may change them
irq_to  = $041A
passes  = $0420         ; for each group, how many tests passed, and from $0430 on how many there are
totals  = $0430
state   = $0440         ; the block that programs read: "HWT", 1 while running and 2 at the end, failed, number
pack    = $0415         ; the results of four tests, on their way to the cartridge's character RAM at $1000
kept    = $0416         ; their place there, two bytes
first   = 0             ; the bank of the first test
result  = $0500         ; at the end, for each test two bits: 0 not run, 1 right, 2 wrong, 3 wrong in time only

        .org $C000
; Samples, and pages for the tests to read. `build.py` fills them with fixed numbers.
        .fill $1F00,0
template:
        .fill $100,0
; The letters, the texts and the screen: screen.s.
        .include screen

        .org $F000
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
        bmi clear       ; the simulated chip has no PPU to wait for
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
        bmi alone
        jsr screen
        jmp next_bank

; For the simulated chip: one test, whose address is at `alone_at`, and no look at the clock.
alone:  lda alone_at
        sta target
        lda alone_at+1
        sta target+1
        lda #1
        sta wait_hi
        jmp prepare

next_bank:
        ldx bank
        cpx banks
        bne nb1
        jmp finish
nb1:    txa
        sta numbers,x   ; a UNROM board wants the number that the ROM drives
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
        lda record
        sta $00
        lda record+1
        sta $01
        ldy #0
        lda ($00),y
        sta target
        iny
        lda ($00),y
        sta target+1
        iny
        lda ($00),y
        sta expect
        iny
        lda ($00),y
        sta expect+1
        iny
        lda ($00),y
        sta count
        iny
        lda ($00),y
        sta flags
        iny
        lda ($00),y
        sta wait_lo
        iny
        lda ($00),y
        sta wait_hi
        iny
        lda ($00),y
        sta group
        tax
        inc totals,x
        lda #0
        sta bad
        lda flags
        and #1
        sta early
        beq prepare
        jsr sooner

; ---- one run ----
prepare:
        ldx #$FF
        txs
        lda #0
        sta $4015
        sta $4010
        lda #$40
        sta $4017
        ldx #0
p2:     lda template,x  ; the zero page, and the same in the stack, at $0200, $0600 and $0700
        sta $00,x
        sta $0100,x
        sta $0200,x
        sta $0600,x
        sta $0700,x
        lda #0
        sta $0300,x
        inx
        bne p2
        jmp sync

        .align 256
; Finds the cycle in which the DMC's output unit asks for a byte. At rate $F that is each 432 cycles.
; https://www.nesdev.org/wiki/APU_DMC
sync:   lda #$0F
        sta $4010
        lda #$FF
        sta $4012
        lda #0
        sta $4013
        sta $4015
        ldx #4          ; let what plays run out
        ldy #0
s0:     dey
        bne s0
        dex
        bne s0
        lda #$10
        sta $4015       ; the first byte goes on into the output unit at its next turn
s1:     bit $4015       ; Z when no byte is left to fetch
        bne s1
        sta $4015
s2:     bit $4015
        bne s2
        sta $4015
s3:     bit $4015       ; the output unit asked for a byte 0 to 10 cycles ago
        bne s3
        nop             ; so that the first look comes after the fetch
        nop
        nop
; Each turn of this loop takes 431 cycles with the fetch in it, so it looks a cycle earlier each time.
s4:     sta $4015
        ldx #82
s5:     dex
        bne s5
        nop
        bit $10
        bit $4015
        beq s4          ; the fetch was before the look
        lda #0
        sta $4015
        sta $4017       ; the frame counter starts, and its flag may rise
        bit $4015
launch: ldx #0          ; `chip.c` begins its record here
        ldy #0
        clv
        clc
        jmp (target)

; ---- after a test ----
        .align 256
done:   sei
        cld
        lda #0
        sta $4015       ; no DMA may come between here and the look
        nop
        nop
        nop
        nop
timed:  ldx wait_hi     ; from here to the look: 256 * wait_hi + wait_lo cycles and a constant
d1:     ldy #50
d2:     dey
        bne d2
        dex
        bne d1
        lda wait_lo
        lsr a
        bcs d3          ; a cycle more if the bit is set
d3:     lsr a
        bcc d4
        bit $00
d4:     lsr a
        bcc d5
        bit $00
        nop
d5:     tax
        beq d7
d6:     bit $00
        dex
        bne d6
        nop
d7:     lda $4015
look:   sta looked
        ldx #$FF
        txs
        lda #<ignore
        sta nmi_to
        sta irq_to
        lda #>ignore
        sta nmi_to+1
        sta irq_to+1
        lda single
        bpl judge
        lda looked
        sta $0300
stop:   jmp stop        ; the simulated chip is done

judge:  lda flags
        and #1
        beq bytes
        lda looked      ; the flag must be clear on the early look and set on the other
        and #$40
        beq j1
        lda #1
j1:     cmp early
        bne bytes       ; they differ when all is well
        lda bad
        ora #2
        sta bad
bytes:  lda expect
        sta $00
        lda expect+1
        sta $01
        ldy count
b1:     dey
        bmi b2
        lda ($00),y
        cmp $0300,y
        beq b1
        lda bad
        ora #1
        sta bad
b2:     lda early
        beq verdict
        dec early       ; once more, with the look in the right cycle
        jsr later
        jmp prepare

verdict:
        lda bad
        bne v1
        ldx group
        inc passes,x
        ldy #1
        bne v3
v1:     inc failed
        bne v2
        inc failed+1
v2:     ldy #2
        lsr a
        bcs v3
        iny             ; only the time
v3:     lda number+1    ; its place is number >> 2
        sta kept+1
        lda number
        lsr kept+1
        ror a
        lsr kept+1
        ror a
        sta kept
        lda number
        and #3
        tax
        bne v3a
        stx pack
v3a:    tya
v4:     dex
        bmi v5
        asl a
        asl a
        bne v4
v5:     ora pack
        sta pack
        inc number
        bne v6
        inc number+1
v6:     clc
        lda record
        adc #12
        sta record
        bcc v7
        inc record+1
v7:     jsr progress
        jmp next_test

sooner: lda wait_lo
        bne so1
        dec wait_hi
so1:    dec wait_lo
        rts
later:  inc wait_lo
        bne la1
        inc wait_hi
la1:    rts

; The line of the group whose test just ran, and the results of the last four tests.
progress:
        lda single
        bne pr1
        jsr blank
        ldx group
        lda passes,x
        jsr tally
        lda kept+1
        ora #$10
        sta $2006
        lda kept
        sta $2006
        lda pack
        sta $2007
        jmp show
pr1:    rts

; The tests are done with the RAM, so the results can go there.
collect:
        jsr blank
        lda #0
        sta $2001
        ldx #$10
        stx $2006
        sta $2006
        tay
        sty $00
        lda #>result
        sta $01
        lda $2007
co1:    lda $2007
        sta ($00),y
        iny
        bne co1
        inc $01
        lda $01
        cmp #8
        bne co1
        rts

ignore: rti

; Two checksums of the zero page, $0200, $0600 and $0700, for programs that may have changed any of it: in A one that
; turns by a bit for each byte, and in Y a plain sum. Neither forgets a byte.
fold:   ldx #0
        txa
fo1:    clc
        adc $0000,x
        clc
        adc $0200,x
        clc
        adc $0600,x
        clc
        adc $0700,x
        inx
        bne fo1
        tay
        txa
fo2:    cmp #$80        ; the bit that falls out comes in again
        rol a
        eor $0000,x
        cmp #$80
        rol a
        eor $0200,x
        cmp #$80
        rol a
        eor $0600,x
        cmp #$80
        rol a
        eor $0700,x
        inx
        bne fo2
        rts
nothing: rts            ; `jsr nothing` takes 12 cycles and leaves everything as it is

; Takes 292 + A + 256 * X cycles with the `jsr` and the loads of A and X. case.pause() calls it.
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
nmi:    jmp (nmi_to)
irq:    jmp (irq_to)
