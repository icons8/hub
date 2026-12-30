"""The list of a hub born with the new first run (core/calmlist.py): the system agents have no row until the owner's words
give them work, and the buttons that arrange rows wait for a second row of the owner's own. A person who had just installed
the hub saw three rows they had not made and buttons to group them. An earlier hub's snapshot has none of the fields."""
import tests  # noqa: F401 — hide the machine's settings
import unittest

from core import reducer, views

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

    def tucked(self):
        return [s["name"] for s in self.snap()["sessions"] if s.get("tucked")]

    def mine(self, name):
        self.ev("session.requested", name, cwd="/m", session_id=f"s-{name}", **OWNER)
        self.ev("session.started", name)

    def test_the_system_agents_have_no_row_until_the_owners_words_reach_them(self):
        self.assertEqual(sorted(self.tucked()), ["agent-dev", "hub-dev"])
        self.ev("message.received", None, to="hub-dev", text="make the page green", **OWNER)
        self.ev("turn.started", "hub-dev", marker=f"m{self.seq}")
        self.assertEqual(self.tucked(), ["agent-dev"])
        self.ev("turn.result", "hub-dev", text="done")
        self.ev("turn.stopped", "hub-dev")
        self.ev("turn.started", "hub-dev", marker=None, prompt_head="its own job")   # and for good
        self.assertEqual(self.tucked(), ["agent-dev"])

    def test_a_task_the_hub_passes_on_from_the_owners_words_counts_too(self):
        self.ev("message.received", None, to="hub", text="make the page green", **OWNER)
        word = f"m{self.seq}"
        self.ev("turn.started", "hub", marker=word)
        self.ev("delegation.created", None, session="hub-dev", context="green", **{"for": word}, channel="session", owner=False, sender="hub")
        self.ev("turn.started", "hub-dev", marker=f"m{self.seq}")
        self.assertEqual(self.tucked(), ["agent-dev"])

    def test_their_own_job_is_no_work_of_the_owners(self):
        self.ev("turn.started", "agent-dev", marker=None, prompt_head="the audit")
        self.assertEqual(sorted(self.tucked()), ["agent-dev", "hub-dev"])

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


class AnEarlierHub(List):
    born = False

    def test_no_field_at_all(self):
        self.mine("disk")
        snap = self.snap()
        self.assertNotIn("calm_list", snap)
        self.assertFalse([s for s in snap["sessions"] if "tucked" in s])


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([loader.loadTestsFromTestCase(List), AnEarlierHub("test_no_field_at_all")])


if __name__ == "__main__":
    unittest.main()
