CC ?= cc
CFLAGS ?= -O3 -Wall -Wextra -Werror -std=c11
LDFLAGS ?= -lpthread

COMMON_SRCS = rom.c step.c
COMMON_HDRS = domain.h decode.h rom.h state.h step.h

all: lift_abs

lift_abs: main.c $(COMMON_SRCS) $(COMMON_HDRS)
	$(CC) $(CFLAGS) -o $@ main.c $(COMMON_SRCS) $(LDFLAGS)

clean:
	rm -f lift_abs lift_abs_check *.o

.PHONY: all clean
