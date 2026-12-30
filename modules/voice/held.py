"""The built-in model kept loaded in a process of its own, both sides of it: whoever makes the same recording out again and
again (the draft of a dictation, modules/voice/localdraft.py; a talk with voice control, modules/voice/warm.py) does not
start a program and load the model for every request.

    <localdraft.py | warm.py> --state <state folder> [--record <file>]
    stdin:  {"id": n, "bytes": b}\n and b bytes of 16 kHz 16-bit mono sound; {"cancel": n}\n - its text is not needed
    stdout: {"id": n, "text": …, "took": s} | {"id": n, "none": busy | cancelled | failed, "took": s} | {"off": why} |
            {"waits": n} | {"turn": n} (warm.py: the request waits for the lock another recording has; it has it now)

One request at a time is made out, in the order they came. `voice.lock` is held for one pass, never between them, and the
model's record is read under it at each pass: the model was switched or removed - the process ends. The end of stdin (the
hub is gone) ends it too, in the middle of a pass as well; the OS frees the lock.

How the two differ is what their own files say: how the lock is taken (turn), how many threads the engine has, and what the
hub's side makes of an answer.

The stdlib only, no imports of the hub besides platforms and the voice module (the process runs as a script)."""
import json
import os
import queue
import subprocess
import sys
import threading
import time

import platforms
from modules.voice import local, stream

LOOK = 0.05   # s between looks at a cancel while an answer is awaited


def go_first(proc):
    """What a person waits for right now is made out before the tests and builds of the sessions (platforms: go_first). In a
    thread: the system's answer holds nobody up, and with a refusal the process hears as it did."""
    def ask():
        try:
            platforms.current.go_first(proc.pid)
        except Exception as e:  # noqa: BLE001 — whatever the system says to it
            print(f"voice: no priority: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    threading.Thread(target=ask, daemon=True).start()


class Held:
    """The hub's side: the process of `script` and the way to it."""

    def __init__(self, script, state, *more):
        self.off = ""   # stopped | changed | died | what stop() was told; "" - it hears
        self._no, self._answers = 0, queue.Queue()
        self._lock = threading.Lock()
        self._p = subprocess.Popen([sys.executable, os.path.abspath(script), "--state", state, *more], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **platforms.current.apart())
        go_first(self._p)
        threading.Thread(target=self._read, daemon=True).start()

    def stop(self, why="stopped"):
        with self._lock:
            self.off = self.off or why
            if self._p.returncode is None:
                try:
                    platforms.current.kill_detached(self._p, hard=True)
                except OSError:
                    self._p.kill()
                self._p.wait()

    def _ask(self, pcm):
        """The sound goes to the process; -> the number of the request."""
        self._no += 1
        self._send(json.dumps({"id": self._no, "bytes": len(pcm)}).encode() + b"\n" + pcm)
        return self._no

    def _cancel(self, no):
        self._send(json.dumps({"cancel": no}).encode() + b"\n")

    def _send(self, data):
        try:
            self._p.stdin.write(data)
            self._p.stdin.flush()
        except (OSError, ValueError):
            self.stop("died")
            raise RuntimeError(self.off) from None

    def _next(self):
        """The next answer of the process, None - there was none for a moment; RuntimeError - there will be none."""
        try:
            got = self._answers.get(timeout=LOOK)
        except queue.Empty:
            return None
        if got is None:
            raise RuntimeError(self.off)
        return got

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
    threads = 2   # of the engine: on a busy machine a pass takes as long with two as with four, and half the processor

    def __init__(self, state, inp, tell, record=local.RECORD):
        self.state, self.inp, self.tell, self.record = state, inp, tell, record
        self.asked, self.dropped = queue.Queue(), 0
        self.doing, self.guard = None, threading.Lock()   # the request whose pass goes on: a cancel is for that one, never for the next
        self.rec = self.vad = self.session = None

    def read(self):
        """stdin, in a thread of its own: a cancel comes in the middle of a pass."""
        while line := self.inp.readline():
            head = json.loads(line)
            if "cancel" in head:
                self.dropped = max(self.dropped, head["cancel"])
                with self.guard:
                    if self.session and self.doing == head["cancel"]:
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

    def turn(self, _no):
        """The lock for one pass: not waited for. Held by another - TimeoutError, and the pass is skipped (busy)."""
        return platforms.current.exclusive(os.path.join(local.runtime(self.state), local.LOCK), timeout=0)

    def one(self, no, pcm):
        """One pass under the lock; → why the process ends, None — it goes on."""
        began, out = time.monotonic(), None
        self.does(no)
        try:
            with self.turn(no):
                began = time.monotonic()
                rec = local.installed(self.state, self.record)
                if rec is None or self.rec not in (None, rec):
                    return "changed"
                self.load(rec)
                out = {"text": self.text(no, pcm)} if no else None
        except TimeoutError:
            out = {"none": "busy"}
        except stream.Cancelled:
            out = {"none": "cancelled"}
        except Exception:  # noqa: BLE001 — the engine's errors; its Aborted too
            if self.session is None:
                return "died"   # the model does not load: the exact recognition will say why
            out = {"none": "cancelled" if self.gone(no) else "failed"}
        self.does(None)
        if no:
            self.tell({"id": no, **out, "took": 0.0 if out.get("none") == "busy" else round(time.monotonic() - began, 3)})
        return None

    def does(self, no):
        with self.guard:
            self.doing = no

    def gone(self, no):
        """Nobody waits for this request any more."""
        return no is not None and no <= self.dropped

    def load(self, rec):
        if self.session is None:
            tc = local.engine(rec)
            self.rec, self.vad = rec, tc.Model(rec["vad_file"], backend="cpu").vad_session()
            self.session = tc.Model(rec["model_file"], backend="cpu").session(n_threads=min(self.threads, local.threads()))

    def text(self, no, pcm):
        x = local.floats(pcm)
        said = []
        for piece in local.speech(self.vad, x, self.rec.get("model") in local.WHOLE):   # (as voice control has it: a short piece heard alone is taken for another language)
            if self.gone(no):
                raise stream.Cancelled
            said.append(local.said(self.session, self.rec, x, [piece]))
        return " ".join(t for t in said if t)


def serve(process, argv):
    """The process of a script: main(argv) of localdraft.py and warm.py."""
    opts = dict(zip(argv[::2], argv[1::2]))
    if len(argv) % 2 or "--state" not in opts or set(opts) - {"--state", "--record"}:
        print("usage: --state <dir> [--record <file>]", file=sys.stderr)
        return 2
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)   # whatever the engine prints does not get between the answers

    def tell(obj):
        print(json.dumps(obj), file=out, flush=True)
    process(opts["--state"], sys.stdin.buffer, tell, opts.get("--record") or local.RECORD).run()
    return 0
