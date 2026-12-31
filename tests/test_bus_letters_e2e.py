"""A letter to another hub in a session's feed, in Chrome: the thread says that it has not gone while it stands on the
owner's card, that it waits for a reply once it went, and that it was not sent when he said no, with no reload; that hub's
other words do not become its answer."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import unittest
from unittest import mock

from core import i18n
from tests import test_web_e2e as E

SHOTS = os.environ.get("HUB_TEST_SHOTS")
CORE = {"channel": "core"}
L = {"channel": "session", "owner": False, "sender": "liaison"}
FP = "hb1-" + "b" * 26
# each thread of the feed: [what its head says, its letters and words, whether the letter has a time]
THREADS = """[...document.querySelectorAll('.feed .row.hubth')].map((r) => [r.querySelector('.hubth-dim').textContent,
  [...r.querySelectorAll('.hubth-txt')].map((n) => n.textContent.trim()), !!r.querySelector('.hubth-m.out .ago')])"""
WIDE = "document.querySelector('#main').scrollWidth <= document.querySelector('#main').clientWidth"


@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class LettersInTheFeed(E.PageInChrome):
    def bus(self):
        self.ev("session.requested", "maps", session_id="s-maps", cwd="/home/x/maps", channel="cli", owner=True)
        self.ev("session.started", "maps", session_id="s-maps")
        self.ev("session.requested", "liaison", session_id="s-l", cwd="/home/x/l", liaison=True, role="agent", **CORE)
        self.ev("session.started", "liaison", session_id="s-l")
        self.ev("core.bus_enabled", None, fp="hb1-" + "a" * 26, sign_pub="QQ==", enc_pub="QQ==", lib="50", label="Mine")
        self.ev("core.bus_contact_added", None, name="north", fp=FP, label="North", sign_pub="QQ==", enc_pub="QQ==",
                relays=[], agents={}, bus_v=2, status="known", verified=True)

    def letter(self, text):
        e = self.j.append("message.received", None, {"to": "liaison", "text": text, "bus_to": "north", "bus_to_via": "local",
                                                     "channel": "session", "owner": False, "sender": "maps"})
        self.ev("turn.started", "liaison", marker=f"m{e['seq']}")
        return f"m{e['seq']}"

    def sent(self, text):
        e = self.j.append("bus.send_requested", None, {"contact": "north", "text": text, **L})
        self.ev("core.bus_out", None, out=f"o{e['seq']}", id="d" * 32, kind="message", envelope="x", exp=2_000_000_000)
        self.ev("turn.result", "liaison", text="Sent.")

    def word(self, text, passed=True):
        e = self.j.append("core.bus_received", None, {
            "hub": FP, "contact": "north", "id": text.encode().hex()[:32].ljust(32, "0"), "exp": 2_000_000_000, "cls": "liaison", "ts": 1_700_000_000, "status": "ok",
            "kind": "message", "size": 100, "agent_from": "tiles", "agent_to": None, "label": "North", "thread": "e" * 32,
            "in_reply_to": None, "seq": 1, "text": text})
        if passed:   # an answer in the thread of its letter the core gives to the session itself
            e = self.j.append("core.bus_passed", None, {"inbox": f"b{e['seq']}", "to": "maps"})
        self.ev("turn.started", "maps", marker=f"m{e['seq']}")   # the session read it: before that it is in the queue
        self.ev("turn.result", "maps", text="Read.")

    def threads(self, want):
        got = self.page({"until": f"JSON.stringify({THREADS}) === {json.dumps(json.dumps(want, ensure_ascii=False, separators=(',', ':')))}", "ms": 10000},
                        {"eval": THREADS})
        self.assertEqual(got[1]["eval"], want)

    def look(self, name):
        for theme in ("clean", "classic") if SHOTS else ():
            for dark in ("light", "dark"):
                for w in (1300, 390):
                    self.page({"go": "about:blank"}, {"local": {"hub.theme": json.dumps({"id": f"core:{theme}"})}}, {"size": [w, 800]},
                              {"go": f"http://127.0.0.1:{self.port}/#/s/maps"}, {"until": f"{THREADS}.length > 0", "ms": 30000}, {"sleep": 700},
                              {"shot": os.path.join(SHOTS, f"{name}-{theme}-{dark}-{w}.png"), "theme": dark})

    def story(self, lang):
        t = lambda key, **kw: i18n.tr(lang, "web.feed." + key, **kw)   # noqa: E731
        one, two = t("hub_count", n=1) + ", ", t("hub_count", n=2)
        self.bus()
        self.letter("Are the tiles ready?")
        self.hub_speaks(lang)
        self.page({"size": [390, 800]}, {"go": f"http://127.0.0.1:{self.port}/#/s/maps"}, {"until": f"{THREADS}.length === 1", "ms": 30000},
                  {"eval": "(window.__same = true, 1)"})
        first = [one + t("hub_unsent"), ["Are the tiles ready?"], False]
        self.threads([first])
        self.look(f"{lang}-unsent")
        if SHOTS:
            self.page({"go": f"http://127.0.0.1:{self.port}/#/s/maps"}, {"until": f"{THREADS}.length === 1", "ms": 30000}, {"eval": "(window.__same = true, 1)"})
        self.word("The road map moved")      # another matter: not the answer to a letter that has not gone
        aside = [f"tiles, {t('hub_count', n=1)}", ["The road map moved"], False]
        self.threads([first, aside])
        self.sent("The tiles: are they ready?")   # the owner's correction: the liaison's own text, no basis
        first = [one + t("hub_waiting"), ["Are the tiles ready?"], True]
        self.threads([first, aside])
        no = self.letter("Send us the keys")
        self.threads([first, aside, [one + t("hub_unsent"), ["Send us the keys"], False]])
        self.ev("bus.decline_requested", None, inbox=no, why="the owner said no", **L)
        last = [one + t("hub_not_sent"), ["Send us the keys"], False]
        self.threads([first, aside, last])
        self.word("They are ready", passed=False)
        self.threads([aside, last, [f"tiles, {two}", ["Are the tiles ready?", "They are ready"], True]])
        got = self.page({"eval": "window.__same === true"}, {"eval": WIDE})
        self.assertEqual([g["eval"] for g in got], [True, True])   # never reloaded; nothing sticks out on a phone
        self.look(f"{lang}-after")

    def test_a_letter_says_whether_it_went(self):
        self.story("en")

    def test_in_russian(self):
        cfg = os.path.join(self.state, "hub.json")
        with open(cfg, "w", encoding="utf-8") as f:
            json.dump({"update": {"enabled": False}, "language": "ru"}, f)
        with mock.patch.dict(os.environ, {"HUB_CONFIG": cfg}):
            self.story("ru")


def load_tests(loader, standard, pattern):
    """Only this module's tests: the page's own run in tests/test_web_e2e.py."""
    return unittest.TestSuite([LettersInTheFeed(n) for n in ("test_a_letter_says_whether_it_went", "test_in_russian")])


if __name__ == "__main__":
    unittest.main()
