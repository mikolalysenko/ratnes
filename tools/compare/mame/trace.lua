-- MAME 0.289 headless RAM tracer for ratnes (ramtrace-1 format).
--
-- Driven by tools/compare/mame/trace.py via environment variables:
--   RATNES_MAME_OUT           output path for raw 2048-byte-per-frame RAM dump
--   RATNES_MAME_FRAMES        number of frames to capture (default: 120)
--   RATNES_MAME_PAD           optional .pad file path (RLDUTSBA[|RLDUTSBA][ reset])
--   RATNES_MAME_INPUT_OFFSET  integer D: pad line k applies to MAME frame k + D (default: 0)
--   RATNES_MAME_LOG           optional path for JSON status/diagnostic summary
--   RATNES_MAME_PORT1         override port 1 tag (default: :ctrl1:joypad:JOYPAD)
--   RATNES_MAME_PORT2         override port 2 tag (default: :ctrl2:joypad:JOYPAD)
--
-- Important MAME 0.289 Lua API detail:
-- emu.add_machine_frame_notifier() returns a util::notifier_subscription whose
-- destructor unsubscribes on garbage collection. Keeping it in a global table
-- (_G.ratnes_mame_tracer) prevents silent unsubscription.

local function json_escape(s)
    s = tostring(s)
    s = s:gsub("\\", "\\\\")
    s = s:gsub('"', '\\"')
    s = s:gsub("\n", "\\n")
    s = s:gsub("\r", "\\r")
    s = s:gsub("\t", "\\t")
    return s
end

local function write_log(path, data)
    if not path or path == "" then return end
    local f = io.open(path, "wb")
    if not f then return end
    f:write(data)
    f:close()
end

-- Map pad character index (1-based in "RLDUTSBA") to MAME nes_joypad bit masks
-- (from src/devices/bus/nes_ctrl/joypad.cpp:
--  0x01=A, 0x02=B, 0x04=Select, 0x08=Start, 0x10=Up, 0x20=Down, 0x40=Left, 0x80=Right).
local PAD_MASKS = {
    { idx = 1, ch = "R", mask = 0x80 },
    { idx = 2, ch = "L", mask = 0x40 },
    { idx = 3, ch = "D", mask = 0x20 },
    { idx = 4, ch = "U", mask = 0x10 },
    { idx = 5, ch = "T", mask = 0x08 },
    { idx = 6, ch = "S", mask = 0x04 },
    { idx = 7, ch = "B", mask = 0x02 },
    { idx = 8, ch = "A", mask = 0x01 },
}

local function parse_buttons(s)
    local bits = 0
    if not s or #s < 8 then return 0 end
    for _, entry in ipairs(PAD_MASKS) do
        local c = s:sub(entry.idx, entry.idx)
        if c ~= "." and c ~= " " then
            bits = bits | entry.mask
        end
    end
    return bits
end

local function load_pad(path)
    local lines = {}
    if not path or path == "" then return lines end
    local f, err = io.open(path, "rb")
    if not f then
        error("failed to open pad file " .. path .. ": " .. tostring(err))
    end
    for raw in f:lines() do
        local line = raw:gsub("\r$", "")
        if line ~= "" and line:sub(1, 1) ~= "#" then
            local is_reset = false
            local body = line
            if body:sub(-6) == " reset" then
                is_reset = true
                body = body:sub(1, -7)
            end
            local p1_str, p2_str = body:match("^([^|]+)|(.+)$")
            if not p1_str then
                p1_str = body
                p2_str = nil
            end
            lines[#lines + 1] = {
                p1 = parse_buttons(p1_str),
                p2 = parse_buttons(p2_str),
                reset = is_reset,
            }
        end
    end
    f:close()
    return lines
end

local function collect_fields_by_mask(port_tag)
    local port = manager.machine.ioport.ports[port_tag]
    if not port then return nil end
    local by_mask = {}
    for _, field in pairs(port.fields) do
        local m = field.mask
        if m and m ~= 0 then
            by_mask[m] = field
        end
    end
    return by_mask
end

local function apply_bits(field_map, bits)
    if not field_map then return end
    for _, entry in ipairs(PAD_MASKS) do
        local f = field_map[entry.mask]
        if f then
            if (bits & entry.mask) ~= 0 then
                f:set_value(1)
            else
                f:set_value(0)
            end
        end
    end
end

local function dump_ram(space)
    local t = {}
    for a = 0, 2047 do
        t[a + 1] = string.char(space:read_u8(a))
    end
    return table.concat(t)
end

local function hex_prefix(bytes, n)
    local t = {}
    for i = 1, math.min(#bytes, n) do
        t[i] = string.format("%02X", bytes:byte(i))
    end
    return table.concat(t, " ")
end

local out_path = os.getenv("RATNES_MAME_OUT")
local log_path = os.getenv("RATNES_MAME_LOG")
local pad_path = os.getenv("RATNES_MAME_PAD")
local max_frames = tonumber(os.getenv("RATNES_MAME_FRAMES") or "120")
local input_offset = tonumber(os.getenv("RATNES_MAME_INPUT_OFFSET") or "0")
local port1_tag = os.getenv("RATNES_MAME_PORT1") or ":ctrl1:joypad:JOYPAD"
local port2_tag = os.getenv("RATNES_MAME_PORT2") or ":ctrl2:joypad:JOYPAD"

-- State stored globally so notifier subscriptions are never garbage-collected.
local S = {
    ok = false,
    err = nil,
    frames = 0,
    started = false,
    power_on_hex = "",
    port1_found = false,
    port2_found = false,
    port_tags = {},
    out = nil,
    space = nil,
    p1 = nil,
    p2 = nil,
    pad = {},
    frame_sub = nil,
    stop_sub = nil,
}
_G.ratnes_mame_tracer = S

local function finish(ok, err_msg)
    S.ok = ok
    S.err = err_msg
    if S.out then
        S.out:flush()
        S.out:close()
        S.out = nil
    end
    if err_msg then
        emu.print_error("[ratnes-mame] " .. tostring(err_msg))
    end
    local tags_json = {}
    for i, t in ipairs(S.port_tags) do
        tags_json[i] = '"' .. json_escape(t) .. '"'
    end
    local err_json = err_msg and ('"' .. json_escape(err_msg) .. '"') or "null"
    local log_json = string.format(
        '{"ok":%s,"error":%s,"frames":%d,"mame_version":"%s","port1_found":%s,"port2_found":%s,"power_on_ram_first16":"%s","input_offset":%d,"pad_lines":%d,"port_tags":[%s]}\n',
        ok and "true" or "false",
        err_json,
        S.frames,
        json_escape(emu.app_version()),
        S.port1_found and "true" or "false",
        S.port2_found and "true" or "false",
        json_escape(S.power_on_hex),
        input_offset,
        #S.pad,
        table.concat(tags_json, ",")
    )
    write_log(log_path, log_json)
end

local function apply_input_for_frame(emu_frame)
    local pad_idx = emu_frame - input_offset + 1 -- 1-based Lua index
    local entry = S.pad[pad_idx]
    if entry then
        apply_bits(S.p1, entry.p1)
        apply_bits(S.p2, entry.p2)
        if entry.reset then
            manager.machine:soft_reset()
        end
    else
        apply_bits(S.p1, 0)
        apply_bits(S.p2, 0)
    end
end

local function init()
    if not out_path or out_path == "" then
        error("RATNES_MAME_OUT is not set")
    end
    local cpu = manager.machine.devices[":maincpu"]
    if not cpu then
        error("device :maincpu not found")
    end
    S.space = cpu.spaces["program"]
    if not S.space then
        error("device :maincpu program space not found")
    end
    S.pad = load_pad(pad_path)
    for tag, _ in pairs(manager.machine.ioport.ports) do
        S.port_tags[#S.port_tags + 1] = tag
    end
    table.sort(S.port_tags)
    S.p1 = collect_fields_by_mask(port1_tag)
    S.p2 = collect_fields_by_mask(port2_tag)
    S.port1_found = (S.p1 ~= nil)
    S.port2_found = (S.p2 ~= nil)
    if S.port1_found then
        apply_input_for_frame(0)
    end
    local f, ferr = io.open(out_path, "wb")
    if not f then
        error("failed to open output " .. out_path .. ": " .. tostring(ferr))
    end
    S.out = f
    S.power_on_hex = hex_prefix(dump_ram(S.space), 16)
    S.started = true
end

local function on_frame()
    if S.err or not S.out then return end
    if S.frames >= max_frames then return end

    local ok, err = pcall(function()
        local ram = dump_ram(S.space)
        S.out:write(ram)
        S.frames = S.frames + 1
        if S.frames >= max_frames then
            finish(true, nil)
            manager.machine:exit()
        else
            apply_input_for_frame(S.frames)
        end
    end)
    if not ok then
        finish(false, err)
        manager.machine:exit()
    end
end

local ok, init_err = pcall(init)
if not ok then
    finish(false, init_err)
    if manager.machine then
        manager.machine:exit()
    end
else
    S.frame_sub = emu.add_machine_frame_notifier(on_frame)
    S.stop_sub = emu.add_machine_stop_notifier(function()
        if S.out then
            finish(S.frames >= max_frames, S.frames < max_frames and ("stopped early at frame " .. tostring(S.frames)) or nil)
        end
    end)
end
