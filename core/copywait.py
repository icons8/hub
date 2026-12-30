"""An executor's working copy waits for the other git of the core in the same repo (core/daemon.start_prepare), with an end
to the wait."""
import contextlib
import threading
import time

from hosts import worktree

# s without a movement in the repo's queue. A copy at work may hold the repo for long: `git worktree add` up to COPY_TIMEOUT,
# then the listing and copying of .worktreeinclude; another hub's copies are no movement here. Every git has a timeout of
# its own, so this is for what hangs outside git: rather late than a refusal of an executor whose turn was coming
WAIT = 1800


class Repo:
    """A repo's lock inside this process: one git of the core in it at a time. moved — when a copy last got its turn or
    was done with it."""
    def __init__(self):
        self.lock, self.moved = threading.Lock(), 0.0
        self.acquire, self.release = self.lock.acquire, self.lock.release

    @contextlib.contextmanager
    def turn(self, target):
        """The repo's turn for one copy: the lock inside this process, then the file lock across the hubs (target,
        hosts/worktree.repo_lock). TimeoutError after WAIT in which no copy of this hub in the repo moved, over both waits:
        a queue of copies made one after another is waited for however long it is, a copy that hangs is not."""
        asked = time.monotonic()

        def left():
            return max(0.0, max(asked, self.moved) + WAIT - time.monotonic())
        while not self.lock.acquire(timeout=left()):
            if not left():
                raise TimeoutError("another copy of this repo is still in the making")
        try:
            with worktree.repo_lock(target, left()):
                self.moved = time.monotonic()
                try:
                    yield
                finally:
                    self.moved = time.monotonic()
        finally:
            self.lock.release()
