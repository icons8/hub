"""An executor on an existing branch (`hub task run … --branch <branch>`) and in a ready copy (`--repo W --here`) —
mini-hubs, slice 3. The daemon on a real git: which copy, which branch, who was switched, what cleanup leaves alone."""
import tests  # noqa: F401 — do not see the machine's settings
import os
import subprocess
import tempfile
import types
import unittest
from unittest import mock

import platforms
from core import executors, minihub
from core.daemon import Hub
from hosts import worktree
from tests.test_modapi_prompt import Base

OWNER = {"channel": "cli", "owner": True}


def git(cwd, *a):
    return subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True,
                          capture_output=True, text=True).stdout.strip()


def repo(tmp, name="repo"):
    path = os.path.join(tmp, name)
    git(tmp, "init", "-q", "-b", "main", path)
    with open(os.path.join(path, "a.txt"), "w") as f:
        f.write("a\n")
    git(path, "add", "a.txt")
    git(path, "commit", "-q", "-m", "init")
    git(path, "branch", "feat/x")
    return path


class Folders(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="exfold-"))
        self.repo = repo(self.tmp)
        self.h = Hub(os.path.join(self.tmp, "state"), types.SimpleNamespace())
        self.h.execute = lambda a: None
        rec = self.h.record
        rec("session.requested", "hub", {"cwd": "/h", "session_id": "s-h", "kind": "hub", **OWNER})
        rec("owner.settings", None, {"parallel": 3, "channel": "core"})
        rec("session.requested", "maps", {"cwd": self.repo, "session_id": "s-m", "role": "agent", **OWNER})
        rec("session.started", "maps", {})
        rec("session.folder", "maps", {"channel": "core", "git": "ok", "dirty": 0}, src="core")

    def raise_(self, name, **extra):
        self.h.record("task.run_requested", name, {"task": "do it", "channel": "session", "owner": False,
                                                   "sender": "maps", **extra})
        self.assertIn(name, self.h.state.get("runs") or {}, self.h.state)
        self.h.run_tasks()
        return self.h.state["sessions"].get(name)

    def clean(self):
        """Copy cleanup as two ticks: git runs in the background (core/daemon.clean_worktrees), the next tick writes the result."""
        self.h.clean_worktrees()
        if self.h.cleaner:
            self.h.cleaner.join(30)
        self.h.clean_worktrees()

    def failed(self, name):
        """The reason a start was refused — as a line to whoever started it (task.run_failed)."""
        self.assertNotIn(name, self.h.state["sessions"])
        texts = [m["text"] for m in self.h.state["messages"].values() if m["session"] == "maps"
                 and f"Could not raise executor {name}" in m["text"]]
        self.assertEqual(len(texts), 1, texts)
        return texts[0]

    # --branch
    def test_branch_gives_a_copy_on_that_branch_and_no_new_task_branch(self):
        x = self.raise_("maps-x", branch="feat/x")
        self.assertEqual(git(x["cwd"], "branch", "--show-current"), "feat/x")
        self.assertNotIn("task/maps-x", git(self.repo, "branch", "--list"))
        self.assertTrue(x["worktree"]["keep_branch"])
        (d,) = [d for d in self.h.state["delegations"].values() if d["session"] == "maps-x"]
        self.assertIn("on the existing branch feat/x", d["context"])

    def test_branch_open_in_the_clean_minihub_folder_switches_it_to_the_main_branch(self):
        git(self.repo, "switch", "-q", "feat/x")
        x = self.raise_("maps-x", branch="feat/x")
        self.assertEqual(git(self.repo, "branch", "--show-current"), "main")
        self.assertEqual(git(x["cwd"], "branch", "--show-current"), "feat/x")

    def critic_of_maps(self, state):
        """critic-maps the core raised in the mini-hub's folder (core/criticroute.py: cwd — the asker's folder)."""
        self.h.record("session.requested", "critic-maps", {"cwd": self.repo, "session_id": "s-c", "critic": True,
                                                            "raised_by": "maps", "critic_dirs": [self.repo],
                                                            "channel": "core"})
        self.assertTrue(self.h.state["sessions"]["critic-maps"]["critic"])
        self.h.state["sessions"]["critic-maps"]["state"] = state

    def test_branch_open_in_the_minihub_folder_is_switched_past_its_sleeping_critic_not_under_a_reading_one(self):
        """(live hub, 08.12; review) The critic only read the folder: asleep, it does not hold the branch there; still
        reading, the folder is not switched under it."""
        git(self.repo, "switch", "-q", "feat/x")
        self.critic_of_maps("busy")
        self.raise_("maps-x", branch="feat/x")
        self.assertIn("critic-maps share it too", self.failed("maps-x"))
        self.assertEqual(git(self.repo, "branch", "--show-current"), "feat/x")
        self.h.state["sessions"]["critic-maps"]["state"] = "parked"
        x = self.raise_("maps-y", branch="feat/x")
        self.assertEqual(git(self.repo, "branch", "--show-current"), "main")
        self.assertEqual(git(x["cwd"], "branch", "--show-current"), "feat/x")

    def test_branch_open_in_a_dirty_minihub_folder_is_refused_and_the_folder_stays(self):
        git(self.repo, "switch", "-q", "feat/x")
        with open(os.path.join(self.repo, "a.txt"), "a") as f:
            f.write("started\n")
        self.raise_("maps-x", branch="feat/x")
        self.assertIn("uncommitted changes", self.failed("maps-x"))
        self.assertEqual(git(self.repo, "branch", "--show-current"), "feat/x")

    def test_branch_open_at_another_executor_is_refused_with_its_name(self):
        self.raise_("maps-x", branch="feat/x")
        self.raise_("maps-y", branch="feat/x")
        self.assertIn("maps-x", self.failed("maps-y"))

    def test_a_branch_that_does_not_exist_is_refused(self):
        self.raise_("maps-x", branch="feat/nope")
        self.assertIn("feat/nope", self.failed("maps-x"))

    def test_removing_a_branch_executor_keeps_the_branch_even_when_merged(self):
        x = self.raise_("maps-x", branch="feat/x")
        self.assertEqual(x["worktree"]["branch"], "feat/x")
        ok, why = worktree.remove(x["worktree"])
        self.assertTrue(ok, why)
        self.assertFalse(os.path.exists(x["cwd"]))
        self.assertIn("feat/x", git(self.repo, "branch", "--list"))      # the branch is merged into main — still its own

    def test_branch_in_a_folder_without_git_is_refused_not_ignored(self):
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        self.raise_("maps-x", repo=plain, branch="feat/x")
        self.assertIn("is not git", self.failed("maps-x"))

    def test_the_reason_reads_in_the_owners_language_in_a_fold_of_the_journal(self):
        # the page and the CLI fold the journal themselves: the reason's marks ride in task.run_failed (reason_l10n), so
        # the Russian owner reads the core's reason in Russian, the session the English
        from core import coretext, i18n, journal, reducer
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        self.raise_("maps-x", repo=plain, branch="feat/x")
        st = reducer.replay(journal.read(os.path.join(self.h.state_dir, "journal.jsonl")))
        (m,) = [m for m in st["messages"].values() if m["session"] == "maps"
                and "Could not raise executor maps-x" in m["text"]]
        self.assertIn("is not git", m["text"])
        ru = coretext.shown(m, "ru")
        self.assertIn(i18n.tr("ru", "core.daemon.not_git", base=plain, branch="feat/x"), ru)
        self.assertNotIn("is not git", ru)

    def test_the_main_branch_is_refused_even_when_it_is_not_open_anywhere(self):
        git(self.repo, "switch", "-q", "feat/x")
        self.raise_("maps-x", branch="main")
        self.assertIn("main branch", self.failed("maps-x"))

    def test_a_minihub_in_a_linked_copy_is_told_plainly_when_main_is_open_elsewhere(self):
        linked = os.path.join(self.tmp, "linked")
        git(self.repo, "worktree", "add", "-q", linked, "feat/x")          # the main copy is on main
        self.h.record("session.cwd_set", "maps", {"cwd": linked, **OWNER})
        self.h.record("session.folder", "maps", {"channel": "core", "git": "ok", "dirty": 0}, src="core")
        self.raise_("maps-x", branch="feat/x")
        self.assertIn("switch it from feat/x yourself", self.failed("maps-x"))
        self.assertEqual(git(linked, "branch", "--show-current"), "feat/x")   # the folder as it was, not "no branch"

    def test_a_revived_branch_executor_keeps_the_branch_from_origin(self):
        clone = os.path.join(self.tmp, "clone")
        git(self.tmp, "clone", "-q", self.repo, clone)                     # feat/x exists only on origin
        cwd, info, err = worktree.prepare(clone, "maps-x", branch="feat/x")
        self.assertIsNone(err)
        git(clone, "worktree", "remove", "--force", "--force", info["path"])   # twice: the copy is locked
        git(clone, "branch", "-D", "feat/x")
        git(clone, "commit", "-q", "--allow-empty", "-m", "onward on main")   # HEAD moved ahead
        ok, why = worktree.restore(info)
        self.assertTrue(ok, why)
        self.assertEqual(git(info["path"], "rev-parse", "HEAD"), git(clone, "rev-parse", "origin/feat/x"))

    def test_a_switched_folder_is_named_when_the_copy_then_fails(self):
        from unittest import mock
        git(self.repo, "switch", "-q", "feat/x")
        with mock.patch("core.daemon.worktree.prepare", return_value=(None, None, "git worktree add: failure")):
            self.raise_("maps-x", branch="feat/x")
        self.assertIn("was switched from feat/x to main", self.failed("maps-x"))

    # --here
    def copy(self, name="copy"):
        """A ready copy not made by the core (like a dispatcher's script): its own branch."""
        w = os.path.join(self.tmp, name)
        git(self.repo, "worktree", "add", "-q", "-b", f"fix/{name}", w)
        return w

    def test_here_works_right_in_the_copy_without_a_nested_one_or_a_new_branch(self):
        w = self.copy()
        x = self.raise_("maps-x", repo=w, here=True)
        self.assertEqual(x["cwd"], w)
        self.assertTrue(x["here"])
        self.assertIsNone(x.get("worktree"))
        self.assertFalse(os.path.exists(os.path.join(w, ".claude")))
        self.assertNotIn("task/maps-x", git(self.repo, "branch", "--list"))
        self.assertEqual(git(w, "branch", "--show-current"), "fix/copy")

    def test_here_refuses_a_folder_that_is_not_the_root_of_a_copy(self):
        w = self.copy()
        os.makedirs(os.path.join(w, "sub"))
        self.raise_("maps-x", repo=os.path.join(w, "sub"), here=True)
        self.assertIn("is not the root", self.failed("maps-x"))
        self.raise_("maps-y", repo=os.path.join(self.tmp, "nope"), here=True)
        self.assertIn("there is no folder", self.failed("maps-y"))

    def test_here_refuses_a_copy_taken_by_a_live_session_under_another_path(self):
        # the same folder by another path (a link): compared by the folder on disk, not by the string
        w = self.copy()
        link = os.path.join(self.tmp, "link")
        platforms.current.link_dir(w, link)
        self.h.record("session.requested", "notes", {"cwd": link, "session_id": "s-n", **OWNER})
        self.raise_("maps-x", repo=w, here=True)
        self.assertIn("taken by notes", self.failed("maps-x"))

    def test_here_refuses_a_copy_where_a_session_works_in_a_subfolder(self):
        w = self.copy()
        os.makedirs(os.path.join(w, "app"))
        link = os.path.join(self.tmp, "link")                              # by the path text — not the same folder
        platforms.current.link_dir(w, link)
        self.h.record("session.requested", "notes", {"cwd": os.path.join(link, "app"), "session_id": "s-n", **OWNER})
        self.raise_("maps-x", repo=w, here=True)
        self.assertIn("taken by notes", self.failed("maps-x"))

    def test_here_refuses_the_raisers_own_folder_under_another_path(self):
        link = os.path.join(self.tmp, "link")
        platforms.current.link_dir(self.repo, link)
        self.raise_("maps-x", repo=link, here=True)
        self.assertIn("is your folder", self.failed("maps-x"))

    def test_cleaning_never_removes_a_here_copy(self):
        w = self.copy()
        self.assertEqual(self.raise_("maps-x", repo=w, here=True)["cwd"], w)
        rec = self.h.record
        rec("session.started", "maps-x", {})
        rec("session.stop_requested", "maps-x", OWNER)
        rec("session.remove_requested", "maps-x", OWNER)
        self.assertEqual(self.h.state["sessions"]["maps-x"]["state"], "removed")
        self.clean()
        self.assertTrue(os.path.isdir(w))
        self.assertIn("fix/copy", git(self.repo, "branch", "--list"))

    def test_an_executors_copy_handed_to_a_here_executor_is_not_removed_with_its_first_owner(self):
        # the copy of a finished executor was handed to a new one (--here): removing the first does not delete it while it is in use
        x = self.raise_("maps-x")
        rec = self.h.record
        rec("session.started", "maps-x", {})
        rec("session.stop_requested", "maps-x", OWNER)
        y = self.raise_("maps-y", repo=x["worktree"]["path"], here=True)
        self.assertEqual(y["cwd"], x["worktree"]["path"])
        rec("session.remove_requested", "maps-x", OWNER)
        self.clean()
        self.assertTrue(os.path.isdir(x["worktree"]["path"]))

    def test_a_removed_executors_copy_goes_once_its_critic_is_asleep(self):
        """(live hub, 08.12; review) critic-<x> the core raised in x's copy only reads it: it is not named as sharing the
        folder; still reading, the copy of a removed x waits for it with no «kept» fact (that one would keep the copy for
        good); asleep, it does not keep the copy."""
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        rec = self.h.record
        rec("session.started", "maps-x", {})
        rec("session.requested", "critic-maps-x", {"cwd": path, "session_id": "s-c", "critic": True,
                                                    "raised_by": "maps-x", "critic_dirs": [path], "channel": "core"})
        self.assertTrue(self.h.state["sessions"]["critic-maps-x"]["critic"])
        self.h.state["sessions"]["critic-maps-x"]["state"] = "busy"
        with open(os.path.join(path, "b.txt"), "w") as f:
            f.write("b\n")
        self.assertEqual(self.h.uncommitted("maps-x", path)["shared"], [])
        os.remove(os.path.join(path, "b.txt"))
        rec("session.stop_requested", "maps-x", OWNER)
        rec("session.remove_requested", "maps-x", OWNER)
        self.clean()
        self.assertTrue(os.path.isdir(path))
        self.assertFalse(self.h.state["sessions"]["maps-x"]["worktree"].get("cleaned"))
        self.h.state["sessions"]["critic-maps-x"]["state"] = "parked"
        self.clean()
        self.assertFalse(os.path.exists(path))

    def test_why_a_copy_is_kept_reads_in_the_owners_language_in_a_fold_of_the_journal(self):
        # the hub is told why the removed session's copy stays; the reason is the core's phrase, its marks ride in
        # session.worktree_removed (why_l10n): the hub reads the English, the Russian owner the Russian
        from core import coretext, i18n, journal, reducer
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        with open(os.path.join(path, "wip.txt"), "w") as f:
            f.write("wip\n")
        rec = self.h.record
        rec("session.started", "maps-x", {})
        rec("session.stop_requested", "maps-x", OWNER)
        rec("session.remove_requested", "maps-x", OWNER)
        self.clean()
        self.assertTrue(os.path.isdir(path))
        st = reducer.replay(journal.read(os.path.join(self.h.state_dir, "journal.jsonl")))
        (m,) = [m for m in st["messages"].values() if m["session"] == "hub" and "maps-x is kept" in m["text"]]
        self.assertIn("has uncommitted changes", m["text"])
        ru = coretext.shown(m, "ru")
        self.assertIn(i18n.tr("ru", "core.worktree.kept_dirty", path=path), ru)
        self.assertNotIn("has uncommitted changes", ru)


class SharedFolder(unittest.TestCase):
    """A specialist whose folder is not git (a designer's folder of research with repos inside) works solo by default, as
    before. The owner lifts that for ONE session (a number of executors for it): its executors then work right in the
    folder, no copy of their own and no branch. A repo without commits is not lifted (a first commit gives each executor
    its own copy); `--repo <git repo>` still gives an ordinary copy of that repo."""

    def hub(self, folder, lift=True):
        self.h = Hub(os.path.join(self.tmp, "state"), types.SimpleNamespace())
        self.h.execute = lambda a: None
        rec = self.h.record
        rec("session.requested", "hub", {"cwd": "/h", "session_id": "s-h", "kind": "hub", **OWNER})
        rec("owner.settings", None, {"parallel": 2, "channel": "core"})
        rec("session.requested", "design", {"cwd": folder, "session_id": "s-d", "role": "agent", **OWNER})
        rec("session.started", "design", {})
        self.h.check_folders()   # the daemon looks at the folder itself: not git / no commits
        if lift:
            rec("session.parallel_set", "design", {"n": 2, "lift": True, **OWNER})   # the owner's lift for this session

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="exshared-"))

    def raise_(self, name, **extra):
        self.h.record("task.run_requested", name, {"task": "do it", "channel": "session", "owner": False,
                                                   "sender": "design", **extra})
        if name not in (self.h.state.get("runs") or {}):
            return None   # refused: the session works alone
        import time
        until = time.monotonic() + 60   # a copy is checked out in the background: ticks until it is there
        while True:
            self.h.run_tasks()
            if name in self.h.state["sessions"] or name not in (self.h.state.get("runs") or {}) \
                    or time.monotonic() > until:
                return self.h.state["sessions"].get(name)
            job = self.h.preparing.get(name)
            if job:
                job["done"].wait(1)

    def test_executors_work_right_in_a_folder_that_is_not_git_once_the_owner_lifts_solo(self):
        from core import minihub
        folder = os.path.join(self.tmp, "research")
        os.makedirs(folder)
        self.hub(folder)
        self.assertIsNone(minihub.alone(self.h.state, self.h.state["sessions"]["design"]))
        for name in ("design-a", "design-b"):                          # two at once: its number is 2
            x = self.raise_(name)
            self.assertIsNotNone(x, name)
            self.assertEqual(x["cwd"], folder)                         # right in the shared folder
            self.assertIsNone(x.get("worktree"))                       # no copy, no branch
            (d,) = [d for d in self.h.state["delegations"].values() if d["session"] == name]
            self.assertIn("no copy of your own", d["context"])
            self.assertNotIn("your own working copy", d["context"])    # one hand-in, not two
            self.assertNotIn("git merge --ff-only", d["context"])
            self.assertNotIn("the copy", d["context"])                 # no copy is kept: the rule says what is
            self.assertIn("the conversation is kept", d["context"])
            self.assertIn("name", d["context"].split("no copy of your own")[1])
        self.assertFalse(os.path.exists(os.path.join(folder, ".claude", "worktrees")))
        self.h.record("task.run_requested", "design-c", {"task": "x", "channel": "session", "owner": False,
                                                         "sender": "design"})
        self.assertEqual(self.h.state["runs"]["design-c"]["state"], "queued")   # the third waits for a place
        self.assertTrue(minihub.on(self.h.state, self.h.state["sessions"]["design"]))
        rules = minihub.deny(self.h.state["sessions"]["design"]["cwd"])
        self.assertIn(f"Edit(/{folder}/**)", rules)                     # the mini-hub itself does not edit its folder

    def test_an_executor_raised_for_a_waiting_message_gets_the_shared_folder_brief_too(self):
        # `hub route mN executor` and the earlier auto-raise build the run with the message: before, that branch of
        # events_for returned before the note, and the executor started in the shared folder knowing nothing of the others
        folder = os.path.join(self.tmp, "research")
        os.makedirs(folder)
        self.hub(folder)
        self.h.record("delegation.created", None, {"session": "design", "for_session": "hub", "context": "split it",
                                                   "channel": "session", "owner": False, "sender": "hub"})
        (mid,) = [m["id"] for m in self.h.state["messages"].values() if m["session"] == "design"
                  and m.get("state") == "queued"]
        self.h.record("task.auto_run", "design-m", {"agent": "design", "message": mid, "channel": "core", "owner": False})
        self.assertIn("design-m", self.h.state["runs"])
        self.assertTrue(self.h.state["runs"]["design-m"].get("message"))
        self.h.run_tasks()
        x = self.h.state["sessions"].get("design-m")
        self.assertIsNotNone(x)
        self.assertEqual(x["cwd"], folder)                              # right in the shared folder, as the task run does
        self.assertIsNone(x.get("worktree"))
        text = self.h.state["messages"][mid]["text"]
        self.assertIn("no copy of your own", text)                      # the same note as a `hub task run` brief
        self.assertIn("other executors of design may work in it", text)
        self.assertIn("split it", text)                                 # the message itself is still there

    def test_a_message_run_in_a_folder_with_a_copy_gets_no_shared_note(self):
        repo_dir = repo(self.tmp)
        self.hub(repo_dir, lift=False)
        self.h.record("delegation.created", None, {"session": "design", "for_session": "hub", "context": "split it",
                                                   "channel": "session", "owner": False, "sender": "hub"})
        (mid,) = [m["id"] for m in self.h.state["messages"].values() if m["session"] == "design"
                  and m.get("state") == "queued"]
        self.h.record("task.auto_run", "design-m", {"agent": "design", "message": mid, "channel": "core", "owner": False})
        self.h.run_tasks()
        self.assertNotIn("no copy of your own", self.h.state["messages"][mid]["text"])

    def test_without_the_owners_lift_a_folder_that_is_not_git_is_solo_as_before(self):
        folder = os.path.join(self.tmp, "research")
        os.makedirs(folder)
        self.hub(folder, lift=False)
        self.assertIsNone(self.raise_("design-a"))                      # refused: "works alone (the folder is not git)"
        self.assertNotIn("design-a", self.h.state.get("runs") or {})
        self.assertIn("the folder is not git", minihub.alone(self.h.state, self.h.state["sessions"]["design"]))

    def test_a_repo_without_commits_stays_solo_even_with_a_number(self):
        folder = os.path.join(self.tmp, "fresh")
        git(self.tmp, "init", "-q", "-b", "main", folder)
        self.hub(folder)
        self.assertIsNone(self.raise_("design-a"))
        self.assertIn("a first commit", minihub.alone(self.h.state, self.h.state["sessions"]["design"]))   # the old hint
        self.assertEqual(git(folder, "branch", "--list"), "")           # nothing was made in the repo

    def test_repo_gives_an_ordinary_copy_of_that_repo(self):
        folder = os.path.join(self.tmp, "research")
        os.makedirs(folder)
        other = repo(self.tmp)
        self.hub(folder)
        x = self.raise_("design-r", repo=other)
        self.assertEqual(x["worktree"]["repo"], other)
        self.assertTrue(x["cwd"].startswith(other))
        self.assertIn("task/design-r", git(other, "branch", "--list"))
        (d,) = [d for d in self.h.state["delegations"].values() if d["session"] == "design-r"]
        self.assertIn("your own working copy", d["context"])            # an executor with a copy keeps its hand-in

    def test_solo_chosen_by_the_owner_still_refuses(self):
        folder = os.path.join(self.tmp, "research")
        os.makedirs(folder)
        self.hub(folder)
        self.h.record("session.solo_set", "design", {"on": True, **OWNER})
        self.assertIsNone(self.raise_("design-a"))
        self.assertNotIn("design-a", self.h.state.get("runs") or {})

    def failures(self, name):
        """The words of every refusal to raise `name`, as the raiser read them."""
        return [m["text"] for m in self.h.state["messages"].values() if m["session"] == "design"
                and f"Could not raise executor {name}" in m["text"]]

    def test_a_repo_git_refuses_to_read_gets_no_executor_in_the_live_tree(self):
        # "dubious ownership" (another user's repo, a network drive): git cannot say whether the folder is a repo, so a
        # task is refused with git's own line — it is not raised right in the folder as if it were not git
        repo_dir = repo(self.tmp)
        with mock.patch.dict(os.environ, {"GIT_TEST_ASSUME_DIFFERENT_OWNER": "1"}):
            self.hub(repo_dir, lift=False)
            self.assertIsNone(self.raise_("design-a"))
            self.assertNotIn("design-a", self.h.state["sessions"])
            (fail,) = self.failures("design-a")
            self.assertIn("dubious ownership", fail)
        self.assertEqual(git(repo_dir, "branch", "--list", "task/*"), "")

    def test_a_lift_does_not_outlive_a_folder_git_stopped_reading(self):
        # the folder was not git (lifted for the session), then git refuses it: while the error stands the session works
        # alone — the lift is not used, no executor goes into the live tree
        folder = os.path.join(self.tmp, "research")
        os.makedirs(folder)
        self.hub(folder)
        sess = self.h.state["sessions"]["design"]
        self.assertTrue(minihub.shared(sess))
        self.h.record("session.folder", "design", {"channel": "core", "git": "error",
                                                   "why": "git rev-parse: fatal: detected dubious ownership"})
        self.assertFalse(minihub.shared(sess))
        self.assertIn("dubious ownership", minihub.alone(self.h.state, sess))   # git's line, not "the folder is not git"
        self.assertIsNone(self.raise_("design-a"))
        self.assertNotIn("design-a", self.h.state.get("runs") or {})
        self.assertNotIn("design-a", self.h.state["sessions"])
        self.h.record("session.folder", "design", {"channel": "core", "git": "none"})   # git reads it again: the lift is back
        self.assertTrue(minihub.shared(self.h.state["sessions"]["design"]))   # (the state is a new object after a refusal)

    def test_an_error_and_its_end_on_a_lifted_folder_move_the_mini_hub_with_the_rules(self):
        # git errors on a lifted folder (a timeout on a slow drive counts too): the session is alone for as long as the
        # error stands, so the queue is dropped with git's line, the switch mark goes, and a new task is refused; when
        # git answers "not git" again the session is a mini-hub as it was (the next task is accepted again). A free
        # session may be parked meanwhile, so the next raise is what is looked at, not a process
        folder = os.path.join(self.tmp, "research")
        os.makedirs(folder)
        self.hub(folder)
        self.h.record("session.parallel_set", "design", {"n": 3, "lift": True, **OWNER})
        for name in ("design-a", "design-b", "design-c"):
            self.assertIsNotNone(self.raise_(name), name)
        self.h.record("task.run_requested", "design-d", {"task": "x", "channel": "session", "owner": False,
                                                         "sender": "design"})
        self.assertEqual(self.h.state["runs"]["design-d"]["state"], "queued")   # no place for a fourth
        sess = self.h.state["sessions"]["design"]
        self.assertTrue(minihub.on(self.h.state, sess))
        line = "fatal: detected dubious ownership in repository"
        self.h.record("session.folder", "design", {"channel": "core", "git": "error", "why": line})
        sess = self.h.state["sessions"]["design"]
        self.assertFalse(minihub.on(self.h.state, sess))
        self.assertIsNone(sess.get("minihub_since"))
        self.assertFalse(executors.in_raisers_folder({"task": "x"}, sess))   # no executor into the live folder meanwhile
        self.assertNotIn("design-d", self.h.state["runs"])            # the queued request is dropped, not left "ready"
        self.assertIn(line, self.h.state["messages"][max(
            (k for k, m in self.h.state["messages"].items() if m["session"] == "design"
             and "Executor requests are dropped" in m["text"]), default="")]["text"])
        self.h.record("task.run_requested", "design-e", {"task": "x", "channel": "session", "owner": False,
                                                         "sender": "design"})
        self.assertNotIn("design-e", self.h.state["runs"])            # refused: the session works alone for now
        why = minihub.alone(self.h.state, self.h.state["sessions"]["design"])   # the text of that refusal
        self.assertIn(line, why)                                       # git's line, not "the folder is not git"
        self.assertNotIn("the folder is not git", why)
        self.h.record("session.folder", "design", {"channel": "core", "git": "none"})
        sess = self.h.state["sessions"]["design"]
        self.assertTrue(minihub.shared(sess))                         # the lift is back: executors go into the folder again
        self.assertTrue(executors.in_raisers_folder({"task": "x"}, sess))
        self.h.record("task.run_requested", "design-f", {"task": "x", "channel": "session", "owner": False,
                                                         "sender": "design"})
        self.assertIn("design-f", self.h.state["runs"])               # accepted again (it waits for a place)


class SharedPrompt(Base):
    """The system note of a mini-hub speaks of copies, branches, `git worktree list` and MRs; one whose folder is shared
    with its executors (no copies) has a line of its own, a plain mini-hub does not."""

    def note(self, minihub_value):
        h = self.host()
        return self.prompt(h.command("w", "s-1", agent_file=self.agent(h), minihub=minihub_value))

    def test_a_shared_minihub_has_its_own_line_and_a_plain_one_does_not(self):
        plain, shared = self.note(True), self.note("shared")
        self.assertIn(minihub.NOTE, plain)
        self.assertNotIn(minihub.SHARED_NOTE, plain)
        self.assertIn(minihub.NOTE, shared)
        self.assertIn(minihub.SHARED_NOTE, shared)
        for word in ("files", "split a task by files", "git worktree list", "MR"):
            self.assertIn(word, minihub.SHARED_NOTE)                    # what is true there, and what does not apply


class FolderAnswer(unittest.TestCase):
    """`worktree.folder` calls a folder "none" only when git itself says it is not a repository; any other refusal (a
    repo of another user: "dubious ownership") is an error — the folder stays unchecked and gets no executors."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="exanswer-"))

    def refuse(self, text="fatal: detected dubious ownership in repository at '/x'", code=128):
        calls = []

        def fake(cwd, *args, **kw):
            calls.append((args, kw))
            return code, "", text
        return mock.patch.object(worktree, "_git", fake), calls

    def test_git_saying_it_is_not_a_repository_is_none(self):
        self.assertEqual(worktree.folder(self.tmp), ("none", None))

    def test_the_wording_is_asked_in_english(self):
        patch, calls = self.refuse("fatal: not a git repository (or any of the parent directories): .git")
        with patch:
            self.assertEqual(worktree.folder(self.tmp), ("none", None))
        self.assertTrue(calls[0][1].get("english"))                    # LC_ALL=C for this call: the text is parsed

    def test_any_other_refusal_is_not_none(self):
        for text in ("fatal: detected dubious ownership in repository at '/x'", "fatal: unsafe repository", ""):
            patch, _ = self.refuse(text)
            with patch, self.assertRaises(subprocess.CalledProcessError, msg=text):
                worktree.folder(self.tmp)

    def test_a_repo_that_answers_the_second_time_is_a_repo(self):
        # the first ask (the owner's language) fails, the English one answers: that answer counts, the copy is made
        folder = repo(self.tmp)
        real, asked = worktree._git, []

        def fake(cwd, *args, **kw):
            if args[:2] == ("rev-parse", "--show-toplevel") and not asked and not kw.get("english"):
                asked.append(args)
                return 128, "", "fatal: no wording the core knows"
            return real(cwd, *args, **kw)
        with mock.patch.object(worktree, "_git", fake):
            cwd, info, err = worktree.prepare(folder, "x-a")
        self.assertIsNone(err)
        self.assertEqual(info["repo"], folder)
        self.assertTrue(os.path.isdir(cwd))

    def test_the_reason_is_gits_fatal_line_not_a_warning_before_it(self):
        from core import daemon
        e = subprocess.CalledProcessError(128, ["git", "-C", "/x", "rev-parse"],
                                          stderr="warning: unable to access '/srv/u/.config/git/attributes'\n"
                                                 "fatal: detected dubious ownership in repository at '/x'\nhint: …")
        self.assertEqual(daemon.git_failure(e), "git rev-parse: fatal: detected dubious ownership in repository at '/x'")
        bare = subprocess.CalledProcessError(1, ["git", "-C", "/x", "status"], stderr="")
        self.assertEqual(daemon.git_failure(bare), "git status: CalledProcessError")

    def test_the_daemon_reports_git_error_and_changes_nothing(self):
        h = Hub(os.path.join(self.tmp, "state"), types.SimpleNamespace())
        h.execute = lambda a: None
        folder = os.path.join(self.tmp, "theirs")
        os.makedirs(folder)
        rec = h.record
        rec("session.requested", "hub", {"cwd": "/h", "session_id": "s-h", "kind": "hub", **OWNER})
        rec("owner.settings", None, {"parallel": 2, "channel": "core"})
        rec("session.requested", "design", {"cwd": folder, "session_id": "s-d", "role": "agent", **OWNER})
        rec("session.started", "design", {})
        patch, _ = self.refuse()
        with patch:
            h.check_folders()
        sess = h.state["sessions"]["design"]
        self.assertIn("git", sess["folder_error"])
        self.assertIn("dubious ownership", sess["folder_error"])        # git's own first line, to tell what to fix
        self.assertNotIn("CalledProcessError", sess["folder_error"])
        self.assertNotIn("solo_auto", sess)                             # not "the folder is not git"
        rec("session.parallel_set", "design", {"n": 2, **OWNER})
        self.assertFalse(minihub.shared(sess))                          # a number lifts only a folder git called not-git


if __name__ == "__main__":
    unittest.main()
