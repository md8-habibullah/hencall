# Privacy

HenCall collects nothing and sends nothing. It makes no network connection: no telemetry, no update check, no
account.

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

`./uninstall.sh --purge` removes the program, your alarms, your settings and the saved counts. The system journal is cleared by
your system's own rules.

`install.sh` may run your distribution's package manager, which downloads packages, if something is missing.
