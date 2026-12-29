"""Errands of voice control on the page (the bundled plugin "dive"; core/errands.py, spec d4704025 section 5), in Chrome with
the real server and the real fold: what the person tells a session by voice is kept by the core as an errand, and what they
say more about it goes to whoever has it, under its number."""
import tests  # noqa: F401 — keep the machine's settings out
import time
import unittest

from tests import test_dive_core_e2e as C
from tests import test_dive_e2e as D
from tests import test_web_e2e as E
from tests.fakes import cut

KEEPS = {**C.NOW, "errands_on": 1}   # a core that keeps errands
HASH = "decodeURIComponent(location.hash)"
BY = lambda name: {"channel": "session", "owner": False, "sender": name}  # noqa: E731 — a command of that session


@cut.needs("listen")
@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class Errands(C.Core):
    def kept(self):
        """[(the errand, who has it, its state, the words said about it)] as the core holds them."""
        st = self.fold()
        return [(e["id"], e["to"], e["state"], [st["messages"][m]["text"] for m in (e["message"], *e["adds"])]) for e in (st.get("errands") or {}).values()]

    def test_words_passed_by_voice_are_an_errand_and_more_about_it_goes_under_its_number(self):
        self.core(KEEPS)
        self.said(*D.said("Rebuild the south", "pass maps"), *self.note_with("maps"), phrase="Rebuild the south")
        ((eid, to, state, words),) = self.kept()
        self.assertEqual((to, state, words), ("maps", "open", ["Rebuild the south"]))
        # "and the north too", said from another screen: the model names the errand, the page finds who has it
        self.said({"until": "(D.hub.snapshot().errands || []).length === 1", "ms": 8000}, *D.said("and the north too", f"add {eid}"),
                  *self.note_with("maps"), phrase="and the north too")
        self.assertEqual(self.kept(), [(eid, "maps", "open", ["Rebuild the south", "and the north too"])])
        # an errand the model made up is no errand: the words stay under the plate
        got = self.said(*D.said("and the east", "add e999999"), *self.note_with("the east"), phrase="and the east")
        self.assertIn("Not sent", got[-1][0])
        self.assertEqual(len(self.kept()[0][3]), 2)

    def errand(self, words="Rebuild the south", to="maps", *after):
        """The words went by voice and are an errand; → its number. The page stays as it is for the steps that follow."""
        self.core(KEEPS)
        self.said(*D.said(words, f"pass {to}"), *self.note_with(to), *after, phrase=words)
        return self.kept()[-1][0]

    def turn(self, name, words, done="", closes="", how="done"):
        """The session's turn on these words of the person: it closes the errand in it, and its result."""
        msg = [m for m in self.fold()["messages"].values() if m["session"] == name and words in m["text"]][-1]
        self.ev("turn.started", name, marker=msg["id"])
        if closes:
            self.ev("errand.closed_requested", closes, how=how, text=done, **BY(name))
        if done:
            self.ev("session.said", name, text=done)
            self.ev("turn.result", name, is_error=False, text=done)

    def then(self, *steps):
        return [g["eval"] for g in self.page(*steps) if isinstance(g.get("eval"), list)]

    def told(self, eid):
        """The change of the errand the owner has been told of, of those there were."""
        for _ in range(40):   # the core is told once the word has stood on the plate: a moment after it
            e = self.fold()["errands"][eid]
            if e["shown"] == e["rev"]:
                break
            time.sleep(0.1)
        return e["shown"], e["rev"]

    def test_an_answer_the_window_shows_and_its_errand_done_are_one_news(self):
        """The session answered and closed the errand in the same turn: "maps answered" and "maps has done it" stood one after
        the other about one thing. The answer is open on the screen - the plate says nothing, and the errand is told."""
        eid = self.errand("Rebuild the south", "maps", {"until": f"{HASH} === '#/s/maps'", "ms": 5000})
        self.turn("maps", "Rebuild the south", done="The south is rebuilt.", closes=eid)
        got = self.then({"until": "document.querySelector('main .feed')?.innerText.includes('The south is rebuilt')", "ms": 8000}, {"sleep": 4500}, {"eval": f"[{D.NOTE}]"})
        self.assertEqual((got, self.told(eid)), ([[""]], (1, 1)))

    def test_an_errand_closed_when_nobody_waits_for_an_answer_is_told_of_by_the_plate_once(self):
        """Closed later, by a turn of its own: the plate says so, with what the person asked and what came of it."""
        eid = self.errand()
        self.turn("maps", "Rebuild the south", done="Started on the south.")
        self.then({"until": "document.querySelector('main .feed')?.innerText.includes('Started on the south')", "ms": 8000}, {"sleep": 600})
        self.ev("errand.closed_requested", eid, how="done", text="the south is rebuilt, nine tiles", **BY("maps"))
        got = self.then({"until": f"{D.NOTE}.includes('has done it')", "ms": 8000}, {"eval": f"[{D.NOTE}]"}, *D.said("and", "ok"),
                        {"eval": "[sees.did.filter((x) => x.includes('errand')).length]"})
        self.assertEqual((got, self.told(eid)), ([["maps has done it: Rebuild the south. the south is rebuilt, nine tiles|"], [1]], (1, 1)))

    def test_what_changed_while_the_voice_was_off_is_one_line_when_it_is_turned_on(self):
        eid = self.errand("Rebuild the south", "maps", D.js("D.turn(false)"), {"until": "!D.on", "ms": 5000})
        self.ev("errand.closed_requested", eid, how="not_done", text="no access to the tiles", **BY("maps"))
        got = self.then({"sleep": 1500}, D.js("D.turn(true)"), {"until": f"{D.NOTE}.includes('away')", "ms": 8000}, {"eval": f"[{D.NOTE}]"})
        self.assertEqual((got, self.told(eid)), ([["While you were away: not done 1|"]], (1, 1)))

    def test_shots_of_the_plate_when_an_errand_is_done(self):
        """HUB_TEST_SHOTS=<folder>: the plate that tells of an errand done."""
        if not D.SHOTS:
            self.skipTest("HUB_TEST_SHOTS is not set")
        import os
        eid = self.errand()
        self.turn("maps", "Rebuild the south", done="Started on the south.")
        self.then({"until": "document.querySelector('main .feed')?.innerText.includes('Started on the south')", "ms": 8000}, {"sleep": 600})
        self.ev("errand.closed_requested", eid, how="done", text="the south is rebuilt, nine tiles; the east was not touched", **BY("maps"))
        self.then({"until": f"{D.NOTE}.includes('has done it')", "ms": 8000}, {"sleep": 600},
                  *({"shot": os.path.join(D.SHOTS, f"dive-errand-done-{look}-{width}.png"), "theme": look, "width": width, "height": 700}
                    for look in ("light", "dark") for width in (1300, 390)))

    def test_a_core_that_keeps_no_errands_gets_the_words_as_before(self):
        self.core(C.NOW)
        self.said(*D.said("Rebuild the south", "pass maps"), *self.note_with("maps"), phrase="Rebuild the south")
        self.assertEqual((self.kept(), self.got("Rebuild the south")), ([], [("maps", "sent", True)]))


def load_tests(loader, _standard, _pattern):
    """Only its own tests: the class inherits those of the core's rules, and they run in their own module."""
    return unittest.TestSuite(Errands(n) for n in Errands.__dict__ if n.startswith("test"))
