"""A removed executor's working copy that the cleanup kept (a successor works in it, uncommitted work) is looked at
again later and goes once it is no longer needed: the keep is not final (session.worktree_removed ok false)."""
import tests  # noqa: F401 — do not see the machine's settings
import contextlib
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
        self.cwds = set()   # the processes' working folders (worktree.cwd_folders), none by default

    def remove(self):
        self.h.record("session.remove_requested", "x", CLI)
        self.assertEqual(self.h.state["sessions"]["x"]["state"], "removed")

    def tick(self, answers):
        def remove(info):
            self.calls.append(self.clock[0])
            return answers.pop(0)
        with mock.patch("hosts.worktree.remove", remove), \
                mock.patch("hosts.worktree.cwd_folders", lambda: self.cwds):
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

    def test_a_program_standing_in_a_kept_copy_keeps_it_for_another_look_without_a_new_note(self):
        self.remove()
        self.tick([(False, "uncommitted changes — kept")])
        self.assertEqual(len(self.calls), 1)
        for inside in (os.path.join(self.wt["path"], "sub", "dir"), self.wt["path"]):   # a shell, a nohup build
            self.cwds = {inside}
            self.clock[0] = self.wt_now()["kept"]["at"] + 24 * HOUR + 1
            self.tick([(True, "copy and branch removed")])
            self.assertEqual(len(self.calls), 1)   # git is not asked
            self.assertFalse(self.wt_now().get("cleaned"))
            self.assertTrue(os.path.isdir(self.wt["path"]))
            self.assertEqual(self.wt_now()["kept"]["at"], self.clock[0])   # looked at: the next one is on the schedule
            self.assertIn("a program works in", self.wt_now()["cleanup"])
        self.assertEqual(len(self.kept_notes()), 1)   # the hub heard of it once
        self.assertEqual(self.wt_now()["kept"]["tries"], 3)
        self.assertEqual(executors.worktrees_to_clean(self.h.state, self.clock[0] + 60), [])

    def test_a_kept_copy_stays_while_the_processes_folders_are_unknown(self):
        self.remove()
        self.tick([(False, "uncommitted changes — kept")])
        self.cwds = None   # no lsof, or it failed
        self.clock[0] += HOUR + 1
        self.tick([(True, "copy and branch removed")])
        self.assertEqual(len(self.calls), 1)
        self.assertFalse(self.wt_now().get("cleaned"))
        self.assertIn("cannot tell whether a program works", self.wt_now()["cleanup"])
        self.assertEqual(len(self.kept_notes()), 1)

    def test_a_kept_copy_whose_folder_is_gone_is_cleaned_while_the_processes_folders_are_unknown(self):
        self.remove()
        self.tick([(False, "uncommitted changes — kept")])
        os.rmdir(self.wt["path"])   # deleted by hand: no program can stand in it
        self.cwds = None
        self.clock[0] += HOUR + 1
        self.tick([(True, "already gone")])
        self.assertEqual(len(self.calls), 2)
        self.assertTrue(self.wt_now()["cleaned"])

    def test_the_processes_folders_are_asked_before_the_repos_lock_is_taken(self):
        self.remove()
        self.tick([(False, "uncommitted changes — kept")])
        self.clock[0] += HOUR + 1
        held, seen = [], []
        real = self.h.cleaner

        @contextlib.contextmanager
        def lock(*a, **kw):
            held.append(1)
            try:
                yield
            finally:
                held.pop()

        def folders():
            seen.append(bool(held))   # whether the lock is held while lsof runs
            return set()
        with mock.patch("hosts.worktree.repo_lock", lock), mock.patch("hosts.worktree.cwd_folders", folders), \
                mock.patch("hosts.worktree.remove", lambda info: (True, "copy and branch removed")):
            self.h.clean_worktrees()
            self.h.cleaner.join(5)
            self.h.clean_worktrees()
        self.assertIsNot(self.h.cleaner, real)
        self.assertEqual(seen, [False])

    def test_a_kept_copy_goes_once_no_process_stands_in_it(self):
        self.remove()
        self.tick([(False, "uncommitted changes — kept")])
        self.cwds = {os.path.join(self.tmp, "copy-else"), self.tmp}   # a folder with the same prefix, the repo above
        self.clock[0] += HOUR + 1
        self.tick([(True, "copy and branch removed")])
        self.assertEqual(len(self.calls), 2)
        self.assertTrue(self.wt_now()["cleaned"])

    def test_a_copy_not_yet_kept_does_not_ask_for_the_processes_folders(self):
        self.remove()
        asked = []
        self.cwds = None
        with mock.patch("hosts.worktree.cwd_folders", lambda: asked.append(1)):
            with mock.patch("hosts.worktree.remove", lambda info: (True, "copy and branch removed")):
                self.h.clean_worktrees()
                self.h.cleaner.join(5)
                self.h.clean_worktrees()
        self.assertEqual(asked, [])
        self.assertTrue(self.wt_now()["cleaned"])

    def test_the_migration_names_its_own_reason_not_the_old_cleanup_text(self):
        self.remove()
        self.wt_now().update(cleaned=True, cleanup="copy and branch removed")
        self.tick([])
        self.assertFalse(self.wt_now().get("cleaned"))
        self.assertIn("kept by an earlier version", self.wt_now()["cleanup"])
        self.assertNotIn("removed", self.wt_now()["cleanup"])
        self.assertEqual(self.kept_notes(), [])

    def test_the_migration_skips_a_copy_whose_repo_folder_is_gone(self):
        # hosts/worktree.remove would answer "not a copy" for it once a day for good
        self.remove()
        self.wt_now().update(cleaned=True, cleanup="uncommitted changes — kept")
        self.wt_now()["repo"] = os.path.join(self.tmp, "no-such-repo")
        self.tick([])
        self.clock[0] += HOUR + 1
        self.tick([])
        self.assertEqual(self.calls, [])
        self.assertTrue(self.wt_now()["cleaned"])
        self.assertNotIn("kept", self.wt_now())


if __name__ == "__main__":
    unittest.main()
