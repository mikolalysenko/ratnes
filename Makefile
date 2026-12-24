# `make check` proves and optimizes. `make dev` and `make fast` skip every
# proof: use them to iterate, never as evidence, and never on untrusted input.
RATTLE ?= ../rattle/rattle
OUT ?= build
BAZEL ?= bazel

.PHONY: all check dev fast test matrix coin games racecheck cpucheck cartcheck ppucheck apucheck statecheck liftcheck
all: check

check:
	$(BAZEL) build //:ratnes //crates/lift //tools/cpucheck //tools/cartcheck //tools/ppucheck //tools/apucheck //tools/statecheck //tools/liftcheck

libs := $(RATTLE)/library
library := core=$(libs)/core/src/lib.rt \
           os=$(libs)/os/src/lib.rt,core \
           access=$(libs)/access/src/lib.rt,core,os \
           heap=$(libs)/heap/src/lib.rt,core,access,os \
           global=$(libs)/global/src/lib.rt,core \
           alloc=$(libs)/alloc/src/lib.rt,core,global \
           std=$(libs)/std/src/lib.rt,core,access,alloc,global,heap,os
COMPILER = $(RATTLE)/build/rattle
build = $(COMPILER) build --unproved $(flags) \
        --library-crates core,os,access,heap,global,alloc,std

# The machine's crates, each with the crates it depends on. Keep this in step
# with the BUILD.bazel files.
crates := cart=crates/cart/src/lib.rt,core,std \
          cpu=crates/cpu/src/lib.rt,core,std \
          ppu=crates/ppu/src/lib.rt,core,std,cart \
          apu=crates/apu/src/lib.rt,core,std \
          nes=crates/nes/src/lib.rt,core,std,cart,cpu,ppu,apu \
          quick=crates/quick/src/lib.rt,core,std,cart,cpu,ppu,apu,nes \
          movie=crates/movie/src/lib.rt,core,std \
          search=crates/search/src/lib.rt,core,std \
          exact=crates/exact/src/lib.rt,core,std,cart,cpu,ppu,apu,nes,search \
          lift=crates/lift/src/lib.rt,core,std,cart,cpu,ppu,apu,nes,movie

# What ran when the emulator was last measured. O3 inlines, spills and orders blocks by it, and no
# theorem depends on it. `PROFILE=` builds without. tools/profile/README.md says how to remake it.
PROFILE = tools/profile/ratnes.txt
o3 = -O3 --whole-program $(if $(PROFILE),--profile $(PROFILE))

fast: flags = $(o3)
dev fast:
	mkdir -p $(OUT)
	$(build) --crate-name ratnes --output $(OUT)/ratnes-$@ $(library) $(crates) \
		ratnes=src/main.rt,core,std,apu,cart,nes,quick,movie,search,exact

# The harnesses that tests drive: see each one's first lines under tools.
cpucheck:
	mkdir -p $(OUT)
	$(build) --crate-name cpucheck --output $(OUT)/cpucheck $(library) $(crates) \
		cpucheck=tools/cpucheck/src/main.rt,core,std,cpu

cartcheck:
	mkdir -p $(OUT)
	$(build) --crate-name cartcheck --output $(OUT)/cartcheck $(library) $(crates) \
		cartcheck=tools/cartcheck/src/main.rt,core,std,cart

ppucheck:
	mkdir -p $(OUT)
	$(build) --crate-name ppucheck --output $(OUT)/ppucheck $(library) $(crates) \
		ppucheck=tools/ppucheck/src/main.rt,core,std,cart,ppu

apucheck:
	mkdir -p $(OUT)
	$(build) --crate-name apucheck --output $(OUT)/apucheck $(library) $(crates) \
		apucheck=tools/apucheck/src/main.rt,core,std,apu

statecheck:
	mkdir -p $(OUT)
	$(build) --crate-name statecheck --output $(OUT)/statecheck $(library) $(crates) \
		statecheck=tools/statecheck/src/main.rt,core,std,cart,nes,search

racecheck: flags = $(o3)
racecheck:
	mkdir -p $(OUT)
	$(build) --crate-name racecheck --output $(OUT)/racecheck $(library) $(crates) \
		racecheck=tools/racecheck/src/main.rt,core,std,cart,nes,quick

liftcheck:
	mkdir -p $(OUT)
	$(build) --crate-name liftcheck --output $(OUT)/liftcheck $(library) $(crates) \
		liftcheck=tools/liftcheck/src/main.rt,core,std,cart,lift,movie

# Runs the suite against the unproved build. Set RATNES and the five *CHECK
# variables to test other executables, such as the ones `make check` leaves
# in bazel-bin. Tests that need fetched test ROMs (tools/fetch-test-roms.sh)
# look in RATNES_ROMS and skip without it, unless RATNES_REQUIRE_ROMS is set.
# BLARGG=apu_test,cpu_reset limits the test ROMs to those suites, and
# TESTFLAGS='-k test_ppu' limits the tests, for a quick check of one part. The
# tests run in several processes: TESTFLAGS='-j 1' has them run one by one, and
# -v prints each one's result (tools/test_parallel.py).
RATNES ?= $(abspath $(OUT))/ratnes-dev
CPUCHECK ?= $(abspath $(OUT))/cpucheck
CARTCHECK ?= $(abspath $(OUT))/cartcheck
PPUCHECK ?= $(abspath $(OUT))/ppucheck
APUCHECK ?= $(abspath $(OUT))/apucheck
STATECHECK ?= $(abspath $(OUT))/statecheck
LIFTCHECK ?= $(abspath $(OUT))/liftcheck
test: dev cpucheck cartcheck ppucheck apucheck statecheck liftcheck
	RATNES=$(RATNES) CPUCHECK=$(CPUCHECK) CARTCHECK=$(CARTCHECK) \
		PPUCHECK=$(PPUCHECK) APUCHECK=$(APUCHECK) STATECHECK=$(STATECHECK) \
		LIFTCHECK=$(LIFTCHECK) \
		RATNES_BLARGG_ONLY=$(BLARGG) \
		python3 -B tools/test_parallel.py $(TESTFLAGS)

# Runs every test ROM (or, with BLARGG=suite,suite, only those suites) and
# leaves the outcomes in $(OUT)/expected, from where tools/matrix.sh copies
# them into tests/expected.
matrix: fast
	mkdir -p $(OUT)/expected
	RATNES=$(OUT)/ratnes-fast python3 -B tests/blargg_matrix.py --write \
		--expected $(OUT)/expected/blargg.txt --screen $(OUT)/expected/screen.txt \
		--dump-json $(OUT)/expected/matrix.json $(if $(BLARGG),--only $(BLARGG))
	RATNES=$(OUT)/ratnes-fast python3 -B tests/host_screen.py --write \
		--expected $(OUT)/expected/onscreen.txt $(if $(BLARGG),--only $(BLARGG))
	$(if $(BLARGG),cp tests/expected/accuracycoin.txt $(OUT)/expected/accuracycoin.txt, \
		RATNES=$(OUT)/ratnes-fast python3 -B tests/accuracycoin_matrix.py --write \
		--expected $(OUT)/expected/accuracycoin.txt)

# AccuracyCoin alone, for tools/matrix.sh accuracycoin.
coin: fast
	mkdir -p $(OUT)/expected
	RATNES=$(OUT)/ratnes-fast python3 -B tests/accuracycoin_matrix.py --write \
		--expected $(OUT)/expected/accuracycoin.txt

# Replays whole games from movies. It needs ROMs and movies that are not in
# this repository (RATNES_GAMES names their folder) and skips without them.
games: fast
	RATNES=$(abspath $(OUT))/ratnes-fast python3 -B -m unittest discover -s tests -p 'games_*.py' $(TESTFLAGS)
