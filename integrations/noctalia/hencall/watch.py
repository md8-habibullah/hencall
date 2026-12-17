#!/usr/bin/env python3
"""Pushes HenCall's state to the Noctalia plugin the moment it changes. Started by service.luau (noctalia.runStream).

Prints one compact JSON line:
  * at start, and whenever the daemon publishes something that really differs:   {"alive": true, "state": {...}}
  * when the daemon appears or disappears (its process, not just its file):      {"alive": false, "state": {...}}
  * every 10 seconds, so the plugin can tell that this helper is still running:   {"hb": 1}

It sleeps on the kernel's file-change notification (inotify) for the runtime directory, so it costs nothing while
nothing happens and the plugin hears of a change within a millisecond or two. The daemon rewrites its state file
every ten seconds only to bump a time stamp; that is not passed on. Standard library only; no HenCall import, so
it starts instantly and works from the plugin folder alone. It exits when Noctalia (its parent) goes away or stops
reading.
"""
import ctypes
import json
import os
import select
import struct
import sys
import time

RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
DIR = os.path.join(RUNTIME, "hencall")
STATE = os.path.join(DIR, "state.json")
NAME = b"state.json"

CHECK_S = float(os.environ.get("HENCALL_WATCH_CHECK", "2"))  # how often to look whether the daemon process is still there
BEAT_S = float(os.environ.get("HENCALL_WATCH_BEAT", "10"))  # "still running" line
POLL_S = 0.25  # only when inotify is not available

IN_CLOSE_WRITE, IN_MOVED_FROM, IN_MOVED_TO, IN_CREATE, IN_DELETE = 0x8, 0x40, 0x80, 0x100, 0x200
IN_DELETE_SELF, IN_MOVE_SELF, IN_Q_OVERFLOW, IN_IGNORED = 0x400, 0x800, 0x4000, 0x8000
IN_NONBLOCK, IN_CLOEXEC = 0o4000, 0o2000000
MASK = IN_CLOSE_WRITE | IN_MOVED_FROM | IN_MOVED_TO | IN_CREATE | IN_DELETE | IN_DELETE_SELF | IN_MOVE_SELF
HEADER = struct.Struct("iIII")


class Inotify:
    """Just enough of inotify: a watch on one directory, and the names of what changed in it."""

    def __init__(self, directory):
        libc = ctypes.CDLL(None, use_errno=True)
        self.libc = libc
        self.directory = directory.encode()
        self.fd = libc.inotify_init1(IN_NONBLOCK | IN_CLOEXEC)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), "inotify_init1")
        self.watch()

    def watch(self):
        if self.libc.inotify_add_watch(self.fd, self.directory, MASK) < 0:
            raise OSError(ctypes.get_errno(), "inotify_add_watch")

    def read(self):
        """(names that changed, the directory itself went away)"""
        names, gone = set(), False
        while True:
            try:
                data = os.read(self.fd, 8192)
            except BlockingIOError:
                return names, gone
            offset = 0
            while offset + HEADER.size <= len(data):
                _wd, mask, _cookie, length = HEADER.unpack_from(data, offset)
                name = data[offset + HEADER.size:offset + HEADER.size + length].rstrip(b"\0")
                offset += HEADER.size + length
                if mask & (IN_DELETE_SELF | IN_MOVE_SELF | IN_IGNORED):
                    gone = True
                elif mask & IN_Q_OVERFLOW:  # events were lost: look at the file to be sure
                    names.add(NAME)
                elif name:
                    names.add(name)


class Watcher:
    def __init__(self):
        self.last = None  # the state last sent, without its time stamp
        self.alive = None
        self.signature = None  # polling mode: what the file looked like
        self.state = None  # the file as last read
        self.seen = False

    def load(self):
        try:
            with open(STATE, "rb") as handle:
                state = json.loads(handle.read())
        except (OSError, ValueError):
            return None
        return state if isinstance(state, dict) else None

    def check(self, read):
        """Look at the daemon, and say something only if it is news."""
        if read or not self.seen:
            self.state, self.seen = self.load(), True
        state = self.state
        pid = (state or {}).get("pid")
        alive = isinstance(pid, (int, float)) and os.path.exists(f"/proc/{int(pid)}")
        core = None if state is None else {k: v for k, v in state.items() if k != "updated"}
        if core == self.last and alive == self.alive and self.alive is not None:
            return
        self.last, self.alive = core, alive
        say({"alive": alive, "state": state} if state is not None else {"alive": False})


def say(message):
    try:
        sys.stdout.write(json.dumps(message, separators=(",", ":")) + "\n")
        sys.stdout.flush()
    except (BrokenPipeError, ValueError, OSError):
        os._exit(0)  # Noctalia is not reading any more (a normal exit would fail again flushing the closed pipe)


def main():
    parent = os.getppid()
    os.makedirs(DIR, mode=0o700, exist_ok=True)
    try:
        inotify = Inotify(DIR)
    except (OSError, AttributeError):
        inotify = None
    watcher = Watcher()
    watcher.check(read=True)
    now = time.monotonic()
    next_check, next_beat = now + CHECK_S, now + BEAT_S
    while True:
        now = time.monotonic()
        wait = max(0.0, min(next_check, next_beat) - now)
        changed = False
        if inotify is not None:
            ready, _, _ = select.select([inotify.fd], [], [], wait)
            if ready:
                names, gone = inotify.read()
                if gone:  # the runtime directory was removed: make it again and watch it again
                    os.makedirs(DIR, mode=0o700, exist_ok=True)
                    try:
                        inotify.watch()
                    except OSError:
                        pass
                    changed = True
                changed = changed or NAME in names
        else:
            time.sleep(min(wait, POLL_S))
            try:
                st = os.stat(STATE)
                signature = (st.st_mtime_ns, st.st_size, st.st_ino)
            except OSError:
                signature = None
            changed = signature != watcher.signature
            watcher.signature = signature
        now = time.monotonic()
        if changed:
            watcher.check(read=True)
        if now >= next_check:
            next_check = now + CHECK_S
            if os.getppid() != parent:
                return
            watcher.check(read=False)
        if now >= next_beat:
            next_beat = now + BEAT_S
            say({"hb": 1})


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
