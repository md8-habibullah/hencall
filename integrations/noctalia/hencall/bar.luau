--!nonstrict
-- HenCall bar button: an alarm-clock glyph. Left click opens the panel; right click stops
-- ringing alarms or closes the reminder strip.
--
-- In the last minute before any alarm, snooze, timer or reminder, a seconds counter (59, 58 ... 0) appears
-- on the left of the glyph. Its slot is always reserved, so the button never changes width (the
-- bar's centre group is balanced to the pixel) and nothing around it moves. The counter is a quiet
-- warning that the popup is about to appear; the "countdown" setting turns it off.

local HENCALL = (noctalia.getenv("HOME") or "") .. "/.local/bin/hencall"
local MONO = "JetBrainsMono Nerd Font"

local SLOT_W = 22       -- room for two digits at COUNT_SIZE
local GAP = 2           -- between the digits and the glyph
local COUNT_SIZE = 12
local WINDOW = 60       -- seconds before the ring in which the counter shows (59 ... 0)
local SLOW_MS = 5000    -- redraw rate while nothing is close
local FAST_MS = 250     -- redraw rate during the last minute, so a second is never skipped

local lastSignature = nil
local interval = nil

local function until_(seconds)
  seconds = math.max(0, math.floor(seconds + 0.5))
  if seconds < 60 then
    return seconds .. "s"
  end
  local m = seconds // 60
  if m < 60 then
    return m .. "m"
  end
  local h = m // 60
  m = m % 60
  if h < 24 then
    return h .. "h " .. string.format("%02d", m) .. "m"
  end
  return (h // 24) .. "d " .. (h % 24) .. "h"
end

-- Seconds until the next ring: alarms, snoozes, timers and reminders all count (the daemon's `next`).
local function secondsLeft(data, now)
  local nxt = data.next
  if data.ringing ~= nil or data.nudge ~= nil or nxt == nil or nxt.at == nil then
    return nil
  end
  return nxt.at - now
end

-- 59 ... 0 inside the last minute, otherwise nil. A ring that is a moment late shows 0, not nothing.
local function countdown(data, left)
  local settings = data.settings or {}
  if settings.countdown == false or left == nil then
    return nil
  end
  if left >= WINDOW or left < -3 then
    return nil
  end
  return math.max(0, math.floor(left))
end

-- Redraw quickly only while a ring is within a minute (plus a margin), slowly otherwise.
local function pace(left)
  local want = (left ~= nil and left <= WINDOW + 5) and FAST_MS or SLOW_MS
  if want ~= interval then
    interval = want
    noctalia.setUpdateInterval(want)
  end
end

local function summarize(data, now, left)
  local alive = noctalia.state.get("rv.alive")
  local ringing = data.ringing
  if not alive then
    return "off", "HenCall is not running. Click to open the panel."
  end
  if ringing ~= nil then
    local count = #(ringing.items or {})
    if count > 1 then
      return "ringing", count .. " alarms are ringing. Right-click to stop them all."
    end
    return "ringing", (ringing.title or "Alarm") .. " is ringing. Right-click to stop."
  end
  if data.nudge ~= nil then
    return "reminding", "Time for a break. Right-click when done."
  end
  local nxt = data.next
  if nxt ~= nil and nxt.at ~= nil then
    local what = nxt.kind == "reminder" and "Next reminder in " or "Next alarm in "
    return "set", what .. until_(left) .. ": " .. (nxt.title or "Alarm") .. "\nClick to manage alarms and reminders"
  end
  return "idle", "Nothing coming up. Click to add an alarm or reminder."
end

local function render()
  local data = noctalia.state.get("rv.data") or {}
  local now = noctalia.nowMs() / 1000
  local left = secondsLeft(data, now)
  pace(left)
  local state, tip = summarize(data, now, left)
  local count = state == "set" and countdown(data, left) or nil
  local signature = state .. "|" .. tip .. "|" .. tostring(count)
  if signature == lastSignature then
    return
  end
  lastSignature = signature
  local glyph = (state == "ringing" or state == "reminding") and "bell-ringing" or "alarm"
  local color = nil
  local opacity = 1
  if state == "ringing" then
    color = "error"
  elseif state == "reminding" then
    color = "primary"
  elseif state == "idle" or state == "off" then
    opacity = 0.55
  end
  barWidget.render(ui.row({ align = "center", gap = GAP }, {
    ui.row({ width = SLOT_W, align = "center", justify = "end" }, {
      count ~= nil and ui.label({
        text = tostring(count), fontSize = COUNT_SIZE, fontWeight = "bold", fontFamily = MONO, color = "primary",
      }) or nil,
    }),
    ui.glyph({ name = glyph, color = color, opacity = opacity }),
  }))
  barWidget.setTooltip(tip)
end

function update()
  render()
end

noctalia.state.watch("rv.data", render)
noctalia.state.watch("rv.alive", render)

function onClick()
  noctalia.togglePanel("local/hencall:panel")
end

function onRightClick()
  local data = noctalia.state.get("rv.data") or {}
  if data.ringing ~= nil or data.nudge ~= nil then
    if noctalia.state.get("rv.preview") then
      noctalia.state.set("rv.preview", false) -- a preview: nothing to tell the daemon
    else
      noctalia.runAsync({ HENCALL, "stop" })
    end
  end
end
