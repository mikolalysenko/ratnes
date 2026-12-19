# `make check` proves and optimizes. `make dev` and `make fast` skip every
# proof: use them to iterate, never as evidence, and never on untrusted input.
RATTLE ?= ../rattle/rattle
OUT ?= build
BAZEL ?= bazel

.PHONY: all check dev fast test
all: check

check:
	$(BAZEL) build //:ratnes

libs := $(RATTLE)/library
library := core=$(libs)/core/src/lib.rt \
           os=$(libs)/os/src/lib.rt,core \
           access=$(libs)/access/src/lib.rt,core,os \
           heap=$(libs)/heap/src/lib.rt,core,access,os \
           global=$(libs)/global/src/lib.rt,core \
           alloc=$(libs)/alloc/src/lib.rt,core,global \
           std=$(libs)/std/src/lib.rt,core,access,alloc,global,heap,os
build = $(RATTLE)/build/rattle build --unproved $(flags) \
        --library-crates core,os,access,heap,global,alloc,std

fast: flags = -O3 --whole-program
dev fast:
	mkdir -p $(OUT)
	$(build) --crate-name ratnes --output $(OUT)/ratnes-$@ $(library) \
		ratnes=src/main.rt,core,std

# Runs the suite against the unproved build. Set RATNES to test another
# executable, such as the one `make check` leaves in bazel-bin.
RATNES ?= $(abspath $(OUT))/ratnes-dev
test: dev
	RATNES=$(RATNES) python3 -B -m unittest discover -s tests $(TESTFLAGS)
