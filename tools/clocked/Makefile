CC ?= cc
CFLAGS ?= -O3 -Wall -Wextra -std=gnu11
OUT ?= .

all: $(OUT)/ckrun

$(OUT)/ckrun: ckrun.c clocked.c clocked.h
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -DCK_PICTURE -o $@ ckrun.c clocked.c

clean:
	rm -f $(OUT)/ckrun

.PHONY: all clean
