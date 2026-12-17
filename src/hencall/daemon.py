"""The background service: owns the clock, listens on a private socket."""

from __future__ import annotations

import json
import os
import queue
import selectors
import signal
import socket
import sys
import time

from . import paths
from .effects import SystemEffects
from .engine import Engine
from .store import Store

MAX_REQUEST = 64 * 1024


def request(cmd: str, timeout: float = 3.0, **args) -> dict:
    """Send one command to the running daemon. Raises ConnectionError if there is none."""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(str(paths.socket_path()))
        sock.sendall((json.dumps({"cmd": cmd, **args}) + "\n").encode())
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = sock.recv(65536)
            if not chunk:
                break
            buf += chunk
        return json.loads(buf.decode() or "{}")
    except (FileNotFoundError, ConnectionRefusedError, socket.timeout, OSError) as err:
        raise ConnectionError(str(err)) from err
    finally:
        sock.close()


def is_running() -> bool:
    try:
        return bool(request("ping", timeout=1.0).get("ok"))
    except ConnectionError:
        return False


class Daemon:
    def __init__(self) -> None:
        self.actions: "queue.SimpleQueue[str]" = queue.SimpleQueue()
        self._wake_r, self._wake_w = os.pipe()
        os.set_blocking(self._wake_r, False)
        os.set_blocking(self._wake_w, False)
        self.fx = SystemEffects(post=self._post)
        self.store = Store()
        self.engine = Engine(self.store, self.fx)
        self.sel = selectors.DefaultSelector()
        self.running = True
        self.server: socket.socket | None = None
        self._idle_retry = 0.0

    def _post(self, action: str) -> None:
        """Called from a helper thread."""
        self.actions.put(action)
        try:
            os.write(self._wake_w, b"x")
        except OSError:
            pass

    # -- socket ------------------------------------------------------------
    def _bind(self) -> None:
        paths.ensure_runtime_dir()
        path = paths.socket_path()
        if path.exists():
            if is_running():
                raise SystemExit("hencall: the daemon is already running")
            path.unlink()
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(path))
        os.chmod(path, 0o600)
        server.listen(8)
        server.setblocking(False)
        self.server = server
        self.sel.register(server, selectors.EVENT_READ, "accept")
        self.sel.register(self._wake_r, selectors.EVENT_READ, "wake")

    def _serve_client(self) -> None:
        assert self.server is not None
        try:
            conn, _ = self.server.accept()
        except (BlockingIOError, InterruptedError):
            return
        with conn:
            conn.settimeout(1.0)
            try:
                buf = b""
                while not buf.endswith(b"\n") and len(buf) < MAX_REQUEST:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                req = json.loads(buf.decode() or "{}")
                reply = self._handle(req)
            except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as err:
                reply = {"ok": False, "error": f"bad request: missing or wrong {err}" if isinstance(err, (KeyError, TypeError)) else str(err)}
            except ArithmeticError:  # JSON allows Infinity and NaN, and int() of those raises OverflowError
                reply = {"ok": False, "error": "bad request: a number is out of range"}
            except Exception as err:  # whatever a request does, it must never stop the service
                self.fx.log(f"hencall daemon: a request failed: {type(err).__name__}: {err}")
                reply = {"ok": False, "error": "the service could not handle that request"}
            try:
                conn.sendall((json.dumps(reply) + "\n").encode())
            except OSError:
                pass

    def _handle(self, req: dict) -> dict:
        cmd = req.get("cmd")
        e = self.engine
        if cmd == "ping":
            return {"ok": True, "pid": os.getpid(), "display": bool(os.environ.get("WAYLAND_DISPLAY"))}
        if cmd == "reload":
            cancelled = e.cancel_snooze(req.get("cancel") or [])
            e.reload()
            return {"ok": True, "cancelled": cancelled}
        if cmd == "status":
            return {"ok": True, "pid": os.getpid(), "state": e.snapshot()}
        if cmd == "stop":
            alarm_id = req.get("id")
            return {"ok": True, "stopped": e.stop(None if alarm_id is None else int(alarm_id))}
        if cmd == "snooze":
            minutes, alarm_id = req.get("minutes"), req.get("id")
            return {"ok": True, "snoozed": e.snooze(int(minutes) if minutes else None,
                                                    None if alarm_id is None else int(alarm_id))}
        if cmd == "test":
            e.test(*(int(i) for i in req.get("ids") or []))
            return {"ok": True}
        if cmd == "timer":
            return self._timer(req)
        if cmd == "stopwatch":
            return {"ok": True, **e.stopwatch_act(str(req.get("op") or ""), req.get("at"))}
        if cmd == "preset":
            if req.get("op") == "add":
                return {"ok": True, "preset": e.preset_add(int(req["seconds"]), str(req.get("label") or ""),
                                                           int(req.get("cycles", 1)))}
            if req.get("op") == "rm":
                return {"ok": True, "preset": e.preset_remove(int(req["number"]))}
            return {"ok": False, "error": "unknown preset action"}
        if cmd == "quit":
            self.running = False
            return {"ok": True}
        return {"ok": False, "error": f"unknown command {cmd!r}"}

    def _timer(self, req: dict) -> dict:
        e, op = self.engine, str(req.get("op") or "")
        if op == "start":
            flags = {k: req.get(k) for k in ("sound", "notify", "popup", "dim")}
            return {"ok": True, "timer": e.timer_start(int(req["seconds"]), str(req.get("label") or ""),
                                                      int(req.get("cycles", 1)), **flags)}
        ids = req.get("ids")
        return {"ok": True, "changed": e.timer_act(op, None if ids is None else [int(i) for i in ids],
                                                   int(req.get("seconds") or 0), str(req.get("label") or ""))}

    # -- keyboard and mouse idle time (reminders pause while you are away) ----
    def _watch_idle(self) -> None:
        if self.fx.idle is not None or time.monotonic() < self._idle_retry:
            return
        self._idle_retry = time.monotonic() + 60
        watcher = self.fx.connect_idle()
        if watcher is not None:
            self.sel.register(watcher, selectors.EVENT_READ, "idle")

    def _read_idle(self) -> None:
        if self.fx.idle is not None and not self.fx.idle.dispatch():
            self.sel.unregister(self.fx.idle)
            self.fx.drop_idle()

    # -- main loop ---------------------------------------------------------
    def run(self) -> None:
        self._bind()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: self._post("quit"))  # wakes the sleep below at once
        signal.signal(signal.SIGHUP, lambda *_: self._post("reload"))
        self._watch_idle()
        self.engine.reload()
        self.fx.log(f"hencall daemon started (pid {os.getpid()}, {len(self.store.alarms)} alarms)")
        try:
            while self.running:
                self._watch_idle()
                self.engine.tick()
                self.engine.fx.keep_windows()
                events = self.sel.select(timeout=self.engine.next_wakeup())
                for key, _ in events:
                    if key.data == "accept":
                        self._serve_client()
                    elif key.data == "idle":
                        self._read_idle()
                    elif key.data == "wake":
                        try:
                            os.read(self._wake_r, 4096)
                        except BlockingIOError:
                            pass
                self._drain_actions()
                if self.store.changed_on_disk():
                    self.engine.reload()
        finally:
            self._shutdown()

    def _drain_actions(self) -> None:
        while True:
            try:
                action = self.actions.get_nowait()
            except queue.Empty:
                return
            if action == "reload":
                self.engine.reload()
            elif action == "quit":
                self.running = False
            else:
                self.engine.action(action)

    def _shutdown(self) -> None:
        self.fx.sound_stop()
        self.fx.notify_close()
        self.fx.save_screen_time(self.engine.memory(), lasting=True)
        self.fx.drop_idle()
        for p in (paths.socket_path(), paths.state_path()):
            try:
                p.unlink()
            except FileNotFoundError:
                pass
        self.fx.log("hencall daemon stopped")


def main() -> int:
    try:
        Daemon().run()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
