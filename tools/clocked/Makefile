CC ?= cc
CFLAGS ?= -O3 -Wall -Wextra -std=gnu11
OUT ?= .

all: $(OUT)/ckrun

$(OUT)/ckrun: ckrun.c clocked.c clocked.h
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -o $@ ckrun.c clocked.c

clean:
	rm -f $(OUT)/ckrun

.PHONY: all clean
