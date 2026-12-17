"""The windows of the built-in popup and reminder strip (GTK 4 + gtk4-layer-shell).

Run as `hencall ui`. The daemon starts it when something has to be shown and no Noctalia plugin is there,
and it quits again as soon as nothing is left. Like the plugin it only reads state.json and sends commands.

Three kinds of window, all on the overlay layer (above full-screen windows), none takes the keyboard:
  * the alarm screen: dims everything and blocks it, with the card in the middle;
  * the reminder dim: paint only, every click goes through to your windows;
  * the reminder strip: only as big as the card, under the bar.
"""

from __future__ import annotations

import fcntl
import json
import os
import sys
import time
from ctypes import CDLL
from string import Template

CDLL("libgtk4-layer-shell.so.0")  # has to be loaded before GTK

import cairo  # noqa: E402
import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
gi.require_foreign("cairo")
from gi.repository import Gdk, GLib, Gtk, Gtk4LayerShell as LayerShell  # noqa: E402

from . import daemon, paths, popups  # noqa: E402
from .effects import FRONTEND_FRESH_SECONDS  # noqa: E402

TICK_MS = 200
LINGER = 1.0  # quit once there has been nothing to show for this long
SCROLL_AFTER = 6  # more alarms than this scroll inside the card

TALL = 72  # the tallest Done gets beside a long list

CSS = Template("""
window.hen { background: none; }
window.hen.ringdim { background-color: rgba(0, 0, 0, $ring_dim); }
window.hen.veil { background-color: rgba(0, 0, 0, $strip_dim); }
.card { color: #e3e6ea; border: 1px solid rgba(227, 230, 234, 0.24); }
.card.ring { background-color: rgba(30, 32, 35, $popup_alpha); border-radius: 26px; }
.card.strip { background-color: rgba(30, 32, 35, $strip_alpha); border-radius: 22px; }
.sheen { background-color: rgba(227, 230, 234, 0.08); padding: 16px 34px; }
.body { padding: 26px 34px; }
.striprow { padding: 11px 16px; }
.title { font-size: 19px; color: #a9b0b8; }
.bigtime, .rowtime, .secs { font-family: "JetBrainsMono Nerd Font", monospace; font-weight: bold; color: #a9c7ea; }
.bigtime { font-size: 92px; }
.bigword { font-size: 60px; font-weight: bold; color: #a9c7ea; }
.rowtime { font-size: 28px; }
.secs { font-size: 12px; }
.name, .item { font-size: 15px; }
.hint { font-size: 12px; color: #a9b0b8; }
.row { padding: 12px; border-radius: 14px; background-color: rgba(227, 230, 234, 0.08);
       border: 1px solid rgba(227, 230, 234, 0.14); }
.dot { min-width: 7px; min-height: 7px; border-radius: 4px; background-color: #a9c7ea; }
.card button { background-image: none; box-shadow: none; text-shadow: none; min-height: 0; padding: 8px 14px;
               border-radius: 7px; border: 1px solid rgba(227, 230, 234, 0.18);
               background-color: rgba(0, 0, 0, 0.28); color: #e3e6ea; font-weight: normal; }
.card button:hover { background-color: rgba(227, 230, 234, 0.14); }
.card button.soft { background-color: #c3cad2; color: #15202b; }
.card button.primary { background-color: #a9c7ea; color: #10202e; border-color: #a9c7ea; font-weight: bold; }
.card button.soft:hover, .card button.primary:hover { background-color: #d5e4f6; }
.card button.big { padding: 12px 18px; }
.card progressbar trough { min-height: 4px; border: none; box-shadow: none; border-radius: 2px;
                           background-color: rgba(227, 230, 234, 0.10); }
.card progressbar progress { min-height: 4px; border: none; box-shadow: none; border-radius: 2px;
                             background-color: #a9c7ea; }
.card.strip progressbar trough, .card.strip progressbar progress { min-height: 3px; border-radius: 0; }
""")


def _more_text(item: dict) -> str:
    """The second button of the alarm screen: Snooze for an alarm, more time for a timer that ended."""
    n = item["snooze_minutes"]
    return f"+{n} min" if item.get("kind") == "timer" else f"Snooze {n} min"


def box(*children, vertical=False, spacing=0, classes=()):
    widget = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
                     spacing=spacing)
    for name in classes:
        widget.add_css_class(name)
    for child in children:
        widget.append(child)
    return widget


def label(text, name, *, left=False, wrap=0, grow=False):
    widget = Gtk.Label(label=text)
    widget.add_css_class(name)
    if left:
        widget.set_xalign(0)
    if wrap:
        widget.set_wrap(True)
        widget.set_max_width_chars(wrap)
    if grow:
        widget.set_hexpand(True)
    return widget


def button(text, on_click, *classes):
    widget = Gtk.Button(label=text)
    for name in classes:
        widget.add_css_class(name)
    widget.set_valign(Gtk.Align.CENTER)
    widget.connect("clicked", lambda *_: on_click())
    return widget


def card(*children, kind, width=-1):
    widget = box(*children, vertical=True, classes=("card", kind))
    widget.set_overflow(Gtk.Overflow.HIDDEN)  # keep the header and the bar inside the round corners
    widget.set_size_request(width, -1)
    widget.set_halign(Gtk.Align.CENTER)
    widget.set_valign(Gtk.Align.CENTER)
    return widget


def layer_window(monitor, namespace, edges=(), exclusive=0, top=0):
    window = Gtk.Window()
    window.set_decorated(False)
    LayerShell.init_for_window(window)
    LayerShell.set_namespace(window, namespace)
    LayerShell.set_layer(window, LayerShell.Layer.OVERLAY)
    LayerShell.set_monitor(window, monitor)
    LayerShell.set_keyboard_mode(window, LayerShell.KeyboardMode.NONE)
    for edge in edges:
        LayerShell.set_anchor(window, edge, True)
    LayerShell.set_exclusive_zone(window, exclusive)
    LayerShell.set_margin(window, LayerShell.Edge.TOP, top)
    window.add_css_class("hen")
    return window


def pass_clicks(window):
    """Give the window an empty input region: the pointer goes straight to whatever lies behind."""
    def mapped(*_):
        surface = window.get_surface()
        surface.set_input_region(cairo.Region())
        surface.connect("layout", lambda s, *_a: s.set_input_region(cairo.Region()))
    window.connect("map", mapped)


EVERY_EDGE = (LayerShell.Edge.TOP, LayerShell.Edge.BOTTOM, LayerShell.Edge.LEFT, LayerShell.Edge.RIGHT)


class Ui:
    def __init__(self, loop):
        self.loop = loop
        self.windows: list = []
        self.countdowns: list = []  # (kind, progress bar, label)
        self.provider = None
        self.key = None
        self.empty_since: float | None = None

    # -- what to show -----------------------------------------------------
    def tick(self) -> bool:
        now = time.time()
        state = read_state()
        if state is None or not os.path.exists(f"/proc/{state.get('pid')}") or plugin_alive():
            return self.quit()
        ring, nudge = popups.to_show(state)
        if ring is None and nudge is None:
            self.clear()
            if self.empty_since is None:
                self.empty_since = now
            return self.quit() if now - self.empty_since >= LINGER else True
        self.empty_since = None
        glass = state.get("settings", {}).get("glass", "clear")
        screens = tuple(monitor.get_connector() for monitor in monitors())
        key = (popups.layout_key(ring, nudge, glass), screens)  # a monitor plugged in gets its windows too
        if key != self.key:  # rebuilding on every tick would swallow clicks
            self.build(ring, nudge, glass)
            self.key = key
        self.count_down(ring, nudge, now)
        return True

    def quit(self) -> bool:
        self.clear()
        self.loop.quit()
        return False

    def send(self, command, **args) -> None:
        try:
            daemon.request(command, **args)
        except ConnectionError as err:
            print(f"hencall ui: {err}", file=sys.stderr, flush=True)
        GLib.idle_add(lambda: self.tick() and False)  # show the answer at once

    def count_down(self, ring, nudge, now) -> None:
        for kind, bar, text in self.countdowns:
            if kind == "ring" and ring:
                seconds, share = popups.time_left(ring["deadline"], ring["ring_seconds"], now)
                text.set_text(popups.ring_hint(ring, seconds))
            elif kind == "strip" and nudge:
                seconds, share = popups.time_left(nudge["deadline"], nudge["seconds"], now)
                text.set_text(f"{seconds} s")
            else:
                continue
            bar.set_fraction(share)

    # -- the windows --------------------------------------------------------
    def clear(self) -> None:
        for window in self.windows:
            window.destroy()
        self.windows, self.countdowns, self.key = [], [], None
        if self.provider is not None:
            Gtk.StyleContext.remove_provider_for_display(Gdk.Display.get_default(), self.provider)
            self.provider = None

    def build(self, ring, nudge, glass) -> None:
        self.clear()
        display = Gdk.Display.get_default()
        css = CSS.substitute(
            ring_dim=f"{float((ring or {}).get('dim_level', 0.7)):.2f}",
            strip_dim=f"{float((nudge or {}).get('dim_level', 0.4)):.2f}",
            popup_alpha=popups.BODY_ALPHA["popup"].get(glass, 0.91),
            strip_alpha=popups.BODY_ALPHA["strip"].get(glass, 0.96))
        self.provider = Gtk.CssProvider()
        if hasattr(self.provider, "load_from_string"):  # GTK 4.12 and newer
            self.provider.load_from_string(css)
        else:
            self.provider.load_from_data(css.encode())
        Gtk.StyleContext.add_provider_for_display(display, self.provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        for monitor in monitors():
            if ring:
                self.windows.append(self.ring_window(monitor, ring))
            if nudge:
                if nudge.get("dim"):  # first, so the strip lies on top of it
                    veil = layer_window(monitor, "hencall-veil", EVERY_EDGE, exclusive=-1)
                    veil.add_css_class("veil")
                    pass_clicks(veil)
                    self.windows.append(veil)
                self.windows.append(self.strip_window(monitor, nudge))
        for window in self.windows:
            window.present()

    def ring_window(self, monitor, ring):
        items = ring["items"]
        many = bool(ring.get("many"))
        if many:
            title = f"{len(items)} alarms" if len(items) > 1 else "1 alarm left"
            rows = box(vertical=True, spacing=8)
            for item in items:
                rows.append(box(
                    label(item["time"], "rowtime"),
                    label(item["title"], "name", left=True, wrap=22, grow=True),
                    button(_more_text(item), lambda i=item["id"]: self.send("snooze", id=i)),
                    button("Stop", lambda i=item["id"]: self.send("stop", id=i), "soft"),
                    spacing=16, classes=("row",)))
            middle = rows
            if len(items) > SCROLL_AFTER:
                middle = Gtk.ScrolledWindow()
                middle.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
                middle.set_min_content_height(450)  # six rows and a peek of the seventh
                middle.set_child(rows)
        else:
            title = items[0]["title"]
            middle = label("Time's up", "bigword") if items[0].get("kind") == "timer" else label(items[0]["time"], "bigtime")
        bar, hint = Gtk.ProgressBar(), label("", "hint")
        self.countdowns.append(("ring", bar, hint))
        snooze = button("Snooze all" if many else _more_text(items[0]), lambda: self.send("snooze"), "soft", "big")
        stop = button("Stop all" if many else "Stop", lambda: self.send("stop"), "primary", "big")
        actions = box(snooze, stop, spacing=12)
        actions.set_homogeneous(True)
        for widget in (snooze, stop):
            widget.set_hexpand(True)
        content = card(box(label(title, "title", wrap=30, grow=True), classes=("sheen",)),
                       box(middle, box(bar, hint, vertical=True, spacing=10), actions,
                           vertical=True, spacing=22, classes=("body",)),
                       kind="ring", width=620 if many else 440)
        if ring.get("dim"):
            window = layer_window(monitor, "hencall-popup", EVERY_EDGE, exclusive=-1)
            window.add_css_class("ringdim")
        else:
            window = layer_window(monitor, "hencall-popup")
        window.set_child(content)
        return window

    def strip_window(self, monitor, nudge):
        first = nudge["items"][0]["id"]  # naming it means a click can never stop an alarm that just took over
        lines = box(vertical=True, spacing=5)
        lines.set_size_request(230, -1)
        for item in nudge["items"]:
            dot = box(classes=("dot",))
            dot.set_valign(Gtk.Align.CENTER)
            lines.append(box(dot, label(item["label"], "item", left=True, wrap=46), spacing=10))
        note = popups.strip_note(nudge)
        seconds = label("", "secs")
        lines.append(box(label(note if note == "closes in" else note + " ·", "hint"), seconds, spacing=8))
        several = len(nudge["items"]) > 1  # then the buttons stack beside the list
        snooze = box(label("Snooze", "hint"), spacing=6)
        for minutes in popups.snooze_choices(nudge.get("snooze_minutes", 1)):
            snooze.append(button(f"{minutes}m", lambda m=minutes: self.send("snooze", minutes=m, id=first)))
        done = button("Done", lambda: self.send("stop", id=first), "primary")
        bar = Gtk.ProgressBar()
        self.countdowns.append(("strip", bar, seconds))
        if several:
            rail = box(done, snooze, vertical=True, spacing=6)
            if len(nudge["items"]) > 3:  # a long list: Done stops growing and the buttons sit in the middle
                done.set_size_request(-1, TALL)
                rail.set_valign(Gtk.Align.CENTER)
            else:
                done.set_valign(Gtk.Align.FILL)
                done.set_vexpand(True)
            actions = [rail]
        else:
            actions = [snooze, done]
        window = layer_window(monitor, "hencall-nudge", (LayerShell.Edge.TOP,), top=8)
        window.set_child(card(box(lines, *actions, spacing=20 if several else 16, classes=("striprow",)), bar,
                              kind="strip"))
        return window


def monitors() -> list:
    found = Gdk.Display.get_default().get_monitors()
    return [found.get_item(index) for index in range(found.get_n_items())]


def read_state() -> dict | None:
    try:
        return json.loads(paths.state_path().read_text())
    except (OSError, ValueError):
        return None


def plugin_alive() -> bool:
    try:
        return time.time() - paths.frontend_path().stat().st_mtime < FRONTEND_FRESH_SECONDS
    except OSError:
        return False


def only_one():
    """A lock, so there is never a second set of windows. None if another process holds it."""
    paths.ensure_runtime_dir()
    handle = open(paths.runtime_dir() / "ui.lock", "w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def main(check: bool = False) -> int:
    if not Gtk.init_check() or not LayerShell.is_supported():
        print("hencall: this desktop cannot show layer-shell windows", file=sys.stderr)
        return 3
    if check:
        return 0
    lock = only_one()
    if lock is None:
        return 0
    ui = Ui(GLib.MainLoop())
    if ui.tick():
        GLib.timeout_add(TICK_MS, ui.tick)
        ui.loop.run()
    lock.close()
    return 0
