"""A long-lived hub's first snapshot does not carry what only piles up: finished schedule jobs and the delivery records of
old delivered messages. The page reads them on demand: the finished jobs with the schedule screen, a message's record with
the feed rows that show it."""
import json
import unittest

from core import reducer, views

try:
    from core import snapcut
    JOBS_SHOWN, MESSAGES_SHOWN = snapcut.SCHEDULE_ENDED_SHOWN, snapcut.MESSAGES_SETTLED_SHOWN
except ImportError:   # a core before the cut: the same numbers, so the checks below fail on what the snapshot carries
    JOBS_SHOWN, MESSAGES_SHOWN = 30, 400

NOW = 5000


def _job(i, state, since):
    return {"id": i, "session": "maps", "state": state, "kind": "cron", "cron": "0 10 * * *", "runs": 1, "by": "x",
            "command": "", "prompt": "check the tiles " + "x" * 1000, "since": since, "created": 1}


def _state(ended=0, settled=0):
    st = reducer.empty()
    for i in range(ended):
        st["schedule"][f"old{i}"] = _job(f"old{i}", "removed" if i % 2 else "done", 1000 + i)
    st["schedule"]["live"] = _job("live", "active", 1)
    st["schedule"]["exp"] = {**_job("exp", "expired", 1), "until": 5}
    for i in range(settled):
        st["messages"][f"m{i}"] = {"id": f"m{i}", "state": "delivered", "attempt": 1, "text": "t", "to": "maps",
                                   "delivered_at": 100 + i}
    st["messages"]["q"] = {"id": "q", "state": "queued", "attempt": 0, "text": "t", "to": "maps"}
    return st


def _reader(st):
    r = views.Reader()
    r.state = st
    return r


def _size(x):
    return len(json.dumps(x, ensure_ascii=False, separators=(",", ":")))


class FinishedJobs(unittest.TestCase):
    def test_the_snapshot_carries_the_newest_finished_jobs_and_their_count(self):
        snap = _reader(_state(ended=800)).snapshot(now=NOW)
        ids = {j["id"] for j in snap["schedule"]}
        self.assertTrue({"live", "exp"} <= ids)   # live and expired (a decision waits) stay whole
        ended = [j for j in snap["schedule"] if j["state"] in ("done", "removed")]
        self.assertEqual(len(ended), JOBS_SHOWN)
        self.assertEqual({j["id"] for j in ended}, {f"old{i}" for i in range(800 - JOBS_SHOWN, 800)})
        self.assertEqual(snap["schedule_ended"], 800)

    def test_the_whole_list_of_finished_jobs_is_read_on_demand(self):
        jobs = views.schedule_ended(_state(ended=800), now=NOW)
        self.assertEqual(len(jobs), 800)
        self.assertEqual({j["state"] for j in jobs}, {"done", "removed"})
        whole = next(j for j in jobs if j["id"] == "old0")
        self.assertEqual(whole["prompt"], _job("old0", "done", 0)["prompt"])   # whole, as the snapshot had it before

    def test_a_few_finished_jobs_all_stay(self):
        snap = _reader(_state(ended=5)).snapshot(now=NOW)
        self.assertEqual(len(snap["schedule"]), 7)
        self.assertEqual(snap["schedule_ended"], 5)


class SettledMessages(unittest.TestCase):
    def test_old_delivered_records_leave_the_snapshot_and_undelivered_stay(self):
        msgs = _reader(_state(settled=1000)).snapshot(now=NOW)["messages"]
        self.assertIn("q", msgs)
        self.assertEqual(len(msgs), MESSAGES_SHOWN + 1)
        self.assertIn("m999", msgs)
        self.assertNotIn("m0", msgs)

    def test_delivered_in_the_same_second_the_later_arrival_stays(self):
        st = _state(settled=MESSAGES_SHOWN + 1)
        for m in st["messages"].values():
            m["delivered_at"] = 100   # a fast hub: all delivered within one second
        msgs = _reader(st).snapshot(now=NOW)["messages"]
        self.assertNotIn("m0", msgs)
        self.assertIn(f"m{MESSAGES_SHOWN}", msgs)

    def test_the_feed_rows_bring_the_records_of_their_messages(self):
        r = _reader(_state(settled=1000))
        snap = r.snapshot(now=NOW)
        rows = [{"kind": "in", "id": "m0"}, {"kind": "in", "id": "q"}, {"kind": "out", "id": "m1"}, {"kind": "in"}]
        got = r.message_records(rows)
        self.assertEqual(set(got), {"m0", "q"})
        self.assertEqual(got["q"], snap["messages"]["q"])   # the same record the snapshot carries
        self.assertEqual(got["m0"]["state"], "delivered")
        self.assertEqual(got["m0"]["delivered_at"], 100)


class LongLivedHub(unittest.TestCase):
    def test_its_first_snapshot_stays_small(self):
        snap = _reader(_state(ended=800, settled=3000)).snapshot(now=NOW)
        self.assertLess(_size(snap["schedule"]), 60_000)
        self.assertLess(_size(snap["messages"]), 120_000)


if __name__ == "__main__":
    unittest.main()
