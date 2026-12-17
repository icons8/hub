"""The removed sessions' copies hubd's cleanup looks at (clean_worktrees): executors.worktrees_to_clean at the hub's
time — a copy the cleanup kept (a successor works in it, uncommitted work) is looked at again after
executors.KEPT_RETRY and goes once it is no longer needed, with the same checks (hosts/worktree.remove).

An older core marked a kept copy cleaned like a removed one, and nothing looked at it again: such copies piled up on
disk. The first pass of a hubd finds them — a removed session's copy marked cleaned, never kept, whose folder is still
on disk (a removed copy has none) — and writes the kept result again, so the next looks take them like any kept copy."""
import os

from core import executors


def waiting(hub):
    """The removed sessions' copies due for a cleanup pass (executors.worktrees_to_clean); the first call of this hubd
    also brings back the kept copies an older core marked cleaned (the hub is not told again: it was then)."""
    if not getattr(hub, "kept_relooked", False):
        hub.kept_relooked = True
        for s in list(hub.state["sessions"].values()):
            wt = s.get("worktree") or {}
            # without a repo hosts/worktree.remove answers "already gone" whatever is on disk: nothing to look at again
            if s["state"] == "removed" and wt.get("cleaned") and wt.get("path") and wt.get("repo") \
                    and os.path.isdir(wt["path"]):
                hub.record("session.worktree_removed", s["name"], {"ok": False, "why": wt.get("cleanup") or ""})
    return executors.worktrees_to_clean(hub.state, hub.clock())
