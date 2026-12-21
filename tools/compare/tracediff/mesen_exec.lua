-- Mesen 2.1.1 instruction trace script for tools/compare/tracediff.
--
-- Environment variables:
--   RATNES_TRACE_OUT         Output path for instruction trace ("-" for stdout).
--   RATNES_TRACE_PAD         Optional path to a .pad file.
--   RATNES_TRACE_FRAMES      Stop after this many completed frames (default: pad length).
--   RATNES_TRACE_START_FRAME First frame to emit full lines for (default: 0).
--   RATNES_TRACE_HEAD_COUNT  Also emit the first N instructions of frame 0 (default: 0).
--   RATNES_TRACE_OFFSET      Input offset D: pad line k applies to frame k + D (default: 0).
--   RATNES_TRACE_WITH_OP     If "1", append OP:xx,yy,zz using side-effect-free nesDebug reads.
--   RATNES_TRACE_WITH_RD     If "1", append RD:aaaa=vv for non-opcode reads inside emitted frames.
--   RATNES_TRACE_DIGEST_OUT  Optional path to write per-frame instruction counts and FNV-1a hashes.
--   RATNES_MESEN_START       Optional "DOT/CYCLES[/BITS/TIMER]": as the first instruction (at
--                            the reset vector) executes, set ppu.cycle = DOT, cpu.cycleCount =
--                            CYCLES and, with BITS and TIMER, the DMC's bitsRemaining and timer,
--                            once, before it is recorded (runner.py --mesen-start).
--   RATNES_MESEN_RESET_LEAD  Frames by which emu.reset() is requested ahead of the pad line
--                            that carries ' reset' (default 2; runner.py --reset-lead).

local out_path = os.getenv("RATNES_TRACE_OUT") or "-"
local pad_path = os.getenv("RATNES_TRACE_PAD")
local frames_env = os.getenv("RATNES_TRACE_FRAMES")
local start_env = os.getenv("RATNES_TRACE_START_FRAME")
local head_env = os.getenv("RATNES_TRACE_HEAD_COUNT")
local offset_env = os.getenv("RATNES_TRACE_OFFSET")
local with_op = (os.getenv("RATNES_TRACE_WITH_OP") == "1")
local with_rd = (os.getenv("RATNES_TRACE_WITH_RD") == "1")
local digest_path = os.getenv("RATNES_TRACE_DIGEST_OUT")
-- Block digests (tracediff/blocks.py computes the same for ratnes): one line
-- "index frame digest" per RATNES_TRACE_BLOCK_INSNS instructions from power-on.
local blocks_path = os.getenv("RATNES_TRACE_BLOCKS_OUT")
local block_insns = tonumber(os.getenv("RATNES_TRACE_BLOCK_INSNS") or "") or 4096
-- RATNES_TRACE_BLOCK_FIELDS=pc digests the PC alone (tracediff/blocks.py fields="pc").
local blocks_pc_only = (os.getenv("RATNES_TRACE_BLOCK_FIELDS") or "full") == "pc"
local mesen_start_env = os.getenv("RATNES_MESEN_START")
local reset_lead = tonumber(os.getenv("RATNES_MESEN_RESET_LEAD") or "") or 2

local target_frames = tonumber(frames_env) or 0
local start_frame = tonumber(start_env) or 0
local head_count = tonumber(head_env) or 0
local input_offset = tonumber(offset_env) or 0

local start_dot, start_cyc = nil, nil
local start_state = nil
if mesen_start_env and mesen_start_env ~= "" then
  local d, c, dmc = mesen_start_env:match("^(%d+)/(%d+)(.*)$")
  local bits, timer = (dmc or ""):match("^/(%d+)/(%d+)$")
  if not d or (dmc ~= "" and not bits) then
    error("RATNES_MESEN_START must be DOT/CYCLES[/BITS/TIMER], got " .. mesen_start_env)
  end
  start_dot, start_cyc = tonumber(d), tonumber(c)
  start_state = {["ppu.cycle"] = start_dot, ["cpu.cycleCount"] = start_cyc}
  if bits then
    start_state["apu.dmc.bitsRemaining"] = tonumber(bits)
    start_state["apu.dmc.timer.timer"] = tonumber(timer)
  end
end

-- Parse .pad file (RLDUTSBA order, optional |pad2, optional ' reset').
local pad0_list = {}
local pad1_list = {}
local reset_list = {}
local pad_count = 0

local function parse_buttons(s)
  return {
    right  = (string.byte(s, 1) == 82),
    left   = (string.byte(s, 2) == 76),
    down   = (string.byte(s, 3) == 68),
    up     = (string.byte(s, 4) == 85),
    start  = (string.byte(s, 5) == 84),
    select = (string.byte(s, 6) == 83),
    b      = (string.byte(s, 7) == 66),
    a      = (string.byte(s, 8) == 65),
  }
end

local EMPTY_PAD = {
  right = false, left = false, down = false, up = false,
  start = false, select = false, b = false, a = false,
}

if pad_path and pad_path ~= "" then
  local pf = assert(io.open(pad_path, "r"), "cannot open pad file: " .. pad_path)
  for line in pf:lines() do
    line = line:gsub("\r$", "")
    if line ~= "" and line:sub(1, 1) ~= "#" then
      local is_reset = false
      if line:sub(-6) == " reset" then
        is_reset = true
        line = line:sub(1, -7)
      end
      local bar = line:find("|", 1, true)
      local p0, p1
      if bar then
        p0 = parse_buttons(line:sub(1, bar - 1))
        p1 = parse_buttons(line:sub(bar + 1))
      else
        p0 = parse_buttons(line)
        p1 = EMPTY_PAD
      end
      pad_count = pad_count + 1
      pad0_list[pad_count] = p0
      pad1_list[pad_count] = p1
      reset_list[pad_count] = is_reset
    end
  end
  pf:close()
end

if target_frames <= 0 then
  target_frames = pad_count
end
if target_frames <= 0 then
  error("RATNES_TRACE_FRAMES must be positive")
end

local out
if out_path == "-" then
  out = io.stdout
else
  out = assert(io.open(out_path, "w"), "cannot open output: " .. out_path)
end

local digest_f = nil
if digest_path and digest_path ~= "" then
  digest_f = assert(io.open(digest_path, "w"), "cannot open digest output: " .. digest_path)
end
local blocks_f = nil
if blocks_path and blocks_path ~= "" then
  blocks_f = assert(io.open(blocks_path, "w"), "cannot open block output: " .. blocks_path)
end
local blk_h1, blk_h2, blk_n, blk_index, blk_frame, blk_last_cyc = 0x811C9DC5, 0x9E3779B9, 0, 0, 0, nil
local function blk_mix(v)
  blk_h1 = ((blk_h1 ~ (v & 0xFFFFFFFF)) * 0x01000193) & 0xFFFFFFFF
  blk_h2 = ((blk_h2 ~ ((v + 0x9E37) & 0xFFFFFFFF)) * 0x85EBCA6B) & 0xFFFFFFFF
end
local function blk_add(pc, a, x, y, p, sp, cyc, frame)
  if blk_n == 0 then blk_frame = frame end
  blk_mix(pc)
  if not blocks_pc_only then
    local delta = 0
    if blk_last_cyc then delta = cyc - blk_last_cyc end
    blk_last_cyc = cyc
    blk_mix((a << 24) | (x << 16) | (y << 8) | (p & 0xCF))
    blk_mix(sp)
    blk_mix(delta)
  end
  blk_n = blk_n + 1
  if blk_n == block_insns then
    blocks_f:write(string.format("%d %d %08x%08x\n", blk_index, blk_frame, blk_h1, blk_h2))
    blk_index = blk_index + 1
    blk_n = 0
    blk_h1, blk_h2 = 0x811C9DC5, 0x9E3779B9
  end
end

local reset_outstanding = false
local poll_scanline = 241  -- replaced by the scanline of the first poll
local first_poll_seen = false

local function apply_input_for_frame(emu_frame, with_reset)
  local idx = emu_frame - input_offset + 1
  local p0 = pad0_list[idx] or EMPTY_PAD
  local p1 = pad1_list[idx] or EMPTY_PAD
  emu.setInput(p0, 0, 0)
  emu.setInput(p1, 0, 1)
  if with_reset and reset_list[idx + reset_lead] then
    reset_outstanding = true
    emu.reset()
  end
end

-- Mesen 2.1.1's Emulator::Reset fires inputPolled once more, at the top of the
-- picture, before the reset event (see tools/compare/mesen/trace.lua). That poll
-- is not a frame boundary; it clears the controllers, so the input is put back.
emu.addEventCallback(function()
  reset_outstanding = false
end, emu.eventType.reset)

local function is_reset_poll()
  if not reset_outstanding then return false end
  return emu.getState()["ppu.scanline"] ~= poll_scanline
end

local dbg_mem = emu.memType.nesDebug
local emu_read = emu.read
local emu_get_state = emu.getState
local fmt = string.format

local cur_frame = 0
local total_insns = 0
local frame_insns = 0
local pending_line = nil
local pending_rds = {}
local pending_int = nil
local buf = {}
local buf_n = 0
local stopped = false

-- Rolling 64-bit-ish pair of 32-bit FNV-1a-style digests over each frame's instructions
-- (independent of P bits 4/5 and using relative cycle/dot offsets if needed).
local h1 = 0x811C9DC5
local h2 = 0x9E3779B9
local function mix(v)
  h1 = ((h1 ~ (v & 0xFFFFFFFF)) * 0x01000193) & 0xFFFFFFFF
  h2 = ((h2 ~ ((v + 0x9E37) & 0xFFFFFFFF)) * 0x85EBCA6B) & 0xFFFFFFFF
end

local function flush_buf()
  if buf_n > 0 then
    out:write(table.concat(buf, "", 1, buf_n))
    buf_n = 0
  end
end

local function flush_pending()
  if pending_line then
    if #pending_rds > 0 then
      pending_line = pending_line .. " " .. table.concat(pending_rds, " ")
      pending_rds = {}
    end
    buf_n = buf_n + 1
    buf[buf_n] = pending_line .. "\n"
    if buf_n >= 1024 then
      flush_buf()
    end
    pending_line = nil
  end
end

local function should_emit()
  return (cur_frame >= start_frame) or (cur_frame == 0 and total_insns <= head_count)
end


-- Mesen refuses emu.reset() while the script loads (checkinitdone), so a reset
-- that must be requested before the first poll is requested at the first
-- instruction; Mesen latches it at the first poll.
local function request_reset_at_first_instruction()
  local ref = nil
  ref = emu.addMemoryCallback(function()
    if ref == nil then return end
    emu.removeMemoryCallback(ref, emu.callbackType.exec, 0, 0xFFFF)
    ref = nil
    reset_outstanding = true
    emu.reset()
  end, emu.callbackType.exec, 0, 0xFFFF)
end

-- Apply initial frame 0 input right away; its reset request waits for the first
-- instruction.
apply_input_for_frame(0, false)
if reset_list[1 - input_offset + reset_lead] then
  request_reset_at_first_instruction()
end

local function finish()
  if stopped then return end
  stopped = true
  flush_pending()
  flush_buf()
  if out_path ~= "-" then
    out:close()
  end
  if digest_f then
    digest_f:close()
  end
  if blocks_f then
    blocks_f:close()
  end
  emu.stop(0)
end

-- Per-instruction callbacks cost most of Mesen's speed. Without a digest they
-- are needed only for the head of frame 0 (and the start intervention) and from
-- start_frame on, so in that case they are detached in between and the frames
-- before the window run at full speed. Callbacks do not change emulation.
local windowed = (digest_f == nil and blocks_f == nil and start_frame > 0)
local exec_ref = nil
local read_ref = nil
local on_exec
local on_read

local function attach_callbacks()
  -- An NMI or IRQ taken while detached must not tag the first traced line.
  pending_int = nil
  if exec_ref == nil then
    exec_ref = emu.addMemoryCallback(on_exec, emu.callbackType.exec, 0, 0xFFFF)
  end
  if with_rd and read_ref == nil then
    read_ref = emu.addMemoryCallback(on_read, emu.callbackType.read, 0, 0xFFFF)
  end
end

local function detach_callbacks()
  flush_pending()
  if exec_ref ~= nil then
    emu.removeMemoryCallback(exec_ref, emu.callbackType.exec, 0, 0xFFFF)
    exec_ref = nil
  end
  if read_ref ~= nil then
    emu.removeMemoryCallback(read_ref, emu.callbackType.read, 0, 0xFFFF)
    read_ref = nil
  end
end

emu.addEventCallback(function()
  if stopped then return end
  if is_reset_poll() then
    apply_input_for_frame(cur_frame, false)
    return
  end
  if not first_poll_seen then
    first_poll_seen = true
    poll_scanline = emu.getState()["ppu.scanline"]
  end
  if digest_f then
    digest_f:write(fmt("%d %d %08x%08x\n", cur_frame, frame_insns, h1, h2))
  end
  cur_frame = cur_frame + 1
  frame_insns = 0
  h1 = 0x811C9DC5
  h2 = 0x9E3779B9
  if cur_frame >= target_frames then
    finish()
    return
  end
  if windowed and cur_frame == start_frame then
    attach_callbacks()
  end
  apply_input_for_frame(cur_frame, true)
end, emu.eventType.inputPolled)

emu.addEventCallback(function()
  pending_int = "NMI"
end, emu.eventType.nmi)

emu.addEventCallback(function()
  pending_int = "IRQ"
end, emu.eventType.irq)

on_exec = function(addr, value)
  if stopped then return end
  flush_pending()
  total_insns = total_insns + 1
  frame_insns = frame_insns + 1
  if blocks_pc_only and not digest_f and not (total_insns == 1 and start_dot) and not should_emit() then
    -- PC-only block digest: the exec callback's address is the PC; skip getState.
    blk_add(addr, 0, 0, 0, 0, 0, 0, cur_frame)
    return
  end
  local s = emu_get_state()
  if total_insns == 1 and start_dot then
    emu.setState(start_state)
    s = emu_get_state()
  end
  local pc = s["cpu.pc"]
  local a = s["cpu.a"]
  local x = s["cpu.x"]
  local y = s["cpu.y"]
  local p = s["cpu.ps"]
  local sp = s["cpu.sp"]
  local sl = s["ppu.scanline"]
  local dot = s["ppu.cycle"]
  local cyc = s["cpu.cycleCount"]

  if digest_f then
    mix(pc)
    mix((a << 24) | (x << 16) | (y << 8) | (p & 0xCF))
    mix((sp << 20) | ((sl & 0x1FF) << 9) | (dot & 0x1FF))
    mix(cyc)
  end
  if blocks_f then
    blk_add(pc, a, x, y, p, sp, cyc, cur_frame)
  end

  if should_emit() then
    local line = fmt(
      "%04X  A:%02X X:%02X Y:%02X P:%02X SP:%02X PPU:%3d,%3d CYC:%d",
      pc, a, x, y, p, sp, sl, dot, cyc
    )
    if with_op then
      local b0 = emu_read(pc, dbg_mem, false)
      local b1 = emu_read((pc + 1) & 0xFFFF, dbg_mem, false)
      local b2 = emu_read((pc + 2) & 0xFFFF, dbg_mem, false)
      line = line .. fmt("  OP:%02X,%02X,%02X", b0, b1, b2)
    end
    if pending_int then
      line = line .. "  INT:" .. pending_int
      pending_int = nil
    end
    if start_frame > 0 or digest_f then
      line = line .. fmt("  FRM:%d", cur_frame)
    end
    pending_line = line
    if not with_rd then
      flush_pending()
    end
  else
    pending_int = nil
    if windowed and cur_frame < start_frame then
      detach_callbacks()
    end
  end
end

on_read = function(addr, value)
  if stopped or not pending_line then return end
  if #pending_rds < 8 then
    pending_rds[#pending_rds + 1] = fmt("RD:%04X=%02X", addr, value)
  end
end

attach_callbacks()
