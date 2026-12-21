"""A command job whose writer went, and a command job that fails.

The case (journal 15-17.12): an executor set a daily command job `hub run … script.sh`, handed it to its lead (`hub
schedule retarget`) and was removed. The clock ran the command as the executor (schedule.speaker_of), `hub run` was
refused — "session … is removed: nobody would read the result" — the command ended with code 1, and schedule.ran
told nobody: three runs were lost and the lead heard of it from the owner.

Now the run of a gone writer's own job that is handed to a live session goes on, speaking as the writer (no gates of
the target), and its outcome comes to the target (core/hubrun._handed); a failed command job is told once to whoever
reads it (core/schedran.py), the same failure again is not."""
import tests  # noqa: F401 — keep this machine's settings out
import os
import tempfile
import unittest

import platforms
from core import executors, hubrun, reducer, schedran, schedule
from modules.scheduler.clock import Clock

OWNER = {"channel": "cli", "owner": True}
SCRIPT = "/home/x/maps/research/scripts/queue.sh"


def by(name, **more):
    return {"channel": "session", "owner": False, "sender": name, **more}


class Case(unittest.TestCase):
    def setUp(self):
        self.st, self.seq = reducer.empty(), 0
        self.ok("core.started", None, ran_told=1)
        self.ok("session.requested", "hub", cwd="/h", session_id="s-hub", kind="hub", **OWNER)
        self.ok("session.started", "hub")
        for name in ("maps", "docs"):
            self.ok("session.requested", name, cwd=f"/{name}", session_id=f"s-{name}", role="agent", about=name,
                    mode="bypassPermissions", **OWNER)
            self.ok("session.started", name)
        self.ok("task.run_requested", "maps-1", task="index the pages", **by("maps"))
        for type, entity, data in executors.events_for(self.st, "maps-1", self.st["runs"]["maps-1"],
                                                       cwd="/maps/.claude/worktrees/maps-1", worktree=None):
            self.ok(type, entity, **data)
        self.ok("session.started", "maps-1")

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, _, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 10_000 + self.seq * 10, "type": type,
                                                   "entity": entity, "data": data})
        return why

    def ok(self, type, entity=None, **data):
        why = self.ev(type, entity, **data)
        self.assertIsNone(why, (type, entity, data))
        return self.seq

    def to(self, name):
        return [str(m["text"]) for m in self.st["messages"].values() if m["session"] == name]

    def remove(self, name):
        if self.st["sessions"][name].get("role") != "executor":
            self.st["sessions"][name]["state"] = "removed"   # an agent leaves on the owner's dismissal: its end state
            return
        self.ok("session.stop_requested", name, **OWNER)
        self.ok("session.remove_requested", name, **OWNER)
        self.assertEqual(self.st["sessions"][name]["state"], "removed")

    def job(self, jid="queue", session="maps", writer="maps-1", command=None):
        """The executor's way: set for itself, hand it over (a new command for another is refused)."""
        self.ok("schedule.set", jid, every="1d", command=command or f"hub run --until 3h {SCRIPT}", **by(writer))
        if session:
            self.ok("schedule.retarget", jid, session=session, **by(writer))
        return self.st["schedule"][jid]

    def fire(self, jid="queue", code=1, **more):
        """A slot comes, the clock starts the command and reports its code."""
        self.ok("schedule.due", jid, slot=10_000 + (self.seq + 1) * 10)
        slot = self.st["schedule"][jid]["run_slot"]
        self.ok("schedule.started", jid, slot=slot)
        return self.ev("schedule.ran", jid, slot=slot, exit=code, took=2.0, **more)

    def run_from_job(self, writer="maps-1", jid="queue"):
        return self.ev("run.requested", writer, command=SCRIPT, cwd="/home/x/maps", until_at=10_000 + self.seq * 10 + 3600,
                       **by(writer, schedule_job=jid))


class GoneWritersRun(Case):
    def test_schedule_handover_never_transfers_a_workers_private_command_or_its_log(self):
        from core.daemon import Hub
        from types import SimpleNamespace
        self.ok("core.started", **Hub.started_data(SimpleNamespace(config={"coordination_efficiency": True}, host=None, app_release=lambda: None)))
        self.job()
        task, = self.st["delegations"].values()
        self.ok("turn.started", "maps-1", marker=task["message"])
        private = self.ok("run.requested", "maps-1", command="check", cwd="/w", until_at=20000, **by("maps-1"))
        personal = f"run{private}"
        self.ok("core.run_started", personal, how="unit")
        self.assertIsNone(self.run_from_job())
        scheduled = f"run{self.seq}"
        self.ok("core.run_started", scheduled, how="unit")
        self.assertTrue(self.st["hub_runs"][personal].get("worker_sid"))
        self.assertNotIn("worker_sid", self.st["hub_runs"][scheduled])
        self.remove("maps-1")
        self.assertTrue(self.st["hub_runs"][personal].get("quiet"))
        self.assertEqual(hubrun.reader(self.st["hub_runs"][scheduled]), "maps")
        self.ok("core.run_ended", personal, reason="exit", code=0, log="/w/private.log", tail="private result")
        self.ok("core.run_ended", scheduled, reason="exit", code=0, log="/w/public.log", tail="job result")
        for key in ("private.log", "private result"):
            self.assertFalse(any(key in t for t in self.to("maps")))
        from core import passive
        end = f"m{self.seq}"
        self.assertFalse(any("job result" in t for t in self.to("maps")))
        self.assertEqual(list(self.st["sessions"]["maps"]["passive_notes"]), [end])
        self.assertTrue(passive.enabled(self.st))
        self.assertEqual(self.st["hub_runs"][scheduled]["tail"], "job result")

    def test_the_run_of_a_removed_executors_job_reports_to_the_lead(self):
        self.job()
        self.remove("maps-1")
        self.assertIsNone(self.run_from_job())   # refused before: "session maps-1 is removed: nobody would read the result"
        run = self.st["hub_runs"][f"run{self.seq}"]
        # it speaks as the writer: the clock and an older core run it with the writer's HUB_SESSION, never the lead's
        self.assertEqual((run["session"], run["to"], run["job"]), ("maps-1", "maps", "queue"))
        self.assertNotIn("root", run)
        self.assertEqual([r["id"] for r in hubrun.rows(self.st, "maps")], [run["id"]])   # the lead's background shows it
        self.assertEqual(hubrun.live_of(self.st, "maps"), [])   # and it does not hold the lead's sleep or closing
        self.ok("core.run_started", run["id"], how="unit", unit="u")
        self.ok("core.run_ended", run["id"], reason="exit", code=0, took=40, tail="12 pages queued\n", log="/l")
        told = [t for t in self.to("maps") if "hub run " + run["id"] in t]
        self.assertEqual(len(told), 1)
        self.assertIn("12 pages queued", told[0])
        self.assertIn("schedule job queue", told[0])
        self.assertFalse([t for t in self.to("maps-1") if run["id"] in t])

    def test_the_lead_that_goes_stops_it_quietly(self):
        self.job()
        self.remove("maps-1")
        self.assertIsNone(self.run_from_job())
        rid = f"run{self.seq}"
        self.ok("core.run_started", rid, how="unit", unit="u")
        self.assertEqual(self.st["hub_runs"][rid]["state"], "running")   # its gone writer does not stop it
        self.remove("maps")
        self.ok("session.started", "docs")   # any next event: the runs follow the sessions
        self.assertEqual((self.st["hub_runs"][rid]["state"], self.st["hub_runs"][rid]["quiet"]), ("stopping", True))

    def test_the_lead_may_stop_it(self):
        self.job()
        self.remove("maps-1")
        self.assertIsNone(self.run_from_job())
        rid = f"run{self.seq}"
        self.assertIsNotNone(self.ev("run.stop_requested", rid, **by("docs")))
        self.assertIsNone(self.ev("run.stop_requested", rid, **by("maps")))

    def test_without_a_live_target_it_is_refused_as_before(self):
        self.job(session=None)   # the executor's job for itself
        self.remove("maps-1")
        self.assertIn("removed", str(self.run_from_job()))
        self.job("other", session="docs")
        self.remove("docs")
        self.assertIn("removed", str(self.run_from_job(jid="other")))

    def test_only_from_its_own_command_job(self):
        self.ok("schedule.set", "lead", every="1d", command="true", **by("maps"))   # the lead's job, not the executor's
        self.remove("maps-1")
        self.assertIn("removed", str(self.run_from_job(jid="lead")))
        self.assertIn("removed", str(self.run_from_job(jid="no-such-job")))

    def test_a_live_writer_still_reads_its_own_run(self):
        self.job()
        self.assertIsNone(self.run_from_job())
        run = self.st["hub_runs"][f"run{self.seq}"]
        self.assertEqual((run["session"], run.get("to")), ("maps-1", None))

    def test_a_removed_job_starts_nothing(self):
        # a leftover process of the job's command keeps HUB_SCHEDULE_JOB: the job removed, the gone writer gets no run
        self.job()
        self.ok("schedule.remove_requested", "queue", **by("maps"))
        self.remove("maps-1")
        self.assertIn("removed", str(self.run_from_job()))

    def test_a_writer_removed_mid_run_hands_it_to_the_jobs_session(self):
        self.job()
        self.assertIsNone(self.run_from_job())   # the writer is live: its own run
        rid = f"run{self.seq}"
        self.ok("core.run_started", rid, how="unit", unit="u")
        self.st["hub_runs"][rid].update(root="m7", turn=12)   # started in a turn of the writer's
        self.remove("maps-1")
        run = self.st["hub_runs"][rid]
        self.assertEqual((run["state"], run.get("to")), ("running", "maps"))
        self.assertEqual([k for k in ("root", "turn") if k in run], [])   # the gone writer's chain stays behind
        self.ok("core.run_ended", rid, reason="exit", code=0, took=40, tail="done\n", log="/l")
        self.assertEqual(len([t for t in self.to("maps") if "hub run " + rid in t]), 1)

    def test_a_writers_own_run_of_no_handed_job_stops_as_before(self):
        self.job(session=None)
        self.assertIsNone(self.run_from_job())
        rid = f"run{self.seq}"
        self.remove("maps-1")
        self.assertEqual((self.st["hub_runs"][rid]["state"], self.st["hub_runs"][rid].get("to")), ("stopping", None))

    def test_a_handed_target_that_goes_passes_it_to_its_raiser(self):
        self.ok("task.run_requested", "maps-2", task="watch the queue", **by("maps"))
        for type, entity, data in executors.events_for(self.st, "maps-2", self.st["runs"]["maps-2"],
                                                       cwd="/maps/.claude/worktrees/maps-2", worktree=None):
            self.ok(type, entity, **data)
        self.ok("session.started", "maps-2")
        self.job(session="maps-2")
        self.remove("maps-1")
        self.assertIsNone(self.run_from_job())
        rid = f"run{self.seq}"
        self.assertEqual(self.st["hub_runs"][rid]["to"], "maps-2")
        self.remove("maps-2")
        self.assertEqual((self.st["hub_runs"][rid]["state"], self.st["hub_runs"][rid]["to"]), ("queued", "maps"))

    def test_a_renamed_target_keeps_it(self):
        self.job()
        self.remove("maps-1")
        self.assertIsNone(self.run_from_job())
        rid = f"run{self.seq}"
        hubrun.rename(self.st, "maps", "atlas")   # reducer._rename
        self.assertEqual(self.st["hub_runs"][rid]["to"], "atlas")


class FailureTold(Case):
    def test_the_journal_case(self):
        """The run is refused (the job is the executor's own, not handed over), the command fails: the lead hears of it once."""
        self.job(session=None)
        self.remove("maps-1")
        self.assertIsNone(self.fire(out="session maps-1 is removed: nobody would read the result\n"))
        told = [t for t in self.to("maps") if "schedule queue" in t]
        self.assertEqual(len(told), 1, self.to("maps"))
        for part in ("exit 1", "after 2 s", "logs/schedule/queue.log", "nobody would read the result", "maps-1"):
            self.assertIn(part, told[0])
        self.assertIsNone(self.fire(out="same\n"))   # the same failure the next day: not again
        self.assertEqual(len([t for t in self.to("maps") if "schedule queue" in t]), 1)

    def test_the_jobs_session_hears_it_and_again_after_a_success(self):
        self.job()
        self.assertIsNone(self.fire())
        self.assertIsNone(self.fire())
        self.assertIsNone(self.fire(code=0))
        self.assertIsNone(self.fire())
        self.assertIsNone(self.fire(code="timeout"))   # another failure
        told = [t for t in self.to("maps") if "schedule queue" in t]
        self.assertEqual(len(told), 3)
        self.assertIn("time limit", told[-1])
        self.assertFalse([t for t in self.to("maps-1") if "schedule queue" in t])

    def test_a_new_reader_or_a_new_command_hears_it(self):
        self.job()
        self.assertIsNone(self.fire())
        self.ok("schedule.retarget", "queue", session="docs", **by("maps-1"))
        self.assertIsNone(self.fire())
        self.assertEqual(len([t for t in self.to("docs") if "schedule queue" in t]), 1)
        self.ok("schedule.set", "queue", every="1d", command="hub run --until 2h other.sh", **by("docs"))
        self.assertIsNone(self.fire())
        self.assertEqual(len([t for t in self.to("docs") if "schedule queue" in t]), 2)

    def test_nobody_left_the_hub_hears_whose_it_was(self):
        self.job(session=None)
        self.remove("maps-1")
        self.remove("maps")
        self.assertIsNone(self.fire())
        told = [t for t in self.to("hub") if "schedule queue" in t]
        self.assertEqual(len(told), 1)
        self.assertIn("maps-1", told[0])

    def test_an_owners_job_tells_the_hub(self):
        self.ok("schedule.set", "backup", every="1d", command="backup.sh", **OWNER)
        self.assertIsNone(self.fire("backup", code=2))
        self.assertEqual(len([t for t in self.to("hub") if "schedule backup" in t and "exit 2" in t]), 1)

    def test_success_unknown_and_milestones_are_not_told_here(self):
        self.job()
        self.assertIsNone(self.fire(code=0))
        self.assertIsNone(self.fire(code="unknown"))
        self.ok("schedule.set", "progress-x", every="1h", command="exit 1", **by("maps"))
        self.assertFalse([t for t in self.to("maps") if "command failed" in t])

    def test_an_earlier_cores_journal_folds_as_it_did(self):
        self.ok("core.started", None)   # no ran_told: its rules
        self.job()
        self.assertIsNone(self.fire())
        self.assertFalse([t for t in self.to("maps") if "command failed" in t])
        self.assertNotIn("fail_told", self.st["schedule"]["queue"])

    def test_a_long_run_outlived_by_its_next_slot_is_still_recorded(self):
        """The clock reports a newer slot as due while the command still runs: the older run's outcome counts."""
        self.job()
        self.ok("schedule.due", "queue", slot=10_000 + self.seq * 10)
        first = self.st["schedule"]["queue"]["run_slot"]
        self.ok("schedule.started", "queue", slot=first)
        self.st["schedule"]["queue"]["last_slot"] = first
        self.ok("schedule.due", "queue", slot=first + 5)
        self.assertNotEqual(self.st["schedule"]["queue"]["run_slot"], first)
        self.assertIsNone(self.ev("schedule.ran", "queue", slot=first, exit=1, took=900))
        self.assertEqual(self.st["schedule"]["queue"]["last_exit"], 1)
        self.assertEqual(len([t for t in self.to("maps") if "schedule queue" in t]), 1)
        self.assertEqual(self.ev("schedule.ran", "queue", slot=first, exit=1), schedule.RUN_UNEXPECTED)   # once
        second = self.st["schedule"]["queue"]["run_slot"]
        self.ok("schedule.started", "queue", slot=second)
        self.ok("schedule.ran", "queue", slot=second, exit=0)

    def test_an_outlived_milestone_run_that_told_the_owner_is_not_silent(self):
        self.ok("schedule.set", "progress-x", every="1h", command="report.sh", **by("maps"))
        first = self.st["schedule"]["progress-x"]["run_slot"]   # a new milestone runs at once
        self.ok("schedule.started", "progress-x", slot=first)
        self.st["schedule"]["progress-x"]["last_slot"] = first
        self.ok("schedule.due", "progress-x", slot=10_000 + (self.seq + 1) * 10)
        self.ok("owner.notify", None, text="build 3/5", **by("maps", schedule_job="progress-x"))
        self.assertIsNone(self.ev("schedule.ran", "progress-x", slot=first, exit=0))
        self.assertFalse([t for t in self.to("maps") if "progress-x" in t])

    def test_an_outlived_milestone_run_that_told_nothing_is_silent(self):
        self.ok("schedule.set", "progress-x", every="1h", command="report.sh", **by("maps"))
        first = self.st["schedule"]["progress-x"]["run_slot"]
        self.ok("schedule.started", "progress-x", slot=first)
        self.st["schedule"]["progress-x"]["last_slot"] = first
        self.ok("schedule.due", "progress-x", slot=10_000 + (self.seq + 1) * 10)
        self.assertIsNone(self.ev("schedule.ran", "progress-x", slot=first, exit="timeout"))
        self.assertEqual(self.st["schedule"]["progress-x"]["note_none"], 1)

    def test_a_removed_jobs_failure_is_not_told(self):
        self.job()
        self.ok("schedule.due", "queue", slot=10_000 + (self.seq + 1) * 10)
        slot = self.st["schedule"]["queue"]["run_slot"]
        self.ok("schedule.started", "queue", slot=slot)
        self.ok("schedule.remove_requested", "queue", **by("maps"))
        self.assertIsNone(self.ev("schedule.ran", "queue", slot=slot, exit=1))
        self.assertFalse([t for t in self.to("maps") if "schedule queue" in t])


class ClockTail(unittest.TestCase):
    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="gone-writer-")
        self.addCleanup(platforms.current.rmtree, self.state)
        self.clock = Clock(self.state)
        os.makedirs(self.clock.logs, exist_ok=True)
        self.log = os.path.join(self.clock.logs, "queue.log")

    def write(self, text, mark=False):
        with open(self.log, "a", encoding="utf-8") as f:
            f.write(text)
            if mark:
                self.clock.offsets["queue"] = f.tell()

    def test_this_runs_output_masked_before_the_cut(self):
        self.write("--- earlier run\nold output without a line break")
        self.write("\n--- this run\n", mark=True)
        key = "sk-ant-api03-" + "A1b2C3d4" * 12
        self.write(f"start\nAPI_KEY={key}\n" + "x" * (schedran.OUT - 30) + "\nfailed: no sign-in\n")
        tail = self.clock.failure("queue", 1, {"schedule": {}})
        self.assertTrue(tail.endswith("failed: no sign-in\n"))
        self.assertLessEqual(len(tail), schedran.OUT)
        self.assertNotIn("old output", tail)
        self.assertNotIn(key[-20:], tail)

    def test_nothing_on_success_or_on_a_failure_already_told(self):
        self.write("--- run\n", mark=True)
        self.write("boom\n")
        self.assertIsNone(self.clock.failure("queue", 0, {}))
        job = {"command": "queue.sh"}
        job["fail_told"] = {"code": 1, "to": "maps", "cmd": schedran._cmd(job)}
        self.write("--- run\n", mark=True)
        self.write("boom\n")
        self.assertIsNone(self.clock.failure("queue", 1, {"schedule": {"queue": job}}))
        for other in ({"code": 2}, {"command": "other.sh"}):   # another code, another command: told again, with output
            self.write("--- run\n", mark=True)
            self.write("boom\n")
            self.assertEqual(self.clock.failure("queue", other.get("code", 1), {"schedule": {"queue": {**job, **other}}}),
                             "boom\n")


if __name__ == "__main__":
    unittest.main()
