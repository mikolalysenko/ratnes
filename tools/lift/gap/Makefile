CC ?= cc
CFLAGS ?= -O3 -Wall -Wextra -std=c11
LDFLAGS ?= -lz -pthread

OBJS = lifted.o io.o main.o
BIN = lift-gap

.PHONY: all clean

all: $(BIN)

%.o: %.c lifted.h io.h
	$(CC) $(CFLAGS) -c -o $@ $<

$(BIN): $(OBJS)
	$(CC) $(CFLAGS) -o $@ $(OBJS) $(LDFLAGS)

clean:
	rm -f $(OBJS) $(BIN)
