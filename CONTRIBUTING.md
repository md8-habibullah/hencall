# Contributing

Thank you for helping. Problems and ideas go to **Issues**, questions to **Discussions**.

## Run it from your checkout

```sh
./install.sh --link                          # the installed commands point at this folder
python3 -m unittest discover -s tests -t .   # no dependencies, no display needed (add lua5.4 to run the plugin's Luau tests too)
systemctl --user restart hencall            # after changing the service code
journalctl --user -u hencall -f             # what it is doing
```

Noctalia plugin changes need `noctalia msg plugins disable local/hencall` followed by `enable`. To try the
built-in windows on a Noctalia desktop, disable the plugin and run `hencall test`.

## How the code is laid out

Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) first. The rules that keep it small:

- The core (`schedule`, `reminders`, `engine`) touches nothing real, so it is tested with a fake clock.
- The service uses the Python standard library only. GTK is imported in `gtkui.py` and nowhere else.
- Front ends read `state.json` and send commands. They never edit alarms themselves.
- A reminder never blocks the screen or takes the keyboard.

## Pull requests

One change per pull request, with a test for any new behaviour in the core. Say what you tried on a real
desktop. Screenshots must show made-up data only.
