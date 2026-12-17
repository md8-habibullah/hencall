--!nonstrict
-- HenCall panel: the Alarms, Reminders, Timers and Stopwatch tabs, the editors and the settings.
--
-- Everything shown comes from the daemon's state ("rv.data"); every change is made by running
-- the `hencall` command, so the panel, the terminal and the popup always agree.

local HENCALL = (noctalia.getenv("HOME") or "") .. "/.local/bin/hencall"
local MONO = "JetBrainsMono Nerd Font"

local DAY_KEYS = { "mon", "tue", "wed", "thu", "fri", "sat", "sun" }
local DAY_NAMES = { "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun" }
local REPEATS = {
  { key = "once", text = "Once" },
  { key = "daily", text = "Daily" },
  { key = "weekly", text = "Weekly" },
  { key = "monthly", text = "Monthly" },
  { key = "dates", text = "Dates" },
}
-- One-tap starting points for reminders: what to say, and after how long at the screen.
local REMINDERS = {
  { text = "Rest eyes (30 min)", label = "Look away from the screen", every = "30m" },
  { text = "Water (1 h)", label = "Drink some water", every = "1h" },
  { text = "Walk (2 h)", label = "Stand up and walk around", every = "2h" },
}

local view = "list" -- list | edit | timer | settings
local tab = "alarms" -- alarms | reminders | timers | stopwatch
local form = nil
local quick = "" -- what is typed in the "length" box on the Timers tab
local presetEdit = false -- the preset chips show a cross and delete when pressed
local LAP_ROWS = 60 -- laps drawn at most (a stopwatch can hold 999)
local message = nil -- { text = "...", kind = "error" | "info" }
local confirmDelete = nil
local epoch = 0 -- changing it recreates the text inputs (used to reset them)
local lastMinute = ""

local render

-- ---------------------------------------------------------------------------
-- helpers
-- ---------------------------------------------------------------------------
local function data()
  return noctalia.state.get("rv.data") or { alarms = {}, settings = {} }
end

local function settings()
  return data().settings or {}
end

local function trim(s)
  return (string.gsub(string.gsub(s or "", "^%s+", ""), "%s+$", ""))
end

-- Every command goes the quick way ("--quick": straight to the service in about 20 ms instead of 60). The few
-- it does not know (start a timer, settings, laps ...) are handed on to the normal command line unchanged.
local function run(args, done)
  local argv = { HENCALL, "--quick" }
  for _, a in ipairs(args) do
    table.insert(argv, a)
  end
  noctalia.runAsync(argv, function(res)
    local ok = res.exitCode == 0
    if ok then
      message = nil
    else
      local text = trim(string.gsub(res.stderr or "", "^hencall: ", ""))
      message = { text = text ~= "" and text or "That did not work.", kind = "error" }
    end
    if done then
      done(ok, res)
    end
    render()
  end)
end

local function setSetting(key, value)
  run({ "settings", key, tostring(value) })
end

-- Show how the reminder strip or the alarm popup looks, right now, with the current settings. The plugin
-- draws it alone: no sound, no notification, and the daemon is not involved, so no reminder count changes.
local function preview(kind)
  if not noctalia.state.get("rv.alive") then
    message = { text = "The alarm service is not running, so nothing can be shown.", kind = "error" }
    render()
    return
  end
  noctalia.state.set("rv.preview", { kind = kind, started = noctalia.nowMs() / 1000 })
  panel.close()
end

local function previewButton(kind, text)
  return ui.row({ key = "preview-" .. kind, paddingV = 4 }, {
    ui.button({ text = text, glyph = "player-play", variant = "outline", flexGrow = 1, onClick = function() preview(kind) end }),
  })
end

local function whenText(ts)
  local now = noctalia.nowMs() / 1000
  local day = noctalia.formatTime("%Y%m%d", ts)
  local clock = noctalia.formatTime("%H:%M", ts)
  if day == noctalia.formatTime("%Y%m%d", now) then
    return "today " .. clock
  elseif day == noctalia.formatTime("%Y%m%d", now + 86400) then
    return "tomorrow " .. clock
  end
  return noctalia.formatTime("%a %-d %b", ts) .. " " .. clock
end

-- 30 -> "30m", 120 -> "2h", 90 -> "90m": short enough for the big number on a list row.
local function shortInterval(minutes)
  minutes = math.floor(tonumber(minutes) or 0)
  if minutes >= 60 and minutes % 60 == 0 then
    return (minutes // 60) .. "h"
  end
  return minutes .. "m"
end

local function gap(seconds)
  seconds = math.max(0, math.floor(seconds + 0.5))
  local m = seconds // 60
  if m < 1 then
    return "less than a minute"
  elseif m < 60 then
    return m .. " min"
  end
  local h = m // 60
  m = m % 60
  if h < 24 then
    return m == 0 and (h .. " h") or (h .. " h " .. m .. " min")
  end
  return (h // 24) .. " d " .. (h % 24) .. " h"
end

local function nowSec()
  return noctalia.nowMs() / 1000
end

-- 65 -> "01:05", 3725 -> "1:02:05"; `decimals` 2 (or true) adds hundredths "01:05.25", 1 adds tenths "01:05.2".
-- Rounds down, like a stopwatch.
local function clockText(seconds, decimals)
  seconds = math.max(0, seconds or 0)
  local whole = math.floor(seconds)
  local h = whole // 3600
  local m = (whole % 3600) // 60
  local s = whole % 60
  local text = h > 0 and string.format("%d:%02d:%02d", h, m, s) or string.format("%02d:%02d", m, s)
  if decimals == 1 then
    text = text .. string.format(".%d", math.floor((seconds - whole) * 10))
  elseif decimals then
    text = text .. string.format(".%02d", math.floor((seconds - whole) * 100))
  end
  return text
end

-- 300 -> "5m", 3600 -> "1h", 5400 -> "1h30m", 45 -> "45s": for chips
local function shortSpan(seconds)
  seconds = math.floor((seconds or 0) + 0.5)
  local h = seconds // 3600
  local m = (seconds % 3600) // 60
  local s = seconds % 60
  local text = (h > 0 and (h .. "h") or "") .. (m > 0 and (m .. "m") or "") .. (s > 0 and (s .. "s") or "")
  return text ~= "" and text or "0s"
end

-- ---------------------------------------------------------------------------
-- small building blocks
-- ---------------------------------------------------------------------------
local function chip(text, selected, onClick)
  return ui.button({
    text = text, variant = selected and "primary" or "outline", controlSize = "sm", onClick = onClick,
  })
end

local function switchRow(title, hint, checked, onChange)
  local left = { ui.label({ text = title, fontSize = 14 }) }
  if hint then
    table.insert(left, ui.label({ text = hint, fontSize = 11, color = "on_surface_variant" }))
  end
  return ui.row({ gap = 12, align = "center", paddingV = 6 }, {
    ui.column({ gap = 2, flexGrow = 1 }, left),
    ui.toggle({ checked = checked == true, onChange = function(v) onChange(v == "true") end }),
  })
end

local function stepper(title, hint, valueText, onMinus, onPlus)
  return ui.row({ gap = 8, align = "center", paddingV = 6 }, {
    ui.column({ gap = 2, flexGrow = 1 }, {
      ui.label({ text = title, fontSize = 14 }),
      ui.label({ text = hint, fontSize = 11, color = "on_surface_variant" }),
    }),
    ui.button({ glyph = "minus", variant = "outline", controlSize = "sm", onClick = onMinus }),
    ui.row({ minWidth = 64, justify = "center" }, {
      ui.label({ text = valueText, fontSize = 14, fontFamily = MONO }),
    }),
    ui.button({ glyph = "plus", variant = "outline", controlSize = "sm", onClick = onPlus }),
  })
end

-- One of a few choices, as buttons in a row (the chosen one is filled).
local function choiceRow(title, hint, options, current, onPick)
  local buttons = {}
  for _, o in ipairs(options) do
    table.insert(buttons, ui.button({
      key = "choice-" .. o[1], text = o[2], variant = current == o[1] and "primary" or "outline", controlSize = "sm",
      flexGrow = 1, onClick = function() onPick(o[1]) end,
    }))
  end
  return ui.column({ gap = 6, paddingV = 6 }, {
    ui.label({ text = title, fontSize = 14 }),
    ui.label({ text = hint, fontSize = 11, color = "on_surface_variant" }),
    ui.row({ gap = 6 }, buttons),
  })
end

local function heading(text)
  return ui.label({ text = text, fontSize = 13, fontWeight = "bold", color = "primary" })
end

local function banner()
  if message == nil then
    return ui.box({ height = 0 })
  end
  local isError = message.kind == "error"
  return ui.row({ padding = 10, radius = 10, fill = isError and "error/0.16" or "primary/0.14", gap = 8, align = "center" }, {
    ui.glyph({ name = isError and "alert-circle" or "info-circle", size = 16, color = isError and "error" or "primary" }),
    ui.label({ text = message.text, fontSize = 12, color = isError and "error" or "primary", maxWidth = 330 }),
  })
end

local function header(title, backTo)
  local items = {}
  if backTo then
    table.insert(items, ui.button({
      glyph = "arrow-left", variant = "ghost",
      onClick = function() view = backTo; form = nil; message = nil; confirmDelete = nil; render() end,
    }))
  else
    table.insert(items, ui.glyph({ name = "alarm", size = 22, color = "primary" }))
  end
  table.insert(items, ui.label({ text = title, fontSize = 20, fontWeight = "bold" }))
  table.insert(items, ui.spacer({ flexGrow = 1 }))
  return items
end

-- ---------------------------------------------------------------------------
-- list view
-- ---------------------------------------------------------------------------
-- A reminder is the repeat kind "every"; it starts without sound.
local function newForm()
  local d = settings().defaults or {}
  local reminder = tab == "reminders"
  epoch = epoch + 1
  return {
    id = nil, time = "", label = "", repeatKind = reminder and "every" or "once",
    days = {}, monthDay = "", dates = "",
    everyText = "30m", windowOn = false, from = "09:00", last = "18:00", -- "Every": gap, and the optional daily window
    sound = not reminder and d.sound ~= false, notify = d.notify ~= false, popup = d.popup ~= false,
    dim = reminder or d.dim ~= false, -- a reminder's dim is light and blocks nothing
    skipAway = false, snooze = "",
    gentle = false, sitting = false, thenText = "",
  }
end

local function formFrom(a)
  epoch = epoch + 1
  local days = {}
  for _, d in ipairs(a.days or {}) do
    days[d + 1] = true
  end
  local monthDay = ""
  if a["repeat"] == "monthly" then
    monthDay = (a.month_day == -1) and "last" or tostring(a.month_day)
  end
  local kind = a["repeat"] or "once"
  return {
    id = a.id, time = string.sub(a.time or "", 1, 8), label = a.label or "", repeatKind = kind,
    days = days, monthDay = monthDay,
    dates = (kind == "dates" or kind == "once") and table.concat(a.dates or {}, ",") or "",
    everyText = kind == "every" and shortInterval(a.every_minutes) or "30m",
    windowOn = kind == "every" and (a["until"] or "") ~= "",
    from = (kind == "every" and (a["until"] or "") == "") and "09:00" or string.sub(a.time or "", 1, 5),
    last = (a["until"] or "") ~= "" and a["until"] or "18:00",
    sound = a.sound, notify = a.notify, popup = a.popup, dim = a.dim,
    skipAway = a.skip_if_away == true,
    snooze = (a.snooze_minutes or 0) > 0 and tostring(a.snooze_minutes) or "",
    gentle = a.gentle == true, sitting = a.sitting == true,
    thenText = (a.then_minutes or 0) > 0 and shortInterval(a.then_minutes) or "",
  }
end

local function newTimerForm()
  epoch = epoch + 1
  local d = settings().defaults or {}
  return {
    label = "", length = trim(quick) ~= "" and trim(quick) or "25m", cycles = 1,
    sound = d.sound ~= false, notify = d.notify ~= false, popup = d.popup ~= false, dim = d.dim ~= false,
  }
end

-- Edit and delete buttons at the end of a row (a timer cannot be edited).
local function rowButtons(a)
  local trailing
  if confirmDelete == a.id then
    trailing = ui.button({
      text = "Delete", variant = "destructive", controlSize = "sm",
      onClick = function() confirmDelete = nil; run({ "rm", tostring(a.id) }) end,
    })
  else
    trailing = ui.button({
      glyph = "trash", variant = "ghost", controlSize = "sm", tooltip = "Delete",
      onClick = function() confirmDelete = a.id; render() end,
    })
  end
  local edit = a.timer and ui.box({ width = 0, height = 0 }) or ui.button({
    glyph = "pencil", variant = "ghost", controlSize = "sm", tooltip = "Edit",
    onClick = function() form = formFrom(a); view = "edit"; message = nil; render() end,
  })
  return edit, trailing
end

local function onOffSwitch(a)
  return ui.toggle({ checked = a.enabled == true, onChange = function(v) run({ v == "true" and "on" or "off", tostring(a.id) }) end })
end

local function alarmRow(a)
  local on = a.enabled == true
  local when
  if a.snoozed_until ~= nil then
    when = "Snoozed until " .. noctalia.formatTime("%H:%M", a.snoozed_until)
  elseif on and a.next ~= nil then
    when = string.upper(string.sub(whenText(a.next), 1, 1)) .. string.sub(whenText(a.next), 2)
  elseif a.last_fired ~= nil and a.last_fired > 0 and (a["repeat"] == "once" or a["repeat"] == "dates") then
    when = "Done"
  else
    when = "Off"
  end
  local edit, trailing = rowButtons(a)
  return ui.row({
    key = "row-" .. tostring(a.id), gap = 10, padding = 10, align = "center", radius = 14,
    fill = "surface_container_high/0.55",
  }, {
    ui.label({
      text = string.sub(a.time or "", 1, 5),
      fontSize = 28, fontWeight = "bold", fontFamily = MONO, color = on and "primary" or "outline",
    }),
    ui.column({ gap = 2, flexGrow = 1 }, {
      ui.label({ text = (a.label ~= nil and a.label ~= "") and a.label or "Alarm", fontSize = 14, maxLines = 1, maxWidth = 160, opacity = on and 1 or 0.6 }),
      ui.label({ text = a.summary or "", fontSize = 11, color = "on_surface_variant", maxLines = 2, maxWidth = 160 }),
      ui.label({ text = when, fontSize = 11, color = on and "primary" or "outline", maxLines = 1, maxWidth = 160 }),
    }),
    onOffSwitch(a),
    edit,
    trailing,
  })
end

-- A reminder row: what it is, and a bar that fills with your screen time until it is due. A gentle
-- reminder at a clock time has no bar: it just says when.
local function reminderRow(a)
  local on = a.enabled == true
  local screen = data().screen or {}
  local timed = a["repeat"] ~= "every"
  local total = math.max(60, a.total or ((a.every_minutes or 1) * 60))
  local left = a.left or total
  local when
  if not on then
    when = "Off"
  elseif timed then
    if a.next ~= nil then
      when = string.upper(string.sub(whenText(a.next), 1, 1)) .. string.sub(whenText(a.next), 2)
    else
      when = "Done"
    end
  elseif a.active == false then
    when = "Not at this hour or day"
  elseif a.passed then
    when = "After your next break"
  elseif a.waiting then
    when = "With the next reminder"
  elseif not screen.present then
    when = "Paused, " .. gap(left) .. " left"
  else
    when = "In " .. gap(left)
  end
  local lines = {
    ui.label({ text = (a.label ~= nil and a.label ~= "") and a.label or "Reminder", fontSize = 14, maxLines = 2, maxWidth = 190, opacity = on and 1 or 0.6 }),
    ui.label({ text = a.summary or "", fontSize = 11, color = "on_surface_variant", maxLines = 2, maxWidth = 190 }),
    ui.label({ text = when, fontSize = 11, color = on and "primary" or "outline", maxLines = 1, maxWidth = 190 }),
  }
  if on and not timed then
    local filled = a.passed and 1 or math.max(0, math.min(1, 1 - left / total))
    table.insert(lines, ui.progress({ progress = filled, fill = "primary", track = "outline_variant/0.35", height = 3, radius = 2 }))
  end
  local edit, trailing = rowButtons(a)
  return ui.row({
    key = "row-" .. tostring(a.id), gap = 12, padding = 10, align = "center", radius = 14,
    fill = "surface_container_high/0.55",
  }, {
    ui.glyph({ name = a.icon or "bell", size = 26, color = on and "primary" or "outline" }),
    ui.column({ gap = 3, flexGrow = 1, align = "stretch" }, lines),
    onOffSwitch(a),
    edit,
    trailing,
  })
end

local function emptyState(glyph, title, hint, extra)
  local items = {
    ui.glyph({ name = glyph, size = 34, color = "outline" }),
    ui.label({ text = title, fontSize = 15 }),
    ui.label({ text = hint, fontSize = 12, color = "on_surface_variant" }),
  }
  if extra then
    table.insert(items, extra)
  end
  return ui.column({ gap = 8, padding = 28, align = "center" }, items)
end

local function split()
  local alarms, reminders = {}, {}
  for _, a in ipairs(data().alarms or {}) do
    local reminder = a["repeat"] == "every" or (a.gentle == true and not a.timer)
    table.insert(reminder and reminders or alarms, a)
  end
  table.sort(alarms, function(x, y)
    if x.time == y.time then
      return x.id < y.id
    end
    return x.time < y.time
  end)
  local function group(a) -- by the gap, then the long-sitting ones, then those at a clock time
    if a["repeat"] ~= "every" then
      return 3
    end
    return a.sitting and 2 or 1
  end
  table.sort(reminders, function(x, y)
    if group(x) ~= group(y) then
      return group(x) < group(y)
    end
    if group(x) == 3 and x.time ~= y.time then
      return x.time < y.time
    end
    if group(x) < 3 and x.every_minutes ~= y.every_minutes then
      return x.every_minutes < y.every_minutes
    end
    return x.id < y.id
  end)
  return alarms, reminders
end

local function statusLine(text)
  return ui.label({ text = text, fontSize = 12, color = "on_surface_variant", maxWidth = 380 })
end

local function alarmsTab(alarms)
  local text = "No alarm is set."
  local best, name = nil, nil
  for _, a in ipairs(alarms) do
    local at = a.snoozed_until or a.next
    if at ~= nil and (best == nil or at < best) then
      best, name = at, (a.label ~= nil and a.label ~= "") and a.label or "Alarm"
    end
  end
  if best ~= nil then
    text = "Next: " .. name .. ", " .. whenText(best) .. " (in " .. gap(best - noctalia.nowMs() / 1000) .. ")"
  end

  local rows = {}
  for _, a in ipairs(alarms) do
    table.insert(rows, alarmRow(a))
  end
  if #rows == 0 then
    table.insert(rows, emptyState("alarm-off", "No alarms yet", "Press New alarm. Timers have their own tab."))
  end
  return { statusLine(text), ui.scroll({ key = "alarm-list", flexGrow = 1, gap = 8 }, rows) }
end

local function remindersTab(reminders)
  local screen = data().screen or {}
  local minutes = math.floor((screen.since_break or 0) / 60)
  local text
  if #reminders == 0 then
    text = "Breaks, water, resting your eyes."
  elseif not screen.counting then
    text = "All reminders are off."
  elseif not screen.present then
    text = "Paused while you are away."
  elseif screen.held then
    text = "A reminder is waiting: a window is full screen."
  elseif minutes < 1 then
    text = "You just sat down."
  else
    text = "At the screen for " .. gap(minutes * 60) .. " since your last break."
  end

  local rows = {}
  local cared = false
  for _, a in ipairs(reminders) do
    table.insert(rows, reminderRow(a))
    cared = cared or a.gentle == true
  end
  local function careButton()
    return ui.button({
      key = "care", text = "Add care reminders", glyph = "sparkles", variant = "outline", controlSize = "sm",
      tooltip = "Lips, skin, bedtime and long sittings. Gentle: they do not interrupt on their own.",
      onClick = function() run({ "care" }) end,
    })
  end
  if #rows == 0 then
    local starts = {}
    for _, r in ipairs(REMINDERS) do
      table.insert(starts, ui.button({
        text = r.text, variant = "outline", controlSize = "sm",
        onClick = function() run({ "add", "every", r.every, "--label=" .. r.label }) end,
      }))
    end
    table.insert(starts, careButton())
    table.insert(rows, emptyState("bell", "No reminders yet", "Add one of the basics with one tap.", ui.column({ gap = 6, align = "center" }, starts)))
  else
    local rest = settings().break_minutes or 5
    if not cared then
      table.insert(rows, ui.row({ key = "care-row", paddingV = 4, justify = "center" }, { careButton() }))
    end
    table.insert(rows, ui.column({ key = "how", padding = 6 }, {
      ui.label({
        text = "Only time at the PC counts. A " .. rest .. " minute break starts them over, except gentle ones. Reminders due together share one strip, and your screen stays usable.",
        fontSize = 11, color = "on_surface_variant", maxWidth = 370, maxLines = 4,
      }),
    }))
  end
  return { statusLine(text), ui.scroll({ key = "reminder-list", flexGrow = 1, gap = 8 }, rows) }
end

-- ---------------------------------------------------------------------------
-- timers
-- ---------------------------------------------------------------------------
local function extraMinutes()
  return math.floor(tonumber(settings().timer_extra_minutes) or 1)
end

local function cycleText(t)
  if (t.cycles or 1) == 1 then
    return ""
  end
  return (t.cycles or 0) == 0 and ("run " .. (t.run or 1)) or ("run " .. (t.run or 1) .. " of " .. t.cycles)
end

local function timerRow(t)
  local running = t.state == "running"
  local left = running and math.max(0, t.ends_at - nowSec()) or math.max(0, t.left or 0)
  local total = math.max(1, t.total or t.duration or 1)
  local progress = math.min(1, math.max(0, 1 - left / total))
  local id = tostring(t.id)
  local sub = cycleText(t)
  if not running then
    sub = sub ~= "" and (sub .. ", paused") or "Paused"
  end
  local trash
  if confirmDelete == "t" .. id then
    trash = ui.button({
      key = "del", text = "Delete", variant = "destructive", controlSize = "sm",
      onClick = function() confirmDelete = nil; run({ "timer", "rm", id }) end,
    })
  else
    trash = ui.button({
      key = "del", glyph = "trash", variant = "ghost", controlSize = "sm", tooltip = "Delete",
      onClick = function() confirmDelete = "t" .. id; render() end,
    })
  end
  return ui.column({
    key = "timer-" .. id, gap = 6, padding = 12, radius = 14, fill = "surface_container_high/0.55", align = "stretch",
  }, {
    ui.row({ key = "head", gap = 8, align = "center" }, {
      ui.label({ text = t.title or "Timer", fontSize = 14, maxLines = 1, maxWidth = 240, opacity = running and 1 or 0.7 }),
      ui.spacer({ flexGrow = 1 }),
      ui.label({ text = sub, fontSize = 11, color = "on_surface_variant" }),
    }),
    ui.row({ key = "body", gap = 4, align = "center" }, {
      ui.label({
        text = clockText(math.ceil(left)), fontSize = 30, fontWeight = "bold", fontFamily = MONO,
        color = running and "primary" or "outline",
      }),
      ui.spacer({ flexGrow = 1 }),
      ui.button({
        key = "toggle", glyph = running and "player-pause" or "player-play", variant = "secondary", controlSize = "sm",
        tooltip = running and "Pause" or "Resume",
        onClick = function() run({ "timer", running and "pause" or "resume", id }) end,
      }),
      ui.button({
        key = "more", text = "+" .. extraMinutes() .. "m", variant = "ghost", controlSize = "sm",
        tooltip = "Add " .. extraMinutes() .. " min",
        onClick = function() run({ "timer", "add", id, extraMinutes() .. "m" }) end,
      }),
      ui.button({
        key = "again", glyph = "rotate", variant = "ghost", controlSize = "sm", tooltip = "Start over",
        onClick = function() run({ "timer", "restart", id }) end,
      }),
      trash,
    }),
    ui.progress({
      key = "bar", progress = progress, fill = running and "primary" or "outline", track = "outline_variant/0.35",
      height = 3, radius = 2,
    }),
  })
end

local function presetText(p)
  local text = ((p.label ~= nil and p.label ~= "") and (p.label .. " ") or "") .. shortSpan(p.seconds)
  if (p.cycles or 1) == 0 then
    text = text .. " loop"
  elseif (p.cycles or 1) > 1 then
    text = text .. " x" .. p.cycles
  end
  return text
end

local function startArgs(seconds, label, cycles)
  local args = { "timer", "start", tostring(seconds) .. "s", "--label=" .. (label or "") }
  table.insert(args, "--cycles")
  table.insert(args, (cycles or 1) == 0 and "forever" or tostring(cycles or 1))
  return args
end

local function startQuick()
  local text = trim(quick)
  if text == "" then
    message = { text = "Enter a length, like 25m, 1h30m or 5:00.", kind = "error" }
    render()
    return
  end
  run({ "timer", "start", text }, function(ok)
    if ok then
      quick = ""
      epoch = epoch + 1
    end
  end)
end

-- The preset chips, wrapped into rows by their estimated width (the panel is narrow).
local function presetChips(presets)
  local rows, row, width = {}, {}, 0
  for n, p in ipairs(presets) do
    local text = presetText(p)
    local w = #text * 8 + 34
    if width + w > 300 and #row > 0 then
      table.insert(rows, ui.row({ key = "chips-" .. #rows, gap = 6 }, row))
      row, width = {}, 0
    end
    width = width + w + 6
    table.insert(row, ui.button({
      key = "preset-" .. n .. "-" .. text, text = text, glyph = presetEdit and "x" or nil,
      variant = presetEdit and "destructive" or "outline", controlSize = "sm",
      tooltip = presetEdit and "Delete this preset" or "Start it",
      onClick = function()
        if presetEdit then
          run({ "timer", "preset", "rm", tostring(n) })
        else
          run(startArgs(p.seconds, p.label, p.cycles))
        end
      end,
    }))
  end
  if #row > 0 then
    table.insert(rows, ui.row({ key = "chips-" .. #rows, gap = 6 }, row))
  end
  return rows
end

local function timersTab()
  local timers = data().timers or {}
  local running, paused, soonest = 0, 0, nil
  for _, t in ipairs(timers) do
    if t.state == "running" then
      running = running + 1
      if soonest == nil or t.ends_at < soonest.ends_at then
        soonest = t
      end
    else
      paused = paused + 1
    end
  end
  local text = "No timer is running."
  if soonest ~= nil then
    text = running .. (running == 1 and " running" or " running") .. (paused > 0 and (", " .. paused .. " paused") or "")
      .. ". Next ends in " .. clockText(math.ceil(soonest.ends_at - nowSec())) .. "."
  elseif paused > 0 then
    text = paused .. (paused == 1 and " timer is paused." or " timers are paused.")
  end

  local presets = data().presets or {}
  local top = {
    ui.row({ key = "start-row", gap = 8, align = "center" }, {
      ui.input({
        key = "qs" .. epoch, value = quick, placeholder = "Length: 25m, 1h30m, 5:00", fontSize = 14, flexGrow = 1,
        onChange = function(v) quick = v end, onSubmit = startQuick,
      }),
      ui.button({ key = "go", text = "Start", glyph = "player-play", variant = "primary", onClick = startQuick }),
    }),
  }
  local chips = presetChips(presets)
  for _, row in ipairs(chips) do
    table.insert(top, row)
  end
  table.insert(top, ui.row({ key = "preset-tools", gap = 6, justify = "end" }, {
    ui.button({
      key = "preset-edit", text = presetEdit and "Done" or "Edit presets", glyph = presetEdit and "check" or "pencil",
      variant = "ghost", controlSize = "sm", onClick = function() presetEdit = not presetEdit; render() end,
    }),
  }))

  local rows = {}
  for _, t in ipairs(timers) do
    table.insert(rows, timerRow(t))
  end
  if #rows == 0 then
    table.insert(rows, emptyState("hourglass", "No timers yet", "Type a length above, or tap a preset."))
  end
  local items = { statusLine(text) }
  for _, item in ipairs(top) do
    table.insert(items, item)
  end
  table.insert(items, ui.scroll({ key = "timer-list", flexGrow = 1, gap = 8 }, rows))
  return items
end

-- ---------------------------------------------------------------------------
-- stopwatch
-- ---------------------------------------------------------------------------
local function swStamp()
  return string.format("%.3f", nowSec())
end

-- The time of the press goes with the command, so starting the command (about 0.1 s) is not counted.
local function swDo(op)
  run({ "stopwatch", op, "--at", swStamp() })
end

local function swElapsed(sw)
  if sw.state == "running" then
    return (sw.base or 0) + math.max(0, nowSec() - (sw.started_at or nowSec()))
  end
  return sw.base or 0
end

local function lapRow(r, newest)
  local mark, markColor = "", "on_surface_variant"
  if r.best then
    mark, markColor = "Fastest", "tertiary"
  elseif r.worst then
    mark, markColor = "Slowest", "error"
  end
  return ui.row({
    key = "lap-" .. r.n, gap = 10, paddingH = 12, paddingV = 7, align = "center", radius = 10,
    fill = newest and "surface_container_high/0.55" or "surface_container/0.0",
  }, {
    ui.row({ width = 22, align = "center" }, { ui.label({ text = tostring(r.n), fontSize = 13, color = "on_surface_variant" }) }), -- a fixed column: a "1" is narrower than a "4"
    ui.label({ text = clockText(r.split, true), fontSize = 16, fontFamily = MONO, fontWeight = "bold", minWidth = 100 }),
    ui.label({ text = clockText(r.total, true), fontSize = 13, fontFamily = MONO, color = "on_surface_variant", flexGrow = 1 }),
    ui.label({ text = mark, fontSize = 11, color = markColor }),
  })
end

local function historyRows(history)
  local rows = {}
  for i, h in ipairs(history) do
    local count = #(h.laps or {})
    table.insert(rows, ui.row({
      key = "past-" .. i, gap = 10, paddingH = 12, paddingV = 7, align = "center", radius = 10,
      fill = "surface_container_high/0.35",
    }, {
      ui.label({ text = noctalia.formatTime("%a %-d %b %H:%M", h.ended), fontSize = 12, color = "on_surface_variant", minWidth = 112 }),
      ui.label({ text = clockText(h.elapsed, true), fontSize = 14, fontFamily = MONO, fontWeight = "bold", flexGrow = 1 }),
      ui.label({ text = count == 0 and "" or (count .. (count == 1 and " lap" or " laps")), fontSize = 11, color = "on_surface_variant" }),
    }))
  end
  return rows
end

local lapRowsCache = { key = nil, rows = nil }

local function stopwatchTab()
  local sw = data().stopwatch or { state = "idle", laps = {} }
  local laps = sw.laps or {}
  local state = sw.state or "idle"
  local elapsed = swElapsed(sw)
  local lapNow = elapsed - (sw.lap_start or 0)
  local running = state == "running"

  local status
  if state == "idle" then
    status = "Ready."
  elseif running then
    status = "Running."
  else
    status = "Paused."
  end
  if #laps > 0 and sw.average ~= nil then
    status = status .. " " .. #laps .. (#laps == 1 and " lap" or " laps") .. ", average " .. clockText(sw.average, true) .. "."
  end

  local lapLine = " "
  if state ~= "idle" and (#laps > 0 or running) then
    lapLine = "Lap " .. (#laps + 1) .. "   " .. clockText(lapNow, running and 1 or 2)
  end

  local main = running and { "Pause", "player-pause", "pause" } or (state == "paused" and { "Resume", "player-play", "resume" } or { "Start", "player-play", "start" })
  local controls = ui.row({ key = "sw-controls", gap = 10 }, {
    ui.button({
      key = "sw-lap", text = "Lap", glyph = "flag", variant = running and "secondary" or "ghost", controlSize = "lg",
      flexGrow = 1, onClick = function() if running then swDo("lap") end end,
    }),
    ui.button({
      key = "sw-main", text = main[1], glyph = main[2], variant = "primary", controlSize = "lg", flexGrow = 2,
      onClick = function() swDo(main[3]) end,
    }),
    ui.button({
      key = "sw-reset", text = "Reset", glyph = "rotate", variant = state ~= "idle" and "outline" or "ghost", controlSize = "lg",
      flexGrow = 1, onClick = function() if state ~= "idle" then swDo("reset") end end,
    }),
  })

  local items = {
    statusLine(status),
    ui.column({ key = "sw-face", gap = 2, align = "center", paddingV = 8 }, {
      ui.label({
        text = clockText(elapsed, running and 1 or 2), fontSize = 54, fontWeight = "bold", fontFamily = MONO,
        color = running and "primary" or (state == "paused" and "on_surface" or "outline"),
      }),
      ui.label({ text = lapLine, fontSize = 14, fontFamily = MONO, color = "on_surface_variant" }),
    }),
    controls,
  }

  local history = data().stopwatch_history or {}
  local rowsKey = state .. "|" .. #laps .. "|" .. #history .. "|" .. tostring(history[1] and history[1].ended)
  local rows = lapRowsCache.rows
  if lapRowsCache.key ~= rowsKey then -- the face moves ten times a second, the list below it hardly ever
    rows = {}
    if #laps > 0 then
      local first = math.max(1, #laps - LAP_ROWS + 1)
      for i = #laps, first, -1 do
        table.insert(rows, lapRow(laps[i], i == #laps))
      end
      if first > 1 then
        table.insert(rows, ui.label({
          key = "lap-more", text = (first - 1) .. " earlier laps are not shown. They are all in: hencall sw laps",
          fontSize = 11, color = "on_surface_variant", maxWidth = 360, maxLines = 2,
        }))
      end
    elseif state == "idle" then
      local past = historyRows(data().stopwatch_history or {})
      if #past == 0 then
        table.insert(rows, emptyState("stopwatch", "Nothing timed yet", "Start it, press Lap for each round. A run is kept when you reset."))
      else
        table.insert(rows, ui.label({ key = "past-title", text = "Past runs", fontSize = 13, fontWeight = "bold", color = "primary" }))
        for _, r in ipairs(past) do
          table.insert(rows, r)
        end
        table.insert(rows, ui.row({ key = "past-clear", justify = "end" }, {
          ui.button({ text = "Clear history", glyph = "trash", variant = "ghost", controlSize = "sm",
            onClick = function() run({ "stopwatch", "clear-history" }) end }),
        }))
      end
    else
      table.insert(rows, emptyState("flag", "No laps yet", "Press Lap to mark a round."))
    end
    lapRowsCache = { key = rowsKey, rows = rows }
  end
  table.insert(items, ui.scroll({ key = "lap-list", flexGrow = 1, gap = 2 }, rows))
  if #laps > 0 then
    table.insert(items, ui.row({ key = "sw-tools", gap = 8 }, {
      ui.button({
        text = "Copy laps", glyph = "copy", variant = "outline", controlSize = "sm", flexGrow = 1,
        tooltip = "To the clipboard, tab separated: pastes into a sheet",
        onClick = function()
          run({ "stopwatch", "laps", "--copy" }, function(ok)
            if ok then
              message = { text = "Copied " .. #laps .. (#laps == 1 and " lap." or " laps."), kind = "info" }
            end
          end)
        end,
      }),
    }))
  end
  return items
end

-- Four tabs fit a narrow panel when only the open one shows its name; the others are a glyph with a tooltip.
local function tabButton(key, text, glyph)
  local open = tab == key
  return ui.button({
    key = "tab-" .. key, text = open and text or "", glyph = glyph, tooltip = text,
    variant = open and "secondary" or "ghost", flexGrow = open and 3 or 1,
    onClick = function()
      tab = key; message = nil; confirmDelete = nil; presetEdit = false; render()
    end,
  })
end

local function listView()
  local alive = noctalia.state.get("rv.alive")
  local alarms, reminders = split()

  local head = header("HenCall", nil)
  table.insert(head, ui.button({
    glyph = "settings", variant = "ghost", tooltip = "Settings",
    onClick = function() view = "settings"; message = nil; render() end,
  }))
  if tab == "timers" then
    table.insert(head, ui.button({
      key = "new", glyph = "plus", text = "New timer", variant = "primary",
      onClick = function() form = newTimerForm(); view = "timer"; message = nil; render() end,
    }))
  elseif tab ~= "stopwatch" then
    table.insert(head, ui.button({
      key = "new", glyph = "plus", text = tab == "reminders" and "New reminder" or "New alarm", variant = "primary",
      onClick = function() form = newForm(); view = "edit"; message = nil; render() end,
    }))
  end

  local items = {
    ui.row({ gap = 8, align = "center" }, head),
    ui.row({ key = "tabs", gap = 6 }, {
      tabButton("alarms", "Alarms", "alarm"), tabButton("reminders", "Reminders", "bell"),
      tabButton("timers", "Timers", "hourglass"), tabButton("stopwatch", "Stopwatch", "stopwatch"),
    }),
  }
  if not alive then
    table.insert(items, ui.row({ padding = 10, radius = 10, fill = "error/0.16", gap = 8, align = "center" }, {
      ui.glyph({ name = "plug-off", size = 16, color = "error" }),
      ui.label({ text = "The alarm service is not running, so nothing will ring.", fontSize = 12, color = "error", maxWidth = 230 }),
      ui.spacer({ flexGrow = 1 }),
      ui.button({
        text = "Start", variant = "outline", controlSize = "sm",
        onClick = function() noctalia.runAsync({ "systemctl", "--user", "start", "hencall" }) end,
      }),
    }))
  end
  table.insert(items, banner())
  local shown
  if tab == "reminders" then
    shown = remindersTab(reminders)
  elseif tab == "timers" then
    shown = timersTab()
  elseif tab == "stopwatch" then
    shown = stopwatchTab()
  else
    shown = alarmsTab(alarms)
  end
  for _, item in ipairs(shown) do
    table.insert(items, item)
  end
  if tab == "reminders" then
    table.insert(items, previewButton("strip", "Preview reminder"))
  elseif tab == "alarms" then
    table.insert(items, previewButton("alarm", "Preview alarm"))
  end
  return ui.column({ gap = 12, padding = 16, flexGrow = 1 }, items)
end

-- ---------------------------------------------------------------------------
-- editor
-- ---------------------------------------------------------------------------
local function pickedDays(f)
  local picked = {}
  for i = 1, 7 do
    if f.days[i] then
      table.insert(picked, DAY_KEYS[i])
    end
  end
  return picked
end

local function fail(text)
  message = { text = text, kind = "error" }
  render()
end

local function save()
  local f = form
  local kind = f.repeatKind
  local timeText = trim(f.time)
  if kind ~= "every" and timeText == "" then
    return fail("Enter a time, like 06:30 or 6:30pm.")
  end
  local args
  if kind == "every" then
    local every = trim(f.everyText)
    if every == "" then
      return fail("Enter how often, like 30m, 1h or 1h30m.")
    end
    local from, last = trim(f.from), trim(f.last)
    if f.windowOn and (from == "" or last == "") then
      return fail("Enter the first and the last time of the day, like 09:00 and 18:00.")
    end
    if f.id then
      args = { "edit", tostring(f.id), "--every", every, "--until", f.windowOn and last or "off" }
      if f.windowOn then
        table.insert(args, "--time")
        table.insert(args, from)
      end
    elseif f.windowOn then
      args = { "add", from, "--every", every, "--until", last }
    else
      args = { "add", "every", every }
    end
    table.insert(args, f.sitting and "--sitting" or "--no-sitting")
    table.insert(args, "--then")
    table.insert(args, (f.sitting and trim(f.thenText) ~= "") and trim(f.thenText) or "off")
  elseif f.id then
    args = { "edit", tostring(f.id), "--time", timeText }
  else
    args = { "add", timeText }
  end
  table.insert(args, "--label=" .. trim(f.label))

  if kind == "every" then
    local picked = pickedDays(f)
    table.insert(args, "--days")
    table.insert(args, #picked > 0 and table.concat(picked, ",") or "all")
  elseif kind == "daily" then
    table.insert(args, "--daily")
  elseif kind == "weekly" then
    local picked = pickedDays(f)
    if #picked == 0 then
      return fail("Pick at least one day.")
    end
    table.insert(args, "--days")
    table.insert(args, table.concat(picked, ","))
  elseif kind == "monthly" then
    if trim(f.monthDay) == "" then
      return fail("Enter the day of the month, 1 to 31, or last.")
    end
    table.insert(args, "--monthly")
    table.insert(args, trim(f.monthDay))
  elseif kind == "dates" then
    if trim(f.dates) == "" then
      return fail("Enter at least one date, like 2026-12-25.")
    end
    table.insert(args, "--date")
    table.insert(args, trim(f.dates))
  else
    if trim(f.dates) ~= "" then
      table.insert(args, "--date")
      table.insert(args, trim(f.dates))
    else
      table.insert(args, "--repeat")
      table.insert(args, "once")
    end
  end

  table.insert(args, f.sound and "--sound" or "--no-sound")
  table.insert(args, f.notify and "--notify" or "--no-notify")
  table.insert(args, f.popup and "--popup" or "--no-popup")
  table.insert(args, f.dim and "--dim" or "--no-dim")
  table.insert(args, f.gentle and "--gentle" or "--no-gentle")
  if kind ~= "every" then
    table.insert(args, f.skipAway and "--skip-if-away" or "--no-skip-if-away")
    table.insert(args, "--snooze")
    table.insert(args, tostring(math.floor(tonumber(f.snooze) or 0)))
  end

  run(args, function(ok)
    if ok then
      view = "list"
      form = nil
    end
  end)
end

-- Weekday chips with three shortcuts. Used by "Weekly" (pick at least one) and reminders (none = all days).
local function daysPicker(f)
  local days = {}
  for i = 1, 7 do
    table.insert(days, chip(DAY_NAMES[i], f.days[i] == true, function() f.days[i] = not f.days[i]; render() end))
  end
  return ui.column({ gap = 8 }, {
    ui.row({ gap = 2 }, days),
    ui.row({ gap = 6 }, {
      ui.button({ text = "Weekdays", variant = "ghost", controlSize = "sm", onClick = function()
        f.days = { true, true, true, true, true, false, false }; render() end }),
      ui.button({ text = "Weekends", variant = "ghost", controlSize = "sm", onClick = function()
        f.days = { false, false, false, false, false, true, true }; render() end }),
      ui.button({ text = "Every day", variant = "ghost", controlSize = "sm", onClick = function()
        f.days = { true, true, true, true, true, true, true }; render() end }),
    }),
  })
end

local function caption(text)
  return ui.label({ text = text, fontSize = 12, color = "on_surface_variant", maxWidth = 380, maxLines = 3 })
end

-- Cancel and Save, under both editors.
local function editorFrame(title, saveText, fields, onSave)
  return ui.column({ gap = 12, padding = 16, flexGrow = 1 }, {
    ui.row({ gap = 8, align = "center" }, header(title, "list")),
    banner(),
    ui.scroll({ key = "editor", flexGrow = 1, gap = 12 }, fields),
    ui.row({ key = "editor-buttons", gap = 10 }, {
      ui.button({ key = "cancel", text = "Cancel", variant = "outline", controlSize = "lg", flexGrow = 1,
        onClick = function() view = "list"; form = nil; message = nil; render() end }),
      ui.button({ key = "save", text = saveText, variant = "primary", controlSize = "lg", flexGrow = 1, onClick = onSave or save }),
    }),
  })
end

local function reminderEditView()
  local f = form
  local e = tostring(epoch)
  local fields = {}
  if f.id == nil then
    local starts = {}
    for _, r in ipairs(REMINDERS) do
      table.insert(starts, chip(r.text, f.label == r.label, function()
        f.label = r.label; f.everyText = r.every; epoch = epoch + 1; render()
      end))
    end
    table.insert(fields, ui.column({ gap = 4 }, { caption("Quick start"), ui.row({ gap = 4 }, starts) }))
  end
  table.insert(fields, ui.column({ gap = 4 }, {
    caption("Remind me to"),
    ui.input({ key = "lb" .. e, value = f.label, placeholder = "Look away from the screen", fontSize = 14, onChange = function(v) f.label = v end, onSubmit = save }),
  }))
  local gaps = {}
  for _, q in ipairs({ { "15 min", "15m" }, { "30 min", "30m" }, { "1 hour", "1h" }, { "2 hours", "2h" } }) do
    table.insert(gaps, chip(q[1], trim(f.everyText) == q[2], function() f.everyText = q[2]; epoch = epoch + 1; render() end))
  end
  table.insert(fields, choiceRow("Counts", f.sitting and "The time since your last break: comes once at that mark" or "Time at the screen: comes again and again",
    { { "screen", "Screen time" }, { "sitting", "Sitting without a break" } }, f.sitting and "sitting" or "screen",
    function(v) f.sitting = v == "sitting"; render() end))
  table.insert(fields, ui.column({ gap = 4 }, {
    caption(f.sitting and "After this long without a break (3h, 4h)" or "After this much time at the screen (30m, 1h, 1h30m)"),
    ui.row({ gap = 4 }, gaps),
    ui.input({ key = "ev" .. e, value = f.everyText, placeholder = "30m", fontSize = 14, onChange = function(v) f.everyText = v end, onSubmit = save }),
  }))
  if f.sitting then
    table.insert(fields, ui.column({ gap = 4 }, {
      caption("Then again every (empty = only once per sitting)"),
      ui.input({ key = "th" .. e, value = f.thenText, placeholder = "1h", fontSize = 14, onChange = function(v) f.thenText = v end, onSubmit = save }),
    }))
  end
  table.insert(fields, switchRow("Gentle", f.sitting and "Asks only once more if you do not answer" or "Joins another reminder, and a short break does not reset it",
    f.gentle, function(v) f.gentle = v; render() end))
  table.insert(fields, switchRow("Only during certain hours", f.windowOn and "Between the two times below" or "Off: any time of day", f.windowOn, function(v) f.windowOn = v; render() end))
  if f.windowOn then
    table.insert(fields, ui.row({ gap = 10 }, {
      ui.column({ gap = 4, flexGrow = 1 }, {
        caption("From"),
        ui.input({ key = "wf" .. e, value = f.from, placeholder = "09:00", fontSize = 14, onChange = function(v) f.from = v end }),
      }),
      ui.column({ gap = 4, flexGrow = 1 }, {
        caption("Until"),
        ui.input({ key = "wl" .. e, value = f.last, placeholder = "18:00", fontSize = 14, onChange = function(v) f.last = v end }),
      }),
    }))
  end
  table.insert(fields, ui.column({ gap = 4 }, { caption("Only on these days (none picked = every day)"), daysPicker(f) }))
  table.insert(fields, heading("How it shows"))
  table.insert(fields, switchRow("Strip at the top", "A countdown with Snooze and Done", f.popup, function(v) f.popup = v; render() end))
  if f.popup then
    table.insert(fields, switchRow("Dim the screen", "Lightly: you can keep clicking and typing", f.dim, function(v) f.dim = v; render() end))
  end
  table.insert(fields, switchRow("Notification", "A message in the corner", f.notify, function(v) f.notify = v; render() end))
  table.insert(fields, switchRow("Sound", "Plays once", f.sound, function(v) f.sound = v; render() end))
  return editorFrame(f.id and "Edit reminder" or "New reminder", f.id and "Save changes" or "Save reminder", fields)
end

local function editView()
  local f = form
  if f.repeatKind == "every" then
    return reminderEditView()
  end
  local e = tostring(epoch)

  local repeatChips = {}
  for _, r in ipairs(REPEATS) do
    table.insert(repeatChips, chip(r.text, f.repeatKind == r.key, function() f.repeatKind = r.key; message = nil; render() end))
  end

  local detail
  if f.repeatKind == "weekly" then
    detail = daysPicker(f)
  elseif f.repeatKind == "monthly" then
    detail = ui.column({ gap = 4 }, {
      ui.label({ text = "Day of the month (1 to 31, or last). A short month rings on its last day.", fontSize = 11, color = "on_surface_variant" }),
      ui.input({ key = "md" .. e, value = f.monthDay, placeholder = "15", fontSize = 14, onChange = function(v) f.monthDay = v end }),
    })
  elseif f.repeatKind == "dates" then
    detail = ui.column({ gap = 4 }, {
      ui.label({ text = "Dates, separated by commas: 2026-12-25,2027-01-01", fontSize = 11, color = "on_surface_variant" }),
      ui.input({ key = "ds" .. e, value = f.dates, placeholder = "2026-12-25", fontSize = 14, onChange = function(v) f.dates = v end }),
    })
  elseif f.repeatKind == "once" then
    detail = ui.column({ gap = 4 }, {
      ui.label({ text = "Date (leave empty for the next time the clock shows it): 2026-12-25 or tomorrow", fontSize = 11, color = "on_surface_variant" }),
      ui.input({ key = "d1" .. e, value = f.dates, placeholder = "tomorrow", fontSize = 14, onChange = function(v) f.dates = v end }),
    })
  else
    detail = ui.label({ text = "Rings every day at this time.", fontSize = 11, color = "on_surface_variant" })
  end

  local fields = {
    ui.column({ gap = 4 }, {
      ui.label({ text = f.id and "Time" or "Time or timer (06:30, 6:30pm, or 25m for a timer)", fontSize = 12, color = "on_surface_variant" }),
      ui.input({
        key = "tm" .. e, value = f.time, placeholder = "06:30", fontSize = 26, focus = true,
        onChange = function(v) f.time = v end, onSubmit = save,
      }),
    }),
    ui.column({ gap = 4 }, {
      ui.label({ text = "Label", fontSize = 12, color = "on_surface_variant" }),
      ui.input({ key = "lb" .. e, value = f.label, placeholder = "Wake up", fontSize = 14, onChange = function(v) f.label = v end, onSubmit = save }),
    }),
    heading("Repeat"),
    ui.column({ gap = 4 }, {
      ui.row({ gap = 4 }, { repeatChips[1], repeatChips[2], repeatChips[3] }),
      ui.row({ gap = 4 }, { repeatChips[4], repeatChips[5] }),
    }),
    detail,
    heading(f.gentle and "How it shows" or "When it rings"),
    switchRow("Gentle", "The soft strip at the top instead of the alarm screen", f.gentle, function(v) f.gentle = v; render() end),
    switchRow("Sound", "Plays for a few seconds", f.sound, function(v) f.sound = v; render() end),
    switchRow("Notification", "A message in the corner", f.notify, function(v) f.notify = v; render() end),
    switchRow("Popup", f.gentle and "The strip, with Snooze and Done" or "Stop and Snooze buttons on screen", f.popup, function(v) f.popup = v; render() end),
  }
  if f.popup then
    table.insert(fields, switchRow("Dim the screen", "Darkens everything behind the popup", f.dim, function(v) f.dim = v; render() end))
  end
  if not f.gentle then -- a gentle one always waits for you, and snoozes like any reminder
    table.insert(fields, switchRow("Skip it if I'm away", "Not shown while the screen is locked or off, or the PC sleeps",
      f.skipAway, function(v) f.skipAway = v; render() end))
    table.insert(fields, ui.column({ gap = 4 }, {
      ui.label({ text = "Snooze length in minutes (empty = use the default)", fontSize = 12, color = "on_surface_variant" }),
      ui.input({ key = "sn" .. e, value = f.snooze, placeholder = tostring(settings().snooze_minutes or 5), fontSize = 14, onChange = function(v) f.snooze = v end }),
    }))
  end

  local what = f.gentle and "reminder" or "alarm"
  return editorFrame((f.id and "Edit " or "New ") .. what, f.id and "Save changes" or ("Save " .. what), fields)
end

-- ---------------------------------------------------------------------------
-- timer editor
-- ---------------------------------------------------------------------------
local function timerForm()
  local f = form
  local length = trim(f.length)
  if length == "" then
    fail("Enter a length, like 25m, 1h30m or 5:00.")
    return nil
  end
  return f, length, f.cycles == 0 and "forever" or tostring(f.cycles)
end

local function startFromForm()
  local f, length, cycles = timerForm()
  if f == nil then
    return
  end
  local args = {
    "timer", "start", length, "--label=" .. trim(f.label), "--cycles", cycles,
    f.sound and "--sound" or "--no-sound", f.notify and "--notify" or "--no-notify",
    f.popup and "--popup" or "--no-popup", f.dim and "--dim" or "--no-dim",
  }
  run(args, function(ok)
    if ok then
      view = "list"
      form = nil
      tab = "timers"
    end
  end)
end

local function presetFromForm()
  local f, length, cycles = timerForm()
  if f == nil then
    return
  end
  run({ "timer", "preset", "add", length, "--label=" .. trim(f.label), "--cycles", cycles }, function(ok)
    if ok then
      message = { text = "Saved as a preset. It is on the Timers tab.", kind = "info" }
    end
  end)
end

local function timerEditView()
  local f = form
  local e = tostring(epoch)
  local fields = {}
  table.insert(fields, ui.column({ gap = 4 }, {
    caption("Name (optional)"),
    ui.input({ key = "tl" .. e, value = f.label, placeholder = "Tea", fontSize = 14, onChange = function(v) f.label = v end, onSubmit = startFromForm }),
  }))
  local lengths = {}
  for _, q in ipairs({ { "1 min", "1m" }, { "5 min", "5m" }, { "10 min", "10m" }, { "25 min", "25m" }, { "45 min", "45m" }, { "1 hour", "1h" } }) do
    table.insert(lengths, chip(q[1], trim(f.length) == q[2], function() f.length = q[2]; epoch = epoch + 1; render() end))
  end
  table.insert(fields, ui.column({ gap = 4 }, {
    caption("Length (25m, 1h30m, 90s, 5:00)"),
    ui.row({ gap = 4 }, { lengths[1], lengths[2], lengths[3] }),
    ui.row({ gap = 4 }, { lengths[4], lengths[5], lengths[6] }),
    ui.input({ key = "tn" .. e, value = f.length, placeholder = "25m", fontSize = 26, focus = true, onChange = function(v) f.length = v end, onSubmit = startFromForm }),
  }))
  table.insert(fields, choiceRow("Repeat", f.cycles == 1 and "Rings once" or (f.cycles == 0 and "Starts again each time it rings, until you delete it" or ("Runs " .. f.cycles .. " times in a row, ringing each time")),
    { { "1", "Once" }, { "2", "2x" }, { "3", "3x" }, { "4", "4x" }, { "0", "No end" } }, tostring(f.cycles),
    function(v) f.cycles = math.floor(tonumber(v) or 1); render() end))
  table.insert(fields, heading("When it ends"))
  table.insert(fields, switchRow("Sound", "Plays for a few seconds", f.sound, function(v) f.sound = v; render() end))
  table.insert(fields, switchRow("Notification", "A message in the corner", f.notify, function(v) f.notify = v; render() end))
  table.insert(fields, switchRow("Popup", "Time's up, with a + button and Stop", f.popup, function(v) f.popup = v; render() end))
  if f.popup then
    table.insert(fields, switchRow("Dim the screen", "Darkens everything behind the popup", f.dim, function(v) f.dim = v; render() end))
  end
  table.insert(fields, ui.row({ key = "as-preset", paddingV = 4 }, {
    ui.button({
      text = "Save as a preset", glyph = "plus", variant = "outline", flexGrow = 1,
      tooltip = "A one-tap button on the Timers tab", onClick = presetFromForm,
    }),
  }))
  return editorFrame("New timer", "Start timer", fields, startFromForm)
end

-- ---------------------------------------------------------------------------
-- settings
-- ---------------------------------------------------------------------------
local function clamp(v, lo, hi)
  return math.min(hi, math.max(lo, v))
end

local function settingsView()
  local s = settings()
  local d = s.defaults or {}
  local ring = s.ring_seconds or 20
  local snooze = s.snooze_minutes or 5
  local dim = s.dim_level or 0.7
  local volume = s.volume or 1.0
  local rest = s.break_minutes or 5
  local stay = s.reminder_seconds or 30
  local again = s.reminder_snooze_minutes or 1
  local repeats = s.reminder_repeats or 5
  local light = s.reminder_dim_level or 0.4
  local hold = s.hold_fullscreen
  if hold == nil then
    hold = 30
  end

  local extra = s.timer_extra_minutes or 1
  local calm = s.calm_minutes or 10
  local patience = s.gentle_wait_minutes or 30
  local more = s.gentle_repeats or 1

  local rows = {
    heading("Reminders"),
    stepper("A break is", "Step away this long and they start over", rest .. " min",
      function() setSetting("break_minutes", clamp(rest - 1, 1, 60)) end,
      function() setSetting("break_minutes", clamp(rest + 1, 1, 60)) end),
    stepper("Countdown on the strip", "The strip closes at zero", stay .. " s",
      function() setSetting("reminder_seconds", clamp(stay - 5, 5, 300)) end,
      function() setSetting("reminder_seconds", clamp(stay + 5, 5, 300)) end),
    stepper("Snooze for", "And the wait before asking again", again .. " min",
      function() setSetting("reminder_snooze_minutes", clamp(again - 1, 1, 60)) end,
      function() setSetting("reminder_snooze_minutes", clamp(again + 1, 1, 60)) end),
    stepper("If I press nothing", "Asks again this many times, then stops", repeats == 0 and "off" or (repeats .. "×"),
      function() setSetting("reminder_repeats", clamp(repeats - 1, 0, 20)) end,
      function() setSetting("reminder_repeats", clamp(repeats + 1, 0, 20)) end),
    stepper("Dim strength", "Behind the strip", math.floor(light * 100 + 0.5) .. " %",
      function() setSetting("reminder_dim_level", clamp(math.floor(light * 20 + 0.5) / 20 - 0.05, 0, 0.8)) end,
      function() setSetting("reminder_dim_level", clamp(math.floor(light * 20 + 0.5) / 20 + 0.05, 0, 0.8)) end),
    previewButton("strip", "Preview reminder strip"),
    switchRow("Different words each time", "For the ready-made ones; your own text stays as you wrote it",
      s.vary_words ~= false, function(v) setSetting("vary_words", v) end),
    stepper("Quiet between two", "Least time from one strip to the next", calm == 0 and "off" or (calm .. " min"),
      function() setSetting("calm_minutes", clamp(calm - 5, 0, 60)) end,
      function() setSetting("calm_minutes", clamp(calm + 5, 0, 60)) end),
    stepper("Gentle ones wait", "To join another strip before coming alone", patience .. " min",
      function() setSetting("gentle_wait_minutes", clamp(patience - 10, 0, 240)) end,
      function() setSetting("gentle_wait_minutes", clamp(patience + 10, 0, 240)) end),
    stepper("Gentle, no answer", "Asks again this many times, " .. (s.gentle_repeat_minutes or 10) .. " min apart", more == 0 and "off" or (more .. "×"),
      function() setSetting("gentle_repeats", clamp(more - 1, 0, 20)) end,
      function() setSetting("gentle_repeats", clamp(more + 1, 0, 20)) end),
    stepper("Wait for full screen", "A reminder waits this long for a film or talk to end", hold == 0 and "off" or (hold .. " min"),
      function() setSetting("hold_fullscreen", clamp(hold - 5, 0, 180)) end,
      function() setSetting("hold_fullscreen", clamp(hold + 5, 0, 180)) end),
    heading("Alarms and reminders"),
    choiceRow("Card transparency", "How much you see through the popup and the strip",
      { { "clear", "Clear" }, { "balanced", "Balanced" }, { "solid", "Solid" } }, s.glass or "clear",
      function(v) setSetting("glass", v) end),
    ui.row({ key = "preview-both", gap = 8, paddingV = 4 }, {
      ui.button({ text = "Preview strip", glyph = "player-play", variant = "outline", flexGrow = 1, onClick = function() preview("strip") end }),
      ui.button({ text = "Preview alarm", glyph = "player-play", variant = "outline", flexGrow = 1, onClick = function() preview("alarm") end }),
    }),
    switchRow("Sound", "Master switch for all of them", s.sound_enabled ~= false, function(v) setSetting("sound_enabled", v) end),
    switchRow("Notifications", "Master switch for all of them", s.notifications_enabled ~= false, function(v) setSetting("notifications_enabled", v) end),
    switchRow("Countdown on the bar", "Seconds left in the last minute before one", s.countdown ~= false, function(v) setSetting("countdown", v) end),
    switchRow("Wake the screen", "Turns the monitor on when an alarm rings", s.wake_screen ~= false, function(v) setSetting("wake_screen", v) end),
    heading("Timers"),
    stepper("Add time button", "On a timer, and on the screen when it ends", extra .. " min",
      function() setSetting("timer_extra_minutes", clamp(extra - 1, 1, 60)) end,
      function() setSetting("timer_extra_minutes", clamp(extra + 1, 1, 60)) end),
    previewButton("timer", "Preview a finished timer"),
    heading("Alarms only"),
    switchRow("Snooze again if I do nothing", "Gives up after 10 tries", s.on_timeout == "snooze", function(v) setSetting("on_timeout", v and "snooze" or "dismiss") end),
    stepper("Ring for", "How long an unanswered alarm rings", ring .. " s",
      function() setSetting("ring_seconds", clamp(ring - 5, 5, 600)) end,
      function() setSetting("ring_seconds", clamp(ring + 5, 5, 600)) end),
    stepper("Snooze for", "The default snooze length", snooze .. " min",
      function() setSetting("snooze_minutes", clamp(snooze - 1, 1, 120)) end,
      function() setSetting("snooze_minutes", clamp(snooze + 1, 1, 120)) end),
    stepper("Dim strength", "How dark the screen gets behind the popup", math.floor(dim * 100 + 0.5) .. " %",
      function() setSetting("dim_level", clamp(math.floor(dim * 20 + 0.5) / 20 - 0.05, 0, 0.95)) end,
      function() setSetting("dim_level", clamp(math.floor(dim * 20 + 0.5) / 20 + 0.05, 0, 0.95)) end),
    previewButton("alarm", "Preview alarm popup"),
    stepper("Volume", "Alarm sound level", math.floor(volume * 100 + 0.5) .. " %",
      function() setSetting("volume", clamp(math.floor(volume * 10 + 0.5) / 10 - 0.1, 0, 1)) end,
      function() setSetting("volume", clamp(math.floor(volume * 10 + 0.5) / 10 + 0.1, 0, 1)) end),
    heading("New alarms start with"),
    switchRow("Sound", nil, d.sound ~= false, function(v) setSetting("defaults.sound", v) end),
    switchRow("Notification", nil, d.notify ~= false, function(v) setSetting("defaults.notify", v) end),
    switchRow("Popup", nil, d.popup ~= false, function(v) setSetting("defaults.popup", v) end),
    switchRow("Dim the screen", nil, d.dim ~= false, function(v) setSetting("defaults.dim", v) end),
    ui.row({ paddingV = 6 }, {
      ui.button({
        text = "Ring a test alarm", glyph = "player-play", variant = "outline",
        onClick = function() run({ "test" }, function(ok) if ok then panel.close() end end) end,
      }),
    }),
    ui.row({ paddingV = 6 }, {
      ui.button({
        text = "Show my reminders now", glyph = "bell", variant = "outline",
        onClick = function()
          local args = { "test" }
          local _, reminders = split()
          for _, a in ipairs(reminders) do
            if a.enabled then
              table.insert(args, tostring(a.id))
            end
          end
          if #args == 1 then
            return fail("Switch a reminder on first.")
          end
          run(args, function(ok) if ok then panel.close() end end)
        end,
      }),
    }),
  }

  return ui.column({ gap = 12, padding = 16, flexGrow = 1 }, {
    ui.row({ gap = 8, align = "center" }, header("Settings", "list")),
    banner(),
    ui.scroll({ flexGrow = 1, gap = 6 }, rows),
  })
end

-- ---------------------------------------------------------------------------
-- plumbing
-- ---------------------------------------------------------------------------
-- Noctalia ticks a panel once a second and offers nothing faster. While a running stopwatch is on screen the
-- face should move ten times a second, so the service (a plugin entry whose tick rate can be set) is asked for a
-- beat: "rv.fast" holds the moment until which it should keep beating, and every beat arrives here as "rv.frame".
-- The request is renewed by each redraw and simply lapses when the panel closes, so nothing runs for nobody.
local FRAME_HOLD_MS = 2500
local framesUntil = 0
local lastFrame = 0

local function stopwatchRunning()
  local sw = data().stopwatch
  return sw ~= nil and sw.state == "running"
end

local function timerRunning()
  for _, t in ipairs(data().timers or {}) do
    if t.state == "running" then
      return true
    end
  end
  return false
end

local function wantsFrames()
  return view == "list" and tab == "stopwatch" and stopwatchRunning()
end

local function askForFrames()
  local now = noctalia.nowMs()
  if framesUntil - now < FRAME_HOLD_MS / 2 then
    framesUntil = now + FRAME_HOLD_MS
    noctalia.state.set("rv.fast", framesUntil)
  end
end

function render()
  if wantsFrames() then
    askForFrames()
  end
  if view == "timer" and form ~= nil then
    panel.render(timerEditView())
  elseif view == "edit" and form ~= nil then
    panel.render(editView())
  elseif view == "settings" then
    panel.render(settingsView())
  else
    view = "list"
    panel.render(listView())
  end
end

-- noctalia msg plugin local/hencall:panel all <list|alarms|reminders|timers|stopwatch|new|new-timer|settings|preview-reminder|preview-alarm|preview-timer>
-- (open the panel first)
function onIpc(event, _payload)
  if event == "preview-reminder" or event == "preview-alarm" or event == "preview-timer" then
    preview(event == "preview-reminder" and "strip" or (event == "preview-timer" and "timer" or "alarm"))
    return
  end
  if event == "alarms" or event == "reminders" or event == "timers" or event == "stopwatch" then
    tab = event
    view = "list"
    form = nil
  elseif event == "new-timer" then
    form = newTimerForm()
    view = "timer"
  elseif event == "new" then
    form = newForm()
    view = "edit"
  elseif event == "settings" then
    view = "settings"
  else
    view = "list"
    form = nil
  end
  message = nil
  presetEdit = false
  render()
end

function onOpen(_context)
  view = "list"
  form = nil
  message = nil
  confirmDelete = nil
  presetEdit = false -- a chip in edit mode deletes its preset: never start a new visit like that
  render()
end

-- the service pushes every change (and its heartbeat): never redraw a form being typed in
local function refresh()
  if view ~= "edit" and view ~= "timer" then
    render()
  end
end
noctalia.state.watch("rv.data", refresh)
noctalia.state.watch("rv.alive", refresh)
noctalia.state.watch("rv.frame", function()
  if wantsFrames() then
    lastFrame = noctalia.nowMs()
    render()
  end
end)

panel.setWantsSecondTicks(true)
function update()
  -- the "in 5 h 12 min" line changes once a minute; do not redraw the editor under the user's fingers
  if view ~= "list" then
    return
  end
  if tab == "timers" then -- the countdowns move, but only while one runs
    if timerRunning() then
      render()
    end
    return
  end
  if tab == "stopwatch" then -- the beat from the service redraws it; this is only the fallback if that stops
    if stopwatchRunning() and noctalia.nowMs() - lastFrame > 1500 then
      render()
    end
    return
  end
  local minute = noctalia.formatTime("%H%M")
  if minute ~= lastMinute then
    lastMinute = minute
    render()
  end
end
