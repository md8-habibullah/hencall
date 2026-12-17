package.path = (arg[0]:match("^(.*/)") or "./") .. "?.lua;" .. package.path
local S = require("stub")
local REPO = (os.getenv("HENCALL_PLUGIN_DIR") or "integrations/noctalia/hencall") .. "/"
local function check(cond, msg) if not cond then error("FAIL: " .. msg, 2) end print("ok  " .. msg) end
local now = S.now_ms / 1000

local function setdata(d) S.state["rv.data"] = d; for _, f in ipairs(S.watchers["rv.data"] or {}) do f(d) end end
S.state["rv.alive"] = true; S.state["rv.data"] = { alarms = {}, settings = {} }
dofile(REPO .. "bar.luau")
local function slot() local t; S.walk(S.rendered, function(n) if n.kind == "label" and not t then t = n end end); return t and t.props.text, t and t.props.opacity end
local function glyph() local g; S.walk(S.rendered, function(n) if n.kind == "glyph" then g = n.props.name end end); return g end

update()
check(slot() == nil and glyph() == "alarm" and S.tooltip:find("Nothing coming up"), "idle: alarm glyph, empty slot")
check(S.interval == 5000, "idle: slow redraw")

setdata({ alarms = {}, settings = {}, timers = { { id = 1, title = "Tea", state = "running", ends_at = now + 252.4, left = 252 },
                                                   { id = 2, title = "Eggs", state = "running", ends_at = now + 600, left = 600 } },
          next = { kind = "timer", at = now + 252.4, title = "Tea" } })
update()
check(slot() == "4:13" and glyph() == "hourglass", "timer: soonest end (ceil) 4:13 and an hourglass, got " .. tostring(slot()))
check(S.tooltip:find("Tea 04:13") == nil and S.tooltip:find("Tea 4:13") and S.tooltip:find("Eggs 10:00"), "tooltip lists both timers: " .. S.tooltip:gsub("\n", " | "))
check(S.interval == 1000, "a running timer redraws once a second (fixed tick, set once)")
local ticks_before = #S.intervals
update(); update()
check(#S.intervals == ticks_before, "ticking never re-sets the interval (that would delay every tick)")
S.now_ms = S.now_ms + 1000; update()
check(slot() == "4:12", "a second later: 4:12, got " .. tostring(slot()))
now = S.now_ms / 1000

setdata({ alarms = {}, settings = {}, timers = { { id = 1, title = "Long", state = "running", ends_at = now + 7325, left = 7325 } } })
update(); check(slot() == "2:02:05", "over an hour: h:mm:ss, got " .. tostring(slot()))

setdata({ alarms = {}, settings = {}, stopwatch = { state = "running", started_at = now - 3725, base = 0, laps = {} } })
update(); check(slot() == "1:02:05" and glyph() == "stopwatch", "stopwatch running: " .. tostring(slot()))
setdata({ alarms = {}, settings = {}, stopwatch = { state = "paused", base = 75, laps = {} } })
update(); local t, op = slot(); check(t == "1:15" and op == 0.55, "paused stopwatch is dimmed")
check(S.tooltip:find("Stopwatch 1:15 %(paused%)") ~= nil, "paused tooltip")

setdata({ alarms = {}, settings = {}, timers = { { id = 3, title = "Tea", state = "paused", left = 90 } } })
update(); check(slot() == nil and S.tooltip:find("Tea 1:30 %(paused%)"), "paused timer: no slot text, tooltip says paused")

-- an alarm in the last minute wins the slot
setdata({ alarms = {}, settings = { countdown = true }, next = { kind = "alarm", at = now + 42, title = "Wake" },
          timers = { { id = 1, title = "Long", state = "running", ends_at = now + 3000, left = 3000 } } })
update(); check(slot() == "42" or slot() == "41", "alarm in 42 s beats the timer: " .. tostring(slot()))
setdata({ alarms = {}, settings = { countdown = false }, next = { kind = "alarm", at = now + 42, title = "Wake" },
          timers = { { id = 1, title = "Long", state = "running", ends_at = now + 3000, left = 3000 } } })
update(); check(slot() == "50:00" or slot() == "49:59", "countdown off: the timer is shown instead: " .. tostring(slot()))
-- ringing and reminding: nothing in the slot
setdata({ alarms = {}, settings = {}, ringing = { items = { { id = 1 } }, title = "Wake" }, timers = { { id = 1, state = "running", ends_at = now + 5 } } })
update(); check(slot() == nil and glyph() == "bell-ringing", "ringing: bell, empty slot")
-- the service not running
S.state["rv.alive"] = false; setdata({ alarms = {}, settings = {} }); update()
check(S.tooltip:find("not running"), "service off")
S.state["rv.alive"] = true

-- the timer ring card
local S2 = require("stub")
dofile(REPO .. "popup.luau")
local r = { id = 1000001, label = "Tea", title = "Tea", time = "16:41", cause = "timer", kind = "timer", duration = 240, snooze_minutes = 2,
  popup = true, dim = true, dim_level = 0.7, started = now, deadline = now + 20, ring_seconds = 20, sound = true, many = false }
r.items = { r }
setdata({ alarms = {}, settings = {}, ringing = r })
check(S.has_text("Time's up") and S.has_text("4 min timer") and S.has_text("Tea"), "timer card text: " .. table.concat(S.labels(), "|"))
check(S.button("+2 min") ~= nil and S.button("Stop") ~= nil and S.button("Snooze 2 min") == nil, "timer card buttons: +2 min and Stop")
S.press(S.button("+2 min")); check(S.cmd(S.take_runs()[1]) == "snooze", "+2 min sends snooze (the engine turns it into more time)")
-- an ordinary alarm is unchanged
local a = { id = 3, label = "Wake", title = "Wake", time = "06:30", cause = "alarm", kind = "alarm", snooze_minutes = 5, popup = true, dim = false, started = now + 5, deadline = now + 25, ring_seconds = 20, many = false }
a.items = { a }; setdata({ alarms = {}, settings = {}, ringing = a })
check(S.has_text("06:30") and S.button("Snooze 5 min") ~= nil, "alarm card unchanged")
-- timer inside a list
local l = { id = 1000001, kind = "timer", title = "Tea", time = "16:41", snooze_minutes = 1, started = now + 9, deadline = now + 30, ring_seconds = 20, popup = true, dim = true, many = true, items = { { id = 1000001, kind = "timer", title = "Tea", time = "16:41", snooze_minutes = 1 }, { id = 3, kind = "alarm", title = "Wake", time = "06:30", snooze_minutes = 5 } } }
setdata({ alarms = {}, settings = {}, ringing = l })
check(S.button("+1 min") ~= nil and S.button("Snooze 5 min") ~= nil, "a list shows '+1 min' for the timer and 'Snooze 5 min' for the alarm")
print("ALL BAR/POPUP CHECKS PASSED")
