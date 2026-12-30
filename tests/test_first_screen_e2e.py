"""The first screen of a new hub in Chrome (js/first.js): a ready task takes its helper into the feed, waits for the sign-in,
works, answers; "Remove"; words of the person's own; the sign-in said beside whoever waits. HUB_TEST_SHOTS=<folder> - the
snapshots."""
import tests  # noqa: F401
import json
import os
import unittest

from tests import test_web
from tests.test_web_e2e import PageInChrome

SHOTS = os.environ.get("HUB_TEST_SHOTS")
TASK = "Show what takes up space on this computer and what to start with. Answer from what you can see, don't change anything"
OWNER = {"channel": "web", "owner": True}
URL = "https://claude.com/cai/oauth/authorize?code=true&state=s"
FEED = "main .feed-inner"


class Setup(test_web.ReadySetup):
    """The setup of an app's new hub: `at` is where it is — claude (downloads), login, codex, code, ready."""
    app, at, local = True, "claude", True

    def __init__(self):
        self.pressed = []

    def status(self, local=False, full=True, working=False):
        claude, login = {"id": "claude", "state": "ok", "version": "2.1.309", "job": None}, {"id": "login", "state": "wait", "job": None}
        items = [claude, login]
        if self.at == "claude":
            claude.update(state="running", job={"step": "claude", "state": "running", "progress": [210e6, 384e6]})
        elif self.at == "login":
            login.update(state="running", job={"step": "login", "state": "running", "url": URL, "local_url": URL + "&local=1"})
        elif self.at in ("codex", "code"):
            items = [{"id": "codex", "state": "ok", "job": None}, {"id": "codex_login", "state": "wait", "job": None}]
            if self.at == "codex":
                items[0].update(state="running", job={"step": "codex", "state": "running", "progress": [48e6, 111e6]})
            else:
                items[1].update(state="running", job={"state": "running", "code": "K7QF-2MXD", "url": "https://auth.openai.com/device"})
        return {"ready": self.at == "ready", "blocking": [], "local": self.local, "screen": True, "items": items, "auto": [], "app": True,
                "update": None, "waits": {}, "steps_running": True, "host": "claude"}

    def run(self, step, lang=None):
        self.pressed.append(step)
        return 202, {"ok": True, "step": step}


class First(PageInChrome):
    def setUp(self):
        super().setUp()
        self.setup = self.web._setup = Setup()
        self.web.decide_wait = 0
        self.ev("core.started", pid=1, i18n=1, first_run=1, hub_batch=1)
        self.ev("session.requested", "hub", session_id="s-hub", cwd="/w", kind="hub", channel="core")
        self.ev("core.login_missing", None, missing=True)

    def open(self, *steps, size=(1300, 900), look="core:clean", **kw):
        return self.page({"size": list(size), **kw}, {"go": "about:blank"},
                         {"local": {"hub.theme": json.dumps({"id": look})}},
                         {"go": f"http://127.0.0.1:{self.port}/#/"}, *steps)

    def shot(self, name):
        return [{"sleep": 700}, {"shot": os.path.join(SHOTS, name + ".png")}] if SHOTS else []

    def core(self, *kinds, timeout=8):
        """What the page asked of the core goes into the journal, as hubd writes it. -> the events of these types."""
        got = self.spooled_until(lambda ev: {e["type"] for e in ev} >= set(kinds), timeout)
        out = []
        for e in got:
            if e["type"] in kinds:
                out.append((self.j.append(e["type"], e.get("entity"), e["data"])["seq"], e))
        self.assertEqual({e["type"] for _, e in out}, set(kinds))
        return out

    def text(self, css="main"):
        return {"eval": f"(document.querySelector({css!r}) || {{}}).innerText || ''"}

    def until(self, js, ms=8000):
        return {"until": js, "ms": ms}

    def turn(self, name, text, marker):
        self.ev("session.started", name, session_id=f"s-{name}", source="startup")
        self.ev("host.done", name, do="type", message=marker, attempt=1, result="sent")
        self.ev("turn.started", name, marker=marker)
        if text:
            self.answer(name, text)

    def answer(self, name, text):
        self.ev("session.said", name, text=text)
        self.ev("turn.result", name, text=text)
        self.ev("turn.stopped", name)

    def signed(self):
        self.setup.at = "ready"
        self.ev("core.login_missing", None, missing=False)

    def test_a_ready_task_from_the_press_to_the_answer(self):
        got = self.open(self.until("document.querySelectorAll('.first-task').length === 3 && !!document.querySelector('.first-load')"),
                        self.text(), *self.shot("open"), {"mclick": ".first-task"})
        self.assertTrue(got[4]["until"])
        for words in ("What should I do first?", "Suggest how to sort out Downloads", "Sign in to Claude", "Claude is downloading: 210 of 384 MB"):
            self.assertIn(words, got[5]["eval"])
        ((ev, asked),) = self.core("session.requested")
        self.assertEqual([asked["data"][k] for k in ("task", "in_feed", "words", "deliver", "owner")], [TASK, True, True, True, True])
        self.assertEqual(asked["entity"], "disk")
        got = self.page(self.until("!!document.querySelector('.first-who[data-key=\"first-who:disk\"]')"), {"sleep": 700}, self.text(FEED),
                        {"eval": "!document.querySelector('.first-start') && document.activeElement.matches('.first-sign')"},
                        {"eval": "document.querySelector('.first-who .first-face').src.split('/').pop()"}, *self.shot("wait"),
                        {"mclick": ".first-sign .btn"}, self.until("document.querySelector('.first-sign').dataset.kind === 'picked'"), *self.shot("picked"))
        self.assertTrue(got[0]["until"])
        for words in (TASK, "Remove", "disk", "I start as soon as you sign in.", "Sign in to ChatGPT"):
            self.assertIn(words, got[2]["eval"])
        self.assertTrue(got[3]["eval"], "the focus is on the block, not on a button of it")
        self.assertEqual(got[4]["eval"], "clay-powder-headlamp.png")
        self.setup.at = "login"
        got = self.page(self.until("document.querySelector('.first-sign').dataset.kind === 'ready'"),
                        {"eval": "document.querySelector('.first-sign a.btn').href"}, *self.shot("ready"))
        self.assertTrue(got[0]["until"], "the choice made while Claude downloaded is remembered")
        self.assertEqual(got[1]["eval"], URL + "&local=1")
        self.signed()
        self.turn("disk", "", f"m{ev}")
        got = self.page(self.until("document.querySelector('.first-who')?.dataset.st === 'work'"), self.text(FEED), *self.shot("work"),
                        {"eval": "(document.querySelector('.first-who').__same = 1)"})
        self.assertTrue(got[0]["until"])
        self.assertIn("Looking at what takes up space", got[1]["eval"])
        self.assertNotIn("Remove", got[1]["eval"])
        self.ev("turn.tool", "disk", id="t1", name="Bash", input={"command": "du"})
        got = self.page({"sleep": 600}, {"eval": "document.querySelector('.first-who').__same"})
        self.assertEqual(got[1]["eval"], 1, "the face is one node while it works")
        self.answer("disk", "Photos take 124 GB")
        got = self.page(self.until("!document.querySelector('.first-who')"), self.text(FEED), *self.shot("answer"), {"eval": "!!document.querySelector('.first-start')"})
        self.assertTrue(got[0]["until"])
        self.assertIn("Photos take 124 GB", got[1]["eval"])
        self.assertFalse(got[-1]["eval"])

    def test_remove_gives_the_words_back_and_the_screen_too(self):
        self.open(self.until("document.querySelectorAll('.first-task').length === 3"), {"mclick": ".first-task:nth-child(2)"})
        self.core("session.requested")
        self.page(self.until("!!document.querySelector('.first-drop')"), {"sleep": 600}, {"mclick": ".first-drop"})
        self.core("in_feed.dropped")
        got = self.page(self.until("!!document.querySelector('.first-start') && !!document.querySelector('#msg').value"), {"eval": "document.querySelector('#msg').value"})
        self.assertTrue(got[0]["until"], "the screen, and the words in the field a moment later")
        self.assertEqual(got[1]["eval"], "Suggest how to sort out Downloads. Just answer, don't change anything")

    def test_own_words_wait_in_the_feed_with_the_hub_itself(self):
        self.open(self.until("!!document.querySelector('.first-start')"), {"mclick": "#msg"}, {"typed": "Which files are the largest?"}, {"key": "Enter"})
        self.core("message.received")
        got = self.page(self.until("!!document.querySelector('.first-who[data-key=\"first-who:hub\"] .first-sign') && !!document.querySelector('.first-drop')"),
                        self.text(FEED), {"eval": "document.querySelector('.strip-host')?.innerText || ''"}, *self.shot("own"), {"sleep": 400}, {"mclick": ".first-drop"})
        self.assertTrue(got[0]["until"])
        self.assertIn("Which files are the largest?", got[1]["eval"])
        self.assertNotIn("largest", got[2]["eval"], "it stands in the feed, not in the queue over the field")
        self.core("message.cancel")
        got = self.page(self.until("!!document.querySelector('.first-start') && !!document.querySelector('#msg').value"), {"eval": "document.querySelector('#msg').value"})
        self.assertTrue(got[0]["until"], "the screen, and the words in the field a moment later")
        self.assertEqual(got[1]["eval"], "Which files are the largest?")

    def test_a_document_and_its_words_wait_in_the_field_and_go_to_a_helper(self):
        got = self.open(self.until("document.querySelectorAll('.first-task').length === 3"), {"mclick": "#msg"}, {"typed": "By Friday"}, {"mclick": ".first-task:nth-child(3)"},
                        {"eval": "(() => { const d = new DataTransfer(), i = document.getElementById('file-input'); d.items.add(new File(['11 months'], 'agreement.txt', { type: 'text/plain' }));"
                                 " i.files = d.files; i.dispatchEvent(new Event('change', { bubbles: true })); })(), 1"},
                        self.until("!!document.querySelector('.pchip') && !document.querySelector('.pchip').textContent.includes('uploading')"), {"eval": "document.querySelector('#msg').value"},
                        {"eval": "!!document.querySelector('.first-start')"}, {"sleep": 200}, {"key": "Enter"})
        self.assertTrue(got[9]["until"])
        self.assertTrue(got[10]["eval"].startswith("By Friday\nRead this document and list the main points"), got[10]["eval"])
        self.assertTrue(got[11]["eval"], "nothing is sent until the person sends it")
        ((_, asked),) = self.core("session.requested")
        self.assertEqual((asked["entity"], asked["data"]["attachments"][0]["name"], asked["data"]["task"]), ("document", "agreement.txt", got[10]["eval"]))
        got = self.page(self.until("!!document.querySelector('.first-who[data-key=\"first-who:document\"]')"), {"eval": "document.querySelector('#msg').value"}, self.text(FEED))
        self.assertTrue(got[0]["until"])
        self.assertEqual(got[1]["eval"], "")
        self.assertIn("agreement.txt", got[2]["eval"])

    def test_a_browser_on_another_computer_names_the_machine_and_takes_the_code(self):
        self.setup.at, self.setup.local, given = "login", False, []
        self.setup.give = lambda step, text: given.append((step, text)) or (202, {"ok": True})
        self.setup.status = lambda real=self.setup.status, **kw: {**real(), "local": False}
        got = self.open(self.until("document.querySelector('.first-sign')?.dataset.kind === 'choose'"), self.text(".first-start"),
                        {"mclick": ".first-sign .btn"}, self.until("document.querySelector('.first-sign').dataset.kind === 'remote'"), {"sleep": 400},
                        {"mclick": ".first-sign input"}, {"typed": "abc#def"}, {"sleep": 2500}, {"key": "Enter"}, {"sleep": 500})
        import socket
        self.assertIn(f"on the computer {socket.gethostname().split('.')[0]}", got[5]["eval"])
        self.assertTrue(got[7]["until"])
        self.assertEqual(given, [("login", "abc#def")])

    def test_a_restart_before_the_first_word_leaves_the_screen_and_the_sign_in(self):
        self.ev("core.started", pid=2, i18n=1, first_run=1, hub_batch=1)
        self.ev("session.exited", "hub", why="reconcile", channel="core")
        got = self.open(self.until("document.querySelectorAll('.first-task').length === 3 && !!document.querySelector('.first-sign .btn')"), {"sleep": 500},
                        {"eval": "document.querySelector('.setupbar').hidden"}, {"eval": "document.querySelectorAll('main .feed .row.sys').length"},
                        {"eval": "location.hash = '#/settings'; 1"}, self.until("!document.querySelector('.setupbar').hidden", 5000))
        self.assertTrue(got[4]["until"])
        self.assertEqual((got[6]["eval"], got[7]["eval"]), (True, 0))
        self.assertTrue(got[9]["until"], "on another screen the band says it")

    def test_a_low_window_opens_the_screen_at_its_heading(self):
        for size in ((1040, 560), (320, 560)):
            with self.subTest(size=size):
                got = self.open(self.until("!!document.querySelector('.first-load')"), {"sleep": 900},
                                {"eval": "(() => { const h = document.querySelector('.first-start h1').getBoundingClientRect(), f = document.querySelector('main .feed').getBoundingClientRect(); return h.top >= f.top; })()"},
                                {"eval": "(() => { const n = document.querySelector('main .feed-inner'); n.scrollTop = 9999; const b = document.querySelector('.first-load').getBoundingClientRect(); return b.bottom <= document.querySelector('main .feed').getBoundingClientRect().bottom + 1; })()"},
                                size=size)
                self.assertEqual((got[4]["until"], got[6]["eval"], got[7]["eval"]), (True, True, True))

    def test_a_refused_press_is_said_beside_the_buttons(self):
        self.setup.local, self.setup.at = False, "login"
        self.setup.status = lambda real=self.setup.status, **kw: {**real(), "local": False}
        got = self.open(self.until("!!document.querySelector('.first-sign .btn')"), {"mclick": ".first-sign .btn"}, self.until("!!document.querySelector('.first-sign input')"), {"sleep": 400},
                        {"mclick": ".first-sign input"}, {"typed": "abc"}, {"key": "Enter"}, self.until("!!document.querySelector('.first-sign [role=alert]')"))
        self.assertTrue(got[-1]["until"])

    def test_the_task_does_not_take_a_second_press_until_its_helper_is_here(self):
        self.open(self.until("document.querySelectorAll('.first-task').length === 3"), {"mclick": ".first-task"}, {"sleep": 700},
                  {"eval": "document.querySelectorAll('.first-task:disabled').length"}, {"eval": "document.querySelector('.first-task').click(), 1"}, {"sleep": 500})
        self.assertEqual(len([e for e in self.spooled() if e["type"] == "session.requested"]), 1)

    def test_a_second_press_right_after_the_feed_changed_reaches_nobody(self):
        self.open(self.until("document.querySelectorAll('.first-task').length === 3"),
                  {"eval": """new MutationObserver((_, o) => {
                      const b = document.querySelector('.first-who .first-sign .btn');
                      if (!b) return;
                      o.disconnect();
                      b.click();
                      setTimeout(() => { window.__early = document.querySelector('.first-sign').dataset.kind; }, 100);
                    }).observe(document.body, { childList: true, subtree: true }), 1"""}, {"mclick": ".first-task"})
        self.core("session.requested")
        got = self.page(self.until("!!window.__early"), {"eval": "window.__early"})
        self.assertEqual(got[1]["eval"], "choose")

    def test_the_code_of_chatgpt_is_copied_and_its_page_opened_by_one_press(self):
        self.setup.at = "code"
        got = self.open(self.until("document.querySelector('.first-sign')?.dataset.kind === 'code'"),
                        {"eval": "[...document.querySelectorAll('.first-sign .btn')].map((b) => [b.tagName, b.textContent, b.href || ''])"}, self.text(".first-sign"),
                        *self.shot("code"))
        self.assertTrue(got[4]["until"])
        self.assertEqual(got[5]["eval"][0], ["A", "Copy the code and open the sign-in", "https://auth.openai.com/device"])
        self.assertIn("K7QF-2MXD", got[6]["eval"])


class Old(PageInChrome):
    """A hub of an earlier core, updated before anybody wrote: the page as it was."""

    def test_no_first_screen_and_the_band_as_before(self):
        self.web._setup = Setup()
        self.ev("core.started", pid=1, i18n=1)
        self.ev("session.requested", "hub", session_id="s-hub", cwd="/w", kind="hub", channel="core")
        self.ev("core.started", pid=2, i18n=1, first_run=1)
        got = self.page({"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/"}, {"until": "!document.querySelector('.setupbar').hidden && !document.querySelector('main .feed').innerText.includes('Loading')", "ms": 8000},
                        {"eval": "!!document.querySelector('.first-start, .first-who')"}, {"eval": "document.querySelector('main .feed').innerText"})
        self.assertTrue(got[2]["until"])
        self.assertFalse(got[3]["eval"])
        self.assertIn("Write the hub a task or a question", got[4]["eval"])


def load_tests(loader, standard, pattern):
    return unittest.TestSuite(c(n) for c in (First, Old) for n in c.__dict__ if n.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
