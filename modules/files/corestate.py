"""What "Files" knows of the core's state, and how it reads it. A request needs very little: the owner's language, the
sessions' names, states and folders, the tasks that have a spec (view_of). The state it comes from is tens of MB, so no
request reads the journal: one thread of the process follows it (CoreState.start), keeps one state, folds each event into
it in place and hands out a new small view. 12-28: every request, a script of the page too, read the journal on under
one lock with a copy of the whole state: 0.3-3 s each few seconds on a big hub, and after half an hour without requests
the first one folded all that had come meanwhile, up to a minute.

The thread shares the interpreter with the requests, so it works in small steps and gives way between them (_give_way).
Who may open what is not decided here: that is read from the settings and the sign-in files on every request.

Without the thread (the page's file library, a test) the caller reads the journal on itself."""
import contextlib
import gc
import json
import os
import re
import sys
import threading
import time

from core import i18n, journal, reducer, startsnap, tailfold

TICK = 1.0          # s between two looks at the journal
CHUNK = 1 << 20     # bytes of the journal read at once
BATCH = 1 << 20     # bytes of the journal folded between two views
STEP = 0.005        # s of folding after which the thread sleeps as long: the requests' turn
FIRST_WAIT = 5.0    # s a request waits for the first view after the start; then the language of the settings and the browser
RETRY_MAX = 60.0    # s between tries when the journal cannot be read
# the start of an event line as the journal writes it: which event it is, without parsing it (a snapshot is tens of MB)
HEAD = re.compile(rb'\{"seq":\s*(\d+),\s*"ts":\s*[\d.eE+-]+,\s*(?:"src":\s*"[^"]*",\s*)?"type":\s*"([^"]+)"')
HEAD_BYTES = 300
FOLDED = "core.snapshot, not read"   # stands for a snapshot of the state this reader has folded itself
THREAD_KINDS = {"message.received", "session.renamed", "turn.started", "turn.result", "permission.requested"}


def view_of(state):
    """What the requests take of the state, apart from it: the thread goes on changing the state."""
    return {
        "seq": state.get("seq", 0),
        "lang": i18n.lang_facts(state),
        "sessions": {n: {"name": s.get("name", n), "state": s.get("state"), "cwd": s.get("cwd"), "kind": s.get("kind"),
                         "background": bool(s.get("background"))} for n, s in state["sessions"].items()},
        "delegations": {n: {"id": d.get("id", n), "session": d.get("session"), "state": d.get("state"),
                            "created": d.get("created"), "spec": reducer.copy_state(d["spec"])}
                        for n, d in state["delegations"].items() if isinstance(d.get("spec"), dict)}}


def kind_of_line(line):
    """(seq, type) of an event line; (None, None): not an event."""
    m = HEAD.match(line[:HEAD_BYTES])
    if m:
        return int(m[1]), m[2].decode("utf-8", "replace")
    ev = parsed(line)
    return (ev.get("seq"), ev["type"]) if ev else (None, None)


def parsed(line):
    try:
        ev = json.loads(line)
    except ValueError:
        return None
    return ev if isinstance(ev, dict) and isinstance(ev.get("type"), str) else None


def from_snapshot(ev):
    """The state of a snapshot event nobody else holds: reducer.restore without its copy."""
    return reducer.loaded({**reducer.empty(), **ev["data"]["state"], "seq": ev.get("seq", 0)})


def has_state(ev):
    return ev["type"] == "core.snapshot" and bool((ev.get("data") or {}).get("state"))


class Refused(Exception):
    """The fold itself refused the journal's last event, and the state is half changed."""


class Replaced(Exception):
    """The journal was started anew while it was being read."""


class CoreState:
    """threads - who follows the comment threads as the journal is read (Files): thread_event(ev) for each event,
    thread_anew() before the journal is read from its start again, thread_due - the seqs it wants to see with the state as of them, thread_chain(state, ev) for those, thread_past(state,
    events) for those before the place the fold starts from, thread_sessions - the sessions with a thread."""

    def __init__(self, state_dir, threads):
        self.state_dir, self.threads = state_dir, threads
        self.path = os.path.join(state_dir, "journal.jsonl")
        self.view = view_of(reducer.empty())   # replaced whole: requests read it without a lock
        self._reading = threading.Lock()   # the state and the place in the journal: one reader
        self._state, self._ino, self._offset = None, None, 0
        self._shown = None   # what the view is of: (journal file, seq)
        self._doubted = None   # the seq of an event the fold refused with no word of the core: folded on a copy
        self._first = threading.Event()   # there is a view, or the first read failed
        self._turn = threading.Condition()   # _asked: requests for a read from now on; _done: the last one served
        self._asked = self._done = 0
        self._thread, self._gave_way, self._over = None, 0.0, False
        self._own = None   # how a periodic snapshot by this very code begins, None - not known: every snapshot is taken

    # --- for the requests --------------------------------------------------------------------------------------------
    def look(self):
        """The view of a moment ago: for a request that only shows."""
        if self._thread is None:
            self.read()
        else:
            self._first.wait(FIRST_WAIT)
        return self.view

    def now(self, wait):
        """The view with everything the journal holds at this moment, for an action and for what the last view has not
        got; None - the reading did not get there in `wait` seconds."""
        if self._thread is None:
            self.read()
            return self.view
        with self._turn:
            self._asked += 1
            mine = self._asked
            self._turn.notify_all()
            return self.view if self._turn.wait_for(lambda: self._done >= mine, wait) else None

    # --- the thread ----------------------------------------------------------------------------------------------------
    def start(self):
        code = startsnap.mark().get("code")
        self._own = code and b'"why":"periodic","code":"%s"' % code.encode()
        self._thread = threading.Thread(target=self._follow, name="files-journal", daemon=True)
        self._thread.start()

    def stop(self):
        with self._turn:
            self._over = True
            self._turn.notify_all()

    def _follow(self):
        pause = TICK
        while not self._over:
            with self._turn:
                asked = self._asked
            try:
                self.read()
            except Exception as e:  # noqa: BLE001 — a thread that died would leave the view as it is for good
                print(f"files: the journal was not read — {type(e).__name__}: {e}", file=sys.stderr, flush=True)
                self._first.set()
                wait, pause = pause, min(pause * 2, RETRY_MAX)
            else:
                wait = pause = TICK
                with self._turn:
                    self._done = asked
                    self._turn.notify_all()
            with self._turn:   # a request wakes it after a failure too
                self._turn.wait_for(lambda: self._over or self._asked > asked, wait)

    def _give_way(self):
        if self._thread is not threading.current_thread():
            return
        if time.monotonic() - self._gave_way > STEP:
            time.sleep(STEP)
            self._gave_way = time.monotonic()

    # --- the journal ---------------------------------------------------------------------------------------------------
    def read(self):
        """Fold what the journal has got since the last read; the first time, and after the journal was started anew
        (journal.rotate), from the core's state file."""
        with self._reading:
            while True:
                try:
                    return self._read()
                except (Refused, Replaced):
                    self._state = None
                except FileNotFoundError:
                    return self._first.set()
                except BaseException:
                    self._state = None   # it may be half changed: the next read starts anew
                    raise

    def _read(self):
        with open(self.path, "rb") as f:
            ino = os.fstat(f.fileno()).st_ino
        if self._state is None or ino != self._ino:
            self._ino = ino
            self._begin()
        while self._batch():
            self._publish()
        self._publish(whole=True)

    def _lines(self, at):
        """(offset, line) of the whole lines from offset at to the end; one hubd is writing is not among them. The file is
        open for the read of a CHUNK alone, not for the parsing and the fold: on Windows hubd cannot put a new journal in
        the place of one somebody holds open."""
        while True:
            lines, size = [], 0
            with open(self.path, "rb") as f:
                if os.fstat(f.fileno()).st_ino != self._ino:
                    raise Replaced
                f.seek(at)
                while size < CHUNK and (line := f.readline()).endswith(b"\n"):
                    lines.append(line)
                    size += len(line)
            if not lines:
                return
            lines.reverse()
            while lines:   # each let go as it is taken: a snapshot is tens of MB
                line = lines.pop()
                yield at, line
                at += len(line)
                self._give_way()

    def _publish(self, whole=False):
        """A new view, if there is anything new. Part of the way (whole=False) - not one older than the requests have."""
        shown = (self._ino, self._state.get("seq", 0))   # a journal started anew counts from its own number
        if shown != self._shown and (whole or shown[1] > self.view["seq"]):
            self.view, self._shown = view_of(self._state), shown
        self._first.set()

    def _begin(self):
        self.threads.thread_anew()
        self._let_go()   # the earlier one goes before the next is read: not two of them in memory
        with self._loading():
            state, offset = self._saved() or self._snapshot() or (reducer.empty(), 0)
        if not self._first.is_set():   # the language of the page's first request does not wait for the rest
            self.view = view_of(state)
            self._first.set()
        self._past(offset, state)
        self._state, self._offset = state, offset

    @contextlib.contextmanager
    def _loading(self):
        """A state comes: millions of objects that stay. The garbage collector does not walk them, now or later - it would
        stop the requests for that. Only in the process of "Files" itself."""
        if self._thread is not threading.current_thread():
            yield
            return
        gc.disable()
        try:
            yield
            gc.freeze()
        finally:
            gc.enable()

    def _let_go(self):
        """The state out of memory, in small steps: freed at once, its millions of objects stop the requests too."""
        old, self._state = self._state, None
        for part in (old or {}).values():
            while isinstance(part, dict) and part:
                part.popitem()
                self._give_way()

    def _saved(self):
        """(state, offset) of the state file, or None when it is not of this journal: the state the commands start from.
        A periodic snapshot is written only after the journal grew by the weight of the state, so on a big hub the last
        snapshot lags by tens of thousands of events, and folding them from it took 34 s."""
        try:
            snap = journal.read_state_file(self.state_dir)
            if not journal.joins(snap, self.path):
                return None
            return reducer.loaded({**reducer.empty(), **snap["state"], "seq": snap["seq"]}), snap["offset"]
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _snapshot(self):
        """(state, offset after it) of the journal's last snapshot, or None."""
        places = [at for at, line in self._lines(0) if kind_of_line(line)[1] == "core.snapshot"]
        for place in reversed(places):
            at, line = next(self._lines(place))
            ev = parsed(line)
            if ev and has_state(ev):
                return from_snapshot(ev), at + len(line)
        return None

    def _past(self, end, state):
        """The comment threads of the events before the place the fold starts from. Only the few kinds they are made of are
        parsed, and none until the first thread message."""
        kept = []
        for at, line in self._lines(0):
            if at >= end:
                break
            kind = kind_of_line(line)[1]
            if kind not in THREAD_KINDS or not self.threads.thread_sessions and not (
                    kind == "message.received" and b'"comment"' in line):
                continue
            ev = parsed(line)
            if ev:
                self.threads.thread_event(ev)
                if kind == "turn.started" or ev.get("seq") in self.threads.thread_due:
                    kept.append(ev)
        self.threads.thread_past(state, kept)
        self.threads.thread_due.clear()

    def _events(self):
        """(events, offset after them, the event after them) of the next BATCH; the one after them, None at the journal's
        end, only says whether the core rejected the last (reducer.verdicts)."""
        events, end, seq = [], self._offset, self._state.get("seq", 0)
        for at, line in self._lines(self._offset):
            n, kind = kind_of_line(line)
            if at - self._offset >= BATCH and kind:
                return events, end, parsed(line) if kind == "core.rejected" else {"seq": n, "type": kind}
            end = at + len(line)
            if kind == "core.snapshot" and n == seq + 1 and self._own and self._own in line[:HEAD_BYTES]:
                # the core's copy of the state folded here by the same code: not parsed, tens of MB. After an update of one
                # of the two processes the folds may differ, and the core's state is taken
                ev = {"seq": n, "type": FOLDED}
            else:
                ev = parsed(line)
            if ev:
                events.append(ev)
                seq = ev.get("seq", seq)
        return events, end, None

    def _batch(self):
        """Fold the next part of the journal; False - its end is reached."""
        events, end, ahead = self._events()
        for ev in events:
            self.threads.thread_event(ev)
        last = None if ahead else len(events) - 1
        for i, (ev, known) in enumerate(reducer.verdicts(events + ([ahead] if ahead else []), "accepted")):
            if i == len(events):
                break
            self._fold(ev, known, i == last)
            self._give_way()
        self.threads.thread_due.clear()
        self._offset = end
        return ahead is not None

    def _fold(self, ev, known, last):
        """One event, in place: nobody else holds the state. Only the journal's last event may have no word of the core on
        it yet; the fold refusing that one leaves the state half changed: it is read anew, and then that event goes on a copy."""
        if ev["type"] == FOLDED:
            self._state["seq"] = ev["seq"]
            return
        if has_state(ev):
            self._let_go()   # not the old state, the event's and the new one at once
            with self._loading():
                self._state = from_snapshot(ev)
            return
        doubted = last and known == "accepted" and ev.get("seq") == self._doubted
        self._state, why = tailfold.step(self._state, ev, None if doubted else known)
        if last and known == "accepted" and why is not None and not doubted:
            self._doubted = ev.get("seq")
            raise Refused(why)
        if ev.get("seq") in self.threads.thread_due and known != "rejected":
            self.threads.thread_chain(self._state, ev)
