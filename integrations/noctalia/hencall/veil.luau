--!nonstrict
-- The light dim behind the reminder strip. Its layer is click_through: this is only paint, and every
-- click, scroll and hover still reaches your windows.

local function render()
  local data = noctalia.state.get("rv.data")
  local nudge = data and data.nudge
  local level = math.min(0.8, math.max(0, (nudge and nudge.dim_level) or 0.4))
  layer.render(ui.column({ fill = string.format("#000000%02x", math.floor(level * 255 + 0.5)), flexGrow = 1 }, {}))
end

function update()
  render()
end

noctalia.state.watch("rv.data", render)
render()
