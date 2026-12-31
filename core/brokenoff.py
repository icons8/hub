"""A task broken off (a stop, an error, a limit) is back in work once its executor is in a turn on it again. Before, only
the result of such a turn moved it: until then the task read "broke off" while the executor worked on it, and a turn on the
hub's "go on" was no task's at all, so its result reached nobody who set the task. The hub's and the owner's letter is one
only when it names the task (`--about dN`): without a number it may be a question ("why did it break?"), and the answer to
it is no result. A task whose turn the network cut stays in work by itself (core/netcut.py); such a letter that comes
before the core's "continue" is its turn too. A turn nobody asked for (OWN) has the task in work only while it runs.

By a core that says so in core.started (MARK): a journal of an earlier core folds as it was written (the number of a
STOPPED note already read depends on whether the task was in work)."""
import functools

from core import executors, forms, i18n, identity, netcut, taskabout
from core.coretext import T
from core.machines import DELEGATION, decide

once = functools.cache   # of the state a command reads: once for all that ask for it

MARK = "broke_back"   # core.started and the state: a broken task is back in work from the start of its executor's turn
OWN = "own"   # the mark of a task whose turn the session began itself: its background or its `hub run` ended, no one said "go on"
GONE = (None, "removed", "closed", "failed")
STOPPED_HUB_GO = T("core.delegations.stopped_hub_go",
                   "STOPPED {id}: {name} — {cut}, no reply to the owner; continue — hub send {name} --about {id} \"…\"",
                   shown="{name} — {cut}, no reply to the owner")


def started(st, data, seq):
    """core.started, before started_seq moves on (as core/queuebatch.started: an earlier core after a rollback leaves the
    fields in its snapshots but moves started_seq). The tasks' marks live on only from one such core to the next: an
    earlier one does not take them off, and a stale mark would hide the next break."""
    if not (data.get(MARK) and on(st)):
        for x in (*st["delegations"].values(), *st["sessions"].values()):
            x.pop("broke", None), x.pop("resumed", None), x.pop("took_back", None)
    if data.get(MARK):
        st[MARK] = seq
    else:
        st.pop(MARK, None)


def on(st):
    return MARK in st and st[MARK] == st.get("started_seq")


def on_turn(st, name, marker, head, fresh, ts, also=None, ended=()):
    """delegations.on_turn gives the turn its task (its raiser's letter, the core's own "continue", the end of a
    background, an insertion into the running turn alike); a broken one is then in work again."""
    from core import delegations
    delegations.on_turn(st, name, marker, head, fresh, ts, also=also, ended=ended)
    if not on(st):
        return
    sess = st["sessions"][name]
    # every letter the turn read, not the first alone: Claude Code glues the lines of its stdin (an insertion the last
    # turn did not read and what was typed after it) into one turn with the first one's mark
    read = [m for m in (st["messages"].get(i) for i in (marker, *(also or ())) if isinstance(i, str)) if m and m["session"] == name]
    if fresh:
        sess.pop("resumed", None), sess.pop("took_back", None)
    if not sess.get("delegation") and not sess.get("also_tasks"):
        _take(sess, _named(st, sess, read))
    for did in dict.fromkeys([sess.get("delegation"), *sess.get("also_tasks", [])]):
        if d := st["delegations"].get(did or ""):
            _back(st, sess, d, marker, read, ts)


def _take(sess, named):
    """The turn is the named tasks': of one, or of each when two letters read in one turn name a task each."""
    if named:
        sess["delegation"] = sess["last_task"] = sess["resumed"] = named[0]
    if named[1:]:
        sess["also_tasks"] = named[1:]


def _back(st, sess, d, marker, read, ts):
    """The turn is on task d: a broken one is in work again, marked by whether anyone told the session to go on."""
    from core import delegations
    head = st["messages"].get(marker or "") or {}
    told = any(_word(st, sess, m, d) for m in read)
    if d["state"] == "stopped" and (any(_names(st, sess, m, d) for m in read) or not _guess(st, sess, head)):
        delegations.continued(st, sess["name"], None, {"ts": ts}, d["id"])
        sess.setdefault("took_back", []).append(d["id"])
        d["broke"] = OWN if (not marker or head.get("hub_run")) and not told else True
    elif d.get("broke") == OWN and told:
        d["broke"] = True   # told to go on in the middle of its own turn


def on_result(st, ev, data, ctx):
    """delegations.on_result. A session whose letter was read with the one that names the task and that waits (`hub waiting`)
    gets the text as before, though the turn is now the task's."""
    from core import delegations
    sess = st["sessions"].get(ev.get("entity")) or {}
    d = st["delegations"].get(sess.pop("resumed", None) or "")
    waits = d and sess.get("answer_to")
    tasks = [t for t in map(st["delegations"].get, [sess.get("delegation"), *sess.get("also_tasks", [])]) if t]
    told = [(t, t.get("passed")) for t in tasks if t.get("broke")]
    delegations.on_result(st, ev, data, ctx)
    for t, passed in told:   # still in work: a line held for a background, or an interim one - its next break is told already.
        # Not when a mini-hub handed the task on in this turn: whoever set it has read so and waits, a break is news again
        if t["state"] == "working" and _said(data) and t.get("passed") == passed:
            t["broke"] = True
    if waits:
        sess["answer_to"] = waits
        delegations._relay_result(st, sess, ev, data, ctx, skip={t.get("for_session") for t in tasks})


def _said(data):
    from core.delegations import nothing
    return not data.get("is_error") and bool((data.get("text") or "").strip()) and not nothing(data.get("text"))


def asked_back(st, sess, data):
    """delegations.asked_back. The turn's text answers a session that waits, so the turn is not the task's after all: a broken
    one is broken again, as before the turn; one that was in work before it (it waits for its background) stays so: this turn
    did not take it back (took_back)."""
    from core import delegations
    d = st["delegations"].get(sess.get("delegation") or "") or {}
    delegations.asked_back(st, sess, data)
    if d.get("broke") and d["state"] == "working" and not sess.get("delegation") and d["id"] in sess.get("took_back", ()):
        del d["broke"]
        d["state"] = decide(DELEGATION, d["state"], "_errored")[0]


def over(st, sess, tasks, ev, data, term):
    """Of the turn's tasks, those its result ends (netcut.over leaves out the ones that stay in work over a cut): one back
    in work that broke again, or had nothing to say ("nothing to continue"), is broken as before, and whoever set it, told
    already, is not told anew. After a turn of its own (OWN) it is broken again before the result is applied, so the result
    goes the way of a broken task's: a report is the reply, a line held for a background leaves it broken till that ends or
    the hold's term is up, an error is no news."""
    ended = netcut.over(st, sess, tasks, ev, term)
    for did in ended:
        d = st["delegations"].get(did or "") or {}
        mark = d.pop("broke", None)
        if mark and d["state"] == "working" and (mark == OWN or not _said(data)):
            d["state"] = decide(DELEGATION, d["state"], "_errored")[0]
    return ended


def _broken(st, sess):
    return [d for d in st["delegations"].values() if d["session"] == sess["name"] and netcut.broke_at(d) is not None]


def _guess(st, sess, msg):
    """A letter that names no task, with several broken off: which one it continues is not known, none is marked."""
    return bool(msg.get("sender")) and not forms.is_core(msg) and not msg.get("about") and len(_broken(st, sess)) > 1


def _names(st, sess, msg, d):
    """The letter names task d and is of who may take it back to work: whoever raised the executor and set the task, the hub
    or the owner; a stranger may not."""
    who = msg.get("sender")
    steers = msg.get("from_owner") or (st["sessions"].get(who or "") or {}).get("kind") == "hub" \
        or who and who == sess.get("raised_by") == d.get("for_session")
    return bool(steers) and msg.get("about") == d["id"] and not forms.is_core(msg)


def _word(st, sess, msg, d):
    """The letter tells the session to go on with task d: its raiser's, one that names it, or the core's about it."""
    return bool(msg.get("sender") and msg["sender"] == d.get("for_session") or _names(st, sess, msg, d)
                or msg.get("for_delegation") == d["id"] and not msg.get("hub_run"))


def _waited(st, sess, held=()):
    """Its broken tasks whose result somebody waits for: whoever set one is gone - it would reach nobody, and the answer
    to the letter goes as before. held: more of its tasks to look at."""
    return [d for d in (*_broken(st, sess), *held) if not d.get("for_session")
            or (st["sessions"].get(d["for_session"]) or {}).get("state") not in GONE]


def _named(st, sess, read):
    """The broken tasks (ids) of an executor that the letters of the turn name, those taken back that wait for a background
    too: whoever took one back may name it again. The raiser's letter with no number is delegations._followup's."""
    if sess.get("role") != "executor" or taskabout._direct(st, sess):
        return []
    back = [d for d in st["delegations"].values() if d["session"] == sess["name"] and d["state"] == "working" and d.get("broke")]
    return list(dict.fromkeys(d["id"] for m in read for d in _waited(st, sess, back) if _names(st, sess, m, d)))


def _goes_on(sess, d, me):
    """Task d needs no number: me set it, its words continue it as they are, or the turn is on it already (one the network
    cut is among the broken till its next result)."""
    return me == sess.get("raised_by") == d.get("for_session") or d["state"] == "working" and sess.get("delegation") == d["id"]


def hint(st, me, name, seq):
    """`hub send`, `hub session wake` of the hub to an executor another session raised, with no `--about`: the line that
    says which task broke off and how to go on with it (that session got it in STOPPED, the hub did not), or None."""
    msg, sess = st["messages"].get(f"m{seq}") or {}, st["sessions"].get(identity.resolve(st, name) or "") or {}
    if (st["sessions"].get(me or "") or {}).get("kind") != "hub" or sess.get("role") != "executor" \
            or msg.get("about") or msg.get("relayed_for"):   # relayed: to its mini-hub, which goes on with it itself
        return None
    ids = [d["id"] for d in _waited(st, sess) if not _goes_on(sess, d, me)]
    return i18n.t("cli.send.broke_off", name=sess["name"], ids=", ".join(ids),
                  about=ids[0] if len(ids) == 1 else f"<{'|'.join(ids)}>",
                  how="session wake" if executors.dormant(sess) else "send") if ids else None


def tell(current, before, me, name, seq, refused, about=None):
    """bin/hub prints the hint after the words went out: not over words the core refused or that name the task. before: the
    state the command read ahead of the letter - only the hub is told, others' commands do not read a new one for it."""
    if me and not about and seq not in refused and (before()["sessions"].get(me) or {}).get("kind") == "hub" \
            and (line := hint(current(), me, name, seq)):
        print(line)


def hub_line(up, event, sess):
    """The line about a break to the hub. It has the way to go on when the task is the hub's own or the owner's (another
    session that set it, up, gets one of its own), and not over a stop or a crash: a stop was somebody's decision. Nor of a
    session that is no executor: a letter that names its broken task does not take it back to work (_named)."""
    from core import delegations
    return STOPPED_HUB_GO if event != "_session_failed" and (not up or up.get("kind") == "hub") \
        and (sess or {}).get("role") == "executor" else delegations.STOPPED_HUB
