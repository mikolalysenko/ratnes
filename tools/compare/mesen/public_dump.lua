-- Mesen 2.1.1 Lua pad playback and final-memory dump script for public test ROMs.
--
-- Environment variables (passed by tools/compare/public/mesen2.py):
--   RATNES_TRACE_PAD     Optional path to a .pad file.
--   RATNES_TRACE_FRAMES  Number of frames to execute (default: pad length).
--   RATNES_TRACE_OFFSET  Input offset D: pad line k applies to frame k + D.
--   RATNES_BLARGG_RESET  If "1", honor blargg's $6000=$81 reset protocol (7-frame delay).
--   RATNES_WRAM_OUT      Optional path to dump 8 KiB CPU $6000-$7FFF (via nesDebug).
--   RATNES_VRAM_OUT      Optional path to dump 2 KiB nametable RAM (via nesNametableRam).
--   RATNES_RAM_OUT       Optional path to dump 2 KiB internal RAM (via nesInternalRam).
--   RATNES_TRACE_LOG     Optional path to write key=value diagnostic metadata.
--
-- Sampling point: emu.eventType.inputPolled, which in Mesen 2.1.1 fires once
-- per frame at scanline 241, dot 0 (start of vblank, before NMI runs).
-- Matches tools/compare/mesen/trace.lua with input_offset = 0.

local pad_path = os.getenv("RATNES_TRACE_PAD")
local frames_env = os.getenv("RATNES_TRACE_FRAMES")
local offset_env = os.getenv("RATNES_TRACE_OFFSET")
local blargg_reset = (os.getenv("RATNES_BLARGG_RESET") == "1")
local wram_out_path = os.getenv("RATNES_WRAM_OUT")
local vram_out_path = os.getenv("RATNES_VRAM_OUT")
local ram_out_path = os.getenv("RATNES_RAM_OUT")
local log_path = os.getenv("RATNES_TRACE_LOG")

local target_frames = tonumber(frames_env) or 0
local input_offset = tonumber(offset_env) or 0

-- Parse .pad file (RLDUTSBA order for controller 1, optional |pad2, optional ' reset').
local pad0_list = {}
local pad1_list = {}
local reset_list = {}
local pad_count = 0

local function parse_buttons(s)
  return {
    right  = (string.byte(s, 1) == 82), -- 'R'
    left   = (string.byte(s, 2) == 76), -- 'L'
    down   = (string.byte(s, 3) == 68), -- 'D'
    up     = (string.byte(s, 4) == 85), -- 'U'
    start  = (string.byte(s, 5) == 84), -- 'T'
    select = (string.byte(s, 6) == 83), -- 'S'
    b      = (string.byte(s, 7) == 66), -- 'B'
    a      = (string.byte(s, 8) == 65), -- 'A'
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
  error("target frame count must be positive")
end

local log_f = nil
if log_path and log_path ~= "" then
  log_f = io.open(log_path, "w")
end

local function log_kv(k, v)
  if log_f then
    log_f:write(k .. "=" .. tostring(v) .. "\n")
  end
end

local function set_pad_for_frame(emu_frame)
  -- Pad line k (0-based) applies to emulator frame k + input_offset.
  -- Lua tables are 1-based, so index = (emu_frame - input_offset) + 1.
  local idx = emu_frame - input_offset + 1
  local p0 = pad0_list[idx] or EMPTY_PAD
  local p1 = pad1_list[idx] or EMPTY_PAD
  -- In Mesen 2.1.1, emu.setInput(tbl, port, subPort) addresses controller 1
  -- with (0, 0) and controller 2 with (0, 1).
  emu.setInput(p0, 0, 0)
  emu.setInput(p1, 0, 1)
  return reset_list[idx] == true
end

local ram_type = emu.memType.nesInternalRam
local nt_type = emu.memType.nesNametableRam
local debug_type = emu.memType.nesDebug
local work_type = emu.memType.nesWorkRam
local save_type = emu.memType.nesSaveRam

local function dump_bytes(path, mem_type, start_addr, count)
  if not path or path == "" or count <= 0 then
    return 0
  end
  local f = assert(io.open(path, "wb"), "cannot open output: " .. path)
  local buf = {}
  local read = emu.read
  local char = string.char
  for i = 0, count - 1 do
    buf[i + 1] = char(read(start_addr + i, mem_type) % 256)
  end
  f:write(table.concat(buf))
  f:close()
  return count
end

local init_state = emu.getState()
if log_f then
  local init_nz = 0
  for a = 0, 2047 do
    if emu.read(a, ram_type) ~= 0 then init_nz = init_nz + 1 end
  end
  log_kv("region", init_state["region"])
  log_kv("clockRate", init_state["clockRate"])
  log_kv("init_ram_nonzero", init_nz)
  log_kv("init_ram_00", string.format("%02x", emu.read(0, ram_type)))
  log_kv("init_ram_ff", string.format("%02x", emu.read(0xFF, ram_type)))
  log_kv("nt_ram_size", emu.getMemorySize(nt_type))
  log_kv("work_ram_size", emu.getMemorySize(work_type))
  log_kv("save_ram_size", emu.getMemorySize(save_type))
  log_kv("internal_ram_size", emu.getMemorySize(ram_type))
  log_f:flush()
end

-- Set frame 0 input before the first frame executes (never reset at top-level).
pcall(set_pad_for_frame, 0)

local first_cb_logged = false
local captured = 0
local stopped = false

-- Blargg $6000 = $81 reset-request state: 0=idle, 1=waiting, 2=cooldown
-- (mirrors tools/compare/libretro/host.c).
local reset_state = 0
local reset_wait = 0
local blargg_resets = 0

local function on_frame_end()
  if stopped then return end

  if not first_cb_logged then
    first_cb_logged = true
    if log_f then
      local s = emu.getState()
      log_kv("first_sample_frame", s["ppu.frameCount"])
      log_kv("first_sample_scanline", s["ppu.scanline"])
      log_kv("first_sample_dot", s["ppu.cycle"])
    end
  end

  captured = captured + 1

  if captured >= target_frames then
    stopped = true
    local wram_n = dump_bytes(wram_out_path, debug_type, 0x6000, 0x2000)
    local nt_sz = emu.getMemorySize(nt_type)
    local vram_n = 0
    if nt_sz > 0 then
      local to_dump = nt_sz < 2048 and nt_sz or 2048
      vram_n = dump_bytes(vram_out_path, nt_type, 0, to_dump)
    end
    local ram_n = dump_bytes(ram_out_path, ram_type, 0, 2048)

    local b1 = emu.read(0x6001, debug_type)
    local b2 = emu.read(0x6002, debug_type)
    local b3 = emu.read(0x6003, debug_type)
    local sig = (b1 == 0xDE and b2 == 0xB0 and b3 == 0x61)

    if log_f then
      local s = emu.getState()
      log_kv("captured", captured)
      log_kv("end_cpu_cycles", s["cpu.cycleCount"])
      log_kv("wram_dumped", wram_n)
      log_kv("vram_dumped", vram_n)
      log_kv("ram_dumped", ram_n)
      log_kv("wram_sig_match", sig and "1" or "0")
      log_kv("blargg_resets", blargg_resets)
      log_f:close()
      log_f = nil
    end
    emu.stop(0)
    return
  end

  if blargg_reset then
    local b1 = emu.read(0x6001, debug_type)
    local b2 = emu.read(0x6002, debug_type)
    local b3 = emu.read(0x6003, debug_type)
    local sig = (b1 == 0xDE and b2 == 0xB0 and b3 == 0x61)
    local st = sig and emu.read(0x6000, debug_type) or 0xFF
    if reset_state == 0 and sig and st == 0x81 then
      reset_state = 1
      reset_wait = 7
    elseif reset_state == 1 then
      if reset_wait <= 0 then
        emu.reset()
        blargg_resets = blargg_resets + 1
        reset_state = 2
      else
        reset_wait = reset_wait - 1
      end
    elseif reset_state == 2 and (not sig or st ~= 0x81) then
      reset_state = 0
    end
  end

  if set_pad_for_frame(captured) then
    emu.reset()
  end
end

emu.addEventCallback(function()
  local ok, err = xpcall(on_frame_end, debug and debug.traceback or tostring)
  if not ok and not stopped then
    stopped = true
    if log_f then
      log_kv("lua_error", tostring(err):gsub("\n", " | "))
      log_f:close()
      log_f = nil
    end
    emu.stop(1)
  end
end, emu.eventType.inputPolled)
