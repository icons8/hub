"""hub-connect on the page (modules/connect/web.py, spec d3121692 §3.5, §4.4, §11): the real page server answers a
paired phone's connection — handed to it with the address `connect:<device>`, as modules/connect/link.py does — and
the owner's Settings → General → Devices.

- hello through the channel: the contract v 1, not local, the Files address of the channel, the phone app's floor;
  a device no longer listed is nobody (refused before any answer); a request from the network cannot name itself a
  device (the address is set in the process, a header changes nothing);
- the section's state, pairing (the QR link carries the shard, the route, the key's pin and a one-time code),
  unpairing, turning off;
- "Files" lets the phone app's own proxy frame it, and only for a connection that came through the channel."""
import tests  # noqa: F401 — keeps the machine's settings out
import http.client
import json
import os
import socket
import tempfile
import threading
import types
import unittest
import urllib.parse
from unittest import mock

from platforms import current

try:
    import cryptography  # noqa: F401
except ImportError:
    cryptography = None


@unittest.skipIf(cryptography is None, "no cryptography library")
class Page(unittest.TestCase):
    def setUp(self):
        from modules.connect import keys
        from modules.web.server import Web
        self.keys = keys
        self.state = tempfile.mkdtemp(prefix="connect-page-")
        self.addCleanup(current.rmtree, self.state)
        self.cfg = tempfile.mkdtemp(prefix="connect-cfg-")
        self.addCleanup(current.rmtree, self.cfg)
        # connect.json sits next to hub.json: HUB_CONFIG too, or the tests of one run share the temp folder's
        env = mock.patch.dict(os.environ, {"HUB_CONFIG_DIR": self.cfg, "HUB_CONFIG": os.path.join(self.cfg, "hub.json")})
        env.start()
        self.addCleanup(env.stop)
        s = keys.read(self.state)
        s.update(enabled=True, server="https://connect.example.test", shard="s1", shard_host="s1.connect.example.test")
        keys.write(self.state, s)
        self.route = keys.ensure(self.state, "s1.connect.example.test")
        self.dev = "d" * 26
        s = keys.read(self.state)
        s["devices"][self.dev] = {"name": "Pixel", "model": "Pixel 8", "os": "Android 15", "paired": 1, "last": 1}
        keys.write(self.state, s)
        self.web = Web(self.state)
        self.web.decide_wait = 0
        self.server = self.web.serve(port=0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.web.stop.set)

    def local(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        c.request(method, path, json.dumps(body) if body is not None else None,
                  {"Host": f"127.0.0.1:{self.port}", "X-Hub": "1", "Content-Type": "application/json"})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, json.loads(data or b"{}")

    def phone(self, path, dev=None, headers="", body=None):
        """a request on a connection the link hands to the page server as a paired device"""
        a, b = socket.socketpair()
        b.settimeout(20)
        self.server.process_request(b, ("connect:" + (dev or self.dev), 0))
        data = json.dumps(body).encode() if body is not None else b""
        method = "POST" if body is not None else "GET"
        extra = f"X-Hub: 1\r\nContent-Type: application/json\r\nContent-Length: {len(data)}\r\n" if body is not None else ""
        a.sendall(f"{method} {path} HTTP/1.1\r\nHost: {self.route}.s1.connect.example.test\r\n{headers}{extra}"
                  f"Connection: close\r\n\r\n".encode() + data)
        a.settimeout(20)
        out = b""
        while True:
            c = a.recv(65536)
            if not c:
                break
            out += c
        a.close()
        head, _, body = out.partition(b"\r\n\r\n")
        status = int(head.split(b" ")[1])
        try:
            return status, json.loads(body)
        except ValueError:
            return status, body

    def test_hello_through_the_channel(self):
        status, h = self.phone("/api/app/hello")
        self.assertEqual(status, 200, h)
        self.assertEqual((h["v"], h["local"], h["hub"]), (1, False, "main"))
        self.assertEqual(h["files"], f"https://{self.route}-f.s1.connect.example.test")
        self.assertIn("mobile_min", h)
        self.assertTrue(h["name"])
        self.assertEqual(h["waits"], 0)   # the app's icon says what the page's tab says: no question waits

    def test_a_hub_with_a_password_asks_the_phone_to_sign_in_first(self):
        # the contract the phone app reads (mobile Hello): 401 {code: "signin"} — not a break, the window shows the hub's
        # own form at "/"; signed in there (the cookie the app's proxy keeps), hello and the push register answer
        from core import pagepass
        with mock.patch.object(pagepass, "ROUNDS", 1000):
            pagepass.set_password("correct horse 1")
        status, h = self.phone("/api/app/hello")
        self.assertEqual((status, h.get("code")), (401, "signin"), h)
        status, _ = self.phone("/api/push/register", body={"token": "fcm:APA91b", "platform": "fcm", "mode": "asks"})
        self.assertEqual(status, 401)
        status, page = self.phone("/")
        self.assertEqual(status, 200)
        self.assertIn(b'action="/signin"', page)
        self.assertIn(b'type="password"', page)
        status, head = self.signin("wrong password")
        self.assertEqual(status, 401)   # the form again, with what was wrong
        status, head = self.signin("correct horse 1")
        self.assertEqual(status, 303, head)
        cookie = [x.split(":", 1)[1].strip().split(";")[0] for x in head.split("\r\n")
                  if x.lower().startswith("set-cookie:")]
        self.assertEqual(len(cookie), 1, head)
        status, h = self.phone("/api/app/hello", headers=f"Cookie: {cookie[0]}\r\n")
        self.assertEqual((status, h["v"]), (200, 1))
        status, got = self.phone("/api/push/register", headers=f"Cookie: {cookie[0]}\r\n",
                                 body={"token": "fcm:APA91b", "platform": "fcm", "mode": "asks"})
        self.assertEqual(status, 200, got)

    def signin(self, password):
        """the hub's form sent through the channel, as the app's proxy carries it: (status, the head)"""
        a, b = socket.socketpair()
        b.settimeout(20)
        self.server.process_request(b, ("connect:" + self.dev, 0))
        data = urllib.parse.urlencode({"password": password}).encode()
        a.sendall(f"POST /signin HTTP/1.1\r\nHost: {self.route}.s1.connect.example.test\r\n"
                  f"Content-Type: application/x-www-form-urlencoded\r\nContent-Length: {len(data)}\r\n"
                  f"Connection: close\r\n\r\n".encode() + data)
        a.settimeout(20)
        out = b""
        while True:
            c = a.recv(65536)
            if not c:
                break
            out += c
        a.close()
        head = out.partition(b"\r\n\r\n")[0].decode()
        return int(head.split(" ")[1]), head

    def test_hello_says_how_many_questions_wait_not_how_many_notices_are_open(self):
        sessions = [{"name": "a", "status": "waiting", "pending": [{"request_id": "1"}],
                     "requests": [{"state": "needs-owner", "tool": "t"}, {"state": "allowed", "tool": "u"}]},
                    {"name": "b", "status": "working", "pending": [{"request_id": "2"}], "requests": []}]
        alerts = [{"id": "n:core:x", "kind": "notice"}, {"id": "n:core:y", "kind": "notice"}]
        with mock.patch.object(self.web.push, "snapshot", return_value={"alerts": alerts, "sessions": sessions}):
            status, h = self.phone("/api/app/hello")
        self.assertEqual((status, h["waits"]), (200, 2))   # the tab's count: a card and a tool request of the one waiting session

    def test_a_device_no_longer_listed_is_nobody(self):
        status, _ = self.phone("/api/app/hello", dev="e" * 26)
        self.assertEqual(status, 403)
        s = self.keys.read(self.state)
        s["enabled"] = False                                    # off: every device is nobody
        self.keys.write(self.state, s)
        self.assertEqual(self.phone("/api/app/hello")[0], 403)

    def test_the_network_cannot_name_itself_a_device(self):
        # from this machine hello is not the channel's: no answer of the phone's contract, whatever the headers say
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        c.request("GET", "/api/app/hello", headers={"Host": f"127.0.0.1:{self.port}",
                                                    "X-Forwarded-For": "connect:" + self.dev})
        r = c.getresponse()
        body = r.read()
        c.close()
        self.assertFalse(r.status == 200 and b'"mobile_min"' in body)

    def test_the_list_of_phones_carries_the_title_and_the_models_name_for_each_row(self):
        # the server says what a row reads (modules/connect/models.py), the page only shows it: iOS names every iPhone
        # "iPhone" and sends "iPhone18,3", which read as an iOS version
        from modules.connect import keys
        s = keys.read(self.state)
        s["devices"]["i" * 26] = {"name": "iPhone", "model": "iPhone18,3", "os": "iOS 27.2.1", "paired": 2}
        s["devices"]["j" * 26] = {"name": "Work phone", "model": "iPhone18,3", "os": "iOS 27.2.1", "paired": 3}
        s["devices"]["k" * 26] = {"name": "iPhone", "model": "iPhone99,1", "os": "iOS 40", "paired": 4}
        keys.write(self.state, s)
        status, st = self.local("GET", "/api/connect")
        self.assertEqual(status, 200)
        self.assertEqual([(d["title"], d["model_name"], d["model"]) for d in st["devices"]],
                         [("Pixel", "Pixel 8", "Pixel 8"), ("iPhone 17", "", "iPhone18,3"),
                          ("Work phone", "iPhone 17", "iPhone18,3"), ("iPhone99,1", "", "iPhone99,1")])

    def test_section_pair_revoke_off(self):
        status, st = self.local("GET", "/api/connect")
        self.assertEqual(status, 200)
        self.assertTrue(st["enabled"])
        self.assertEqual([d["name"] for d in st["devices"]], ["Pixel"])
        status, got = self.local("POST", "/api/connect/pair", {})
        self.assertEqual(status, 200, got)
        u = urllib.parse.urlsplit(got["link"])
        # the audit (08.12): a scheme of the app's own any app on the phone may claim, and the camera hands the code to
        # whichever does. Now one https address on the server's domain (the app's Universal Links and App Links), and
        # everything after "#": a browser that opens it sends the server no code
        self.assertEqual(f"{u.scheme}://{u.netloc}{u.path}", "https://connect.example.test/pair")
        self.assertEqual(u.query, "")
        q = dict(urllib.parse.parse_qsl(u.fragment))
        self.assertEqual((q["v"], q["s"], q["r"], q["k"]), ("1", "s1.connect.example.test", self.route,
                                                            self.keys.pin(self.state)))
        self.assertGreaterEqual(len(q["t"]), 20)
        # the seconds the code lives, beside its end on the hub's clock: the page times its QR on its own clock
        self.assertIn(got["left"], (self.keys.PAIR_FOR - 1, self.keys.PAIR_FOR))
        self.assertEqual(self.local("POST", "/api/connect/revoke", {"device": self.dev})[0], 200)
        self.assertEqual(self.keys.read(self.state)["devices"], {})
        self.assertEqual(self.local("POST", "/api/connect/revoke", {"device": self.dev})[0], 404)
        self.assertEqual(self.local("POST", "/api/connect/off", {})[0], 200)
        self.assertFalse(self.keys.read(self.state)["enabled"])

    def test_pairing_after_the_server_changed_asks_the_new_one(self):
        """`hub remote connect server` drops the shard while the channel stays on: "Pair a phone" asks the new server
        for its shard (here it does not answer) instead of failing on the missing shard"""
        from modules.connect import cli
        self.assertEqual(cli.set_server(self.state, "https://127.0.0.1:9", again=True)[0], 0)
        status, got = self.local("POST", "/api/connect/pair", {})
        self.assertEqual(status, 409, got)
        self.assertIn("127.0.0.1:9", got["error"])

    def two(self, **more):
        s = self.keys.read(self.state)
        s.update(place="US", also=[{"url": "https://e1.connect.example.test", "shard": "e1",
                                    "s": "e1.connect.example.test", "place": "EU"}], **more)
        self.keys.write(self.state, s)

    def test_one_server_says_nothing_of_servers(self):
        self.assertNotIn("servers", self.phone("/api/app/hello")[1])
        self.assertNotIn("servers", self.local("GET", "/api/connect")[1])
        self.assertEqual(self.local("POST", "/api/connect/use", {"server": "e1"})[0], 404)
        self.assertEqual(self.local("POST", "/api/connect/switch", {"yes": True})[0], 409)

    def test_the_owner_chooses_the_server_and_the_phone_hears_the_order(self):
        s1, e1 = "s1.connect.example.test", "e1.connect.example.test"
        self.two()
        got = self.phone("/api/app/hello")[1]
        self.assertEqual(got["servers"], [s1, e1])
        self.assertEqual(got["files"], f"https://{self.route}-f.{s1}")      # Files keep the name of the pairing
        status, got = self.local("POST", "/api/connect/use", {"server": "e1"})
        self.assertEqual(status, 200, got)
        st = got["status"]
        self.assertEqual([(s["shard"], s["name"]) for s in st["servers"]], [("s1", "US"), ("e1", "Europe")])
        self.assertEqual((st["use"], st["now"], st["offer"]), ("e1", "e1", None))
        self.assertEqual(self.phone("/api/app/hello")[1]["servers"], [e1, s1])
        self.assertEqual(self.local("POST", "/api/connect/use", {"server": "x9"})[0], 404)
        self.assertEqual(self.local("POST", "/api/connect/use", {})[0], 404)

    def test_the_choice_made_on_the_phone_itself_is_kept(self):
        # the app shows the page through the channel: the choice comes from there, and the note "last seen" written into the
        # same file a moment later leaves it
        from modules.connect import link
        self.two()
        status, got = self.phone("/api/connect/use", body={"server": "e1"})
        self.assertEqual((status, got["status"]["use"]), (200, "e1"), got)
        link.Link(self.state, "page", self.server, dial=mock.Mock()).seen(self.dev)
        s = self.keys.read(self.state)
        self.assertEqual(s["use"], "e1")
        self.assertGreater(s["devices"][self.dev]["last"], 1)

    def test_the_offer_is_answered_once(self):
        self.two(use="e1", down={"shard": "e1", "to": "s1", "at": 1})
        self.assertEqual(self.local("GET", "/api/connect")[1]["offer"], {"server": "Europe", "to": "US"})
        self.assertEqual(self.local("POST", "/api/connect/switch", {"yes": 1})[0], 400)
        status, got = self.local("POST", "/api/connect/switch", {"yes": True})
        self.assertEqual((status, got["status"]["use"], got["status"]["now"], got["status"]["offer"]), (200, "e1", "s1", None))
        status, got = self.local("POST", "/api/connect/switch", {"yes": True})
        self.assertEqual(status, 409)
        self.assertIn("US", got["error"])

    def test_a_phone_registers_its_push_token_for_itself(self):
        status, got = self.phone("/api/push/register", body={"token": "fcm:APA91b", "platform": "fcm", "mode": "asks"})
        self.assertEqual(status, 200, got)
        meta = self.web.push.data["tokens"]["fcm:APA91b"]
        self.assertEqual((meta["via"], meta["platform"], meta["device"]), ("connect", "fcm", self.dev))
        status, _ = self.phone("/api/push/register", body={"token": "fcm:x", "platform": "sms"})
        self.assertEqual(status, 400)

    def test_files_lets_only_the_phone_app_frame_it(self):
        from modules.connect import web as connectweb
        self.assertEqual(connectweb.app_origins(types.SimpleNamespace(client_address=("connect:" + self.dev, 0))),
                         ["http://127.0.0.1:*"])
        self.assertEqual(connectweb.app_origins(types.SimpleNamespace(client_address=("127.0.0.1", 5))), [])
        self.assertEqual(connectweb.app_origins(types.SimpleNamespace(client_address=("203.0.113.9", 5))), [])


if __name__ == "__main__":
    unittest.main()
