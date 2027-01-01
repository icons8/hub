"""`hub session wake <executor>` while a wake of it waits in the queue already: the refusal says why that one waits, and
whether the new one would go at once and what a cancel drops (core/wakewait.py)."""
import tests  # noqa: F401 — hide the machine's settings
import unittest
from unittest import mock

from core import coretext, executors, wakewait
from tests import test_economy
from tests.test_minihub import by


class InTheQueue(test_economy.Core):
    """The case: an executor that handed in had a job of its own set; it fired under the limit economy and its wake took a
    place in the queue, silently. The raiser's wakes on the owner's task were refused for two hours with "already in the
    queue — wait or cancel", though after a cancel the same wake went at once."""
    asleep = test_economy.Rework.asleep

    def wake(self, sub, text="finish the test"):
        return self.ev("message.received", None, to="notes-ci", text=text, wake=True, about=sub["id"], **by("notes"))

    def job_waits(self, live):
        """notes-ci sleeps with its task handed in; its own job fired while notes was on another turn: no room."""
        sub, _ = self.asleep(live=live)
        self.mode("economy")
        self.assertIsNone(self.ev("schedule.set", "tick", kind="every", every=3600, start=1000, session="notes-ci",
                                  prompt="start the long run", **by("notes-ci")))
        self.assertIsNone(self.ev("schedule.due", "tick", slot=1001, **test_economy.CORE))
        self.assertEqual(self.st["runs"]["notes-ci"]["wake"]["schedule"], "tick")
        return sub

    def test_the_owners_task_behind_a_job_of_the_executor_is_told_to_go_at_once(self):
        sub = self.job_waits(live=True)
        why = self.wake(sub)
        self.assertIn("already in the queue", why)
        self.assertIn("limit economy", why)                       # why it waits
        self.assertIn("goes at once", why)
        self.assertIn("schedule tick", why)                       # what a cancel drops: the job's firing, which
        self.assertIn("start the long run", why)                  # the raiser has not seen
        self.assertIsNone(self.ev("task.run_cancelled", "notes-ci", **by("notes")))
        mark = self.seq
        self.assertIsNone(self.wake(sub))                         # and so it does
        self.assertNotIn("notes-ci", self.st.get("runs") or {})
        self.assertEqual([m["text"] for m in self.to("notes-ci", mark)], ["finish the test"])

    def test_a_task_of_nobodys_word_hears_the_reason_and_no_promise(self):
        sub, _ = self.asleep()
        self.mode("economy")
        self.assertIsNone(self.wake(sub))
        why = self.wake(sub, "one more thing")
        self.assertIn("limit economy", why)
        self.assertNotIn("goes at once", why)
        self.assertEqual(self.st["runs"]["notes-ci"]["wake"]["text"], "finish the test")   # the queued one is as it was

    def test_a_wake_about_to_go_by_itself_is_not_told_to_be_cancelled(self):
        # review: between the room and the daemon's tick a cancel would lose a text that is about to be delivered
        sub, _ = self.asleep()
        self.mode("economy")
        self.assertIsNone(self.wake(sub))
        self.st["budget"]["mode"] = "normal"                      # the reason kept with the request is the old one
        self.assertIn("limit economy", self.st["runs"]["notes-ci"]["why"])
        why = self.wake(sub, "one more thing")
        self.assertIn("it will come up by itself", why)
        self.assertNotIn("limit economy", why)
        self.assertNotIn("goes at once", why)

    def test_room_that_an_earlier_request_takes_is_not_promised(self):
        # review: one place came free, an older request of the same raiser goes first
        sub, _ = self.asleep()
        self.mode("economy")
        self.assertIsNone(self.run_task("notes-first"))           # the older one in the queue
        self.assertIsNone(self.wake(sub))
        self.st["budget"]["mode"] = "normal"
        with mock.patch.object(executors, "LIMIT_OTHER", 1), mock.patch("core.minihub.limit", lambda *a: 1):
            self.assertEqual(executors.promotable(self.st, self.events[-1]["ts"]), ["notes-first"])
            self.assertNotIn("come up by itself", self.wake(sub, "one more thing"))

    def test_a_long_text_is_shown_cut(self):
        sub = self.job_waits(live=True)
        self.st["runs"]["notes-ci"]["wake"].update(text="x" * 5000, l10n=None)
        why = self.wake(sub)
        self.assertIn("x" * wakewait.SHOWN + "…", why)
        self.assertNotIn("x" * (wakewait.SHOWN + 1), why)

    def test_the_reason_keeps_its_marks_for_the_owners_language(self):
        sub = self.job_waits(live=True)
        keys = [m[2] for m in coretext.marks(self.wake(sub))]
        self.assertEqual(keys, ["core.reducer.wake_queued", "core.wakewait.why", "core.wakewait.free"])


if __name__ == "__main__":
    unittest.main()
