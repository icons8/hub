"""«The liaison has not handled your request mN» is not said about a request whose words have gone to that hub.

The liaison sends its own words (`hub bus send <contact> --text "…"`) after the owner's answer on its form, in a turn that is
often on the words of several sessions: the core then cannot tell whose request they answer (busstate._asker_in), the
request stays open, and half an hour later its session heard that nobody had handled a letter the other hub had already
read. The words themselves tell it: most of the request's text went to its hub word for word, after it was written."""
import tests  # noqa: F401 — do not see the machine's settings
import unittest

from core import busstate, bustext, liaison, queuebatch
from tests import test_bus_text_from_without_to as base

CONTACT, OTHER = base.CONTACT, base.OTHER
WORDS = "The new tiles are ready.\n\nPlease check the north part and write to us if a street is missing there."
NOTE = "The owner's words: «yes, tell them»."
REQUEST = f"Text to send: {WORDS}\n{NOTE}"


class Stand(base.Stand):
    def ok(self, type_, entity=None, src="session", **data):
        self.assertIsNone(self.ev(type_, entity, src, **data))
        return self.seq

    def request(self, text=REQUEST, sender="maps", to=CONTACT, **extra):
        """`hub send liaison --to <contact> "…"`: the request's id."""
        return self.to_liaison(text, sender, bus_to=to, bus_to_via="local", **extra)

    def turn(self, *on):
        self.ok("turn.started", liaison.NAME, src="hook", marker=on[0], also=list(on[1:]))

    def approved(self, *on):
        """The liaison's form in its turn on these requests and the owner's «Send»: the message with his answer."""
        self.turn(*on)
        rid = f"r{self.seq}"
        self.ok("permission.requested", liaison.NAME, src="hook", request_id=rid, tool="AskUserQuestion", interactive=True,
                input=base.FORM)
        self.ok("turn.result", liaison.NAME, src="host", text="The card is up.", subtype="success", is_error=False)
        self.ok("permission.answered", liaison.NAME, src="web", request_id=rid, behavior="allow", channel="web", owner=True,
                answers={base.FORM["questions"][0]["question"]: "Send"})
        return self.mid()

    def sends(self, text=WORDS, to=CONTACT, fate="delivered"):
        """The liaison's own words to a hub, sealed, and what became of them: the message's id."""
        self.ok("bus.send_requested", contact=to, text=text, **base.L)
        oid = f"o{self.seq}"
        if fate == "requested":
            return oid
        if fate == "refused":
            self.ok("core.bus_send_refused", src="core", out=oid, code="too_big")
            return oid
        self.ok("core.bus_out", src="core", out=oid, id=f"id-{oid}", kind="message", envelope="x", exp=10 ** 9)
        if fate != "signed":
            self.ok("core.bus_delivered", src="core", of=f"id-{oid}", hub=self.st["bus"]["contacts"][to]["fp"],
                    status="refused" if fate == "remote" else "ok", code="muted" if fate == "remote" else None)
        self.assertEqual(self.st["bus"]["out"][oid]["status"], "refused" if fate == "remote" else fate)
        return oid

    def reminded(self, name="maps"):
        """Half an hour later: the requests this session is told nobody has handled."""
        self.seq += busstate.STALE
        for type_, data in busstate.due(self.st, 1000 + self.seq):
            if type_ == "core.bus_stale":
                self.ok(type_, src="core", **data)
        return [k for k in self.st["bus"]["requests"] for m in self.st["messages"].values()
                if m["session"] == name and "has not handled" in m["text"] and f"request {k} " in m["text"]]


class WordsWent(Stand, unittest.TestCase):
    def two(self, **extra):
        """Requests of two sessions in one form, his «Send»: the turn on it is on both, so it answers neither."""
        m, other = self.request(**extra), self.request("Is the route service up?", "api")
        self.turn(self.approved(m, other))
        return m, other

    def test_a_request_whose_words_went_by_the_form_is_not_called_unhandled(self):
        m, other = self.two()
        oid = self.sends()
        self.assertIsNone(self.st["bus"]["out"][oid].get("answers"))   # the core does not know whose request it was
        self.assertEqual(self.reminded(), [])
        self.assertEqual(self.reminded("api"), [other])                # the other session's still waits: told as before

    def test_nor_when_the_turn_is_on_another_sessions_words(self):
        m = self.request()
        self.turn(self.request("Is the route service up?", "api"))
        self.sends()
        self.assertEqual(self.reminded(), [])

    def test_it_is_enough_that_the_letter_is_on_its_way(self):
        self.two()
        self.sends(fate="signed")
        self.assertEqual(self.reminded(), [])

    def test_the_layout_of_the_text_does_not_matter(self):
        self.two()
        self.sends(" ".join(WORDS.split()))
        self.assertEqual(self.reminded(), [])

    def test_a_request_that_went_in_two_letters(self):
        first, second = WORDS.split("\n\n")
        self.two()
        self.sends(first)
        self.sends(second)
        self.assertEqual(self.reminded(), [])

    def test_only_the_note_is_left_out_the_request_stays_as_it_was(self):
        m, _ = self.two()
        self.sends()
        before = dict(self.st["bus"]["requests"][m])
        self.assertIsNone(before["outcome"])      # whose the next answer is goes by the outcome: it is not touched
        self.assertNotIn("out", before)
        self.reminded()
        after = dict(self.st["bus"]["requests"][m])
        self.assertTrue(after.pop("words_went"))  # for a letter lost later (_tell_askers)
        self.assertTrue(after.pop("stale"))       # half an hour is over: it no longer holds the liaison (liaison.clear_due)
        self.assertEqual(after, before)
        self.assertEqual(self.reminded(), [])     # and is not looked at again


class SentAgain(Stand, unittest.TestCase):
    def test_a_refused_letter_sent_again_is_not_missing(self):
        WordsWent.two(self)
        self.sends(fate="remote")
        self.sends()
        self.assertEqual(self.reminded(), [])

    def test_in_two_letters(self):
        WordsWent.two(self)
        self.sends(fate="remote")
        for part in WORDS.split("\n\n"):
            self.sends(part)
        self.assertEqual(self.reminded(), [])

    def test_without_the_notes_around_it(self):
        WordsWent.two(self)
        self.sends(REQUEST, fate="remote")
        self.sends()
        self.assertEqual(self.reminded(), [])


class ByReference(Stand, unittest.TestCase):
    def by_reference(self, mid, **extra):
        self.ok("bus.send_requested", contact=CONTACT, text_from=mid, **extra, **base.L)
        oid = f"o{self.seq}"
        self.ok("core.bus_out", src="core", out=oid, id=f"id-{oid}", kind="message", envelope="x", exp=10 ** 9)
        return oid

    def test_a_request_written_twice_by_one_session(self):
        m, again = self.request(WORDS), self.request(WORDS)
        self.turn(m, again)
        self.by_reference(again)
        self.assertEqual(self.reminded(), [])

    def test_the_owner_dictated_the_same_words(self):
        self.request(WORDS)
        said = self.owner_says(f"Tell them: {WORDS}")
        self.turn(said)
        self.by_reference(said, text=WORDS)
        self.assertEqual(self.reminded(), [])

    def test_the_same_words_of_another_session_written_without_to(self):
        m = self.request(WORDS)
        loose = self.to_liaison(f"For the other hub: {WORDS}", "api")
        self.turn(loose)
        self.by_reference(loose, text=WORDS)
        self.assertEqual(self.reminded(), [m])

    def test_the_same_words_of_another_session(self):
        m, twin = self.request(WORDS), self.request(WORDS, "api")
        self.turn(m, twin)
        oid = self.by_reference(m)
        self.assertNotIn("words_of", self.st["bus"]["out"][oid])
        self.assertEqual(self.reminded("api"), [twin])


class StillUnhandled(Stand, unittest.TestCase):
    def two(self, **extra):
        return WordsWent.two(self, **extra)

    def test_nothing_went(self):
        m, _ = self.two()
        self.assertEqual(self.reminded(), [m])

    def test_the_core_refused_the_letter(self):
        m, _ = self.two()
        self.sends(fate="refused")
        self.assertEqual(self.reminded(), [m])

    def test_the_other_hub_refused_the_letter(self):
        m, _ = self.two()
        self.sends(fate="remote")
        self.assertEqual(self.reminded(), [m])

    def test_the_letter_is_not_sealed_yet(self):
        m, _ = self.two()
        self.sends(fate="requested")
        self.assertEqual(self.reminded(), [m])

    def test_the_words_went_to_another_hub(self):
        m, _ = self.two()
        self.sends(to=OTHER)
        self.assertEqual(self.reminded(), [m])

    def test_the_same_words_went_before_the_request(self):
        self.turn(self.request("Is the route service up?", "api"))
        self.sends()
        m = self.request()
        self.assertEqual(self.reminded(), [m])

    def test_the_first_part_of_two(self):
        first, second = "The first letter: the tiles are ready.", "The second letter: the prices have changed."
        m, _ = self.two(text=f"1. {first}\n2. {second}")
        self.sends(first)
        self.assertEqual(self.reminded(), [m])

    def test_the_same_part_twice_is_one_part(self):
        first, second = "The first letter: the tiles are ready.", "The second letter: the prices have changed."
        m, _ = self.two(text=f"1. {first}\n2. {second}")
        self.sends(first)
        self.sends(first)
        self.assertEqual(self.reminded(), [m])

    def test_a_short_letter_found_in_a_long_request(self):
        m, _ = self.two(text=f"Thanks. {REQUEST}")
        self.sends("Thanks.")
        self.assertEqual(self.reminded(), [m])

    def test_the_liaison_rewrote_the_words(self):
        m, _ = self.two()
        self.sends("The tiles are ready, have a look at the north part.")
        self.assertEqual(self.reminded(), [m])

    def test_a_smaller_part_was_refused_before_the_half_hour(self):
        """Most of it arrived, but the refusal of the rest was not told then (_tell_askers): the reminder is the word."""
        m, _ = self.two(text=WORDS)
        larger, smaller = WORDS.split("\n\n")[::-1]
        self.sends(larger)
        self.sends(smaller, fate="remote")
        self.assertEqual(self.reminded(), [m])

    def test_the_same_words_of_another_session_went_in_the_liaisons_words(self):
        m = self.request(WORDS)
        twin = self.request(WORDS, "api")
        self.turn(m)
        self.sends()
        self.assertEqual(self.reminded("api"), [twin])

    def test_the_words_went_without_the_files_of_the_request(self):
        m, _ = self.two()
        self.st["messages"][m]["bus_files"] = ["f1"]
        self.sends()
        self.assertEqual(self.reminded(), [m])


class LostAfterTheHalfHour(Stand, unittest.TestCase):
    """Nothing is said at the half hour about a letter on its way; if it is lost later, its session hears that: the message
    names no session (busstate.whose), and the request is not looked at again."""
    def waiting(self, **extra):
        WordsWent.two(self, **extra)
        oid = self.sends(fate="signed")
        self.assertEqual(self.reminded(), [])
        return oid

    def told(self, oid, name="maps"):
        return [m["text"] for m in self.st["messages"].values() if m["session"] == name and f"({oid})" in m["text"]
                or m["session"] == name and f"refused {oid}:" in m["text"]]

    def fate(self, oid, status, code=None):
        self.ok("core.bus_delivered", src="core", of=f"id-{oid}", hub=self.st["bus"]["contacts"][CONTACT]["fp"],
                status=status, code=code)

    def test_the_other_hub_refused_it(self):
        oid = self.waiting()
        self.fate(oid, "refused", "muted")
        self.assertEqual(len(self.told(oid)), 1)
        self.assertEqual(self.told(oid, "api"), [])   # nothing of its request was in that letter

    def test_its_term_is_over(self):
        oid = self.waiting()
        self.ok("core.bus_expired", src="core", out=oid)
        self.assertEqual(len(self.told(oid)), 1)
        self.assertEqual(self.told(oid, "api"), [])

    def test_it_arrived(self):
        oid = self.waiting()
        self.fate(oid, "ok")
        self.assertEqual(self.told(oid), [])

    def test_the_smaller_of_two_letters_is_lost(self):
        """The larger one arrived and is most of the request: the lost part is told all the same."""
        larger, smaller = WORDS.split("\n\n")[::-1]
        WordsWent.two(self, text=WORDS)
        self.sends(larger)
        oid = self.sends(smaller, fate="signed")
        self.assertEqual(self.reminded(), [])
        self.fate(oid, "refused", "muted")
        self.assertEqual(len(self.told(oid)), 1)

    def test_both_letters_are_lost_one_after_the_other(self):
        larger, smaller = WORDS.split("\n\n")[::-1]
        WordsWent.two(self, text=WORDS)
        first, second = self.sends(larger, fate="signed"), self.sends(smaller, fate="signed")
        self.assertEqual(self.reminded(), [])
        self.fate(first, "refused", "muted")
        self.ok("core.bus_expired", src="core", out=second)
        self.assertEqual([len(self.told(o)) for o in (first, second)], [1, 1])

    def test_before_the_half_hour_only_the_reminder_comes(self):
        m, _ = WordsWent.two(self)
        oid = self.sends(fate="remote")
        self.assertEqual(self.told(oid), [])
        self.assertEqual(self.reminded(), [m])

    def test_the_session_the_letter_is_for_hears_it_once(self):
        m = self.request()
        self.turn(m)
        oid = self.sends(fate="signed")               # the turn is on its words alone: the core knows whose they are
        self.assertEqual(self.st["bus"]["out"][oid]["answers"], [m])
        self.reminded()
        self.fate(oid, "refused", "muted")
        self.assertEqual(len(self.told(oid)), 1)


class BesideTheNeighbours(Stand, unittest.TestCase):
    """The rule beside the gate's reasons (hub bus decline mN --why "the owner: …") and the hub's queue in one batch."""
    MARK = {**base.Stand.MARK, queuebatch.MARK: 1}

    def told(self, name="maps"):
        return [m["text"] for m in self.st["messages"].values() if m["session"] == name]

    def test_a_request_closed_with_the_owners_words_is_not_called_unhandled(self):
        m, other = self.request(), self.request("Is the route service up?", "api")
        self.turn(self.approved(m, other))
        self.ok("bus.decline_requested", inbox=m, why="the owner: check the prices first", **base.L)
        oid = self.sends(fate="signed")   # what goes after that is not this request's any more
        self.assertNotIn("words_of", self.st["bus"]["out"][oid])
        self.assertEqual(self.reminded(), [])
        self.assertEqual(self.reminded("api"), [other])
        self.assertEqual(len([t for t in self.told() if "check the prices first" in t]), 1)

    def test_a_request_still_in_the_liaisons_queue(self):
        """Three requests came at once: the liaison reads one at a time, the words of a waiting one count as well."""
        first, m, other = self.request("Is the route service up?", "api"), self.request(), self.request("Thanks!", "hub")
        self.assertFalse([k for k in (first, m, other) if self.st["messages"][k].get("batch")])
        self.turn(first)
        self.sends()
        self.assertEqual(self.reminded(), [])
        self.assertEqual(self.reminded("hub"), [other])

    def test_the_hubs_requests_written_in_a_turn_on_a_batch(self):
        """The hub takes two letters in one input and writes two requests: each is judged by its own words."""
        self.ok("turn.started", "hub", src="hook", marker=None, also=[])
        letters = []
        for name in ("maps", "api"):
            self.ok("message.received", to="hub", text=f"{name}: done", **{**base.S, "sender": name})
            letters.append(self.mid())
        self.ok("turn.result", "hub", src="host", text="done", subtype="success", is_error=False)
        self.ok("turn.stopped", "hub", src="hook")
        self.assertEqual(self.st["messages"][letters[0]].get("batch"), letters[1:])
        self.ok("turn.started", "hub", src="hook", marker=letters[0], also=letters[1:])
        self.request(sender="hub")
        other = self.request("Is the route service up?", "hub")
        self.turn(self.request("Thanks!", "api"))
        oid = self.sends(fate="signed")
        self.assertEqual(self.reminded("hub"), [other])
        self.ok("core.bus_delivered", src="core", of=f"id-{oid}", hub=self.st["bus"]["contacts"][CONTACT]["fp"],
                status="refused", code="muted")
        self.assertEqual(len([t for t in self.told("hub") if oid in t]), 1)   # lost later: told, once


class Place(unittest.TestCase):
    def test_where_a_text_stands_in_another(self):
        self.assertEqual(bustext.place("b  c", "a b\nc d"), [2, 5, 7])
        self.assertEqual(bustext.place("art", "start art"), [6, 9, 9])   # whole words, not a piece of one
        for text in ("x", "", None):
            self.assertIsNone(bustext.place(text, "a b"))
        self.assertIsNone(bustext.place("a", None))

    def test_most_of_a_text(self):
        self.assertFalse(bustext.most([]))
        self.assertFalse(bustext.most([[0, 5, 10]]))                      # a half is not most
        self.assertTrue(bustext.most([[0, 6, 10]]))
        self.assertTrue(bustext.most([[5, 8, 10], [0, 3, 10]]))
        self.assertFalse(bustext.most([[0, 4, 10], [1, 5, 10], [0, 4, 10]]))   # what overlaps counts once


if __name__ == "__main__":
    unittest.main()
