CC ?= cc
CFLAGS ?= -O3 -Wall -Wextra -std=gnu11
OUT ?= .

all: $(OUT)/banked $(OUT)/layers $(OUT)/walk

$(OUT)/banked: main.c banked.c banked.h fast.inc
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -o $@ main.c banked.c

$(OUT)/layers: layers.c keys.h banked.c banked.h fast.inc
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -o $@ layers.c banked.c

$(OUT)/walk: walk.c keys.h banked.c banked.h fast.inc
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -o $@ walk.c banked.c

clean:
	rm -f $(OUT)/banked $(OUT)/layers $(OUT)/walk

.PHONY: all clean
