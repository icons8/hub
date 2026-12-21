"""Task commands. The client supplies the caller, shared CLI parsing and dispatch."""
import os
import re
import sys
import time
from core import i18n, minihub, toolsuggest


def with_waiting(cli, words):
    """Only explicit opt-in. A new CLI must not send half a request to an older daemon."""
    from core import i18n, notices
    what, rest = cli.value_of(words, "--waiting")
    if what is None:
        return words, {}
    if not cli.ME or os.environ.get("HUB_SCHEDULE_JOB"):
        sys.exit(i18n.t("cli.waiting.usage_line"))
    if not what.strip() or what.startswith("--") or "--waiting" in rest:
        sys.exit(i18n.t("cli.hub.needs_value", flag="--waiting"))
    if not notices.actions(cli.current()):
        sys.exit("This core does not support --waiting. No action was sent.")
    return rest, {"wait_for_reply": what.strip()}


def _check_mail_flags(cli, rest, flags):
    if not cli.ME or os.environ.get("HUB_SCHEDULE_JOB") or not rest or any(rest.count(f) > 1 for f in flags) \
            or sum(f in rest for f in flags[:3]) != 1 or any(w.startswith("--") and w not in flags + ("--file",)
                                                            for w in rest):
        sys.exit(cli.usage())


def _print_record(cli, taskrec, st, msg, ref, notices, taskmail, task):
    receipt = taskrec.decision_receipt(cli.STATE, st, cli.ME, msg) if ref else ""
    if receipt:
        print(receipt)
    elif not ref and msg and notices.evidence(st) and msg.get("sender") == cli.ME and taskmail.current(st, msg) \
            and st["delegations"][task]["session"] == cli.ME:
        d = st["delegations"][task]
        proof = taskrec.record_status(cli.STATE, st, d, worker=True, message=msg)
        print(f"Hub #{st['seq']}, {task} {d['state']}, {proof}")
    elif msg and msg.get("mail_record"):
        print(taskrec.mail_receipt(cli.STATE, msg, guarded=notices.guarded(st)))


def _addressed_mail(cli, ref, within, did, words, identity, target):
    if ref is not None and (not re.fullmatch(r"m[0-9]+", ref) or within is not None or did is not None):
        sys.exit(cli.usage())
    kind = "answer" if ref else "blocker" if "--blocker" in words else "question"
    fields = {"kind": kind}
    if ref:
        fields["question"] = ref
    if within is not None:
        seconds = cli.positive(within, "--within", int)
        if seconds > 86400:
            sys.exit(cli.usage())
        fields["within"] = seconds
    if "--record" in words:
        fields["record"] = True
    st = cli.current()
    name = identity.resolve(st, target)
    if not name or name == cli.ME:
        sys.exit("Name the other session on the task.")
    return fields, name, st


def _delivery_status(cli, seq, st, ref, notices, taskmail):
    mid = f"m{seq}"
    q = st["messages"].get(ref or mid) or {}
    if ref and q.get("answer") and q["answer"] != mid:
        print(f"{ref} already answered by {q['answer']}. No new message sent.")
        mid = q["answer"]
    elif not ref or not notices.decisions(st):
        print(notices.letter_receipt(st, mid))
    summary = taskmail.status(st, cli.ME, ref or mid)
    return mid, q, summary


def _print_delivery(cli, seq, ref, notices, taskmail, taskrec, task):
    if seq is None or seq in cli.REJECTED:
        return
    st = cli.current()
    mid, q, summary = _delivery_status(cli, seq, st, ref, notices, taskmail)
    if summary:
        print(summary)
    elif notices.decisions(st):
        print(f"No current task mail receipt for {ref or mid}.")
        return
    if not ref and (not notices.decisions(st) or q.get("state") != "failed" and taskmail.current(st, q)):
        print("Hub tracks this question. No separate hub waiting or polling needed.")
    msg = st["messages"].get(mid)
    _print_record(cli, taskrec, st, msg, ref, notices, taskmail, task)


def send_task_mail(cli, rest):
    """Make one journal request. Never degrade an unsupported question into a plain send."""
    from core import identity, notices, taskmail, taskrec, tools
    flags = ("--ask", "--blocker", "--answer", "--within", "--record", "--about", "--if")
    _check_mail_flags(cli, rest, flags)
    target, words = rest[0], rest[1:]
    ref, words = cli.value_of(words, "--answer")
    version, words = cli.value_of(words, "--if")
    if version is not None and (not ref or not re.fullmatch(r"[a-f0-9]{32}", version)):
        sys.exit("Use --if VERSION from hub task show dN --full with --answer mN.")
    within, words = cli.value_of(words, "--within")
    did, words = cli.value_of(words, "--about")
    fields, name, st = _addressed_mail(cli, ref, within, did, words, identity, target)
    try:
        task, attempt = taskmail.select(st, cli.ME, name, ref, did)
    except tools.Rejected as why:
        sys.exit(str(why))
    text = cli.text_or_exit([w for w in words if w not in flags], cli.usage())
    fields.update(task=task, attempt=attempt)
    if version and not notices.guarded(st):
        sys.exit("This core does not support conditional answers.")
    if ref and notices.guarded(st):
        q = st["messages"][ref]
        if version or q.get("guard_required") or q.get("decision_view"):
            fields.update(kind="answer-if", guard=version or taskmail.token(q.get("decision_view")))
    seq = cli.put("message.received", None, {"to": name, "text": text, "task_mail": fields})
    return _print_delivery(cli, seq, ref, notices, taskmail, taskrec, task)


def new_task(cli, rest):
    rest, combined = with_waiting(cli, rest)
    # a task (dN; spec "tasks, specialists, executors"): any session can set it, the result goes to it; with --for mN,
    # by the owner's words (sent verbatim, the result goes to the owner under their message, REPLIED to the hub),
    # --for-session S sends the result to session S
    target, (pin, words) = rest[1], cli.pin_flags([w for w in rest[2:] if w != "--now"])
    opts = {}
    for flag in ("--for", "--for-session", "--card"):   # --card qN: their words are an answer to this session card
        opts[flag], words = cli.value_of(words, flag)
    brief = " ".join(cli.text_words(words))   # all of it is the setter's words: `lead` is how the page tells them from the core's frame
    cli.busy_note(cli.put("delegation.created", None, {"session": target, "for": opts.get("--for"),
                                               "for_session": opts.get("--for-session") or (None if opts.get("--for") else cli.ME),
                                               **({"card": opts["--card"]} if opts.get("--card") else {}),
                                               "context": brief, "lead": len(brief), **pin, **combined,
                                               **({"now": True} if "--now" in rest[2:] else {})}))


def _output_flags(cli, words, event, combined):
    for flag, field in (("--hand-in", "hand_in"), ("--steps", "steps"), ("--result", "result"), ("--use", "use")):
        option, words = cli.value_of(words, flag)
        if flag in words:
            sys.exit("Duplicate " + flag)
        if option is not None and not (field == "hand_in" and option == "merge"):
            event = "task.flow_requested"
            combined[field] = option
    return event, words


def _tracking(cli, st, seq, combined, slug, link, words, kit):
    if st and cli.ME and "wait_for_reply" not in combined:
        from core import notices
        tracked = notices.dispatch_receipt(st, cli.ME, seq)
        if tracked:
            print(tracked)
    if slug and not link and seq not in cli.REJECTED:
        from core import board
        print(board.NO_CARD.format(slug=slug))
    if seq and seq not in cli.REJECTED:
        toolsuggest.say_brief(st, cli.ME, " ".join(words), kit)


def _queued(cli, st, run, name):
    if run and run.get("state") in ("queued", "after"):
        from core import budget, executors
        mine = st["sessions"].get(cli.ME or "")
        eng = budget.run_engine(st, cli.ME, run.get("model"), run.get("engine"))   # as the fold decides it
        held = executors.budget_waits(st, run.get("owner_ok"), time.time(), run.get("live"), engine=eng)
        # nothing is written to the hub about a mini-hub's slot or, for everyone, about limit saving (that goes in the owner's card)
        untold = run.get("after") or minihub.on(st, mine) and not held or held and budget.mode(st, eng)
        from core import coretext
        why = coretext.human(coretext.got(run, "why"))   # the core's phrases: in the language of whoever reads
        print(i18n.t("cli.task.run_queued", pos=executors.position(st, name), why=why, name=name) if untold else
              i18n.t("cli.task.run_queued_hub", pos=executors.position(st, name), why=why, name=name))


def _tools_list(kit):
    return (kit and [t for t in kit.split(",") if t.strip()])


def launch(cli, rest):
    rest, combined = with_waiting(cli, rest)
    event = "task.run_requested"
    if rest[0] == "after":
        # A distinct verb and event: a CLI or daemon predating dependencies must never launch this as plain work.
        event = "task.run_after"
        combined["after"] = rest.pop(2).split(",")
    name, (pin, words) = rest[1], cli.pin_flags(rest[2:], need=True)
    # the flags typed, not the kind's pair: from a session the owner's message (--for mN) must name them (08.12)
    typed = [k for k in ("model", "effort") if cli.value_of(rest[2:], f"--{k}")[0] is not None]
    repo, words = cli.value_of(words, "--repo")
    repo = repo and os.path.abspath(os.path.expanduser(repo))
    # hub: the owner's word (mN, or qN for their answer) lifts the weekly limit threshold
    src, words = cli.value_of(words, "--for")
    # tools at start: those granted after it starts it will see only after a turn
    kit, words = cli.value_of(words, "--tools")
    kit = _tools_list(kit)
    # on an existing branch; --here works right in the ready copy of --repo (slice 3)
    branch, words = cli.value_of(words, "--branch")
    event, words = _output_flags(cli, words, event, combined)
    # --from-main: its own branch from the repo's main branch (main, from origin if the local one is behind), not from the folder's HEAD
    here, from_main = "--here" in words, "--from-main" in words
    # --spec [--spec-dir NAME]: an executor in spec mode, its spec in specs/<NAME or dN>/spec.md (core/specmode.py)
    spec_dir, words = cli.value_of(words, "--spec-dir")
    spec = spec_dir or "--spec" in words
    words = [w for w in words if w not in ("--here", "--from-main", "--spec")]
    if not repo and not here:   # a direction comes up in a copy of its own repo (on --branch too: the branch is there)
        repo = cli.direction_repo(name)
    # the direction board card the work is for (core/board.py): --board TASK-N or TASK-N on the first line
    card, words = cli.value_of(words, "--board")
    words = cli.text_words(words)
    link, slug = cli.board_link(card, " ".join(words))
    payload = dict(repo=repo, board=link, branch=branch, here=here, from_main=from_main, spec=spec,
                   tools=kit, typed=typed)
    payload['for'] = src
    payload = {k: v for k, v in payload.items() if v}
    seq = cli.put(event, name, {"task": " ".join(words), **combined, **payload, **pin})
    st = cli.current() if seq and seq not in cli.REJECTED else {}
    run = (st.get("runs") or {}).get(name)
    _tracking(cli, st, seq, combined, slug, link, words, kit)
    _queued(cli, st, run, name)


def _print_released(refused, names, only, up):
    tail = i18n.t("cli.task.go_refused", count=len(refused), names=", ".join(refused)) if refused else ""
    print(i18n.t("cli.task.go_queue", n=len(names), only=i18n.t("cli.task.go_only_normal") if only else "",
                 up=len(up), waiting=len(names) - len(up) - len(refused), tail=tail)
          if names else i18n.t("cli.task.go_queue_none"))


def _runs(st):
    return (st.get("runs") or {})


def release_queue(cli, rest):
    # the limit-saving card button: the owner's word for the whole queue (or only normal), slots follow the ceilings
    src = cli.value_of(rest[2:], "--for")[0]
    # --engine: the card of one engine's executors (a hub with two engines) raises only that engine's queue
    engine = cli.value_of(rest[2:], "--engine")[0]
    only = "normal" in rest[2:3]
    st = cli.current()
    from core import budget, executors
    names = [n for n, r in sorted((_runs(st)).items(), key=lambda kv: kv[1].get("ts") or 0)
             if r.get("state") in ("queued", "after") and not executors.after_wait(st, r)
             and (not only or r.get("work") == "normal")
             and (not engine or budget.run_engine(st, r.get("by"), r.get("model"), r.get("engine")) == engine)]
    # the owner's word for a leading session works only for its own executors: the rest are refused, not "waiting for a slot"
    refused = [n for n in names if cli.put("task.run_go", n, {"queue": True, **({"for": src} if src else {})})
               in cli.REJECTED]
    st = cli.current()
    up = [n for n in names if (st.get("runs") or {}).get(n, {}).get("state") not in ("queued", "after")]
    _print_released(refused, names, only, up)


def release(cli, rest):
    name, src = rest[1], cli.value_of(rest[2:], "--for")[0]
    cli.put("task.run_go" if rest[0] == "go" else "task.run_cancelled", name, {"for": src} if src else {})


def pause(cli, rest):
    # pause of the executor queue is explicit: it raises no one by itself; to raise one use hub task go
    if rest[0] == "pause":
        cli.put("task.queue_paused", None, {"why": " ".join(rest[1:])})
    else:
        cli.put("task.queue_resumed", None, {})


def queue(cli, rest):
    from core import budget, coretext, executors
    st = cli.current()
    if st.get("queue_paused"):
        p = st["queue_paused"]
        print(i18n.t("cli.task.queue_paused", by=p.get("by") or i18n.t("cli.task.queue_paused_owner"), why=p.get("why") or i18n.t("cli.task.queue_no_why")))
    runs = sorted((st.get("runs") or {}).items(), key=lambda kv: kv[1].get("ts") or 0)
    b = budget.view(st)
    if b:   # limit-saving mode (only with mini-hubs): why the queue stands and until when
        print(i18n.t("cli.task.queue_pool_limit", why=b.get('why') or '') if b['mode'] == 'owner' else
              i18n.t("cli.task.queue_economy", why=b.get('why') or ''))
    for name, run in runs:
        # the core's phrases (why it waits, the wake's kind): in the language of whoever reads
        where = i18n.t("cli.task.queue_pos", pos=executors.position(st, name),
                       why=coretext.human(coretext.got(run, "why"))) \
            if run.get("state") in ("queued", "after") else i18n.t("cli.task.queue_starting")
        if run.get("wake"):
            where += " · " + coretext.human(minihub.wake_kind(run["wake"].get("about")))
        print(i18n.t("cli.task.queue_row", name=f"{name:<22}",
                     by=f"{run.get('by') or i18n.t('cli.task.queue_by_owner'):<14}", where=where, task=run['task'][:100]))
    if not runs:
        print(i18n.t("cli.task.queue_empty_line"))


def _note_receipt(cli, st, own, seq, short, assignment, did, line):
    from core import notices
    if own and seq and seq not in cli.REJECTED and not short:
        from core import ownerreview
        review = ownerreview.receipt(cli.current(), did, seq, line) if ownerreview.route(st, assignment) else ""
        print(review or f"{did} progress recorded. No message sent.")
        if notices.mail(st) and notices.assignment(st, assignment, assignment.get("by")):
            print("Included with the next work message. Send now for action or requested updates.")


def _write_receipt(cli, st, did, args, progress, line):
    from core import taskrec
    from core import notices
    assignment = st["delegations"][did]
    own = cli.ME and notices.actions(st) and assignment["session"] == cli.ME and assignment.get("attempt_seq")
    seq = cli.put("task.noted", did, {"text": " ".join(args)[:300],
              **({"note_progress": True} if own and progress and notices.history(st) else {}),
              **({"note_line": taskrec._digest(line.rstrip("\n")), "note_turn": own} if own else {})})
    short = own and notices.guarded(st) and notices.assignment(st, assignment, assignment.get("by"))
    return assignment, own, seq, short


def _amend_head(cli, st, did, args):
    from core import taskrec
    sha, words = cli.value_of(args, "--sha")
    if sha is None:
        sys.exit(i18n.t("cli.task.head_usage"))
    try:
        print(i18n.t("cli.task.head_fingerprint", sha=taskrec.set_task(cli.STATE, st, did, " ".join(words), sha)))
    except taskrec.Conflict as e:
        sys.exit(str(e))
    cli.put("task.noted", did, {"text": i18n.tr(i18n.owner(), "cli.task.head_noted"), "head": True})   # a journal field for the owner


def _record_receipt(cli, st, own, seq, short, assignment, did, line):
    from core import notices, taskrec
    if cli.ME and seq and seq not in cli.REJECTED and notices.assignment(st, assignment, assignment.get("by")) \
            and cli.ME in (assignment["by"], assignment["session"]):
        fresh = cli.current()
        task = fresh["delegations"].get(did) or {}
        if notices.assignment(fresh, task, assignment["by"]) and task["session"] == assignment["session"]:
            proof = taskrec.record_status(cli.STATE, fresh, task, line, worker=cli.ME == task["session"], event=seq)
            if own and own != task.get("attempt_seq"):
                proof += f", earlier attempt #{own}"
            if cli.ME == task["by"]:
                proof += notices.board_line(notices.other_tasks(fresh, cli.ME, did))
            if short:
                proof += ". No message sent."
            print(f"Hub #{fresh['seq']}, {did} {task['state']}, {proof}")


def _require_task(did):
    if not did:
        sys.exit(i18n.t("cli.task.unknown"))


def _resolve_record(cli, st, rest, args, ref):
    from core import taskrec
    note = rest[0] == "note"
    did = taskrec.resolve(st, ref, cli.ME, latest=note)
    if not did and note and not ref and cli.ME in st["sessions"] and st["sessions"][cli.ME].get("kind") != "hub":
        sys.exit(i18n.t("cli.task.no_tasks", name=cli.ME))
    _require_task(did)
    if note and not ref and len(taskrec.open_of(st, cli.ME)) > 1:   # no number and several open: it would guess
        sys.exit(i18n.t("cli.task.note_which", name=cli.ME, tasks="\n".join(
            f"  {d['id']}  {' '.join(taskrec.brief(d).split())[:80]}" for d in taskrec.open_of(st, cli.ME))))
    closed = taskrec.closed(st, did)
    if rest[0] != "show" and not taskrec.may_write(st, did, cli.ME, outsider=bool(cli.OUTSIDER)):
        sys.exit(i18n.t("cli.task.closed_foreign", did=did, name=st["delegations"][did]["session"]))
    if note and closed and not ref:   # no open one of its own: the latest, closed one was taken, so say which
        print(i18n.t("cli.task.latest_closed", did=did))
    return did, closed


def _show_record(cli, st, did, full):
    from core import taskrec
    text = taskrec.read(cli.STATE, st, did)
    # the one doing it already has the brief as its first message: not a second copy (--full — whole)
    shown = text
    if not full and cli.ME and not os.environ.get("HUB_SCHEDULE_JOB"):
        shown = (taskrec.for_doer(text, st, did) if cli.ME == st["delegations"][did]["session"]
                 else taskrec.changes(st, cli.ME, did, text))
        from core import ownerreview
        task = st["delegations"][did]
        if cli.ME == task.get("by") and ownerreview.current(st, task):
            shown = ownerreview.material(st, task, text) + "\n" + shown
    print(shown + "\n" + i18n.t("cli.task.show_fingerprint", sha=taskrec.fingerprint(text)))
    if full and cli.ME and not os.environ.get("HUB_SCHEDULE_JOB"):
        from core import taskmail
        for renewal in taskmail.refresh(st, did, cli.ME, text):
            print(renewal)
    if st["delegations"].get(did, {}).get("state") == "archived":
        print(i18n.t("cli.task.archived_note"))
    busy = minihub.waiting_on(st, st["delegations"][did]) if did in st["delegations"] else []
    if busy:   # the mini-hub delegated it: the task is "with the executors", the answer comes after their result
        print(i18n.t("cli.task.show_with_executors", names=', '.join(busy)))


def _record_view(cli, st, did, full, args, ref):
    from core import taskrec
    item, args = cli.value_of(args, "--item")
    after, args = cli.value_of(args, "--after")
    offset, args = cli.value_of(args, "--offset")
    if args or any(x is not None for x in (item, after, offset)):
        if args or full or not ref:
            sys.exit("Use hub task show dN --item POSITION.ROW [--offset N] or --after POSITION.")
        try:
            _, record = taskrec._card(cli.STATE, did)
            if record is None:
                sys.exit(f"Record unavailable. Check hub task show {did} --full.")
            print(taskrec.excerpt(st, did, record, item, after, offset))
        except ValueError as exc:
            sys.exit(str(exc))
        return
    _show_record(cli, st, did, full)


def _record_note(cli, st, did, args, closed):
    from core import taskrec
    progress = args[:1] == ["--progress"]
    if progress:
        args = args[1:]
    if not args:
        sys.exit(i18n.t("cli.task.note_usage"))
    args = cli.text_words(args)
    # the record is kept for the owner (the page shows it): his language whoever writes the line
    mark = i18n.tr(i18n.owner(), "cli.task.closed_mark") + " " if closed else ""
    line = taskrec.note(cli.STATE, st, did, cli.ME or cli.OUTSIDER or i18n.tr(i18n.owner(), "cli.task.note_by_owner"), mark + " ".join(args))
    assignment, own, seq, short = _write_receipt(cli, st, did, args, progress, line)
    _note_receipt(cli, st, own, seq, short, assignment, did, line)
    _record_receipt(cli, st, own, seq, short, assignment, did, line)


def record(cli, rest):
    # the task record (owner decision 2026-10-04: all present may write and read it, with overwrite control)
    from core import taskrec
    st, args = cli.current(), rest[1:]
    full = rest[0] == "show" and "--full" in args
    if full:
        args = [a for a in args if a != "--full"]
    ref = args[0] if args and (args[0] in st["delegations"] or args[0] in st["sessions"]) else None
    if ref:
        args = args[1:]
    from core import i18n
    did, closed = _resolve_record(cli, st, rest, args, ref)
    if rest[0] == "show":
        return _record_view(cli, st, did, full, args, ref)
    elif rest[0] == "note":
        _record_note(cli, st, did, args, closed)
    else:
        _amend_head(cli, st, did, args)


def submit(cli, rest):
    from core import notices, taskflow
    st = cli.current()
    if notices.finish(st) and os.environ.get("HUB_SCHEDULE_JOB"):
        sys.exit("Task outputs require a direct session.")
    declare = rest[0] == "result" and rest[-1] == "--no-open-work"

    def save_output(*args):
        seq = cli.put(*args)
        if seq is None and notices.finish(st):
            sys.exit("Output unconfirmed. Retry with the same input and value.")
        return None if seq in cli.REJECTED else seq

    try:
        taskflow.command(st, cli.ME, rest[:-1] if declare else rest, save_output, cli.current, cli.STATE, declare)
    except taskflow.Rejected as e:
        sys.exit(str(e))


def close_review(cli, rest):
    from core import ownerreview
    sender = None if cli.OUTSIDER or os.environ.get("HUB_SCHEDULE_JOB") else cli.ME
    ownerreview.close(rest[1], rest[3], sender, cli.current, cli.put, cli.REJECTED, cli.STATE)


def _print_completion(rest, fresh, seq, receipt, reviewed, taskflow, acceptance, repeat):
    task = fresh["delegations"].get(rest[1]) or {}
    if not (seq and fresh["seq"] >= seq and task.get("state") == "done" and task.get("success_seq") == receipt
            and task.get("flow_id") == reviewed["flow_id"] and taskflow.verified(fresh, task, acceptance["proof"])):
        sys.exit("Acceptance unconfirmed. Check the current report.")
    worker = fresh["sessions"][task["session"]]
    state = "handoff" if worker.get("closing") == "handoff" else worker["state"]
    verdict = "already accepted" if repeat else "accepted"
    print(f"Hub #{fresh['seq']}, {rest[1]} done, {verdict} report #{receipt}, Git verified, "
          f"{task['session']} {state}.")


def done(cli, rest):
    acceptance = {}
    if len(rest) > 2:
        from core import notices
        st = cli.current()
        if not notices.dependencies(st):
            sys.exit("task done --success requires a core with task after support")
        if len(rest) != 4 or not re.fullmatch(r"[1-9][0-9]{0,18}", rest[3]):
            sys.exit("Pass --success SEQ from the report you independently reviewed.")
        # Do not silently replace the reviewed receipt with a newer report.
        receipt = int(rest[3])
        if (st["delegations"].get(rest[1]) or {}).get("report_seq") != receipt:
            sys.exit("Report changed or unavailable. Review the current result before confirming.")
        acceptance["success"] = receipt
        reviewed = st["delegations"][rest[1]]
        if (reviewed.get("flow") or {}).get("verify"):
            from core import taskflow
            acceptance.update(taskflow.review_proof(st, reviewed, cli.ME, cli.OUTSIDER, os.environ.get("HUB_SCHEDULE_JOB")))
    confirm = "proof" in acceptance and notices.finish(st)
    repeat = confirm and reviewed["state"] == "done" and reviewed.get("success_seq") == receipt
    seq = st["seq"] if repeat else cli.put("delegation.done", rest[1], acceptance)
    if confirm and seq not in cli.REJECTED:
        fresh = cli.current()
        _print_completion(rest, fresh, seq, receipt, reviewed, taskflow, acceptance, repeat)


def spec(cli, rest):
    # spec mode (core/specmode.py): the owner in his terminal, or whoever raised the executor with his word (--for mN)
    from core import specmode
    src, words = cli.value_of(rest[3:], "--for")
    d = cli.current()["delegations"].get(rest[2]) or {}
    data = {"for": src} if src else {}
    if rest[1] == "accept" and specmode.is_open(d):
        path = specmode.abs_path(cli.STATE, d["spec"]["path"])
        try:   # what is on disk now is what is accepted: a copy and its sha256, before the fact
            data["pending"], data["sha256"] = specmode.accept_copy(cli.STATE, d["spec"]["path"])
        except OSError as e:
            sys.exit(i18n.t("cli.task.spec_unreadable", path=path, why=str(e)))
    seq = cli.put("delegation.spec_accepted" if rest[1] == "accept" else "delegation.spec_dropped", rest[2], data)
    if data.get("pending") and seq in cli.REJECTED:   # refused: the copy is nobody's (accepted — the core renames it)
        try:
            os.remove(specmode.abs_path(cli.STATE, data["pending"]))
        except OSError:
            pass
