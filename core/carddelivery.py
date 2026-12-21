"""A verified task record supplement for the recipient of an existing input."""
import hashlib
import re


def _unchanged_status(previous, same, stamp, m, stopped):
    return (same and previous.get("status") == stamp["status"] and not stamp.get("through")
          and not stamp.get("guards") and not m.get("wait_seq") and not m.get("mail_kind")
          and not m.get("task") and not m.get("batch") and not stopped)


def _for_coordinator(st, name, m, sess):
    from core import notices
    if not notices.updates(st) or not notices.coordinator(sess) \
            or m.get("session") != name or m.get("to") != name or m.get("routing_note") or m.get("about") \
            or m.get("command") or (m.get("batch") and not (notices.mail(st) and m.get("mail_group"))) \
            or m.get("via_schedule") or m.get("fyi"):
        return False
    return True


def _board_row(row, verified, previous, stamp, others, board, m):
    from core import notices
    if not verified and previous and stamp and len(others) > 2 and previous.get("board") == board and not m.get("task"):
        stamp["board_mid"] = previous.get("board_mid") or previous["mid"]
        row += f", {len(others)} others as in " + stamp["board_mid"]
    else:
        row += notices.board_line(others)
    return row


def _guarded_link(link, stamp, revision, m, card):
    from core import taskrec
    if stamp and stamp.get("guards"):
        link = (link + (" " if stamp.get("covered") and "\n" not in revision else "\n")
                + "Never combine `--waiting` with task mail. Shared decision only: --record once.")
    if m.get("answer_to") and m.get("mail_record"):
        proof = taskrec._mail_row(card[1], m)
        link += ", " + (proof + ", recorded once" if proof else "record requested, row not confirmed")
    return link


def _review_hint(st, d, tracked, stamp, verified, link):
    from core import notices
    if tracked:
        if d["state"] == "replied":
            if notices.finish(st) and stamp and stamp.get("covered"):
                link += " Verify required sources."
            link += "\nReview the full result and verify independently before accepting."
        elif not verified and d["state"] == "working" and stamp and stamp.get("covered"):
            link += "\nStatus and record are current as of this input. No polling needed."
    return link


def _wait_hint(st, d, mid, m, link, compact, accumulate, previous):
    from core import notices
    if compact and any((st["messages"].get(key) or {}).get("mail_kind") in ("question", "blocker")
                         for key in (mid, *(m.get("batch") or ()))):
        from core import delegations
        link += "\n" + delegations.MAIL_WAIT_LIMIT
    elif accumulate and not previous and d["state"] == "working" and not compact:
        from core import delegations
        link += "\n" + (delegations.MAIL_WAIT_RULE if notices.mail(st) else delegations.WAIT_RULE)
    return link


def _delivery_task(st, name, m):
    from core import forms, notices
    did = m.get("task") or m.get("sent_for")
    d = st["delegations"].get(did) or {}
    sender = forms.sender(m) or {}
    accumulate = notices.actions(st)
    stopped = accumulate and forms.is_core(m) and (m.get("notice") or {}).get("kind") == "delegation.status"
    if not d or d.get("by") != name or d.get("for_session") != name or not re.fullmatch(r"d[0-9]+", did) \
            or not (stopped or sender.get("kind") == "session" and d["session"] == sender.get("name")):
        return None
    return did, d, accumulate, stopped


def _worker_row(st, did, d):
    worker = st["sessions"].get(d["session"]) or {}
    row = f"{did} {d['state']}, {d['session']} {worker.get('state', 'unknown')}"
    if d.get("parent"):
        row += " / parent " + d["parent"]
    if worker.get("pending") or worker.get("asks"):
        row += " / open question"
    if worker.get("background"):
        row += " / background"
    return row


def _delivery_stamp(st, stamp, sess, mid, name, previous, others, accumulate):
    partial = stamp and stamp.get("partial")
    if partial and not stamp.get("preview"):
        stamp = None   # no acknowledgement or cursor movement on a subset
    same = previous and stamp and previous.get("sha") == stamp["sha"]
    board = hashlib.sha256("\n".join(others).encode("utf-8")).hexdigest()
    if stamp:
        stamp.update(start=st["started_seq"], epoch=sess.get("card_epoch"), mid=mid, by=name, board=board)
        if accumulate:
            stamp["sent_at"] = st["seq"]
    return stamp, partial, same, board


def _previous_view(st, d, m, sess, name):
    previous = d.get("card_read")
    if previous and (previous.get("by") != name or previous.get("start") != st["started_seq"]
                     or previous.get("epoch") != sess.get("card_epoch")):
        previous = None
    output = sess.get("card_output") or {}
    if output.get("start") != st["started_seq"] or output.get("epoch") != sess.get("card_epoch"):
        output = {}
    included = m["text"].strip()
    if m.get("task") and d.get("reply") and included.startswith(d["reply"].strip() + "\n\n"):
        included = d["reply"].strip()
    return previous, output, included


def _delivery_revision(state_dir, st, d, m, row, previous, output, included, tracked, verified):
    from core import taskrec
    from core import notices, taskmail
    name, mid, did = m['session'], m['id'], d['id']
    accumulate = notices.actions(st)
    card = None
    if tracked:
        row += ", " + (taskrec.facts(st, d) if verified else notices.letter_receipt(st, d["message"]))
        if m.get("wait_seq"):
            row += ", reply requested"
    if verified:
        card = taskrec._card(state_dir, did)
        revision, stamp = taskrec._decision_input(st, d, m, included, *card)
        if m.get("reply_due"):
            row += ", " + taskmail.status(st, name, mid)
    else:
        revision, stamp = taskrec._revision(state_dir, d, previous, output, accumulate, included, st if tracked else None)
    return row, revision, stamp, card


def _guarded_revision(st, revision, card, previous, stamp, same, others):
    from core import taskrec
    from core import notices
    lines = revision.partition("\n")[2]
    revision = card[0] + ", record current"
    if notices.finish(st) and (not same or stamp.get("guards")):
        revision = card[0] + ". " + taskrec._scope(others) + " Verify required sources."
        if len(others) > 5:
            revision += " No repeat check needed for this task."
        if same:
            revision += " Unchanged since " + previous["mid"]
    elif not previous:
        revision += ", all changes accounted for. Verify required sources."
    elif same:
        revision += " since " + previous["mid"]
    if lines:
        revision += "\n" + lines
    link = ""
    return revision, link


def _verification_hint(st, d, others, compact, link):
    from core import taskrec
    from core import notices
    if notices.evidence(st):
        link = "\n" + taskrec._scope(others)
        if d["state"] == "working":
            link += (" Use these facts for the decision. Verify required sources. "
                     "Check gaps or conflicts with --full, capabilities on change or error. "
                     "No separate hub waiting or polling for tracked replies.")
    elif d["state"] == "working":
        if compact:
            scope = "List current." if len(others) <= 5 else "List partial."
            link = (f"\n{scope} Verify sources. Recheck status, record and capabilities on change, doubt or error. "
                    "No separate hub waiting or polling for tracked replies.")
        else:
            scope = ("Direct task list, status and record current. No repeat check needed" if len(others) <= 5 else
                     "Current task status and record confirmed. Other assignments listed in part")
            link = (f"\n{scope}. Check conflicts, missing context and required sources. "
                    "A tracked reply covers the wait for the next work input. No separate hub waiting.")
    return link


def _source_seen(d, source):
    return (source and source.get("sent_in") == d.get("attempt_seq") and source.get("read_seq"))


def _worker_status(state_dir, st, d, name, m, did, sess):
    from core import taskrec
    from core import notices, taskmail
    row = f"[Hub #{st['seq']}] {did} {d['state']}, {d['by']} assigned to {name}"
    source = st["messages"].get(m.get("reply_input")) or {}
    if _source_seen(d, source):
        row += f", {source['id']} read at #{source['read_seq']}"
    if (notices.history(st) and m.get("about") == did and d["state"] == "replied"
            and (sess.get("card_epoch") or 0) > (d.get("attempt_seq") or 0)):
        # The new request is already in the input. Reattach the
        # previous assignment only on a deliberate continuation.
        _, body = taskrec._card(state_dir, did)
        return "\n\n" + row + "\n" + taskrec.recovery(st, d, body, 2800, 80), None
    card = taskrec._card(state_dir, did)
    proof = taskrec.record_status(state_dir, st, d, worker=True, message=m, card=card)
    if notices.guarded(st) and "record current" in proof:
        row = f"[Hub #{st['seq']}] {did} {d['state']}"
        if source and source.get("read_seq"):
            row += f", {source['id']} read at #{source['read_seq']}"
        if not source and not notices.finish(st):
            row += ", verify required sources"
    return "\n\n" + row + "\n" + proof, taskmail.attach(st, m, None, card[1])


def _working_row(st, d, m, status, stamp, previous, board, same, others, stopped):
    from core import taskrec
    from core import notices, taskmail
    name = m['session']
    # Only compress facts already proven in this conversation.
    # Keep all new rows, deadlines, restrictions and board changes.
    row = status + f", attempt #{d['attempt_seq']}"
    if m.get("wait_seq"):
        row += ", reply requested"
    last = d.get("last_order")
    if last:
        row += ", " + notices.letter_receipt(st, last)
    stamp["status"] = taskrec._digest(row)
    if not previous or previous.get("board") != board:
        row += notices.board_line(others)
    elif _unchanged_status(previous, same, stamp, m, stopped):
        return None
    elif others:
        row += f", others as in {previous['mid']}"
    for key in stamp.get("guards", {}):
        if st["messages"][key].get("reply_due"):
            row += ", " + taskmail.status(st, name, key)
    return row


def _record_link(st, d, stamp, same, tracked, verified, partial, others):
    from core import notices
    did = d['id']
    link = "" if same and not stamp.get("through") and (not tracked or stamp.get("covered")) \
        else f"\nFull record via hub task show {did} --full"
    compact = verified and notices.history(st)
    if partial:
        link = ""
    if verified and stamp and stamp.get("covered"):
        link = ""
        link = _verification_hint(st, d, others, compact, link)
    return link, compact


def _for_worker(state_dir, st, name, m, sess):
    from core import forms, notices
    if notices.dispatch(st) and m.get("session") == m.get("to") == name and not (
            m.get("routing_note") or m.get("command") or m.get("batch") or m.get("via_schedule") or m.get("fyi")):
        did = m.get("delegation") or m.get("reply_task") or m.get("about")
        d = st["delegations"].get(did) or {}
        author = forms.sender(m) or {}
        if author.get("kind") == "session" and d.get("session") == name and notices.assignment(st, d, author.get("name")):
            return _worker_status(state_dir, st, d, name, m, did, sess)


def _earlier_attempt(m, d, did, accumulate):
    attempt = m.get("sent_in") or m.get("report_turn")
    if accumulate and attempt and d.get("attempt_seq") and d["attempt_seq"] != attempt:
        return f"\n\n[Hub] {did}, earlier attempt #{attempt}. Full record via hub task show {did} --full", None


def _attach_guards(st, m, stamp, card):
    from core import taskmail
    if stamp and stamp.get("preview"):
        # An old snapshot reader must not mistake it for card_read.
        stamp = {"selection": stamp}
    stamp = taskmail.attach(st, m, stamp, card[1])
    return stamp


def _working_update(st, d, m, status, stamp, previous, board, same, others, stopped, revision, card, row, link):
    if stamp and stamp.get("covered") and d["state"] == "working":
        row = _working_row(st, d, m, status, stamp, previous, board, same, others, stopped)
        if not row:
            return None
        revision, link = _guarded_revision(st, revision, card, previous, stamp, same, others)
    return row, revision, link


def delivery(state_dir, st, name, mid):
    """A live, addressed status with an existing input. No polling, CLI
    changes or decisions about whether work has passed review."""
    from core import forms, notices, taskmail
    sess = st["sessions"].get(name) or {}
    m = st["messages"].get(mid) or {}
    worker_input = _for_worker(state_dir, st, name, m, sess)
    if worker_input:
        return worker_input
    if not _for_coordinator(st, name, m, sess):
        return "", None
    task = _delivery_task(st, name, m)
    if not task:
        return "", None
    did, d, accumulate, stopped = task
    late = _earlier_attempt(m, d, did, accumulate)
    if late:
        return late
    row = _worker_row(st, did, d)
    status = row
    others = notices.other_tasks(st, name, did)
    previous, output, included = _previous_view(st, d, m, sess, name)
    tracked = notices.assignment(st, d, name)
    verified = tracked and notices.decisions(st) and d.get("attempt_seq")
    row, revision, stamp, card = _delivery_revision(state_dir, st, d, m, row, previous, output, included, tracked, verified)
    stamp, partial, same, board = _delivery_stamp(st, stamp, sess, mid, name, previous, others, accumulate)
    row = _board_row(row, verified, previous, stamp, others, board, m)
    link, compact = _record_link(st, d, stamp, same, tracked, verified, partial, others)
    if verified and notices.guarded(st):
        stamp = _attach_guards(st, m, stamp, card)
        update = _working_update(st, d, m, status, stamp, previous, board, same, others, stopped, revision, card, row, link)
        if not update:
            return "", None
        row, revision, link = update
        link = _guarded_link(link, stamp, revision, m, card)
    else:
        link = _wait_hint(st, d, mid, m, link, compact, accumulate, previous)
    link = _review_hint(st, d, tracked, stamp, verified, link)
    return f"\n\n[Hub #{st['seq']}] {row}\n{revision}{link}", stamp
