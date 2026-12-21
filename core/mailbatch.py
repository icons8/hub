"""Fold queued mail, follow-ups and background outcomes into a single addressed input."""
import datetime
from core import chain, coretext, delegations, engines, guards, hubrun, liaison, forms, notices, parking
from core.coretext import T
from core.machines import SESSION, SLEEP, refusal
from core.tools import Rejected
from core import taskmail


def _release_carriers(st, msg, mine, reducer, release):
    if notices.fyi_delivery(st) and not msg.get("command") and not msg.get("fyi_auto"):
        for other in mine:
            if other["state"] == "queued" and other.get("fyi_auto"):
                reducer._supersede(other, msg["since"])
                release.add(other["id"])


def _waiting_notes(msg, mine, reducer):
    riders = sorted((m for m in mine if m["state"] == "aside"
                     and not m.get("with") and (not msg.get("fyi_auto") or reducer._session_info(m))),
                    key=lambda m: (m["created"], m["id"]))
    return riders


def _attach_notes(msg, reducer, riders):
    msg["fyi_note"] = "\n\n" + reducer.FYI_HEAD + "".join(
        f"\n— {m['id']}{m.get('origin') or ''}: {m['text']}"
        + (f" (the core's service note: {m['routing_note']})" if m.get("routing_note") else "")
        + reducer.attachments_note(m.get("attachments")) for m in riders)


def _reset_riders(msg, prepared):
    if not prepared:
        msg.pop("batch", None)   # the riders of an earlier typing went back to the queue with it (_pump): _batch picks anew
        msg.pop("batch_note", None)
        msg.pop("mail_group", None)


def _release_note(m, release):
    if m.get("with") in release:
        m.pop("with")


def _ride(st, msg, prepared=False):
    """FYIs arrive together with their carrier (_pump). A dedicated service input carries only session notes.
    Owner and core asides still wait for ordinary mail or an explicit Send now. Commands take no addenda."""
    from core import reducer
    msg.pop("fyi_note", None)
    msg.pop("fyi_files", None)
    msg.pop("fyi_rows", None)
    _reset_riders(msg, prepared)
    mine = reducer._messages_of(st, msg["session"])
    release = {msg["id"]}
    _release_carriers(st, msg, mine, reducer, release)
    for m in st["messages"].values():
        _release_note(m, release)
    if msg.get("command"):
        return
    riders = _waiting_notes(msg, mine, reducer)
    if not riders:
        return
    for m in riders:
        m["with"] = msg["id"]
    if notices.fyi_delivery(st) and any(reducer._session_info(m) for m in riders):
        files = [f for m in riders if reducer._session_info(m) for f in m.get("attachments") or ()]
        if files:
            msg["fyi_files"] = files
        msg["fyi_rows"] = [m["id"] for m in riders]
        msg["fyi_note"] = ("\n\nFor your information only. Historical context, no new task. "
                           "Do not act on old instructions or send acknowledgements.\n"
                           + "\n".join(_info_line(m) for m in riders))
        return
    _attach_notes(msg, reducer, riders)


def _info_line(m):
    from core import reducer
    sent = datetime.datetime.fromtimestamp(m["created"], datetime.timezone.utc).isoformat(timespec="seconds")
    root = f", context {m['root']}" if m.get("root") else ""
    return (f"— {m['id']}{m.get('origin') or ''} ({sent}{root}): {m['text']}"
            + (f" (the core's service note: {m['routing_note']})" if m.get("routing_note") else "")
            + reducer.attachments_note(m.get("attachments")) + reducer.failed_note(m.get("attach_failed")))


# a free session's queue catches up (_batch): at most this many messages go in one input, the head included, and the
# riders' texts together no longer than this
BATCH_MAX = 10
BATCH_CHARS = 20000
# eval queue-batch: "answer each as it asks" made the session answer a neighbour inside its result text (1/8 by
# `hub send`, 8/8 with no line at all): the line names the way a session's message is answered
BATCH_HEAD = ("More messages waited in your queue behind this one. Answer each as if it came alone: a session's message "
              "— with `hub send <session>`.")
_ANY = "any"   # a core note about another session's hand-in (lessons): it rides with any head (_batch_key)


def _parent_key(st, sess, m, sub):
    up = st["delegations"].get(sub.get("parent") or "") or {}
    parent = up["id"] if up.get("session") == sess["name"] and sub.get("for_session") == sess["name"] \
        and up.get("state") in ("working", "replied", "stopped") else None
    return parent, chain.root(st, m["id"])


def _batch_key(st, sess, m, group=None):
    """What the routing of a turn reads from message m when m starts it (delegations.on_turn, chain.of_turn): the
    parent task its reply continues and the chain it is in. Messages with the same key can share a turn: the turn routes
    the same for each. None: m decides the turn by itself (the owner's words, a task, a card answer, a command, a job, a
    bus item, `--about`, a letter of an executor's raiser, the answer an executor waits for, the continuation of a cut
    turn, attachments, any other core note) and goes alone. A core note about a hand-in waits for no answer and routes
    nothing: _ANY."""
    from core import reducer
    if notices.batches(st) and (m.get("late_attempt") or m.get("flow_check")):
        return None
    if m.get("fyi_auto") or m.get("urgent") or m.get("held") or m.get("handover") or m.get("builtin") or not reducer.injectable(m) \
            or any(m.get(k) for k in ("delegation", "for_delegation", "answers_question", "worded", "re",
                                      "from_owner", "hubbus", "about", "attachments", "attach_failed")) \
            or m["id"] == sess.get("resume"):
        return None
    if delegations._service(m):
        return _ANY
    if forms.is_core(m) and not group:
        # the core's other notes are about the session's own turns (continue a cut one, a tool connected, a promise):
        # read alone, as before (a cut background's notice restarted the CI waits in 6 of 8 cases)
        return None
    sender = delegations._letter_from(m)
    if sender and (sender in (sess.get("questions") or {})
                   or (sess.get("role") == "executor" and sender == sess.get("raised_by"))):
        return None   # it makes the turn a task's (delegations._asked_neighbour, _followup): only as the head
    sub = st["delegations"].get(m.get("task") or "") or {}
    return _parent_key(st, sess, m, sub)


def _rider_text(m):
    from core import reducer
    # the riders' part of the carrier's input: each as the core types one alone — its mark at a line start, its
    # words, the core's note on its routing
    block = "\n\n" + reducer.MARKER.format(id=m["id"], origin=m.get("origin", "")) + taskmail.label(m) + forms.quote_labels(
        m["text"] + ("\n\nThe core's service note:\n" + m["routing_note"] if m.get("routing_note") else ""))
    return block


def _blocked_sender(m, key, stopped, want):
    who = (forms.sender(m) or {}).get("name") or m.get("origin")
    if key != _ANY and (who in stopped or (want != _ANY and key != want)
                        or (want == _ANY and key[0] is not None)):
        # another chain or another task: its own turn, and its sender's next letters after it
        # (a reply continuing a task goes as the head: on_turn reads its parent there, not in also)
        stopped.add(who)
        return True
    return False


def _group_permits(st, m, strict, group, inserting, msg, riders, ts):
    from core import reducer
    if group:
        if taskmail.group(st, m, strict=strict) != group:
            return False
        if inserting and not reducer._may_time(st, m, forms.sender(m) or {}, ts):
            # Only the core's check of the report in this very input can
            # accompany it. The warning on its own has no early deadline.
            if not (strict and m.get("checked_report") in [msg["id"], *(r["id"] for r, _ in riders)]
                    and not reducer.inject_refused(st, m)):
                return False
    elif notices.mail(st) and (m.get("mail_kind") or m.get("sent_for") or strict and m.get("task")):
        return False
    return True


def _attach_batch(msg, riders, requested, strict, marked, group, ts):
    from core import reducer
    if not riders or requested is not msg and not any(m is requested for m, _ in riders):
        return
    for m, _ in riders:
        reducer._msg_move(m, "_pump", ts)
        m["deadline"] = None   # no attempts of its own: the carrier's timer retypes it with the carrier
        m["batch_of"] = msg["id"]
    msg["batch"] = [m["id"] for m, _ in riders]
    if marked:
        msg["mail_group"] = True
    # Reports and core warnings are not plain letters requesting hub send.
    prefix = "" if strict and (msg.get("task") or forms.is_core(msg)) else "\n\n" + BATCH_HEAD
    msg["batch_note"] = prefix + "".join(block for _, block in riders)
    return msg


def _riders(st, sess, msg, queued, group, want, strict, inserting, ts):
    riders, size, stopped = [], 0, set()
    for m in queued:
        if m is msg:
            continue
        if len(riders) + 1 >= BATCH_MAX:
            break
        key = _batch_key(st, sess, m, group)
        if key is None:
            break   # the owner's words, a task…: what comes after it may be about it, so it waits behind it
        if not _group_permits(st, m, strict, group, inserting, msg, riders, ts):
            break
        if _blocked_sender(m, key, stopped, want):
            continue
        block = _rider_text(m)
        size += len(block)
        if size > BATCH_CHARS:
            break
        if want == _ANY and key != _ANY:
            want = key
        riders.append((m, block))
    return riders


def _batch(st, sess, msg, queued, ts, inserting=False):
    """A free session takes more than the oldest message when more wait (a colleague's hub: letters came at the rate
    of turns, one per turn kept 226 queued, the oldest 25 h): those whose routing is the head's ride in its input, each
    with its own mark at a line start. The hook reports them (`also`) and the turn takes them as one it read together
    with the head (Claude Code glues stdin lines the same way): delivered at its start, each asker that waits gets its
    result (delegations.on_turn). In the queue's order; a sender whose message cannot ride sends none past it (the
    order of a conversation holds). The hub and the liaison read one at a time, as before: their turns route by more
    than the head. Riders are typed with no attempts of their own: they follow the carrier (_pump).
    None while the session's stdin may still hold a line it has not read (stdin_unread: an insertion the ended turn did
    not take, a typed line given up or put back mid-turn): Claude Code would start the next turn on that line and glue
    the head to it, and a head read along is no turn's head (delegations.on_turn), so its riders' askers would wait for
    nothing (review 07.12). The head goes alone, as before the batch; the next marked turn ends the wait. The core
    cannot tell an insertion read inside the turn from one still unread, so a turn with an insertion costs one batch."""
    from core import reducer
    strict = notices.batches(st) and _run_engine(st, sess) == engines.CODEX
    group = taskmail.group(st, msg, strict=strict) if notices.mail(st) else None
    marked = group and _run_engine(st, sess) == engines.CODEX
    if notices.mail(st) and not group and (msg.get("mail_kind") or msg.get("sent_for") or strict and msg.get("task")):
        return   # a missing root or a changed attempt is not evidence that these letters belong together
    if msg.get("command") or ((sess.get("kind") == "hub" or inserting) and not marked) or liaison.is_liaison(st, sess["name"]) \
            or sess.get("stdin_unread"):
        return
    queued = sorted((m for m in queued if m["state"] == "queued"), key=reducer.queue_key)
    requested = msg
    if strict and inserting:
        # A push may name a later row. Only switch heads if the entire prefix,
        # including the pushed row, fits and can enter this turn right now.
        if not queued or taskmail.group(st, queued[0]) != group or not reducer._may_time(
                st, queued[0], forms.sender(queued[0]) or {}, ts):
            return
        msg = queued[0]
    want = _batch_key(st, sess, msg, group)
    if want is None:
        return
    riders = _riders(st, sess, msg, queued, group, want, strict, inserting, ts)
    return _attach_batch(msg, riders, requested, strict, marked, group, ts)


def _acknowledge_batch(st, data, carrier):
    if not set(carrier["batch"]).issubset(data.get("also") or ()):
        carrier.pop("card_sent", None)
    elif notices.batches(st) and carrier.get("card_sent"):
        # _msg_move clears batch_of before _take. Route each version
        # while the original association and every label are still known.
        if notices.guarded(st):
            for key, version in carrier["card_sent"].get("guards", {}).items():
                rider = st["messages"].get(key) or {}
                if key in carrier["batch"] and rider.get("batch_of") == carrier["id"]:
                    rider["card_sent"] = {"guards": {key: version}}
        mid = carrier["card_sent"].get("mid")
        if mid in carrier["batch"] and (st["messages"].get(mid) or {}).get("batch_of") == carrier["id"]:
            st["messages"][mid]["card_sent"] = carrier.pop("card_sent")
    return data


def _release_unread(st, name, data, ts, carrier, reducer):
    if carrier.get("session") == name and carrier.get("batch_of") and notices.batches(st):
        # A reshaped input may retain a rider's label but lose the head.
        # Do not retry the whole string or give an insertion its own turn.
        head = st["messages"].get(carrier["batch_of"]) or {}
        if head.get("mail_group") and head["state"] == "typing":
            if head.get("injected"):
                carrier.update(injected=True, auto_insert=True)
            if head["id"] not in (data.get("also") or ()):
                reducer._msg_move(head, "_requeue", ts)


def _with_riders(st, name, data, ts):
    """A turn on a batch's carrier took its riders too: they were in the same input line. The hook names them (`also`);
    one it did not (a prompt it got reshaped) is added here, so the turn takes, badges and answers it as the others."""
    from core import reducer
    carrier = st["messages"].get(data["marker"]) or {}
    _release_unread(st, name, data, ts, carrier, reducer)
    if carrier.get("session") != name or not carrier.get("batch"):
        return data
    if carrier.get("mail_group") and notices.mail(st):
        return _acknowledge_batch(st, data, carrier)
    also = list(data.get("also") or [])
    more = [mid for mid in carrier["batch"] if mid not in also and mid != data["marker"]
            and (st["messages"].get(mid) or {}).get("batch_of") == carrier["id"]]
    return {**data, "also": also + more} if more else data


INJECT_BY_WATCH = T("core.reducer.inject_by_watch", "an insertion mid-turn is decided by the watchdog, not by a session")
INJECT_BY_OUTSIDER = T("core.reducer.inject_by_outsider",
                       "an insertion mid-turn is decided by the watchdog or the owner, not by a module or a plugin: the "
                       "message waits in the queue")
WEIGHED_BY_OUTSIDER = T("core.reducer.weighed_by_outsider",
                        "the urgency of a message is estimated by the watchdog, not by a module or a plugin")
RUSH_RIGHT = "message.rush"   # the Module API right of a module that sends urgent messages (core/daemon checks it)
RUSH_BY_HUB = T("core.reducer.rush_by_hub",
                "urgent, bypassing the queue (--now), is decided by the hub: send without --now or ask the hub (hub send hub "
                "\"…\")")
CANCEL_BY_OWNER = T("core.reducer.cancel_by_owner", "only the owner removes from the queue")
CANCEL_RIDING = T("core.reducer.cancel_riding", "already being sent to the session together with {id}")
CANCEL_NOT_REMOVABLE = T("core.reducer.cancel_not_removable",
                         "a task, a handover — cannot be removed this way, it would come back by itself")


def _inject(st, ev, data, actions):
    """The watchdog (Haiku) decided that this message to a busy session is needed now, not after the turn (01.10), or the
    owner pushed it through himself (the page, a module handle on his request)."""
    from core import reducer
    if data.get("channel") == "session":
        raise Rejected(INJECT_BY_WATCH)
    msg = st["messages"].get(ev.get("entity"))
    why = reducer.inject_refused(st, msg)
    if not reducer.by_watch_or_owner(data):   # its own seen_at does not make it a stale watchdog fact
        raise Rejected(why or INJECT_BY_OUTSIDER)
    if why:
        sess = st["sessions"].get((msg or {}).get("session") or "") or {}
        if msg and reducer.overtaken(data, {reducer.NOT_QUEUED: msg.get("since"), reducer.NOT_IN_TURN: sess.get("since")}.get(why)):
            return   # the message was already delivered or the turn ended while the watchdog weighed urgency
        raise Rejected(why)
    _insert(st, msg, ev["ts"], actions)


def _remember_inserted(st, msg, ts, confirm, together, prepared, strict, recipient):
    if not (confirm and msg.get("hub_run")):
        _ride(st, msg, prepared)
    if prepared or (together and notices.mail(st) and not strict):
        if not prepared:
            _batch(st, recipient, msg, together, ts, inserting=True)
        if msg.get("mail_group"):
            # An earlier core can settle a batch on host.done alone. Its
            # recovery list must still name every unread input after rollback.
            unread = recipient.setdefault("run_unread", [])
            for mid in msg["batch"]:
                st["messages"][mid]["coord_turn"] = msg["coord_turn"]
                if mid not in unread:
                    unread.append(mid)


def _begin_insertion(msg, ts, confirm, reducer):
    reducer._msg_move(msg, "_pump" if confirm else "_inject", ts)


def _insert(st, msg, ts, actions, confirm=False, together=None):
    from core import reducer
    recipient = st["sessions"][msg["session"]]
    prepared = None
    strict = notices.batches(st) and _run_engine(st, recipient) == engines.CODEX
    if strict and taskmail.group(st, msg):
        queued = together or reducer._messages_of(st, msg["session"])
        prepared = _batch(st, recipient, msg, queued, ts, inserting=True)
        msg, confirm = prepared or msg, True
        msg["coord_turn"] = recipient["turn_seq"]
    _begin_insertion(msg, ts, confirm, reducer)
    msg["injected"] = True
    if confirm and (msg.get("hub_run") or msg.get("fyi_auto") or
                    (msg.get("coord_turn") and notices.coordination(st))):
        sess = st["sessions"][msg["session"]]
        # Codex reports every input. Claude can consume it without a hook:
        # once the host confirms the write, replaying it on exit would duplicate it.
        if _run_engine(st, sess) == engines.CODEX:
            unread = sess.setdefault("run_unread", [])
            if not notices.mail(st) or msg["id"] not in unread:
                unread.append(msg["id"])
    _remember_inserted(st, msg, ts, confirm, together, prepared, strict, recipient)
    if confirm:
        msg["auto_insert"] = True
    else:
        msg["delivered_at"] = ts
        reducer._unread(st, msg)
    reducer._typed(msg, ts, actions, note=MID_TURN)


MID_TURN = "(came in the middle of your turn — take it into account now) "

FYI_NOW = T("core.msg.fyi_now", "The owner sent you now what waited for you \"for your information\".")
FYI_NOW_NONE = T("core.reducer.fyi_now_none", "nothing waits \"for information\" at this session")
FYI_NOW_ASLEEP = T("core.reducer.fyi_now_asleep",
                   "{name} sleeps on purpose (handed in or stopped): what waits for it comes when it is woken")


def _queue_fyi(st, ev, actions, queued, sess, reducer):
    if queued and sess["state"] != "busy":
        # a message already waits for a session that is not in a turn: the rows ride with it, a note would come empty
        if sess["state"] in SLEEP:
            reducer._wake_up(st, sess, ev["ts"])
        return
    msg = reducer.new_message(st, f"m{ev['seq']}", sess["name"], FYI_NOW, ev["ts"], origin=forms.ORIGIN_CORE, fyi_now=True)
    if reducer.inject_refused(st, msg) is None and "dark" not in st:   # in a dark wake the turn hangs on the network: the queue
        reducer._msg_move(msg, "_inject", ev["ts"])
        msg["injected"], msg["delivered_at"] = True, ev["ts"]
        _ride(st, msg)
        reducer._unread(st, msg)
        reducer._typed(msg, ev["ts"], actions, note=MID_TURN)


def _fyi_now(st, ev, data, actions):
    """The owner gives a session everything that waits at it "for your information" at once (the page's "Send now" on
    the "FYI" rows; owner decision 2026-12-13, "both: it wakes, and a button"): they ride (_ride) with one core note
    that goes as any message does — wakes a sleeping session, starts a turn of a free one, and is inserted into the
    turn of a busy one, as the page's "Send now" of the queue (_inject). Only the owner himself: the page, his terminal,
    his Telegram — not a session, a module or a plugin (guards.from_owner_strict). The note is about no task of the
    session (delegations._service): a turn on it does not answer one. One that sleeps on purpose (handed in, stopped:
    retired) is not woken by it — the owner wakes it himself."""
    from core import reducer
    why = guards.from_owner_strict(st, data)
    if why:
        raise Rejected(why)
    sess = st["sessions"].get(ev.get("entity") or "")
    if not sess or sess["state"] in ("closed", "failed", "removed"):
        raise Rejected(refusal(SESSION, sess["state"] if sess else "absent", ev["type"], ev.get("entity")))
    if sess["state"] == "retired" or sess.get("stopped"):
        raise Rejected(FYI_NOW_ASLEEP.format(name=sess["name"]))
    aside = [m for m in st["messages"].values() if m["state"] == "aside" and m["session"] == sess["name"]]
    if not aside:
        raise Rejected(FYI_NOW_NONE)
    for m in aside:   # given to a carrier that went back to the queue (its typing gave up): not on their way, go now
        if m.get("with") and (st["messages"].get(m["with"]) or {}).get("state") != "typing":
            m.pop("with")
    queued = [m for m in st["messages"].values() if m["state"] == "queued" and m["session"] == sess["name"]
              and not m.get("held")]
    if all(m.get("with") for m in aside) or any(m.get("fyi_now") for m in queued):
        return   # pressed again while they are on their way (typed with a carrier, or its note waits for the session)
    for m in queued:
        if m.get("fyi_auto"):
            reducer._supersede(m, ev["ts"])   # the explicit request carries *all* rows, including passive ones
    queued = [m for m in queued if m["state"] == "queued"]
    return _queue_fyi(st, ev, actions, queued, sess, reducer)


def _run_into_turn(st, msg, run, ts, actions):
    """The outcome of a `hub run` goes into the Codex turn that started the run while that turn still goes, as the
    watchdog's insertion does. Queued, it waited for the end of the turn: a Codex turn runs for hours and the session
    reads its run's log itself, so the outcomes then took a turn each to say "already taken into account" (journal
    06-13.12: one session 137 such turns, median wait 66 min; another 26 outcomes in the queue on the owner's screen).
    Only when it changes nothing of how the turn routes once Codex reports reading it (turn.started recomputes the
    turn's chain from its marker): the same turn (turn_seq) and task as at the run's start, the chain the outcome
    resolves to (chain.of_turn: `re` before `root`) is the turn's, the turn is no schedule firing's or hand-in note's
    (turn_sched, turn_service: the outcome would clear them), and no other insertion is still unread (its report may
    move the chain before the outcome's; an FYI that rode with one is never reported and routes nothing). Not the hub or the liaison, not a hand-in, not while /compact runs or in a
    dark wake, and nothing rides with it (an FYI waits for a carrier of its own). Otherwise the queue, as before. Until
    Codex reports reading it (and no longer than to the next turn's start) it is in the session's run_unread: reading
    it then keeps the turn's marker (turn.started), and if the process or its thread goes first it comes back to the
    queue (_run_outcomes_back). With the fork's confirmed delivery, a coordinator and Claude Code also take
    outcomes that meet the same turn, task and routing checks."""
    from core import reducer
    if msg["attempt"] or not _can_insert_run(st, msg, run, ts):
        return
    if st.get("notice_delivery"):
        _insert(st, msg, ts, actions, confirm=True)
        return
    reducer._msg_move(msg, "_inject", ts)
    msg["injected"], msg["delivered_at"] = True, ts
    reducer._unread(st, msg)
    st["sessions"][msg["session"]].setdefault("run_unread", []).append(msg["id"])
    reducer._typed(msg, ts, actions, note=MID_TURN)


def _run_engine(st, sess):
    """The process now, not a pending switch's."""
    from core import reducer
    return (sess.get("engine_switch") or {}).get("from") or reducer._engine(st, sess)


def _other_input(st, m, sess):
    return (m not in (sess.get("run_unread") or ()) and not (st["messages"].get(m) or {}).get("fyi")
            and not ((st["messages"].get(m) or {}).get("hub_run") and st["messages"][m].get("auto_insert")))


def _eligible_run(st, msg, run, ts, sess, reducer):
    if liaison.is_liaison(st, sess.get("name")) \
            or not run.get("turn") or sess.get("turn_seq") != run["turn"] or run.get("task") != sess.get("delegation") \
            or reducer.inject_refused(st, msg) or chain.of_turn(st, msg["id"]) != sess.get("turn_root") \
            or sess.get("turn_sched") or sess.get("turn_service") \
            or any(_other_input(st, m, sess)
                   for m in sess.get("inserted_unread") or ()) \
            or sess.get("closing", "none") != "none" or parking.compacting(sess, ts) or "dark" in st:
        return False
    return True


def _run_recipient(st, msg):
    sess = st["sessions"].get(msg["session"]) or {}
    return sess


def _can_insert_run(st, msg, run, ts):
    """Same gate for completion, the end of compaction and a retry by the inbox timer."""
    from core import reducer
    sess = _run_recipient(st, msg)
    if not notices.run_delivery(st) or run["session"] != msg["session"] or msg.get("handover") \
            or (run.get("turn") or 0) <= st.get("started_seq", 0):
        return False
    if st.get("notice_delivery") and (not notices.in_turn(st, sess, msg) or any(
            m.get("injected") and not m.get("hub_run") and m["state"] == "typing"
            for m in reducer._messages_of(st, msg["session"]))):
        return False
    if not notices.followups(st) and (_run_engine(st, sess) != engines.CODEX or sess.get("kind") == "hub"):
        return False
    return _eligible_run(st, msg, run, ts, sess, reducer)


STOPPED_RUNS = T("core.msg.stopped_runs",
                 "(This was for executor {name} — it was stopped.) The outcomes of its hub run that waited for it in the "
                 "queue, for your information (the last lines of each are in its log):")
STOPPED_RUNS_MORE = T("core.msg.stopped_runs_more", "and earlier: {runs}")
# the note's list: the latest outcomes in full that fit, then the earlier ones by their run, as many as fit again
STOPPED_RUNS_CHARS = 4000


def _stopped_runs(st, ev, name, up, held):
    """The outcomes of `hub run` that waited in the queue of an executor that was stopped go to whoever raised it as one
    note "for your information": it starts no turn and wakes nothing, it rides with the raiser's next message (_ride).
    Each was a message of its own, and the raiser took a turn on each to say "a late notice, nothing to do" (journal
    14.12: 180 outcomes of one executor, a turn each). The note lists the phrase that opens each outcome as one line
    (which run, how it ended, its log): the latest that fit, in the order they ended, and the earlier ones by their run while they fit
    too. The outcomes themselves stay in the record as not delivered, naming the note, until the state prunes them as
    any message."""
    from core import reducer
    held = sorted(held, key=lambda m: (m["created"], m["id"]))
    lines, size = [], 0
    for m in reversed(held):
        text = coretext.restore(m["text"], m.get("l10n"))
        # up to the end of its hubrun.ENDED phrase (a launch error in it may hold a line break; an earlier core's
        # forwarding put a head before it), as one line of the list; without its mark — the first line
        end = next((a + n for a, n, key, _ in getattr(text, "spans", ()) if key == hubrun.ENDED.key),
                   (str(text) + "\n").index("\n"))
        line = coretext.cut(text, end)
        line = coretext.restore(str(line).replace("\n", " "), coretext.marks(line))   # same length: the marks hold
        if lines and size + len(line) > STOPPED_RUNS_CHARS:
            break
        lines.insert(0, coretext.join("\n— ", line))
        size += len(line) + 3
    note = coretext.join(STOPPED_RUNS.format(name=name), *lines)
    earlier, runs, size = held[:len(held) - len(lines)], [], 0
    for m in reversed(earlier):
        if size + len(str(m["hub_run"])) + 3 > STOPPED_RUNS_CHARS:   # with its ", " and room for "…"
            runs.insert(0, "…")
            break
        runs.insert(0, str(m["hub_run"]))
        size += len(runs[0]) + 2
    if earlier:
        note = coretext.join(note, "\n— ", STOPPED_RUNS_MORE.format(runs=", ".join(runs)))
    msg = reducer.new_message(st, f"m{ev['seq']}", up, note, ev["ts"], origin=forms.ORIGIN_CORE, fyi=True)
    for m in held:
        reducer._msg_move(m, "_fail", ev["ts"])
        m["reason"] = f"executor stopped: passed on to {msg['session']} in {msg['id']}"


def _runs_into_turn(st, sess, ts, actions):
    """A compaction is over: the run outcomes it held in the queue go into the turn now, on the same terms as when their
    run ended (_run_into_turn). A Codex turn runs for hours and compacts itself every few dozen minutes, for minutes
    each time: an outcome that ended meanwhile waited for the end of the turn (journal 13-14.12: 28 of 310 outcomes of
    one executor held by a compaction alone, in two turns of about 10 h). One of an earlier turn, or of a chain the turn
    left, still waits."""
    held = sorted((m for m in st["messages"].values() if m["session"] == sess.get("name") and m["state"] == "queued"
                   and m.get("hub_run")), key=lambda m: (m["created"], m["id"]))
    for m in held:
        run = hubrun.runs(st).get(m["hub_run"])
        if run and run["session"] == m["session"]:
            _run_into_turn(st, m, run, ts, actions)


def _run_outcomes_back(st, sess, ts):
    """The process of a Codex session went (it crashed, it was relaunched — at the end of the turn too) or /clear began
    a new thread before Codex read the run outcomes the core put into its turn (run_unread): they go back to the queue,
    as they would have waited without the insertion. An executor's stop withdraws them before this
    (session.stop_requested): nobody will read them."""
    from core import reducer
    for mid in sess.pop("run_unread", None) or ():
        m = st["messages"].get(mid)
        if m and m["session"] == sess["name"] and m["state"] in ("typing", "delivered"):
            for rid in m.get("fyi_rows") or ():
                row = st["messages"].get(rid)
                if row and row["state"] == "delivered" and row["session"] == sess["name"]:
                    reducer._msg_move(row, "_unread_back", ts)
                    reducer._msg_move(row, "_aside", ts)
                    row.pop("delivered_at", None)
                    row["with"] = mid
            reducer._msg_move(m, "_unread_back" if m["state"] == "delivered" else "_requeue", ts)
            m.pop("injected", None)
            m.pop("auto_insert", None)
            m.pop("delivered_at", None)
