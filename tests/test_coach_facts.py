"""The coach reads an archive once: what it needs of it goes to a file next to it (modules/coach/facts.py), and every next
`hub coach` reads that file, the new archives and the live journal. The answer is the one a full reading gives."""
import tests  # noqa: F401 — do not see the machine's settings
import contextlib
import gzip
import io
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import platforms
from core import archivefile, journal, scrub, usage
from modules.coach import coach

H = 3600
NOW = 1_000_000.0
SIDE = ".coach.json"


class Facts(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="coachfacts-")
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.folder = os.path.join(self.dir, journal.ARCHIVE)
        os.makedirs(self.folder)
        self.seq = 0

    def ev(self, ts, type, entity=None, **data):
        self.seq += 1
        return {"seq": self.seq, "ts": NOW + ts, "src": "host", "type": type, "entity": entity, "data": data}

    def write(self, path, events):
        with open(path, "w", encoding="utf-8") as f:
            f.write("".join(journal._line(e) for e in events))
        return path

    def archive(self, events, packed=False):
        path = self.write(os.path.join(self.folder, f"journal-{events[0]['seq']}-{events[-1]['seq']}.jsonl"), events)
        if packed:
            with open(path, "rb") as f, gzip.open(path + ".gz", "wb") as out:
                out.write(f.read())
            os.remove(path)
        return path

    def live(self, events):
        self.write(os.path.join(self.dir, "journal.jsonl"), events)

    def fleet(self, packed=False):
        """Two archives (the second and the live journal start with the tail of the one before) and the live journal."""
        ev = self.ev
        one = [ev(-90 * H, "session.requested", "hub", cwd="/hub", kind="hub"),
               ev(-90 * H, "session.requested", "fix", cwd="/code/bi", executor=True, raised_by="hub"),
               ev(-80 * H, "turn.started", "fix", marker=None),
               ev(-80 * H, "turn.tool", "fix", name="Bash", input={"command": "x" * 500}),
               ev(-79 * H, "turn.result", "fix", text="API Error: 500", is_error=True),
               ev(-78 * H, "session.wake_requested", "fix", sender="hub"),
               ev(-77 * H, "session.wake_requested", "fix", sender="hub"),
               ev(-76 * H, "net.seen")]
        two = one[-4:] + [ev(-76 * H, "core.rejected", "fix", of=one[-2]["seq"]),
                          ev(-60 * H, "session.renamed", "fix", to="reports"),
                          ev(-50 * H, "watch.alert", "reports", kind="hung", reason="silent"),
                          ev(-50 * H, "turn.tool", "reports", name="Read")]
        rest = two[-3:] + [ev(-5 * H, "turn.started", "reports", marker=None), ev(-4 * H, "turn.tool", "reports", name="Read"),
                           ev(-3 * H, "session.wake_requested", "reports", sender="hub")]
        paths = [self.archive(one, packed), self.archive(two, packed)]
        self.live(rest)
        return paths

    def analyze(self, now=NOW):
        return coach.analyze(self.dir, now, directions=set())

    def opened(self, run):
        """The archives read while run() works, by name."""
        got, real = [], archivefile.open_archive

        def open_archive(path):
            got.append(os.path.basename(path))
            return real(path)
        with mock.patch.object(archivefile, "open_archive", open_archive):
            run()
        return [n for n in got if n != "journal.jsonl"]

    def check_fleet(self, packed):
        paths = self.fleet(packed)
        first = self.analyze()
        (s,) = first["suggestions"]   # the wake rejected in the next archive is not counted: two, not three
        self.assertEqual((s["kind"], s["subject"]), ("direction", "reports"))
        self.assertEqual(s["why"], "people keep coming back to it: woken after handing in 2 times")
        x = coach._sessions(self.dir, NOW)["reports"]
        self.assertEqual((x["turns"], x["tools"], x["alerts"], x["errors"], x["raised_by"]), (2, 3, 1, 1, "hub"))
        self.assertEqual(x["first"], NOW - 80 * H)
        again = []
        self.assertEqual(self.opened(lambda: again.append(self.analyze())), [])
        self.assertEqual(again, [first])
        return paths

    def test_the_second_run_opens_no_archive_it_has_read(self):
        self.check_fleet(packed=False)
        self.archive([self.ev(-2 * H, "session.wake_requested", "reports", sender="hub")])
        self.assertEqual(self.opened(self.analyze), ["journal-16-16.jsonl"])   # only the new one

    def test_compressed_archives_and_one_compressed_later(self):
        self.check_fleet(packed=True)

    def test_an_archive_compressed_after_it_was_read_is_not_read_again(self):
        path = self.check_fleet(packed=False)[0]
        archivefile.compress(path)
        if archivefile.compressed(path):   # a small one may come out no smaller
            self.assertEqual(self.opened(self.analyze), [])

    def test_a_week_is_counted_when_the_digest_is_read(self):
        self.fleet()
        self.assertEqual(len(coach._sessions(self.dir, NOW)["reports"]["wakes"]), 2)
        x = coach._sessions(self.dir, NOW + 7 * 86400 - 60 * H)["reports"]   # the same digests, 4 and a half days later
        self.assertEqual((len(x["wakes"]), x["errors"], x["alerts"]), (1, 0, 1))

    def test_a_broken_digest_is_made_again(self):
        one, two = self.fleet()
        want = self.analyze()
        with open(one + SIDE, encoding="utf-8") as f:
            good = json.load(f)
        row = good["facts"][0]
        for bad in ("", '{"format":', "[]", "null", json.dumps({**good, "format": 0}), json.dumps({**good, "size": 1}),
                    json.dumps({**good, "types": []}), json.dumps({**good, "facts": None}),
                    json.dumps({**good, "facts": [7]}), json.dumps({**good, "facts": [["x", *row[1:]]]}),
                    json.dumps({**good, "facts": [[*row[:4], "data"]]})):
            with self.subTest(bad=bad[:40]):
                with open(one + SIDE, "w", encoding="utf-8") as f:
                    f.write(bad)
                got = []
                self.assertEqual(self.opened(lambda: got.append(self.analyze())), [os.path.basename(one)])
                self.assertEqual(got, [want])
                with open(one + SIDE, encoding="utf-8") as f:
                    self.assertEqual(json.load(f), good)

    def test_a_digest_that_cannot_be_written_is_done_without(self):
        self.fleet()
        with mock.patch.object(platforms.current, "replace", side_effect=PermissionError("read-only")):
            got = self.analyze()
        self.assertEqual([n for n in os.listdir(self.folder) if "coach" in n], [])   # nothing half-made is left
        self.assertEqual(got, self.analyze())

    def test_scrub_drops_the_digest(self):
        one, _ = self.fleet()
        self.analyze()
        self.assertTrue(os.path.isfile(one + SIDE))
        scrub.drop_parses(one)
        self.assertFalse(os.path.exists(one + SIDE))

    def test_an_archive_cleaned_while_it_was_read_leaves_no_digest_of_the_old_one(self):
        one, _ = self.fleet()
        real = usage._scan

        def scan(f, *rest):
            got = real(f, *rest)
            if getattr(f, "name", "") == one and not os.path.exists(one + ".new"):   # the scrub: a new file in its place
                shutil.copy2(one, one + ".new")
                os.replace(one + ".new", one)
                scrub.drop_parses(one)
            return got
        with mock.patch.object(usage, "_scan", scan):
            want = self.analyze()
        self.assertFalse(os.path.exists(one + SIDE))
        self.assertEqual(self.analyze(), want)
        self.assertTrue(os.path.exists(one + SIDE))

    def test_a_long_reading_tells_how_far_it_is(self):
        from modules.coach import facts
        self.fleet()
        err, out = io.StringIO(), io.StringIO()
        with mock.patch.object(facts, "FIRST_WORD", 0), mock.patch.object(facts, "NEXT_WORD", 0), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            self.analyze()
        self.assertEqual((err.getvalue().splitlines(), out.getvalue()),
                         (["Reading the journal archives: 1 of 2", "Reading the journal archives: 2 of 2"], ""))
        with mock.patch.object(facts, "FIRST_WORD", 0), contextlib.redirect_stderr(err := io.StringIO()):
            self.analyze()
        self.assertEqual(err.getvalue(), "")   # nothing to read


if __name__ == "__main__":
    unittest.main()
