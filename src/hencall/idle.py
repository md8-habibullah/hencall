"""Is the keyboard and mouse idle? A very small Wayland client for ext-idle-notify-v1.

The compositor says "idled" after `seconds` without input and "resumed" on the next key or pointer move.
While something holds an idle inhibitor (a playing video, for example) it never says "idled", which is what
HenCall wants: you are still looking at the screen. Standard library only; no extra package to install.

Wire format: every message is <object id: u32> <size: u16 high, opcode: u16 low> <arguments>, native byte order.
"""

from __future__ import annotations

import os
import socket
import struct
import time
from pathlib import Path
from typing import Callable

NOTIFIER = "ext_idle_notifier_v1"
SEAT = "wl_seat"

# Object ids we create. 1 is always wl_display.
_DISPLAY, _REGISTRY, _SYNC, _SEAT, _NOTIFIER, _NOTIFICATION = 1, 2, 3, 4, 5, 6


def _string(text: str) -> bytes:
    raw = text.encode() + b"\0"
    return struct.pack("=I", len(raw)) + raw + b"\0" * (-len(raw) % 4)


def _message(obj: int, opcode: int, args: bytes = b"") -> bytes:
    return struct.pack("=II", obj, (8 + len(args)) << 16 | opcode) + args


def _socket_path() -> Path | None:
    display = os.environ.get("WAYLAND_DISPLAY")
    if not display:
        return None
    if os.path.isabs(display):
        return Path(display)
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    return Path(runtime) / display if runtime else None


class IdleWatcher:
    """`idle_since` is None while there is input, else the moment the last input happened."""

    def __init__(self, sock: socket.socket, seconds: float, clock: Callable[[], float] = time.time):
        self.sock = sock
        self.seconds = seconds
        self.clock = clock
        self.idle_since: float | None = None
        self._buf = b""
        self._globals: dict[str, int] = {}
        self._synced = False

    @classmethod
    def connect(cls, seconds: float) -> "IdleWatcher | None":
        """None when there is no Wayland session or the compositor cannot report idle time."""
        path = _socket_path()
        if path is None:
            return None
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(2.0)
            sock.connect(str(path))
            watcher = cls(sock, seconds)
            if not watcher.handshake():
                sock.close()
                return None
        except (OSError, ValueError, struct.error):
            sock.close()
            return None
        sock.setblocking(False)
        return watcher

    def handshake(self) -> bool:
        self.sock.sendall(_message(_DISPLAY, 1, struct.pack("=I", _REGISTRY))  # wl_display.get_registry
                          + _message(_DISPLAY, 0, struct.pack("=I", _SYNC)))   # wl_display.sync
        while not self._synced:
            chunk = self.sock.recv(65536)
            if not chunk:
                return False
            self._feed(chunk)
        if SEAT not in self._globals or NOTIFIER not in self._globals:
            return False
        for interface, new_id in ((SEAT, _SEAT), (NOTIFIER, _NOTIFIER)):  # wl_registry.bind, version 1
            self.sock.sendall(_message(_REGISTRY, 0, struct.pack("=I", self._globals[interface])
                                       + _string(interface) + struct.pack("=II", 1, new_id)))
        self.sock.sendall(_message(_NOTIFIER, 1, struct.pack("=III", _NOTIFICATION,  # get_idle_notification
                                                             int(self.seconds * 1000), _SEAT)))
        return True

    def fileno(self) -> int:
        return self.sock.fileno()

    def dispatch(self) -> bool:
        """Read what the compositor sent. False once the connection is gone."""
        try:
            while True:
                chunk = self.sock.recv(65536)
                if not chunk:
                    return False
                self._feed(chunk)
        except BlockingIOError:
            return True
        except (OSError, ValueError, struct.error):
            return False

    def close(self) -> None:
        self.sock.close()

    def _feed(self, chunk: bytes) -> None:
        self._buf += chunk
        while len(self._buf) >= 8:
            obj, head = struct.unpack_from("=II", self._buf)
            size, opcode = head >> 16, head & 0xFFFF
            if size < 8:
                raise ValueError("broken Wayland message")
            if len(self._buf) < size:
                return
            body, self._buf = self._buf[8:size], self._buf[size:]
            self._event(obj, opcode, body)

    def _event(self, obj: int, opcode: int, body: bytes) -> None:
        if obj == _DISPLAY and opcode == 0:  # wl_display.error: the compositor is about to drop us
            raise ValueError("Wayland protocol error")
        if obj == _REGISTRY and opcode == 0:  # wl_registry.global
            name, length = struct.unpack_from("=II", body)
            self._globals.setdefault(body[8:8 + length - 1].decode(errors="replace"), name)
        elif obj == _SYNC and opcode == 0:  # wl_callback.done: every global has been listed
            self._synced = True
        elif obj == _NOTIFICATION:
            self.idle_since = self.clock() - self.seconds if opcode == 0 else None  # 0 = idled, 1 = resumed
