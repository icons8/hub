"""The page tests' CDP helper (tests/e2e/cdp.mjs) against a tab that stopped answering: the call that got no answer is a
named step error within its limit, not a wait as long as the run (a page test once waited 30+ min this way)."""
import base64
import hashlib
import http.server
import json
import os
import shutil
import subprocess
import threading
import unittest

from tests.waiting import seconds

NODE = shutil.which("node")
CDP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "e2e", "cdp.mjs")


def silent_tab():
    """A Chrome stand-in: the tab list and the tab's socket open, then no answer to any call; the server."""
    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"   # a socket upgrade needs it

        def do_GET(self):
            if self.path == "/json":
                body = json.dumps([{"type": "page", "webSocketDebuggerUrl": f"ws://127.0.0.1:{port}/devtools/page/T"}]).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            key = self.headers.get("Sec-WebSocket-Key", "") + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
            self.send_response(101)
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", base64.b64encode(hashlib.sha1(key.encode()).digest()).decode())
            self.end_headers()
            self.wfile.flush()
            while self.rfile.read(1):   # the calls come in and stay unanswered, until the client goes
                pass

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.daemon_threads = True
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@unittest.skipUnless(NODE, "no node")
class SilentTab(unittest.TestCase):
    def test_a_call_with_no_answer_is_a_named_error_within_its_limit(self):
        srv = silent_tab()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        limit = int(seconds(1) * 1000)
        try:
            r = subprocess.run([NODE, CDP, str(srv.server_address[1]), json.dumps([{"eval": "1"}])], capture_output=True,
                               text=True, timeout=seconds(30), env={**os.environ, "HUB_TEST_CDP_CALL_MS": str(limit)})
        except subprocess.TimeoutExpired:
            self.fail("the helper waited for the silent tab past 30 s")
        if "WebSocket is not defined" in r.stderr:
            self.skipTest("this node has no WebSocket (the page tests need node 22+)")
        self.assertEqual(r.returncode, 1, r.stderr[-500:])
        self.assertEqual(json.loads(r.stdout)[-1],
                         {"ok": False, "error": f"timed out waiting for Page.setDownloadBehavior ({limit} ms)"})


if __name__ == "__main__":
    unittest.main()
