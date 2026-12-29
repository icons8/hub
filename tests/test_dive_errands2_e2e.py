"""Errands of voice control on the page, what the review found (29.12): words about an errand that were lost on their way,
and news of the plate that stayed or went when they should not. In Chrome with the real server and the real fold."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import time
import unittest

from modules.voice import heard
from tests import test_dive_e2e as D
from tests import test_dive_errands_e2e as T
from tests import test_web_e2e as E
from tests.fakes import cut

# the mode with a part that gathers remarks when the test says so, and takes a list handed over as the real one does
LOAD = "(Promise.all(['send', 'follow', 'errands'].map((f) => import(`/ext/dive/${f}.js`))).then(([s, f, e]) => { window.R = { ...s, ...f, ...e }; }), !!window.R)"
REMARKS = ("[R.attachSend, R.attachWatch, R.attachErrands, () => ({ notes: () => !!window.gathering,"
           " plan: (steps) => (window.handed = steps, [{ id: 'collect', name: steps[0][1], run() {}, check: () => true }]) })]")
# the core refuses the first message that leaves, or every "give it to the hub"
REFUSE = D.js("window.real = window.fetch, window.fetch = (u, o) => String(u).startsWith('/api/send') && o?.method === 'POST' && !window.once"
              " ? (window.once = 1, Promise.resolve(new Response(JSON.stringify({ ok: false, receipt: 'refused', error: 'maps is busy' }), { status: 409 }))) : real(u, o)")
NO_HUB = D.js("window.real = window.fetch, window.fetch = (u, o) => String(u) === '/api/errand' && JSON.parse(o.body).do === 'hub'"
              " ? Promise.resolve(new Response(JSON.stringify({ error: 'the hub is not here' }), { status: 409 })) : real(u, o)")


@cut.needs("listen")
@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class More(T.Errands):
    def said(self, *steps, phrase, parts=""):
        if not parts:
            return super().said(*steps, phrase=phrase)
        heard.keep("r-1", 1, phrase)
        self.addCleanup(heard._runs.clear)
        up = json.loads(json.dumps(D.UP).replace("hear() {}", "run: () => 'r-1', hear() {}").replace("swap: 0 }", f"swap: 0, parts: {parts} }}"))
        at = [{"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/s/design"}, {"until": LOAD, "ms": 8000}, *up]
        return [g["eval"] for g in self.page(*at, *steps) if isinstance(g.get("eval"), list)]

    def errands(self, *said):
        """A phrase an errand, to maps; → their numbers. The page is loaded anew for each."""
        self.core(T.KEEPS)
        for no, words in enumerate(said, 1):
            heard.keep("r-1", no, words)
        for words in said:
            super().said(*D.said(words, "pass maps"), *self.note_with("maps"), phrase=words)
        return [e[0] for e in self.kept(len(said))]

    def halted(self, eid, name="maps"):
        """Two checks of the core, and no word about the errand from whoever has it: it has stalled."""
        at = time.time()
        for wait in (700, 8000):
            at += wait
            self.j.append("timer.fired", f"errand:{eid}", {"attempt": 0}, ts=at)
            check = self.fold()["errands"][eid]["check"]
            self.j.append("turn.started", name, {"marker": check}, ts=at + 5)
            self.j.append("turn.result", name, {"is_error": False, "text": "ok"}, ts=at + 10)

    def words(self, eid):
        return [(m["session"], m["text"]) for m in (self.fold()["messages"][x] for x in self.fold()["errands"][eid]["adds"])]

    def test_two_errands_of_one_session_called_off_in_one_answer_are_two_messages(self):
        """"Cancel both": the model gave two lines, one an errand, with the same words - the second was taken for the first
        said twice and went nowhere."""
        south, north = self.errands("Rebuild the south", "Count the north")
        heard.keep("r-1", 1, "cancel both")
        self.said(*D.said("cancel both", f"add {south} | No need any more.", f"add {north} | No need any more."), {"sleep": 2500}, phrase="cancel both")
        self.assertEqual((self.words(south), self.words(north)), ([("maps", "No need any more.")], [("maps", "No need any more.")]))

    def test_more_about_an_errand_said_while_remarks_are_gathered_goes_as_it_is(self):
        """They gather remarks about a screen and say "maps, no need for the summary": the cancel did not go, and the list
        of remarks landed in the field of maps."""
        (eid,) = self.errands("Prepare the summary")
        heard.keep("r-1", 1, "maps, no need for the summary")
        got = self.said(D.js("window.gathering = true"), *D.said("maps, no need for the summary", f"add {eid}"), {"sleep": 2500},
                        {"eval": "[window.handed || null]"}, phrase="maps, no need for the summary", parts=REMARKS)
        self.assertEqual((got[-1], self.words(eid)), ([None], [("maps", "maps, no need for the summary")]))

    def test_the_press_under_words_that_did_not_go_sends_them_to_whoever_has_the_errand_now_under_its_number(self):
        """The errand was given to the hub meanwhile: the press sent a plain message to maps, and the errand heard nothing."""
        (eid,) = self.errands("Rebuild the south")
        heard.keep("r-1", 1, "and the north too")
        self.said(REFUSE, *D.said("and the north too", f"add {eid}"), self.plate("Not sent"), phrase="and the north too")
        self.turn("maps", "Rebuild the south", done="Looking.")
        self.ev("session.requested", "hub", session_id="s-hub", cwd="/home/x/hub", channel="cli", owner=True, kind="hub")
        self.ev("session.started", "hub", session_id="s-hub")
        self.ev("errand.pass_requested", eid, text="not mine", **T.BY("maps"))
        got = self.then({"until": "(D.hub.snapshot().errands || []).some((e) => e.to === 'hub')", "ms": 8000}, D.js("D.redraw()"), {"eval": f"[{D.NOTE}]"},
                        {"mclick": ".dive-press"}, {"until": f"!{D.NOTE}.includes('Not sent')", "ms": 8000}, {"sleep": 600})
        self.assertIn("Send to the hub", got[0][0])
        self.assertEqual(self.words(eid)[-1], ("hub", "and the north too"))

    def plate(self, text):
        return {"until": f"{D.NOTE}.includes({json.dumps(text)})", "ms": 8000}

    def test_give_to_the_hub_that_is_refused_leaves_the_line_and_its_press_with_the_reason(self):
        """The line and the press went as if the hub had taken the errand."""
        (eid,) = self.errands("Rebuild the south")
        self.turn("maps", "Rebuild the south", done="Started.")
        self.halted(eid)
        got = self.then(NO_HUB, self.plate("does not answer"), {"mclick": ".dive-press"}, self.plate("the hub is not here"), {"eval": f"[{D.NOTE}]"})
        self.assertEqual(got, [["maps does not answer: Rebuild the south. the hub is not here|Give to the hub"]])
        self.assertEqual(self.fold()["errands"][eid]["state"], "stalled")

    def test_a_refusal_of_the_core_to_mark_a_news_as_told_is_not_asked_about_every_second(self):
        (eid,) = self.errands("Rebuild the south")
        self.turn("maps", "Rebuild the south", done="Started.")
        refuse = D.js("window.marks = 0, window.real = window.fetch, window.fetch = (u, o) => String(u) === '/api/errand' && JSON.parse(o.body).do === 'shown'"
                      " ? (marks += 1, Promise.resolve(new Response(JSON.stringify({ error: 'no' }), { status: 409 }))) : real(u, o)")
        self.then(refuse)
        self.ev("errand.closed_requested", eid, how="done", text="the south is rebuilt", **T.BY("maps"))
        got = self.then(self.plate("has done it"), {"sleep": 3500}, {"eval": "[marks]"})
        self.assertEqual(got, [[1]])

    def test_the_word_that_an_errand_waits_for_the_person_goes_when_its_card_is_answered(self):
        (eid,) = self.errands("Rebuild the south")   # (the page was loaded anew since: the window waits for no answer of maps)
        heard.keep("r-1", 1, "and now")
        self.said(*D.said("and now", "ok"), phrase="and now")
        msg = [m for m in self.fold()["messages"].values() if m["session"] == "maps" and "Rebuild the south" in m["text"]][-1]
        self.ev("turn.started", "maps", marker=msg["id"])
        self.ev("permission.requested", "maps", request_id="r-maps", tool="AskUserQuestion", interactive=True,
                input={"questions": [{"question": "Which half first?", "header": "Card", "options": [{"label": "East", "description": ""}, {"label": "West", "description": ""}]}]})
        self.assertEqual(self.then(self.plate("maps waits for you"), {"eval": f"[{D.NOTE}]"}), [["maps waits for you: Rebuild the south|"]])
        self.ev("permission.answered", "maps", request_id="r-maps", answers={"Which half first?": "East"}, channel="web", owner=True)
        self.assertEqual(self.then({"until": f"!{D.NOTE}.includes('waits for you')", "ms": 6000}, {"eval": f"[{D.NOTE}]"}), [[""]])


def load_tests(loader, _standard, _pattern):
    """Only its own tests: the class inherits those of the errands' page, and they run in their own module."""
    return unittest.TestSuite(More(n) for n in More.__dict__ if n.startswith("test"))
