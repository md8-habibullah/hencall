--!nonstrict
-- HenCall service (headless).
--
--  * publishes the daemon's state as noctalia.state "rv.data" (and "rv.alive" while the daemon process
--    exists). Nothing is polled: watch.py, a small helper started below, sleeps until the daemon writes
--    its state file and then prints it, so a change shows up within a few milliseconds and an idle
--    desktop costs nothing.
--  * touches a heartbeat file so the daemon knows a popup front end is running; without
--    it the daemon falls back to a notification with Stop / Snooze buttons
--  * shows the alarm screen while alarms ring, and the reminder strip (with its click-through
--    dim) while reminders are due; hides them afterwards
--  * shows a preview of either one when the panel asks for it ("rv.preview"): the cards are fed
--    made-up data built from the current settings, so what you see is what a real one will look like.
--    The daemon is not involved: no sound, no notification, no change to any reminder count.
--
-- The alarm screen and the strip tell this service what was answered ("rv.dismissed"), so
-- they disappear at once instead of waiting for the daemon's next state file.

-- How often update() runs. Setting the interval restarts the timer, so it is only ever set when the mode changes.
local IDLE_TICK_MS = 3000 -- the heartbeat and a check on the helper
local PREVIEW_TICK_MS = 250 -- a preview ends by itself, and the tick is what notices
local FAST_TICK_MS = 100 -- the beat the panel asks for while it shows a running stopwatch ("rv.fast", "rv.frame")
local tickMs = IDLE_TICK_MS
local fastUntil = 0
noctalia.setUpdateInterval(tickMs)

local DIR = (noctalia.getenv("XDG_RUNTIME_DIR") or "") .. "/hencall"
local HEARTBEAT_FILE = DIR .. "/frontend"
local HEARTBEAT_MS = 6000 -- the daemon wants one at least every 15 s
local HELPER_SILENT_MS = 25000 -- the helper says something at least every 10 s; longer silence = it is gone

local lastLine = nil
local lastHeard = 0
local lastBeat = 0
local alive = false
local shownRing = nil -- what the alarm screen was opened for
local shownStrip = nil -- what the reminder strip was opened for
local dismissedKey = nil
local base = { alarms = {}, settings = {} } -- what the daemon last published
local previewKey = nil -- the preview that is mixed into "rv.data" right now

noctalia.state.set("rv.alive", false)
noctalia.state.set("rv.data", base)
noctalia.state.set("rv.dismissed", "")
noctalia.state.set("rv.preview", false)
noctalia.state.set("rv.fast", 0)
noctalia.state.set("rv.frame", 0)

local function showRing(r)
  if r.dim then
    noctalia.layer.configure("popup", { anchors = { "top", "bottom", "left", "right" }, width = 0, height = 0 })
  else
    noctalia.layer.configure("popup", { anchors = {}, width = 0, height = 0 })
  end
  noctalia.layer.show("popup")
end

local function syncRing(r)
  local want = alive and r ~= nil and r.popup == true and dismissedKey ~= "ring:" .. tostring(r.started)
  -- without a dim the surface is just the card, so it is reopened when the number of alarms changes its size
  local shape = want and (tostring(r.started) .. ":" .. tostring(r.dim) .. ":" .. (r.dim and "" or tostring(#r.items))) or nil
  if shape == shownRing then
    return
  end
  if shownRing ~= nil then
    noctalia.layer.hide("popup")
  end
  if shape ~= nil then
    showRing(r)
  end
  shownRing = shape
end

local function syncStrip(n)
  local want = alive and n ~= nil and n.popup == true and dismissedKey ~= "strip:" .. tostring(n.started)
  local shape = want and (tostring(n.started) .. ":" .. tostring(#n.items) .. ":" .. tostring(n.dim)) or nil
  if shape == shownStrip then
    return
  end
  if shownStrip ~= nil then
    noctalia.layer.hide("nudge")
    noctalia.layer.hide("veil")
  end
  if shape ~= nil then
    if n.dim then
      noctalia.layer.show("veil") -- first, so the strip lies on top of it
    end
    noctalia.layer.show("nudge")
  end
  shownStrip = shape
end

local function syncPopup()
  local data = noctalia.state.get("rv.data")
  syncRing(data and data.ringing)
  syncStrip(data and data.nudge)
end

-- The preview: made-up "nudge" or "ringing" data in the shape the daemon publishes, built from the
-- current settings. A real alarm or reminder always takes over (and ends the preview).
local function previewMix()
  local p = noctalia.state.get("rv.preview")
  if not p then
    return nil
  end
  if base.ringing ~= nil or base.nudge ~= nil then
    noctalia.state.set("rv.preview", false)
    return nil
  end
  local now = noctalia.nowMs() / 1000
  local s = base.settings or {}
  local key = tostring(p.kind) .. ":" .. tostring(p.started)

  if p.kind == "strip" then
    local seconds = s.reminder_seconds or 30
    if now >= p.started + seconds then
      noctalia.state.set("rv.preview", false)
      return nil
    end
    local items, minutes = {}, 30
    for _, a in ipairs(base.alarms or {}) do -- your own reminders, so it reads like the real thing
      if a["repeat"] == "every" and a.enabled == true and #items < 2 then
        if #items == 0 then
          minutes = a.every_minutes or minutes
        end
        table.insert(items, { id = -(#items + 1), label = (a.label ~= nil and a.label ~= "") and a.label or "Reminder", icon = a.icon or "bell" })
      end
    end
    if #items == 0 then
      items = {
        { id = -1, label = "Look away from the screen", icon = "eye" },
        { id = -2, label = "Drink some water", icon = "bottle" },
      }
    end
    return key, "nudge", {
      items = items, started = p.started, deadline = p.started + seconds, seconds = seconds, popup = true,
      dim = true, dim_level = s.reminder_dim_level or 0.4, minutes = minutes,
      snooze_minutes = s.reminder_snooze_minutes or 1, cause = "preview", again = 0, repeats = 0, preview = true,
    }
  end

  if p.kind == "timer" then
    local ring = s.ring_seconds or 20
    if now >= p.started + ring then
      noctalia.state.set("rv.preview", false)
      return nil
    end
    local d = s.defaults or {}
    local item = {
      id = -1, label = "Tea", title = "Tea", time = noctalia.formatTime("%H:%M"), cause = "preview",
      snooze_minutes = s.timer_extra_minutes or 1, kind = "timer", duration = 240,
    }
    return key, "ringing", {
      id = item.id, label = item.label, title = item.title, time = item.time, cause = item.cause, kind = "timer",
      duration = item.duration, snooze_minutes = item.snooze_minutes, items = { item }, many = false,
      started = p.started, deadline = p.started + ring, ring_seconds = ring, popup = true, dim = d.dim ~= false,
      dim_level = s.dim_level or 0.7, sound = false, preview = true,
    }
  end

  if p.kind == "alarm" then
    local ring = s.ring_seconds or 20
    if now >= p.started + ring then
      noctalia.state.set("rv.preview", false)
      return nil
    end
    local d = s.defaults or {}
    local item = {
      id = -1, label = "Preview", title = "Alarm preview", time = noctalia.formatTime("%H:%M"),
      cause = "preview", snooze_minutes = s.snooze_minutes or 5,
    }
    return key, "ringing", {
      id = item.id, label = item.label, title = item.title, time = item.time, cause = item.cause,
      snooze_minutes = item.snooze_minutes, items = { item }, many = false, started = p.started,
      deadline = p.started + ring, ring_seconds = ring, popup = true, dim = d.dim ~= false,
      dim_level = s.dim_level or 0.7, sound = false, preview = true,
    }
  end
  return nil
end

local function publishData()
  local key, field, value = previewMix()
  previewKey = key
  if key == nil then
    noctalia.state.set("rv.data", base)
    return
  end
  local mixed = {}
  for k, v in pairs(base) do
    mixed[k] = v
  end
  mixed[field] = value
  noctalia.state.set("rv.data", mixed)
end

local function setTick()
  local want = IDLE_TICK_MS
  if noctalia.state.get("rv.preview") then
    want = PREVIEW_TICK_MS
  end
  if fastUntil > noctalia.nowMs() then
    want = FAST_TICK_MS
  end
  if want ~= tickMs then
    tickMs = want
    noctalia.setUpdateInterval(want)
  end
end

noctalia.state.watch("rv.preview", function()
  publishData()
  syncPopup()
  setTick()
end)

-- The panel asks for a fast beat while it shows a running stopwatch: until the moment it names, every tick
-- publishes "rv.frame" (and nothing else), and the panel redraws on it. When the panel stops asking, it ends.
noctalia.state.watch("rv.fast", function(until_ms)
  fastUntil = tonumber(until_ms) or 0
  setTick()
end)

noctalia.state.watch("rv.dismissed", function(key)
  if key ~= nil and key ~= "" then
    dismissedKey = key
    syncPopup()
  end
end)

-- One line from watch.py: {"alive": bool, "state": {...}} when the daemon published something new or
-- appeared or went away, {"hb": 1} now and then to show that the helper itself is still there.
local function onLine(line)
  lastHeard = noctalia.nowMs()
  if line == lastLine then
    return
  end
  local msg = noctalia.json.decode(line)
  if type(msg) ~= "table" or msg.hb ~= nil then
    return
  end
  lastLine = line
  local data = msg.state
  if type(data) == "table" then
    data.alarms = data.alarms or {}
    data.settings = data.settings or {}
    base = data
    publishData()
  end
  local nowAlive = msg.alive == true
  if nowAlive ~= alive then
    alive = nowAlive
    noctalia.state.set("rv.alive", alive)
  end
  syncPopup()
end

local function startHelper()
  lastHeard = noctalia.nowMs()
  noctalia.runStream("exec python3 -I '" .. noctalia.pluginDir() .. "/watch.py'", onLine)
end
startHelper()

function update()
  local now = noctalia.nowMs()
  local fast = fastUntil > now
  if fast then
    noctalia.state.set("rv.frame", now)
  end
  if now - lastBeat >= HEARTBEAT_MS then
    lastBeat = now
    noctalia.mkdirAll(DIR)
    noctalia.writeFile(HEARTBEAT_FILE, tostring(math.floor(now)))
  end
  if now - lastHeard >= HELPER_SILENT_MS then -- it died: start it again (it reports the current state first thing)
    noctalia.log("hencall: the state helper went quiet, starting it again")
    startHelper()
  end
  if not fast then -- during the fast beat nothing else changes: leave the rest to the slow ticks around it
    if (previewMix()) ~= previewKey then -- a preview started, ended or was taken over
      publishData()
    end
    syncPopup()
  end
  setTick()
end

function onExit()
  noctalia.layer.hide("popup")
  noctalia.layer.hide("nudge")
  noctalia.layer.hide("veil")
  noctalia.removeFile(HEARTBEAT_FILE)
end
