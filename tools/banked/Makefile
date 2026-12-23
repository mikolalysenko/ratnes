CC ?= cc
CFLAGS ?= -O3 -Wall -Wextra -std=gnu11
OUT ?= .
# CODE=FILE.inc: what translate.py made of the game's program, built into all the tools (trans.inc)
CODE ?=
ifneq ($(CODE),)
FLAGS = $(CFLAGS) -DBK_TRANSLATED='"$(abspath $(CODE))"'
else
FLAGS = $(CFLAGS)
endif
CORE = banked.c banked.h fast.inc trans.inc $(CODE)

all: $(OUT)/banked $(OUT)/layers $(OUT)/walk

$(OUT)/banked: main.c $(CORE)
	@mkdir -p $(OUT)
	$(CC) $(FLAGS) -o $@ main.c banked.c

$(OUT)/layers: layers.c keys.h $(CORE)
	@mkdir -p $(OUT)
	$(CC) $(FLAGS) -o $@ layers.c banked.c

$(OUT)/walk: walk.c keys.h $(CORE)
	@mkdir -p $(OUT)
	$(CC) $(FLAGS) -o $@ walk.c banked.c

clean:
	rm -f $(OUT)/banked $(OUT)/layers $(OUT)/walk

.PHONY: all clean
