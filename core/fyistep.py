"""hub.json `fyi_when_free`, the other half (core/fyifree.py): a turn that stands on a long command takes what waits.

A session waits for a build inside its turn for minutes; letters of sessions, of other hubs and the core's notes stood
in its queue until the turn ended, and the owner pressed "Send now" on each: the watchdog finds them not urgent, and is
right about a session at work. While one step runs LONG seconds there is no work to distract from: they go into the turn,
Claude Code reads them when the step ends. One set of rules for the after-pass of every event (give) and the timer
that makes one happen in a quiet hub (timers).

Not everything goes (takes): what needs a turn of its own waits for the end of this one, as before - a task, a schedule
job, a command, the owner's words (the watchdog weighs those, he may push them), and a letter whose turn would belong to
another task than this turn does (delegations.on_turn): read in the middle, its result would reach nobody. The order of a
conversation holds: behind one that waits, its sender's next ones and those of its chain wait too; others go past it.
Not the hub's session, the liaison or a critic: their turns are on exactly what they began with (as reducer._run_into_turn).

Read once. The step the message was put behind is the proof that it is not read: the process went while that step ran
(a crash, a hub restart, the owner took the session, an executor's stop) - it goes back to the queue (over, withdraw).
The step ended - it is read in this turn, or starts the next one on the same line. It stays an addition to the turn: a
turn of the owner's chain does not move to the letter's (root), and a letter that brings him the answer to another
question of his waits (_his_other).

The steps are known only while the setting is on (apply). Codex: the same path, its host steers the line into the turn. A
command Codex left running (a dev server) has no end while the model works on: its next step or words say that the turn
does not stand on it. The seconds a step waited for the owner's permission do not count: the command had not begun."""
from core import chain, critic, delegations, engines, forms, fyifree, hubrun, liaison, parking, queuebatch, restart, sessionrows
from core.dispatch import NEXT
from core.machines import LIVE

LONG = 60   # seconds; the page's UNREAD_AFTER (js/strip.js) is the same number, tests/test_fyi_step.py holds them together
TIMER = "step:"   # timer.fired step:<session>: a step became long; the after-pass does the rest
# whose turn it is decides more than the reading: these wait for a turn of their own
OWN_TURN = ("held", "handover", "from_owner", "re", "worded", "answers_question", "for_delegation", "action")


def on(st):
    return fyifree.on(st) and fyifree.marked(st)


def _codex(st, sess):
    from core import reducer   # it imports this module
    return reducer._engine(st, sess) == engines.CODEX


def apply(st, ev, kind, data, actions, ctx):
    """turn.tool, turn.tool_result, session.said: the session's own steps the turn stands on, {id: since}. A helper
    agent's (parent) are not: the session's step is the helper itself, and one in the background holds no turn. Claude
    Code goes on only when every step of its answer has ended; Codex may have left the earlier ones running."""
    sess, sid = st["sessions"].get(ev.get("entity") or ""), data.get("id")
    if not sess or data.get("parent"):
        return NEXT
    steps = sess.pop("steps", None) or {}
    if steps and kind != "turn.tool_result" and _codex(st, sess):
        steps = {}
    if kind == "turn.tool" and isinstance(sid, str) and on(st) and sess["state"] in chain.BUSY:
        steps[sid] = ev["ts"]
    elif kind == "turn.tool_result":
        steps.pop(sid if isinstance(sid, str) else None, None)
    if steps:
        sess["steps"] = steps
    return NEXT


def _back(m, ts, move):
    """An insertion nobody read goes back to where it waited: the queue, an "FYI" - aside."""
    move(m, "_unread_back", ts)
    for k in ("injected", "delivered_at", "in_step"):
        m.pop(k, None)
    if m.get("fyi"):
        move(m, "_aside", ts)


def _unread(st, sess):
    """The insertions the running step stands before: typed after it began."""
    since = min((sess.get("steps") or {}).values(), default=None)
    got = map(st["messages"].get, sess.get("inserted_unread") or ()) if since is not None else ()
    return [m for m in got if m and m["session"] == sess["name"] and m["state"] == "delivered"
            and (m.get("delivered_at") or 0) >= since]


def over(st, sess, kind, data, to, ts, move):
    """The turn ended or its process went: the steps with it, and the list of its unread insertions (returned). Gone while
    a step ran - every insertion behind that step is unread for certain, whoever made it. A process let go (the owner
    takes the session) may still end its step and read what its stdin holds: its exit or the next process tells."""
    if kind not in ("session.exited", "session.ended", "session.started") and to not in LIVE:
        return None
    if kind != "session.started" or data.get("source") not in ("clear", "compact"):
        for m in _unread(st, sess):
            _back(m, ts, move)
    sess.pop("steps", None)
    return sess.pop("inserted_unread", None)


def withdraw(st, sess, ts, move):
    """An executor is stopped: what the core put into its turn by itself goes the way of its queue (to whoever raised
    it); one whose step has ended was read. Returned: the other insertions of its turn - words pushed into it by a
    person or the watchdog, withdrawn with it as before."""
    own = {m["id"] for m in st["messages"].values() if m.get("in_step") and m["session"] == sess["name"]}
    for m in [m for m in _unread(st, sess) if m["id"] in own]:
        _back(m, ts, move)
    return [i for i in sess.pop("inserted_unread", None) or () if i not in own]


def _chain(sess):
    """What the turn's results go by: its chain; a schedule firing's turn with none is of the schedule (turn_sched)."""
    return sess.get("turn_root") or sess.get("turn_sched")


def root(st, sess, data, fresh):
    """chain.of_turn for what a prompt took; put into the running turn by this module, it does not take the turn out of
    the chain it is in."""
    mids = [data.get("marker"), *(data.get("also") or [])]
    if not fresh and _chain(sess):
        mids = [m for m in mids if not (st["messages"].get(m or "") or {}).get("in_step")]
    return chain.of_turn(st, None, mids)


def _of_this_turn(st, sess, m):
    """Would a turn on m belong to the task this turn is on (or to none)? See delegations.on_turn."""
    task = sess.get("delegation")
    if m.get("about") and m["about"] != task or queuebatch._parent(st, sess, m) not in (None, task):
        return False
    if m.get("hub_run"):
        return (hubrun.runs(st).get(m["hub_run"]) or {}).get("task") == task
    who = delegations._letter_from(m)
    asked = (sess.get("questions") or {}).get(who)
    return not (asked and asked.get("task") != task) and (bool(task) or not queuebatch._of_its_task(sess, who))


def _his_other(st, sess, m, now):
    """The letter is of another question of the owner's than this turn (now: its chain): he asked this session itself, or
    from a place where the answer has to go by the turn's chain (Telegram). In this turn it would answer the wrong one."""
    r = chain.root(st, m["id"])
    asked = st["messages"].get(r or "") or {}
    return bool(r and now and r != now) and (asked.get("session") == sess["name"]
                                             or chain.channel(st, r) not in (None, "web", "cli"))


def takes(st, sess, m, injectable):
    """May this queued message go into the running turn by itself?"""
    if any(m.get(k) for k in OWN_TURN) or not injectable(m) or m["id"] == sess.get("resume"):
        return False
    if forms.is_core(m) and not (m.get("hub_run") or m.get("lessons_of") or m.get("hubbus")):
        return False   # the core's other notes are about the session's own turns: continue a cut one, a tool connected
    return _of_this_turn(st, sess, m)


def _side(st, m):
    """What keeps an order with m: its sender (another hub's contact; the core is none) and its chain."""
    who = (m.get("hubbus") or {}).get("contact") or (None if forms.is_core(m) else
                                                     (forms.sender(m) or {}).get("name") or m.get("sender") or m.get("origin"))
    return {who, chain.root(st, m["id"])} - {None}


def _going(st, sess, queue, injectable):
    """Of the session's queue, in its order: what goes now."""
    out, behind = [], set()
    put = [i for i in sess.get("inserted_unread") or () if (st["messages"].get(i) or {}).get("in_step")]
    now = _chain(sess) or chain.of_turn(st, None, put)   # a turn of no chain takes the first letter's (root)
    for m in queue:
        side = _side(st, m)
        if side & behind or not takes(st, sess, m, injectable) or _his_other(st, sess, m, now):
            behind |= side
        else:
            out.append(m)
            now = now or chain.root(st, m["id"])
    return out


def _open(st, sess, ts):
    """May anything go into this session's turn at ts, its step being long by then?"""
    return bool(sess.get("steps")) and sess["state"] == "busy" and sess.get("kind") in (None, "work") \
        and not liaison.is_liaison(st, sess["name"]) and not critic.is_critic(sess["name"]) and not sess.get("stopped") \
        and sess.get("closing") in (None, "none") and "dark" not in st and not parking.compacting(sess, ts) \
        and not restart.holds_turns(st, ts)


def _due(sess):
    """When the step the turn stands on is long; counted anew after a dialog (since: busy again)."""
    return max(min((sess.get("steps") or {}).values(), default=0), sess.get("since") or 0) + LONG


def _waiting(st, injectable, order, now=None):
    """[(session, when its step is long, what goes, has an "FYI" of someone)] of the turns something waits for."""
    if not on(st):
        return []
    queues, aside = {}, set()
    for m in sessionrows.pending(st):
        if m["state"] == "queued":
            queues.setdefault(m["session"], []).append(m)
        elif m["state"] == "aside" and not m.get("with") and not forms.is_core(m):
            aside.add(m["session"])
    out = []
    for name in sorted({*queues, *aside}):
        sess = st["sessions"].get(name) or {}
        due = _due(sess)
        if sess and _open(st, sess, max(due, now or due)):
            going = _going(st, sess, sorted(queues.get(name, ()), key=order), injectable)
            if going or name in aside:
                out.append((sess, due, going, name in aside))
    return out


def timers(st, now, injectable, order):
    """reducer.pending_timers: a step becomes long while something waits for it. Nothing that cannot go is listed: a
    timer that changes nothing would fire on every tick."""
    return [(due, TIMER + sess["name"], 0) for sess, due, *_ in _waiting(st, injectable, order, now)]


def give(st, ev, injectable, order, new_message, insert):
    """After reducer._pump on every event: insert(message) for each that goes; the "FYI" rows ride with the first
    (reducer._ride), and with none to ride with the note of fyifree carries them."""
    ts = ev["ts"]
    for sess, due, going, aside in _waiting(st, injectable, order, ts):
        if ts < due:
            continue
        for m in going or [new_message(st, f"m{ev['seq']}", sess["name"], fyifree.NOTE_IN_TURN, ts,
                                       origin=forms.ORIGIN_CORE, fyi_now=True, fyi_free=True)]:
            insert(m)
            for x in st["messages"].values():
                if x is m or x.get("with") == m["id"]:
                    x["in_step"] = True
