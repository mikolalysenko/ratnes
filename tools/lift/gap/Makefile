CC ?= cc
CFLAGS ?= -O3 -Wall -Wextra -Werror=implicit-function-declaration -std=c11
LDFLAGS ?= -lz -lm -pthread

OBJS = lifted.o io.o phi.o phi_check.o main.o
BIN = lift-gap

.PHONY: all clean

all: $(BIN)

%.o: %.c lifted.h io.h phi.h phi_check.h
	$(CC) $(CFLAGS) -c -o $@ $<

$(BIN): $(OBJS)
	$(CC) $(CFLAGS) -o $@ $(OBJS) $(LDFLAGS)

clean:
	rm -f $(OBJS) $(BIN)
