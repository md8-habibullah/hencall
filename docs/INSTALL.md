# Install, update and remove

[Back to the README](../README.md) · [Using HenCall](USAGE.md)

## Install

### Is my system fine?

```sh
./install.sh --check
```

It prints what it found and changes nothing: Linux or not, normal user or root, Python version, whether
`systemd --user` works, whether you are in a Wayland session, whether Noctalia is there, and which system
packages (if any) would be offered. The real install does the same look first and stops before it changes
anything when it cannot go on:

| Situation | What the installer does |
| --- | --- |
| Not Linux (macOS, BSD) | Says so and stops. Nothing is installed. |
| Run as root or with `sudo` | Asks you to run it as your own user, and stops. |
| Python missing | Offers to install it (pacman, apt, dnf) and asks first; otherwise stops. |
| Python older than 3.10 | Says so and stops. |
| A `hencall` command that is not HenCall's | Stops, and does not touch it. |
| An `alarm` command that is not HenCall's | Leaves yours alone; use `hencall add` instead of `alarm`. |
| No `systemd --user` (some containers, other init systems) | Skips the service. Start it yourself with `hencall daemon`. |
| No Noctalia | Skips the plugin. The commands and, with GTK 4, the built-in popups work. |
| No Wayland session | Installs; alarms, timers and notifications work, the popups need Wayland. |
| A missing system package | Shows the command and asks first. Never runs `sudo` without a terminal. |

Everything HenCall writes is under your home folder (`~/.local`, `~/.config`), apart from the packages you
agreed to. No config file of yours is edited: the installer only prints the lines to add to the Noctalia
config. The one thing it asks of Noctalia is its own command, `noctalia msg plugins enable local/hencall`.

### Install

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

**Missing system packages are offered, never forced.** The installer first looks for what it needs. If something
is missing it shows the exact command and asks `[Y/n]`; on yes it runs it with `sudo` and you type your password.
With nothing missing it never asks. Without a terminal to answer in, it only prints the command.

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
| `--check` | Only look: is this system fine for HenCall? Changes nothing. |
| `--link` | Link to this checkout instead of copying (edits apply at once; for development). |
| `--no-service` | Do not create or start the systemd service. Run `hencall daemon` yourself. |
| `--no-noctalia` | Skip the Noctalia plugin. |
| `--no-deps` | Never install system packages, so never ask for a password. |

Check the result with `hencall doctor`. To remove it again, see [Remove it](#remove-it).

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
no bar button or panel: set things up with the commands in [USAGE.md](USAGE.md), and try them with `hencall test`.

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

## Remove it

```sh
./uninstall.sh            # the program, the service, the Noctalia plugin, the two commands
./uninstall.sh --purge    # the same, and your alarms, timers, settings and saved counts
```

It stops and disables the service, deletes the unit files (including `hencall-update.service` and
`hencall-update.timer` if you added the weekly update), turns the plugin off, deletes the plugin, the program and
the live state in `$XDG_RUNTIME_DIR/hencall`, and removes `hencall` and `alarm` from `~/.local/bin`, but only if
they are HenCall's. Without `--purge` your alarms stay, so a later install finds them again. It is safe to run
twice, or when HenCall was never installed. What it leaves, on purpose: the system packages the installer added
(remove them with your package manager if nothing else uses them), the `[widget.alarm]` block you put into the
Noctalia config (delete it and `"alarm"` from the bar list), and the old log lines in the system journal. If you
started `hencall daemon` by hand, stop it with Ctrl-C.

## What goes where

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
