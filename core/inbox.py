"""Choose when to deliver addressed work and pump the queue."""
from core import coordlang, delegations, executors, hubrun, langdata, liaison, forms, mcpwatch, news, notices, owner, parking, restart, tools
from core.machines import ENDED, GAVE_UP, MAX_ATTEMPTS
from core.tools import Rejected
from core import taskflow, taskmail


def _supersede(msg, ts):
    from core import reducer
    reducer._msg_move(msg, "_cancel", ts)
    msg["reason"] = "superseded"


INBOX_TIMER = "inbox:busy"
INBOX_WAIT = 30   # seconds for a turn to finish or the watcher to bring an urgent letter through sooner
FYI_ACKS = {"ack", "noted", "thanks", "thank you", "got it", "understood",
            *langdata.words("words", "fyi_ack"), *coordlang.FYI_ACKS}


def _session_info(m):
    """Only direct session FYIs drive delivery. Owner asides, schedule jobs and core receipts stay passive."""
    return bool(m.get("fyi") and m.get("sender") and not m.get("from_owner")
                and (forms.sender(m) or {}).get("kind") == "session")


def _bare_ack(m):
    # Exact whole utterances only. "OK", numbers, errors, questions, qualifications and files can be the result.
    text = m["text"].strip().casefold()
    return not m.get("attachments") and not m.get("attach_failed") and (not text or text.rstrip(".!") in FYI_ACKS)


def _fyi_ready(st, sess, now):
    return ("dark" not in st and sess.get("state") in ("busy", "idle", "parked") and not sess.get("stopped")
            and sess.get("closing", "none") == "none" and not parking.compacting(sess, now)
            and not (sess["state"] == "busy" and (sess.get("turn_seq") or 0) <= st["started_seq"])
            and not restart.holds_turns(st, now))


def _info_carrier(st, ev, name):
    """Keep the original numbers and senders in the input without making any sender an asker."""
    from core import reducer
    return reducer.new_message(st, f"m{ev['seq']}", name, "For information only. No reply or action requested.",
                       ev["ts"], origin=forms.ORIGIN_CORE, fyi_auto=True)


def _finished_recipient(st, sess, m, ts):
    """Parked is normally just idle. Only an executor that has handed in can have a stale echo to its setter."""
    if not sess or sess["state"] != "parked" or not executors.handed_in(st, sess["name"], sess, ts):
        return False
    return any(d["session"] == sess["name"] and d["state"] in ENDED
               and (m.get("sender") != sess.get("raised_by") or (
                   d.get("by") == m["sender"] and d["created"] <= m["created"] <= d["since"]
                   and (not m.get("root") or m["root"] == d.get("root"))))
               for d in st["delegations"].values())


def _timed_inputs(st, now=None):
    """The core owns the deadline. No score, flag or message text can shorten it.
    A due input can take compatible rows with it, each with its own marker and receipt."""
    from core import reducer
    if not st.get("notice_delivery") or "dark" in st:
        return
    blocked = set()
    deadlines = {}
    for msg in sorted((m for m in st["messages"].values() if m["state"] == "queued"), key=reducer.queue_key):
        sender = forms.sender(msg) or {}
        key = msg["session"], sender.get("kind"), sender.get("name")
        if key in blocked:
            continue
        letter = sender.get("kind") in ("session", "owner", "hub")
        if _may_time(st, msg, sender, now):
            deadline = _inbox_deadline(st, msg)
            if letter and notices.followups(st):
                # A failed write moved the first letter's deadline. Later letters
                # in this conversation may go with its retry, never ahead of it.
                deadline = deadlines[key] = max(deadline, deadlines.get(key, deadline))
            yield msg, deadline
        elif letter:
            # A clarification cannot overtake the task or command it follows.
            # Independent senders and other sessions can still make progress.
            blocked.add(key)


def _addressed_task_timer(st, msg, sess):
    did = msg["about"]
    question = (sess.get("questions") or {}).get(msg.get("sender"))
    return (notices.followups(st) and notices.active_task(st, sess, did)
            and msg.get("sender") and msg["sender"] == st["delegations"][did].get("by")
            and (not question or (notices.coordination(st) and msg.get("coord_turn") == sess.get("turn_seq")
                                  and question.get("task") == did))
            and not msg.get("re") and not msg.get("for_delegation"))


def _result_timer(st, msg, sess):
    task = st["delegations"].get(msg.get("task") or "") or {}
    parent = st["delegations"].get(task.get("parent") or "") or {}
    return not (parent.get("session") == sess["name"] and parent.get("state") not in ENDED
                and parent["id"] != sess.get("delegation"))   # the result needs its own turn on the parent task


def _timer_candidate(st, msg, sender, sess):
    if sender.get("kind") not in ("session", "owner", "hub") or msg.get("for_delegation") or msg.get("re"):
        return False
    who = sender.get("name")
    if who and (who in (sess.get("questions") or {}) or sess.get("role") == "executor" and who == sess.get("raised_by")):
        if notices.coordination(st) and msg.get("coord_turn") == sess.get("turn_seq") and sess.get("delegation"):
            asked = (sess.get("questions") or {}).get(who)
            return (not asked or asked.get("task") == sess["delegation"]) and notices.answers(st, sess, msg)
        return False   # its turn resumes the task it asked about or its raiser's task
    return _result_timer(st, msg, sess)


def _may_time(st, msg, sender, now):
    from core import reducer
    if msg.get("urgent") or msg["attempt"] >= MAX_ATTEMPTS or msg.get("handover") or reducer.inject_refused(st, msg):
        return False
    sess = st["sessions"][msg["session"]]
    if liaison.is_liaison(st, sess["name"]) or sess.get("service_held") or msg["id"] == sess.get("resume") or any(
            msg.get(k) for k in ("builtin", "answers_question", "worded", "hubbus", "action", "spec_card", "about_missing",
                                 "via_schedule", "comment", "addressed", "relayed_for")):
        return False
    if msg.get("about"):
        # A clarification by the setter of this very task needs no separate
        # turn. Another assignment and the letters behind it keep their order.
        return _addressed_task_timer(st, msg, sess)
    if forms.is_core(msg):
        if msg.get("hub_run") and notices.run_delivery(st):
            run = hubrun.runs(st).get(msg["hub_run"])
            return bool(run and reducer._can_insert_run(st, msg, run, now))
        return notices.timed(st, sess, msg)
    return _timer_candidate(st, msg, sender, sess)


def _inbox_deadline(st, msg):
    deadline = msg["since"] + INBOX_WAIT
    note = msg.get("notice") or {}
    if note.get("kind") == "mcp.auth":
        # The coordinator may already have started the sign-in. Its failure
        # makes the original request actionable again, success withdraws it.
        for a in (st.get("mcp_logins") or {}).values():
            if a.get("server") == note["server"] and a.get("state") in mcpwatch.ACTIVE:
                deadline = max(deadline, a["ts"] + mcpwatch.LIFE)
    return deadline


def _inbox_timer(st, now=None):
    first = min((deadline for _, deadline in _timed_inputs(st, now)), default=None)
    return [(first, INBOX_TIMER, 0)] if first is not None else []


def _wrong_turn(st, sess, msg, ts):
    return (not notices.coordination(st) or msg["coord_turn"] != sess.get("turn_seq") or msg["attempt"] \
            or "dark" in st or sess.get("turn_sched") or sess.get("turn_service") \
            or sess.get("closing", "none") != "none" or parking.compacting(sess, ts) or restart.holds_turns(st, ts))


def _stale_followup(st, sess, msg, did, task, other):
    return (notices.scoped(st) and msg.get("about") and did and did != msg["about"]
            and task.get("session") == sess["name"] and task.get("by") == msg["sender"]
            and not other["attempt"] and not other.get("held") and not other.get("command"))


def _exchange_ready(st, sess, msg, mine, ts):
    """Only the first attempt in the identified turn. Never pass an earlier
    letter from this sender, a priority input or an unconfirmed write."""
    from core import reducer
    if _wrong_turn(st, sess, msg, ts):
        return False
    sender = forms.sender(msg) or {}
    if not _may_time(st, msg, sender, ts) or not notices.exchange(st, sess, msg):
        return False
    for other in mine:
        if other is msg:
            continue
        if other["state"] == "typing" or other.get("urgent"):
            return False
        if forms.sender(other) == sender and reducer.queue_key(other) < reducer.queue_key(msg):
            # A second assignment from the same setter must wait for this
            # turn. Only an explicit correction to the active one can pass it.
            did = other.get("delegation") or other.get("about")
            task = st["delegations"].get(did) or {}
            if not (_stale_followup(st, sess, msg, did, task, other)):
                return False
    return True


def _forget_unread(st, m):
    """A failed or unconfirmed write is queued again. Only its retry can be read."""
    sess = st["sessions"].get(m["session"]) or {}
    unread = sess.get("run_unread")
    if unread and m["id"] in unread:
        unread.remove(m["id"])
        if not unread:
            sess.pop("run_unread")


def _promote_urgent(st, sess, m):
    if m.get("urgent_for") and m["urgent_for"] == sess.get("delegation") and notices.scoped(st):
        m.pop("urgent_for")
        m["urgent"] = True


def _check_recipient(st, m, ts):
    from core import reducer
    if m.get("order_attempt") and m["state"] == "queued" and notices.decisions(st) and not taskmail.order_current(st, m):
        reducer._msg_move(m, "_fail", ts)
        m["reason"] = "assignment or session changed"
    if m["state"] in ("queued", "typing") and (m.get("batch_sessions") or m.get("batch_sid")) \
            and notices.batches(st) and not taskmail.same_recipient(st, m):
        reducer._msg_move(m, "_fail", ts)
        m["reason"] = "recipient session replaced"


def _withdrawn(st, m, ts):
    from core import reducer
    if m.get("notice") and st.get("notice_delivery") and (m["state"] == "queued" or
            m["state"] == "aside" and not m.get("with")) and notices.superseded(st, m):
        _supersede(m, ts)
        return True
    if m["state"] == "queued" and m.get("fyi_auto") and not any(
            row["state"] == "aside" and _session_info(row) for row in reducer._messages_of(st, m["session"])):
        _supersede(m, ts)   # cancelled or carried by a real letter during wake/retry
        return True
    return False


def _mark_order(st, ev, sess, m, follow):
    # The correction queued behind its assignment enters only the
    # turn that actually took the assignment, through the usual gates.
    if m.get("about") and m.get("sent_in") and m["state"] == "queued" and notices.scoped(st) \
            and sess.get("turn_seq") == ev["seq"] and notices.exchange(st, sess, m):
        m["coord_turn"] = sess["turn_seq"]
    if follow and m["state"] == "queued" and notices.follows_read(st, sess, m, ev):
        m["coord_turn"] = sess["turn_seq"]
        follow = False
    return follow


def _offer_insert(st, sess, m, active, name, ts, actions):
    from core import reducer
    _promote_urgent(st, sess, m)
    if m.get("urgent") and m["state"] == "queued":
        reducer._rush(st, m, ts, actions)
    elif m.get("coord_turn") and _exchange_ready(st, sess, m, active[name], ts):
        reducer._insert(st, m, ts, actions, confirm=True, together=active[name])
    elif m.get("notice") and not m.get("hub_run") and st.get("notice_delivery") and not m["attempt"] \
            and "dark" not in st and not m.get("handover") \
            and not reducer.inject_refused(st, m) and notices.in_turn(st, sess, m):
        reducer._insert(st, m, ts, actions, confirm=True)


def _check_run(st, m, ts, actions):
    from core import reducer
    if m.get("run_attempt") and m["state"] in ("queued", "typing") and notices.dependencies(st):
        hubrun.refresh(st, m)
        if (st["sessions"].get(m["session"]) or {}).get("session_id") != m["worker_sid"]:
            reducer._msg_move(m, "_fail", ts)
            m["reason"] = "requesting session replaced"
    if m.get("run_attempt") and m["state"] == "failed" and notices.dependencies(st) and not m.get("run_failure_recorded"):
        m["run_failure_recorded"] = True
        did = m.get("for_delegation") or (hubrun.runs(st).get(m["hub_run"]) or {}).get("task")
        if did:
            actions.append({"do": "task_note", "session": None, "delegation": did, "who": delegations.BY_CORE,
                            "text": f"{m['hub_run']} result {m['id']} for attempt #{m['run_attempt']} "
                                    f"not delivered: {m.get('reason') or 'write failed'}"})


def _supplement(st, sess, msg, name, ts):
    from core import reducer
    # what changed for sessions and it has not seen yet goes with this message; for a command the end of the input is its arguments
    fresh = None if msg.get("command") else news.unseen(st, sess)
    if fresh:
        msg["news"] = fresh
    # a requeued message keeps what it was told the first time (it left the memory then); one moved to another
    # session (its raiser) does not carry this one's note — _typed reads it only for the session it is for
    told = msg.get("stale_tail")
    stale = None if msg.get("command") or (told and told.get("to") == name) else reducer._stale_tail(st, sess, msg, ts)
    if stale:
        msg["stale_tail"] = {"to": name, "text": stale}
    reacts = reducer._reacts_note(sess) if msg.get("from_owner") and not msg.get("command") else None
    if reacts:
        msg["reacts"] = reacts


def _carried(st, m, ts):
    from core import reducer
    if m["state"] == "typing" and m.get("batch_of"):   # it rides in its carrier's input (_batch)
        carrier = st["messages"].get(m["batch_of"]) or {}
        if carrier.get("state") == "delivered" and carrier.get("mail_group") and notices.mail(st):
            # Codex acknowledged a write. Only userMessage proves which
            # labels it actually took. Unread riders go back independently.
            if not carrier.get("read_seq"):
                return True
            reducer._msg_move(m, "_requeue", ts)
        elif carrier.get("state") == "delivered":   # the input was read by a path other than a marked turn
            reducer._msg_move(m, "_delivered", ts)
            m["delivered_at"] = carrier.get("delivered_at") or ts
            return True
        elif carrier.get("state") != "typing":   # the carrier went back to the queue or failed: so does it
            reducer._msg_move(m, "_requeue", ts)
        if m["state"] == "queued" and notices.batches(st):
            _forget_unread(st, m)
    return False


def _reroute_aside(st, recipient, m, ts, auto):
    from core import reducer
    if executors.dormant(recipient) or (auto and _finished_recipient(st, recipient, m, ts)):
        # the executor handed in or was stopped, so it will have no turn: it goes to whoever raised it, like messages to it
        up, note = reducer._to_raiser(st, m["session"], fyi=True)
        if up and up == m.get("sender"):
            # the sender raised it: the raiser's queue is its own, the FYI would only come back (as at send time)
            if auto:
                _supersede(m, ts)
            else:
                reducer._msg_move(m, "_fail", ts)
                m["reason"] = "its sender raised the executor, which fell asleep"
        elif up and up != m["session"]:
            if m["session"] in m.get("fyi_for", ()):
                note = None   # a merged FYI already names every address (_merge_fyi)
            m["routing_note"], m["session"] = reducer._join_note(m.get("routing_note"), note), up
            if auto:
                reducer._merge_fyi(st, m, ts)


def _retry_aside(st, m, ts, info):
    recipient = st["sessions"].get(m["session"])
    auto = notices.fyi_delivery(st) and _session_info(m)
    if auto and _bare_ack(m):
        _supersede(m, ts)
        return
    _reroute_aside(st, recipient, m, ts, auto)
    if auto and m["state"] == "aside" and not m.get("fyi_exhausted"):
        info.setdefault(m["session"], []).append(m)


def _offer_busy(st, ev, sess, active, info, name, ts, actions):
    from core import reducer
    follow = ev["type"] == "turn.started" and ev.get("entity") == name and notices.dispatch(st)
    for m in active.get(name, []):
        follow = _mark_order(st, ev, sess, m, follow)
        _offer_insert(st, sess, m, active, name, ts, actions)
    if name in info and _fyi_ready(st, sess, ts) and any(not m.get("with") for m in info[name]):
        current = active.get(name, [])
        if not any(m["state"] == "typing" for m in current):
            retry = next((m for m in current if m["state"] == "queued" and m.get("fyi_auto")), None)
            reducer._insert(st, retry or _info_carrier(st, ev, name), ts, actions, confirm=True)


def _send_next(st, sess, name, queued, ts, actions):
    from core import reducer
    if queued:
        # A real letter arrived during a wake or a retry. Carry the information on it instead.
        msg = min(queued, key=lambda m: (bool(m.get("fyi_auto")), reducer.queue_key(m)))
        reducer._msg_move(msg, "_pump", ts)
        _supplement(st, sess, msg, name, ts)
        reducer._owed_note(st, sess, msg)
        reducer._ride(st, msg)
        reducer._batch(st, sess, msg, queued, ts)
        if sess.get("kind") == "hub" and msg.get("from_owner") and not msg.get("command") \
                and not msg.get("answers_question"):
            # his words to the hub may answer a session's card: the hub sees the open ones with numbers (--card)
            cards = owner.cards_note(st, msg["id"], ts, hub=name)
            if cards:
                msg["cards"] = cards
        reducer._typed(msg, ts, actions)


def _check_aside(st, m, ts, info):
    from core import reducer
    carrier = st["messages"].get(m.get("with") or "") or {}
    if carrier.get("state") == "delivered":
        reducer._msg_move(m, "_delivered", ts)
        m["delivered_at"] = carrier.get("delivered_at") or ts
        m.pop("with")
    elif carrier.get("state") not in ("queued", "typing") or (
            carrier.get("state") == "queued" and notices.fyi_delivery(st) and _session_info(m)):
        # the carrier did not arrive, so it rides with the next one (a turn with the undelivered one's mark may
        # still come and it would be read twice: better than losing it)
        m.pop("with", None)
        if carrier.get("fyi_auto") and carrier.get("reason") == GAVE_UP:
            m["fyi_exhausted"] = True   # still available to the next input or an explicit Send now
        _retry_aside(st, m, ts, info)


def _active_mail(st, ts, actions):
    active = {}  # queue and typing per session: one pass over messages per event, not per session (01.10)
    info = {}
    for m in st["messages"].values():
        if m.get("flow_check") and taskflow.enabled(st):
            continue
        _check_recipient(st, m, ts)
        _check_run(st, m, ts, actions)
        if m["state"] in ("failed", "queued") and (m.get("hub_run") or m.get("fyi_auto")
                                                    or notices.mail(st) and m.get("coord_turn")):
            _forget_unread(st, m)
        if _carried(st, m, ts):
            continue
        if _withdrawn(st, m, ts):
            continue
        if m["state"] in ("queued", "typing"):
            active.setdefault(m["session"], []).append(m)
        elif m["state"] == "aside":   # an "FYI" is delivered together with its carrier (_ride)
            _check_aside(st, m, ts, info)
    return active, info


def _pump(st, ev, actions, pumped=None):
    """For a free session with no message being typed, type the oldest from the queue. pumped — _pumped(st), when the
    caller took it already."""
    from core import reducer
    ts = ev["ts"]
    active, info = _active_mail(st, ts, actions)
    # No separate timer. Pump the same event that accepted the note or removed its obstacle.
    # A parked session starts first. Its first ordinary letter can still carry the whole group.
    for name in info:
        sess = st["sessions"].get(name) or {}
        if sess.get("state") == "parked" and _fyi_ready(st, sess, ts):
            reducer._wake_up(st, sess, ts, actions)
    for name, sess in reducer._pumped(st) if pumped is None else pumped:   # any other session takes no branch below
        if sess.get("mcp_live") and sess["state"] == "idle" and any(m["state"] == "typing" for m in active.get(name, [])):
            pass   # granted while a line is typed (tools._grant): it joins the turn that line starts
        elif sess.pop("mcp_live", None) and sess["state"] in ("busy", "dialog") and reducer._engine(st, sess) == "claude":
            # an MCP granted mid-turn joins the running Claude Code now (owner decision 2026-11-11: in the same turn); the
            # restart after the turn (dirty) stays the fallback and the source of truth. Codex keeps the restart
            actions.append({"do": "mcp_set", "session": name, "tools": list(sess.get("tools") or []),
                            "live": tools.live(st, sess)})
        if name not in active and name not in info and reducer._pump_quiet(sess):
            continue   # busy or free, nothing to write to it, no marks: no branch below would fire (one check, not five)
        if sess["state"] == "busy":   # an urgent message waited for the session to answer "yes" or come up; it is mid-turn again: now
            _offer_busy(st, ev, sess, active, info, name, ts, actions)
        if sess["state"] != "idle":
            continue
        if parking.compacting(sess, ts):
            # /compact is running: a relaunch (rename, tools, model, account, plugin, mini-hub) and typing wait for its
            # result: release+spawn would interrupt the compaction. What was typed waits for the end: a message's
            # confirmation counts attempts at 30 seconds, while /compact of a big conversation takes minutes; it waits
            # no longer than the core waits for the command's own result (COMMAND_CONFIRM_SECONDS)
            for m in active.get(name, []):
                if m.get("held"):   # deferred by the hub: goes to it as without the compaction, typed after it
                    reducer._release(st, m, ts, reducer.FREED_GOT_IT.format(name=name))
            continue
        if "forwarding" in sess and reducer.forwarding(sess, ts):
            continue   # git is moving the files of its folder (_folder_forward): typing and a relaunch wait for it
        if "dark" in st:
            continue   # the Mac between sleeps (_dark): typing, a compaction and a relaunch wait for the full wake

        if name in info and _fyi_ready(st, sess, ts) and not any(
                m["state"] == "typing" or (not m.get("held") and not m.get("handover"))
                for m in active.get(name, [])):
            active.setdefault(name, []).append(_info_carrier(st, ev, name))
        if name not in active and reducer._pump_quiet(sess):
            continue   # free, nothing to write to it and no marks: none of the branches below would fire
        if sess.get("rename_to") and not sess.get("pending") and not sess.get("background") and not active.get(name):
            new = sess.pop("rename_to")
            try:
                reducer._rename(st, {**ev, "entity": name}, {"to": new, "channel": "cli", "owner": True}, actions)
            except Rejected:
                pass  # the name was taken while the turn ran: the old one stays
            continue
        if "respawn_minihub" in sess and not active.get(name) and parking.parkable(st, sess, now=ts):
            # it became or stopped being a mini-hub and has no task: park it, the new rules come with the first message
            # (the first run of parallelism switches dozens of free specialists, so do not raise them all at once)
            sess.pop("respawn_minihub")
            reducer._session_event(st, {"type": "session.parked", "entity": name, "ts": ts, "seq": ev["seq"]},
                           {"channel": "core", "why": "minihub"}, actions)
            continue
        if (sess.get("dirty") or "respawn_minihub" in sess or (sess.get("browser_stale") and active.get(name))) \
                and (sess.get("relaunch_typed") or not any(m["state"] == "typing" for m in active.get(name, []))) \
                and not reducer._relaunch_waits(sess, active.get(name), ts):
            typed = [m for m in active.get(name, []) if m["state"] == "typing"]
            # a new tool set (or the browser was reset and a message arrived): release the free session and raise it
            # again via --resume; a queued message arrives after the launch. A typed one holds the relaunch until its
            # turn begins: turn.started comes later in the journal (24.10: 20 s), release closes stdin and the old
            # process takes the line into a turn it is killed in (RELEASE_WAIT) — the folder moved (24.10) or a tool,
            # the model, the effort set right after the first task (30.11); an MCP joins the turn (mcp_live). An
            # explicit reload, a revoked or handed-on tool and a gateway move go now (relaunch_typed): the process is
            # ended without reading its stdin and the line goes back to the queue, to the new one
            reducer._tools_apply(st, sess, ev, actions, typed=typed)
            continue
        mine = active.get(name, [])
        if reducer._account_stale(st, sess) and (sess.get("limit_cut") or not any(m["state"] == "typing" for m in mine)
                                         and any(m["state"] == "queued" and not m.get("handover") for m in mine)
                                         and (not restart.working(sess, ts) or reducer._account_refuses(st, sess, ts))):
            # the account changed (Claude accounts): move to the new one before a message, if no background work runs or
            # the old account already refuses (a turn there would fail on the limit); a turn cut by a limit moves now:
            # there is nothing to continue on the old one
            reducer._tools_apply(st, sess, ev, actions, account=reducer._engine(st, sess))
            continue
        if (sess.get("plugins_stale") or sess.get("env_stale")) \
                and not any(m["state"] == "typing" for m in active.get(name, [])) and not restart.working(sess, ts):
            # an updated plugin (12.10), or a module whose launch.env the process went without is ready (_env_back):
            # when free and no background work runs (a service such as a dev server does not hold it, as with a hub
            # restart): with no task, park it and the new version comes with the first message; with a task, restart
            # now. They are not all raised at once, which is what parking is for (core/parking.py)
            why = "plugins" if sess.pop("plugins_stale", None) else "modules"
            sess.pop("env_stale", None)
            if parking.parkable(st, sess, now=ts):
                # the same parking as in reconcile and idleness (hubd writes session.parked): a SESSION machine
                # transition, the assignment board, cancelling the handover, release
                reducer._session_event(st, {"type": "session.parked", "entity": name, "ts": ts, "seq": ev["seq"]},
                               {"channel": "core", "why": why}, actions)
            else:
                reducer._tools_apply(st, sess, ev, actions)
            continue
        for m in mine:
            if m.get("held"):   # it freed up before the hub decided, so it gets it itself
                reducer._release(st, m, ts, reducer.FREED_GOT_IT.format(name=name))
        if any(m["state"] == "typing" for m in mine):
            continue
        compact = sess.pop("compact", None)
        if compact:   # compact the conversation while free, before the next message
            actions.append({"do": "compact", "session": name, **({"text": compact} if isinstance(compact, str) else {})})
            sess["compacting"] = ts
            continue
        for m in mine:   # a "handed to an executor" mark with no executor queued or running: the task is back with the specialist
            h = m.get("handover")
            if h and h not in (st.get("runs") or {}) and h not in st["sessions"]:
                m.pop("handover")
        queued = [m for m in mine if m["state"] == "queued" and not m.get("handover")]
        if queued and restart.holds_turns(st, ts):   # a whole-hub restart waits: no new turn to cut (core/restart.py)
            queued = [m for m in queued if restart.lets_through(st, m)]
        _send_next(st, sess, name, queued, ts, actions)
