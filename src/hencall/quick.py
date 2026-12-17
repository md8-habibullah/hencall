"""The shortest way to the service, for programs that press a button and never read the answer.

The Noctalia panel and popups run `hencall --quick stopwatch lap --at 1796700000.2`. This module understands that
handful of commands, sends them straight to the socket and exits: about 13 ms, where the full command line (argparse,
the engine, the schedule code it imports) needs about 70. Anything it does not recognise is handed to the normal
command line, so `--quick` can be put in front of any command.

Standard library only, and only the modules imported below. Importing anything else from this package would bring
back the cost this file exists to avoid.
"""

from __future__ import annotations

import json
import os
import socket
import sys

UNITS = {"s": 1, "m": 60, "h": 3600}
STOPWATCH = ("start", "pause", "resume", "toggle", "lap", "reset")
TIMER_BY_ID = ("pause", "resume", "restart")


def _socket_path() -> str:
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return os.path.join(runtime, "hencall", "daemon.sock")


def _number(text: str) -> int | None:
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else None


def _span(text: str) -> int | None:
    """'90s', '2m', '1h' -> seconds. Anything fancier goes the normal way."""
    if len(text) < 2 or text[-1] not in UNITS:
        return None
    n = _number(text[:-1])
    return None if n is None else n * UNITS[text[-1]]


def translate(argv: list[str]) -> dict | None:
    """The request for the socket, or None when this is not one of the commands handled here."""
    if not argv:
        return None
    cmd, rest = argv[0], argv[1:]

    if cmd in ("stopwatch", "sw"):
        if len(rest) == 1 and rest[0] == "clear-history":
            return {"cmd": "stopwatch", "op": "clear_history"}
        if rest and rest[0] in STOPWATCH:
            request = {"cmd": "stopwatch", "op": rest[0]}
            if len(rest) == 3 and rest[1] == "--at":
                try:
                    request["at"] = float(rest[2])
                except ValueError:
                    return None
            elif len(rest) != 1:
                return None
            return request
        return None

    if cmd in ("timer", "timers") and rest:
        op, args = rest[0], rest[1:]
        ids = [_number(a) for a in args]
        if op in TIMER_BY_ID and args and None not in ids:
            return {"cmd": "timer", "op": op, "ids": ids}
        if op in ("rm", "remove", "delete") and args and None not in ids:
            return {"cmd": "timer", "op": "rm", "ids": ids}
        if op in ("add", "sub") and len(args) == 2 and ids[0] is not None:
            seconds = _span(args[1])
            if seconds is None:
                return None
            return {"cmd": "timer", "op": "add", "ids": [ids[0]], "seconds": seconds if op == "add" else -seconds}
        return None

    if cmd == "stop" and len(rest) <= 1:
        if not rest:
            return {"cmd": "stop"}
        n = _number(rest[0])
        return None if n is None else {"cmd": "stop", "id": n}

    if cmd == "snooze":  # snooze [MINUTES] [--id ID]
        request: dict = {"cmd": "snooze"}
        args = list(rest)
        if len(args) >= 2 and args[-2] == "--id":
            n = _number(args[-1])
            if n is None:
                return None
            request["id"] = n
            args = args[:-2]
        if len(args) == 1:
            n = _number(args[0])
            if n is None:
                return None
            request["minutes"] = n
        elif args:
            return None
        return request
    return None


def send(request: dict, timeout: float = 3.0) -> dict:
    """One request, one reply. Raises ConnectionError when the service is not there."""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(_socket_path())
        sock.sendall((json.dumps(request) + "\n").encode())
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = sock.recv(65536)
            if not chunk:
                break
            buf += chunk
        return json.loads(buf.decode() or "{}")
    except OSError as err:  # includes a refused or missing socket and a timeout
        raise ConnectionError(str(err)) from err
    finally:
        sock.close()


def run(argv: list[str]) -> int | None:
    """The exit status, or None when the normal command line has to take over (`sys.argv` is then cleaned of
    `--quick`, so the caller can simply carry on)."""
    if not argv or argv[0] != "--quick":
        return None
    request = translate(argv[1:])
    if request is None:
        del sys.argv[1]
        return None
    try:
        reply = send(request)
    except ConnectionError:
        print("hencall: The background service is not running. Start it with: systemctl --user start hencall",
              file=sys.stderr)
        return 2
    if not reply.get("ok"):
        print(f"hencall: {reply.get('error', 'the service refused the command')}", file=sys.stderr)
        return 2
    return 0
