"""A paired phone and "Files" on a hub with the page's password (modules/connect/signedin.py, modules/files/signin.py).

Through hub-connect the page and "Files" are two host names, and the phone app's proxy keeps a cookie jar per host
(mobile: CookieJar): the sign-in cookie of the page's form never reaches "Files". The real page and "Files" servers here
answer connections handed to them with the address `connect:<device>`, as modules/connect/link.py does, and the test
sends each only the cookies of its own host, as the app does:

- signed in on the page, the phone opens "Files" — and no other phone does;
- «Sign out», a new password, unpairing close it again; a late request of the old page does not reopen it;
- without any sign-in a window hears the hub's form, not raw JSON; the form works through "Files" too."""
import tests  # noqa: F401 — keeps the machine's settings out
import json
import os
import socket
import tempfile
import threading
import unittest
import urllib.parse
from unittest import mock

from core import pagepass
from platforms import current

PASSWORD = "correct horse 1"
PHONE, OTHER = "d" * 26, "e" * 26
PAGE_HOST, FILES_HOST = "r.s1.connect.example.test", "r-f.s1.connect.example.test"
# what a web view asks a document with; every request of it names its site (iOS 16.4+, Chrome 76+), the app's own do not
WINDOW = {"Accept": "text/html,application/xhtml+xml,*/*;q=0.8", "Sec-Fetch-Site": "none"}


class Phone(unittest.TestCase):
    def setUp(self):
        from modules.connect import keys
        from modules.files.server import Files
        from modules.web.server import Web
        self.keys = keys
        self.state = tempfile.mkdtemp(prefix="connect-files-")
        self.addCleanup(current.rmtree, self.state)
        self.cfg = tempfile.mkdtemp(prefix="connect-files-cfg-")
        self.addCleanup(current.rmtree, self.cfg)
        self.root = tempfile.mkdtemp(prefix="connect-files-root-")
        self.addCleanup(current.rmtree, self.root)
        with open(os.path.join(self.root, "report.md"), "w", encoding="utf-8", newline="") as f:
            f.write("# Report\n")
        env = mock.patch.dict(os.environ, {"HUB_CONFIG_DIR": self.cfg, "HUB_CONFIG": os.path.join(self.cfg, "hub.json")})
        env.start()
        self.addCleanup(env.stop)
        rounds = mock.patch.object(pagepass, "ROUNDS", 1000)
        rounds.start()
        self.addCleanup(rounds.stop)
        s = keys.read(self.state)
        s.update(enabled=True, server="https://connect.example.test", shard="s1", shard_host="s1.connect.example.test")
        for dev in (PHONE, OTHER):
            s["devices"][dev] = {"name": "Phone", "paired": 1, "last": 1}
        keys.write(self.state, s)
        web = Web(self.state)
        web.decide_wait = 0
        self.addCleanup(web.stop.set)
        self.page = self.serve(web)
        self.files = self.serve(Files(config=lambda: {"files": {"roots": {"demo": self.root}}}, state_dir=self.state))
        pagepass.set_password(PASSWORD)

    def serve(self, what):
        server = what.serve(port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def ask(self, server, path, dev=PHONE, headers=None, form=None, method=None):
        """-> (status, headers with lower-case names, body) of a request on a paired device's connection: the web view's,
        from the page it shows; headers — over that, None takes one away"""
        a, b = socket.socketpair()
        a.settimeout(20)
        b.settimeout(20)
        server.process_request(b, ("connect:" + dev, 0))
        data = urllib.parse.urlencode(form).encode() if form is not None else b""
        h = {"Host": PAGE_HOST if server is self.page else FILES_HOST, "Sec-Fetch-Site": "same-origin", **(headers or {}),
             "Connection": "close"}
        h = {k: v for k, v in h.items() if v is not None}
        if form is not None:
            h.update({"Content-Type": "application/x-www-form-urlencoded", "Content-Length": str(len(data))})
        method = method or ("POST" if form is not None else "GET")
        a.sendall((f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in h.items())
                   + "\r\n").encode() + data)
        out = b""
        while True:
            c = a.recv(65536)
            if not c:
                break
            out += c
        a.close()
        head, _, body = out.partition(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        got = {k.strip().lower(): v.strip() for k, _, v in (x.partition(":") for x in lines[1:])}
        return int(lines[0].split(" ")[1]), got, body

    def sign_in(self, dev=PHONE):
        """the page's form in the app's window: the cookie the proxy keeps — for the page's host only"""
        code, head, _ = self.ask(self.page, "/signin", dev, form={"password": PASSWORD})
        self.assertEqual(code, 303)
        return head["set-cookie"].split(";")[0]

    def read(self, dev=PHONE):
        """the file the chat links to, as "Files" asks for it: no cookie — the jar has none for this host"""
        return self.ask(self.files, "/api/read?root=demo&path=report.md", dev)[0]

    def test_signed_in_on_the_page_the_phone_opens_files(self):
        self.assertEqual(self.read(), 401)
        self.sign_in()
        self.assertEqual(self.read(), 200)
        self.assertEqual(self.ask(self.files, "/raw?path=" + urllib.parse.quote(os.path.join(self.root, "report.md")))[0],
                         200)
        self.assertEqual(self.ask(self.files, "/", headers=WINDOW)[0], 200)
        self.assertEqual(self.read(OTHER), 401)   # that phone did not sign in

    def test_a_phone_signed_in_before_opens_files_at_its_next_request_to_the_page(self):
        # the cookie the app has had for days: the hub noted nothing about it (it was updated meanwhile)
        cookie = pagepass.set_cookie(pagepass.read()).split(";")[0]
        self.assertEqual(self.read(), 401)
        self.assertEqual(self.ask(self.page, "/api/signin", headers={"Cookie": cookie})[0], 200)
        self.assertEqual(self.read(), 200)

    def test_sign_out_closes_files_and_a_late_request_does_not_reopen_them(self):
        cookie = self.sign_in()
        self.assertEqual(self.read(), 200)
        code = self.ask(self.page, "/api/signout", headers={"Cookie": cookie, "X-Hub": "1", "Content-Length": "0"},
                        method="POST")[0]
        self.assertEqual((code, self.read()), (200, 401))
        self.assertEqual(self.ask(self.page, "/api/signin", headers={"Cookie": cookie})[0], 200)   # sent before
        self.assertEqual(self.read(), 401)
        self.sign_in()
        self.assertEqual(self.read(), 200)

    def test_the_note_opens_no_more_than_the_cookie_would(self):
        # an HTML report runs in a sandbox with an opaque origin: what it loads or frames is cross-site, and the cookie
        # (SameSite=Lax) would not go with it — a report must not reach past its own folder by the note instead
        os.makedirs(os.path.join(self.root, "other"))
        with open(os.path.join(self.root, "other", "x.css"), "w", encoding="utf-8") as f:
            f.write("p{}")
        self.sign_in()

        def get(mode, dest, path="/render/demo/other/x.css", site="cross-site"):
            return self.ask(self.files, path, headers={"Sec-Fetch-Site": site, "Sec-Fetch-Mode": mode,
                                                       "Sec-Fetch-Dest": dest})[:2]

        self.assertEqual(get("no-cors", "style")[0], 401)
        self.assertEqual(get("navigate", "iframe")[0], 401)
        self.assertEqual(get("navigate", "iframe", "/api/read?root=demo&path=report.md")[0], 401)
        # "Files" themselves frame the report, and it loads its own files by the marked address: as before
        code, head = get("navigate", "iframe", site="same-origin")
        self.assertEqual(code, 303)
        self.assertEqual(get("no-cors", "style", head["location"])[0], 200)
        self.assertEqual(get("navigate", "document")[0], 303)   # a link followed: the cookie would go with it

    def test_a_request_that_names_no_site_gets_a_download_and_nothing_else(self):
        # Android: the app itself fetches a file to download, and its request has none of the web view's headers
        self.sign_in()
        bare = {"Sec-Fetch-Site": None}
        raw = "/raw?root=demo&path=report.md&download=1"
        code, head, body = self.ask(self.files, raw, headers=bare)
        self.assertEqual((code, body), (200, b"# Report\n"))
        self.assertTrue(head["content-disposition"].startswith("attachment"), head)
        self.assertEqual(head["cross-origin-resource-policy"], "same-site")   # a page of another origin is not given it
        for path in ("/", "/render/demo/report.md", "/api/read?root=demo&path=report.md", "/api/roots", "/open?path=/raw",
                     "/raw/?root=demo&path=report.md"):
            self.assertEqual(self.ask(self.files, path, headers=bare)[0], 401, path)
        self.assertEqual(self.ask(self.files, "/raw", headers={**bare, "X-Hub": "1", "Content-Length": "0"}, method="POST")[0], 401)
        self.assertEqual(self.ask(self.files, raw, headers={"Sec-Fetch-Site": "elsewhere"})[0], 401)   # a word not known
        self.assertEqual(self.ask(self.files, raw, OTHER, headers=bare)[0], 401)   # that phone did not sign in

    def test_what_could_not_be_written_is_said(self):
        # connect.json held or its disk full: the form says so (the same empty form would read as a wrong password), and
        # «Sign out» leaves the cookie, to be pressed again
        cookie = self.sign_in()
        with mock.patch.object(self.keys, "write", side_effect=OSError("disk full")):
            code, head, _ = self.ask(self.page, "/api/signout", headers={"Cookie": cookie, "X-Hub": "1", "Content-Length": "0"},
                                     method="POST")
            self.assertEqual((code, "set-cookie" in head), (503, False))
        code = self.ask(self.page, "/api/signout", headers={"Cookie": cookie, "X-Hub": "1", "Content-Length": "0"},
                        method="POST")[0]
        self.assertEqual((code, self.read()), (200, 401))
        with mock.patch.object(self.keys, "write", side_effect=OSError("disk full")):
            code, _, body = self.ask(self.files, "/", form={"password": PASSWORD})
        self.assertEqual((code, b'role="alert"' in body, self.read()), (503, True, 401))

    def test_sign_out_holds_when_the_clock_was_set_back(self):
        now = pagepass.time.time()
        cookie = pagepass.set_cookie(pagepass.read(), now=now + 40).split(";")[0]   # given before the clock went back
        head = {"Cookie": cookie, "X-Hub": "1", "Content-Length": "0"}
        self.ask(self.page, "/api/signin", headers={"Cookie": cookie})
        self.assertEqual(self.read(), 200)
        self.ask(self.page, "/api/signout", headers=head, method="POST")
        self.ask(self.page, "/api/signin", headers={"Cookie": cookie})   # sent before the sign-out
        self.assertEqual(self.read(), 401)

    def test_a_new_password_and_unpairing_close_files(self):
        self.sign_in()
        pagepass.set_password("another horse 2")
        self.assertEqual(self.read(), 401)
        pagepass.set_password(PASSWORD)
        self.sign_in()
        self.assertEqual(self.read(), 200)
        with self.keys.editing(self.state) as s:
            del s["devices"][PHONE]
        self.assertEqual(self.read(), 403)

    def test_the_sign_in_noted_for_the_phone_ends_with_the_cookies_term(self):
        self.sign_in()
        with mock.patch("time.time", return_value=pagepass.time.time() + pagepass.MAX_AGE + 120):
            self.assertEqual(self.read(), 401)

    def test_without_the_sign_in_a_window_hears_the_form_not_json(self):
        code, head, body = self.ask(self.files, "/open?path=/tmp/x.md", headers=WINDOW)
        self.assertEqual(code, 401)
        self.assertTrue(head["content-type"].startswith("text/html"), head)
        self.assertIn(b'type="password"', body)
        self.assertIn(b'<form method="post">', body)   # no action: it posts to the address it stands on
        self.assertIn(b'data-hub-state="signin"', body)
        self.assertIn("frame-ancestors", head["content-security-policy"])
        code, head, body = self.ask(self.files, "/api/roots")   # the page of "Files" reads JSON, as before
        self.assertEqual((code, json.loads(body)["code"]), (401, "signin"))

    def test_the_form_of_files_lets_the_phone_in_and_the_pages_sign_out_takes_it_back(self):
        code, _, body = self.ask(self.files, "/", form={"password": "wrong password"})
        self.assertEqual((code, self.read()), (401, 401))
        self.assertIn(b'role="alert"', body)
        code, head, _ = self.ask(self.files, "/open?path=/x.md&session=a", form={"password": PASSWORD})
        self.assertEqual((code, head.get("location")), (303, "/open?path=/x.md&session=a"))
        self.assertNotIn("set-cookie", head)   # nothing that «Sign out» on the page could not take back
        self.assertEqual(self.read(), 200)
        cookie = pagepass.set_cookie(pagepass.read()).split(";")[0]
        self.ask(self.page, "/api/signout", headers={"Cookie": cookie, "X-Hub": "1", "Content-Length": "0"},
                 method="POST")
        self.assertEqual(self.read(), 401)

    def test_the_form_of_files_refuses_another_site_and_redirects_only_to_itself(self):
        code, _, _ = self.ask(self.files, "/", headers={"Sec-Fetch-Site": "cross-site"}, form={"password": PASSWORD})
        self.assertEqual((code, self.read()), (401, 401))
        code, head, _ = self.ask(self.files, "//elsewhere.example/x", form={"password": PASSWORD})
        self.assertEqual((code, head.get("location")), (303, "/elsewhere.example/x"))


if __name__ == "__main__":
    unittest.main()
