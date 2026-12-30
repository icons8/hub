"""A row of the queue above the field says who wrote and what, as the feed draws the same message.

Eight rows in a row read "Core: From another hub: contact …, … is writing there; it came as an answer …": the frame the
core puts around another hub's words for the model, the same in each, while the feed showed the hub, its agent and the
words alone. The same with a task (the rules for the executor) and with the core's note that an executor handed in."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import unittest

from core import board, coretext, i18n, journal, liaison, reducer, views
from tests import test_web_e2e as E
from tests.test_quiet_wakeups import LESSONS, OWNER, Base

WORDS = "The south is **ready**: see [the map](https://example.com/s), nine tiles.\n\n- north next"
TASK = "Rebuild the north."
RULES = "Task from session maps.\n"


def rows(lang="en", words=WORDS, task=TASK):
    """One row of each kind that waits in a queue: [(row, message state)], the fields as core/views.py gives them."""
    frame = liaison.PASSED_HEAD.format(contact="bee", agent="tiles", how=liaison.PASSED_DIRECT, reply="")
    def shown(text):
        return coretext.shown({"text": str(text), "l10n": coretext.marks(text)}, lang) or str(text)
    handed = coretext.join(board.HANDED_HEAD.format(name="maps-1"), " ", reducer.LESSONS_TAKE.format(
        where=reducer.LESSONS_WHERE_AGENT, form=reducer.LESSON_FORM, name="maps-1", agent=""), "\n\n- tiles by hand")
    ended = coretext.join(board.NOT_HANDED_HEAD.format(name="maps-2", id="d7", state="working", wakers="--as-lead"))
    out = [
        {"sender": None, "channel": "web", "text": "my own **words**"},
        {"sender": ":core", "text": f"{frame}\n<<<bus-1\n{words}\nbus-1>>>", "label": shown(frame),
         "hubbus": {"contact": "bee", "agent": "tiles", "body": words}},
        {"sender": ":core", "text": f"{frame}\n<<<bus-2\n{words}\nbus-2>>>", "label": shown(frame),
         "hubbus": {"contact": "wasp", "body": "<b>not markup</b> & more"}},
        {"sender": ":core", "text": str(handed), "label": shown(handed), "handed": ["maps-1"]},
        {"sender": ":core", "text": str(ended), "label": shown(ended)},
        {"sender": "billing", "text": f"{words}"},
        {"sender": "billing", "task": True, "words": None, "context": "", "text": f"{RULES}{task}\nThe rules of an executor.",
         "brief": [len(RULES), len(RULES) + len(task)]},
        {"sender": ":schedule", "channel": "schedule", "job": "tiles-1", "text": "[\u23f0 schedule tiles-1] Count the tiles"},
        {"sender": ":core", "answer_to": "q5", "text": "The user's answer to question q5: Yes", "label": "\u201cYes\u201d"},
        {"sender": "mod:bridge", "agent": "coder", "text": "a letter"},
        {"sender": "billing", "text": "a note\nof two lines", "state": "aside"},
        {"sender": ":core", "text": str(handed), "label": shown(handed), "handed": ["maps-1", "maps-2"], "state": "aside"},
    ]
    return [({"kind": "in", "id": f"m9{i:02}", "seq": 900 + i, "ts": 1, "channel": "core", "attachments": [], **{
        k: v for k, v in r.items() if k != "state"}}, r.get("state", "queued")) for i, r in enumerate(out)]


def put(made):
    """The rows into the page's snapshot; "Brief": in "Detailed" a schedule's line keeps its tag, in the feed too."""
    return ("(() => { const {S, render} = window.__m, rows = %s; S.compact = true; S.snap.timelines.a = rows.map((r) => r[0]); "
            "for (const [r, state] of rows) S.snap.messages[r.id] = {id: r.id, state, removable: true, injectable: true}; "
            "S.snap.bus = {...S.snap.bus, contacts: [{name: 'bee', label: 'Bee Hive'}]}; "
            "S.snap.sessions.find((x) => x.name === 'a').state = 'busy'; render(); return rows.length; })()" % json.dumps(made))


S_ = {"channel": "session", "owner": False}
MORE = "document.querySelector('.strip-more .strip-toggle')?.click(), 1"
LINES = "JSON.stringify([...document.querySelectorAll('.strip-row[data-k=queue] > .t')].map((t) => t.textContent))"


class QueueWordsPage(E.PageInChrome):
    def setUp(self):
        super().setUp()
        self.ev("session.requested", "a", session_id="s-a", cwd="/w")
        self.ev("session.started", "a", session_id="s-a")
        self.ev("turn.started", "a", marker=None)

    def open(self, *steps):
        return self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a"}, {"until": "!!document.querySelector('form.composer')", "ms": 8000},
                         {"eval": self.PREP}, {"until": "!!window.__m?.S.snap", "ms": 5000}, *steps)

    def test_each_kind_of_row_says_who_wrote_and_the_words_alone(self):
        got = self.open({"eval": put(rows())}, {"eval": MORE}, {"eval": LINES},
                        {"eval": "document.querySelectorAll('.strip-row .t :is(a, b, strong, p)').length"})
        lines = json.loads(got[6]["eval"])
        flat = "The south is ready: see the map, nine tiles. north next"
        self.assertEqual(lines, [
            "my own **words**",                      # the owner's words are no markdown, in the feed too
            f"Bee Hive, tiles: {flat}",
            "wasp: not markup & more",
            "Core: maps-1 handed in its task",
            lines[4],
            f"billing: {flat}",
            f"billing: {TASK}",
            "Schedule: Count the tiles",
            "Core: \u201cYes\u201d",
            "Agent coder, module bridge: a letter",
            "billing: a note\nof two lines",
            "Core: maps-1 handed in its task, maps-2 handed in its task"])
        self.assertTrue(lines[4].startswith("Core: Executor maps-2 fell asleep without a result"), lines[4])
        self.assertEqual(got[7]["eval"], 0)          # another's words are text: no link, no markup

    def test_an_open_note_of_a_hand_in_gives_the_lessons(self):
        last = "[...document.querySelectorAll('.strip-row > button.t')].pop()"
        press = "(() => { const b = %s; b.dispatchEvent(new MouseEvent('click', {detail: 0, bubbles: true})); return %s.textContent; })()" % (last, last)
        got = self.open({"eval": put(rows())}, {"eval": press}, {"eval": press})
        self.assertIn("- tiles by hand", got[5]["eval"])
        self.assertEqual(got[6]["eval"], "Core: maps-1 handed in its task, maps-2 handed in its task")


class QueueAllPage(QueueWordsPage):
    """"Send all": one press for everything that may go into the running turn."""
    ALL = "document.querySelector('.strip-row .strip-all')"

    def said(self, n, **kw):
        return self.j.append("message.received", None, {"to": "a", "text": f"words {n}", **S_, "sender": "maps", **kw})["seq"]

    def test_one_press_gives_every_row_once_in_order_and_a_task_stays(self):
        ids = [f"m{self.said(n)}" for n in range(5)]
        self.j.append("delegation.created", None, {"session": "a", "for_session": "maps", "context": "tiles", **S_, "sender": "maps"})
        got = self.open({"until": f"!!{self.ALL}", "ms": 8000}, {"eval": LINES}, {"eval": f"{self.ALL}.click(), {self.ALL}.click(), {self.ALL}.disabled"},
                        {"until": "window.__calls.length >= 5", "ms": 8000}, {"sleep": 500}, {"eval": "JSON.stringify(window.__calls)"})
        self.assertTrue(got[4]["until"], got)
        self.assertEqual(len(json.loads(got[5]["eval"])), 3)                    # the queue is folded: three in view
        self.assertTrue(got[6]["eval"])                                         # pressed: off while it goes
        calls = json.loads(got[9]["eval"])
        self.assertEqual(calls, [["/api/inject", {"session": "a", "id": i}] for i in ids])

    def test_the_core_takes_the_insertions_into_the_one_turn(self):
        # what the presses mean to the core: each goes once, into the running turn; one more of it is refused
        ids = [f"m{self.said(n)}" for n in range(3)]
        for i in ids + ids[:1]:
            self.ev("message.inject", i, channel="web", owner=True)
        st, typed, refused = reducer.empty(), [], 0
        for e in journal.read(self.j.path):
            st, acts, why = reducer.reduce(st, e)
            refused += e["type"] == "message.inject" and why is not None
            typed += [a["message"] for a in acts or [] if a.get("message") in ids]
        self.assertEqual(typed, ids)
        self.assertEqual((refused, st["sessions"]["a"]["state"], [st["messages"][i]["state"] for i in ids]), (1, "busy", ["delivered"] * 3))

    def test_a_refusal_is_said_next_to_the_button_and_one_row_has_none(self):
        self.said(1)
        got = self.open({"wait": "words 1"}, {"sleep": 300}, {"eval": f"!!{self.ALL}"})
        self.assertFalse(got[6]["eval"])
        self.said(2)
        broken = ("(() => { const of = window.fetch; window.fetch = (u, o) => String(u).includes('/api/inject') ? "
                  "Promise.resolve(new Response(JSON.stringify({error: 'no way'}), {status: 409, headers: {'Content-Type': 'application/json'}})) : of(u, o); })()")
        got = self.open({"until": f"!!{self.ALL}", "ms": 8000}, {"eval": broken}, {"eval": f"{self.ALL}.click(), 1"},
                        {"until": "!!document.querySelector('.strip-row .strip-all-error')", "ms": 5000},
                        {"eval": f"[document.querySelector('.strip-all-error').textContent, {self.ALL}.disabled, document.querySelectorAll('.strip-row > .t').length]"})
        self.assertEqual(got[8]["eval"], ["no way", False, 2])

    def test_a_row_removed_while_it_goes_is_not_sent_and_what_is_left_is_counted_now(self):
        ids = [f"m{self.said(n)}" for n in range(3)]
        slow = ("(() => { const of = window.fetch, late = window.setTimeout; window.setTimeout = (f, ms, ...a) => late(f, ms === 20000 ? 600 : ms, ...a); "
                "window.fetch = async (u, o) => { if (!String(u).includes('/api/inject')) return of(u, o); window.__calls.push(JSON.parse(o.body).id); "
                "await new Promise((ok) => late(ok, 500)); return new Response('{}', {status: 202, headers: {'Content-Type': 'application/json'}}); }; return 1; })()")
        note = "document.querySelector('.strip-all-error')?.textContent"
        bins = "[...document.querySelectorAll('.strip-row .btn')].filter((b) => b.textContent === 'Remove')"
        got = self.open({"until": f"!!{self.ALL}", "ms": 8000}, {"eval": slow}, {"eval": f"{self.ALL}.click(), {bins}[2].click(), 1"},
                        {"until": f"!!{note}", "ms": 5000}, {"eval": f"[window.__calls, {note}]"}, {"eval": f"{bins}[0].click(), 1"}, {"sleep": 200},
                        {"eval": f"[{note}, !!{self.ALL}]"})
        self.assertEqual(got[8]["eval"], [ids[:2], "Still in the queue: 2"])
        self.assertEqual(got[11]["eval"], ["Still in the queue: 1", False])

    def test_a_press_ends_with_its_turn_and_outlives_a_card(self):
        for n in range(4):
            self.said(n)
        slow = ("(() => { const of = window.fetch, late = window.setTimeout; window.setTimeout = (f, ms, ...a) => late(f, ms === 20000 ? 300 : ms, ...a); "
                "window.fetch = async (u, o) => { if (!String(u).includes('/api/inject')) return of(u, o); window.__calls.push(JSON.parse(o.body).id); "
                "await new Promise((ok) => late(ok, 250)); return new Response('{}', {status: 202, headers: {'Content-Type': 'application/json'}}); }; return 1; })()")
        state = lambda name: {"eval": "(() => { const {S, render} = window.__m; S.snap.sessions.find((x) => x.name === 'a').state = '%s'; render(); return 1; })()" % name}
        go = ({"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/s/a"}, {"until": f"!!{self.ALL}", "ms": 8000}, {"eval": self.PREP},
              {"until": "!!window.__m?.S.snap", "ms": 5000}, {"eval": slow}, {"eval": f"{self.ALL}.click(), 1"})
        got = self.page(*go, state("idle"), {"sleep": 1600}, {"eval": "window.__calls.length"})
        self.assertEqual(got[9]["eval"], 1)
        got = self.page(*go, state("dialog"), {"sleep": 1900}, state("busy"), {"sleep": 100},
                        {"eval": "[window.__calls.length, document.querySelector('.strip-all-error')?.textContent]"})
        self.assertEqual(got[11]["eval"], [4, "Still in the queue: 4"])

    def test_a_long_refusal_leaves_the_label_of_the_folded_row(self):
        self.said(1), self.said(2)
        broken = ("(() => { window.fetch = () => Promise.resolve(new Response(JSON.stringify({error: 'the hub did not answer '.repeat(6)}), "
                  "{status: 409, headers: {'Content-Type': 'application/json'}})); return 1; })()")
        for theme in ("classic", "clean"):
            go = {"go": f"http://127.0.0.1:{self.port}/#/s/a", "look": None,
                  "init": "localStorage.setItem('hub.theme', JSON.stringify({id: 'core:%s'}))" % theme}
            got = self.page({"size": [390, 844], "touch": True}, {"go": "about:blank"}, go, {"until": f"!!{self.ALL}", "ms": 8000}, {"eval": broken},
                            {"eval": f"{self.ALL}.click(), 1"}, {"until": "!!document.querySelector('.strip-all-error')", "ms": 5000}, {"sleep": 300},
                            {"eval": "(() => { const q = (s) => document.querySelector(s).getBoundingClientRect(), l = document.querySelector('.strip-toggle'); "
                                     "return [l.scrollWidth <= l.clientWidth + 1 && q('.strip-toggle').width > 60, q('.strip-toggle').right <= q('.strip-all-error').left + 1, "
                                     "q('.strip-all').right <= innerWidth]; })()"})
            self.assertEqual(got[8]["eval"], [True, True, True], theme)

    def test_a_message_the_hub_decides_on_is_not_offered(self):
        from core import snapcut
        st = reducer.empty()
        for e in journal.read(self.j.path):
            st = reducer.reduce(st, e)[0]
        m = reducer.new_message(st, "m90", "a", "words", 1)
        self.assertTrue(snapcut.records(st, [m], {})["m90"]["injectable"])
        m["held"] = True
        self.assertFalse(snapcut.records(st, [m], {})["m90"]["injectable"])

    def test_its_line_does_not_move_the_field(self):
        # one row may go, a task may not: no button; the second makes the line, the strip grows up and the field stands
        self.said(1)
        self.j.append("delegation.created", None, {"session": "a", "for_session": "maps", "context": "tiles", **S_, "sender": "maps"})
        look = {"eval": f"[Math.round(document.querySelector('.composer textarea').getBoundingClientRect().top), !!{self.ALL}]"}
        for theme in ("classic", "clean"):
            go = {"go": f"http://127.0.0.1:{self.port}/#/s/a", "look": None,
                  "init": "localStorage.setItem('hub.theme', JSON.stringify({id: 'core:%s'}))" % theme}
            got = self.page({"go": "about:blank"}, go, {"wait": "words 1"}, {"eval": self.PREP}, {"until": "!!window.__m?.S.snap", "ms": 5000}, {"sleep": 700}, look,
                            {"eval": put([r for r in rows() if r[1] == "queued"][:2])}, {"sleep": 500}, look)
            self.assertFalse(got[6]["eval"][1], theme)
            self.assertEqual(got[9]["eval"], [got[6]["eval"][0], True], theme)

    def test_on_a_phone_it_stands_in_the_folded_row_with_a_full_touch_area(self):
        for n in range(3):
            self.said(n)
        area = ("(() => { const b = %s, q = b.getBoundingClientRect(), x = q.left + q.width / 2; let h = 0; "
                "for (let y = q.top - 30; y < q.bottom + 30; y++) if (document.elementFromPoint(x, y)?.closest('.strip-all')) h++; "
                "const near = [...document.querySelectorAll('.strip-row .btn:not(.strip-all)')].filter((o) => { const r = o.getBoundingClientRect(); "
                "return r.height && r.top < innerHeight && document.elementFromPoint(r.left + r.width / 2, r.top + 1)?.closest('.strip-all'); }).length; "
                "return [b.closest('.strip-row').className, h, near, document.documentElement.scrollWidth <= innerWidth]; })()" % self.ALL)
        for theme in ("classic", "clean"):
            go = {"go": f"http://127.0.0.1:{self.port}/#/s/a", "look": None,
                  "init": "localStorage.setItem('hub.theme', JSON.stringify({id: 'core:%s'}))" % theme}
            got = self.page({"size": [390, 844], "touch": True}, {"go": "about:blank"}, go, {"until": f"!!{self.ALL}", "ms": 8000}, {"sleep": 500}, {"eval": area},
                            {"eval": "document.querySelector('.strip-toggle').click(), 1"}, {"sleep": 400}, {"eval": area})
            for at in (5, 8):
                row, high, stolen, fits = got[at]["eval"]
                self.assertIn("strip-sum", row)
                self.assertGreaterEqual(high, 32, theme)      # the row's height; a row's own "Now" has 24
                self.assertEqual((stolen, fits), (0, True), theme)
            # the folded "For your information" row right under it: its button's touch area does not take this one's
            both = [r for r in rows() if r[1] == "queued"][:2] + [r for r in rows() if r[1] == "aside"][:1]
            got = self.page({"size": [390, 844], "touch": True}, {"sleep": 300}, {"eval": self.PREP}, {"until": "!!window.__m?.S.snap", "ms": 5000},
                            {"eval": put(both)}, {"until": "!!document.querySelector('.strip-fyi-send')", "ms": 5000}, {"sleep": 400}, {"eval": area})
            self.assertGreaterEqual(got[7]["eval"][1], 32, theme)


class HandedRow(Base):
    """The field `handed` of the core's note comes from the fold, by the marks of its phrases."""

    def note(self):
        d = self.executor()
        self.turn("frontend-ci", d["message"], f"Done, MR !12.\n\n**{LESSONS}:**\n- CI secrets only through vault")
        self.retire()
        return next(m for m in self.st["messages"].values() if m["session"] == "frontend" and m.get("lessons_of"))

    def test_the_note_names_who_handed_in(self):
        self.ev("message.received", None, to="frontend", text="open the MR", **OWNER)
        msg = self.note()
        self.assertEqual(views.core_row(msg, 9, 9, self.st)["handed"], ["frontend-ci"])

    def test_other_words_and_an_undone_task_are_said_in_full(self):
        head = board.HANDED_HEAD.format(name="maps-1")
        gone = board.REMOVED_OPEN_HEAD.format(name="maps-2", id="d7", state="working")
        def row(text, **kw):
            return views.core_row({"id": "m1", "session": "a", "text": str(text), "l10n": coretext.marks(text), "origin": " from core",
                                   "from": {"kind": "core"}, **kw}, 1, 1, self.st).get("handed")
        self.assertEqual(row(coretext.join(head, "\n\n", board.HANDED_HEAD.format(name="maps-2"))), ["maps-1", "maps-2"])
        self.assertIsNone(row(coretext.join(head, "\n\n", gone)))
        self.assertIsNone(row(gone))
        self.assertIsNone(row(coretext.join("Words. ", head)))
        self.assertIsNone(row(head, **{"from": {"kind": "session", "name": "maps"}}))
        self.assertIsNone(row(str(head)))            # the words alone, no mark: someone may have typed them


def load_tests(loader, _tests, _pattern):
    suite = unittest.TestSuite()
    for case in (QueueWordsPage, QueueAllPage, HandedRow):
        suite.addTests(loader.loadTestsFromName(n, case) for n in loader.getTestCaseNames(case) if n in vars(case))
    return suite


if __name__ == "__main__":
    unittest.main()
