"""The hub's turn on the core's "the owner is away, card qN" (AWAY_CARD, AWAY_OPEN) is the hub's own work, not a reply
to the owner. The rule asks for the result «—», but a model often writes a line first ("I leave card qN to you") and
then «—»: the owner saw a mention of a card the session withdrew minutes later, and looked for it. What such a turn
does that matters — `hub answer` — reaches him in the return summary. So the core counts the result of a turn taken
only on such messages as quiet, as it does for a turn on hand-in notes (turn_service): no "new", no reply to the owner,
the feed row is marked quiet and Telegram does not send it. A turn that also took his own message is his, as before."""
import tests  # noqa: F401 — keeps the machine's settings out
import unittest

from core import views

OWNER = {"channel": "web", "owner": True}
ASK = {"questions": [{"question": "Which file name: tiles.toml or tiles_config.toml?",
                      "options": [{"label": "tiles.toml (Recommended)"}, {"label": "tiles_config.toml"}]}]}
CHATTY = "I leave card {qid} to you: the name is their call.\n—"


class AwayTurnIsQuiet(unittest.TestCase):
    def setUp(self):
        self.r, self.seq, self.now = views.Reader(), 100, 1000   # a card is q<seq>, two digits and more; now: the fixture's clock
        for name, kind in (("hub", "hub"), ("maps", None)):
            self.ev("session.requested", name, session_id=f"s-{name}", cwd="/w", kind=kind, **OWNER)
            self.ev("session.started", name, session_id=f"s-{name}")

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.now += 1
        self.r.feed({"seq": self.seq, "ts": self.now, "src": "web", "entity": entity, "type": type, "data": data})
        return self.seq

    def away_card(self):
        """The owner leaves, a session leaves a card at the end of its turn: the core's message to the hub."""
        self.ev("owner.away", None, **OWNER)
        self.ev("turn.started", "maps", marker=None)
        self.ev("permission.requested", "maps", request_id="r1", tool="AskUserQuestion", input=ASK, interactive=True)
        qid = f"q{self.seq}"
        self.ev("turn.result", "maps", text="left it for the owner")
        self.ev("turn.stopped", "maps")
        (msg,) = [m for m in self.r.state["messages"].values() if m["session"] == "hub" and m.get("away_card")]
        return qid, msg["id"]

    def hub_turn(self, marker, text, also=()):
        self.ev("turn.started", "hub", marker=marker, **({"also": list(also)} if also else {}))
        said = self.ev("session.said", "hub", text=text)
        done = self.ev("turn.result", "hub", text=text)
        self.ev("turn.stopped", "hub")
        return said, done

    def row(self, seq):
        return next(i for i in self.r.timelines["hub"] if i["seq"] == seq and i["kind"] == "out")

    def test_a_turn_on_the_away_card_says_nothing_to_the_owner(self):
        qid, mid = self.away_card()
        said, done = self.hub_turn(mid, CHATTY.format(qid=qid))
        hub = self.r.state["sessions"]["hub"]
        self.assertTrue(self.row(said).get("quiet"))   # the page draws it as a «—»: no reply row
        self.assertNotEqual(hub.get("owner_out"), done)   # not "new" on the hub
        self.assertNotEqual(hub.get("owner_reply"), done)   # not a reply to him (Telegram, "Answered you")
        self.assertNotIn(qid, (hub.get("gist") or {}).get("text") or "")

    def test_his_own_message_in_the_same_turn_is_answered_as_before(self):
        qid, mid = self.away_card()
        his = self.ev("message.received", None, to="hub", text="what is going on?", **OWNER)
        said, done = self.hub_turn(mid, "maps is waiting for a name; I left the card to you.", also=[f"m{his}"])
        self.assertFalse(self.row(said).get("quiet"))
        self.assertEqual(self.r.state["sessions"]["hub"].get("owner_out"), done)

    def test_the_core_marks_the_quiet_result_once_for_telegram(self):
        qid, mid = self.away_card()
        said, done = self.hub_turn(mid, CHATTY.format(qid=qid))
        self.assertEqual(self.r.state["sessions"]["hub"].get("quiet_out"), done)

    def test_a_failed_turn_on_the_away_card_is_not_hushed(self):
        qid, mid = self.away_card()
        self.ev("turn.started", "hub", marker=mid)
        done = self.ev("turn.result", "hub", text="You've hit your limit · resets 3am", is_error=True)
        self.assertNotEqual(self.r.state["sessions"]["hub"].get("quiet_out"), done)   # Telegram tells the failure

    def test_back_mid_turn_what_it_says_is_for_him(self):
        qid, mid = self.away_card()
        self.ev("turn.started", "hub", marker=mid)
        self.ev("owner.back", None, **OWNER)
        said = self.ev("session.said", "hub", text=CHATTY.format(qid=qid))
        done = self.ev("turn.result", "hub", text=CHATTY.format(qid=qid))
        hub = self.r.state["sessions"]["hub"]
        self.assertFalse(self.row(said).get("quiet"))
        self.assertNotEqual(hub.get("quiet_out"), done)
        self.assertEqual(hub.get("owner_out"), done)

    def test_a_card_it_left_open_and_closed_later_is_told_to_the_hub(self):
        # the turn is quiet for the owner, but its text stays in the hub's own context: the note about a card it named and
        # that closed since (reducer._stale_tail) comes with his next message all the same
        qid, mid = self.away_card()
        self.hub_turn(mid, CHATTY.format(qid=qid))
        self.assertEqual(self.r.state["sessions"]["hub"]["tail_named"]["cards"], [qid])
        self.ev("question.withdrawn", "maps", id=qid, why="settled", sender="maps", channel="session", owner=False)
        his = self.ev("message.received", None, to="hub", text="status?", **OWNER)
        told = self.r.state["messages"][f"m{his}"].get("stale_tail") or {}
        self.assertIn(f"{qid}, withdrawn", told.get("text") or "")

    def shown(self, said, done):
        """An ordinary turn of the hub: its result is the owner's "new", not hushed for Telegram, its row is a reply."""
        hub = self.r.state["sessions"]["hub"]
        self.assertEqual(hub.get("owner_out"), done)
        self.assertNotIn("quiet_out", hub)
        self.assertFalse(self.row(said).get("quiet"))

    def test_an_fyi_that_rode_in_the_same_input_is_told_to_him(self):
        # `hub send hub --fyi` waits aside and rides with the away message in one input (reducer._ride); the hook reports
        # the carrier's mark alone, no `also`
        self.ev("owner.away", None, **OWNER)
        fyi = self.ev("message.received", None, to="hub", text="the nightly deploy failed", sender="maps",
                      channel="session", owner=False, fyi=True)
        self.assertEqual(self.r.state["messages"][f"m{fyi}"]["state"], "aside")
        qid, mid = self.away_card()
        self.assertEqual(self.r.state["messages"][f"m{fyi}"].get("with"), mid)
        self.shown(*self.hub_turn(mid, "The nightly deploy failed; the card is yours."))

    def test_a_background_notice_in_the_middle_of_the_turn_is_told_to_him(self):
        qid, mid = self.away_card()
        self.ev("turn.started", "hub", marker=mid)
        self.ev("turn.started", "hub", marker=None, prompt_head="<task-notification>",
                notice={"summary": "the nightly build failed", "ended": ["b1"]})
        said = self.ev("session.said", "hub", text="The nightly build failed.")
        self.shown(said, self.ev("turn.result", "hub", text="The nightly build failed."))

    def test_a_background_notice_glued_to_the_away_message_is_told_to_him(self):
        # Claude Code may give both in one prompt: the start carries the away message's mark and the notice
        qid, mid = self.away_card()
        self.ev("turn.started", "hub", marker=mid, prompt_head="<task-notification>",
                notice={"summary": "the nightly build failed", "ended": ["b1"]})
        said = self.ev("session.said", "hub", text="The nightly build failed.")
        self.shown(said, self.ev("turn.result", "hub", text="The nightly build failed."))

    def test_an_ordinary_turn_after_it_is_shown(self):
        qid, mid = self.away_card()
        self.hub_turn(mid, CHATTY.format(qid=qid))
        his = self.ev("message.received", None, to="hub", text="status?", **OWNER)
        said, done = self.hub_turn(f"m{his}", "All quiet.")
        self.assertFalse(self.row(said).get("quiet"))
        self.assertEqual(self.r.state["sessions"]["hub"].get("owner_out"), done)


if __name__ == "__main__":
    unittest.main()
