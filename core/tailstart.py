"""The page's reader (core/tail.Tail) right after a start: from the last checkpoint, also when other code made it.

A checkpoint (core/reader_cache.py) is a whole reader, and one of the same code is taken as it is. But the hub restarts
its page mostly because the code changed: every such start read the day's journal from its first line, 10-40 s, with an
empty page on the owner's screen all that time. So a checkpoint of other code is taken too, for the time being: the page
has its list and every feed in seconds, and the state is the core's (Tail.adopt_core_state), as `hub show` does it
(core/tail.cached). Only the rows of the feeds are as the earlier code made them, and for as long as it takes to make
them anew: a thread folds the journal into a second reader by this code (renew), aside, without the read lock, and puts
it in place of the first one. The new reader has an epoch of its own: the page asks for its open feed again."""
import io
import json
import os
import sys
import threading
import time

from core import journal, reducer, tailwait, views
from core.hold import Hold

SYSTEM = (OSError, MemoryError)   # as core/tail.SYSTEM: a failure of the machine, tried again
SLICE = 200    # events folded in a row before the page's requests get their turn
BREATH = 0.02  # s: that turn
AGAIN = 1.0    # s before the next try after a rotation: the tail's own read goes on into the new journal first
UNMADE = 600.0  # s before the next try after a failure of this code on a reader with no feeds: the read takes a minute
PAUSE = 60.0   # s before the next try after a failure of the machine (no memory, too many open files)


def restore(tail):
    """At the reader's first read: its checkpoint, if there is one -> whether it was taken. tail.foreign is the reader
    then, when it is of other code: while it is the tail's reader, it is to be made anew (renew)."""
    if not tail.checkpoint or tail.checkpoint_tried:
        return False
    tail.checkpoint_tried = True
    saved = tail.checkpoint.load()
    if saved is None:
        return False
    reader, offset, ino, exact = saved
    if not exact:
        try:   # the lines after it fold on a state with this code's keys, until the core's own takes its place
            reader.state = reducer.loaded({**reducer.empty(), **reader.state})
        except SYSTEM:
            raise
        except Exception as e:  # noqa: BLE001 — this code cannot work on what the other one saved: the journal from its start
            _say("the checkpoint of other code is not usable", e)
            return False
        tail.foreign = reader
    reader.epoch = tail.reader.epoch   # a restarted web invalidates clients' old timeline revisions
    tail.reader, tail.offset, tail.ino, tail.fresh, tail.had = reader, offset, ino, False, True
    return True


def capture(tail, fed):
    """Tail.poll, under the read lock: what Checkpoint.write is to save, or None. A reader just made anew is saved
    without waiting for an event (a quiet hub's too); one with no feeds yet never is."""
    save = tail.checkpoint
    if not save or not tail.ready or tailwait.is_bare(tail) or not (fed or save.next_write == 0.0):
        return None
    return save.capture(tail.reader, tail.offset, tail.ino, foreign(tail))


def foreign(tail):
    return tail.foreign is not None and tail.foreign is tail.reader


class Bare(views.Reader):
    """The core's state and no feeds yet: what only the whole journal tells — a feed, who wrote to whom, a refusal it does
    not know of — is "later" (tailwait.Busy), not empty and not "no". What it has read since is in its own feeds, for the
    snapshot; whoever takes them from outside asks tailwait.feeds."""
    bare = True

    def timeline(self, name, since=0, epoch=None):
        raise tailwait.Busy()

    def flow_since(self, seq):
        raise tailwait.Busy()

    def refusal(self, *a, **kw):
        got = super().refusal(*a, **kw)
        if got is None:
            raise tailwait.Busy()
        return got


def bare(tail, ino, light=False):
    """tail.ino becomes ino, the journal about to be read. Nothing is shown yet and no checkpoint fits: the list, the cards and the statuses are the core's own (its state file and the
    journal after it) from the first second, and the feeds come once a thread has read the journal (renew) — a page
    that waited for them said "No sessions" for minutes on a big hub. False — no state file that fits: the journal
    from its start, and the page says it is loading (core/tailwait.py)."""
    tail.ino = ino
    if light or tail.offset or tail.published or not tail.checkpoint:
        return False
    was, tail.reader = tail.reader, Bare()
    if not tail.take_core(ino):
        tail.reader = was
        return False
    tail.foreign = tail.core_of = tail.reader
    return True


def poll(tail):
    """Tail._poll for the reader's own thread. A reader of other code this code fails on is dropped, and the journal is
    read from its start: otherwise the page would stay empty, and so would every next start on that checkpoint."""
    try:
        return tail._poll()
    except SYSTEM:
        raise
    except Exception as e:  # noqa: BLE001
        if not foreign(tail):
            raise
        _say("the reader of other code is dropped", e)
        tail.reader, tail.offset, tail.ready, tail.fresh, tail.hold = views.Reader(), 0, False, True, Hold()
        tail.foreign = tail.core_of = None   # and let go: it is hundreds of MB on a big hub
        return tail._poll()


def renew(tail, stop):
    """After a read of the reader's own thread: the thread that makes a reader of other code anew, once."""
    if not tail.renewing and tail.ready and foreign(tail):
        tail.renewing = True
        threading.Thread(target=_renew, args=(tail, stop), daemon=True, name="reader-renew").start()


def _renew(tail, stop):
    while foreign(tail) and not stop.is_set():
        pause = AGAIN
        try:
            if renewed(tail, stop):
                return
        except SYSTEM as e:
            _say("not made anew yet, again in a minute", e)
            pause = PAUSE
        except Exception as e:  # noqa: BLE001 — the reader in place goes on: its state is right, its rows are the earlier code's
            _say("not made anew", e)
            if not tailwait.is_bare(tail):
                return
            tail.unmade, tail.unmade_at = repr(e), time.time()   # it has none: the page says so (Tail.health), and it is
            pause = UNMADE                                       # tried again, for there are no chats until it is made
        stop.wait(pause)
    tail.foreign = None   # the tail has read the journal anew itself: the one of other code is let go


def _say(what, e):
    sys.stderr.write(f"journal reader after the start: {what} - {e!r}\n")


def renewed(tail, stop):
    """The journal folded from its start by this code, up to the place the tail stands at, in place of tail.reader.
    False — the journal was rotated under it, a stop, or it is not needed any more (the tail has read the journal anew
    itself: another language, a journal it could not go on into)."""
    with tail.reading:
        was, end, ino = tail.reader, tail.offset, tail.ino
    reader = views.Reader()
    if not _fold(reader, tail.path, ino, 0, end, stop):
        return False
    with tail.reading:
        if tail.reader is not was or tail.ino != ino or stop.is_set() \
                or not _fold(reader, tail.path, ino, end, tail.offset):
            return False
        if tail.core_of is was:   # it is at the same place, and the core's own
            reader.state = was.state
            tail.core_of = reader
        if tail.rows:   # whoever holds the row of a running step gets the one its end will come to (core/library.py)
            # a reader that had no feeds knew no row of a step begun before it: all of them, the library keeps each once
            tail.rows([(it.get("session"), it) for it in list(reader.tools.values())] if not tailwait.is_bare(tail)
                      else [(who, it) for who, line in reader.timelines.items() for it in line])
        tail.reader, tail.foreign = reader, None   # the earlier one is let go: it is hundreds of MB on a big hub
        tail.adopted += 1   # the snapshot changes with no new event: the streams see it by this (Tail.rev)
        tail.checkpoint.next_write = 0.0
        tail._publish(True)
        return True


def _fold(reader, path, ino, start, end, stop=None):
    """The lines of journal file ino from start to end into the reader; every one of them is settled: the tail has read
    past them. The file is closed before the fold (Windows does not rotate an open one). stop — in slices, with a breath
    between them for the page's requests. False — another file or a stop."""
    with open(path, "rb") as f:
        if os.fstat(f.fileno()).st_ino != ino:
            return False
        f.seek(start)
        data = f.read(end - start)
    if len(data) != end - start:
        return False   # cut short
    events = []
    for line in io.BytesIO(data):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        # a rejection goes with the fact before it: the fold learns a fact's verdict from its next line
        if stop is not None and len(events) >= SLICE and event.get("type") != "core.rejected":
            reader.feed_all(events, last="accepted")
            events = []
            if stop.wait(BREATH):
                return False
        events.append(event)
    reader.feed_all(events, last="accepted")
    return journal.identity(path) == ino
