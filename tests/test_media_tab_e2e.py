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


def load_tests(loader, standard, pattern):
    """Only its own tests: the class inherits the page's whole suite, which runs in tests.test_web_e2e."""
    return unittest.TestSuite(MediaInItsOwnTab(n) for n in MediaInItsOwnTab.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()
