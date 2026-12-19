-- Mesen 2.1.1 Lua RAM trace and pad playback script for tools/compare.
--
-- Environment variables (passed by mesen_trace.py):
--   RATNES_TRACE_OUT      Output path for raw N*2048-byte internal RAM dump.
--   RATNES_TRACE_PAD      Optional path to a .pad file.
--   RATNES_TRACE_FRAMES   Number of frames to capture (default: pad length).
--   RATNES_TRACE_OFFSET   Input offset D: pad line k applies to frame k + D.
--   RATNES_TRACE_LOG      Optional path to write diagnostic metadata (sl/dot/etc).
--
-- Sampling point: emu.eventType.inputPolled, which in Mesen 2.1.1 fires once
-- per frame at scanline 241, dot 0 (start of vblank, before NMI runs).
-- This matches ratnes's frame boundary (start of vblank, scanline 241, dot 1,
-- before NMI) with input_offset = 0.

local out_path = os.getenv("RATNES_TRACE_OUT")
local pad_path = os.getenv("RATNES_TRACE_PAD")
local frames_env = os.getenv("RATNES_TRACE_FRAMES")
local offset_env = os.getenv("RATNES_TRACE_OFFSET")
local log_path = os.getenv("RATNES_TRACE_LOG")

if not out_path or out_path == "" then
  error("RATNES_TRACE_OUT is not set")
end

local target_frames = tonumber(frames_env) or 0
local input_offset = tonumber(offset_env) or 0

-- Parse .pad file (RLDUTSBA order for controller 1, optional |pad2, optional ' reset').
local pad0_list = {}
local pad1_list = {}
local reset_list = {}
local pad_count = 0

local function parse_buttons(s)
  local b = {}
  b.right  = (string.byte(s, 1) == 82) -- 'R'
  b.left   = (string.byte(s, 2) == 76) -- 'L'
  b.down   = (string.byte(s, 3) == 68) -- 'D'
  b.up     = (string.byte(s, 4) == 85) -- 'U'
  b.start  = (string.byte(s, 5) == 84) -- 'T'
  b.select = (string.byte(s, 6) == 83) -- 'S'
  b.b      = (string.byte(s, 7) == 66) -- 'B'
  b.a      = (string.byte(s, 8) == 65) -- 'A'
  return b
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
  error("target frame count must be positive")
end

local out = assert(io.open(out_path, "wb"), "cannot open output: " .. out_path)
local log_f = nil
if log_path and log_path ~= "" then
  log_f = io.open(log_path, "w")
end

local function apply_input_for_frame(emu_frame)
  -- Pad line k (0-based) is applied to emulator frame k + input_offset.
  -- Lua tables are 1-based, so index = (emu_frame - input_offset) + 1.
  local idx = emu_frame - input_offset + 1
  local p0 = pad0_list[idx] or EMPTY_PAD
  local p1 = pad1_list[idx] or EMPTY_PAD
  -- In Mesen 2.1.1, emu.setInput(tbl, port, subPort) addresses controller 1
  -- with (0, 0) and controller 2 with (0, 1); calling setInput(tbl, 1) wipes
  -- controller 1 instead of setting controller 2 (measured directly via
  -- getInput(0)/getInput(1)).
  emu.setInput(p0, 0, 0)
  emu.setInput(p1, 0, 1)
  if reset_list[idx] then
    emu.reset()
  end
end

-- Pre-allocate buffer for fast 32-bit RAM reads (512 reads * 4 bytes = 2048 bytes).
local ram_type = emu.memType.nesInternalRam
local read32 = emu.read32
local pack = string.pack
local buf = {}
local function dump_ram()
  for i = 0, 511 do
    buf[i + 1] = pack("<I4", read32(i * 4, ram_type))
  end
  out:write(table.concat(buf))
end

local init_state = emu.getState()
local first_cb_logged = false
local captured = 0
local stopped = false

-- Log initial state (power-on RAM check, region, clock rate).
if log_f then
  local init_nz = 0
  for a = 0, 2047 do
    if emu.read(a, ram_type) ~= 0 then init_nz = init_nz + 1 end
  end
  log_f:write(string.format(
    "region=%s\nclockRate=%s\ninit_ram_nonzero=%d\ninit_ram_00=%02x\ninit_ram_ff=%02x\n",
    tostring(init_state["region"]),
    tostring(init_state["clockRate"]),
    init_nz,
    emu.read(0, ram_type),
    emu.read(0xFF, ram_type)
  ))
end

emu.addEventCallback(function()
  if stopped then return end

  if not first_cb_logged then
    first_cb_logged = true
    if log_f then
      local s = emu.getState()
      log_f:write(string.format(
        "first_sample_frame=%s\nfirst_sample_scanline=%s\nfirst_sample_dot=%s\n",
        tostring(s["ppu.frameCount"]),
        tostring(s["ppu.scanline"]),
        tostring(s["ppu.cycle"])
      ))
    end
  end

  -- Sample RAM at the end of frame `captured` (scanline 241, dot 0, before NMI).
  dump_ram()
  captured = captured + 1

  if captured >= target_frames then
    stopped = true
    out:close()
    if log_f then
      local s = emu.getState()
      log_f:write(string.format(
        "captured=%d\nend_cpu_cycles=%s\n",
        captured,
        tostring(s["cpu.cycleCount"])
      ))
      log_f:close()
    end
    emu.stop(0)
    return
  end

  -- Set input for the upcoming frame (`captured`, 0-based).
  apply_input_for_frame(captured)
end, emu.eventType.inputPolled)
