"""What became of a session's words to another hub (core/busletters.py, snapshot key `letters`): the thread with that hub in
the session's feed said "waiting for a reply" of words that still stood on the owner's card, or that were declined."""
import tests  # noqa: F401 — do not see the machine's settings
import unittest
from unittest import mock

from core import busletters, busstate, liaison
from tests import test_bus_text_from_without_to as base
from tests.test_bus_words_went import Stand as Letters

CONTACT = "north"
WORDS = "The new tiles are ready. Please check the north part."


class Stand(Letters):
    def setUp(self):
        super().setUp()
        self.last = {}
        contacts = self.st["bus"]["contacts"]
        contacts[CONTACT] = {**contacts[base.CONTACT], "fp": base.FP.replace("a", "c")}

    def ask(self, **extra):
        return self.request(WORDS, to=CONTACT, **extra)

    def of(self, mid):
        """As the page server gets it: made anew only on a change (kept), and always what a whole look would say."""
        whole = busletters.view(self.st)
        self.assertEqual(busletters.kept(self.st, self.last), whole)
        return whole.get(mid)

    def sealed(self, oid):
        self.ok("core.bus_out", src="core", out=oid, id=f"id-{oid}", kind="message", envelope="x", exp=10 ** 9)


class Fate(Stand, unittest.TestCase):
    def test_words_on_the_owners_card_have_not_gone(self):
        m = self.ask()
        self.assertEqual(self.of(m), {"state": "unsent"})          # with the liaison
        self.turn(self.approved(m))
        self.assertEqual(self.of(m), {"state": "unsent"})          # he answered; the liaison has not sent them yet

    def test_the_owners_own_words_sent_as_a_new_text_are_that_letter(self):
        m = self.ask()
        self.turn(m)
        self.ok("permission.requested", liaison.NAME, src="hook", request_id="r1", tool="AskUserQuestion", interactive=True,
                input=base.FORM)
        self.ok("turn.result", liaison.NAME, src="host", text="The card is up.", subtype="success", is_error=False)
        self.turn(self.owner_says("Say the tiles are late, sorry"))
        self.seq += busletters.LATE
        oid = self.sends("The tiles are late, sorry", to=CONTACT, fate="requested")
        self.assertIsNone(self.st["bus"]["out"][oid]["basis"])
        self.assertEqual(self.of(m), {"state": "unsent"})          # not sealed yet
        self.sealed(oid)
        self.assertEqual(self.of(m), {"state": "sent", "at": 1000 + self.seq})

    def test_words_that_went_at_once_are_not_in_the_snapshot(self):
        m = self.ask()
        self.turn(m)
        self.ok("bus.send_requested", contact=CONTACT, text_from=m, **base.L)
        self.sealed(f"o{self.seq}")
        self.assertEqual(self.st["bus"]["requests"][m]["outcome"], "sent")
        self.assertIsNone(self.of(m))

    def test_that_hub_wrote_before_the_letter_went(self):
        m = self.ask()
        self.turn(m)
        self.st["bus"]["inbox"]["b1"] = {"contact": CONTACT, "ts": 1000 + self.seq, "status": "ok", "outcome": "passed"}
        self.ok("bus.send_requested", contact=CONTACT, text_from=m, **base.L)
        self.sealed(f"o{self.seq}")
        self.assertEqual(self.of(m), {"state": "sent", "at": 1000 + self.seq})   # a few seconds, and still not its answer

    def test_a_declined_letter_never_went(self):
        m = self.ask()
        self.turn(m)
        self.ok("bus.decline_requested", inbox=m, why="the owner said no", **base.L)
        self.assertEqual(self.of(m), {"state": "failed"})

    def test_a_letter_the_core_refused_and_one_the_other_hub_refused(self):
        for fate, state in (("refused", "failed"), ("remote", "lost")):
            m = self.ask()
            self.turn(m)
            self.sends(WORDS, to=CONTACT, fate=fate)
            self.assertEqual(self.of(m), {"state": state}, fate)

    def test_a_refused_letter_sent_again(self):
        m = self.ask()
        self.turn(m)
        self.sends(WORDS, to=CONTACT, fate="refused")
        self.seq += busletters.LATE
        self.sends(WORDS, to=CONTACT)
        self.assertEqual(self.of(m)["state"], "sent")

    def test_words_that_went_in_a_turn_on_two_sessions(self):
        # the core cannot tie the letter to a request; the words themselves tell it (bustext.went)
        m, other = self.ask(), self.request("Is the route service up?", "api", to=CONTACT)
        self.turn(self.approved(m, other))
        self.seq += busletters.LATE
        self.sends(WORDS, to=CONTACT)
        self.assertNotIn("out", self.st["bus"]["requests"][m])
        self.assertEqual((self.of(m)["state"], self.of(other)["state"]), ("sent", "unsent"))

    def test_a_reworded_letter_of_such_a_turn_claims_nothing(self):
        m, other = self.ask(), self.request("Is the route service up?", "api", to=CONTACT)
        self.turn(self.approved(m, other))
        self.sends("All is ready on our side", to=CONTACT)
        self.assertEqual((self.of(m), self.of(other)), (None, None))
        self.seq += 1
        self.assertEqual(self.of(self.ask()), {"state": "unsent"})   # a letter written after it is its own

    def test_words_on_an_open_card_have_not_gone_whatever_else_went(self):
        m = self.ask()
        self.turn(m, self.request("Is the route service up?", "api", to=CONTACT))
        self.ok("permission.requested", liaison.NAME, src="hook", request_id="r9", tool="AskUserQuestion", interactive=True,
                input=base.FORM)
        self.ok("turn.result", liaison.NAME, src="host", text="The card is up.", subtype="success", is_error=False)
        self.turn(self.request("The road map moved", "api", to=CONTACT), self.request("The map is late", to=CONTACT))
        self.sends("Another matter of ours", to=CONTACT)
        self.assertEqual(self.of(m), {"state": "unsent"})

    def test_the_latest_try_of_such_a_turn_tells(self):
        m, other = self.ask(), self.request("Is the route service up?", "api", to=CONTACT)
        self.turn(self.approved(m, other))
        self.sends(WORDS, to=CONTACT, fate="remote")
        self.sends(WORDS, to=CONTACT, fate="requested")
        self.assertEqual(self.of(m), {"state": "unsent"})

    def test_a_reworded_letter_that_was_refused_carried_nothing(self):
        m, other = self.ask(), self.request("Is the route service up?", "api", to=CONTACT)
        self.turn(self.approved(m, other))
        self.sends("All is ready on our side", to=CONTACT, fate="remote")
        self.assertEqual(self.of(m), {"state": "unsent"})

    def test_a_letter_of_such_a_turn_that_did_not_arrive(self):
        m, other = self.ask(), self.request("Is the route service up?", "api", to=CONTACT)
        self.turn(self.approved(m, other))
        self.sends(WORDS, to=CONTACT, fate="remote")
        self.assertEqual(self.of(m), {"state": "lost"})

    def test_a_part_of_the_words_is_not_the_letter(self):
        long = "The new tiles are ready and wait for your people. Please check the north part. The rest comes on Monday."
        m, other = self.request(long, to=CONTACT), self.request("Is the route service up?", "api", to=CONTACT)
        self.turn(self.approved(m, other))
        self.sends("Please check the north part.", to=CONTACT)
        self.assertIn(m, next(reversed(self.st["bus"]["out"].values()))["words_of"])
        self.assertIsNone(self.of(m))              # it may be all there was to send, the rest a note to the liaison
        with mock.patch.dict(self.st["messages"]):
            del self.st["messages"][m]             # the same a day later
            self.assertIsNone(self.of(m))
        self.sends("Please check the north part.", to=CONTACT, fate="remote")
        self.assertEqual(self.of(m), {"state": "lost"})
        self.sends("Please check the north part.", to=CONTACT)     # refused, and sent again
        self.assertEqual(self.of(m)["state"], "sent")
        with mock.patch.dict(self.st["bus"]["out"]):
            self.sends("Please check the north part.", to=CONTACT, fate="requested")
            self.sends("Please check the north part.", to=CONTACT)
            self.assertEqual(self.of(m), {"state": "unsent"})      # one of the two still waits to go
        self.sends(long, to=CONTACT, fate="remote")
        self.sends("Please check the north part.", to=CONTACT)
        self.assertEqual(self.of(m), {"state": "lost"})            # the main part was refused, a sentence went
        self.sends(long, to=CONTACT, fate="requested")
        self.sends("Please check the north part.", to=CONTACT)
        self.assertEqual(self.of(m), {"state": "unsent"})          # the main part is on its way again
        req = self.st["bus"]["requests"][m]
        req["questions"] = [{"qid": "q9", "labels": []}]
        with mock.patch.object(busletters, "_cards", return_value={"q9"}):
            self.assertEqual(self.of(m), {"state": "unsent"})      # it stands on his card again
        self.ok("bus.decline_requested", inbox=m, why="the owner said no", **base.L)
        self.assertEqual(self.of(m), {"state": "failed"})

    def test_a_card_answered_a_day_later(self):
        m = self.ask()
        self.turn(m)
        self.st["bus"]["requests"][m]["questions"] = [{"qid": "q9", "labels": []}]
        del self.st["messages"][m]                                       # the core drops a delivered message in a day
        self.assertEqual(self.of(m), {"state": "unsent"})

    def test_the_bus_turned_off_under_an_open_card(self):
        m = self.ask()
        self.st["bus"]["requests"][m]["questions"] = [{"qid": "q9", "labels": []}]
        with mock.patch.object(busletters, "_cards", return_value={"q9"}):
            self.assertEqual(self.of(m), {"state": "unsent"})
            busstate._off(self.st, {"seq": self.seq + 1, "ts": 1001 + self.seq}, [])
            self.assertEqual(self.of(m), {"state": "failed"})
        self.assertEqual(self.of(m), {"state": "failed"})

    def test_an_expired_letter_that_was_answered(self):
        m = self.ask()
        self.turn(m)
        oid = self.sends(WORDS, to=CONTACT, fate="signed")
        o = self.st["bus"]["out"][oid]
        o["status"] = "expired"
        self.assertEqual(self.of(m), {"state": "lost"})
        self.st["bus"]["inbox"]["b1"] = {"contact": CONTACT, "thread": o["thread"], "ts": o["signed"] + 5, "status": "ok"}
        self.assertIsNone(self.of(m))

    def test_the_owner_took_it_out_of_the_queue(self):
        self.ok("turn.started", liaison.NAME, src="hook", marker=None)   # busy: the letter stands in the queue
        m = self.ask()
        self.assertEqual(self.of(m), {"state": "unsent"})
        self.ok("message.cancel", m, src="web", channel="web", owner=True)
        self.assertEqual(self.of(m), {"state": "failed"})
        self.st["bus"]["requests"][m]["stale"] = 1000 + self.seq
        off = {**self.st["bus"]["requests"][m], "outcome": "declined", "why": "bus_off"}
        with mock.patch.dict(self.st["bus"]["requests"], {m: off}), \
                mock.patch.object(busletters._Tables, "reworded", return_value={CONTACT: 10 ** 9}):
            self.assertEqual(busletters.view(self.st)[m], {"state": "failed"})   # the bus was turned off after that
        del self.st["messages"][m]                                       # a day later the core drops the message
        self.assertEqual(self.of(m), {"state": "failed"})

    def test_words_straight_to_an_own_hub(self):
        out = self.st["bus"]["out"]
        out["o50"] = {"direct": True, "of": 50, "ts": 1050, "status": "requested", "contact": CONTACT}
        self.assertEqual(self.of("m50"), {"state": "unsent"})
        out["o50"].update(status="delivered", signed=1050.1)
        self.assertIsNone(self.of("m50"))
        out["o50"].update(status="expired")
        self.assertEqual(self.of("m50"), {"state": "lost"})

    def test_the_tables_are_gone_over_only_when_a_letter_may_have_changed(self):
        m = self.ask()
        with mock.patch.object(busletters, "view", side_effect=busletters.view) as view:
            for _ in range(3):   # other events of the hub: another session works
                busletters.kept(self.st, self.last)
                self.ok("turn.started", "api", src="hook", marker=None)
                self.ok("turn.result", "api", src="host", text="Done.", subtype="success", is_error=False)
            self.assertEqual(view.call_count, 1)
            self.turn(m)
            self.ok("bus.decline_requested", inbox=m, why="no", **base.L)
            self.assertEqual(busletters.kept(self.st, self.last)[m], {"state": "failed"})
            self.assertEqual(view.call_count, 2)

    def test_an_old_letter_and_a_hub_with_no_bus(self):
        self.assertIsNone(self.of("m999"))
        self.assertEqual(busletters.view({}), {})
        self.assertEqual(busletters.kept({}, {}), {})

    def test_the_bus_turned_off(self):
        m = self.ask()
        busstate._off(self.st, {"seq": self.seq + 1, "ts": 1001 + self.seq}, [])
        self.assertEqual(self.of(m), {"state": "failed"})


if __name__ == "__main__":
    unittest.main()
