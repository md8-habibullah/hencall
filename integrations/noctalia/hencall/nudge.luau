--!nonstrict
-- The reminder strip: a slim glass pill under the top bar. What to do, a few snooze choices and Done.
--
-- The surface is only as big as the pill, so the rest of the screen stays yours. It closes itself
-- when the countdown ends (the daemon then asks again a little later, a few times). Any number of
-- reminders go on the one pill, one line each.

local HENCALL = (noctalia.getenv("HOME") or "") .. "/.local/bin/hencall"
local MONO = "JetBrainsMono Nerd Font"

noctalia.setUpdateInterval(200)

-- How see-through the body is (setting "glass"). "clear" is as far as it can go: with less, the picture
-- behind shows through the text.
local BODY = { clear = 0.90, balanced = 0.95, solid = 1.0 }

local function bodyFill(settings)
  local a = BODY[settings and settings.glass or "clear"] or BODY.clear
  if a >= 1 then
    return "surface_container"
  end
  return string.format("surface_container/%.2f", a)
end

-- The snooze buttons: the length you chose in the settings, then up to two longer ones (1, 5, 10 by default).
local function snoozeChoices(minutes)
  local out = { minutes }
  for _, longer in ipairs({ 5, 10, 15, 30 }) do
    if longer > minutes and #out < 3 then
      table.insert(out, longer)
    end
  end
  return out
end

-- The command names a reminder on this strip, so a click that lands just as an alarm takes over
-- cannot stop the alarm. Either way it answers the whole strip.
local function answer(nudge, command, minutes)
  -- hide at once; the daemon's own state file follows a moment later
  noctalia.state.set("rv.dismissed", "strip:" .. tostring(nudge.started))
  if nudge.preview then -- only a preview: there is nothing to tell the daemon
    noctalia.state.set("rv.preview", false)
    return
  end
  local first = nudge.items and nudge.items[1]
  if first == nil then
    return
  end
  local id = tostring(first.id)
  if command == "snooze" then
    noctalia.runAsync({ HENCALL, "snooze", tostring(minutes), "--id", id })
  else
    noctalia.runAsync({ HENCALL, "stop", id })
  end
end

local function span(minutes)
  if minutes < 60 then
    return minutes .. " min"
  end
  local h, m = minutes // 60, minutes % 60
  return m == 0 and (h .. " h") or (h .. " h " .. m .. " min")
end

local function render()
  local data = noctalia.state.get("rv.data")
  local nudge = data and data.nudge
  if nudge == nil then
    return
  end
  local now = noctalia.nowMs() / 1000
  local total = math.max(1, nudge.seconds or 30)
  local left = math.max(0, (nudge.deadline or now) - now)
  local minutes = math.floor(nudge.minutes or 0)

  local lines = {}
  for _, item in ipairs(nudge.items or {}) do
    table.insert(lines, ui.row({ key = "r-" .. tostring(item.id), gap = 10, align = "center" }, {
      ui.glyph({ name = item.icon or "bell", size = 22, color = "primary" }),
      ui.label({ text = item.label or "", fontSize = 15, maxWidth = 260, maxLines = 2 }),
    }))
  end

  -- the quiet line: how long you have sat here, whether it is back because nothing was pressed, the seconds left
  local note = {}
  if minutes >= 1 then
    table.insert(note, span(minutes) .. " at the screen")
  end
  if (nudge.again or 0) > 0 then
    table.insert(note, "repeat " .. tostring(nudge.again) .. " of " .. tostring(nudge.repeats))
  end
  table.insert(lines, ui.row({ key = "note", gap = 8, align = "center" }, {
    ui.label({ text = #note > 0 and (table.concat(note, ", ") .. " ·") or "closes in", fontSize = 11, color = "on_surface_variant" }),
    ui.label({ text = tostring(math.ceil(left)) .. " s", fontSize = 12, fontWeight = "bold", fontFamily = MONO, color = "primary" }),
  }))

  local snooze = {
    ui.label({ key = "snooze-label", text = "Snooze", fontSize = 11, color = "on_surface_variant" }),
  }
  for _, m in ipairs(snoozeChoices(math.max(1, math.floor(nudge.snooze_minutes or 1)))) do
    table.insert(snooze, ui.button({
      key = "snooze-" .. tostring(m), text = m .. "m", variant = "outline", controlSize = "sm",
      tooltip = "Snooze " .. m .. " min", onClick = function() answer(nudge, "snooze", m) end,
    }))
  end

  -- the outer column is see-through: it only keeps a little air between the bar and the card
  layer.render(ui.column({ padding = 10 }, {
    -- glass: see-through body, thin light rim, a brighter edge along the top, the countdown as the bottom edge
    -- (a plugin cannot blur what lies behind: see popup.luau)
    ui.column({
      align = "stretch", clip = true, radius = 22,
      fill = bodyFill(data.settings), border = "on_surface/0.24", borderWidth = 1,
    }, {
      ui.column({ key = "edge", height = 1, align = "stretch", fill = "on_surface/0.16" }, {}),
      ui.row({ key = "main", gap = 16, align = "center", paddingH = 16, paddingV = 11 }, {
        ui.column({ key = "text", gap = 5, minWidth = 230 }, lines),
        ui.row({ key = "snooze", gap = 6, align = "center" }, snooze),
        ui.button({
          key = "done", text = "Done", glyph = "check", variant = "primary",
          onClick = function() answer(nudge, "stop") end,
        }),
      }),
      ui.progress({ progress = math.min(1, left / total), fill = "primary", track = "on_surface/0.08", height = 3, radius = 0 }),
    }),
  }))
end

function update()
  render()
end

noctalia.state.watch("rv.data", render)
render()
