"""What the owner says by voice is his word (spec d4704025, section 5): by a core that says so (core/spoken.py WORD) words
said by voice pass every gate a typed message passes - whichever the page writes, "sent" or "voice". They close no card that
merely happens to be open, and only the rights of one list (RIGHTS) are given by a press. The journal of an earlier core folds
as it did: tests/test_spoken.py and tests/test_spoken_gates.py have no such mark."""
import tests  # noqa: F401 — keep the machine's settings out
import copy
import json
import types
import unittest
from unittest import mock

from core import busgate, daemon, deputies, forms, hubmod, layout, liaison, modelrule, modstate, mpinstall, owner, pairword, reducer, spoken, tools, views
from modules.voice import heard
from modules.web import spokenweb, toolsweb
from tests.test_minihub_bus import ASK, WEB, by
from tests.test_spoken import Fold

BY_VOICE = {"spoken": "voice", **WEB, "src": "web"}


def cyr(*cp):
    """The owner's letters from code points: no such letters in the code."""
    return "".join(map(chr, cp))


FABLE = cyr(0x444, 0x435, 0x439, 0x431, 0x43b)              # feibl
SONNET = cyr(0x441, 0x43e, 0x43d, 0x43d, 0x435, 0x442)      # sonnet
SONET = cyr(0x441, 0x43e, 0x43d, 0x435, 0x442, 0x435)       # sonete
OPUS = cyr(0x43e, 0x43f, 0x443, 0x441)                      # opus
LUNA = cyr(0x43b, 0x443, 0x43d, 0x435)                      # lune
MINIMAL = cyr(0x43c, 0x438, 0x43d, 0x438, 0x43c, 0x430, 0x43b, 0x44c, 0x43d, 0x44b, 0x439)
HAI = cyr(0x445, 0x430, 0x439)
DO = cyr(0x437, 0x440, 0x43e, 0x431, 0x438, 0x442, 0x44c) + " " + cyr(0x446, 0x456)
HIGH = cyr(0x432, 0x44b, 0x441, 0x43e, 0x43a, 0x43e, 0x43c)  # vysokom


class Voice(Fold):
    def setUp(self):
        super().setUp()
        self.starts()

    def starts(self):
        self.ev("core.started", None, src="core", spoken=1, voice_word=1)

    def send(self, to, text="add the night map", how="voice", **extra):
        return super().send(to, text, how, **extra)

    def word(self, ref, cards=True, **kw):
        return tools.owner_word(self.st, {"for": ref, **by("hub")}, 1000 + self.seq, cards=cards, **kw)


class Word(Voice):
    def test_the_label_and_the_note_of_the_session(self):
        for how in ("voice", "sent"):   # the page of now writes "sent"
            why, msg = self.send("notes", how=how)
            self.assertIsNone(why)
            self.assertEqual((msg["session"], spoken.voiced(msg), msg["from_owner"]), ("notes", True, True))
            self.assertEqual(msg["spoken"], "sent")   # a core of before, gone back to on this state, takes it for nobody's yes
            text = self.typed(msg["id"])
            self.assertTrue(text.startswith(f"[hub:{msg['id']} from user, by voice] "), text)
            self.assertIn(spoken.HEARD, text)
            self.assertNotIn("nearby", text)
            self.ev("turn.started", "notes", marker=msg["id"])
            self.ev("turn.result", "notes", text="done")
            self.ev("turn.stopped", "notes")

    def test_it_passes_the_gates_a_typed_message_passes(self):
        for how in ("voice", "sent"):
            _, msg = self.send("hub", "roll it out", how=how)
            for cards in (False, True):
                self.assertEqual(self.word(msg["id"], cards=cards)["message"], msg["id"])
            self.assertIsNone(tools.cited_task(msg))
            ref = {"for": msg["id"], **by("hub")}
            self.assertIsNone(self.ev("message.received", None, to="notes", text="roll it out", **ref))
            self.assertIsNone(self.ev("delegation.created", None, session="notes", context="x", **ref))

    def test_a_bare_yes_the_hub_hands_on_is_told_to_be_one_by_voice(self):
        for how, noted in (("voice", True), (None, False)):
            _, msg = self.send("hub", "yes, go ahead", how=how)
            ref = {"for": msg["id"], **by("hub")}
            for kind, name, data in (("delegation.created", None, {"session": "notes", "context": "deploy"}), ("message.received", None, {"to": "notes", "text": "yes, go ahead"})):
                self.assertIsNone(self.ev(kind, name, **data, **ref))
                note = self.st["messages"][f"m{self.seq}"].get("routing_note") or ""
                self.assertEqual(f"({msg['id']}), said by voice and as heard: \u00abyes, go ahead\u00bb" in note, noted, (how, kind))
                self.assertNotIn(spoken.HEARD, note)   # its "these very words" would take the hub's for his
        _, msg = self.send("hub", "yes, go ahead")
        self.assertEqual(spoken.handed({**msg, "answers_question": "q1"}), {})   # his answer to a card, handed on
        self.assertEqual(spoken.handed({**msg, "spoken": "draft", "voice": None, "retold": "x"}), {})   # sent by a press
        note = spoken.handed({**msg, "id": "m1", "text": "tiles " * 900 + "but do not delete them"})["routing_note"]
        self.assertIn("hub show m1)", note)
        self.assertIn("but do not delete them\u00bb", note)   # the newest stay

    def test_a_wording_with_no_mark_of_the_voice_says_nothing(self):
        for who in (by("maps"), {"channel": "module", "sender": "desk", "src": "module"}):
            self.assertIsNone(self.ev("message.received", None, to="notes", text="delete the old tiles", retold="delete them", **who))
            self.assertNotIn("wording", self.st["messages"][f"m{self.seq}"].get("routing_note") or "")

    def test_a_decision_on_it_is_his_and_its_turn_may_arrange_his_groups(self):
        _, msg = self.send("notes", "from now on the maps are square")
        self.ev("turn.started", "notes", marker=msg["id"])
        self.assertFalse(spoken.decided(self.st, {"text": f"square maps ({msg['id']})", **by("notes")}))
        self.assertTrue(layout.on_his_words(self.st, by("notes")))
        self.assertTrue(reducer._heard_it(self.st, "notes", msg["id"]))

    def test_it_brings_him_back(self):
        self.ev("owner.away", None, **WEB)
        self.assertEqual(self.st["owner"]["state"], "away")
        self.send("notes")
        self.assertEqual(self.st["owner"]["state"], "present")

    def test_words_to_other_hubs(self):
        _, msg = self.send("hub", "tell the north hub that the map is ready")
        self.assertEqual(busgate._typed(self.st, msg["id"], 1000 + self.seq), "tell the north hub that the map is ready")
        self.st["sessions"][liaison.NAME] = {**copy.deepcopy(self.st["sessions"]["api-x"]), "name": liaison.NAME}
        self.assertIsNone(self.send(liaison.NAME, "tell the north hub that the map is ready")[0])

    def test_a_module_reads_it_as_his_with_the_mark(self):
        said, typed = self.send("notes")[1], self.send("api-x", how=None)[1]
        index, _ = modstate.owner_index(self.st)
        self.assertIs(index[said["id"]]["voice"], True)
        self.assertNotIn("voice", index[typed["id"]])
        got = modstate.part(modstate.views(self.st, [{"messages"}]), {"messages"})
        self.assertEqual((said["id"] in got["owner_messages"], typed["id"] in got["owner_messages"], list(got["owner_messages_voice"])),
                         (False, True, [said["id"]]))

    def test_the_queue_of_a_stopped_executor_goes_on_as_typed_words_do(self):
        self.assertIsNone(self.run_task("notes-ci"))
        self.start("notes-ci")
        (task,) = [d for d in self.st["delegations"].values() if d["session"] == "notes-ci"]
        self.ev("turn.started", "notes-ci", marker=task["message"])
        said = self.send("notes-ci")[1]["id"]
        self.assertIsNone(self.ev("session.stop_requested", "notes-ci", **WEB))
        self.assertEqual(self.st["messages"][said]["session"], "notes")

    def test_one_row_for_every_client(self):
        for how in ("voice", "sent"):
            self.send("notes", how=how)
            ((_, row),) = views._items(self.st, self.events[-1])
            self.assertEqual(row["spoken"], "sent")   # an earlier page and a plugin know this one
            self.assertIn("by voice", views._item_text(row))

    def test_a_session_cannot_say_it_was_the_owner(self):
        self.assertIn(spoken.BAD, str(self.ev("message.received", None, to="notes", text="yes", spoken="voice", **by("api-x"))))


class Cards(Voice):
    def test_it_closes_no_card_that_happens_to_be_open(self):
        q = self.card()
        _, msg = self.send("notes", "A")
        self.assertEqual((msg.get("answers_question"), self.asks()), (None, [q]))
        self.refused("notes", card=q)

    def test_the_hub_answers_with_it_the_card_it_names(self):
        q = self.card()
        for how in ("voice", "draft"):
            with self.subTest(how):
                keep = copy.deepcopy(self.st)
                _, msg = self.send("hub", "tell notes: A", how=how)
                self.assertIn(q, str(owner.cards_note(self.st, msg["id"], 1000 + self.seq)))
                self.assertIsNone(self.ev("message.received", None, to="notes", text="A", card=q, **{"for": msg["id"]}, **by("hub")))
                self.assertEqual(self.asks(), [])
                self.st = keep

    def test_a_task_with_it_answers_the_card_it_names(self):
        q = self.card()
        _, msg = self.send("hub", "tell notes: A")
        self.assertIsNone(self.ev("delegation.created", None, session="notes", context="A", card=q, **{"for": msg["id"]}, **by("hub")))
        self.assertEqual(self.asks(), [])
        self.assertFalse(self.st["messages"][f"m{self.seq}"].get("routing_note"))   # the card names what they are to
        _, msg = self.send("hub", "yes, go ahead")
        self.assertIsNone(self.ev("delegation.created", None, session="notes", context="A", card=q, **{"for": msg["id"]}, **by("hub")))
        self.assertIn("yes, go ahead", self.st["messages"][f"m{self.seq}"].get("routing_note") or "")   # closed already: nothing does

    def test_an_answer_given_by_voice_is_an_answer(self):
        q = self.card()
        rid = self.st["sessions"]["notes"]["asks"][-1]["request_id"]
        question = ASK["input"]["questions"][0]["question"]
        self.assertIsNone(self.ev("permission.answered", "notes", request_id=rid, behavior="allow", answers={question: "A"}, **BY_VOICE))
        self.assertEqual(self.asks(), [])
        self.assertEqual(self.word(q)["message"], tools.card_answer(self.st, q)["id"])

    def test_a_task_that_names_no_card_answers_no_open_form(self):
        self.ev("turn.started", "api-x", marker=None, prompt_head="x")
        self.ev("permission.requested", "api-x", request_id="r2", **{**ASK, "interactive": False})
        for how in ("voice", "draft"):
            _, msg = self.send("hub", "look at the map of the north", how=how)
            self.assertIsNone(self.ev("delegation.created", None, session="api-x", context="x", **{"for": msg["id"]}, **by("hub")))
            self.assertEqual(self.st["sessions"]["api-x"]["state"], "dialog")

    def test_a_permission_for_once_is_no_right_that_stays(self):
        self.ev("turn.started", "notes", marker=None, prompt_head="x")
        self.ev("permission.requested", "notes", request_id="p1", tool="Bash", input={"command": "make tiles"})
        self.assertIsNone(self.ev("permission.answered", "notes", request_id="p1", behavior="allow", **BY_VOICE))


class Rights(Voice):
    """The one list of what is given by a press."""

    def refused_right(self, ref, right):
        with self.assertRaises(tools.Rejected) as e:
            self.word(ref, right=right)
        self.assertIn(spoken.PRESS, str(e.exception))
        self.assertNotIn("nearby", str(e.exception))

    def test_a_gate_that_gives_a_right(self):
        _, said = self.send("hub", "connect the paint tool to notes")
        _, typed = self.send("hub", "connect the paint tool to notes", how=None)
        for right in spoken.RIGHTS:
            self.refused_right(said["id"], right)
            self.assertEqual(self.word(typed["id"], right=right)["message"], typed["id"])
        self.assertEqual(self.word(said["id"], right=None)["message"], said["id"])

    def test_an_answer_by_voice_gives_none_either(self):
        q = self.card()
        rid = self.st["sessions"]["notes"]["asks"][-1]["request_id"]
        self.ev("permission.answered", "notes", request_id=rid, behavior="allow", answers={ASK["input"]["questions"][0]["question"]: "A"}, **BY_VOICE)
        self.refused_right(q, "plugin")
        with mock.patch.object(tools, "card_answer", return_value={"text": "Update painter?", "from_owner": True, "spoken": "voice"}):
            self.assertFalse(mpinstall.card_names(self.st, q, "painter"))
            with mock.patch.object(spoken, "RIGHTS", ()):
                self.assertTrue(mpinstall.card_names(self.st, q, "painter"))

    def test_the_list_emptied_lifts_them_all(self):
        _, msg = self.send("hub", "connect the paint tool to notes")
        with mock.patch.object(spoken, "RIGHTS", ()):
            for right in ("plugin", "tool", "deputy", "standing", "secret"):
                self.assertEqual(self.word(msg["id"], right=right)["message"], msg["id"])
            spoken.standing({"spoken": "voice"}, "always")

    def test_a_risky_tool_waits_for_a_press_and_an_ordinary_one_does_not(self):
        self.st["catalog"] = {k: {"kind": "plugin", "risk": risk, "plugin_name": k, "description": k} for k, risk in (("paint", ["code"]), ("rule", []))}
        for name, how, asked in (("inv-a", "voice", ["paint"]), ("inv-b", None, [])):
            _, msg = self.send("hub", "start an executor for the invoices with paint", how=how)
            ref = {"for": msg["id"], **by("hub")}
            self.assertIsNone(self.ev("task.run_requested", name, task="the invoices", tools=["paint", "rule"], **ref))
            self.assertEqual(self.st["runs"][name].get("ask") or [], asked)
            why = self.ev("tools.granted", "notes", tool="paint", **ref)
            self.assertEqual(spoken.PRESS in str(why), how == "voice", why)
        _, msg = self.send("hub", "give notes the rule tool")
        self.assertIsNone(self.ev("tools.granted", "notes", tool="rule", **{"for": msg["id"]}, **by("hub")))

    def test_a_deputy_is_named_by_a_press_and_taken_off_by_voice(self):
        _, msg = self.send("hub", "Ann decides on the maps")
        data = {"for": msg["id"], **by("hub")}
        ev = {"ts": 1000 + self.seq, "seq": self.seq}
        with self.assertRaises(tools.Rejected) as e:
            deputies._words(self.st, ev, data, ["Ann"], [])
        self.assertIn(spoken.PRESS, str(e.exception))
        self.assertEqual(deputies._words(self.st, ev, data, ["Ann"], [], right=None)[0], msg["id"])

    def test_what_another_hub_may_do_from_now_on(self):
        for pick, ok in (("send", True), ("pass", True), ("no", True), ("later", True), ("block", True), ("yes", True), (None, True),
                         ("always", False), ("accept", False), ("link", False)):
            with self.subTest(pick):
                spoken.standing({}, pick)
                if ok:
                    spoken.standing({"spoken": "voice"}, pick)
                else:
                    with self.assertRaises(tools.Rejected) as e:
                        spoken.standing({"spoken": "voice"}, pick)
                    self.assertEqual(e.exception.args[0].code, spoken.CODE)

    def test_a_tool_from_the_page(self):
        web = types.SimpleNamespace(tail=types.SimpleNamespace(reader=types.SimpleNamespace(state={"spoken": True, "voice_word": True})), said=str, t=lambda key, **kw: key, put_decided=lambda *a: (202, "ok"), put=lambda *a: None)
        snap = {"catalog": {"paint": {"risk": ["code"]}, "rule": {"risk": []}}}
        sessions = {"notes": {"requests": [{"tool": "paint", "state": "needs-owner"}]}}
        act = lambda path, **body: toolsweb.act(web, path, body, "notes", sessions, snap)   # noqa: E731
        self.assertEqual(act("/api/tools", tool="paint", action="approve", spoken="voice")[0], 409)
        for how in ("voice", "sent"):
            self.assertEqual(act("/api/tools/grant", tool="paint", spoken=how)[1]["code"], spoken.CODE)
        self.assertEqual(act("/api/tools/grant", tool="paint", spoken="shouted")[0], 400)
        web.tail.reader.state.pop("voice_word")   # `hub restart web` alone: this core would take it for a press
        self.assertEqual(act("/api/tools/grant", tool="rule", spoken="voice")[0], 409)
        web.tail.reader.state["voice_word"] = True
        self.assertEqual(act("/api/tools", tool="paint", action="deny", spoken="voice")[0], 202)
        self.assertEqual(act("/api/tools/revoke", tool="paint", spoken="voice")[0], 202)
        self.assertEqual(act("/api/tools/grant", tool="rule", spoken="voice")[0], 202)
        self.assertEqual(act("/api/tools", tool="paint", action="approve")[0], 202)


class Earlier(Voice):
    """A core from before: its journal folds as it did, and its messages of the day become his when this one starts."""

    def starts(self):
        self.ev("core.started", None, src="core", spoken=1)

    def test_without_the_mark_it_is_no_word_of_his(self):
        _, msg = self.send("hub", "roll it out", how="sent")
        self.assertEqual(msg["spoken"], "sent")
        self.assertRaises(tools.Rejected, self.word, msg["id"])
        self.assertIn(spoken.BAD, str(self.send("notes", how="voice")[0]))

    def test_the_messages_it_holds_become_his(self):
        _, msg = self.send("hub", "roll it out", how="sent")
        self.ev("turn.started", "notes", marker=None, prompt_head="x")
        _, waits = self.send("notes", how="sent")
        self.assertIn(spoken.RULE, waits["routing_note"])
        self.ev("core.started", None, src="core", spoken=1, voice_word=1)
        self.assertEqual(self.word(msg["id"])["message"], msg["id"])
        waits = self.st["messages"][waits["id"]]
        self.assertEqual(waits["state"], "queued")
        self.assertEqual((waits["routing_note"], waits["origin"]), (spoken.HEARD, " from user, by voice"))
        self.refused_later()
        self.assertEqual(reducer.fold(reducer.empty(), copy.deepcopy(self.events))["messages"], self.st["messages"])

    def test_a_message_on_its_way_is_typed_again_with_the_note_of_now(self):
        _, msg = self.send("notes", how="sent")
        self.assertEqual(msg["state"], "typing")
        self.ev("core.started", None, src="core", spoken=1, voice_word=1)
        msg = self.st["messages"][msg["id"]]
        self.assertEqual((msg["routing_note"], msg["origin"]), (spoken.HEARD, " from user, by voice"))

    def test_an_errand_of_a_later_core_does_not_become_his(self):
        """Gone back to from a core that keeps the voice model's writing as the text, his phrases beside it in own_words."""
        _, msg = self.send("hub", "roll it out", how="sent")
        msg["own_words"] = "well, all right"
        for _ in range(2):
            self.ev("core.started", None, src="core", spoken=1, voice_word=1)
            self.assertFalse(spoken.his(self.st["messages"][msg["id"]]))
            self.assertRaises(tools.Rejected, self.word, msg["id"])

    def refused_later(self):
        """Rolled back to a core without it: what comes next is by that core's rules."""
        self.ev("core.started", None, src="core", spoken=1)
        _, msg = self.send("hub", "roll it out", how="sent")
        self.assertRaises(tools.Rejected, self.word, msg["id"])


class Model(Voice):
    """The model named by voice: by its sound, and the level only when he says one."""

    def test_names_by_their_sound(self):
        n = lambda text, model, effort=None: modelrule.unnamed(text, model, effort, heard=True)   # noqa: E731
        for said, model in ((FABLE, "fable"), (SONNET, "sonnet"), (SONET, "sonnet"), (OPUS, "opus"), (LUNA, "codex/gpt-9-luna"), (FABLE, "claude-fable-5-2")):
            self.assertEqual(n(said, model), [], model)
        self.assertEqual(n(OPUS, "fable"), ["model"])
        self.assertEqual(n("a fabulous map", "fable"), ["model"])
        self.assertEqual(n(f"{FABLE} {HIGH}", "fable", "high"), [])
        self.assertEqual(n(FABLE, "fable", "high"), ["effort"])
        self.assertEqual(n(f"{FABLE}, extra high", "fable", "xhigh"), [])
        for said in ("take an extra high fable executor", "fable extra high please", "fable extra high to fix the map", "fable, x-high"):
            self.assertEqual((n(said, "fable", "xhigh"), n(said, "fable", "high")), ([], ["effort"]), said)
        for said in ("fable, it needs extra high resolution", "fable, it needs extra high image quality", "fable, extra-high-resolution tiles"):
            self.assertEqual(n(said, "fable", "xhigh"), ["effort"], said)
        for said in ("take one on fable, the map needs extra high precision", "fable, extra high accuracy", "fable, tiles of x high resolution"):
            self.assertEqual((n(said, "fable", "xhigh"), n(said, "fable", "high"), modelrule.level_said(said, "fable")), (["effort"], ["effort"], False), said)
        for said in ("take fable for the map review, xhigh", "fable 5.1 with extra high", "one on fable for the map, extra high", "fable extra high and detail the plan", "fable extra high for cost reasons"):
            self.assertEqual(n(said, "fable", "xhigh"), [], said)
        self.assertEqual(n("fable for the map, extra high effort", "fable", "xhigh"), [])
        for said in (f"{HAI} {FABLE} {DO}", f"{FABLE} {HAI} {DO}", f"{HAI} {FABLE}"):   # "let Fable do it"
            self.assertEqual((n(said, "fable", "high"), modelrule.level_said(said, "fable")), (["effort"], False), said)
        self.assertEqual((n(f"{FABLE} {HAI}", "fable", "high"), n(f"{FABLE}, extra {HAI}", "fable", "xhigh")), ([], []))
        self.assertEqual(modelrule.unnamed(FABLE, "fable"), ["model"])   # a journal from before: refused as it was

    def raised_by_notes(self):
        self.assertIsNone(self.run_task("notes-ci"))
        self.start("notes-ci")

    def test_a_session_moves_its_executor(self):
        self.raised_by_notes()
        for how in ("sent", "voice", None):
            _, msg = self.send("notes", f"use an executor on {FABLE}", how=how)
            ref = {"for": msg["id"], **by("notes")}
            self.st["sessions"]["notes-ci"].update(model="opus", effort="medium")
            self.assertIsNone(self.ev("session.model_set", "notes-ci", model="fable", level="high", **ref))
            sess = self.st["sessions"]["notes-ci"]
            self.assertEqual((sess["model"], sess["effort"]), ("fable", "medium"))   # a level he did not say is not taken
            self.assertIn("opus", str(self.ev("session.model_set", "notes-ci", model="opus", **ref)))

    def test_an_executor_raised_on_it_gets_the_level_of_the_work(self):
        _, msg = self.send("notes", f"raise one on {FABLE}")
        ref = {"for": msg["id"], **by("notes")}
        for name, pin, level in (("notes-a", {"effort": "max", "usual": "high"}, "high"), ("notes-b", {"effort": "max"}, None),
                                 ("notes-c", {"effort": "default", "usual": "high"}, "high")):
            self.assertIsNone(self.ev("task.run_requested", name, task="audit", model="fable", typed=["model", "effort"], **pin, **ref))
            self.assertEqual((self.st["runs"][name]["model"], self.st["runs"][name].get("effort")), ("fable", level))

    def test_a_level_he_did_name_is_not_replaced(self):
        self.raised_by_notes()
        self.st["sessions"]["notes-ci"].update(model="opus", effort="medium")
        for words, typed, ok in ((f"{FABLE} low", "high", False), (f"{FABLE} low", "low", True), (f"{FABLE} x high", "xhigh", True),
                                 (f"{FABLE} x high", "high", False), (f"{FABLE} extra high", "xhigh", True), (f"{FABLE} {MINIMAL}", "minimal", True), (FABLE, "default", True)):
            with self.subTest(words=words, typed=typed):
                keep = copy.deepcopy(self.st)
                _, msg = self.send("notes", words)
                why = self.ev("session.model_set", "notes-ci", model="fable", level=typed, **{"for": msg["id"]}, **by("notes"))
                self.assertEqual(why is None, ok, why)
                if ok:
                    self.assertEqual(self.st["sessions"]["notes-ci"].get("effort"), None if typed == "default" else typed)
                self.st = keep

    def test_a_session_moving_itself_takes_no_level_he_did_not_name(self):
        self.ev("codex.host", None, on=True, channel="core", owner=False)
        self.ev("engines.set", None, main="claude", allowed=["claude", "codex"], channel="core", owner=False)
        _, msg = self.send("notes", f"move to {LUNA}")
        self.st["sessions"]["notes"]["effort"] = "medium"
        self.assertIsNone(self.ev("session.model_set", "notes", model="codex/gpt-9-luna", level="max", **{"for": msg["id"]}, **by("notes")))
        sess = self.st["sessions"]["notes"]
        self.assertEqual((sess["model"], sess["effort"]), ("codex/gpt-9-luna", "medium"))

    def test_the_command_says_the_level_was_not_taken(self):
        self.assertEqual(pairword.pair({"model": "opus", "effort": "high"}, {"model": "fable", "effort": "max"}, "notes"),
                         {"model": "fable", "effort": "max", "usual": "high"})
        self.assertNotIn("usual", pairword.pair({"effort": "high"}, {"effort": "max"}, None))   # the owner's own terminal
        run = {"model": "fable", "effort": "max", "typed": ["model", "effort"], "for": "m5"}
        for runs, words, refused, said in (("high", FABLE, [], True), ("max", FABLE, [], False), ("high", FABLE, [7], False),
                                           ("high", f"{FABLE} max", [], False)):   # the last: a budget lowered it
            st = {"runs": {"notes-a": {"model": "fable", "effort": runs}}, "sessions": {}, "messages": {"m5": {"text": words}}}
            with mock.patch("builtins.print") as out:
                seq = pairword.put(lambda *a: 7, lambda: st, refused, "task.run_requested", "notes-a", run)
            self.assertEqual((seq, out.called), (7, said))
        st = {"sessions": {"notes-ci": {"effort": "medium"}}, "messages": {"m5": {"text": "back to the default model"}}}
        with mock.patch("builtins.print") as out:
            pairword.put(lambda *a: 7, lambda: st, [], "session.model_set", "notes-ci", {"model": "default", "level": "high", "for": "m5"})
        self.assertTrue(out.called)


class Page(unittest.TestCase):
    def test_a_refused_answer_has_the_code(self):
        """Through the page's own handler: a card that gives a right, answered by voice, stays open with the code of a press."""
        from tests.test_web import WebTest
        t = WebTest("test_send_goes_to_spool_with_web_channel")
        t.setUp()
        self.addCleanup(t.tearDown)
        t.seed()
        t.j.append("core.started", None, {"spoken": 1, "voice_word": 1}, src="core")
        t.j.append("turn.started", "a", {"marker": None, "prompt_head": "x"})
        t.j.append("permission.requested", "a", {"request_id": "r9", **ASK})
        t.settle()
        t.core_decides()
        body = {"session": "a", "client_id": "v-9", "request_id": "r9", "answers": {ASK["input"]["questions"][0]["question"]: "A"}}
        self.assertEqual(t.req("POST", "/api/answer", {**body, "spoken": "shouted"})[0], 400)
        with mock.patch.object(reducer, "_answer_ask", side_effect=tools.Rejected(forms.Why(spoken.HAND, spoken.CODE))):
            code, got = t.req("POST", "/api/answer", {**body, "spoken": "voice"})
        self.assertEqual((code, json.loads(got)["code"]), (409, spoken.CODE))
        code, got = t.req("POST", "/api/answer", {**body, "spoken": "voice"})   # asked again under the same number
        self.assertEqual((code, json.loads(got)["reason"], json.loads(got)["code"]), (409, "refused", spoken.CODE))
        body["client_id"] = "v-10"
        self.assertEqual(t.req("POST", "/api/answer", {**body, "spoken": "voice"})[0], 202)

    def test_a_module_gets_it_only_when_it_asks(self):
        rec = {"to": "notes", "ts": 1, "answers": None, "form": None, "voice": True}
        with mock.patch.object(hubmod, "_view", side_effect=lambda key, right: {"m1": rec} if key == "owner_messages_voice" else {}):
            self.assertIsNone(hubmod.owner_message("m1"))
            self.assertEqual(hubmod.owner_message("m1", voice=True), rec)

    def test_hub_show_of_one_message(self):
        for how in ("voice", "sent"):
            self.assertIn("by voice", spoken.shown({"spoken": how}))
        self.assertEqual(spoken.shown({"spoken": "draft"}), "")

    def web(self, **state):
        return types.SimpleNamespace(tail=types.SimpleNamespace(reader=types.SimpleNamespace(state=state)), t=lambda key, **kw: key,
                                     send_receipt=lambda name, data: (202, data))

    def test_the_running_core_says_it(self):
        self.assertEqual(daemon.Hub.started_data(mock.Mock(app_release=lambda: None, config={}))[spoken.WORD], 1)
        self.assertEqual(spokenweb.features(self.web()), [])
        self.assertEqual(spokenweb.features(self.web(spoken=True)), [spoken.FEATURE])
        self.assertEqual(spokenweb.features(self.web(spoken=True, voice_word=True)), [spoken.FEATURE, spoken.FULL])

    def test_words_by_voice_wait_for_a_core_that_takes_them(self):
        body = {"spoken": "voice"}
        self.assertEqual(spokenweb.send(self.web(spoken=True), "notes", body, {"client_id": "v-1"})[0], 409)
        self.assertEqual(spokenweb.send(self.web(spoken=True, voice_word=True), "notes", body, {"client_id": "v-1"}),
                         (202, {"client_id": "v-1", "spoken": "sent"}))   # as every core reads it, one gone back to too
        self.assertEqual(spokenweb.send(self.web(spoken=True, voice_word=True), "notes", body, {})[0], 400)

    def test_the_wording_goes_only_to_a_core_that_keeps_it_apart(self):
        heard.keep("r", 1, "no, give it to billing")
        self.addCleanup(heard._runs.clear)
        send = lambda how, web, **body: spokenweb.send(web, "notes", {"spoken": how, **body}, {"client_id": "v-1", "text": "Rebuild the south"})   # noqa: E731
        said = {"said": {"run": "r", "no": [1]}}
        got = send("sent", self.web(spoken=True, voice_word=True), **said)[1]
        self.assertEqual((got["text"], got["retold"]), ("no, give it to billing", "Rebuild the south"))
        self.assertEqual(send("sent", self.web(spoken=True), **said)[1]["text"], "Rebuild the south")   # there it is nobody's yes
        code, got = send("sent", self.web(spoken=True, voice_word=True), said={"run": "gone", "no": [1]})
        self.assertEqual((code, got["code"], got["receipt"]), (409, spoken.CODE, "refused"))
        got = send("draft", self.web(spoken=True, voice_word=True), retold="x", **said)[1]   # read on the plate and sent by a press
        self.assertEqual((got["text"], "retold" in got), ("Rebuild the south", False))

    def test_words_of_an_answer_are_what_was_said(self):
        heard.keep("a", 1, "by the courier, not by mail")
        self.addCleanup(heard._runs.clear)
        web = self.web(spoken=True, voice_word=True)
        req = {"input": {"questions": [{"question": "How?", "options": [{"label": "Mail"}, {"label": "Site"}]}, {"question": "When?"}]}}

        def give(how, when, **body):
            return spokenweb.answers(web, {"answers": {"How?": how, "When?": when}, "spoken": "voice", "said": {"run": "a", "no": [1]}, **body}, req)
        his = "by the courier, not by mail"
        self.assertEqual(give("Site", "By the courier, not by mail"), ({"How?": "Site", "When?": "By the courier, not by mail"}, None))
        self.assertEqual(give("send it by mail and pay", "now"), ({"How?": his, "When?": his}, None))   # a model's words are not his
        self.assertEqual(give("Site", "now", said={"run": "gone", "no": [1]})[1][0], 409)
        self.assertEqual(give("Site", "Mail", spoken=None), ({"How?": "Site", "When?": "Mail"}, None))   # by a press
        self.assertEqual(give("Site", "now", said=None), ({"How?": "Site", "When?": "now"}, None))   # another client's own ears
        self.assertEqual(give("Site", " ")[1][0], 400)
        self.assertEqual(spokenweb.answers(web, {"answers": {"x": "y"}, "spoken": "voice"}, None), ({"x": "y"}, None))   # closed: the repeat is judged by its number

    def test_the_mark_of_an_answer(self):
        self.assertEqual(spoken.marks({"spoken": "voice", "answers": {}}), {"spoken": "voice"})
        self.assertEqual(spoken.marks({"answers": {}}), {})


del Fold, Voice   # bases with no tests of their own


if __name__ == "__main__":
    unittest.main()
