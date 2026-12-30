"""Kept connections of the icon previews (modules/web/iconpool.py), against a real server on localhost: the same connection serves
many pictures, one cut off by the other side is replaced without an error, an answer over the limit leaves nothing behind for the
next one, an unused connection is closed."""
import tests  # noqa: F401 — keep the machine's settings out
import http.client
import http.server
import select
import socket
import threading
import time
import unittest
from unittest import mock

from modules.web import iconpool


class Host(http.server.ThreadingHTTPServer):
    """/n<bytes> — a body of that size; /cut — the connection is closed without an answer; /bye — closed after the answer;
    /hold — answered when told; /drip — a byte at a time; /half — less than was promised"""
    daemon_threads = True

    def __init__(self):
        self.lock, self.opened, self.now, self.most, self.served = threading.Lock(), 0, 0, 0, []
        self.socks, self.release, self.closed = [], threading.Event(), threading.Semaphore(0)
        super().__init__(("127.0.0.1", 0), Answer)


class Answer(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        with self.server.lock:
            self.server.opened += 1
            self.server.now += 1
            self.server.most = max(self.server.most, self.server.now)
            self.server.socks.append(self.connection)

    def finish(self):
        super().finish()
        with self.server.lock:
            self.server.now -= 1
        self.server.closed.release()

    def do_GET(self):
        with self.server.lock:
            self.server.served.append(self.path)
        if self.path == "/cut":
            self.close_connection = True
            return
        if self.path == "/hold":
            self.server.release.wait(20)
        size = int(self.path[2:]) if self.path.startswith("/n") else 40 if self.path == "/drip" else 3
        self.send_response(200)
        self.send_header("Content-Length", str(size + (self.path == "/half")))
        if self.path in ("/bye", "/half"):
            self.send_header("Connection", "close")
        self.end_headers()
        if self.path == "/drip":
            for _ in range(size):
                self.wfile.write(b".")
                self.server.release.wait(0.15)
            return
        self.wfile.write(self.path[1:4].encode().ljust(size, b".")[:size])

    def log_message(self, *a):
        pass


class Kept(unittest.TestCase):
    def setUp(self):
        self.host = Host()
        threading.Thread(target=self.host.serve_forever, daemon=True).start()
        self.addCleanup(self.host.server_close)
        self.addCleanup(self.host.shutdown)
        self.addCleanup(self.host.release.set)
        port = self.host.server_address[1]
        way = mock.patch("core.net.connection", side_effect=lambda scheme, host, _, timeout: http.client.HTTPConnection("127.0.0.1", port, timeout=timeout))
        self.way = way.start()
        self.addCleanup(way.stop)
        self.pool = iconpool.Pool("pictures.example", 3)
        self.addCleanup(self.pool._drop_idle)

    def test_many_pictures_over_one_connection_by_the_owners_way_out(self):
        for n in range(1, 9):
            self.assertEqual(self.pool.get(f"/n{n}", 10, 100), (200, f"n{n}".ljust(n, ".")[:n].encode()))
        self.assertEqual(self.host.opened, 1)
        self.assertEqual(self.way.call_args.args[:3], ("https", "pictures.example", 443), "core/net.connection: the proxy of the machine")

    def test_no_more_connections_at_once_than_the_limit(self):
        got = []
        asks = [threading.Thread(target=lambda: got.append(self.pool.get("/hold", 20, 100)[0]), daemon=True) for _ in range(12)]
        for t in asks:
            t.start()
        self.pool.warm(10)
        self.host.release.set()
        for t in asks:
            t.join(20)
        self.assertEqual(got, [200] * 12)
        self.assertLessEqual(self.host.most, 3)

    def test_a_connection_the_other_side_closed_is_opened_again_without_an_error(self):
        self.pool.get("/n5", 10, 100)
        self.host.socks[0].shutdown(socket.SHUT_RDWR)
        # the end has come to the kept connection; the host's own thread is no sign of it: on Windows it stays in recv
        self.assertTrue(select.select([self.pool._idle[0][0].sock], [], [], 10)[0])
        self.assertEqual(self.pool.get("/n6", 10, 100)[1], b"n6....")
        self.assertEqual(self.host.opened, 2)

    def test_a_kept_connection_that_went_silent_is_replaced_within_the_same_wait(self):
        self.pool.get("/n5", 10, 100)
        with mock.patch.object(iconpool, "STALE", 0.2):
            self.host.release.clear()
            threading.Timer(0.8, self.host.release.set).start()   # answered over the new connection
            self.assertEqual(self.pool.get("/hold", 10, 100)[0], 200)
        self.assertEqual(self.host.opened, 2)

    def test_the_second_try_is_the_last(self):
        self.pool.get("/n5", 10, 100)
        with self.assertRaises(OSError):
            self.pool.get("/cut", 10, 100)
        self.assertEqual(self.host.served, ["/n5", "/cut", "/cut"])
        with self.assertRaises(OSError):
            self.pool.get("/cut", 10, 100)
        self.assertEqual(self.host.served[3:], ["/cut"], "a new connection is not tried twice")
        self.assertEqual(self.pool.get("/n4", 10, 100)[1], b"n4..", "and no place is lost")

    def test_an_answer_over_the_limit_is_refused_and_does_not_spoil_the_next(self):
        self.pool.get("/n5", 10, 100)
        with self.assertRaises(OSError):
            self.pool.get("/n5000", 10, 100)
        self.assertEqual(self.pool.get("/n7", 10, 100), (200, b"n7....."))
        self.assertEqual(self.host.opened, 2, "the connection with the rest of the long answer is closed")
        self.assertEqual(self.pool.get("/n100", 10, 100)[1][:4], b"n10.", "exactly the limit is an answer")
        self.assertEqual(self.host.opened, 2)

    def test_an_answer_that_closes_the_connection_or_breaks_off_is_not_kept(self):
        self.assertEqual(self.pool.get("/bye", 10, 100), (200, b"bye"))
        self.assertEqual(self.pool._idle, [])
        with self.assertRaises(OSError):
            self.pool.get("/half", 10, 100)
        self.assertEqual(self.pool._idle, [])
        self.assertEqual(self.pool.get("/n3", 10, 100)[1], b"n3.")

    def test_the_wait_is_for_the_whole_answer_not_for_each_byte(self):
        with self.assertRaises(OSError):
            self.pool.get("/drip", 0.6, 100)
        self.assertEqual(self.pool._idle, [])
        self.host.release.set()
        self.assertEqual(self.pool.get("/drip", 10, 100)[1], b"." * 40)

    def test_an_unused_connection_is_closed_in_time(self):
        with mock.patch.object(iconpool, "IDLE", 0.2):
            self.pool.get("/n5", 10, 100)
            self.assertTrue(self.host.closed.acquire(timeout=10))
        self.assertEqual(self.pool._idle, [])
        self.assertEqual(self.pool.get("/n6", 10, 100)[1], b"n6....")

    def test_warmed_up_the_first_pictures_open_nothing(self):
        self.pool.warm(10)
        # each is opened by its own thread, which goes away when the places are all taken: the test takes none of them
        end = time.monotonic() + 10
        while len(self.pool._idle) < 3:
            self.assertLess(time.monotonic(), end)
            time.sleep(0.005)
        before = self.way.call_count
        self.pool.get("/n5", 10, 100)
        self.pool.warm(10)
        self.assertEqual((before, self.way.call_count), (3, 3))

    def test_a_way_out_that_does_not_work_is_an_oserror(self):
        for broken in (ValueError("the proxy setting is not an address"), OSError("refused"), http.client.BadStatusLine("x")):
            self.way.side_effect = broken
            with self.assertRaises(OSError):
                self.pool.get("/n5", 10, 100)


if __name__ == "__main__":
    unittest.main()
