"""hub-connect on the hub's side (modules/connect, spec d3121692 §3–§4): a phone pairs, then reaches the page's HTTP
server through the hub-connect server with its own certificate; the core's provider names the device; a revocation
closes what is open and refuses what comes next.

The stand of the spec (§11): the server (connect/server.py), the hub's link and a fake phone on 127.0.0.1, no network,
no DNS — the name goes in `server_hostname`. The hub's settings live in a temporary folder (HUB_CONFIG)."""
import tests  # noqa: F401 — keeps the machine's settings out
import asyncio
import hashlib
import http.server
import json
import os
import socket
import ssl
import tempfile
import threading
import time
import unittest
from unittest import mock

from tests.test_connect_service import DOMAIN, NO_SERVER, SERVER_HERE, server_module

try:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
except ImportError:
    x509 = None


BIG = 16 << 20


class DialedSocket(unittest.TestCase):
    """What a connection to the server is set to before anything is said on it."""

    def test_small_writes_do_not_wait_for_each_other(self):
        # the end of an answer waited for the far side's confirmation of the writes before it (Nagle): a round trip more
        from modules.connect import link
        ls = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(ls.close)
        dial = link.Dial(f"https://127.0.0.1:{ls.getsockname()[1]}", "s1")
        seen = []

        def wrap(raw, server_hostname):
            self.addCleanup(raw.close)
            seen.append((raw.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY), server_hostname))
            return raw
        with mock.patch.object(dial, "ctx", mock.Mock(wrap_socket=wrap)):
            dial.tls()
        self.assertEqual([(bool(on), host) for on, host in seen], [(True, "127.0.0.1")])   # set on the plain socket, before TLS


class ResetOnFin:
    """The entrance as Envoy's HTTP CONNECT tunnel behaves (P1 of 07.12): the hub's streams pass through it to the
    server, and a half-close of the hub ends the whole tunnel — the server's side gets a reset, whatever it still held
    for the phone is lost."""

    def __init__(self, to_port):
        self.to = to_port
        self.ls = socket.create_server(("127.0.0.1", 0))
        self.port = self.ls.getsockname()[1]
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            try:
                hub, _ = self.ls.accept()
            except OSError:
                return
            srv = socket.create_connection(("127.0.0.1", self.to))
            held, ended = [], threading.Event()            # what the entrance holds for the server, as Envoy does
            threading.Thread(target=self.from_hub, args=(hub, srv, held, ended), daemon=True).start()
            threading.Thread(target=self.to_server, args=(srv, held, ended), daemon=True).start()
            threading.Thread(target=self.back, args=(srv, hub), daemon=True).start()

    def from_hub(self, hub, srv, held, ended):
        try:
            while True:
                data = hub.recv(65536)
                if not data:
                    break
                held.append(data)
        except OSError:
            pass
        ended.set()        # the hub's FIN: the tunnel ends — what is held is dropped, both sides reset
        held.clear()
        for s in (hub, srv):
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\x00\x00\x00\x00\x00\x00\x00")
                s.close()
            except OSError:
                pass

    def to_server(self, srv, held, ended):
        while not ended.is_set():
            if not held:
                ended.wait(0.005)
                continue
            try:
                srv.sendall(held.pop(0))
            except (OSError, IndexError):
                return

    def back(self, srv, hub):
        try:
            while True:
                data = srv.recv(65536)
                if not data:
                    break
                hub.sendall(data)
        except OSError:
            return
        for s in (srv, hub):
            try:
                s.close()
            except OSError:
                pass

    def close(self):
        self.ls.close()


class Seen(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        from core import remote
        who = remote.identify(self.server.state_dir, self.headers.get("Host"), self.client_address[0], self.headers)
        body = json.dumps({"path": self.path, "peer": self.client_address[0], "who": who}).encode()
        if self.path == "/big":
            self.send_response(200)
            self.send_header("Content-Length", str(BIG))
            self.end_headers()
            for i in range(BIG // 65536):
                self.wfile.write(bytes([i % 251]) * 65536)
            return
        if self.path == "/slow":
            self.send_response(200)
            self.send_header("Content-Length", str(10 ** 9))
            self.end_headers()
            try:
                while True:
                    self.wfile.write(b"x" * 65536)
                    time.sleep(0.05)
            except OSError:
                return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class Page(http.server.ThreadingHTTPServer):
    daemon_threads = True
    conn_timeout = 30


@unittest.skipIf(x509 is None, "no cryptography library")
@unittest.skipUnless(SERVER_HERE, NO_SERVER)
class TestLink(unittest.TestCase):
    def setUp(self):
        from modules.connect import keys, link
        self.keys, self.link = keys, link
        self.tmp = tempfile.mkdtemp(prefix="connect-link-")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": os.path.join(self.tmp, "conf", "hub.json")})
        env.start()
        self.addCleanup(env.stop)
        os.makedirs(os.path.join(self.tmp, "conf"))
        # the server
        S = server_module()
        self.srv = S.Server(domain=DOMAIN, shard="s1")
        self.loop = asyncio.new_event_loop()
        ready = threading.Event()

        def run():
            asyncio.set_event_loop(self.loop)
            self.loop.run_until_complete(self.srv.start("127.0.0.1", 0, 0, 0))
            ready.set()
            self.loop.run_forever()
        threading.Thread(target=run, daemon=True).start()
        ready.wait(5)
        self.addCleanup(lambda: self.loop.call_soon_threadsafe(self.loop.stop))
        # the hub: on, keys, the page's HTTP server, the link
        s = keys.read(self.state)
        s.update(enabled=True, server="https://hub-connect.test", shard="s1")
        keys.write(self.state, s)
        self.route = keys.ensure(self.state, f"s1.{DOMAIN}")
        self.page = Page(("127.0.0.1", 0), Seen)
        self.page.state_dir = self.state
        self.addCleanup(self.page.server_close)

        def dispatch(t, dev):
            self.page.process_request(t, (link.PEER + dev, 0))
        dial = link.DirectDial("127.0.0.1", self.srv.ports[0], self.srv.ports[2], "s1")
        self.lk = link.Link(self.state, "page", dispatch, dial=dial, hub_name=lambda: "maps hub").start()
        self.addCleanup(self.lk.close)
        until = time.monotonic() + 10
        while time.monotonic() < until and not self.lk.state["online"]:
            time.sleep(0.05)
        self.assertTrue(self.lk.state["online"], self.lk.state)
        self.pin = hashlib.sha256(self._spki(open(keys.path(self.state, "tls.crt"), "rb").read(), pem=True)).digest()
        # the phone's device key, written for ssl
        self.dev_key = ec.generate_private_key(ec.SECP256R1())
        self.kp = os.path.join(self.tmp, "dev.key")
        with open(self.kp, "wb") as f:
            f.write(self.dev_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                               serialization.NoEncryption()))

    def _spki(self, data, pem=False):
        c = x509.load_pem_x509_certificate(data) if pem else x509.load_der_x509_certificate(data)
        return c.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)

    def tls(self, cert=None):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE        # the trust is the pin below
        if cert:
            ctx.load_cert_chain(cert, self.kp)
        raw = socket.create_connection(("127.0.0.1", self.srv.ports[1]), timeout=10)
        t = ctx.wrap_socket(raw, server_hostname=f"{self.route}.s1.{DOMAIN}")
        self.assertEqual(hashlib.sha256(self._spki(t.getpeercert(binary_form=True))).digest(), self.pin)
        return t

    def request(self, t, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else b""
        t.sendall(f"{method} {path} HTTP/1.1\r\nHost: {self.route}.s1.{DOMAIN}\r\nContent-Length: {len(data)}\r\n"
                  f"Connection: close\r\n\r\n".encode() + data)
        out = b""
        while True:
            try:
                c = t.recv(65536)
            except (ssl.SSLError, OSError):
                break
            if not c:
                break
            out += c
        head, _, rest = out.partition(b"\r\n\r\n")
        return int(head.split(b" ")[1]) if head else 0, json.loads(rest) if rest else None

    def csr(self):
        req = (x509.CertificateSigningRequestBuilder()
               .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "phone")]))
               .sign(self.dev_key, hashes.SHA256()))
        return req.public_bytes(serialization.Encoding.PEM).decode()

    def paired(self):
        code, _ = self.keys.new_code(self.state)
        status, ans = self.request(self.tls(), "POST", "/connect/v1/pair",
                                   {"v": 1, "token": code, "csr": self.csr(), "name": "Pixel", "model": "Pixel 8",
                                    "os": "Android 15", "push_key": "A" * 43})
        self.assertEqual(status, 200, ans)
        cp = os.path.join(self.tmp, "dev.crt")
        with open(cp, "w") as f:
            f.write(ans["cert"])
        return ans, cp

    def test_pair_then_the_page_names_the_device(self):
        ans, cp = self.paired()
        self.assertEqual(ans["hub"], "maps hub")
        self.assertEqual(ans["status"], f"https://hub-connect.test/v1/route/{self.route}")
        status, got = self.request(self.tls(cp), "GET", "/api/app/hello")
        self.assertEqual(status, 200)
        self.assertEqual(got["peer"], "connect:" + ans["device"])
        self.assertEqual(got["who"], {"local": False, "provider": "connect", "who": "device:" + ans["device"]})
        dev = self.keys.read(self.state)["devices"][ans["device"]]
        self.assertEqual((dev["name"], dev["model"], dev["os"]), ("Pixel", "Pixel 8", "Android 15"))
        self.assertNotIn("pair", self.keys.read(self.state))          # the code is spent

    def test_the_tail_of_a_long_answer_survives_an_entrance_that_resets_on_fin(self):
        ans, cp = self.paired()
        entrance = ResetOnFin(self.srv.ports[2])
        self.addCleanup(entrance.close)
        self.lk.dial_given.stream_port = entrance.port   # new streams of the hub go through the entrance
        done = threading.Event()                          # the streams opened ahead without it are dropped

        def drop():
            self.srv.drop_role(self.srv.routes[self.route], "page")
            done.set()
        self.loop.call_soon_threadsafe(drop)
        self.assertTrue(done.wait(5))
        t = self.tls(cp)
        t.sendall(f"GET /big HTTP/1.1\r\nHost: {self.route}.s1.{DOMAIN}\r\nConnection: close\r\n\r\n".encode())
        threading.Event().wait(1.5)     # portable: the phone reads late, the answer waits in the buffers on the way
        t.settimeout(30)
        got = b""
        try:   # as a phone's HTTP client: the answer's length, then it closes — the hub learns of the end from that
            while b"\r\n\r\n" not in got or len(got.partition(b"\r\n\r\n")[2]) < BIG:
                c = t.recv(1 << 20)
                if not c:
                    break
                got += c
        except (ssl.SSLError, OSError):
            pass
        t.close()
        head, _, body = got.partition(b"\r\n\r\n")
        self.assertTrue(head.startswith(b"HTTP/1.0 200") or head.startswith(b"HTTP/1.1 200"), head[:40])
        self.assertEqual(len(body), BIG)

    def test_without_a_certificate_only_pairing(self):
        self.assertEqual(self.request(self.tls(), "GET", "/"), (403, {"code": "device_needed"}))

    def test_wrong_codes_close_pairing(self):
        self.keys.new_code(self.state)
        for _ in range(5):
            self.assertEqual(self.request(self.tls(), "POST", "/connect/v1/pair", {"v": 1, "token": "x" * 22,
                                                                                    "csr": self.csr()})[0], 403)
        code, _ = self.keys.new_code(self.state)
        self.assertEqual(self.request(self.tls(), "POST", "/connect/v1/pair", {"v": 1, "token": code,
                                                                                "csr": self.csr()}),
                         (429, {"code": "pair_rate"}))

    def test_a_code_lives_two_minutes_and_a_new_one_voids_it(self):
        # the audit (08.12): the QR's code is a key to the owner's page while it lives — ten minutes were far more than
        # the camera, the app's question and its request take. Two minutes, and the last QR shown is the only one good
        t0 = time.time()
        old, until = self.keys.new_code(self.state, now=t0)
        self.assertEqual(until, t0 + 120)
        new, _ = self.keys.new_code(self.state, now=t0 + 1)
        self.assertEqual(self.keys.pair(self.state, {"token": old, "csr": self.csr()}, now=t0 + 2),
                         (403, {"code": "pair_token"}))
        self.assertEqual(self.keys.pair(self.state, {"token": new, "csr": self.csr()}, now=t0 + 122),
                         (403, {"code": "pair_token"}))
        late, _ = self.keys.new_code(self.state, now=t0 + 200)
        self.assertEqual(self.keys.pair(self.state, {"token": late, "csr": self.csr()}, now=t0 + 319)[0], 200)

    def test_a_code_once(self):
        code, _ = self.keys.new_code(self.state)
        body = {"v": 1, "token": code, "csr": self.csr()}
        self.assertEqual(self.request(self.tls(), "POST", "/connect/v1/pair", body)[0], 200)
        self.assertEqual(self.request(self.tls(), "POST", "/connect/v1/pair", body), (403, {"code": "pair_token"}))

    def test_revocation_closes_what_is_open_and_refuses_the_next(self):
        ans, cp = self.paired()
        t = self.tls(cp)
        t.sendall(f"GET /slow HTTP/1.1\r\nHost: {self.route}.s1.{DOMAIN}\r\n\r\n".encode())
        self.assertTrue(t.recv(4096))
        self.assertTrue(self.keys.revoke(self.state, ans["device"]))
        t.settimeout(30)              # far past the watch's second: the end must come from the hub, not this timeout
        how = "eof"
        try:
            while t.recv(65536):
                pass
        except TimeoutError:
            how = "timeout"
        except (ssl.SSLError, OSError):
            how = "closed"
        self.assertNotEqual(how, "timeout")
        self.assertEqual(self.request(self.tls(cp), "GET", "/"), (403, {"code": "device_revoked"}))

    def test_a_certificate_of_another_authority(self):
        other = ec.generate_private_key(ec.SECP256R1())
        import datetime
        now = datetime.datetime.now(datetime.timezone.utc)
        crt = (x509.CertificateBuilder()
               .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "phone")]))
               .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "devices")]))
               .public_key(self.dev_key.public_key()).serial_number(7)
               .not_valid_before(now - datetime.timedelta(minutes=5)).not_valid_after(now + datetime.timedelta(days=1))
               .sign(other, hashes.SHA256()))
        cp = os.path.join(self.tmp, "forged.crt")
        with open(cp, "wb") as f:
            f.write(crt.public_bytes(serialization.Encoding.PEM))
        status, _ = self.request(self.tls(cp), "GET", "/")
        self.assertEqual(status, 0)                    # the handshake fails: no HTTP answer at all

    def test_status_file(self):
        with open(os.path.join(self.state, "connect-status-page.json")) as f:
            st = json.load(f)
        self.assertTrue(st["online"])
        self.assertEqual(st["role"], "page")


@unittest.skipIf(x509 is None, "no cryptography library")
class TestKeys(unittest.TestCase):
    def setUp(self):
        from modules.connect import keys
        self.keys = keys
        self.tmp = tempfile.mkdtemp(prefix="connect-keys-")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)
        os.makedirs(os.path.join(self.tmp, "conf"))
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": os.path.join(self.tmp, "conf", "hub.json")})
        env.start()
        self.addCleanup(env.stop)
        # a build's own server (modules/private.json of an embed) is not part of these cases: none named anywhere
        # is the starting point; test_the_build_names_the_server brings its own
        nobody = mock.patch("core.embed.file", lambda rel, repo=None: None)
        nobody.start()
        self.addCleanup(nobody.stop)

    def test_reset_keeps_the_route_and_changes_the_pin(self):
        r = self.keys.ensure(self.state, "s1.example.test")
        k = self.keys.pin(self.state)
        s = self.keys.read(self.state)
        s["devices"]["x" * 26] = {"name": "old"}
        self.keys.write(self.state, s)
        self.assertEqual(self.keys.reset(self.state, "s1.example.test"), r)
        self.assertNotEqual(self.keys.pin(self.state), k)
        self.assertEqual(self.keys.read(self.state)["devices"], {})

    def test_a_failed_read_does_not_unpair_the_phones(self):
        """connect.json that cannot be read now (too many open files): an edit raises instead of writing the defaults
        over it, the push module and the channel keep the phones; a broken file is kept aside and the channel starts
        afresh (no edit is refused for good); a missing file is a fresh one."""
        s = self.keys.read(self.state)
        s.update(enabled=True, devices={"d" * 26: {"name": "phone"}})
        self.keys.write(self.state, s)
        path = self.keys.settings_path(self.state)
        with open(path, encoding="utf-8") as f:
            kept = f.read()
        real = open

        def emfile(file, *a, **kw):
            if file == path:
                raise OSError(24, "Too many open files")
            return real(file, *a, **kw)
        with mock.patch("builtins.open", emfile), self.assertRaises(OSError):
            with self.keys.editing(self.state) as s:
                s["pair"] = {"code": "x"}
        self.assertEqual(self.keys.read(self.state)["devices"], {"d" * 26: {"name": "phone"}})

        from modules.connect import push as cpush
        from modules.web import push
        p = push.Push.__new__(push.Push)
        p.state_dir, p.lock, p.queue = self.state, threading.Lock(), []
        p.data = {"tokens": {"t": {"via": "connect", "device": "d" * 26}}}
        p._save = lambda *a: None
        with mock.patch("builtins.open", emfile):
            p._drop_unpaired(0)
            code, _ = cpush.send(self.state, {"device": "d" * 26, "token": "t"}, {}, "alert")
        self.assertEqual((list(p.data["tokens"]), code), (["t"], 0))   # 0: tried again, not a 410 that drops it

        from modules.connect import link
        hold = link.Link.__new__(link.Link)
        hold.state_dir, hold.lock, hold.conns, hold.stamp = self.state, threading.Lock(), {}, None
        hold.devices = {"d" * 26}
        with mock.patch("builtins.open", emfile):
            hold.refresh(force=True)
        self.assertEqual(hold.devices, {"d" * 26})

        with open(path, "w", encoding="utf-8") as f:
            f.write("{broken")
        with self.keys.editing(self.state) as s:
            s["pair"] = {"code": "x"}
        aside = [n for n in os.listdir(os.path.dirname(path)) if n.startswith(os.path.basename(path) + ".broken-")]
        self.assertEqual(len(aside), 1, aside)
        with open(os.path.join(os.path.dirname(path), aside[0]), encoding="utf-8") as f:
            self.assertEqual(f.read(), "{broken")
        self.assertEqual(self.keys.read(self.state)["pair"], {"code": "x"})
        os.remove(path)
        with self.keys.editing(self.state) as s:   # a missing file: a fresh one, as before
            self.assertEqual(s["devices"], {})

    def test_keys_are_private(self):
        self.keys.ensure(self.state)
        if os.name == "nt":
            self.skipTest("POSIX modes")
        self.assertEqual(os.stat(self.keys.key_dir(self.state)).st_mode & 0o777, 0o700)
        for name in ("id.key", "tls.key", "devices.key"):
            self.assertEqual(os.stat(self.keys.path(self.state, name)).st_mode & 0o777, 0o600)

    def test_cli_on_off_revoke_server(self):
        from modules.connect import cli
        self.assertEqual(cli.turn_on(self.state)[0], 1)                        # no server named anywhere
        self.assertEqual(cli.set_server(self.state, "http://203.0.113.7")[0], 2)   # http only to this machine
        self.assertEqual(cli.set_server(self.state, "https://connect.example.test")[0], 0)
        asked = []
        code, _ = cli.turn_on(self.state, hello=lambda u: (asked.append(u), (200, {"v": 1, "shard": "s3",
                                                                                     "s": "s3.example.test"}))[1])
        self.assertEqual((code, asked), (0, ["https://connect.example.test"]))
        s = self.keys.read(self.state)
        self.assertEqual((s["enabled"], s["shard"], s["shard_host"]), (True, "s3", "s3.example.test"))
        cli.turn_on(self.state, hello=lambda u: self.fail("the shard is known: no second hello"))
        s["devices"] = {"a" * 26: {"name": "Pixel"}, "b" * 26: {"name": "iPhone"}}
        self.keys.write(self.state, s)
        self.assertEqual(cli.revoke(self.state, "Pixel")[0], 0)
        self.assertEqual(list(self.keys.read(self.state)["devices"]), ["b" * 26])
        self.assertEqual(cli.revoke(self.state, "Pixel")[0], 1)
        self.assertEqual(cli.turn_off(self.state)[0], 0)
        self.assertFalse(self.keys.read(self.state)["enabled"])
        self.assertEqual(cli.set_server(self.state, "https://other.example.test")[0], 1)   # an iPhone knows only this one
        self.assertEqual(self.keys.read(self.state)["shard"], "s3")
        self.assertEqual(cli.set_server(self.state, "https://other.example.test", again=True)[0], 0)
        self.assertNotIn("shard", self.keys.read(self.state))                  # another server: its own shard

    def test_the_build_names_the_server(self):
        p = os.path.join(self.tmp, "private.json")
        with open(p, "w") as f:
            json.dump({"connect": "https://connect.example.test/"}, f)
        with mock.patch("core.embed.file", lambda rel, repo=None: p):
            self.assertEqual(self.keys.server_of(self.state), ("https://connect.example.test", "build"))
            s = self.keys.read(self.state)
            s["server"] = "https://own.example.test"
            self.keys.write(self.state, s)
            self.assertEqual(self.keys.server_of(self.state), ("https://own.example.test", "set"))

    def test_a_csr_of_another_curve_is_refused(self):
        self.keys.ensure(self.state)
        k = ec.generate_private_key(ec.SECP384R1())
        csr = (x509.CertificateSigningRequestBuilder()
               .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "phone")])).sign(k, hashes.SHA256()))
        with self.assertRaises(ValueError):
            self.keys.sign_device(self.state, csr.public_bytes(serialization.Encoding.PEM))


if __name__ == "__main__":
    unittest.main()
