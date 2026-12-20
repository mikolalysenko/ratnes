CC ?= cc
# gnu11, not c11: glibc hides clock_gettime and CLOCK_MONOTONIC under strict c11.
CFLAGS ?= -O3 -Wall -Wextra -std=gnu11 -I../exact -I../gap
LDFLAGS ?= -lz -pthread
OUT ?= .

EXACT_DIR = ../exact
GAP_DIR = ../gap

OBJS = $(OUT)/detectors.o $(OUT)/safety.o $(OUT)/novelty.o $(OUT)/novel_driver.o $(OUT)/main.o
EXT_OBJS = $(OUT)/exact_lift.o $(OUT)/exact_pad.o $(OUT)/gap_lifted.o
BIN = $(OUT)/lift-attack

.PHONY: all clean

all: $(BIN)

$(OUT)/exact_lift.o: $(EXACT_DIR)/lift.c $(EXACT_DIR)/lift.h
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -c -o $@ $<

$(OUT)/exact_pad.o: $(EXACT_DIR)/pad.c $(EXACT_DIR)/pad.h $(EXACT_DIR)/lift.h
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -c -o $@ $<

$(OUT)/gap_lifted.o: $(GAP_DIR)/lifted.c $(GAP_DIR)/lifted.h
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -c -o $@ $<

$(OUT)/safety.o: safety.c safety.h $(EXACT_DIR)/lift.h
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -c -o $@ $<

$(OUT)/detectors.o: detectors.c detectors.h safety.h $(EXACT_DIR)/lift.h $(GAP_DIR)/lifted.h
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -c -o $@ $<

$(OUT)/novelty.o: novelty.c novelty.h safety.h $(EXACT_DIR)/lift.h
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -c -o $@ $<

$(OUT)/novel_driver.o: novel_driver.c novel_driver.h novelty.h detectors.h $(EXACT_DIR)/lift.h $(EXACT_DIR)/pad.h
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -c -o $@ $<

$(OUT)/main.o: main.c detectors.h safety.h novel_driver.h $(EXACT_DIR)/lift.h $(EXACT_DIR)/pad.h $(GAP_DIR)/lifted.h
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -c -o $@ $<

$(BIN): $(OBJS) $(EXT_OBJS)
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) -o $@ $(OBJS) $(EXT_OBJS) $(LDFLAGS)

clean:
	rm -f $(OBJS) $(EXT_OBJS) $(BIN)
