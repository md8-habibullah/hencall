--!nonstrict
-- HenCall service (headless).
--
--  * reads the daemon's state file about four times a second and publishes it as
--    noctalia.state "rv.data" (and "rv.alive" while the daemon process exists)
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

noctalia.setUpdateInterval(250)

local DIR = (noctalia.getenv("XDG_RUNTIME_DIR") or "") .. "/hencall"
local STATE_FILE = DIR .. "/state.json"
local HEARTBEAT_FILE = DIR .. "/frontend"
local HEARTBEAT_MS = 4000

local lastRaw = nil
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
        { id = -2, label = "Drink some water", icon = "droplet" },
      }
    end
    return key, "nudge", {
      items = items, started = p.started, deadline = p.started + seconds, seconds = seconds, popup = true,
      dim = true, dim_level = s.reminder_dim_level or 0.4, minutes = minutes,
      snooze_minutes = s.reminder_snooze_minutes or 1, cause = "preview", again = 0, repeats = 0, preview = true,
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

noctalia.state.watch("rv.preview", function()
  publishData()
  syncPopup()
end)

noctalia.state.watch("rv.dismissed", function(key)
  if key ~= nil and key ~= "" then
    dismissedKey = key
    syncPopup()
  end
end)

function update()
  local now = noctalia.nowMs()
  if now - lastBeat >= HEARTBEAT_MS then
    lastBeat = now
    noctalia.mkdirAll(DIR)
    noctalia.writeFile(HEARTBEAT_FILE, tostring(math.floor(now)))
  end

  local raw = noctalia.readFile(STATE_FILE)
  local data = nil
  if raw ~= lastRaw then
    lastRaw = raw
    if raw ~= nil and raw ~= "" then
      data = noctalia.json.decode(raw)
    end
    if data ~= nil then
      data.alarms = data.alarms or {}
      data.settings = data.settings or {}
      base = data
      publishData()
    end
  end
  if (previewMix()) ~= previewKey then -- a preview started, ended or was taken over
    publishData()
  end

  local pid = base.pid
  local nowAlive = raw ~= nil and pid ~= nil and noctalia.fileExists("/proc/" .. tostring(math.floor(pid)))
  if nowAlive ~= alive then
    alive = nowAlive
    noctalia.state.set("rv.alive", alive)
  end
  syncPopup()
end

function onExit()
  noctalia.layer.hide("popup")
  noctalia.layer.hide("nudge")
  noctalia.layer.hide("veil")
  noctalia.removeFile(HEARTBEAT_FILE)
end
