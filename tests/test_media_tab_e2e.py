"""A video and a sound opened in a tab of their own play: the link of a file a session sent (/api/file, js/sentfile.js) and
a file of "Files" by its address (/raw, /render). Such a tab holds the browser's own player; under a sandboxed policy its
request for the file looked like another site's, was refused, and the player stayed black."""
import tests  # noqa: F401 — keep the machine's settings out
import os
import shutil
import threading
import unittest
import wave
from urllib.parse import quote

from modules.files.server import Files
from tests import test_web_e2e as E

CLIP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "e2e", "media", "clip.webm")   # 3 s, 64x36
PLAYER = "document.querySelector('video, audio')"


class MediaInItsOwnTab(E.PageInChrome):
    def setUp(self):
        super().setUp()
        self.dir = os.path.join(self.state, "attachments", "a1")
        os.makedirs(self.dir)
        self.clip, self.sound = os.path.join(self.dir, "demo.webm"), os.path.join(self.dir, "voice.wav")
        shutil.copy(CLIP, self.clip)
        with wave.open(self.sound, "wb") as w:
            w.setparams((1, 2, 8000, 0, "NONE", ""))
            w.writeframes(b"\0\0" * 8000)

    def plays(self, address):
        got = self.page({"go": address, "look": None}, {"until": f"({PLAYER}?.readyState ?? 0) >= 1", "ms": 8000},
                        {"eval": f"[{PLAYER}?.duration > 0, {PLAYER}?.error?.message ?? null]"})
        self.assertTrue(got[1]["until"], (address, got))
        self.assertEqual(got[2]["eval"], [True, None], address)

    def test_a_sent_video_and_a_sound_play_in_a_tab(self):
        for path in (self.clip, self.sound):
            with self.subTest(path=os.path.basename(path)):
                self.plays(f"http://127.0.0.1:{self.port}/api/file?path={quote(path)}&v=7")

    def test_a_video_and_a_sound_of_files_play_in_a_tab(self):
        server = Files(config=lambda: {"files": {"roots": {"demo": self.dir}}}, state_dir=self.state).serve(port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        at = f"http://127.0.0.1:{server.server_address[1]}"
        for path in ("/raw?root=demo&path=", "/render/demo/"):
            for name in ("demo.webm", "voice.wav"):
                with self.subTest(path=path, name=name):
                    self.plays(at + path + name)

    def test_a_sent_video_plays_in_the_feed_and_from_a_card(self):
        """The player in the feed, and the link in a card's "Files": a tab of its own in a browser, the viewer over the page
        in the phone app. Classic and Clean, wide and 390."""
        who = {"channel": "session", "owner": False}
        for n in ("maps", "maps-clip"):
            self.ev("session.requested", n, session_id=f"s-{n}", cwd="/w", **self.OWNER)
            self.ev("session.started", n, session_id=f"s-{n}")
        m = self.j.append("message.received", None, {"to": "maps", "text": "show it", **self.OWNER})
        self.ev("turn.started", "maps", marker=f"m{m['seq']}")
        self.ev("owner.file", None, path=self.clip, caption="the first cut", **who, sender="maps")
        d = self.j.append("delegation.created", None, {"session": "maps-clip", "for_session": "maps", "context": "cut it",
                                                      **who, "sender": "maps"})
        self.ev("turn.result", "maps", text="gave it on")
        self.ev("turn.started", "maps-clip", marker=f"m{d['seq']}")
        self.ev("owner.file", None, path=self.clip, caption=None, **who, sender="maps-clip")
        r = self.j.append("turn.result", "maps-clip", {"text": "Sent the clip."})
        self.ev("turn.started", "maps", marker=f"m{r['seq']}x1")
        self.ev("permission.requested", "maps", request_id="r1", tool="AskUserQuestion", interactive=True, input={"questions": [
            {"question": "Is the cut good?", "multiSelect": False, "options": [{"label": "Yes", "description": "keep"},
                                                                              {"label": "No", "description": "again"}]}]})
        self.settle()
        link = ".card .ask-results li a"
        for look in ("classic", "clean"):
            for size, app in (([1300, 900], False), ([390, 800], False), ([390, 800], True)):
                with self.subTest(look=look, size=size, app=app):
                    init = f"localStorage.setItem('hub.theme', JSON.stringify({{id: 'core:{look}'}}))"
                    got = self.page({"size": size}, {"go": "about:blank", "look": None},
                                    {"go": f"http://127.0.0.1:{self.port}/#/s/maps", "look": None, "init": init},
                                    {"until": f"document.querySelector('.feed .sent-video') && document.querySelector('{link}')",
                                     "ms": 15000},
                                    {"eval": f"document.documentElement.classList.toggle('in-app', {str(app).lower()})"},
                                    {"until": "document.querySelector('.feed .sent-video').readyState >= 1", "ms": 8000},
                                    # muted: Chrome starts a sound only by a person's press
                                    {"eval": "{ const v = document.querySelector('.feed .sent-video'); v.muted = true; v.play(); } 1"},
                                    {"until": "document.querySelector('.feed .sent-video').currentTime > 0", "ms": 8000},
                                    {"eval": f"document.querySelector('{link}').getAttribute('target')"},
                                    *([{"mclick": link}, {"until": "document.querySelector('.lightbox:not([hidden]) video')"
                                                                   "?.readyState >= 1", "ms": 8000}] if app else ()))
                    self.assertTrue(got[5]["until"], got)
                    self.assertTrue(got[7]["until"], got)
                    self.assertEqual(got[8]["eval"], "_blank")
                    if app:
                        self.assertTrue(got[-1]["until"], got)


def load_tests(loader, standard, pattern):
    """Only its own tests: the class inherits the page's whole suite, which runs in tests.test_web_e2e."""
    return unittest.TestSuite(MediaInItsOwnTab(n) for n in MediaInItsOwnTab.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()
