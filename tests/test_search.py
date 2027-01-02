"""Tests for `ratnes search`, `crates/search` and `crates/exact`.

Uses tiny hand-assembled NROM games built in memory with constant-cycle NMI
logic (for `grid.nes`) so that moves the game treats alike produce
byte-identical `Nes::key`s.
"""
import itertools
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import harness
from cart_helpers import nes2
from test_host import make_rom

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def statecheck(*args, timeout=60):
    return subprocess.run(
        [harness.STATECHECK, *map(str, args)],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def find_rattle_toolchain():
    """Returns `(rattle_bin, library_dir)` if available, else `(None, None)`."""
    rattle_bin = shutil.which("rattle")
    candidates = []
    if os.environ.get("RATTLE"):
        candidates.append(os.environ["RATTLE"])
    candidates.append("/rattle/rattle")
    if rattle_bin:
        candidates.append(os.path.dirname(os.path.dirname(os.path.realpath(rattle_bin))))
    for base in candidates:
        exe = os.path.join(base, "build", "rattle")
        lib = os.path.join(base, "library")
        if os.path.isfile(exe) and os.path.isdir(lib):
            return exe, lib
    return None, None


def compile_driver(exe, libs, name, src, out, *, include_lift=False):
    """Build only in the test sandbox. The driver's assertions are runtime checks."""
    cmd = [
        exe, "build", "--unproved",
        "--library-crates", "core,os,access,heap,global,alloc,std",
        "--crate-name", name,
        "--output", out,
        f"core={libs}/core/src/lib.rt",
        f"os={libs}/os/src/lib.rt,core",
        f"access={libs}/access/src/lib.rt,core,os",
        f"heap={libs}/heap/src/lib.rt,core,access,os",
        f"global={libs}/global/src/lib.rt,core",
        f"alloc={libs}/alloc/src/lib.rt,core,global",
        f"std={libs}/std/src/lib.rt,core,access,alloc,global,heap,os",
        f"cart={ROOT}/crates/cart/src/lib.rt,core,std",
        f"cpu={ROOT}/crates/cpu/src/lib.rt,core,std",
        f"ppu={ROOT}/crates/ppu/src/lib.rt,core,std,cart",
        f"apu={ROOT}/crates/apu/src/lib.rt,core,std",
        f"nes={ROOT}/crates/nes/src/lib.rt,core,std,cart,cpu,ppu,apu",
        f"movie={ROOT}/crates/movie/src/lib.rt,core,std",
        f"hash={ROOT}/crates/hash/src/lib.rt,core,std",
        f"search={ROOT}/crates/search/src/lib.rt,core,std,hash",
        f"exact={ROOT}/crates/exact/src/lib.rt,core,std,cart,cpu,ppu,apu,nes,hash,search",
        f"quick={ROOT}/crates/quick/src/lib.rt,core,std,cart,cpu,ppu,apu,nes",
        f"{name}={src},core,std,hash,search,exact,cart,nes,quick,movie,cpu,ppu,apu",
    ]
    if include_lift:
        cmd.insert(-1, f"lift={ROOT}/crates/lift/src/lib.rt,core,std,cart,cpu,ppu,apu,nes,movie")
        cmd[-1] += ",lift"
    build = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if build.returncode != 0:
        raise AssertionError(f"{name} build failed:\n{build.stdout}\n{build.stderr}")


def observed_search(tmp_dir):
    """Expose search's actual root and supply a false held-path candidate.

    Only the test's temporary copy is changed. A losing move of the right
    length and alphabet must pass the shape checks and fail replay.
    """
    exe, libs = find_rattle_toolchain()
    if exe is None:
        return None
    host = Path(tmp_dir) / "src"
    shutil.copytree(Path(ROOT) / "src", host)
    file = host / "search.rt"
    code = file.read_text(encoding="utf-8")
    start = "    for s in &report.layers {"
    candidate = "let path_moves = inputs(&tree.path(goal_node), opts.dual);"
    if code.count(start) != 1 or code.count(candidate) != 1:
        raise AssertionError("search root or held-path handoff moved")
    code = code.replace(start, """
    let mut root_bytes = Vec::new();
    nes.save(&mut root_bytes);
    if std::fs::write("root.bin", &root_bytes).is_err() {
        return ExitCode::FAILURE;
    }
""" + start)
    beam = "    let root = nes.clone();"
    if code.count(beam) != 1:
        raise AssertionError("beam search root moved")
    code = code.replace(beam, """
    let mut root_bytes = Vec::new();
    nes.save(&mut root_bytes);
    if std::fs::write("beam-root.bin", &root_bytes).is_err() {
        return ExitCode::FAILURE;
    }
""" + beam)
    code = code.replace(candidate, """
            let mut path_moves = inputs(&tree.path(goal_node), opts.dual);
            if !path_moves.is_empty() {
                path_moves[0] = [0, 0];
            }""")
    file.write_text(code, encoding="utf-8")
    out = Path(tmp_dir) / "observed"
    compile_driver(exe, libs, "ratnes", host / "main.rt", out)
    return out


def run_beam_unit_driver(tmp_dir, profile=None):
    """Run the synthetic checks or profile an explicitly supplied ROM and movie."""
    exe, libs = find_rattle_toolchain()
    if exe is None:
        return None
    src = os.path.join(tmp_dir, "beamcheck.rt")
    out = os.path.join(tmp_dir, "beamcheck")
    with open(src, "w", encoding="utf-8") as f:
        f.write(
            '''#![dialect(Rust)]
#![targets("x86_64-linux")]

use std::process::ExitCode;
use search::beam::{Order, best_score, select};
use search::table::SeenTable;
use exact::{Edge, End, Query, Row, Verdict};
use exact::rules::{CmpOp, Cond};
use exact::check::{certify, replay};
use exact::audit::equal;
use exact::inputs::{Sample, count, index, input, sample, started, track};
use nes::{Input, Nes, Output, PowerOn};
use nes::dma::LastAccess;

fn rejects(q: &Query, rows: &[Row], v: Verdict) -> bool {
    match certify(&[0; 2048], q, rows, v) {
        Verdict::InvalidEvidence => true,
        _ => false,
    }
}

fn certificate_checks() -> bool {
    // Synthetic graph. This tests the verifier's structural checks. We
    // make no claim that these edges are real NES transitions.
    let q = Query {
        moves: vec![1, 2],
        goals: vec![Cond { op: CmpOp::Eq, addrs: vec![0], value: 1 }],
        avoids: vec![Cond { op: CmpOp::Eq, addrs: vec![0], value: 2 }],
        depth: 2, max_states: 2,
    };
    let cut = Edge { pad: 2, to: End::Cut };
    let hit = Edge { pad: 1, to: End::Hit };
    let next = Edge { pad: 1, to: End::Next(1) };
    let mut rows = vec![
        Row { depth: 0, edges: vec![next, cut] },
        Row { depth: 1, edges: vec![hit] },
    ];
    let mut ok = match certify(&[0; 2048], &q, &rows, Verdict::Found(vec![1, 1])) {
        Verdict::Found(w) => w == vec![1, 1],
        _ => false,
    };
    ok &= rejects(&q, &rows, Verdict::Exhausted);
    ok &= rejects(&q, &rows, Verdict::Found(vec![]));
    ok &= rejects(&q, &rows, Verdict::Found(vec![1])); // live target
    ok &= rejects(&q, &rows, Verdict::Found(vec![2, 1])); // follows a cut
    ok &= rejects(&q, &rows, Verdict::Found(vec![1, 9])); // illegal move
    ok &= rejects(&q, &rows, Verdict::Found(vec![1, 1, 1])); // past depth
    rows[0].edges[1].to = End::Hit;
    ok &= rejects(&q, &rows, Verdict::Found(vec![1, 1])); // earlier hit
    rows[0].edges[1] = cut;
    rows[1].edges[0].to = End::Cut;
    ok &= rejects(&q, &rows, Verdict::Exhausted); // missing column
    rows[1].edges.push(cut);
    ok &= match certify(&[0; 2048], &q, &rows, Verdict::Exhausted) {
        Verdict::Exhausted => true,
        _ => false,
    };
    rows[1].edges[1].pad = 1;
    ok &= rejects(&q, &rows, Verdict::Exhausted); // wrong label
    rows[1].edges[1] = cut;
    rows[1].depth = 2;
    ok &= rejects(&q, &rows, Verdict::Exhausted); // skipped layer
    rows[0].edges[0].to = End::Next(usize::MAX);
    ok &= rejects(&q, &rows, Verdict::Exhausted); // dangling reference
    ok && rejects(&q, &[], Verdict::Exhausted)
}

fn collision_indices() -> bool {
    // Force the same hash for every key, including after a table resize.
    let mut t = SeenTable::new();
    let mut i = 0;
    while i < 40 {
        let (fresh, slot) = t.intern_with_hash(&[7, i as u8], (0, 0));
        if !fresh || slot != i {
            return false;
        }
        i += 1;
    }
    while i > 0 {
        i -= 1;
        let (fresh, slot) = t.intern_with_hash(&[7, i as u8], (0, 0));
        if fresh || slot != i {
            return false;
        }
    }
    t.len() == 40
}

fn long_collisions() -> bool {
    let mut t = SeenTable::new();
    let mut data = [7u8; 16386];
    let hash = (9, 17);
    // Exercise both sides of block boundaries, equal bytes at different
    // addresses, unequal lengths, and a difference at the very last byte.
    for n in [1usize, 15, 16, 17, 255, 256, 257, 16384, 16385] {
        if !t.insert_with_hash(&data[1..n + 1], hash) { return false; }
        let slot = t.len() - 1;
        let (fresh, found) = t.intern_with_hash(&data[..n], hash);
        if fresh || found != slot { return false; }
        data[n] = 8;
        if t.contains_with_hash(&data[1..n + 1], hash) { return false; }
        if !t.insert_with_hash(&data[1..n + 1], hash) { return false; }
        data[n] = 7;
        if !t.contains_with_hash(&data[1..n + 1], hash) { return false; }
    }
    t.len() == 18
}

// These graphs are structurally convincing, so each lie must make
// it past certify before being caught by the independent replay.
fn rejects_observation(n: &Nes, q: &Query, rows: &[Row], v: Verdict) -> bool {
    let candidate = certify(&n.ram, q, rows, v);
    if let Verdict::InvalidEvidence = candidate { return false; }
    let checked = exact::audit::review(n, q, rows, candidate);
    match checked.verdict {
        Verdict::InvalidEvidence => true,
        _ => false,
    }
}

fn edge_checks(n: &Nes) -> bool {
    // The repeated Right must name the original target. Up leads
    // to a distinct state at the same depth. Neither is avoided.
    let q = Query {
        moves: vec![128, 32, 128],
        goals: vec![Cond { op: CmpOp::Eq, addrs: vec![16], value: 255 }],
        avoids: vec![], depth: 1, max_states: 10,
    };
    let right = Edge { pad: 128, to: End::Next(1) };
    let up = Edge { pad: 32, to: End::Next(2) };
    let mut rows = vec![
        Row { depth: 0, edges: vec![right, up, right] },
        Row { depth: 1, edges: vec![] },
        Row { depth: 1, edges: vec![] },
    ];
    let mut ok = match exact::audit::review(n, &q, &rows, Verdict::Exhausted).verdict {
        Verdict::Exhausted => true,
        _ => false,
    };
    rows[0].edges[2].to = End::Next(2);
    ok &= rejects_observation(n, &q, &rows, Verdict::Exhausted);
    let fake = vec![Row { depth: 0, edges: vec![
        Edge { pad: 128, to: End::Cut },
        Edge { pad: 32, to: End::Cut },
        Edge { pad: 128, to: End::Cut },
    ] }];
    ok &= rejects_observation(n, &q, &fake, Verdict::Exhausted);
    let false_win = vec![Row { depth: 0, edges: vec![Edge { pad: 128, to: End::Hit }] }];
    ok && rejects_observation(n, &q, &false_win, Verdict::Found(vec![128]))
}

// Exercise state fields missing from the old key as well as the
// private chip state encoded by the three proved component codecs.
fn comparisons(n: &Nes) -> bool {
    let mut x = n.clone();
    let mut ok = equal(n, &x);
    x.cpu.p ^= 0x10;
    ok &= !equal(n, &x);
    x = n.clone();
    x.cpu.a ^= 1;
    ok &= !equal(n, &x);
    x = n.clone();
    x.ppu.frame ^= 1;
    ok &= !equal(n, &x);
    x = n.clone();
    x.ppu.vblanks ^= 1;
    ok &= !equal(n, &x);
    x = n.clone();
    x.ppu.power_on_oam[127] ^= 1;
    ok &= !equal(n, &x);
    x = n.clone();
    x.ppu.power_on_palette[0] ^= 1;
    ok &= !equal(n, &x);
    x = n.clone();
    x.ppu.latch_age[6] ^= 1;
    ok &= !equal(n, &x);
    x = n.clone();
    x.apu.odd_cycle = !n.apu.odd_cycle;
    ok &= !equal(n, &x);
    x = n.clone();
    x.ports.polled = !n.ports.polled;
    ok &= !equal(n, &x);
    x = n.clone();
    x.ports.shift[1] ^= 1;
    ok &= !equal(n, &x);
    ok
}

fn more_comparisons(n: &Nes) -> bool {
    let mut ok = true;
    let mut x = n.clone();
    x.counters.vblanks ^= 1;
    ok &= !equal(n, &x);
    x = n.clone();
    x.counters.cycles ^= 1;
    ok &= !equal(n, &x);
    x = n.clone();
    x.clock.ppu_wait ^= 1;
    ok &= !equal(n, &x);
    x = n.clone();
    x.dma.dmc_delay ^= 1;
    ok &= !equal(n, &x);
    x = n.clone();
    x.dma.last_access = LastAccess::Read(0x1234);
    ok &= !equal(n, &x);
    let mut stored = x.clone();
    stored.dma.last_access = LastAccess::Stored(0x34);
    ok &= !equal(n, &stored) && !equal(&x, &stored);
    x = stored.clone();
    x.dma.last_access = LastAccess::Stored(0x35);
    ok &= !equal(&x, &stored);
    x = n.clone();
    x.bus ^= 1;
    ok &= !equal(n, &x);
    x = n.clone();
    x.internal_bus ^= 1;
    ok &= !equal(n, &x);
    x = n.clone();
    x.ram[2047] ^= 1;
    ok &= !equal(n, &x);
    x = n.clone();
    x.reset_held = !n.reset_held;
    ok &= !equal(n, &x);
    x = n.clone();
    x.cart.rom.prg[7] ^= 1;
    ok &= !equal(n, &x);
    x = n.clone();
    x.cart.rom.header.battery = !n.cart.rom.header.battery;
    ok &= !equal(n, &x);
    x = n.clone();
    x.cart.chr_ram.push(0);
    ok &= !equal(n, &x);
    x = n.clone();
    x.cart.prg_ram.push(0);
    ok &= !equal(n, &x);
    x = n.clone();
    x.cart.vram.push(0);
    ok &= !equal(n, &x);
    ok
}

fn board_checks(n: &Nes) -> bool {
    let mut a = n.clone();
    let mut ok = true;
    for mapper in [0u16, 1, 2, 3, 4, 7] {
        let mut rom = n.cart.rom.clone();
        rom.header.mapper = mapper;
        a.cart = cart::Cart::new(rom).unwrap();
        let mut b = a.clone();
        ok &= equal(&a, &b);
        match &mut b.cart.board {
            cart::Board::Mmc1(c) => c.write_cooldown ^= 1,
            cart::Board::Uxrom(c) => c.bus_conflicts = !c.bus_conflicts,
            cart::Board::Cnrom(c) => c.bank ^= 1,
            cart::Board::Mmc3(c) => c.regs[7] ^= 1,
            cart::Board::Axrom(c) => c.nametable_high = !c.nametable_high,
            _ => b.cart.prg_ram.push(1),
        }
        ok &= !equal(&a, &b);
    }
    ok
}

// Every board that there is, on its own and after writes that its registers take: two consoles are the same exactly
// where their saved states are.
fn every_board(n: &Nes) -> bool {
    let mut boards = 0;
    let mut apart = 0;
    let mut ok = true;
    for mapper in 0u16..4096 {
        let mut rom = n.cart.rom.clone();
        rom.header.mapper = mapper;
        let first = match cart::Cart::new(rom) {
            Ok(c) => c,
            Err(_) => continue,
        };
        boards += 1;
        let mut a = n.clone();
        a.cart = first;
        let mut b = a.clone();
        let mut moved = false;
        for addr in [0x4100u16, 0x4803, 0x5000, 0x5105, 0x6000, 0x7FFF, 0x8000, 0x8001, 0xA001, 0xB000, 0xC000, 0xE001, 0xFFFF] {
            if !equal(&a, &b) {
                ok = false;
                eprintln!("mapper {} is not the same as its copy", mapper);
            }
            b.cart.cpu_write(addr, 0xA7 ^ (addr >> 8) as u8);
            let (mut x, mut y) = (Vec::new(), Vec::new());
            a.save(&mut x);
            b.save(&mut y);
            if equal(&a, &b) != (x == y) {
                ok = false;
                eprintln!("mapper {} after a write to {:04X}", mapper, addr);
            }
            moved |= x != y;
            a = b.clone();
        }
        if moved {
            apart += 1;
        }
    }
    // Few boards have nothing that these writes change.
    ok && boards > 550 && apart * 10 > boards * 9
}

fn inspect(label: &str, ok: bool) -> bool {
    if !ok {
        eprintln!("FAIL {}", label);
    }
    ok
}

// A wrapped frame and an ordinary frame must end on the same CPU
// cycle. Exercise both counters, the output buffers and both verdicts.
fn rollover(start: &Nes) -> bool {
    let top = !0u64;
    let mut root = start.clone();
    root.counters.master = top;
    root.counters.cycles = top;
    root.counters.frames = top;
    root.counters.vblanks = top;
    root.ppu.frame = top;
    root.ppu.vblanks = top;
    let mut x = root.clone();
    let mut y = start.clone();
    let mut noise = Output::new();
    noise.want_audio = true;
    noise.video.pixels[0] = 0x1234;
    noise.video.frames = 37;
    let mut clean = Output::new();
    let i = Input { pads: [128, 0], reset: false };
    x.run_frame(i, &mut noise);
    y.run_frame(i, &mut clean);
    let elapsed = y.counters.cycles - start.counters.cycles;
    let master = y.counters.master - start.counters.master;
    let mut ok = x.counters.cycles == top.wrapping_add(elapsed)
        && x.counters.master == top.wrapping_add(master) && x.counters.frames == 0
        && x.frames() == 0 && x.ppu.vblanks == 0 && x.ppu.frame == 0
        && noise.audio.len() as u64 == elapsed && clean.audio.is_empty();
    x.counters = y.counters;
    x.ppu.frame = y.ppu.frame;
    x.ppu.vblanks = y.ppu.vblanks;
    ok &= equal(&x, &y);
    let mut q = Query {
        moves: vec![128, 32, 128],
        goals: vec![Cond { op: CmpOp::Eq, addrs: vec![16], value: 3 }],
        avoids: vec![], depth: 1, max_states: 10,
    };
    ok &= match exact::solve(root.clone(), &q).verdict {
        Verdict::Exhausted => true,
        _ => false,
    };
    q.depth = 2;
    ok && match exact::solve(root, &q).verdict {
        Verdict::Found(ps) => ps == vec![128, 128],
        _ => false,
    }
}

// A generated graph must still pass a separate, fresh replay after
// its working slots have been released. Corrupt a duplicate edge in
// that same graph and check that the replay rejects it.
fn both_passes(n: &Nes) -> bool {
    let mut q = Query {
        moves: vec![128, 32, 128],
        goals: vec![Cond { op: CmpOp::Eq, addrs: vec![16], value: 255 }],
        avoids: vec![], depth: 3, max_states: 100,
    };
    let mut r = exact::solve(n.clone(), &q);
    let candidate = certify(&n.ram, &q, &r.rows, r.verdict);
    let full = exact::audit::review(n, &q, &r.rows, candidate);
    let mut ok = full.official == r.official
        && r.layers.len() == 3 && r.layers[0].duplicates > 0
        && !r.rows.is_empty() && r.rows[0].edges.len() == 3;
    ok &= match full.verdict {
        Verdict::Exhausted => true,
        _ => false,
    };
    if !ok { return false; }
    let wrong = r.rows[0].edges[1].to;
    r.rows[0].edges[2].to = wrong;
    ok &= rejects_observation(n, &q, &r.rows, Verdict::Exhausted);

    q.goals[0].value = 3;
    q.avoids.push(Cond { op: CmpOp::Eq, addrs: vec![18], value: 1 });
    let hint = vec![32, 128, 128];
    let win = exact::guided(n.clone(), &q, &hint);
    let v = certify(&n.ram, &q, &win.rows, win.verdict);
    let replayed = exact::audit::review(n, &q, &win.rows, v);
    ok &= win.official == replayed.official && win.replay_ram[16] == 3
        && win.replay_ram[18] == 0 && win.layers[0].avoided == 2;
    ok && match replayed.verdict {
        Verdict::Found(p) => p == hint,
        _ => false,
    }
}

fn replay_checks() -> bool {
    let file = std::env::args().skip(1).next().unwrap();
    let rom = cart::parse(&std::fs::read(&file).unwrap()).unwrap();
    let mut start = Nes::power_on(rom, PowerOn::default()).unwrap();
    let mut out = Output::new();
    for _ in 0..3 {
        start.run_frame(Input::none(), &mut out);
    }
    let mut q = Query {
        moves: vec![128, 32, 16],
        goals: vec![Cond { op: CmpOp::Eq, addrs: vec![16], value: 3 }],
        avoids: vec![],
        depth: 4, max_states: 100,
    };
    let mut ok = inspect("chip and port comparisons", comparisons(&start));
    ok &= inspect("console comparisons", more_comparisons(&start));
    ok &= inspect("cartridge comparisons", board_checks(&start));
    ok &= inspect("a comparison for every board", every_board(&start));
    ok &= inspect("replayed edge targets", edge_checks(&start));
    ok &= inspect("generated and replayed graphs", both_passes(&start));
    ok &= inspect("frame wrap and output independence", rollover(&start));
    ok &= replay(&mut start.clone(), &q, &[128, 128]);
    ok &= !replay(&mut start.clone(), &q, &[128]); // fails to win
    ok &= !replay(&mut start.clone(), &q, &[128, 128, 16]); // wins too early
    q.avoids.push(Cond { op: CmpOp::Eq, addrs: vec![18], value: 1 });
    ok &= !replay(&mut start.clone(), &q, &[128, 128]); // avoided prefix
    let report = exact::solve(start, &q);
    match report.verdict {
        Verdict::Found(path) => ok && path == vec![32, 128, 128]
            && report.replay_ram[16] == 3 && report.replay_ram[18] == 0,
        _ => false,
    }
}

fn alphabet_checks() -> bool {
    let mut ok = count(Sample::Latch, false) == 65536 && count(Sample::Latch, true) == 65536;
    // Before both first presses, distinguish all four possible Start pairs.
    ok &= count(Sample::Silent, false) == 4 && count(Sample::Silent, true) == 1;
    ok &= count(Sample::FirstA, false) == 8 && count(Sample::SecondA, true) == 2;
    ok &= count(Sample::SecondA, false) == 8 && count(Sample::FirstA, true) == 2;
    ok &= input(Sample::FirstA, false, index(Sample::FirstA, false, [9, 0])) == [9, 0];
    ok &= input(Sample::Silent, false, index(Sample::Silent, false, [0, 8])) == [0, 8];
    ok &= input(Sample::SecondA, false, index(Sample::SecondA, false, [8, 9])) == [8, 9];
    ok &= sample(true, false, 1) == Sample::Latch; // a simultaneous read cannot hide a latch
    for n in 0..65536u32 {
        let x = [(n % 256) as u8, (n / 256) as u8];
        for k in [Sample::Silent, Sample::FirstA, Sample::SecondA, Sample::Latch] {
            for prior in [[false, false], [true, false], [false, true], [true, true]] {
                let both = prior[0] && prior[1];
                let paid = prior[0] || prior[1];
                let j = index(k, both, x);
                let y = input(k, both, j);
                if j as u32 >= count(k, both) || started(paid, x) != started(paid, y) {
                    return false;
                }
                if track(prior, x) != track(prior, y) || index(k, both, y) != j {
                    return false;
                }
                if !both && (x[0] & 8 != y[0] & 8 || x[1] & 8 != y[1] & 8) {
                    return false;
                }
                ok &= match k {
                    Sample::Silent => true,
                    Sample::FirstA => x[0] & 1 == y[0] & 1,
                    Sample::SecondA => x[1] & 1 == y[1] & 1,
                    Sample::Latch => x == y,
                };
            }
        }
    }
    ok
}

// Drop an unobserved Start even before the clock begins. The
// first sampled Start occurs in frame two. Wrap all counters.
fn cheaper_cycles() -> bool {
    let file = std::env::args().skip(2).next().unwrap();
    let rom = cart::parse(&std::fs::read(&file).unwrap()).unwrap();
    let mut a = Nes::power_on(rom, PowerOn::default()).unwrap();
    a.counters.master = !0u64;
    a.counters.cycles = !0u64;
    a.counters.frames = !0u64;
    a.counters.vblanks = !0u64;
    a.ppu.frame = !0u64;
    a.ppu.vblanks = !0u64;
    let mut b = a.clone();
    let mut source = Output::new();
    let mut reduced = Output::new();
    let mut probe = Output::new();
    let mut on = false;
    let mut later = false;
    let mut paid = 0;
    let mut less = 0;
    for n in 0..70000u32 {
        let before = a.frames();
        let k = if b.ports.out_strobe {
            let mut trial = b.clone();
            trial.cycle(Input::none(), &mut probe);
            sample(true, trial.ports.out_strobe, trial.ports.oe)
        } else { Sample::Silent };
        let mut x = [(n * 37) as u8 & 247, (n * 55 + 1) as u8 & 247];
        if n == 0 { x[1] |= 8; }
        if before == 0 && k == Sample::Latch { x[0] |= 8; }
        let y = input(k, true, index(k, true, x));
        on = started(on, x);
        later = started(later, y);
        if later && !on { return false; }
        a.cycle(Input { pads: x, reset: false }, &mut source);
        b.cycle(Input { pads: y, reset: false }, &mut reduced);
        if a.frames() != b.frames() { return false; }
        if n < 2048 || a.frames() != before {
            let mut check = b.clone();
            if check.ports.out_strobe { check.ports.shift = a.ports.shift; }
            if a != check { return false; }
        }
        if a.frames() != before {
            if on { paid += 1; }
            if later { less += 1; }
            if a.frames() == 1 { return paid == 2 && less == 1; }
        }
    }
    false
}

// Locate the last call by running the synthetic ROM. The affirmative
// check covers arbitrary pads, including any Start press on that call.
fn first_guard() -> bool {
    let file = std::env::args().skip(2).next().unwrap();
    let rom = cart::parse(&std::fs::read(&file).unwrap()).unwrap();
    let mut n = Nes::power_on(rom, PowerOn::default()).unwrap();
    n.counters.vblanks = !0u64;
    n.ppu.vblanks = !0u64;
    let mut out = Output::new();
    let mut probe = Output::new();
    let never = [
        Cond { op: CmpOp::Eq, addrs: vec![7], value: 0 },
        Cond { op: CmpOp::Eq, addrs: vec![7], value: 1 },
    ];
    let mut short = n.clone();
    if exact::silent::exclude(&mut short, &mut probe, &never, 0, 0) { return false; }
    if exact::silent::exclude(&mut short, &mut probe, &never, 50000, 50000) { return false; }
    while n.frames() == !0u64 {
        if n.ppu.scanline == 240 || n.ppu.scanline == 241 {
            let mut next = n.clone();
            next.cycle(Input::none(), &mut probe);
            if next.frames() == 0 {
                n.ports.out_strobe = false;
                let mut direct = n.clone();
                let mut empty = n.clone();
                let mut silent = n.clone();
                return exact::silent::exclude(&mut direct, &mut probe, &never, 0, 0)
                    && !exact::silent::exclude(&mut empty, &mut probe, &[], 0, 0)
                    && exact::silent::exclude(&mut silent, &mut probe, &never, 1, 0)
                    && silent.frames() == 0;
            }
        }
        n.cycle(Input::none(), &mut out);
    }
    false
}

fn cycle_checks() -> bool {
    let file = std::env::args().skip(2).next().unwrap();
    let rom = cart::parse(&std::fs::read(&file).unwrap()).unwrap();
    let mut a = Nes::power_on(rom, PowerOn::default()).unwrap();
    let mut b = a.clone();
    let mut source = Output::new();
    let mut reduced = Output::new();
    let mut probe = Output::new();
    let mut paid = false;
    let mut held = [false, false];
    let mut seen: u8 = 0;
    for n in 0..2048u32 {
        let mut x = [(n * 37) as u8, (n * 55 + 1) as u8];
        if n < 201 {
            x[0] &= 247;
            x[1] &= 247;
        }
        if n < 333 { x[0] &= 247; }
        if n == 201 { x[1] |= 8; }
        if n == 333 { x[0] |= 8; }
        let mut trial = b.clone();
        trial.cycle(Input::none(), &mut probe);
        let k = sample(b.ports.out_strobe, trial.ports.out_strobe, trial.ports.oe);
        seen |= match k {
            Sample::Silent => 1, Sample::FirstA => 2, Sample::SecondA => 4, Sample::Latch => 8,
        };
        let both = held[0] && held[1];
        let y = input(k, both, index(k, both, x));
        held = track(held, y);
        if held != [n >= 333, n >= 201] { return false; }
        a.cycle(Input { pads: x, reset: false }, &mut source);
        b.cycle(Input { pads: y, reset: false }, &mut reduced);
        if started(paid, y) != (n >= 201) { return false; }
        paid = started(paid, x);
        // The only permitted difference is in the registers while OUT0 is high.
        let mut check = b.clone();
        if check.ports.out_strobe { check.ports.shift = a.ports.shift; }
        if a != check { return false; }
    }
    seen == 15
}

// Optional observation experiment. The tests never require a game image.
fn profile(rom_path: &str, movie_path: &str) -> ExitCode {
    let rom = cart::parse(&std::fs::read(rom_path).unwrap()).unwrap();
    let m = movie::fm2::parse(&std::fs::read(movie_path).unwrap()).unwrap();
    let mut a = Nes::power_on(rom, PowerOn::default()).unwrap();
    let mut b = a.clone();
    let mut source = Output::new();
    let mut reduced = Output::new();
    let mut probe = Output::new();
    let mut paid = false;
    let mut held = [false, false];
    for i in 0..600usize {
        if i >= m.frames.len() { break; }
        let f = m.frames[i];
        if f.power || f.reset || f.extra_commands != 0 { return ExitCode::from(2); }
        let mut latches = 0;
        let mut direct = 0;
        let mut first = 0;
        let mut second = 0;
        let frame = a.frames();
        let cycle = a.counters.cycles;
        while a.frames() == frame {
            let kind = if b.ports.out_strobe {
                let mut trial = b.clone();
                trial.cycle(Input::none(), &mut probe);
                sample(true, trial.ports.out_strobe, trial.ports.oe)
            } else { Sample::Silent };
            let both = held[0] && held[1];
            let y = input(kind, both, index(kind, both, f.pads));
            if track(held, f.pads) != track(held, y) { return ExitCode::from(3); }
            held = track(held, y);
            a.cycle(Input { pads: f.pads, reset: false }, &mut source);
            b.cycle(Input { pads: y, reset: false }, &mut reduced);
            if started(paid, f.pads) != started(paid, y) { return ExitCode::from(3); }
            paid = started(paid, y);
            match kind {
                Sample::Silent => {}
                Sample::Latch => latches += 1,
                _ => direct += 1,
            }
            if a.ports.oe == 1 { first += 1; }
            if a.ports.oe == 2 { second += 1; }
        }
        let mut check = b.clone();
        if check.ports.out_strobe { check.ports.shift = a.ports.shift; }
        if a != check { return ExitCode::from(4); }
        println!("{} {} {} {} {} {} {}", i, a.counters.cycles - cycle,
                 latches, direct, first, second, paid);
    }
    ExitCode::SUCCESS
}

fn check(got: &[usize], want: &[usize], label: &str) -> bool {
    if got != want {
        eprintln!("FAIL {}: got {:?}, want {:?}", label, got, want);
        return false;
    }
    true
}

fn check_opt(got: Option<u64>, want: Option<u64>, label: &str) -> bool {
    if got != want {
        eprintln!("FAIL {}: got {:?}, want {:?}", label, got, want);
        return false;
    }
    true
}

fn main() -> ExitCode {
    let mut args = std::env::args().skip(1);
    let name = args.next().unwrap();
    if name == "--profile" {
        return profile(&args.next().unwrap(), &args.next().unwrap());
    }
    let mut ok = inspect("hash collisions", collision_indices());
    ok &= inspect("long key collisions", long_collisions());
    ok &= inspect("graph checker", certificate_checks());
    ok &= inspect("replay checker", replay_checks());
    ok &= inspect("input alphabet", alphabet_checks());
    ok &= inspect("cycle replay", cycle_checks());
    ok &= inspect("cheaper replay", cheaper_cycles());
    ok &= inspect("first closing sample", first_guard());
    let s1 = [10u64, 50, 30, 40, 20];
    ok &= check(&select(&s1, 3, Order::Max), &[1, 2, 3], "max best 3");
    ok &= check(&select(&s1, 2, Order::Min), &[0, 4], "min best 2");
    ok &= check(&select(&s1, 10, Order::Max), &[0, 1, 2, 3, 4], "width > len max");
    ok &= check(&select(&s1, 10, Order::Min), &[0, 1, 2, 3, 4], "width > len min");
    ok &= check(&select(&s1, 0, Order::Max), &[], "width 0");
    ok &= check(&select(&[], 3, Order::Max), &[], "empty");

    let ties = [5u64, 10, 10, 5, 10, 2, 2];
    ok &= check(&select(&ties, 2, Order::Max), &[1, 2], "max ties first found");
    ok &= check(&select(&ties, 3, Order::Max), &[1, 2, 4], "max ties 3");
    ok &= check(&select(&ties, 4, Order::Max), &[0, 1, 2, 4], "max ties mixed");
    ok &= check(&select(&ties, 1, Order::Min), &[5], "min ties 1");
    ok &= check(&select(&ties, 3, Order::Min), &[0, 5, 6], "min ties mixed");

    let all_same = [7u64, 7, 7, 7];
    ok &= check(&select(&all_same, 2, Order::Max), &[0, 1], "all same max");
    ok &= check(&select(&all_same, 2, Order::Min), &[0, 1], "all same min");

    ok &= check_opt(best_score(&[], Order::Max), None, "best empty");
    ok &= check_opt(best_score(&s1, Order::Max), Some(50), "best max");
    ok &= check_opt(best_score(&s1, Order::Min), Some(10), "best min");

    if ok {
        println!("ok");
        ExitCode::SUCCESS
    } else {
        ExitCode::from(1)
    }
}
'''
        )
    compile_driver(exe, libs, "beamcheck", src, out)
    if profile is not None:
        return subprocess.run([out, "--profile", *profile],
                              capture_output=True, text=True, timeout=60)
    # Read both pads while OUT0 is high, transfer page $40 via DMA, then
    # latch and perform two low reads. Repeat several times in 2048 cycles.
    prg = bytearray(16384)
    code = bytes.fromhex("a901 8d1640 ad1640 ad1740 a940 8d1440 "
                         "a900 8d1640 ad1640 ad1740 4c0080")
    prg[:len(code)] = code
    prg[-6:] = bytes.fromhex("0080 0080 0080")
    machine = os.path.join(tmp_dir, "both-pads.nes")
    with open(machine, "wb") as f:
        f.write(harness.ines(prg, mapper=0))
    return subprocess.run([out, os.path.join(tmp_dir, "grid.nes"), machine],
                          capture_output=True, text=True, timeout=60)


def build_grid_game(port=0):
    """Tiny 5x2 grid game (x in 0..4 at $10, y in 0..1 at $11, dead at $12).

    Start: (x=1, y=0, dead=0).
    Trap:  (x=2, y=0) sets dead=1.
    Goal:  (x=3, y=0).
      - Without --avoid: shortest path is R,R (depth 2).
      - With --avoid eq:0012:01: shortest path is D,R,R,U (depth 4).
      - With only -,L,B: unreachable (none within depth 4).
    Every branch in the NMI handler takes the exact same number of CPU cycles
    and clears $00 before RTI, so moves with no effect (-, B, wall-clamped U)
    yield identical `Nes::key` bytes.
    """
    prg = bytearray([0xEA] * 16384)
    base_reset = 0xC000
    base_nmi = 0xC100

    # Reset handler at $C000
    reset = bytearray()
    reset.extend([0x78, 0xD8])                      # SEI; CLD
    reset.extend([0xA2, 0xFF, 0x9A])                # LDX #$FF; TXS
    reset.extend([0xA9, 0x00, 0x8D, 0x00, 0x20])    # PPUCTRL = 0
    reset.extend([0x8D, 0x01, 0x20])                # PPUMASK = 0
    for _ in range(2):
        reset.extend([0x2C, 0x02, 0x20, 0x10, 0xFB])  # wait vblank
    reset.extend([0xA9, 0x01, 0x85, 0x10])          # x = 1
    reset.extend([0xA9, 0x00, 0x85, 0x11])          # y = 0
    reset.extend([0x85, 0x12])                      # dead = 0
    reset.extend([0x85, 0x00])                      # input scratch = 0
    reset.extend([0xA9, 0x80, 0x8D, 0x00, 0x20])    # enable NMI
    idle_addr = base_reset + len(reset)
    reset.extend([0x4C, idle_addr & 0xFF, idle_addr >> 8])  # JMP idle
    prg[0:len(reset)] = reset

    # NMI handler at $C100
    nmi = bytearray()
    nmi.extend([0x48, 0x98, 0x48])                  # PHA; TYA; PHA

    # Strobe via $4016, then read either controller into $00 (R=7..A=0).
    # https://www.nesdev.org/wiki/Standard_controller
    nmi.extend([0xA9, 0x01, 0x8D, 0x16, 0x40])      # STA $4016 (strobe 1)
    nmi.extend([0xA9, 0x00, 0x8D, 0x16, 0x40])      # STA $4016 (strobe 0)
    nmi.extend([0xA0, 0x08])                        # LDY #8
    # read_loop: LDA port (4), LSR A (2), ROR $00 (5), DEY (2), BNE -9 (3/2)
    nmi.extend([0xAD, 0x16 + port, 0x40, 0x4A, 0x66, 0x00, 0x88, 0xD0, 0xF7])

    # Helper: fixed-cycle 10-cycle conditional 2-byte zp op after flag test
    def emit_fixed_op(op_bytes):
        end_addr = base_nmi + len(nmi) + 11
        nmi.extend([0xF0, 0x05])                    # BEQ +5 -> NOP (2 NT / 3 T)
        nmi.extend(op_bytes)                        # 2 bytes (5 cycles)
        nmi.extend([0x4C, end_addr & 0xFF, end_addr >> 8])  # JMP end (3 cycles)
        nmi.extend([0xEA, 0xEA, 0x24, 0x00])        # NOP; NOP; BIT $00 (7 cycles)

    def emit_fixed_on_eq(op_bytes):
        end_addr = base_nmi + len(nmi) + 11
        nmi.extend([0xD0, 0x05])                    # BNE +5 -> NOP (2 NT / 3 T)
        nmi.extend(op_bytes)                        # 2 bytes (5 cycles)
        nmi.extend([0x4C, end_addr & 0xFF, end_addr >> 8])  # JMP end (3 cycles)
        nmi.extend([0xEA, 0xEA, 0x24, 0x00])        # NOP; NOP; BIT $00 (7 cycles)

    # Apply R, L, D, U bits (masks out T, S, B, A completely)
    for mask, op in (
        (0x80, (0xE6, 0x10)),  # R -> INC $10
        (0x40, (0xC6, 0x10)),  # L -> DEC $10
        (0x20, (0xE6, 0x11)),  # D -> INC $11
        (0x10, (0xC6, 0x11)),  # U -> DEC $11
    ):
        nmi.extend([0xA5, 0x00, 0x29, mask])        # LDA $00; AND #mask
        emit_fixed_op(op)

    # Clamp X ($10) to 0..4 and Y ($11) to 0..1
    for addr, bad, fix in (
        (0x10, 0xFF, (0xE6, 0x10)),
        (0x10, 0x05, (0xC6, 0x10)),
        (0x11, 0xFF, (0xE6, 0x11)),
        (0x11, 0x02, (0xC6, 0x11)),
    ):
        nmi.extend([0xA5, addr, 0xC9, bad])         # LDA addr; CMP #bad
        emit_fixed_on_eq(fix)

    # Trap at (x=2, y=0) sets dead ($12) = 1
    nmi.extend([0xA5, 0x10, 0x49, 0x02, 0x05, 0x11])  # LDA $10; EOR #$02; ORA $11
    emit_fixed_on_eq((0xE6, 0x12))

    # Clear scratch byte so no trace of ignored buttons survives in RAM
    nmi.extend([0xA9, 0x00, 0x85, 0x00])
    nmi.extend([0x68, 0xA8, 0x68, 0x40])            # PLA; TAY; PLA; RTI

    prg[0x0100:0x0100 + len(nmi)] = nmi
    prg[0x3FFA:0x3FFC] = (base_nmi).to_bytes(2, "little")
    prg[0x3FFC:0x3FFE] = (base_reset).to_bytes(2, "little")
    prg[0x3FFE:0x4000] = (base_reset).to_bytes(2, "little")
    return harness.ines(prg, mapper=0)


def build_dead_end_game():
    """Two-road game where the highest-scoring move enters a dead end.

    RAM: $10 = x, $11 = y (0 = dead-end top road, 1 = goal low road), $12 = score.
    Start: (x=0, y=0, score=0).
    Goal:  (x=4, y=1).
    Moves: -,R,D.
      - Top road (y=0): R increments x up to 2 and sets score = 100 + x (0x65, 0x66).
        D moves to (0,1, score=1) only when x == 0.
      - Low road (y=1): R increments x up to 4 and sets score = 1 + x (2..5).
    So:
      - Exhaustive search finds shortest path D,R,R,R,R (depth 5).
      - --beam 1 (and --beam 2) get trapped on the top road and report not found.
      - --beam 3 keeps the low road alive and finds D,R,R,R,R (depth 5, frames 5).
    """
    prg = bytearray([0xEA] * 16384)
    base_reset = 0xC000
    base_nmi = 0xC100

    reset = bytearray()
    reset.extend([0x78, 0xD8])
    reset.extend([0xA2, 0xFF, 0x9A])
    reset.extend([0xA9, 0x00, 0x8D, 0x00, 0x20])
    reset.extend([0x8D, 0x01, 0x20])
    for _ in range(2):
        reset.extend([0x2C, 0x02, 0x20, 0x10, 0xFB])
    reset.extend([0xA9, 0x00, 0x85, 0x10])          # x = 0
    reset.extend([0x85, 0x11])                      # y = 0
    reset.extend([0x85, 0x12])                      # score = 0
    reset.extend([0x85, 0x00])                      # input scratch = 0
    reset.extend([0xA9, 0x80, 0x8D, 0x00, 0x20])    # enable NMI
    idle_addr = base_reset + len(reset)
    reset.extend([0x4C, idle_addr & 0xFF, idle_addr >> 8])
    prg[0:len(reset)] = reset

    nmi = bytearray()
    nmi.extend([0x48, 0x98, 0x48])                  # PHA; TYA; PHA
    nmi.extend([0xA9, 0x01, 0x8D, 0x16, 0x40])      # strobe 1
    nmi.extend([0xA9, 0x00, 0x8D, 0x16, 0x40])      # strobe 0
    nmi.extend([0xA0, 0x08])                        # LDY #8
    nmi.extend([0xAD, 0x16, 0x40, 0x4A, 0x66, 0x00, 0x88, 0xD0, 0xF7])

    def pad_cycles(buf, n):
        assert n == 0 or n >= 2, f"cannot pad by {n} cycle"
        if n % 2 == 1:
            buf.extend([0x24, 0x00])                # BIT $00 (3 cycles)
            n -= 3
        buf.extend([0xEA] * (n // 2))               # NOP (2 cycles each)

    def balanced_if(addr, branch_op, then_code, then_cyc, else_code, else_cyc):
        # branch_op jumps to else when condition is FALSE.
        # Taken = 3 + else_cyc; Not taken = 2 + then_cyc + 3 (JMP).
        t_total = 5 + then_cyc
        e_total = 3 + else_cyc
        target = max(t_total, e_total)
        if target - t_total == 1 or target - e_total == 1:
            target += 2
        t_block = bytearray(then_code)
        pad_cycles(t_block, target - t_total)
        e_block = bytearray(else_code)
        pad_cycles(e_block, target - e_total)
        end_addr = addr + 2 + len(t_block) + 3 + len(e_block)
        rel = len(t_block) + 3
        assert rel <= 127, f"branch too far: {rel}"
        assert ((addr + 2) >> 8) == ((addr + 2 + rel) >> 8), f"branch crosses page at {addr:04X}"
        out = bytearray([branch_op, rel])
        out.extend(t_block)
        out.extend([0x4C, end_addr & 0xFF, end_addr >> 8])
        out.extend(e_block)
        return out, target

    def make_inc_cap(addr, cap):
        # LDA $10 (3); CMP #cap (2); if NE (Z=0): INC $10 (5)
        b = bytearray([0xA5, 0x10, 0xC9, cap])
        cond_b, cond_c = balanced_if(addr + 4, 0xF0, b"\xE6\x10", 5, b"", 0)
        b.extend(cond_b)
        return b, 5 + cond_c

    # Keep $00 (buttons) and use $01 as "already acted" flag (cleared before RTI).
    nmi.extend([0xA9, 0x00, 0x85, 0x01])            # $01 = 0

    # 1. If y == 0 and R: x = min(x + 1, 2); score = 100 + x; $01 = 1
    #    Test: $11 | ((~$00) & $80) -> 0 iff y == 0 and R
    nmi.extend([0xA5, 0x00, 0x49, 0xFF, 0x29, 0x80, 0x05, 0x11])
    b1_addr = base_nmi + len(nmi)
    inc2, inc2_c = make_inc_cap(b1_addr + 2, 2)
    top_r_body = bytearray(inc2)
    top_r_body.extend([0xA9, 0x64, 0x18, 0x65, 0x10, 0x85, 0x12])  # 10 cycles
    top_r_body.extend([0xE6, 0x01])                                 # 5 cycles
    b1, _ = balanced_if(b1_addr, 0xD0, top_r_body, inc2_c + 15, b"", 0)
    nmi.extend(b1)

    # 2. If y == 0 and D and x == 0 and $01 == 0: y = 1; score = 1; $01 = 1
    nmi.extend([0xA5, 0x00, 0x49, 0xFF, 0x29, 0x20, 0x05, 0x11, 0x05, 0x10, 0x05, 0x01])
    b2_addr = base_nmi + len(nmi)
    top_d_body = bytearray([0xE6, 0x11, 0xA9, 0x01, 0x85, 0x12, 0xE6, 0x01])  # 5+2+3+5 = 15
    b2, _ = balanced_if(b2_addr, 0xD0, top_d_body, 15, b"", 0)
    nmi.extend(b2)

    # 3. If y == 1 and R and $01 == 0: x = min(x + 1, 4); score = 1 + x
    nmi.extend([0xA5, 0x11, 0x49, 0x01, 0x05, 0x01])
    nmi.extend([0x85, 0x02, 0xA5, 0x00, 0x49, 0xFF, 0x29, 0x80, 0x05, 0x02])
    b3_addr = base_nmi + len(nmi)
    inc4, inc4_c = make_inc_cap(b3_addr + 2, 4)
    low_r_body = bytearray(inc4)
    low_r_body.extend([0xA9, 0x01, 0x18, 0x65, 0x10, 0x85, 0x12])  # 10 cycles
    b3, _ = balanced_if(b3_addr, 0xD0, low_r_body, inc4_c + 10, b"", 0)
    nmi.extend(b3)

    # Clear scratch bytes so ignored inputs / flags never survive in RAM
    nmi.extend([0xA9, 0x00, 0x85, 0x00, 0x85, 0x01, 0x85, 0x02])
    nmi.extend([0x68, 0xA8, 0x68, 0x40])            # PLA; TAY; PLA; RTI

    assert len(nmi) <= 512, f"nmi too large: {len(nmi)}"

    prg[0x0100:0x0100 + len(nmi)] = nmi
    prg[0x3FFA:0x3FFC] = (base_nmi).to_bytes(2, "little")
    prg[0x3FFC:0x3FFE] = (base_reset).to_bytes(2, "little")
    prg[0x3FFE:0x4000] = (base_reset).to_bytes(2, "little")
    return harness.ines(prg, mapper=0)


def write_empty_rnm(path, frames=3):
    lines = [
        "rnm 1",
        "region ntsc",
        "power-on.ram fill:00",
        "power-on.alignment 0",
        "port0 gamepad",
        "port1 none",
        "port2 none",
    ]
    for _ in range(frames):
        lines.append("f . ........ -")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def count_rnm_frames(path):
    with open(path, encoding="utf-8") as f:
        return sum(1 for line in f if line.startswith("f "))


class SearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.rom = os.path.join(cls.tmp.name, "grid.nes")
        with open(cls.rom, "wb") as f:
            f.write(build_grid_game())
        cls.dead_end_rom = os.path.join(cls.tmp.name, "dead_end.nes")
        with open(cls.dead_end_rom, "wb") as f:
            f.write(build_dead_end_game())
        cls.start_movie = os.path.join(cls.tmp.name, "start.rnm")
        write_empty_rnm(cls.start_movie, frames=3)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_seen_table_and_tree(self):
        proc = statecheck("table")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("ok", proc.stdout)

    def test_beam_selection_unit(self):
        proc = run_beam_unit_driver(self.tmp.name)
        if proc is None:
            self.skipTest("rattle compiler not available")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("ok", proc.stdout)

    def test_clock_coverage(self):
        """A single bad receipt must disable the fixed-clock conclusion."""
        rom = Path(self.tmp.name) / "flags.nes"
        success = b"CPU clock checked on the prefix and every replayed edge."
        maybe = b"CPU clock agreement remains conditional for the "

        def run(code, start, moves="-", expect=1, path=None):
            prg = bytearray(16384)
            body = bytes.fromhex(code)
            prg[:len(body)] = body
            prg[-6:] = bytes.fromhex("0080 0080 0080")
            rom.write_bytes(harness.ines(prg, mapper=0))
            result = harness.ratnes(
                "search", str(rom), "--buttons", moves, "--max-depth", 1,
                "--start-movie", str(path or self.start_movie), "--start-frames", start,
                "--goal", "eq:0010:01",
            )
            self.assertEqual(result.returncode, expect, result.stderr + result.stdout)
            self.assertEqual(result.stdout.count(b"CPU clock checked") + result.stdout.count(maybe), 1)
            return result.stdout

        # Both sides succeed, one fails, or both fail. $80 is a
        # two-byte unofficial NOP. $02 jams the instruction sequencer.
        self.assertIn(success, run("ea 4c0080", 2))
        self.assertIn(maybe + b"prefix.", run("8000 4c0280", 2))
        self.assertIn(maybe + b"edges.", run("8000 4c0280", 0))
        self.assertIn(maybe + b"prefix and edges.", run("8000 4c0080", 1))
        self.assertIn(maybe + b"prefix and edges.", run("02", 1))

        # The first, losing edge executes $80. The second wins without
        # it. Monitoring only the winning replay would miss this.
        game = "a901 8d1640 ad1640 2901 f005 8000 4c0080 a901 8510 4c0080"
        lost = run(game, 0, moves="A,-", expect=0)
        self.assertIn(b"found depth 1 moves -", lost)
        self.assertIn(maybe + b"edges.", lost)
        self.assertIn(success, run(game, 0, moves="-", expect=0))

        reset = Path(self.tmp.name) / "pressed.rnm"
        write_empty_rnm(reset, frames=0)
        with reset.open("a", encoding="utf-8") as f:
            f.write("f r ........ -\n" + "f . ........ -\n" * 2)
        self.assertIn(maybe + b"prefix.", run("ea 4c0080", 3, path=reset))

    def test_shortest_path_direct_and_replay(self):
        out_movie = os.path.join(self.tmp.name, "direct.rnm")
        proc = harness.ratnes(
            "search", self.rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,B,R,L,D,U",
            "--goal", "eq:0010:03",
            "--goal", "eq:0011:00",
            "--max-depth", 6,
            "--write-movie", out_movie,
        )
        stdout = proc.stdout.decode("utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr.decode(errors="replace") + stdout)
        self.assertIn("found depth 2 moves R,R\n", stdout)
        self.assertIn("CPU clock checked on the prefix and every replayed edge.", stdout)
        self.assertIn("Every sequence of the given moves shorter than depth 2 was tried", stdout)
        self.assertIn("replays every recorded edge", stdout)
        self.assertIn("Controller 1 holds one move for a whole frame", stdout)
        self.assertIn("Controller 2 is released and Reset is off", stdout)
        self.assertIn("only at the root and each frame end", stdout)
        self.assertIn("proof checks the first vblank change", stdout)
        self.assertIn("cannot affect the next core state or vblank timing", stdout)
        self.assertIn("bound assumes every CPU step", stdout)
        self.assertIn("agrees with the same CPU clock function on its data and lines", stdout)
        self.assertIn("Boot checked from image bytes, selected region and zero-fill settings.", stdout)
        self.assertIn("The host supplies the movie commands and prefix length.", stdout)
        self.assertNotIn("host supplies the boot state", stdout)
        self.assertIn("Prefix replay and the search must agree on the same CPU clock", stdout)
        self.assertIn("Rules: --goal eq:0010:03 --goal eq:0011:00", stdout)
        self.assertNotIn("beam search", stdout.lower())

        replay = harness.ratnes("run", self.rom, "--movie", out_movie, "--peek", "0010,0011,0012")
        self.assertEqual(replay.returncode, 0, replay.stderr.decode(errors="replace"))
        r_out = replay.stdout.decode("utf-8")
        self.assertIn("peek 0010=03\n", r_out)
        self.assertIn("peek 0011=00\n", r_out)

    def test_beam_starts_without_a_movie(self):
        # Idle rows after power-on must be present in the written witness.
        args = ["--buttons", "-,R", "--goal", "eq:0010:02", "--max-depth", 3,
                "--beam", 4, "--score", "0010", "--start-frames", 3]
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                path = Path(self.tmp.name) / ("no-movie-" + region + ".rnm")
                proc = harness.ratnes("search", self.rom, *args, "--region", region, "--write-movie", path)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                other = harness.ratnes("search", self.rom, *args, "--region", region, "--start-movie", self.start_movie)
                self.assertEqual(other.returncode, 0, other.stderr)
                self.assertEqual(proc.stdout, other.stdout)
                self.assertIn("region " + region, path.read_text())
                # Dendy reaches the first poll one picture later in this ROM.
                self.assertEqual(count_rnm_frames(path), 5 if region == "dendy" else 4)
                self.assertEqual([x for x in path.read_text().splitlines() if x.startswith("f ")][:3],
                                 ["f . ........ -"] * 3)
                replay = harness.ratnes("run", self.rom, "--movie", path, "--region", region, "--peek", "0010")
                self.assertEqual(replay.returncode, 0, replay.stderr)
                self.assertIn(b"peek 0010=02", replay.stdout)
        self.assertNotEqual(harness.ratnes("search", self.rom, *args, "--start-movie", "").returncode, 0)

    def test_witness_long_button_list(self):
        # A move's position in the argument string need not fit in one byte.
        for flags in ([], ["--beam", 2, "--score", "0010"]):
            with self.subTest(flags=flags):
                path = os.path.join(self.tmp.name, "many.rnm")
                proc = harness.ratnes(
                    "search", self.rom, "--start-movie", self.start_movie,
                    "--buttons", "-," * 255 + "-", "--buttons", "R",
                    "--goal", "eq:0010:02", "--max-depth", 1,
                    "--write-movie", path, *flags,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn(b"moves R\n", proc.stdout)
                replay = harness.ratnes("run", self.rom, "--movie", path, "--peek", "0010")
                self.assertEqual(replay.returncode, 0, replay.stderr)
                self.assertIn(b"peek 0010=02\n", replay.stdout)

    def test_witness_keeps_second_controller_prefix(self):
        # Only pad 2 moves this grid. Pad 1 search starts at an already won root.
        rom = os.path.join(self.tmp.name, "pad2.nes")
        with open(rom, "wb") as f:
            f.write(build_grid_game(port=1))
        start = os.path.join(self.tmp.name, "pad2.rnm")
        with open(start, "w", encoding="utf-8") as f:
            f.write("rnm 1\nregion ntsc\npower-on.ram fill:00\npower-on.alignment 0\n"
                    "port0 gamepad\nport1 gamepad\nport2 none\n")
            f.write("f . ........ ........\n" * 3 + "f . ........ R.......\n")
        path = os.path.join(self.tmp.name, "pad2-out.rnm")
        proc = harness.ratnes(
            "search", rom, "--start-movie", start, "--buttons", "-",
            "--goal", "eq:0010:02", "--max-depth", 0, "--write-movie", path,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(b"found depth 0 moves\n", proc.stdout)
        replay = harness.ratnes("run", rom, "--movie", path, "--peek", "0010")
        self.assertEqual(replay.returncode, 0, replay.stderr)
        self.assertIn(b"peek 0010=02\n", replay.stdout)

    def test_beam_chooses_both_pads_and_replays_partial_hold(self):
        # The grid only watches pad 2. The witness must retain pad 1 too.
        rom = Path(self.tmp.name) / "second.nes"
        rom.write_bytes(build_grid_game(port=1))
        for hold, depth in ((1, 2), (3, 1)):
            traces = []
            for workers in (1, 4):
                path = Path(self.tmp.name) / f"both-{hold}-{workers}.rnm"
                proc = harness.ratnes(
                    "search", rom, "--start-movie", self.start_movie,
                    "--buttons", "-,R,-/L,-/U,B/D,A/B,BA/A,-/B,U,U/LB,L,LA,LB,D,D/A,B",
                    "--buttons", "BA/R,AB/R", "--goal", "eq:0010:03", "--max-depth", 2,
                    "--hold", hold, "--beam", 24, "--score", "0010", "--threads", workers,
                    "--write-movie", path)
                self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
                self.assertIn(f"depth {depth} frames 2 moves ".encode(), proc.stdout)
                data = path.read_text()
                self.assertIn("port1 gamepad\n", data)
                self.assertEqual([s for s in data.splitlines() if s.startswith("f ")],
                                 ["f . ........ ........"] * 3 + ["f . ......BA R......."] * 2)
                replay = harness.ratnes("run", rom, "--movie", path, "--peek", "0010",
                                        "--coverage", str(path) + ".txt")
                self.assertEqual(replay.returncode, 0, replay.stderr)
                self.assertIn(b"peek 0010=03", replay.stdout)
                traces.append((proc.stdout, data))
            self.assertEqual(traces[0], traces[1])

    def test_beam_second_pad_past_byte_index(self):
        rom = Path(self.tmp.name) / "many-second.nes"
        rom.write_bytes(build_grid_game(port=1))
        moves = ["".join(ch for i, ch in enumerate("ABSTUDLR") if n >> i & 1) or "-" for n in range(256)]
        proc = harness.ratnes(
            "search", rom, "--start-frames", 3, "--buttons", ",".join(moves),
            "--buttons", "BA/R,AB/R", "--goal", "eq:0010:02", "--max-depth", 1,
            "--beam", 2, "--score", "0010")
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn(b"moves BA/R\n", proc.stdout)

    def test_beam_microphone_needs_no_strobe(self):
        # The wired second controller can affect $4016 without a write.
        # https://www.nesdev.org/wiki/Standard_controller#Famicom
        rom = Path(self.tmp.name) / "listen.nes"
        rom.write_bytes(make_rom(bytes.fromhex("78 AD 16 40 29 04 05 10 85 10 4C 01 80")))
        start = Path(self.tmp.name) / "wired.rnm"
        start.write_text(Path(self.start_movie).read_text().replace("port1 none", "port1 gamepad\nmicrophone 1")
                         .replace("........ -", "........ ........"))
        path = Path(self.tmp.name) / "blow.rnm"
        proc = harness.ratnes(
            "search", rom, "--start-movie", start, "--buttons", "-,-/A,-/T",
            "--goal", "eq:0010:04", "--max-depth", 1, "--beam", 2, "--score", "0010",
            "--write-movie", path)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn(b"moves -/T\n", proc.stdout)
        replay = harness.ratnes("run", rom, "--movie", path, "--peek", "0010")
        self.assertEqual(replay.returncode, 0, replay.stderr)
        self.assertIn(b"peek 0010=04", replay.stdout)

    def test_two_pad_moves_require_beam_and_two_complete_sets(self):
        args = ("search", self.rom, "--start-movie", self.start_movie,
                "--goal", "eq:0010:02", "--max-depth", 1)
        for more in (("--buttons", "R/A"), ("--buttons", "-/-", "--hold", 3),
                     ("--buttons", "R", "--hint", "R/-")):
            self.assertNotEqual(harness.ratnes(*args, *more).returncode, 0)
        for bad in ("-/", "/-", "A/B/R", "A//B", "A/Q"):
            proc = harness.ratnes(*args, "--buttons", bad, "--beam", 2, "--score", "0010")
            self.assertNotEqual(proc.returncode, 0)

    def test_witness_power_before_flagged_frame(self):
        start = os.path.join(self.tmp.name, "power.rnm")
        write_empty_rnm(start)
        with open(start, "a", encoding="utf-8") as f:
            f.write("f p ........ -\n" + "f . ........ -\n" * 2)
        path = os.path.join(self.tmp.name, "power-out.rnm")
        proc = harness.ratnes(
            "search", self.rom, "--start-movie", start, "--buttons", "R",
            "--goal", "eq:0010:02", "--max-depth", 1, "--write-movie", path,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn(b"found depth 1 moves R\n", proc.stdout)
        replay = harness.ratnes("run", self.rom, "--movie", path, "--peek", "0010")
        self.assertEqual(replay.returncode, 0, replay.stderr)
        self.assertIn(b"peek 0010=02\n", replay.stdout)

    def test_witness_board_revision_at_boot_and_power(self):
        # MMC6 enables the lower 512 bytes at $7000 with these writes.
        # Sharp B instead disables PRG RAM on the same write to $A001.
        # https://www.nesdev.org/wiki/MMC6
        # https://www.nesdev.org/wiki/MMC3
        prg = bytearray(32768)
        code = bytes.fromhex("78 a920 8d0080 a930 8d01a0 a95a 8d0070 "
                             "ad0070 8510 4c15e0")
        prg[-8192:-8192+len(code)] = code
        prg[-6:] = bytes.fromhex("00e0 00e0 00e0")
        rom = Path(self.tmp.name) / "board.nes"
        rom.write_bytes(harness.ines(prg, mapper=4))
        movie = Path(self.tmp.name) / "board.rnm"
        write_empty_rnm(movie, frames=1)
        with movie.open("a", encoding="utf-8") as f:
            f.write("f p ........ -\n")
        common = ["--start-movie", movie, "--buttons", "-", "--goal", "eq:0010:5A",
                  "--max-depth", 1]
        for prefix in (0, 2):
            with self.subTest(prefix=prefix):
                out = Path(self.tmp.name) / f"board-{prefix}.rnm"
                args = [*common, "--start-frames", prefix]
                result = harness.ratnes("search", rom, *args, "--board-revision", "mmc6",
                                        "--write-movie", out)
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
                self.assertIn(b"--board-revision mmc6", result.stdout)
                self.assertIn(b"host supplies the boot state, movie commands and prefix length", result.stdout)
                self.assertNotIn(b"Boot checked from image", result.stdout)
                self.assertEqual(count_rnm_frames(out), max(1, prefix))
                replay = ["run", rom, "--movie", out, "--peek", "0010"]
                hit = harness.ratnes(*replay, "--board-revision", "mmc6")
                self.assertEqual(hit.returncode, 0, hit.stderr)
                self.assertIn(b"peek 0010=5A\n", hit.stdout)
                miss = harness.ratnes(*replay)
                self.assertEqual(miss.returncode, 0, miss.stderr)
                self.assertNotIn(b"peek 0010=5A\n", miss.stdout)
                self.assertIn(b"peek 0010=", miss.stdout)
                for revision in ("sharp-b", "alt"):
                    no = harness.ratnes("search", rom, *args, "--board-revision", revision)
                    self.assertEqual(no.returncode, 1, no.stderr + no.stdout)
                    self.assertIn(b"none within depth 1", no.stdout)
        bad = harness.ratnes("search", rom, *common, "--board-revision", "unknown")
        self.assertEqual(bad.returncode, 1, bad.stderr)
        self.assertIn(b"unknown --board-revision", bad.stderr)
        # An explicit submapper takes precedence over the override on every boot.
        rom.write_bytes(nes2(prg, mapper=4, submapper=1, prg_ram_shift=5))
        cmd = harness.ratnes("search", rom, *common, "--board-revision", "alt")
        self.assertEqual(cmd.returncode, 0, cmd.stderr + cmd.stdout)
        self.assertIn(b"found depth 0 moves", cmd.stdout)

    def test_exact_prefix_roots_and_held_replay_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            search = observed_search(tmp)
            if search is None:
                self.skipTest("rattle compiler not available")
            folder = Path(tmp)
            movie = folder / "commands.rnm"
            header = ("rnm 1\nregion ntsc\npower-on.ram fill:05\npower-on.alignment 1\n"
                      "port0 gamepad\nport1 gamepad\nport2 none\n")
            idle = "f . ........ ........\n"
            both = "f . R....... .......A\n"
            # Compare all bytes, including counters and the polled flag.
            movies = [(idle * 3 + both + "f p ........ .......A\n" + idle * 2, 7),
                      (idle * 3 + both, 7), (idle * 3 + "f r ........ R.......\n", 5),
                      (idle * 3 + both * 2, 3)]
            # Exercise the old host boot and the checked image call with
            # the same commands. Also change the region before power-on.
            cases = [(fill, "ntsc", commands, count)
                     for fill in ("fill:05", "fill:00") for commands, count in movies]
            cases += [("fill:00", "pal", idle * 2 + both, 4),
                      ("fill:00", "dendy", movies[0][0], 7),
                      ("fill:00", "ntsc", both, 0),
                      ("stripes", "ntsc", both, 0)]
            for fill, region, commands, count in cases:
                with self.subTest(ram=fill, region=region, frames=count, commands=commands):
                    settings = header.replace("fill:05", fill).replace("ntsc", region)
                    movie.write_text(settings + commands, encoding="utf-8")
                    state = folder / "run.bin"
                    reference = movie
                    if count == 0:
                        # run --frames 0 plays to EOF. Search must stop at boot
                        # even when the supplied movie still has commands.
                        reference = folder / "empty.rnm"
                        reference.write_text(settings, encoding="utf-8")
                    run = harness.ratnes("run", self.rom, "--movie", reference, "--frames", count,
                                         "--save-state", state)
                    self.assertEqual(run.returncode, 0, run.stderr)
                    result = subprocess.run(
                        [search, "search", self.rom, "--start-movie", movie,
                         "--start-frames", str(count), "--buttons", "-", "--max-depth", "0",
                         "--goal", "ge:0010:00"],
                        cwd=tmp, capture_output=True, timeout=60)
                    self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
                    self.assertEqual(b"Boot checked from image" in result.stdout, fill == "fill:00")
                    self.assertEqual(b"host supplies the boot state" in result.stdout, fill != "fill:00")
                    root = folder / "root.bin"
                    self.assertEqual(root.read_bytes(), state.read_bytes())
                    beam = subprocess.run(
                        [search, "search", self.rom, "--start-movie", movie,
                         "--start-frames", str(count), "--buttons", "-", "--max-depth", "0",
                         "--beam", "1", "--score", "0010", "--goal", "eq:0010:00", "--goal", "eq:0010:01"],
                        cwd=tmp, capture_output=True, timeout=60)
                    self.assertEqual(beam.returncode, 1, beam.stderr + beam.stdout)
                    beam_root = folder / "beam-root.bin"
                    self.assertEqual(beam_root.read_bytes(), state.read_bytes())
                    beam_root.unlink()
                    root.unlink()
                    state.unlink()
            out = folder / "must-not-exist.rnm"
            second = folder / "second.nes"
            second.write_bytes(build_grid_game(port=1))
            beam = ["--beam", "1", "--score", "0010"]
            for rom, moves, mode in ((self.rom, "-,R", ["--hold", "2"]),
                                     (self.rom, "-,R", beam), (second, "-,-/R", beam)):
                with self.subTest(mode=mode, moves=moves):
                    result = subprocess.run(
                        [search, "search", rom, "--start-movie", self.start_movie,
                         "--buttons", moves, "--goal", "eq:0010:02", "--max-depth", "1",
                         "--write-movie", out, *mode],
                        cwd=tmp, capture_output=True, timeout=60)
                    self.assertEqual(result.returncode, 3, result.stderr + result.stdout)
                    self.assertIn(b"winning path failed replay, no verdict", result.stderr)
                    self.assertNotIn(b"found depth", result.stdout)
                    self.assertFalse(out.exists())

    def test_exact_refuses_unreplayable_prefix(self):
        path = os.path.join(self.tmp.name, "prefix.rnm")
        header = ("rnm 1\nregion ntsc\npower-on.ram fill:00\npower-on.alignment 0\n"
                  "port0 gamepad\nport1 none\nport2 none\n")
        frame = "f . ........ -\n"
        event = "e 0 . R....... ........\n"
        common = ("search", self.rom, "--start-movie", path, "--buttons", "-",
                  "--goal", "eq:0010:00", "--max-depth", 0)
        for text in [
            event, frame + event, "savestate abc\n" + frame,
            "fraw 0 - - -\n", "f +04 ........ -\n", "microphone 1\n" + frame,
        ]:
            with self.subTest(prefix=text):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(header + text)
                proc = harness.ratnes(*common)
                self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
                self.assertIn(b"no verdict", proc.stderr)
                self.assertNotIn(b"found depth", proc.stdout)
                self.assertNotIn(b"none within", proc.stdout)
        # An explicitly empty prefix takes the power-on parameters alone.
        with open(path, "w", encoding="utf-8") as f:
            f.write(header + "savestate abc\n" + frame + event)
        witness = os.path.join(self.tmp.name, "empty.rnm")
        proc = harness.ratnes(*common, "--start-frames", 0, "--write-movie", witness)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        with open(witness, encoding="utf-8") as f:
            self.assertNotIn("savestate", f.read())
        # Unsupported input past the requested prefix cannot affect the root.
        with open(path, "w", encoding="utf-8") as f:
            f.write(header + frame + "f +04 ........ -\ne 100000 . R....... ........\n")
        proc = harness.ratnes(*common, "--start-frames", 1)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_witness_extras_and_power_settings(self):
        header = ("rnm 1\nregion ntsc\npower-on.ram fill:00\npower-on.alignment 0\n"
                  "port0 gamepad\nport1 none\nport2 none\n")
        fm2 = "version 3\nport0 1\nport1 0\nport2 0\n"
        for ext, source in (
            ("rnm", header + "extra unknown_key 1\nf . ........ -\n"),
            ("fm2", fm2 + "customKey 1\n|0|........|||\n"),
        ):
            start = os.path.join(self.tmp.name, "unknown." + ext)
            with open(start, "w", encoding="utf-8") as f:
                f.write(source)
            for label, prefix in (("all", []), ("one", ["--start-frames", 1]), ("zero", ["--start-frames", 0])):
                with self.subTest(extension=ext, prefix=prefix):
                    movie = os.path.join(self.tmp.name, f"unknown-{ext}-{label}.rnm")
                    proc = harness.ratnes(
                        "search", self.rom, "--start-movie", start, *prefix, "--buttons", "-",
                        "--goal", "eq:0010:00", "--max-depth", 0, "--write-movie", movie,
                    )
                    if not prefix or prefix[-1]:
                        self.assertEqual(proc.returncode, 3, proc.stderr + proc.stdout)
                        self.assertIn(b"no verdict", proc.stderr)
                        self.assertFalse(os.path.exists(movie))
                    else:
                        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
                        with open(movie, encoding="utf-8") as f:
                            self.assertNotIn("extra ", f.read())
                        replay = harness.ratnes("run", self.rom, "--movie", movie, "--frames", 0)
                        self.assertEqual(replay.returncode, 0, replay.stderr)

        # This explicitly supported extension must remain replayable.
        start = os.path.join(self.tmp.name, "known.rnm")
        with open(start, "w", encoding="utf-8") as f:
            f.write(header + "extra binary 0\nf . ........ -\n")
        movie = os.path.join(self.tmp.name, "known-out.rnm")
        proc = harness.ratnes(
            "search", self.rom, "--start-movie", start, "--buttons", "-",
            "--goal", "eq:0010:00", "--max-depth", 0, "--write-movie", movie,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertEqual(harness.ratnes("run", self.rom, "--movie", movie).returncode, 0)

    def test_verdict_mode_and_avoided_root(self):
        common = ("search", self.rom, "--start-movie", self.start_movie,
                  "--buttons", "-", "--goal", "eq:0010:04")
        for opts, verdict in (
            ([], b"none within depth 5\n"),
            (["--hold", 2], b"none within depth 5 (hold 2, unproved)\n"),
            (["--beam", 1, "--score", "0010"], b"not found within depth 5\n"),
        ):
            with self.subTest(opts=opts):
                proc = harness.ratnes(*common, "--max-depth", 5, *opts, "--avoid", "eq:0010:01")
                self.assertEqual(proc.returncode, 1, proc.stderr)
                self.assertIn(verdict, proc.stdout)
                self.assertIn(b"Root avoided", proc.stdout)
                self.assertNotIn(b"was tried", proc.stdout)
                self.assertNotIn(b"discarded states", proc.stdout)
                live = harness.ratnes(*common, "--max-depth", 0, *opts)
                self.assertEqual(live.returncode, 1, live.stderr)
                self.assertNotIn(b"Root avoided", live.stdout)
                self.assertIn(verdict.replace(b"depth 5", b"depth 0"), live.stdout)

    def test_exact_root_and_empty_frontier(self):
        common = ("search", self.rom, "--start-movie", self.start_movie, "--buttons", "R")
        for depth, goal, avoid, expected in [
            (0, "eq:0010:01", "eq:0010:02", b"found depth 0 moves\n"),
            (0, "eq:0010:02", "eq:0010:03", b"none within depth 0\n"),
            (4, "eq:0010:01", "eq:0010:01", b"none within depth 4\n"),
            # Every outgoing edge is cut. Even the largest depth can be
            # discharged by this one-row certificate. Avoid wins the tie.
            (2**64 - 1, "eq:0010:02", "eq:0010:02", b"none within depth 18446744073709551615\n"),
        ]:
            with self.subTest(depth=depth, goal=goal):
                proc = harness.ratnes(*common, "--max-depth", depth, "--goal", goal, "--avoid", avoid)
                self.assertEqual(proc.returncode, int(expected.startswith(b"none")), proc.stderr + proc.stdout)
                self.assertIn(expected, proc.stdout)
                self.assertNotIn(b"no verdict", proc.stderr)

    def test_hint_keeps_all_shorter_layers(self):
        common = ("search", self.rom, "--start-movie", self.start_movie,
                  "--buttons", "-,B,R,L,D,U", "--goal", "eq:0010:03", "--goal", "eq:0011:00")
        def search(*args, depth=2, status=0):
            p = harness.ratnes(*common, "--max-depth", depth, *args)
            self.assertEqual(p.returncode, status, p.stdout + p.stderr)
            if status in (0, 1):
                self.assertIn(b"CPU clock checked on the prefix and every replayed edge.", p.stdout)
            return p.stdout

        blind = search()
        guided = search("--hint", "R,R")
        self.assertIn(b"found depth 2 moves R,R", guided)
        self.assertIn(b"Every sequence of the given moves shorter than depth 2 was tried", guided)
        def layers(out):
            return [line for line in out.splitlines() if line.startswith(b"depth ")]
        self.assertEqual(layers(blind)[:1], layers(guided)[:1])
        self.assertEqual(len(layers(guided)), 2)
        self.assertIn(b"expanded 6 ", layers(guided)[0])
        self.assertIn(b"expanded 3 ", layers(guided)[1])
        a = int(re.search(rb"expanded (\d+)", layers(blind)[1])[1])
        self.assertGreater(a, 3)
        # One actual pad may have multiple spellings. A losing hint,
        # premature end or overlong proposal cannot replace the search.
        self.assertEqual(search("--hint", "RR,R"), guided)
        baseline = search(depth=3)
        for hint in ("R", "R,-", "-,R", "R,R,R"):
            with self.subTest(hint=hint):
                self.assertEqual(search("--hint", hint, depth=3), baseline)
        self.assertEqual(search("--hint", "R,R", depth=1, status=1), search(depth=1, status=1))
        # A cap on an earlier depth still prevents a minimum claim.
        limited = search("--hint", "R,R", "--max-states", 1, status=2)
        self.assertIn(b"stopped at depth 1", limited)
        self.assertNotIn(b"found depth", limited)
        # The hinted path goes through a forbidden intermediate state.
        safe = ("--avoid", "eq:0012:01")
        self.assertEqual(search(*safe, "--hint", "R,R", depth=2, status=1),
                         search(*safe, depth=2, status=1))
        # Two distinct routes can merge. Every earlier edge is checked
        # before the last hinted parent is used.
        out = os.path.join(self.tmp.name, "guided.rnm")
        answer = search(*safe, "--hint", "D,R,R,U", "--write-movie", out, depth=5)
        self.assertIn(b"found depth 4 moves D,R,R,U", answer)
        self.assertEqual(layers(answer)[:-1], layers(search(*safe, depth=5))[:-1])
        replay = harness.ratnes("run", self.rom, "--movie", out, "--peek", "0010,0011,0012")
        self.assertEqual(replay.returncode, 0, replay.stderr)
        for value in (b"0010=03", b"0011=00", b"0012=00"):
            self.assertIn(value, replay.stdout)

    def test_hint_rejects_alphabet_and_mode_changes(self):
        common = ("search", self.rom, "--start-movie", self.start_movie,
                  "--buttons", "-,R", "--goal", "eq:0010:03", "--max-depth", 3)
        for flags in [("--hint", "D"), ("--hint", "RB"), ("--hint", "R,R", "--hint", "R"),
                      ("--hint", "R", "--hold", 2), ("--hint", "R", "--beam", 2, "--score", "0010"),
                      ("--hint", ""), ("--hint", "R,"), ("--hint", "X")]:
            with self.subTest(flags=flags):
                proc = harness.ratnes(*common, *flags)
                self.assertNotEqual(proc.returncode, 0)
                self.assertNotIn(b"found depth", proc.stdout)
                self.assertNotIn(b"none within", proc.stdout)
                self.assertNotIn(b"CPU clock checked", proc.stdout)

    def test_exact_cap_counts_distinct_states(self):
        proc = harness.ratnes(
            "search", self.rom, "--start-movie", self.start_movie,
            "--buttons", "R,RR,R", "--goal", "eq:0010:04", "--max-depth", 1, "--max-states", 1,
        )
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn(b"depth 1 states 1 expanded 3 duplicates 2 avoided 0\n", proc.stdout)
        self.assertIn(b"none within depth 1\n", proc.stdout)

    def test_exact_against_every_short_movie(self):
        # Independent of save/restore, keys and the predecessor tree: start a
        # new console for every word, including every proper prefix.
        inputs = {"-": "........", "R": "R.......", "D": "..D....."}
        words = {}
        path = os.path.join(self.tmp.name, "word.rnm")
        for depth in range(3):
            for word in itertools.product(inputs, repeat=depth):
                write_empty_rnm(path)
                with open(path, "a", encoding="utf-8") as f:
                    for move in word:
                        f.write(f"f . {inputs[move]} -\n")
                replay = harness.ratnes("run", self.rom, "--movie", path, "--peek", "0010,0011,0012")
                self.assertEqual(replay.returncode, 0, replay.stderr)
                values = re.findall(rb"peek 001[012]=([0-9A-Fa-f]{2})", replay.stdout)
                self.assertEqual(len(values), 3, replay.stdout)
                x, y, trap = (int(value, 16) for value in values)
                words[word] = (x * 256 + y, trap)
        for safe in (False, True):
            for target in (0x100, 0x101, 0x200, 0x201, 0x300, 0x301):
                with self.subTest(safe=safe, target=target):
                    candidates = [word for word, (pos, _) in words.items() if pos == target
                                  and (not safe or all(words[word[:i]][1] == 0 for i in range(len(word) + 1)))]
                    args = (
                        "search", self.rom, "--start-movie", self.start_movie,
                        "--buttons", ",".join(inputs), "--max-depth", 2,
                        "--goal", f"ge:0010+0011:{target:X}", "--goal", f"le:0010+0011:{target:X}",
                        *(["--avoid", "ne:0012:00"] if safe else []),
                    )
                    proc = harness.ratnes(*args)
                    # Choose a different candidate where the shortest
                    # path is tied, and a bad route for negative cases.
                    proposal = candidates[-1] if candidates and candidates[-1] else ("R", "R")
                    guided = harness.ratnes(*args, "--hint", ",".join(proposal))
                    self.assertEqual(guided.returncode, proc.returncode, guided.stdout + guided.stderr)
                    if not candidates:
                        self.assertIn(b"none within depth 2\n", guided.stdout)
                        self.assertEqual(proc.returncode, 1, proc.stderr + proc.stdout)
                        self.assertIn(b"none within depth 2\n", proc.stdout)
                    else:
                        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
                        best = candidates[0]
                        allowed = [word for word in candidates if len(word) == len(best)]
                        answers = [b"found depth %d moves%s\n" % (
                            len(word), (" " + ",".join(word) if word else "").encode()) for word in allowed]
                        self.assertTrue(any(answer in guided.stdout for answer in answers), guided.stdout)
                        moves = " " + ",".join(best) if best else ""
                        self.assertIn(f"found depth {len(best)} moves{moves}\n".encode(), proc.stdout)

    def test_avoid_trap_finds_longer_path_and_deduplicates(self):
        out_movie = os.path.join(self.tmp.name, "safe.rnm")
        proc = harness.ratnes(
            "search", self.rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,B,R,L,D,U",
            "--goal", "eq:0010:03",
            "--goal", "eq:0011:00",
            "--avoid", "eq:0012:01",
            "--max-depth", 6,
            "--write-movie", out_movie,
        )
        stdout = proc.stdout.decode("utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr.decode(errors="replace") + stdout)

        self.assertIn("depth 1 states 3 expanded 6 duplicates 2 avoided 1\n", stdout)
        self.assertIn("including the goal. Any avoid match", stdout)
        self.assertIn("--avoid eq:0012:01", stdout)
        self.assertIn("found depth 4 moves D,R,R,U\n", stdout)

        replay = harness.ratnes("run", self.rom, "--movie", out_movie, "--peek", "0010,0011,0012")
        self.assertEqual(replay.returncode, 0, replay.stderr.decode(errors="replace"))
        r_out = replay.stdout.decode("utf-8")
        self.assertIn("peek 0010=03\n", r_out)
        self.assertIn("peek 0011=00\n", r_out)
        self.assertIn("peek 0012=00\n", r_out)

    def test_boards_without_a_comparison_of_their_own(self):
        """A program that never writes the goal's byte: one frame, one move and a proof that there is none."""
        with tempfile.TemporaryDirectory() as t:
            movie = os.path.join(t, "empty.rnm")
            write_empty_rnm(movie, frames=0)
            for mapper in (0, 5, 19, 28, 90, 180):
                rom = os.path.join(t, f"{mapper}.nes")
                with open(rom, "wb") as f:
                    f.write(make_rom(bytes.fromhex("4c0080"), prg_banks=2, mapper=mapper))
                done = harness.ratnes("search", rom, "--start-movie", movie, "--start-frames", 0, "--buttons", "-",
                              "--goal", "eq:0010:01", "--max-depth", 1)
                self.assertNotIn(b"no verdict", done.stdout + done.stderr, mapper)
                self.assertIn(b"none within depth 1", done.stdout, mapper)

    def test_unreachable_returns_none(self):
        proc = harness.ratnes(
            "search", self.rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,B,L",
            "--goal", "eq:0010:03",
            "--max-depth", 4,
        )
        stdout = proc.stdout.decode("utf-8")
        self.assertEqual(proc.returncode, 1, proc.stderr.decode(errors="replace") + stdout)
        self.assertIn("none within depth 4\n", stdout)
        self.assertIn("Every sequence of the given moves up to depth 4 was tried", stdout)
        self.assertNotIn("beam search", stdout.lower())

    def test_max_states_stops_with_exit_2(self):
        proc = harness.ratnes(
            "search", self.rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,B,R,L,D,U",
            "--goal", "eq:0010:04",
            "--goal", "eq:0011:01",
            "--max-depth", 6,
            "--max-states", 2,
        )
        stdout = proc.stdout.decode("utf-8")
        self.assertEqual(proc.returncode, 2, proc.stderr.decode(errors="replace") + stdout)
        self.assertRegex(stdout, r"stopped at depth \d+: layer exceeds 2 states\n")
        self.assertNotIn("found depth", stdout)

    def test_beam_dead_end_narrow_misses_wider_finds_and_replays(self):
        # Exhaustive baseline finds D,R,R,R,R at depth 5.
        exh = harness.ratnes(
            "search", self.dead_end_rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,R,D",
            "--goal", "eq:0010:04",
            "--goal", "eq:0011:01",
            "--max-depth", 6,
        )
        exh_out = exh.stdout.decode("utf-8")
        self.assertEqual(exh.returncode, 0, exh.stderr.decode(errors="replace") + exh_out)
        self.assertIn("found depth 5 moves D,R,R,R,R\n", exh_out)

        # Narrow beam (--beam 1) chases the dead-end high score and finds nothing.
        narrow = harness.ratnes(
            "search", self.dead_end_rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,R,D",
            "--goal", "eq:0010:04",
            "--goal", "eq:0011:01",
            "--max-depth", 6,
            "--beam", 1,
            "--score", "0012",
        )
        n_out = narrow.stdout.decode("utf-8")
        self.assertEqual(narrow.returncode, 1, narrow.stderr.decode(errors="replace") + n_out)
        self.assertIn("depth 1 states 3 kept 1 best 65 expanded 3 duplicates 0 avoided 0\n", n_out)
        self.assertIn("not found within depth 6\n", n_out)
        self.assertIn("Beam search discarded states", n_out)
        self.assertNotIn("Every sequence of the given moves", n_out)

        # Wider beam (--beam 3) finds the shortest path and replays to the goal.
        out_movie = os.path.join(self.tmp.name, "beam_win.rnm")
        wide = harness.ratnes(
            "search", self.dead_end_rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,R,D",
            "--goal", "eq:0010:04",
            "--goal", "eq:0011:01",
            "--max-depth", 6,
            "--beam", 3,
            "--score", "0012",
            "--write-movie", out_movie,
        )
        w_out = wide.stdout.decode("utf-8")
        self.assertEqual(wide.returncode, 0, wide.stderr.decode(errors="replace") + w_out)
        self.assertIn("depth 1 states 3 kept 3 best 65 expanded 3 duplicates 0 avoided 0\n", w_out)
        self.assertIn("found depth 5 frames 5 moves D,R,R,R,R\n", w_out)
        self.assertIn("This movie reaches the goal, which replaying it confirms.", w_out)
        self.assertIn("discarded states", w_out)
        self.assertNotIn("Every sequence of the given moves", w_out)

        replay = harness.ratnes("run", self.dead_end_rom, "--movie", out_movie, "--peek", "0010,0011,0012")
        self.assertEqual(replay.returncode, 0, replay.stderr.decode(errors="replace"))
        r_out = replay.stdout.decode("utf-8")
        self.assertIn("peek 0010=04\n", r_out)
        self.assertIn("peek 0011=01\n", r_out)
        self.assertEqual(count_rnm_frames(out_movie), 3 + 5)

    def test_beam_preserves_order_and_partial_holds_on_many_workers(self):
        # Enough children to split the layer, including inputs that produce
        # the same key, ties and a winner partway through a held move.
        for hold, cap in ((1, 1000), (2, 1000), (3, 1000), (1, 3)):
            traces = []
            for threads in (1, 2, 5):
                movie = Path(self.tmp.name) / f"workers-{hold}-{cap}-{threads}.rnm"
                proc = harness.ratnes(
                    "search", self.dead_end_rom, "--start-movie", self.start_movie,
                    "--buttons", "-,R,D,A,B,L,U,RA,RB,DA,DB,LA,LB,UA,UB,AB",
                    "--goal", "eq:0010:04", "--goal", "eq:0011:01",
                    "--avoid", "eq:0010:07", "--beam", 12, "--score", "0012",
                    "--max-depth", 7, "--hold", hold, "--max-states", cap,
                    "--threads", threads, "--write-movie", movie)
                self.assertIn(proc.returncode, (0, 1, 2), proc.stderr)
                traces.append((proc.returncode, proc.stdout, proc.stderr,
                               movie.read_bytes() if movie.exists() else None))
            with self.subTest(hold=hold, cap=cap):
                self.assertEqual(traces[0], traces[1])
                self.assertEqual(traces[0], traces[2])
                if cap == 3:
                    self.assertEqual(traces[0][0], 2)
                elif hold == 1:
                    self.assertEqual(traces[0][0], 0)
                    self.assertIsNotNone(traces[0][3])

    def test_beam_workers_require_a_valid_count_and_a_beam(self):
        args = ("search", self.rom, "--start-movie", self.start_movie, "--buttons", "-,R",
                "--goal", "eq:0010:04", "--max-depth", 2)
        for flags in (("--threads", 2), ("--threads", 0, "--beam", 2, "--score", "0010"),
                      ("--threads", 65, "--beam", 2, "--score", "0010"),
                      ("--threads", 1, "--threads", 2, "--beam", 2, "--score", "0010")):
            proc = harness.ratnes(*args, *flags)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn(b"--threads", proc.stderr)
            self.assertNotIn(b"found depth", proc.stdout)

    def test_beam_strobe_boundaries_match_independent_frames(self):
        # With OUT0 low a read is of an earlier latch. With OUT0 high it
        # sees the current input even if the frame never writes the strobe.
        # https://www.nesdev.org/wiki/Controller_reading
        for strobe, start, hold in ((0, 3, 1), (0, 0, 3), (1, 3, 2), (1, 0, 1)):
            image = Path(self.tmp.name) / "latch.nes"
            image.write_bytes(make_rom(bytes([
                0x78, 0xA9, strobe, 0x8D, 0x16, 0x40,  # SEI, LDA #strobe, STA $4016
                0xAD, 0x16, 0x40, 0x29, 1, 0x85, 0x10,  # $10 = $4016 & 1
                0x4C, 6, 0x80,
            ])))
            args = ("search", image, "--start-movie", self.start_movie, "--start-frames", start,
                    "--buttons", "-,R,L,D,U,B,RB,LB,UB,DB,A,RA,LA,UA,DA,AB", "--goal", "eq:0010:02",
                    "--beam", 32, "--score", "0010", "--max-depth", 3, "--hold", hold)
            one = harness.ratnes(*args, "--threads", 1)
            many = harness.ratnes(*args, "--threads", 2)
            with self.subTest(strobe=strobe, start=start, hold=hold):
                self.assertEqual(one.returncode, 1, one.stderr)
                self.assertEqual(many.returncode, 1, many.stderr)
                self.assertEqual(one.stdout, many.stdout)
                self.assertIn(b"depth 3 states", many.stdout)
                self.assertIn(b"states 16" if strobe else b"states 1 kept", many.stdout)

    def test_beam_first_layer_against_cycle_replays(self):
        # The serial and threaded beam can both reuse work. Independently
        # replay every choice from power-on, tracking coverage by CPU cycle.
        d = Path(self.tmp.name)
        candidate = d / "choice.rnm"
        moves = "-,R,L,D,U,B,RB,LB,UB,DB,A,RA,LA,UA,DA,AB"
        for rom, start, hold in ((self.rom, 3, 1), (self.dead_end_rom, 0, 4),
                                 (self.dead_end_rom, 3, 2)):
            keys, scores = set(), []
            for move in moves.split(","):
                write_empty_rnm(candidate, start)
                row = "".join(c if c in move else "." for c in "RLDUTSBA")
                with candidate.open("a", encoding="utf-8") as f:
                    f.write(f"f . {row} -\n" * hold)
                proc = harness.ratnes("run", rom, "--movie", candidate, "--frames", start + hold,
                                      "--coverage", d / "seen", "--peek", "0010", "--save-key", d / "key")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                keys.add((d / "key").read_bytes())
                scores.append(int(re.search(rb"peek 0010=(..)", proc.stdout)[1], 16))
            for threads in (1, 2):
                with self.subTest(rom=rom, start=start, threads=threads):
                    proc = harness.ratnes("search", rom, "--start-movie", self.start_movie,
                                          "--start-frames", start, "--buttons", moves,
                                          "--goal", "eq:0000:00", "--goal", "eq:0000:01",
                                          "--beam", 16, "--score", "0010", "--max-depth", 1,
                                          "--hold", hold, "--threads", threads)
                    self.assertEqual(proc.returncode, 1, proc.stderr)
                    expected = (f"depth 1 states {len(keys)} kept {len(keys)} best {max(scores):02X} "
                                f"expanded {16 * hold} duplicates {16 - len(keys)} avoided 0")
                    self.assertIn(expected, proc.stdout.decode())

    def test_beam_max_states_applies_before_selection(self):
        proc = harness.ratnes(
            "search", self.dead_end_rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,R,D",
            "--goal", "eq:0010:04",
            "--goal", "eq:0011:01",
            "--max-depth", 6,
            "--beam", 1,
            "--score", "0012",
            "--max-states", 2,
        )
        stdout = proc.stdout.decode("utf-8")
        self.assertEqual(proc.returncode, 2, proc.stderr.decode(errors="replace") + stdout)
        self.assertRegex(stdout, r"stopped at depth 1: layer exceeds 2 states\n")

    def test_hold_partial_goal_movie_and_exhaustive_claim(self):
        # Goal eq:0010:02 is reached on frame 1 of a 2-frame hold of R.
        out_one = os.path.join(self.tmp.name, "hold_partial.rnm")
        proc1 = harness.ratnes(
            "search", self.rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,R,D",
            "--goal", "eq:0010:02",
            "--max-depth", 4,
            "--hold", 2,
            "--write-movie", out_one,
        )
        out1 = proc1.stdout.decode("utf-8")
        self.assertEqual(proc1.returncode, 0, proc1.stderr.decode(errors="replace") + out1)
        self.assertIn("found depth 1 frames 1 moves R\n", out1)
        self.assertIn("held 2 frames each", out1)
        self.assertNotIn("beam search", out1.lower())
        self.assertEqual(count_rnm_frames(out_one), 3 + 1)

        replay1 = harness.ratnes("run", self.rom, "--movie", out_one, "--peek", "0010")
        self.assertEqual(replay1.returncode, 0, replay1.stderr.decode(errors="replace"))
        self.assertIn("peek 0010=02\n", replay1.stdout.decode("utf-8"))

        # Goal eq:0010:04 takes 2 steps of hold=2, stopping after frame 1 of step 2 -> 3 frames.
        out_two = os.path.join(self.tmp.name, "hold_three_frames.rnm")
        proc2 = harness.ratnes(
            "search", self.rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,R,D",
            "--goal", "eq:0010:04",
            "--max-depth", 4,
            "--hold", 2,
            "--write-movie", out_two,
        )
        out2 = proc2.stdout.decode("utf-8")
        self.assertEqual(proc2.returncode, 0, proc2.stderr.decode(errors="replace") + out2)
        self.assertIn("found depth 2 frames 3 moves R,R\n", out2)
        self.assertIn("held 2 frames each", out2)
        self.assertEqual(count_rnm_frames(out_two), 3 + 3)

        replay2 = harness.ratnes("run", self.rom, "--movie", out_two, "--peek", "0010")
        self.assertEqual(replay2.returncode, 0, replay2.stderr.decode(errors="replace"))
        self.assertIn("peek 0010=04\n", replay2.stdout.decode("utf-8"))

    def test_invalid_beam_and_hold_arguments_refused(self):
        base = [
            "search", self.rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,R",
            "--goal", "eq:0010:03",
            "--max-depth", 4,
        ]
        bad_cases = [
            ["--beam", 2],                        # --beam without --score
            ["--score", "0010"],                  # --score without --beam
            ["--score-min"],                      # --score-min without --beam
            ["--beam", 0, "--score", "0010"],     # --beam 0
            ["--hold", 0],                        # --hold 0
        ]
        for extra in bad_cases:
            with self.subTest(extra=extra):
                proc = harness.ratnes(*(base + extra))
                self.assertNotEqual(proc.returncode, 0, f"expected failure for {extra}")


if __name__ == "__main__":
    unittest.main()
