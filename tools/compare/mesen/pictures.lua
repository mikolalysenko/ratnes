-- Mesen 2.1.1: write the picture of chosen frames. Driven by sweep/pictures.py.
--   RATNES_PIC_OUT    output file: each picture as 61440 little-endian 24-bit colours
--   RATNES_PIC_FRAMES comma-separated 1-based frame numbers, ascending
--   RATNES_PIC_START  comma-separated FIRST-LAST frame ranges that hold Start
--   RATNES_MESEN_START  "DOT/CYCLES[/BITS/TIMER]", as in trace.lua
local out = assert(io.open(os.getenv("RATNES_PIC_OUT"), "wb"))
local want, last = {}, 0
for f in os.getenv("RATNES_PIC_FRAMES"):gmatch("%d+") do
  want[tonumber(f)] = true
  last = math.max(last, tonumber(f))
end
local holds = {}
for a, b in os.getenv("RATNES_PIC_START"):gmatch("(%d+)-(%d+)") do
  holds[#holds + 1] = { tonumber(a), tonumber(b) }
end

local dot, cyc, dmc = (os.getenv("RATNES_MESEN_START") or ""):match("^(%d+)/(%d+)(.*)$")
if dot then
  local state = { ["ppu.cycle"] = tonumber(dot), ["cpu.cycleCount"] = tonumber(cyc) }
  if dmc ~= "" then
    local bits, timer = dmc:match("^/(%d+)/(%d+)$")
    state["apu.dmc.bitsRemaining"] = assert(tonumber(bits), "bad RATNES_MESEN_START")
    state["apu.dmc.timer.timer"] = tonumber(timer)
  end
  local ref = nil
  ref = emu.addMemoryCallback(function()
    if ref == nil then return end
    emu.setState(state)
    emu.removeMemoryCallback(ref, emu.callbackType.exec, 0, 0xFFFF)
    ref = nil
  end, emu.callbackType.exec, 0, 0xFFFF)
end

local done = 0
local function write_picture()
  local pixels = emu.getScreenBuffer()
  if #pixels ~= 61440 then error("screen buffer has " .. #pixels .. " pixels") end
  local parts = {}
  for i = 1, 61440 do parts[i] = string.pack("<I3", pixels[i] & 0xFFFFFF) end
  out:write(table.concat(parts))
end

emu.addEventCallback(function()
  done = done + 1
  if want[done] then write_picture() end
  if done >= last then
    out:close()
    emu.stop(0)
    return
  end
  local start = false
  for _, h in ipairs(holds) do
    if done + 1 >= h[1] and done + 1 <= h[2] then start = true end
  end
  emu.setInput({ start = start }, 0, 0)
end, emu.eventType.inputPolled)
