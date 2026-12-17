--!nonstrict
-- HenCall bar button: an alarm-clock glyph. Left click opens the panel; right click stops
-- ringing alarms or closes the reminder strip.
--
-- The slot on the left of the glyph shows, in this order of importance:
--   1. in the last minute before an alarm, snooze or reminder: a seconds counter (59, 58 ... 0). The
--      "countdown" setting turns this one off.
--   2. while a timer runs: the time left on the one that ends first (4:12). The glyph becomes an hourglass.
--   3. while the stopwatch runs or is paused: its time (1:02:03, dimmed when paused). The glyph becomes a
--      stopwatch.
-- The slot is always reserved, so the button never changes width (the bar's centre group is balanced to
-- the pixel) and nothing around it moves. Its width is in config.toml too: [widget.spacer_center] is
-- shorter by the same amount than it would be with a 22 px slot.

local HENCALL = (noctalia.getenv("HOME") or "") .. "/.local/bin/hencall"
local MONO = "JetBrainsMono Nerd Font"

local SLOT_W = 58       -- room for "12:34:56" at COUNT_SIZE (8 characters of 7.2 px)
local GAP = 2           -- between the digits and the glyph
local COUNT_SIZE = 12
local WINDOW = 60       -- seconds before the ring in which the counter shows (59 ... 0)
-- How often update() runs. A fixed interval is exact (the requested time plus a millisecond), but setting one
-- restarts the timer and delays the next tick by about 0.1 s, so it is only set when the mode changes.
local IDLE_MS = 5000    -- nothing on the slot: only to notice that an alarm is about to come within the last minute
local CLOCK_MS = 1000   -- a timer or the stopwatch on the slot: the digits change once a second
local COUNT_MS = 250    -- the last minute before an alarm: the seconds counter should be on time

local lastSignature = nil
local mode = nil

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

-- 65 -> "1:05", 3725 -> "1:02:05"
local function clockText(seconds)
  local whole = math.max(0, math.floor(seconds))
  local h = whole // 3600
  local m = (whole % 3600) // 60
  local s = whole % 60
  if h > 0 then
    return string.format("%d:%02d:%02d", h, m, s)
  end
  return string.format("%d:%02d", m, s)
end

-- The timer that ends first, how many run and how many are paused.
local function timersOf(data, now)
  local soonest, running, paused = nil, 0, 0
  for _, t in ipairs(data.timers or {}) do
    if t.state == "running" then
      running = running + 1
      if soonest == nil or t.ends_at < soonest.ends_at then
        soonest = t
      end
    else
      paused = paused + 1
    end
  end
  return soonest, running, paused
end

local function stopwatchSeconds(sw, now)
  if sw == nil or sw.state == nil or sw.state == "idle" then
    return nil
  end
  if sw.state == "running" then
    return (sw.base or 0) + math.max(0, now - (sw.started_at or now))
  end
  return sw.base or 0
end

-- Seconds until the next ring: alarms, snoozes and reminders count (the daemon's `next`). A timer has its own
-- display, so it is not the "next ring" here.
local function secondsLeft(data, now)
  local nxt = data.next
  if data.ringing ~= nil or data.nudge ~= nil or nxt == nil or nxt.at == nil or nxt.kind == "timer" then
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

-- Quick only inside the last minute (plus a margin) or while a clock is shown, slow otherwise.
local function pace(counting, ticking)
  local want = counting and COUNT_MS or (ticking and CLOCK_MS or IDLE_MS)
  if want ~= mode then
    mode = want
    noctalia.setUpdateInterval(want)
  end
end

-- One line per running thing, for the tooltip.
local function clockLines(data, now)
  local lines = {}
  local timers = {}
  for _, t in ipairs(data.timers or {}) do
    local left = t.state == "running" and math.max(0, math.ceil(t.ends_at - now)) or math.max(0, math.ceil(t.left or 0))
    table.insert(timers, (t.title or "Timer") .. " " .. clockText(left) .. (t.state == "running" and "" or " (paused)"))
  end
  for i, line in ipairs(timers) do
    if i > 4 then
      table.insert(lines, "and " .. (#timers - 4) .. " more timers")
      break
    end
    table.insert(lines, line)
  end
  local sw = stopwatchSeconds(data.stopwatch, now)
  if sw ~= nil then
    table.insert(lines, "Stopwatch " .. clockText(sw) .. (data.stopwatch.state == "paused" and " (paused)" or ""))
  end
  return lines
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
  local lines = clockLines(data, now)
  local nxt = data.next
  if nxt ~= nil and nxt.at ~= nil and nxt.kind ~= "timer" then
    local what = nxt.kind == "reminder" and "Next reminder in " or "Next alarm in "
    table.insert(lines, what .. until_(left) .. ": " .. (nxt.title or "Alarm"))
  end
  if #lines > 0 then
    table.insert(lines, "Click to open HenCall")
    return "set", table.concat(lines, "\n")
  end
  return "idle", "Nothing coming up. Click to add an alarm, timer or reminder."
end

-- What goes in the slot, and which glyph to draw: { text, dim, glyph }.
local function slotOf(data, now, state, left)
  local soonest = timersOf(data, now)
  local count = state == "set" and countdown(data, left) or nil
  if count ~= nil then
    return tostring(count), false, soonest ~= nil and "hourglass" or "alarm"
  end
  if state ~= "set" and state ~= "idle" then
    return nil, false, nil
  end
  if soonest ~= nil then
    return clockText(math.ceil(math.max(0, soonest.ends_at - now))), false, "hourglass"
  end
  local sw = stopwatchSeconds(data.stopwatch, now)
  if sw ~= nil then
    return clockText(sw), data.stopwatch.state == "paused", "stopwatch"
  end
  return nil, false, nil
end

local function render()
  local data = noctalia.state.get("rv.data") or {}
  local now = noctalia.nowMs() / 1000
  local left = secondsLeft(data, now)
  local soonest = timersOf(data, now)
  local sw = data.stopwatch
  local counting = left ~= nil and left <= WINDOW + 5 and (data.settings or {}).countdown ~= false
  pace(counting, soonest ~= nil or (sw ~= nil and sw.state == "running"))
  local state, tip = summarize(data, now, left)
  local slot, slotDim, clockGlyph = slotOf(data, now, state, left)
  local signature = state .. "|" .. tip .. "|" .. tostring(slot) .. "|" .. tostring(slotDim)
  if signature == lastSignature then
    return
  end
  lastSignature = signature
  local glyph = (state == "ringing" or state == "reminding") and "bell-ringing" or (clockGlyph or "alarm")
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
      slot ~= nil and ui.label({
        text = slot, fontSize = COUNT_SIZE, fontWeight = "bold", fontFamily = MONO, color = "primary",
        opacity = slotDim and 0.55 or 1,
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
      noctalia.runAsync({ HENCALL, "--quick", "stop" })
    end
  end
end
