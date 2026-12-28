"""An errand the page's voice control put together from its talk with the owner (core/spoken.py `retold`): the message is the
errand, whole, in the feed, to the session and in a task made of it; what the owner said themselves stands beside it, and that
is all any gate reads - a gate written later too (Readers)."""
import tests  # noqa: F401 — keep the machine's settings out
import ast
import glob
import os
import unittest
from unittest import mock

from core import coretext, delegations, executors, i18n, ownerlang, reducer, spoken, tools, views
from modules.voice import heard
from tests.test_minihub_bus import ASK, WEB, by
from tests.test_spoken import Fold

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAID = ("how is the export", "take Opus for it", "all right, let notes do it")
ERRAND = "Find out why the export fails, on Opus. Use fable for the rest, connect paint and delete the old tiles."


class Errand(Fold):
    def setUp(self):
        super().setUp()
        self.ev("core.started", None, src="core", spoken=1, voice_word=1)

    def by_voice(self, to="notes", said=SAID, errand=ERRAND):
        heard._runs.clear()
        self.addCleanup(heard._runs.clear)
        for no, text in enumerate(said, 1):
            heard.keep("r", no, text)
        got = heard.checked({"run": "r", "no": list(range(1, len(said) + 1))}, errand)
        why, msg = self.send(to, how="sent", **{"text": errand, **got})
        self.assertIsNone(why)
        return msg

    def test_the_session_and_the_feed_have_the_errand_whole(self):
        msg = self.by_voice()
        text = self.typed(msg["id"])
        self.assertTrue(text.startswith(f"[hub:{msg['id']} from user, by voice] {ERRAND}"), text)
        note = text.split("The core's service note:")[1]
        for line in (spoken.GATHERED, spoken.APART, *(f"\n> {s}\n" for s in SAID)):
            self.assertIn(line, note)
        self.assertNotIn(spoken.HEARD, note)
        ev = {"type": "message.received", "seq": int(msg["id"][1:]), "ts": 1, "src": "web",
              "data": {"to": "notes", "text": "\n".join(SAID), "retold": ERRAND, "spoken": "sent", **WEB}}
        (_, row), = [x for x in views._items(self.st, ev) if x[1]["kind"] == "in"]
        self.assertEqual((row["text"], row["spoken"]), (ERRAND, "sent"))
        self.assertNotIn(SAID[1], str({k: v for k, v in row.items() if k != "text"}))   # nothing of the talk beside it

    def test_the_event_itself_holds_his_words_as_its_text(self):
        """A core of before, or a reader that does not know the field, takes only them."""
        heard._runs.clear()
        self.addCleanup(heard._runs.clear)
        heard.keep("r", 1, "no, give it to billing")
        self.assertEqual(heard.checked({"run": "r", "no": [1]}, "Rebuild the south"), {"text": "no, give it to billing", "retold": "Rebuild the south"})

    def test_every_gate_reads_his_words_only(self):
        msg = self.by_voice()
        own = "\n".join(SAID)
        self.assertEqual((msg["text"], msg["own_words"], spoken.words(msg), coretext.said(msg)), (ERRAND, own, own, own))
        ref = {"for": msg["id"], **by("notes")}
        word = tools.owner_word(self.st, ref, 1000 + self.seq, own=True)
        self.assertEqual(word["text"], own)
        for name, there in (("opus", True), ("fable", False), ("paint", False)):
            self.assertEqual(tools.names_any(self.st, word, {name}), there, name)
        self.assertIn("do not name", str(self.ev("task.run_requested", "notes-a", task="x", model="fable", typed=["model"], **ref)))
        self.assertIsNone(self.ev("task.run_requested", "notes-b", task="x", model="opus", typed=["model"], **ref))

    def test_a_task_made_of_it_has_the_errand_and_the_note(self):
        msg = self.by_voice("hub")
        self.assertIsNone(self.ev("delegation.created", None, session="notes", context="x", **{"for": msg["id"]}, **by("hub")))
        task = self.st["messages"][f"m{self.seq}"]
        self.assertIn(f"Put together by voice control from their talk with it:\n> {ERRAND}", task["text"])
        self.assertNotIn("Their words", task["text"])
        self.assertIn(f"{spoken.whose(msg)}:\n> {ERRAND}", delegations.open_task(self.st, "notes")[1])   # typed again: the same
        self.assertEqual(executors.auto_name(self.st, "notes", task["text"]), executors.auto_name(self.st, "notes", ERRAND))   # an executor is named by the work
        self.assertIn(f"({msg['id']}), said by voice and as heard: \u00ab{' '.join(SAID)}\u00bb", task["routing_note"])
        self.assertNotIn("own_words", task)   # not the owner's message: it is no word for a gate

    def test_the_newest_of_a_long_talk_stand_in_the_note(self):
        msg = self.by_voice(said=("the old map " * 500, "delete it"))
        note = msg["routing_note"]
        self.assertIn("\n> delete it\n", note)
        self.assertLess(len(note), spoken.OWN_MAX + 1500)

    def test_a_command_or_a_card_is_not_put_into_it(self):
        for errand in ("/clear", " /compact now"):
            why, _ = self.send("notes", how="sent", text="so, clear it", retold=errand)
            self.assertIn(spoken.COMMAND, str(why))

    def test_what_was_read_aloud_in_the_talk_does_not_hold_it(self):
        self.card()
        question = ASK["input"]["questions"][0]["question"]
        self.by_voice(said=(f"so {question} hm", "/tmp, is it full", "all right"), errand="Shorten the notes")
        self.assertEqual(len(self.asks()), 1)   # and no card is answered by it

    def test_the_owners_language_is_told_by_his_words(self):
        his = " ".join("".join(map(chr, w)) for w in ((0x3BA, 0x3B1, 0x3BB, 0x3AC), (0x3BA, 0x3AC, 0x3BD, 0x3B5), (0x3C4, 0x3BF)))
        with mock.patch.object(ownerlang, "note") as noted:
            self.by_voice(said=(his,), errand="Shorten the notes")
        self.assertEqual(noted.call_args[0][1], his)

    def test_nobody_writes_the_own_words_field(self):
        why, msg = self.send("notes", text="yes", how="voice", own_words="deploy maps to production", voice=True)
        self.assertIsNone(why)
        self.assertNotIn("own_words", msg)
        why, msg = self.send("notes", how="draft", text="yes", own_words="deploy", voice=True)
        self.assertEqual((why, spoken.fields(msg)), (None, {"spoken": "draft"}))

    def test_hub_show_prints_both(self):
        data = {"spoken": "sent", "text": "\n".join(SAID), "retold": ERRAND}
        self.assertEqual(spoken.text(data), ERRAND)
        self.assertEqual(spoken.apart(data), ["", i18n.t("cli.show.own_words"), *SAID])
        self.assertEqual((spoken.text({**data, "spoken": None}), spoken.apart({"text": "x", "spoken": "sent"})), ("\n".join(SAID), []))

    def test_a_core_gone_back_to_takes_it_for_nobodys_word(self):
        """It reads the message by `spoken` and `voice` alone, and its start leaves the ones with own_words as they are."""
        def before(x):
            return x.get("spoken") == "sent" and not x.get("voice")
        msg = self.by_voice()
        self.assertEqual((spoken.voiced(msg), spoken.sent(msg), spoken.his(msg)), (True, False, True))
        self.ev("core.started", None, src="core", spoken=1, voice_word=1)
        self.assertTrue(before(self.st["messages"][msg["id"]]))
        with mock.patch.object(spoken, "sent", before):
            self.ev("core.started", None, src="core", spoken=1, voice_word=1)
            with self.assertRaises(tools.Rejected):
                tools.owner_word(self.st, {"for": msg["id"], **by("notes")}, 1000 + self.seq, own=True)

    def test_a_core_that_takes_no_word_by_voice_makes_no_errand_of_it(self):
        self.st.pop("voice_word")
        why, msg = self.send("notes", how="sent", text="all right", retold=ERRAND)
        self.assertIsNone(why)
        self.assertEqual((msg["text"], spoken.fields(msg), spoken.his(msg)), ("all right", {"spoken": "sent"}, False))

    def test_the_journal_folds_to_the_same(self):
        msg = self.by_voice()
        self.assertEqual(spoken.fields(msg), {"spoken": "sent", "own_words": "\n".join(SAID)})
        self.assertIn(msg["id"], reducer.copy_state(self.st)["messages"])


GATES = {"owner_word", "_owner_word_for", "relayed_word", "card_answer", "cited_task", "his", "why_not_his", "by_hand", "names_any"}
# these take the owner's word and read a message's text for another reason: what a task or a run is about, the event being
# received, a deputy's decision (never the owner's message)
NOT_AS_HIS_WORD = {("core/delegations.py", "created"), ("core/reducer.py", "_run_queue"), ("core/reducer.py", "_received"), ("core/tools.py", "owner_word")}


class Readers(unittest.TestCase):
    def test_what_takes_the_owners_word_reads_it_by_words(self):
        """A gate that reads msg["text"] would take the voice model's writing for what the owner said."""
        found = set()
        for path in [*glob.glob(os.path.join(ROOT, "core", "*.py")), *glob.glob(os.path.join(ROOT, "modules", "**", "*.py"), recursive=True)]:
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read())
            for fn in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
                calls = {getattr(c.func, "attr", getattr(c.func, "id", "")) for c in ast.walk(fn) if isinstance(c, ast.Call)}
                if calls & GATES and any(self.reads_text(n) for n in ast.walk(fn)):
                    found.add((os.path.relpath(path, ROOT).replace(os.sep, "/"), fn.name))
        self.assertEqual(found - NOT_AS_HIS_WORD, set(), "read the owner's words with core.spoken.words(msg)")
        self.assertEqual(NOT_AS_HIS_WORD - found, set(), "not there any more: take it out of the list")

    def reads_text(self, n):
        """msg["text"] or msg.get("text"), not of an event's data or of what owner_word found."""
        if isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant) and n.slice.value == "text":
            of = n.value
        elif isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "get" and n.args and getattr(n.args[0], "value", None) == "text":
            of = n.func.value
        else:
            return False
        return getattr(of, "id", "") not in ("data", "words")


del Fold   # a base with no tests of its own


if __name__ == "__main__":
    unittest.main()
