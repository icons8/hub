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
the rest of the talk goes by the command.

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
FAILS = 3        # requests in a row the process gave nothing for: no more of it in this talk

_all = weakref.WeakSet()   # the talks that hold a model


def stop_all():
    """Voice control was turned off: its files are about to go, and a process that has them open would keep them."""
    for w in list(_all):
        w.stop()


class _Ears(held.Held):
    def __init__(self, state, record):
        super().__init__(__file__, state, "--record", record)
        # a phrase is waited for: before the tests and builds of the sessions. In a thread - the system's answer holds nobody
        # up, and with a refusal it hears as it did
        threading.Thread(target=self._first, daemon=True).start()

    def _first(self):
        try:
            platforms.current.go_first(self._p.pid)
        except Exception as e:  # noqa: BLE001 — whatever the system says to it
            print(f"voice control: no priority: {type(e).__name__}: {e}", file=sys.stderr, flush=True)

    def hear(self, pcm, cancel):
        """-> the text; Cancelled - at once, the process gives its pass up by itself; RuntimeError - no text of it here."""
        before, no = self._no, self._ask(pcm)
        while True:
            got = self._next()
            if got and got["id"] == no:
                if "text" in got:
                    return got["text"]
                raise RuntimeError(got["none"])
            if cancel.is_set():
                self._cancel(no)
                raise stream.Cancelled
            if not got and before:
                self._cancel(before)   # one given up before: a pass that was just beginning may have missed the word of it


class Warm:
    """The model of one talk."""

    def __init__(self, state, record):
        self._state, self._record = state, record
        self._lock = threading.Lock()
        self._ears, self._failed, self._over = None, 0, False
        _all.add(self)
        self._ready()

    def hear(self, pcm, cancel, until):
        """The sound -> its text, None - the command is to make it out. until - the moment of time.monotonic() its text is
        needed by."""
        ears = self._ready()
        got = why = None
        if ears:
            late = threading.Timer(max(0.0, until - time.monotonic()) * LATE, ears.stop, ("late",))   # (it frees a write that waits, too)
            late.daemon = True
            late.start()
            try:
                got = ears.hear(pcm, cancel)
            except RuntimeError as e:
                why = str(e)
            finally:
                late.cancel()
        if self._over or cancel.is_set():
            raise stream.Cancelled
        if why:
            print(f"voice control: the loaded model gave no text ({why}), the command makes it out", file=sys.stderr, flush=True)
        self._failed = self._failed + 1 if got is None else 0
        return got

    def stop(self):
        with self._lock:
            self._over, ears, self._ears = True, self._ears, None
        if ears:
            ears.stop()

    def _ready(self):
        """The process that hears, a new one when the last is over; None - there is none to be had."""
        with self._lock:
            if self._over:
                raise stream.Cancelled
            if self._failed >= FAILS:
                if self._ears:
                    self._ears.stop()
                return None
            if self._ears is None or self._ears.off:
                self._ears = None
                try:
                    self._ears = _Ears(self._state, self._record)
                except OSError as e:
                    print(f"voice control: the model's process did not start: {e}", file=sys.stderr, flush=True)
            return self._ears


class Process(held.Process):
    threads = 4   # as the command has: a phrase is waited for
    _free = 0.0   # the moment the lock may be taken again

    @contextlib.contextmanager
    def turn(self, no):
        with contextlib.ExitStack() as lock:
            while True:
                if self.gone(no) or no is None and not self.asked.empty():   # (the first load gives way to the first request)
                    raise stream.Cancelled
                left = self._free - time.monotonic()
                try:
                    if left <= 0:
                        lock.enter_context(super().turn(no))
                        break
                except TimeoutError:
                    left = held.LOOK
                time.sleep(min(left, held.LOOK))
            yield
        if not self.gone(no):   # (after a pass given up the next one is the end of a phrase: at once)
            self._free = time.monotonic() + REST


if __name__ == "__main__":
    sys.exit(held.serve(Process, sys.argv[1:]))
