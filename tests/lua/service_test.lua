package.path = (arg[0]:match("^(.*/)") or "./") .. "?.lua;" .. package.path
local S = require("stub")
local REPO = (os.getenv("HENCALL_PLUGIN_DIR") or "integrations/noctalia/hencall") .. "/"
local function check(cond, msg) if not cond then error("FAIL: " .. msg, 2) end print("ok  " .. msg) end

dofile(REPO .. "service.luau")

check(#S.streams == 1 and S.streams[1].cmd == "exec python3 -I '/plugin/watch.py'", "starts the state helper: " .. tostring(S.streams[1] and S.streams[1].cmd))
check(S.interval == 3000, "idle tick is 3 s")
check(S.state["rv.alive"] == false and S.state["rv.fast"] == 0 and S.state["rv.frame"] == 0, "published keys start quiet")
local stream = S.streams[1].cb

local publishes = 0
S.watchers["rv.data"] = { function() publishes = publishes + 1 end }

-- the daemon appears
local first = { alive = true, state = { pid = 1, alarms = {}, settings = { glass = "clear" }, timers = {} } }
S.json["L1"] = first
stream("L1")
check(S.state["rv.alive"] == true and S.state["rv.data"].settings.glass == "clear", "a pushed state becomes rv.data and rv.alive")
check(publishes == 1, "published once")
stream("L1")
check(publishes == 1, "the same line twice is not published twice")
S.json['{"hb":1}'] = { hb = 1 }
stream('{"hb":1}')
check(publishes == 1 and S.state["rv.alive"] == true, "a beat from the helper changes nothing")
S.json["L2"] = { alive = false, state = first.state }
stream("L2")
check(S.state["rv.alive"] == false, "a dead daemon flips rv.alive")
S.json["L3"] = { alive = false }
stream("L3")
check(S.state["rv.data"].settings.glass == "clear", "no state in the line: the last one is kept")

-- the heartbeat file, every 6 s of ticks
local function beat_file() for path, text in pairs(S.files) do if path:find("frontend$") then return text end end end
S.now_ms = S.now_ms + 3000; update()
local beat = beat_file()
check(beat ~= nil, "heartbeat file written")
S.now_ms = S.now_ms + 3000; update()
check(beat_file() == beat, "not renewed after 3 s")
S.now_ms = S.now_ms + 3000; update()
check(beat_file() ~= beat, "renewed after 6 s (the daemon accepts up to 15)")

-- a ringing alarm appears and goes: the popup layer follows the pushed state
S.json["R1"] = { alive = true, state = { pid = 1, alarms = {}, settings = {}, ringing = { started = 5, popup = true, dim = true, items = { { id = 1 } } } } }
stream("R1")
check(S.shown and S.shown.popup == true, "a pushed ring opens the popup layer")
S.json["R2"] = { alive = true, state = { pid = 1, alarms = {}, settings = {} } }
stream("R2")
check(S.shown.popup == false, "and a pushed all-clear closes it")

-- the fast beat for the stopwatch face
local calls = #S.intervals
S.set_state("rv.fast", S.now_ms + 2500)
check(S.interval == 100, "the panel asking for beats => 100 ms tick")
update()
check(S.state["rv.frame"] == S.now_ms, "each fast tick publishes rv.frame")
S.now_ms = S.now_ms + 100; update()
check(S.state["rv.frame"] == S.now_ms and S.interval == 100, "and stays fast while the request lasts")
local n = #S.intervals
update(); update()
check(#S.intervals == n, "ticks do not re-set the interval")
S.now_ms = S.now_ms + 3000; update()
check(S.interval == 3000, "the request lapses by itself: back to the idle tick")
local frame = S.state["rv.frame"]
S.now_ms = S.now_ms + 3000; update()
check(S.state["rv.frame"] == frame, "no frames once idle")

-- a preview needs the tick to notice its end
S.set_state("rv.preview", { kind = "strip", started = S.now_ms / 1000 })
check(S.interval == 250, "a preview raises the tick to 250 ms")
S.set_state("rv.preview", false)
check(S.interval == 3000, "and the end of it lowers it again")

-- the helper dies: noticed by its silence, started again
local streams = #S.streams
S.now_ms = S.now_ms + 15000; update()
check(#S.streams == streams, "15 s of silence is not enough (it beats every 10 s)")
S.now_ms = S.now_ms + 15000; update()
check(#S.streams == streams + 1 and #S.logged == 1, "after 30 s of silence the helper is started again")
S.json["B"] = { hb = 1 }
S.streams[#S.streams].cb("B")
S.now_ms = S.now_ms + 10000; update()
check(#S.streams == streams + 1, "and a beat from the new one keeps it from being started again")

print("ALL SERVICE CHECKS PASSED")
