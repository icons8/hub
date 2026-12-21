"""Review material for a direct owner reply. References never schedule a turn.

The shared card owns the full rows, the journal owns the report. A worker
note is neither a result nor a read receipt. Ordinary mail stays independent.
"""
import re

from core import notices, passive
from core.tools import Rejected


def instructions(st, d, contract):
    if not route(st, d):
        return contract
    return (f"Put review links in `hub task note {d['id']}` before the full owner reply. "
            "The setter can check them there. Skip a separate summary. Send news, decisions, "
            "blockers and urgent updates immediately. " + contract)


def route(st, d):
    if not notices.once(st) or not d or not d.get("for") or d.get("for_session") or d.get("via_schedule"):
        return None
    boss = st["sessions"].get(d.get("by")) or {}
    worker = st["sessions"].get(d["session"]) or {}
    if (boss.get("kind") == "hub" and boss.get("session_id") and boss["session_id"] == d.get("setter_sid")
            and worker.get("session_id") and boss.get("state") not in ("removed", "failed", "closed")):
        return [d["id"], d["message"], d["for"], d["session"], worker["session_id"], d.get("attempt_seq"),
                d["by"], d["setter_sid"]]


def noted(st, d, ev):
    key = route(st, d)
    if not key:
        return
    data = ev["data"]
    worker = st["sessions"][d["session"]]
    if (data.get("channel") != "session" or data.get("sender") != d["session"]
            or any(data.get(k) for k in ("head", "schedule_job", "note_progress"))
            or worker.get("delegation") != d["id"] or not d.get("attempt_seq")
            or worker.get("turn_seq") != d["attempt_seq"] or data.get("note_turn") != d["attempt_seq"]
            or not re.fullmatch("[0-9a-f]{64}", str(data.get("note_line")))):
        return
    review = d.get("owner_review") or {}
    if review.get("key") != key or review.get("report"):
        review = d["owner_review"] = {"key": key, "rows": []}
    review["rows"].append([ev["seq"], data["note_line"]])
    # Keep bounded metadata. Older rows still exist on the full card.
    del review["rows"][:-128]
    _replace(st, d, ev, f"{d['id']} attempt #{d['attempt_seq']}: review material from {d['session']}, "
             f"report pending. Full card: hub task show {d['id']} --full", material=True)


def _replace(st, d, ev, line=None, **extra):
    # One pointer per assignment. Keep in-flight carriers: the host may
    # still acknowledge the precise version it actually delivered.
    rows = st["sessions"][d["by"]].get("passive_notes") or {}
    for ref, row in list(rows.items()):
        if row.get("review") == d["id"] and not row.get("with"):
            del rows[ref]
    if line:
        passive.keep(st, d["by"], ev, line, review=d["id"], version=ev["seq"], **extra)


def pending(st, sess, row):
    d = st["delegations"].get(row["review"])
    review = current(st, d)
    if not review or sess["name"] != d["by"]:
        return False
    if row.get("material"):
        worker = st["sessions"][d["session"]]
        return (not review.get("report") and review["rows"][-1][0] == row["version"]
                and worker.get("delegation") == d["id"] and worker.get("turn_seq") == d["attempt_seq"])
    return report(st, d) == row["version"]


def current(st, d):
    review = (d or {}).get("owner_review")
    if review and review["key"] == route(st, d) and d["state"] in ("working", "replied"):
        return review


def report(st, d):
    review = current(st, d)
    seq = review and review.get("report")
    if seq and d["state"] == "replied" and seq == d.get("report_seq") == d.get("replied_seq"):
        return seq


def published(st, d, ev, silent):
    review = current(st, d)
    if (not review or ev.get("src") != "host" or ev["type"] != "turn.result" or ev["entity"] != d["session"]
            or ev["seq"] != d.get("report_seq") or ev["data"].get("cut") or ev["data"].get("is_error")
            or d["reply"].strip() != ev["data"]["text"].strip() or review.get("report")):
        return
    review.update(report=ev["seq"], silent=silent)
    if not silent:
        _replace(st, d, ev)
    else:
        # A first answer already has REPLIED. A continuation normally has no
        # such signal. Attach a reference to the next existing work input.
        _replace(st, d, ev, f"{d['id']} attempt #{d['attempt_seq']}, owner reply by {d['session']}. "
                 f"Materials: hub task show {d['id']}. Check independently, report only changes. "
                 f"If complete: hub task done {d['id']} --report {ev['seq']}")


def seen(st, d):
    seq = report(st, d)
    return bool(seq and d["owner_review"]["silent"] and (st["owner"].get("seen") or {}).get(d["session"], 0) >= seq)


def _proof(d, seq):
    from core import taskmail
    review = d["owner_review"]
    return taskmail.token([review["key"], seq, d["reply"], review["rows"]])


def taken(st, sess, msg, row=None):
    """Acknowledge this exact pointer on turn.started, never on host.done.
    The carrier keeps its own purpose, owner and response routing."""
    did = row["review"] if row else msg.get("task")
    d = st["delegations"].get(did)
    seq = report(st, d)
    if not seq or d["by"] != sess["name"] or msg.get("session") != d["by"] or msg.get("state") != "delivered":
        return
    review = d["owner_review"]
    if row:
        if not review["silent"] or row.get("material") or row.get("version") != seq:
            return
    elif review["silent"] or msg["id"] != f"m{seq}":
        return
    worker = st["sessions"][d["session"]]
    if (worker.get("owner_reply") or 0) >= seq and st["seq"] > seq:
        review["read"] = [msg["id"], st["seq"], _proof(d, seq)]


def matches(st, d, sender, seq):
    if type(seq) is not int or report(st, d) != seq or d["by"] != sender:
        return False
    read = d["owner_review"].get("read")
    return bool(read and seq < read[1] <= st["seq"] and read[2] == _proof(d, seq)
                and not d.get("held") and not d.get("bg_held"))


def validate(st, ev):
    # A distinct event prevents an older daemon processing a queued guarded
    # closure as an unconditional delegation.done after a rollback.
    data = ev["data"]
    if (data.get("channel") != "session" or "success" in data or data.get("schedule_job")
            or not matches(st, st["delegations"].get(ev.get("entity")), data.get("sender"), data.get("review_report"))):
        raise Rejected("Owner reply changed or unavailable. Review the current result.")


def close(did, value, sender, current, put, rejected, state_dir):
    from core import taskrec
    receipt = int(value) if re.fullmatch(r"[1-9][0-9]{0,18}", value) else None
    st = current()
    d = st["delegations"].get(did)
    if not matches(st, d, sender, receipt):
        raise SystemExit("Owner reply changed or unavailable. Review the current result.")
    _, text = taskrec._card(state_dir, did)
    if not text or not row_numbers(d["owner_review"], text):
        raise SystemExit("Review material missing or ambiguous. Check the full record.")
    seq = put("delegation.reviewed", did, {"review_report": receipt})
    fresh = current()
    closed = fresh["delegations"].get(did) or {}
    if not seq or seq in rejected or fresh["seq"] < seq or closed.get("state") != "done" or closed.get("replied_seq") != receipt:
        raise SystemExit("Closure unconfirmed. Check the current report.")
    print(f"{did} done, owner reply #{receipt}.")


def row_numbers(review, text):
    """Map signed notes to complete physical card rows in order. Never
    certify a missing line on the strength of the journal's short preview."""
    from core import taskrec
    index = {}
    for i, line in enumerate(text.splitlines(), 1):
        index.setdefault(taskrec._digest(line), []).append(i)
    numbers = [index.get(sha, []) for _, sha in review["rows"]]
    rows = [n for group in numbers for n in group]
    if any(len(group) != 1 for group in numbers) or sorted(set(rows)) != rows:
        return []
    return rows


def material(st, d, text):
    rows = row_numbers(current(st, d), text)
    if not rows:
        return "Review rows unverified. Check the full record."
    seq = report(st, d)
    status = f"report #{seq}" if seq else "no matching report"
    return f"{d['id']} review, attempt #{d['attempt_seq']}, {status}, lines " + ", ".join(map(str, rows))


def receipt(st, did, seq, line):
    from core import taskrec
    d = st["delegations"].get(did)
    review = current(st, d)
    if review and [seq, taskrec._digest(line.rstrip("\n"))] in review["rows"]:
        return f"{did} review card for {d['by']}, attempt #{d['attempt_seq']}. No separate summary needed."
    return ""
