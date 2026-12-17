--!nonstrict
-- HenCall popup: the alarm screen. One alarm is shown large; several share a list, each with its
-- own Snooze and Stop, plus Snooze all and Stop all. (Reminders do not come here: see nudge.luau.)
-- A timer that ended comes here too: "Time's up" instead of a clock time, and "+ 1 min" instead of Snooze
-- (it runs again, in the Timers tab, for that long).
--
-- With dimming on, the whole output is covered by a black veil (strength = the dim_level
-- setting) with the card in the middle. With dimming off the surface is just the card.
-- The service creates this surface when a ring starts and destroys it when the ring ends.
-- More than SCROLL_AFTER alarms scroll inside the card.

local HENCALL = (noctalia.getenv("HOME") or "") .. "/.local/bin/hencall"
local MONO = "JetBrainsMono Nerd Font"


local function ringing()
  local data = noctalia.state.get("rv.data")
  return data and data.ringing
end

local function veil(level)
  local a = math.floor(math.min(0.95, math.max(0, level or 0.7)) * 255 + 0.5)
  return string.format("#000000%02x", a)
end

local SCROLL_AFTER = 6
local LIST_HEIGHT = 450 -- six rows and a peek of the seventh

local function send(...)
  noctalia.runAsync({ HENCALL, "--quick", ... }) -- "--quick": straight to the service, no command-line parser to load
end

local function dismiss(r, command)
  -- hide at once; the daemon's own state file follows a moment later
  noctalia.state.set("rv.dismissed", "ring:" .. tostring(r.started))
  if r.preview then -- only a preview: there is nothing to tell the daemon
    noctalia.state.set("rv.preview", false)
    return
  end
  send(command)
end

local function countdown(r)
  local now = noctalia.nowMs() / 1000
  local total = math.max(1, r.ring_seconds or 20)
  local left = math.max(0, (r.deadline or now) - now)
  local seconds = math.ceil(left)
  local hint
  if seconds <= 0 then
    hint = "Finishing"
  elseif r.sound then
    hint = "The sound stops in " .. seconds .. (seconds == 1 and " second" or " seconds")
  else
    hint = "This closes in " .. seconds .. (seconds == 1 and " second" or " seconds")
  end
  return ui.column({ gap = 10, align = "stretch" }, {
    ui.progress({ progress = math.min(1, left / total), fill = "primary", track = "outline_variant/0.35", height = 4, radius = 2 }),
    ui.row({ justify = "center" }, {
      ui.label({ text = hint, fontSize = 12, color = "on_surface_variant" }),
    }),
  })
end

-- How see-through the body is (setting "glass"). "clear" is as far as it can go: with less, the picture
-- behind shows through the digits.
local BODY = { clear = 0.84, balanced = 0.92, solid = 1.0 }

local function bodyFill()
  local data = noctalia.state.get("rv.data")
  local a = BODY[data and data.settings and data.settings.glass or "clear"] or BODY.clear
  if a >= 1 then
    return "surface_container"
  end
  return string.format("surface_container/%.2f", a)
end

-- The card is glass. A plugin cannot blur what lies behind it, and Hyprland's blur is off on this PC
-- (a layer rule in windowrules.lua makes the cards blur for real the day it is switched on), so the look
-- is built from three layers: a see-through body, a thin light rim, and a lighter band across the top
-- (the sheen) that holds the title. Text stays fully opaque, so it reads the same on any wallpaper.
local function frame(width, header, children)
  return ui.column({
    minWidth = width, align = "stretch", clip = true, radius = 26,
    fill = bodyFill(), border = "on_surface/0.24", borderWidth = 1,
  }, {
    ui.column({ key = "sheen", paddingH = 34, paddingV = 16, align = "stretch", fill = "on_surface/0.08" }, { header }),
    ui.column({ key = "body", gap = 22, paddingH = 34, paddingV = 26, align = "stretch" }, children),
  })
end

-- 1500 -> "25 min", 5400 -> "1 h 30 min", 90 -> "1 min 30 s"
local function spanText(seconds)
  seconds = math.floor((seconds or 0) + 0.5)
  local h = seconds // 3600
  local m = (seconds % 3600) // 60
  local s = seconds % 60
  local parts = {}
  if h > 0 then
    table.insert(parts, h .. " h")
  end
  if m > 0 then
    table.insert(parts, m .. " min")
  end
  if s > 0 or #parts == 0 then
    table.insert(parts, s .. " s")
  end
  return table.concat(parts, " ")
end

local function snoozeLabel(item)
  local n = tostring(item.snooze_minutes or 5)
  if item.kind == "timer" then
    return "+" .. n .. " min"
  end
  return "Snooze " .. n .. " min"
end

local function buttons(r, snoozeText, stopText)
  return ui.row({ gap = 12 }, {
    ui.button({ text = snoozeText, variant = "secondary", controlSize = "lg", flexGrow = 1, onClick = function() dismiss(r, "snooze") end }),
    ui.button({ text = stopText, variant = "primary", controlSize = "lg", flexGrow = 1, onClick = function() dismiss(r, "stop") end }),
  })
end

local function timerCard(r)
  return frame(440, ui.row({ gap = 10, align = "center", justify = "center" }, {
      ui.glyph({ name = "hourglass", size = 22, color = "primary" }),
      ui.label({ text = r.title or "Timer", fontSize = 19, color = "on_surface_variant", maxWidth = 340, maxLines = 1 }),
    }), {
    ui.column({ gap = 6, align = "center" }, {
      ui.label({ text = "Time's up", fontSize = 60, fontWeight = "bold", color = "primary" }),
      ui.label({ text = spanText(r.duration) .. " timer", fontSize = 15, color = "on_surface_variant" }),
    }),
    countdown(r),
    buttons(r, snoozeLabel(r), "Stop"),
  })
end

local function bigCard(r)
  if r.kind == "timer" then
    return timerCard(r)
  end
  return frame(440, ui.row({ gap = 10, align = "center", justify = "center" }, {
      ui.glyph({ name = "bell-ringing", size = 22, color = "primary" }),
      ui.label({ text = r.title or "Alarm", fontSize = 19, color = "on_surface_variant", maxWidth = 340, maxLines = 1 }),
    }), {
    ui.row({ justify = "center" }, {
      ui.label({ text = r.time or "", fontSize = 92, fontWeight = "bold", fontFamily = MONO, color = "primary" }),
    }),
    countdown(r),
    buttons(r, "Snooze " .. tostring(r.snooze_minutes or 5) .. " min", "Stop"),
  })
end

local function listCard(r)
  local rows = {}
  for _, item in ipairs(r.items or {}) do
    local id = tostring(item.id)
    table.insert(rows, ui.row({
      key = "alarm-" .. id, gap = 16, padding = 12, align = "center", radius = 14, fill = "on_surface/0.08", border = "on_surface/0.14", borderWidth = 1,
    }, {
      item.kind == "timer" and ui.glyph({ name = "hourglass", size = 28, color = "primary" }) or ui.label({ text = item.time or "", fontSize = 28, fontWeight = "bold", fontFamily = MONO, color = "primary" }),
      ui.column({ flexGrow = 1, minWidth = 200 }, {
        ui.label({ text = item.title or "Alarm", fontSize = 16, maxWidth = 200, maxLines = 2 }),
      }),
      ui.button({ text = snoozeLabel(item), variant = "outline", onClick = function() send("snooze", "--id", id) end }),
      ui.button({ text = "Stop", variant = "secondary", onClick = function() send("stop", id) end }),
    }))
  end
  local count = #rows
  local list
  if count > SCROLL_AFTER then
    -- a scroll area takes its height from its parent; the half row shows there is more below
    list = ui.column({ key = "long", height = LIST_HEIGHT, align = "stretch" }, { ui.scroll({ flexGrow = 1, gap = 8 }, rows) })
  else
    list = ui.column({ key = "short", gap = 8, align = "stretch" }, rows)
  end
  return frame(620, ui.row({ gap = 10, align = "center", justify = "center" }, {
      ui.glyph({ name = "bell-ringing", size = 22, color = "primary" }),
      ui.label({ text = count == 1 and "1 alarm left" or (count .. " alarms"), fontSize = 19, color = "on_surface_variant" }),
    }), {
    list,
    countdown(r),
    buttons(r, "Snooze all", "Stop all"),
  })
end

local function render()
  local r = ringing()
  if r == nil then
    return
  end
  local c = r.many and listCard(r) or bigCard(r)
  if r.dim then
    layer.render(ui.column({ fill = veil(r.dim_level), flexGrow = 1, align = "center", justify = "center" }, { c }))
  else
    layer.render(c)
  end
end

function update()
  render()
end

noctalia.state.watch("rv.data", render)
render()
