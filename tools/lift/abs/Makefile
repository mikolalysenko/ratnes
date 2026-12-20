CC ?= cc
CFLAGS ?= -O3 -Wall -Wextra -std=gnu11
LDFLAGS ?= -lpthread
OUT ?= ../../../build/lift-abs
EXACT_DIR ?= ../exact

ABS_HDRS = domain.h decode.h rom.h state.h step.h cert.h cert_gen.h

.PHONY: all clean

all: $(OUT)/lift_abs $(OUT)/lift_abs_check

$(OUT)/rom.o: rom.c rom.h
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -c -o $@ rom.c

$(OUT)/step.o: step.c $(ABS_HDRS)
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -c -o $@ step.c

$(OUT)/exact_lift.o: $(EXACT_DIR)/lift.c $(EXACT_DIR)/lift.h
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -I$(EXACT_DIR) -c -o $@ $(EXACT_DIR)/lift.c

$(OUT)/cert_gen.o: cert_gen.c $(ABS_HDRS) $(EXACT_DIR)/lift.h
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -I$(EXACT_DIR) -c -o $@ cert_gen.c

$(OUT)/main.o: main.c $(ABS_HDRS) $(EXACT_DIR)/lift.h
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -I$(EXACT_DIR) -c -o $@ main.c

$(OUT)/cert_check.o: cert_check.c domain.h decode.h rom.h state.h step.h cert.h
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -c -o $@ cert_check.c

$(OUT)/lift_abs: $(OUT)/main.o $(OUT)/cert_gen.o $(OUT)/rom.o $(OUT)/step.o $(OUT)/exact_lift.o
	$(CC) $(CFLAGS) -o $@ $^ $(LDFLAGS)

$(OUT)/lift_abs_check: $(OUT)/cert_check.o $(OUT)/rom.o $(OUT)/step.o
	$(CC) $(CFLAGS) -o $@ $^

clean:
	rm -f $(OUT)/rom.o $(OUT)/step.o $(OUT)/exact_lift.o $(OUT)/cert_gen.o \
	      $(OUT)/main.o $(OUT)/cert_check.o $(OUT)/lift_abs $(OUT)/lift_abs_check
