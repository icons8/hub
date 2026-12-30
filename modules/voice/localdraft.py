#!/usr/bin/env python3
"""The draft of a recording by the built-in model: the ears of modules/voice/draft.py, and the process behind them.

The process lives only while the recording goes and holds the model that gives the exact text (modules/voice/local.py, the
same detector), loaded once; what goes in and out of it is in modules/voice/held.py.

It gives way to every other recording of the hub. `voice.lock` is taken for one pass and never waited for: held by another —
the pass is skipped (busy). After a pass the lock stays free for as long as the pass took, so whoever waits for it gets it
after one pass at most. The model's record is read under the lock at each pass: the model was switched — the draft ends.
Three passes in a row with a median over SLOW — it ends too: this machine is too slow for it.

The stdlib only, no imports of the hub besides platforms and the voice module (the process runs as a script)."""
import os
import statistics
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if __name__ == "__main__":
    sys.path.insert(0, REPO)

from modules.voice import held, local, stream  # noqa: E402 — the path above

MODELS = ("gigaam-v3-e2e-rnnt", "parakeet-ultra")   # the models whose passes are quick enough for a draft, each measured
SLOW, PASSES = 2.5, 3   # s: the median of so many last passes over it — no draft on this machine (12 s of sound take 0.8, on a machine four
                        # times as busy as it has cores 1.7: an earlier mark of 1.5 stopped the words in the middle of a dictation)
LOOK = held.LOOK        # s between looks at a cancel while the lock is left to the others
Process = held.Process


def source(_cfg, state=None):
    """draft.SOURCES: the model installed here gives a draft → a function that opens its ears; else None."""
    from modules.voice import transcribe
    state = transcribe._state(state)
    return (lambda: Ears(state)) if ((state and local.read_record(state)) or {}).get("model") in MODELS else None


class Ears(held.Held):
    """The hub's side: one process, one request at a time."""

    def __init__(self, state):
        self.passes = []   # s each pass took
        self._free = 0.0
        super().__init__(__file__, state)

    def hear(self, pcm, cancel, until):
        """The sound → its text (stream.Stream asks). A pass that was skipped is TooMany: fewer requests, please."""
        self._rest(cancel)
        got = self._answer(self._ask(pcm), cancel, until)
        self._took(got)
        if "text" in got:
            return got["text"]
        raise {"busy": stream.TooMany, "cancelled": stream.Cancelled}.get(got["none"], RuntimeError)(got["none"])

    def _rest(self, cancel):
        """The lock stays free after a pass for as long as the pass took."""
        while (left := self._free - time.monotonic()) > 0 and not self.off:
            if cancel.wait(min(left, LOOK)):
                raise stream.Cancelled
        if self.off:
            raise RuntimeError(self.off)

    def _answer(self, no, cancel, until):
        while True:
            got = self._next()
            if got and got["id"] == no:
                return got
            if not got and (cancel.is_set() or time.monotonic() >= until):
                self._cancel(no)   # each time: a pass just begun forgets the first

    def _took(self, got):
        took = got.get("took", 0.0)
        self._free = time.monotonic() + took
        if "text" in got or took > SLOW:   # a pass stopped halfway tells only that it was slow, never that it was quick
            self.passes.append(took)
        if len(self.passes) >= PASSES and statistics.median(self.passes[-PASSES:]) > SLOW:
            self.stop("slow")


if __name__ == "__main__":
    sys.exit(held.serve(Process, sys.argv[1:]))
