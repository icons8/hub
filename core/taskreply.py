"""Reply routing, background holds and late completions for an assignment."""
from core import busstate, forms, hubrun, liaison, minihub, notices, owner, taskabout
from core import pairguard, taskcarry, taskflow


def _expect_answer(st, sess, msg, fresh):
    """A session wrote to this one with a plain `hub send` (no task, not `--fyi`, not a core relay of a result): its
    answer is `hub send` back. A session that answers in the turn's text is seen only by the owner's page; the asker
    waits for nothing (the asker waited and re-asked later). The turn result then goes to the asker by the core
    (on_result), as for a task, but only if the asker signalled that it waits (`hub waiting`, see _relay_result)."""
    asker = _asker(st, sess, msg)
    if asker is None:
        return
    waits = sess.setdefault("answer_to", []) if fresh else sess.get("answer_to")
    if waits is not None:
        prior = next((w for w in waits if w["to"] == asker), None)
        if not prior:
            waits.append({"to": asker, "msg": msg["id"]})
        elif notices.actions(st) and msg.get("wait_seq"):
            prior["msg"] = msg["id"]


def _waiting_sender(st, msg, up, f):
    if up.get("kind") == "hub" and not (notices.actions(st) and msg.get("wait_seq")):
        return None
    return f["name"]


def _asker(st, sess, msg):
    """The session whose plain `hub send` this message is (see _expect_answer), else None."""
    if notices.mail(st) and msg.get("mail_kind"):
        return None   # an addressed answer is explicit, never a turn-result relay
    f = forms.sender(msg)
    if not f or f["kind"] != "session" or f["name"] == sess["name"] or msg.get("fyi") or msg.get("relay") \
            or msg.get("delegation") or msg.get("task") or msg.get("schedule"):
        return None
    up = st["sessions"].get(f["name"]) or {}
    if not up or up.get("state") in ("removed", "closed", "failed"):
        return None
    return _waiting_sender(st, msg, up, f)


def sent_reply(st, sess, d, text):
    """Only a copy of this task's actual report can replace the automatic reply.
    A longer progress update may precede a short but decisive correction."""
    who, turn = d["for_session"], sess.get("turn_seq") or 0
    if not notices.coordination(st) or turn <= st["started_seq"]:
        return got_result(sess, who, text)
    msg = st["messages"].get((sess.get("mail_sent") or {}).get(who)) or {}
    return (msg.get("sent_in") == turn and msg.get("sender") == sess["name"] and msg["session"] == who
            and msg.get("sent_for") == d["id"] and msg["state"] in ("typing", "queued", "delivered")
            and not msg.get("about") and msg["text"].strip() == (text or "").strip())


def got_result(sess, who, text):
    """Did `who` get this turn's result already: the session wrote to it in this turn itself (`hub send`), one message
    not shorter than the result. A short line ("started, ten minutes"), or several of them, is not the result: the
    result still goes (review of PR #429: such a line, then a notice inserted mid-turn, and the raiser never got the
    long report). A message an older core recorded (in sent_in_turn, not in sent_chars: this core writes both together)
    keeps the old rule: any message is it."""
    if who not in (sess.get("sent_in_turn") or []):
        return False
    chars = sess.get("sent_chars") or {}
    return who not in chars or chars[who] >= len((text or "").strip())


def liaison_askers(st, sess):
    """Whom the liaison's turn is to answer when it carries nothing out for them: the sessions behind the plain letters
    the turn took — the one it began with and what it read together with it — and whoever wrote to it mid-turn
    (answer_to), each once."""
    from core import reducer
    waits = [dict(w) for w in sess.get("answer_to") or []]
    for mid in reducer._took(sess):
        asker = _asker(st, sess, st["messages"].get(mid) or {})
        if asker and not any(w["to"] == asker for w in waits):
            waits.append({"to": asker, "msg": mid})
    return waits


def liaison_targets(st, sess, data):
    """Those the liaison's turn answers with its result: the sessions that wrote to it and whose words it did not carry
    out (busstate.unserved), whatever they said they wait for and however short the line — they cannot know the letter
    did not go. Once per turn: a result without a turn of its own (`/clear`, a background job's end) is not another
    answer, the turn's letters are still its head."""
    text = (data.get("text") or "").strip()
    if not text or not liaison.is_liaison(st, sess["name"]) \
            or ("turn_relayed" in sess and sess["turn_relayed"] == (sess.get("turn_seq") or 0)):
        return []
    waits = liaison_askers(st, sess)
    asked = busstate.unserved(st, sess, [w["to"] for w in waits])
    return [w for w in waits if w["to"] in asked
            and (st["sessions"].get(w["to"]) or {}).get("state", "removed") not in ("removed", "closed", "failed")]


def relay_targets(st, sess, data):
    """Whom the core relays this turn's text result to (pure; _relay_result sends it): those who wrote to the session
    in this turn, were not answered by `hub send` and said they wait (`hub waiting`, still fresh: not written to
    since). Not for a task's turn: its result is the reply. A report sent with a plain `hub send` is not a question.
    The liaison's turn also answers those whose words it did not carry out (liaison_targets)."""
    if sess.get("delegation") or sess.get("also_tasks") or data.get("is_error"):
        return []
    return taskabout.relay_targets(st, sess, data, _turn_answers)


def _turn_answers(st, sess, data):
    """Whom a turn's text answers, were it no task's (relay_targets; asked_back asks it of a task's turn)."""
    from core import delegations
    text = (data.get("text") or "").strip()
    told = liaison_targets(st, sess, data)
    if len(text) < delegations.RELAY_MIN and (not notices.actions(st) or not text or text == "—"):
        return told
    return told + [w for w in _waiters(st, sess) if w not in told and
                   (len(text) >= delegations.RELAY_MIN or (st["messages"].get(w["msg"]) or {}).get("wait_seq"))
                   and not got_result(sess, w["to"], data.get("text"))]


def _waiters(st, sess):
    """Those who wrote to the session in this turn with a plain letter and say they wait (`hub waiting`, still fresh:
    not written to since)."""
    return [w for w in sess.get("answer_to") or [] if w["to"] != sess["name"]
            and (wait := (st["sessions"].get(w["to"]) or {}).get("waiting")) and "stale" not in wait
            and (not notices.actions(st) or not wait.get("via")
                 or (st["messages"].get(w["msg"]) or {}).get("wait_seq") == wait["via"])]


def _relay_result(st, sess, ev, data, ctx, skip=()):
    """The turn ended: the result goes to those relay_targets names (not to skip: they get it as a task's reply)."""
    waits = [w for w in relay_targets(st, sess, data) if w["to"] not in skip]
    if waits and liaison_targets(st, sess, data):
        sess["turn_relayed"] = sess.get("turn_seq") or 0   # this turn has answered its letters (liaison_targets)
    taskabout.finish_turn(st, sess, ev, data, waits, skip)
    text = (data.get("text") or "").strip()
    for w in waits:
        # A plain reply has no task id. The original, actually read letter
        # is the only evidence for inserting it into the requester's turn.
        link = {"relay_on": w["msg"]} if notices.updates(st) and not liaison.is_liaison(st, sess["name"]) else {}
        ctx["new_message"](st, f"m{ev['seq']}x2", w["to"], text, ev["ts"],
                           origin=forms.from_session(sess["name"], sess.get("kind") == "hub") + f", turn result on your {w['msg']}", relay=True,
                           frm=forms.origin_from("session", sess["name"]), **link)


def late_result(st, ev, data, ctx):
    """Keep the original author and task without closing or reopening any task.
    A missing binding or a replaced recipient leaves the fact in the journal."""
    from core import delegations
    name = ev["entity"]
    sess = st["sessions"].get(name) or {}
    for row in sess.get("task_turns") or ():
        native, attempt, did, to, sid = row
        if native != data.get("codex_turn"):
            continue
        sess["task_turns"].remove(row)
        d = st["delegations"].get(did) or {}
        text = (data.get("text") or "").strip()
        if not text or not d:
            return
        delegations.trail(st, did, name, f"Earlier attempt #{attempt}: {text}")
        if sid and (st["sessions"].get(to) or {}).get("session_id") == sid and d.get("for_session") == to:
            ctx["new_message"](st, f"m{ev['seq']}x2", to, text, ev["ts"], relay=True, late_attempt=attempt,
                               origin=forms.from_session(name, forms.is_hub(st, name)) + f", earlier attempt #{attempt} of {did}",
                               frm=forms.origin_from("session", name))
        return


def _other_woken_tasks(sess):
    return ([did for did in sess.pop("bg_also", [])
            if did != sess.get("delegation") and did not in sess.get("also_tasks", [])])


def on_result(st, ev, data, ctx):
    sess = pairguard.author(st, ev)
    if not sess:
        return
    if notices.actions(st) and data.get("codex_turn") and sess.get("task_turns"):
        sess["task_turns"] = [t for t in sess["task_turns"] if t[0] != data["codex_turn"]]
    mine = sess.get("delegation") or sess.get("also_tasks")
    bg = _other_woken_tasks(sess)
    if not mine:
        # the turn was on other work (a letter, the owner's words) and took the end of a task's background (bg_also):
        # the task gets the result as its reply, and whoever wrote and waits gets it as a relay, unless it is that
        # task's setter and the reply has just reached it (not when the reply stays interim: a mini-hub's executors
        # still work, its background still runs)
        for did in bg:
            _answered(st, sess, did, ev, data, ctx, aside=True)
        _relay_result(st, sess, ev, data, ctx, skip={d["for_session"] for d in map(st["delegations"].get, bg)
                                                     if d and d.get("replied_seq") == ev["seq"]})
        sess.pop("delegation", None), sess.pop("also_tasks", None)
        return
    sess.pop("answer_to", None)   # the result is the reply to the task: it reaches the assigner (and the asker, if the same)
    # the turn result is the reply to the turn's task, to urgent ones inserted mid-turn (`--now`) and to those whose
    # background ended mid-turn
    for did in [sess.pop("delegation", None)] + sess.pop("also_tasks", []):
        _answered(st, sess, did, ev, data, ctx)
    for did in bg:
        _answered(st, sess, did, ev, data, ctx, aside=True)


def _asked(sess, d, now, after=None):
    """The task has an open card to the owner (its turn ended on a question); `after`: one asked later than that."""
    return any(a.get("delegation") == d["id"] and (after is None or a["since"] > after)
               for a in owner.open_asks(sess, now))


def _takes_reply(sess, d, now):
    """Can the task take a turn result as its reply? Not when it is closed (done) or the turn ended on a question
    card: the delegation then waits for the owner, and his answer will attach the turn again."""
    if not d or d["state"] not in ("working", "waiting-owner", "replied", "stopped", "archived", "spec"):
        return False
    return not (d["state"] == "waiting-owner" and _asked(sess, d, now))


def reply_lands(sess, d, data, now, run_delivery=True, st=None):
    """Will the turn result be recorded as the reply to task d, i.e. reach whoever set it (_answered)? The reducer asks
    this before the result is applied, to see whether the assigner can tell the owner in the executor's stead. A result
    held for its background (_bg_hold) reaches nobody yet; past the ceiling it is held no more, and a line the timer
    already sent in this turn the assigner has (both as _bg_hold weighs them)."""
    from core import delegations
    later = bool(d) and d["state"] in ("replied", "stopped", "archived")
    held = (run_delivery or not later) and (data.get("text") or "").strip() and not data.get("is_error") and bg_holds(sess, d, now, st) \
        and not _past_ceiling(d, now) and not _released_in_turn(sess, d, data.get("text"))
    return _takes_reply(sess, d, now) and not (later and delegations.nothing(data.get("text"))) and not held


def _past_ceiling(d, now):
    """Held for BG_HOLD_MAX from the first held line: a result is held no more, it goes out with the lines."""
    from core import delegations
    first = d.get("bg_held")
    return bool(first) and _held_at(first) + delegations.BG_HOLD_MAX <= now


def _released_in_turn(sess, d, text):
    """The running turn ends with a line the timer sent mid-turn (bg_released, past the ceiling): the setter has it."""
    gone = d.get("bg_released") or {}
    return gone.get("turn") == (sess.get("turn_seq") or 0) and (text or "").strip() in gone.get("lines", ())


def _bg_own(sess, d, now):
    """The session's background work its turns on this task started (sess["background"]: the reducer marks a job with
    the task of the turn that started it): the wait the turn ended on. A server or a watch left from earlier work, a
    job for another message, or one that has turned into a service (restart.service) is not: every result would wait
    BG_HOLD for it."""
    from core.restart import service
    return [b for b in (sess.get("background") or {}).values() if b.get("task") == d["id"] and not service(b, now)]


def _bg_holding(sess, d, now, st=None):
    """The background a result of this session on task d waits for (_bg_hold): its own task in work or handed in and
    going on (BG_HOLDING), not in spec mode (its card waits for the background itself, specmode.awaiting), with
    background work of its own (_bg_own). For a handed-in task only a job started after its last reply went out: a wait
    or a stand the assigner already knew of at that reply does not hold the answer to its next letter (it would wait
    BG_HOLD); the end of such a job still brings its turn to the task (_woke)."""
    from core import delegations
    if not d or d["state"] not in delegations.BG_HOLDING or d["session"] != sess["name"] \
            or (d.get("spec") or {}).get("state") == "open":
        return []
    own = _bg_own(sess, d, now)
    if d["state"] != "working":
        own = [b for b in own if (b.get("since") or 0) > (d.get("answered_at") or 0)]
    return own + hubrun.waiting(st, sess, d)


def bg_holds(sess, d, now, st=None):
    """Is a result of this session on task d interim, held until its background ends (_bg_hold)?"""
    return bool(_bg_holding(sess, d, now, st))


def _held_lines(held, text=None):
    """The held results of a task (bg_held) in order, then this text: each once, "—" and empty ones left out. The reply
    after a hold carries what was held (journal 14.12: the full report was held, the wake turn said only "the report
    above stands", and the report reached the assigner never). A hold from before "lines" has its one "reply"."""
    from core import delegations
    held = held or {}
    lines = [x for x in held.get("lines") or [held.get("reply") or ""] if x.strip() and x.strip() != "—"]
    t = (text or "").strip()
    if t and t != "—" and t not in (x.strip() for x in lines):
        lines.append(text)
    if len(lines) > delegations.HELD_LINES:
        # the first one (what began the wait, often the report) and the latest ones; "[…]" in place of the middle
        # (each is in the task's record)
        real = [x for x in lines if x != delegations.HELD_MORE]
        lines = [real[0], delegations.HELD_MORE] + real[1:][-(delegations.HELD_LINES - 2):]
    return lines


def _with_held(held, text):
    """The reply after a hold: its held lines, then this text, a blank line apart; nothing held — the text as it is."""
    return "\n\n".join(_held_lines(held, text)) or text or ""


def _held_at(held):
    """When the first of the held lines was held (bg_held; a hold from before held_at has only ts)."""
    return held.get("held_at", held["ts"])


def _bg_due(held):
    """When the held lines (bg_held) go out with no turn to carry them (timeout): BG_HOLD after the latest clock start,
    and no later than BG_HOLD_MAX after the first line, whatever runs."""
    from core import delegations
    return min(held["ts"] + delegations.BG_HOLD, _held_at(held) + delegations.BG_HOLD_MAX)


def _remaining_lines(lines, delegations, t):
    return ([x for x in lines if x == delegations.HELD_MORE or f"\n\n{x.strip()}\n\n" not in f"\n\n{t}\n\n"])


def _save_remaining(held, left):
    held["lines"], held["reply"] = left, "\n\n".join(left) or "—"


def _reply_text(text):
    t = (text or "").strip()
    return t


def gave_held(st, sess, to, text):
    """The session wrote to `to` itself (`hub send`): the held lines of its tasks for `to` this message carries are
    given — they go out no more (a report held for a wait, then sent by hand, arrived twice), the rest still go, whatever
    the message's length (a long question in the same turn is not the report: got_result weighs only the turn's text)."""
    from core import delegations
    t = _reply_text(text)
    if not t or not to:
        return
    for d in st["delegations"].values():
        held = d.get("bg_held")
        if not held or d["session"] != sess.get("name") or d.get("for_session") != to:
            continue
        lines = _held_lines(held)
        if notices.coordination(st):
            if d["id"] != delegations.job_task(st, sess):
                continue
            # A report and a closing line may be sent together (_with_held).
            # A fragment inside a different sentence proves nothing.
            left = _remaining_lines(lines, delegations, t)
        else:
            left = [x for x in lines if x == delegations.HELD_MORE or x.strip() not in t]
        if left != lines:
            left = left if any(x != delegations.HELD_MORE for x in left) else []
            _save_remaining(held, left)


def bg_waiting(st, name):
    """A task of this session holds its result until its background ends (_bg_hold): the turn on that end is the
    task's, so meanwhile the reducer neither asks for lessons (owed till after the hold) nor checks the CLAUDE.md size
    at a turn's end — such a turn would take that end and its line would go out as the task's reply (journal 09.12)."""
    from core import delegations
    return any(d.get("bg_held") and d["session"] == name and d["state"] in delegations.BG_HOLDING
               for d in st["delegations"].values())


def _hold_during_review(st, sess, ev, data, d):
    if d.get("for_session") and sent_reply(st, sess, d, data.get("text")):
        d.pop("held", None)
    else:
        d["held"] = {"reply": data.get("text") or "", "seq": ev["seq"], "ts": ev["ts"]}


def _request_flow_check(st, ev, ctx, d):
    if d.get("flow"):
        taskflow.hold(st, d, ev, ctx)


def _finish_terminal_reply(st, ev, ctx, later, delegations, d):
    return None if later else delegations.move(st, d, "_errored", ev, ctx)


def _reply_task(st, did):
    d = st["delegations"].get(did) if did else None
    return d


def _held_text(sess, bg, d, said):
    held = "\n\n".join(_held_lines(bg))
    # the timer sent the held lines mid-turn (past the ceiling): this very turn ending with one of them is no new reply
    # — not to the setter, not on the owner's page; what was held after the release still goes
    echo = _released_in_turn(sess, d, said)
    d.pop("bg_released", None)
    return echo, held


def _answered(st, sess, did, ev, data, ctx, aside=False):
    """aside: a task whose background ended in a turn on other work (bg_also). Only a text result is its reply: an
    error or an empty result of that turn leaves the task as it was, and the task is not pinned to the session's next
    turns (the next letter's result would go to its setter instead of the one who wrote). Nor for an open spec."""
    from core import delegations
    d = _reply_task(st, did)
    if not _takes_reply(sess, d, ev["ts"]):
        return
    later = d["state"] in ("replied", "stopped", "archived")  # a continuation after a reply: an error is not a new STOPPED
    # for an already handed-in task, "nothing to continue" in answer to the core's "continue" is not a second reply
    # (roll-up 2026-10-16: the continuation came after the handover and went to the assigner)
    text = "" if later and delegations.nothing(data.get("text")) else (data.get("text") or "").strip()
    if aside and (data.get("is_error") or not text or (d.get("spec") or {}).get("state") == "open"):
        return   # (an open spec's result is the spec's report: an answer to someone else's letter is not)
    if data.get("is_error") or (later and not text):
        return _finish_terminal_reply(st, ev, ctx, later, delegations, d)
    if not text:
        taskcarry.empty_result(st, sess, d["id"])
        return
    if later and sess.get("monitor_turn"):
        # a monitor event: hold the last result until quiet (MONITOR_HOLD); if it wrote to the assigner itself, it
        # already arrived
        _hold_during_review(st, sess, ev, data, d)
        return
    # a continuation of a handed-in task waits for its own background too (journal 13.12: "waiting for the check and the
    # night run", four times, each went to the assigner as the task's reply and woke it)
    current = notices.run_delivery(st)
    if d["session"] == sess["name"] and (not later or current) and (
            (not later and _passed_on(st, sess, d, ev, data, ctx)) or _bg_hold(st, sess, d, ev, data, pin=not aside)):
        return
    d.pop("held", None)   # an ordinary result is newer than the held one: it goes out
    # what it held for its background goes out with it, before it (journal 14.12: a held report behind "the report
    # above stands" reached nobody); a "—" after a held report is the report
    bg, said = d.pop("bg_held", None), data.get("text") or ""
    if not current:
        # Older cores sent only the last line. Replaying a hold must not
        # change the answer the setter actually received.
        bg = None
    # held: what goes if the setter has the turn's text already (move) — every line still held, the one equal to the
    # turn's text too: one its own messages carried is gone (gave_held), so the setter does not have it
    echo, held = _held_text(sess, bg, d, said)
    if echo:
        if not held.strip():
            return
        said = ""
    first = _reply_out(st, d, _with_held(bg, said), ev, later)
    delegations.move(st, d, "_followup" if later else "_answered", ev, ctx, first=first, said=said, held=held)
    _request_flow_check(st, ev, ctx, d)


def _bind_report_number(st, d, ev, delegations):
    if notices.dependencies(st):
        # A timer or a quiet turn can release an earlier report. Neither is fresh evidence for acceptance.
        actual = ((ev.get("data") or {}).get("text") or "").strip()
        if ev.get("type") == "turn.result" and actual not in ("", "—") and not delegations.nothing(actual):
            d["report_seq"] = ev["seq"]
        else:
            d.pop("report_seq", None)


def _resolve_open_answer(d, answer):
    if answer:
        d["open_answered"] = True   # no second reminder: only the fact to the hub, if it falls silent (quiet)
    else:   # a new reply: the countdown, reminder included, starts again
        d.pop("open_answered", None), d.pop("open_read", None)


def _reply_out(st, d, reply, ev, later):
    """The task's reply is this (a turn's result with the lines held before it, or the held lines released by the
    timer): into the record, with its quiet and reminder marks. True — it goes to the hub as the task's result, not as
    a continuation (move: first). later: the task was handed in already."""
    from core import delegations
    out = (reply or "").strip()
    # the first turn said only "—" (the task went to replied silently): the real result that comes later is the
    # task's result for the hub, not a continuation, otherwise nobody gets it to close the task. Only for the owner's
    # task: a session that set the task gets the result itself, the hub is not told twice
    first = later and d["state"] == "replied" and d["for"] and not d.get("answered_at") \
        and (d.get("reply") or "").strip() == "—" and out != "—"
    answer = later and out != "—" and delegations.answered_reminder(d, ev["ts"])
    # the answer to the core's "open" reminder on the owner's task goes to the hub as the task's result, unless a
    # session waits for it (`--for`): that one gets it itself
    up = st["sessions"].get(d.get("for_session") or "") or {}
    to_hub = bool(answer and d["for"]) and up.get("state") in (None, "removed", "closed", "failed")
    d["reply"], d["replied_seq"] = reply, ev["seq"]
    _bind_report_number(st, d, ev, delegations)
    if out != "—":   # "—" is a quiet check result, not a new reply: it does not reset quiet
        d["answered_at"] = d["quiet_mark"] = ev["ts"]
        d["replies"] = d.get("replies", 0) + 1   # results the owner sees: the quote of his message goes on the first
        _resolve_open_answer(d, answer)
    delegations.trail(st, d["id"], d["session"], delegations.RESULT + d["reply"])
    return bool(first or to_hub)


def _remember_recipients(d, new):
    d["passed"] = sorted(set(d.get("passed") or []) | set(new))


def _passed_on(st, sess, d, ev, data, ctx):
    """A mini-hub delegated the task (its executors still work on it or wait in the queue): the turn result is interim,
    into the task's record; the task stays in work, the hub gets no REPLIED. The assigning session gets one line
    "delegated to X" (once per each new one); for the owner's task the result itself is shown to him on the page
    (his "delegated"), nothing to the hub. When the list is empty, the next turn's result goes out as a reply, as
    usual (spec "mini-hub", section 2.2)."""
    from core import delegations
    busy = minihub.waiting_on(st, d)
    if not busy:
        return False
    name = d["session"]
    d["passed_seq"] = ev["seq"]   # the turn result is interim: not in "Done" and not in Telegram (reducer, telegram)
    delegations.trail(st, d["id"], name, delegations.INTERIM + (data.get("text") or ""))
    new = [n for n in busy if n not in (d.get("passed") or [])]
    if not new:
        return True
    _remember_recipients(d, new)
    line = delegations.PASSED.format(id=d["id"], name=name, names=", ".join(new))
    delivery = {"fyi": True, "notice": notices.status(d)} if st.get("notice_delivery") else {}
    up = st["sessions"].get(d.get("for_session") or "") or {}
    if up and up.get("kind") != "hub":
        if up["name"] not in (sess.get("sent_in_turn") or []):   # it wrote to it in this turn itself: it already knows
            ctx["new_message"](st, f"m{ev['seq']}x1", up["name"], line, ev["ts"], origin=forms.ORIGIN_CORE, cause=forms.RESULT, **delivery)
    elif not d.get("for"):
        ctx["notify"](ev, line, task=d["id"], cause=forms.RESULT, **delivery)
    return True


def _save_held_lines(d, ev, lines, anew, first, bg):
    d["bg_held"] = {"reply": "\n\n".join(lines) or "—", "lines": lines, "seq": ev["seq"],
                    "ts": ev["ts"] if anew else first["ts"], "bg": bg,
                    "held_at": _held_at(first) if first else ev["ts"]}


def _bg_hold(st, sess, d, ev, data, pin=True):
    """The session's own background work for the task still runs (bg_holds): the turn result is interim, into the task's
    record; nobody is told, the task stays in work (a handed-in one stays replied). The turn Claude Code starts when the
    background ends attaches the task again (on_turn) and its result is the reply (the continuation). The interim
    results are held (bg_held): with no such turn they go out as the reply BG_HOLD after the first one, or after the
    latest one that holds for a wait started anew, at most BG_HOLD_MAX after the first (_bg_due, timeout). An
    interim report is a report: the 90-minute TIMEOUT counts from it, so a hold never ends in "worked longer than 90
    minutes". pin: the task is the one the session works on now (last_task), not when the turn was on other work
    (bg_also): a later turn of that work, on the end of its own job, is not the task's."""
    from core import delegations
    own = _bg_holding(sess, d, ev["ts"], st)
    first = d.get("bg_held")
    # held_at: the first held line, never moved. Past BG_HOLD_MAX from it a result is held no more: it goes out with
    # the lines (waits in a row ended in 3 h of silence). A line the timer sent in this turn is not held anew on the
    # turn's next wait: the setter has it (_answered drops it), held it would go out again with the next release
    if not own or notices.run_delivery(st) and (_past_ceiling(d, ev["ts"]) or _released_in_turn(sess, d, data.get("text"))):
        return False
    # bg: the waits it holds for — the turn on the end of one of them is the task's (on_turn). lines: every held result
    # in order, reply: them joined — what goes out (the reply after the hold, or the release), none of them lost
    # a line it gave the setter itself in this turn (`hub send`, got_result) is held no more: it has it
    sent = bool(d.get("for_session")) and sent_reply(st, sess, d, data.get("text"))
    lines = _held_lines(first, None if sent else data.get("text"))
    bg = sorted(b["id"] for b in own)
    # ts: BG_HOLD counts from the first held result, and again from a result that holds only for waits started after
    # the earlier ones ended (the run after a fix): none of them was left up (journal 10.12: "waiting for the run",
    # "waiting for run #2", released mid-run by the timer, then the next "waiting…" went at once: three messages, not
    # one). A wait still running from before keeps the clock: a stand left up is released BG_HOLD after its line.
    # BG_HOLD_MAX from held_at the lines go out all the same (_bg_due)
    anew = not first or not set(bg) & set(first.get("bg") or ())
    _save_held_lines(d, ev, lines, anew, first, bg)
    if not notices.run_delivery(st):
        d["bg_held"] = {"reply": data.get("text") or "", "seq": ev["seq"], "ts": first["ts"] if first else ev["ts"],
                        "bg": bg}
    d["passed_seq"] = ev["seq"]   # interim: not in "Done" and not in Telegram, like a mini-hub's (reducer)
    d["deadline"] = max(d["deadline"], ev["ts"] + delegations.TIMEOUT_SECONDS)
    if pin:
        sess["last_task"] = d["id"]
    delegations.trail(st, d["id"], d["session"], delegations.INTERIM_BG + (data.get("text") or ""))
    return True
