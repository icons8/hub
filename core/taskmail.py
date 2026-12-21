"""Questions between a task's two sessions. The question is the original
message, the answer another message. Neither is an owner permission or a vote."""
import hashlib
import json

from core import chain, forms, notices
from core.tools import Rejected

TIMER = "mail:"


def token(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:32]


def orders(st, did):
    """Include parallel, superseded and unread decisions, even without a wait."""
    return {mid: [m.get("order_attempt"), m.get("order_sessions"), m.get("sender"), m["session"],
                  m.get("answer_to"), m.get("read_seq"), m["state"] == "failed", token(m["text"])]
            for mid, m in st["messages"].items()
            if m.get("mail_kind") not in ("question", "blocker")
            and (m.get("about") == did or m.get("order_attempt") and m.get("reply_task") == did)}


def incoming(st, d):
    return [mid for mid, m in st["messages"].items()
            if m.get("sent_for") == d["id"] and m.get("sent_in") == d.get("attempt_seq")
            and m.get("sender") == d["session"] and m["session"] == d.get("by")
            and m["state"] != "failed" and not (m.get("fyi") or m.get("routing_note"))]


def view(st, d, q, sha):
    """Only facts local to this decision. Never use the journal tip or a
    session's incidental activity as a generation number."""
    from core import taskrec
    parties_now = [[s.get(k) for k in ("session_id", "role", "kind", "backlog", "raised_by", "card_epoch")]
                   for s in (st["sessions"].get(name, {}) for name in (q["sender"], q["session"]))]
    worker = st["sessions"][d["session"]]
    return {
        "task": token([st["started_seq"], d["id"], d.get("dispatch_seq"), d.get("message"),
                       taskrec.brief(d), d.get("state"), d.get("report_seq"), d.get("replied_seq")]),
        "attempt": d.get("attempt_seq"),
        "read": q.get("read_seq"),
        "permissions": token([[p.get("request_id"), p.get("tool")] for p in worker.get("pending", ())]
                             + [a.get("id") for a in worker.get("asks", ()) if a.get("delegation") == d["id"]]),
        "question": token([q["id"], q["mail_kind"], q["text"], q["mail_task"], q["mail_attempt"],
                           q.get("mail_resumed"), q.get("reply_due"), q.get("overdue"), q["mail_sessions"]]),
        "rights": token([q["sender"], q["session"], parties_now, d["session"], d.get("by"), d.get("setter_sid"),
                         d.get("for_session"), d.get("for"), d.get("via_schedule")]),
        "card": sha,
        "notes": d.get("notes", 0),
        "updates": token(incoming(st, d)),
        "orders": token([d.get("last_order"), orders(st, d["id"])]),
    }


def attach(st, m, stamp, body):
    """A version for each question in the input, even on a partial card.
    This alone never certifies coverage and never consumes a progress row."""
    if not notices.guarded(st):
        return stamp
    from core import taskrec
    for mid in (m["id"], *(m.get("batch") or ())):
        q = st["messages"].get(mid) or {}
        if q.get("mail_kind") not in ("question", "blocker") or q.get("answer") or not current(st, q):
            continue
        d = st["delegations"][q["mail_task"]]
        if stamp is None:
            stamp = {}
        stamp.setdefault("guards", {})[mid] = view(st, d, q, taskrec._digest(body) if body else None)
    return stamp


def refresh(st, did, who, body):
    """Only addressed recipients can renew a decision after a deliberate read."""
    from core import taskrec
    if notices.guarded(st):
        d = st["delegations"][did]
        for mid, q in st["messages"].items():
            if (q.get("mail_task") == did and q.get("mail_kind") in ("question", "blocker")
                    and q["session"] == who and q.get("read_seq") and not q.get("answer") and current(st, q)):
                current_view = view(st, d, q, taskrec._digest(body))
                if current_view == q.get("decision_view"):
                    continue
                version = token(current_view)
                yield (f"{status(st, who, mid)}, {d['state']}, see hub show {mid}. "
                       f"New decision: hub send {q['sender']} --answer {mid} --if {version}")


def _valid_guard(st, q, actual, supplied):
    return (notices.guarded(st) and actual["card"] and supplied == token(actual)
            and q["state"] == "delivered" and type(q.get("read_seq")) is int
            and int(q["id"][1:]) < q["read_seq"] < st["seq"])


def _changed_fields(actual, old):
    return ([key for key, value in actual.items() if old.get(key) != value])


def check(st, data, q, d):
    """Compare inside the same fold as delivery, before consuming the timer."""
    supplied = data["task_mail"]["guard"]
    old = q.get("decision_view") or {}
    actual = view(st, d, q, data.get("task_card"))
    if (_valid_guard(st, q, actual, supplied)):
        return
    changed = _changed_fields(actual, old)
    what = ", ".join(changed) or "version or file unavailable"
    if "card" in changed:
        what += f" ({(old.get('card') or 'unavailable')[:12]} → {(actual['card'] or 'unavailable')[:12]})"
    if "question" in changed and q.get("overdue"):
        what += ", overdue and still open"
    if "task" in changed or "attempt" in changed:
        what += f", {d['state']} attempt #{d.get('attempt_seq')}"
    if "orders" in changed and d.get("last_order"):
        what += f" (see hub show {d['last_order']})"
    if "updates" in changed and (updates := incoming(st, d)):
        what += f" (see hub show {updates[-1]})"
    raise Rejected(f"Decision conflict on {q['id']}: {what}. Review hub task show {d['id']} --full "
                   "and use --if for a new decision.")


def _require_mail(st):
    if not notices.mail(st):
        raise Rejected("This core does not support task questions.")


def select(st, sender, target, question=None, did=None):
    """CLI selection is advisory. validate() checks the generation again at acceptance."""
    _require_mail(st)
    if question:
        original = st["messages"].get(question) or {}
        if original.get("session") != sender or original.get("sender") != target or not original.get("mail_task"):
            raise Rejected("No such question from that session.")
        return original["mail_task"], original["mail_attempt"]
    for who in (sender, target):
        worker = st["sessions"].get(who) or {}
        task = st["delegations"].get(did or worker.get("delegation")) or {}
        if (task.get("session") == who and task.get("by") == (target if who == sender else sender)
                and notices.assignment(st, task, task.get("by")) and task.get("attempt_seq")):
            return task["id"], task["attempt_seq"]
    raise Rejected("No active direct assignment between these sessions.")


def current(st, msg):
    d = st["delegations"].get(msg.get("mail_task")) or {}
    return bool(d and d.get("attempt_seq") == msg.get("mail_resumed", msg.get("mail_attempt"))
                and d["state"] in ("working", "replied")
                and {d["session"], d.get("by")} == {msg.get("sender"), msg["session"]}
                and parties(st, msg["sender"], msg["session"]) == msg.get("mail_sessions"))


def _resume_question(st, task, marker, turn):
    m = st["messages"].get(marker) or {}
    if notices.batches(st) and m.get("checked_report") and m.get("for_delegation") == task["id"]:
        # A rework may already have taken over while the reminder was queued.
        # Check the prior attempt before on_turn replaces its number.
        source = st["messages"].get(m["checked_report"]) or {}
        if (m.get("read_seq") == turn and m["checked_report"] == f"m{task.get('report_seq')}x1"
                and source.get("report_turn") == task.get("attempt_seq")):
            m["report_continued"] = True
    q = st["messages"].get(m.get("overdue_for") or m.get("answer_to"))
    return m, q


def resumed(st, task, marker, turn):
    """A reminder or an addressed answer can itself start the next turn.
    Carry the still-open questions of this worker only across that proven
    continuation, never across a reassignment or a new request to redo it."""
    m, q = _resume_question(st, task, marker, turn)
    if notices.dependencies(st) and m.get("run_attempt") and not m.get("late_run"):
        from core import hubrun
        if m.get("for_delegation") != task["id"] or m["run_attempt"] != hubrun.attempt(task):
            return False
    elif not q or q.get("mail_task") != task["id"] or q["sender"] != task["session"] or not current(st, q):
        return False
    for other in st["messages"].values():
        if other.get("mail_task") == task["id"] and other.get("mail_kind") in ("question", "blocker") \
                and not other.get("answer") and current(st, other):
            other["mail_resumed"] = turn
    return True


def parties(st, sender, target):
    return [(st["sessions"].get(n) or {}).get("session_id") for n in (sender, target)]


def order_current(st, m):
    """Recheck a queued order even when its sender has cleared the wait."""
    d = st["delegations"].get(m.get("reply_task") or m.get("about")) or {}
    return (notices.assignment(st, d, m["sender"]) and d["session"] == m["session"]
            and d.get("attempt_seq") == m["order_attempt"]
            and m["order_sessions"] == parties(st, m["sender"], m["session"]))


def _bind_order(st, m, pending, mid):
    d = st["delegations"].get(m.get("reply_task") or m.get("about")) or {}
    sender, target = m.get("sender"), m.get("session")
    if (notices.assignment(st, d, sender) and d["session"] == target == m["to"]
            and d.get("attempt_seq") and d["state"] in ("working", "replied")
            and (m.get("mail_kind") == "answer" or m.get("sent_in") and not m.get("mail_kind"))
            and not any(m.get(k) for k in ("routing_note", "command", "fyi", "via_schedule", "relay", "held"))
            and m["state"] != "failed" and all(parties(st, sender, target))):
        m.update(order_sessions=parties(st, sender, target), order_attempt=d["attempt_seq"])
        pending[mid] = {"task": d["id"], "attempt": d["attempt_seq"]}
        d["last_order"] = mid
        st["decision_waits"] = pending
    return d, sender, target


def _pending_order(st, ev, new_message, move, m, d, wait, mid):
    sender, target = m.get("sender"), m.get("session")
    if m.get("read_seq") == d.get("attempt_seq") == ev["seq"]:
        # The order itself may wake the worker. A different turn cannot
        # inherit this wait just because the task number is the same.
        m["order_attempt"] = wait["attempt"] = ev["seq"]
    current_order = m and order_current(st, m)
    if not current_order and m.get("state") == "queued":
        move(m, "_fail", ev["ts"])
        m["reason"] = "assignment or session changed"
    if m.get("state") == "failed" and m.get("wait_seq"):
        notices.end_wait(st, {"by": sender, "wait_seq": m["wait_seq"]}, ev["ts"])
    if (m.get("state") == "failed" and m.get("reason") != "removed by owner"
            and d.get("state") == "working" and m["order_sessions"][0] == parties(st, sender, target)[0]):
        new_message(st, f"m{ev['seq']}x{mid[1:]}0", sender,
                    f"Delivery of {mid} to {target} on {d['id']} attempt #{wait['attempt']} failed "
                    f"({m.get('reason') or 'unconfirmed'}). Check hub show {mid} before acting.",
                    ev["ts"], origin=forms.ORIGIN_CORE, failed_order=mid)
    return current_order, sender


def _remember_history(st, m, d, mid):
    if notices.history(st) and m and (m.get("mail_task") or m.get("order_attempt")):
        # Only IDs, so a handoff can check the original parties, attempt
        # and read receipt without a walk over unrelated conversations.
        target_task = st["delegations"].get(m.get("mail_task")) or d
        ids = target_task.get("history_mail")
        if ids is not None and len(ids) <= 256:
            ids.append(mid)


def _stale_order(ev, current_order, d, m, clear, sender, mid):
    return (not current_order or m["state"] == "failed" or clear and ev["entity"] == sender
            or d["state"] not in ("working", "replied")
            or d["state"] == "replied" and (m.get("read_seq") or d.get("replied_seq", 0) > int(mid[1:])))


def follow(st, ev, new_message, move):
    """Track a setter's direct order in the same fold as its letter. The
    assignment already routes replies and failures. No relay, timer or change
    to the session's explicit wait (which can refer to unrelated work)."""
    if ev["type"] in ("message.received", "turn.result", "executor.unmerged") and notices.batches(st):
        _bind(st, ev)
    pending = st.get("decision_waits") or {}
    if ev["type"] == "message.received":
        mid = f"m{ev['seq']}"
        m = st["messages"].get(mid) or {}
        d, sender, target = _bind_order(st, m, pending, mid)
        _remember_history(st, m, d, mid)
    if not pending:
        st.pop("decision_waits", None)
        return
    clear = ev["type"] == "session.waiting" and ev["data"].get("clear")
    for mid, wait in list(pending.items()):
        m = st["messages"].get(mid) or {}
        d = st["delegations"].get(wait["task"]) or {}
        current_order, sender = _pending_order(st, ev, new_message, move, m, d, wait, mid)
        if (_stale_order(ev, current_order, d, m, clear, sender, mid)):
            del pending[mid]
    if not pending:
        st.pop("decision_waits")


def received(st, msg):
    """Only a new work input actually taken by the setter ends the follow-up."""
    if msg.get("fyi") or msg.get("via_schedule") or msg.get("routing_note") or msg.get("late_attempt"):
        return
    for mid, wait in list(st["decision_waits"].items()):
        order = st["messages"].get(mid) or {}
        if (msg.get("sent_for") == wait["task"] and msg.get("sent_in") == wait["attempt"]
                and msg.get("sender") == order.get("session") and msg["session"] == order.get("sender")
                and msg["id"].startswith("m") and msg["id"][1:].isdigit() and int(msg["id"][1:]) > int(mid[1:])):
            del st["decision_waits"][mid]


def _check_worker(st, d, sender, target, q, fields, ref):
    if not notices.assignment(st, d, d.get("by")) or {sender, target} != {d["session"], d["by"]} \
            or not d.get("attempt_seq") or (not current(st, q) if q else d["attempt_seq"] != fields.get("attempt")) \
            or (d["state"] != "working" and not (q and d["state"] == "replied")):
        if q and "guard" in fields:
            raise Rejected(f"Decision conflict on {ref}: assignment, attempt or rights changed. "
                           f"Check hub task show {q['mail_task']} --full.")
        raise Rejected("The assignment or its attempt changed. Check the original task.")
    worker = st["sessions"][d["session"]]
    if worker.get("delegation") not in (None, d["id"]) or (sender == d["session"] and
            (worker.get("delegation") != d["id"] or worker.get("turn_seq") != d["attempt_seq"])):
        raise Rejected("The worker is on another attempt.")


def _validate_parties(st, data, fields):
    if not all(isinstance(s, str) and s.strip() for s in
               (data.get("sender"), data.get("to"), data.get("text"), fields.get("task"))) \
            or type(fields.get("attempt")) is not int or type(fields.get("record", False)) is not bool \
            or not isinstance(fields.get("question", ""), str):
        raise Rejected("Invalid task mail fields.")
    kind, ref, seconds = fields.get("kind"), fields.get("question"), fields.get("within")
    if kind not in ("question", "blocker", "answer") or (kind == "answer") != bool(ref) \
            or (seconds is not None and (ref or type(seconds) is not int or not 1 <= seconds <= 86400)):
        raise Rejected("Specify a question, blocker or answer. A question deadline is 1 to 86400 seconds.")
    sender, target = data.get("sender"), data.get("to")
    if sender == target or not all(parties(st, sender, target)):
        raise Rejected("Both sessions must exist and be distinct.")
    return ref, sender, target


def _referenced_question(st, ref, sender, target, fields):
    q = st["messages"].get(ref) if ref else None
    if ref and (not q or q.get("mail_kind") not in ("question", "blocker") or q["session"] != sender
                or q["sender"] != target or q["mail_task"] != fields.get("task")
                or q["mail_attempt"] != fields.get("attempt") or not q.get("read_seq")
                or q["mail_sessions"] != parties(st, target, sender)):
        raise Rejected("Only the recipient can answer its read question in the original assignment.")
    return q


def _require_reference(q):
    if not q:
        raise Rejected("Only an addressed answer takes a version.")


def validate(st, data):
    """Return the accepted question for an answer, or None for a new question."""
    fields = data.get("task_mail")
    if not notices.mail(st) or not isinstance(fields, dict) or data.get("channel") != "session" or data.get("owner") \
            or any(data.get(k) for k in ("for", "card", "slash", "about", "action", "wake", "fyi", "schedule_job",
                                        "now", "attachments", "wait_for_reply", "comment", "redirected")):
        raise Rejected("Task mail requires a direct session message.")
    ref, sender, target = _validate_parties(st, data, fields)
    q = _referenced_question(st, ref, sender, target, fields)
    if q and q.get("answer"):
        first = st["messages"].get(q["answer"]) or {}
        if first.get("text") != data.get("text") or bool(first.get("mail_record")) != bool(fields.get("record")):
            if "guard" in fields:
                raise Rejected(f"Decision conflict on {ref}: already answered. Check hub show {q['answer']}.")
            raise Rejected("A different answer is already recorded.")
        return q
    d = st["delegations"].get(fields.get("task")) or {}
    _check_worker(st, d, sender, target, q, fields, ref)
    if "guard" in fields:
        _require_reference(q)
        check(st, data, q, d)
    return q


def accepted(st, ev, q):
    data = ev["data"]
    fields = data["task_mail"]
    mid = f"m{ev['seq']}"
    msg = st["messages"].get(mid)
    if not msg or msg.get("sender") != data["sender"] or msg["session"] != data["to"] \
            or msg.get("routing_note") or msg.get("command") or msg["state"] == "failed":
        raise Rejected("No direct delivery to this session.")
    msg.update(mail_kind=fields["kind"], mail_task=fields["task"], mail_attempt=fields["attempt"],
               mail_sessions=parties(st, data["sender"], data["to"]))
    if not q and notices.guarded(st):
        msg["guard_required"] = True
    target = st["sessions"][msg["session"]]
    if notices.exchange(st, target, msg):
        msg["coord_turn"] = target["turn_seq"]
    if q:
        q["answer"] = mid
        msg["answer_to"] = q["id"]
        msg["reply_task"], msg["reply_input"] = fields["task"], q["id"]
        st.get("mail_due", {}).pop(q["id"], None)
    elif fields.get("within"):
        msg["reply_due"] = ev["ts"] + fields["within"]
        st.setdefault("mail_due", {})[mid] = msg["reply_due"]
    if fields.get("record"):
        msg["mail_record"] = True
        project(st, msg)


def project(st, msg):
    """The journal is authoritative. A retry can repair a missed card
    projection under the same file lock without sending the letter again."""
    if msg.get("mail_record"):
        from core import delegations
        delegations.trail(st, msg["mail_task"], msg["sender"], msg["id"] + " " + msg["text"],
                          letter=msg if notices.decisions(st) else None)


def recover(st):
    """A crash between commit and the daemon's file action leaves a letter
    in the outbox. Replaying a read letter could undo a later manual edit."""
    for msg in st["messages"].values():
        if msg.get("mail_record") and not msg.get("read_seq") and current(st, msg):
            project(st, msg)


def timers(st):
    if not notices.mail(st):
        return []
    return [(due, TIMER + mid, 0) for mid, due in st.get("mail_due", {}).items()]


def keep(st):
    if notices.decisions(st):
        yield from st.get("decision_waits", {})
    if notices.mail(st):
        for mid, msg in st["messages"].items():
            if msg.get("mail_kind") in ("question", "blocker") and current(st, msg):
                yield mid
                if msg.get("answer"):
                    yield msg["answer"]


def expire(st, ev, new_message):
    mid = ev["entity"][len(TIMER):]
    due = st.get("mail_due", {}).get(mid)
    if not notices.mail(st) or not due or due > ev["ts"]:
        return
    del st["mail_due"][mid]
    q = st["messages"].get(mid)
    if not q or q.get("answer") or q.get("overdue") or not current(st, q):
        return
    q["overdue"] = ev["seq"]
    worker = st["delegations"][q["mail_task"]]["session"] == q["sender"]
    new_message(st, f"m{ev['seq']}", q["sender"],
                f"Reply deadline passed for {mid} on {q['mail_task']}. {notices.letter_receipt(st, mid)}. "
                "No answer yet. A late reply still counts. No decision was made.",
                ev["ts"], origin=forms.ORIGIN_CORE, overdue_for=mid, coord_turn=q.get("sent_in"),
                notice={"kind": "mail.overdue", "id": mid, "turn": q.get("sent_in")},
                **({"for_delegation": q["mail_task"]} if worker else {}))


def _reply_state(st, answer, q):
    state = ("answered, " + notices.letter_receipt(st, answer) if answer else
             "previous attempt" if not current(st, q) else "overdue, still open" if q.get("overdue") else "pending")
    return state


def status(st, who, mid):
    q = st["messages"].get(mid) or {}
    if not notices.mail(st) or q.get("mail_kind") not in ("question", "blocker") \
            or who not in (q["sender"], q["session"]) or parties(st, q["sender"], q["session"]) != q["mail_sessions"]:
        return ""
    answer = q.get("answer")
    state = _reply_state(st, answer, q)
    if notices.decisions(st) and answer:
        if (st["messages"].get(answer) or {}).get("state") == "failed":
            state = "delivery failed, " + notices.letter_receipt(st, answer)
        if not current(st, q):
            state = "previous attempt, " + state
    elif notices.decisions(st) and q["state"] == "failed":
        state = "question delivery failed"
    due = f", notify after {round(q['reply_due'] - q['created'])}s" if q.get("reply_due") and state == "pending" else ""
    return f"{q['mail_kind']} {mid}, {q['mail_task']} attempt #{q['mail_attempt']}, {state}{due}"


def label(msg):
    kind = msg.get("mail_kind")
    if not kind:
        return ""
    if kind == "answer":
        return f"[Answer to {msg['answer_to']} on {msg['mail_task']}] "
    return (f"[{kind.capitalize()} on {msg['mail_task']}. Reply via hub send {msg['sender']} "
            f"--answer {msg['id']}] ")


def _report_other_attempt(ev, d, worker):
    if d.get("state") != "replied" or ev["entity"] != worker or not d.get("report_seq") \
            or d["report_seq"] != d.get("replied_seq"):
        return True
    return False


def _setter_replaced(st, kind, m, d):
    if (kind == "turn.result" and d and d.get("setter_sid") and m.get("task") == d["id"]
            and m.get("session") == d.get("by") == d.get("for_session")
            and (st["sessions"].get(d["by"]) or {}).get("session_id") != d["setter_sid"]):
        # A replacement can precede the report itself, not just its retry.
        # Pin the original recipient even though no group can be formed.
        m["batch_sid"] = d["setter_sid"]
        return True
    return False


def _bind_warning(st, ev, m, d, sessions, worker, setter):
    data = ev["data"]
    report = f"m{d['report_seq']}x1"
    source = st["messages"].get(report) or {}
    if (ev.get("src") == "core" and forms.is_core(m) and data.get("task") == d["id"]
            and data.get("seq") == d["report_seq"] and source.get("batch_sessions") == sessions
            and source.get("report_turn") == d.get("attempt_seq") and source.get("task") == d["id"]
            and m["to"] == m["session"] == (worker if m.get("for_delegation") else setter)):
        m.update(checked_report=report, batch_sessions=sessions)
    return


def _bind_report(st, ev, m, d, sessions, worker, setter):
    if (ev.get("src") != "host" or d["report_seq"] != ev["seq"] or m.get("cause") != forms.RESULT
            or m.get("report_turn") != d.get("attempt_seq") or m["session"] != setter
            or forms.sender(m) != forms.origin_from("session", worker)):
        return
    m["batch_sessions"] = sessions
    sess = st["sessions"][worker]
    reminder = st["messages"].get(sess.get("turn_head")) or {}
    if (reminder.get("report_continued") and reminder.get("for_delegation") == d["id"]
            and reminder["batch_sessions"] == sessions and not sess.get("turn_also")
            and reminder["id"] == sess.get("turn_marker") and reminder.get("read_seq") == m["report_turn"]):
        m["followup_of"] = reminder["checked_report"]


def _bind(st, ev):
    """Keep provenance at creation. Equal text or even equal task IDs do
    not identify a reply to the core's check of a particular report."""
    kind = ev["type"]
    mid = f"m{ev['seq']}" + ("x1" if kind == "turn.result" else "")
    m = st["messages"].get(mid) or {}
    d = st["delegations"].get(m.get("sent_for") or m.get("task") or m.get("for_delegation"))
    if _setter_replaced(st, kind, m, d):
        return
    if not d or not notices.assignment(st, d, d.get("by")):
        return
    worker, setter = d["session"], d["by"]
    sessions = parties(st, worker, setter)
    if not all(sessions) or sessions[1] != d.get("setter_sid"):
        return
    if kind == "message.received":
        if m.get("sender") == worker and m.get("to") == setter:
            m["batch_sessions"] = sessions
        return
    if _report_other_attempt(ev, d, worker):
        return
    if kind == "executor.unmerged":
        return _bind_warning(st, ev, m, d, sessions, worker, setter)
    _bind_report(st, ev, m, d, sessions, worker, setter)


def _report_group(st, m):
    d = st["delegations"].get(m["task"])
    if not notices.assignment(st, d, m["session"]) or d["state"] != "replied" or not d.get("report_seq"):
        return None
    latest = f"m{d['report_seq']}x1"
    report = st["messages"].get(latest) or {}
    if (report.get("task") == d["id"] and report.get("report_turn") == d.get("attempt_seq")
            and report.get("batch_sessions") == m.get("batch_sessions") == parties(st, d["session"], d["by"])
            and report["session"] == m["session"] and report["state"] != "failed" and not report.get("flow_check")
            and (m["id"] in (latest, report.get("followup_of")) or m.get("checked_report") == latest)):
        return "report", d["id"], latest


def same_recipient(st, m):
    """Names may be reused while a write is waiting for its retry."""
    sessions = m.get("batch_sessions")
    target = sessions[0 if m.get("for_delegation") else 1] if sessions else m["batch_sid"]
    return target == (st["sessions"].get(m["session"]) or {}).get("session_id")


def _assignment_group(st, m):
    d = st["delegations"].get(m.get("sent_for"))
    if m.get("task") or not notices.assignment(st, d, m["session"]) or m.get("sender") != d["session"] \
            or not m.get("sent_in") or m["sent_in"] != d.get("attempt_seq"):
        return None
    root = chain.root(st, m["id"])
    if root and root == d.get("root"):
        return d["id"], d["session"], d["attempt_seq"], root


def _current_core_status(st, m):
    return (forms.is_core(m) and (m.get("notice") or {}).get("kind") == "mcp.down" \
            and m.get("batch_sid") and m["batch_sid"] == st["sessions"][m["session"]].get("session_id") \
            and not notices.superseded(st, m))


def group(st, m, strict=True):
    """A direct worker's letters, or a separately verifiable chain of
    reports. A common origin or matching words cannot identify a task."""
    if m.get("to") != m["session"] or any(m.get(k) for k in (
            "about", "command", "via_schedule", "relay", "routing_note", "urgent",
            "fyi", "late_attempt", "attachments", "attach_failed", "answer_to")):
        return None
    if strict and notices.batches(st):
        if m.get("flow_check") or m.get("hub_run") or m.get("order_attempt") or m.get("from_owner"):
            return None
        if m.get("task"):
            return _report_group(st, m)
        if _current_core_status(st, m):
            return "mcp.down", m["batch_sid"]
        if not m.get("sender") or m.get("batch_sessions") != parties(st, m["sender"], m["session"]):
            return None
    return _assignment_group(st, m)
