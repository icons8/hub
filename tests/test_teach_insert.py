"""The line that offers a direction (core/teach.py) beside what a turn did not read (core/insertback.py) and what a session
hook refused (core/hookorder.py): a letter back in its queue is work on its way, a refusal is no result."""
import tests  # noqa: F401 - keep the machine's settings out
import unittest

from core import teach
from tests.test_first_run import CORE, OWNER
from tests.test_teach import SHOP, Base

REFUSED = "UserPromptSubmit operation blocked by hook:\n[/x/hook.py]: a secret"


class Beside(Base):
    MARKS = {"insert_back": 1, "host": "stream"}

    def start(self, **more):
        super().start(**{**self.MARKS, **more})

    def refuse(self, name, mid=None):
        """A hook refuses the prompt mid (Hub.collect: the start first, then the refusal); no Stop follows."""
        self.ev("turn.started", name, marker=mid)
        self.ev("turn.result", name, text=REFUSED, turns=0)

    def state(self, mid):
        return self.st["messages"][mid]["state"]


class LetterBack(Beside):
    def setUp(self):
        super().setUp()
        self.back()                       # the case: "delivery" answered, they came back to the folder
        self.assertIsNotNone(self.due())
        self.ev("turn.started", "catalog", marker=None)
        self.mid = f"m{self.ev('message.received', to='catalog', text='And the filter?', now=True, **OWNER)}"
        self.assertEqual(self.state(self.mid), "delivered")

    def test_a_letter_back_in_the_queue_is_work(self):
        self.ev("session.exited", "catalog", code=None, why="crash")
        self.assertEqual(self.state(self.mid), "queued")
        # by the letter alone, whatever the core does with the process
        self.st["sessions"]["catalog"]["state"] = "exited"
        self.assertIsNone(self.due())
        self.st["messages"][self.mid]["state"] = "delivered"
        self.assertIsNotNone(self.due())

    def test_nor_is_the_line_offered_until_it_is_read_and_answered(self):
        self.ev("session.exited", "catalog", code=None, why="crash")
        self.ev("session.started", "catalog", source="resume")
        self.assertIsNone(self.due())
        self.ev("turn.started", "catalog", marker=self.mid)
        self.assertIsNone(self.due())

    def test_over_a_restart_of_the_hub(self):
        self.start()                      # busy by the state of before, its process is gone
        self.assertIsNone(self.due())
        self.ev("session.exited", "catalog", code=None, why="reconcile")
        self.assertEqual(self.state(self.mid), "queued")
        self.assertIsNone(self.due())

    def test_one_the_host_could_not_type(self):
        self.ev("host.error", "catalog", do="type", message=self.mid, attempt=self.st["messages"][self.mid]["attempt"], error="no process")
        self.assertEqual(self.state(self.mid), "queued")
        self.assertIsNone(self.due())


class Refused(Beside):
    def test_a_refused_task_of_the_page_is_no_result(self):
        self.matter("catalog")
        self.later()
        self.disk("delivery", cwd=SHOP)
        mid = self.queued("delivery")[0]
        self.ev("session.started", "delivery", source="startup")
        self.ev("host.done", "delivery", do="type", message=mid, attempt=1, result="sent")
        self.refuse("delivery", mid)
        self.assertEqual(self.state(mid), "failed")
        self.assertIsNone(self.due())
        self.assertNotIn("case", teach.record(self.st))

    def test_a_refused_word_to_the_helper_after_its_answer(self):
        self.back()
        self.assertIsNotNone(self.due())
        seq = self.write("delivery", answer=None)
        self.refuse("delivery", f"m{seq}")
        self.assertIsNone(self.due())

    def test_a_result_the_hub_was_refused_is_not_told(self):
        """The hub's own hook refuses the note with what its executor brought: nothing was told, no line under old words."""
        for name in ("catalog", "delivery"):
            self.executor(name, tell=name == "catalog")
            self.later() if name == "catalog" else None
        self.assertNotIn("case", teach.record(self.st))
        self.assertIsNone(self.due())

    def executor(self, name, tell):
        first = self.ev("message.received", to="hub", text="Make a page", **OWNER)
        self.ev("turn.started", "hub", marker=f"m{first}")
        self.ev("task.run_requested", name, task="Make a page", repo=SHOP, channel="session", sender="hub", owner=False)
        self.ev("turn.result", "hub", text="On it")
        self.ev("turn.stopped", "hub")
        self.ev("session.requested", name, session_id=f"s-{name}", cwd=f"{SHOP}/.claude/worktrees/{name}", executor=True, raised_by="hub",
                worktree={"path": f"{SHOP}/.claude/worktrees/{name}", "repo": SHOP, "commits": True}, **CORE)
        self.ev("delegation.created", None, session=name, for_session="hub", context="Make a page", **CORE)
        self.turn(name, "The page is there", self.queued(name)[0])
        note = [m["id"] for m in self.st["messages"].values() if m["session"] == "hub" and m["state"] in ("queued", "typing")][0]
        if tell:
            return self.turn("hub", "Done: the page is there", note)
        self.ev("host.done", "hub", do="type", message=note, attempt=1, result="sent")
        self.refuse("hub", note)
        self.assertEqual(self.state(note), "failed")


if __name__ == "__main__":
    unittest.main()
