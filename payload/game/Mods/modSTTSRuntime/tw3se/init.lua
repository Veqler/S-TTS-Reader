-- Own TW3SE Lua bootstrap. Loaded once at game startup, never by a menu or save.
-- Sources: supplied TW3SE 1.3.1 LUA.md: Where Lua runs / Programs / Files.
-- This private in-memory namespace lives on TW3SE's w3 table, not in a save/store.
local guard = "__splus_tts_autostart_v1"
if type(w3) ~= "table" then return end
if rawget(w3, guard) then return end
rawset(w3, guard, true) -- also bound failures: no retry loop in this game process
-- Scope the shortcut to normal gameplay. The existing player owns audio.
local function install_book_shortcut()
    if type(w3.on_key) ~= "function" or type(w3.exec) ~= "function"
        or type(w3.on_load) ~= "function" or type(w3.input) ~= "table"
        or type(w3.input.down) ~= "function" then return end

    local world = 1
    local function mark_world()
        world = world + 1
        w3.exec("w3tts_book_world(" .. world .. ")")
    end
    w3.on_key("P", function()
        -- A resumed game can notify this binding after Flash handled the key release.
        if not w3.input.down(0x50) then return end
        -- Republish the current save token in case Lua loaded before scripts.
        if w3.exec("w3tts_book_world(" .. world .. ")") then
            w3.exec("w3tts_book_request()")
        end
    end)
    w3.on_load(mark_world)
end
local shortcut_ok, shortcut_error = pcall(install_book_shortcut)
if not shortcut_ok then print("[S+TTS] Book shortcut unavailable: " .. tostring(shortcut_error)) end


local function log(message) print("[S+TTS autostart] " .. message) end
if type(w3.proc) ~= "table" or type(w3.proc.run) ~= "function"
    or type(w3.fs) ~= "table" or type(w3.fs.exists) ~= "function" then
    log("Required process API unavailable; use START_READER.cmd or update TW3SE.")
    return
end
local ok, config = pcall(require, "stts_launch")
if not ok or type(config) ~= "table" or config.schema ~= 1 then
    log("Own installation configuration missing/invalid; reinstall S+TTS Reader.")
    return
end
for _, key in ipairs({"runtime", "script", "command", "cwd"}) do
    if type(config[key]) ~= "string" or config[key] == "" then
        log("Invalid installation path; no launch attempted.")
        return
    end
end
if not w3.fs.exists(config.runtime) or not w3.fs.exists(config.script) then
    log("Reader runtime missing; no launch attempted. Reinstall S+TTS Reader.")
    return
end
-- Direct CreateProcess-style command from our installer, no shell, game text or console command.
local called, id, reason = pcall(w3.proc.run, config.command, {cwd = config.cwd})
if not called or not id then
    log("Launch failed: " .. tostring(reason or id) .. "; no automatic retry.")
    return
end
log("Launch requested; details in the reader's work/startup.log.")
