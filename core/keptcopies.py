"""The removed sessions' copies hubd's cleanup looks at (clean_worktrees): executors.worktrees_to_clean at the hub's
time — a copy the cleanup kept (a successor works in it, uncommitted work) is looked at again after
executors.KEPT_RETRY and goes once it is no longer needed, with the same checks (hosts/worktree.remove).

An older core marked a kept copy cleaned like a removed one, and nothing looked at it again: such copies piled up on
disk. The first pass of a hubd finds them — a removed session's copy marked cleaned, never kept, whose folder is still
on disk (a removed copy has none) — and writes the kept result again, so the next looks take them like any kept copy."""
import os

from core import coretext, executors
from core.coretext import T
from hosts import worktree

# the reason a brought-back copy carries until its next look writes the real one (the old text could be a removal's)
AGAIN = T("core.keptcopies.again", "kept by an earlier version — looked at again")


def folders(box):
    """The machine's processes' working folders (worktree.cwd_folders; None — unknown), asked once and kept in `box`:
    a cleanup pass looks at many copies, lsof is slow."""
    if "cwds" not in box:
        box["cwds"] = worktree.cwd_folders()
    return box["cwds"]


def warm(box, info):
    """Ask for the folders of a kept copy before the repo's lock is taken: lsof can take minutes, git of other hubs
    waits for the lock meanwhile (remove then reads the answer kept in `box`)."""
    if info.get("kept"):
        folders(box)


def remove(info, box, owner, foreign):
    """worktree.remove for a copy of the cleanup pass. A copy looked at again (it has `kept`) first answers to the
    processes' folders, as a handed-in executor's copy does (worktree.drop): a program that started in it meanwhile (a
    build, a shell, an editor) keeps it, kept again on the same schedule. -> as worktree.remove."""
    # a folder gone by hand has no program in it: worktree.remove cleans the git record and the branch
    busy = worktree.in_use(info["path"], folders(box)) if info.get("kept") and os.path.isdir(info["path"]) else None
    if busy:
        return False, busy
    # a hub alone on the machine: the call as before several hubs shared a machine (no new arguments)
    return worktree.remove(info, owner=owner, foreign=foreign) if owner else worktree.remove(info)


def waiting(hub):
    """The removed sessions' copies due for a cleanup pass (executors.worktrees_to_clean); the first call of this hubd
    also brings back the kept copies an older core marked cleaned (the hub is not told again: it was then)."""
    if not getattr(hub, "kept_relooked", False):
        hub.kept_relooked = True
        for s in list(hub.state["sessions"].values()):
            wt = s.get("worktree") or {}
            # without a repo, or with its folder gone, hosts/worktree.remove answers "already gone" or "not a copy"
            # whatever is on disk — and again on every look: nothing to look at
            if s["state"] == "removed" and wt.get("cleaned") and wt.get("path") and wt.get("repo") \
                    and os.path.isdir(wt["repo"]) and os.path.isdir(wt["path"]):
                hub.record("session.worktree_removed", s["name"], coretext.put({"ok": False}, "why", AGAIN))
    return executors.worktrees_to_clean(hub.state, hub.clock())
