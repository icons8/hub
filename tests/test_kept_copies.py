"""A removed executor's working copy that the cleanup kept (a successor works in it, uncommitted work) is looked at
again later and goes once it is no longer needed: the keep is not final (session.worktree_removed ok false)."""
import tests  # noqa: F401 — do not see the machine's settings
import os
import tempfile
import types
import unittest
from unittest import mock

from core import executors

CLI = {"channel": "cli", "owner": True}
HOUR = 3600


class KeptCopies(unittest.TestCase):
    def setUp(self):
        from core.daemon import Hub
        self.tmp = tempfile.mkdtemp(prefix="keptcopy-")
        self.clock = [100000.0]
        self.h = Hub(os.path.join(self.tmp, "state"), types.SimpleNamespace(), clock=lambda: self.clock[0],
                     mono=lambda: self.clock[0])
        self.h.execute = lambda a: None
        self.wt = {"path": os.path.join(self.tmp, "copy"), "branch": "task/x", "repo": self.tmp}
        os.makedirs(self.wt["path"])
        self.h.record("session.requested", "hub", {"cwd": self.tmp, "session_id": "s-hub", "kind": "hub", **CLI})
        self.h.record("session.requested", "x", {"cwd": self.wt["path"], "session_id": "s-x", "worktree": self.wt,
                                                 "executor": True, **CLI})
        self.h.record("session.started", "x", {})
        self.calls = []

    def remove(self):
        self.h.record("session.remove_requested", "x", CLI)
        self.assertEqual(self.h.state["sessions"]["x"]["state"], "removed")

    def tick(self, answers):
        def remove(info):
            self.calls.append(self.clock[0])
            return answers.pop(0)
        with mock.patch("hosts.worktree.remove", remove):
            self.h.clean_worktrees()
            if self.h.cleaner:
                self.h.cleaner.join(5)
            self.h.clean_worktrees()

    def wt_now(self):
        return self.h.state["sessions"]["x"]["worktree"]

    def kept_notes(self):
        return [m for m in self.h.state["messages"].values() if "is kept" in (m.get("text") or "")]

    def test_a_copy_kept_for_a_here_successor_goes_after_the_successor_leaves(self):
        self.h.record("session.requested", "y", {"cwd": self.wt["path"], "session_id": "s-y", "executor": True, **CLI})
        self.h.record("session.started", "y", {})
        self.remove()
        self.tick([])
        self.assertFalse(self.wt_now().get("cleaned"))   # kept, not done with
        self.assertIn("y works in the copy", self.wt_now()["cleanup"])
        self.assertEqual(len(self.kept_notes()), 1)
        self.h.record("session.stop_requested", "y", CLI)
        self.h.record("session.remove_requested", "y", CLI)
        self.clock[0] += HOUR - 10
        self.tick([])
        self.assertEqual(self.calls, [])   # not within the hour
        self.clock[0] += 20
        self.tick([(True, "copy and branch removed")])
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(self.wt_now()["cleaned"])
        self.assertNotIn("kept", self.wt_now())
        self.assertEqual(self.wt_now()["cleanup"], "copy and branch removed")
        self.assertEqual(executors.worktrees_to_clean(self.h.state, self.clock[0] + 10 * HOUR), [])

    def test_a_dirty_copy_that_became_clean_goes_on_a_later_look(self):
        self.remove()
        self.tick([(False, "uncommitted changes — kept")])
        self.assertEqual(len(self.calls), 1)
        self.assertFalse(self.wt_now().get("cleaned"))
        self.clock[0] += HOUR + 1
        self.tick([(True, "copy and branch removed")])
        self.assertEqual(len(self.calls), 2)
        self.assertTrue(self.wt_now()["cleaned"])
        self.assertEqual(len(self.kept_notes()), 1)

    def test_a_copy_still_dirty_stays_is_looked_at_no_more_than_hourly_and_the_hub_hears_once(self):
        self.remove()
        for _ in range(30):   # every tick for 15 minutes: one look
            self.tick([(False, "uncommitted changes — kept")])
            self.clock[0] += 30
        self.assertEqual(len(self.calls), 1)
        self.clock[0] = self.calls[0] + HOUR + 1
        self.tick([(False, "uncommitted changes — kept")])
        self.assertEqual(len(self.calls), 2)
        # kept again: the next look waits longer (twice the hour), capped at a day
        self.clock[0] += HOUR + 1
        self.tick([(False, "uncommitted changes — kept")])
        self.assertEqual(len(self.calls), 2)
        self.clock[0] += HOUR
        self.tick([(False, "uncommitted changes — kept")])
        self.assertEqual(len(self.calls), 3)
        self.assertFalse(self.wt_now().get("cleaned"))
        self.assertTrue(os.path.isdir(self.wt["path"]))
        self.assertEqual(len(self.kept_notes()), 1)   # the hub is told once, not on every look
        for _ in range(10):   # a copy kept for good: at most a look a day
            self.clock[0] = self.calls[-1] + 24 * HOUR - 10
            self.tick([(False, "uncommitted changes — kept")])
            self.clock[0] += 11
            self.tick([(False, "uncommitted changes — kept")])
        self.assertEqual(len(self.calls), 13)
        self.assertEqual(self.calls[-1] - self.calls[-2], 24 * HOUR + 1)

    def test_a_copy_an_older_core_marked_cleaned_while_kept_is_looked_at_again(self):
        # an older core set cleaned on a kept copy too: the snapshot holds cleaned with the reason, the folder is on disk
        self.remove()
        self.wt_now().update(cleaned=True, cleanup="uncommitted changes — kept")
        gone = os.path.join(self.tmp, "gone")
        self.h.record("session.requested", "z", {"cwd": gone, "session_id": "s-z", "executor": True, **CLI,
                                                 "worktree": {"path": gone, "branch": "task/z", "repo": self.tmp}})
        self.h.record("session.started", "z", {})
        self.h.record("session.remove_requested", "z", CLI)
        self.assertEqual(self.h.state["sessions"]["z"]["state"], "removed")
        self.h.state["sessions"]["z"]["worktree"].update(cleaned=True, cleanup="copy and branch removed")
        self.tick([])
        self.assertEqual(self.calls, [])
        self.assertEqual(self.kept_notes(), [])   # the hub heard of it back then
        self.assertTrue(self.h.state["sessions"]["z"]["worktree"]["cleaned"])   # removed back then: not touched
        self.assertNotIn("kept", self.h.state["sessions"]["z"]["worktree"])
        self.clock[0] += HOUR + 1
        self.tick([(True, "copy and branch removed")])
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(self.wt_now()["cleaned"])
        self.assertEqual(self.kept_notes(), [])

    def test_a_cleaned_copy_without_a_repo_is_not_looked_at_again(self):
        # hosts/worktree.remove answers "already gone" without a repo: a look again would come back on every start
        self.remove()
        self.wt_now().update(cleaned=True, cleanup="copy and branch removed")
        self.wt_now().pop("repo")
        self.tick([])
        self.clock[0] += HOUR + 1
        self.tick([])
        self.assertEqual(self.calls, [])
        self.assertTrue(self.wt_now()["cleaned"])
        self.assertNotIn("kept", self.wt_now())

    def test_a_kept_result_of_an_old_journal_replays_into_a_look_again(self):
        self.remove()
        self.h.record("session.worktree_removed", "x", {"ok": False, "why": "uncommitted changes — kept"})
        self.assertFalse(self.wt_now().get("cleaned"))
        self.assertEqual(self.wt_now()["kept"]["at"], self.clock[0])
        self.assertEqual(executors.worktrees_to_clean(self.h.state, self.clock[0] + 60), [])
        self.assertEqual([s["name"] for s in executors.worktrees_to_clean(self.h.state, self.clock[0] + HOUR)], ["x"])


if __name__ == "__main__":
    unittest.main()
