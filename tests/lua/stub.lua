-- A stub of the Noctalia plugin runtime, enough to run HenCall's Luau entries under Lua 5.4 and press buttons.
local M = {}
M.now_ms = 1797500000000.0
M.runs = {}          -- every argv given to noctalia.runAsync
M.rendered = nil     -- last tree given to panel.render / layer.render / barWidget.render
M.tooltip = nil
M.interval = nil
M.intervals = {}     -- every setUpdateInterval call, in order
M.streams = {}       -- every noctalia.runStream: { cmd, cb }
M.json = {}          -- noctalia.json.decode looks a line up here (the tests give it parsed tables)
M.logged = {}
M.state, M.watchers = {}, {}
M.files = {}

local function node(kind) return function(props, children)
  if children == nil and props ~= nil and props[1] ~= nil and props.text == nil then children, props = props, {} end
  return { kind = kind, props = props or {}, children = children or {} } end end
ui = setmetatable({}, { __index = function(_, k) return node(k) end })

noctalia = {
  getenv = function(k) return os.getenv(k) or ("/home/test") end,
  nowMs = function() return M.now_ms end,
  formatTime = function(fmt, ts) return os.date(fmt:gsub("%%%-d", "%%d"), ts and math.floor(ts) or math.floor(M.now_ms/1000)) end,
  runAsync = function(argv, cb) table.insert(M.runs, argv); M.last_cb = cb end,
  setUpdateInterval = function(ms) M.interval = ms; table.insert(M.intervals, ms) end,
  runStream = function(cmd, cb) table.insert(M.streams, { cmd = cmd, cb = cb }) end,
  pluginDir = function() return "/plugin" end,
  log = function(text) table.insert(M.logged, text) end,
  state = {
    get = function(k) return M.state[k] end,
    set = function(k, v) M.state[k] = v; for _, f in ipairs(M.watchers[k] or {}) do f(v) end end,
    watch = function(k, f) M.watchers[k] = M.watchers[k] or {}; table.insert(M.watchers[k], f) end,
  },
  readFile = function(p) return M.files[p] end, writeFile = function(p, c) M.files[p] = c end,
  mkdirAll = function() end, removeFile = function() end, fileExists = function() return true end,
  togglePanel = function() end, json = { decode = function(line) return M.json[line] end },
  layer = { show = function(name) M.shown = M.shown or {}; M.shown[name] = true end, hide = function(name) M.shown = M.shown or {}; M.shown[name] = false end, configure = function() end },
}
panel = { render = function(t) M.rendered = t end, close = function() M.closed = true end, setWantsSecondTicks = function() end }
layer = { render = function(t) M.rendered = t end }
barWidget = { render = function(t) M.rendered = t end, setTooltip = function(t) M.tooltip = t end }

function M.set_state(k, v) noctalia.state.set(k, v) end

function M.walk(n, f)
  if type(n) ~= "table" then return end
  if n.kind then f(n) end
  for _, c in ipairs(n.children or {}) do M.walk(c, f) end
end
function M.find(pred) local found; M.walk(M.rendered, function(n) if not found and pred(n) then found = n end end); return found end
function M.findAll(pred) local out = {}; M.walk(M.rendered, function(n) if pred(n) then table.insert(out, n) end end); return out end
function M.button(text_or_glyph) return M.find(function(n) return n.kind == "button" and (n.props.text == text_or_glyph or n.props.glyph == text_or_glyph or n.props.key == text_or_glyph) end) end
function M.labels() local out = {}; M.walk(M.rendered, function(n) if n.kind == "label" then table.insert(out, n.props.text) end end); return out end
function M.has_text(s) for _, t in ipairs(M.labels()) do if t:find(s, 1, true) then return true end end return false end
function M.press(b) assert(b, "no such button"); b.props.onClick() end
function M.take_runs() local r = M.runs; M.runs = {}; return r end
function M.cmd(argv) local t = {}; for i = 2, #argv do if argv[i] ~= "--quick" then t[#t+1] = argv[i] end end; return table.concat(t, " ") end
return M
