# HenCall: alarm clock, timers, stopwatch and break reminders for Linux

[![check](https://github.com/md8-habibullah/hencall/actions/workflows/check.yml/badge.svg)](https://github.com/md8-habibullah/hencall/actions/workflows/check.yml)
[![Release](https://img.shields.io/github/v/release/md8-habibullah/hencall)](https://github.com/md8-habibullah/hencall/releases)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![Linux](https://img.shields.io/badge/platform-Linux-informational)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-green)](LICENSE)

<p align="center">
  <img src="docs/img/demo.gif" alt="A recording of the HenCall panel: three timers start and one is paused, then the stopwatch runs and takes laps, while the bar shows the countdown" width="400">
  <br>
  <sub>The real panel and bar, recorded: timers start, one pauses, the stopwatch takes laps.
  <a href="docs/img/demo.mp4">Sharper video</a></sub>
</p>

Like a hen in the morning: it wakes you up and keeps reminding you.

```sh
git clone https://github.com/md8-habibullah/hencall.git && cd hencall && ./install.sh
alarm 25m Tea                 # rings in 25 minutes
hencall sw start              # a stopwatch with laps
alarm every 30m Look away     # a reminder after 30 minutes at the screen
hencall update                # later: the newest version, when you ask for it
```

Most reminder apps follow the clock, so they fire while you are away and pile up when you come back. HenCall
counts the time you are really at the screen, and a reminder never takes your screen or your keyboard. Made for
Hyprland and Wayland, with or without the Noctalia shell.

An alarm clock, timers, a stopwatch and break reminders for the Linux desktop. Set them from the terminal or
from a panel on your bar. When an alarm rings, the screen dims, a popup shows **Stop** and **Snooze**, the sound
plays for 20 seconds, and everything stops if you ignore it. Reminders (rest your eyes, drink water, walk)
count only the time you are actually using the PC, and never block your screen.

- **Alarms.** `alarm 6:30 Wake up --weekdays`.
- **Timers, as many as you like.** `alarm 25m Tea`, then pause, resume, add a minute, start over or repeat it in
  cycles (`hencall timer start 25m Focus --cycles 4`). One-tap presets, a "Time's up" screen with **+ 1 min**,
  and they keep their time if the service restarts or the PC sleeps.
- **A stopwatch with laps.** Start, pause, lap, reset. Every lap shows its own time and the running total, with
  the fastest and the slowest marked. The last ten runs are kept, and the laps can be copied into a sheet.
- **Repeats.** Once, every day, chosen weekdays, monthly (a day, or the last day), or a list of dates.
- **Reminders by screen time.** `alarm every 30m Look away` shows after 30 minutes of *using* the PC, not
  every half hour on the clock. A break or sleep starts the count over.
- **Reminders that do not block.** A slim glass strip under the bar counts down with **Snooze** (1, 5 or 10
  minutes) and **Done**, over a light dim you can click and type through. Press nothing and it asks again a
  minute later, five times at most. Bind two keys to answer it from the keyboard (see below).
- **Gentle care reminders.** `hencall care` adds lips, skin, bedtime and "you have been sitting too long".
  They wait for another reminder to join, so they add no extra interruptions.
- **Fresh words.** The ready-made reminders say it a little differently each time. Your own text is never changed.
- **Never one right after another.** Two different reminder strips are at least 10 minutes apart.
- **Polite around films and calls.** A reminder that falls due while a window is full screen waits for it to
  end, up to 30 minutes.
- **Many at once.** Alarms due together share one screen, each with its own **Snooze** and **Stop**;
  reminders due together share one strip: a list, with **Done** and **Snooze** stacked beside it.
- **Per-alarm switches.** Sound, notification, popup and screen dim can each be on or off, alarm by alarm.
- **The bar button shows what is running.** In the last minute before an alarm, snooze or reminder it counts the
  seconds (59, 58 ... 0), so the popup never comes as a surprise. While a timer runs it shows the time left on
  the one that ends first; while the stopwatch runs or is paused, its time.
- **A ring that ends.** Unanswered alarms stop after 20 seconds (you choose how long) and are logged as
  missed, or snooze themselves again if you prefer.
- **Safe with sleep.** An alarm missed while the PC was off or asleep still rings if it is less than
  10 minutes late; otherwise you get a "Missed alarm" notice.
- **Light and quick.** One small Python service, standard library only. The bar and the panel do not poll it:
  they are told the moment something changes, a button press reaches it in about 20 ms, and an idle desktop costs
  next to nothing. No telemetry, and nothing leaves your PC unless you run `hencall update`.

It needs Linux with `systemd --user`, a PipeWire/PulseAudio/ffmpeg/mpv audio player and `notify-send`. What
you see depends on your desktop:

| Your desktop | Alarm screen and reminder strip | Bar button and panel |
| --- | --- | --- |
| Hyprland (or another layer-shell compositor) with [Noctalia](https://noctalia.dev) | drawn by the plugin (shown here) | yes |
| The same without Noctalia | drawn by HenCall itself (GTK 4) | no: use the commands |
| No layer-shell (GNOME, X11) | notifications instead | no |

Tested on Hyprland 0.57.2, with and without the plugin. Sway, KDE and other layer-shell compositors should
work but have not been tried.

<p align="center">
  <img src="docs/img/panel-alarms.png" alt="The Alarms tab" width="195">
  <img src="docs/img/panel-reminders.png" alt="The Reminders tab" width="195">
  <img src="docs/img/panel-timers.png" alt="The Timers tab: three timers, one of them paused, one repeating in cycles" width="195">
  <img src="docs/img/panel-stopwatch.png" alt="The Stopwatch tab: a running stopwatch with four laps, the fastest and slowest marked" width="195">
</p>

The panel has four tabs: Alarms, Reminders, Timers and Stopwatch.

## Install

```sh
git clone https://github.com/md8-habibullah/hencall.git
cd hencall
./install.sh

alarm 25m Tea                 # rings in 25 minutes
alarm every 30m Look away     # a reminder after every 30 minutes at the screen
```

HenCall itself goes into your home folder: the program in `~/.local/share/hencall`, `hencall` and `alarm`
in `~/.local/bin`, and a `systemd --user` service that it starts. If Noctalia is installed it also adds the
plugin and enables it.

**Missing system packages are installed for you.** The installer first looks for what it needs. If something
is missing it shows the exact command and runs it with `sudo`, so you are asked for your password. With nothing
missing, it never asks. Without a terminal to type in, it only prints the command.

| For | Arch (`pacman`) | Debian 13 or newer (`apt`) | Fedora (`dnf`) |
| --- | --- | --- | --- |
| Notifications | `libnotify` | `libnotify-bin` | `libnotify` |
| Sound, if no player is there | `pipewire-audio` | `pipewire-bin` | `pipewire-utils` |
| Built-in popup and strip (not needed with Noctalia) | `gtk4` `python-gobject` `python-cairo` `gtk4-layer-shell` | `gir1.2-gtk-4.0` `python3-gi` `python3-gi-cairo` `libgtk4-layer-shell0` `gir1.2-gtk4layershell-1.0` | `gtk4` `python3-gobject` `python3-cairo` `gtk4-layer-shell` |

The Arch names are tested; the Debian and Fedora names come from their package indexes and have not been tried.
Elsewhere the installer lists what to add by hand. Debian 12 has no `gtk4-layer-shell`.

Options:

| Option | What it does |
| --- | --- |
| `--link` | Link to this checkout instead of copying (edits apply at once; for development). |
| `--no-service` | Do not create or start the systemd service. Run `hencall daemon` yourself. |
| `--no-noctalia` | Skip the Noctalia plugin. |
| `--no-deps` | Never install system packages, so never ask for a password. |

Check the result with `hencall doctor`. Remove everything with `./uninstall.sh` (add `--purge` to
delete your alarms too). System packages stay.

### Update

```sh
hencall update --check    # is there a newer version?
hencall update            # pull it and install it again, the way you installed it the first time
```

HenCall never looks for updates by itself. When you run this, it asks GitHub through `git`, inside the folder
you installed from, pulls what is new and runs that folder's `install.sh --no-deps` with your original options.
Your alarms, timers and settings are not touched, and the service restarts in a moment (an alarm that is
ringing at that very second is cut short). It refuses to run over changes you made in that folder yourself, and
it never asks for a password: if a new version needs a system package, `hencall doctor` says so at the end.
If you deleted the folder, clone it again and run `./install.sh`.

To update by itself once a week, add two small files (this is opt-in: it is the only thing that would make
HenCall touch the network on its own, and it installs whatever the repository's main branch holds at that time):

```ini
# ~/.config/systemd/user/hencall-update.service
[Unit]
Description=Update HenCall from GitHub

[Service]
Type=oneshot
ExecStart=%h/.local/bin/hencall update
```

```ini
# ~/.config/systemd/user/hencall-update.timer
[Unit]
Description=Update HenCall once a week

[Timer]
OnCalendar=weekly
RandomizedDelaySec=1h
Persistent=true

[Install]
WantedBy=timers.target
```

Then `systemctl --user daemon-reload && systemctl --user enable --now hencall-update.timer`. See what it did
with `journalctl --user -u hencall-update`.

### Without Noctalia

The popup and the strip are HenCall's own windows. The service starts them only when there is something to
show, and they close again afterwards, so nothing extra sits in memory. They take no keyboard focus. There is
no bar button or panel: set things up with the commands under **Use it**, and try them with `hencall test`.

Recent Hyprland starts the service at login by itself. If `hencall doctor` says after a login that the service
is not running, or that it cannot see your Wayland session, add this to your Hyprland config:

```lua
hl.on("hyprland.start", function ()
    hl.exec_cmd("systemctl --user import-environment WAYLAND_DISPLAY HYPRLAND_INSTANCE_SIGNATURE && systemctl --user restart hencall")
end)
```

With the classic `hyprland.conf` syntax:

```ini
exec-once = systemctl --user import-environment WAYLAND_DISPLAY HYPRLAND_INSTANCE_SIGNATURE && systemctl --user restart hencall
```

For frosted cards, use the blur rule under **Look** below with `namespace = "^hencall-(popup|nudge)$"`.

### Put the button on the Noctalia bar

Add this to `~/.config/noctalia/config.toml`, put `"alarm"` into a bar list such as `center` or `end`
under `[bar.default]`, then run `noctalia msg config-reload`:

```toml
[widget.alarm]
type = "local/hencall:bar"
color = "primary"
```

Left-click opens the panel. Right-click stops everything that is ringing, or closes the reminder strip. The
tooltip lists the running timers and the stopwatch, and what comes next.
The button is always 82 px wide (a 58 px slot for the countdown, a timer or the stopwatch, 2 px of gap, the
22 px icon), so it never shifts the other bar widgets, not even while a time is running. If your bar centres
a group of widgets with a spacer, make room for those 82 px.

Other ways in: `noctalia msg panel-toggle local/hencall:panel` opens the panel (bind it to a key),
and `noctalia msg plugin local/hencall:panel all new` jumps straight to a new entry on the current tab (open
the panel first; `alarms`, `reminders`, `timers` and `stopwatch` switch tabs, `new-timer` opens the timer form).

**Look.** The cards are see-through glass: a thin light rim, a brighter top edge, and on the strip the
countdown as a bar along the bottom. A plugin cannot blur what lies behind it, so without Hyprland's blur this
is transparency only. **Card transparency** in Settings (`glass`: `clear`, `balanced`, `solid`) sets how much
shows through; `clear` is as far as it goes and still reads well. With Hyprland's blur switched on, a layer
rule makes the popup and the strip frosted for real:

```lua
hl.layer_rule({ name = "hencall", match = { namespace = "^noctalia-plugin:local/hencall:(popup|nudge)$" },
                ignore_alpha = 0.05, blur = true })
```

The rule does nothing while `decoration.blur.enabled` is off. (To try it for one session:
`hyprctl eval 'hl.config({ decoration = { blur = { enabled = true } } })'`; `hyprctl reload` undoes it.)

**From the keyboard.** A reminder never takes the keyboard focus, so bind keys to the commands:
`hencall stop` is **Done** on the strip (or stops what rings) and `hencall snooze` snoozes it. In Hyprland:

```lua
hl.bind("SUPER + D", hl.dsp.exec_cmd("hencall stop"))     -- Done
hl.bind("SUPER + N", hl.dsp.exec_cmd("hencall snooze"))   -- Snooze
```

With the classic `hyprland.conf` syntax:

```ini
bind = SUPER, D, exec, hencall stop
bind = SUPER, N, exec, hencall snooze
```

**See it before it happens.** The Alarms and Reminders tabs have a **Preview** button at the bottom, and Settings has one under each
Dim strength, next to Card transparency and under Timers. It shows the reminder strip, the alarm popup or the
"Time's up" screen at once, with your current dim and countdown, and
your own reminders on the strip. A preview is drawn by the plugin alone: no sound, no notification, and the
daemon is not asked, so no reminder count changes. **Done**, **Stop**, **Snooze**, right-click on the bar icon
or the countdown closes it, and a real alarm or reminder takes over. (`noctalia msg plugin local/hencall:panel
all preview-reminder`, `preview-alarm` and `preview-timer` do the same from a terminal.)

## Use it

```sh
alarm 25m Tea                          # a timer: rings once in 25 minutes
alarm 90s                              # timers take h, m and s: 1h30m, 45m, 90s
hencall timer start 5:00 Eggs          # mm:ss and h:mm:ss work, and a bare number is minutes
hencall timer start 25m Focus --cycles 4   # four runs in a row, ringing at the end of each
hencall sw start                       # the stopwatch; `hencall sw lap`, `pause`, `reset`
alarm 6:30 Wake up                     # rings at the next 06:30, once
alarm 6:30pm Gym --weekdays            # Monday to Friday
alarm 7:00 Run --days mon,wed,fri      # chosen days (mon-fri and fri-mon ranges work too)
alarm 8:00 Pay rent --monthly last     # the last day of every month; a number works too: --monthly 15
alarm 9:00 Flight --date 2026-12-25    # one date; several: --date 2026-12-25,2027-01-01
alarm 6:30 Early --daily --no-sound --no-dim

alarm every 30m Look away              # a reminder: after every 30 minutes of using the PC
alarm every 1h Drink water --weekdays  # after every hour at the screen, Monday to Friday
alarm 9:00 Stretch --every 2h --until 18:00   # the same, but only between 09:00 and 18:00

alarm every 2h "Lip balm" --gentle     # joins another reminder instead of interrupting
alarm sitting 3h "Take a rest"         # after 3 hours without a break
alarm sitting 6h "Stop" --then 1h      # at 6 hours, then every hour
alarm 23:00 "Skin care" --daily --gentle      # at a clock time, but on the strip, not the alarm screen
hencall care                           # the ready-made care set
```

`alarm` is short for `hencall add`. A length of time (`25m`) starts a **timer**, a clock time (`6:30`) makes an
alarm. The other commands:

| Command | What it does |
| --- | --- |
| `hencall list` | Show alarms and reminders, what comes next and what each one does (`--json` for scripts). |
| `hencall edit ID …` | Change a time, label, repeat or switch (`--time 7am --label Rise --no-popup`, `--every 45m`, `--until off`). |
| `hencall on ID…` / `off ID…` | Switch alarms on or off. |
| `hencall rm ID…` | Delete alarms. |
| `hencall stop [ID]` | Stop every ringing alarm, or only one. With only the reminder strip up: **Done**. |
| `hencall snooze [MIN] [--id ID]` | Snooze every ringing alarm, or only one. With only the strip up: snooze it. |
| `hencall timer [list]` | Show the timers with the time left (`--json` for scripts). |
| `hencall timer start TIME [LABEL] [--cycles N]` | Start a timer: `25m`, `1h30m`, `90s`, `5:00`, `1:30:00`, or `10` for minutes. `--cycles forever` runs until deleted; `--no-sound`, `--no-popup`, `--no-notify` and `--no-dim` change how it ends. |
| `hencall timer pause\|resume\|restart [ID…]` | Without an ID: every timer it applies to. |
| `hencall timer add ID TIME` / `sub ID TIME` | Add time to a timer, or take some off (never below one second). |
| `hencall timer rename ID LABEL…` / `rm ID…` | Rename or delete timers. |
| `hencall timer preset [add TIME [LABEL] [--cycles N] \| rm N]` | The one-tap timers on the panel (the first four are 5 and 10 minutes, 25 minutes and 1 hour). |
| `hencall stopwatch [status]` (or `hencall sw`) | Show the stopwatch and its laps. |
| `hencall sw start\|pause\|resume\|toggle\|lap\|reset` | Control it. `toggle` starts or pauses: bind it to a key. A lap or a pause counts from the moment you pressed. |
| `hencall sw laps [--csv\|--json\|--copy]` | The laps of this run, newest first. `--copy` puts them on the clipboard, tab separated. |
| `hencall sw history` / `clear-history` | The last ten runs that were reset. |
| `hencall care [--bedtime TIME] [--remove]` | Add (or remove) the care set. `--bedtime off` leaves the night one out. |
| `hencall test [ID…]` | Show it now, using its switches. Several IDs appear together, as when due at once. |
| `hencall next` | Print the next alarm, one line, for status bars and scripts. |
| `hencall settings [KEY [VALUE]]` | Show or change settings. `--reset` restores the defaults. |
| `hencall presence` | Are you at the PC, and for how long? Locked or screen off counts as away (exit status 1). |
| `hencall status` / `doctor` | What the service is doing / check that everything is in place. |

Times are local, as `HH:MM`, `6:30pm`, `6am` or `0630`. A one-time alarm whose time has already passed
today rings tomorrow. A short month never skips a monthly alarm: day 31 rings on the 30th in April.

### Reminders

A reminder is not an alarm. It has no time of day: it counts **how long you have been using the PC**.

- **Only screen time counts.** Two minutes without a key press or pointer move, a locked screen or a monitor
  that is off pause the count. A playing video that keeps the screen awake still counts: you are looking.
- **A break starts over.** Stay away for `break_minutes` (5) and the reminders begin again, as they do after
  sleep. Switching on at 11:14 means the first 30-minute reminder comes at 11:44, not 11:30. Gentle ones are the
  exception (below).
- **One strip, not a pile.** Reminders due together, or within the next 10 minutes (never earlier than the last
  quarter of their own gap), go on one strip, however many there are. With 30 min, 1 h and 2 h reminders you see
  one strip every half hour, never three in a row.
- **A calm gap.** After a strip closes, the next different one waits at least `calm_minutes` (10). A reminder
  whose own gap is shorter keeps its own gap, and your Snooze always comes on time.
- **It never blocks.** The strip sits under the bar. The dim behind it lets every click and key press through,
  so you can finish your sentence first.
- **Snooze means a real pause.** It comes back after `reminder_snooze_minutes` (1) more at the screen, and no
  other reminder interrupts before then.
- **It asks again, then lets go.** Press nothing and the countdown (`reminder_seconds`, 30) closes the strip;
  it comes back after another minute, up to `reminder_repeats` (5) more times, then waits until the reminder is
  next due. **Done** ends it at once. No "missed" notice, and it never wakes the screen. An alarm that falls due
  takes over, and the reminder returns afterwards. Reminders without the strip are not repeated.
- **Waits for a full-screen window.** If the window you use is full screen (a film, a call, a talk) when a
  reminder falls due, it waits and comes within a few seconds of that ending, but never longer than
  `hold_fullscreen` minutes (30; 0 = never wait), so someone who browses full screen all day is still reminded.
  A maximised window does not count. Alarms are never held. The count keeps running while it waits.
- **Done starts the count again.** The next reminder comes a full interval after you pressed **Done**, however
  many times it asked before. The minutes you spent ignoring or snoozing it do not count against you.
- **Quiet by default.** New reminders have the strip, the dim and a notification, and no sound. Sound, if you
  switch it on, plays once.

#### Gentle, sitting and timed reminders

- **Gentle** (`--gentle`) is for care that a break does not do for you: lip balm, moisturizer, medicine.
  - It does not interrupt: once due, it waits up to `gentle_wait_minutes` (30) to join another strip.
  - A short break pauses its count instead of clearing it. Only `long_break_minutes` (240) away, such as a
    night, starts it over.
  - Unanswered, it asks `gentle_repeats` (1) more time, `gentle_repeat_minutes` (10) later.
- **Sitting** (`alarm sitting 3h ...`) looks at the time since your last break and comes once at that mark,
  or again every `--then` after it. If several are due together, only the longest is shown.
- **A gentle clock time** (`alarm 23:00 ... --daily --gentle`) shows the strip, never the alarm screen, and
  never wakes the monitor. If you are away it waits up to `gentle_keep_minutes` (120) for you.

`hencall care` adds these, all gentle:

| Reminder | When |
| --- | --- |
| Lips: a little balm | every 2 h at the screen |
| Face and hands: moisturizer or oil | every 3 h at the screen |
| Rest 10 minutes | 3 h without a break |
| Stretch and drink water | 4 h without a break |
| Stop and eat | 6 h without a break, then every hour |
| Before sleep: lips, skin | 23:00 (`--bedtime 00:30`, or `off`) |

The hours are a starting point, not medical advice. Edit or switch off any of them.

These and the three basics ("Look away from the screen", "Drink some water", "Stand up and walk around") come
with 8 to 12 sentences each, used in a shuffled order before any repeats ([`phrases.py`](src/hencall/phrases.py)).
Change a label and your own words are shown instead. `hencall settings vary_words off` stops the rewording.

The gap is anything from 1 minute to 24 hours (`30m`, `1h`, `90m`, `1h30m`; a bare `45` means minutes).
`--until` with a start time limits the hours, and `--weekdays`, `--weekends` or `--days mon,wed` the days; the
count runs only inside them.

<p align="center">
  <img src="docs/img/reminder-strip.png" alt="Three reminders listed on one strip, with Done and Snooze stacked beside the list" width="520">
</p>

In the panel: the **Reminders** tab, where each one has a bar that fills as you work. **New reminder** offers
"rest eyes" (30 min), "drink water" (1 h) and "walk" (2 h) as one-tap starting points.

**How "away" is detected.** No input: the compositor's `ext-idle-notify-v1` protocol (Hyprland, Sway and other
wlroots compositors), which HenCall speaks directly. Locked: the screen locker tells logind (Noctalia does),
read with `loginctl`. Screen off: read with `hyprctl`. `hencall doctor` says whether idle detection works;
without it only lock, screen off and sleep pause the count.

Ordinary alarms can be told to stay silent when nobody is there with `--skip-if-away`.

### Timers and the stopwatch

<p align="center">
  <img src="docs/img/bar-timer.png" alt="The bar showing 20:59 and an hourglass: the time left on the timer that ends first" width="276">
  &nbsp;&nbsp;
  <img src="docs/img/timer-up.png" alt="The Time's up card for a timer, with a +1 min button and a Stop button" width="250">
</p>

A timer is a record that exists while it runs or is paused. It stores the moment it ends, not a count, so
restarting the service, a reboot or a suspend cannot make it lose or gain time. When it ends it rings like an
alarm (sound, notification, the screen waking, the dim) with a **Time's up** card; the second button is
**+ 1 min** (`timer_extra_minutes`) instead of Snooze, and the timer runs again for that long, visibly, in the
Timers tab. A timer that ended while the PC slept for more than `grace_minutes` does not ring: you get a
"Timer finished" notice instead. With cycles, the next run starts the moment one ends (counted from the end,
so it does not drift) and every run rings; the last one removes the timer.

The stopwatch keeps counting through a restart too. A lap is the time since the previous lap; the fastest and the
slowest are marked from the second lap on. Resetting a stopwatch that ran for at least a second keeps it in the
history (the last ten). The panel's buttons send the time of the press with the command, so the 0.1 s it takes
to start `hencall` is not counted. The bar button shows the stopwatch while it runs, dimmed while paused.

### What happens when an alarm rings

In the last minute before it rings, the bar button counts the seconds down from 59 (the `countdown` setting).
Then:

1. The screen wakes (`wake_screen`), the sound starts and the notification appears.
2. The screen dims and the popup shows the time, a line counting down the ring, **Snooze** and **Stop**. Where
   no popup can be drawn, the notification itself carries Stop and Snooze buttons.
3. You press Stop or Snooze, or after `ring_seconds` the sound stops and the alarm is marked missed
   (or snoozes again, if `on_timeout` is `snooze`).
4. Alarms due at the same moment, or while another is still ringing, share that one screen. Each row has its
   own **Snooze** and **Stop**, with **Snooze all** and **Stop all** below; more than six scroll. A newcomer, or
   answering one of them, restarts the ring time, and whatever is left unanswered at the end is reported in one
   notice.

With `on_timeout` set to `snooze`, an alarm nobody answers gives up after 10 tries.

<p align="center">
  <img src="docs/img/popup.png" alt="The popup that appears when an alarm rings" width="300">
  &nbsp;
  <img src="docs/img/alarms-together.png" alt="Three alarms due together on one screen" width="400">
</p>

The popup is drawn on the overlay layer, which sits above full-screen windows. It cannot appear above a
locked screen (the lock always wins), but the sound still plays and the monitor is switched on.

### Settings

`hencall settings` lists them; the panel's gear button changes them.

| Setting | Default | Meaning |
| --- | --- | --- |
| `ring_seconds` | 20 | How long an unanswered alarm rings (1 to 600). |
| `reminder_seconds` | 30 | The countdown on the reminder strip (5 to 300). |
| `reminder_snooze_minutes` | 1 | Snooze on the strip, and the wait before asking again: screen time (1 to 60). |
| `reminder_repeats` | 5 | How many times an unanswered reminder comes back (0 to 20; 0 = never). |
| `vary_words` | true | The ready-made reminders are worded differently each time. |
| `calm_minutes` | 10 | Least time between two different reminder strips (0 to 60). |
| `gentle_wait_minutes` | 30 | A due gentle reminder waits this long to join another strip (0 to 240). |
| `gentle_repeats` | 1 | How many times an unanswered gentle reminder comes back (0 to 20). |
| `gentle_repeat_minutes` | 10 | ...and after how much screen time (1 to 60). |
| `gentle_keep_minutes` | 120 | A gentle clock-time reminder waits this long for you (5 to 720). |
| `long_break_minutes` | 240 | Time away after which gentle reminders start over too (30 to 1440). |
| `hold_fullscreen` | 30 | A reminder waits up to this many minutes for a full-screen window to end (0 to 180; 0 = never). |
| `glass` | `clear` | How see-through the popup and the strip are: `clear`, `balanced` or `solid`. |
| `reminder_dim_level` | 0.4 | How strong the click-through dim behind the strip is (0 to 0.8). |
| `break_minutes` | 5 | Time away from the screen after which reminders start over (1 to 60). |
| `snooze_minutes` | 5 | Default snooze length for alarms. An alarm can set its own with `--snooze`. |
| `timer_extra_minutes` | 1 | The **+ N min** button on a timer and on the screen when it ends (1 to 60). |
| `on_timeout` | `dismiss` | After `ring_seconds`: `dismiss` (missed) or `snooze`. |
| `grace_minutes` | 10 | A missed alarm still rings if it is at most this late. |
| `dim_level` | 0.7 | How dark the screen gets behind the popup (0 to 0.95). |
| `volume` | 1.0 | Alarm sound level (0 to 1). |
| `wake_screen` | true | Switch the monitor on when an alarm rings. |
| `sound_enabled` | true | Master switch for all sound, alarms and reminders. |
| `notifications_enabled` | true | Master switch for all notifications, alarms and reminders. |
| `countdown` | true | Show the seconds left on the bar button during the last minute before a ring. |
| `sound_file` | empty | Your own sound (any file your player can play); empty uses the bundled bell. |
| `defaults.sound`, `.notify`, `.popup`, `.dim` | true | The switches a new alarm starts with. |

## Questions people ask

**Do I need Noctalia?** No. Without it HenCall draws the alarm screen and the reminder strip itself. Noctalia
adds the bar button and the panel.

**Will it wake a sleeping PC?** No. See [Limits](#limits).

**Why is my alarm silent?** Check `hencall settings sound_enabled`, the alarm's own sound switch in
`hencall list`, and that `hencall doctor` finds an audio player.

**Does it send anything anywhere?** No. It has no telemetry and makes no connection of its own. The only time
it reaches GitHub is when you type `hencall update`. See [PRIVACY.md](PRIVACY.md).

**How do I get the newest version?** `hencall update` (see [Update](#update)). It is never done behind your back
unless you add the weekly timer shown there.

**How do I remove it?** `./uninstall.sh`, or `./uninstall.sh --purge` to delete your alarms too.

## Files and privacy

HenCall sends nothing anywhere and makes no network connection of its own. The one exception is a command you
type: `hencall update` runs `git` to ask GitHub for the newest version. To pause reminders it learns only whether
there has been input lately, never which keys or where the pointer is.

| What | Where |
| --- | --- |
| Alarms and settings | `~/.config/hencall/alarms.json`, `settings.json` (mode 600) |
| Timers, the stopwatch, its history and the presets | `~/.config/hencall/clocks.json` (mode 600) |
| Live state, reminder counts and the control socket | `$XDG_RUNTIME_DIR/hencall/` (in RAM, owner only) |
| A copy of the reminder counts, to survive a reboot | `~/.local/state/hencall/counts.json` (mode 600) |
| Program | `~/.local/share/hencall/` |
| Service | `~/.config/systemd/user/hencall.service` |
| Noctalia plugin | `~/.local/share/noctalia/plugins/hencall/` |

## Limits

- A suspended or powered-off PC cannot ring. If it wakes within `grace_minutes` of the alarm, the alarm
  rings late; if not, you get a missed notice. Waking the PC from sleep is not supported.
- An alarm's snooze lives in memory: restarting the service forgets pending snoozes. Deleting an alarm
  while it is snoozed cancels the snooze. (A timer's **+ 1 min** is a running timer and is saved.)
- A timer cycle that passes while the PC sleeps is not made up: the next run starts from the moment it wakes.
- A stopwatch counts wall-clock time, so a suspended PC counts too, and a clock that is set back (NTP, by hand)
  changes what it shows.
- Times are the PC's local time; there is no per-alarm time zone.
- The bar button and panel need the Noctalia shell (tested with 5.6.0, plugin API 43).
- The alarm screen and reminder strip need a Wayland compositor with layer-shell. On GNOME or X11, alarms and
  reminders arrive as notifications, and unanswered reminders are not repeated.

## Development

```sh
python3 -m unittest discover -s tests -t .   # 423 tests, no dependencies, a few seconds (the plugin's Luau is run too if lua5.4 is installed)
./install.sh --link                          # run from this checkout
python3 scripts/gen_sound.py                 # regenerate the bundled sound
noctalia plugins lint integrations/noctalia/hencall
```

The code is organised as a small core that never touches the outside world (`schedule`, `reminders`,
`engine`) and a thin layer that does (`effects`, `idle`, `daemon`, `cli`, the two front ends). See
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Contributing

Problems, ideas and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Security reports go
through [SECURITY.md](SECURITY.md). What changed in each version is in [CHANGELOG.md](CHANGELOG.md).

## Licence

[MIT](LICENSE). The bundled alarm sound is generated by `scripts/gen_sound.py` and carries the same licence.

Made by [MD. Habibullah Sharif](https://github.com/md8-habibullah).
