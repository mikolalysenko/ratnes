CC ?= cc
# gnu11, not c11: bfs.c uses clock_gettime, which strict C11 hides on glibc.
CFLAGS ?= -O3 -Wall -Wextra -std=gnu11
LDFLAGS ?= -lz -pthread
OUT ?= .

LIB_OBJS = $(OUT)/lift.o $(OUT)/pad.o $(OUT)/instr.o $(OUT)/bfs.o
BIN = $(OUT)/lift-exact
LIB = $(OUT)/liblift.a

.PHONY: all clean

all: $(LIB) $(BIN)

$(OUT)/%.o: %.c lift.h pad.h instr.h bfs.h
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -c -o $@ $<

$(LIB): $(LIB_OBJS)
	@mkdir -p $(OUT)
	$(AR) rcs $@ $(LIB_OBJS)

$(BIN): $(OUT)/main.o $(LIB)
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -o $@ $(OUT)/main.o $(LIB) $(LDFLAGS)

clean:
	rm -f $(OUT)/*.o $(LIB) $(BIN)
