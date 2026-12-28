"""A reader of the state file folds the journal's tail without a copy of the whole state (core/tailfold.py): each `hub`
command copied it for the last event alone, whose refusal the next line does not tell yet (0.16 s of a 64 MB state). When
the fold does refuse that event, the state it left half changed is dropped and the file is read again, with a copy, as
before: the state and hubd's feed routes come out the same either way."""
import tests  # noqa: F401 — ignore this machine's settings
import json
import os
import tempfile
import unittest
from unittest import mock

import platforms
from core import journal, reducer, routes
from modules.files.server import Files

OWN = {"channel": "cli", "owner": True}


def by_copy(state, events, feeds=None):
    """The fold load_state used before: the last event on a copy of the state."""
    return reducer.fold(state, events, feeds)


class TailFold(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="tailfold-")
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.path = os.path.join(self.dir, "journal.jsonl")
        self.j = journal.Journal(self.path)
        for name in ("maps", "tiles"):
            self.j.append("session.requested", name, {"cwd": "/home/x/" + name, "session_id": "s-" + name, **OWN})
            self.j.append("session.started", name, {"session_id": "s-" + name})
        self.feeds = {}
        journal.save_state(self.dir, reducer.replay(journal.read(self.path), self.feeds), self.feeds.get(routes.KEY))
        self.message("maps", "hello")

    def message(self, to, text):
        return self.j.append("message.received", None, {"to": to, "text": text, "sender": "tiles", "channel": "cli"})

    def load(self, feeds=None):
        return self.counted(lambda: journal.load_state(self.dir, feeds=feeds))

    def counted(self, read_it):
        """What it gives, how many times it copied the whole state and how many times it read the state file."""
        copies, reads = [0], [0]
        copy_state, read_state_file = reducer.copy_state, journal.read_state_file

        def counted(o):
            copies[0] += type(o) is dict and "sessions" in o and "seq" in o
            return copy_state(o)

        def read(state_dir):
            reads[0] += 1
            return read_state_file(state_dir)
        with mock.patch.object(reducer, "copy_state", counted), mock.patch.object(journal, "read_state_file", read):
            state = read_it()
        return state, copies[0], reads[0]

    def before(self):
        """The state and the routes as the earlier load_state made them: every event of the tail, the last one on a copy."""
        snap, feeds = journal.read_state_file(self.dir), {}
        state = reducer.loaded({**reducer.empty(), **snap["state"]})
        state["seq"] = snap["seq"]
        routes.taken(feeds, snap)
        with open(self.path, "rb") as f:
            f.seek(snap["offset"])
            tail = [json.loads(x) for x in f.read().split(b"\n") if x.strip()]
        state = by_copy(state, tail, feeds)
        routes.loaded(feeds, state["seq"])
        return state, feeds

    def same(self, copies, reads):
        """The state and the routes are the earlier ones, made with so many copies and reads; -> the state."""
        want, want_feeds = self.before()
        state, n, r = self.load()
        self.assertEqual(state, want)
        feeds = {}
        self.assertEqual(self.load(feeds)[0], want)
        self.assertEqual(feeds, want_feeds)
        self.assertEqual((n, r), (copies, reads))
        return state

    def failing(self, err):
        """The fold changes the state and then fails, on a "bad" message."""
        real = reducer._apply

        def apply(st, ev, actions):
            if (ev.get("data") or {}).get("text") != "bad":
                return real(st, ev, actions)
            st["sessions"]["maps"]["state"] = "busy"
            st["messages"].clear()
            st["junk"] = 1
            raise err
        return mock.patch.object(reducer, "_apply", apply)

    def test_an_accepted_last_event_is_folded_without_a_copy(self):
        ev = self.message("tiles", "again")
        state = self.same(copies=0, reads=1)
        self.assertEqual(state["seq"], ev["seq"])
        self.assertEqual([m["text"] for m in state["messages"].values()], ["hello", "again"])

    def test_nothing_after_the_state_file(self):
        with open(self.path, "rb+") as f:
            f.truncate(journal.read_state_file(self.dir)["offset"])
        self.same(copies=0, reads=1)

    def test_a_refused_last_event_leaves_no_trace(self):
        ev = self.message("maps", "bad")
        for err in (reducer.Rejected("no"), KeyError("broken")):
            with self.subTest(err=err), self.failing(err):
                state = self.same(copies=2, reads=2)
                self.assertEqual(state["seq"], ev["seq"])
                self.assertNotIn("junk", state)
                self.assertEqual([m["text"] for m in state["messages"].values()], ["hello"])
                self.assertNotEqual(state["sessions"]["maps"]["state"], "busy")

    def test_a_real_refusal(self):
        self.j.append("session.requested", "maps", {"cwd": "/home/x/m", "session_id": "s-2", **OWN})   # the name is taken
        self.same(copies=2, reads=2)

    def test_a_refusal_known_from_the_journal_reads_the_file_once(self):
        ev = self.j.event("message.received", None, {"to": "maps", "text": "bad", **OWN})
        rej = {**self.j.event("core.rejected", None, {"of": ev["seq"], "why": "no"}), "seq": ev["seq"] + 1}
        self.j.write(ev, rej)
        self.same(copies=0, reads=1)
        with open(self.path, "rb") as f:
            whole = f.read()
        with open(self.path, "wb") as f:   # the reader came between the two lines of the record
            f.write(whole[:whole[:-1].rindex(b"\n") + 1])
        state = self.same(copies=0, reads=1)
        self.assertEqual(state["seq"], ev["seq"])

    def test_a_refusal_inside_the_tail_reads_the_file_once(self):
        self.message("maps", "bad")
        self.message("maps", "after")
        with self.failing(reducer.Rejected("no")):
            self.same(copies=0, reads=1)

    def test_the_routes_of_a_refused_load_are_kept_once(self):
        # the file goes away between the two loads: the whole journal is folded, into the box the first load had filled
        self.j.append("owner.file", "maps", {"path": "/tmp/x.png", "to": "tiles", **OWN})
        self.message("maps", "bad")
        real, reads = journal.read_state_file, [0]

        def once(state_dir):
            reads[0] += 1
            if reads[0] > 1:
                raise FileNotFoundError(state_dir)
            return real(state_dir)
        with self.failing(reducer.Rejected("no")):
            want = {}
            state = reducer.replay(journal.read(self.path), want)
            routes.loaded(want, state["seq"])
            got = {}
            with mock.patch.object(journal, "read_state_file", once):
                self.assertEqual(journal.load_state(self.dir, feeds=got), state)
        self.assertEqual(reads[0], 2)
        self.assertTrue(want[routes.KEY]["rows"])
        self.assertEqual(got, want)

    def test_the_state_at_a_place_of_the_journal(self):
        first = self.message("tiles", "again")["seq"]
        bad = self.message("maps", "bad")["seq"]
        last = self.message("maps", "after")["seq"]
        with open(self.path, "ab") as f:
            f.write(b'{"seq":')   # hubd is writing the next line
        with self.failing(reducer.Rejected("no")):
            for seq, copies, reads in ((first, 0, 1), (bad, 2, 2), (last, 0, 1), (None, 0, 1)):
                with self.subTest(seq=seq):
                    events = [e for e in journal.read(self.path) if e["seq"] <= (seq or last)]
                    want = by_copy(reducer.empty(), events)
                    self.assertEqual(self.counted(lambda: journal.state_at(self.dir, seq)), (want, copies, reads))
                    snap = journal.read_state_file(self.dir)   # read by the caller: again only for the refused one
                    self.assertEqual(self.counted(lambda: journal.state_at(self.dir, seq, snap)), (want, copies, reads - 1))
            self.assertIsNone(journal.state_at(self.dir, last + 1))
            self.assertIs(journal.state_at(self.dir, 1), journal.AHEAD)

    def test_the_files_page_reads_on_in_place(self):
        """One state, folded in place; what the requests read is a view of their own. Only an event the fold itself refuses,
        with no word of the core on it, costs a new read of the state file and a copy."""
        files = Files(state_dir=self.dir)
        files.state()
        for text, copies, reads in (("again", 0, 0), ("bad", 2, 1), ("after", 0, 0)):
            before, folded = files.state(stale_ok=True), json.loads(json.dumps(files.core._state))
            kept = json.dumps(before)
            ev = self.message("maps", text)
            with self.subTest(text=text), self.failing(reducer.Rejected("no")):
                _, n, r = self.counted(files.state)
                self.assertEqual(files.core._state, by_copy(folded, [ev]))
                self.assertEqual((n, r), (copies, reads))
                self.assertEqual(json.dumps(before), kept)   # another request may be reading it

    def test_the_state_file_is_read_as_utf8(self):
        name = "".join(map(chr, (0x3B1, 0x3B2, 0x2028, 0x1F5FA)))
        self.message("maps", name)
        journal.save_state(self.dir, reducer.replay(journal.read(self.path)))
        self.assertIn(name, [m["text"] for m in journal.read_state_file(self.dir)["state"]["messages"].values()])
        with open(os.path.join(self.dir, journal.STATE_FILE), "ab") as f:
            f.write(b"\xff")
        with self.assertRaises(ValueError):
            journal.read_state_file(self.dir)
        self.assertIn(name, [m["text"] for m in journal.load_state(self.dir)["messages"].values()])   # the whole journal


if __name__ == "__main__":
    unittest.main()
