# Changelog

## 0.2.0

- Gentle reminders: they join another reminder instead of interrupting, keep their count over short breaks,
  and ask only once more.
- Sitting reminders: after hours without a break (`alarm sitting 3h ...`), optionally repeating.
- Gentle reminders at a clock time: the strip instead of the alarm screen.
- `hencall care`: a ready-made set for lips, skin, bedtime and long sittings.
- At least 10 minutes between two different reminder strips (`calm_minutes`).
- Reminder counts are saved to disk now and then, so a reboot does not lose them.

## 0.1.0

First public release.

- Alarms and timers from the terminal: once, daily, chosen weekdays, monthly or on specific dates.
- Reminders that count only the time you are using the PC, on a strip that never blocks the screen.
- Alarm screen with Snooze and Stop; alarms due together share it.
- Noctalia plugin with a bar button, countdown and panel.
- Built-in alarm screen and reminder strip for Hyprland and other layer-shell desktops without Noctalia.
- Installer that adds missing system packages after asking for your password.
