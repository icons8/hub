"""Request bodies on the page and in "Files" (core/httpbody.py): when a connection is kept and when it closes."""
import tests  # noqa: F401 — do not see the machine's settings
import json
import os
import socket
from unittest import mock

from core import httpbody, pagepass
from modules.web import modmodel
from modules.web import server as web_server
from tests import test_files, test_web

NO_LENGTH = {"X-Hub": "1", "Content-Type": "application/json"}


def request(method, path, headers=(), body=b"", length=True):
    """A request's bytes as given: headers — a dict or a list of whole lines; length — add the true Content-Length."""
    lines = [f"{k}: {v}" for k, v in headers.items()] if isinstance(headers, dict) else list(headers)
    if length:
        lines.append(f"Content-Length: {len(body)}")
    return "\r\n".join([f"{method} {path} HTTP/1.1", *lines, "", ""]).encode() + body


def talk(port, raw, wait=0.7):
    """Send, read to the end -> (the status codes that came, whether the server closed, all the bytes)."""
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        s.sendall(raw)
        s.settimeout(wait)
        got, closed = b"", False
        try:
            while not closed:
                chunk = s.recv(65536)
                got, closed = got + chunk, not chunk
        except TimeoutError:
            pass
        except ConnectionError:
            closed = True
    codes = [int(x.split(b" ", 1)[0]) for x in got.split(b"HTTP/1.1 ")[1:]]
    return codes, closed, got


class Lengths(test_web.unittest.TestCase):
    def test_the_length_by_the_header_lines(self):
        for lines, want in (([], 0), ([b"Host: x\r\n"], 0), ([b"content-length: 12\r\n"], 12),
                            ([b"Content-Length:7 \r\n", b"X: y\r\n"], 7), ([b"Content-Length: 0\r\n"], 0),
                            ([b"Content-Length: 7\r\n"] * 2, None), ([b"Content-Length: 0\r\n", b"Content-Length: 7\r\n"], None),
                            ([b"Transfer-Encoding: chunked\r\n"], None), ([b"transfer-encoding: x\r\n", b"Content-Length: 7\r\n"], None),
                            ([b"Content-Length : 7\r\n"], None), ([b"X: a\r\n", b" folded\r\n"], None), ([b"X: a\rb\r\n"], None),
                            ([b"X: a\n", b"Content-Length: 7\r\n"], None),
                            *(([b"Content-Length: " + bad + b"\r\n"], None) for bad in
                              (b"+7", b"-1", b"1_0", b"0x7", b"7, 7", b"", b"\xb2", b"9" * 40))):
            with self.subTest(lines=lines):
                self.assertEqual(httpbody.declared([*lines, b"\r\n"]), want)
        self.assertIsNone(httpbody.declared([b"Host: x\r\n", b"\n"]))


class Early:
    """The same for both servers: `self.port`, `self.inner()` — the body sent: an ordinary request's bytes."""

    def one_answer(self, raw, code=None):
        codes, closed, got = talk(self.port, raw, wait=20)   # it ends when the server closes: a slow machine is given its time
        self.assertEqual((len(codes), closed), (1, True), got[:400])
        self.assertIn(b"connection: close", got.split(b"\r\n\r\n")[0].lower())
        if code:
            self.assertEqual(codes, [code])
        self.nothing_came()

    def refused(self, cases):
        for name, code, method, path, headers in cases:
            with self.subTest(name):
                self.one_answer(request(method, path, headers, self.inner()), code)

    def framings(self, method, path):
        """Lengths that are not one plain number, on a request that is let in."""
        inner, base = self.inner(), [f"Host: 127.0.0.1:{self.port}", "X-Hub: 1"]
        n = len(inner)
        for name, lines in (("chunked", ["Transfer-Encoding: chunked"]),
                            ("chunked and a length", ["Transfer-Encoding: chunked", "Content-Length: 0"]),
                            ("two lengths", ["Content-Length: 0", f"Content-Length: {n}"]),
                            ("a sign", [f"Content-Length: +{n}"]), ("negative", ["Content-Length: -1"]),
                            ("words", ["Content-Length: many"]), ("a space before the colon", [f"Content-Length : {n}"]),
                            ("an underscore", ["Content-Length: 0_0"])):
            with self.subTest(name, method=method, path=path):
                body = b"0\r\n\r\n" + inner if name == "chunked" else inner
                self.one_answer(request(method, path, base + lines, body, length=False))

    def kept(self, raws, codes):
        """Several requests on one connection: all are answered, it stays open, nothing says it will close."""
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as s:
            f = s.makefile("rb")
            for raw, code in zip(raws, codes):
                s.sendall(raw)
                self.assertEqual(int(f.readline().split()[1]), code)
                size = 0
                while (line := f.readline().strip().lower()):
                    self.assertFalse(line.startswith(b"connection:"), line)
                    if line.startswith(b"content-length:"):
                        size = int(line.split(b":")[1])
                f.read(size)
            s.settimeout(0.3)
            with self.assertRaises(TimeoutError):   # open: neither bytes nor the end
                s.recv(1)


class Page(Early, test_web.WebTest):
    def setUp(self):
        super().setUp()
        self.j.append("session.requested", "maps", {"session_id": "s", "cwd": "/w"})
        self.j.append("session.started", "maps", {})
        self.settle()
        self.host = f"127.0.0.1:{self.port}"

    def send(self, text="words", **headers):
        body = json.dumps({"session": "maps", "text": text, "client_id": "c-" + text}).encode()
        return request("POST", "/api/send", {"Host": self.host, **NO_LENGTH, **headers}, body)

    def inner(self):
        return self.send()

    def nothing_came(self):
        self.assertEqual([e for e in self.spooled() if e["type"] == "message.received"], [])

    def test_every_refusal_before_the_body(self):
        h, x = {"Host": self.host}, {"Host": self.host, "X-Hub": "1"}
        far = {"Host": self.host, "X-Forwarded-For": "203.0.113.7"}
        cases = [("no X-Hub", 403, "POST", "/api/send", h),
                 ("another port", 403, "POST", "/api/send", {**h, "Sec-Fetch-Site": "same-site", "Origin": "http://127.0.0.1:9"}),
                 ("another site, an old browser", 403, "POST", "/api/send", {**h, "Origin": "http://maps.example"}),
                 ("another site", 403, "POST", "/api/send", {**x, "Sec-Fetch-Site": "cross-site"}),
                 ("another host", 403, "POST", "/api/send", {"Host": "maps.example", "X-Hub": "1"}),
                 ("through a proxy", 403, "POST", "/api/send", {**far, "X-Hub": "1"}),
                 ("a GET through a proxy", 403, "GET", "/api/snapshot", far),
                 ("the sign-in form through a proxy", 403, "POST", "/signin", far),
                 ("a module, no X-Hub", None, "POST", "/api/mod/x/y", h),
                 ("a file, no X-Hub", 403, "POST", "/api/upload/raw", h),
                 ("a recording, no X-Hub", 403, "POST", "/api/voice/raw", h)]
        self.refused(cases)

    def test_the_methods_that_read_no_body(self):
        x = {"Host": self.host, "X-Hub": "1"}
        self.refused([(f"{m} {p}", None, m, p, x) for m in ("GET", "HEAD", "OPTIONS", "PUT", "PATCH", "DELETE")
                      for p in ("/api/snapshot", "/api/mod/x/y", "/no-such")])
        self.refused([("a page file", 200, "GET", "/static/icons.svg", x)])

    def test_a_length_that_is_not_certain(self):
        for method, path in (("POST", "/api/send"), ("POST", "/signin"), ("POST", "/api/module-model"),
                             ("POST", "/api/mod/x/y"), ("POST", "/api/voice"), ("GET", "/api/snapshot")):
            self.framings(method, path)

    def test_a_body_over_its_limit(self):
        x = {"Host": self.host, "X-Hub": "1"}
        with mock.patch.object(web_server, "MAX_FILE", 8):
            self.refused([("any action", 400, "POST", "/api/send", x)])
        with mock.patch.object(modmodel, "MAX_BODY", 8):
            self.refused([("a module's model", 400, "POST", "/api/module-model", x)])
        with mock.patch.object(self.web, "VOICE_BODY_MAX", 8), mock.patch.object(self.web, "VOICE_DRAIN_MAX", 0):
            self.refused([("a recording", None, "POST", "/api/voice", x)])

    def test_with_a_password_and_no_cookie(self):
        pagepass.set_password("a-long-password-1", folder=self.state)
        with mock.patch.object(pagepass, "state", return_value="password"):
            self.refused([("an action", 401, "POST", "/api/send", {"Host": self.host, "X-Hub": "1"}),
                          ("a page file", None, "GET", "/api/snapshot", {"Host": self.host})])

    def test_ordinary_requests_keep_the_connection(self):
        get = request("GET", "/api/themes", {"Host": self.host}, length=False)
        self.kept([self.send("one"), get, self.send("two"), get, self.send("three")], [202, 200, 202, 200, 202])
        self.assertEqual([e["data"]["text"] for e in self.spooled() if e["type"] == "message.received"],
                         ["one", "two", "three"])

    def test_a_refusal_with_nothing_unread_keeps_the_connection(self):
        self.kept([request("POST", "/api/send", {"Host": self.host}), self.send("after")], [403, 202])

    def test_the_refusal_of_a_big_body_still_reaches_its_sender(self):
        raw = request("POST", "/api/send", {"Host": self.host}, b"x" * (6 << 20))
        codes, closed, got = talk(self.port, raw, wait=5)
        self.assertEqual((codes, closed), ([403], True))
        self.assertIn(b'"error"', got)

    def test_a_sender_who_stops_halfway_does_not_hold_the_thread(self):
        raw = request("POST", "/api/send", [f"Host: {self.host}", "Content-Length: 5000"], b"x" * 10, length=False)
        with mock.patch.object(httpbody, "READ_OFF_FOR", 0.2):
            self.assertEqual(talk(self.port, raw, wait=10)[:2], ([403], True))   # the server's own 60 s are not waited for


class Files(Early, test_files.FilesTest):
    def setUp(self):
        super().setUp()
        self.note = os.path.join(self.proj, "docs", "decisions.md")

    def inner(self):
        with open(self.note, encoding="utf-8") as f:
            text = f.read()
        body = json.dumps({"root": "proj", "path": "docs/new.md", "content": text}).encode()
        return request("POST", "/api/write", {"Host": f"127.0.0.1:{self.port}", **NO_LENGTH}, body)

    def nothing_came(self):
        self.assertFalse(os.path.exists(os.path.join(self.proj, "docs", "new.md")))

    def test_early_answers(self):
        h = {"Host": f"127.0.0.1:{self.port}"}
        x = {**h, "X-Hub": "1"}
        self.refused([("no X-Hub", 403, "POST", "/api/write", h),
                      ("another site", 403, "POST", "/api/write", {**x, "Sec-Fetch-Site": "cross-site"}),
                      ("another host", 403, "POST", "/api/write", {**x, "Host": "maps.example"}),
                      *((f"{m} with a body", None, m, "/api/roots", x) for m in ("GET", "HEAD", "OPTIONS", "PUT", "DELETE")),
                      ("a GET through a proxy", 403, "GET", "/api/roots", {**h, "X-Forwarded-For": "203.0.113.7"}),
                      ("a file", 200, "GET", "/raw?root=proj&path=docs/decisions.md", x)])
        self.framings("POST", "/api/write")
        self.framings("GET", "/api/roots")

    def test_ordinary_requests_keep_the_connection(self):
        h = {"Host": f"127.0.0.1:{self.port}"}
        get = request("GET", "/api/roots", h, length=False)
        stat = request("POST", "/api/no-such", {**h, **NO_LENGTH}, b"{}")
        self.kept([get, stat, get, stat], [200, 404, 200, 404])


def load_tests(loader, _standard, _pattern):
    """Only this module's own cases: the bases bring the suites of test_web and test_files with them."""
    suite = test_web.unittest.TestSuite()
    for cls in (Lengths, Page, Files):
        suite.addTests(cls(n) for n in sorted(vars(cls)) if n.startswith("test_"))
    return suite
