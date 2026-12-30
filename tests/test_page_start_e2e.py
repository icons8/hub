"""The page of a hub that has just started, in Chrome: the list at once, the chat "loading" until the journal is read,
never "No sessions" (core/tailstart.bare, core/tailwait.py)."""
import tests  # noqa: F401
import os
import threading
import unittest
from unittest import mock

from core import journal, reducer, tailstart
from core.tail import Tail
from tests import test_web_e2e as E
from tests.test_web_e2e import PageInChrome


def load_tests(loader, standard, pattern):
    """Only its own tests: the class inherits the page's whole suite, which runs in tests.test_web_e2e."""
    return unittest.TestSuite(JustStarted(n) for n in vars(JustStarted) if n.startswith("test_"))


@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class JustStarted(PageInChrome):
    def setUp(self):
        super().setUp()
        self.ev("session.requested", "maps", cwd="/w", session_id="s-m", channel="web", owner=True)
        self.ev("message.received", None, to="maps", text="Words of before the start", channel="web", owner=True)
        state_dir = os.path.dirname(self.j.path)
        journal.save_state(state_dir, reducer.replay(journal.read(self.j.path)))
        self.fold = threading.Event()
        self.addCleanup(self.fold.set)
        real = tailstart.renewed
        hold = mock.patch.object(tailstart, "renewed", lambda *a: self.fold.wait(60) and real(*a))
        hold.start()
        self.addCleanup(hold.stop)

    def restarted(self):
        """The page server's reader begins anew, as after a restart with no checkpoint of its own."""
        self.web.tail = Tail(self.j.path, checkpoint=True)

    def test_the_list_comes_at_once_and_the_chat_is_loading_till_the_journal_is_read(self):
        self.restarted()
        threading.Thread(target=self.web.tail.run, args=(self.web.stop,), daemon=True).start()
        shots = os.environ.get("HUB_TEST_SHOTS")
        shot = [{"shot": os.path.join(shots, "start-loading.png")}] if shots else []
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/maps"},
                        {"until": "document.querySelector('nav, aside')?.textContent.includes('maps')", "ms": 15000},
                        {"sleep": 2500},   # past the first answers "later"
                        {"eval": "[!!document.querySelector('main .feed-wait'), !!document.querySelector('main .feed-loading, main [class*=sk-]'),"
                                 " document.querySelector('main').textContent.includes('Words of before')]"}, *shot)
        self.assertTrue(got[1]["until"], got)
        self.assertEqual(got[3]["eval"], [False, True, False])   # loading: not "connecting", not an empty chat
        self.fold.set()
        got = self.page({"until": "document.querySelector('main').textContent.includes('Words of before')", "ms": 15000})
        self.assertTrue(got[0]["until"])

    def test_with_nothing_read_the_page_does_not_say_there_are_no_sessions(self):
        os.unlink(os.path.join(os.path.dirname(self.j.path), "state.json"))
        self.restarted()   # its first read has not begun
        got = self.page({"go": f"http://127.0.0.1:{self.port}/"}, {"sleep": 2500},
                        {"eval": "[document.documentElement.dataset.snap || '', !!document.querySelector('.counts')]"})
        self.assertEqual(got[2]["eval"], ["", False])
        threading.Thread(target=self.web.tail.run, args=(self.web.stop,), daemon=True).start()
        got = self.page({"until": "document.querySelector('nav, aside')?.textContent.includes('maps')", "ms": 15000})
        self.assertTrue(got[0]["until"])
