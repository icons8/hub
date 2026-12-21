"""Offline CLI tests intercept external commands before launch."""
import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = next((p for p in HERE.parents if (p / "core/journal.py").is_file()), None) or HERE.parents[2] / "code"
SCRIPT = HERE / "progress.py" if (HERE / "progress.py").is_file() else ROOT / "hub-home/scripts/progress.py"
if __name__ == "__main__":
    if "--before" in sys.argv:
        SCRIPT = HERE / "before.py"
        sys.argv.remove("--before")
    if "--core" in sys.argv:
        i = sys.argv.index("--core")
        ROOT = Path(sys.argv[i + 1]).resolve()
        del sys.argv[i:i+2]
    sys.path.insert(0, str(ROOT))
from core import journal, reducer


def state():
    st = reducer.empty()
    st.update(seq=40, started_seq=1, task_dependencies_seq=1, coord_dispatch_seq=1,
              coord_delivery_seq=1, coord_scope_seq=1, coord_updates_seq=1, coord_actions_seq=1,
              coord_mail_seq=1, coord_decisions_seq=1, task_flow_seq=1, service_facts_seq=1, flow_epoch=1)
    st["schedule"]["progress-demo"] = dict(id="progress-demo", by="lead", command_by={"session": "lead"},
                                         root="m1", created=120, command="progress.py", state="active")
    for name in ("lead", "worker", "other"):
        st["sessions"][name] = dict(name=name, session_id=name + "-id", state="idle", turn_seq=21)
    st["delegations"]["d10"] = dict(id="d10", by="lead", setter_sid="lead-id", session="worker",
        root="m1", created=100, since=200, state="replied", attempt_seq=20, replied_seq=30, report_seq=30,
        answered_at=200, message="m10", reply="Unverified text")
    return st


def line(seq, kind, data, entity=None):
    return json.dumps(dict(seq=seq, type=kind, ts=201, data=data, entity=entity, src="core")).encode() + b"\n"


def fixture(folder, st):
    path = folder / "journal.jsonl"
    path.write_bytes(line(st["seq"], "core.snapshot", {"state": st, "why": "rotate"}))
    journal.save_state(str(folder), st)
    return path


def invoke(script, folder, st, args=("worker=Group",), now=2120, said=b"", title="Overview", dry=False):
    """Capture notices and the former text list in one place."""
    import builtins
    old_open, old_size = builtins.open, os.path.getsize
    original = script.name == "before.py"
    def legacy(path):
        return original and str(path).replace("\\", "/").endswith("/journal.jsonl")
    def opened(path, *a, **kw):
        return io.BytesIO(said) if legacy(path) else old_open(path, *a, **kw)
    def size(path):
        return len(said) if legacy(path) else old_size(path)

    sends = []
    def capture(cmd, **kw):
        if original and cmd == "hub task list":
            rows = [f"{d['id']} → {d['session']} {d['state']}" for d in st["delegations"].values()
                    if d["state"] not in ("archived", "done")]
            if any(d["state"] == "archived" for d in st["delegations"].values()):
                rows.append("Archive")
            return subprocess.CompletedProcess(cmd, 0, stdout="\n".join(rows))
        if not isinstance(cmd, list) or "notify" not in cmd:
            raise AssertionError("Unexpected command")
        sends.append((cmd, kw))
        return subprocess.CompletedProcess(cmd, 0)

    stdout = io.StringIO()
    argv = [str(script), *(["--dry-run"] if dry else []), "progress-demo", title, *args]
    env = {"HUB_STATE_DIR": str(folder), "HUB_CONFIG_DIR": str(folder),
           "HUB_SCHEDULE_JOB": "progress-demo", "HUB_SESSION": "lead"}
    with patch.dict(os.environ, env), patch.object(sys, "argv", argv), patch.object(sys, "path", sys.path.copy()), \
            patch("builtins.open", opened), patch("os.path.getsize", size), patch("time.time", return_value=now), \
            patch("subprocess.run", capture), patch("subprocess.Popen", side_effect=AssertionError("Unexpected launch")), \
            contextlib.redirect_stdout(stdout):
        runpy.run_path(str(script), run_name="__main__")
    msg = stdout.getvalue().removesuffix("\n")
    if dry:
        if sends:
            raise AssertionError("Unexpected send during --dry-run")
    else:
        if len(sends) != 1:
            raise AssertionError("Expected a single update")
        cmd, kw = sends[0]
        if original:
            assert cmd[-1] == msg
        else:
            assert cmd[-4:] == ["notify", "--id", "progress-demo", "-"]
            assert not kw.get("shell") and kw.get("input") == msg.encode("utf-8")
    return msg


class Progress(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.st = state()
        self.d = self.st["delegations"]["d10"]

    def show(self, *args, **kw):
        fixture(self.folder, self.st)
        return invoke(SCRIPT, self.folder, self.st, args or ("worker=Group",), **kw)

    def test_receipt_not_another_conversation(self):
        # Counting only closed tasks or looking at the last utterance would return zero.
        other = line(39, "session.said", {"text": "PRIVATE & %PATH% | <unrelated response>"}, "worker")
        msg = self.show(said=other)
        self.assertIn("submitted 1 of 1", msg)
        self.assertIn("report submitted, in review", msg)
        self.assertIn("32 min", msg)
        self.assertNotIn("PRIVATE", msg)
        self.assertNotIn("Unverified text", msg)


    def test_select_at_creation_by_owner_root_and_name(self):
        for i, change in enumerate((dict(created=121), dict(by="other"), dict(root="m2"),
                                    dict(state="done", since=110)), start=11):
            self.st["delegations"][f"d{i}"] = dict(self.d, id=f"d{i}", **change)
        msg = self.show()
        self.assertIn("d10", msg)
        self.assertIn("submitted 1 of 1", msg)
        self.st["delegations"]["d15"] = dict(self.d, id="d15", state="working", created=109)
        self.assertIn("ambiguous", self.show())
        self.assertIn("submitted 1 of 1", self.show("d10=First"))
        self.assertIn("submitted 1 of 2", self.show("d10=First", "d15=Second"))
        self.assertIn("no data", self.show("d99=Missing"))
        self.assertIn("no data", self.show("d12=Other"))

    def test_no_guessing_from_latest_or_changed_session(self):
        self.st["sessions"]["lead"]["session_id"] = "new"
        self.assertIn("no data", self.show())
        self.st["sessions"]["lead"]["session_id"] = "lead-id"
        self.d.update(created=121)
        self.assertIn("no data", self.show())
        self.d.update(created=100)
        self.st["schedule"].clear()
        self.assertIn("no data", self.show())

    def test_reassignment_and_deduplication(self):
        self.st["messages"]["m10"] = dict(to="worker", session="other", delegation="d10")
        self.d.update(session="other")
        self.assertIn("d10", self.show())
        self.assertIn("submitted 1 of 1", self.show("worker=One", "d10=Duplicate"))
        self.st["messages"]["m10"]["session"] = "worker"
        self.assertIn("no data", self.show("d10=One"))

    def test_report_and_attempt_are_both_required(self):
        for change in (dict(report_seq=None), dict(attempt_seq=31), dict(replied_seq=31),
                       dict(attempt_seq=None), dict(report_seq=41, replied_seq=41), dict(held={"seq": 25}),
                       dict(bg_held={"seq": 25}), dict(state="working"), dict(state="stopped"),
                       dict(state="archived"), dict(state="spec"), dict(passed_seq=31)):
            with self.subTest(change=change):
                self.st["delegations"]["d10"] = dict(self.d, **change)
                self.assertNotIn("submitted 1", self.show())
        self.st["delegations"]["d10"] = dict(self.d, report_seq=None)
        self.assertIn("unconfirmed", self.show())
        self.assertIn("confirmed 0", self.show())

    def test_rework_can_still_say_replied(self):
        child = dict(self.d, id="d15", session="other", parent="d10", by="worker",
                     for_session="worker", setter_sid="worker-id", attempt_seq=25, replied_seq=24, report_seq=24)
        self.st["delegations"]["d15"] = child
        self.assertIn("new attempt", self.show())
        self.assertIn("interim", self.show())
        child.update(attempt_seq=21, replied_seq=25, report_seq=25)
        self.assertNotIn("submitted 1", self.show())
        child.update(state="done", success_seq=25, since=199)
        self.assertIn("submitted 1 of 1", self.show())
        child.update(since=204)
        self.assertNotIn("submitted 1", self.show())
        child.update(parent="d12", state="working")
        self.assertIn("submitted 1 of 1", self.show())

    def test_waits_delays_and_unrelated_questions(self):
        self.d.update(state="waiting-owner", timed_out=True)
        self.assertIn("owner", self.show())
        self.assertIn("delayed", self.show())
        self.d.update(state="replied", timed_out=False)
        self.st["sessions"]["worker"]["waiting"] = dict(turn=20, text="PRIVATE", ts=201)
        self.assertIn("waiting", self.show())
        self.st["sessions"]["worker"]["waiting"]["turn"] = 33
        self.assertIn("submitted 1 of 1", self.show())
        self.st["messages"]["m25"] = dict(mail_kind="blocker", mail_task="d10", mail_attempt=20,
            mail_sessions=["worker-id", "lead-id"], sender="worker", session="lead", text="PRIVATE", state="queued")
        self.assertIn("blocker", self.show())
        self.assertNotIn("PRIVATE", self.show())
        self.st["messages"]["m25"]["mail_attempt"] = 18
        self.assertIn("submitted 1 of 1", self.show())

    def test_order_before_and_after_reading(self):
        self.st["sessions"]["lead"]["role"] = "agent"
        self.d.update(last_order="m31", for_session="lead", dispatch_seq=10)
        m = self.st["messages"]["m31"] = dict(id="m31", about="d10", sender="lead", session="worker",
            state="queued", order_attempt=20, order_sessions=["lead-id", "worker-id"])
        self.assertIn("revision", self.show())
        m.update(state="delivered", read_seq=32, order_attempt=32)
        self.d.update(attempt_seq=32)
        self.assertIn("revision", self.show())
        self.d.update(report_seq=33, replied_seq=33)
        self.assertIn("submitted 1 of 1", self.show())
        m.update(state="failed", read_seq=None)
        self.assertIn("submitted 1 of 1", self.show())

    def test_dependent_queue_and_background_results(self):
        self.st["runs"] = {"x": dict(parent="d10", by="worker", minihub=True, state="after")}
        self.assertNotIn("submitted 1", self.show())
        self.st["runs"].clear()
        run = dict(task="d10", session="worker", state="running", run_attempt=20, worker_sid="worker-id")
        self.st["hub_runs"] = {"x": run}
        self.assertNotIn("submitted 1", self.show())
        run.update(state="done", outcome="m25")
        self.st["messages"]["m25"] = dict(state="delivered")
        self.assertNotIn("submitted 1", self.show())
        self.st["messages"]["m25"]["read_seq"] = 24
        self.assertIn("submitted 1 of 1", self.show())
        run.update(run_attempt=19, state="running")
        self.assertIn("submitted 1 of 1", self.show())

    def test_recorded_result_pending_verified_and_failed(self):
        from core import taskflow
        plan = dict(verify=True, id="d10", epoch=1, session="worker", worker="worker-id", setter="lead",
                    setter_sid="lead-id", copy=taskflow.digest(None), mode="research", steps={}, result={})
        self.st["sessions"]["worker"]["raised_by"] = "lead"
        self.d.update(flow=plan, flow_id=taskflow.digest(plan), for_session="lead")
        self.assertNotIn("submitted 1", self.show())
        proof = dict(head="a"*40, target="a"*40, fingerprint="b"*64, ahead=0)
        row = dict(key="result", proof=proof, task=self.d["flow_id"], attempt=20, value={}, seq=29)
        row["digest"] = taskflow.digest(row)
        self.d.update(outputs={"result": row})
        self.st["flow_checks"] = {"30": dict(task="d10", attempt=20)}
        self.assertIn("submitted 1 of 1", self.show())
        self.st["flow_checks"].clear()
        self.d.update(flow_report=30)
        self.assertNotIn("submitted 1", self.show())
        self.d["flow_seal"] = taskflow.digest([30, self.d["reply"], self.d["outputs"]])
        self.assertIn("submitted 1 of 1", self.show())
        row["attempt"] = 19
        self.assertNotIn("submitted 1", self.show())

    def test_closure_is_not_always_success(self):
        self.d.update(state="done")
        self.assertIn("closed", self.show())
        self.assertNotIn("accepted", self.show())
        self.d.update(success_seq=30)
        self.assertIn("accepted", self.show())
        self.d.update(success_seq=None, report_seq=None)
        self.assertNotIn("submitted 1", self.show())

    def test_snap_tail_rejection_rotation_and_missing_data(self):
        def read():
            return invoke(SCRIPT, self.folder, self.st, dry=True)
        self.assertIn("no data", read())
        p = fixture(self.folder, self.st)
        # Rejection voids the previous fact even when its data looks like a closure.
        done = line(41, "delegation.done", {"channel": "owner", "owner": True}, "d10")
        rejected = line(42, "core.rejected", {"of": 41})
        with p.open("ab") as f:
            f.write(done + rejected + b'{"unfinished":')
        self.assertIn("in review", read())
        p = fixture(self.folder, self.st)
        with p.open("ab") as f:
            f.write(done)
        self.assertIn("closed", read())
        self.d.update(state="stopped")
        p.write_bytes(line(52, "core.snapshot", {"state": self.st, "why": "rotate"}))
        self.assertIn("stopped", read())
        p.write_bytes(b'{"broken":\n')
        self.assertIn("no data", read())

    def test_cli_stdin_only_and_no_send_on_preview(self):
        title = 'Title " & echo %PATH% | < 1 > 0'
        self.assertIn(title, self.show(title=title))
        self.assertIn("submitted 1 of 1", self.show(dry=True))

    def test_followup_is_not_a_rework_order(self):
        self.d.update(attempt_seq=33, open_nudged=300, open_read=True)
        msg = self.show()
        self.assertIn("new attempt", msg)
        self.assertNotIn("revision", msg)
        self.assertNotIn("submitted 1", msg)

    def test_task_specific_waiting_and_absent_worker(self):
        sess = self.st["sessions"]["worker"]
        sess["asks"] = [dict(delegation="d10", since=150)]
        self.assertIn("owner", self.show())
        sess["asks"][0]["delegation"] = "d11"
        sess["questions"] = {"other": dict(task="d10", ts=190)}
        self.assertIn("waiting", self.show())
        sess["questions"].clear()
        sess["background"] = {"b": dict(task="d10", since=203, kind="agent")}
        self.assertNotIn("submitted 1", self.show())
        sess["background"]["b"]["task"] = "d11"
        self.assertIn("submitted 1", self.show())
        del self.st["sessions"]["worker"]
        self.assertIn("no data", self.show())

    def test_late_about_in_a_checked_session(self):
        self.st["messages"]["m31"] = dict(id="m31", session="worker", sender="lead", about="d10",
            checked_about=True, about_sid="lead-id", state="queued")
        self.assertNotIn("submitted 1", self.show())
        self.st["messages"]["m31"]["state"] = "failed"
        self.assertIn("submitted 1", self.show())

    def test_stale_delivery_and_new_issuer(self):
        self.st["messages"]["m10"] = dict(delegation="d10", session="worker", to="worker", read_seq=31)
        self.assertNotIn("submitted 1", self.show())
        self.st["messages"].clear()
        self.st["schedule"]["progress-demo"]["command_by"]["session"] = "other"
        self.assertIn("no data", self.show())

    def test_no_loss_of_delayed_child_when_another_is_in_progress(self):
        for i in (12, 14):
            self.st["delegations"][f"d{i}"] = dict(self.d, id=f"d{i}", parent="d10", by="worker",
                for_session="worker", session="other", state="waiting-owner", timed_out=i == 14)
        self.assertIn("delayed", self.show())

    def test_strict_flow_record_and_missing_snapshot(self):
        self.d.update(flow_id="bad")
        self.assertNotIn("submitted 1", self.show())
        (self.folder / "journal.jsonl").write_bytes(b"{}\n")
        msg = invoke(SCRIPT, self.folder, self.st, dry=True)
        self.assertIn("no data", msg)

    def test_outstanding_answer_is_not_yet_read(self):
        self.st["messages"]["m25"] = dict(id="m25", mail_kind="question", mail_task="d10", mail_attempt=20,
            mail_sessions=["worker-id", "lead-id"], sender="worker", session="lead", state="delivered", answer="m26")
        a = self.st["messages"]["m26"] = dict(answer_to="m25", mail_task="d10", session="worker",
            state="delivered", sender="lead")
        self.assertIn("waiting", self.show())
        a.update(read_seq=28)
        self.assertIn("submitted 1", self.show())

    def test_missing_event_in_tail_is_unknown(self):
        p = fixture(self.folder, self.st)
        with p.open("ab") as f:
            f.write(line(41, "core.rejected", {"of": 40}))
            f.write(line(43, "delegation.done", {"owner": True, "channel": "owner"}, "d10"))
        self.assertIn("no data", invoke(SCRIPT, self.folder, self.st, dry=True))

    def test_child_does_not_authorise_old_report(self):
        self.d.update(attempt_seq=33)
        self.st["delegations"]["d15"] = dict(self.d, id="d15", session="other", parent="d10",
            by="worker", state="done", since=202)
        msg = self.show()
        self.assertIn("new attempt", msg)
        self.assertNotIn("after child closure", msg)

    def test_mismatch_and_failed_delivery(self):
        self.st["messages"]["m10"] = dict(session="worker", state="failed", to="worker", delegation="d10")
        self.assertNotIn("submitted 1", self.show())
        self.st["messages"]["m10"].update(state="delivered", read_seq=20)
        self.st["messages"]["m30"] = dict(session="lead", task="d10", report_turn=11)
        self.assertNotIn("submitted 1", self.show())
        self.st["messages"]["m30"].update(report_turn=20)
        self.assertIn("submitted 1", self.show())

if __name__ == "__main__":
    unittest.main()
