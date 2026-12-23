CC ?= cc
CFLAGS ?= -O3 -Wall -Wextra -std=gnu11
OUT ?= .

all: $(OUT)/banked

$(OUT)/banked: main.c banked.c banked.h
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -o $@ main.c banked.c

clean:
	rm -f $(OUT)/banked

.PHONY: all clean
