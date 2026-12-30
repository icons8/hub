"""The session list of a hub born with the new first run (core/calmlist.py): the buttons that arrange rows wait for a second
row of the owner's own. The system agents stand in the list from the first minute and are no rows of the owner's. An earlier
hub's snapshot has no such field."""
import tests  # noqa: F401 — hide the machine's settings
import unittest

from core import dev, i18n, reducer, views
from modules.agent_dev import agent

OWNER = {"channel": "web", "owner": True}
CORE = {"channel": "core", "owner": False}


class List(unittest.TestCase):
    born = True

    def setUp(self):
        self.st, self.seq = reducer.empty(), 0
        if self.born:
            self.st["first_run"] = {"since": 1000}
        self.ev("session.requested", "hub", cwd="/h", session_id="s-hub", kind="hub", **OWNER)
        for name in ("hub-dev", "agent-dev"):
            self.ev("session.requested", name, cwd="/s", session_id=f"s-{name}", role="agent", **CORE)
        self.ev("agents.system", None, names=["hub-dev", "agent-dev"], trainer="agent-dev", **CORE)
        for name in ("hub", "hub-dev", "agent-dev"):
            self.ev("session.started", name)

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, _, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 1000 + self.seq, "type": type, "entity": entity, "data": data})
        self.assertIsNone(why, (type, entity))

    def snap(self):
        r = views.Reader()
        r.state = self.st
        return r.snapshot(now=1000 + self.seq)

    def mine(self, name):
        self.ev("session.requested", name, cwd="/m", session_id=f"s-{name}", **OWNER)
        self.ev("session.started", name)

    def test_the_system_agents_stand_in_the_list_from_the_start_and_leave_it_calm(self):
        for _ in range(2):   # before their first work and after it
            snap = self.snap()
            rows = {s["name"]: s for s in snap["sessions"]}
            self.assertEqual(sorted(rows), ["agent-dev", "hub", "hub-dev"])
            self.assertFalse([n for n, s in rows.items() if "tucked" in s], "a page of before hid the rows with this field")
            self.assertTrue(snap.get("calm_list"))
            self.ev("message.received", None, to="hub-dev", text="make the page green", **OWNER)
            self.ev("turn.started", "hub-dev", marker=f"m{self.seq}")

    def test_the_list_is_calm_until_a_second_row_of_the_owners(self):
        self.assertTrue(self.snap().get("calm_list"))
        self.mine("disk")
        self.assertTrue(self.snap().get("calm_list"))
        self.mine("downloads")
        self.assertNotIn("calm_list", self.snap())
        self.st["sessions"]["disk"]["state"] = "removed"   # and it does not come back with one row fewer
        self.assertNotIn("calm_list", self.snap())

    def test_the_matters_the_person_continues_are_one_choice_of_theirs(self):
        self.st["resume"] = {"run": 1, "state": "answered", "deals": [{"state": "wait", "name": n} for n in ("maps", "shop-site")]}
        for n, name in enumerate(("maps", "shop-site")):
            self.ev("session.requested", name, cwd="/m", session_id=f"s-{name}", resume_deal={"run": 1, "n": n}, **OWNER)
            self.ev("session.started", name)
        self.assertTrue(self.snap().get("calm_list"))
        self.mine("disk")
        self.assertTrue(self.snap().get("calm_list"), "their first own row")
        self.mine("downloads")
        self.assertNotIn("calm_list", self.snap())

    def test_a_session_taken_back_before_it_started_is_no_row(self):
        self.ev("session.requested", "disk", cwd="/m", session_id="s-d", **OWNER)
        self.st["sessions"]["disk"]["state"] = "removed"
        self.mine("downloads")
        self.assertTrue(self.snap().get("calm_list"))


class Descriptions(unittest.TestCase):
    """The agents are made before a page has told the language: their stock descriptions were English in a list of another."""

    def test_a_stock_description_is_said_in_the_hubs_language_and_ones_own_stays(self):
        st = reducer.empty()
        for n, (name, about) in enumerate((("hub-dev", i18n.tr("en", dev.ABOUT)), ("agent-dev", i18n.tr("en", agent.ABOUT)), ("maps", i18n.tr("en", dev.ABOUT)))):
            st, _, why = reducer.reduce(st, {"seq": n + 1, "ts": 1000, "type": "session.requested", "entity": name,
                                             "data": {"cwd": "/s", "session_id": f"s-{name}", "role": "agent", "about": about, **CORE}})
            self.assertIsNone(why)
        st["system"] = ["hub-dev", "agent-dev"]
        r = views.Reader()
        r.state = st
        self.addCleanup(i18n.use, i18n.current())
        i18n.use("de")
        said = {s["name"]: s["about"] for s in r.snapshot(now=1001)["sessions"]}
        self.assertEqual(said, {"hub-dev": i18n.tr("de", dev.ABOUT), "agent-dev": i18n.tr("de", agent.ABOUT), "maps": i18n.tr("en", dev.ABOUT)})
        self.assertNotEqual(said["agent-dev"], i18n.tr("en", agent.ABOUT))
        st["sessions"]["hub-dev"]["about"] = "Bakes tiles"
        self.assertEqual({s["name"]: s["about"] for s in r.snapshot(now=1002)["sessions"]}["hub-dev"], "Bakes tiles")


class AnEarlierHub(List):
    born = False

    def test_no_field_at_all(self):
        self.mine("disk")
        self.assertNotIn("calm_list", self.snap())


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([loader.loadTestsFromTestCase(List), loader.loadTestsFromTestCase(Descriptions), AnEarlierHub("test_no_field_at_all")])


if __name__ == "__main__":
    unittest.main()
