"""hub-connect: the cases the code review of 07.12 found (each fails on the code before its fix).

- the server: a route's bytes of the day survive the hub's reconnect; pool tickets the hub never showed stop counting,
  so the pool refills; a WebSocket message split into many frames is capped as a whole; a Content-Length that is no
  number is a 400, not a dropped connection;
- the hub: the control is pinged every PING seconds even while the server keeps sending; connect.json is changed under
  a lock — a device unpaired while another process updates its «last seen» stays unpaired; pairing is closed while the
  channel is off and turning it off drops the code waiting;
- the page: a hub without an APNs key of its own announces pushes when the phone's channel is on."""
import tests  # noqa: F401 — keeps the machine's settings out
import asyncio
import json
import os
import socket
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

from tests.test_connect_service import DOMAIN, NO_SERVER, SERVER_HERE, server_module

try:
    import cryptography  # noqa: F401
except ImportError:
    cryptography = None


@unittest.skipUnless(SERVER_HERE, NO_SERVER)
class ServerCases(unittest.TestCase):
    def setUp(self):
        self.S = server_module()
        self.t = [1_000_000.0]
        self.srv = self.S.Server(domain=DOMAIN, shard="s1", clock=lambda: self.t[0], limits={"bytes_route_day": 1000})

    def test_the_day_survives_a_reconnect(self):
        r = self.srv.route("a" * 26)
        self.assertFalse(self.srv.over_day(r, 900))
        self.srv.routes.pop(r.name)                       # the hub went away: its Route is dropped
        r2 = self.srv.route("a" * 26)                     # and came back
        self.assertTrue(self.srv.over_day(r2, 200))

    def test_tickets_never_shown_stop_counting(self):
        r = self.srv.route("b" * 26)
        sent = []
        r.controls["page"] = types.SimpleNamespace(send=sent.append)
        r.active_until = self.t[0] + 300
        self.srv.top_up(r, "page")
        self.assertEqual(len(sent[-1]["tickets"]), self.S.POOL)
        self.srv.top_up(r, "page")                        # all four outstanding: nothing more
        self.assertEqual(len(sent), 1)
        for t in sent[0]["tickets"]:
            self.srv.tickets.pop(t)                       # never shown, dropped by the janitor
        self.srv.top_up(r, "page")
        self.assertEqual(len(sent[-1]["tickets"]), self.S.POOL)

    def test_a_message_of_many_frames_is_capped(self):
        async def run():
            reader = asyncio.StreamReader()
            frame = bytes([0x01, 0x80 | 126]) + (60000).to_bytes(2, "big") + b"\0\0\0\0" + b"x" * 60000
            more = bytes([0x00, 0x80 | 126]) + (60000).to_bytes(2, "big") + b"\0\0\0\0" + b"x" * 60000
            reader.feed_data(frame + more)
            with self.assertRaises(ValueError):
                await self.S.ws_read(reader)
        asyncio.run(run())

    def test_empty_fragments_are_capped_too(self):
        async def run():
            reader = asyncio.StreamReader()
            reader.feed_data(bytes([0x01, 0x80]) + b"\0\0\0\0" + (bytes([0x00, 0x80]) + b"\0\0\0\0") * 1000)
            with self.assertRaises(ValueError):
                await self.S.ws_read(reader)
        asyncio.run(run())

    def test_a_proxy_header_names_the_phone(self):
        srv = self.S.Server(domain=DOMAIN, shard="s1", proxy=True)

        async def run(header):
            a, b = socket.socketpair()
            b.sendall(header + b"\x16\x03\x01rest")
            a.setblocking(False)
            got = await srv.proxy_header(a)
            left = a.recv(100)
            a.close()
            b.close()
            return got, left
        v4 = self.S.PROXY_SIG + bytes([0x21, 0x11]) + (12).to_bytes(2, "big") + bytes([203, 0, 113, 9, 10, 0, 0, 1]) \
            + (51000).to_bytes(2, "big") + (443).to_bytes(2, "big")
        self.assertEqual(asyncio.run(run(v4)), ("203.0.113.9", b"\x16\x03\x01rest"))   # the ClientHello untouched
        self.assertEqual(asyncio.run(run(b"\x16\x03\x01" + b"x" * 20))[0], None)       # no header: refused
        local = self.S.PROXY_SIG + bytes([0x20, 0x00]) + (0).to_bytes(2, "big")
        self.assertEqual(asyncio.run(run(local))[0], None)

    def test_a_content_length_that_is_no_number(self):
        loop = asyncio.new_event_loop()
        ready = threading.Event()

        def run():
            asyncio.set_event_loop(loop)
            loop.run_until_complete(self.srv.start("127.0.0.1", 0, 0, 0))
            ready.set()
            loop.run_forever()
        threading.Thread(target=run, daemon=True).start()
        ready.wait(5)
        self.addCleanup(lambda: loop.call_soon_threadsafe(loop.stop))
        for bad in ("abc", "-1"):
            s = socket.create_connection(("127.0.0.1", self.srv.ports[0]), timeout=5)
            s.sendall(f"GET /healthz HTTP/1.1\r\nContent-Length: {bad}\r\n\r\n".encode())
            self.assertTrue(s.recv(100).startswith(b"HTTP/1.1 400"), bad)
            s.close()


@unittest.skipIf(cryptography is None, "no cryptography library")
class HubCases(unittest.TestCase):
    def setUp(self):
        from modules.connect import keys, link
        self.keys, self.link = keys, link
        self.tmp = tempfile.mkdtemp(prefix="connect-review-")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)
        os.makedirs(os.path.join(self.tmp, "conf"))
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": os.path.join(self.tmp, "conf", "hub.json")})
        env.start()
        self.addCleanup(env.stop)
        keys.ensure(self.state)
        s = keys.read(self.state)
        s["enabled"] = True
        s["devices"]["d" * 26] = {"name": "Pixel", "last": 0}
        keys.write(self.state, s)

    def test_pings_go_while_the_server_keeps_sending(self):
        link = self.link

        class Chatty:
            """a control socket the server writes to every 50 ms; what the hub sends is kept"""
            def __init__(self):
                self.sent, self.buf = [], b""

            def settimeout(self, t):
                pass

            def recv(self, n):
                if not self.buf:
                    time.sleep(0.05)
                    body = b'{"t":"noise"}'
                    self.buf = bytes([0x81, len(body)]) + body
                out, self.buf = self.buf[:n], self.buf[n:]
                return out

            def sendall(self, b):
                self.sent.append(b)

            def close(self):
                pass
        sock = Chatty()
        lk = link.Link(self.state, "page", lambda t, d: None, dial=types.SimpleNamespace(control=lambda k, r: sock, shard="s1"))
        with mock.patch.object(link, "PING", 0.2):
            th = threading.Thread(target=lk.main.run_once, args=(lk.dial_given,), daemon=True)
            th.start()
            until = time.monotonic() + 10
            while time.monotonic() < until and sum(1 for b in sock.sent if b[0] == 0x89) < 3:
                time.sleep(0.05)
            lk.stop.set()
            th.join(2)
        # three pings while a frame came every 50 ms — before, a ping went only after 25 s of silence
        self.assertGreaterEqual(sum(1 for b in sock.sent if b[0] == 0x89), 3)

    def test_an_unpaired_device_stays_unpaired(self):
        lk = self.link.Link(self.state, "page", lambda t, d: None)
        real = self.keys.read
        calls = []

        def read(state_dir, **kw):   # strict=… from editing()
            got = real(state_dir, **kw)
            if not calls:                                 # between seen()'s look and its write, the bot unpairs
                calls.append(1)
                self.keys.revoke(state_dir, "d" * 26)
            return got
        with mock.patch.object(self.keys, "read", read):
            lk.seen("d" * 26)
        self.assertNotIn("d" * 26, real(self.state)["devices"])

    def test_pairing_is_closed_while_off(self):
        from modules.connect import cli
        code, _ = self.keys.new_code(self.state)
        cli.turn_off(self.state)
        self.assertNotIn("pair", self.keys.read(self.state))
        s = self.keys.read(self.state)
        s["pair"] = {"hash": __import__("hashlib").sha256(code.encode()).hexdigest(), "until": time.time() + 60}
        self.keys.write(self.state, s)                    # even a code that is still there
        self.assertEqual(self.keys.pair(self.state, {"token": code, "csr": ""}), (403, {"code": "pair_token"}))


@unittest.skipIf(cryptography is None, "no cryptography library")
class PageCases(unittest.TestCase):
    def test_pushes_are_announced_without_an_apns_key(self):
        from modules.connect import keys
        from modules.web.server import Web
        tmp = tempfile.mkdtemp(prefix="connect-feat-")
        state = os.path.join(tmp, "state")
        os.makedirs(state)
        os.makedirs(os.path.join(tmp, "conf"))
        with mock.patch.dict(os.environ, {"HUB_CONFIG": os.path.join(tmp, "conf", "hub.json")}):
            web = Web(state)
            self.assertNotIn("push.connect", web.with_clock({"sessions": []})["features"])
            s = keys.read(state)
            s["enabled"] = True
            keys.write(state, s)
            got = web.with_clock({"sessions": []})["features"]
            self.assertIn("push.connect", got)
            # «push» stays the direct path's: a client on the LAN must not be offered what /api/push/register refuses
            self.assertNotIn("push", got)
            web.stop.set()


if __name__ == "__main__":
    unittest.main()
