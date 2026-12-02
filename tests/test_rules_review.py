"""The owner's rules for all sessions (hub.json `rules`) go to the hub-development agent for review (owner decision
2026-10-08: it should analyse these rules, say what they may interfere with, and explain that the hub's current rules
are tuned through evals while personal ones can, and most likely do, break them). The core sends it the rules when
they appear or change, once per set."""
import tests  # noqa: F401 — ignore the machine's settings
import tempfile
import unittest
from unittest import mock

from core import news, reducer, system
from core.daemon import Hub


class Review(unittest.TestCase):
    def test_new_rules_go_to_agent_dev_once(self):
        st = reducer.empty()
        out = system.rules_review(st, ["To people in chat — only through the messenger agent"], "agent-dev")
        self.assertEqual([t for t, _, _ in out], ["message.received", "rules.reviewed"])
        msg = out[0][2]
        self.assertEqual(msg["to"], "agent-dev")
        self.assertIn("To people in chat — only through the messenger agent", msg["text"])
        self.assertIn("evals", msg["text"])
        for t, e, d in out:
            st, _, why = reducer.reduce(st, {"seq": 1, "ts": 1, "src": "core", "type": t, "entity": e, "data": d})
            self.assertIsNone(why)
        self.assertEqual(system.rules_review(st, ["To people in chat — only through the messenger agent"], "agent-dev"), [])
        self.assertEqual(len(system.rules_review(st, ["another rule"], "agent-dev")), 2)   # changed: again

    def test_no_rules_no_review_and_removal_is_quiet(self):
        st = reducer.empty()
        self.assertEqual(system.rules_review(st, [], "agent-dev"), [])
        st["rules_reviewed"] = "abc"
        self.assertEqual([t for t, _, _ in system.rules_review(st, ["  "], "agent-dev")], ["rules.reviewed"])

    def test_only_the_core_records_it(self):
        st = reducer.empty()
        _, _, why = reducer.reduce(st, {"seq": 1, "ts": 1, "src": "cli", "type": "rules.reviewed", "entity": None,
                                        "data": {"digest": "x"}})
        self.assertIsNotNone(why)

    def test_the_daemon_sends_them_from_hub_json(self):
        h = Hub(tempfile.mkdtemp(prefix="rules-d-"), type("H", (), {"alive": lambda s, n: True})(),
                registry_dir=tempfile.mkdtemp())
        h.config = {**h.config, "rules": ["A rule for everyone"]}
        sent = []
        h.record = lambda t, e=None, d=None, **k: sent.append((t, e, d))
        with mock.patch.object(system, "off", return_value=False), \
                mock.patch.object(system, "jobs", return_value=[]):
            h.ensure_jobs()
        self.assertIn("message.received", [t for t, _, _ in sent])


OWNER = {"channel": "web", "owner": True}


class Sessions(unittest.TestCase):
    """Rules are read when the claude process starts: a running session would live by the old ones until restarted
    (issue #261). The core attaches the new set to its next message, once per set, like the news section for sessions (core/news.py);
    no restart and no separate turn."""

    def setUp(self):
        self.st, self.seq, self.actions = reducer.empty(), 0, []
        for n, kind in (("hub", "hub"), ("maps", "work"), ("docs", "work")):
            self.ev("session.requested", n, cwd="/w", session_id=f"s-{n}", kind=kind, **OWNER)
            self.ev("session.started", n)

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 1000 + self.seq, "type": type,
                                                      "entity": entity, "data": data})
        self.actions += acts
        return why

    def rules(self, lines):
        for t, e, d in system.rules_review(self.st, lines, None):
            self.assertIsNone(self.ev(t, e, **d))

    def typed(self, name):
        out = [a["text"] for a in self.actions if a.get("do") == "type" and a["session"] == name]
        self.actions = []
        return out

    def say(self, name, text="how are you?"):
        self.ev("message.received", None, to=name, text=text, **OWNER)
        (t,) = self.typed(name)
        self.ev("turn.started", name, marker=f"m{self.seq}", prompt_head="x")
        self.ev("turn.stopped", name)
        return t

    def test_each_live_session_gets_the_new_rules_once(self):
        self.rules(["To people — only through the messenger agent"])
        for name in ("maps", "hub"):
            t = self.say(name)
            self.assertIn("To people — only through the messenger agent", t)
            self.assertNotIn("messenger", self.say(name))          # not the second time
        self.assertEqual(self.st["messages"][f"m{self.seq - 2}"]["text"], "how are you?")   # the owner's words stay as they were

    def test_only_the_latest_set_while_it_was_away(self):
        self.rules(["first rule"])
        self.rules(["second rule"])
        t = self.say("docs")
        self.assertIn("second rule", t)
        self.assertNotIn("first rule", t)
        self.rules(["first rule"])                              # the old set was restored: shown again, as it is a change
        self.assertIn("first rule", self.say("docs"))
        self.assertNotIn("rule", self.say("docs"))

    def test_removed_rules_are_said_too(self):
        self.rules(["rule"])
        self.say("maps")
        self.rules([])
        t = self.say("maps")
        self.assertIn(news.RULES_REMOVED, t)
        self.assertNotIn("- rule", t)

    def test_nobody_is_woken_and_nothing_is_sent_by_itself(self):
        self.ev("session.parked", "docs", channel="core", why="idle")
        before, state = dict(self.st["messages"]), self.st["sessions"]["docs"]["state"]
        self.actions = []
        self.rules(["rule"])
        self.assertEqual(self.st["messages"], before)
        self.assertEqual(self.actions, [])
        self.assertEqual(self.st["sessions"]["docs"]["state"], state)

    def test_a_new_session_starts_with_todays_rules(self):
        self.rules(["rule"])
        self.ev("session.requested", "atlas", cwd="/a", session_id="s-a", **OWNER)
        self.ev("session.started", "atlas")
        self.assertNotIn("rule", self.say("atlas"))

    def test_a_revived_conversation_still_gets_them(self):
        # without --system-prompt-snapshot, claude on --resume takes the prompt of the first request, with the old rules
        self.ev("session.ended", "docs", reason="prompt_input_exit")
        self.assertIsNone(self.ev("session.remove_requested", "docs", **OWNER))
        self.rules(["rule"])
        self.assertIsNone(self.ev("session.requested", "docs", cwd="/w", session_id="s-docs", revive=True, **OWNER))
        self.ev("session.started", "docs")
        self.assertIn("- rule", self.say("docs"))

    def test_old_journals_without_the_set_attach_nothing(self):
        self.assertIsNone(self.ev("rules.reviewed", None, digest="abc", channel="core"))
        said = self.say("maps")
        self.assertNotIn(news.RULES_CHANGED, said)
        self.assertNotIn(news.RULES_REMOVED, said)

    def test_a_change_brings_only_the_difference(self):
        # replay: the owner edits the rules twice; a live session gets the full set once, then only what changed
        a = ["Save tokens: one question before work, then wait for yes.",
             "Security: keys never go to public chats.",
             "Files by place: nothing in the roots of the disks."]
        self.rules(a)
        first = self.say("maps")
        self.assertIn(news.RULES_CHANGED, first)                 # the session's set before is not known: the full list
        for r in a:
            self.assertIn(r, first)
        b = [a[0], "Security: keys and cookies never go to public chats or PRs.", a[2],
             "Versions: a new version is a new file."]
        self.rules(b)
        second = self.say("maps")
        self.assertIn(news.RULES_DIFF, second)
        self.assertNotIn(news.RULES_CHANGED, second)
        self.assertIn("Security: keys and cookies never go to public chats or PRs.", second)   # changed: the new text whole
        self.assertIn("Versions: a new version is a new file.", second)                        # added
        self.assertNotIn("Save tokens", second)
        self.assertNotIn("Files by place", second)
        c = [b[1], "Files by place: nothing in the roots of the disks; temp goes to the hub's tmp folder.", b[3]]
        self.rules(c)
        third = self.say("maps")
        self.assertIn("Save tokens", third)                       # removed: named by its title
        self.assertNotIn("then wait for yes", third)
        self.assertIn(c[1], third)
        self.assertNotIn("Security", third)
        self.assertNotIn("Versions", third)
        self.assertNotIn("Save tokens", self.say("maps"))         # once
        # a session that slept through both changes gets the sum of them, from the set it had
        slept = self.say("docs")
        self.assertIn(news.RULES_CHANGED, slept)                  # docs saw no set: full
        self.rules(a)
        back = self.say("docs")
        self.assertIn(news.RULES_DIFF, back)
        self.assertIn(a[0], back)                                 # returned
        self.assertIn(a[1], back)                                 # changed back
        self.assertIn("- Versions", back)                         # removed: by its title
        self.assertNotIn("a new version is a new file", back)

    def test_after_a_compaction_or_clear_the_next_change_brings_the_whole_list(self):
        # the conversation keeps only the system prompt's set: the notes before a compaction are summarized away, so a
        # difference on top of them would lose the earlier change for good
        a = ["Save tokens: one question before work.", "Security: keys never go to public chats."]
        b = [a[0], "Security: keys and cookies never go to public chats."]
        c = [a[0], b[1], "Versions: a new version is a new file."]
        for name, end in (("maps", ("session.compacted", {"ok": True})),
                          ("docs", ("session.started", {"source": "clear", "session_id": "s-docs-2"}))):
            self.rules(a)
            self.say(name)
            self.rules(b)
            self.assertIn(news.RULES_DIFF, self.say(name))
            self.ev(end[0], name, **end[1])
            self.rules(c)
            t = self.say(name)
            self.assertIn(news.RULES_CHANGED, t)
            for r in c:
                self.assertIn(r, t)
            self.rules(a)                                            # the whole list once: then the difference again
            self.assertIn(news.RULES_DIFF, self.say(name))

    def test_a_failed_compaction_keeps_the_difference(self):
        self.rules(["one: x"])
        self.say("maps")
        self.ev("session.compacted", "maps", ok=False)
        self.rules(["one: x", "two: y"])
        self.assertIn(news.RULES_DIFF, self.say("maps"))

    def test_a_rule_whose_title_changed_too_is_paired_by_likeness(self):
        a = ["Security: keys, tokens and passwords never go to public chats, pull requests or shared links.",
             "Files: nothing in the roots of the disks."]
        self.rules(a)
        self.say("maps")
        edited = "Safety: keys, tokens and passwords never go to public chats, pull requests or public links."
        self.rules([edited, a[1]])
        t = self.say("maps")
        self.assertIn(news.RULES_EDITED, t)
        self.assertIn(edited, t)
        self.assertNotIn(news.RULES_DROPPED, t)
        self.assertNotIn(news.RULES_ADDED, t)

    def test_a_base_older_than_the_kept_sets_gets_the_whole_list(self):
        self.rules(["first: rule"])
        self.say("maps")
        for i in range(news.RULES_SETS):
            self.rules([f"first: rule {i}"])
        t = self.say("maps")
        self.assertIn(news.RULES_CHANGED, t)
        self.assertNotIn(news.RULES_DIFF, t)

    def test_after_an_earlier_cores_note_the_whole_list(self):
        # an earlier core kept only the whole text: the set a session had is not known, the next change sends it all
        self.st["rules_note"] = {"text": news.RULES_CHANGED + "\n- old: rule", "seq": self.seq}
        self.assertIn("- old: rule", self.say("maps"))
        self.rules(["old: rule", "new: rule"])
        t = self.say("maps")
        self.assertIn(news.RULES_CHANGED, t)
        self.assertIn("- old: rule", t)

    def test_a_removed_rule_is_named_by_its_text_when_its_title_says_nothing(self):
        a = ["Important: keys never go to public chats.", "Important: one question before work.",
             "1. Files never go to the roots of the disks.", "2. Every new version is a new file.",
             "Versions: a new version is a new file, the old one stays."]
        self.rules(a)
        self.say("maps")
        self.rules([a[0], a[3]])
        t = self.say("maps").split(news.RULES_DROPPED, 1)[1]
        self.assertIn("- Important: one question before work.", t)      # the title repeats
        self.assertIn("- 1. Files never go to the roots of the disks.", t)   # the title is a number
        self.assertIn("- Versions\n", t + "\n")                           # a unique title is enough
        long = "3. " + "word " * 60
        self.rules([a[0], long])
        self.say("maps")
        self.rules([a[0]])
        t = self.say("maps").split(news.RULES_DROPPED, 1)[1]
        self.assertLessEqual(len(t.strip().splitlines()[0]), news.TITLE_MAX + 2)

    def test_the_difference_is_counted_once_per_pair_of_sets(self):
        # it runs inside the reducer's pump: on every session message and again on every replay
        self.rules(["one: x"])
        self.say("maps")
        self.say("docs")
        self.rules(["one: y"])
        with mock.patch.object(news, "rules_diff", wraps=news.rules_diff) as diff:
            self.assertIn(news.RULES_DIFF, self.say("maps"))
            self.assertIn(news.RULES_DIFF, self.say("docs"))
        self.assertEqual(diff.call_count, 1)

    def test_many_rewritten_rules_do_not_stall_the_pump(self):
        import random
        import time
        rnd = random.Random(1)
        words = "the a session rule owner hub keeps sends text card file page every when only first then never".split()
        para = lambda: " ".join(rnd.choice(words) for _ in range(130))
        self.rules([f"Rule {i}: {para()}" for i in range(20)])
        self.say("maps")
        self.rules([f"Other {i}: {para()}" for i in range(20)])
        start = time.monotonic()
        self.say("maps")
        self.assertLess(time.monotonic() - start, 1.5)

    def test_a_reorder_alone_says_nothing(self):
        self.rules(["one: x", "two: y"])
        self.say("maps")
        self.rules(["two: y", "one: x"])
        self.assertNotIn("two", self.say("maps"))

    def test_changes_notes_still_come_alongside(self):
        self.rules(["rule"])
        self.ev("news.loaded", None, notes=["`hub x` new"], channel="core", owner=False)
        t = self.say("maps")
        self.assertIn("`hub x` new", t)
        self.assertIn("- rule", t)


if __name__ == "__main__":
    unittest.main()
