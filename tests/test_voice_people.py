"""The people of the address book as the voice's model reads them (modules/voice/people.py, feeds.py; spec d4704025): the
names, the other names, whose hub is theirs and by what they are reached - and nothing a person would not say aloud."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import tempfile
import unittest
from unittest import mock

from modules.voice import decide, feeds, people

KEY = "sk-ant-api03-" + "Zx9Q" * 24
BOOK = [
    {"name": "Lena Park", "aliases": ["Lenny", "L. Park"], "id": "c0000001", "teams": "lena.park@example.com", "teams_chat": "19:abc@thread.v2",
     "email": "lena@example.com", "note": "pays the invoices", "source": "a chat", "confirmed": "2026-12-01", "by": "maps"},
    {"name": "Omar Diaz", "aliases": [], "telegram": {"username": "omard", "id": 5550101}},
    {"name": "Nora Quist", "aliases": [], "id": "c0000002"},
    {"name": "Ida Moss", "aliases": []}]
BUS = {"enabled": True, "contacts": {
    "lena-hub": {"status": "known", "person": {"id": "c0000001"}},
    "nora-hub": {"status": "pending", "person": {"id": "c0000002"}},     # not accepted yet: no hub of hers to write to
    "stray-hub": {"status": "known", "person": {"id": "c0000009"}},      # of nobody in the book
    "bare-hub": {"status": "known"}}}


def block(rows=BOOK, bus=BUS):
    return decide.lines(people.told(people.lines(rows, people.hubs({"bus": bus}))), people.MOST)


class Lines(unittest.TestCase):
    def test_a_person_is_a_name_the_other_names_the_hub_and_the_ways_and_nothing_else(self):
        got = block().split("\n")
        self.assertEqual(got[0], people.HEAD)
        self.assertEqual(got[1:], ["Lena Park | also: Lenny, L. Park | hub: lena-hub | Teams, mail",   # one with a hub comes first
                                   "Omar Diaz | Telegram", "Nora Quist", "Ida Moss"])
        for secret in ("example.com", "thread.v2", "5550101", "omard", "invoices", "a chat", "2026-12-01", "maps", "stray", "bare"):
            self.assertNotIn(secret, block())

    def test_no_book_or_nobody_in_it_is_no_block(self):
        self.assertEqual(block([]), "")
        self.assertEqual(people.told([]), [])

    def test_the_bus_off_or_a_core_that_has_none_gives_people_without_hubs(self):
        for bus in ({**BUS, "enabled": False}, {}, None):
            self.assertEqual(block(bus=bus).split("\n")[1], "Lena Park | also: Lenny, L. Park | Teams, mail")

    def test_a_hub_two_records_claim_is_nobodys(self):
        twice = BOOK + [{"name": "Lena P.", "aliases": [], "id": "c0000001"}]
        self.assertNotIn("hub:", block(twice))

    def test_an_entry_is_other_peoples_text_masked_and_cut(self):
        odd = [{"name": f"Ann {KEY}", "aliases": ["x" * 900], "id": "c0000003"}]
        (line,) = block(odd).split("\n")[1:]
        self.assertNotIn(KEY[:30], line)
        self.assertLessEqual(len(line), people.NAME + 1)

    def test_the_book_is_read_by_its_own_reader_and_a_broken_file_is_not_known(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "contacts.json")
            with mock.patch.dict(os.environ, {"HUB_CONTACTS": path}):
                self.assertEqual(people.book(), [])   # no file: nobody
                with open(path, "w", encoding="utf-8") as f:
                    json.dump({"people": BOOK + ["odd", {"no": "name"}]}, f)
                self.assertEqual([r["name"] for r in people.book()], [r["name"] for r in BOOK])
                with open(path, "w", encoding="utf-8") as f:
                    f.write('{"people": [')
                self.assertIsNone(people.book())   # being written: what was told stands

    def test_what_changed_is_the_new_lines_and_the_names_that_are_gone(self):
        was = people.lines(BOOK, people.hubs({"bus": BUS}))
        more = [{**BOOK[0], "aliases": ["Lenny"]}, BOOK[1], BOOK[3], {"name": "Uma Reed", "aliases": []}]
        now = people.lines(more, people.hubs({"bus": BUS}))
        self.assertEqual(decide.lines(people.changed(was, now), 2000).split("\n"),
                         [people.NOW + "Lena Park | also: Lenny | hub: lena-hub | Teams, mail", people.NOW + "Uma Reed", people.GONE + "Nora Quist"])
        self.assertEqual(people.changed(now, now), [])


class Reader:
    def __init__(self, state):
        self.state, self.timelines = state, {}


class Told(unittest.TestCase):
    NOW = 1_800_000_000

    def setUp(self):
        self.book, self.reader, self.busy = list(BOOK), Reader({"owner": {"tz": "UTC"}, "bus": BUS}), False
        sessions = [{"name": "hub", "kind": "hub", "state": "idle", "status": "idle", "since": self.NOW - 900}]
        self.feeds = feeds.Feeds(lambda: {"sessions": sessions}, lambda fn: None if self.busy else fn(self.reader), book=lambda: self.book)

    def test_the_people_are_told_once_when_the_talk_begins(self):
        got = self.feeds.whole(self.NOW)
        self.assertIn(f"\n\n{people.HEAD}\nLena Park | also: Lenny, L. Park | hub: lena-hub | Teams, mail\n", got)
        self.assertLess(got.index("THE SESSIONS"), got.index(people.HEAD))
        self.assertLess(got.index("Ida Moss"), got.index("THEIR FEEDS"))
        self.assertEqual(self.feeds.news(self.NOW + 5), "")   # ...and not again with every phrase

    def test_a_change_of_the_book_or_of_whose_hub_it_is_comes_as_news_once(self):
        self.feeds.whole(self.NOW)
        self.book = self.book[:3] + [{"name": "Uma Reed", "aliases": ["Umi"]}]
        self.reader.state["bus"]["contacts"]["nora-hub"] = {"status": "known", "person": {"id": "c0000002"}}
        self.assertEqual(self.feeds.news(self.NOW + 5).split("\n"),
                         [people.NOW + "Nora Quist | hub: nora-hub", people.NOW + "Uma Reed | also: Umi", people.GONE + "Ida Moss"])
        self.assertEqual(self.feeds.news(self.NOW + 6), "")

    def test_a_book_that_cannot_be_read_at_the_moment_takes_nobody_away(self):
        self.feeds.whole(self.NOW)
        for broken in (lambda: setattr(self, "book", None), lambda: setattr(self, "busy", True)):
            was = self.book
            broken()
            self.assertEqual(self.feeds.news(self.NOW + 5), "")
            self.book, self.busy = was, False
        self.assertEqual(self.feeds.news(self.NOW + 6), "")

    def test_people_not_known_when_the_talk_began_come_with_the_next_phrase(self):
        self.busy = True
        self.assertNotIn("Lena", self.feeds.whole(self.NOW))
        self.busy = False
        self.assertIn(people.NOW + "Lena Park | also: Lenny, L. Park | hub: lena-hub | Teams, mail", self.feeds.news(self.NOW + 5))

    def test_without_a_book_the_hub_in_words_is_what_it_was(self):
        sessions = [{"name": "hub", "kind": "hub", "state": "idle", "status": "idle", "since": self.NOW - 900}]
        bare = feeds.Feeds(lambda: {"sessions": sessions}, lambda fn: fn(self.reader))
        for none in (bare, feeds.Feeds(lambda: {"sessions": sessions}, lambda fn: fn(self.reader), book=lambda: [])):
            got = none.whole(self.NOW)
            self.assertNotIn("PEOPLE", got)
            # the very text as before: no empty block, no line more
            self.assertEqual(got, "NOW 08:00\nTHE SESSIONS, what matters first\nhub | its turn is over since 07:45 | the hub itself: new work "
                                  "that names nobody goes to it\n\nTHEIR FEEDS of the last day, the newest last in each")
            self.assertEqual(none.news(self.NOW + 5), "")

    def test_the_instruction_tells_what_the_people_are_for(self):
        rules = decide.prompt()
        for words in ("THE PEOPLE is the person's address book", "sounds like one person there is that person", "write the name as the book has it",
                      "only when two people there fit equally", "do not ask again", "goes to the liaison when they have a hub",
                      "changes nothing in what a phrase is or whom it is for"):
            self.assertIn(words, rules)


if __name__ == "__main__":
    unittest.main()
