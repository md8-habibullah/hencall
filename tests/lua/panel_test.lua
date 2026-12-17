package.path = (arg[0]:match("^(.*/)") or "./") .. "?.lua;" .. package.path
local S = require("stub")
local REPO = (os.getenv("HENCALL_PLUGIN_DIR") or "integrations/noctalia/hencall") .. "/"
local function check(cond, msg) if not cond then error("FAIL: " .. msg, 2) end print("ok  " .. msg) end

local now = S.now_ms / 1000
local data = {
  alarms = {}, settings = { timer_extra_minutes = 2, defaults = { sound = true, notify = true, popup = true, dim = true }, snooze_minutes = 5 },
  presets = { { label = "", seconds = 300, cycles = 1 }, { label = "Tea", seconds = 240, cycles = 1 }, { label = "Focus", seconds = 1500, cycles = 4 } },
  timers = {
    { id = 1, title = "Tea", state = "running", ends_at = now + 125, total = 240, duration = 240, cycles = 1, run = 1, left = 125 },
    { id = 2, title = "Timer 25 min", state = "paused", left = 600, total = 1500, duration = 1500, cycles = 3, run = 2 },
  },
  stopwatch = { state = "idle", laps = {}, elapsed = 0 }, stopwatch_history = {},
  screen = {},
}
S.state["rv.data"] = data; S.state["rv.alive"] = true
dofile(REPO .. "panel.luau")
onOpen({})
check(S.rendered ~= nil, "panel renders the alarms tab")
check(S.button("Alarms") ~= nil and S.button("Reminders") == nil and S.button("hourglass") ~= nil and S.button("stopwatch") ~= nil, "only the open tab shows its name")

-- Timers tab
onIpc("timers")
check(S.has_text("02:05"), "running timer shows 02:05 (ceil of 125s)")
check(S.has_text("10:00"), "paused timer shows 10:00")
check(S.has_text("run 2 of 3, paused"), "cycle text on the paused timer")
check(S.has_text("2 running") == false and S.has_text("1 running"), "status line counts running timers")
check(S.button("New timer") ~= nil, "New timer button on the Timers tab")
check(S.find(function(n) return n.kind == "button" and n.props.text == "Tea 4m" end) ~= nil, "preset chip 'Tea 4m'")
check(S.find(function(n) return n.kind == "button" and n.props.text == "Focus 25m x4" end) ~= nil, "preset chip 'Focus 25m x4'")

local function press_in(timer_key, button_key)
  local col = S.find(function(n) return n.props.key == timer_key end)
  local b; S.walk(col, function(n) if n.kind == "button" and n.props.key == button_key then b = n end end)
  assert(b, "no " .. button_key .. " in " .. timer_key); b.props.onClick()
end
press_in("timer-1", "toggle"); check(S.cmd(S.take_runs()[1]) == "timer pause 1", "pause button runs: timer pause 1")
press_in("timer-2", "toggle"); check(S.cmd(S.take_runs()[1]) == "timer resume 2", "play button runs: timer resume 2")
press_in("timer-1", "more");   check(S.cmd(S.take_runs()[1]) == "timer add 1 2m", "+2m button uses the setting")
press_in("timer-1", "again");  check(S.cmd(S.take_runs()[1]) == "timer restart 1", "restart button")
press_in("timer-1", "del");    local col = S.find(function(n) return n.props.key == "timer-1" end)
local confirm; S.walk(col, function(n) if n.kind == "button" and n.props.text == "Delete" then confirm = n end end)
check(confirm ~= nil and #S.take_runs() == 0, "delete asks first")
confirm.props.onClick(); check(S.cmd(S.take_runs()[1]) == "timer rm 1", "confirmed delete runs: timer rm 1")

-- presets
S.press(S.find(function(n) return n.kind == "button" and n.props.text == "Tea 4m" end))
check(S.cmd(S.take_runs()[1]) == "timer start 240s --label=Tea --cycles 1", "preset chip starts the timer")
S.press(S.find(function(n) return n.kind == "button" and n.props.text == "Focus 25m x4" end))
check(S.cmd(S.take_runs()[1]) == "timer start 1500s --label=Focus --cycles 4", "cycle preset passes --cycles 4")
S.press(S.button("pencil"))
local x = S.find(function(n) return n.kind == "button" and n.props.glyph == "x" and n.props.text == "Tea 4m" end)
check(x ~= nil, "edit mode: chips get a cross")
S.press(x); check(S.cmd(S.take_runs()[1]) == "timer preset rm 2", "cross deletes preset number 2")
S.press(S.button("check")); check(S.button("pencil") ~= nil, "Done leaves edit mode")

-- closing the panel in edit mode must not leave it on: a chip would delete a preset instead of starting a timer
S.press(S.button("pencil"))
check(S.button("check") ~= nil, "edit mode is on again")
onOpen({})
check(S.button("pencil") ~= nil and S.button("check") == nil, "a reopened panel is out of edit mode")
S.press(S.find(function(n) return n.kind == "button" and n.props.text == "Tea 4m" end))
check(S.cmd(S.take_runs()[1]) == "timer start 240s --label=Tea --cycles 1", "and a chip starts its timer")
S.press(S.button("pencil"))
onIpc("stopwatch"); onIpc("timers")
check(S.button("pencil") ~= nil and S.button("check") == nil, "opening a tab from outside leaves edit mode too")

-- quick start
local input = S.find(function(n) return n.kind == "input" and n.props.placeholder:find("Length") end)
check(input ~= nil, "length input exists")
S.press(S.button("Start")); check(#S.take_runs() == 0 and S.has_text("Enter a length"), "empty Start explains")
input = S.find(function(n) return n.kind == "input" and n.props.placeholder:find("Length") end)
input.props.onChange("7m"); S.press(S.button("Start"))
check(S.cmd(S.take_runs()[1]) == "timer start 7m", "typed length starts a timer")
S.last_cb({ exitCode = 0, stderr = "" })
input = S.find(function(n) return n.kind == "input" and n.props.placeholder:find("Length") end)
check(input.props.value == "", "box is empty after a successful start")

-- editor
S.press(S.button("New timer"))
check(S.has_text("Name (optional)") and S.button("Start timer") ~= nil, "timer editor opens")
local nameBox = S.find(function(n) return n.kind == "input" and n.props.placeholder == "Tea" end)
nameBox.props.onChange("Pasta")
S.press(S.button("4x"))
local lengthBox = S.find(function(n) return n.kind == "input" and n.props.placeholder == "25m" end)
lengthBox.props.onChange("1h30m")
S.press(S.button("Start timer"))
check(S.cmd(S.take_runs()[1]) == "timer start 1h30m --label=Pasta --cycles 4 --sound --notify --popup --dim", "editor start command")
S.last_cb({ exitCode = 0, stderr = "" }); check(S.button("New timer") ~= nil, "back on the Timers tab after Start")
S.press(S.button("New timer")); S.press(S.button("No end"))
local tg = S.find(function(n) return n.kind == "toggle" end); tg.props.onChange("false")  -- Sound off
S.press(S.button("Save as a preset"))
local r = S.take_runs()[1]; check(S.cmd(r):find("timer preset add 25m %-%-label= %-%-cycles forever") ~= nil, "save as preset command: " .. S.cmd(r))
S.last_cb({ exitCode = 0, stderr = "" }); check(S.has_text("Saved as a preset"), "preset saved message")
S.press(S.button("arrow-left"))

-- Stopwatch tab
onIpc("stopwatch")
check(S.has_text("00:00.00") and S.has_text("Ready."), "idle stopwatch face")
check(S.has_text("Nothing timed yet"), "idle with no history says so")
S.press(S.button("Start")); local c = S.take_runs()[1]
check(S.cmd(c):find("^stopwatch start %-%-at %d+%.%d+$") ~= nil, "Start sends the press time: " .. S.cmd(c))
S.press(S.button("Lap")); check(#S.take_runs() == 0, "Lap does nothing while stopped")
-- running with laps
data.stopwatch = { state = "running", started_at = now - 20, base = 5, lap_start = 10, elapsed = 25, average = 5,
  laps = { { n = 1, split = 4, total = 4, best = true, worst = false }, { n = 2, split = 6, total = 10, best = false, worst = true } } }
S.state["rv.data"] = data; for _, f in ipairs(S.watchers["rv.data"] or {}) do f(data) end
check(S.interval == nil, "the panel never sets an update interval (Noctalia ignores it there)")
check(S.state["rv.fast"] ~= nil and S.state["rv.fast"] > S.now_ms, "running stopwatch on screen => asks the service for a fast beat")
check(S.has_text("00:25.0"), "running stopwatch shows tenths: " .. table.concat(S.labels(), "|"))
check(S.has_text("Lap 3   00:15.0"), "current lap line: " .. table.concat(S.labels(), "|"))
S.now_ms = S.now_ms + 150; S.set_state("rv.frame", S.now_ms)  -- 150, not 100: clear of a tenth boundary in floating point
check(S.has_text("00:25.1"), "a beat from the service redraws the face: " .. table.concat(S.labels(), "|"))
local asked = S.state["rv.fast"]
S.now_ms = S.now_ms + 1200; S.set_state("rv.frame", S.now_ms)
check(S.state["rv.fast"] > asked, "the request for beats is renewed while the panel redraws")
check(S.has_text("Fastest") and S.has_text("Slowest"), "best and worst laps are marked")
S.press(S.button("Lap")); c = S.take_runs()[1]; check(S.cmd(c):find("^stopwatch lap %-%-at") ~= nil, "Lap press sends: " .. S.cmd(c))
S.press(S.button("Pause")); check(S.cmd(S.take_runs()[1]):find("^stopwatch pause %-%-at") ~= nil, "Pause")
S.press(S.button("Reset")); check(S.cmd(S.take_runs()[1]):find("^stopwatch reset %-%-at") ~= nil, "Reset")
S.press(S.button("Copy laps")); check(S.cmd(S.take_runs()[1]) == "stopwatch laps --copy", "Copy laps")
S.last_cb({ exitCode = 0, stderr = "" }); check(S.has_text("Copied 2 laps."), "copy confirmation")
data.stopwatch.state = "paused"; data.stopwatch.base = 25
for _, f in ipairs(S.watchers["rv.data"]) do f(data) end
check(S.button("Resume") ~= nil and S.has_text("00:25.00"), "paused: Resume button, hundredths again")
local fast_before = S.state["rv.fast"]
S.now_ms = S.now_ms + 5000; S.set_state("rv.frame", S.now_ms)
check(S.state["rv.fast"] == fast_before, "a paused stopwatch asks for no beats")
data.stopwatch = { state = "idle", laps = {}, elapsed = 0 }
data.stopwatch_history = { { began = now - 4000, ended = now - 3000, elapsed = 1000.5, laps = { 1, 2, 3 } } }
for _, f in ipairs(S.watchers["rv.data"]) do f(data) end
check(S.has_text("Past runs") and S.has_text("16:40.50") and S.has_text("3 laps"), "history rows")
S.press(S.button("Clear history")); check(S.cmd(S.take_runs()[1]) == "stopwatch clear-history", "clear history")

-- many laps are capped
local many = {}; for i = 1, 200 do many[i] = { n = i, split = 1, total = i, best = false, worst = false } end
data.stopwatch = { state = "running", started_at = now, base = 0, lap_start = 200, laps = many, average = 1 }
for _, f in ipairs(S.watchers["rv.data"]) do f(data) end
check(#S.findAll(function(n) return n.kind == "row" and n.props.key and tostring(n.props.key):find("^lap%-%d") end) == 60, "at most 60 lap rows drawn")
check(S.has_text("140 earlier laps"), "the rest is explained")

-- update() redraws the clock tabs
S.now_ms = S.now_ms + 1000; update(); check(true, "update() runs on the stopwatch tab")

-- settings and preview
onIpc("settings")
check(S.has_text("Add time button") and S.has_text("2 min"), "settings: timer step")
S.press(S.find(function(n) return n.kind == "button" and n.props.text == "Preview a finished timer" end))
check(S.state["rv.preview"] and S.state["rv.preview"].kind == "timer", "preview button asks for a timer preview")
print("ALL PANEL CHECKS PASSED")
