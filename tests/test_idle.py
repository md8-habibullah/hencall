import socket
import struct
import unittest

from hencall.idle import IdleWatcher, _message, _string


def global_event(name, interface):
    return _message(2, 0, struct.pack("=I", name) + _string(interface) + struct.pack("=I", 1))


class IdleWatcherTests(unittest.TestCase):
    """A pretend compositor on the other end of a socket pair."""

    def setUp(self):
        ours, self.server = socket.socketpair()
        self.addCleanup(self.server.close)
        self.addCleanup(ours.close)
        self.now = 1000.0
        self.watcher = IdleWatcher(ours, 120, clock=lambda: self.now)

    def handshake(self, *interfaces):
        for n, interface in enumerate(interfaces, 1):
            self.server.sendall(global_event(n, interface))
        self.server.sendall(_message(3, 0, struct.pack("=I", 0)))  # wl_callback.done
        ok = self.watcher.handshake()
        self.watcher.sock.setblocking(False)
        return ok

    def test_idled_and_resumed(self):
        self.assertTrue(self.handshake("wl_seat", "ext_idle_notifier_v1"))
        sent = self.server.recv(4096)
        self.assertIn(struct.pack("=III", 6, 120_000, 4), sent)  # new notification, timeout in ms, the seat
        self.server.sendall(_message(6, 0))
        self.assertTrue(self.watcher.dispatch())
        self.assertEqual(self.watcher.idle_since, 880.0)  # idle since the last input, not since the message
        self.server.sendall(_message(6, 1))
        self.watcher.dispatch()
        self.assertIsNone(self.watcher.idle_since)

    def test_a_message_split_in_two_is_put_together(self):
        self.handshake("wl_seat", "ext_idle_notifier_v1")
        message = _message(6, 0)
        self.server.sendall(message[:5])
        self.watcher.dispatch()
        self.assertIsNone(self.watcher.idle_since)
        self.server.sendall(message[5:])
        self.watcher.dispatch()
        self.assertEqual(self.watcher.idle_since, 880.0)

    def test_a_compositor_without_the_protocol(self):
        self.assertFalse(self.handshake("wl_seat", "wl_compositor"))

    def test_a_closed_connection_is_reported(self):
        self.handshake("wl_seat", "ext_idle_notifier_v1")
        self.server.recv(4096)
        self.server.close()
        self.assertFalse(self.watcher.dispatch())


if __name__ == "__main__":
    unittest.main()
