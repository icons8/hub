"""A local browser has a fixed port. While its Chrome was closed (start: login, the owner closed the window) another
program — a desktop app's inspector — took that port. It answers /json/version, so the hub took it for the browser:
the supervisor reported the browser up, a session's call started no Chrome, and chrome-devtools-mcp attached to that
program ("Could not connect to Chrome … Target.getBrowserContexts: Method not found") — for every session, with no
reason given. Now what answers is told from a browser by its CDP address (a browser's is /devtools/browser/<id>): the
browser is reported down with the reason, no Chrome is started onto a taken port, and the session gets the reason."""
import tests  # noqa: F401 — ignore this machine's settings
import http.server
import io
import json
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from unittest import mock

import platforms
from modules.browser import browsers, run

APP = {"Browser": "some-app-inspector/0", "Protocol-Version": "1.3",
       "webSocketDebuggerUrl": "ws://127.0.0.1:1/devtools/page/b64ba38d"}
NODE = {"Browser": "node.js/v24.0.0", "Protocol-Version": "1.1"}
CHROME = {"Browser": "Chrome/159.0.1.2", "Protocol-Version": "1.3",
          "webSocketDebuggerUrl": "ws://127.0.0.1:1/devtools/browser/650f4f9d"}


class Answer(unittest.TestCase):
    def serve(self, doc):
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps(doc).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_address[1]}"

    def test_a_browser_is_told_from_another_program_by_its_cdp_address(self):
        chrome = browsers.probe(self.serve(CHROME))
        self.assertEqual(chrome, "Chrome/159.0.1.2")
        self.assertNotIsInstance(chrome, browsers.NotBrowser)
        for doc in (APP, NODE, {}, {"webSocketDebuggerUrl": 5}):
            got = browsers.probe(self.serve(doc))
            self.assertIsInstance(got, browsers.NotBrowser, doc)
            self.assertEqual(got, doc.get("Browser") or "?")     # true, as before: a remote address is not judged by it
        self.assertIsNone(browsers.probe(self.serve([])))        # no /json/version of any kind


class Supervised(unittest.TestCase):
    def setUp(self):
        self.answer, self.launched = [browsers.NotBrowser("some-app-inspector/0")], []
        self.sup = run.Supervisor("/tmp/none", clock=lambda: 0.0, probe=lambda url: self.answer[0])
        self.sup.launch = lambda *a: self.launched.append(a)
        self.sup.running = lambda profile: None
        self.sup.listed = lambda: []
        self.sup.disk_version = lambda cfg, b=None: None         # not the Chrome installed on this machine: a newer one restarts it

    def test_a_local_browser_whose_port_another_program_answers_is_down_with_the_reason_and_not_started(self):
        for start in ("always", "demand", "login"):
            b = {"kind": "local", "url": "http://127.0.0.1:9", "port": 9, "risk": [], "start": start}
            got = self.sup.check({}, "staff", b)
            self.assertFalse(got["up"], start)
            self.assertIn("9", got["problem"])
            self.assertIn("some-app-inspector/0", got["problem"])
        self.assertEqual(self.launched, [])                      # a Chrome started onto a taken port runs without CDP

    def test_a_remote_address_is_not_judged_and_a_chrome_is_up_as_before(self):
        remote = self.sup.check({}, "cloud", {"kind": "remote", "url": "http://127.0.0.1:9", "risk": []})
        self.assertEqual((remote["up"], remote["version"]), (True, "some-app-inspector/0"))
        self.answer[0] = "Chrome/159.0.1.2"
        local = self.sup.check({}, "staff", {"kind": "local", "url": "http://127.0.0.1:9", "port": 9, "risk": []})
        self.assertEqual((local["up"], local["version"]), (True, "Chrome/159.0.1.2"))


class Called(unittest.TestCase):
    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="taken-")
        self.addCleanup(platforms.current.rmtree, self.state)
        self.b = browsers.configured({"browsers": {"staff": {"kind": "local", "port": 9, "headless": False,
                                                             "start": "login"}}})["staff"]
        self.now, self.launched = [0.0], []
        self.kw = {"launch": lambda *a: self.launched.append(a), "running": lambda p: None,
                   "clock": lambda: self.now[0], "sleep": lambda dt: self.now.__setitem__(0, self.now[0] + dt)}

    def test_a_sessions_call_starts_no_chrome_onto_a_taken_port_and_does_not_wait(self):
        app = lambda url: browsers.NotBrowser("some-app-inspector/0")   # noqa: E731
        self.assertFalse(run.ensure_browser({}, self.state, "staff", self.b, probe=app, **self.kw))
        with mock.patch.object(run, "supervised", return_value=False):
            self.assertFalse(run.wait_for_browser({}, self.state, "staff", self.b, probe=app, **self.kw))
        self.assertEqual((self.launched, self.now[0]), ([], 0.0))

    def test_the_session_gets_the_reason_and_only_for_a_local_port_another_program_answers(self):
        why = run.taken("staff", self.b, probe=lambda url: browsers.NotBrowser("some-app-inspector/0"))
        self.assertIn("staff", why)
        self.assertIn("port 9", why)
        self.assertIn("some-app-inspector/0", why)
        self.assertIn("hub.json", why)
        self.assertIsNone(run.taken("staff", self.b, probe=lambda url: "Chrome/159.0.1.2"))
        self.assertIsNone(run.taken("staff", self.b, probe=lambda url: None))
        remote = {"kind": "remote", "url": "http://127.0.0.1:9"}
        self.assertIsNone(run.taken("cloud", remote, probe=lambda url: browsers.NotBrowser("x")))

    def test_the_status_command_shows_it_down_with_the_reason(self):
        cfg = {"browsers": {"staff": {"kind": "local", "port": 9}, "cloud": {"kind": "remote", "url": "http://127.0.0.1:9"}}}
        out = io.StringIO()
        with mock.patch.object(run.catalog, "load_config", return_value=cfg), \
                mock.patch.object(browsers, "mcp_missing", return_value=None), \
                mock.patch.object(browsers, "probe", lambda url: browsers.NotBrowser("some-app-inspector/0")), \
                redirect_stdout(out):
            run.status(True)
        rows = {r["name"]: r for r in json.loads(out.getvalue())}
        self.assertFalse(rows["staff"]["up"])
        self.assertIn("some-app-inspector/0", rows["staff"]["problem"])
        self.assertTrue(rows["cloud"]["up"])


if __name__ == "__main__":
    unittest.main()
