"""Bind each started or stopped turn to the actual input and task attempt."""
from core import budget, chain, delegations, hubrun, forms, notices, parking, refusals, passive
from core import modelrecap, taskflow, taskmail


def _marker(data, sess, fresh, marker_msg):
    if fresh or (data.get("marker") not in (sess.get("run_unread") or ())
                 and not ((marker_msg.get("hub_run") or marker_msg.get("fyi_auto")) and marker_msg.get("auto_insert"))):
        # which message the turn is on: the continuation after a limit (_continues), the owner's live word, a
        # schedule firing's turn. A run outcome the core put into this very turn (_run_into_turn) is none of that
        sess["turn_marker"] = data.get("marker")


def _bind_recipient(st, task, data, ev, sess):
    if data.get("codex_turn") and ev.get("src") == "host" and task.get("for_session"):
        setter = task["for_session"]
        recipient = st["sessions"].get(setter) or {}
        binding = [data["codex_turn"], sess["turn_seq"], task["id"], setter, recipient.get("session_id")]
        sess["task_turns"] = (sess.get("task_turns") or [])[-7:] + [binding]


def _keep_run(st, task, marker_msg, continuation):
    if notices.dependencies(st):
        if marker_msg.get("run_attempt") and marker_msg.get("for_delegation") == task["id"]:
            task["run_attempt"] = marker_msg["run_attempt"]
        elif continuation:
            task["run_attempt"] = hubrun.attempt(task)
        else:
            task.pop("run_attempt", None)


def _native_input(st, ev, data, sess, fresh):
    if notices.actions(st):
        native = data.get("codex_turn") if ev.get("src") == "host" else None
        if native:
            # An input originally written as a steer can have started its
            # own turn if the old one ended before the host delivered it.
            fresh = fresh or bool(sess.get("input_turn") and native != sess["input_turn"])
            modelrecap.bind_input(st, sess, native, data)
        elif fresh:
            sess.pop("input_turn", None)
    return fresh


def _root(st, data, sess, took, marker_msg, fresh):
    if data.get("marker") or data.get("also"):
        # whose message started this turn's chain (core/chain.py): the result goes where the owner asked
        root = chain.of_turn(st, data.get("marker"), data.get("also"))
        # something inserted mid-turn (watchdog, --now) with no start of its own is the same turn: its start
        # stays (13.10: a message from one session in the middle of another's turn, on the owner's words, took the
        # result away from the owner); something read after the turn's end is already a new turn with its own chain
        # A delayed report can belong to a different owner message. Its own
        # link stays on the report. It must not redirect this turn's result.
        report = marker_msg.get("auto_insert") and not any(m.get("from_owner") for m in took)
        if fresh or (root and not report):
            sess["turn_root"] = root
            # and whether the chain passed through a schedule firing (limit economy: not the owner's live word),
            # only with mini-hubs; without them there is no economy rule (core/budget.py)
            if budget.active(st) and chain.of_turn_scheduled(st, data.get("marker"), data.get("also")):
                sess["turn_sched"] = True
            else:
                sess.pop("turn_sched", None)


def _mark_delivered(st, data, name, ts, sess, fresh, ev):
    from core import reducer
    # Claude Code took other lines from stdin in the same turn (05.10: for an interrupted turn, what was inserted
    # and typed afterward arrived with the first one's mark): those already typed to this session are delivered,
    # and the queue does not wait behind them
    for mid in data.get("also") or []:
        m = st["messages"].get(mid)
        # and one the process read after the core put it back to the queue (a release for a tool set; a rider of a
        # batch, _batch): a mark at a line start is only the core's (forms.quote_labels), so its line is in this
        # very prompt, as the head's is (_awaits_turn)
        if reducer._awaits_turn(m, name):
            reducer._msg_move(m, "_delivered", ts)
            m["delivered_at"] = ts
            m.pop("reason", None)
    # what this turn took (the mark, also; an insertion goes to the turn that read it): the eyes badge; a new turn
    # started by the owner's word means the session's lines before it are answered (folded into "Brief")
    took = [_take(st, sess, m) for m in map(st["messages"].get, (data.get("marker"), *(data.get("also") or [])))
            if m and m["session"] == name and m["state"] == "delivered"]
    if any(took) and fresh:
        sess["taken"] = ev["seq"]
    delegations.on_turn(st, name, data.get("marker"), data.get("prompt_head"), fresh, ev["ts"],
                        also=data.get("also"), ended=reducer._ended_ids(data))


def _start_attempt(st, sess, name, data, marker_msg, ev):
    if notices.actions(st) and sess.get("delegation"):
        task = st["delegations"].get(sess["delegation"]) or {}
        if task.get("session") == name and task.get("attempt_seq") != sess.get("turn_seq"):
            continuation = notices.mail(st) and taskmail.resumed(st, task, data.get("marker"), sess["turn_seq"])
            _keep_run(st, task, marker_msg, continuation)
            task["attempt_seq"] = sess["turn_seq"]
            if task.get("flow") and taskflow.enabled(st) and not task.get("run_attempt"):
                task.pop("outputs", None)
                task.pop("flow_seal", None)
            task.pop("card_read", None)
            _bind_recipient(st, task, data, ev, sess)


def _turn_started(st, ev, data, name, kind, ts, sess, current):
    """turn.started: the lines the turn took are delivered, its background work ended, the task follows the turn."""
    from core import reducer
    if kind == "turn.started":
        sess.pop("watch_stop", None)
        reducer._reconnect_read(st, sess, data.get("marker"))   # before the line moves to delivered: its typing time is known
        parking.mcp_up(sess, reading=True)
        sess.pop("limit_cut", None)  # a new turn began: do not continue one cut by the limit
        sess.pop("net_cut", None)    # nor one cut by the network
        # the chain and task of a `hub task run` request apply only to a task set together with the launch; if there
        # was none (a refusal, an executor for a busy specialist), they do not stick to someone else's task later
        sess.pop("task_root", None)
        sess.pop("task_parent", None)
        sess.pop("task_requested_in", None)
        sess.pop("task_wait_seq", None)
        sess.pop("task_dispatch", None)
        sess.pop("task_sched", None)
        sess.pop("task_spec", None)
        sess.pop("idle_compacted", None)   # the conversation grows again: it can be compacted again
        refusals.turn(sess, data)   # a turn on a later message: a cut would take its work too (core/refusals.py)
        old_marker = sess.get("turn_marker")
        # a new turn: the session was free, or a letter starts it with no Stop between. A message inserted mid-turn
        # (`--now`, a watchdog) or a notice without a marker (a background helper ended) is the same turn, and it changes
        # nothing of what the turn began with: otherwise a continuation after a limit answers the notice, not the words
        marker_msg = st["messages"].get(data.get("marker") or "") or {}
        free = current not in chain.BUSY
        fresh = free or bool(data.get("marker") and not marker_msg.get("injected"))
        fresh = _native_input(st, ev, data, sess, fresh)
        _marker(data, sess, fresh, marker_msg)
        if "run_unread" in sess:
            # Codex reports each input it takes: what this one names is read. A new turn on something else ends the wait
            # for the rest: Codex reads a steer within its turn, and one refused at the turn's end starts the next turn
            # itself. A new turn on one of them does not: the host starts it with the first refused one and steers the
            # others into it (hosts/codex.py _flush), each reported as it is read — until then a stop withdraws them and
            # a crash brings them back, as within the turn they went into
            read = {data.get("marker"), *(data.get("also") or [])}
            left = [] if fresh and data.get("marker") not in sess["run_unread"] \
                else [m for m in sess["run_unread"] if m not in read]
            if left:
                sess["run_unread"] = left
            else:
                gone = set(sess.pop("run_unread"))
                rest = [m for m in sess.get("inserted_unread") or () if m not in gone]
                if rest:   # one list with the other: a later outcome of this turn may go in (_run_into_turn)
                    sess["inserted_unread"] = rest
                else:
                    sess.pop("inserted_unread", None)
        # what the turn began with: a continuation after a limit or a restart is of it, and so is the fold (_head,
        # _merged_into); the state of an older core has no turn_head, its turn_marker before this prompt is what the
        # turn began with
        head = sess.get("turn_head", old_marker)
        sess["turn_head"] = data.get("marker") if fresh or not head else head
        # and what else this turn took: a hook refused the prompt, so unread; an insertion mid-turn adds to it
        before = [] if fresh else list(sess.get("turn_also") or [])
        # of this prompt alone: what a refusal of it fails (not what an earlier prompt of the turn carried, the head
        # included: the model read it; a later prompt may repeat it)
        prompt_also = [m for m in (data.get("also") or []) if m != sess["turn_head"] and m not in before]
        if prompt_also:
            sess["prompt_also"] = prompt_also
        else:
            sess.pop("prompt_also", None)
        also = list(dict.fromkeys(before + prompt_also))
        if also:
            sess["turn_also"] = also
        else:
            sess.pop("turn_also", None)
        # a turn on an owner message (direct conversation, the hub) has a result addressed to the owner (owner_out);
        # the marker is still in messages now and may be pruned by the time of the result
        took = [st["messages"].get(m) or {} for m in [data.get("marker")] + list(data.get("also") or []) if m]
        if any(m and not forms.is_core(m) for m in took):   # a new matter: its reload will be continued again
            sess.pop("reload_went", None)
        # an insertion mid-turn (watchdog, --now) or a notice without a marker is the same turn: it does not remove
        # the owner mark; a message that was not inserted starts a new chain (as turn_root below)
        sess["turn_owner"] = any(m.get("from_owner") for m in took) or bool(not fresh and sess.get("turn_owner"))
        # a turn on another hub's answer to a request this session wrote in a turn of the owner's (busstate.owner_turn):
        # its result is an answer to him, as an executor's to his task (owner decision 18.11: "Answered you"); words of
        # another hub, not his — turn_owner, turn_his and the owner-word gates stay as they are
        if any((m.get("hubbus") or {}).get("in_owner_turn") for m in took) or (not fresh and sess.get("turn_bus_owner")):
            sess["turn_bus_owner"] = True
        else:
            sess.pop("turn_bus_owner", None)   # no key on ordinary turns: the state stays as it was
        # the turn is on the owner's own words: his message, his answer to a card, words passed on (`--for`); a notice
        # inserted mid-turn does not take it away (_merged_into)
        sess["turn_his"] = reducer._his_words(took) or bool(not fresh and sess.get("turn_his"))
        # the card the owner answered in their own words in what this turn took: no new card until its result
        worded = [m["worded"] for m in took if m.get("worded")]
        if worded:
            sess["turn_worded"] = worded[-1]
        elif fresh:
            sess.pop("turn_worded", None)
        # a turn only on the core's notes about another session's hand-in (lessons): its result is not one for the
        # owner (turn.result); anything else taken in, an insertion mid-turn too, makes it an ordinary turn. A new turn
        # without a marker (Claude Code woke it: a background job of some earlier turn ended) is ordinary: its result may
        # be the owner's. The owner's "Send now" of the "FYI" (_fyi_now) is about no task, but its result is his: he asked
        if took and all(m and delegations._service(m) and not m.get("fyi_now") for m in took) \
                and (fresh or sess.get("turn_service")):
            sess["turn_service"] = True
        elif took or fresh:
            sess.pop("turn_service", None)   # no key on ordinary turns: the state (and a snapshot of it) stays as it was
        if data.get("marker") or data.get("also"):   # a turn without a marker (background ended): the addressee of the previous turn
            sess["owner_chain"] = sess["turn_owner"] or bool(sess.get("turn_bus_owner"))
        if free:
            _turn_begins(st, sess)   # eyes badges count from the last start of a turn
            sess.pop("recap", None)   # the watchdog's "what it is working on" line is about the previous turn; no new one yet
            if sess.get("gateway"):   # turn start: did the account change during the turn (turn.result); Stop will change since
                sess["turn_at"] = ev["ts"]
        if fresh:
            # which turn is running: whether the gist (session.gist) and the result to the owner (out_turn) come from one
            sess["turn_seq"] = ev["seq"]
            sess.pop("mail_read", None)
            sess.pop("mail_sent", None)
            sess["turn_ts"] = ev["ts"]   # what closed before it the session could know (_tail_named); since moves with a form
            sess.pop("turn_echo", None)   # what the liaison's previous turn sent and passed on (busstate.echo_of)
        _root(st, data, sess, took, marker_msg, fresh)
        # a turn without a mark: Claude Code woke the session itself (background ended): the same chain as the previous turn
        # the conversation is already on disk: Claude Code (stream-json) writes it on input, before the model replies
        sess["has_history"] = True
        # A reply arriving earlier must not hide the work preceding it from
        # the end-of-turn recap or reflection checks.
        if fresh or not (notices.coordination(st) and marker_msg.get("coord_turn") == sess.get("turn_seq")
                         and marker_msg.get("auto_insert")):
            sess["turn_tools"] = 0
        # Claude Code wakes the session when its background command or agent finished (task-notification): no longer in background
        # Only such a turn counts: a task number quoted in a human's words removes nothing. The hook names the tasks whose
        # notice carries a status (notice.ended): a monitor's event has none and the monitor keeps running (11.11: an
        # executor watching its runs fell asleep); a turn from an older hook — every id in the head, as before
        for tid in reducer._ended_ids(data):
            if job := sess.setdefault("background", {}).pop(tid, None):
                reducer._bg_gone(sess, [tid], ts, {tid: job})
    if kind == "turn.started" and data.get("marker"):
        # a turn with an mN mark is a fact of delivery of mN to this session, in whatever state the queue held it. Only
        # its own: another message's mark in the turn text (a background notification, an insertion) does not count as
        # delivery, otherwise the turn took the message away from its addressee (analysis 04.10)
        msg = st["messages"].get(data["marker"])
        late = msg and msg["state"] == "failed"
        if reducer._awaits_turn(msg, name):
            reducer._msg_move(msg, "_delivered", ts)
            msg["delivered_at"] = ts
            if late:
                msg.pop("reason", None)   # "not confirmed" no longer applies to it
    if kind == "turn.started" and data.get("marker"):
        sess.pop("stdin_unread", None)   # Claude Code took what its stdin held (_batch)
    if kind == "turn.started" and sess.get("inserted_unread"):
        read = {data.get("marker"), *(data.get("also") or [])}
        for mid in tuple(read):
            read.update((st["messages"].get(mid) or {}).get("fyi_rows") or ())
        sess["inserted_unread"] = [m for m in sess["inserted_unread"] if m not in read]
        if not sess["inserted_unread"]:
            del sess["inserted_unread"]
    if kind == "turn.started":
        _mark_delivered(st, data, name, ts, sess, fresh, ev)
        if ev.get("src") == "host" and st.get("usage_detail_seq"):
            from core import usage
            usage.record_input(st, sess, data, fresh)
        _start_attempt(st, sess, name, data, marker_msg, ev)


def _stopped_or_exited(st, ev, data, kind, ts, sess, current):
    """turn.stopped: what the turn said is shown; session.exited: the process left with its turn and background."""
    from core import reducer
    if kind == "turn.stopped" and sess:
        reducer._owed_shown(sess, ts)   # its Stop comes before its result, and the next message may be typed between them
    if kind == "session.exited":
        sess.pop("compacting", None)
        parking.mcp_up(sess)
        refusals.exited(sess)   # the raise that carried the cut died before its start: no second cut (core/refusals.py)
        reducer._owed_shown(sess, ts)   # a turn cut with the process has no result: what it said is all the owner sees
        bg = [t.get("title") or t.get("id") for t in (sess.get("background") or {}).values()]
        if current in ("busy", "dialog") or bg:
            # the turn or background work was cut with the process: after the launch, tell it to continue (02.10,
            # restart --now: a free session with an agent in the background stayed silent)
            sess["cut_turn"] = {"ts": ts, "background": bg, **({"crash": True} if data.get("crash") else {})}
            if reducer.service_facts(st):
                sess["watch_stop"] = {"seq": ev["seq"], "ts": ts}
        reducer._bg_gone(sess, sess.get("background") or {}, ts)
        sess["background"] = {}  # the process left, and so did its background commands and agents
        if current in chain.BUSY:   # the turn is cut: a continuation turn after the launch decides (a flag on the
            # session: the cut record is overwritten by both a second cut and a restart for tools); the continuation is
            # of the same matter, as after a limit
            sess["resume_due"] = reducer._continues(st, reducer._head(sess), sess.get("delegation")) or True
            _cut(st, sess)


def _acknowledge_wait(st, msg):
    if notices.decisions(st) and st.get("decision_waits"):
        taskmail.received(st, msg)
    if msg.get("run_attempt") and notices.dependencies(st):
        hubrun.refresh(st, msg)
        msg.setdefault("read_seq", st["seq"])
    if notices.actions(st) and notices.tracks_read(st, msg):
        msg.setdefault("read_seq", st["seq"])


def _remember_reaction(st, sess, msg, cut, word, reducer):
    own = st.get("owner_badges") or {}
    eyes = sess.setdefault("eyes", [])
    for mid in cut + ([msg["id"]] if word else []):
        if mid not in own and not (st["messages"].get(mid) or {}).get("reacted"):   # the owner's badge is his
            reducer._badge(st, mid, reducer.REACT_SEEN)
            eyes.append(mid)
    for old in eyes[:-reducer.EYES_KEEP]:   # the result never came
        reducer._badge(st, old, None)
    return eyes


def _bind_card_stamp(st, sess, msg):
    if notices.coordination(st) and msg.get("sent_in") and msg.get("sender"):
        sess.setdefault("mail_read", {})[msg["sender"]] = msg["id"]
    # The host accepted a write. Only this read of that input makes its
    # record version a baseline, never a timer, failed write or stale marker.
    stamp = msg.pop("card_sent", None)
    if stamp and notices.guarded(st):
        stamp = dict(stamp)
        for mid, version in stamp.pop("guards", {}).items():
            q = st["messages"].get(mid) or {}
            if mid == msg["id"] and q.get("session") == sess["name"] and q.get("guard_required"):
                q["decision_view"] = dict(version, read=q.get("read_seq"))
        stamp = stamp.get("selection", stamp)
    return stamp


def _acknowledge_riders(st, sess, msg):
    if notices.actions(st):
        for mid in msg.get("fyi_rows") or ():
            rider = st["messages"].get(mid) or {}
            if rider.get("session") == sess["name"] and rider.get("sender"):
                rider.setdefault("read_seq", st["seq"])


def _stamp_current(st, sess, msg, stamp):
    return (stamp and notices.updates(st) and stamp.get("mid") == msg["id"] and stamp.get("by") == sess["name"] \
            and (not notices.actions(st) or (stamp.get("start") == st["started_seq"]
                                            and stamp.get("epoch") == sess.get("card_epoch"))))


def _confirm_card(st, stamp, d, taskrec):
    if notices.guarded(st) and stamp.get("preview"):
        d["card_preview"] = stamp
    else:
        taskrec.acknowledge(d, stamp)


def _take(st, sess, msg):
    """A turn took a message: the eyes badge on the owner's word, the result of this turn will decide the badge
    (_settle). Each one once (the mark of an already taken message in the next turn is not a new take). The
    continuation of a cut turn (a core message, sess.resume) returns to the turn what the cut turn had taken
    (cut_eyes), by whatever path it was taken (its own turn, an insertion, in also). A badge set or removed by the owner
    himself is left alone by the core; tmux sends no results, so there is no badge. True means the owner's word was taken."""
    from core import reducer
    passive.taken(st, sess, msg)
    _acknowledge_wait(st, msg)
    _acknowledge_riders(st, sess, msg)
    stamp = _bind_card_stamp(st, sess, msg)
    if _stamp_current(st, sess, msg, stamp):
        d = st["delegations"].get(msg.get("task") or msg.get("sent_for")) or {}
        if d.get("id") == stamp.get("id") and d.get("by") == sess["name"]:
            if notices.actions(st) and (not notices.decisions(st) or stamp.get("attempt_seq") == d.get("attempt_seq")):
                from core import taskrec
                _confirm_card(st, stamp, d, taskrec)
            elif not notices.actions(st):
                d["card_read"] = stamp
    cut = []
    if msg["id"] == sess.get("resume"):
        del sess["resume"]
        cut = sess.pop("cut_eyes", None) or []
    word = bool(msg.get("from_owner")) and not msg.get("turn_took")
    if word:
        msg["turn_took"] = True
    if st.get("host") != "tmux":
        eyes = _remember_reaction(st, sess, msg, cut, word, reducer)
        del eyes[:-reducer.EYES_KEEP]
    return word


def _turn_begins(st, sess):
    """A new turn (the session was not mid-turn): eyes badges are for what was taken from this start; whatever the
    previous turn left unresolved (it had no result) gets no badge. What a cut turn had taken (cut_eyes) waits for the
    continuation while it is on its way: the cut is not yet picked up (cut_turn), or the continuation is not taken, not
    removed and has not gone to another session (resume); otherwise it will not come (a limit, but the session was
    raised on the same account), so forget it."""
    from core import reducer
    sess.pop("turn_asks", None)
    sess.pop("turn_said", None)
    resume = st["messages"].get(sess.get("resume") or "")
    if not sess.get("cut_turn") and (not resume or resume["state"] == "failed" or resume["session"] != sess["name"]):
        sess.pop("cut_eyes", None)
        sess.pop("resume", None)
    for mid in sess.pop("eyes", None) or []:
        reducer._badge(st, mid, None)


def _cut(st, sess):
    """A turn was cut (a limit, the process left mid-turn): no badge; what was taken waits for a continuation turn
    (cut_eyes), and taking the core's continuation message returns the eyes badge to it (_take)."""
    from core import reducer
    sess.pop("bg_also", None)   # a task whose background ended in the cut turn is not the continuation's (delegations)
    eyes = sess.pop("eyes", None) or []
    for mid in eyes:
        reducer._badge(st, mid, None)
    if eyes:
        sess["cut_eyes"] = (sess.get("cut_eyes") or []) + eyes
