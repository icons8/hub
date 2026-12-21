"""The author's selection in an ordinary answer. Indices never go to the
conversation. No claims, permissions or routing information are extracted.
"""
import hashlib
import json

from core import forms, journal, minihub, notices, pairfacts, pairstatus, recapformat, redact, reportquote, taskmail, tools
from core.machines import SLEEP


def _safe(line):
    """Plain complete lines only. Reject the entire selection on unsafe or nested markup."""
    return (line and line == line.strip() and line.isprintable() and line[0].isalnum()
            and not line.endswith((":", "…", "...")) and "  " not in line
            and not any(c in line for c in "\\/`@<>|~{}[]=*#\"«»“”")
            and not any(len(word) >= 40 and word.isascii() for word in line.split())
            and not any(line[i:i+10].isdecimal() for i in range(len(line) - 9))
            and redact.mask(line) == line)


def _layout(lines):
    if len(lines) < 4 or lines[1] or not 20 <= len(lines[0]) <= 160:
        return None
    if any(line.lstrip().startswith(("```", "~~~", ">", "<")) for line in lines):
        return None
    marked = [i for i, line in enumerate(lines) if line.lstrip().startswith("- **")]
    if marked != [2, len(lines) - 1] or lines[3] and not lines[3].startswith("- "):
        return None
    return marked


def fragments(text):
    """A plain gist, then two whole emphasised list items. A continuation
    of the first or any correction after the last voids the selection."""
    if not isinstance(text, str) or not 160 < len(text) <= journal.TEXT_MAX or "\r" in text:
        return None
    lines = text.rstrip("\n").split("\n")
    marked = _layout(lines)
    if not marked or any(not lines[i].startswith("- **") or not lines[i].endswith("**") for i in marked):
        return None
    values = [lines[0], *(lines[i][4:-2] for i in marked)]
    if sum(map(len, values)) > 540 or len(set(values)) < 3 or not all(map(_safe, values)):
        return None
    return [0, *marked], values


def stamp(text, sid, turn, parts):
    return {"v": 2, "sid": sid, "turn": turn, "rows": parts[0],
            "digest": hashlib.sha256(text.encode("utf-8")).hexdigest()}


def selection(text, sid, turn):
    if sid and turn and (parts := fragments(text)):
        return {"v": 1, "sid": sid, "turn": turn, "rows": parts[0],
                "digest": hashlib.sha256(text.encode("utf-8")).hexdigest()}


def version(host):
    if getattr(type(host), "codex_models", False) is not True:
        return {}
    return {"model_recap": 3 if getattr(host, "model_recap", None) == "pair" else 2}


def features(host):
    features = version(host)
    if features.get("model_recap") == 3:
        features["pair_literals"] = 1
        features["pair_progress"] = 1
        features["pair_ready"] = 1
        features["pair_guard"] = 1
    return features


def bind_input(st, sess, native, data):
    if st.get("model_recap_v3"):
        if (st.get("pair_progress_seq") == st.get("started_seq") and native != sess.get("input_turn")
                and (sess.get("away") or {}).get("by") == "codex"):
            # A brief turn may finish below RECAP_TOOLS. Never keep
            # showing the previous promise as its current status.
            sess.pop("away", None)
        thread = data.get("recap_thread")
        # A conflicting steer cannot rebind the same native turn.
        if native == sess.get("input_turn") and thread != sess.get("recap_thread"):
            thread = None
        sess["recap_thread"] = thread
    sess["input_turn"] = native


def valid_summary(full, summary, *, literals=True):
    """Safety and size only. Never infer facts or approval from either field."""
    from core import reducer
    return bool(isinstance(summary, str) and 0 < len(summary) <= 480 and isinstance(full, str)
                and full.strip() and len(full) <= journal.TEXT_MAX and summary not in full
                and not full.lstrip().startswith((reducer.HANDOFF_MARK, reducer.DONE_MARK))
                and (pairfacts.required(full, summary) is not None if literals else recapformat._safe(summary)))


def pair_stamp(text, sid, thread, turn, summary):
    payload = json.dumps([3, sid, thread, turn, text, summary], separators=(",", ":"))
    return {"v": 3, "sid": sid, "thread": thread, "turn": turn, "summary": summary,
            "digest": hashlib.sha256(payload.encode("ascii")).hexdigest()}


def _pair(st, sess, data, job, *, submitted=False):
    brief = data.get("model_recap")
    if not isinstance(brief, dict) or type(brief.get("v")) is not int or data.get("cut"):
        return None
    sid, thread, turn = (sess.get(k) for k in ("session_id", "recap_thread", "input_turn"))
    if not all(isinstance(s, str) and s for s in (sid, thread, turn)) or turn != data.get("codex_turn"):
        return None
    text, short = data.get("text"), brief.get("summary")
    literals = pairfacts.active(st)
    if not valid_summary(text, short, literals=literals) or brief != pair_stamp(text, sid, thread, turn, short):
        return None
    if not literals or pairfacts.permits(st, job, text, short, submitted=submitted):
        return short


def admitted(st, name, data):
    """A host can match the literal to the original message but it does not
    own the assignment. Check the latter before journalling a candidate."""
    if "pair_fyi" in data or "receipt_requested" in data:
        from core import pairguard
        if "pair_fyi" in data:
            return pairguard.admit_info(st, name, data)
        return pairguard.render(st, name, data)
    if "model_recap" not in data or not pairfacts.active(st):
        return data
    sess = st["sessions"].get(name) or {}
    marker = st["messages"].get(sess.get("turn_marker")) or {}
    reference = marker.get("task") if marker.get("cause") == forms.RESULT else marker.get("delegation")
    job = st["delegations"].get(reference)
    if _pair(st, sess, data, job, submitted=True):
        return data
    return {k: v for k, v in data.items() if k != "model_recap"}


def started(st, data):
    """Absence means historical replay. A present but unsupported schema
    still takes the local path, with no prose extraction or extra RPC."""
    reportquote.started(st, data.get("report_facts"))
    st.pop("model_recap_seq", None)
    st.pop("model_recap_unknown", None)
    st.pop("model_recap_v2", None)
    st.pop("model_recap_v3", None)
    st.pop("pair_guard_unknown", None)
    modes = ("pair_literals", "pair_progress", "pair_ready", "pair_guard")
    for mode in modes:
        st.pop(mode + "_seq", None)
    if "model_recap" in data:
        st["model_recap_seq"] = st["started_seq"]
        if type(data["model_recap"]) is not int or data["model_recap"] not in (1, 2, 3):
            st["model_recap_unknown"] = True
        elif data["model_recap"] == 2:
            st["model_recap_v2"] = True
        elif data["model_recap"] == 3:
            st["model_recap_v3"] = True
            for mode in modes:
                if type(data.get(mode)) is int and data[mode] == 1:
                    st[mode + "_seq"] = st["started_seq"]
            if "pair_guard" in data and "pair_guard_seq" not in st:
                st["pair_guard_unknown"] = True


def ready_mode(st):
    return bool(enabled(st) and pairfacts.active(st) and st.get("pair_ready_seq") == st["started_seq"]
                and st.get("pair_progress_seq") == st["started_seq"] and notices.once(st))


def enabled(st):
    return bool(st.get("started_seq") and st.get("model_recap_seq") == st["started_seq"])


def bound(st, data):
    """A missing source on the new protocol never turns into a legacy publication."""
    return data.get("by") == "codex" and ("recap_of" in data or enabled(st))


def needed(st, sess, data, actions, threshold):
    released = (sess and notices.finish(st) and minihub.runner(sess) and sess["state"] in SLEEP
                and any(a["do"] == "release" and a.get("session") == sess["name"] for a in actions))
    return bool(sess and sess.get("turn_tools", 0) >= threshold and not released and not data.get("is_error")
                and sess.get("kind") != "operator")


def routes(st, sess, data, actions, threshold):
    """Keep the original generation threshold. A confirmed pair can
    additionally supply presentation data without requesting generation."""
    regular = needed(st, sess, data, actions, threshold)
    direct = data.get("engine") == "codex" and enabled(st)
    if regular or not direct:
        return regular, regular and direct
    return False, bool(ready_mode(st) and needed(st, sess, data, actions, 0)
                       and (data.get("model_recap") or data.get("recap_empty") is True))


def _identity(st, sess, data):
    return [st["started_seq"], sess.get("session_id"), sess.get("turn_seq"),
            sess.get("recap_thread"), data.get("codex_turn")]


def duplicate(st, sess, data):
    return bool(ready_mode(st) and sess.get("pair_received") == _identity(st, sess, data))


def _delivery(st, sess, data, due):
    """Only this owner's result or an addressed, attributable hand-in."""
    if data.get("cut") or data.get("recap_empty") or data.get("turns") != 1:
        return False
    job = st["delegations"].get(due["task"])
    if _owner_result(st, sess, due):
        return bool(_pair(st, sess, data, job))
    return bool(job and job["session"] == sess["name"] and job.get("report_seq") == due["seq"]
                and _pair(st, sess, data, job, submitted=True))


def context(st, sess, seq, task):
    """The result and the facts the recap rests on, checked again when it arrives.
    No reuse of an answer from another session, review or attempt."""
    wait = tools.waiting_now(sess) or {}
    d = st["delegations"].get(task)
    if not task and notices.coordinator(sess) and notices.mail(st):
        d = notices.pending_executor(st, sess)
    source = {"seq": seq, "turn": sess.get("turn_seq"), "start": st["started_seq"], "task": task,
              "wait": [wait.get("turn"), wait.get("ts"), wait.get("text")],
              "source": [d.get(k) for k in ("id", "state", "attempt_seq", "report_seq", "notes")] if d else None}
    if notices.decisions(st):
        # A tracked order can still be queued or one of several. Neither
        # pending_executor nor a manual wait covers its cancellation.
        for mid, order in st.get("decision_waits", {}).items():
            if (st["messages"].get(mid) or {}).get("sender") == sess["name"]:
                job = st["delegations"].get(order["task"]) or {}
                source.setdefault("orders", {})[mid] = [order["attempt"], job.get("notes")]
    return source, d


def matches(st, prepared, text):
    if prepared or enabled(st):
        return isinstance(text, str) and prepared == hashlib.sha256(text.encode("utf-8")).hexdigest()
    return True


def note(st, data, limit, ts):
    result = {"text": str(data.get("text") or "")[:limit], "by": data.get("by"), "ts": ts}
    if data.get("by") == "codex" and enabled(st):
        result["reference"] = result["text"].partition("\n")[0]
        if st.get("model_recap_v3"):
            result["reference"] = reference(data["recap_of"])
    return result


def origin(ev, data):
    return {"recap_of": ev["seq"], **({"codex_turn": data["codex_turn"]} if data.get("codex_turn") else {})}


def _bound_turn(sess, data):
    refs = (sess.get("session_id"), sess.get("recap_thread"), sess.get("input_turn"))
    return (data.get("turns") == 1 and data.get("codex_turn") == refs[-1]
            and all(isinstance(value, str) and value for value in refs))


def _progress_result(st, sess, ev, data, due):
    if (st.get("pair_progress_seq") == st.get("started_seq") and data.get("recap_empty") is True
            and not data.get("model_recap") and not data.get("cut") and _owner_result(st, sess, due)):
        sess["progress_result"] = ev["seq"]
        if ready_mode(st) and sess.get("owner_reply") == ev["seq"]:
            sess["pair_reply"] = [ev["seq"], sess.get("session_id"), sess.get("turn_marker")]


def prepare(st, sess, ev, data, due, actions, *, regular=True):
    """Wait for this turn's owner_out and gist, never assume its audience."""
    if ev.get("src") != "host" or not data.get("turns") or st.get("service_facts_seq") != st["started_seq"]:
        return
    current = ready_mode(st)
    if not current or _bound_turn(sess, data):
        if current:
            sess["pair_received"] = _identity(st, sess, data)
        _progress_result(st, sess, ev, data, due)
    if not regular and not _delivery(st, sess, data, due):
        return
    text = render(st, sess, data, due)
    if current and isinstance(data.get("model_recap"), dict) and data["model_recap"].get("summary") == text:
        sess["pair_public"] = ev["seq"]
    if (st.get("model_recap_v2") or st.get("model_recap_v3")) and due["task"]:
        _reserve(st, sess, data, due)
    sess["recap_due"] = {**due, "prepared": hashlib.sha256(text.encode("utf-8")).hexdigest()}
    actions.append({"do": "recap", "session": sess["name"], "prepared": text, **origin(ev, data)})


def _progress_owner(st, job):
    who = job.get("by")
    sess = st["sessions"].get(who) or {}
    seq = sess.get("progress_result")
    if not seq or seq != sess.get("owner_out") or seq != sess.get("last_out") or sess.get("state") != "idle":
        return None
    sid = sess.get("session_id")
    source = st["messages"].get(sess.get("turn_marker")) or {}
    if (not sid or sid != job.get("setter_sid") or not source.get("from_owner")
            or seq <= st["started_seq"] or not notices.assignment(st, job, who)
            or job.get("requested_in") != sess.get("turn_seq")):
        return None
    return sess


def progress(st, now=None):
    """A dispatch may overtake the answer while its recap is in the queue.
    Project the current fact instead of guessing whether the prose is stale."""
    if ready_mode(st):
        return pairstatus.rows(st, now)
    if not st.get("pair_progress_seq") or st["pair_progress_seq"] != st.get("started_seq"):
        return {}
    lines = {}
    for job in st["delegations"].values():
        if not (sess := _progress_owner(st, job)):
            continue
        name = sess["name"]
        if name in lines:
            lines[name] = None  # never single out one of several parallel jobs
            continue
        line = f"{job['id']} → {job['session']}"
        initial = st["messages"].get(job.get("message")) or {}
        read = initial.get("read_seq")
        if read and read == job.get("attempt_seq") and initial.get("state") == "delivered":
            line += f", {job['state']} #{read}"
        seq = sess["progress_result"]
        if (sess.get("report_refs") or {}).get(f"m{seq}") == sess["session_id"]:
            line += " " + reference(seq)
        lines[name] = {"text": line, "ts": sess["out_head_ts"]}
    return {name: line for name, line in lines.items() if line}


def _recorded(st, d, m, q):
    return (m.get("mail_kind") == "answer" and m.get("mail_record") and m.get("mail_task") == d["id"]
            and m.get("order_attempt") and taskmail.order_current(st, m)
            and q.get("answer") == d["last_order"] and q.get("mail_kind") in ("question", "blocker")
            and q.get("mail_task") == d["id"] and q.get("sent_in") == d["attempt_seq"]
            and q.get("sender") == d["session"] and q["session"] == d["by"]
            and m.get("reply_input") == q["id"] and m.get("reply_task") == d["id"])


def _read(st, mid, attempt, m, q):
    return (m.get("sent_in") and m["sent_in"] <= (q.get("read_seq") or 0) < int(mid[1:])
            < (m.get("read_seq") or 0) <= st["seq"]
            and all(x.get("mail_attempt") == attempt and x.get("state") == "delivered"
                    and taskmail.current(st, x) for x in (m, q)))


def _review(st, sess, d, m):
    report = st["messages"].get(sess.get("turn_marker")) or {}
    if (d["state"] != "replied" or not d.get("report_seq") or m["read_seq"] >= d["report_seq"]
            or d.get("replied_seq") != d["report_seq"] or report.get("id") != f"m{d['report_seq']}x1"
            or report.get("report_turn") != d["attempt_seq"] or report.get("task") != d["id"]
            or report["session"] != sess["name"] or report["state"] != "delivered"
            or not report.get("read_seq") or tools.waiting_now(sess)):
        return False
    return not _pending(st, d)


def _pending(st, d):
    return any(x.get("about") == d["id"] and x["session"] == d["session"]
               and not x.get("read_seq") and x["state"] != "failed" for x in st["messages"].values())


def delivered_order(st, sess, d, review):
    """Same delivery proof on both sides of the format change. No text check."""
    from core import taskrec
    if not d or sess["name"] != d.get("by") or not taskrec._known_brief(st, d, sess["name"]):
        return None
    mid = d.get("last_order")
    m = st["messages"].get(mid) or {}
    q = st["messages"].get(m.get("answer_to")) or {}
    if not _recorded(st, d, m, q) or not _read(st, mid, d["attempt_seq"], m, q):
        return None
    if review:
        return mid if _review(st, sess, d, m) else None
    if (d["state"] == "working" and m["sent_in"] == sess.get("turn_seq")
            and st.get("decision_waits", {}).get(mid) == {"task": d["id"], "attempt": d["attempt_seq"]}):
        return mid


def revision(st, source, sess, job):
    if st.get("model_recap_v3"):
        source["thread"] = sess.get("recap_thread")
        if pairfacts.active(st) and job:
            source["pair_literals"] = pairfacts.revision(st, job)
    marker = st["messages"].get(sess.get("turn_marker")) or {}
    source["author"] = taskmail.token([
        sess.get(k) for k in ("name", "session_id", "input_turn", "turn_marker", "card_epoch",
                              "delegation", "owner_out", "role", "background")
    ] + [marker.get(k) for k in ("state", "read_seq", "task", "delegation", "report_turn")])
    if job:
        source["assignment"] = taskmail.token([job.get(k) for k in (
            "dispatch_seq", "setter_sid", "session", "by", "for_session", "via_schedule", "for", "message")])
        if notices.evidence(st) and len(source.get("orders", {})) <= 1:
            if mid := delivered_order(st, sess, job, source["task"]):
                source["recorded_order"] = mid


def _owner_result(st, sess, due):
    if (sess.get("owner_out") != due["seq"] or not notices.once(st)
            or sess.get("background") or (sess.get("turn_seq") or 0) <= st["started_seq"]):
        return False
    msg = st["messages"].get(sess.get("turn_marker")) or {}
    if msg.get("command") or msg.get("builtin") or msg.get("session") != sess["name"] or msg.get("state") != "delivered":
        return False
    if msg.get("cause") == forms.RESULT:
        return bool(due.get("task") and due["task"] == msg.get("task") and msg.get("read_seq"))
    return bool(msg.get("from_owner") and not msg.get("delegation"))


def _quote(sess, data):
    brief = data.get("model_recap")
    turn, sid = sess.get("input_turn"), sess.get("session_id")
    if (not isinstance(brief, dict) or type(brief.get("v")) is not int or data.get("codex_turn") != turn
            or not isinstance(brief.get("rows"), list) or any(type(i) is not int for i in brief["rows"])):
        return ""
    text = data["text"]
    if selection(text, sid, turn) != brief:
        return ""
    rows, values = fragments(text)
    if (sess.get("gist") or {}).get("text") != values[0]:
        return ""
    parts = []
    for i, value in enumerate(values):
        if i and rows[i] > rows[i - 1] + 1:
            parts.append("…")
        parts.append(f"«{value}»")
    return "\n".join(parts)


def reference(seq):
    return f"… hub show m{seq} --full"


def _parts(sess, data):
    brief = data.get("model_recap")
    turn, sid = sess.get("input_turn"), sess.get("session_id")
    if not sid or not turn or turn != data.get("codex_turn") or data.get("cut"):
        return None
    if (not isinstance(brief, dict) or type(brief.get("v")) is not int
            or not isinstance(brief.get("rows"), list) or any(type(i) is not int for i in brief["rows"])):
        return None
    text = data["text"]
    parts = recapformat.fragments(text)
    if parts and brief == stamp(text, sid, turn, parts):
        return parts


def _owner_quote(st, sess, data, due):
    if not st.get("model_recap_v2"):
        return _quote(sess, data)
    parts = _parts(sess, data)
    msg = st["messages"].get(sess.get("turn_marker")) or {}
    if not parts or data["text"] in (msg.get("text") or ""):
        return ""
    return recapformat.quote(parts)


def timeline(st, name, data):
    """Keep the original output once. Only the list needs a second
    rendering of a complete short answer."""
    sess = st["sessions"].get(name) or {}
    if sess.get("recap_whole") and sess["recap_whole"] == data.get("recap_of"):
        return data["text"].partition("\n«")[0]
    return data.get("text") or ""


def _ticket(st, sess, job):
    """Keep the original report out of the public away and the task card's preview."""
    return taskmail.token([
        st["started_seq"], sess["session_id"], sess.get("turn_seq"), sess.get("input_turn"),
        job["id"], job["session"], job["by"], job.get("setter_sid"), job.get("for_session"),
        job.get("attempt_seq"), job.get("report_seq"), job.get("reply"), job.get("brief_context")])


def _reserve(st, sess, data, due):
    job = st["delegations"][due["task"]]
    if job["session"] != sess["name"] or job.get("report_seq") != due["seq"]:
        return
    if st.get("model_recap_v3"):
        if short := _pair(st, sess, data, job, submitted=True):
            proof = taskmail.token([_ticket(st, sess, job), sess.get("recap_thread"), short])
            sess["recap_offer"] = [job["id"], due["seq"], proof, short]
    elif _parts(sess, data):
        sess["recap_offer"] = [job["id"], due["seq"], _ticket(st, sess, job)]


def remember(st, sess, due, at):
    reportquote.remember(st, sess, due)
    offer = sess.pop("recap_offer", None)
    sess.pop("recap_view", None)
    if offer and offer[:2] == [due.get("task"), due["seq"]] and (st.get("model_recap_v2") or st.get("model_recap_v3")):
        sess["recap_view"] = [at, *offer]


def status(sess):
    """The general CLI dump has no verified recipient. A pending or
    published private pair can survive a snapshot and a mode switch."""
    if len(sess.get("recap_offer") or []) >= 4 or len(sess.get("recap_view") or []) >= 5:
        return {k: v for k, v in sess.items() if k not in ("recap_offer", "recap_view")}
    return sess


def _recipient(st, job, me, seq):
    """A live addressee must have actually received this exact report.
    Neither access to a shared card nor knowing a session name is enough."""
    if me is None:
        return True  # owner's terminal
    boss = st["sessions"].get(me) or {}
    if me != job.get("by") or not job.get("setter_sid") or job["setter_sid"] != boss.get("session_id"):
        return False
    msg = st["messages"].get(f"m{seq}x1") or {}
    return bool(msg.get("cause") == forms.RESULT and msg.get("state") == "delivered"
                and msg.get("read_seq") and seq < msg["read_seq"] <= st["seq"]
                and (forms.sender(msg) or {}).get("name") == job["session"]
                and msg.get("text", "").startswith(job["reply"].strip()))


def _private_ticket(st, sess, job, record):
    ticket = _ticket(st, sess, job)
    if st.get("model_recap_v3"):
        return taskmail.token([ticket, sess.get("recap_thread"), record[4]])
    return ticket


def _addressed(st, sess, record, me):
    from core import taskrec
    _, did, seq, proof = record[:4]
    job = st["delegations"].get(did)
    if (not job or not job.get("reply") or job.get("report_seq") != seq or job["session"] != sess["name"]
            or job.get("state") not in ("replied", "done") or sess.get("delegation") not in (None, did)
            or job.get("attempt_seq") != sess.get("turn_seq") or reportquote.original(st, job) != f"m{seq}"):
        return None
    if (not taskrec._known_brief(st, job, job["by"]) or proof != _private_ticket(st, sess, job, record)
            or not _recipient(st, job, me, seq)):
        return None
    return job


def _view_record(st, record):
    if not record or not enabled(st):
        return False
    return (len(record) == 4 and st.get("model_recap_v2")) or (len(record) == 5 and st.get("model_recap_v3"))


def _private_text(st, record, job):
    if len(record) == 5:
        fresh = pairfacts.active(st)
        if valid_summary(job["reply"], record[4], literals=fresh):
            if not fresh or pairfacts.permits(st, job, job["reply"], record[4]):
                return record[4]
        return None
    if parts := recapformat.fragments(job["reply"]):
        return recapformat.quote(parts)


def preview(st, name, viewer):
    """Private, on demand, from the existing result. No new delivery or input."""
    sess = st["sessions"].get(name) or {}
    record = sess.get("recap_view")
    if not viewer or viewer[1] or not _view_record(st, record):
        return None
    at, did, seq, _ = record[:4]
    if not (job := _addressed(st, sess, record, viewer[0])):
        return None
    away = (sess.get("away") or {}).get("text") or ""
    if sess.get("published_report") != [did, seq, hashlib.sha256(away.encode("utf-8")).hexdigest()]:
        return None
    if not (short := _private_text(st, record, job)):
        return None
    text = f"… hub show {did} --full (#{seq})\n" + short
    if len(text) <= 600:
        return at, seq, job["attempt_seq"], job["reply"], text


def cli_rows(st, name, rows, viewer, full, render):
    """Only override the exact recap row for this reader. The shared
    timeline and the source of --full are immutable."""
    view = not full and preview(st, name, viewer)
    if not view:
        return [(it, render(it, full, full)) for it in rows]
    at, seq, attempt, reply, quote = view
    target = next((it for it in rows if it["seq"] == at and it["kind"] == "sys"), None)
    original = _original(rows, attempt, seq, reply) if target else None
    return [(it, quote if it is target else render(it)) for it in rows if it is not original]


def _original(rows, attempt, seq, reply):
    return next((it for it in reversed(rows) if it["kind"] == "out" and attempt < it["seq"] < seq
                 and it.get("text") == reply), None)


def render(st, sess, data, due):
    """One bounded quote or a reference. A command addresses the journal
    record, which may itself be clipped. No fallback to a model."""
    seq = due["seq"]
    header = reference(seq)
    if data.get("cut") or not data.get("text"):
        return f"⚠ #{seq} …"
    if due["source"]:
        did, state, _, report, _ = due["source"]
        header += f"\n{did} {state}" + (f" #{report}" if report else "")
    if due.get("recorded_order"):
        header += f"\nhub show {due['recorded_order']} --full"
    if st.get("model_recap_v3"):
        job = st["delegations"].get(due.get("task"))
        return (_pair(st, sess, data, job) or header) if _owner_result(st, sess, due) else header
    if not st.get("model_recap_unknown") and _owner_result(st, sess, due) and (quote := _owner_quote(st, sess, data, due)):
        whole = f"{header}\n{quote}"
        if len(whole) <= 600:
            if st.get("model_recap_v2") and not data["model_recap"]["rows"]:
                sess["recap_whole"] = seq
            return whole
    return header
