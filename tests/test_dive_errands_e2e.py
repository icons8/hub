"""Errands of voice control on the page (the bundled plugin "dive"; core/errands.py, spec d4704025 section 5), in Chrome with
the real server and the real fold: what the person tells a session by voice is kept by the core as an errand, and what they
say more about it goes to whoever has it, under its number."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import time
import unittest

from modules.voice import heard
from tests import test_dive_core_e2e as C
from tests import test_dive_e2e as D
from tests import test_web_e2e as E
from tests.fakes import cut

KEEPS = {**C.NOW, "errands_on": 1}   # a core that keeps errands


class _Step:
    """A step of the page made of a text with a place for a selector."""

    def __init__(self, text):
        self.text = text

    def __mod__(self, what):
        return {"eval": self.text % what}
HASH = "decodeURIComponent(location.hash)"
# under a finger: the middle of a press and 20 px from it to every side are its own, and the cross's corner is not "Remove"
ZONES = ("(() => { const own = (el, dx, dy) => { const r = el.getBoundingClientRect(), at = document.elementFromPoint(r.x + r.width / 2 + dx, r.y + r.height / 2 + dy); return at === el || el.contains(at); };"
         " const zone = (el) => [[0, 0], [0, -20], [0, 20], [-20, 0], [20, 0]].every(([dx, dy]) => own(el, dx, dy));"
         " const li = document.querySelector('.dive-errands li'), drop = li.querySelector('.dive-drop'), shut = document.querySelector('.dive-note .dive-shut');"
         " return [zone(drop), zone(shut), zone(li.querySelector('.dive-name')), !own(drop, 0, -24) || !own(shut, 0, 24)]; })()")
PRESS_LINE = {"eval": "(document.querySelector('.dive-tally').click(), 1)"}   # the line "Errands: ..." folds the list
READY = {"until": f"{ZONES}.every(Boolean)", "ms": 6000}   # the card has come into its place in the narrow window
PRESS = _Step("(document.querySelector('.dive-errands %s').click(), 1)")   # a press in the list (a row may stand under its edge: the list scrolls)
# the list under the plate: its line, and of every row the words, the state, who does it, what came of it or the press
ROWS = ("[document.querySelector('.dive-tally').textContent, [...document.querySelectorAll('.dive-errands li')].map((li) => [li.querySelector('.dive-asked').textContent, "
        "li.querySelector('.dive-state').textContent, li.querySelector('.dive-name').textContent, (li.querySelector('.dive-result') || li.querySelector('.dive-next'))?.textContent || ''])]")
# what stands under the plate, and since when: [[its text, ms]] of every change
TIMES = D.js(f"(window.stood = [], setInterval(() => {{ const now = {D.NOTE}; if (now !== (stood.at(-1) || [''])[0]) stood.push([now, Math.round(performance.now())]); }}, 50))")
BY = lambda name: {"channel": "session", "owner": False, "sender": name}  # noqa: E731 — a command of that session


@cut.needs("listen")
@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class Errands(C.Core):
    look = {}   # {"look": None} - the page in Clean, the core's default look; the other tests of the page run in Classic

    def said(self, *steps, phrase):
        if not self.look:
            return super().said(*steps, phrase=phrase)
        heard.keep("r-1", 1, phrase)
        self.addCleanup(heard._runs.clear)
        up = json.loads(json.dumps(D.UP).replace("hear() {}", "run: () => 'r-1', hear() {}"))
        at = [{"go": "about:blank", **self.look}, {"go": f"http://127.0.0.1:{self.port}/#/s/design", **self.look}, *up]
        return [g["eval"] for g in self.page(*at, *steps) if isinstance(g.get("eval"), list)]

    def kept(self, ready=None):
        """[(the errand, who has it, its state, the words said about it)] as the core holds them. ready - what the words the
        page has just sent make of them: they reach the core a moment after the page shows that they went, so it is waited
        for (a count: so many errands)."""
        ready = (lambda got, n=ready: len(got) >= n) if isinstance(ready, int) else ready
        for _ in range(150):
            st = self.fold()
            got = [(e["id"], e["to"], e["state"], [st["messages"][m]["text"] for m in (e["message"], *e["adds"])]) for e in (st.get("errands") or {}).values()]
            if not ready or ready(got):
                break
            time.sleep(0.1)
        return got

    def test_words_passed_by_voice_are_an_errand_and_more_about_it_goes_under_its_number(self):
        self.core(KEEPS)
        self.said(*D.said("Rebuild the south", "pass maps"), *self.note_with("maps"), phrase="Rebuild the south")
        ((eid, to, state, words),) = self.kept(1)
        self.assertEqual((to, state, words), ("maps", "open", ["Rebuild the south"]))
        # "and the north too", said from another screen: the model names the errand, the page finds who has it
        self.said({"until": "(D.hub.snapshot().errands || []).length === 1", "ms": 8000}, *D.said("and the north too", f"add {eid}"),
                  *self.note_with("maps"), phrase="and the north too")
        self.assertEqual(self.kept(lambda got: len(got[0][3]) > 1), [(eid, "maps", "open", ["Rebuild the south", "and the north too"])])
        # an errand the model made up is no errand: the words stay under the plate
        got = self.said(*D.said("and the east", "add e999999"), *self.note_with("the east"), phrase="and the east")
        self.assertIn("Not sent", got[-1][0])
        self.assertEqual(len(self.kept()[0][3]), 2)

    def errand(self, words="Rebuild the south", to="maps", *after):
        """The words went by voice and are an errand; → its number. The page stays as it is for the steps that follow."""
        self.core(KEEPS)
        were = len(self.kept())
        self.said(*D.said(words, f"pass {to}"), *self.note_with(to), *after, phrase=words)
        return self.kept(were + 1)[-1][0]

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
        """Closed later, by a turn of its own: the plate says so, with what the person asked and what came of it. The
        recognition ends every phrase with a stop, and the news of every errand by voice had two of them in a row."""
        eid = self.errand("Rebuild the south.")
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

    def stall(self, eid, name="maps"):
        """Two checks of the core, and no word about the errand from whoever has it: it has stalled."""
        at = time.time()
        for wait in (700, 8000):
            at += wait
            self.j.append("timer.fired", f"errand:{eid}", {"attempt": 0}, ts=at)
            check = self.fold()["errands"][eid]["check"]
            self.j.append("turn.started", name, {"marker": check}, ts=at + 5)
            self.j.append("turn.result", name, {"is_error": False, "text": "ok"}, ts=at + 10)

    def three(self, *after):
        """Three errands: one that stalls with maps, one billing has done, one design has open; the page with the list open."""
        self.core(KEEPS)
        self.ev("session.requested", "hub", session_id="s-hub", cwd="/home/x/hub", channel="cli", owner=True, kind="hub")
        self.ev("session.started", "hub", session_id="s-hub")
        said = ("Rebuild the south in double size and check every tile against the old one", "Count the invoices of November", "Draw a cover for the winter set")
        for no, words in enumerate(said[1:], 2):
            heard.keep("r-1", no, words)
        self.said(*(x for words, to in zip(said, ("maps", "billing", "design")) for x in (*D.said(words, f"pass {to}"), *self.note_with(to))), phrase=said[0])
        south, invoices, cover = (e[0] for e in self.kept(3))
        self.turn("maps", "Rebuild the south", done="Started.")
        self.stall(south)
        self.turn("billing", "Count the invoices", done="214 invoices, two did not match the bank, the letter to the bank is in the drafts", closes=invoices)
        got = self.then({"until": "(D.hub.snapshot().errands || []).some((e) => e.state === 'stalled') && (D.hub.snapshot().errands || []).some((e) => e.state === 'done')", "ms": 8000},
                        {"until": f"{HASH} === '#/s/billing'", "ms": 8000},   # the window has shown billing's answer: nothing more is to come
                        D.js("phrase('Show my errands.')"), {"until": "document.querySelectorAll('.dive-errands li').length === 3", "ms": 8000}, *after)
        return (south, invoices, cover), got

    def test_the_list_of_errands_opens_under_the_plate_and_every_press_in_it_does_its_thing(self):
        """"Show my errands": every errand the core keeps, the newest first, under the line that counts them. "Remove" takes one
        off at once, the press of one that has stalled gives it to the hub, a name opens the session and folds the list to
        its line, the card's cross closes it."""
        (south, invoices, cover), got = self.three(
            {"eval": ROWS}, PRESS % "li:nth-child(3) .dive-next .dive-press", {"until": f"{ROWS}[1][2][1] === 'Open'", "ms": 8000}, {"eval": ROWS},
            PRESS % "li:nth-child(1) .dive-drop", {"until": "document.querySelectorAll('.dive-errands li').length === 2", "ms": 8000}, {"eval": ROWS},
            PRESS % "li:nth-child(1) .dive-name", {"until": f"{HASH} === '#/s/billing'", "ms": 8000},
            {"eval": f"[document.querySelector('.dive-tally').textContent, document.querySelector('.dive-tally').getAttribute('aria-expanded'), !!document.querySelector('.dive-errands'), {HASH}]"},
            D.js("D.cloud.dismiss()"), {"sleep": 400}, {"eval": f"[{D.NOTE}]"})
        self.assertEqual(got[0], ["Errands: 2, done 1", [
            ["Draw a cover for the winter set", "Open", "design", ""],
            ["Count the invoices of November", "Done", "billing", "214 invoices, two did not match the bank, the letter to the bank is in the drafts"],
            ["Rebuild the south in double size and check every tile against the old one", "Stalled", "maps", "Give to the hub"]]])
        self.assertEqual(got[1][1][2][1:], ["Open", "hub", ""])   # given to the hub: the row stays in its place and says so
        self.assertEqual((got[2][0], [r[0] for r in got[2][1]]), ("Errands: 1, done 1", ["Count the invoices of November", "Rebuild the south in double size and check every tile against the old one"]))
        self.assertEqual(got[3], ["Errands: 1, done 1", "false", False, "#/s/billing"])   # the list has given way to the session; its line stays
        self.assertEqual(got[4], [""])
        st = self.fold()["errands"]
        self.assertEqual((cover in st, st[south]["to"], st[south]["state"]), (False, "hub", "open"))

    def test_give_to_the_hub_that_is_refused_leaves_the_row_as_it_was_with_the_reason(self):
        """The row said "Open, hub" and lost its press as if the hub had taken the errand."""
        refuse = D.js("window.real = window.fetch, window.fetch = (u, o) => String(u) === '/api/errand' && JSON.parse(o.body).do === 'hub'"
                      " ? Promise.resolve(new Response(JSON.stringify({ error: 'the hub is not here' }), { status: 409 })) : real(u, o)")
        (south, _, _), got = self.three(refuse, PRESS % "li:nth-child(3) .dive-next .dive-press",
                                        {"until": "!!document.querySelector('.dive-errands li:nth-child(3) .dive-result')", "ms": 6000}, {"eval": ROWS},
                                        {"eval": "[!!document.querySelector('.dive-errands li:nth-child(3) .dive-next .dive-press')]"})
        self.assertEqual((got[-2][1][2][1:], got[-1]), (["Stalled", "maps", "the hub is not here"], [True]))
        self.assertEqual(self.fold()["errands"][south]["state"], "stalled")

    def behind(self, close):
        """A word of the plate came while they read the list (the model's answer; a news of an errand after it): it is told
        when the list is closed, whichever way."""
        _, got = self.three(*D.said("and now", "say Nothing new."), {"sleep": 1500}, {"eval": "[document.querySelectorAll('.dive-errands li').length]"},
                            close, {"until": f"{D.NOTE}.includes('Nothing new')", "ms": 5000}, {"eval": f"[{D.NOTE}, !!document.querySelector('.dive-errands')]"})
        self.assertEqual(got[-2:], [[3], ["Nothing new.|", False]])

    def test_what_came_while_the_list_was_open_is_told_when_the_cross_closes_it(self):
        # the cross took away the word that waited behind the list, unseen, and left the list standing
        self.behind(D.js("D.cloud.dismiss()"))

    def test_and_when_its_line_folds_it(self):
        self.behind(PRESS_LINE)

    def test_two_words_that_waited_behind_the_list_are_read_one_after_the_other(self):
        """The answer of the voice and the news of an errand both waited for the list to close: the answer came onto the plate
        and the news stood over it within a second. The first has the time any word of the plate has, then the second comes."""
        (south, invoices, cover), _ = self.three()
        self.ev("errand.closed_requested", cover, how="done", text="three variants", **BY("design"))
        got = self.then(TIMES, {"until": "(D.hub.snapshot().errands || []).filter((e) => e.state === 'done').length === 2", "ms": 8000},
                        *D.said("and now", "say Nothing new."), {"sleep": 1500}, D.js("(window.shut = stood.length, D.cloud.dismiss())"),
                        {"until": "stood.slice(shut).filter(([x]) => x).length > 1", "ms": 15000}, {"eval": "[JSON.stringify(stood.slice(shut).filter(([x]) => x))]"})
        (answer, at), (news, then) = json.loads(got[-1][0])[:2]   # what stood under the plate once the list was closed
        # (the errand that has stalled may wait there too, untold: then the news is one line of both)
        self.assertEqual((answer, "done" in news, news.startswith(("design has done it", "Errands: "))), ("Nothing new.|", True, True))
        self.assertGreater(then - at, 5000)   # ms the answer stood before the news came over it

    def test_an_answer_that_came_while_the_list_was_open_is_told_after_a_name_folds_it(self):
        # the list gave way to the session named, and the answer of another one, not yet seen, went with the news read before
        (south, invoices, cover), _ = self.three()
        self.turn("design", "Draw a cover", done="The cover is drawn.")
        got = self.then({"sleep": 1500}, {"eval": "[document.querySelectorAll('.dive-errands li').length]"}, PRESS % "li:nth-child(2) .dive-name",
                        {"until": f"{D.NOTE}.includes('design answered')", "ms": 6000}, {"eval": f"[{D.NOTE}]"})
        self.assertEqual(got, [[3], ["design answered: The cover is drawn.|"]])

    def test_while_the_list_is_open_the_next_word_of_the_plate_waits_unless_it_wants_the_person_now(self):
        _, got = self.three(*D.said("and now", "say Nothing new."), {"sleep": 900}, {"eval": "[document.querySelectorAll('.dive-errands li').length, document.querySelector('.dive-first').textContent]"},
                            D.js("(D.hear.speech(true), D.hear.speech(false), D.hear.missed())"), {"until": f"{D.NOTE}.includes('say it again')", "ms": 5000}, {"eval": f"[{D.NOTE}]"})
        self.assertEqual(got, [[3, "Errands: 2, done 1"], ["I didn't make that out, say it again|"]])

    def test_on_a_phone_every_press_of_the_list_takes_a_finger_and_no_two_of_them_meet(self):
        """Remove, the card's cross and a session's name: 44 px under a finger each."""
        _, got = self.three({"size": [390, 800]}, READY, {"eval": ZONES}, {"eval": "[innerWidth < 400]"})
        self.assertEqual(got[-2:], [[True, True, True, True], [True]])

    def test_the_same_in_clean(self):
        self.look = {"look": None}
        _, got = self.three({"size": [390, 800]}, READY, {"eval": ZONES}, {"eval": "[innerWidth < 400, document.documentElement.classList.contains('th-clean')]"})
        self.assertEqual(got[-2:], [[True, True, True, True], [True, True]])

    def test_shots_of_the_list_of_errands(self):
        """HUB_TEST_SHOTS=<folder>: the list open under the plate, with an errand that has stalled and its press."""
        if not D.SHOTS:
            self.skipTest("HUB_TEST_SHOTS is not set")
        import os
        lang = os.environ.get("HUB_TEST_SHOTS_LANGUAGE", "en")   # the captions of another language are longer
        theme = os.environ.get("HUB_TEST_SHOTS_LOOK", "classic")
        self.look = {"look": None} if theme == "clean" else {}
        with open(os.environ["HUB_CONFIG"]) as f:
            cfg = json.load(f)
        with open(os.environ["HUB_CONFIG"], "w") as f:
            json.dump({**cfg, "language": lang}, f)
        self.three({"sleep": 600}, *({"shot": os.path.join(D.SHOTS, f"dive-errands-list-{theme}-{lang}-{look}-{width}.png"), "theme": look, "width": width, "height": 800}
                                     for look in ("light", "dark") for width in (1300, 390)))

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
