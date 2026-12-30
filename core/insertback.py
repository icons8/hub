"""A message put into a running turn that the session did not read goes back to its queue.

An insertion mid-turn (reducer._into_turn) is "delivered" as soon as it is typed; the session reads it between steps, and
until a turn with its mark it is in the session's inserted_unread. Two things end it unread: the host could not type it
(host.error), or the process went with its input. It used to stay "delivered" in both: the owner's word came while a full
restart was ending the turn, the session never saw it and nobody was told.

HOLD on the session: nothing is put into this turn any more. After an insertion the host refused (each event would try it
again), and from the core's start until the process of a busy session is known: its own processes ended with the hubd of
before, and the reconcile that says so comes after the first events. The queue keeps the message meanwhile; a tmux
session outlives hubd and is not held. The mark ends with the turn or the process.

Only in the journal of a core that does so (core.started insert_back): an older one, folded again, keeps its deliveries,
or its old words would be typed once more."""
from core import chain
from core.dispatch import NEXT
from core.machines import GAVE_UP, MAX_ATTEMPTS

MARK = "insert_back"
HOLD = "insert_hold"


def read(data):
    """The messages a turn.started says the session read: its mark and those of the same input."""
    return {mid for mid in (data.get("marker"), *(data.get("also") or [])) if mid}


def started(st, ev, kind, data, actions, ctx):
    """core.started, before the reconcile."""
    if kind == "core.started":
        st.pop(MARK, None)
        if data.get(MARK):
            st[MARK] = True
            _hold(st, data)
    return NEXT


def _hold(st, data):
    if data.get("host") != "tmux":
        for sess in st["sessions"].values():
            if sess["state"] in chain.BUSY:
                sess[HOLD] = True


def unread(st, msg):
    """An insertion mid-turn is "delivered" as soon as it is typed, but Claude Code reads it only between steps: until a
    turn with its mark starts it is unread (the session's inserted_unread). The snapshot says so on the message
    ("inserted, not read yet", views); a stop of an executor withdraws such lines (reducer._stop_requested); the end of
    the turn clears the list, so it does not grow; a new process or none returns them to the queue (left)."""
    from core import spoken
    sess = st["sessions"].get(msg["session"])
    if sess is not None:
        # and the "FYI" lines that rode in the same input (_ride): delivered with it, unread with it
        rode = [m["id"] for m in st["messages"].values() if m.get("with") == msg["id"]]
        sess.setdefault("inserted_unread", []).extend([msg["id"], *rode])
        if rode and st.get(MARK):
            msg["rode"] = rode   # _pump takes `with` off them in this very event
        spoken.on_turn(st, sess, [msg], False)   # the turn may read it with no turn.started of its own


def back(st, sess, ids, ts):
    """Those of ids that are insertions of this session go back to its queue, each with the "FYI" that rode with it (to
    ride again). An "FYI" whose carrier was read stays: the session read it there, and no turn ever names it."""
    from core import reducer
    done = []
    for mid in ids:
        m = st["messages"].get(mid)
        if not m or m["session"] != sess["name"] or m["state"] != "delivered" or not m.get("injected"):
            continue
        reducer._msg_move(m, "_unread_back", ts)
        for key in ("injected", "delivered_at", "fyi_note"):
            m.pop(key, None)
        for fid in m.pop("rode", ()):
            f = st["messages"].get(fid)
            if f and f["session"] == sess["name"] and f["state"] == "delivered":
                reducer._msg_move(f, "_unread_back", ts)
                reducer._msg_move(f, "_aside", ts)
                f.pop("delivered_at", None)
        _task_off(sess, m.get("delegation"))
        done.append(m)
    return done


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


def failed(st, ev, kind, data, actions, ctx):
    """host.error of an insertion: the message and the "FYI" that rode with it wait in the queue again, for the end of the
    turn or the next process. Its attempts go on: past the last it is not delivered, as any message."""
    if kind == "host.error" and st.get(MARK) and data.get("do") == "type":
        sess = st["sessions"].get(ev.get("entity")) or {}
        m = st["messages"].get(data.get("message") or "")
        if m and m["attempt"] == data.get("attempt") and m["id"] in (sess.get("inserted_unread") or ()):
            _refused(st, sess, m, ev["ts"])
    return NEXT


def _refused(st, sess, m, ts):
    from core import reducer
    for gone in back(st, sess, [m["id"]], ts):
        if gone["attempt"] >= MAX_ATTEMPTS:
            reducer._msg_move(gone, "_fail", ts)
            gone["reason"] = GAVE_UP
    for key in ("inserted_unread", "run_unread"):
        _only(st, sess, key)
    if sess["state"] in chain.BUSY:
        sess[HOLD] = True


def _only(st, sess, key):
    """Of a session's unread list — those still delivered."""
    if key in sess:
        sess[key] = [i for i in sess[key] if (st["messages"].get(i) or {}).get("state") == "delivered"]
        if not sess[key]:
            del sess[key]


def left(st, sess, kind, data, to, ts):
    """The turn ended, or the process did (reducer._session_move): what the old one had in its stdin is gone with it.
    With a turn that ended (idle, or the process let go: the owner took it into his terminal, it ended itself) Claude Code
    read the insertion inside it (an insertion does not always get a turn with its mark) or starts the next turn on it."""
    from core import fyistep, reducer
    source = data.get("source")
    sess.pop(HOLD, None)
    ids = fyistep.over(st, sess, kind, data, to, ts, reducer._msg_move)   # its own insertions; the list with the others
    if kind == "session.exited" or kind == "session.started" and source not in ("clear", "compact"):
        sess.pop("stdin_unread", None)   # a new process or none: no line of the old stdin is read any more
        if ids and st.get(MARK):
            back(st, sess, ids, ts)
    elif ids:
        sess["stdin_unread"] = True   # the same process may start the next turn on it: queuebatch waits for that turn
    if kind == "session.exited" or kind == "session.started" and source != "compact":
        _run_outcomes_back(st, sess, ts)   # and /clear: a new Codex thread, the old one's input is gone


def _run_outcomes_back(st, sess, ts):
    """The process of a Codex session went (it crashed, it was relaunched — at the end of the turn too) or /clear began
    a new thread before Codex read the run outcomes the core put into its turn (run_unread): they go back to the queue,
    as they would have waited without the insertion. An executor's stop withdraws them before this
    (session.stop_requested): nobody will read them."""
    back(st, sess, sess.pop("run_unread", None) or (), ts)
