"""A row of the queue above the field says who wrote and what, as the feed draws the same message.

Eight rows in a row read "Core: From another hub: contact …, … is writing there; it came as an answer …": the frame the
core puts around another hub's words for the model, the same in each, while the feed showed the hub, its agent and the
words alone. The same with a task (the rules for the executor) and with the core's note that an executor handed in."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import unittest

from core import board, coretext, i18n, liaison, reducer, views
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
    for case in (QueueWordsPage, HandedRow):
        suite.addTests(loader.loadTestsFromName(n, case) for n in loader.getTestCaseNames(case) if n in vars(case))
    return suite


if __name__ == "__main__":
    unittest.main()
