// Runs an iNES image on the native core of Breaknes (https://github.com/emu-russia/breaknes, CC0)
// without a window, and prints what the chips do. measure.py starts it; docs/compare-breaknes.md
// explains the figures.
//
//     driver ROM --db DIR --steps N [--sweep FIRST LAST STEP] [options]
//
//   --db DIR              the checkout's Nescartdb folder, which describes the cartridge boards
//   --steps N             how long to run: one step is Board::Step(), half a master clock
//   --sweep A B S         run once for each length of the PPU's reset, in steps, from A to B
//   --trace A B           print the chips' state after each of the steps A to B
//   --every N             print the console's RAM and the first screen page every N steps
//   --start A B           hold the Start button of a pad in port 1 from step A to step B
//   --poke S ADDR VALUE   write a byte of the console's RAM at step S (may be repeated)
//   --switch-offs         watch OAM each time the picture goes off, and count the dots that hits
//
// Each run ends with a line of the console's RAM.
#include "pch.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

using namespace BaseLogic;

extern Breaknes::Board* board;

// The CPU's reset lasts this many steps in every run, so that a program's cycles always begin at the
// same steps (measure.py, `cycle_step`). Breaknes itself holds it for 6400000.
static const int CPU_RESET = 64;

struct Poke { long step; int addr, value; };

struct Options {
    std::string rom, db;
    long first = 64, last = 64, stride = 2, steps = 0;
    long trace_from = -1, trace_to = -1, every = 0, start_down = -1, start_up = -1;
    bool switch_offs = false;
    std::vector<Poke> pokes;
};

static int bit(TriState t) { return t == TriState::One ? 1 : t == TriState::Zero ? 0 : 9; }

static const char* TRACE_HEADER =
    "trace,D,step,PHI2,M2,addr,rnw,bus,dbe,PCLK,H,V,vblank,hit,overflow,nmi,oam_buffer,oam_addr,"
    "ctrl0,ctrl1,nt,tv,th,fh,v,black,blank,raw";

static int address_v(PPUSim::PPU& ppu) {
    auto& w = ppu.wire;
    int v = 0;
    for (int n = 0; n < 5; n++) {
        v |= (w.THO[n] == TriState::One) << n;
        v |= (w.TVO[n] == TriState::One) << (5 + n);
    }
    v |= (w.NTHOut == TriState::One) << 10 | (w.NTVOut == TriState::One) << 11;
    for (int n = 0; n < 3; n++) v |= (w.FVO[n] == TriState::One) << (12 + n);
    return v;
}

static void trace(Breaknes::NESBoard* b, long reset, long step) {
    auto& ppu = *b->ppu;
    PPUSim::PPU_Registers regs{};
    ppu.GetDebugInfo_Regs(regs);
    printf("trace,%ld,%ld,%d,%d,%04X,%d,%02X,%d,", reset, step, bit(b->apu->wire.PHI2), bit(b->M2),
        b->addr_bus, bit(b->CPU_RnW), b->data_bus, bit(ppu.wire.n_DBE));
    printf("%d,%d,%d,%d,%d,%d,%d,", bit(ppu.wire.PCLK), (int)ppu.GetHCounter(), (int)ppu.GetVCounter(),
        bit(ppu.hv_fsm->INT_FF.get()), bit(ppu.mux->StrikeFF.get()),
        bit(ppu.eval->SPR_OV_REG_FF.get()), bit(b->nNMI));
    printf("%02X,%02X,%02X,%02X,%d%d,%02X,%02X,%d,%04X,%d,%d,%03X\n", regs.OAMBuffer, regs.MainOAMCounter,
        regs.CTRL0, regs.CTRL1, (int)regs.SCC_NTV, (int)regs.SCC_NTH, regs.SCC_TV, regs.SCC_TH,
        (int)regs.SCC_FH, address_v(ppu), bit(ppu.wire.BLACK), bit(ppu.fsm.BLNK),
        (int)b->vidSamples[0].RAW.raw);
}

static void print_ram(Breaknes::NESBoard* b, long reset, long step) {
    printf("ram,%ld,%ld,", reset, step);
    for (int a = 0; a < 0x800; a++) printf("%02X", b->ReadWRAM((uint16_t)a));
    printf("\n");
}

static void print_screen(Breaknes::NESBoard* b, long reset, long step) {
    printf("screen,%ld,%ld,", reset, step);
    for (int a = 0; a < 0x3C0; a++) printf("%02X", b->vram->Dbg_ReadByte((uint16_t)a));
    printf("\n");
    fflush(stdout);
}

// Compares OAM with what it was when the picture came on, and counts the dots at which it went off.
struct SwitchOffs {
    int before = -1;
    long count = 0, changed_at = -1;
    std::vector<uint8_t> oam;
    std::vector<bool> open = std::vector<bool>(341), shut = std::vector<bool>(341);

    void step(PPUSim::PPU& ppu, long now) {
        int black = bit(ppu.wire.BLACK);
        size_t h = ppu.GetHCounter();
        if (black == 0 && before == 1 && oam.empty())
            for (int i = 0; i < 256; i++) oam.push_back(ppu.Dbg_OAMReadByte(i));
        if (black == 1 && before == 0 && ppu.GetVCounter() < 240 && h < 341) {
            count++;
            // OAM's rows are precharged while PCLK is high, and one of them is open while it is low.
            (bit(ppu.wire.PCLK) ? shut : open)[h] = true;
        }
        if (!oam.empty() && changed_at < 0 && now % 24 == 0)
            for (int i = 0; i < 256; i++)
                if (ppu.Dbg_OAMReadByte(i) != oam[i]) { changed_at = now; break; }
        before = black;
    }

    void print(long reset) {
        int o = 0, s = 0;
        for (int h = 0; h < 341; h++) { o += open[h]; s += shut[h]; }
        printf("switch-offs,%ld,%ld,%d,%d,%ld\n", reset, count, o, s, changed_at);
    }
};

static void run(const Options& o, long reset, std::vector<uint8_t> image) {
    CreateBoard((char*)"NES-CPU-07", (char*)"RP2A03G", (char*)"RP2C02G", (char*)"NES");
    SetNescartdbDir((char*)o.db.c_str());
    if (int refused = InsertCartridge(image.data(), image.size())) {
        fprintf(stderr, "Breaknes refuses the cartridge: %d\n", refused);
        exit(2);
    }
    auto* b = (Breaknes::NESBoard*)board;
    board->SetRAWColorMode(true);
    b->Reset();
    b->resetHalfClkCounter_CPU = CPU_RESET;
    b->resetHalfClkCounter_PPU = (int)reset;
    int pad = -1;
    if (o.start_down >= 0) {
        pad = b->io->CreateInstance(IO::DeviceID::NESController);
        b->io->Attach(0, pad);
    }
    SwitchOffs offs;
    for (long s = 0; s < o.steps; s++) {
        if (pad >= 0 && (s == o.start_down || s == o.start_up))
            b->io->SetState(pad, (size_t)IO::NESControllerState::Start, s == o.start_down);
        for (auto& p : o.pokes)
            if (p.step == s) b->wram->Dbg_WriteByte((size_t)p.addr, (uint8_t)p.value);
        if (o.every && s && s % o.every == 0) { print_ram(b, reset, s); print_screen(b, reset, s); }
        b->Step();
        if (s >= o.trace_from && s <= o.trace_to) trace(b, reset, s);
        if (o.switch_offs) offs.step(*b->ppu, s);
    }
    if (o.switch_offs) offs.print(reset);
    print_ram(b, reset, o.steps);
    DestroyBoard();
}

static std::vector<uint8_t> load(const std::string& path) {
    FILE* f = fopen(path.c_str(), "rb");
    if (!f) { perror(path.c_str()); exit(1); }
    std::vector<uint8_t> image;
    uint8_t part[65536];
    for (size_t n; (n = fread(part, 1, sizeof part, f)) > 0;) image.insert(image.end(), part, part + n);
    fclose(f);
    return image;
}

int main(int argc, char** argv) {
    Options o;
    if (argc < 2) { fprintf(stderr, "driver ROM --db DIR --steps N [options]\n"); return 1; }
    o.rom = argv[1];
    for (int i = 2; i < argc; i++) {
        std::string a = argv[i];
        auto text = [&] { if (++i >= argc) { fprintf(stderr, "%s: value missing\n", a.c_str()); exit(1); } return argv[i]; };
        auto n = [&] { return strtol(text(), nullptr, 0); };
        if (a == "--db") o.db = text();
        else if (a == "--steps") o.steps = n();
        else if (a == "--sweep") { o.first = n(); o.last = n(); o.stride = n(); }
        else if (a == "--trace") { o.trace_from = n(); o.trace_to = n(); }
        else if (a == "--every") o.every = n();
        else if (a == "--start") { o.start_down = n(); o.start_up = n(); }
        else if (a == "--poke") { Poke p; p.step = n(); p.addr = (int)n(); p.value = (int)n(); o.pokes.push_back(p); }
        else if (a == "--switch-offs") o.switch_offs = true;
        else { fprintf(stderr, "unknown option %s\n", a.c_str()); return 1; }
    }
    if (o.trace_from >= 0) puts(TRACE_HEADER);
    auto image = load(o.rom);
    for (long reset = o.first; reset <= o.last; reset += o.stride) { run(o, reset, image); fflush(stdout); }
    return 0;
}
