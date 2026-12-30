"""Live reading of the core journal - for processes next to hubd (the page, the schedule clock): they only read, and
write facts to the mailbox."""
import functools
import json
import os
import sys
import threading
import time

import platforms
from core import i18n, journal, readskip, reducer, tailstart, tailwait, views
from core.hold import Hold


ADOPT_EVERY = 300.0   # seconds between the comparisons of the page's state with the core's (adopt_core_state)
ADOPT_RETRY = 5.0     # ... when the core's state file is ahead of the page: the page will catch up
ADOPT_TRIES = 3       # ... when it could not be used (none, another journal): a few tries, then the usual interval again
RETRY = (1.0, 60.0)   # the pause after a failed read of the journal, doubled while the reads fail in a row, up to this
STALE = 300.0         # seconds one read may go on (once the first pass is over) before the reader counts as stuck
SYSTEM = (OSError, MemoryError)   # a read failed by the system (too many open files, memory): tried again


class Tail:
    """Reads the journal from where it stopped; whole lines only. Wakes waiters on changes."""

    # the first pass over the journal (from the start: startup, rotation of the wrong file, a language change) is done (set by poll) - until then page
    # requests that need a reader do not wait on the lock for minutes (25.10: 96 MB under swap - over 10 min), but answer "later" at once
    ready = False

    def __init__(self, path, lang=None, page=True, *, checkpoint=False, on_rotate=None):
        self.path = path
        # page - build the page snapshot (views.Reader.snapshot) on every new event. The schedule clock does not need it:
        # it only needs the core state (reader.state), and a snapshot costs 0.1 s of CPU on a big journal (26.10: more than
        # half of the clock's idle time)
        self.page = page
        # lang(state) -> the hub language: the core's captions (views) are in it; when it changes (a setting, the owner's
        # language) the process language is switched and the feeds are reread from the journal start: their captions were computed in the old one
        self.lang = lang
        self.reader = views.Reader()
        # i18n.lang_facts of the state: replaced whole, read without a lock; before the first journal read (tens of seconds
        # on a big one) - from the core state file, so the page is in the hub language from the first request
        self.lang_state = i18n.saved_state(os.path.dirname(path) or ".") if lang else None
        self.on_rotate = on_rotate   # called (no arguments) when the journal is started anew: the archive is already there
        self.rows = None   # called with [(session, feed row)] the reader made since the last read (Tail._feed)
        self.offset = 0
        self.hold = Hold()   # the journal's last line waits one read for its verdict
        self.changed = threading.Condition()
        self.snapshot = self.reader.snapshot() if page else None
        self.feed_posts = {}   # detached plugin posts from the latest completed publication; read-only
        self.feed_marks = {}   # what each channel of feed_posts was copied from (_feeds)
        self.records = {}   # state["modules"] of the same snapshot: whether modules are ready (core/modstate.view) - without the read lock
        self.dedup = {}     # state["web_dedup"] of the same snapshot: what the core accepted from the page (receipts) - without the read lock
        self.early, self.early_lock = (-1e9, None), threading.Lock()   # core_started: what the journal's end said, and when
        # run's last read failed with this (it is retried, run stays) or run died with it; None — the last read was good
        self.failed = None
        self.failed_since = None   # time.time() of the first of the failed reads in a row
        self.died = None           # run ended with this error
        self.poll_started = None   # time.monotonic() when run's read under way began
        self.started = None   # state["started"] of the same snapshot: when the core came up ("About the hub") - without the read lock
        # state["updates"] of the same snapshot (the last 20, with their notes): the "Updates" screen reads them through
        # /api/about - without the read lock, and during a re-read from the start it is the previous list, not an empty one
        self.updates = []
        self.reading = threading.Lock()
        # fresh - the reader has no journal yet: until the first whole line (startup) or after a reset (rotation of the wrong
        # file, a language change), until not a single line of the new file is read; had - the journal was read at least once (an
        # empty or missing file after that means the journal is being replaced mid-way, not an empty hub); published - a
        # snapshot from the journal is published
        self.fresh, self.had, self.published = True, False, False
        self.checkpoint = None
        self.checkpoint_tried = False
        self.foreign = None     # the reader of a checkpoint of other code: to be made anew (core/tailstart.py)
        self.renewing = False   # ... and the thread that does it was started
        self.unmade = self.unmade_at = None   # the feeds of a reader that has none yet could not be made: this error, when
        self.core_of = None     # the reader whose state was last found to be the core's (adopt_core_state)
        self.adopt_next = 0.0   # monotonic: when the state is compared with the core's next
        self.adopt_misses = 0   # the comparisons in a row that found no usable state file
        self.adopted = 0        # how many times the state was replaced by the core's (adopt_core_state)
        self.rev = 0            # (`adopted`, the reader's epoch) of the published snapshot: a replaced state or reader is no new event (the stream's key)
        if checkpoint:
            from core.reader_cache import Checkpoint
            self.checkpoint = Checkpoint(path)

    def poll(self):
        # the state file is read and parsed (tens of MB) outside the lock: page requests do not wait on it
        snap = None
        if self.ready and time.monotonic() >= self.adopt_next:
            try:
                snap = journal.read_state_file(os.path.dirname(self.path) or ".")
            except (OSError, ValueError):
                pass
        with self.reading:
            started = self._from_core()
            fed = tailstart.poll(self) or started
            # the pass from the start, if there was one, is over - if the reader already holds a journal: not "another rotation
            # happened while we were deciding" after a reset and not a new file without a single whole line (otherwise requests would take the empty reset reader)
            self.ready = not self.fresh
            if self.ready and time.monotonic() >= self.adopt_next and self.adopt_core_state(snap):
                fed = self._publish(True) or fed
            job = tailstart.capture(self, fed)
        if job:
            self.checkpoint.write(job)   # hashing the journal and writing the file - without holding page requests
        return fed

    def _from_core(self):
        """A reader that needs the state alone (page=False: the schedule clock) starts from the core's state file and the
        journal after it, as a command does (journal.load_state) — not from the journal's first line: that fold (two
        minutes of a whole core on a day of a busy hub) ended with the same state being taken in its place
        (adopt_core_state). False — it has started already, or no file fits this journal: read it from the start, as before."""
        if self.page or not self.fresh or self.offset or not self.take_core(journal.identity(self.path)):
            return False
        return self._publish(True)

    def take_core(self, ino):
        """The reader starts at the place of the core's state file, with its state -> whether there is one that fits
        journal ino."""
        try:
            snap = journal.read_state_file(os.path.dirname(self.path) or ".")
            if not journal.joins(snap, self.path) or journal.identity(self.path) != ino:
                return False
            state = reducer.loaded({**reducer.empty(), **snap["state"]})
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return False
        state["seq"] = snap["seq"]
        self.reader.state, self.offset, self.ino, self.fresh, self.had = state, snap["offset"], ino, False, True
        self.adopt_next = time.monotonic() + ADOPT_EVERY   # it is the core's own: compared after the usual interval
        return True

    EARLY_FOR = 10.0   # seconds an answer of the journal's end is kept (one read for every poll of that time)

    def core_started(self):
        """When the core came up: from the published snapshot; before the first pass over the journal is done — from the
        journal's end, where the start's own event is, while that pass is still going: the update's watchdog asks it
        (/api/about) and does not wait for a fold that takes minutes on a big journal of a machine that has just booted.
        A pass that failed for good (run ended with the error) gives None: the page that cannot read its journal is not
        a hub that came up; a read retried after an error of the system is a slow pass, not that. A pass that hangs
        cannot be told from a slow one: no answer of its own, the hub's own checks (hub status) show it."""
        with self.changed:
            started, known = self.started, self.published
        if known:
            return started
        if self.died:
            return None
        with self.early_lock:   # one read for everyone who asks at once
            at, got = self.early
            if time.monotonic() - at > (self.EARLY_FOR if got is not None else 1.0):   # no start yet: look again soon
                got = journal.last_started(self.path)
                self.early = (time.monotonic(), got)
            return got

    BUSY = object()

    def peek(self, fn, wait, poll=False, settled=None):
        """fn(reader) under the read lock (poll - first read the journal tail, without rereading from the start). If the lock
        was not obtained within wait seconds - it is held by a reread of the journal from the start (startup, rotation of the wrong
        file, a language change: tens of seconds on a big one) - Tail.BUSY. The first pass over the journal (not ready) holds
        the lock to the end - BUSY at once, without waiting: the request does not hold a thread and a connection. settled -
        the number of a fact the caller knows the core accepted: the read does not hold it back (Hold)."""
        if not self.ready or not self.reading.acquire(timeout=wait):
            return self.BUSY
        try:
            if poll:
                self._poll(light=True, settled=settled)
            return fn(self.reader)
        except tailwait.Busy:   # it is not in a reader with no feeds yet (tailstart.Bare)
            return self.BUSY
        finally:
            self.reading.release()

    def _poll(self, light=False, settled=None):
        """light - only read the tail (from a page request): rereading the journal from the start (the first read, rotation
        of the wrong file, a language change) is the job of its own thread (run), not of a request."""
        restored = not light and tailstart.restore(self)
        ino = journal.identity(self.path)
        if light and (not self.offset or ino != getattr(self, "ino", ino)):
            return False
        went_on = restored
        if ino != getattr(self, "ino", ino):  # the journal was started anew (journal.rotate)
            if self.on_rotate:
                self.on_rotate()
            went_on = self._go_on(self.ino, ino)
            if not went_on:   # cannot continue - read the new one from the start
                self.reader, self.offset, self.ready, self.fresh = views.Reader(), 0, False, True
        want = None
        if not light and self.lang and self.offset and time.monotonic() - getattr(self, "lang_at", 0) >= 2:   # hub.json - not on every tick
            self.lang_at = time.monotonic()
            want = self.lang(self.reader.state)
        if want and want != i18n.current():
            i18n.use(want)
            self.reader, self.offset, self.ready, self.fresh = views.Reader(), 0, False, True
            went_on = False
        went_on |= tailstart.bare(self, ino, light)
        try:
            with open(self.path, "rb") as f:
                if os.fstat(f.fileno()).st_ino != ino:   # another rotation happened while we were deciding: this file - next time
                    return self._publish(went_on)
                f.seek(self.offset)
                chunk = f.read()
        except FileNotFoundError:
            self.fresh = self.fresh and self.had   # there is no journal and there was none - nothing to read
            return self._publish(went_on)
        end = chunk.rfind(b"\n")
        if end < 0:
            if not (chunk or self.offset or self.had):   # the empty journal of a new hub
                self.fresh, self.had = False, True
            if restored:
                self.adopt_core_state()
            return self._publish(went_on)
        events, took = self.hold.take(chunk, ino, self.offset, settled)
        if took:   # a whole line taken - not its only line held back: the reader has a journal
            self.fresh, self.had = False, True
        first = self.offset == 0
        self._feed(events, took)
        fed = bool(events)
        if (first and fed) or restored:
            self.adopt_core_state()
        return self._publish(fed or went_on)

    def _feed(self, events, took):
        """the events into the reader and the place past them — one step: a fold broken half-way by the system (too
        many open files on a file it reads) leaves a reader holding part of them, and the read tried again from the
        same place would fold that part twice. Such a reader is dropped and the journal read again from the start. Any
        other error is not tried again (run ends with it): the reader keeps what it had."""
        try:
            self._fold(events, last="accepted")
        except SYSTEM:
            self.reader, self.offset, self.ready, self.fresh, self.hold = views.Reader(), 0, False, True, Hold()
            raise
        self.offset += took

    def _fold(self, events, last=None):
        """Fold events into the reader; the feed rows they made go to rows (the files library, core/library.py): the
        reader keeps only a chat's last rows, a row it drops in a later read has been handed over. A row dropped inside
        the same read is not — that happens only on a read from the journal's start (startup, a language change, a
        reader dropped after a failed read), which the library's own read of the whole live journal covers, and the
        library keeps a row it has once. New rows are those numbered past the reader's count before
        (views.Reader.keys); a chat whose last row is older made none."""
        before = self.reader.keys
        self.reader.feed_all(events, last=last)
        if self.rows is None or self.reader.keys == before:
            return
        made = []
        for who, line in self.reader.timelines.items():
            for row in reversed(line):
                if row.get("k", 0) <= before:
                    break
                made.append((who, row))
        if made:
            self.rows(made)

    def _go_on(self, ino, now):
        """Rotation of the very file we were reading: read the archive on from our position and stand after what was carried
        over (journal.rotated_from) - the feeds stay the same, the carried-over part is not folded again. False - read the new one from the start."""
        if self.checkpoint and journal.scrubbed(self.path):
            return False   # hub journal scrub: the feeds in memory hold what was cleaned - the checkpoint must not write them back
        got = journal.go_on(self.path, ino, self.offset, now)
        if got is None:
            return False
        events, at = got   # next comes the "rotate" snapshot: state as the core's, the feeds stay
        try:
            self._fold(events)
        except SYSTEM:   # broken half-way by the system: not folded twice — the new journal from its start, its snapshot
            return False
        self.offset = at
        self.reader.drop_removed()   # the reader outlives the journal: do not accumulate the feeds of removed sessions
        return True

    def _publish(self, fed):
        if fed:
            self.lang_state = i18n.lang_facts(self.reader.state)   # the hub language - without a lock (the page, on every request)
            # build outside the snapshot lock: /api/snapshot and the page's threads take it under the same lock, and on a big
            # state under load the build would hold them
            st = self.reader.state
            # Published snapshots are read-only. Copy only histories whose revision changed:
            # a busy session must not allocate every sleeping session's nested rows again.
            snap = self.reader.snapshot(previous=self.snapshot) if self.page else None
            records = {k: dict(v) for k, v in (st.get("modules") or {}).items()}
            dedup = {k: dict(v) for k, v in (st.get("web_dedup") or {}).items()}
            updates = [dict(u) for u in (st.get("updates") or [])[-20:]]
            feeds = self._feeds(st) if self.page else {}   # only the page serves /api/feed
            with self.changed:
                self.feed_posts = feeds
                if self.page:
                    self.snapshot = snap
                self.records, self.dedup, self.started, self.updates = records, dedup, st.get("started"), updates
                self.rev = (self.adopted, self.reader.epoch)
                self.published = True
                self.changed.notify_all()
        return fed

    def _feeds(self, st):
        """Plugin channel posts detached from the reader: /api/feed serializes them while the reader folds the next batch.
        A channel only gets appended to and trimmed from the front, and a post never changes, so the same length, first
        and last post of the same reader (its object and epoch: a restored checkpoint keeps the epoch) mean the same posts - such a channel keeps its previous copy."""
        out, marks = {}, {}
        for k, posts in (st.get("feeds") or {}).items():
            marks[k] = (id(self.reader), self.reader.epoch, len(posts), posts and posts[0]["id"], posts and posts[-1]["id"])
            kept = self.feed_posts.get(k)
            out[k] = kept if kept is not None and self.feed_marks.get(k) == marks[k] else tuple(dict(p) for p in posts)
        self.feed_marks = marks
        return out

    def adopt_core_state(self, snap=None):
        """The state is the core's (the state file + the journal tail up to where this reader has read), not a recomputation
        of old history by today's rules (04.10: a fork was in an unclear state - after queue changes the page kept a message
        as "sending" for a fork that no longer existed in the core). The feeds stay from the journal. A file about a
        different position - as it was. It is repeated (ADOPT_EVERY): hubd decides by the code it started with, this process
        recomputes new events by its own, and after a core update that has not restarted hubd yet the two part (10.11: an
        accepted spec stayed a card "Spec is ready", the owner's words - "Sending", the core refusing the card's buttons).
        The comparison is at the place the reader stands at, not at the journal's end now: hubd writes all the time.
        True - the state was replaced."""
        seq = self.reader.state.get("seq")
        try:
            core = journal.state_at(os.path.dirname(self.path) or ".", seq, snap) if isinstance(seq, int) else None
        except Exception:  # noqa: BLE001 - a broken state file: the recomputation stays, as it always did
            core = None
        # a file that is ahead of what the page has read: soon again, the page catches up; one that does not fit (none,
        # another journal): a few tries, then the interval
        self.adopt_misses = self.adopt_misses + 1 if core is None else 0
        self.adopt_next = time.monotonic() + (ADOPT_RETRY if core is journal.AHEAD else
                                              ADOPT_EVERY if core is not None or self.adopt_misses >= ADOPT_TRIES
                                              else ADOPT_RETRY)
        if core is journal.AHEAD:
            core = None
        self.core_of = self.reader if core is not None else self.core_of
        if core is None or core == self.reader.state:
            return False
        self.reader.state = core
        self.adopted += 1
        return True

    def alerts_now(self):
        """Open notification reasons right now (core/owner.py alerts) - for the push module, only while it is on: they are not
        part of the snapshot on every event (push text for 50 notifications is milliseconds on every redraw)."""
        from core import owner
        with self.reading:
            now = time.time()
            key = (id(self.reader), self.reader.state.get("seq"), int(now // 60))   # the same state, the same minute
            if getattr(self, "_alerts", (None,))[0] != key:
                self._alerts = (key, owner.alerts(self.reader.state, now))
            return [dict(a) for a in self._alerts[1]]

    def awake_at(self, at, reason):
        """When a reminder of the open reason due at `at` would come: not in the owner's night, nor — but for an urgent
        question — in non-working hours (core/owner.py due). A push that waited for its server keeps the same hours
        (modules/web/push.py)."""
        from core import owner
        with self.reading:
            st = self.reader.state
            return owner._out_of_night(at, st["owner"]["tz"]) if reason in owner.loud_questions(st) \
                else owner._out_of_quiet(at, st["owner"])

    def run(self, stop, every=0.3):
        """Read the journal every `every` seconds until stop. A read the system failed (too many open files, a file
        being replaced, no memory) is tried again after RETRY's pause, not the end of the thread: a thread gone with one such error
        left a page that answered with the state of that moment for ever — no events, no cards, a reload did not help,
        nothing said so. Any other error is a bug that would come back on the same event: the thread ends with it, as
        before, and health() says it."""
        pause = RETRY[0]
        try:
            while not stop.is_set():
                try:
                    self._read_once()
                    tailstart.renew(self, stop)
                except SYSTEM as e:
                    self._failing(e, pause)
                    stop.wait(pause)
                    pause = min(pause * 2, RETRY[1])
                    continue
                pause = RETRY[0]
                stop.wait(every)
        except BaseException as e:   # the thread ends here: health() and core_started know it
            self.died = self.failed = repr(e)
            self.failed_since = self.failed_since or time.time()
            raise

    def _read_once(self):
        self.poll_started = time.monotonic()
        try:
            self.poll()
            if self.failed:   # what the failed read folded may not be published yet: publish it now
                with self.reading:
                    if self.ready:
                        self._publish(True)
                sys.stderr.write("journal reader: reading again\n")
                self.failed = self.failed_since = None
        finally:
            self.poll_started = None

    def _failing(self, e, pause):
        if repr(e) != self.failed:   # once per error, not on every retry
            import traceback
            sys.stderr.write(f"journal reader: {e!r}, again in {pause:.0f} s\n")
            traceback.print_exc()
        self.failed = repr(e)
        self.failed_since = self.failed_since or time.time()

    def health(self):
        """The reader of run for /api/health and the page: {"ok": True}, or {"ok": False, "error", "since"} — its
        reads fail (they are retried), run ended with an error, or one read has gone on for STALE seconds once the
        first pass was over (a read that hangs). A Tail with no run (a reader for one look) is ok."""
        if self.unmade and not self.failed and tailwait.is_bare(self):
            return {"ok": False, "error": self.unmade[:300], "since": self.unmade_at}
        if self.failed:
            return {"ok": False, "error": self.failed[:300], "since": self.failed_since}
        began = self.poll_started
        if self.ready and began is not None and time.monotonic() - began > STALE:
            return {"ok": False, "error": "stalled", "since": time.time() - (time.monotonic() - began)}
        skipped = readskip.skips(self.reader)   # events that made no row: a bug of this code, said beside the "ok"
        return {"ok": True, **({"skipped": skipped} if skipped else {})}


# --- hub show: the parsed journal sits next to it, the next call reads only what is new (07.10: 10.7 s on 14.7 MB) ---
CACHE = os.path.join("cache", "show.pickle")
SESSION_CACHE = os.path.join("cache", "show-session.pickle")   # a session reads English captions: its own parse
# the search reads the whole journal, not the last 400 rows of a feed: its own parse (one more file of the same size as the first)
FULL_CACHE = os.path.join("cache", "show-full.pickle")
FULL_SESSION_CACHE = os.path.join("cache", "show-full-session.pickle")
FULL_LIMIT = 10 ** 9   # rows of a feed kept: all of the journal (as history.parse keeps an archive's)
CACHE_KEY = os.path.join("cache", "show.key")   # pickle executes code on load: only a cache signed by this key is loaded


def _cache_key(state_dir):
    """The hub's own key for the cache (32 random bytes, 0600): created once."""
    path = os.path.join(state_dir, CACHE_KEY)
    try:
        with open(path, "rb") as f:
            key = f.read()
        if len(key) == 32:
            return key
    except FileNotFoundError:
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    key = os.urandom(32)
    tmp = f"{path}.{os.getpid()}.{key[:4].hex()}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key)
    platforms.current.replace(tmp, path)
    return key


# what a saved hub show reader is: raised when views.Reader or this file's layout changes so that an older one would read
# wrong (a field the code adds is caught by itself: _fits). Any other change of the code goes on with the saved reader —
# its rows stay as they were drawn, its state becomes the core's (_adopt). It was the code's mtime: every update of
# reducer.py or views.py threw the parse away, and a cold one took minutes on a big hub (12.26)
FORMAT = 2
ONE_AT_A_TIME = 300   # seconds a call waits for the one that parses (_alone)


def _code():
    """The code that folds and draws (its files' mtimes): a change means the saved reader's state is taken from the core."""
    from core import reducer
    stamp = []
    for mod in (views, reducer):
        try:
            stamp.append(os.stat(mod.__file__).st_mtime_ns)
        except (OSError, TypeError):
            stamp.append(None)
    return tuple(stamp)


def _state_stamp(state_dir):
    """The core's state file as written (mtime, size); None — there is none."""
    try:
        st = os.stat(os.path.join(state_dir, journal.STATE_FILE))
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def _fits(reader):
    """A saved reader has every field this code's Reader has (an older one lacks a new field: parse anew)."""
    return isinstance(reader, views.Reader) and set(vars(views.Reader())) <= set(vars(reader))


def _adopt(state_dir, reader):
    """The state of the core at the place the reader stands (the state file + the journal after it, folded by this code),
    as the page does (Tail.adopt_core_state): after a parse anew, after a code change (the saved fold was made by older
    code) and for a new state file at most every ADOPT_EVERY. A lean reader sets the removed sessions' records aside,
    and a fact that looks one up through another record (core.archived: the executor of a task) folds differently
    there with no refusal to tell it; the state the reader answers `hub show mN|dN` from is the core's again. False —
    no state file that fits (ahead of the reader, another journal): the next call tries again."""
    seq = reader.state.get("seq")
    try:
        core = journal.state_at(state_dir, seq) if isinstance(seq, int) else None
    except Exception:  # noqa: BLE001 - a broken state file: the reader's own fold stays
        core = None
    if not isinstance(core, dict):
        return False
    reader.state = core
    reader._shelve()
    return True


def _lines(path, offset, ino):
    """The whole lines of journal file ino from offset: (events, bytes taken); None — path is another file now (rotated
    since ino was taken: offset is a place in the other one). ino None — whatever file is there."""
    try:
        with open(path, "rb") as f:
            if ino is not None and os.fstat(f.fileno()).st_ino != ino:
                return None
            f.seek(offset)
            chunk = f.read()
    except FileNotFoundError:
        return [], 0
    end = chunk.rfind(b"\n") + 1   # whole lines only: a half-written one will be read next time
    events = []
    for line in chunk[:end].split(b"\n"):
        if line.strip():
            try:
                events.append(json.loads(line))
            except ValueError:
                pass
    return events, end


def _fresh(path, ino, full, code):
    """A parse anew: (reader, offset, adopted, changed) or None (rotated under it). Lean; a fact the core accepted that
    does not fold with the records set aside — once more keeping them all, and they lie aside again from the next
    snapshot on (a refusal by this code of what an older hubd accepted would otherwise make every parse a double one)."""
    for lean in (True, False):
        reader = views.Reader(limit=FULL_LIMIT if full else None, lean=lean)
        got = _lines(path, 0, ino)
        if got is None:
            return None
        events, end = got
        if events:
            reader.feed_all(events if full else views.recent(events))
        if not reader.diverged:
            break
    reader.lean = True
    return reader, end, (code, None, 0.0), bool(events)


def _mark(saved):
    """What the saved reader's state is: (the code that folded it, the core's state file it took or None, when)."""
    got = saved.get("adopted")
    return tuple(got) if isinstance(got, (tuple, list)) and len(got) == 3 else (None, None, 0.0)


def _go_on(state_dir, path, saved, ino, code, full):
    """The saved reader brought to the journal's end: (reader, offset, adopted, changed) or None — parse anew (another
    journal it cannot go on into, rotated under it, or a fact folded otherwise with records set aside)."""
    from core import reducer
    reader, offset, adopted, changed = saved["reader"], saved["offset"], _mark(saved), False
    skips = readskip.skips(reader)
    if saved["ino"] != ino:
        # hub journal scrub started this journal: what the reader carried over is not masked
        got = None if full or journal.scrubbed(path) else journal.go_on(path, saved["ino"], offset, ino)
        if got is None:
            return None
        events, offset = got   # next comes the "rotate" snapshot: the state is the core's, the feeds stay
        reader.feed_all(events)
        reader.drop_removed()
        changed = True
    if saved.get("holes") not in (None, readskip.stamp(1)):
        return None   # a line other code could not show: this one may
    if adopted[0] != code:
        # the code changed: the new lines fold on the core's state (its migrations, its new keys), not on what the older
        # code made of it; a state file ahead of the reader — the load every state goes through, the records aside too
        stamp = _state_stamp(state_dir)
        if stamp is not None and _adopt(state_dir, reader):
            adopted = (code, stamp, time.time())
        else:
            reader.state = reducer.loaded({**reducer.empty(), **reader.whole()})
            reader._shelve()
            adopted = (code, None, 0.0)
        changed = True
    got = _lines(path, offset, ino)
    if got is None:
        return None
    events, end = got
    if events:
        reader.feed_all(events)
    if reader.diverged or readskip.skips(reader) != skips:
        return None
    return reader, offset + end, adopted, changed or bool(events)


def _alone(parse):
    """One call at a time: with nothing saved yet each of the calls made meanwhile parsed the whole journal for itself
    (five of them, a gigabyte each, for minutes); now the first one does, and the rest go on from what it saved."""
    @functools.wraps(parse)
    def call(state_dir, full=False):
        lock = os.path.join(state_dir, "cache", "show.lock")
        try:
            os.makedirs(os.path.dirname(lock), exist_ok=True)
            os.close(os.open(lock, os.O_WRONLY | os.O_CREAT, 0o600))
            with platforms.current.exclusive(lock, timeout=ONE_AT_A_TIME):
                return parse(state_dir, full)
        except (OSError, TimeoutError):   # a folder it may not write into, a call that hangs: for itself, as before
            return parse(state_dir, full)
    return call


@_alone
def cached(state_dir, full=False, again=True):
    """The journal reader (views.Reader) with the feeds of all sessions as of now. full — every row the journal holds
    (`hub show --grep`): the feeds are not cut to the last TIMELINE_LIMIT rows and the fold starts at the journal's first
    line, not at the last snapshot (views.recent); without it the feeds are the recent ones (`hub show`), and the saved
    reader goes on across a rotation of the journal (journal.go_on, as the page's): the search would find the carried
    rows twice, in its feeds and in the archive (core/history.py)."""
    import hashlib
    import hmac
    import pickle
    import tempfile
    path = os.path.join(state_dir, "journal.jsonl")
    store = os.path.join(state_dir, (FULL_SESSION_CACHE if full else SESSION_CACHE) if os.environ.get("HUB_SESSION")
                         else FULL_CACHE if full else CACHE)
    ino, code, lang = journal.identity(path), _code(), i18n.current()   # the feed captions are in the process language
    try:
        secret = _cache_key(state_dir)
    except OSError:
        secret = None   # no key - no cache: the journal is read whole
    saved = None
    try:
        if secret is None:
            raise ValueError("no key")
        with open(store, "rb") as f:
            sig, blob = f.read(32), f.read()
        if not hmac.compare_digest(sig, hmac.new(secret, blob, hashlib.sha256).digest()):
            raise ValueError("not signed by this hub")   # a foreign or an old cache - parse anew
        saved = pickle.loads(blob)
        if (saved.get("format"), saved.get("lang")) != (FORMAT, lang) or not _fits(saved.get("reader")):
            saved = None   # another layout or language
    except Exception:  # noqa: BLE001 - no file, broken, foreign: parse anew
        saved = None
    got = None
    if saved is not None:
        try:
            got = _go_on(state_dir, path, saved, ino, code, full)
        except Exception:  # noqa: BLE001 - this code fails on what an older one saved: parse anew, not fail every call
            got = None
    if got is None:
        got = _fresh(path, ino, full, code)
    if got is None:   # the journal was rotated between taking its identity and reading it: once more, on the new file
        if again:
            return cached.__wrapped__(state_dir, full, again=False)
        return _fresh(path, None, full, code)[0]   # and again: what is there now, not saved (its file is not known)
    reader, offset, adopted, changed = got
    now, stamp = time.time(), _state_stamp(state_dir)
    # the core's state: none taken yet, or a newer file — at most every ADOPT_EVERY (the page's pace): each take reads
    # the whole file and folds the journal after it with every record
    if stamp is not None and (adopted[1] is None or adopted[1] != stamp and abs(now - adopted[2]) >= ADOPT_EVERY) \
            and _adopt(state_dir, reader):
        adopted, changed = (code, stamp, now), True
    if secret is None or not changed:
        return reader
    try:
        os.makedirs(os.path.dirname(store), exist_ok=True)
        blob = pickle.dumps({"format": FORMAT, "lang": lang, "ino": ino, "offset": offset, "reader": reader,
                             "adopted": adopted, "holes": readskip.stamp(readskip.skips(reader))}, protocol=pickle.HIGHEST_PROTOCOL)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(store), prefix=".show.")
        with os.fdopen(fd, "wb") as f:
            f.write(hmac.new(secret, blob, hashlib.sha256).digest() + blob)
        os.replace(tmp, store)
    except OSError:
        pass   # not written - the next call will parse anew, the answer exists anyway
    return reader


def known(state_dir, name):
    """Whether such a session exists - by the core state file and the journal after it (a large one is minutes behind:
    a session raised since then is in the tail); no file, it cannot be read or folded - "yes", let the feed decide."""
    try:
        snap = journal.read_state_file(state_dir)
        if name in snap["state"]["sessions"]:
            return True
        now = journal.state_at(state_dir, None, snap)
        return now is None or name in now["sessions"]
    except Exception:  # noqa: BLE001 — the reducer of this code on a newer core's events: let the feed decide
        return True
