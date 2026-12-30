"""«Continue where you left off» of the first run: the fold (core/resume.py) and hubd's part (core/resumejob.py). The words of the
conversations are never here: a mark in them that turned up in the journal, the state, the log or a session would be a leak."""
import tests  # noqa: F401 - keep the machine's settings out
import contextlib
import io
import json
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

import platforms
from core import firstrun, forms, i18n, reducer, resume, resumejob, resumepick, resumescan, views
from core.daemon import Hub
from tests.fakes import talks
from tests.test_hubbus_s1 import FakeHost

OWNER = {"channel": "web", "owner": True}
CORE = {"channel": "core"}
MARK = "TALK-MARK"


def matter(folder, do="Check the fix", was="not checked", at=1798466400, label=None):
    return {"do": do, "was": was, "folder": folder, "at": at, "label": label or folder.rsplit("/", 1)[-1]}


class Fold(unittest.TestCase):
    def setUp(self):
        self.st, self.seq, self.acts = reducer.empty(), 0, []
        self.ev("core.started", None, i18n=1, resume_on=1, first_run=1)
        self.ev("session.requested", "hub", cwd="/h", session_id="s-h", kind="hub", **CORE)
        self.ev("session.started", "hub")

    def ev(self, type, entity=None, **data):
        self.seq += 1
        before = set(self.st["messages"])
        event = {"seq": self.seq, "ts": 100 + self.seq, "type": type, "entity": entity, "data": data}
        self.st, acts, why = reducer.reduce(self.st, event)
        self.acts += acts
        self.rows = [r for _, r in views.core_rows(self.st, event, before, views._items(self.st, event))] if not why else []
        return why

    @property
    def rec(self):
        return self.st["resume"]

    def view(self):
        return resume.view(self.st).get("resume")

    def press(self, service="claude"):
        self.ev("resume.offered", None, service=service, **CORE)
        return self.ev("resume.requested", None, service=service, **OWNER)

    def card(self, *deals, gone=()):
        self.assertIsNone(self.press())
        deals = deals or (matter("/x/maps"), matter("/x/shop-site", "Finish the letter"), matter("/x/invoices", "Finish the check"))
        self.assertIsNone(self.ev("resume.read", None, run=self.rec["run"], how="found", deals=list(deals), gone=list(gone), **CORE))
        return self.asks()[-1]

    def asks(self):
        return self.st["sessions"]["hub"].get("asks") or []

    def answer(self, ask, *picked, words="", **who):
        q = ask["input"]["questions"][0]
        said = " \u2014 ".join(x for x in (", ".join(q["options"][i]["label"] for i in picked), words) if x)
        return self.ev("permission.answered", "hub", request_id=ask["request_id"], behavior="allow", answers={q["question"]: said},
                       **({"picked": {q["question"]: list(picked)}} if picked else {}), **(who or OWNER))

    def to_hub(self):
        return [m for m in self.st["messages"].values() if m["session"] == "hub"]


class Row(Fold):
    def test_it_stands_only_on_a_new_hub_nobody_was_answered_on(self):
        self.ev("resume.offered", None, service="claude", **CORE)
        self.assertEqual((self.view()["state"], self.view()["offer"]), ("offer", "claude"))
        firstrun.end(self.st, 1, "answer")
        self.assertIsNone(self.view())
        self.assertIn("first run", self.ev("resume.requested", None, service="claude", **OWNER))
        self.st.pop("first_run")
        self.assertIsNone(self.view())

    def test_only_the_persons_own_press_reads(self):
        self.ev("resume.offered", None, service="claude", **CORE)
        for who in ({"channel": "session", "sender": "hub"}, {"channel": "mod:x", "owner": True}, {"channel": "core"}):
            self.assertTrue(self.ev("resume.requested", None, service="claude", **who), who)
        self.assertNotIn("state", self.rec)

    def test_a_press_on_the_name_of_another_service_reads_nothing(self):
        self.ev("resume.offered", None, service="claude", **CORE)
        why = self.ev("resume.requested", None, service="codex", **OWNER)
        self.assertEqual(forms.code_of(why), "service_changed")
        self.st["sessions"]["hub"]["engine"] = "codex"   # the hub went over after the page drew the row
        self.assertEqual(forms.code_of(self.ev("resume.requested", None, service="claude", **OWNER)), "service_changed")

    def test_a_second_press_starts_no_second_reading(self):
        self.press()
        self.assertTrue(self.ev("resume.requested", None, service="claude", **OWNER))

    def test_an_earlier_core_after_a_rollback_shows_nothing_and_folds(self):
        self.card()
        self.ev("core.started", None, i18n=1)
        self.assertIsNone(self.view())


class Read(Fold):
    def test_a_reading_leaves_no_row_until_it_is_over(self):
        self.press()
        self.assertEqual((self.view()["state"], self.rows), ("reading", []))
        self.ev("resume.read", None, run=self.rec["run"], how="none", **CORE)
        self.assertEqual([(r["kind"], r["text"]) for r in self.rows], [
            ("in", "Continue where you left off"), ("out", "I found nothing unfinished in the last 14 days. You can start with this:")])
        self.assertEqual((self.view()["state"], self.view()["offer"]), ("none", "claude"))
        self.assertTrue(firstrun.on(self.st))

    def test_a_restart_under_it_brings_the_row_back_as_if_it_was_not_pressed(self):
        self.press()
        self.ev("resume.read", None, run=self.rec["run"], how="cancelled", **CORE)
        self.assertEqual((self.rows, self.view()["state"]), ([], "offer"))
        self.assertIsNone(self.ev("resume.requested", None, service="claude", **OWNER))

    def test_the_card_and_the_brief_are_in_the_language_of_the_page_nobody_has_written_in(self):
        self.press()
        self.ev("resume.read", None, run=self.rec["run"], how="found", deals=[matter("/x/maps")], lang="de", **CORE)
        q = self.asks()[-1]["input"]["questions"][0]
        self.assertEqual(q["question"], i18n.tr("de", "core.resume.question") + " " + i18n.tr("de", "core.resume.question_more"))
        self.assertNotIn("What should", q["question"])
        self.answer(self.asks()[-1], 0)
        self.assertIn(i18n.tr("de", "core.resume.brief")[:20], resume.brief(self.st, 0))

    def test_a_failure_is_told_and_can_be_tried_again(self):
        self.press()
        self.ev("resume.read", None, run=self.rec["run"], how="failed", **CORE)
        self.assertEqual(self.rows[-1]["text"], "I could not read the conversations. Try again or start with another task.")
        self.assertIsNone(self.ev("resume.requested", None, service="claude", **OWNER))

    def test_an_answer_of_another_reading_is_not_taken(self):
        self.press()
        self.assertTrue(self.ev("resume.read", None, run=1, how="none", **CORE))

    def test_the_service_changed_while_the_model_answered(self):
        self.press()
        self.st["sessions"]["hub"]["engine"] = "codex"
        self.ev("resume.read", None, run=self.rec["run"], how="found", deals=[matter("/x/maps")], **CORE)
        self.assertEqual((self.rec["state"], self.asks()), ("changed", []))

    def test_only_a_matter_that_lost_its_folder(self):
        self.press()
        self.ev("resume.read", None, run=self.rec["run"], how="none", gone=["/x/landing-old"], **CORE)
        self.assertEqual([r["text"] for r in self.rows][1:], ["I left out one more thing: its folder /x/landing-old is gone. Tell me if it moved."])


class Card(Fold):
    def test_every_option_has_its_face_and_what_it_is_about(self):
        ask = self.card()
        q = ask["input"]["questions"][0]
        self.assertTrue(q["multiSelect"])
        self.assertEqual([o["deal"]["icon"] for o in q["options"]], list(resume.ICONS))
        self.assertEqual(q["options"][0]["description"], "maps, 28.12: not checked")
        self.assertEqual(self.view()["state"], "card")

    def test_the_chosen_ones_go_by_their_numbers_with_the_words_as_they_are(self):
        ask = self.card()
        self.answer(ask, 0, 2, words="only look, change nothing")
        self.assertEqual([(d["state"], d.get("name")) for d in self.rec["deals"]], [("wait", "maps"), ("shown", None), ("wait", "invoices")])
        self.assertEqual((self.rec["words"], resume.due(self.st), self.to_hub()), ("only look, change nothing", [0, 2], []))
        self.assertFalse(firstrun.on(self.st))
        self.assertEqual(self.rows[0]["kind"], "answer")
        self.assertEqual(resume.said(self.st, 0), "Check the fix\n\nonly look, change nothing")
        for part in ("Check the fix", "not checked", "28.12.2026"):
            self.assertIn(part, resume.brief(self.st, 0))

    def test_labels_that_look_like_each_other_are_told_apart(self):
        ask = self.card(matter("/x/a", "Check it"), matter("/x/b", "Check it"))
        self.answer(ask, 1)
        self.assertEqual([d["state"] for d in self.rec["deals"]], ["shown", "wait"])
        self.assertNotIn("words", self.rec)

    def test_words_alone_go_to_the_hub_and_start_nothing(self):
        ask = self.card()
        self.answer(ask, words="Check the fix")   # even the words of an option: he typed them, he did not press it
        self.assertEqual((resume.due(self.st), self.view()["state"]), ([], "asked"))
        [m] = self.to_hub()
        self.assertIn("Check the fix", m["text"])
        self.assertIn("Nothing has been started", m["text"])
        self.assertTrue(m["from_owner"])

    def test_more_context_is_told_from_the_card_without_reading_again(self):
        ask = self.card()
        self.answer(ask, words="Need more context")
        [m] = self.to_hub()
        self.assertIn("do not open the history of their conversations", m["text"])
        self.assertEqual(resume.due(self.st), [])

    def test_closed(self):
        ask = self.card()
        self.ev("question.dismissed", "hub", request_id=ask["request_id"], **OWNER)
        self.assertEqual([r["text"] for r in self.rows], ["OK, I start nothing. If you want to come back to these, write to me."])
        self.assertEqual((self.rec["state"], self.asks(), firstrun.on(self.st)), ("closed", [], False))

    def test_the_service_changed_under_the_card_nothing_starts(self):
        ask = self.card()
        self.st["sessions"]["hub"]["engine"] = "codex"
        self.answer(ask, 0)
        self.assertEqual((self.rec["state"], resume.due(self.st), self.to_hub()), ("changed", [], []))
        self.ev("resume.offered", None, service="codex", **CORE)
        self.assertEqual((self.view()["state"], self.view()["offer"], firstrun.on(self.st)), ("changed", "codex", True))

    def test_it_is_told_and_words_without_a_pick_still_reach_the_hub(self):
        ask = self.card()
        self.st["sessions"]["hub"]["engine"] = "codex"
        self.answer(ask, 0)
        self.assertEqual(self.rows[-1]["text"], "I work through another service now, so I started nothing.")
        self.setUp()
        ask = self.card()
        self.st["sessions"]["hub"]["engine"] = "codex"
        self.answer(ask, words="none of these, call me")   # the other service gets the words, not what the first one read
        self.assertEqual(self.to_hub()[0]["text"], "none of these, call me")
        self.setUp()
        ask = self.card()
        self.st["sessions"]["hub"]["engine"] = "codex"
        self.answer(ask, words="Need more context")
        self.assertEqual((self.rec["state"], self.to_hub()), ("changed", []))

    def test_a_card_of_yesterday_gives_the_row_back(self):
        ask = self.card()
        now = 100 + self.seq
        self.assertFalse(resume.card_stale(self.st, now + 3600))
        self.assertTrue(resume.card_stale(self.st, now + 25 * 3600))
        self.assertIsNone(self.ev("resume.expired", None, run=self.rec["run"], **CORE))
        self.assertEqual((self.asks(), self.view()["state"], self.view()["offer"]), ([], "expired", "claude"))
        self.assertIsNone(self.ev("resume.requested", None, service="claude", **OWNER))
        self.assertTrue(self.answer(ask, 0))   # an answer from a page left open: there is no such card

    def test_nobody_answers_it_for_the_person(self):
        ask = self.card()
        self.assertTrue(self.answer(ask, 0, channel="session", sender="hub"))
        self.assertEqual(len(self.asks()), 1)


class Sessions(Fold):
    def up(self, n, name=None, **more):
        d = self.rec["deals"][n]
        name = name or d["name"]
        self.assertIsNone(self.ev("session.requested", name, cwd=d["folder"], session_id=f"s{n}", icon=d["icon"], task=resume.brief(self.st, n),
                                  said=resume.said(self.st, n), deliver=True, in_feed=True, resume_deal={"run": self.rec["run"], "n": n}, **OWNER))
        return name

    def test_a_matter_works_in_its_own_folder_by_itself(self):
        self.answer(self.card(), 0)
        name = self.up(0)
        s = self.st["sessions"][name]
        self.assertEqual((s["cwd"], s["icon"], s["solo"]), ("/x/maps", resume.ICONS[0], True))
        self.assertEqual((self.rec["deals"][0]["state"], self.rec["deals"][0]["session"], resume.due(self.st)), ("on", name, []))
        [m] = [m for m in self.st["messages"].values() if m["session"] == name]
        self.assertIn("Check the fix", m["text"])

    def test_two_of_one_folder_go_one_after_the_other(self):
        self.answer(self.card(matter("/x/maps"), matter("/x/maps", "Add the search"), matter("/x/maps/docs", "Finish the page")), 0, 1, 2)
        self.assertEqual([d["name"] for d in self.rec["deals"]], ["maps", "maps-2", "docs"])
        self.assertEqual(resume.due(self.st), [0])
        self.assertEqual(self.view()["deals"][1], {"icon": resume.ICONS[1], "name": "maps-2", "label": "maps", "state": "wait", "after": [0]})
        self.up(0)
        self.assertEqual(resume.due(self.st), [])
        self.ev("session.started", "maps")
        self.assertEqual(resume.due(self.st), [])          # free, but it has not answered yet
        self.ev("turn.started", "maps", **CORE)
        self.assertEqual(resume.due(self.st), [])
        self.ev("turn.result", "maps", text="It works.")
        self.assertEqual(resume.due(self.st), [1])
        self.up(1)
        self.assertEqual(resume.due(self.st), [])
        self.st["sessions"]["maps-2"]["state"] = "asleep"   # the person put it to sleep before it answered
        self.assertEqual(resume.due(self.st), [2])

    def test_a_folder_over_two_others_waits_for_both(self):
        self.answer(self.card(matter("/x/site/a", "One"), matter("/x/site/b", "Two"), matter("/x/site", "Three")), 0, 1, 2)
        self.assertEqual(resume.due(self.st), [0, 1])
        self.up(0)
        self.up(1)
        self.st["sessions"]["b"]["state"] = "asleep"
        self.assertEqual(resume.due(self.st), [])
        self.st["sessions"]["a"]["state"] = "asleep"
        self.assertEqual(resume.due(self.st), [2])

    def test_a_question_of_the_first_holds_the_second(self):
        self.answer(self.card(matter("/x/maps"), matter("/x/maps", "Add the search")), 0, 1)
        self.up(0)
        self.ev("session.started", "maps")
        self.ev("turn.started", "maps", **CORE)
        self.ev("turn.result", "maps", text="Which zoom?")
        self.st["sessions"]["maps"]["asks"] = [{"id": "q9", "request_id": "r9", "input": {}}]
        self.assertEqual(resume.due(self.st), [])

    def test_a_renamed_first_is_still_the_one_the_second_waits_for(self):
        self.answer(self.card(matter("/x/maps"), matter("/x/maps", "Add the search")), 0, 1)
        self.up(0)
        self.ev("session.started", "maps")
        self.ev("turn.started", "maps", marker=next(m["id"] for m in self.st["messages"].values() if m["session"] == "maps"), **CORE)
        self.ev("turn.result", "maps", text="It works.")
        self.assertIsNone(self.ev("session.renamed", "maps", to="tiles", **OWNER))
        self.assertEqual(self.rec["deals"][0]["session"], "tiles")
        self.ev("turn.started", "tiles", **CORE)
        self.assertEqual(resume.due(self.st), [])

    def test_the_first_renamed_while_it_is_busy(self):
        self.answer(self.card(matter("/x/maps"), matter("/x/maps", "Add the search")), 0, 1)
        self.up(0)
        self.ev("session.started", "maps")
        self.ev("turn.started", "maps", marker=next(m["id"] for m in self.st["messages"].values() if m["session"] == "maps"), **CORE)
        self.assertIsNone(self.ev("session.renamed", "maps", to="tiles", **OWNER))
        self.assertIn("maps", self.st["sessions"])
        self.ev("turn.result", "maps", text="It works.")
        self.assertIn("tiles", self.st["sessions"])
        self.assertEqual(self.rec["deals"][0]["session"], "tiles")
        self.ev("session.started", "tiles")
        self.st["sessions"]["tiles"]["asks"] = [{"id": "q9", "request_id": "r9", "input": {}}]
        self.assertEqual(resume.due(self.st), [])

    def test_a_refused_first_holds_the_second(self):
        for text in ("Claude Code can't use your Claude subscription, usually because your plan has ended or a payment is past due",
                     "API Error: 401 authentication_error"):
            with self.subTest(text):
                self.setUp()
                self.answer(self.card(matter("/x/maps"), matter("/x/maps", "Add the search")), 0, 1)
                self.up(0)
                self.ev("session.started", "maps")
                self.ev("turn.started", "maps", marker=next(m["id"] for m in self.st["messages"].values() if m["session"] == "maps"), **CORE)
                self.ev("turn.result", "maps", text=text, is_error=True)
                self.assertEqual((self.st["sessions"]["maps"]["state"], resume.due(self.st)), ("idle", []))
                self.assertIsNone(self.ev("claude.signed_in", None, channel="web", owner=True))
                self.assertEqual(resume.due(self.st), [])   # the first has its words again
                self.ev("turn.started", "maps", **CORE)
                self.ev("turn.result", "maps", text="It works.")
                self.assertEqual(resume.due(self.st), [1])

    def test_a_first_cut_by_the_network_lets_the_second_go_once_the_core_gives_up(self):
        self.answer(self.card(matter("/x/maps"), matter("/x/maps", "Add the search")), 0, 1)
        self.up(0)
        self.ev("session.started", "maps")
        sess = lambda: self.st["sessions"]["maps"]   # noqa: E731
        for tries, due in ((0, []), (reducer.NET_TRIES, [1])):
            self.ev("turn.started", "maps", **CORE)
            sess()["net_tries"] = tries
            self.ev("turn.result", "maps", text="API Error: Connection error.", is_error=True)
            self.assertEqual((bool(sess().get("net_cut")), resume.due(self.st)), (not due, due))

    def test_a_name_out_of_any_folder(self):
        for folder, want in (("/x/My Shop!", "my-shop"), ("C:\\work\\Site", "site"), ("/x/" + "a" * 60, "a" * 32), ("/x/" + chr(0x3c7) * 3, "work"),
                             ("/x/hub", "hub-2"), ("/x/critic-notes", "work-critic-notes"), ("/x/liaison", "work-liaison"), ("/x/critic", "work-critic")):
            self.assertEqual(resume.free_name(self.st, folder), want)
            self.assertTrue(reducer.NAME.fullmatch(want))

    def test_the_folder_went_before_its_turn(self):
        self.answer(self.card(matter("/x/maps"), matter("/x/maps", "Add the search")), 0, 1)
        self.assertIsNone(self.ev("resume.lost", None, run=self.rec["run"], n=0, **CORE))
        self.assertIn("/x/maps", self.rows[0]["text"])
        self.assertEqual(resume.due(self.st), [1])


class Daemon(unittest.TestCase):
    """hubd with a host of names only, the person's folders in a home of their own, the model a stand-in."""

    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="resume-"))
        self.addCleanup(platforms.current.rmtree, self.home)
        self.state = os.path.join(self.home, ".hub-core")
        for p in (mock.patch.dict(os.environ, {"HOME": self.home, "CLAUDE_CONFIG_DIR": "", "CODEX_HOME": ""}),
                  mock.patch("core.instance.main_state", return_value=self.state), mock.patch("core.instance.entries", return_value=[]),
                  mock.patch("core.instance.siblings", return_value=[]), mock.patch.object(resumejob, "elsewhere", self.elsewhere)):
            self.enterContext(p)
        self.away, self.sent, self.log = False, [], io.StringIO()
        self.answer = lambda text: {"deals": [{"conversation": c["conversation"], "folder": c["folder"], "do": "Check the fix",
                                               "was": "not checked", "unfinished": "sure"} for c in json.loads(text)["conversations"]]}
        self.boot()

    def elsewhere(self, service, account=None):
        return self.away

    def boot(self):
        host = FakeHost()
        host.kind, host.resumable = "stream", None
        self.h = Hub(self.state, host)
        self.h.resume = resumejob.Job(self.h, pick=self.pick)
        self.h.record("core.started", None, self.h.started_data())
        if "hub" not in self.h.state["sessions"]:
            self.h.record("session.requested", "hub", {"cwd": self.state, "session_id": "s-h", "kind": "hub", "channel": "core"})
            self.h.record("session.started", "hub")

    def pick(self, service, talks_, lang, now, **kw):
        def ask(service, prompt, text, *_):
            self.sent.append((service, text))
            got = self.answer(text)
            if isinstance(got, Exception):
                raise got
            return {"json": got, "usd": 0.01, "model": "m"}
        return resumepick.pick(service, talks_, lang, now, home=self.home, ask=ask)

    def folder(self, name):
        path = os.path.join(self.home, name)
        os.makedirs(path, exist_ok=True)
        return path

    def talk(self, name, *turns, service="claude", **more):
        turns = turns or (("user", f"Fix the tiles {MARK}-1"), *(("user", f"{MARK}-2 {n}") for n in range(5)), ("assistant", f"The cause is found {MARK}-3"))
        return talks.WRITE[service](self.home, self.folder(name), time.time() - 3600, turns, **more)

    def tick(self, until, seconds=20):
        end = time.time() + seconds
        with contextlib.redirect_stdout(self.log), contextlib.redirect_stderr(self.log):
            while not until():
                self.assertLess(time.time(), end, self.rec)
                self.h.resume.tick()
                time.sleep(0.01)

    @property
    def rec(self):
        return self.h.state.get("resume") or {}

    def press(self, service="claude"):
        self.tick(lambda: self.rec.get("offer") == service)
        self.h.record("resume.requested", None, {"service": service, **OWNER})

    def journal(self):
        with open(os.path.join(self.state, "journal.jsonl"), encoding="utf-8") as f:
            return f.read()

    def test_from_the_row_to_the_sessions_and_no_word_of_the_conversations_anywhere(self):
        self.talk("maps")
        self.talk("shop-site")
        self.press()
        self.tick(lambda: self.rec["state"] == "card")
        [(service, text)] = self.sent
        self.assertEqual(service, "claude")
        self.assertIn(f"{MARK}-1", text)
        self.assertIn(f"{MARK}-3", text)
        self.assertNotIn("OUTPUT-MARK", text)
        ask = self.h.state["sessions"]["hub"]["asks"][0]
        q = ask["input"]["questions"][0]["question"]
        self.h.record("permission.answered", "hub", {"request_id": ask["request_id"], "behavior": "allow", "answers": {q: "Check the fix, Check the fix"},
                                                     "picked": {q: [0, 1]}, **OWNER})
        self.tick(lambda: all(d["state"] == "on" for d in self.rec["deals"]))
        self.h.resume.tick()
        made = [e for e in map(json.loads, self.journal().splitlines()) if e["type"] == "session.requested" and e["data"].get("resume_deal")]
        self.assertEqual({e["entity"]: e["data"]["cwd"] for e in made}, {n: self.folder(n) for n in ("maps", "shop-site")})
        self.assertTrue(all(e["data"]["in_feed"] for e in made))
        self.h.save_state()
        for where, said in (("the journal", self.journal()), ("the state", json.dumps(self.h.state)), ("the log", self.log.getvalue())):
            self.assertNotIn(MARK, said, where)
        for d, _, files in os.walk(self.state):
            for f in files:
                with open(os.path.join(d, f), "rb") as g:
                    self.assertNotIn(MARK.encode(), g.read(), os.path.join(d, f))
        self.assertNotIn(".jsonl", made[0]["data"]["task"])

    def test_the_failure_of_the_call_says_nothing_of_them(self):
        self.talk("maps")
        self.answer = lambda text: ValueError(text)
        self.press()
        self.tick(lambda: self.rec["state"] == "failed")
        self.assertNotIn(MARK, self.journal() + self.log.getvalue())
        self.h.resume.read = mock.Mock(side_effect=RuntimeError(MARK))
        self.h.record("resume.requested", None, {"service": "claude", **OWNER})
        self.tick(lambda: self.rec["state"] == "failed")
        self.assertNotIn(MARK, self.journal() + self.log.getvalue())

    def test_the_service_changed_between_the_press_and_the_sending_nothing_goes_out(self):
        self.talk("maps")
        self.talk("maps", service="codex")
        read = self.h.resume.read

        def slow(*args, **kw):
            got = read(*args, **kw)
            self.h.state["sessions"]["hub"]["engine"] = "codex"
            return got
        self.h.resume.read = slow
        self.press()
        self.tick(lambda: self.rec["state"] == "changed")
        self.assertEqual(self.sent, [])
        self.tick(lambda: self.rec.get("offer") == "codex")   # asked anew with the new name

    def test_only_the_history_of_the_service_the_hub_works_through(self):
        self.talk("maps", service="codex")
        self.h.resume.offer(self.h.state)
        self.h.resume.look["thread"].join(10)
        self.h.resume.offer(self.h.state)
        self.assertIsNone(self.rec.get("offer"))
        self.h.state["sessions"]["hub"]["engine"] = "codex"
        self.h.resume.looked = 0.0
        self.press("codex")
        self.tick(lambda: self.rec["state"] == "card")
        self.assertEqual([s for s, _ in self.sent], ["codex"])

    def test_no_row_before_the_sign_in_nor_through_a_proxy(self):
        self.talk("maps")
        self.h.state["login_missing"] = {"since": 1}
        self.h.resume.tick()
        self.assertIsNone(self.h.resume.look)
        self.h.state.pop("login_missing")
        self.away = True
        self.h.resume.tick()
        self.h.resume.look["thread"].join(10)
        self.h.resume.tick()
        self.assertIsNone(self.rec.get("offer"))

    def test_a_hub_that_has_worked_is_not_looked_at_at_all(self):
        self.talk("maps")
        self.h.state.pop("first_run")
        self.h.resume.tick()
        self.assertIsNone(self.h.resume.look)

    def test_a_session_the_core_refuses_is_told_and_does_not_hold_the_next(self):
        self.talk("maps")
        self.talk("maps")
        self.answer = lambda text: {"deals": [{"conversation": n, "folder": "~/maps", "do": f"Thing {n}", "was": "not begun", "unfinished": "sure"} for n in (1, 2)]}
        self.press()
        self.tick(lambda: self.rec["state"] == "card")
        ask = self.h.state["sessions"]["hub"]["asks"][0]
        q = ask["input"]["questions"][0]["question"]
        self.h.record("permission.answered", "hub", {"request_id": ask["request_id"], "behavior": "allow", "answers": {q: "x"}, "picked": {q: [0, 1]}, **OWNER})
        self.h.state["resume"]["deals"][0]["name"] = "critic-x"   # a name the core keeps to itself
        self.tick(lambda: self.rec["deals"][1]["state"] == "on")
        self.assertEqual(self.rec["deals"][0]["state"], "lost")

    def test_a_restart_while_it_reads(self):
        self.talk("maps")
        hold = threading.Event()
        self.addCleanup(hold.set)
        self.h.resume.read = lambda *a, **kw: hold.wait(20) and []
        self.press()
        self.h.resume.tick()
        self.h.snapshot("test")
        self.boot()
        self.tick(lambda: self.rec.get("state") is None)
        self.assertEqual(self.sent, [])
        self.press()
        self.tick(lambda: self.rec["state"] == "card")

    def test_a_restart_between_two_matters_starts_none_twice(self):
        self.talk("maps")
        self.talk("maps")
        self.answer = lambda text: {"deals": [{"conversation": n, "folder": "~/maps", "do": f"Thing {n}", "was": "not begun", "unfinished": "sure"} for n in (1, 2)]}
        self.press()
        self.tick(lambda: self.rec["state"] == "card")
        ask = self.h.state["sessions"]["hub"]["asks"][0]
        q = ask["input"]["questions"][0]["question"]
        self.h.record("permission.answered", "hub", {"request_id": ask["request_id"], "behavior": "allow", "answers": {q: "x"}, "picked": {q: [0, 1]}, **OWNER})
        self.tick(lambda: self.rec["deals"][0]["state"] == "on")
        self.h.snapshot("test")
        self.boot()
        for _ in range(3):
            self.h.resume.tick()
        self.assertEqual([d["state"] for d in self.rec["deals"]], ["on", "wait"])
        self.h.record("session.started", "maps")
        self.h.record("turn.started", "maps", {"channel": "core"})
        self.h.record("turn.result", "maps", {"text": "Done."})
        self.tick(lambda: self.rec["deals"][1]["state"] == "on")
        names = [e["entity"] for e in map(json.loads, self.journal().splitlines()) if e["type"] == "session.requested" and e["data"].get("resume_deal")]
        self.assertEqual(names, ["maps", "maps-2"])


class Elsewhere(unittest.TestCase):
    def test_the_receiver_is_the_one_on_the_button(self):
        for env, want in (({}, False), ({"ANTHROPIC_BASE_URL": "https://api.anthropic.com"}, False), ({"ANTHROPIC_BASE_URL": "https://proxy.example.com"}, True),
                          ({"ANTHROPIC_BASE_URL": "https://anthropic.com.example.com"}, True), ({"CLAUDE_CODE_USE_BEDROCK": "1"}, True)):
            with mock.patch("modules.watch.watch.model_env", return_value=env):
                self.assertEqual(resumejob.elsewhere("claude"), want, env)
        self.assertFalse(resumejob.elsewhere("codex"))


if __name__ == "__main__":
    unittest.main()
