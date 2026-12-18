"""The `hencall` command (and its short form `alarm`)."""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import time
from dataclasses import replace
from datetime import datetime

from . import __version__, clocks, daemon, effects, fmt, paths
from .care import BEDTIME, BEDTIME_LABEL, care_set
from .idle import IdleWatcher
from .model import Alarm, describe, span_text
from .schedule import next_fire, resolve_once_date
from .store import DEFAULT_SETTINGS, ClockStore, Store, normalize_settings
from .timeparse import (parse_clock, parse_dates, parse_days, parse_interval, parse_month_day, parse_span,
                        parse_when)

SUBCOMMANDS = {"add", "edit", "list", "ls", "rm", "remove", "on", "off", "next", "stop", "snooze",
               "test", "settings", "status", "presence", "doctor", "daemon", "ui", "version", "care",
               "timer", "timers", "stopwatch", "sw", "update"}


class UserError(Exception):
    """A problem to show to the user as one plain line (no traceback)."""


# ---------------------------------------------------------------------------
# argument parsing
# ---------------------------------------------------------------------------
def _add_schedule_flags(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group("repeat (default: ring once, at the next time the clock shows it)")
    g.add_argument("--daily", action="store_true", help="every day")
    g.add_argument("--weekdays", action="store_true", help="Monday to Friday")
    g.add_argument("--weekends", action="store_true", help="Saturday and Sunday")
    g.add_argument("--days", metavar="DAYS", help="chosen weekdays: mon,wed,fri or mon-fri")
    g.add_argument("--monthly", metavar="DAY", help="day of the month, 1-31 or 'last'")
    g.add_argument("--date", metavar="DATES", help="specific date(s): 2026-12-25 or 2026-12-25,2027-01-01, today, tomorrow")
    g.add_argument("--repeat", choices=("once", "daily", "weekly", "monthly", "dates"),
                   help="set the repeat kind explicitly (the flags above imply it)")
    g.add_argument("--every", metavar="GAP",
                   help="make it a reminder, shown after this much time at the PC: 30m, 1h, 2h, 1h30m. Used from "
                        "the clock time to --until (default 23:59); combine with --weekdays, --weekends or --days")
    g.add_argument("--until", metavar="TIME",
                   help="with --every: stop reminding after this time, like 18:00 ('off' = any hour)")
    g.add_argument("--sitting", action=argparse.BooleanOptionalAction, default=None,
                   help="with --every: count the time since your last break, and come at that mark")
    g.add_argument("--then", metavar="GAP", help="with --sitting: and again after each GAP more ('off' = only once)")


def _add_option_flags(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group("what happens when it rings (default: the settings in `hencall settings`)")
    for name, text in (("sound", "play the alarm sound"), ("notify", "show a notification"),
                       ("popup", "show it on screen: the alarm popup, or the reminder strip"),
                       ("dim", "dim the screen behind it (for reminders: lightly, without blocking)")):
        g.add_argument(f"--{name}", action=argparse.BooleanOptionalAction, default=None, help=text)
    g.add_argument("--gentle", action=argparse.BooleanOptionalAction, default=None,
                   help="a soft reminder. With --every: waits to join another one and keeps its count over short "
                        "breaks. With a clock time: shown on the strip instead of ringing")
    g.add_argument("--skip-if-away", action=argparse.BooleanOptionalAction, default=None,
                   help="alarms only: do not ring while the screen is locked or off, or the PC slept "
                        "(reminders always wait while you are away)")
    g.add_argument("--snooze", type=int, metavar="MIN", help="snooze length in minutes (0 = use the default)")
    g.add_argument("--sound-file", metavar="PATH", help="play this sound file ('' = use the default sound)")


def _add_clock_parsers(sub) -> None:
    """`hencall timer ...` and `hencall stopwatch ...`."""
    tm = sub.add_parser("timer", aliases=["timers"], help="timers: several at once; pause, add time, repeat",
                        description="Count down from a length of time: 25m, 1h30m, 90s, 5:00, 1:30:00 or a bare 10 "
                                    "(minutes). Any number can run side by side. No action: list them.")
    tm.set_defaults(timer_cmd=None)
    t = tm.add_subparsers(dest="timer_cmd", metavar="action")
    st = t.add_parser("start", help="start a timer now")
    st.add_argument("span", metavar="TIME", help="how long: 25m, 1h30m, 90s, 5:00")
    st.add_argument("label", nargs="*", help="what it is for")
    st.add_argument("--label", dest="label_opt", metavar="TEXT", help="the label as one option (safe for scripts)")
    st.add_argument("--cycles", metavar="N", help="run N times in a row, ringing each time ('forever' = until deleted)")
    for name, text in (("sound", "play the alarm sound"), ("notify", "show a notification"),
                       ("popup", "show the popup"), ("dim", "dim the screen behind the popup")):
        st.add_argument(f"--{name}", action=argparse.BooleanOptionalAction, default=None, help=text)
    ls = t.add_parser("list", aliases=["ls"], help="show the timers")
    ls.add_argument("--json", action="store_true", help="machine-readable output")
    for name, text in (("pause", "pause timers (none named: every running one)"),
                       ("resume", "resume paused timers (none named: every paused one)"),
                       ("restart", "start timers over from their full length (none named: all)")):
        c = t.add_parser(name, help=text)
        c.add_argument("ids", type=int, nargs="*", metavar="ID")
    rm = t.add_parser("rm", aliases=["remove", "delete"], help="delete timers")
    rm.add_argument("ids", type=int, nargs="+", metavar="ID")
    for name, text in (("add", "add time to a timer"), ("sub", "take time off a timer")):
        c = t.add_parser(name, help=text)
        c.add_argument("id", type=int)
        c.add_argument("span", metavar="TIME", help="25m, 90s, 5:00")
    rn = t.add_parser("rename", help="change a timer's label")
    rn.add_argument("id", type=int)
    rn.add_argument("label", nargs="+")
    pr = t.add_parser("preset", aliases=["presets"], help="one-tap timers for the panel: list, add, rm")
    ps = pr.add_subparsers(dest="preset_cmd", metavar="action")
    pr.set_defaults(preset_cmd=None)
    pa = ps.add_parser("add", help="save a timer as a preset")
    pa.add_argument("span", metavar="TIME")
    pa.add_argument("label", nargs="*")
    pa.add_argument("--label", dest="label_opt", metavar="TEXT", help="the label as one option (safe for scripts)")
    pa.add_argument("--cycles", metavar="N")
    pd = ps.add_parser("rm", aliases=["remove"], help="delete a preset (its number from the list)")
    pd.add_argument("number", type=int)
    ps.add_parser("list", help="show the presets")

    sw = sub.add_parser("stopwatch", aliases=["sw"], help="stopwatch with laps",
                        description="One stopwatch that keeps counting if the service restarts. No action: show it.")
    sw.set_defaults(sw_cmd=None)
    w = sw.add_subparsers(dest="sw_cmd", metavar="action")
    for name, text in (("start", "start, or carry on after a pause"), ("pause", "pause"),
                       ("resume", "carry on after a pause"), ("toggle", "start or pause (for a key binding)"),
                       ("lap", "mark a lap"), ("reset", "stop and clear (a run is kept in the history)")):
        c = w.add_parser(name, help=text)
        c.add_argument("--at", type=float, help=argparse.SUPPRESS)  # the moment a button was pressed, epoch seconds
    w.add_parser("status", help="show the stopwatch")
    lp = w.add_parser("laps", help="list the laps of this run")
    lp.add_argument("--csv", action="store_true")
    lp.add_argument("--json", action="store_true")
    lp.add_argument("--copy", action="store_true", help="put the laps on the clipboard (tab separated, for a sheet)")
    hi = w.add_parser("history", help="the last runs that were reset")
    hi.add_argument("--json", action="store_true")
    w.add_parser("clear-history", help="forget the past runs")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="hencall", description="Alarms, timers and break reminders for the Linux desktop.",
        epilog="Examples:  alarm 25m Tea  |  alarm 6:30 Wake up --weekdays  |  alarm every 30m Look away  |  "
               "hencall care  |  hencall list")
    p.add_argument("--version", action="version", version=f"hencall {__version__}")
    sub = p.add_subparsers(dest="cmd", metavar="command")

    a = sub.add_parser("add", help="add an alarm (clock time) or a timer (duration like 25m)",
                       description="WHEN is a clock time (06:30, 6:30pm, 6am) or a duration (25m, 1h30m, 90s). "
                                   "For a reminder, write: every 30m Look away  (after 30 minutes of using the "
                                   "PC), or: 9:00 Drink water --every 1h --until 18:00  (only between those hours). "
                                   "Or: sitting 3h Rest  (after 3 hours without a break).")
    a.add_argument("when", metavar="WHEN",
                   help="a clock time, a duration, or 'every' / 'sitting' followed by a gap: alarm every 30m Look away")
    a.add_argument("label", nargs="*", help="what the alarm is for")
    a.add_argument("--label", dest="label_opt", metavar="TEXT", help="the label as one option (safe for scripts)")
    _add_schedule_flags(a)
    _add_option_flags(a)

    e = sub.add_parser("edit", help="change an alarm")
    e.add_argument("id", type=int)
    e.add_argument("--time", metavar="TIME", help="new clock time")
    e.add_argument("--label", metavar="TEXT")
    _add_schedule_flags(e)
    _add_option_flags(e)

    ls = sub.add_parser("list", aliases=["ls"], help="show alarms and reminders")
    ls.add_argument("--json", action="store_true", help="machine-readable output")

    rm = sub.add_parser("rm", aliases=["remove"], help="delete alarms")
    rm.add_argument("ids", type=int, nargs="+", metavar="ID")
    for name, text in (("on", "switch alarms on"), ("off", "switch alarms off")):
        c = sub.add_parser(name, help=text)
        c.add_argument("ids", type=int, nargs="+", metavar="ID")

    c = sub.add_parser("care", help="add gentle self-care reminders: lips, skin, bedtime, long sittings")
    c.add_argument("--bedtime", metavar="TIME",
                   help=f"when the before-sleep one comes (default {BEDTIME}; 'off' = leave it out)")
    c.add_argument("--remove", action="store_true", help="delete the ones this command added")

    _add_clock_parsers(sub)

    sub.add_parser("next", help="print the next alarm (for scripts and status bars)")
    st = sub.add_parser("stop", help="stop what is ringing, or close the reminder strip")
    st.add_argument("id", type=int, nargs="?", help="only this one, when several alarms ring (default: all)")
    sn = sub.add_parser("snooze", help="snooze what is ringing, or the reminder strip")
    sn.add_argument("minutes", type=int, nargs="?",
                    help="default: the alarm's snooze length (1 minute for reminders)")
    sn.add_argument("--id", type=int, help="only this alarm, when several ring")
    t = sub.add_parser("test", help="ring a test alarm now, or show reminders now")
    t.add_argument("ids", type=int, nargs="*", metavar="ID",
                   help="use these alarms' own settings; several ids are shown together")

    s = sub.add_parser("settings", help="show or change settings",
                       description="No arguments: show all. KEY: show one. KEY VALUE: change it. "
                                   "Nested keys use a dot: defaults.sound")
    s.add_argument("key", nargs="?")
    s.add_argument("value", nargs="?")
    s.add_argument("--json", action="store_true")
    s.add_argument("--reset", action="store_true", help="restore every setting to its default")

    sub.add_parser("status", help="is the background service running, and what is it doing")
    sub.add_parser("presence", help="are you at the PC, and for how long?")
    sub.add_parser("doctor", help="check that everything HenCall needs is in place")
    sub.add_parser("daemon", help="run the background service in the foreground")
    s = sub.add_parser("ui", help="draw the built-in popup and strip (the service starts this by itself)")
    s.add_argument("--check", action="store_true", help="only say whether it can run here (exit status)")
    u = sub.add_parser("update", help="get the latest HenCall from GitHub (only when you run this)")
    u.add_argument("--check", action="store_true", help="only say whether there is a newer version")
    sub.add_parser("version", help="print the version")
    return p


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _notify_daemon(cancel_snooze: list[int] | None = None) -> list[int]:
    """Tell a running daemon to re-read the files. Silent if there is none.
    Returns the ids whose pending snooze the daemon cancelled."""
    try:
        reply = daemon.request("reload", timeout=1.0, cancel=cancel_snooze or [])
    except ConnectionError:
        return []
    return [int(i) for i in reply.get("cancelled", [])]


def _need_daemon(cmd: str, **args) -> dict:
    try:
        reply = daemon.request(cmd, **args)
    except ConnectionError:
        raise UserError("The background service is not running. Start it with: "
                        "systemctl --user start hencall") from None
    if not reply.get("ok"):
        raise UserError(reply.get("error", "the service refused the command"))
    return reply


def _parse_cycles(text: str | None) -> int:
    """'3' -> 3; 'forever' (or 0) -> 0, which means no end."""
    if text is None:
        return 1
    t = text.strip().lower()
    if t in ("forever", "always", "inf", "infinite", "endless", "0"):
        return 0
    if not t.isdigit() or not 1 <= int(t) <= clocks.MAX_CYCLES:
        raise UserError(f"Cycles are 1 to {clocks.MAX_CYCLES}, or 'forever'.")
    return int(t)


def _span(text: str) -> int:
    try:
        return parse_span(text)
    except ValueError as err:
        raise UserError(str(err)) from None


def _add_timer(args: argparse.Namespace, seconds: int, label: str) -> int:
    """`alarm 25m Tea`: a timer, started by the service."""
    if any((args.daily, args.weekdays, args.weekends, args.days, args.monthly, args.date,
            args.every, args.until, args.sitting, args.then)) or args.repeat not in (None, "once"):
        raise UserError("A timer rings once. Give a clock time (like 06:30) to repeat it, "
                        "or use: hencall timer start 25m --cycles 4")
    if args.gentle:
        raise UserError("A timer rings. 'Gentle' is for reminders and clock times.")
    own = [name for name, on in (("--skip-if-away", args.skip_if_away is not None),
                                 ("--snooze", args.snooze is not None), ("--sound-file", args.sound_file is not None)) if on]
    if own:
        raise UserError(f"{' '.join(own)} is for alarms. A timer has the settings 'sound', 'notify', 'popup' and 'dim'.")
    return _start_timer(seconds, label, 1, args)


def _start_timer(seconds: int, label: str, cycles: int, args: argparse.Namespace) -> int:
    reply = _need_daemon("timer", op="start", seconds=seconds, label=label, cycles=cycles,
                         **{k: getattr(args, k) for k in ("sound", "notify", "popup", "dim")})
    t = reply["timer"]
    more = "" if cycles == 1 else f", {cycles} times" if cycles else ", until you delete it"
    print(f"Timer {t['id']} set: {t['title']}, ends {fmt.when(t['ends_at'], time.time())} "
          f"(in {fmt.delta(t['left'])}){more}")
    return 0


def _interval_fields(args: argparse.Namespace, current: Alarm | None, until_default: str) -> dict:
    """The schedule fields of an interval alarm ('every 30m'), or {} when the flags do not ask for one."""
    cur = current if current is not None and current.repeat == "every" else None
    day_flag = args.weekdays or args.weekends or args.days
    own_flag = args.sitting is not None or args.then is not None
    if args.every is None and args.until is None and not (cur and (day_flag or own_flag)):
        if args.sitting or args.then is not None:
            raise UserError("--sitting goes with --every, for example: alarm sitting 3h Rest")
        return {}
    if args.every is None and cur is None:
        raise UserError("--until goes with --every, for example: alarm 9:00 Water --every 1h --until 18:00")
    clash = [n for n, on in (("--daily", args.daily or args.repeat == "daily"), ("--monthly", args.monthly),
                             ("--date", args.date), ("--repeat", args.repeat)) if on]
    if clash:
        raise UserError(f"--every cannot be combined with {' '.join(clash)}. "
                        "Limit it to some days with --weekdays, --weekends or --days.")
    try:
        minutes = parse_interval(args.every) if args.every is not None else cur.every_minutes  # type: ignore[union-attr]
    except ValueError as err:
        raise UserError(str(err)) from None
    sitting = args.sitting if args.sitting is not None else bool(cur and cur.sitting)
    then = cur.then_minutes if cur and sitting else 0
    if args.then is not None:
        off = args.then.strip().lower() in ("", "0", "off", "none", "no")
        if not off and not sitting:
            raise UserError("--then is for a sitting reminder, for example: alarm sitting 6h Stop --then 1h")
        try:
            then = 0 if off else parse_interval(args.then)
        except ValueError as err:
            raise UserError(str(err)) from None
    if args.until is not None:
        until = "" if args.until.strip().lower() in ("", "off", "none", "no") else parse_clock(args.until)
    else:
        until = cur.until if cur else until_default
    if args.weekdays:
        days = parse_days("weekdays")
    elif args.weekends:
        days = parse_days("weekends")
    elif args.days:
        days = parse_days(args.days)
    else:
        days = list(cur.days) if cur else []
    return {"repeat": "every", "every_minutes": minutes, "until": until, "days": days, "month_day": 0, "dates": [],
            "sitting": sitting, "then_minutes": then}


def _schedule_from_flags(args: argparse.Namespace, time_str: str, now: datetime,
                         current: Alarm | None = None, until_default: str = "") -> dict:
    """Turn the repeat flags into the schedule fields of an Alarm.

    Returns {} when no flag was given and `current` should stay as it is.
    """
    interval = _interval_fields(args, current, until_default)
    if interval:
        return interval
    picked = [name for name, on in (("--daily", args.daily or args.repeat == "daily"),
                                    ("--weekdays", args.weekdays), ("--weekends", args.weekends),
                                    ("--days", args.days), ("--monthly", args.monthly),
                                    ("--date", args.date)) if on]
    if len(picked) > 1:
        raise UserError(f"Choose one way to repeat, not several: {' '.join(picked)}.")
    blank: dict = {"days": [], "month_day": 0, "dates": [], "every_minutes": 0, "until": "",
                   "sitting": False, "then_minutes": 0}
    if picked == ["--daily"]:
        return {**blank, "repeat": "daily"}
    if args.weekdays:
        return {**blank, "repeat": "weekly", "days": parse_days("weekdays")}
    if args.weekends:
        return {**blank, "repeat": "weekly", "days": parse_days("weekends")}
    if args.days:
        return {**blank, "repeat": "weekly", "days": parse_days(args.days)}
    if args.monthly:
        return {**blank, "repeat": "monthly", "month_day": parse_month_day(args.monthly)}
    if args.date:
        dates = parse_dates(args.date, now.date())
        return {**blank, "repeat": "once" if len(dates) == 1 else "dates", "dates": dates}
    if args.repeat == "weekly":
        raise UserError("Weekly needs --days, for example --days mon,wed,fri.")
    if args.repeat == "monthly":
        raise UserError("Monthly needs --monthly DAY, for example --monthly 15.")
    if args.repeat in ("once", "dates"):
        dates = current.dates if current and current.dates else [resolve_once_date(time_str, now)]
        return {**blank, "repeat": args.repeat, "dates": dates[:1] if args.repeat == "once" else dates}
    if current is None:
        return {**blank, "repeat": "once", "dates": [resolve_once_date(time_str, now)]}
    return {}


def _apply_options(alarm: Alarm, args: argparse.Namespace) -> None:
    for name in ("sound", "notify", "popup", "dim"):
        value = getattr(args, name)
        if value is not None:
            setattr(alarm, name, value)
    if args.gentle is not None:
        alarm.gentle = args.gentle
    if args.skip_if_away is not None:
        alarm.skip_if_away = args.skip_if_away
    if args.snooze is not None:
        alarm.snooze_minutes = args.snooze
    if args.sound_file is not None:
        alarm.sound_file = args.sound_file


def _flags(a: Alarm) -> str:
    names = [n for n in ("sound", "notify", "popup", "dim") if getattr(a, n)]
    if a.skip_if_away and a.repeat != "every":
        names.append("only-here")
    return " ".join(names) or "silent"


def _row(a: Alarm, now: float, live: dict) -> tuple[str, ...]:
    nxt = next_fire(a, max(a.armed_from, a.last_fired))
    when = fmt.when(nxt, now) if nxt else ("done" if a.repeat in ("once", "dates") and a.last_fired else "off")
    if live.get("snoozed_until"):
        when = "Snoozed to " + datetime.fromtimestamp(live["snoozed_until"]).strftime("%H:%M")
    shown = a.time[:5] if not a.time[6:] else a.time
    return (str(a.id), shown, describe(a), when, a.label or "-", _flags(a), "" if a.enabled else "(off)")


def _reminder_row(a: Alarm, live: dict, present: bool) -> tuple[str, ...]:
    if not a.enabled:
        when = "off"
    elif "left" not in live:
        when = "service not running"
    elif not live.get("active"):
        when = "outside its days or hours"
    elif live.get("passed"):
        when = "after your next break"
    elif live.get("waiting"):
        when = "with the next one"
    elif not present:
        when = f"paused, {fmt.delta(live['left'])} left"
    else:
        when = f"in {fmt.delta(live['left'])}"
    every = span_text(a.every_minutes)
    if a.sitting:
        every = f"sitting {every}" + (f", +{span_text(a.then_minutes)}" if a.then_minutes else "")
    window = describe(replace(a, sitting=False, then_minutes=0, gentle=False)).partition(", ")[2]
    only = ", ".join(x for x in (window, "gentle" if a.gentle else "") if x)
    return (str(a.id), every, a.label or "-", when, only or "any time", _flags(a))


def _daemon_state() -> dict:
    try:
        return daemon.request("status", timeout=1.0).get("state") or {}
    except ConnectionError:
        return {}


def _print_table(rows: list[tuple[str, ...]], head: tuple[str, ...]) -> None:
    table = [head] + rows
    widths = [max(len(r[i]) for r in table) for i in range(len(head))]
    for r in table:
        print("  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip())


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------
def cmd_add(args: argparse.Namespace) -> int:
    now = datetime.now()
    words = list(args.label)
    # alarm every 30m Look away / alarm sitting 3h Rest: counts from now, all day
    start_now = args.when.lower() in ("every", "sitting")
    if start_now:
        if args.when.lower() == "sitting":
            args.sitting = True
        if not words:
            raise UserError("Say how often, for example: alarm every 30m Look away")
        if args.every is not None:
            raise UserError("Give the gap once: either 'alarm every 30m ...' or --every 30m.")
        args.every = words.pop(0)
        args.when = now.strftime("%H:%M:%S")
    kind, value = parse_when(args.when)
    label = (args.label_opt if args.label_opt is not None else " ".join(words)).strip()
    if kind == "duration":
        return _add_timer(args, int(value), label)
    store = Store()
    with store.transaction():
        d = store.settings["defaults"]
        time_str = str(value)
        alarm = Alarm(id=0, time=time_str, label=label)
        for k, v in _schedule_from_flags(args, time_str, now, until_default="" if start_now else "23:59").items():
            setattr(alarm, k, v)
        alarm.sound, alarm.notify, alarm.popup, alarm.dim = d["sound"], d["notify"], d["popup"], d["dim"]
        alarm.gentle = bool(args.gentle)
        if alarm.is_reminder():  # a nudge, not an alarm: no bell; its dim is light and blocks nothing (gentle: none)
            alarm.sound, alarm.dim = False, alarm.sitting or not alarm.gentle
        _apply_options(alarm, args)
        alarm.armed_from = time.time()
        alarm.validate()
        if alarm.repeat in ("once", "dates") and next_fire(alarm, alarm.armed_from) is None:
            raise UserError("That moment has already passed. Pick a later time or date.")
        store.add(alarm)
    _notify_daemon()
    if alarm.repeat == "every":
        print(f"Reminder {alarm.id} set: {alarm.label or '(no label)'}, {describe(alarm).lower()}, "
              "counting only the time you use the PC")
    else:
        nxt = next_fire(alarm, alarm.armed_from)
        what = "Timer" if alarm.timer else "Gentle reminder" if alarm.gentle else "Alarm"
        print(f"{what} {alarm.id} set: {alarm.label or '(no label)'}, {fmt.when(nxt, time.time())} "
              f"(in {fmt.delta(nxt - time.time())})"
              + (f", {describe(alarm).lower()}" if not alarm.timer and alarm.repeat != "once" else ""))
    if not daemon.is_running():
        print("Note: the background service is not running, so nothing will ring yet. "
              "Start it with: systemctl --user start hencall", file=sys.stderr)
    return 0


# ---------------------------------------------------------------------------
# timers and the stopwatch
# ---------------------------------------------------------------------------
def _saved_clocks() -> clocks.Clocks:
    """What is saved on disk (the service writes it after every change). Reading needs no running service."""
    store = ClockStore()
    book = store.load(set_aside=False)
    if store.problem:
        raise UserError(store.problem.replace("Set aside as", "Move it away:").replace("; starting with no timers.", "."))
    return book


def _cycle_text(t: dict) -> str:
    if t["cycles"] == 1:
        return "-"
    return f"{t['run']} of {t['cycles']}" if t["cycles"] else f"{t['run']}, no end"


def cmd_timer(args: argparse.Namespace) -> int:
    action = args.timer_cmd or "list"
    if action in ("list", "ls"):
        return _timer_list(args)
    if action == "start":
        label = (args.label_opt if args.label_opt is not None else " ".join(args.label)).strip()
        return _start_timer(_span(args.span), label, _parse_cycles(args.cycles), args)
    if action in ("pause", "resume", "restart"):
        reply = _need_daemon("timer", op=action, ids=args.ids or None)
        changed = reply["changed"]
        word = {"pause": "Paused", "resume": "Resumed", "restart": "Restarted"}[action]
        if changed:
            print(f"{word} timer{'s' if len(changed) > 1 else ''} {', '.join(map(str, changed))}.")
        else:
            print({"pause": "No timer was running.", "resume": "No timer was paused.",
                   "restart": "There is no timer."}[action] if not args.ids else
                  f"Nothing to do: timer {', '.join(map(str, args.ids))} is already {'paused' if action == 'pause' else 'running'}.")
        return 0
    if action in ("rm", "remove", "delete"):
        _need_daemon("timer", op="rm", ids=args.ids)
        for i in dict.fromkeys(args.ids):
            print(f"Deleted timer {i}")
        return 0
    if action in ("add", "sub"):
        seconds = _span(args.span) * (1 if action == "add" else -1)
        _need_daemon("timer", op="add", ids=[args.id], seconds=seconds)
        t = next(x for x in _need_daemon("status")["state"]["timers"] if x["id"] == args.id)
        print(f"Timer {args.id}: {'added' if seconds > 0 else 'took off'} {fmt.span(abs(seconds))}, "
              f"{fmt.clock(math.ceil(t['left']))} left")
        return 0
    if action == "rename":
        _need_daemon("timer", op="rename", ids=[args.id], label=" ".join(args.label))
        print(f"Timer {args.id} is now called {' '.join(args.label).strip()}")
        return 0
    if action in ("preset", "presets"):
        return _preset(args)
    raise UserError(f"Unknown timer action '{action}'.")


def _timer_list(args: argparse.Namespace) -> int:
    book, now = _saved_clocks(), time.time()
    views = book.timer_views(now)
    if getattr(args, "json", False):
        print(json.dumps(views, indent=2))
        return 0
    if not views:
        print("No timers. Start one: hencall timer start 25m Tea")
        return 0
    rows = []
    for v in views:
        ends = fmt.when(v["ends_at"], now) if v["state"] == "running" else "paused"
        rows.append((str(v["id"]), fmt.clock(math.ceil(v["left"])), fmt.span(v["duration"]), v["title"], v["state"],
                     _cycle_text(v), ends))
    _print_table(rows, ("ID", "Left", "Length", "Label", "State", "Run", "Ends"))
    return 0


def _preset(args: argparse.Namespace) -> int:
    action = args.preset_cmd or "list"
    if action == "add":
        label = (args.label_opt if args.label_opt is not None else " ".join(args.label)).strip()
        reply = _need_daemon("preset", op="add", seconds=_span(args.span), label=label, cycles=_parse_cycles(args.cycles))
        p = reply["preset"]
        print(f"Saved preset: {_preset_text(p)}")
        return 0
    if action in ("rm", "remove"):
        reply = _need_daemon("preset", op="rm", number=args.number)
        print(f"Deleted preset {args.number}: {_preset_text(reply['preset'])}")
        return 0
    book = _saved_clocks()
    if not book.presets:
        print("No presets. Save one: hencall timer preset add 45m Tea")
    for n, p in enumerate(book.presets, 1):
        print(f"{n}  {_preset_text(p)}")
    return 0


def _preset_text(p: dict) -> str:
    more = "" if p["cycles"] == 1 else f", {p['cycles']} times" if p["cycles"] else ", no end"
    return f"{p['label'] + ': ' if p['label'] else ''}{fmt.span(p['seconds'])}{more}"


def cmd_stopwatch(args: argparse.Namespace) -> int:
    action = args.sw_cmd or "status"
    if action in ("start", "pause", "resume", "toggle", "lap", "reset"):
        reply = _need_daemon("stopwatch", op=action, at=args.at)
        view = reply["stopwatch"]
        if action == "lap":
            lap = reply["lap"]
            print(f"Lap {lap['n']}: {fmt.clock(lap['split'], True)}  (total {fmt.clock(lap['total'], True)})")
        elif not reply["changed"]:
            print({"start": "The stopwatch is already running.", "pause": "The stopwatch is not running.",
                   "reset": "The stopwatch is already at zero."}.get(action, "No change."))
        else:
            print(_sw_line(view))
        return 0
    if action == "clear-history":
        reply = _need_daemon("stopwatch", op="clear_history")
        print("Forgot the past runs." if reply["changed"] else "There were no past runs.")
        return 0
    book, now = _saved_clocks(), time.time()
    if action == "history":
        runs = book.history_views()
        if getattr(args, "json", False):
            print(json.dumps(runs, indent=2))
        elif not runs:
            print("No past runs yet. A run is kept when you reset the stopwatch.")
        else:
            _print_table([(datetime.fromtimestamp(r["ended"]).strftime("%a %d %b %H:%M"), fmt.clock(r["elapsed"], True),
                           f"{len(r['laps'])} lap{'s' if len(r['laps']) != 1 else ''}") for r in runs],
                         ("Ended", "Time", "Laps"))
        return 0
    view = book.stopwatch_view(now)
    if action == "laps":
        return _print_laps(view, args)
    print(_sw_line(view))
    _print_lap_summary(view)
    return 0


def _sw_line(view: dict) -> str:
    state = {"idle": "Stopwatch at zero", "running": "Stopwatch running", "paused": "Stopwatch paused"}[view["state"]]
    return state if view["state"] == "idle" else f"{state}: {fmt.clock(view['elapsed'], True)}"


def _print_lap_summary(view: dict) -> None:
    laps = view["laps"]
    if not laps:
        return
    best = next((r for r in laps if r["best"]), None)
    worst = next((r for r in laps if r["worst"]), None)
    line = f"{len(laps)} lap{'s' if len(laps) != 1 else ''}"
    if best and worst:
        line += f", fastest {fmt.clock(best['split'], True)} (lap {best['n']}), slowest {fmt.clock(worst['split'], True)} (lap {worst['n']})"
    print(line + f", average {fmt.clock(view['average'], True)}")


def _copy_to_clipboard(text: str, done: str) -> int:
    tool = shutil.which("wl-copy")
    if tool is None:
        raise UserError("Copying needs wl-copy (the wl-clipboard package).")
    try:
        subprocess.run([tool], input=text.encode(), check=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        raise UserError("wl-copy did not work here (is this a Wayland session?).") from None
    print(done)
    return 0


def _print_laps(view: dict, args: argparse.Namespace) -> int:
    laps = view["laps"]
    if args.copy:
        if not laps:
            raise UserError("There are no laps to copy.")
        text = "Lap\tSplit\tTotal\n" + "\n".join(
            f"{r['n']}\t{fmt.clock(r['split'], True)}\t{fmt.clock(r['total'], True)}" for r in laps) + "\n"
        return _copy_to_clipboard(text, f"Copied {len(laps)} lap{'s' if len(laps) != 1 else ''}.")
    if args.json:
        print(json.dumps(laps, indent=2))
    elif args.csv:
        print("lap,split_seconds,total_seconds")
        for r in laps:
            print(f"{r['n']},{r['split']:.3f},{r['total']:.3f}")
    elif not laps:
        print("No laps yet." if view["state"] != "idle" else "The stopwatch is at zero.")
    else:
        _print_table([(str(r["n"]), fmt.clock(r["split"], True), fmt.clock(r["total"], True),
                       "fastest" if r["best"] else "slowest" if r["worst"] else "") for r in reversed(laps)],
                     ("Lap", "Split", "Total", ""))
    return 0


def cmd_edit(args: argparse.Namespace) -> int:
    now = datetime.now()
    store = Store()
    with store.transaction():
        alarm = store.get(args.id)
        if alarm is None:
            raise UserError(f"There is no alarm {args.id}. See: hencall list")
        if alarm.timer:
            raise UserError("Timers cannot be edited. Delete it and set a new one.")
        time_changed = False
        if args.time:
            new_time = parse_clock(args.time)
            time_changed = new_time != alarm.time
            alarm.time = new_time
        if args.label is not None:
            alarm.label = args.label
        fields = _schedule_from_flags(args, alarm.time, now, current=alarm, until_default="23:59")
        if not fields and time_changed and alarm.repeat == "once":
            fields = {"dates": [resolve_once_date(alarm.time, now)]}
        for k, v in fields.items():
            setattr(alarm, k, v)
        _apply_options(alarm, args)
        alarm.armed_from = time.time()
        alarm.last_fired = 0.0
        alarm.enabled = True
        alarm.validate()
        if alarm.repeat in ("once", "dates") and next_fire(alarm, alarm.armed_from) is None:
            raise UserError("That moment has already passed. Pick a later time or date.")
    _notify_daemon()
    if alarm.repeat == "every":
        print(f"Reminder {alarm.id} updated: {describe(alarm).lower()}, counting from zero")
    else:
        nxt = next_fire(alarm, alarm.armed_from)
        print(f"Alarm {alarm.id} updated: next {fmt.when(nxt, time.time())}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    store = Store()
    state = _daemon_state()
    live = {d["id"]: d for d in state.get("alarms", [])}
    if args.json:
        out = []
        for a in store.alarms:
            d = a.to_dict()
            d["next"] = next_fire(a, max(a.armed_from, a.last_fired))
            if a.repeat == "every":
                d["next"] = live.get(a.id, {}).get("next")
                d["left"] = live.get(a.id, {}).get("left")
            d["summary"] = describe(a)
            out.append(d)
        print(json.dumps(out, indent=2))
        return 0
    if not store.alarms:
        print("Nothing yet. Add an alarm: alarm 6:30 Wake up --weekdays   or a reminder: alarm every 30m Look away")
        return 0
    now = time.time()
    alarms = sorted((a for a in store.alarms if a.repeat != "every"), key=lambda a: (a.time, a.id))
    reminders = sorted((a for a in store.alarms if a.repeat == "every"), key=lambda a: (a.every_minutes, a.id))
    if alarms:
        print("Alarms")
        _print_table([_row(a, now, live.get(a.id, {})) for a in alarms],
                     ("ID", "Time", "Repeat", "Next", "Label", "When it rings", ""))
    if reminders:
        print(("\n" if alarms else "") + "Reminders (counted in time at the PC)")
        present = bool(state.get("screen", {}).get("present"))
        _print_table([_reminder_row(a, live.get(a.id, {}), present) for a in reminders],
                     ("ID", "Every", "Label", "Next", "When", "Shows"))
    return 0


def cmd_rm(args: argparse.Namespace) -> int:
    store = Store()
    missing = []
    with store.transaction():
        reminders = {a.id for a in store.alarms if a.is_reminder()}
        for i in args.ids:
            if not store.remove(i):
                missing.append(i)
    # A snoozed alarm must not ring after it is deleted. A snoozed timer has already left the list
    # (timers are deleted when their ring ends), so cancelling its snooze is what deletes it.
    cancelled = _notify_daemon(cancel_snooze=list(args.ids))
    missing = [i for i in missing if i not in cancelled]
    for i in args.ids:
        if i not in missing:
            print(f"Deleted {'reminder' if i in reminders else 'alarm'} {i}")
    if missing:
        raise UserError(f"There is no alarm {', '.join(map(str, missing))}.")
    return 0


def cmd_onoff(args: argparse.Namespace, on: bool) -> int:
    store = Store()
    missing = []
    with store.transaction():
        for i in args.ids:
            a = store.get(i)
            if a is None:
                missing.append(i)
                continue
            if on and a.repeat in ("once", "dates") and next_fire(replace(a, enabled=True), time.time()) is None:
                raise UserError(f"Alarm {i} is a one-time alarm whose date has passed. Edit it to pick a new time.")
            a.enabled = on
            if on:
                a.armed_from = time.time()  # do not ring for moments that passed while it was off
    _notify_daemon(cancel_snooze=[] if on else list(args.ids))
    for i in args.ids:
        if i not in missing:
            kind = "Reminder" if store.get(i).is_reminder() else "Alarm"
            print(f"{kind} {i} is {'on' if on else 'off'}")
    if missing:
        raise UserError(f"There is no alarm {', '.join(map(str, missing))}.")
    return 0


def cmd_care(args: argparse.Namespace) -> int:
    bedtime: str | None = BEDTIME
    if args.bedtime is not None:
        off = args.bedtime.strip().lower() in ("off", "none", "no")
        bedtime = None if off else parse_clock(args.bedtime)
    store = Store()
    added: list[Alarm] = []
    moved: Alarm | None = None
    removed: list[int] = []
    with store.transaction():
        if args.remove:
            labels = {item["label"] for item in care_set()}
            removed = [a.id for a in store.alarms if a.label in labels and a.gentle]
            for i in removed:
                store.remove(i)
        else:
            have = {a.label: a for a in store.alarms}
            d = store.settings["defaults"]
            for item in care_set(bedtime):
                old = have.get(item["label"])
                if old is not None:
                    if item["label"] == BEDTIME_LABEL and args.bedtime is not None and old.time != item["time"]:
                        old.time, old.armed_from, old.last_fired, old.enabled = item["time"], time.time(), 0.0, True
                        moved = old
                    continue
                fields = {"time": datetime.now().strftime("%H:%M:%S"), "sound": False, "notify": d["notify"],
                          "popup": d["popup"], **item}
                added.append(store.add(Alarm(id=0, armed_from=time.time(), **fields)))
    _notify_daemon(cancel_snooze=removed)
    if args.remove:
        print(f"Deleted {len(removed)} care reminder(s).")
        return 0
    for a in added:
        print(f"  added {a.id}: {a.label}  ({describe(a).removesuffix(', gentle').lower()})")
    if moved:
        print(f"  moved {moved.id}: the before-sleep reminder now comes at {moved.time[:5]}")
    if not added and not moved:
        print("The care reminders are already set. See: hencall list")
    return 0


def cmd_next(_: argparse.Namespace) -> int:
    store = Store()
    now = time.time()
    best = None
    for a in store.alarms:
        nxt = next_fire(a, max(a.armed_from, a.last_fired))
        if nxt is not None and (best is None or nxt < best[0]):
            best = (nxt, a)
    if best:
        nxt, a = best
        print(f"{fmt.when(nxt, now)}  {a.label or 'Alarm'}  (in {fmt.delta(nxt - now)})")
    return 0


def cmd_stop(args: argparse.Namespace) -> int:
    reply = _need_daemon("stop", id=args.id)
    print("Stopped." if reply.get("stopped") else "Nothing is ringing.")
    return 0


def cmd_snooze(args: argparse.Namespace) -> int:
    reply = _need_daemon("snooze", minutes=args.minutes, id=args.id)
    print("Snoozed." if reply.get("snoozed") else "Nothing is ringing.")
    return 0


def cmd_test(args: argparse.Namespace) -> int:
    _need_daemon("test", ids=args.ids)
    print("Showing it now. Close it with: hencall stop")
    return 0


def _coerce(default, text: str):
    if isinstance(default, bool):
        if text.lower() in ("1", "true", "yes", "on"):
            return True
        if text.lower() in ("0", "false", "no", "off"):
            return False
        raise UserError(f"'{text}' is not on or off.")
    if isinstance(default, (int, float)):
        try:
            return float(text) if isinstance(default, float) else int(text)
        except ValueError:
            raise UserError(f"'{text}' is not a number.") from None
    return text


def cmd_settings(args: argparse.Namespace) -> int:
    store = Store()
    if args.reset:
        with store.transaction():
            store.settings = normalize_settings(None)
        _notify_daemon()
        print("All settings are back to their defaults.")
        return 0
    if args.key is None:
        if args.json:
            print(json.dumps(store.settings, indent=2))
        else:
            for k, v in store.settings.items():
                if isinstance(v, dict):
                    for k2, v2 in v.items():
                        print(f"{k}.{k2} = {json.dumps(v2)}")
                else:
                    print(f"{k} = {json.dumps(v)}")
        return 0
    key = args.key
    node, leaf = (store.settings["defaults"], key.split(".", 1)[1]) if key.startswith("defaults.") else (store.settings, key)
    if leaf not in node:
        raise UserError(f"There is no setting '{key}'. List them with: hencall settings")
    if args.value is None:
        print(json.dumps(node[leaf]))
        return 0
    default = (DEFAULT_SETTINGS["defaults"] if key.startswith("defaults.") else DEFAULT_SETTINGS)[leaf]
    with store.transaction():
        n = store.settings["defaults"] if key.startswith("defaults.") else store.settings
        n[leaf] = _coerce(default, args.value)
        store.settings = normalize_settings(store.settings)
    _notify_daemon()
    shown = store.settings["defaults"][leaf] if key.startswith("defaults.") else store.settings[leaf]
    print(f"{key} = {json.dumps(shown)}")
    return 0


def cmd_status(_: argparse.Namespace) -> int:
    try:
        reply = daemon.request("status")
    except ConnectionError:
        print("Background service: not running  (systemctl --user start hencall)")
        return 1
    st = reply["state"]
    print(f"Background service: running (pid {reply.get('pid', st.get('pid', '?'))})")
    ring = st.get("ringing")
    if ring:
        left = ring["deadline"] - time.time()
        names = ", ".join(f"{i['title']} (id {i['id']})" for i in ring["items"])
        print(f"Ringing now: {names} ({fmt.delta(left)} left)")
    nudge = st.get("nudge")
    if nudge:
        print(f"Reminding now: {', '.join(i['label'] for i in nudge['items'])} "
              f"({fmt.delta(nudge['deadline'] - time.time())} left)")
    nxt = st.get("next")
    if nxt:
        print(f"Next: {fmt.when(nxt['at'], time.time())}  {nxt['title']}")
    else:
        print("Next: nothing scheduled")
    reminders = [a for a in st["alarms"] if a["repeat"] == "every" or a.get("gentle")]
    print(f"Alarms: {len(st['alarms']) - len(reminders)}")
    print(f"Reminders: {sum(1 for a in reminders if a['enabled'])} on, {len(reminders)} in all")
    timers = st.get("timers", [])
    if timers:
        running = [t for t in timers if t["state"] == "running"]
        soonest = f", the next ends in {fmt.delta(min(t['ends_at'] for t in running) - time.time())}" if running else ""
        print(f"Timers: {len(running)} running, {len(timers) - len(running)} paused{soonest}")
    sw = st.get("stopwatch") or {}
    if sw.get("state") in ("running", "paused"):
        print(f"Stopwatch: {sw['state']}, {fmt.clock(sw['base'] + (time.time() - sw['started_at'] if sw['state'] == 'running' else 0), True)}")
    screen = st.get("screen", {})
    if screen.get("counting"):
        print(f"At the screen for {fmt.delta(screen['since_break'])} since your last break"
              if screen.get("present") else "Reminders are paused: you are away")
    return 0


def cmd_presence(_: argparse.Namespace) -> int:
    reason = effects.away_reason()
    print(f"Away: {reason}." if reason else "You are at the PC (screen on, not locked).")
    screen = _daemon_state().get("screen", {})
    if not reason and screen.get("counting") and screen.get("present"):
        print(f"{fmt.delta(screen['since_break'])} at the screen since your last break.")
    return 1 if reason else 0


def service_sees_display() -> bool:
    """The service starts the built-in windows, so it is its environment that counts, not this terminal's."""
    try:
        return bool(daemon.request("ping", timeout=1.0).get("display", True))
    except ConnectionError:
        return True  # not running: that is reported on its own line


def _plugin_helper_running(proc: str = "/proc") -> bool:
    """Is the Noctalia plugin's watch.py helper alive? Looks at the command lines of this user's processes."""
    try:
        entries = [e for e in os.listdir(proc) if e.isdigit()]
    except OSError:
        return False
    for entry in entries:
        try:
            with open(os.path.join(proc, entry, "cmdline"), "rb") as handle:
                if b"hencall/watch.py" in handle.read():
                    return True
        except OSError:
            continue
    return False


def cmd_doctor(_: argparse.Namespace) -> int:
    bad = 0

    def line(ok: bool, name: str, detail: str, needed: bool = True) -> None:
        nonlocal bad
        mark = "ok     " if ok else ("MISSING" if needed else "absent ")
        if not ok and needed:
            bad += 1
        print(f"  {mark} {name}: {detail}")

    print("HenCall checks")
    line(sys.version_info >= (3, 10), "Python", sys.version.split()[0] + " (3.10 or newer needed)")
    line(daemon.is_running(), "background service", "running" if daemon.is_running()
         else "not running: systemctl --user enable --now hencall")
    player = effects.player_name()
    line(player is not None, "audio player", player or "install pipewire, pulseaudio, ffmpeg or mpv")
    line(paths.bundled_sound().is_file(), "bundled sound", str(paths.bundled_sound()))
    line(shutil.which("notify-send") is not None, "notify-send", shutil.which("notify-send") or
         "install libnotify for notifications")
    noctalia = shutil.which("noctalia") is not None
    line(noctalia, "Noctalia", "found (bar button and panel available)" if noctalia
         else "not found: no bar button or panel, use the commands", needed=False)
    fx = effects.SystemEffects()
    front = "the Noctalia plugin" if fx.plugin_alive() else "built in (GTK)" if fx.popups.available() else None
    why = "none: notifications only (run ./install.sh to add what is missing)"
    if front == "built in (GTK)" and not service_sees_display():
        front, why = None, "the service cannot see your Wayland session (see docs/INSTALL.md, \"Without Noctalia\")"
    line(front is not None, "popup and reminder strip", front or why, needed=False)
    if front == "the Noctalia plugin":
        helper = _plugin_helper_running()
        line(helper, "plugin state helper", "running (tells the bar and panel at once when something changes)" if helper
             else "not running, so the bar and panel do not update. Reload the plugin: noctalia msg plugins disable "
                  "local/hencall; noctalia msg plugins enable local/hencall", needed=False)
    here = effects.away_reason()
    line(True, "presence check", "you are here" if here is None else f"away ({here}); reminders are paused")
    watcher = IdleWatcher.connect(60)
    if watcher:
        watcher.close()
    line(watcher is not None, "idle detection", "the compositor reports keyboard and mouse idle time" if watcher
         else "not available: reminders pause only for lock, screen off and sleep", needed=False)
    try:
        n = len(Store().alarms)
        line(True, "alarm file", f"{paths.alarms_path()} ({n} alarms)")
    except ValueError as err:
        line(False, "alarm file", str(err))
    clock_store = ClockStore()
    book = clock_store.load(set_aside=False)
    line(not clock_store.problem, "timers file", clock_store.problem or
         f"{paths.clocks_path()} ({len(book.timers)} timers, stopwatch {book.stopwatch.state})")
    print("All good." if not bad else f"{bad} problem(s) found.")
    return 1 if bad else 0


def cmd_ui(args: argparse.Namespace) -> int:
    try:
        from . import gtkui
    except (ImportError, OSError, ValueError) as err:  # GTK, gtk4-layer-shell or cairo is not installed
        print(f"hencall: the built-in popup cannot run here: {err}", file=sys.stderr)
        return 3
    return gtkui.main(check=args.check)


def cmd_daemon(_: argparse.Namespace) -> int:
    return daemon.main()


def cmd_update(args: argparse.Namespace) -> int:
    from . import update   # only loaded when asked: the only code here that reaches GitHub (through git)
    return update.main(check=args.check)


# ---------------------------------------------------------------------------
# entry points
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    if not argv:
        parser.print_help()
        return 0
    args = parser.parse_args(argv)
    try:
        handlers = {
            "add": cmd_add, "edit": cmd_edit, "list": cmd_list, "ls": cmd_list, "rm": cmd_rm,
            "remove": cmd_rm, "next": cmd_next, "stop": cmd_stop, "snooze": cmd_snooze,
            "test": cmd_test, "settings": cmd_settings, "status": cmd_status, "presence": cmd_presence,
            "doctor": cmd_doctor,
            "care": cmd_care,
            "timer": cmd_timer, "timers": cmd_timer,
            "stopwatch": cmd_stopwatch, "sw": cmd_stopwatch,
            "daemon": cmd_daemon,
            "ui": cmd_ui,
            "update": cmd_update,
        }
        if args.cmd == "on":
            return cmd_onoff(args, True)
        if args.cmd == "off":
            return cmd_onoff(args, False)
        if args.cmd == "version":
            print(f"hencall {__version__}")
            return 0
        return handlers[args.cmd](args)
    except (UserError, ValueError) as err:
        print(f"hencall: {err}", file=sys.stderr)
        return 2
    except BrokenPipeError:
        return 0


def alarm_main(argv: list[str] | None = None) -> int:
    """`alarm 25m Tea` is short for `hencall add 25m Tea`; any real subcommand works too."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in SUBCOMMANDS and not argv[0].startswith("-"):
        argv = ["add"] + argv
    return main(argv)


if __name__ == "__main__":
    sys.exit(main())
