"""The card "make this folder a git repository" on a real git (core/repocard.py, hosts/worktree.make_repo, the daemon's
repo_make): the owner's «Yes» does `git init` and a first commit, the next folder check turns the session into a mini-hub,
and its executors get copies of the new repository; every refusal leaves the folder as it was and tells the owner why."""
import tests  # noqa: F401 — do not see the machine's settings
import os
import subprocess
import tempfile
import types
import unittest
from unittest import mock

import platforms
from core import minihub
from core.daemon import Hub
from hosts import worktree
from modules.telegram import bot as tg
from tests.test_executor_folders import OWNER, git, repo


def plain(tmp, name="research", files=("a.txt", "sub/b.txt", ".hidden")):
    """A folder that is not git, with some files."""
    folder = os.path.join(tmp, name)
    for rel in files:
        path = os.path.join(folder, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(rel + "\n")
    os.makedirs(folder, exist_ok=True)
    return folder


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="repocard-"))
        self.addCleanup(platforms.current.rmtree, self.tmp)


class Make(Tmp):
    """worktree.make_repo: what the core does on «Yes», and what it refuses."""

    def test_the_folder_becomes_a_repository_with_one_commit_of_every_file(self):
        folder = plain(self.tmp)
        self.assertEqual(worktree.make_repo(folder), ("made", None))
        self.assertEqual(git(folder, "rev-list", "--count", "HEAD"), "1")
        self.assertEqual(sorted(git(folder, "ls-files").split("\n")), [".hidden", "a.txt", "sub/b.txt"])
        self.assertEqual(git(folder, "status", "--short"), "")                  # nothing left over, nothing changed
        with open(os.path.join(folder, "a.txt")) as f:
            self.assertEqual(f.read(), "a.txt\n")
        self.assertEqual(worktree.folder(folder), ("ok", None))

    def test_an_empty_folder_gets_an_empty_first_commit(self):
        folder = os.path.join(self.tmp, "empty")
        os.makedirs(folder)
        self.assertEqual(worktree.make_repo(folder), ("made", None))
        self.assertEqual(git(folder, "rev-list", "--count", "HEAD"), "1")

    def test_the_commit_is_the_owners_when_git_knows_who_he_is_and_the_hubs_when_it_does_not(self):
        folder = plain(self.tmp, "one")
        worktree.make_repo(folder)
        self.assertEqual(git(folder, "log", "-1", "--format=%an <%ae>"), "Agents Hub <hub@localhost>")   # no identity here
        cfg = os.path.join(self.tmp, "gitconfig")
        with open(cfg, "w") as f:
            f.write("[user]\n\tname = Some Owner\n\temail = owner@example.test\n")
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": cfg}):
            folder = plain(self.tmp, "two")
            worktree.make_repo(folder)
        self.assertEqual(git(folder, "log", "-1", "--format=%an <%ae>"), "Some Owner <owner@example.test>")

    def test_a_folder_inside_a_repository_is_never_made_a_nested_one(self):
        parent = repo(self.tmp)
        sub = os.path.join(parent, "notes")
        os.makedirs(sub)
        self.assertEqual(worktree.make_repo(sub), ("exists", parent))
        self.assertFalse(os.path.exists(os.path.join(sub, ".git")))
        self.assertEqual(worktree.make_repo(parent)[0], "exists")               # and a repo itself is left alone

    def test_a_big_folder_is_refused_before_anything_is_made(self):
        folder = plain(self.tmp, files=[f"f{i}.txt" for i in range(5)])
        with mock.patch.object(worktree, "REPO_FILES", 3):
            self.assertEqual(worktree.make_repo(folder)[0], "big")
        self.assertFalse(os.path.exists(os.path.join(folder, ".git")))
        folder = plain(self.tmp, "heavy", files=["x.bin"])
        with mock.patch.object(worktree, "REPO_BYTES", 1):
            self.assertEqual(worktree.make_repo(folder)[0], "big")              # by size too
        self.assertFalse(os.path.exists(os.path.join(folder, ".git")))

    def test_a_link_is_not_followed_in_the_count(self):
        folder = plain(self.tmp, files=["a.txt"])
        big = plain(self.tmp, "elsewhere", files=[f"f{i}.txt" for i in range(10)])
        try:
            os.symlink(big, os.path.join(folder, "link"), target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("no links here")
        with mock.patch.object(worktree, "REPO_FILES", 3):
            self.assertEqual(worktree.make_repo(folder)[0], "made")

    def test_a_refusal_of_git_is_gits_line_and_makes_nothing(self):
        folder = plain(self.tmp)
        real = worktree._git
        line = "fatal: detected dubious ownership in repository at '/srv/u/x'"

        def fake(cwd, *args, **kw):
            if args[:2] == ("rev-parse", "--show-toplevel"):
                return 128, "", "warning: something first\n" + line
            return real(cwd, *args, **kw)
        with mock.patch.object(worktree, "_git", fake):
            self.assertEqual(worktree.make_repo(folder), ("error", line))
        self.assertFalse(os.path.exists(os.path.join(folder, ".git")))

    def test_a_failed_commit_puts_the_folder_back(self):
        folder = plain(self.tmp)
        real = worktree._git
        line = "fatal: unable to auto-detect email address"

        def fake(cwd, *args, **kw):
            if "commit" in args:
                return 128, "", "hint: x\n" + line
            return real(cwd, *args, **kw)
        with mock.patch.object(worktree, "_git", fake):
            self.assertEqual(worktree.make_repo(folder), ("error", line))
        self.assertFalse(os.path.exists(os.path.join(folder, ".git")))          # the .git this call made is gone
        self.assertEqual(sorted(os.listdir(folder)), [".hidden", "a.txt", "sub"])   # and the files are as they were

    def test_a_git_that_does_not_answer_in_time_raises_and_puts_the_folder_back(self):
        folder = plain(self.tmp)
        real = worktree._git

        def fake(cwd, *args, **kw):
            if args[:1] == ("add",):
                raise subprocess.TimeoutExpired(["git"], 1)
            return real(cwd, *args, **kw)
        with mock.patch.object(worktree, "_git", fake), self.assertRaises(subprocess.TimeoutExpired):
            worktree.make_repo(folder)
        self.assertFalse(os.path.exists(os.path.join(folder, ".git")))

    def test_a_missing_folder_is_an_error(self):
        self.assertEqual(worktree.make_repo(os.path.join(self.tmp, "gone"))[0], "error")


class Flow(Tmp):
    """The card through the daemon: asked on a number, done on «Yes», a mini-hub afterwards."""

    def setUp(self):
        super().setUp()
        self.h = Hub(os.path.join(self.tmp, "state"), types.SimpleNamespace())
        self.actions = []
        self.h.execute = self.actions.append                                    # the core's actions are run by the test
        self.rec = self.h.record
        self.rec("session.requested", "hub", {"cwd": "/h", "session_id": "s-h", "kind": "hub", **OWNER})
        self.rec("owner.settings", None, {"parallel": 2, "channel": "core"})

    def session(self, folder, name="design"):
        self.rec("session.requested", name, {"cwd": folder, "session_id": f"s-{name}", "role": "agent", **OWNER})
        self.rec("session.started", name, {})
        self.h.check_folders()

    def sess(self, name="design"):
        return self.h.state["sessions"][name]

    def cards(self):
        return [a for s in self.h.state["sessions"].values() for a in s.get("asks") or []
                if (a.get("hubbus") or {}).get("kind") == "repo"]

    def press(self, key):
        self.assertEqual(len(self.cards()), 1, "the number opened no card")
        (card,) = self.cards()
        q = card["input"]["questions"][0]["question"]
        holder = next(n for n, s in self.h.state["sessions"].items() if card in (s.get("asks") or []))
        self.rec("permission.answered", holder, {"request_id": card["request_id"], "behavior": "allow",
                                                 "answers": {q: card["hubbus"]["labels"][key]},
                                                 "channel": "web", "owner": True})

    def settle(self):
        """What the daemon does with the core's actions: the background git, its result, the folder check."""
        for a in [a for a in self.actions if a["do"] == "repo_make"]:
            self.actions.remove(a)
            self.h.repo_make(a)
        for job in list(self.h.repo_jobs):
            job["thread"].join(60)
        self.h.repo_done()
        self.h.check_folders()

    def notices(self):
        return [a for a in self.actions if a["do"] == "owner_notice"]

    def raise_(self, name):
        self.rec("task.run_requested", name, {"task": "do it", "channel": "session", "owner": False,
                                              "sender": "design"})
        if name not in (self.h.state.get("runs") or {}):
            return None
        import time
        until = time.monotonic() + 60                                           # a copy is checked out in the background
        while True:
            self.h.run_tasks()
            if name in self.h.state["sessions"] or name not in (self.h.state.get("runs") or {}) \
                    or time.monotonic() > until:
                return self.h.state["sessions"].get(name)
            job = self.h.preparing.get(name)
            if job:
                job["done"].wait(1)

    def test_yes_makes_the_repository_and_the_executors_get_copies_of_it(self):
        folder = plain(self.tmp)
        self.session(folder)
        self.assertEqual(self.sess()["solo_auto"], "the folder is not git")
        self.assertIsNone(self.raise_("design-a"))                              # solo: no executor now
        self.rec("session.parallel_set", "design", {"n": 2, **OWNER})
        self.assertEqual(len(self.cards()), 1)
        self.assertFalse(os.path.exists(os.path.join(folder, ".git")))          # asked, not done
        self.press("yes")
        self.assertEqual(self.cards(), [])
        self.settle()
        self.assertEqual(git(folder, "rev-list", "--count", "HEAD"), "1")
        self.assertNotIn("solo_auto", self.sess())                              # the next check saw a repository
        self.assertTrue(minihub.want(self.h.state, self.sess()))
        x = self.raise_("design-a")
        self.assertIsNotNone(x)
        self.assertEqual(x["worktree"]["repo"], folder)                         # an ordinary copy of the new repository
        self.assertNotEqual(x["cwd"], folder)
        self.assertIn("task/design-a", git(folder, "branch", "--list"))
        self.assertEqual(self.notices(), [])

    def test_no_leaves_the_folder_as_it_was_and_the_session_alone(self):
        folder = plain(self.tmp)
        self.session(folder)
        self.rec("session.parallel_set", "design", {"n": 2, **OWNER})
        self.press("no")
        self.settle()
        self.assertFalse(os.path.exists(os.path.join(folder, ".git")))
        self.assertEqual(self.sess()["solo_auto"], "the folder is not git")
        self.assertIsNone(self.raise_("design-a"))
        self.rec("session.parallel_set", "design", {"n": 3, **OWNER})           # and the owner can change his mind
        self.press("yes")
        self.settle()
        self.assertTrue(os.path.isdir(os.path.join(folder, ".git")))

    def test_a_folder_inside_a_repository_is_a_mini_hub_with_no_card_and_gets_no_nested_repo(self):
        parent = repo(self.tmp)
        sub = os.path.join(parent, "notes")
        os.makedirs(sub)
        self.session(sub)
        self.assertNotIn("solo_auto", self.sess())                              # git sees the parent: copies of that repo
        self.rec("session.parallel_set", "design", {"n": 2, **OWNER})
        self.assertEqual(self.cards(), [])
        x = self.raise_("design-a")
        self.assertEqual(x["worktree"]["repo"], parent)
        self.assertFalse(os.path.exists(os.path.join(sub, ".git")))

    def test_a_repository_made_by_the_owner_while_the_card_waits_takes_the_card_back(self):
        folder = plain(self.tmp)
        self.session(folder)
        self.rec("session.parallel_set", "design", {"n": 2, **OWNER})
        self.assertEqual(len(self.cards()), 1)
        git(folder, "init", "-q", "-b", "main")
        git(folder, "add", "-A")
        git(folder, "commit", "-q", "-m", "mine")
        self.sess()                                                             # (the folder check runs on a timer)
        self.h.folders_at = {}
        self.h.check_folders()
        self.assertEqual(self.cards(), [])
        self.assertNotIn("solo_auto", self.sess())

    def test_a_big_folder_is_refused_and_the_owner_is_told_how_to_do_it_himself(self):
        folder = plain(self.tmp, files=[f"f{i}.txt" for i in range(5)])
        self.session(folder)
        self.rec("session.parallel_set", "design", {"n": 2, **OWNER})
        self.press("yes")
        with mock.patch.object(worktree, "REPO_FILES", 3):
            self.settle()
        self.assertFalse(os.path.exists(os.path.join(folder, ".git")))
        self.assertEqual(self.sess()["solo_auto"], "the folder is not git")
        (note,) = self.notices()
        self.assertIn("too big", note["text"])
        self.assertIn("more than 3 files", note["text"])
        self.assertIn("design stays solo", note["text"])
        self.assertIn("git init", note["text"])

    def test_a_failure_of_git_is_told_with_gits_line_and_the_folder_is_as_it_was(self):
        folder = plain(self.tmp)
        self.session(folder)
        self.rec("session.parallel_set", "design", {"n": 2, **OWNER})
        self.press("yes")
        real = worktree._git
        line = "fatal: unable to auto-detect email address"

        def fake(cwd, *args, **kw):
            return (128, "", line) if "commit" in args else real(cwd, *args, **kw)
        with mock.patch.object(worktree, "_git", fake):
            self.settle()
        self.assertFalse(os.path.exists(os.path.join(folder, ".git")))
        (note,) = self.notices()
        self.assertIn(line, note["text"])
        self.assertEqual(self.sess()["solo_auto"], "the folder is not git")
        self.rec("session.parallel_set", "design", {"n": 2, **OWNER})           # the owner can try again: a new card
        self.assertEqual(len(self.cards()), 1)

    def test_a_git_that_does_not_answer_is_told_in_the_owners_words(self):
        folder = plain(self.tmp)
        self.session(folder)
        self.rec("session.parallel_set", "design", {"n": 2, **OWNER})
        self.press("yes")
        real = worktree._git

        def fake(cwd, *args, **kw):
            if args[:1] == ("add",):
                raise subprocess.TimeoutExpired(["git"], 1)
            return real(cwd, *args, **kw)
        with mock.patch.object(worktree, "_git", fake):
            self.settle()
        (note,) = self.notices()
        self.assertIn("design stays solo", note["text"])
        self.assertIn("git", note["text"])
        self.assertFalse(os.path.exists(os.path.join(folder, ".git")))

    def test_a_second_yes_while_the_first_job_runs_is_one_job(self):
        folder = plain(self.tmp)
        self.session(folder)
        self.rec("session.parallel_set", "design", {"n": 2, **OWNER})
        self.press("yes")
        (a,) = [a for a in self.actions if a["do"] == "repo_make"]
        self.h.repo_make(a)
        self.h.repo_make(a)
        self.assertEqual(len(self.h.repo_jobs), 1)
        self.actions.remove(a)
        self.settle()
        self.assertEqual(git(folder, "rev-list", "--count", "HEAD"), "1")


class Telegram(unittest.TestCase):
    """The card reaches the owner's Telegram: by the number of the fact that opened it."""

    def test_the_bot_takes_the_repo_card_of_the_fact_that_opened_it(self):
        form = {"questions": [{"question": "Q", "header": "H", "multiSelect": False, "options": [{"label": "Yes"}]}]}
        st = {"sessions": {"hub": {"asks": [{"id": "q5", "request_id": "repo:design:5", "input": form,
                                             "hubbus": {"kind": "repo", "session": "design"}}]},
                           "design": {"asks": []}}}
        got = tg.Bot.repo_card(st, {"seq": 5})
        self.assertEqual(got[0], "hub")
        self.assertEqual((got[1]["request_id"], got[1]["input"], got[1]["interactive"]), ("repo:design:5", form, True))
        self.assertIsNone(tg.Bot.repo_card(st, {"seq": 6}))                     # another fact: no card
        st["sessions"]["hub"]["asks"][0]["hubbus"]["kind"] = "out"
        self.assertIsNone(tg.Bot.repo_card(st, {"seq": 5}))                     # a card of the bus is not this one


if __name__ == "__main__":
    unittest.main()
