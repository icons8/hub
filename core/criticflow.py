"""The critic's requests in the core's state (spec d3173829 §3): `hub critic` puts critic.requested; the core takes it
(or refuses: off, late, the asker busy with another), the daemon picks the model and the session (critic.routed) — the
core gives the critic its brief as a core message and binds the answer to the turn that brief started; the daemon writes
the end (critic.answered / critic.failed), which the command waits for in the journal. critic.cancelled — the command
was stopped. One request per asking session at a time; the critic falls asleep after each.

st["critics"][id] = {id, by, session, draft, evidence, task, folder, ts, deadline, state, brief, model, effort, engine,
                     instead, spare, round, text | why}
state: requested → running → answered | failed | cancelled."""
import sys

from core import critic, forms, i18n
from core.coretext import T
from core.tools import Rejected

OPEN = ("requested", "running")
KEEP = 20   # ended requests kept (a late event of one is recognized, not taken for a new one)
TIMER = "critic:"

REFUSED_LATE = T("core.critic.late", "the hub did not take the request in {s} s (is it running? hub status)")
REFUSED_BUSY = T("core.critic.busy", "the critic is busy with your {draft} — wait for its answer")
REFUSED_WHO = T("core.critic.who", "a critic is asked for by a session or from the owner's terminal")
REFUSED_CRITIC = T("core.critic.own", "a critic runs no hub command: put what you would do into your answer")
REFUSED_NAME = T("core.critic.name", "the names critic-… are the critics' (core/critic.py): pick another name")
REFUSED_CANCEL =T("core.critic.cancel_who", "a critic request is cancelled by the session that asked for it")
STOPPED = T("core.critic.stopped", "stopped by the owner")
TIMED_OUT = T("core.critic.timeout", "the critic did not answer in {minutes} min")
TOO_LONG = T("core.critic.too_long", "[the critic's answer is cut here: {n} of its {whole} characters]")
EMPTY = T("core.critic.empty", "the critic's turn ended with no answer")


def requests(st):
    return st.setdefault("critics", {})


def open_of(st, by):
    """The open request of an asking session, or None."""
    return next((r for r in requests(st).values() if r["by"] == by and r["state"] in OPEN), None)


def running_of(st, session):
    """The open request a critic session works on, or None."""
    return next((r for r in requests(st).values() if r.get("session") == session and r["state"] in OPEN), None)


def from_critic(st, data):
    sender = data.get("sender")
    return data.get("channel") == "session" and critic.is_critic(sender) and \
        bool((st["sessions"].get(sender) or {}).get("critic"))


def executor_name(name):
    """The name `hub task run` was given; critic-… stops the command here, before its fact is put: taken into the queue, it
    failed hours later, at its start. Not a rule of the fold (refusal): a journal in which an earlier core took such a
    request folds as it was lived."""
    if critic.is_critic(name):
        sys.exit(i18n.t("core.critic.name"))
    return name


def refusal(st, kind, data, entity=None):
    """A critic runs no hub command (spec §5): every fact a critic session puts is refused, whatever it is. The names
    critic-… are the critics': no other session is made or renamed into one (it would take the place of a critic)."""
    if from_critic(st, data):
        return REFUSED_CRITIC
    rec = st["sessions"].get(entity) or {} if kind == "session.requested" else {}
    if kind == "session.requested" and critic.is_critic(entity) \
            and not (data.get("critic") and data.get("channel") == "core") \
            and not (rec.get("critic") and rec.get("state") not in ("removed", "closed", "failed")):
        return REFUSED_NAME   # waking a critic that is there is its own record's; a critic gone leaves the name to the core
    if kind == "session.renamed" and (critic.is_critic(data.get("to"))
                                      or (st["sessions"].get(entity) or {}).get("critic")):
        return REFUSED_NAME   # nor a critic out of one: renamed, it would no longer be known as one by its facts; an
        # owner's session from before that took such a name is renamed away (the core's refusal tells to)
    return None


def _asker(st, data):
    """The session that asks: the one the command ran in; from the owner's terminal — the hub."""
    if data.get("channel") == "session" and data.get("sender") in st["sessions"]:
        return data["sender"]
    if data.get("channel") in ("cli", "web") or data.get("owner"):
        return next((s["name"] for s in st["sessions"].values() if s.get("kind") == "hub"
                     and s["state"] != "removed"), None)
    return None


def _prune(st):
    ended = sorted((r for r in requests(st).values() if r["state"] not in OPEN), key=lambda r: r["ts"])
    for r in ended[:-KEEP] if len(ended) > KEEP else []:
        requests(st).pop(r["id"], None)


def fold(st, ev, data, actions, ctx):
    """critic.* events."""
    kind, rid = ev["type"], ev.get("entity")
    if kind == "critic.requested":
        return _requested(st, ev, data, actions)
    req = requests(st).get(rid)
    if kind == "critic.cancelled":
        if not req:
            raise Rejected("no such critic request")
        if data.get("channel") != "core" and _asker(st, data) != req["by"]:
            raise Rejected(REFUSED_CANCEL)
        if req["state"] in OPEN:
            _end(st, ev, req, "cancelled", actions, ctx)
        return
    if data.get("channel") != "core":
        raise Rejected("the core's fact")
    if not req or req["state"] not in OPEN:
        return   # a late end of a request that is over: nothing to change
    if kind == "critic.routed":
        return _routed(st, ev, data, req, actions, ctx)
    if kind == "critic.answered":
        req["text"], req["who"] = data.get("text") or "", data.get("who")
        return _end(st, ev, req, "answered", actions, ctx)
    if kind == "critic.failed":
        req["why"] = data.get("why")
        return _end(st, ev, req, "failed", actions, ctx)


def _requested(st, ev, data, actions):
    if ev["ts"] > float(data.get("accept_by") or ev["ts"]):
        raise Rejected(REFUSED_LATE.format(s=critic.ACCEPT))   # the command has gone on without it (spec §3)
    by = _asker(st, data)
    if not by:
        raise Rejected(REFUSED_WHO)
    busy = open_of(st, by)
    if busy:
        raise Rejected(REFUSED_BUSY.format(draft=busy["draft"]))
    rid = ev["entity"]
    if rid in requests(st):
        raise Rejected("this critic request is already taken")
    requests(st)[rid] = {"id": rid, "by": by, "session": critic.session_name(by), "draft": data.get("draft"),
                         "evidence": list(data.get("evidence") or []), "task": data.get("task"),
                         # --dir, or the asking session's own folder (spec §6)
                         "folder": data.get("folder") or (st["sessions"].get(by) or {}).get("cwd"), "ts": ev["ts"],
                         # named by --dir (a session's command puts a folder only then); else it is only the default
                         "dir": bool(data.get("folder")) and (bool(data.get("dir")) or data.get("channel") == "session"),
                         # the command's own deadline, never past the core's (a fact put past the command)
                         "deadline": min(float(data.get("deadline") or ev["ts"] + critic.TIMEOUT),
                                         ev["ts"] + critic.TIMEOUT + critic.ACCEPT), "state": "requested"}
    _prune(st)
    actions.append({"do": "critic_route", "id": rid})


def _routed(st, ev, data, req, actions, ctx):
    """The daemon picked the model and the session: the session gets it (a new conversation — a new id and its
    folders; the same — a round), then the brief as a core message."""
    from core import reducer
    name = data.get("session") or req["session"]
    sess = st["sessions"].get(name)
    if not sess or not sess.get("critic"):
        raise Rejected(f"{name} is not a critic session")
    def launch():
        return [sess.get(k) for k in ("model", "effort", "session_id", "cwd")] + [list(sess.get("critic_dirs") or [])]
    was = launch()
    sess.update(model=data["model"], effort=data.get("effort") or critic.EFFORT, engine=data["engine"],
                critic_dirs=list(data.get("dirs") or []), critic_key=data.get("key"),
                cwd=data.get("folder") or req["folder"], raised_by=req["by"])
    if data.get("session_id") and data["session_id"] != sess.get("session_id"):
        sess["session_id"], sess["has_history"] = data["session_id"], False   # a new conversation (spec §7)
    if launch() != was:
        reducer._respawn(sess)   # a live process takes the new model, folders or conversation at its next start
    req.update(state="running", session=name, model=data["model"], effort=sess["effort"], engine=data["engine"],
               round=int(data.get("round") or 1), spare=bool(data.get("spare")))
    req.pop("closing", None)   # a request routed again to the spare model waits for that answer
    sess["critic_round"] = req["round"]
    if data.get("instead"):
        req["instead"] = data["instead"]
    req["brief"] = mid = f"m{ev['seq']}k"
    # the paths as the critic may open them (core/criticscope.request), not as the command wrote them
    ctx["new_message"](st, mid, name, critic.brief(req["id"], data.get("draft") or req["draft"],
                                                   data.get("evidence") or req["evidence"], req.get("task"),
                                                   sess["cwd"], req["round"], empty=bool(data.get("empty"))),
                       ev["ts"], origin=forms.ORIGIN_CORE)


def _end(st, ev, req, state, actions, ctx):
    """The request is over: its brief, if still in the queue, is dropped; the critic falls asleep — at once if free,
    after its turn is interrupted if busy."""
    from core import reducer
    req["state"], req["ended"] = state, ev["ts"]
    msg = st["messages"].get(req.get("brief") or "")
    if msg and msg["state"] in ("queued", "aside"):
        reducer._msg_move(msg, "_fail", ev["ts"])
    sess = st["sessions"].get(req.get("session") or "")
    if not sess:
        return
    if sess["state"] in ("busy", "dialog"):
        actions.append({"do": "interrupt", "session": sess["name"]})
        sess["critic_sleep"] = True   # asleep once the interrupted turn stops (after_turn)
    elif sess["state"] == "starting":
        sess["critic_sleep"] = True   # asleep once it is up (after_turn on session.started)
    else:
        _sleep(st, ev, sess, actions)


def _sleep(st, ev, sess, actions):
    from core import reducer
    sess.pop("critic_sleep", None)
    if sess["state"] == "idle" and not any(m["session"] == sess["name"] and m["state"] in ("queued", "typing")
                                           for m in st["messages"].values()):
        reducer._session_event(st, {"type": "_sleep", "entity": sess["name"], "ts": ev["ts"], "seq": ev["seq"]}, {},
                               actions)


def on_result(st, ev, data, actions):
    """A critic's turn result: the answer of the request whose brief started this turn; a cut by the account (a limit,
    a lost sign-in) — the spare model once; another error, an empty or too long answer — a failure. The daemon writes
    the end (the critic_done action): the command reads it in the journal."""
    from core import reducer
    sess = st["sessions"].get(ev.get("entity")) or {}
    if not sess.get("critic"):
        return
    req = running_of(st, sess["name"])
    if not req or req["state"] != "running" or req.get("closing"):
        return   # an ended request's critic falls asleep when its turn stops (after_turn)
    if req.get("brief") not in reducer._took(sess) and sess.get("turn_marker") != req.get("brief"):
        return   # a turn on someone else's words alone (the owner wrote to it, the brief came later): not the answer;
        # a brief read together with them (turn_also), or put into the turn (its marker), is the turn's
    text = (data.get("text") or "").strip()
    if reducer._account_cut(sess, data) and not req.get("spare"):
        req["closing"] = True
        actions.append({"do": "critic_route", "id": req["id"], "spare": True, "why": text.splitlines()[-1][:200]
                        if text else ""})
        return
    req["closing"] = True
    if data.get("is_error"):
        return actions.append(_done(req, "failed", why=text.splitlines()[-1][:300] if text else EMPTY))
    if not text:
        return actions.append(_done(req, "failed", why=EMPTY))
    # an answer longer than the journal keeps (journal.TEXT_MAX) is given as far as it is kept, with the cut said —
    # only by the host's mark: the hosts that cut without one (journal.OLD_CUT) are older than critics
    tail = "\n\n" + TOO_LONG.format(n=len(data.get("text") or ""), whole=data["cut"]) if data.get("cut") else ""
    actions.append(_done(req, "answered", text=(data.get("text") or "") + tail, who=who(req)))


def on_down(st, ev, data, actions):
    """A critic that cannot work its request: its spawn failed (host.error — a host without critics, no program), or
    its session ended for good (failed, closed, removed). The request fails at once with the reason, not at its
    deadline."""
    sess = st["sessions"].get(ev.get("entity")) or {}
    req = running_of(st, sess.get("name")) if sess.get("critic") else None
    if not req or req.get("closing"):
        return
    if ev["type"] == "host.error" and data.get("do") not in (None, "spawn"):
        return
    if ev["type"] != "host.error" and sess.get("state") not in ("failed", "closed", "removed"):
        return
    req["closing"] = True
    why = str(data.get("error") or data.get("why") or sess.get("state") or "")
    actions.append(_done(req, "failed", why=T("core.critic.down", "the critic could not work: {why}")
                         .format(why=why.splitlines()[-1][:300] if why else "?")))


def after_turn(st, ev, actions):
    """turn.stopped of a critic (the session is free now): asleep if its request ended while it worked (_end), or if no
    request of it is open — a turn on the owner's words after the answer is not left running for hours."""
    sess = st["sessions"].get(ev.get("entity")) or {}
    if not sess.get("critic") or sess["state"] != "idle":
        return
    # on its start only the mark sleeps it: the owner may have woken it to read or to write to it
    if sess.get("critic_sleep") or ev["type"] == "turn.stopped" and not running_of(st, sess["name"]):
        _sleep(st, ev, sess, actions)


def on_interrupt(st, ev, data, actions):
    """The owner stopped a critic at work («Stop»): the request fails with that reason."""
    from core import tools
    sess = st["sessions"].get(ev.get("entity")) or {}
    req = running_of(st, sess.get("name")) if sess.get("critic") else None
    if req and req["state"] == "running" and not req.get("closing") and tools.from_owner(data):
        req["closing"] = True
        actions.append(_done(req, "failed", why=STOPPED))


def _done(req, state, **data):
    return {"do": "critic_done", "id": req["id"], "state": state, **data}


def who(req):
    """The header's «who»: the model, the effort, the session; the spare model says what it stands in for."""
    label = critic.label(req.get("model"))
    out = f"{label} · {req.get('effort')} · {req.get('session')}"
    return out + (f" (instead of {req['instead']})" if req.get("instead") else "")


def pending(st):
    """The open requests' deadlines: hubd fires critic:<id> at each (core/reducer.pending_timers)."""
    return [(r["deadline"], TIMER + r["id"], 0) for r in requests(st).values()
            if r["state"] in OPEN and not r.get("closing")]


def on_timer(st, ev, actions):
    req = requests(st).get(str(ev.get("entity"))[len(TIMER):])
    if req and req["state"] in OPEN and not req.get("closing"):
        req["closing"] = True
        actions.append(_done(req, "failed", why=TIMED_OUT.format(minutes=critic.TIMEOUT // 60)))
