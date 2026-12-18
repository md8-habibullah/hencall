# Using HenCall

[Back to the README](../README.md) · [Install, update and remove](INSTALL.md)

## Commands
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
with 8 to 12 sentences each, used in a shuffled order before any repeats ([`phrases.py`](../src/hencall/phrases.py)).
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
it reaches GitHub is when you type `hencall update`. See [PRIVACY.md](../PRIVACY.md).

**How do I get the newest version?** `hencall update` (see [Update](INSTALL.md#update)). It is never done behind your back
unless you add the weekly timer shown there.

**How do I remove it?** `./uninstall.sh`, or `./uninstall.sh --purge` to delete your alarms too. See [Remove it](INSTALL.md#remove-it).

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
