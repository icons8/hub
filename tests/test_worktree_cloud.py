"""An executor's working copy of a repo inside a folder a cloud client syncs (OneDrive, Dropbox, Google Drive, iCloud and
the like) goes outside that folder, under the hub's state: inside the repo the client uploads every copy (hundreds of MB
each), and every copy removed after the hand-in lands in the cloud's trash. A repo outside such a folder keeps its copies
where they were, and copies already made inside a synced repo live out their life there."""
import tests  # noqa: F401 — ignore the machine's settings
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import platforms
from core import executors, mine, reducer
from hosts import common, worktree

OWNER = {"channel": "cli", "owner": True}


def git(cwd, *a):
    return subprocess.run(["git", "-C", cwd, *a], check=True, capture_output=True, text=True).stdout


class Cloud(unittest.TestCase):
    def test_a_synced_folder_is_told_by_a_segment_of_the_path(self):
        for path in ("/Users/x/Dropbox/repo", "/Users/x/Dropbox (Work)/repo", "C:\\Users\\x\\OneDrive - Org\\repo",
                     "G:\\My Drive\\repo", "/Users/x/Library/CloudStorage/GoogleDrive-x/repo",
                     "/Users/x/Library/Mobile Documents/com~apple~CloudDocs/repo", "D:\\Box Sync\\repo",
                     "/home/x/Google Drive/repo"):
            self.assertTrue(worktree.cloud(path), path)
        for path in ("/Users/x/code/repo", "D:\\work\\repo", "/home/x/dropbox-tools/repo", "/srv/drive/repo"):
            self.assertFalse(worktree.cloud(path), path)

    def test_the_onedrive_variables_and_the_owners_list_name_synced_folders_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            synced, own, plain = (os.path.join(tmp, x) for x in ("Docs", "Mine", "Code"))
            with mock.patch.dict(os.environ, {"OneDriveCommercial": synced}):
                self.assertTrue(worktree.cloud(os.path.join(synced, "repo")))
                self.assertFalse(worktree.cloud(os.path.join(plain, "repo")))
            self.assertTrue(worktree.cloud(os.path.join(own, "repo"), [own]))
            self.assertFalse(worktree.cloud(os.path.join(tmp, "Mine2", "repo"), [own]))


    def test_only_the_folders_above_the_repo_tell_a_synced_folder(self):
        # review of PR #110, point 8: a plain clone named dropbox is not in a synced folder
        for path in ("/home/x/code/dropbox", "D:\\work\\OneDrive", "/home/x/code/Google Drive"):
            self.assertFalse(worktree.cloud(path), path)
        self.assertTrue(worktree.cloud("/home/x/Dropbox/dropbox"))

    def test_a_synced_folder_reached_through_a_link_is_matched_by_its_real_path(self):
        # review of PR #110, point 8: top is a realpath; copies_outside and the OneDrive* roots were compared as written
        with tempfile.TemporaryDirectory() as tmp:
            real, link = os.path.join(tmp, "Real"), os.path.join(tmp, "Link")
            os.makedirs(os.path.join(real, "repo"))
            try:
                if os.name == "nt":
                    import _winapi
                    _winapi.CreateJunction(real, link)
                else:
                    os.symlink(real, link)
            except OSError as e:
                self.skipTest(f"no link here: {e}")
            top = os.path.realpath(os.path.join(link, "repo"))
            self.assertTrue(worktree.cloud(top, [link]))
            with mock.patch.dict(os.environ, {"OneDrive": link}):
                self.assertTrue(worktree.cloud(top))
            os.rmdir(link) if os.name == "nt" else os.remove(link)


class Copies(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="wtc-"))
        self.addCleanup(platforms.current.rmtree, self.tmp)
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)

    def repo(self, *where):
        repo = os.path.join(self.tmp, *where)
        os.makedirs(repo)
        git(self.tmp, "init", "-q", repo)
        git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init")
        git(repo, "branch", "-M", "main")
        return repo

    def test_a_repo_outside_the_cloud_keeps_its_copies_in_place_to_the_byte(self):
        repo = self.repo("code", "maps")
        cwd, info, err = worktree.prepare(repo, "maps-1", state=self.state)
        self.assertIsNone(err)
        self.assertEqual(cwd, os.path.join(repo, ".claude", "worktrees", "maps-1"))
        self.assertEqual(info["path"], cwd)
        self.assertFalse(os.path.exists(os.path.join(self.state, worktree.OUTSIDE)))

    def test_a_synced_repo_gets_its_copy_outside_and_the_hand_in_and_cleanup_work(self):
        repo = self.repo("Dropbox", "maps")
        cwd, info, err = worktree.prepare(repo, "maps-1", state=self.state)
        self.assertIsNone(err)
        want = os.path.join(self.state, worktree.OUTSIDE, worktree.repo_id(repo), "maps-1")
        self.assertEqual((cwd, info["path"], info["branch"], info["repo"]), (want, want, "task/maps-1", repo))
        self.assertTrue(all(ok for _, ok in info["checks"]), info["checks"])
        self.assertFalse(os.path.exists(os.path.join(repo, ".claude")))
        self.assertTrue(worktree.is_copy(cwd))
        self.assertEqual(worktree.repo_of(cwd), repo)
        self.assertFalse(worktree.is_copy(repo))
        # the id is short and stable: the folder's name and a hash of its path
        self.assertEqual(worktree.repo_id(repo), worktree.repo_id(repo))
        self.assertTrue(worktree.repo_id(repo).startswith("maps-"))
        self.assertNotEqual(worktree.repo_id(repo), worktree.repo_id(self.repo("Dropbox", "x", "maps")))
        # the hand-in: the executor's commit goes into main by a fast-forward
        with open(os.path.join(cwd, "a.txt"), "w") as f:
            f.write("a")
        git(cwd, "add", "a.txt")
        git(cwd, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "a")
        git(repo, "merge", "--ff-only", "-q", "task/maps-1")
        self.assertTrue(os.path.isfile(os.path.join(repo, "a.txt")))
        # the cleanup: the removed session's copy is found and goes, its merged branch too
        st = reducer.empty()
        st["sessions"]["maps-1"] = {"name": "maps-1", "state": "removed", "worktree": info, "cwd": cwd}
        self.assertEqual([s["name"] for s in executors.worktrees_to_clean(st)], ["maps-1"])
        ok, why = worktree.remove(info)
        self.assertTrue(ok, why)
        self.assertFalse(os.path.exists(cwd))
        self.assertEqual(git(repo, "branch", "--list", "task/maps-1"), "")

    def test_a_copy_made_from_an_outside_copy_lands_outside_beside_the_others(self):
        repo = self.repo("OneDrive", "maps")
        first = worktree.prepare(repo, "maps-1", state=self.state)[0]
        second = worktree.prepare(first, "maps-2", state=self.state)[0]
        self.assertEqual(os.path.dirname(second), os.path.dirname(first))
        self.assertEqual(git(second, "branch", "--show-current").strip(), "task/maps-2")

    def test_an_old_copy_inside_a_synced_repo_is_still_found_cleaned_and_handed_in(self):
        repo = self.repo("Dropbox", "maps")
        old, info, err = worktree.prepare(repo, "maps-0")   # made before: no state given, the copy in the repo
        self.assertIsNone(err)
        self.assertEqual(old, os.path.join(repo, ".claude", "worktrees", "maps-0"))
        self.assertTrue(worktree.is_copy(old))
        self.assertEqual(worktree.repo_of(old), repo)
        git(old, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "b")
        git(repo, "merge", "--ff-only", "-q", "task/maps-0")
        st = reducer.empty()
        st["sessions"]["maps-0"] = {"name": "maps-0", "state": "removed", "worktree": info, "cwd": old}
        self.assertEqual([s["name"] for s in executors.worktrees_to_clean(st)], ["maps-0"])
        self.assertTrue(worktree.remove(info)[0])
        self.assertFalse(os.path.exists(old))

    def test_a_gone_outside_copy_starts_its_session_in_the_repo(self):
        repo = self.repo("Dropbox", "maps")
        cwd, info, _ = worktree.prepare(repo, "maps-1", state=self.state)
        self.assertTrue(worktree.remove(info)[0])
        self.assertEqual(common.existing_cwd(cwd), repo)
        self.assertTrue(worktree.is_copy(cwd))

    def test_an_outside_copy_is_no_project_of_the_owner(self):
        repo = self.repo("Dropbox", "maps")
        cwd = worktree.prepare(repo, "maps-1", state=self.state)[0]
        self.assertTrue(mine._a_project(repo, self.tmp + "-other"))
        self.assertFalse(mine._a_project(cwd, self.tmp + "-other"))
        # review of PR #110, point 8: as before, the copies' folder in the repo itself is no project, in any case
        for folder in ((".claude", "worktrees"), (".claude", "worktrees", "@two")):
            self.assertFalse(mine._a_project(os.path.join(repo, *folder), self.tmp + "-other"), folder)
        if os.path.normcase("A") == "a":
            self.assertFalse(mine._a_project(os.path.join(repo, ".Claude", "Worktrees", "x"), self.tmp + "-other"))

    def test_a_subfolder_of_an_outside_copy_is_known_as_the_copy(self):
        # review of PR #110, point 2: the raiser works in a subfolder, the executor's cwd is <copy>/<rel>
        from modules.coach import coach
        repo = self.repo("Dropbox", "maps")
        os.makedirs(os.path.join(repo, "apps", "web"))
        with open(os.path.join(repo, "apps", "web", "a.txt"), "w") as f:
            f.write("a")
        git(repo, "add", "apps")
        git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "apps")
        owner = {"state": self.state, "hub": "hub-two"}
        for space in (None, "two"):
            name = f"maps-{space or 'one'}"
            cwd, info, err = worktree.prepare(os.path.join(repo, "apps", "web"), name, space=space,
                                              owner=owner if space else None, state=self.state)
            self.assertIsNone(err)
            self.assertEqual(cwd, os.path.join(info["path"], "apps", "web"))
            for at in (cwd, os.path.dirname(cwd)):
                self.assertEqual(worktree.repo_of(at), repo, at)
                self.assertTrue(worktree.is_copy(at), at)
                self.assertFalse(mine._a_project(at, self.tmp + "-other"), at)
                self.assertEqual(coach.repo(at), repo, at)
            self.assertTrue(worktree.remove(info)[0])
            self.assertEqual(common.existing_cwd(cwd), repo)
        self.assertIsNone(worktree.repo_of(os.path.join(repo, "apps", "web")))

    def test_a_restored_outside_copy_is_known_as_a_copy_after_its_folder_was_cleaned_by_hand(self):
        # review of PR #110, point 3: <state>/worktrees/<repo>-<hash>/ removed by hand, restore brings the copy back
        repo = self.repo("Dropbox", "maps")
        cwd, info, _ = worktree.prepare(repo, "maps-1", state=self.state)
        self.assertTrue(worktree.remove(info)[0])
        platforms.current.rmtree(os.path.dirname(cwd))
        ok, why = worktree.restore(info)
        self.assertTrue(ok, why)
        self.assertTrue(os.path.isdir(cwd))
        self.assertTrue(worktree.is_copy(cwd))
        self.assertEqual(worktree.repo_of(cwd), repo)

    def test_a_copy_left_in_the_repo_under_the_same_name_is_taken_again(self):
        # review of PR #110, point 4: a removed session's dirty copy kept at <repo>/.claude/worktrees/maps-1 before the
        # update; a new maps-1 reuses it, as before, instead of failing `git worktree add` on the branch it holds
        repo = self.repo("Dropbox", "maps")
        old, _, err = worktree.prepare(repo, "maps-1")
        self.assertIsNone(err)
        with open(os.path.join(old, "work.txt"), "w") as f:
            f.write("unfinished")
        git(old, "add", "work.txt")
        git(old, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "merged nowhere")
        cwd, info, err = worktree.prepare(repo, "maps-1", state=self.state)
        self.assertIsNone(err)
        self.assertEqual((cwd, info["path"]), (old, old))
        self.assertTrue(os.path.isfile(os.path.join(cwd, "work.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.state, worktree.OUTSIDE)))

    def test_the_room_for_an_outside_copy_is_measured_on_the_states_disk(self):
        # review of PR #110, point 5: the repo on one disk, the hub's state on a full other one
        repo = self.repo("Dropbox", "maps")
        seen = []

        def free(path):
            seen.append(os.path.realpath(path))
            return 1 << 20 if os.path.realpath(path).startswith(os.path.realpath(self.state)) else 1 << 40
        with mock.patch.object(worktree, "free_space", free):
            cwd, info, err = worktree.prepare(repo, "maps-1", state=self.state)
            self.assertIsNone(cwd)
            self.assertTrue(worktree.says_disk_full(err), err)
            self.assertFalse(any(p == os.path.realpath(repo) for p in seen), seen)
            # and a repo outside the cloud is measured where its copy goes, in the repo, as before
            plain = self.repo("code", "maps")
            self.assertIsNone(worktree.prepare(plain, "maps-2", state=self.state)[2])

    def test_the_outside_copies_are_out_of_the_state_folders_inventories(self):
        # review of PR #110, point 6: perms.tighten walked every copy on each start, `hub export` measured them as an
        # unknown folder (and --full archived them with their .env), the support bundle listed them
        from core import hubexport, perms, supportbundle
        for name, skip in (("perms.SKIP", perms.SKIP), ("hubexport.NOT_NEEDED", hubexport.NOT_NEEDED),
                           ("supportbundle.SKIP_LIST", supportbundle.SKIP_LIST)):
            self.assertIn(worktree.OUTSIDE, skip, name)

    def test_an_outside_copy_gets_the_repos_ignored_claude_local_md(self):
        # review of PR #110, point 7: from <repo>/.claude/worktrees/x Claude Code's walk up reached <repo>/CLAUDE.local.md;
        # from <state>/worktrees/... it does not
        for where, outside in ((("Dropbox", "maps"), True), (("code", "maps"), False)):
            repo = self.repo(*where)
            with open(os.path.join(repo, ".gitignore"), "w") as f:
                f.write("CLAUDE.local.md\n")
            git(repo, "add", ".gitignore")
            git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "ignore")
            with open(os.path.join(repo, "CLAUDE.local.md"), "w") as f:
                f.write("# this machine\n")
            cwd, info, err = worktree.prepare(repo, "maps-1", state=self.state)
            self.assertIsNone(err)
            self.assertTrue(all(ok for _, ok in info["checks"]), info["checks"])
            got = os.path.join(cwd, "CLAUDE.local.md")
            self.assertEqual(os.path.isfile(got), outside, where)   # inside the repo Claude Code reaches it by itself
            if outside:
                with open(got) as f:
                    self.assertEqual(f.read(), "# this machine\n")
                self.assertIsNone(worktree.unfinished(info))   # an ignored file of the repo: the copy is finished
                os.remove(got)
                self.assertTrue(worktree.remove(info)[0])
                self.assertTrue(worktree.restore(info)[0])   # a restored copy gets it again
                self.assertTrue(os.path.isfile(got))

    def test_an_untracked_claude_local_md_that_git_does_not_ignore_stays_in_the_repo(self):
        repo = self.repo("Dropbox", "maps")
        with open(os.path.join(repo, "CLAUDE.local.md"), "w") as f:
            f.write("x")
        cwd, info, err = worktree.prepare(repo, "maps-1", state=self.state)
        self.assertIsNone(err)
        self.assertFalse(os.path.exists(os.path.join(cwd, "CLAUDE.local.md")))   # it would make the copy dirty

    def test_purge_keeps_the_outside_copies_while_one_is_unfinished_and_names_it(self):
        # review of PR #110, point 1: `hub uninstall --purge` took <state> whole, outside copies with it; such a copy in
        # its repo survived a purge before
        from core import uninstall
        repo = self.repo("Dropbox", "maps")
        done = worktree.prepare(repo, "maps-1", state=self.state)[0]
        dirty = worktree.prepare(repo, "maps-2", state=self.state)[0]
        with open(os.path.join(dirty, "work.txt"), "w") as f:
            f.write("unfinished")
        with open(os.path.join(self.state, "journal.jsonl"), "w") as f:
            f.write("")
        home, cfg = os.path.join(self.tmp, "home"), os.path.join(self.tmp, "cfg")
        os.makedirs(home)

        def tree():
            steps = uninstall.plan(self.state, cfg, home=home, repo=self.tmp, purge=True)
            return steps, next(s for s in steps if s["do"] == "tree" and s["path"] == self.state)
        steps, step = tree()
        stays = [s["what"] for s in steps if s["do"] == "keep" and dirty in s["what"]]
        self.assertEqual(len(stays), 1, steps)
        self.assertFalse([s for s in steps if s["do"] == "keep" and done in s["what"]])
        said = []
        self.assertEqual(uninstall.execute([dict(step, keep=None)], say=said.append), 0)
        self.assertEqual(os.listdir(self.state), [worktree.OUTSIDE])
        self.assertTrue(os.path.isfile(os.path.join(dirty, "work.txt")))
        self.assertTrue(any(dirty in line for line in said), said)
        # all finished: the purge takes the folder whole, as before
        os.remove(os.path.join(dirty, "work.txt"))
        self.assertFalse([s for s in tree()[0] if s["do"] == "keep"])

    # third round of review of PR #110

    def purge_step(self, **kw):
        from core import uninstall
        with open(os.path.join(self.state, "journal.jsonl"), "w") as f:
            f.write("")
        home, cfg = os.path.join(self.tmp, "home"), os.path.join(self.tmp, "cfg")
        os.makedirs(home, exist_ok=True)
        steps = uninstall.plan(self.state, cfg, home=home, repo=self.tmp, purge=True, **kw)
        return steps, dict(next(s for s in steps if s["do"] == "tree" and s["path"] == self.state), keep=None)

    def test_the_hold_is_decided_when_the_purge_runs_after_the_hub_stopped(self):
        # point 1: a copy clean when the plan is made, changed by a live executor before halt, went with the state
        from core import uninstall
        repo = self.repo("Dropbox", "maps")
        cwd = worktree.prepare(repo, "maps-1", state=self.state)[0]
        steps, step = self.purge_step()
        self.assertFalse([s for s in steps if s["do"] == "keep"])
        with open(os.path.join(cwd, "late.txt"), "w") as f:   # the executor writes on before the hub stops
            f.write("late")
        said = []
        self.assertEqual(uninstall.execute([step], say=said.append), 0)
        self.assertTrue(os.path.isfile(os.path.join(cwd, "late.txt")))
        # the ✓ line says the copies' folder stays (point 6), the copy is named under it
        done = [line for line in said if line.startswith("  ✓ ")]
        self.assertEqual(len(done), 1, said)
        self.assertIn(os.path.join(self.state, worktree.OUTSIDE), done[0])
        self.assertTrue(any(cwd in line for line in said), said)

    def test_a_copy_finished_before_the_purge_runs_is_not_said_to_stay(self):
        # review of PR #110: unfinished when the plan was made, finished before halt — the copies' folder went with the
        # state while the ✓ line still said it stays
        from core import uninstall
        repo = self.repo("Dropbox", "maps")
        cwd = worktree.prepare(repo, "maps-1", state=self.state)[0]
        late = os.path.join(cwd, "late.txt")
        with open(late, "w") as f:
            f.write("late")
        steps, step = self.purge_step()
        self.assertIn(os.path.join(self.state, worktree.OUTSIDE), step["what"])
        os.remove(late)   # the executor hands in before the hub stops
        said = []
        self.assertEqual(uninstall.execute([step], say=said.append), 0)
        self.assertFalse(os.path.exists(os.path.join(self.state, worktree.OUTSIDE)))
        done = [line for line in said if line.startswith("  ✓ ")]
        self.assertEqual(len(done), 1, said)
        self.assertNotIn(os.path.join(self.state, worktree.OUTSIDE), done[0])

    def test_a_copy_that_cannot_be_read_is_held_and_the_plan_does_not_crash(self):
        # point 2: git timed out, git missing, an unreadable folder raised out of plan() — `--purge --dry-run` too
        from core import uninstall
        repo = self.repo("Dropbox", "maps")
        cwd = worktree.prepare(repo, "maps-1", state=self.state)[0]
        for error in (subprocess.TimeoutExpired(["git"], 30), FileNotFoundError("git"), PermissionError("denied")):
            with mock.patch.object(worktree, "unfinished", side_effect=error):
                steps, step = self.purge_step()
                self.assertEqual(len([s for s in steps if s["do"] == "keep" and cwd in s["what"]]), 1, (error, steps))
                self.assertEqual(uninstall.execute([step], say=lambda line: None), 0)
            self.assertTrue(os.path.isdir(cwd), error)

    def test_keep_copies_keeps_the_finished_outside_copies_too(self):
        # point 3: `--purge --keep-copies`; such copies lived in the repo before and survived any purge
        from core import uninstall
        repo = self.repo("Dropbox", "maps")
        cwd = worktree.prepare(repo, "maps-1", state=self.state)[0]
        self.assertIsNone(worktree.unfinished({"path": cwd, "repo": repo, "branch": "task/maps-1"}))
        steps, step = self.purge_step(copies=False)
        self.assertIn(os.path.join(self.state, worktree.OUTSIDE), step["what"])
        self.assertEqual(uninstall.execute([step], say=lambda line: None), 0)
        self.assertTrue(os.path.isdir(cwd))
        self.assertEqual(os.listdir(self.state), [worktree.OUTSIDE])

    def test_an_edited_claude_local_md_of_the_repo_does_not_keep_an_outside_copy(self):
        # point 4: the copy's snapshot of the file differs from the repo's once the owner edits it
        repo = self.repo("Dropbox", "maps")
        with open(os.path.join(repo, ".gitignore"), "w") as f:
            f.write("CLAUDE.local.md\n")
        git(repo, "add", ".gitignore")
        git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "ignore")
        with open(os.path.join(repo, "CLAUDE.local.md"), "w") as f:
            f.write("# this machine\n")
        cwd, info, err = worktree.prepare(repo, "maps-1", state=self.state)
        self.assertIsNone(err)
        self.assertTrue(os.path.isfile(os.path.join(cwd, "CLAUDE.local.md")))
        with open(os.path.join(repo, "CLAUDE.local.md"), "a") as f:
            f.write("one more line\n")
        self.assertIsNone(worktree.unfinished(info))
        # another ignored file that differs still keeps it, and the repo without its own file keeps it too
        os.remove(os.path.join(repo, "CLAUDE.local.md"))
        self.assertIsNotNone(worktree.unfinished(info))

    def test_the_main_hubs_purge_drops_the_repos_records_of_its_finished_copies(self):
        # point 5: a plain rmtree left <repo>/.git/worktrees/<name> holding task/<name> until a prune
        from core import uninstall
        repo = self.repo("Dropbox", "maps")
        cwd = worktree.prepare(repo, "maps-1", state=self.state)[0]
        steps, step = self.purge_step()
        self.assertEqual(uninstall.execute([step], say=lambda line: None), 0)
        self.assertFalse(os.path.exists(self.state))
        listed = git(repo, "worktree", "list", "--porcelain")
        self.assertNotIn("maps-1", listed)
        git(repo, "branch", "-d", "task/maps-1")   # nothing holds the branch any more

    def test_a_folder_without_git_under_the_outside_copies_does_not_hold_the_purge(self):
        # point 6: a half copy _drop_half could not remove counted as NOT_A_COPY, and the folder stayed for good
        from core import uninstall
        half = os.path.join(self.state, worktree.OUTSIDE, "maps-0123456789", "maps-1")
        os.makedirs(half)
        with open(os.path.join(half, "left.txt"), "w") as f:
            f.write("x")
        steps, step = self.purge_step()
        self.assertFalse([s for s in steps if s["do"] == "keep"])
        self.assertEqual(uninstall.execute([step], say=lambda line: None), 0)
        self.assertFalse(os.path.exists(self.state))

    def test_the_fallback_to_a_copy_in_the_repo_takes_only_the_repos_own_record_on_the_task_branch(self):
        # point 6: a folder made by `claude --worktree maps-1` is on another branch; the executor was refused on it
        repo = self.repo("Dropbox", "maps")
        other = os.path.join(repo, ".claude", "worktrees", "maps-1")
        git(repo, "worktree", "add", "-q", "-b", "worktree-maps-1", other)
        cwd, info, err = worktree.prepare(repo, "maps-1", state=self.state)
        self.assertIsNone(err)
        self.assertEqual(cwd, os.path.join(self.state, worktree.OUTSIDE, worktree.repo_id(repo), "maps-1"))
        self.assertEqual(git(cwd, "branch", "--show-current").strip(), "task/maps-1")

    def test_the_hubs_folders_leave_the_outside_copies_to_copy_folders(self):
        # point 6: the low-disk notice counted the outside copies twice, as <state>/worktrees and one by one
        import types
        from core import daemon
        h = daemon.Hub(self.state, types.SimpleNamespace())
        os.makedirs(os.path.join(self.state, worktree.OUTSIDE, "maps-0123456789", "maps-1"))
        os.makedirs(os.path.join(self.state, "logs"), exist_ok=True)
        got = [p for p, _ in h.hub_folders()]
        self.assertIn(os.path.join(self.state, "logs"), got)
        self.assertNotIn(os.path.join(self.state, worktree.OUTSIDE), got)

    def test_a_copy_that_raised_on_a_full_disk_names_the_states_disk(self):
        # point 6: start_prepare's exception path named the repo's disk for a copy that goes under the state
        import errno
        import types
        from core import daemon
        repo = self.repo("Dropbox", "maps")
        h = daemon.Hub(self.state, types.SimpleNamespace())
        h.config = {}
        h.machine_hubs = lambda: {"space": None, "owner": None}
        named = []

        def disk_full(path, free=None):
            named.append(path)
            return "full"
        with mock.patch.object(worktree, "prepare", side_effect=OSError(errno.ENOSPC, "No space left on device")), \
                mock.patch.object(worktree, "disk_full", disk_full):
            job = h.start_prepare("maps-1", repo, None, None)
            self.assertTrue(job["done"].wait(30))
        self.assertEqual(named, [self.state])

    def test_an_instance_drops_its_outside_copies_on_uninstall(self):
        repo = self.repo("Dropbox", "maps")
        owner = {"state": self.state, "hub": "hub-two"}
        cwd, info, err = worktree.prepare(repo, "maps-1", space="two", owner=owner, state=self.state)
        self.assertIsNone(err)
        self.assertEqual(os.path.basename(os.path.dirname(cwd)), "@two")
        got = worktree.drop_space("two", [info], owner, state=self.state)
        self.assertEqual(got["removed"], [cwd])
        self.assertFalse(os.path.exists(cwd))


if __name__ == "__main__":
    unittest.main()
