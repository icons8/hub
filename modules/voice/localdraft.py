#!/usr/bin/env python3
"""The draft of a recording by the built-in model: the ears of modules/voice/draft.py, and the process behind them.

The process lives only while the recording goes and holds the model that gives the exact text (modules/voice/local.py, the
same detector), loaded once:

    localdraft.py --state <state folder>
    stdin:  {"id": n, "bytes": b}\\n and b bytes of 16 kHz 16-bit mono sound; {"cancel": n}\\n — its text is not needed
    stdout: {"id": n, "text": …, "took": s} | {"id": n, "none": busy | cancelled | failed, "took": s} | {"off": why}

It gives way to every other recording of the hub. `voice.lock` is taken for one pass and never waited for: held by another —
the pass is skipped (busy). After a pass the lock stays free for as long as the pass took, so whoever waits for it gets it
after one pass at most. The model's record is read under the lock at each pass: the model was switched — the draft ends.
Three passes in a row with a median over SLOW — it ends too: this machine is too slow for it. The end of stdin (the hub
is gone) ends the process, in the middle of a pass as well; the OS frees the lock.

The stdlib only, no imports of the hub besides platforms and the voice module (the process runs as a script)."""
import json
import os
import queue
import statistics
import subprocess
import sys
import threading
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if __name__ == "__main__":
    sys.path.insert(0, REPO)

import platforms  # noqa: E402 — the path above
from modules.voice import local, stream  # noqa: E402

MODELS = ("gigaam-v3-e2e-rnnt", "parakeet-ultra")   # the models whose passes are quick enough for a draft, each measured
THREADS = 2             # of the engine: on a busy machine a pass takes as long with two as with four, and half the processor
SLOW, PASSES = 2.5, 3   # s: the median of so many last passes over it — no draft on this machine (12 s of sound take 0.8, on a machine four
                        # times as busy as it has cores 1.7: an earlier mark of 1.5 stopped the words in the middle of a dictation)
LOOK = 0.05             # s between looks at a cancel while an answer is awaited


def source(_cfg, state=None):
    """draft.SOURCES: the model installed here gives a draft → a function that opens its ears; else None."""
    from modules.voice import transcribe
    state = transcribe._state(state)
    return (lambda: Ears(state)) if ((state and local.read_record(state)) or {}).get("model") in MODELS else None


class Ears:
    """The hub's side: one process, one request at a time."""

    def __init__(self, state):
        self.off = ""   # stopped | slow | changed | died; "" — it hears
        self.passes = []   # s each pass took
        self._no, self._free, self._answers = 0, 0.0, queue.Queue()
        self._lock = threading.Lock()
        self._p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--state", state], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **platforms.current.apart())
        threading.Thread(target=self._read, daemon=True).start()

    def hear(self, pcm, cancel, until):
        """The sound → its text (stream.Stream asks). A pass that was skipped is TooMany: fewer requests, please."""
        self._rest(cancel)
        self._no += 1
        self._send(json.dumps({"id": self._no, "bytes": len(pcm)}).encode() + b"\n" + pcm)
        got = self._answer(cancel, until)
        self._took(got)
        if "text" in got:
            return got["text"]
        raise {"busy": stream.TooMany, "cancelled": stream.Cancelled}.get(got["none"], RuntimeError)(got["none"])

    def stop(self, why="stopped"):
        with self._lock:
            self.off = self.off or why
            if self._p.returncode is None:
                try:
                    platforms.current.kill_detached(self._p, hard=True)
                except OSError:
                    self._p.kill()
                self._p.wait()

    def _rest(self, cancel):
        """The lock stays free after a pass for as long as the pass took."""
        while (left := self._free - time.monotonic()) > 0 and not self.off:
            if cancel.wait(min(left, LOOK)):
                raise stream.Cancelled
        if self.off:
            raise RuntimeError(self.off)

    def _send(self, data):
        try:
            self._p.stdin.write(data)
            self._p.stdin.flush()
        except (OSError, ValueError):
            self.stop("died")
            raise RuntimeError(self.off) from None

    def _answer(self, cancel, until):
        while True:
            try:
                got = self._answers.get(timeout=LOOK)
            except queue.Empty:
                if cancel.is_set() or time.monotonic() >= until:
                    self._send(json.dumps({"cancel": self._no}).encode() + b"\n")   # each time: a pass just begun forgets the first
                continue
            if got is None:
                raise RuntimeError(self.off)
            if got["id"] == self._no:
                return got

    def _took(self, got):
        took = got.get("took", 0.0)
        self._free = time.monotonic() + took
        if "text" in got or took > SLOW:   # a pass stopped halfway tells only that it was slow, never that it was quick
            self.passes.append(took)
        if len(self.passes) >= PASSES and statistics.median(self.passes[-PASSES:]) > SLOW:
            self.stop("slow")

    def _read(self):
        why = "died"
        for line in self._p.stdout:
            try:
                got = json.loads(line)
            except ValueError:
                continue
            if "off" in got:
                why = got["off"]
            else:
                self._answers.put(got)
        self.stop(why)
        self._answers.put(None)
        for pipe in (self._p.stdin, self._p.stdout):   # the process is over: a write waiting in it has failed by now
            try:
                pipe.close()
            except OSError:
                pass   # what was not written yet has nobody to go to


class Process:
    """The other side: the model and its passes."""

    def __init__(self, state, inp, tell):
        self.state, self.inp, self.tell = state, inp, tell
        self.asked, self.dropped = queue.Queue(), 0
        self.rec = self.vad = self.session = None

    def read(self):
        """stdin, in a thread of its own: a cancel comes in the middle of a pass."""
        while line := self.inp.readline():
            head = json.loads(line)
            if "cancel" in head:
                self.dropped = head["cancel"]
                if self.session:
                    self.session.cancel()
            else:
                self.asked.put((head["id"], self.inp.read(head["bytes"])))
        os._exit(0)   # the hub is gone, or has no need of us: not a moment more of the lock

    def run(self):
        threading.Thread(target=self.read, daemon=True).start()
        why = self.one(None, b"")   # the model is loaded while the first words are being said
        while not why:
            why = self.one(*self.asked.get())
        self.tell({"off": why})

    def one(self, no, pcm):
        """One pass under the lock; → why the draft ends, None — it goes on."""
        began, out = time.monotonic(), None
        try:
            with platforms.current.exclusive(os.path.join(local.runtime(self.state), local.LOCK), timeout=0):
                began = time.monotonic()
                rec = local.installed(self.state)
                if rec is None or self.rec not in (None, rec):
                    return "changed"
                self.load(rec)
                out = {"text": self.text(no, pcm)} if no else None
        except TimeoutError:
            out = {"none": "busy"}
        except Exception:  # noqa: BLE001 — the engine's errors; its Aborted too
            if self.session is None:
                return "died"   # the model does not load: the exact recognition will say why
            out = {"none": "cancelled" if self.dropped == no else "failed"}
        if no:
            self.tell({"id": no, **out, "took": 0.0 if out.get("none") == "busy" else round(time.monotonic() - began, 3)})
        return None

    def load(self, rec):
        if self.session is None:
            tc = local.engine(rec)
            self.rec, self.vad = rec, tc.Model(rec["vad_file"], backend="cpu").vad_session()
            self.session = tc.Model(rec["model_file"], backend="cpu").session(n_threads=min(THREADS, local.threads()))

    def text(self, no, pcm):
        x = local.floats(pcm)
        said = []
        for piece in local.speech(self.vad, x, self.rec.get("model") in local.WHOLE):   # (as voice control has it: a short piece heard alone is taken for another language)
            if self.dropped == no:
                raise stream.Cancelled
            said.append(local.said(self.session, self.rec, x, [piece]))
        return " ".join(t for t in said if t)


def main(argv):
    if len(argv) != 2 or argv[0] != "--state":
        print("usage: localdraft.py --state <dir>", file=sys.stderr)
        return 2
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)   # whatever the engine prints does not get between the answers

    def tell(obj):
        print(json.dumps(obj), file=out, flush=True)
    Process(argv[1], sys.stdin.buffer, tell).run()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
