"""hub-connect's server (connect/server.py, spec d3121692 §5): a phone reaches a hub through it, the server sees only names.

On loopback, no network and no DNS: the server on three free ports, a fake hub (its signed control WebSocket, a stream
per ticket with the HC1 line, a TLS server with its own self-signed certificate on the stream after the server's byte)
and a fake phone (TLS to `<route>.s1.<domain>` with the hub's key pinned). Cases: the name of a ClientHello (whole, in
parts, without a name, not TLS); signatures (good, wrong, repeated, off the clock); a page and Files through the
server; the pool serves the next connection without a new ticket; a hub that is not online — the phone's TCP is closed
and /v1/route says since when; a new control of the same route and role replaces the old; a blocked route; the
route's stream ceiling; /v1/hello names the shard for new hubs; a ticket shown twice or late is refused."""
import tests  # noqa: F401 — keeps the machine's settings out
import asyncio
import base64
import contextlib
import datetime
import hashlib
import importlib.util
import io
import json
import os
import secrets
import socket
import ssl
import tempfile
import threading
import time
import unittest
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
try:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.x509.oid import NameOID
except ImportError:          # the server's image has it; a hub without the bus may not
    x509 = None

# the server runs on Linux in its cluster (connect/splice.py takes fcntl; macOS has it too): elsewhere its tests are skipped
SERVER_HERE = importlib.util.find_spec("fcntl") is not None
NO_SERVER = "hub-connect's server needs fcntl (Linux, macOS)"


def server_module():
    spec = importlib.util.spec_from_file_location("connect_server", os.path.join(HERE, "connect", "server.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


DOMAIN = "hub-connect.test"


def client_hello(name):
    """the bytes of a real ClientHello for `name` (None — without SNI), made by ssl through memory BIOs"""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    i, o = ssl.MemoryBIO(), ssl.MemoryBIO()
    obj = ctx.wrap_bio(i, o, server_hostname=name)
    try:
        obj.do_handshake()
    except ssl.SSLWantReadError:
        pass
    return o.read()


class FakeHub:
    """A hub: Ed25519 key, a self-signed TLS certificate, a control WebSocket per role, a stream per ticket."""

    def __init__(self, test, srv, roles=("page",)):
        self.srv, self.ports = srv, srv.ports
        self.key = Ed25519PrivateKey.generate()
        self.pub = self.key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.route = srv.route_of(self.pub)
        tk = ec.generate_private_key(ec.SECP256R1())
        now = datetime.datetime.now(datetime.timezone.utc)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "hub")])
        crt = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(tk.public_key())
               .serial_number(1).not_valid_before(now - datetime.timedelta(minutes=5))
               .not_valid_after(now + datetime.timedelta(days=30)).sign(tk, hashes.SHA256()))
        d = tempfile.mkdtemp(prefix="connect-hub-")
        test.addCleanup(lambda: [os.remove(os.path.join(d, f)) for f in os.listdir(d)])
        cp, kp = os.path.join(d, "tls.crt"), os.path.join(d, "tls.key")
        with open(cp, "wb") as f:
            f.write(crt.public_bytes(serialization.Encoding.PEM))
        with open(kp, "wb") as f:
            f.write(tk.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                     serialization.NoEncryption()))
        self.pin = hashlib.sha256(tk.public_key().public_bytes(serialization.Encoding.DER,
                                                              serialization.PublicFormat.SubjectPublicKeyInfo)).digest()
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.minimum_version = ssl.TLSVersion.TLSv1_3
        self.tls.load_cert_chain(cp, kp)
        self.tickets = []
        self.msgs = []
        self.served = 0
        self.socks = {}
        self.stop = threading.Event()
        test.addCleanup(self.close)
        for role in roles:
            self.connect(role)

    def headers(self, method, target, body=b""):
        ts, nonce = int(time.time()), secrets.token_urlsafe(18)
        sig = self.key.sign(f"hub-connect-v1 {method} {target} {ts} {nonce} {hashlib.sha256(body).hexdigest()}"
                            .encode())
        return {"X-Hub-Key": base64.urlsafe_b64encode(self.pub).decode().rstrip("="), "X-Hub-Time": str(ts),
                "X-Hub-Nonce": nonce, "X-Hub-Sig": base64.urlsafe_b64encode(sig).decode().rstrip("=")}

    def connect(self, role, headers=None):
        target = f"/s1/v1/hub?role={role}"
        s = socket.create_connection(("127.0.0.1", self.ports[0]))
        h = headers or self.headers("GET", target)
        req = f"GET {target} HTTP/1.1\r\nHost: {DOMAIN}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n" \
              f"Sec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\nSec-WebSocket-Version: 13\r\n" + \
              "".join(f"{k}: {v}\r\n" for k, v in h.items()) + "\r\n"
        s.sendall(req.encode())
        head = b""
        while b"\r\n\r\n" not in head:
            c = s.recv(1)
            if not c:
                break
            head += c
        status = int(head.split(b" ")[1]) if head else 0
        if status != 101:
            s.close()
            return status
        self.socks[role] = s
        threading.Thread(target=self.read_control, args=(s, role), daemon=True).start()
        return 101

    def read_control(self, s, role):
        f = s.makefile("rb")
        try:
            while not self.stop.is_set():
                h = f.read(2)
                if len(h) < 2:
                    return
                ln = h[1] & 0x7F
                if ln == 126:
                    ln = int.from_bytes(f.read(2), "big")
                data = f.read(ln)
                if h[0] & 0x0F == 1:
                    msg = json.loads(data)
                    self.msgs.append((role, msg))
                    if msg.get("t") == "open":
                        for t in msg["tickets"]:
                            self.tickets.append(t)
                            threading.Thread(target=self.stream, args=(t,), daemon=True).start()
                elif h[0] & 0x0F == 8:
                    return
        except (OSError, ValueError):
            return

    def stream(self, ticket):
        s = socket.create_connection(("127.0.0.1", self.ports[2]))
        s.sendall(f"HC1 {ticket}\n".encode())
        if s.recv(1) != b"\x01":
            s.close()
            return
        try:
            t = self.tls.wrap_socket(s, server_side=True)
            req = t.recv(4096)
            if not req:
                return
            body = b"hub:" + req.split(b" ")[1]
            self.served += 1
            t.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(body) + body)
            t.close()
        except (OSError, ssl.SSLError):
            s.close()

    def close(self):
        self.stop.set()
        for s in self.socks.values():
            try:
                s.shutdown(socket.SHUT_RDWR)    # the reader's makefile keeps the descriptor open past close()
                s.close()
            except OSError:
                pass


def phone(test, ports, route, path="/", files=False, pin=None, timeout=10):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    host = f"{route}{'-f' if files else ''}.s1.{DOMAIN}"
    raw = socket.create_connection(("127.0.0.1", ports[1]), timeout=timeout)
    t = ctx.wrap_socket(raw, server_hostname=host)
    got = hashlib.sha256(x509.load_der_x509_certificate(t.getpeercert(binary_form=True)).public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).digest()
    if pin is not None:
        test.assertEqual(got, pin)
    t.sendall(f"GET {path} HTTP/1.1\r\nHost: {host}\r\n\r\n".encode())
    data = b""
    while True:
        c = t.recv(4096)
        if not c:
            break
        data += c
    return data.split(b"\r\n\r\n", 1)[1]


@unittest.skipIf(x509 is None, "no cryptography library")
@unittest.skipUnless(SERVER_HERE, NO_SERVER)
class TestClientHello(unittest.TestCase):
    def setUp(self):
        self.S = server_module()

    def test_name_whole_and_in_parts(self):
        hello = client_hello("abcdefghijklmnopqrstuvwxyz.s1.hub-connect.test")
        self.assertEqual(self.S.client_hello_name(hello), "abcdefghijklmnopqrstuvwxyz.s1.hub-connect.test")
        for cut in (3, 10, len(hello) - 1):
            with self.assertRaises(self.S.NeedMore):
                self.S.client_hello_name(hello[:cut])

    def test_no_name_and_not_tls(self):
        self.assertIsNone(self.S.client_hello_name(client_hello(None)))
        with self.assertRaises(ValueError):
            self.S.client_hello_name(b"GET / HTTP/1.1\r\n\r\n")

    def test_host_route(self):
        srv = self.S.Server(domain=DOMAIN, shard="s1")
        r = "a" * 26
        self.assertEqual(srv.host_route(f"{r}.s1.{DOMAIN}"), (r, "page"))
        self.assertEqual(srv.host_route(f"{r}-f.s1.{DOMAIN}"), (r, "files"))
        self.assertIsNone(srv.host_route(f"{r}.s2.{DOMAIN}"))       # another shard's name
        self.assertIsNone(srv.host_route(f"x.{r}.s1.{DOMAIN}"))
        self.assertIsNone(srv.host_route(None))


@unittest.skipIf(x509 is None, "no cryptography library")
@unittest.skipUnless(SERVER_HERE, NO_SERVER)
class TestService(unittest.TestCase):
    def setUp(self):
        self.S = server_module()
        self.loop = asyncio.new_event_loop()
        self.srv = self.S.Server(domain=DOMAIN, shard="s1", new_shard="s2")
        self.srv.route_of = self.S.route_of
        ready = threading.Event()

        def run():
            asyncio.set_event_loop(self.loop)
            self.loop.run_until_complete(self.srv.start("127.0.0.1", 0, 0, 0))
            ready.set()
            self.loop.run_forever()
        self.th = threading.Thread(target=run, daemon=True)
        self.th.start()
        ready.wait(5)
        self.addCleanup(self.stop)

    def stop(self):
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.th.join(5)

    def get(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.srv.ports[0]}{path}", timeout=5) as r:
            return json.loads(r.read())

    def wait(self, cond, timeout=5):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            if cond():
                return True
            time.sleep(0.02)
        return False

    def test_page_and_files_through_the_server(self):
        hub = FakeHub(self, self.srv, roles=("page", "files"))
        self.assertTrue(self.wait(lambda: len(hub.msgs) >= 2))
        self.assertEqual(phone(self, self.srv.ports, hub.route, "/api/app/hello", pin=hub.pin), b"hub:/api/app/hello")
        self.assertEqual(phone(self, self.srv.ports, hub.route, "/file", files=True, pin=hub.pin), b"hub:/file")

    def test_ready_names_the_place_and_the_neighbours(self):
        also = [{"url": f"https://e1.{DOMAIN}", "shard": "e1", "s": f"e1.{DOMAIN}", "place": "EU"}]
        hub = FakeHub(self, self.srv)
        self.assertTrue(self.wait(lambda: hub.msgs))
        self.assertNotIn("also", hub.msgs[0][1])                    # one server says nothing of others
        self.srv.near = self.S.near_of("US", json.dumps(also))
        second = FakeHub(self, self.srv)
        self.assertTrue(self.wait(lambda: second.msgs))
        self.assertEqual((second.msgs[0][1]["place"], second.msgs[0][1]["also"]), ("US", also))

    def test_a_wrong_list_of_neighbours_does_not_start(self):
        self.assertEqual(self.S.near_of(None, None), {})
        for place, also in (("us", None), (None, '[{"url": "http://e1.x.test", "shard": "e1", "s": "e1.x.test"}]'),
                            (None, '[{"url": "https://e1.x.test", "shard": "E1", "s": "e1.x.test"}]'),
                            (None, '[{"url": "https://e1.x.test", "shard": "e1", "s": "e2.x.test"}]')):
            with self.assertRaises(ValueError):
                self.S.near_of(place, also)

    def test_the_site_is_written_with_its_names_and_a_certificate_to_start_with(self):
        here = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "connect", "site", "setup.py")
        spec = importlib.util.spec_from_file_location("connect_site_setup", here)
        setup = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(setup)
        with tempfile.TemporaryDirectory(prefix="connect-site-") as d, contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(setup.main(["setup.py", "e1.x.test", "e1", d]), 0)
            with open(os.path.join(d, "envoy.yaml")) as f:
                text = f.read()
            self.assertIn('server_names: ["*.e1.x.test"]', text)
            self.assertIn("/(v1|e1)/.*", text)
            self.assertNotIn("@HOST@", text)
            crt = os.path.join(d, "live", "tls.crt")
            with open(crt, "rb") as f:
                first = f.read()
            self.assertEqual(setup.main(["setup.py", "e1.x.test", "e1", d]), 0)
            with open(crt, "rb") as f:
                self.assertEqual(f.read(), first)                   # the one that is there stays
            self.assertEqual(setup.main(["setup.py", "e1.x.test;x", "e1", d]), 2)

    def test_the_pool_serves_the_next_connection(self):
        hub = FakeHub(self, self.srv)
        self.assertTrue(self.wait(lambda: hub.msgs))
        phone(self, self.srv.ports, hub.route, "/one")
        self.assertTrue(self.wait(lambda: self.srv.stats()["pooled"] == self.S.POOL))
        purposes = []
        real = self.srv.give_tickets

        def given(r, role, purpose, n, waiter=None):
            purposes.extend([purpose] * max(n, 0))
            return real(r, role, purpose, n, waiter)
        self.srv.give_tickets = given
        self.assertEqual(phone(self, self.srv.ports, hub.route, "/two"), b"hub:/two")
        # no ticket for the phone itself — it was served by a stream opened ahead; one to refill the pool
        self.assertTrue(self.wait(lambda: purposes == ["pool"]))

    def test_offline_hub_and_route_status(self):
        r = "b" * 26
        with self.assertRaises((ConnectionError, ssl.SSLError, OSError)):
            phone(self, self.srv.ports, r, timeout=3)
        self.assertEqual(self.get(f"/v1/route/{r}"), {"online": False})
        hub = FakeHub(self, self.srv)
        self.assertTrue(self.wait(lambda: hub.msgs))
        self.assertEqual(self.get(f"/v1/route/{hub.route}"), {"online": True})
        hub.close()
        self.assertTrue(self.wait(lambda: not self.get(f"/v1/route/{hub.route}")["online"]))
        self.assertIn("since", self.get(f"/v1/route/{hub.route}"))

    def test_a_new_control_replaces_the_old(self):
        hub = FakeHub(self, self.srv)
        self.assertTrue(self.wait(lambda: hub.msgs))
        first = hub.socks["page"]
        self.assertEqual(hub.connect("page"), 101)
        self.assertTrue(self.wait(lambda: ("page", {"t": "bye", "why": "replaced"}) in hub.msgs))
        self.assertIsNot(first, hub.socks["page"])
        self.assertEqual(phone(self, self.srv.ports, hub.route, "/after"), b"hub:/after")

    def test_signatures(self):
        hub = FakeHub(self, self.srv, roles=())
        good = hub.headers("GET", "/s1/v1/hub?role=page")
        self.assertEqual(hub.connect("page", dict(good, **{"X-Hub-Sig": base64.urlsafe_b64encode(
            b"\0" * 64).decode()})), 401)
        self.assertEqual(hub.connect("page", hub.headers("GET", "/s1/v1/hub?role=files")), 401)  # signed another path
        old = dict(hub.headers("GET", "/s1/v1/hub?role=page"), **{"X-Hub-Time": str(int(time.time()) - 3600)})
        self.assertEqual(hub.connect("page", old), 401)
        self.assertEqual(hub.connect("page", good), 101)
        hub.socks["page"].shutdown(socket.SHUT_RDWR)
        self.assertEqual(hub.connect("page", good), 401)          # the same nonce again

    def test_blocked_route(self):
        hub = FakeHub(self, self.srv, roles=())
        self.srv.block.add(hub.route)
        self.assertEqual(hub.connect("page"), 403)

    def test_route_stream_ceiling(self):
        self.srv.limits["streams_route"] = 0
        hub = FakeHub(self, self.srv)
        self.assertTrue(self.wait(lambda: hub.msgs))
        with self.assertRaises((ConnectionError, ssl.SSLError, OSError)):
            phone(self, self.srv.ports, hub.route, timeout=3)
        self.assertEqual(hub.served, 0)

    def test_hello_names_the_shard_for_new_hubs(self):
        h = self.get("/v1/hello")
        self.assertEqual((h["v"], h["shard"], h["s"]), (1, "s2", f"s2.{DOMAIN}"))

    def test_a_ticket_twice_or_unknown(self):
        hub = FakeHub(self, self.srv)
        self.assertTrue(self.wait(lambda: hub.msgs))
        for line in (b"HC1 " + b"x" * 22 + b"\n", b"NOPE\n"):
            s = socket.create_connection(("127.0.0.1", self.srv.ports[2]), timeout=3)
            s.sendall(line)
            try:
                got = s.recv(1)
            except ConnectionResetError:             # closed with the line unread: a reset, also a refusal
                got = b""
            self.assertEqual(got, b"")
            s.close()

    def test_healthz(self):
        h = self.get("/healthz")
        self.assertTrue(h["ok"])
        self.assertEqual(h["streams"], 0)

    def raw(self, path):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.srv.ports[0]}{path}", timeout=5) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def test_the_pairing_link_opened_in_a_browser_is_words_only(self):
        # the audit (08.12): the hub's QR is now https://<this host>/pair#<code>; a phone without the app (or a camera
        # that would not hand it over) opens this page — no script to read the "#" part, no analytics, no redirect into
        # a scheme another app could claim, nothing kept in a cache or handed on as a referrer
        status, h, body = self.raw("/pair")
        self.assertEqual(status, 200)
        self.assertTrue(h["Content-Type"].startswith("text/html"))
        self.assertNotIn(b"<script", body.lower())
        self.assertNotIn(b"http", body.lower())                       # no link, no image, no redirect anywhere
        self.assertNotIn(b"icons8-hub:", body)
        self.assertIn("default-src 'none'", h["Content-Security-Policy"])
        self.assertNotIn("script-src", h["Content-Security-Policy"])
        self.assertEqual((h["Referrer-Policy"], h["Cache-Control"]), ("no-referrer", "no-store"))

    def test_the_link_is_tied_to_the_app_the_operator_names(self):
        # no app named: the domain hands the link to nobody (404), not to any app
        self.assertEqual(self.raw("/.well-known/apple-app-site-association")[0], 404)
        self.assertEqual(self.raw("/.well-known/assetlinks.json")[0], 404)
        cert = ":".join(["AB"] * 32)
        self.srv.apps = self.S.app_files(["ABCDE12345.com.example.hub"], {"com.example.hub": [cert]})
        status, h, body = self.raw("/.well-known/apple-app-site-association")
        self.assertEqual((status, h["Content-Type"]), (200, "application/json"))
        self.assertEqual(json.loads(body), {"applinks": {"details": [{"appIDs": ["ABCDE12345.com.example.hub"],
                         "components": [{"/": "/pair", "comment": "a hub's pairing QR"}]}]}})
        status, _, body = self.raw("/.well-known/assetlinks.json")
        self.assertEqual(json.loads(body), [{"relation": ["delegate_permission/common.handle_all_urls"],
                         "target": {"namespace": "android_app", "package_name": "com.example.hub",
                                    "sha256_cert_fingerprints": [cert]}}])
        for ios, android in ((["com.example.hub"], {}), ([], {"com.example.hub": ["ab:cd"]}), ([], {"hub": [cert]}),
                             ([], {"com.example.hub": []})):
            with self.assertRaises(ValueError):
                self.S.app_files(ios, android)


if __name__ == "__main__":
    unittest.main()
