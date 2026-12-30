"""Web restart resumes a complete reader; stale or damaged checkpoints replay normally."""
import tests  # noqa: F401 - isolate machine settings
import hashlib
import hmac
import io
import os
import pickle
import tempfile
import threading
import time
import unittest
from unittest import mock

from core import history, i18n, journal, reader_cache, readskip, reducer, tailstart, tailwait, views
from core import tail as tailmod
from core.tail import Tail, _cache_key, cached

OWNER = {"channel": "web", "owner": True}


def save(tail):
    """A due write right now, the way Tail.poll does it (capture under its lock, write after)."""
    tail.checkpoint.next_write = 0
    with tail.reading:
        job = tail.checkpoint.capture(tail.reader, tail.offset, tail.ino)
    if job:
        tail.checkpoint.write(job)


class ReaderCheckpoint(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="web-checkpoint-")
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "journal.jsonl")
        self.j = journal.Journal(self.path)
        self.j.append("session.requested", "a", {"cwd": "/w", "session_id": "s-a", **OWNER})
        self.j.append("message.received", None, {"to": "a", "text": "Earlier message", **OWNER})

    def saved(self):
        tail = Tail(self.path, checkpoint=True)
        self.assertTrue(tail.poll())
        return tail

    def equal_reader(self, first, second):
        a, b = first.reader.snapshot(now=100), second.reader.snapshot(now=100)
        self.assertNotEqual(a.pop("epoch"), b.pop("epoch"))
        self.assertEqual(a, b)

    def test_restart_does_not_refold_checkpointed_events_and_keeps_all_histories(self):
        first = self.saved()
        second = Tail(self.path, checkpoint=True)
        with mock.patch.object(views.Reader, "feed_all", side_effect=AssertionError("replayed checkpoint")):
            self.assertTrue(second.poll())
        self.assertTrue(second.ready)
        self.assertEqual(second.offset, first.offset)
        self.equal_reader(first, second)
        self.assertEqual(first.snapshot["timelines"], second.snapshot["timelines"])

    def test_only_new_tail_is_folded_and_history_matches_uninterrupted_reader(self):
        first = self.saved()
        self.j.append("message.received", None, {"to": "a", "text": "New message", **OWNER})
        first.poll()
        second = Tail(self.path, checkpoint=True)
        original, counts = views.Reader.feed_all, []

        def feed(reader, events, last=None):
            counts.append(len(events))
            return original(reader, events, last)
        with mock.patch.object(views.Reader, "feed_all", feed):
            second.poll()
        self.assertEqual(counts, [1])
        self.equal_reader(first, second)

    def test_published_plugin_posts_survive_restore_tail_and_rotation(self):
        self.j.append("ext.post", None, {"plugin": "inbox", "text": "First", **OWNER})
        first = self.saved()
        restored = Tail(self.path, checkpoint=True)
        with mock.patch.object(views.Reader, "feed_all", side_effect=AssertionError("replayed checkpoint")):
            restored.poll()
        self.assertEqual(restored.feed_posts, first.feed_posts)
        self.j.append("ext.post", None, {"plugin": "inbox", "text": "Second", **OWNER})
        restored.poll()
        self.assertEqual(list(restored.feed_posts["inbox"]), restored.reader.feed_since("inbox", 0))
        journal.rotate(self.tmp.name, restored.reader.state)
        restored.poll()
        fresh = Tail(self.path)
        fresh.poll()
        self.assertEqual(restored.feed_posts, fresh.feed_posts)
        self.assertEqual([p["text"] for p in fresh.feed_posts["inbox"]], ["First", "Second"])

    def test_partial_line_is_not_checkpointed_or_lost(self):
        first = self.saved()
        with open(self.path, "ab") as f:
            f.write(b'{"seq":3,"ts":100,"type":"owner.seen",')
        first.poll()
        second = Tail(self.path, checkpoint=True)
        second.poll()
        self.assertEqual(second.offset, first.offset)
        with open(self.path, "ab") as f:
            f.write(b'"entity":"a","data":{"channel":"web","owner":true}}\n')
        second.poll()
        self.assertEqual(second.reader.state["seq"], 2)   # another process's last line waits one read (core/hold.py)
        with mock.patch("core.hold.HOLD_MIN", 0):
            second.poll()
        self.assertEqual(second.reader.state["seq"], 3)

    def test_checkpoint_is_opt_in(self):
        Tail(self.path).poll()
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "cache", "web-reader.pickle")))

    def test_cache_miss_does_not_hash_sources_or_create_a_key(self):
        cache = reader_cache.Checkpoint(self.path)
        with mock.patch.object(reader_cache, "code_signature") as signature, \
                mock.patch("core.tail._cache_key") as key:
            self.assertIsNone(cache.restore())
        signature.assert_not_called()
        key.assert_not_called()
        self.assertFalse(os.path.exists(os.path.dirname(cache.store)))

    def test_corrupt_signature_never_unpickles_and_falls_back(self):
        first = self.saved()
        with open(first.checkpoint.store, "r+b") as f:
            f.write(b"x" * 32)
        second = Tail(self.path, checkpoint=True)
        with mock.patch.object(reader_cache.pickle, "loads", side_effect=AssertionError("unsigned pickle")) as loads:
            second.poll()
        loads.assert_not_called()
        self.equal_reader(first, second)

    def test_changed_code_and_language_invalidate_checkpoint(self):
        first = self.saved()
        with mock.patch.object(reader_cache, "code_signature", return_value="new code"):
            self.assertIsNone(reader_cache.Checkpoint(self.path).restore())
        with mock.patch.object(i18n, "current", return_value="different-language"):
            self.assertIsNone(reader_cache.Checkpoint(self.path).restore())
        self.assertIsNotNone(first.checkpoint.restore())

    def started_by_other_code(self):
        """A page started on a checkpoint of other code -> (its tail after the first read, how many events that folded)"""
        folded = []
        feed = views.Reader.feed
        with mock.patch.object(reader_cache, "code_signature", return_value="new code"):
            tail = Tail(self.path, checkpoint=True)
            with mock.patch.object(views.Reader, "feed", lambda r, e, known=None: (folded.append(e), feed(r, e, known))[1]):
                self.assertTrue(tail.poll())
        return tail, len(folded)

    def test_a_checkpoint_of_other_code_is_shown_at_once_and_then_made_anew(self):
        # 12-23: every restart of the page after an update read the day's journal from its start: up to 44 s of an
        # empty page
        self.saved()
        for n in range(5):   # with refusals among them: a slice must not part a fact from its rejection
            self.j.append("message.received", None, {"to": "a", "text": f"line {n}", **OWNER})
            bad = self.j.event("message.received", None, {"to": "nobody", "text": "refused", **OWNER})
            self.j.write(bad, self.j.event("core.rejected", None, {"of": bad["seq"], "type": bad["type"], "reason": "no"}))
        tail, folded = self.started_by_other_code()
        self.assertEqual(folded, 15)   # only what came after the checkpoint
        self.assertTrue(tail.ready and tail.published and tailstart.foreign(tail))
        self.assertIn("Earlier message", str(tail.snapshot["timelines"]))
        first, rev, epoch = tail.reader, tail.rev, tail.snapshot["epoch"]
        self.j.append("message.received", None, {"to": "a", "text": "while it was made", **OWNER})
        stop = threading.Event()
        whole = tailstart._fold

        def slow(reader, path, ino, start, end, stop=None):
            done = whole(reader, path, ino, start, end, stop)
            if start == 0:
                tail.poll()   # the page goes on reading meanwhile
                self.assertIn("while it was made", str(tail.snapshot["timelines"]))
            return done
        with mock.patch.object(tailstart, "SLICE", 1), mock.patch.object(tailstart, "BREATH", 0), \
                mock.patch.object(tailstart, "_fold", slow):
            self.assertTrue(tailstart.renewed(tail, stop))
        self.assertIsNot(tail.reader, first)
        self.assertFalse(any(x is first for x in vars(tail).values()))   # the earlier reader is let go
        self.assertNotEqual(tail.snapshot["epoch"], epoch)   # the page asks for its open feed again
        self.assertGreater(tail.rev, rev)                    # and the streams see a change with no new event
        fresh = Tail(self.path)
        fresh.poll()
        self.equal_reader(tail, fresh)
        self.j.append("message.received", None, {"to": "a", "text": "and after", **OWNER})
        tail.poll()
        fresh.poll()
        self.equal_reader(tail, fresh)

    def test_the_reader_s_thread_makes_it_anew_once(self):
        self.saved()
        tail, _ = self.started_by_other_code()
        first, stop = tail.reader, threading.Event()
        self.addCleanup(stop.set)
        tailstart.renew(tail, stop)
        for t in [t for t in threading.enumerate() if t.name == "reader-renew"]:
            t.join(10)
        self.assertIsNot(tail.reader, first)
        again = tail.reader
        tailstart.renew(tail, stop)
        self.assertIs(tail.reader, again)
        tail.poll()
        with mock.patch.object(reader_cache, "code_signature", return_value="new code"):
            save(tail)
            self.assertIsNotNone(reader_cache.Checkpoint(self.path).restore())   # the next start has one of its own code

    def test_a_reader_this_code_fails_on_is_dropped_and_the_journal_read_from_its_start(self):
        # code review 12-23: the reader's thread would have ended on it, and so on every next start
        self.saved()
        self.j.append("message.received", None, {"to": "a", "text": "newer", **OWNER})
        real, broken = views.Reader.feed, []

        def feed(reader, event, known=None):
            if tail.foreign is reader:
                broken.append(event)
                raise KeyError("a row of an older shape")
            return real(reader, event, known)
        with mock.patch.object(reader_cache, "code_signature", return_value="new code"):
            tail = Tail(self.path, checkpoint=True)
            with mock.patch.object(views.Reader, "feed", feed):
                self.assertTrue(tail.poll())
        self.assertTrue(broken and tail.ready)
        self.assertIsNone(tail.foreign)
        self.assertFalse(tailstart.foreign(tail))
        self.assertIn("newer", str(tail.snapshot["timelines"]))
        self.saved()
        with mock.patch.object(reader_cache, "code_signature", return_value="new code"), \
                mock.patch.object(reducer, "loaded", side_effect=KeyError("state")):
            self.assertIsNone(tailstart.restore(Tail(self.path, checkpoint=True)) or None)

    def test_a_why_that_is_not_a_word_makes_no_row_and_ends_nothing(self):
        # core.bus_files_release says its `why` by file ({file: {"code": ...}}): the page stopped reading the journal on it
        state = self.saved().reader.state
        for kind in ("core.bus_files_release", "session.exited"):
            event = {"seq": 9, "ts": 9.0, "type": kind, "entity": None, "data": {"why": {"hb1-peer-7": {"code": "offline"}}}}
            self.assertEqual(views._items(state, event), [])

    def core_saves(self):
        """hubd's state file at the journal's end."""
        journal.save_state(self.tmp.name, reducer.replay(journal.read(self.path)))

    def test_a_line_that_cannot_be_shown_makes_no_row_and_the_read_goes_on(self):
        self.saved()
        self.j.append("message.received", None, {"to": "a", "text": "cannot be shown", **OWNER})
        self.j.append("message.received", None, {"to": "a", "text": "after it", **OWNER})
        real, said = views._items, io.StringIO()

        def items(st, event):
            if (event.get("data") or {}).get("text") == "cannot be shown":
                raise TypeError("a new shape")
            return real(st, event)
        with mock.patch.object(views, "_items", items), mock.patch("sys.stderr", said):
            tail, _ = self.started_by_other_code()
            clock = Tail(self.path, page=False)
            clock.poll()
        self.assertTrue(tailstart.foreign(tail))   # not dropped for one line
        self.assertIn("after it", str(tail.snapshot["timelines"]))
        self.assertNotIn("cannot be shown", str(tail.snapshot["timelines"]))
        self.assertIn("cannot be shown", str(clock.reader.state["messages"]))   # the state has it: only the row is missing
        self.assertIn("no row for message.received (#", said.getvalue())
        self.assertIn("a new shape", said.getvalue())

    def test_with_no_checkpoint_the_page_shows_the_core_s_state_first_and_the_feeds_follow(self):
        # 12-30: the page of a hub with hundreds of sessions said "No sessions" for minutes, till the journal was read
        self.core_saves()
        self.j.append("message.received", None, {"to": "a", "text": "after the state file", **OWNER})
        tail = Tail(self.path, checkpoint=True)
        self.assertTrue(tail.poll())
        self.assertTrue(tail.ready and tail.published)
        self.assertEqual([s["name"] for s in tail.snapshot["sessions"]], ["a"])
        self.assertIn("after the state file", str(tail.reader.state["messages"]))
        self.assertTrue(tailwait.is_bare(tail))
        past = history.History(self.tmp.name)
        with self.assertRaises(tailwait.Busy):   # "later", not an empty feed
            past.timeline(tail, lambda: tail.reading, "a", 0, "", lambda it: True)
        self.assertIsNone(tail.peek(lambda r: views.Reader.refusal(r, "a", "c1"), 1))   # an answer to a card goes at once
        self.assertIs(tail.peek(lambda r: r.refusal("a", "c1"), 1), tail.BUSY)   # not "the core never refused it"
        with self.assertRaises(tailwait.Busy):
            tailwait.feeds(tail.reader)
        store = os.path.join(self.tmp.name, reader_cache.STORE)
        self.assertFalse(os.path.exists(store))   # a reader with no feeds is not what the next start begins with
        epoch = tail.snapshot["epoch"]
        self.assertTrue(tailstart.renewed(tail, threading.Event()))
        self.assertFalse(tailwait.is_bare(tail))
        self.assertNotEqual(tail.snapshot["epoch"], epoch)
        fresh = Tail(self.path)
        fresh.poll()
        self.equal_reader(tail, fresh)
        self.assertTrue(past.timeline(tail, lambda: tail.reading, "a", 0, "", lambda it: True)["items"])
        tail.poll()   # no event came: saved all the same, or the next restart of a quiet hub reads it all again
        self.assertTrue(os.path.exists(store))
        self.assertIsNotNone(reader_cache.Checkpoint(self.path).restore())

    def test_a_dropped_reader_leaves_the_core_s_state_on_the_page(self):
        self.saved()
        self.core_saves()
        self.j.append("message.received", None, {"to": "a", "text": "newer", **OWNER})
        real = views.Reader.feed

        def feed(reader, event, known=None):
            if tail.foreign is reader and not tailwait.is_bare(tail):
                raise KeyError("a shape of older code")
            return real(reader, event, known)
        with mock.patch.object(reader_cache, "code_signature", return_value="new code"), \
                mock.patch.object(views.Reader, "feed", feed):
            tail = Tail(self.path, checkpoint=True)
            self.assertTrue(tail.poll())
        self.assertTrue(tailwait.is_bare(tail) and tail.ready)
        self.assertEqual([s["name"] for s in tail.snapshot["sessions"]], ["a"])

    def test_feeds_that_could_not_be_made_are_said_not_empty(self):
        self.core_saves()
        tail = Tail(self.path, checkpoint=True)
        tail.poll()
        real, seen = tailstart.renewed, []

        def renewed(*a):
            if not seen:
                seen.append(1)
                raise KeyError("state")
            tail.poll()
            seen.append((tail.health(), tailwait.is_bare(tail), os.path.exists(os.path.join(self.tmp.name, reader_cache.STORE))))
            return real(*a)
        with mock.patch.object(tailstart, "renewed", renewed), mock.patch.object(tailstart, "UNMADE", 0), \
                mock.patch("sys.stderr", io.StringIO()):
            tailstart._renew(tail, threading.Event())
        self.assertFalse(seen[1][0]["ok"])
        self.assertEqual(seen[1][1:], (True, False))
        self.assertEqual(tail.health(), {"ok": True})   # made at the second try

    def test_hub_show_s_saved_reader_with_a_row_missing_is_made_anew_by_other_code(self):
        with mock.patch.object(views, "_items", side_effect=TypeError("a new shape")), mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(cached(self.tmp.name).timelines, {})
        self.assertEqual(cached(self.tmp.name).timelines, {})   # the same code would not do better
        with mock.patch.object(readskip.startsnap, "mark", return_value={"code": "fixed"}):
            self.assertIn("Earlier message", str(cached(self.tmp.name).timelines))

    def test_calls_of_hub_show_at_once_parse_the_journal_once(self):
        real, made, threads = tailmod._fresh, [], []

        def fresh(*a):
            made.append(1)
            time.sleep(0.2)
            return real(*a)
        with mock.patch.object(tailmod, "_fresh", fresh):
            for _ in range(4):
                threads.append(threading.Thread(target=cached, args=(self.tmp.name,)))
                threads[-1].start()
            for t in threads:
                t.join(20)
        self.assertEqual(len(made), 1)

    def test_an_archive_s_parse_with_a_row_missing_is_made_again_by_other_code(self):
        archived = os.path.join(self.tmp.name, "journal-1-2.jsonl")
        os.replace(self.path, archived)
        with mock.patch.object(views, "_items", side_effect=TypeError("a new shape")), mock.patch("sys.stderr", io.StringIO()):
            history.build(archived, "en")
        self.assertEqual(history._read_index(archived, "en")[1], history.PARSE)   # the same code would not do better
        with mock.patch.object(readskip.startsnap, "mark", return_value={"code": "fixed"}):
            self.assertEqual(history._read_index(archived, "en")[1], 0)
            history.build(archived, "en")
            self.assertEqual(history._read_index(archived, "en")[1], history.PARSE)
        self.assertEqual(history._read_index(archived, "en")[1], history.PARSE)   # no hole any more
        self.assertIn("Earlier message", open(archived + history.CACHE, encoding="utf-8").read())

    def test_with_no_state_of_the_core_the_page_is_loading_not_empty(self):
        tail = Tail(self.path, checkpoint=True)
        self.assertTrue(tailwait.unread(tail))
        with self.assertRaises(tailwait.Busy):
            tailwait.shown(tail)
        pings = []

        def ping():
            pings.append(1)
            tail.poll()
        tailwait.until_read(tail, threading.Event(), ping)   # a stream: pings, then the snapshot
        self.assertEqual(len(pings), 1)
        self.assertEqual([s["name"] for s in tailwait.shown(tail)[0]["sessions"]], ["a"])
        with tempfile.TemporaryDirectory(prefix="web-new-hub-") as d:   # a new hub: nothing to read, an empty list is the truth
            new = Tail(os.path.join(d, "journal.jsonl"), checkpoint=True)
            new.poll()
            self.assertEqual(tailwait.shown(new)[0]["sessions"], [])

    def test_a_reader_not_made_anew_is_not_saved_as_this_code_s(self):
        self.saved()
        tail, _ = self.started_by_other_code()
        self.j.append("message.received", None, {"to": "a", "text": "newer", **OWNER})
        with mock.patch.object(reader_cache, "code_signature", return_value="new code"):
            tail.checkpoint.next_write = 0
            self.assertTrue(tail.poll())
            self.assertFalse(reader_cache.Checkpoint(self.path).load()[3])
            self.assertTrue(tailstart.renewed(tail, threading.Event()))
            tail.poll()
            self.j.append("message.received", None, {"to": "a", "text": "newest", **OWNER})
            tail.checkpoint.next_write = 0
            tail.poll()
            self.assertTrue(reader_cache.Checkpoint(self.path).load()[3])

    def test_a_failure_of_the_machine_and_a_rotation_are_tried_again(self):
        self.saved()
        tail, _ = self.started_by_other_code()
        first, whole, tries = tail.reader, tailstart._fold, []

        def fold(*a, **k):
            tries.append(1)
            if len(tries) == 1:
                raise OSError(24, "Too many open files")
            return whole(*a, **k) if len(tries) > 2 else False   # the second: rotated under it
        with mock.patch.object(tailstart, "_fold", fold), mock.patch.object(tailstart, "PAUSE", 0), \
                mock.patch.object(tailstart, "AGAIN", 0), mock.patch("sys.stderr"):
            tailstart._renew(tail, threading.Event())
        self.assertIsNot(tail.reader, first)

    def test_the_state_folded_anew_stays_when_the_core_s_was_not_found(self):
        self.saved()
        tail, _ = self.started_by_other_code()   # no state file here: the state is the other code's
        tail.reader.state["sessions"]["a"]["state"] = "failed"
        self.assertTrue(tailstart.renewed(tail, threading.Event()))
        self.assertNotEqual(tail.reader.state["sessions"]["a"]["state"], "failed")

    def test_the_running_step_s_new_row_goes_to_whoever_holds_the_old_one(self):
        self.j.append("session.started", "a", {})
        self.j.append("turn.tool", "a", {"id": "t1", "name": "Write", "input": {"file_path": "/w/x"}})
        self.saved()
        tail, _ = self.started_by_other_code()
        given = []
        tail.rows = given.extend
        self.assertTrue(tailstart.renewed(tail, threading.Event()))
        self.assertEqual([(s, r["id"]) for s, r in given], [("a", "t1")])
        self.assertIs(given[0][1], tail.reader.tools["t1"])

    def test_a_reader_read_anew_meanwhile_is_not_replaced(self):
        self.saved()
        tail, _ = self.started_by_other_code()
        whole = tailstart._fold

        def reset(*a, **k):
            tail.reader = views.Reader()   # another language, a journal it could not go on into
            return whole(*a, **k)
        with mock.patch.object(tailstart, "_fold", reset):
            self.assertFalse(tailstart.renewed(tail, threading.Event()))

    def test_a_restart_of_the_whole_hub_goes_on_from_the_checkpoint_into_the_new_journal(self):
        journal.rotate(self.tmp.name, reducer.replay(journal.read(self.path)))   # a hub's first archive has no carry to join
        self.j = journal.Journal(self.path)
        first = self.saved()
        self.j.append("message.received", None, {"to": "a", "text": "after the checkpoint", **OWNER})
        journal.rotate(self.tmp.name, reducer.replay(journal.read(self.path)))
        tail = Tail(self.path, checkpoint=True)
        tail.poll()
        self.assertTrue(tailstart.foreign(tail))
        self.assertIn("after the checkpoint", str(tail.snapshot["timelines"]))
        self.assertTrue(tailstart.renewed(tail, threading.Event()))
        fresh = Tail(self.path)
        fresh.poll()
        self.equal_reader(tail, fresh)
        self.assertNotEqual(tail.ino, first.ino)

    def test_in_place_journal_edit_invalidates_checkpoint(self):
        first = self.saved()
        with open(self.path, "r+b") as f:
            data = f.read().replace(b"Earlier message", b"Changed message")
            f.seek(0)
            f.write(data)
        self.assertIsNone(first.checkpoint.restore())
        second = Tail(self.path, checkpoint=True)
        second.poll()
        self.assertIn("Changed message", str(second.snapshot["timelines"]))

    def test_truncated_or_replaced_journal_invalidates_checkpoint(self):
        first = self.saved()
        with open(self.path, "rb") as f:
            data = f.read()
        with open(self.path, "wb") as f:
            f.write(data[:20])
        self.assertIsNone(first.checkpoint.restore())
        replacement = self.path + ".new"
        with open(replacement, "wb") as f:
            f.write(data)
        os.replace(replacement, self.path)
        self.assertIsNone(first.checkpoint.restore())

    def test_reader_created_before_source_update_is_saved_as_other_code_s(self):
        # neither the new code's nor its own: it may have loaded some of the new files. Not saved at all, as it was, it
        # left the page after an update of a working copy with no checkpoint to start from
        first = self.saved()
        with mock.patch.object(reader_cache, "code_signature", return_value="updated on disk"):
            save(first)
            self.assertIsNone(reader_cache.Checkpoint(self.path).restore())
            self.assertFalse(reader_cache.Checkpoint(self.path).load()[3])
        self.assertIsNone(reader_cache.Checkpoint(self.path).restore())
        self.assertFalse(reader_cache.Checkpoint(self.path).load()[3])

    def test_cache_write_failure_does_not_prevent_publication(self):
        tail = Tail(self.path, checkpoint=True)
        with mock.patch.object(reader_cache.tempfile, "mkstemp", side_effect=OSError("read only")), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertTrue(tail.poll())
        self.assertTrue(tail.ready)
        self.assertTrue(tail.snapshot["timelines"])
        self.assertIn("reader checkpoint not saved - OSError: read only", err.getvalue())   # a line in the page log

    def test_only_pickling_holds_the_read_lock(self):
        tail = Tail(self.path, checkpoint=True)
        held = {}
        capture, write = reader_cache.Checkpoint.capture, reader_cache.Checkpoint.write

        def spy(name, original):
            def call(cache, *args):
                held[name] = tail.reading.locked()
                return original(cache, *args)
            return call
        with mock.patch.object(reader_cache.Checkpoint, "capture", spy("capture", capture)), \
                mock.patch.object(reader_cache.Checkpoint, "write", spy("write", write)):
            tail.poll()
        self.assertEqual(held, {"capture": True, "write": False})
        self.assertIsNotNone(reader_cache.Checkpoint(self.path).restore())

    def test_restored_checkpoint_is_not_rewritten_before_the_interval(self):
        first = self.saved()
        before = os.stat(first.checkpoint.store).st_ino
        second = Tail(self.path, checkpoint=True)
        second.poll()
        self.j.append("message.received", None, {"to": "a", "text": "New message", **OWNER})
        second.poll()
        self.assertEqual(os.stat(first.checkpoint.store).st_ino, before)   # os.replace of a new write gives a new file
        save(second)
        self.assertNotEqual(os.stat(first.checkpoint.store).st_ino, before)

    def test_file_of_the_first_format_is_dropped_without_unpickling(self):
        first = self.saved()
        blob = pickle.dumps({"format": 1, "code": first.checkpoint.code, "lang": i18n.current(), "reader": first.reader})
        with open(first.checkpoint.store, "wb") as f:   # signed with this hub's key, the earlier layout
            f.write(hmac.new(_cache_key(self.tmp.name), blob, hashlib.sha256).digest() + blob)
        with mock.patch.object(reader_cache.pickle, "loads", side_effect=AssertionError("old layout unpickled")) as loads:
            self.assertIsNone(reader_cache.Checkpoint(self.path).restore())
        loads.assert_not_called()

    def test_matching_core_state_still_wins_after_restore(self):
        first = self.saved()
        state = first.reader.state
        mid = next(iter(state["messages"]))
        state["messages"][mid]["state"] = "delivered"
        journal.save_state(self.tmp.name, state)
        second = Tail(self.path, checkpoint=True)
        second.poll()
        self.assertEqual(second.snapshot["messages"][mid]["state"], "delivered")
        self.assertEqual(first.snapshot["timelines"], second.snapshot["timelines"])

    def test_advanced_core_state_is_adopted_after_checkpoint_suffix_is_folded(self):
        self.saved()
        self.j.append("message.received", None, {"to": "a", "text": "After checkpoint", **OWNER})
        state = reducer.replay(journal.read(self.path))
        latest = max(state["messages"].values(), key=lambda m: m["created"])
        latest["state"] = "delivered"
        journal.save_state(self.tmp.name, state)
        restored = Tail(self.path, checkpoint=True)
        restored.poll()
        self.assertEqual(restored.reader.state["seq"], state["seq"])
        self.assertEqual(restored.reader.state["messages"][latest["id"]]["state"], "delivered")
        self.assertIn("Earlier message", str(restored.snapshot["timelines"]))
        self.assertIn("After checkpoint", str(restored.snapshot["timelines"]))

    def test_scrub_rotation_rereads_the_cleaned_journal_instead_of_writing_the_old_feeds_back(self):
        key = "ghp_" + "Q" * 36
        self.j.append("session.started", "a", {})
        with open(self.path, "a", encoding="utf-8") as f:   # as an earlier hub wrote it: without the mask
            f.write(journal._line({"seq": self.j.seq + 1, "ts": 100, "src": "host", "type": "turn.tool", "entity": "a",
                                   "data": {"id": "t1", "name": "Bash", "input": {"command": f"GH_TOKEN={key} true"}}}))
        self.j = journal.Journal(self.path)
        for scrub in (False, True):
            with self.subTest(scrub=scrub):
                live = self.saved()
                reader = live.reader
                journal.rotate(self.tmp.name, reducer.replay(journal.read(self.path)), keep=2, per_session=0, scrub=scrub)
                self.j.append("session.said", "a", {"text": "after the rotation"})
                live.poll()
                save(live)
                with open(live.checkpoint.store, "rb") as f:
                    stored = f.read()
                # an ordinary rotation: the feeds go on; the scrub one: read anew from the cleaned journal, and so written
                self.assertEqual(live.reader is reader, not scrub)
                self.assertEqual(key.encode() in pickle.dumps(live.reader), not scrub)
                self.assertEqual(key.encode() in stored, not scrub)
                self.assertIn("after the rotation", str(live.snapshot["timelines"]))

    def test_checkpoint_written_across_a_rotation_is_removed(self):
        tail = self.saved()
        tail.checkpoint.next_write = 0
        with tail.reading:
            job = tail.checkpoint.capture(tail.reader, tail.offset, tail.ino)
        replace = os.replace

        def rotated_meanwhile(src, dst):
            replace(src, dst)
            if dst == tail.checkpoint.store:
                journal.rotate(self.tmp.name, tail.reader.state, scrub=True)
        with mock.patch.object(reader_cache.os, "replace", rotated_meanwhile):
            tail.checkpoint.write(job)
        self.assertFalse(os.path.exists(tail.checkpoint.store))

    def test_rotation_in_the_middle_of_a_write_is_a_silent_skip(self):
        tail = self.saved()
        tail.checkpoint.next_write = 0
        with tail.reading:
            job = tail.checkpoint.capture(tail.reader, tail.offset, tail.ino)
        before = os.stat(tail.checkpoint.store).st_ino
        with mock.patch.object(reader_cache, "prefix", side_effect=ValueError("Different journal")), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            tail.checkpoint.write(job)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(os.stat(tail.checkpoint.store).st_ino, before)

    def test_rotation_falls_back_to_the_same_reader_as_a_fresh_start(self):
        first = self.saved()
        journal.rotate(self.tmp.name, first.reader.state)
        self.assertIsNone(first.checkpoint.restore())
        cached, fresh = Tail(self.path, checkpoint=True), Tail(self.path)
        cached.poll()
        fresh.poll()
        self.equal_reader(cached, fresh)

    def test_restored_reader_retains_refusals_and_inflight_tool_links(self):
        self.j.append("session.started", "a", {})
        self.j.append("turn.tool", "a", {"id": "tool-1", "name": "Bash", "input": {"command": "true"}})
        first = self.saved()
        self.assertIn("tool-1", first.reader.tools)
        first.reader.refused[("a", "client-1")] = {"error": "Synthetic refusal", "seq": 4}
        save(first)
        second = Tail(self.path, checkpoint=True)
        second.poll()
        self.assertEqual(second.reader.refusal("a", "client-1"), first.reader.refusal("a", "client-1"))
        self.j.append("turn.tool_result", "a", {"id": "tool-1", "text": "Synthetic result"})
        first.poll()
        second.poll()
        self.equal_reader(first, second)
        self.assertNotIn("tool-1", second.reader.tools)


if __name__ == "__main__":
    unittest.main()
