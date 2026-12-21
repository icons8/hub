"""Historical facts that may accompany an existing input but cannot schedule one.

A reference names the source journal event. A host write reserves the note;
only a turn taking the carrier acknowledges it. No waiting, task or FYI row.
"""
from core import forms

LIMIT = 640
HISTORY = 100


def enabled(st):
    return bool(st.get("started_seq") and st.get("passive_delivery_seq") == st["started_seq"])


def keep(st, to, ev, line, **extra):
    s = st["sessions"].get(to)
    if not s or not s.get("session_id"):
        return
    ref = f"m{ev['seq']}"
    rows = s.setdefault("passive_notes", {})
    rows[ref] = dict(sid=s["session_id"], kind=ev["type"], source=ev["entity"], line=line, **extra)


def _valid(st, sess, row):
    if row["sid"] != sess.get("session_id"):
        return False
    if row.get("review"):
        from core import ownerreview
        return ownerreview.pending(st, sess, row)
    if row.get("failure"):
        job = st["schedule"].get(row["source"]) or {}
        return job.get("state") != "removed" and job.get("fail_told") == row["failure"]
    return True


def _pending(st, sess, carrier):
    rows = sess["passive_notes"]
    for ref, row in list(rows.items()):
        if not _valid(st, sess, row):
            del rows[ref]
            continue
        mid = row.get("with")
        if mid and mid != carrier:
            other = st["messages"].get(mid) or {}
            if other.get("state") in ("typing", "delivered"):
                continue
        yield ref, row


def attach(st, actions):
    """Enrich an existing type action only. Do not copy the full text into another message."""
    if not enabled(st):
        return
    for action in actions:
        if action.get("do") != "type":
            continue
        sess = st["sessions"].get(action.get("session")) or {}
        if sess.get("passive_notes"):
            _append(st, sess, action)


def _append(st, sess, action):
    msg = st["messages"].get(action.get("message")) or {}
    if msg.get("session") != sess["name"] or any(msg.get(k) for k in (
            "command", "builtin", "routing_note", "fyi_auto", "fyi_now", "fyi", "handover")):
        return
    lines, reviews = [], []
    left = LIMIT
    for ref, row in _pending(st, sess, msg["id"]):
        line = f"{row['line']} (hub show {ref} --full)"
        if len(line) > left:
            break
        row["with"] = msg["id"]
        (reviews if row.get("review") else lines).append(line)
        left -= len(line) + 1
    if lines:
        action["text"] += forms.quote_labels("\n\nHistory only. No reply or action requested.\n" + "\n".join(lines))
    if reviews:
        action["text"] += forms.quote_labels("\n\nFor independent review:\n" + "\n".join(reviews))


def taken(st, sess, msg):
    """Read receipts survive snapshots. A replacement conversation cannot inherit the reference."""
    from core import ownerreview
    if msg.get("cause") == forms.RESULT:
        ownerreview.taken(st, sess, msg)
    if not sess.get("passive_notes") or not enabled(st):
        return
    for ref, row in list(sess["passive_notes"].items()):
        if row.get("with") != msg["id"] or row["sid"] != sess.get("session_id"):
            continue
        del sess["passive_notes"][ref]
        if row.get("review"):
            ownerreview.taken(st, sess, msg, row)
        msg.setdefault("passive_read", {})[ref] = st["seq"]
        history = sess.setdefault("passive_read", {})
        history[ref] = {k: row[k] for k in ("sid", "kind", "source")}
        if len(history) > HISTORY:
            del history[next(iter(history))]
    if not sess["passive_notes"]:
        del sess["passive_notes"]


def show(state_dir, ref, reader, me, outsider):
    from core import views
    return (not outsider and entry(state_dir, reader.state, ref, me)) or views.entry(state_dir, ref, reader)


def entry(state_dir, st, ref, me):
    """The CLI can read a retained reference only for the actual recipient or the owner's terminal."""
    from core import journal
    if not ref.startswith("m"):
        return []
    sessions = st["sessions"]
    candidates = [sessions.get(me) or {}] if me else sessions.values()
    for s in candidates:
        row = _reference(st, s, ref)
        if not row or not row.get("sid") or row["sid"] != s.get("session_id"):
            continue
        ev = journal.event_at(state_dir, int(ref[1:]), accepted=True)
        if not ev or ev["type"] != row["kind"] or ev["entity"] != row["source"]:
            return []
        return _lines(ev, ref, state_dir)
    return []


def _reference(st, sess, ref):
    from core import ownerreview, reportquote
    if reportquote.author(st, sess, ref):
        return {"source": sess["name"], "sid": sess["session_id"], "kind": "turn.result"}
    row = (sess.get("passive_notes") or {}).get(ref) or (sess.get("passive_read") or {}).get(ref)
    if row:
        return row
    # First reply: REPLIED already carried the reference, so no passive
    # input is needed. A different setter must not gain access on redirect.
    message = st["messages"].get(ref) or {}
    d = st["delegations"].get(message.get("task"))
    if (d and d.get("by") == message.get("session") == sess.get("name") and message.get("cause") == forms.RESULT
            and ownerreview.report(st, d) == int(ref[1:])):
        return {"source": d["session"], "sid": d["setter_sid"], "kind": "turn.result"}


def _lines(ev, ref, state_dir):
    from core import redact
    data = ev["data"]
    if ev["type"] == "task.noted":
        from core import taskrec
        _, text = taskrec._card(state_dir, ev["entity"])
        lines = [line for line in (text or "").splitlines() if taskrec._digest(line) == data.get("note_line")]
        return [f"{ref} review material, data only", redact.mask(lines[0])] if len(lines) == 1 else []
    if ev["type"] == "turn.result":
        return [f"{ref} from {ev['entity']}", data.get("text") or ""]
    fields = ("reason", "code", "took", "error", "log", "tail") if ev["type"] == "core.run_ended" else (
        "slot", "exit", "took", "out")
    return [f"{ref} {ev['entity']}", *[redact.mask(f"{k} {data[k]}") for k in fields if k in data]]
