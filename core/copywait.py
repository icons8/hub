"""An executor's working copy that takes long (core/daemon.start_prepare): one copy of a repo at a time, with an end to the
wait, and one message to whoever asked for the executor when the copy is not ready after SLOW (the fact task.run_slow, folded
by core/executors.on_slow)."""
import contextlib
import threading
import time

from hosts import worktree

SLOW = 120   # s: an honest checkout of a big repo takes minutes, so this is a word about it, not a refusal


def job(base, moved, key):
    """The record of a copy in the making (Hub.preparing): the background fills it, the tick reads it."""
    return {"done": threading.Event(), "result": None, "moved": moved, "waited": False, "key": key, "base": base,
            "since": time.monotonic()}


@contextlib.contextmanager
def turn(rec, lock, target, timeout):
    """The repo's turn for the git of rec (job): the lock inside this process, then the file lock across the hubs (target,
    hosts/worktree.repo_lock). timeout covers both waits together, then TimeoutError."""
    rec["lock"], end = lock, time.monotonic() + timeout
    if not lock.acquire(timeout=timeout):
        raise TimeoutError("another copy of this repo is still in the making")
    try:
        with worktree.repo_lock(target, max(0.0, end - time.monotonic())):
            rec["git"] = True
            yield
    finally:
        lock.release()


def not_ready(hub, name, run, rec):
    """The tick found the copy not ready: the next ones do not wait for it, and past SLOW whoever asked hears once why."""
    rec["waited"] = True
    took = time.monotonic() - rec["since"]
    if took < SLOW or run.get("slow"):
        return
    lock = rec.get("lock")
    git = rec.get("git") or lock is None   # no lock yet: git is telling the repo's folder
    holder = None if git else next((n for n, j in list(hub.preparing.items()) if j is not rec and j.get("lock") is lock
                                    and j.get("git") and not j["done"].is_set()), None)
    hub.record("task.run_slow", name, {"channel": "core", "repo": rec["base"], "minutes": int(took // 60),
                                       "git": bool(git), "holder": holder})
