"""The first minutes of a new hub on the page: the core's labels are in the language of the page the owner came with; the
order to greet them and a handover before sleep are no rows for them (the field `aside`, core/asiderows.py)."""
import tests  # noqa: F401 — hide the machine's settings
import os
import unittest
from unittest import mock

from core import asiderows, firstrun, i18n, reducer, views
from tests.test_views import events

OWNER = {"channel": "web", "owner": True}


def came(lang, wrote=None):
    return {"owner": {"came": {"ts": 1, "lang": lang, "via": "web"}, **({"lang": wrote} if wrote else {})}, "ui_lang_default": ""}


class Language(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("HUB_LANG", None)

    def test_the_page_they_came_with_names_the_hubs_language(self):
        for st, cfg, want in ((came("ru"), {}, "ru"), (came("de"), {}, "de"), (came(None), {}, "en"),
                              (came("ru"), {"language": "de"}, "de"),       # chosen in Settings
                              (came("ru", wrote="uk"), {}, "uk"),           # their own words
                              (came("ru", wrote="latin"), {}, "en"),        # words in another language, as before
                              (came("de", wrote="latin"), {}, "de")):       # German is written in Latin letters
            with self.subTest(st=st, cfg=cfg):
                self.assertEqual(i18n.human(cfg, st), want)
                self.assertEqual(i18n.human(cfg, i18n.lang_facts(st)), want)   # what the page server and `hub` read

    def test_a_page_still_speaks_its_own_browsers_language(self):
        self.assertEqual(i18n.human({}, came("ru"), "de-DE,de", page=True), "de")
        self.assertEqual(i18n.human({}, came("ru"), "tlh", page=True), "ru")


class Rows(unittest.TestCase):
    def feed(self, raw):
        r = views.Reader()
        for ev in events([{"type": "session.requested", "entity": "hub", "data": {"session_id": "h", "cwd": "/w", "kind": "hub"}},
                          {"type": "session.started", "entity": "hub", "data": {"session_id": "h"}}, *raw]):
            r.feed(ev)
        return r

    def rows(self, r, name, aside):
        return [i for i in r.snapshot()["timelines"].get(name) or [] if bool(i.get("aside")) == aside]

    def close(self, *turn, before=()):
        return self.feed([{"type": "session.requested", "entity": "maps", "data": {"session_id": "s", "cwd": "/w"}},
                          {"type": "session.started", "entity": "maps", "data": {"session_id": "s"}}, *before,
                          {"type": "session.close_requested", "entity": "maps", "data": OWNER}, *turn])

    def turn(self, text, marker="m9"):
        return [{"type": "turn.started", "entity": "maps", "data": {"marker": marker}},
                {"type": "turn.tool", "entity": "maps", "data": {"id": "t1", "name": "Bash", "input": {"command": "ls"}}},
                {"type": "session.said", "entity": "maps", "data": {"text": text}},
                {"type": "turn.result", "entity": "maps", "data": {"text": text}},
                {"type": "turn.stopped", "entity": "maps"}]

    def test_the_order_to_greet_is_aside_and_the_greeting_is_not(self):
        r = self.feed([{"type": "owner.came", "data": {"lang": "ru", **OWNER}},
                       {"type": "owner.invited", "data": {"lang": "ru", "channel": "core"}},
                       {"type": "session.said", "entity": "hub", "data": {"text": "Hi, I am your hub"}}])
        (order,) = self.rows(r, "hub", True)
        self.assertEqual((order["aside"], order["kind"]), ("invite", "in"))
        self.assertIn("Hi, I am your hub", [i.get("text") for i in self.rows(r, "hub", False)])

    def test_a_handover_is_aside_in_both_feeds_and_is_no_news(self):
        r = self.close(*self.turn("HANDOFF-DONE\nDone: the page"),
                       before=[{"type": "session.said", "entity": "maps", "data": {"text": "The page is ready"}},
                               {"type": "turn.result", "entity": "maps", "data": {"text": "The page is ready"}}])
        self.assertEqual(r.state["sessions"]["maps"]["state"], "asleep")
        self.assertEqual([i["kind"] for i in self.rows(r, "maps", True)], ["in", "tool", "out"])
        self.assertEqual([i["text"] for i in self.rows(r, "maps", False) if i["kind"] == "out"], ["The page is ready"])
        self.assertFalse([i for i in self.rows(r, "maps", True) if i.get("news")])
        (told,) = self.rows(r, "hub", True)
        self.assertEqual(told["aside"], "handover")

    def test_the_handover_is_no_new_result_of_the_session(self):
        r = self.close(*self.turn("HANDOFF-DONE\nDone: the page"),
                       before=[{"type": "turn.result", "entity": "maps", "data": {"text": "The page is ready"}}])
        (row,) = [s for s in r.snapshot()["sessions"] if s["name"] == "maps"]
        self.assertEqual(row["out_head"], "The page is ready")

    def test_work_finished_in_the_handover_turn_stays_with_its_words(self):
        turn = self.turn("HANDOFF-DONE\nDone: export")
        turn.insert(2, {"type": "session.said", "entity": "maps", "data": {"text": "The export is fixed, the file is report.csv"}})
        r = self.close(*turn, before=self.READY)
        self.assertEqual([i["kind"] for i in self.rows(r, "maps", True)], ["in", "out"])
        self.assertIn("The export is fixed, the file is report.csv", [i.get("text") for i in self.rows(r, "maps", False)])

    READY = [{"type": "turn.result", "entity": "maps", "data": {"text": "The page is ready"}}]

    def test_a_remark_before_a_step_and_a_result_in_parts_are_aside(self):
        turn = self.turn("HANDOFF-DONE\nDone: export\nBackground: none")
        turn[1:1] = [{"type": "session.said", "entity": "maps", "data": {"text": "Checking the schedule"}}]
        turn[3:4] = [{"type": "session.said", "entity": "maps", "data": {"text": x}} for x in ("HANDOFF-DONE\nDone: export", "Background: none")]
        r = self.close(*turn, before=self.READY)
        self.assertEqual([i["kind"] for i in self.rows(r, "maps", True)], ["in", "out", "tool", "out", "out"])

    def test_the_only_answer_of_a_session_is_shown_and_counted(self):
        r = self.close(*self.turn("HANDOFF-DONE\nDone: the import"))
        self.assertIn("Done: the import", [i.get("text") for i in self.rows(r, "maps", False)])
        self.assertTrue(r.state["sessions"]["maps"].get("last_out"))

    def test_a_search_does_not_find_them_and_the_texts_are_the_reducers(self):
        self.assertFalse(asiderows.searched({"kind": "in", "text": "x", "aside": "invite"}, views.shown_line))
        self.assertTrue(asiderows.searched({"kind": "in", "text": "x", "aside": "invite"}, views.shown_line, True))   # hub show --grep
        self.assertTrue(asiderows.searched({"kind": "in", "text": "x"}, views.shown_line))
        self.assertTrue(str(firstrun.INVITE).startswith(asiderows.INVITE))
        self.assertEqual((asiderows.ASKED, asiderows.DONE), (reducer.HANDOFF_MARK, reducer.DONE_MARK))

    def test_words_to_the_owner_in_the_handover_turn_stay(self):
        r = self.close({"type": "message.received", "data": {"text": "what is the file?", "to": "maps", **OWNER}},
                       *self.turn("HANDOFF-DONE\nIt is map.html", marker="m6"))
        self.assertIn("It is map.html", [i.get("text") for i in self.rows(r, "maps", False)])

    def test_a_session_that_did_not_fall_asleep_keeps_its_words(self):
        r = self.close(*self.turn("Not finished: the build is red"))
        self.assertEqual([i["kind"] for i in self.rows(r, "maps", True)], ["in"])   # the request alone
        self.assertIn("Not finished: the build is red", [i.get("text") for i in self.rows(r, "maps", False)])

    def test_a_sessions_own_words_with_the_mark_are_not_the_cores(self):
        r = self.feed([{"type": "message.received", "data": {"text": "HANDOFF-DONE maps is asleep", "to": "hub", **OWNER}}])
        self.assertEqual(self.rows(r, "hub", True), [])


if __name__ == "__main__":
    unittest.main()
