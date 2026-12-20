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

local out_path = os.getenv("RATNES_TRACE_OUT") or "-"
local pad_path = os.getenv("RATNES_TRACE_PAD")
local frames_env = os.getenv("RATNES_TRACE_FRAMES")
local start_env = os.getenv("RATNES_TRACE_START_FRAME")
local head_env = os.getenv("RATNES_TRACE_HEAD_COUNT")
local offset_env = os.getenv("RATNES_TRACE_OFFSET")
local with_op = (os.getenv("RATNES_TRACE_WITH_OP") == "1")
local with_rd = (os.getenv("RATNES_TRACE_WITH_RD") == "1")
local digest_path = os.getenv("RATNES_TRACE_DIGEST_OUT")

local target_frames = tonumber(frames_env) or 0
local start_frame = tonumber(start_env) or 0
local head_count = tonumber(head_env) or 0
local input_offset = tonumber(offset_env) or 0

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

local function apply_input_for_frame(emu_frame)
  local idx = emu_frame - input_offset + 1
  local p0 = pad0_list[idx] or EMPTY_PAD
  local p1 = pad1_list[idx] or EMPTY_PAD
  emu.setInput(p0, 0, 0)
  emu.setInput(p1, 0, 1)
  if reset_list[idx] then
    emu.reset()
  end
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

-- Apply initial frame 0 input right away.
apply_input_for_frame(0)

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
  emu.stop(0)
end

emu.addEventCallback(function()
  if stopped then return end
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
  apply_input_for_frame(cur_frame)
end, emu.eventType.inputPolled)

emu.addEventCallback(function()
  pending_int = "NMI"
end, emu.eventType.nmi)

emu.addEventCallback(function()
  pending_int = "IRQ"
end, emu.eventType.irq)

emu.addMemoryCallback(function(addr, value)
  if stopped then return end
  flush_pending()
  total_insns = total_insns + 1
  frame_insns = frame_insns + 1
  local s = emu_get_state()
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
  end
end, emu.callbackType.exec, 0, 0xFFFF)

if with_rd then
  emu.addMemoryCallback(function(addr, value)
    if stopped or not pending_line then return end
    if #pending_rds < 8 then
      pending_rds[#pending_rds + 1] = fmt("RD:%04X=%02X", addr, value)
    end
  end, emu.callbackType.read, 0, 0xFFFF)
end
