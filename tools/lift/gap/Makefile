CC ?= cc
CFLAGS ?= -O3 -Wall -Wextra -Werror=implicit-function-declaration -std=c11
LDFLAGS ?= -lz -lm -pthread

OBJS = lifted.o io.o phi.o phi_check.o members.o abs_rom.o abs_step.o main.o
BIN = lift-gap

.PHONY: all clean

all: $(BIN)

%.o: %.c lifted.h io.h phi.h phi_check.h members.h
	$(CC) $(CFLAGS) -c -o $@ $<

abs_rom.o: ../abs/rom.c ../abs/rom.h
	$(CC) $(CFLAGS) -I../abs -c -o $@ ../abs/rom.c

abs_step.o: ../abs/step.c ../abs/step.h ../abs/state.h ../abs/domain.h ../abs/rom.h ../abs/decode.h
	$(CC) $(CFLAGS) -I../abs -c -o $@ ../abs/step.c

$(BIN): $(OBJS)
	$(CC) $(CFLAGS) -o $@ $(OBJS) $(LDFLAGS)

clean:
	rm -f $(OBJS) $(BIN)
