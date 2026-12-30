#!/usr/bin/env python3
"""Voice control's model kept loaded for as long as a talk goes on: its requests go to one process (modules/voice/held.py)
instead of a command each (modules/voice/control.argv), which loaded the model anew every time.

The text is the command's own: the same record, detector, model and pieces. This is control, not a draft: no pass is
skipped and none is put off for being slow. It waits for `voice.lock` as the command does, for as long as somebody waits for
the text, and leaves it free between two passes for a moment longer than others look at it (REST), so a dictation during
the talk gets its turn after one pass. Of the processor it has the first share (platforms: go_first): many programs work on a hub's
machine at once, and a phrase said aloud is waited for.

The process starts with the talk, so the first words do not wait for the model, and ends with it: Warm.stop, the end of the
page's server (its stdin closes). It did not start, died or does not answer: hear() gives None, the caller makes that very
request out by the command, and the next request starts the process anew - until FAILS requests in a row came to nothing:
for PAUSE seconds the talk goes by the command. A wait for the lock is no failure: the command would wait for it too.

The stdlib only, no imports of the hub besides platforms and the voice module (the process runs as a script)."""
import contextlib
import os
import sys
import threading
import time
import weakref

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if __name__ == "__main__":
    sys.path.insert(0, REPO)

import platforms  # noqa: E402 — the path above
from modules.voice import held, stream  # noqa: E402

REST = 0.1       # s the lock stays free after a pass: whoever waits for it looks every 0.05 s (platforms: exclusive)
LATE = 2 / 3     # of the time a request has: no answer by then - the process is stopped, and the command has the rest of it
LEAST = 5        # s with the lock at least before a request that waited for it says so of the process
FAILS = 3        # requests in a row the process gave nothing for: none is started ...
PAUSE = 60       # ... for so many seconds

_all = weakref.WeakSet()   # the talks that hold a model


def stop_all():
    """Voice control was turned off: its files are about to go, and a process that has them open would keep them."""
    for w in list(_all):
        w.release()


class _Ears(held.Held):
    def __init__(self, state, record):
        super().__init__(__file__, state, "--record", record)
        self.record = record
        # a phrase is waited for: before the tests and builds of the sessions. In a thread - the system's answer holds nobody
        # up, and with a refusal it hears as it did
        threading.Thread(target=self._first, daemon=True).start()

    def _first(self):
        try:
            platforms.current.go_first(self._p.pid)
        except Exception as e:  # noqa: BLE001 — whatever the system says to it
            print(f"voice control: no priority: {type(e).__name__}: {e}", file=sys.stderr, flush=True)

    waited = 0    # the request that had to wait for the lock another recording had
    left = 0      # the last request given up: its pass may go on still

    def late(self):
        """Most of a request's time is over: the process is stopped (that frees a write that waits, too) - not one that had
        to wait for its turn: hear() counts its time from there."""
        if self.waited != self._no:
            self.stop("late")

    def hear(self, pcm, cancel, until):
        """-> the text; Cancelled - at once, the process gives its pass up by itself; RuntimeError - no text of it here."""
        no, silent = self._ask(pcm), float("inf")
        while True:
            got = self._next()
            if got and got.get("waits") == no:
                self.waited = no
            elif got and got.get("turn") == no:
                silent = time.monotonic() + max(LEAST, (until - time.monotonic()) * LATE)
            elif got and got.get("id") == self.left:
                self.left = 0
            elif got and got.get("id") == no:
                if "text" in got:
                    return got["text"]
                raise RuntimeError(got["none"])
            if time.monotonic() >= silent:
                self.stop("late")
            self._wanted(no, cancel, until)
            if not got and self.left:
                self._cancel(self.left)   # (a pass that was just beginning may have missed the first word of it)

    def _wanted(self, no, cancel, until):
        """Somebody waits for the text of this request still; else it is given up."""
        why = stream.Cancelled() if cancel.is_set() else RuntimeError(self.off or "busy") if time.monotonic() >= until else None
        if why:
            self.left = no
            self._cancel(no)
            raise why


class Warm:
    """The model of one talk."""

    def __init__(self, state, record, idle=False):
        """record - a function: the name of the record of the model that hears now, None - there is none (the person may
        choose another in the middle of the talk). idle - somebody else hears for now: the model comes when it is asked."""
        self._state, self._record = state, record
        self._lock = threading.Lock()
        self._ears, self._failed, self._over = None, 0, False
        self._again = 0.0   # the moment a process may be started again
        _all.add(self)
        if not idle:
            self._ready()

    def hear(self, pcm, cancel, until):
        """The sound -> its text, None - the command is to make it out. until - the moment of time.monotonic() its text is
        needed by."""
        ears = self._ready()
        got = why = None
        if ears:
            late = threading.Timer(max(0.0, until - time.monotonic()) * LATE, ears.late)
            late.daemon = True
            late.start()
            try:
                got = ears.hear(pcm, cancel, until)
            except RuntimeError as e:
                why = str(e)
            finally:
                late.cancel()
        if self._over or cancel.is_set() or ears and ears.off == "stopped":   # (the last - voice control was turned off)
            raise stream.Cancelled
        if why:
            print(f"voice control: the loaded model gave no text ({why}), the command makes it out", file=sys.stderr, flush=True)
        if got is not None:
            self._failed = 0
        elif why != "busy" and time.monotonic() >= self._again:
            self._failed += 1
            if self._failed >= FAILS:
                self._again = time.monotonic() + PAUSE
                self.release()
        return got

    def wake(self):
        """The model is about to be asked: its load begins now."""
        try:
            self._ready()
        except stream.Cancelled:   # the talk has ended meanwhile
            pass

    def stop(self):
        self._over = True
        self.release()

    def release(self):
        """The process goes; the talk's next request starts another."""
        with self._lock:
            ears, self._ears = self._ears, None
        if ears:
            ears.stop()

    def _ready(self):
        """The process that hears, a new one when the last is over; None - there is none to be had."""
        with self._lock:
            if self._over:
                raise stream.Cancelled
            if time.monotonic() < self._again:
                return None
            record = self._record()
            if self._ears and self._ears.record != record:
                self._ears.stop("changed")
            if self._ears is None or self._ears.off:
                self._ears = None
                if record is None:
                    return None
                try:
                    self._ears = _Ears(self._state, record)
                except OSError as e:
                    print(f"voice control: the model's process did not start: {e}", file=sys.stderr, flush=True)
            return self._ears


class Process(held.Process):
    threads = 4   # as the command has: a phrase is waited for
    _free = 0.0   # the moment the lock may be taken again

    @contextlib.contextmanager
    def turn(self, no):
        told = no is None
        with contextlib.ExitStack() as lock:
            while True:
                if self.gone(no) or no is None and not self.asked.empty():   # (the first load gives way to the first request)
                    raise stream.Cancelled
                left = self._free - time.monotonic()
                try:
                    if left <= 0:
                        lock.enter_context(super().turn(no))
                        if told and no is not None:
                            self.tell({"turn": no})
                        break
                except TimeoutError:
                    left = held.LOOK
                    if not told:
                        told = self.tell({"waits": no}) or True
                time.sleep(min(left, held.LOOK))
            yield
        if not self.gone(no):   # (after a pass given up the next one is the end of a phrase: at once)
            self._free = time.monotonic() + REST


if __name__ == "__main__":
    sys.exit(held.serve(Process, sys.argv[1:]))
