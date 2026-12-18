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
```

Most reminder apps follow the clock, so they fire while you are away and pile up when you come back. HenCall
counts the time you are really at the screen, and a reminder never takes your screen or your keyboard. Made for
Hyprland and Wayland, with or without the Noctalia shell.

- **Alarms** that repeat daily, on chosen weekdays, monthly or on dates: `alarm 6:30 Wake up --weekdays`.
- **Timers**, as many as you like, with pause, +1 min, cycles and one-tap presets. They keep their time across
  restarts and sleep.
- **A stopwatch with laps**, fastest and slowest marked, the last ten runs kept.
- **Reminders by screen time**: `alarm every 30m Look away` counts the time you *use* the PC. A break starts it over.
  They show as a slim strip you can click and type through, they wait for full-screen films and calls, and they
  are never two in a row. `hencall care` adds gentle ones for lips, skin, sitting and bedtime.
- **Many at once** share one alarm screen or one strip, each with its own **Snooze** and **Stop**.
- **A bar button and panel** (Noctalia) that show what is running and are told the moment something changes,
  instead of polling.
- **Light**: one small Python service, standard library only. No telemetry; nothing leaves your PC unless you
  run `hencall update`.

It needs Linux with `systemd --user`, an audio player (PipeWire, PulseAudio, ffmpeg or mpv) and `notify-send`.
What you see depends on your desktop:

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

## Install

```sh
git clone https://github.com/md8-habibullah/hencall.git
cd hencall
./install.sh --check    # optional: looks at your system and changes nothing
./install.sh
```

The installer checks your system before it changes anything. It stops on anything but Linux, when run as root,
or without Python 3.10 or newer. It asks before using `sudo` for a missing package, never replaces a `hencall` or
`alarm` command that is not its own, and skips what your system lacks (no systemd: you start the service
yourself; no Noctalia: no plugin). It writes only inside your home folder.

`hencall doctor` checks the result. `hencall update` fetches the newest version when you ask.
`./uninstall.sh` removes everything the installer made (`--purge` also your alarms).
Details, options, package names, Debian and Fedora notes: **[docs/INSTALL.md](docs/INSTALL.md)**.

## Everyday use

```sh
alarm 6:30pm Gym --weekdays            # an alarm
alarm 25m Tea                          # a timer
hencall timer start 25m Focus --cycles 4
hencall sw start                       # the stopwatch: lap, pause, reset
alarm every 1h Drink water             # a reminder after every hour at the screen
hencall list                           # what is set and what comes next
```

Every command, the reminder rules, timers, the stopwatch, what happens when an alarm rings, all settings and
the limits: **[docs/USAGE.md](docs/USAGE.md)**.

## Documentation

| | |
| --- | --- |
| [docs/INSTALL.md](docs/INSTALL.md) | Install, system checks, update, the Noctalia bar button, remove, where files go |
| [docs/USAGE.md](docs/USAGE.md) | Commands, reminders, timers, stopwatch, settings, questions, limits |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How it is built |
| [PRIVACY.md](PRIVACY.md) · [SECURITY.md](SECURITY.md) | What it reads and sends (nothing), how to report a problem |
| [CHANGELOG.md](CHANGELOG.md) · [CONTRIBUTING.md](CONTRIBUTING.md) | What changed, how to help |

## Development

```sh
python3 -m unittest discover -s tests -t .   # 437 tests, no dependencies, a few seconds
./install.sh --link                          # run from this checkout
```

## Licence

[MIT](LICENSE). Made by [MD. Habibullah Sharif](https://github.com/md8-habibullah).
