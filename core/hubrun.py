"""`hub run`: a session's long command that the core runs outside the session's tree and outside the hub, up to 24 h
(owner decision 2026-11-11, spec attachments/hub-run/spec.md). It outlives the end of the turn, an executor's hand-in,
parking, `hub restart` (and `--now`), the restart of the hub by its OS service and a code update; when it ends the
session gets a core message with the exit code, the last lines of output and the path to the log.

This file is the fold: the RUN automaton's records in st["hub_runs"] (st["runs"] is the executors' rework queue),
the checks, the stop when the session goes, the outcome message. The process itself — core/runjobs.py (the daemon's
tick) and platforms/runwrap.py (the wrapper, which holds the deadline without the hub).

Events: run.requested (a session, entity = the session), run.stop_requested (entity = the run), core.run_started and
core.run_ended (the core only: a mailbox fact cannot forge the end of someone's run)."""
from core import coretext, forms, notices, passive, redact
from core.coretext import T
from core.machines import RUN, decide
from core.tools import Rejected

PER_SESSION = 4     # live runs of one session (a chosen limit, not a measure)
PER_HUB = 16        # live runs of the whole hub
MAX_LENGTH = 24 * 3600   # seconds: the longest run, and the default one
MIN_LENGTH = 60
SKEW = 300          # seconds the command's clock may be ahead of the core's when it computes until_at (and the
                    # command's 1 minute is checked by the command itself: the core takes half of it)
COMMAND_MAX = 64 * 1024   # characters of the command (more — a file and `hub run bash <file>`)
KEEP_ENDED = 20     # ended records of one session kept in the state (the events stay in the journal)
# the session will not read the outcome: its runs stop. Not "asleep" (a message wakes it, the outcome too) nor "parked";
# "retired" is an executor stopped (`hub session stop`) — handing in is held by closable while a run goes
GONE = ("retired", "closed", "removed", "failed")
LIVE = ("queued", "running", "stopping")
MODES = (None, "", "bypassPermissions")   # a session in another mode would get past its own limits outside itself

ONLY_SESSION = T("core.hubrun.only_session", "hub run is run from a session (HUB_SESSION): the owner has a terminal of "
                 "his own, a plugin or a module has none")
NOT_MINE = T("core.hubrun.not_mine", "a session starts only its own runs")
NO_SESSION = T("core.hubrun.no_session", "no session {name}")
SESSION_GONE = T("core.hubrun.session_gone", "session {name} is {state}: nobody would read the result")
MODE = T("core.hubrun.mode", "hub run runs outside your session's permissions (mode {mode}): only in bypassPermissions")
NO_COMMAND = T("core.hubrun.no_command", "no command: hub run '<command>' or hub run - (the command on stdin)")
LONG_COMMAND = T("core.hubrun.long_command", "the command is longer than {max} characters: put it into a file and run "
                 "hub run bash <file>")
NO_CWD = T("core.hubrun.no_cwd", "the folder of the run is an absolute path")
BAD_UNTIL = T("core.hubrun.bad_until", "the term of a run is from 1 minute to 24 hours (--until 90m, 6h, 24h or 18:30)")
TOO_MANY = T("core.hubrun.too_many", "{n} runs are already going: hub run list / hub run stop <id>")
TOO_MANY_HUB = T("core.hubrun.too_many_hub", "the hub already runs {n} commands with hub run — wait for one to end or "
                 "stop one (hub run list --all)")
STOP_WHO = T("core.hubrun.stop_who", "a run is stopped by its session, whoever raised it, the hub or the owner")

ENDED = T("core.hubrun.ended", "hub run {id} ended: {how} after {took} ({command}). Log: {log}")
LAST_LINES = T("core.hubrun.last_lines", "Last lines:")
HOW = {"exit": T("core.hubrun.how_exit", "exit {code}"),
       "timeout": T("core.hubrun.how_timeout", "stopped at its term"),
       "stopped": T("core.hubrun.how_stopped", "stopped by {by}"),
       "lost": T("core.hubrun.how_lost", "lost without a result (the machine restarted, or its process was killed)"),
       "not_started": T("core.hubrun.how_not_started", "not started: {error} — a run that must outlive a hub restart "
                        "is not possible here now; tell the hub")}
LEFTOVER = T("core.hubrun.leftover", " What it started may still run: its process group could not be checked.")
STOPPED_BY_CORE = T("core.hubrun.by_core", "the core")
FOR_JOB = T("core.hubrun.for_job", "It ran for schedule job {job}; session {voice}, which wrote its command, is gone, "
            "and the outcome comes to you (hub schedule list --full shows whose the job is).")


def runs(st):
    return st.get("hub_runs") or {}


def reader(run):
    """Who reads the run's outcome: its session, or the session a gone one's schedule job is handed to (to, _handed)."""
    return run.get("to") or run["session"]


def _handed(st, name, data):
    """A run asked for from the command of the session's own schedule job, not removed (schedule.from_own_job), names the job
    ({"job": id}). A session that went (GONE: an executor removed or handed in) gets it run when the job is handed to a
    live session (the job's session, `hub schedule retarget`): its outcome comes to that session ({"to": it}); otherwise
    it is refused as before. The job's command kept running after its writer went and only its `hub run` was refused: a
    daily job of a removed executor failed three days with nobody told (journal 15-17.12). The run still speaks as the
    writer (session: its HUB_SESSION, its limits; an older core rolled back to runs it as the writer, or stops it as
    gone) — never with the target's gates; the target's sleep, closing and own limits are not held by it (live_of)."""
    from core import schedule
    if data.get("sender") != name or not schedule.from_own_job(st, data):
        return {}
    jid = data["schedule_job"]
    if st["schedule"][jid]["state"] == "removed":   # a removed job's leftover process asks for nothing
        return {}
    if (st["sessions"].get(name) or {}).get("state") not in GONE:
        return {"job": jid}
    to = _heir(st, jid, name)
    return {"to": to, "job": jid} if to else {}


def _heir(st, jid, *gone):
    """The live session job jid is handed to, when it is none of the gone names (and the job is not removed) — or None."""
    job = (st.get("schedule") or {}).get(jid or "") or {}
    to = job.get("session") or ""
    if job.get("state") in (None, "removed") or to in gone or (st["sessions"].get(to) or {}).get("state") in (None, *GONE):
        return None
    return to


def rename(st, old, new):
    """A renamed session's runs go on and report to the new name (reducer._rename)."""
    for run in runs(st).values():
        for k in ("session", "to"):
            if run.get(k) == old:
                run[k] = new


def live_of(st, name):
    """The session's runs that are not over, oldest first."""
    return sorted((r for r in runs(st).values() if r["session"] == name and r["state"] in LIVE),
                  key=lambda r: r["ts"])


def attempt(d):
    """A fresh turn reading its own command's outcome continues the attempt which started it."""
    return d.get("run_attempt") or d.get("attempt_seq")


def waiting(st, sess, d):
    """Until actual reading, including the gap between a host write and the turn taking the result."""
    if not st or not notices.dependencies(st) or not st.get("hub_runs"):
        return []
    out = []
    for r in st["hub_runs"].values():
        if not r.get("run_attempt") or r["session"] != sess["name"] or r.get("worker_sid") != sess.get("session_id") \
                or r.get("task") != d["id"] or r["run_attempt"] != attempt(d):
            continue
        m = st["messages"].get(r.get("outcome")) or {}
        if r["state"] in LIVE or m and not m.get("read_seq") and m["state"] != "failed":
            out.append(r)
    return out


def _validate_task_binding(sess, msg, run, did):
    if run and (run.get("session") != sess["name"] or run.get("task") != did
                or run.get("worker_sid") != sess["session_id"] or run.get("run_attempt") != msg["run_attempt"]):
        return None
    return did


def bound_task(st, sess, msg):
    """Prove the requesting attempt before restoring a missing label or continuing a held task."""
    if msg.get("late_run"):
        return None
    run = runs(st).get(msg.get("hub_run"))
    did = msg.get("for_delegation")
    if not did and run and run.get("for_delegation") == sess.get("delegation"):
        did = run.get("for_delegation")
    d = st["delegations"].get(did) or {}
    if not (did and sess.get("session_id") and sess["session_id"] == msg.get("worker_sid")
            and sess.get("name") == msg.get("session") == d.get("session") and d.get("state") in ("working", "replied")
            and msg.get("run_attempt") and attempt(d) == msg["run_attempt"]):
        return None
    # A pruned command can still have a labelled, unread outcome.
    return _validate_task_binding(sess, msg, run, did)


def refresh(st, msg):
    """Revalidate both after completion and when a queued result is finally read."""
    if not msg.get("run_attempt") or not notices.dependencies(st) or msg.get("late_run"):
        return
    if did := bound_task(st, st["sessions"].get(msg["session"]) or {}, msg):
        msg["for_delegation"] = did
        return
    did = msg.pop("for_delegation", None) or (runs(st).get(msg["hub_run"]) or {}).get("task")
    msg["notice"]["parent"] = None
    msg["late_run"] = True
    coretext.prepend(msg, f"Earlier attempt #{msg['run_attempt']} of {did}, for information only.\n")


def checker(st, run, data):
    def check(guard):
        if guard == "may_run":
            return _may_run(st, run, data)
        if guard == "may_stop_run":
            return _may_stop(st, run, data)
        return None
    return check


def _may_run(st, run, data):
    if data.get("channel") != "session":
        return ONLY_SESSION
    name = run["session"]
    if data.get("sender") != name:
        return NOT_MINE
    sess = st["sessions"].get(name)
    if sess is None:
        return NO_SESSION.format(name=name)
    if sess["state"] in GONE and not run.get("to"):
        return SESSION_GONE.format(name=name, state=sess["state"])
    if sess.get("mode") not in MODES:
        return MODE.format(mode=sess.get("mode"))
    if len(live_of(st, name)) >= PER_SESSION:
        return TOO_MANY.format(n=PER_SESSION)
    if sum(r["state"] in LIVE for r in runs(st).values()) >= PER_HUB:
        return TOO_MANY_HUB.format(n=PER_HUB)
    return None


def _may_stop(st, run, data):
    from core import guards
    if guards.from_owner_or_hub(st, data) is None:
        return None
    sender = data.get("sender") if data.get("channel") == "session" else None
    sess = st["sessions"].get(run["session"]) or {}
    if sender and sender in (run["session"], run.get("to"), sess.get("raised_by")):
        return None
    return STOP_WHO


def _valid(data, ts):
    command = data.get("command")
    if not isinstance(command, str) or not command.strip():
        raise Rejected(NO_COMMAND)
    if len(command) > COMMAND_MAX:
        raise Rejected(LONG_COMMAND.format(max=COMMAND_MAX))
    cwd = data.get("cwd")
    if not isinstance(cwd, str) or not (cwd.startswith("/") or (len(cwd) > 2 and cwd[1] == ":")):
        raise Rejected(NO_CWD)
    until = data.get("until_at")
    # until != until: NaN; the range check takes inf and a huge int too (math.isfinite(10**400) raises)
    if isinstance(until, bool) or not isinstance(until, (int, float)) or until != until \
            or not ts + MIN_LENGTH / 2 < until <= ts + MAX_LENGTH + SKEW:
        raise Rejected(BAD_UNTIL)
    return command, cwd, min(float(until), ts + MAX_LENGTH)


def apply(st, ev, data, ctx):
    """run.requested / run.stop_requested / core.run_started / core.run_ended. ctx: new_message, chain(sess) — the
    turn's chain fields (root, re or for_delegation) the outcome message continues, insert(msg, run) — the outcome into
    the running turn when the core lets it in (reducer._run_into_turn)."""
    kind = ev["type"]
    if kind == "run.requested":
        name = ev.get("entity")
        if not isinstance(name, str):
            raise Rejected(NO_SESSION.format(name=name))
        run = {"id": f"run{ev['seq']}", "session": name, "state": RUN["initial"], **_handed(st, name, data)}
    else:
        run = runs(st).get(ev.get("entity") or "")
        if run is None:
            raise Rejected(RUN["said"]["absent"])
    to, todo, why = decide(RUN, run["state"], kind, checker(st, run, data))
    if to is None:
        raise Rejected(why)
    if "save" in todo:
        _save(st, run, data, ev, ctx)
    run["state"], run["since"] = to, ev["ts"]
    if "started" in todo:
        for k in ("how", "unit", "pgid", "born", "boot"):
            if data.get(k) is not None:
                run[k] = data[k]
        run["started_at"] = ev["ts"]
    if "stop" in todo:
        run["stop_by"] = _who(st, data)
    if "ended" in todo:
        _ended(st, ev, run, data, ctx)


def _save(st, run, data, ev, ctx):
    command, cwd, until = _valid(data, ev["ts"])
    sess = st["sessions"][run["session"]]
    if run.get("to"):
        _hand_to(st, run, run["to"])
    # A clock command can overlap a private assignment. Its future reader gets
    # only the job's outcome, never the running task's chain, log or attempt.
    own = not run.get("to") and not (run.get("job") and notices.dependencies(st))
    run.update(command=command, cwd=cwd, until_at=until, ts=ev["ts"], **(ctx["chain"](sess) if own else {}))
    if own and notices.run_delivery(st) and sess.get("state") == "busy" and sess.get("turn_seq"):
        # the turn that started it and that turn's task: its outcome may go into it while both hold (_ended)
        run.update(turn=sess["turn_seq"], **({"task": sess["delegation"]} if sess.get("delegation") else {}))
        _bind_attempt(st, run, sess)
    st.setdefault("hub_runs", {})[run["id"]] = run


def _bind_attempt(st, run, sess):
    d = st["delegations"].get(run.get("task")) or {}
    if notices.dependencies(st) and d.get("session") == run["session"] and d.get("attempt_seq") == run["turn"] \
            and d["state"] in ("working", "replied") and sess.get("session_id"):
        run.update(worker_sid=sess["session_id"], run_attempt=attempt(d))


def _who(st, data):
    if data.get("channel") == "session":
        return data.get("sender") or "?"
    return "owner" if data.get("owner") is True else str(data.get("sender") or "?")


def _hand_to(st, run, to):
    run["to"] = to
    if passive.enabled(st):
        run["reader_sid"] = st["sessions"][to].get("session_id")


def _handed_result(st, ev, run, data, sess):
    if run.get("reader_sid") and run["reader_sid"] != sess.get("session_id"):
        run["undelivered"] = "schedule reader replaced"
        return
    status = data.get("reason") or "lost"
    if status == "exit":
        status = f"exit {data.get('code')}"
    passive.keep(st, sess["name"], ev, f"schedule {run['job']} / {run['id']} ended ({status})")


def _ended(st, ev, run, data, ctx):
    for k in ("code", "reason", "by", "took", "tail", "log", "error", "leftover"):
        if data.get(k) is not None:
            run[k] = data[k]
    run["ended_at"] = ev["ts"]
    sess = st["sessions"].get(reader(run))
    bound = notices.dependencies(st) and run.get("run_attempt")
    if bound and (not sess or sess.get("session_id") != run["worker_sid"] or sess["state"] in GONE or run.get("quiet")):
        from core import delegations
        run["undelivered"] = "requesting session gone or replaced"
        delegations.trail(st, run["task"], delegations.BY_CORE,
                          f"{run['id']} result #{ev['seq']} ({run.get('reason') or 'lost'}), attempt #{bound}: {run['undelivered']}")
    elif sess is not None and sess["state"] not in GONE and not run.get("quiet"):
        _deliver(st, ev, run, data, sess, ctx, bound)
    _prune(st, run["session"])


def _deliver(st, ev, run, data, sess, ctx, bound):
    if run.get("job") and reader(run) != run["session"] and passive.enabled(st):
        _handed_result(st, ev, run, data, sess)
    else:
        # hub_run: which run it is the outcome of — a compaction's end puts a held one into its turn, an executor's stop
        # passes them on to its raiser in one note (reducer._runs_into_turn, _stopped_runs)
        msg = ctx["new_message"](st, f"m{ev['seq']}", reader(run), outcome(run, data, ev["ts"]), ev["ts"],
                                 origin=forms.ORIGIN_CORE, cause=forms.RUN, hub_run=run["id"], **_chain_now(st, run),
                                 notice={"kind": "core.run_ended", "id": run["id"], "turn": run.get("turn", run.get("requested_in")),
                                         "parent": run.get("for_delegation")})
        if bound and msg:
            run["outcome"] = msg["id"]
            msg.update(worker_sid=run["worker_sid"], run_attempt=bound, for_delegation=run["task"])
            refresh(st, msg)
        if msg and notices.run_delivery(st) and ctx.get("insert"):
            ctx["insert"](msg, run)


def _chain_now(st, run):
    """The chain of the turn that started the run; a task already closed is not reopened by the outcome."""
    out = {k: run[k] for k in ("root", "re") if run.get(k)}
    d = (st.get("delegations") or {}).get(run.get("for_delegation") or "")
    if d and d.get("session") == run["session"] and d.get("state") == "working":
        out["for_delegation"] = d["id"]
    return out


def took_text(seconds):
    seconds = max(0, int(seconds or 0))
    if seconds < 60:
        return f"{seconds} s"
    h, m = divmod(seconds // 60, 60)
    return f"{h} h {m} min" if h else f"{m} min"


def outcome(run, data, ts):
    reason = data.get("reason") or "lost"
    how = HOW.get(reason, HOW["lost"])
    by = data.get("by") or run.get("stop_by") or STOPPED_BY_CORE
    how = how.format(code=data.get("code"), by=by, error=str(data.get("error") or "")[:300])
    head = run["command"].strip().splitlines()[0][:120]
    took = data.get("took")
    took = took if isinstance(took, (int, float)) and not isinstance(took, bool) and 0 <= took <= 2 * MAX_LENGTH \
        else ts - (run.get("started_at") or run["ts"])
    text = ENDED.format(id=run["id"], how=how, took=took_text(took),
                        command=head, log=data.get("log") or "-")
    if data.get("leftover") == "unknown":
        text = coretext.join(text, LEFTOVER)
    if run.get("to"):
        text = coretext.join(text, " ", FOR_JOB.format(job=run.get("job") or "?", voice=run["session"]))
    tail = data.get("tail")
    if isinstance(tail, str) and tail.strip():
        text = coretext.join(text, "\n", LAST_LINES, "\n```\n", tail.rstrip("\n").replace("```", "'''"), "\n```")
    return text


def _prune(st, name):
    done = sorted((r for r in runs(st).values() if r["session"] == name and r["state"] == "ended"),
                  key=lambda r: r.get("ended_at") or r["ts"])
    for r in done[:-KEEP_ENDED]:
        del st["hub_runs"][r["id"]]


def follow(st, ev):
    """After every event: the runs of a session that went (GONE: an executor stopped, closed, removed, failed for good)
    or is no longer listed stop — nobody would read their outcome, and no message comes. An asleep or parked session
    keeps them: the outcome wakes it. A run of a job (not removed) handed to a live session goes on for it instead
    (_next_reader), outside the gone one's turn chain. Nothing to do without live runs."""
    if not st.get("hub_runs"):
        return
    for run in st["hub_runs"].values():
        if run["state"] not in ("queued", "running"):
            continue
        sess = st["sessions"].get(reader(run))   # a handed job's run: its target (its writer is gone from the start)
        bound = notices.dependencies(st) and run.get("worker_sid")
        if sess is None or sess["state"] in GONE or (bound and sess.get("session_id") != bound):
            to = None if bound else _next_reader(st, run, sess)
            if to:
                for k in ("root", "re", "for_delegation", "turn", "task"):   # no turn of the new reader's (_save)
                    run.pop(k, None)
                _hand_to(st, run, to)
                continue
            run.update(state="stopping", since=ev["ts"], stop_by="core", quiet=True)


def _next_reader(st, run, sess):
    """Who reads a job's run whose reader went (sess: its record): the live session the job is handed to (its writer
    removed mid-run: the job is that session's work now); a run already handed whose target went (an executor too) —
    whoever raised the target, while it is there. None — it stops as any run of a gone session. A run of no job (an
    older core's too) has none."""
    to = _heir(st, run.get("job"), run["session"], reader(run))
    up = (sess or {}).get("raised_by") or ""
    if to is None and run.get("to") and up not in (run["session"], reader(run)) \
            and (st["sessions"].get(up) or {}).get("state") not in (None, *GONE):
        to = up
    return to


def rows(st, name):
    """The live runs whose outcome the session reads, as rows of its background (core/views.py, the page and `hub show`):
    its own and a gone writer's runs of jobs handed to it (reader)."""
    mine = sorted((r for r in runs(st).values() if reader(r) == name and r["state"] in LIVE), key=lambda r: r["ts"])
    return [{"id": r["id"], "kind": "run", "title": "hub run: " + redact.mask_head(r["command"].strip().splitlines()[0], 80),
             "since": r.get("started_at") or r["ts"], "until_at": r["until_at"]} for r in mine]
