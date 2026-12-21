"""Progress from the journal without a model call.

python progress.py [--dry-run] <job ID> <title> <session|dN>=<label> [...]
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

# Use either the source checkout or the local hub-home/scripts folder.
ROOT = next(parent.parent for parent in Path(__file__).resolve().parents if parent.name == "hub-home")
if not (ROOT / "core/journal.py").is_file():
    ROOT = ROOT / "code"
sys.path.insert(0, str(ROOT))
from core import delegations, journal, minihub, owner, reducer, runtime, schedule, taskflow, taskmail

DID = re.compile(r"d[1-9][0-9]*")
MAX_TAIL = 8 << 20
UNKNOWN = "no data"
UNCONFIRMED = "final submission unconfirmed"


def snapshot(folder):
    """Bounded journal.state_at with a continuity check on every event in the tail."""
    path = Path(folder) / "journal.jsonl"
    try:
        snap = journal.read_state_file(folder)
    except (OSError, ValueError):
        snap = None
    with path.open("rb") as f:
        end = f.seek(0, 2)
        current = (snap and snap["state"]["seq"] == snap["seq"] and 0 <= snap["offset"] <= end
                   and end - snap["offset"] <= MAX_TAIL and journal.of_this_journal(snap, path))
        start = snap["offset"] if current else max(0, end - MAX_TAIL)
        f.seek(start)
        lines = f.read(end - start).split(b"\n")[:-1]
    if current:
        events = [json.loads(line) for line in lines if line.strip()]
        if any(e["seq"] != snap["seq"] + i for i, e in enumerate(events, 1)):
            return None
        st = reducer.loaded({**reducer.empty(), **snap["state"]})
        return reducer.fold(st, events)
    # After rotation the offset is invalid. Read from the last full snapshot.
    if start:
        lines = lines[1:]
    events = []
    for line in reversed(lines):
        if not line.strip():
            continue
        ev = json.loads(line)
        if events and events[-1]["seq"] != ev["seq"] + 1:
            return None
        events.append(ev)
        if (ev["type"] == "core.snapshot" and ev["src"] == "core" and ev["data"].get("state")
                and ev["data"].get("why") != "rotate-start"):
            return reducer.replay(events[::-1])
    return None


def resolve(st, job, key):
    """Resolve a worker at the monitor's creation time. Keep that assignment after closure."""
    by, at = job["by"], job["created"]
    roots = set(job.get("roots") or ()) | {job.get("root")}
    roots.discard(None)
    exact = bool(DID.fullmatch(key))
    candidates = []
    for did, d in st["delegations"].items():
        if not DID.fullmatch(did) or d.get("id") != did or d.get("by") != by or d.get("created", at + 1) > at:
            continue
        letter = st["messages"].get("m" + did[1:]) or {}
        if exact:
            if key != did:
                continue
        else:
            if key not in (d.get("session"), letter.get("to")) or (roots and d.get("root") not in roots):
                continue
            if d.get("state") in ("done", "archived") and d.get("since", 0) < at:
                continue
        candidates.append((d, letter))
    if len(candidates) != 1:
        return None, "ambiguous, specify dN" if candidates else UNKNOWN
    d, letter = candidates[0]
    if (d.get("setter_sid") and d["setter_sid"] != st["sessions"].get(by, {}).get("session_id")
            or letter.get("session", d["session"]) != d["session"]
            or letter.get("state") == "failed"
            or d["session"] not in st["sessions"] and d["state"] not in ("done", "archived")
            or (letter.get("read_seq") or 0) > (d.get("attempt_seq") or st["seq"])
            or letter.get("delegation", d["id"]) != d["id"]):
        return None, UNKNOWN
    return d, ""


def receipt(st, d):
    attempt, report = d.get("attempt_seq"), d.get("report_seq")
    if (type(attempt) is not int or type(report) is not int or report != d.get("replied_seq")
            or not 0 < attempt < report <= st["seq"] or (d.get("passed_seq") or 0) >= report
            or d.get("held") or d.get("bg_held")):
        return False
    for mid in (f"m{report}", f"m{report}x1"):
        msg = st["messages"].get(mid) or {}
        if msg.get("task") == d["id"] and msg.get("report_turn", attempt) != attempt:
            return False
    if "flow_id" in d and not d.get("flow"):
        return False
    if (d.get("flow") or {}).get("verify"):
        proof = taskflow.recorded_proof(d)
        pending = st.get("flow_checks", {}).get(str(report)) or {}
        return bool(taskflow.verified(st, d, proof) or
                    (pending.get("task") == d["id"] and pending.get("attempt") == attempt
                     and taskflow.complete(st, d, proof)))
    return True


def rework(st, d):
    previous = d.get("replied_seq") or 0
    if not previous:
        return False
    if d.get("state") == "working":
        return True
    order = st["messages"].get(d.get("last_order")) or {}
    return bool(order.get("state") in ("queued", "typing", "delivered") and order.get("order_attempt")
                and taskmail.order_current(st, order)
                and max(order.get("read_seq") or 0, int(order["id"][1:])) > previous)


def waiting(st, d, now):
    who, did, attempt = d["session"], d["id"], d.get("attempt_seq")
    sess = st["sessions"].get(who) or {}
    if d["state"] == "waiting-owner" or any(a.get("delegation") == did for a in owner.open_asks(sess, now)):
        return "waiting for owner"
    if d["state"] == "spec" or (d.get("spec") or {}).get("state") == "open":
        return "waiting for approval"
    if d.get("bg_held") or d.get("held") or sess and delegations.bg_holds(sess, d, now, st):
        return "waiting for background work"
    if any(q.get("task") == did for q in (sess.get("questions") or {}).values()):
        return "waiting for reply"
    for m in st["messages"].values():
        if (m.get("checked_about") and m.get("about") == did and m.get("sender") == d["by"]
                and m.get("about_sid", d.get("setter_sid")) == d.get("setter_sid")
                and m.get("session") == who and m.get("state") in ("queued", "typing", "delivered")
                and not m.get("read_seq") and not m.get("fyi") and not m.get("late_attempt")
                and int(m["id"][1:]) > (d.get("replied_seq") or st["seq"])):
            return "waiting for follow-up to be read"
        if (m.get("mail_task") == did and m.get("mail_kind") in ("question", "blocker")
                and m.get("state") != "failed" and taskmail.current(st, m)):
            answer = st["messages"].get(m.get("answer")) or {}
            if (answer.get("read_seq") and answer.get("answer_to") == m["id"]
                    and answer.get("mail_task") == did and answer["session"] == m["sender"]):
                continue
            return "blocker, waiting for decision" if m["mail_kind"] == "blocker" else "waiting for reply"
    wait = sess.get("waiting") or {}
    if (wait.get("task") == did and wait.get("turn", attempt) == attempt
            or attempt and wait.get("turn") == attempt and not wait.get("task")):
        return "waiting for reply"
    if rework(st, d):
        return "revision"
    if d.get("replied_seq") and (attempt or 0) > d["replied_seq"]:
        return "new attempt, awaiting report"
    return ""


def dependencies(st, d, now):
    # A reopened child task may retain a reply from the previous attempt.
    reasons = []
    for child in st["delegations"].values():
        if child.get("parent") != d["id"] or child.get("by") != d["session"]:
            continue
        if child["state"] == "done":
            if (child.get("since", 0) > (d.get("answered_at") or 0)
                    and (d.get("report_seq") or 0) > (d.get("attempt_seq") or 0)):
                reasons.append("waiting for a new report after child closure")
            continue
        if child["state"] in ("stopped", "archived"):
            reasons.append("child task stopped")
            continue
        reason = waiting(st, child, now)
        if delayed(child, now):
            reasons.append("child task delayed" + (", " + reason if reason else ""))
        elif reason:
            reasons.append("child task — " + reason)
        else:
            reasons.append("child task in review" if child["state"] == "replied" else "child task in progress")
    if minihub.waiting_on(st, d) or any(r.get("parent") == d["id"] and r.get("by") == d["session"]
                                       for r in st.get("runs", {}).values()):
        if not reasons:
            reasons.append("waiting for worker")
    return ", ".join(dict.fromkeys(reasons))


def delayed(d, now):
    return d.get("timed_out") or d["state"] in ("working", "waiting-owner") and d.get("deadline", now + 1) <= now


def status(st, d, now):
    """True for a recorded report, False for a known stage, None for insufficient evidence."""
    state = d["state"]
    if state in ("stopped", "archived"):
        return False, "stopped" if state == "stopped" else "archived, acceptance unconfirmed"
    if state == "done":
        if not receipt(st, d):
            return None, "closed, " + UNCONFIRMED
        return True, "report accepted" if d.get("success_seq") == d["report_seq"] else "closed"
    if state not in ("working", "waiting-owner", "spec", "replied"):
        return None, UNKNOWN
    reason = ", ".join(filter(None, (waiting(st, d, now), dependencies(st, d, now))))
    handed = state == "replied" and not reason and receipt(st, d)
    if handed:
        text = f"report submitted, in review (#{d['report_seq']})"
        if d.get("answered_at"):
            minutes = int((now - d["answered_at"]) / 60)
            text += f", {minutes} min since submission" if minutes > 0 else ", submitted less than a minute ago"
    elif reason:
        current = d.get("report_seq") and d.get("attempt_seq") and d["report_seq"] > d["attempt_seq"]
        text = ("interim response, " if current else "") + reason
    elif state == "replied":
        handed = None
        text = "reply received, " + UNCONFIRMED
    elif d.get("passed_seq"):
        text = "interim response, in progress"
    else:
        text = "in progress"
    if delayed(d, now):
        text += ", delayed"
    if d.get("nudged_at") or d.get("open_nudged"):
        text += ", reminder sent"
    return handed, text


def render(st, sid, title, labels, now):
    job = (st or {}).get("schedule", {}).get(sid) or {}
    if not job.get("by") or schedule.speaker_of(job) != ("session", job["by"]):
        return f"{title}: {UNKNOWN}"
    seen, lines, count, uncertain = set(), [], 0, False
    for key, label in labels.items():
        d, text = resolve(st, job, key)
        handed = None
        if d:
            if d["id"] in seen:
                continue
            seen.add(d["id"])
            handed, text = status(st, d, now)
            label += f" ({d['id']})"
        count += handed is True
        uncertain |= handed is None
        lines.append(f"{label} — {text}")
    total = f"{'confirmed' if uncertain else 'submitted'} {count} of {len(lines)}"
    return f"{title}: {total}. " + ". ".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("sid")
    parser.add_argument("title")
    parser.add_argument("labels", nargs="+")
    args = parser.parse_args()
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", args.sid)
            or os.environ.get("HUB_SCHEDULE_JOB", args.sid) != args.sid
            or any("=" not in a or not all(a.split("=", 1)) for a in args.labels)):
        parser.error("Expected your job ID followed by session=label or dN=label")
    labels = dict(a.split("=", 1) for a in args.labels)
    try:
        msg = render(snapshot(runtime.state_dir()), args.sid, args.title, labels, time.time())
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError):
        msg = f"{args.title}: {UNKNOWN}"
    if not args.dry_run:
        subprocess.run([sys.executable, "-I", "-X", "utf8", str(ROOT / "bin/hub"), "notify", "--id", args.sid, "-"],
                       input=msg.encode("utf-8"), check=True)
    print(msg)


if __name__ == "__main__":
    main()
