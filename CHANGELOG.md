# Changelog

## Unreleased

- `./install.sh --check` looks at the system and changes nothing: Linux, normal user, Python, `systemd --user`,
  Wayland, Noctalia and the system packages it would offer.
- The installer now refuses before it changes anything on a system that is not Linux and when run as root, asks
  `[Y/n]` before using `sudo` for a missing package, and never replaces a `hencall` or `alarm` command that is not
  its own (a foreign `alarm` is left alone; a foreign `hencall` stops the install).
- `./uninstall.sh` also removes the weekly update units if you added them and the live state in the runtime
  folder, leaves a `hencall` or `alarm` command that is not HenCall's, and tells you about a service you started by hand.
- Tests run both scripts for real in a throwaway home folder with stand-ins for `systemctl`, `noctalia` and `sudo`.
- The README is a short front page now; the details moved to `docs/INSTALL.md` and `docs/USAGE.md`.

## 0.3.0

- Timers, properly: any number at once, with pause, resume, start over, add or take time, a label, and cycles
  (`hencall timer start 25m Focus --cycles 4`). `alarm 25m Tea` starts one. They ring through the alarm screen
  with a **Time's up** card and a **+ 1 min** button, and they keep their time through a restart of the
  service, a reboot or a suspend. One-tap presets.
- A stopwatch with laps: split and total for each lap, fastest and slowest marked, the last ten runs kept,
  laps to the clipboard or as CSV. `hencall stopwatch` (`hencall sw`), including `toggle` for a key binding.
- Panel: Timers and Stopwatch tabs, a timer form, and a **Preview a finished timer** button.
- Bar button: shows the time left on the timer that ends first, or the stopwatch. The button is 82 px wide now
  (was 46); lower a centring spacer by 36 px.
- Timers are no longer alarm records: `alarm 25m` needs the service to be running.
- Quicker and lighter: the bar and panel no longer poll the service (a small helper pushes every change, so it shows
  within a millisecond and idle costs next to nothing), a panel button reaches the service in about 20 ms instead of 60
  (`hencall --quick`), the bar ticks once a second instead of four times, and nothing is redrawn that cannot change.
- The stopwatch on the panel now moves ten times a second while it runs (tenths; hundredths when paused).
- `hencall update` (and `hencall update --check`): pull the newest version from GitHub and install it again, the
  way you installed it. It runs only when you type it. `hencall doctor` also checks that the plugin's helper runs.
- Fixed: a malformed request on the control socket (a missing or wrongly typed field, or a number like
  `Infinity`) could stop the service.
- Fixed: closing the panel while "Edit presets" was on left it on, so a preset chip deleted the preset instead of
  starting the timer. Lap numbers now sit in a fixed column.

## 0.2.0

- Gentle reminders: they join another reminder instead of interrupting, keep their count over short breaks,
  and ask only once more.
- Sitting reminders: after hours without a break (`alarm sitting 3h ...`), optionally repeating.
- Gentle reminders at a clock time: the strip instead of the alarm screen.
- `hencall care`: a ready-made set for lips, skin, bedtime and long sittings.
- At least 10 minutes between two different reminder strips (`calm_minutes`).
- Reminder counts are saved to disk now and then, so a reboot does not lose them.
- Clearer icons for each kind of reminder. With several reminders the buttons stack beside the list, so the card stays compact.
- The ready-made reminders are worded differently each time (`vary_words`).
- Fixed: `hencall test` on a long-sitting reminder no longer brings it back later, before its real time.

## 0.1.0

First public release.

- Alarms and timers from the terminal: once, daily, chosen weekdays, monthly or on specific dates.
- Reminders that count only the time you are using the PC, on a strip that never blocks the screen.
- Alarm screen with Snooze and Stop; alarms due together share it.
- Noctalia plugin with a bar button, countdown and panel.
- Built-in alarm screen and reminder strip for Hyprland and other layer-shell desktops without Noctalia.
- Installer that adds missing system packages after asking for your password.
