# Privacy

HenCall collects nothing and sends nothing. It makes no network connection of its own: no telemetry, no
automatic update check, no account.

The one exception is a command you type yourself. `hencall update` (and `hencall update --check`) runs `git` in
the folder you installed from and asks GitHub for the newest version, so GitHub sees an ordinary `git fetch` from
your IP address, like any clone. Nothing about you or your alarms is sent. If you add the optional weekly timer
from docs/INSTALL.md, that command runs once a week; without it, nothing ever runs it but you.

## What it looks at, to know whether you are at the screen

| Question | Asked of | What is learned |
| --- | --- | --- |
| Has there been input lately? | the compositor (`ext-idle-notify-v1`) | only idle or not: never which keys, or where the pointer is |
| Is the screen locked? | `loginctl` | yes or no |
| Are the monitors off? | `hyprctl` | yes or no |
| Is the focused window full screen? | `hyprctl` | only that; nothing about the window is kept |

## What it stores, all on your PC

| What | Where |
| --- | --- |
| Your alarms and settings | `~/.config/hencall/` (readable by you alone) |
| Live state and how long each reminder has counted | `$XDG_RUNTIME_DIR/hencall/` (in memory, gone after a reboot) |
| A copy of those counts, and how far each set of ready-made sentences has got (numbers and times, none of your text), so a reboot does not lose them | `~/.local/state/hencall/` (readable by you alone) |
| Log lines about alarms that rang, including their labels | your system journal |

`./uninstall.sh` removes the program, the service and the live state; add `--purge` to remove your alarms, your settings and the saved counts too. The system journal is cleared by
your system's own rules.

`install.sh` may run your distribution's package manager, which downloads packages, if something is missing.
