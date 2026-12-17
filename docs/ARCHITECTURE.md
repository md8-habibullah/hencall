# How HenCall is built

```
 hencall CLI ──┐                    ┌── notify-send   (notification, Stop/Snooze buttons)
                │   unix socket      ├── pw-play …     (sound, looped for ring_seconds)
 Noctalia panel ┼──────────────► daemon ── engine ─────┼── noctalia msg dpms-on (wake screen)
 (runs the CLI) │                    │                 └── state.json ──► Noctalia plugin
                │                    │                                    (bar, alarm screen, strip)
 alarms.json ◄──┴── file lock ───────┘

 Without the plugin:  daemon ── starts ──► `hencall ui` (GTK windows) ── reads state.json, sends commands
```

Three rules shape the design:

1. **One owner of the schedule.** Only the daemon decides when something rings. The CLI, the panel
   and the popup send it commands; none of them keeps a clock of its own.
2. **Front ends only read and ask.** The Noctalia plugin and the built-in windows read `state.json` and send
   commands. Neither edits alarms itself, so the terminal and the screen cannot disagree.
3. **The decision logic touches nothing real.** `schedule.py`, `reminders.py` and `engine.py` take a clock
   and an "effects" object. Tests drive them with a fake clock and a fake effects object, so the ring,
   snooze, timeout and missed-alarm behaviour is checked without sound, screens or waiting.

## Modules (`src/hencall/`)

| Module | Job |
| --- | --- |
| `timeparse.py` | Parses what people type: `6:30pm`, `25m`, `mon-fri`, `last`, dates. |
| `model.py` | The `Alarm` record, its validation and plain-English description. |
| `schedule.py` | `next_fire(alarm, after)`: the next ring of an alarm. Pure. |
| `clocks.py` | Timers, the stopwatch (laps, history) and the timer presets: plain bookkeeping that takes `now` on every call. Pure. |
| `reminders.py` | `ScreenTime`: the scheduler for the strip: screen time, breaks, grouping, the calm gap. Pure. |
| `care.py` | The ready-made set behind `hencall care`. |
| `phrases.py` | Other ways to say the ready-made reminders, and which comes next. Pure. |
| `store.py` | JSON files, written atomically under a file lock; settings and their limits. `ClockStore` saves `clocks.json`. |
| `engine.py` | What is due, the alarm screen (any number of alarms and timers), the reminder strip, snooze, timeout, missed, and the commands that change timers and the stopwatch. Pure but for `effects`. |
| `effects.py` | Sound (a player loop), notifications (`notify-send`), screen wake, publishing state, presence (`away_since`, `screen_locked`, `screens_off`) and `fullscreen_window` (the focused window's mode, from `hyprctl -j activewindow`). |
| `idle.py` | A minimal Wayland client for `ext-idle-notify-v1`: since when has there been no input. |
| `daemon.py` | The event loop: a unix socket, the idle watcher and one wake-up timer; hosts the engine. |
| `popups.py` | When the built-in windows are needed, starting them, and their wording. No GTK, so it is tested without a display. |
| `gtkui.py` | The built-in alarm screen, reminder dim and strip (GTK 4 + gtk4-layer-shell). The only module that imports GTK. |
| `deps.py` | What `install.sh` needs from the system, and the package command per distribution. |
| `cli.py` | `hencall` and `alarm`, including `timer` and `stopwatch`. |
| `quick.py` | `hencall --quick ...`: the plugin's button presses straight to the socket, no argparse and no engine imported (about 20 ms). Anything it does not know falls through to `cli.py`. |
| `update.py` | `hencall update [--check]`: `git fetch`, compare, `git pull --ff-only` in the checkout `install.sh` recorded in `<share>/source`, then that checkout's `install.sh --no-deps` with the options it was first run with. The only module that runs `git` or reaches the network, and only when you type the command (a test keeps both true). |

## The alarm file

`~/.config/hencall/alarms.json`:

```json
{ "version": 1, "next_id": 3, "alarms": [
  { "id": 2, "time": "06:30", "label": "Wake up", "repeat": "weekly", "days": [0, 1, 2, 3, 4],
    "month_day": 0, "dates": [], "enabled": true,
    "sound": true, "notify": true, "popup": true, "dim": true,
    "snooze_minutes": 0, "sound_file": "", "timer": false,
    "armed_from": 1796600000.0, "last_fired": 1796700000.0 } ] }
```

- `repeat` is `once`, `daily`, `weekly` (`days`, Monday = 0), `monthly` (`month_day`, 1 to 31 or -1 for
  the last day), `dates` (`dates`, ISO dates) or `every`. `once` is `dates` with exactly one date.
- `every` is a reminder: `every_minutes` (1 to 1440) of screen time, an optional daily window `time` to
  `until` (`""` = any hour, and `time` is then unused) and `days` as an optional filter (empty = every day).
  It has no clock occurrences: `next_fire` returns None and `reminders.py` handles it.
- `sitting: true` (with `every`) compares `every_minutes` with the time since the last break; `then_minutes`
  repeats it. `gentle: true` changes how a reminder behaves; on a clock-time record it means "strip, not ring".
- Ids are never reused. `time` is `HH:MM` or `HH:MM:SS` (timers keep their seconds).
- An occurrence rings only if it is later than `max(armed_from, last_fired)`. Creating, editing or
  re-enabling an alarm sets `armed_from` to now, so setting 06:30 at 06:31 means tomorrow.
- A finished `once`/`dates` alarm switches itself off and stays in the list. A timer (`timer: true`) is
  deleted when its ring ends.

## Timers and the stopwatch (`clocks.json`)

```json
{ "version": 1, "next_id": 4,
  "timers": [ { "id": 3, "duration": 1500, "label": "Focus", "state": "running", "ends_at": 1796701500.0,
                "left": 0.0, "total": 1500.0, "cycles": 4, "run": 2,
                "sound": true, "notify": true, "popup": true, "dim": true, "created": 1796700000.0 } ],
  "stopwatch": { "state": "running", "started_at": 1796700010.0, "base": 12.5, "laps": [10.2, 31.0], "began": 1796699990.0 },
  "history": [ { "began": 1796600000.0, "ended": 1796600095.0, "elapsed": 95.2, "laps": [30.1, 62.0, 95.2] } ],
  "presets": [ { "label": "", "seconds": 300, "cycles": 1 } ] }
```

- **Moments, not counters.** A running timer stores `ends_at` (wall clock); a paused one stores `left`. A running
  stopwatch stores `started_at` and the seconds counted before it (`base`); `laps` are totals. Nothing has to
  tick, so the file stays correct through a crash, a restart, a reboot or a suspend, and every front end works
  out what to show from the numbers (`left = ends_at - now`).
- **The service is the only writer** (it saves after every change); `hencall timer list` and `hencall sw` read
  the file, so they work while the service is down. A file that cannot be read is moved to `clocks.json.broken`
  and the service starts empty.
- **A timer is a record only while it runs or is paused.** `Clocks.finish` removes it when its last run ends
  (cycles: it carries on with `ends_at += duration`, or from now if it slept through a whole run) and the engine
  rings it. The ring is the engine's normal alarm screen with a synthetic `Alarm` whose id is
  `TIMER_RING_BASE` (1 000 000) plus the timer id, and `kind: "timer"` on the item. `timer_rings` remembers
  what the timer was, so **+ N min** (the engine's snooze on such an entry, `_extend_timer`) can bring it back:
  a removed timer is re-created with the same id for just that long; a repeating one that is still running
  simply gets more time.
- **Late.** A timer that ended more than `grace_minutes` ago (the PC slept, the service was down) does not ring:
  `notify_missed("Timer finished", ...)`.
- **Press times.** The stopwatch commands take an optional `at` (epoch seconds, the moment a button was pressed).
  The engine trusts it only if it is at most 5 seconds old and not in the future (`Engine._moment`).
- Limits: 30 timers, 999 laps, 10 runs of history, 12 presets, 99:59:59 for a timer, 99 cycles.

## The live state

The daemon writes `$XDG_RUNTIME_DIR/hencall/state.json` (RAM, atomically) after every change:

```json
{ "version": 2, "pid": 4242, "updated": 1796700000.1,
  "settings": { "...": "..." },
  "alarms": [ { "...every alarm field...": "", "next": 1796786400.0, "snoozed_until": null, "summary": "Weekdays" } ],
  "timers": [ { "...every timer field...": "", "left": 1480.2, "progress": 0.01, "title": "Focus", "ring_id": 1000003 } ],
  "stopwatch": { "state": "running", "started_at": 1796700010.0, "base": 12.5, "elapsed": 40.2, "lap_start": 31.0,
                 "laps": [ { "n": 1, "split": 10.2, "total": 10.2, "best": true, "worst": false } ], "average": 15.5 },
  "stopwatch_history": [ { "began": 1796600000.0, "ended": 1796600095.0, "elapsed": 95.2, "laps": [] } ],
  "presets": [ { "label": "", "seconds": 300, "cycles": 1 } ],
  "next": { "id": 2, "at": 1796786400.0, "kind": "alarm", "title": "Wake up" },
  "screen": { "counting": true, "present": true, "since_break": 1260.0, "idle_detection": true, "held": false },
  "ringing": { "items": [ { "id": 2, "label": "Wake up", "title": "Wake up", "time": "06:30", "cause": "alarm",
                            "snooze_minutes": 5 } ],
               "many": false, "started": 1796700000.0, "deadline": 1796700020.0, "ring_seconds": 20,
               "popup": true, "dim": true, "dim_level": 0.7, "sound": true },
  "nudge": null }
```

`next.kind` is `alarm`, `reminder` or `timer`. `left`, `elapsed` and `progress` are only true at the moment the
file was written, which is when something changed: a front end works the live value out from `ends_at`,
`started_at` and `base`.

Reminder records in `alarms` also carry `left` (seconds of screen time still to go), `active` (inside its
days and hours) and `icon`; their `next` is set only while you are at the screen.

`ringing` is the alarm screen and `null` when no alarm rings. `items` holds every alarm on it (the fields of the
first are repeated at the top level for one-line displays); `many` stays true while a group is answered one by
one. `nudge` is the reminder strip and `null` when there is none:

```json
{ "items": [ { "id": 28, "label": "Look away from the screen", "icon": "eye" } ],
  "started": 1796700000.0, "deadline": 1796700030.0, "seconds": 30, "popup": true,
  "dim": true, "dim_level": 0.4, "minutes": 30, "snooze_minutes": 1, "cause": "reminder",
  "again": 0, "repeats": 5 }
```

The two are never up together: an alarm closes the strip, and reminders wait while an alarm rings. `popup` is
true only if something on it wants a popup **and** a front end can draw it; `dim` only if `popup` is. The
Noctalia plugin shows that it is alive by touching `$XDG_RUNTIME_DIR/hencall/frontend` at least every 15
seconds. Without it, the built-in windows are used if they can run here. With neither, the daemon uses a
notification instead (with Stop and Snooze buttons for alarms).

## The control socket

`$XDG_RUNTIME_DIR/hencall/daemon.sock` (mode 600). One JSON object per line in, one out:

| Request | Effect |
| --- | --- |
| `{"cmd": "ping"}` | `{"ok": true, "pid": …, "display": …}` (`display`: the service sees a Wayland session) |
| `{"cmd": "reload", "cancel": [ids]}` | Re-read the files; drop pending snoozes for `cancel` (alarms switched off or deleted). The reply lists the ids really cancelled in `cancelled`. |
| `{"cmd": "status"}` | The state above. |
| `{"cmd": "stop"}`, `{"cmd": "snooze", "minutes": 10}` | Act on every ringing alarm, or else on the reminder strip. Add `"id"` for one alarm. |
| `{"cmd": "test", "ids": [2]}` | Show it now (`ids` optional; several appear together). |
| `{"cmd": "timer", "op": "start", "seconds": 1500, "label": "", "cycles": 1, "sound": null, ...}` | Start a timer (switches left out come from the settings). Replies `{"timer": ...}`. |
| `{"cmd": "timer", "op": "pause"\|"resume"\|"restart"\|"add"\|"rename"\|"rm", "ids": [3], "seconds": 60, "label": ""}` | Act on timers (no `ids`: every one it applies to). Replies `{"changed": [ids]}`. |
| `{"cmd": "stopwatch", "op": "start"\|"pause"\|"resume"\|"toggle"\|"lap"\|"reset"\|"clear_history", "at": 1796700000.1}` | Replies `{"changed": bool, "lap": row\|null, "stopwatch": view}`. |
| `{"cmd": "preset", "op": "add"\|"rm", "seconds": 240, "label": "", "cycles": 1, "number": 5}` | Timer presets. |

A refused request (an unknown timer, a bad length, a malformed field) answers `{"ok": false, "error": "..."}` and
changes nothing.

## The loop

The daemon sleeps on its socket with a timeout equal to the time until the next thing that needs
attention (a due alarm or reminder, a snooze, the end of a ring), never longer than 20 seconds (10 while
reminders are on). Input going idle or resuming wakes it at once. The cap exists
because the sleep clock stops during suspend: after a resume the daemon looks at the wall clock within
20 seconds and rings, or reports, whatever came due. While something rings it wakes twice a second to
restart the sound if the player finished.

## The built-in windows (`popups.py`, `gtkui.py`)

After publishing a state that wants a popup, and on every turn of its loop while that lasts, the daemon makes
sure one `hencall ui` process runs, unless the plugin is alive. Before promising a popup it asks
`hencall ui --check` (a Wayland session with layer-shell, and the GTK libraries). A process that fails within
5 s is logged and not trusted again for a minute, so later events arrive as notifications; one that quits at
once is not restarted for 2 s. The process looks at `state.json` five times a second and quits when nothing is
left, when the daemon is gone or when the plugin appears. A lock file keeps it single.

| Window (layer namespace) | Job |
| --- | --- |
| `hencall-popup` | The alarm screen: full screen with the dim behind the card, or just the card. |
| `hencall-veil` | The reminder dim. Its input region is empty, so every click goes through. |
| `hencall-nudge` | The reminder strip, only as big as the card, under the bar. |

Each monitor gets its own windows, on the overlay layer, with no keyboard focus. Widgets are rebuilt only when
what is shown changes (`layout_key`); between those, only the countdown moves, so a click is never lost to a
redraw. It runs with `GSK_RENDERER=cairo` (unless you set another): a few cards need no GPU.

## The Noctalia plugin (`integrations/noctalia/hencall/`)

| Entry | Job |
| --- | --- |
| `service.luau` | Publishes the daemon's state as plugin state (`rv.data`, `rv.alive`) as `watch.py` pushes it, writes the heartbeat, shows and hides the layers below. Also mixes a preview into `rv.data`: when the panel sets `rv.preview` (`strip` or `alarm`), it adds a made-up `nudge` or `ringing` built from the current settings, so the cards draw it like a real one. It ends at its own countdown, on Done/Stop, on right-click, or when a real one appears. The daemon never sees it. |
| `watch.py` | Not Luau: a standard-library Python helper the service starts with `noctalia.runStream`. It sleeps on inotify for the runtime directory and prints one JSON line when `state.json` really changes (the daemon's ten-second time-stamp rewrite is not passed on), when the daemon appears or dies, and a `{"hb": 1}` every 10 s so the service can tell it is alive (it starts it again after 25 s of silence). Under 1 ms from the daemon's write to the line; 0.0 % CPU idle. |
| `bar.luau` | The bar glyph, its tooltip and the slot on its left: the last-minute countdown, else the time left on the timer that ends first, else the stopwatch. Fixed width (82 px): the slot is always reserved. |
| `panel.luau` | Alarms, Reminders, Timers and Stopwatch tabs, editors, settings. Every change runs `hencall --quick ...`. The Timers tab redraws once a second while a timer runs, the Stopwatch tab ten times a second while the stopwatch runs (tenths; hundredths when it is paused), and nothing is redrawn that cannot have changed. The live values are worked out from the state. |
| `popup.luau` | The alarm screen: a black fill at `dim_level` with the card centred, or just the card. One alarm large, several as a list that scrolls after six. A timer that ended gets a "Time's up" card with **+ N min**. The card's body opacity comes from the `glass` setting. |
| `veil.luau` | The reminder dim. Its layer has `click_through = true`, so it is paint only. |
| `nudge.luau` | The reminder strip: a slim glass pill, a surface just the size of the card, anchored under the bar. One line per reminder, Snooze buttons (`reminder_snooze_minutes`, then up to two of 5, 10, 15, 30 that are longer), Done, and the countdown as a bar along the bottom edge. Body opacity from `glass`. |

### Pushing, ticking and the quick path

How little the plugin costs is the point of this part. Measured on the real desktop (Noctalia 5.6, one core = 100 %):

- **Nothing is polled.** The service used to read `state.json` four times a second for ever. Now `watch.py` pushes, so
  a change shows within a millisecond or two and an idle desktop costs next to nothing (the helper looks once every
  2 s whether the daemon's process is still there).
- **Fixed ticks.** A plugin entry that sets `noctalia.setUpdateInterval(ms)` gets exactly that tick (+1 ms), but each
  call restarts the timer and delays the next tick by about 0.1 s. So an interval is set only when the mode changes:
  the bar ticks every 5 s when nothing is on the slot, every 1 s while a timer or the stopwatch is shown and every
  250 ms in the last minute before an alarm; the service every 3 s (heartbeat; 250 ms during a preview). Setting it
  on every tick makes the intervals drift and stretch unpredictably, so the digits would skip.
- **A panel only ticks once a second** (`panel.setWantsSecondTicks`); `setUpdateInterval` does nothing there. The
  stopwatch face needs more, so while the panel shows a running stopwatch it writes `rv.fast` (a deadline 2.5 s
  ahead, renewed by each redraw), the service ticks every 100 ms until the deadline and publishes `rv.frame` on each
  tick, and the panel redraws on that. When the panel closes the request lapses and the service is back to its slow
  tick; nothing runs for nobody. This costs about 4 % of one core, only while the Stopwatch tab is open and running.
- **`hencall --quick`.** The plugin runs `hencall --quick <command>` for every button. `quick.py` understands the
  stopwatch, timer (pause, resume, restart, add, sub, rm), stop and snooze commands, sends them straight to the
  socket and exits in about 20 ms; the normal command line needs about 60 (argparse and the whole engine get
  imported). Anything else it does not know it hands on to the normal command line unchanged. It imports only
  `json`, `os`, `socket` and `sys`; a test keeps it that way.

Each output gets its own copy of every layer. They hide the moment you answer by setting `rv.dismissed`,
instead of waiting for the daemon's next state file.

A scroll area takes its height from its parent: the alarm list sits in a column with a fixed height.

### The bar slot and the centred group

`bar.luau` reserves a 58 px slot left of the glyph so the button never changes width. The bar's centre group is
balanced with `[widget.spacer_center]` in `config.toml`: the group is centred, so a widget that grows by W needs
the spacer lowered by W. The button is 82 px (58 + 2 + 22) and the spacer is 117.

### The countdown

The daemon does nothing special for it. `state.json` already holds `next` (the soonest of every enabled
alarm's next ring, every pending snooze and, while you are at the screen, every reminder), so `bar.luau` works out `next.at - now` itself. Inside the last 60
seconds it shows `floor(left)` (59 ... 0) and ticks every 250 ms; otherwise every 1 s (a clock is shown) or 5 s. It
shows nothing while something rings, or when the `countdown` setting is off.

## Reminders: screen time

`ScreenTime` keeps one counter per reminder. Each tick the engine asks `effects.away_since(now)`: None while
you are at the screen, else the moment you left (no input for `IDLE_AFTER` = 120 s, a locked session or every
monitor off). Then:

- at the screen, the time since the last tick is added to every counter whose days and hours include now;
- on leaving, the time counted since you actually left is taken back (idleness is reported late by nature);
- away for `break_minutes`, or a gap between ticks over `SLEEP_GAP` (90 s, the PC slept) that long, zeroes all
  but the gentle counters, which only `long_break_minutes` away zeroes;
- when a strip comes up, every reminder within `min(max(5 min, calm_minutes), gap / 4)` of being due joins it on one
  strip, and all of those counters restart; Done restarts them again from the press (a full gap after Done);
- snooze sets a `quiet` period of screen time in which nothing at all is shown, then the snoozed ones return;
- a reminder that is due while the focused window is full screen is held (`_waits_for_full_screen`): the
  window is looked at only while something is due, at most every `HOLD_POLL` (3 s), and the hold ends after
  `hold_fullscreen` minutes whatever the window does. The counters keep running, so it shows within seconds of
  the window leaving full screen. `screen.held` in the state file tells the panel to say so;
- a strip that runs out unanswered does the same (`ask_again`), at most `reminder_repeats` times for each
  reminder. The tally is saved with the counters and cleared by Done, Snooze, a break or an edit. A strip no
  front end could draw is not repeated, since nothing could stop it. A strip covered by an alarm returns
  afterwards without counting.

The counters are saved to `$XDG_RUNTIME_DIR/hencall/screen.json` (with a copy on disk, below), so neither a
restart of the service nor a quick reboot loses them. Adding, editing or switching on a reminder changes its `armed_from`, which zeroes its counter.

Lock and monitor state come from `loginctl` and `hyprctl`. Both have a 1.5 s timeout and an unknown answer
counts as "here". With idle detection working they are asked at most every 30 s.

### The calm scheduler

`take_due` is the only place a strip's content is chosen. Two questions are kept apart:

- *May a strip come up now?* `opens_in(a)` for some reminder is 0. It is `left(a)` (screen time to go) held back
  by a snooze (`quiet`) and by the calm gap (`calm_left`: `min(calm, own gap) - time since the last strip`).
  A due gentle interval reminder adds `gentle_wait_minutes` of patience.
- *What goes on it?* Everything that `_joins`: due or nearly due ordinary and gentle reminders, due sitting
  marks, waiting clock-time notes and elapsed retries. Of several sitting marks only the longest stays.

Retries are kept per reminder (`retry`, `ignored`), so a mixed strip chases each one its own way. A snooze or an
ordinary repeat ignores the calm gap; a gentle follow-up respects it. A gentle clock time that fires is only a
`notes` entry with an expiry. Counts, marks, retries and notes are dumped to `screen.json` in RAM, and to
`~/.local/state/hencall/counts.json` at most every 5 minutes and when the service stops.

## Alarms that skip when you are away

An alarm with `skip_if_away` (off by default) is only for when somebody is looking. The engine asks
`effects.user_away()` at the moment a ring would start, so a snooze that ends or a ring that waited behind
another one is checked again. Anything with `skip_if_away` that is more than `PRESENCE_GRACE` (60 s) late is
dropped before it is queued: the PC slept through it. These skips are silent, they delete a timer like any
other end, and such an alarm never wakes the screen when it does ring.
