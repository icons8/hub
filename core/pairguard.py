"""Private delivery hints, never a grant to display a result."""
import hashlib
import json

from core import executors, forms, i18n, modelrecap, notices, taskflow, taskmail, taskrec, tools


INCOMPLETE = "Codex: incomplete final response."


def active(st):
    return bool(st.get("pair_guard_seq") and st["pair_guard_seq"] == st.get("started_seq")
                and modelrecap.ready_mode(st) and st.get("service_facts_seq") == st["started_seq"])


def _internal(st, name, msg):
    job = st["delegations"].get(msg.get("sent_for"))
    if not job or not taskrec._known_brief(st, job, name) or job["state"] != "working":
        return False
    worker = st["sessions"][job["session"]]
    return (job.get("setter_sid") == st["sessions"][name].get("session_id")
            and msg.get("sender") == job["session"] and msg.get("sent_in") == job["attempt_seq"]
            and worker.get("delegation") == job["id"] and worker.get("turn_seq") == job["attempt_seq"]
            and worker["state"] == "busy" and not job.get("timed_out")
            and (not msg.get("mail_task") or taskmail.current(st, msg)))


def _letter(st, name, msg, action):
    """Only the original, unaccompanied letter. The daemon may still append its task record."""
    from core import reducer
    if msg.get("from") != {"kind": "session", "name": msg.get("sender")} or action.get("attachments"):
        return False
    if any(m.get("session") == name and m is not msg and m.get("state") in ("typing", "queued")
           for m in st["messages"].values()):
        return False
    marker = reducer.MARKER.format(id=msg["id"], origin=msg.get("origin", ""))
    return action.get("text") == marker + taskmail.label(msg) + forms.quote_labels(msg["text"])


_MIXED = ("batch", "batch_of", "injected", "delegation", "about", "task", "report_turn", "via_schedule", "builtin",
          "command", "cause", "hubbus", "routing_note", "for_delegation", "hub_run")


def _single(sess, msg, action):
    if (not sess or sess.get("state") != "idle" or not sess.get("session_id")
            or any(sess.get(k) for k in ("delegation", "also_tasks", "bg_also", "background", "raised_by"))):
        return False
    return ((notices.coordinator(sess) or msg.get("fyi_auto")) and msg.get("session") == sess["name"]
            and msg.get("state") == "typing" and msg.get("id") == action["message"]
            and msg.get("attempt") == action.get("attempt") == 1
            and not any(msg.get(k) for k in _MIXED))


def _info_row(st, mid, msg, seq):
    from core import reducer
    row = st["messages"].get(mid) or {}
    if not reducer._session_info(row) or row.get("session") != msg["session"] or row.get("id") != mid:
        return False
    if row["from"]["name"] != row["sender"]:
        return False
    if any(row.get(k) for k in (*_MIXED, "attachments", "attach_failed", "mail_kind", "answer_to")):
        return False
    if seq is None:
        return row.get("state") == "aside" and row.get("with") == msg["id"]
    return row.get("state") == "delivered" and row.get("read_seq") == seq


def _info(st, msg, seq=None):
    """Only the core's dedicated, automatic carrier, never Send now or a rider on real work."""
    rows = msg.get("fyi_rows")
    if not (notices.fyi_delivery(st) and msg.get("fyi_auto") is True and msg.get("from") == {"kind": "core"}
            and msg.get("origin") and msg.get("text") and msg.get("fyi_note") and rows):
        return False
    if not isinstance(rows, list) or not all(isinstance(mid, str) for mid in rows) or len(set(rows)) != len(rows):
        return False
    if any(msg.get(k) for k in (*_MIXED, "fyi_now", "fyi_free", "auto_insert", "sender", "sent_for", "from_owner",
                                "mail_kind", "answer_to", "fyi_files", "attachments", "attach_failed")):
        return False
    return all(_info_row(st, mid, msg, seq) for mid in rows)


def _input(msg):
    from core import reducer
    marker = reducer.MARKER.format(id=msg["id"], origin=msg["origin"])
    return marker + forms.quote_labels(msg["text"]) + forms.quote_labels(msg["fyi_note"])


def fyi_stamp(sid, thread, turn, marker, prompt_hash):
    return taskmail.token([sid, thread, turn, marker, prompt_hash])


def _read_info(st, sess, data):
    if not active(st) or not modelrecap._bound_turn(sess, data) or modelrecap.duplicate(st, sess, data):
        return False
    if not sess.get("turn_service") or (sess.get("turn_seq") or 0) <= st["started_seq"]:
        return False
    if any(sess.get(k) for k in ("turn_owner", "turn_also", "turn_tools", "turn_asks", "answer_to",
                                 "delegation", "also_tasks", "background", "bg_also", "raised_by")):
        return False
    mid = sess.get("turn_marker")
    msg = st["messages"].get(mid) or {}
    if not (mid == sess.get("turn_head") == msg.get("id") and msg.get("session") == sess["name"] and msg.get("attempt") == 1
            and msg.get("state") == "delivered" and _info(st, msg, sess["turn_seq"])):
        return False
    expected = taskmail.token(_input(msg))
    return data["pair_fyi"] == fyi_stamp(sess["session_id"], sess["recap_thread"], sess["input_turn"], mid, expected)


def admit_info(st, name, data):
    """Consume the host proof before journalling. A silent service turn is neither a reply nor a receipt."""
    conflicts = ("needs_owner", "model_recap", "receipt_requested", "pair_receipt")
    packet = {k: v for k, v in data.items() if k != "pair_fyi" and k not in conflicts}
    if (data.get("text") == "" and _success(data) and data.get("recap_empty") is True
            and not any(k in data for k in (*conflicts, "cut"))
            and _read_info(st, st["sessions"].get(name) or {}, data)):
        return packet
    packet.pop("recap_empty", None)
    if data.get("text") or data.get("is_error") is True:
        return packet
    return dict(packet, text=INCOMPLETE, subtype="error_failed", is_error=True)


def delivery(st, name, action):
    """Classify the *actual* carrier just before type. Never infer a route from the user's text."""
    if not active(st):
        return {}
    sess = st["sessions"].get(name)
    msg = st["messages"].get(action["message"]) or {}
    if not _single(sess, msg, action):
        return {}
    if msg.get("fyi_auto"):
        if not _info(st, msg) or action.get("text") != _input(msg):
            return {}
        kind = "fyi"
    elif msg.get("from_owner"):
        if msg.get("sender") or msg.get("sent_for"):
            return {}
        kind = "owner"
    elif _internal(st, name, msg) and _letter(st, name, msg, action):
        kind = "mail"
    else:
        return {}
    return {"pair_route": (kind, sess["session_id"], msg["id"])}


def carrier(state_dir, st, name, action, args, stamp):
    # The carrier may be the earlier of two reports. Keep its warning and
    # attach the current review to the actual report. Never hint on a batch.
    msg = st["messages"].get(action["message"]) or {}
    if msg.get("mail_group") and msg.get("report_turn"):
        for mid in msg["batch"]:
            if (st["messages"].get(mid) or {}).get("followup_of") == msg["id"]:
                note, stamp = taskrec.delivery(state_dir, st, name, mid)
                args["text"] += note
    else:
        args.update(delivery(st, name, action))
    return stamp


def stamp(sid, thread, turn, marker, full, short, value):
    """Content binding, not authentication. Trust only a host event with independent input and wait facts."""
    payload = json.dumps([1, sid, thread, turn, marker, full, short, value], separators=(",", ":"))
    return {"value": value, "digest": hashlib.sha256(payload.encode("ascii")).hexdigest()}


def _queue(st, sess, run):
    if executors.module_hold(run) or run.get("after_error") or not run.get("task"):
        return False
    if run.get("requested_brief") != taskrec.requested(st, sess["name"], run["task"]):
        return False
    if run.get("state") == "ready":
        return True
    return (run.get("state") in ("after", "after_ready") and run.get("after_sid") == sess["session_id"]
            and run.get("after") == {taskflow.VERSION: run["dispatch_seq"]} and not executors.after_wait(st, run))


def _first_letter(st, sess, job, worker, now):
    if (not notices.assignment(st, job, sess["name"]) or job["state"] != "working"
            or job.get("setter_sid") != sess.get("session_id") or job.get("timed_out")
            or (job.get("deadline") or 0) <= now or worker.get("raised_by") != sess["name"]
            or not worker.get("session_id") or _blocked(worker)):
        return None
    msg = st["messages"].get(job["message"]) or {}
    if (msg.get("attempt") != 1 or msg.get("delegation") != job["id"] or msg.get("session") != job["session"]
            or job["message"] != "m" + job["id"][1:]):
        return None
    return msg


def _assignment(st, sess, job, now):
    worker = st["sessions"].get(job["session"]) or {}
    msg = _first_letter(st, sess, job, worker, now)
    if not msg:
        return None
    attempt = job.get("attempt_seq")
    if attempt:
        if worker.get("turn_seq") != attempt or notices.pending_executor(st, sess) is not job:
            return None
        if not taskrec._known_brief(st, job, sess["name"]):
            return None
    elif (msg.get("state") != "typing" or (msg.get("deadline") or 0) <= now or msg.get("read_seq")
          or job.get("brief_context") != taskrec.context(st, job)):
        return None
    return job["id"], worker["session_id"], attempt, taskmail.token(job.get("brief_context"))


def _blocked(sess):
    return any(sess.get(k) for k in ("pending", "background", "attention", "stopped", "requests", "run_unread",
                                     "inserted_unread"))


def _link(sess, item, target, task):
    # Automatic tracking is independent of --waiting. A combined wait that
    # has been cleared or superseded must never fall back to automatic mode.
    via = item.get("dispatch_seq")
    if not via or item.get("requested_in") != sess.get("turn_seq") or item.get("root") != sess.get("turn_marker"):
        return None
    if item.get("wait_seq"):
        w = tools.waiting_now(sess) or {}
        if not (w.get("via") == item["wait_seq"] == via and w.get("turn") == sess["turn_seq"]
                and w.get("target") == target and w.get("task") == task and w.get("text")):
            return None
        return via, target, taskmail.token([w["text"], w.get("ts")])
    if not sess.get("waiting"):
        return via, target, None


def _dispatch(st, sess, now):
    name = sess["name"]
    jobs = [d for d in st["delegations"].values() if d.get("for_session") == name and d["state"] not in ("done", "archived")]
    runs = [(t, r) for t, r in st.get("runs", {}).items() if r.get("by") == name]
    if len(jobs) + len(runs) != 1 or any((s.get("task_dispatch") or {}).get("by") == name for s in st["sessions"].values()):
        return None
    if runs:
        target, run = runs[0]
        link = _link(sess, run, target, None)
        if link and _queue(st, sess, run):
            return link, None
    else:
        job = jobs[0]
        link = _link(sess, job, job["session"], job["id"])
        if link and (identity := _assignment(st, sess, job, now)):
            return link, identity


def route(st, sess, now):
    if not active(st) or not notices.coordinator(sess) or sess["state"] != "idle":
        return None
    if not _owner_input(st, sess) or any(m.get("session") == sess["name"] and m.get("state") in ("queued", "typing")
                                        for m in st["messages"].values()):
        return None
    if _blocked(sess) or any(sess.get(k) for k in ("delegation", "also_tasks", "bg_also", "sent_in_turn",
                                                 "answer_to", "turn_also", "raised_by", "turn_asks")):
        return None
    return _dispatch(st, sess, now)


def _owner_input(st, sess):
    mid = sess.get("turn_marker")
    msg = st["messages"].get(mid) or {}
    return (msg.get("from_owner") and mid == sess.get("turn_head") and msg.get("session") == sess["name"]
            and msg.get("state") == "delivered" and (sess.get("turn_seq") or 0) > st["started_seq"])


def choice(st, sess, data):
    """Only an entirely empty, explicit request; no interpretation of the text."""
    if not _owner_input(st, sess):
        return False
    if not modelrecap._bound_turn(sess, data) or data.get("recap_empty") is not True:
        return False
    return data.get("needs_owner") == stamp(sess["session_id"], sess["recap_thread"], sess["input_turn"],
                                           sess["turn_marker"], "", "", "wait")


def seal(st, sess, seq, text, route):
    return taskmail.token([st["started_seq"], sess["turn_seq"], seq, text, route])


def _success(data):
    return (data.get("is_error") is False and data.get("subtype") == "success"
            and data.get("engine") == "codex" and type(data.get("turns")) is int)


def _complete(data):
    return (data.get("receipt_requested") is True and _success(data)
            and not data.get("cut") and "model_recap" not in data)


def render(st, name, data):
    # Runs before journal admission. There is no authored answer to overwrite.
    if not active(st) or data.get("text") != "" or not data.get("receipt_requested"):
        return data
    sess = st["sessions"].get(name) or {}
    clean = _complete(data) and choice(st, sess, data) and sess.get("turn_owner")
    current = route(st, sess, sess["since"]) if clean else None
    packet = {k: v for k, v in data.items() if k not in ("receipt_requested", "model_recap")}
    if current:
        text = i18n.t("core.views.pair.receipt", seq=current[0][0])
        return dict(packet, text=text, pair_receipt=seal(st, sess, st["seq"]+1, text, current))
    return dict(packet, text=i18n.t("core.views.pair.unconfirmed"), pair_receipt=False)


def generated(st, ev):
    return "pair_receipt" in (ev.get("data") or {}) and ev.get("src") == "host" and active(st)


def author(st, ev):
    """A system receipt cannot answer a delegation or a letter."""
    return None if generated(st, ev) else st["sessions"].get(ev.get("entity"))


def rows(st, ev, base):
    name = ev.get("entity")
    if generated(st, ev) and (st["sessions"].get(name) or {}).get("last_out") == ev["seq"]:
        return [(name, {**base, "kind": "sys", "text": ev["data"]["text"]})]
    return []


def answer_row(st, sess, ev):
    # A receipt lives on the result, not an earlier commentary item.
    said = sess.pop("turn_said", None)
    return ev["seq"] if generated(st, ev) else said
