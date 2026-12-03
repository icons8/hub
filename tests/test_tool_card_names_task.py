"""A risky tool asked at a task's start (`hub task run --tools`) waits for the owner. Its card said only "at the start
of the task" — the owner could not tell what it was for; now it carries the task the executor was raised for."""
import tests  # noqa: F401 — keep the machine's settings out
import unittest

from core import executors, owner, reducer
from tests.test_executors import OWNER, by

CATALOG = {"mail": {"kind": "mcp", "risk": ["owner-data"]}}
QID = "q:teams-ask:tool:mail"


class ToolCardNamesTask(unittest.TestCase):
    def setUp(self):
        self.st, self.seq, self.actions = reducer.empty(), 0, []
        self.ev("session.requested", "hub", cwd="/h", session_id="s-hub", kind="hub", **OWNER)
        self.ev("session.requested", "other", cwd="/o", session_id="s-o", role="agent", **OWNER)
        self.ev("session.started", "other")
        self.ev("catalog.loaded", tools=CATALOG)
        self.ev("session.started", "hub")

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 1000 + self.seq, "type": type,
                                                      "entity": entity, "data": data})
        self.actions += acts
        return why

    def raise_it(self, task="read the client's letter\nand answer it"):
        self.assertIsNone(self.ev("task.run_requested", "teams-ask", task=task, tools=["mail"], **by("hub")))
        for type, entity, data in executors.events_for(self.st, "teams-ask", self.st["runs"]["teams-ask"], cwd="/sb",
                                                       worktree=None, repo_tools=()):
            self.assertIsNone(self.ev(type, entity, **data), (type, data))
        self.ev("session.started", "teams-ask")
        return self.st["sessions"]["teams-ask"]

    def test_the_request_names_the_task_it_is_for(self):
        (req,) = self.raise_it()["requests"]
        self.assertEqual(req["state"], "needs-owner")
        self.assertEqual(req["why"], "read the client's letter and answer it")
        (text,) = [q[3] for q in owner.questions(self.st) if q[0] == QID]
        self.assertIn("read the client's letter", text)

    def test_a_long_task_is_cut(self):
        (req,) = self.raise_it(task="word " * 200)["requests"]
        self.assertLessEqual(len(req["why"]), 200)
        self.assertTrue(req["why"].startswith("word word"))


if __name__ == "__main__":
    unittest.main()
