"""What was put into a running turn and the session did not read goes back to where it waited.

An insertion mid-turn (reducer._into_turn, _rush, _run_into_turn) is "delivered" as soon as it is typed; the session reads it
between steps, and until a turn.started names it (its mark, `also`) it is in the session's inserted_unread. An "FYI" that
rode in the same input is named by nobody: it is read, or not, with its carrier (_carrier). Two things leave an insertion
unread: the host could not type it (host.error), or the process went with its stdin. It stood "delivered" in both: the owner's
word came while a full restart was ending the turn, the session never saw it and nobody was told. Now it goes back to the
queue with the age it had (an "FYI" - aside), and the next process gets it.

A turn's end is not that sign. Claude Code reports nearly every reading, but a line typed in the first second or two of a
turn may be read with no word of it (2 of 1399 insertions of a week): brought back when the process goes half an hour later,
it would come twice. So with the turn's end the list is dropped (left). Only what the core itself put in behind a step
(core/fyistep.py: 580 of 580 reported) waits on in stdin_left, for the next turn to name it or the process to go.

HOLD on the session: nothing is put into this turn any more. After an insertion the host refused (each event would try it
again), and from the core's start until the process of a busy session is known: its own processes ended with the hubd of
before, and the reconcile that says so comes after the first events. The queue keeps the message meanwhile; a tmux
session outlives hubd and is not held. The mark ends with the turn or the process.

By a core that says so in core.started (MARK): a journal of an earlier one, folded again, keeps its deliveries, or its old
words would be typed once more. What fyistep put in goes back without it too: that core did so."""
from core import chain
from core.dispatch import NEXT
from core.machines import GAVE_UP, LIVE, MAX_ATTEMPTS

MARK = "insert_back"
HOLD = "insert_hold"


def read(data):
    """The messages a turn.started says the session read: its mark and those of the same input."""
    return {mid for mid in (data.get("marker"), *(data.get("also") or [])) if mid}


def started(st, data):
    """core.started, before the reconcile. Kept with the seq of this start (as core/queuebatch.started: a core rolled back
    to leaves the field in its snapshots but moves started_seq on)."""
    for sess in st["sessions"].values():
        sess.pop(HOLD, None)
        if data.get(MARK) and data.get("host") != "tmux" and sess["state"] in chain.BUSY:
            sess[HOLD] = True
    if data.get(MARK):
        st[MARK] = st["started_seq"]
    else:
        st.pop(MARK, None)


def on(st):
    return MARK in st and st[MARK] == st.get("started_seq")


def unread(st, msg):
    """msg has just been put into its session's turn, with the "FYI" lines that ride in the same input (reducer._ride).
    The snapshot says "inserted, not read yet" of what is in this list (core/snapcut.py), a stop of an executor withdraws it."""
    from core import spoken
    sess = st["sessions"].get(msg["session"])
    if sess is None:
        return
    rode = [m for m in st["messages"].values() if m.get("with") == msg["id"]]
    sess.setdefault("inserted_unread", []).extend([msg["id"], *(m["id"] for m in rode)])
    for m in rode if on(st) else ():
        m["rode_with"] = msg["id"]   # _pump takes `with` off as soon as the carrier is delivered
    spoken.on_turn(st, sess, [msg], False)   # the turn may read it with no turn.started of its own


def _carrier(m):
    """The message whose mark says that m was read: what it was typed with, or itself."""
    return m.get("in_step") or m.get("rode_with") or m["id"]


def _unread(st, sess):
    """The insertions of this session no turn.started has named; on a journal without MARK those of core/fyistep.py alone."""
    ids = [*(sess.get("inserted_unread") or ()), *(sess.get("stdin_left") or ())]
    return [m for m in map(st["messages"].get, ids) if m and m["session"] == sess["name"] and m["state"] == "delivered"
            and _carrier(m) in ids and (m.get("in_step") or on(st))]


def _back(sess, m, ts):
    from core import reducer
    reducer._msg_move(m, "_unread_back", ts)
    for key in ("injected", "delivered_at", "in_step", "rode_with", "fyi_note"):
        m.pop(key, None)
    if m.get("fyi"):
        reducer._msg_move(m, "_aside", ts)
    _task_off(sess, m.get("delegation"))


def _task_off(sess, did):
    """An urgent task put into the turn made its result the task's answer (reducer._rush): the turn never saw it."""
    if not did:
        return
    also = [d for d in sess.get("also_tasks") or () if d != did]
    if sess.get("delegation") == did:
        sess["delegation"] = also.pop(0) if also else None
    if "also_tasks" in sess:
        sess["also_tasks"] = also
        if not also:
            del sess["also_tasks"]


def untask(st, sess):
    """session.exited, before the core writes down what was cut: the turn's task is not one it never read."""
    for m in _unread(st, sess):
        _task_off(sess, m.get("delegation"))


def reads(st, sess, data):
    """turn.started names what Claude Code took from its stdin: of what an ended turn left there (stdin_left), too."""
    named = read(data)
    if sess.get("inserted_unread"):
        _keep(sess, "inserted_unread", [i for i in sess["inserted_unread"] if i not in named])
    if sess.get("stdin_left"):
        _keep(sess, "stdin_left", [i for i in sess["stdin_left"] if i not in named
                                   and _carrier(st["messages"].get(i) or {"id": i}) not in named])


def _keep(sess, key, ids):
    """A session's list of unread insertions; an empty one is no key at all."""
    sess.pop(key, None)
    if ids:
        sess[key] = ids


def failed(st, ev, kind, data, actions, ctx):
    """host.error of an insertion: the message and the "FYI" that rode with it wait again, for the end of the turn or the
    next process. Its attempts go on: past the last it is not delivered, as any message."""
    if kind == "host.error" and data.get("do") == "type" and on(st):
        sess = st["sessions"].get(ev.get("entity")) or {}
        mine = [m for m in _unread(st, sess) if _carrier(m) == data.get("message")]
        if any(m["id"] == data["message"] and m["attempt"] == data.get("attempt") for m in mine):
            _refused(st, sess, mine, ev, data)   # otherwise read, withdrawn or typed again since: a stale fact
    return NEXT


def _refused(st, sess, mine, ev, data):
    from core import reducer
    for m in mine:
        _back(sess, m, ev["ts"])
        if m["id"] == data["message"] and m["attempt"] >= MAX_ATTEMPTS:
            reducer._msg_move(m, "_fail", ev["ts"])
            m["reason"] = GAVE_UP
    for key in ("inserted_unread", "run_unread", "stdin_left"):
        if key in sess:
            _keep(sess, key, [i for i in sess[key] if (st["messages"].get(i) or {}).get("state") == "delivered"])
    if sess["state"] in chain.BUSY:
        sess[HOLD] = True


def left(st, sess, kind, data, to, ts):
    """The turn ended, or the process did (reducer._session_move). With the process went its stdin: what it had not read
    goes back. One let go (the owner takes the session) may still end its step and read what its stdin holds: its exit or
    the next process tells, the lists wait for it."""
    new, gone = _went(kind, data)
    waiting = _unread(st, sess)
    if waiting and to not in LIVE and not gone:
        return
    sess.pop("steps", None)   # core/fyistep.py: the steps the turn stood on
    sess.pop(HOLD, None)
    for m in waiting if gone else ():
        _back(sess, m, ts)
    _keep(sess, "stdin_left", [m["id"] for m in waiting if m.get("in_step")] if not gone else [])
    ids = sess.pop("inserted_unread", None)
    if new:
        sess.pop("stdin_unread", None)   # no line of the old stdin is read any more
    elif ids:
        sess["stdin_unread"] = True   # the same process may start the next turn on it: queuebatch waits for that turn
    if new or data.get("source") == "clear":
        _runs_back(st, sess, ts)   # and /clear: a new Codex thread, the old one's input is gone


def _went(kind, data):
    """(a new process or none: the exit or the start says so; the process went: that, or it is ending)."""
    new = kind == "session.exited" or kind == "session.started" and data.get("source") not in ("clear", "compact")
    return new, new or kind == "session.ended"


def _runs_back(st, sess, ts):
    """The process of a Codex session went (it crashed, it was relaunched - at the end of the turn too) or /clear began
    a new thread before Codex read the run outcomes the core put into its turn (run_unread): they go back to the queue,
    as they would have waited without the insertion. An executor's stop withdraws them before this
    (session.stop_requested): nobody will read them."""
    for mid in sess.pop("run_unread", None) or ():
        m = st["messages"].get(mid)
        if m and m["session"] == sess["name"] and m["state"] == "delivered":
            _back(sess, m, ts)


def withdraw(st, sess, ts):
    """An executor is stopped: what the core put into its turn by itself (core/fyistep.py) and it has not read goes the way
    of its queue (to whoever raised it). Returned: the other insertions of its turn - words pushed into it by a person or
    the watchdog, withdrawn with it as before."""
    own = {m["id"] for m in st["messages"].values() if m.get("in_step") and m["session"] == sess["name"]}
    for m in [m for m in _unread(st, sess) if m["id"] in own]:
        _back(sess, m, ts)
    sess.pop("stdin_left", None)
    return [i for i in sess.pop("inserted_unread", None) or () if i not in own]
