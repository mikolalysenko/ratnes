# Builds the native core of Breaknes (no window, no sound) with the driver beside this file.
#
#     make BREAKNES=<checkout of github.com/emu-russia/breaknes> OUT=<folder>
#
# Everything is written to OUT; the checkout and this folder are only read. See docs/compare-breaknes.md.
ifeq ($(and $(BREAKNES),$(OUT)),)
$(error usage: make BREAKNES=<checkout> OUT=<folder for objects and executables>)
endif

CXX := c++
# The driver reads members that Breaknes keeps private.
CXXFLAGS := -std=c++17 -O3 -flto -D_LINUX -fno-access-control -w
HERE := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))
CORE := $(BREAKNES)/Breaknes/BreaksCore
OBJ := $(OUT)/obj

PARTS := Common/BaseLogicLib Common/BaseBoardLib Common/JsonLib Chips/APUSim Chips/PPUSim \
  Chips/M6502Core Chips/MMC1 CartPcb IO Breaknes/BreaksCore
# The board is linked in one of two forms, and the last file is edited before it compiles.
APART := %/pch.cpp %/dllmain.cpp %/NESBoard.cpp %/SignalDefs.cpp
SRCS := $(filter-out $(APART),$(foreach part,$(PARTS),$(wildcard $(BREAKNES)/$(part)/*.cpp)))
OBJS := $(patsubst $(BREAKNES)/%.cpp,$(OBJ)/%.o,$(SRCS)) $(OBJ)/edited/SignalDefs.o

all: $(OUT)/driver $(OUT)/driver-ungated

$(OUT)/driver: $(OBJ)/driver.o $(OBJS) $(OBJ)/Breaknes/BreaksCore/NESBoard.o
	$(CXX) $(CXXFLAGS) $^ -o $@

# The same core with writes to the PPU let through from M2's rise on, as its pins would.
$(OUT)/driver-ungated: $(OBJ)/driver.o $(OBJS) $(OBJ)/edited/NESBoard.o
	$(CXX) $(CXXFLAGS) $^ -o $@

$(OBJ)/driver.o: $(HERE)driver.cpp
	@mkdir -p $(dir $@)
	$(CXX) $(CXXFLAGS) -I$(CORE) -c $< -o $@

$(OBJ)/edited/%.o: $(OBJ)/edited/%.cpp
	$(CXX) $(CXXFLAGS) -I$(CORE) -c $< -o $@

$(OBJ)/%.o: $(BREAKNES)/%.cpp
	@mkdir -p $(dir $@)
	$(CXX) $(CXXFLAGS) -c $< -o $@

# clang rejects offsetof(T, T::member), which gcc takes: drop the prefix.
$(OBJ)/edited/SignalDefs.cpp: $(CORE)/SignalDefs.cpp
	@mkdir -p $(dir $@)
	perl -0pe 's/offsetof\s*\(\s*([\w:]+)\s*,\s*\1::/offsetof($$1, /g' $< > $@

# The board enables the PPU's data pins for a write only while PHI2 is high: take that gate out, and
# stop if the line isn't there exactly once.
$(OBJ)/edited/NESBoard.cpp: $(CORE)/NESBoard.cpp
	@mkdir -p $(dir $@)
	perl -0pe '$$n = s/= OR\(PPU_nCE, AND\(NOT\(CPU_RnW\), NOT\(apu->GetPHI2\(\)\)\)\);/= PPU_nCE;/g; $$n == 1 or die "PHI2 gate not found once\n"' $< > $@ || { rm -f $@; false; }

.DELETE_ON_ERROR:
.SECONDARY:
.PHONY: all
