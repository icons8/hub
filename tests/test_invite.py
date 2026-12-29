"""How an owner is met. An earlier core made the hub greet them first (owner.invited) and had it introduce itself on
their first word; the page of a new hub greets them now, and their first word is a task (core/firstrun.py). Here: the order of
an earlier core still folds as it did (its journal, a rollback), this one writes none, and the page says once in what
language they came."""
import tests  # noqa: F401 — hide the machine's settings
import unittest

from core import reducer
from tests import test_web

OWNER = {"channel": "web", "owner": True}


class Fold(unittest.TestCase):
    def setUp(self):
        self.st, self.seq, self.acts = reducer.empty(), 0, []
        self.ev("session.requested", "hub", cwd="/h", session_id="s-h", kind="hub", **OWNER)

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 100 + self.seq, "type": type,
                                                      "entity": entity, "data": data})
        self.acts += acts
        return why

    def msgs(self):
        return [m for m in self.st["messages"].values() if m["session"] == "hub"]

    def invite(self, lang="ru"):
        return self.ev("owner.invited", None, lang=lang, channel="core")

    def came(self, lang="ru", **who):
        return self.ev("owner.came", None, lang=lang, **(who or OWNER))

    def test_the_first_coming_is_kept_once_and_only_the_owners(self):
        self.ev("session.started", "hub")
        self.assertIsNotNone(self.came("de", channel="session", sender="hub"))
        self.assertNotIn("came", self.st["owner"])
        self.came("de")
        self.came("ru")   # a second page, another browser
        self.assertEqual(self.st["owner"]["came"]["lang"], "de")
        self.came("tlh")
        self.assertEqual(self.st["owner"]["came"]["lang"], "de")

    def test_a_language_of_no_catalog_is_no_language(self):
        self.ev("session.started", "hub")
        self.came("tlh")
        self.assertIsNone(self.st["owner"]["came"]["lang"])

    def test_a_hub_in_use_keeps_no_coming(self):
        self.ev("session.started", "hub")
        self.st["owner"]["seen"] = {"hub": 5}   # the owner read the hub before this version
        self.came()
        self.assertNotIn("came", self.st["owner"])
        self.st["owner"].pop("seen")
        self.st["owner"]["greeted"] = True   # or wrote to it
        self.came()
        self.assertNotIn("came", self.st["owner"])

    def test_the_invitation_is_one_core_message_to_the_hub_in_the_owners_language(self):
        self.ev("session.started", "hub")
        self.came()
        self.assertIsNone(self.invite())
        (msg,) = self.msgs()
        self.assertEqual(msg["from"], {"kind": "core"})
        self.assertIn("ONBOARDING.md", msg["text"])
        self.assertIn("Write in Russian", msg["text"])
        self.assertIn("the address book step waits for their first word", msg["text"])
        self.assertNotIn("from_owner", msg)
        self.assertEqual(msg["state"], "typing")   # an idle session takes it at once: a turn nobody asked for
        self.assertTrue(any(a.get("do") == "type" and a["session"] == "hub" for a in self.acts))

    def test_the_fact_twice_is_one_message(self):
        self.ev("session.started", "hub")
        self.invite()
        self.invite("de")
        self.assertEqual(len(self.msgs()), 1)

    def test_the_owner_who_wrote_first_is_not_invited(self):
        self.ev("session.started", "hub")
        self.came()
        self.ev("message.received", None, text="Hello", **OWNER)
        self.invite()
        self.assertEqual([m["text"] for m in self.msgs()], ["Hello"])

    def test_the_first_word_after_the_invitation_is_no_second_tour(self):
        self.ev("session.started", "hub")
        self.invite()
        self.ev("message.received", None, text="Hello", **OWNER)
        hello = self.msgs()[-1]
        self.assertEqual(hello["text"], "Hello")
        # no second tour, but the address book step is still to be done, on their first word
        self.assertIn("the first message, you have greeted them already", hello["origin"])
        self.assertIn("address book", hello["origin"])
        self.assertNotIn("first introduce", hello["origin"])
        self.ev("message.received", None, text="And more", **OWNER)
        self.assertNotIn("the first message", self.msgs()[-1]["origin"])   # only the first word carries it

    def test_only_the_core_invites(self):
        self.ev("session.started", "hub")
        self.assertIsNotNone(self.ev("owner.invited", None, lang="ru", **OWNER))
        self.assertEqual(self.msgs(), [])

    def test_no_hub_session_no_message_and_no_mark(self):
        self.st["sessions"].pop("hub")   # a hub with its session switched off (hub.json hub.enabled)
        self.invite()
        self.assertNotIn("invited", self.st["owner"])
        self.ev("session.requested", "hub", cwd="/h", session_id="s-h2", kind="hub", **OWNER)
        self.assertTrue(reducer.first_word(self.st))
        self.assertEqual(self.msgs(), [])

    def test_a_language_of_no_catalog_is_named_as_it_is(self):
        self.ev("session.started", "hub")
        self.invite("it")
        self.assertIn("Write in it.", self.msgs()[0]["text"])

    def test_this_core_adds_no_order_to_introduce_the_hub(self):
        self.st["started_seq"] = self.st["first_rules"] = 1   # core.started of a core with the first run
        self.ev("message.received", None, text="Hello", **OWNER)
        self.assertNotIn("first message", self.msgs()[0]["origin"])


class Page(unittest.TestCase):
    """The owner's page says they came, once, with the browser's language."""
    tearDown, req, spooled = test_web.WebTest.tearDown, test_web.WebTest.req, test_web.WebTest.spooled

    def setUp(self):
        test_web.WebTest.setUp(self)
        self.web.came_told = False

    def came(self):
        return [e for e in self.spooled() if e["type"] == "owner.came"]

    def test_the_first_page_says_who_came_and_in_what_language(self):
        code, _ = self.req("GET", "/", headers={"Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8"})
        self.assertEqual(code, 200)
        (fact,) = self.came()
        self.assertEqual(fact["data"]["lang"], "ru")
        self.assertTrue(fact["data"]["owner"])
        self.req("GET", "/", headers={"Accept-Language": "de"})   # once per page process: the fold keeps the first
        self.assertEqual(self.came(), [])

    def test_a_probe_of_the_port_is_nobody(self):
        # `hub instance` checks a new hub is up with a bare GET: no browser, no person
        code, _ = self.req("GET", "/")
        self.assertEqual(code, 200)
        self.assertEqual(self.came(), [])

    def test_a_hub_that_has_met_its_owner_hears_nothing(self):
        self.web.tail.lang_state = {"owner": {"lang": None, "came": None, "met": True}, "ui_lang_default": None}
        self.req("GET", "/", headers={"Accept-Language": "ru"})
        self.assertEqual(self.came(), [])


if __name__ == "__main__":
    unittest.main()
