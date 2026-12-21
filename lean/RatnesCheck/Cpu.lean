/-
  SingleStepTests `nes6502` v1 differential checker for the exported Lean CPU model.

  Reads the `CCHK` v1 binary test-case stream (same wire format as `tools/cpucheck`)
  from stdin (or from file paths given as command-line arguments) and runs each test
  case against the mechanically exported `RatnesModel.Cpu` definitions:
    1. Pin-level cycle-by-cycle model (`CycleStep.core_pins` +
       `CycleStep.core_clock_official` / `Unofficial.core_clock_unoff`), comparing
       every cycle's `(addr, data, write)` access, instruction termination at `PhFetch`,
       final registers (`pc, s, a, x, y, p`), and final RAM.
    2. Cross-check against Layer 2/3 pure-memory definitions (`Instructions.exec_instr`
       + `Cycles.trace_instr`, or `Unofficial.exec_unoff_instr` +
       `Unofficial.trace_unoff_instr`) on every specified opcode.

  Also exposes pure, total `checkCase` so individual cases can be run or proved
  directly in Lean.
-/
import RatnesModel

namespace RatnesCheck.Cpu

open RatnesModel.Cpu.Ops (norm_p)
open RatnesModel.Cpu.Instructions (Regs State Mem decode_official exec_instr)
open RatnesModel.Cpu.Cycles (BusOp Read Write trace_instr)
open RatnesModel.Cpu.CycleStep
  (Core CpuPhase PhFetch PhJammed core_pins core_clock_official fetch_core is_official_opcode)
open RatnesModel.Cpu.Unofficial
  (decode_unofficial exec_unoff_instr trace_unoff_instr core_clock_unoff is_unoff_opcode
   decode_extra exec_extra_instr trace_extra_instr core_clock_extra is_extra_opcode
   is_jam_opcode jam_trace)

structure CycleExpect where
  addr : Nat
  data : Nat
  write : Bool

structure TestCase where
  opcode : Nat
  name : String
  initPc : Nat
  initS : Nat
  initA : Nat
  initX : Nat
  initY : Nat
  initP : Nat
  finalPc : Nat
  finalS : Nat
  finalA : Nat
  finalX : Nat
  finalY : Nat
  finalP : Nat
  initRam : List (Nat × Nat)
  finalRam : List (Nat × Nat)
  cycles : List CycleExpect

def hexByte (n : Nat) : String :=
  let digits := #['0', '1', '2', '3', '4', '5', '6', '7', '8', '9', 'A', 'B', 'C', 'D', 'E', 'F']
  let hi := digits[(n / 16) % 16]!
  let lo := digits[n % 16]!
  String.mk [hi, lo]

def hexWord (n : Nat) : String :=
  hexByte ((n / 256) % 256) ++ hexByte (n % 256)

def isFetchPhase : CpuPhase → Bool
  | PhFetch => true
  | _ => false

def isJammedPhase : CpuPhase → Bool
  | PhJammed => true
  | _ => false

def ramLookup : List (Nat × Nat) → Nat → Nat
  | [], _ => 0
  | (a, v) :: rest, addr =>
    if a == addr then v else ramLookup rest addr

def ramWrite (ram : List (Nat × Nat)) (addr val : Nat) : List (Nat × Nat) :=
  (addr, val % 256) :: ram

/-- Step one SingleStepTests cycle list against `core_pins` and `stepClock`. -/
def runTraceCycles
    (stepClock : Core → Nat → Core)
    (cycles : List CycleExpect)
    (idx : Nat)
    (c : Core)
    (ram : List (Nat × Nat)) : Except String (Core × List (Nat × Nat)) :=
  match cycles with
  | [] => Except.ok (c, ram)
  | exp :: rest =>
    if idx > 0 && isFetchPhase c.phase then
      Except.error s!"instruction ended early, before cycle {idx}"
    else
      match core_pins c with
      | Read addr =>
        if exp.write then
          Except.error s!"cycle {idx} dir got=read want=write"
        else if addr != exp.addr then
          Except.error s!"cycle {idx} addr got={hexWord addr} want={hexWord exp.addr}"
        else
          let bus := ramLookup ram addr
          if bus != exp.data then
            Except.error s!"cycle {idx} read data got={hexByte bus} want={hexByte exp.data}"
          else
            runTraceCycles stepClock rest (idx + 1) (stepClock c bus) ram
      | Write addr val =>
        if !exp.write then
          Except.error s!"cycle {idx} dir got=write want=read"
        else if addr != exp.addr then
          Except.error s!"cycle {idx} addr got={hexWord addr} want={hexWord exp.addr}"
        else if val != exp.data then
          Except.error s!"cycle {idx} write data got={hexByte val} want={hexByte exp.data}"
        else
          let ram' := ramWrite ram addr val
          runTraceCycles stepClock rest (idx + 1) (stepClock c val) ram'

def checkFinalRam (ram : List (Nat × Nat)) : List (Nat × Nat) → Except String Unit
  | [] => Except.ok ()
  | (addr, want) :: rest =>
    let got := ramLookup ram addr
    if got != want then
      Except.error s!"final ram[{hexWord addr}] got={hexByte got} want={hexByte want}"
    else
      checkFinalRam ram rest

def checkFinalRegs (c : Core) (tc : TestCase) : Except String Unit :=
  if c.pc != tc.finalPc then
    Except.error s!"final pc got={hexWord c.pc} want={hexWord tc.finalPc}"
  else if c.s != tc.finalS then
    Except.error s!"final s got={hexByte c.s} want={hexByte tc.finalS}"
  else if c.a != tc.finalA then
    Except.error s!"final a got={hexByte c.a} want={hexByte tc.finalA}"
  else if c.x != tc.finalX then
    Except.error s!"final x got={hexByte c.x} want={hexByte tc.finalX}"
  else if c.y != tc.finalY then
    Except.error s!"final y got={hexByte c.y} want={hexByte tc.finalY}"
  else if Nat.land c.p 0x30 != 0x20 then
    Except.error s!"final p invariant violated got={hexByte c.p}"
  else
    let wantP := norm_p tc.finalP
    if c.p != wantP then
      Except.error s!"final p got={hexByte c.p} want={hexByte wantP}"
    else
      Except.ok ()

/-- Compare Layer 3 `List BusOp` against recorded cycle expectations (address + write value). -/
def checkTraceOps (idx : Nat) : List BusOp → List CycleExpect → Except String Unit
  | [], [] => Except.ok ()
  | [], _ :: _ => Except.error s!"spec trace ended early at cycle {idx}"
  | _ :: _, [] => Except.error s!"spec trace has extra cycle at {idx}"
  | Read a :: ops, exp :: exps =>
    if exp.write then
      Except.error s!"spec trace cycle {idx} dir got=read want=write"
    else if a != exp.addr then
      Except.error s!"spec trace cycle {idx} addr got={hexWord a} want={hexWord exp.addr}"
    else
      checkTraceOps (idx + 1) ops exps
  | Write a d :: ops, exp :: exps =>
    if !exp.write then
      Except.error s!"spec trace cycle {idx} dir got=write want=read"
    else if a != exp.addr then
      Except.error s!"spec trace cycle {idx} addr got={hexWord a} want={hexWord exp.addr}"
    else if d != exp.data then
      Except.error s!"spec trace cycle {idx} write data got={hexByte d} want={hexByte exp.data}"
    else
      checkTraceOps (idx + 1) ops exps

def checkArchFinal (st : State) (tc : TestCase) : Except String Unit :=
  let r := st.regs
  let wantP := norm_p tc.finalP
  if r.pc != tc.finalPc || r.s != tc.finalS || r.a != tc.finalA ||
     r.x != tc.finalX || r.y != tc.finalY || r.p != wantP then
    Except.error
      s!"Layer2 exec_instr regs mismatch (pc={hexWord r.pc} s={hexByte r.s} a={hexByte r.a} x={hexByte r.x} y={hexByte r.y} p={hexByte r.p})"
  else
    let rec go : List (Nat × Nat) → Except String Unit
      | [] => Except.ok ()
      | (addr, want) :: rest =>
        if st.mem addr != want then
          Except.error s!"Layer2 exec_instr ram[{hexWord addr}] got={hexByte (st.mem addr)} want={hexByte want}"
        else
          go rest
    go tc.finalRam

/-- SingleStepTests `nes6502` v1 magic constant for `ANE` (`$8B`) and `LXA` (`$AB`).
Note: the console default for `lxa_magic` is `$FF` (`docs/nondeterminism.md`), which
differs from SingleStepTests's `$EE`. -/
def defaultAneMagic : Nat := 0xEE
def defaultLxaMagic : Nat := 0xEE

/-- Run one SingleStepTests case against the exported Lean CPU model.
`rdyDropped` is always `false` here because SingleStepTests records single
instructions without DMA stalls on the preceding dummy read. -/
def checkCaseWith (aneMagic lxaMagic : Nat) (tc : TestCase) : Except String Unit :=
  let rdyDropped := false
  let initRegs : Regs := {
    a := tc.initA,
    x := tc.initX,
    y := tc.initY,
    s := tc.initS,
    p := norm_p tc.initP,
    pc := tc.initPc
  }
  let initCore : Core := fetch_core initRegs
  let opByte := ramLookup tc.initRam tc.initPc
  let official := is_official_opcode opByte
  let unoff := is_unoff_opcode opByte
  let extra := is_extra_opcode opByte
  if !official && !unoff && !extra then
    Except.error s!"unspecified opcode {hexByte opByte} (not in specs/Instructions or specs/Unofficial)"
  else
    let stepClock :=
      if official then core_clock_official
      else if unoff then core_clock_unoff
      else core_clock_extra aneMagic lxaMagic rdyDropped
    let isJam := extra && is_jam_opcode opByte
    match runTraceCycles stepClock tc.cycles 0 initCore tc.initRam with
    | Except.error e => Except.error e
    | Except.ok (finalCore, finalRam) =>
      let termOk := if isJam then isJammedPhase finalCore.phase else isFetchPhase finalCore.phase
      if !termOk then
        if isJam then
          Except.error "JAM instruction did not end in PhJammed"
        else
          Except.error "instruction did not end where the trace does"
      else
        match checkFinalRegs finalCore tc with
        | Except.error e => Except.error e
        | Except.ok () =>
          match checkFinalRam finalRam tc.finalRam with
          | Except.error e => Except.error e
          | Except.ok () =>
            -- Also cross-check Layer 2/3 pure-memory `trace_*` and `exec_*`.
            let initMem : Mem := fun a => ramLookup tc.initRam a
            let st0 : State := { regs := initRegs, mem := initMem }
            if official then
              match decode_official opByte with
              | none => Except.error "internal: decode_official returned none"
              | some instr =>
                match checkTraceOps 0 (trace_instr st0 instr) tc.cycles with
                | Except.error e => Except.error e
                | Except.ok () => checkArchFinal (exec_instr st0 instr) tc
            else if unoff then
              match decode_unofficial opByte with
              | none => Except.error "internal: decode_unofficial returned none"
              | some instr =>
                match checkTraceOps 0 (trace_unoff_instr st0 instr) tc.cycles with
                | Except.error e => Except.error e
                | Except.ok () => checkArchFinal (exec_unoff_instr st0 instr) tc
            else
              match decode_extra opByte with
              | none => Except.error "internal: decode_extra returned none"
              | some instr =>
                let trace :=
                  if isJam then jam_trace tc.initPc tc.cycles.length
                  else trace_extra_instr rdyDropped st0 instr
                match checkTraceOps 0 trace tc.cycles with
                | Except.error e => Except.error e
                | Except.ok () => checkArchFinal (exec_extra_instr aneMagic lxaMagic rdyDropped st0 instr) tc

def checkCase (tc : TestCase) : Except String Unit :=
  checkCaseWith defaultAneMagic defaultLxaMagic tc

-- ---------------------------------------------------------------------------
-- Binary `CCHK` v1 stream reader (matches `tools/cpucheck/src/main.rt`)
-- ---------------------------------------------------------------------------

structure Cursor where
  buf : ByteArray
  pos : Nat

def Cursor.readU8 (cur : Cursor) : Option (Nat × Cursor) :=
  if h : cur.pos < cur.buf.size then
    some ((cur.buf.get cur.pos h).toNat, { cur with pos := cur.pos + 1 })
  else
    none

def Cursor.readU16 (cur : Cursor) : Option (Nat × Cursor) := do
  let (lo, cur) ← cur.readU8
  let (hi, cur) ← cur.readU8
  some (lo + hi * 256, cur)

def Cursor.readName (cur : Cursor) (len : Nat) : Option (String × Cursor) :=
  let rec go (n : Nat) (c : Cursor) (acc : List Char) : Option (String × Cursor) :=
    match n with
    | 0 => some (String.mk acc.reverse, c)
    | Nat.succ k => do
      let (b, c') ← c.readU8
      let ch := if b >= 0x20 && b < 0x7F then Char.ofNat b else '?'
      go k c' (ch :: acc)
  go len cur []

def Cursor.readRamPairs (cur : Cursor) (count : Nat) : Option (List (Nat × Nat) × Cursor) :=
  let rec go (n : Nat) (c : Cursor) (acc : List (Nat × Nat)) : Option (List (Nat × Nat) × Cursor) :=
    match n with
    | 0 => some (acc.reverse, c)
    | Nat.succ k => do
      let (addr, c) ← c.readU16
      let (val, c) ← c.readU8
      go k c ((addr, val) :: acc)
  go count cur []

def Cursor.readCycles (cur : Cursor) (count : Nat) : Option (List CycleExpect × Cursor) :=
  let rec go (n : Nat) (c : Cursor) (acc : List CycleExpect) : Option (List CycleExpect × Cursor) :=
    match n with
    | 0 => some (acc.reverse, c)
    | Nat.succ k => do
      let (addr, c) ← c.readU16
      let (data, c) ← c.readU8
      let (wr, c) ← c.readU8
      go k c ({ addr := addr, data := data, write := wr != 0 } :: acc)
  go count cur []

def readCase (cur : Cursor) : Option (TestCase × Cursor) := do
  let (opcode, cur) ← cur.readU8
  let (nameLen, cur) ← cur.readU8
  let (name, cur) ← cur.readName nameLen
  let (initPc, cur) ← cur.readU16
  let (initS, cur) ← cur.readU8
  let (initA, cur) ← cur.readU8
  let (initX, cur) ← cur.readU8
  let (initY, cur) ← cur.readU8
  let (initP, cur) ← cur.readU8
  let (finalPc, cur) ← cur.readU16
  let (finalS, cur) ← cur.readU8
  let (finalA, cur) ← cur.readU8
  let (finalX, cur) ← cur.readU8
  let (finalY, cur) ← cur.readU8
  let (finalP, cur) ← cur.readU8
  let (initRamCount, cur) ← cur.readU16
  let (initRam, cur) ← cur.readRamPairs initRamCount
  let (finalRamCount, cur) ← cur.readU16
  let (finalRam, cur) ← cur.readRamPairs finalRamCount
  let (cycleCount, cur) ← cur.readU16
  let (cycles, cur) ← cur.readCycles cycleCount
  some ({
    opcode := opcode,
    name := name,
    initPc := initPc,
    initS := initS,
    initA := initA,
    initX := initX,
    initY := initY,
    initP := initP,
    finalPc := finalPc,
    finalS := finalS,
    finalA := finalA,
    finalX := finalX,
    finalY := finalY,
    finalP := finalP,
    initRam := initRam,
    finalRam := finalRam,
    cycles := cycles
  }, cur)

def parseHeader (buf : ByteArray) : Except String Cursor :=
  if buf.size < 8 then
    Except.error "ratnes-cpu-check: truncated header"
  else if buf.get! 0 != 'C'.toNat.toUInt8 ||
          buf.get! 1 != 'C'.toNat.toUInt8 ||
          buf.get! 2 != 'H'.toNat.toUInt8 ||
          buf.get! 3 != 'K'.toNat.toUInt8 ||
          buf.get! 4 != 1 then
    Except.error "ratnes-cpu-check: bad header"
  else
    Except.ok { buf := buf, pos := 8 }

def readAllStdin : IO ByteArray := do
  let stdin ← IO.getStdin
  let mut acc := ByteArray.empty
  while true do
    let chunk ← stdin.read 65536
    if chunk.isEmpty then break
    acc := acc ++ chunk
  return acc

def parseHexByte (s : String) : Option Nat :=
  let digits := s.toList
  let parseDigit (c : Char) : Option Nat :=
    if '0' ≤ c && c ≤ '9' then some (c.toNat - '0'.toNat)
    else if 'a' ≤ c && c ≤ 'f' then some (10 + c.toNat - 'a'.toNat)
    else if 'A' ≤ c && c ≤ 'F' then some (10 + c.toNat - 'A'.toNat)
    else none
  match digits with
  | [] => none
  | _ => digits.foldlM (fun acc c => do let d ← parseDigit c; pure (acc * 16 + d)) 0

def runStream (buf : ByteArray) (maxErrors : Nat := 50)
    (aneMagic : Nat := defaultAneMagic) (lxaMagic : Nat := defaultLxaMagic) :
    IO (Nat × Nat × Array Nat × Array Nat) := do
  let cur0 ← match parseHeader buf with
    | Except.ok c => pure c
    | Except.error msg => throw (IO.userError msg)
  let mut cur := cur0
  let mut total : Nat := 0
  let mut failed : Nat := 0
  let mut printed : Nat := 0
  let mut opTotal : Array Nat := Array.replicate 256 0
  let mut opPass : Array Nat := Array.replicate 256 0
  while cur.pos < cur.buf.size do
    match readCase cur with
    | none => throw (IO.userError "ratnes-cpu-check: truncated case record")
    | some (tc, cur') =>
      cur := cur'
      total := total + 1
      let op := tc.opcode % 256
      opTotal := opTotal.set! op (opTotal[op]! + 1)
      match checkCaseWith aneMagic lxaMagic tc with
      | Except.ok () =>
        opPass := opPass.set! op (opPass[op]! + 1)
      | Except.error reason =>
        failed := failed + 1
        if printed < maxErrors then
          IO.println s!"FAIL op={hexByte tc.opcode} case=\"{tc.name}\" {reason}"
          printed := printed + 1
  return (total, failed, opTotal, opPass)

end RatnesCheck.Cpu

/-- The command-line driver of `ratnes-cpu-check`. The executable's root is
`RatnesCpuMain`, not this module: a module that is both imported by the
`RatnesCheck` library and an executable root is built twice by Lake, and the two
builds can collide on its object file. -/
def RatnesCheck.Cpu.runCli (args : List String) : IO UInt32 := do
  let mut summary := false
  let mut aneMagic := RatnesCheck.Cpu.defaultAneMagic
  let mut lxaMagic := RatnesCheck.Cpu.defaultLxaMagic
  let mut files : List String := []
  let mut rest := args
  while !rest.isEmpty do
    match rest with
    | "--summary" :: tail =>
      summary := true
      rest := tail
    | "--ane-magic" :: val :: tail =>
      match RatnesCheck.Cpu.parseHexByte val with
      | some n => aneMagic := n % 256
      | none => throw (IO.userError s!"ratnes-cpu-check: bad --ane-magic value: {val}")
      rest := tail
    | "--lxa-magic" :: val :: tail =>
      match RatnesCheck.Cpu.parseHexByte val with
      | some n => lxaMagic := n % 256
      | none => throw (IO.userError s!"ratnes-cpu-check: bad --lxa-magic value: {val}")
      rest := tail
    | a :: tail =>
      files := files ++ [a]
      rest := tail
    | [] => break

  let mut totalAll : Nat := 0
  let mut failedAll : Nat := 0
  let mut opTotalAll : Array Nat := Array.replicate 256 0
  let mut opPassAll : Array Nat := Array.replicate 256 0

  let buffers : List ByteArray ←
    if files.isEmpty then
      pure [← RatnesCheck.Cpu.readAllStdin]
    else
      files.mapM (fun path => IO.FS.readBinFile ⟨path⟩)

  for buf in buffers do
    let (tot, fl, ot, op) ←
      RatnesCheck.Cpu.runStream buf (if summary then 0 else 50) aneMagic lxaMagic
    totalAll := totalAll + tot
    failedAll := failedAll + fl
    for i in [:256] do
      opTotalAll := opTotalAll.set! i (opTotalAll[i]! + ot[i]!)
      opPassAll := opPassAll.set! i (opPassAll[i]! + op[i]!)

  if summary then
    for i in [:256] do
      let t := opTotalAll[i]!
      let p := opPassAll[i]!
      if t > 0 && p < t then
        IO.println s!"OP {RatnesCheck.Cpu.hexByte i}: {p}/{t}"

  let passedAll := totalAll - failedAll
  IO.println s!"ratnes-cpu-check: passed {passedAll}/{totalAll} cases ({failedAll} failed)"
  return if failedAll == 0 then 0 else 1
