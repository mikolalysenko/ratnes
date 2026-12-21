-- Mesen 2.1.1 Lua RAM trace and pad playback script for tools/compare.
--
-- Environment variables (passed by mesen_trace.py):
--   RATNES_TRACE_OUT      Output path for raw N*2048-byte internal RAM dump.
--   RATNES_TRACE_PAD      Optional path to a .pad file.
--   RATNES_TRACE_FRAMES   Number of frames to capture (default: pad length).
--   RATNES_TRACE_OFFSET   Input offset D: pad line k applies to frame k + D.
--   RATNES_TRACE_LOG      Optional path to write diagnostic metadata (sl/dot/etc).
--   RATNES_MESEN_START    Optional "DOT/CYCLES[/BITS/TIMER]": when the first instruction
--                         (at the reset vector) executes, set ppu.cycle = DOT and
--                         cpu.cycleCount = CYCLES once, and with BITS and TIMER the DMC's
--                         bitsRemaining and timer (mesen_trace.py --mesen-start).
--   RATNES_MESEN_RESET_LEAD  Frames by which emu.reset() is requested ahead of the pad
--                         line that carries ' reset' (default 2). Mesen 2.1.1 latches a
--                         Lua reset request at the next input poll and applies it at the
--                         end of that frame (mesen_trace.py --reset-lead).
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
local mesen_start_env = os.getenv("RATNES_MESEN_START")
local reset_lead = tonumber(os.getenv("RATNES_MESEN_RESET_LEAD") or "") or 2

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

local reset_outstanding = false
local poll_scanline = 241  -- replaced by the scanline of the first poll

local function apply_input_for_frame(emu_frame, with_reset)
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
  if with_reset and reset_list[idx + reset_lead] then
    reset_outstanding = true
    emu.reset()
  end
end

-- Mesen 2.1.1's Emulator::Reset runs the console's reset, refreshes the input
-- devices and fires inputPolled once more, at the top of the picture, before it
-- fires the reset event. That poll is not a frame boundary: it must not take a
-- RAM sample or a pad line. It does clear the controllers, so the frame's input
-- is put back. While a requested reset is outstanding, a poll away from the
-- first poll's scanline is that extra poll.
emu.addEventCallback(function()
  reset_outstanding = false
end, emu.eventType.reset)

local function is_reset_poll()
  if not reset_outstanding then return false end
  return emu.getState()["ppu.scanline"] ~= poll_scanline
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

-- One-shot start-state intervention at the first executed instruction. The
-- exec callback is removed as soon as it has run, so the rest of the run is
-- not slowed down.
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
local start_before = nil
local start_after = nil
if start_dot then
  local start_ref = nil
  start_ref = emu.addMemoryCallback(function(addr, value)
    if start_ref == nil then return end
    local s0 = emu.getState()
    start_before = string.format("%d/%d", s0["ppu.cycle"], s0["cpu.cycleCount"])
    emu.setState(start_state)
    local s1 = emu.getState()
    start_after = string.format("%d/%d", s1["ppu.cycle"], s1["cpu.cycleCount"])
    emu.removeMemoryCallback(start_ref, emu.callbackType.exec, 0, 0xFFFF)
    start_ref = nil
  end, emu.callbackType.exec, 0, 0xFFFF)
end

local init_state = emu.getState()
local first_cb_logged = false
local captured = 0
local stopped = false
local resets_seen = 0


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

-- The first poll sets the input for frame 1, so the reset of line reset_lead
-- (frame 0's request) is requested before it. A reset on a line before
-- reset_lead cannot be requested early enough; it is counted in the log as
-- resets_too_early.
local resets_too_early = 0
local first_idx = 0 - input_offset + 1
for idx = 1, first_idx + reset_lead - 1 do
  if reset_list[idx] then resets_too_early = resets_too_early + 1 end
end
if reset_list[first_idx + reset_lead] then
  request_reset_at_first_instruction()
end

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
  if is_reset_poll() then
    apply_input_for_frame(captured, false)
    resets_seen = resets_seen + 1
    return
  end

  if not first_cb_logged then
    first_cb_logged = true
    poll_scanline = emu.getState()["ppu.scanline"]
    if log_f then
      local s = emu.getState()
      log_f:write(string.format(
        "first_sample_frame=%s\nfirst_sample_scanline=%s\nfirst_sample_dot=%s\n",
        tostring(s["ppu.frameCount"]),
        tostring(s["ppu.scanline"]),
        tostring(s["ppu.cycle"])
      ))
      if start_before then
        log_f:write(string.format("start_before=%s\nstart_after=%s\n", start_before, tostring(start_after)))
      end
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
        "captured=%d\nend_cpu_cycles=%s\nreset_polls_skipped=%d\nresets_too_early=%d\n",
        captured,
        tostring(s["cpu.cycleCount"]),
        resets_seen,
        resets_too_early
      ))
      log_f:close()
    end
    emu.stop(0)
    return
  end

  -- Set input for the upcoming frame (`captured`, 0-based).
  apply_input_for_frame(captured, true)
end, emu.eventType.inputPolled)
