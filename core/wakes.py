"""Words to an executor that is awake, or asleep the way any message wakes (asleep after its task was closed, parked).
One that handed in (retired) has its own path, reducer._raiser_wakes. The raiser's words to a sleeping one raise a
process, so they take a place as a wake of a retired one does: the same ceilings, budget and queue. Otherwise a raiser
with all its places taken got one more executor by writing to a sleeping one."""
from core import executors, guards, machines, minihub, taskabout, tools
from core.tools import Rejected

WAITS = object()   # letter: the words took the queue, nothing is delivered now
SENDER_FIELDS = ("schedule_job",)   # what a queued letter keeps of its event besides the text, the files and the task


def counted(st, data, sess):
    """The words (or a bare wake) are its raiser's and would raise a process for a sleeping executor. The owner and the hub
    decide for themselves; anyone else's letter (an answer it waits for) wakes it as before. Words passed on as the owner's
    (`--for`) are only the hub's to pass on: the raiser's are refused at once (tools.relayed_word), not from the queue."""
    raiser = st["sessions"].get(data.get("sender") or "") or {}
    return bool(sess) and sess["state"] in machines.SLEEP and not executors.dormant(sess) and minihub.runner(sess) \
        and data.get("channel") == "session" and data["sender"] == sess.get("raised_by") and raiser.get("kind") != "hub" \
        and not data.get("for")


def bare(st, ev, data, sess):
    """`hub session wake` without a text: nothing to wait in the queue with, so with no place it is refused."""
    from core import reducer
    if not counted(st, data, sess):
        return
    reducer._wake_gate(st, sess, direct=False)
    _, wait = reducer._wake_wait(st, ev, data["sender"], sess, {})
    if wait:
        raise Rejected(reducer.WAKE_WAITS.format(name=sess["name"], wait=wait))


def letter(st, ev, data, sess, queued):
    """Words to an executor that did not hand in and fall asleep: the closed task they take back to work (`--about`), None,
    or WAITS: they took the queue. queued - they come from it (reducer._wake_ready), checked before."""
    from core import delegations, reducer
    about, reopen = data.get("wake") and data.get("about"), None
    free = sess["state"] in ("idle", "starting", *machines.SLEEP)
    if about and queued:
        # its closed task is taken back now, not when it was queued; mid-turn (someone else woke it) it is a plain letter
        reopen = reducer._wake_task(st, data, sess, direct=False) if free else None
    elif about:
        reopen = _rework(st, data, sess, free)
    if not queued and counted(st, data, sess) and (data.get("fyi") is not True or reducer.fyi_wakes(sess)) \
            and _queue(st, ev, data, sess, reopen or str(data.get("about") or "").strip()):
        return WAITS
    if reopen:   # the task's record says why it is in progress again
        delegations.trail(st, reopen, delegations.BY_CORE, reducer.TRAIL_WOKEN.format(
            name=sess["name"], text=str(data.get("text") or "")[:200]))
    return reopen


def _rework(st, data, sess, free):
    """A wake with --about of an executor awake still (a hub's executor stays so for half an hour after its report,
    another's for two minutes), or asleep the way any message wakes: it takes the closed task back to work all the same —
    a personal hub closed its executor's task and woke it in that time, the task stayed closed and the second round's
    result reached nobody (the week's journal: 19 such wakes). Who may is who wakes a sleeper (_wake_who: a direction's
    raiser is not); anyone else's wake stays a letter."""
    from core import reducer
    name, reopen = sess["name"], None
    direct = tools.from_owner(data) or (st["sessions"].get(data.get("sender") or "") or {}).get("kind") == "hub"
    raiser = data.get("channel") == "session" and guards.from_hub_owner_or_raiser(
        st, {**data, **reducer._target(st, sess)}) is None
    if direct or raiser:
        reopen = reducer._wake_task(st, data, sess, direct=direct)
    if reopen and not free:
        # mid-turn (or at a form): that turn's late output would answer the rework before it is read; refused with
        # the reason, not a letter whose result reaches nobody — wake it again after the turn. Starting is no turn
        # yet: brought back (hub session revive) and woken at once, the week's journal has it
        raise Rejected(reducer.WAKE_REFUSED.format(name=name, why=guards.NOT_FREE.format(state=sess["state"])))
    if raiser and not direct and not reopen:
        _known(st, data, name)
    return reopen


def _known(st, data, name):
    """--about by the raiser of a task it cannot take back (not its, not this executor's, archived): the same hint as for
    a sleeper that handed in (reducer._raiser_terms), not a letter the raiser takes for a rework under way. One it handed
    in goes on as before (_followup); an open one (by any of its ids) takes the words as an addition."""
    from core import reducer
    about, mine = str(data["about"]).strip(), reducer.reworkable(st, name, data["sender"])
    if about not in mine and not any(
            d["session"] == name and d["state"] in ("working", "waiting-owner")
            and about in (d["id"], d.get("for"), d.get("message")) for d in st["delegations"].values()):
        raise Rejected(reducer.WAKE_REWORK.format(name=name, ids="|".join(mine[-3:])) if mine
                       else reducer.WAKE_NO_TASK.format(name=name))


def _queue(st, ev, data, sess, about):
    """True: no place, the words wait in the executor queue and are delivered from it once (reducer._wake_ready)."""
    from core import reducer
    me = data["sender"]
    if not data.get("wake"):
        taskabout.route(st, data, sess["name"], "")   # a number that is no task of its is refused now, not from the queue
    reducer._wake_gate(st, sess, direct=False)
    live, wait = reducer._wake_wait(st, ev, me, sess, st["delegations"].get(about) or {})
    if not wait:
        return False
    reducer._queue_wake(st, ev, data, sess, about, minihub.on(st, st["sessions"].get(me)), live, wait,
                        letter=f"m{ev['seq']}", plain=not data.get("wake"),
                        **{k: data[k] for k in SENDER_FIELDS if data.get(k)})
    return True


def as_letter(st, sess, by, w):
    """What the queue delivers (the event's data, reducer._wake_ready) for the entry w of raiser by: a plain letter goes as it
    was sent, not as a wake, unless the executor handed in meanwhile (only a wake raises that one)."""
    data = {"to": sess["name"], "text": w["text"], "wake": True, "about": w["about"], "channel": "session", "owner": False,
            "sender": by, **{k: w[k] for k in ("attachments", *SENDER_FIELDS) if w.get(k)}}
    if not w.get("plain") or executors.dormant(sess):
        return data
    del data["wake"]
    try:
        taskabout.route(st, data, sess["name"], "")
    except Rejected:   # its task closed while the letter waited: the words still arrive, about no task
        del data["about"]
    return data


def queued_letter(st, seq):
    """The executor whose queue entry is the letter of event seq, or None (`hub send` says where the letter is)."""
    return next((n for n, r in (st.get("runs") or {}).items() if (r.get("wake") or {}).get("letter") == f"m{seq}"), None)
