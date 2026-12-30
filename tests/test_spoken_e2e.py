"""The feed's mark on the owner's words sent by voice (core/spoken.py, js/who.js heard), in Chrome: said next to the time,
in "Brief" too, and only on them."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import unittest
from unittest import mock

from core import i18n, journal, machines, reducer
from tests import test_web_e2e as E
from tests.test_minihub_bus import ASK

SHOTS = os.environ.get("HUB_TEST_SHOTS")
WEB = {"channel": "web", "owner": True}
MARKS = """[...document.querySelectorAll('.row.mine')].map((r) => [r.querySelector('.own-text').textContent,
  r.querySelector('.meta .said-aloud')?.textContent || ''])"""
FITS = "document.querySelector('#main').scrollWidth <= document.querySelector('#main').clientWidth"


@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class Spoken(E.PageInChrome):
    def test_words_sent_by_voice_say_so(self):
        for lang in ("en", "ru"):
            cfg = os.path.join(self.state, "hub.json")
            with open(cfg, "w", encoding="utf-8") as f:
                json.dump({"update": {"enabled": False}, "language": lang}, f)
            with mock.patch.dict(os.environ, {"HUB_CONFIG": cfg}):
                name = f"maps-{lang}"
                self.ev("session.requested", name, session_id="s-" + name, cwd="/home/x/maps", channel="cli", owner=True)
                self.ev("session.started", name, session_id="s-" + name)
                for how in ("sent", "draft", None):
                    e = self.j.append("message.received", None, {"to": name, "text": f"words {how}", **WEB,
                                                                 **({"spoken": how} if how else {})})
                    self.ev("turn.started", name, marker=f"m{e['seq']}")
                    self.ev("turn.result", name, text="Done.")
                    self.ev("turn.stopped", name)
                self.hub_speaks(lang)
                said = ", " + i18n.tr(lang, "web.feed.spoken")
                for theme in ("clean", "classic"):
                    for w in (1300, 390):
                        with self.subTest(f"{lang} {theme} {w}"):
                            got = self.page({"go": "about:blank"}, {"local": {"hub.theme": json.dumps({"id": f"core:{theme}"})}},
                                            {"size": [w, 800]}, {"go": f"http://127.0.0.1:{self.port}/#/s/{name}"},
                                            {"until": "document.querySelectorAll('.row.mine').length === 3", "ms": 30000},
                                            {"eval": MARKS}, {"eval": FITS},
                                            *([{"shot": os.path.join(SHOTS, f"spoken-{lang}-{theme}-{w}.png")}] if SHOTS else []))
                            marks, fits = [g["eval"] for g in got if "eval" in g][-2:]
                            self.assertEqual(marks, [["words sent", said], ["words draft", ""], ["words None", ""]])
                            self.assertTrue(fits)

    def test_a_resend_of_words_sent_by_voice_is_a_dictated_one(self):
        """An undelivered one sent again by a press: "draft" with a number, so that it answers no card opened since."""
        self.ev("session.requested", "a", session_id="s-a", cwd="/w")
        self.ev("session.started", "a", session_id="s-a")
        self.ev("message.received", None, to="a", text="add the night map", spoken="sent", **WEB)
        patch = ("(() => { const {S, render} = window.__m; const id = S.snap.timelines.a.filter((i) => i.kind === 'in').pop().id; "
                 "S.snap.messages[id] = {state: 'failed', reason: 'session stopped'}; "
                 "S.snap.sessions.find((x) => x.name === 'a').retired = true; render(); return id; })()")
        click = ("(() => { const b = [...document.querySelectorAll('.strip-row button')].find((x) => x.textContent === 'Send again'); "
                 "if (!b) return 0; b.click(); return 1; })()")
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a"}, {"wait": "add the night map"}, {"eval": self.PREP}, {"sleep": 400},
                        {"eval": patch}, {"sleep": 300}, {"eval": click}, {"sleep": 800}, {"eval": "JSON.stringify(window.__calls)"})
        self.assertEqual(got[6]["eval"], 1)
        ((path, body),) = json.loads(got[8]["eval"])
        self.assertEqual((path, body["text"], body["spoken"]), ("/api/send", "add the night map", "draft"))
        self.assertTrue(body["wake"])   # a stopped executor gets them itself, not whoever raised it
        self.assertRegex(body["client_id"], "^[0-9a-f]{32}$")

    def test_a_resend_of_dictated_words_leaves_the_card_opened_since(self):
        """Dictated words sent by a press were not delivered, a card came up meanwhile: "Send again" says they were
        dictated, as the first send did, and the card waits on. Typed ones answer the only open card, as ever."""
        self.ev("core.started", None, i18n=1, spoken=1)
        for name, how in (("maps", "draft"), ("tiles", None)):
            self.ev("session.requested", name, session_id="s-" + name, cwd="/w", channel="cli", owner=True)
            self.ev("session.started", name, session_id="s-" + name)
            words = "check the refunds " + name
            e = self.j.append("message.received", None, {"to": name, "text": words, **WEB, **({"spoken": how} if how else {})})
            mid = f"m{e['seq']}"
            for n in range(1, machines.MAX_ATTEMPTS + 1):
                self.ev("timer.fired", mid, attempt=n, n=n)
            self.ev("turn.started", name, marker=None, prompt_head="x")
            self.ev("permission.requested", name, request_id="r-" + name, **ASK)
            self.ev("turn.result", name, text="asked")
            self.ev("turn.stopped", name)
            state = self.folded()
            self.assertEqual((state["messages"][mid]["state"], len(state["sessions"][name]["asks"])), ("failed", 1))
            with self.subTest(name):
                self.page({"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/s/{name}"},
                          {"until": "!!document.querySelector('.strip-row[data-k=fail] button')", "ms": 8000},
                          {"eval": "document.querySelector('.strip-row[data-k=fail] button').click(), 1"}, {"sleep": 1200})
                (again,) = [x["data"] for x in self.spooled() if x["type"] == "message.received" and x["data"]["text"] == words]
                self.assertEqual((again["to"], again.get("spoken")), (name, how))
                self.j.append("message.received", None, again)
                state = self.folded()
                self.assertEqual(len(state["sessions"][name]["asks"]), 1 if how else 0)

    def folded(self):
        return reducer.replay(journal.read(self.j.path))

    def test_dictated_words_corrected_by_hand_or_kept_over_a_reload_answer_no_card(self):
        self.ev("core.started", None, i18n=1, spoken=1)
        self.ev("session.requested", "a", session_id="s-a", cwd="/w")
        self.ev("session.started", "a", session_id="s-a")
        put = ("(() => { const {S} = window.__m; S.drafts.a = S.dictated.a = 'check the refnuds'; const f = document.getElementById('msg'); "
               "f.value = 'check the refunds'; f.dispatchEvent(new Event('input', {bubbles: true})); return 1; })()")
        at = {"go": f"http://127.0.0.1:{self.port}/#/s/a"}
        ready = {"until": "!!document.getElementById('msg') && document.querySelector('#main').dataset.for === 'a'", "ms": 8000}
        for reload in (False, True):
            with self.subTest(reload=reload):
                self.page({"go": "about:blank"}, at, ready, {"eval": self.PREP}, {"sleep": 400}, {"eval": put}, {"sleep": 700},
                          *([{"go": "about:blank"}, at, ready, {"until": "document.getElementById('msg').value === 'check the refunds'", "ms": 5000}]
                            if reload else []), {"mclick": "#main form.composer .send"}, {"sleep": 1200},
                          *([] if reload else [{"eval": "JSON.stringify(window.__calls)"}]))
                last = [e["data"] for e in self.spooled() if e["type"] == "message.received"]
                self.assertEqual([(d["text"], d.get("spoken")) for d in last][-1:], [("check the refunds", "draft")])


def load_tests(loader, standard, pattern):
    """Only this module's tests: the page's own run in tests/test_web_e2e.py."""
    return unittest.TestSuite([Spoken(n) for n in ("test_words_sent_by_voice_say_so",
                                                      "test_dictated_words_corrected_by_hand_or_kept_over_a_reload_answer_no_card",
                                                      "test_a_resend_of_words_sent_by_voice_is_a_dictated_one",
                                                      "test_a_resend_of_dictated_words_leaves_the_card_opened_since")])


if __name__ == "__main__":
    unittest.main()
