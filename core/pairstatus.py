"""Read-only session list lines for a pair-capable core.

No timers or delivery decisions. A progress projection is attached to one
owner turn; worker rows report only metadata, never the private recap.
"""
import hashlib

from core import forms, i18n, notices, reportquote, taskflow, taskrec, tools


def _current(st, sess, seq):
    return (seq and seq > st["started_seq"] and sess["state"] == "idle"
            and sess.get("last_out") == sess.get("owner_out") == seq
            and sess.get("turn_seq") == sess.get("out_turn")
            and not sess.get("attention") and not sess.get("pending"))


def _public(st, sess, related):
    seq = sess.get("pair_public")
    if not _current(st, sess, seq):
        return None
    note = sess.get("away") or {}
    text = note.get("text") or ""
    proof = sess.get("published_report") or []
    if proof and proof[0] and proof[0] != related:
        return None
    if (note.get("by") == "codex" and text and reportquote.author(st, sess, f"m{seq}")
            and proof[1:] == [seq, hashlib.sha256(text.encode("utf8")).hexdigest()]):
        return {"text": text, "ts": note["ts"], "pair": True}


def _dispatched(st, sess, source, requested, brief):
    seq = sess.get("progress_result")
    if not _current(st, sess, seq) or requested != sess.get("turn_seq"):
        return False
    marker = st["messages"].get(sess.get("turn_marker")) or {}
    return (marker.get("from_owner") and marker.get("state") == "delivered"
            and marker.get("session") == sess["name"] and source == sess["name"]
            and sess.get("session_id") and (brief or {}).get("setter") == taskrec.requested(st, source, "")["setter"])


def _requests(st):
    for name, run in (st.get("runs") or {}).items():
        if run.get("dispatch_seq") and run.get("state") != "after_error":
            yield (run["by"], name, run["dispatch_seq"], run.get("requested_in"), run.get("requested_brief"))
    # Between session.requested and delegation.created the queue entry
    # already belongs to the new worker, but no assignment exists yet.
    for name, worker in st["sessions"].items():
        req = worker.get("task_dispatch")
        if req and req.get("seq") and req.get("by") == worker.get("raised_by"):
            yield req["by"], name, req["seq"], worker.get("task_requested_in"), req.get("brief")


def _same_job(st, job, worker, boss):
    brief = job.get("brief_context") or {}
    return bool(worker and boss and worker.get("session_id") and job.get("setter_sid")
                and job["setter_sid"] == boss.get("session_id") and notices.assignment(st, job, boss["name"])
                and worker.get("state") != "removed" and worker.get("raised_by") == boss["name"]
                and brief.get("worker") == [worker["name"], worker["session_id"], worker.get("role")]
                and brief.get("setter") == taskrec.requested(st, boss["name"], "")["setter"])


def _checked(st, job):
    return bool(job.get("flow_report") and taskflow.verified(st, job, taskflow.recorded_proof(job)))


def _report(st, job, seq):
    if (not seq or seq != job.get("replied_seq") or job.get("held") or job.get("bg_held")
            or reportquote.original(st, job) != f"m{seq}"):
        return None
    msg = st["messages"][f"m{seq}x1"]
    if (msg.get("cause") != forms.RESULT or msg.get("state") == "failed"
            or (forms.sender(msg) or {}).get("name") != job["session"]
            or not job.get("reply") or not msg.get("text", "").startswith(job["reply"].strip())):
        return None
    return msg


def _stage(st, job, msg, seq):
    if job["state"] == "done":
        if job.get("success_seq") == seq and (not (job.get("flow") or {}).get("verify") or _checked(st, job)):
            return i18n.t("core.views.pair.accepted")
        return i18n.t("core.views.pair.closed")
    if msg.get("state") == "delivered" and seq < (msg.get("read_seq") or 0) <= st["seq"]:
        return i18n.t("core.views.pair.review")
    if _checked(st, job):
        return i18n.t("core.views.pair.checked")
    return i18n.t("core.views.pair.submitted")


def _line(st, job, worker):
    if job["state"] == "stopped":
        return i18n.t("core.views.pair.stopped"), None
    read = job.get("attempt_seq")
    if not read:
        return i18n.t("core.views.pair.assigned"), None
    if not taskrec._known_brief(st, job, job["by"]) or worker.get("turn_seq") != read:
        return None, None
    if job["state"] == "working" and worker.get("delegation") == job["id"]:
        return f'{i18n.t("core.views.pair.working")} #{read}', None
    seq = job.get("report_seq")
    msg = _report(st, job, seq)
    if not msg or job["state"] not in ("done", "replied"):
        return None, None
    return f"{_stage(st, job, msg, seq)} #{seq}", seq


def _worker_row(worker, seq):
    return (seq and worker["state"] in ("idle", "asleep") and worker.get("last_out") == seq
            and worker.get("owner_out") != seq and not worker.get("stopped") and not worker.get("pending")
            and not worker.get("attention") and not worker.get("delegation"))


def _compact(sess, entries):
    # Bound the list, but never cut one status midway or silently omit a parallel job.
    text = ""
    for i, line in enumerate(entries):
        candidate = f"{text}, {line}" if text else line
        if len(candidate) > 148:
            text += f" … (+{len(entries)-i})"
            break
        text = candidate
    seq = sess["progress_result"]
    if (sess.get("report_refs") or {}).get(f"m{seq}") == sess["session_id"]:
        link = f" … hub show m{seq} --full"
        if len(text + link) <= 160:
            text += link
    return {"text": text, "ts": sess["out_head_ts"], "pair": True}


def _continuation(st, sess, msg, job):
    who = sess["name"]
    if not (_same_job(st, job, st["sessions"].get(job["session"]), sess)
            and taskrec._known_brief(st, job, who) and msg.get("session") == who
            and msg.get("state") == "delivered" and msg.get("read_seq") == sess["turn_seq"]):
        return False
    if msg.get("cause") == forms.RESULT:
        return msg is _report(st, job, job.get("report_seq"))
    return (msg.get("sender") == job["session"] and msg.get("sent_in") == job["attempt_seq"]
            and msg.get("root") == job.get("root"))


def _latest(st, sess, now):
    # An unread direct reply normally wins over a later unsolicited update.
    # Only supersede a routine acknowledgement within the same owner request.
    if not _current(st, sess, sess.get("owner_out")):
        return None
    msg = st["messages"].get(sess.get("turn_marker")) or {}
    job = st["delegations"].get(msg.get("task") if msg.get("cause") == forms.RESULT else msg.get("sent_for"))
    related = job["id"] if job and _continuation(st, sess, msg, job) else None
    public = _public(st, sess, related)
    reply = sess.get("owner_reply") or 0
    if (related and job.get("root") and st["started_seq"] < reply < sess["owner_out"]
            and sess.get("pair_reply") == [reply, sess.get("session_id"), job["root"]]):
        if line := public or tools.gist_now(sess, now):
            return {**line, "follows": reply}
    return public


def rows(st, now):
    sessions = st["sessions"]
    groups, lines = {}, {}
    for who, name, seq, requested, brief in _requests(st):
        owner = sessions.get(who)
        if owner and _dispatched(st, owner, who, requested, brief):
            groups.setdefault(who, {})[seq] = f'{i18n.t("core.views.pair.request")} #{seq} → {name}'
    for job in st["delegations"].values():
        name, who = job["session"], job.get("by")
        worker, boss = sessions.get(name), sessions.get(who)
        if not _same_job(st, job, worker, boss):
            continue
        label, seq = _line(st, job, worker)
        if not label:
            continue
        if _worker_row(worker, seq):
            lines[name] = {"text": f"{job['id']}, {label}", "ts": worker["since"], "pair": True}
        if _dispatched(st, boss, who, job.get("requested_in"), job.get("brief_context")):
            groups.setdefault(who, {})[job["dispatch_seq"]] = f"{job['id']} → {name}, {label}"
    for who, group in groups.items():
        lines[who] = _compact(sessions[who], [group[key] for key in sorted(group)])
    for name, sess in sessions.items():
        if latest := _latest(st, sess, now):
            lines[name] = latest
    return lines
