"""After a journal rotation, the feed a restarted page serves (/api/timeline: the live reader of the new journal plus
the rows History.lost brings back from the parsed archive) has every row the whole journal gives, from its first served
row on. The rows below lie where the carry's fold differs from the core's: the carried events of a session are folded
on the carry's base (the state before the first carried event, weeks older than the session's share) and without the
events of other entities that changed the session inside its share.

Seen on a real rotation (a copy of a hub's journal, 199 rows lost in 53 feeds, 77 of them of carried events):
- B: an event that is not the session's changes the session inside its share - a task closed by its setter
  (delegation.done) puts the executor into its handover, a schedule job's firing (schedule.due) wakes a sleeping
  session; folded without it, the handover's "handed things over and fell asleep" and the "raised again" rows are lost;
- A: the base holds the session as it was weeks before its share (asleep, with an old unread line): its carried
  turns are refused ("the session is asleep") and their rows are lost.
"""
import tests  # noqa: F401 - ignore the machine's settings
import contextlib
import os
import tempfile
import types
import unittest

import platforms
from core import executors, history, i18n, journal, reducer, views

OWNER = {"channel": "cli", "owner": True}


def by(name):
    return {"channel": "session", "owner": False, "sender": name}


class CarryRows(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="carry-rows-")
        self.path = os.path.join(self.dir, "journal.jsonl")
        self.st, self.seq = reducer.empty(), 0
        i18n.use("en")

    def tearDown(self):
        platforms.current.rmtree(self.dir)

    def ev(self, type, entity=None, src="core", **data):
        """One event folded and written as hubd writes it (a refusal - its core.rejected line after it)."""
        self.seq += 1
        e = {"seq": self.seq, "ts": 1000 + self.seq, "src": src, "type": type, "entity": entity, "data": data}
        self.st, _, why = reducer.reduce(self.st, e)
        lines = [e]
        if why is not None:
            self.seq += 1
            lines.append({"seq": self.seq, "ts": 1000 + self.seq, "src": "core", "type": "core.rejected",
                          "entity": entity, "data": {"of": e["seq"], "reason": str(why)}})
            self.st["seq"] = self.seq
        with open(self.path, "a", encoding="utf-8") as f:
            f.writelines(journal._line(x) for x in lines)
        return why

    def session(self, name, **data):
        self.assertIsNone(self.ev("session.requested", name, cwd=f"/{name}", session_id=f"s-{name}", **data, **OWNER))
        self.assertIsNone(self.ev("session.started", name, src="hook"))

    def turn(self, name, text, result):
        self.ev("message.received", None, to=name, text=text, **OWNER)
        self.ev("turn.started", name, src="hook", marker=f"m{self.seq}")
        self.ev("turn.result", name, src="hook", text=result)
        self.ev("turn.stopped", name, src="hook")

    def quiet(self):
        """A session quiet since long ago: its share keeps the carry's base (the state before it) that old."""
        self.session("quiet")
        self.ev("message.received", None, to="quiet", text="old order", **OWNER)

    def served(self, name, per_session):
        """Rotate; the rows (seq, kind) the whole journal gives the feed from the first served row on, and those the
        restarted page serves."""
        whole = views.Reader()
        whole.feed_all(journal.read(self.path))
        journal.rotate(self.dir, self.st, keep=1, per_session=per_session)
        live = views.Reader()
        live.feed_all(journal.read(self.path))
        if hasattr(history.History, "lost"):   # the page's answer: the live feed and the rows back from the archive
            h = history.History(self.dir)
            h.build_all()
            out = h.timeline(types.SimpleNamespace(reader=live), contextlib.nullcontext, name, 0, None, views.shown_line)["items"]
        else:   # a core without it: the live feed alone
            out = [it for it in live.timelines.get(name) or [] if views.shown_line(it)]
        self.assertTrue(out, f"{name}: an empty feed after the rotation")
        low = min(it["seq"] for it in out)
        rows = lambda items: [(it["seq"], it.get("kind")) for it in items if it["seq"] >= low and views.shown_line(it)]  # noqa: E731
        return rows(whole.timelines[name]), rows(out), whole.timelines[name]

    def test_b_a_handover_started_by_the_setter_closing_the_task(self):
        self.session("hub", kind="hub")
        self.session("maps", role="agent", about="Maps")
        self.quiet()
        self.assertIsNone(self.ev("task.run_requested", "maps-fix", task="fix the map", **by("maps")))
        for type, entity, data in executors.events_for(self.st, "maps-fix", self.st["runs"]["maps-fix"],
                                                       cwd="/maps/.claude/worktrees/x", worktree=None):
            self.assertIsNone(self.ev(type, entity, **data))
        (d,) = [d for d in self.st["delegations"].values() if d["session"] == "maps-fix"]
        self.ev("session.started", "maps-fix", src="hook")
        self.ev("turn.started", "maps-fix", src="hook", marker=d["message"], prompt_head="task")
        self.ev("turn.result", "maps-fix", src="hook", text="done: the map is fixed")
        self.ev("turn.stopped", "maps-fix", src="hook")
        for i in range(10):   # the setter talks on: the closing falls out of its share
            self.turn("maps", f"next {i}", f"next result {i}")
        self.assertIsNone(self.ev("delegation.done", d["id"], **by("maps")))
        for i in range(10):
            self.turn("maps", f"later {i}", f"later result {i}")
        (req,) = [m for m in self.st["messages"].values() if m["session"] == "maps-fix" and m["state"] != "delivered"]
        self.ev("turn.started", "maps-fix", src="hook", marker=req["id"], prompt_head="HANDOFF-REQUEST")
        self.ev("turn.result", "maps-fix", src="hook", text="HANDOFF-DONE\nDone: handed over")
        self.ev("turn.stopped", "maps-fix", src="hook")
        self.assertEqual(self.st["sessions"]["maps-fix"]["state"], "asleep")
        want, got, whole = self.served("maps-fix", per_session=9)   # from its birth on
        self.assertIn(i18n.t("core.views.handoff_asleep"), [it.get("text") for it in whole])
        self.assertEqual(got, want)

    def test_b_a_sleeping_session_woken_by_a_schedule_job(self):
        self.session("maps", role="agent", about="Maps")
        self.quiet()
        self.assertIsNone(self.ev("schedule.set", "maps-tick", every="1h", prompt="check the build", session="maps",
                                  **OWNER))
        self.turn("maps", "first", "first result")
        self.ev("session.ended", "maps", src="hook", reason="prompt_input_exit")
        self.assertIn(self.st["sessions"]["maps"]["state"], ("asleep", "parked"))
        self.assertIsNone(self.ev("schedule.due", "maps-tick", slot=1000 + self.seq))
        self.assertEqual(self.st["sessions"]["maps"]["state"], "starting")
        self.ev("session.started", "maps", src="hook", session_id="s-maps", source="resume")
        self.turn("maps", "after", "after result")
        want, got, whole = self.served("maps", per_session=8)
        self.assertEqual(got, want)

    def forwarded(self, name, a, b):
        self.assertIsNone(self.ev("session.folder_forwarded", name, path=f"/{name}", sessions=[name], ok=True,
                                  branch="main", ref="origin/main", count=1, **{"from": a, "to": b}))

    def test_a_the_base_holds_a_line_the_session_read_long_ago(self):
        # the core's quiet line "your folder was fast-forwarded" waits unread until the next turn; the base holds it
        # unread, so the next fast-forward inside the share widened that old line instead of making a row of its own
        self.session("a")
        self.forwarded("a", "1" * 40, "2" * 40)
        self.quiet()
        for i in range(5):   # the line is read with the next turn, outside the share
            self.turn("a", f"task {i}", f"result {i}")
        self.ev("message.received", None, to="a", text="one more thing", **OWNER)   # its share starts here
        self.forwarded("a", "2" * 40, "3" * 40)
        self.ev("turn.started", "a", src="hook", marker=f"m{self.seq - 1}")
        self.ev("turn.result", "a", src="hook", text="done")
        self.ev("turn.stopped", "a", src="hook")
        want, got, whole = self.served("a", per_session=5)
        self.assertEqual(got, want)


if __name__ == "__main__":
    unittest.main()
