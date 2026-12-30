"""A task broken off (a stop, an error, a limit) is back in work once its executor is in a turn on it again. Before, only
the result of such a turn moved it: until then the task read "broke off" while the executor worked on it, and a turn on the
hub's "go on" was no task's at all, so its result reached nobody who set the task. A task whose turn the network cut stays
in work by itself (core/netcut.py); the hub's or the owner's letter that comes before the core's "continue" is its turn too.
A turn nobody asked for (OWN) has the task in work only while it runs."""
from core import forms, netcut, taskabout
from core.machines import DELEGATION, decide

OWN = "own"   # the mark of a task whose turn the session began itself: its background or its `hub run` ended, no one said "go on"
GONE = (None, "removed", "closed", "failed")


def on_turn(st, name, marker, head, fresh, ts, also=None, ended=()):
    """delegations.on_turn gives the turn its task (its raiser's letter, the core's own "continue", the end of a
    background, an insertion into the running turn alike); a broken one is then in work again."""
    from core import delegations
    delegations.on_turn(st, name, marker, head, fresh, ts, also=also, ended=ended)
    sess, msg = st["sessions"][name], st["messages"].get(marker or "") or {}
    if fresh:
        sess.pop("resumed", None)
    if not sess.get("delegation") and not sess.get("also_tasks") and (d := _named(st, sess, msg, fresh)):
        sess["delegation"] = sess["last_task"] = sess["resumed"] = d["id"]
    for did in dict.fromkeys([sess.get("delegation"), *sess.get("also_tasks", [])]):
        _back(st, sess, st["delegations"].get(did or "") or {}, marker, msg, ts)


def _back(st, sess, d, marker, msg, ts):
    """The turn is on task d: a broken one is in work again, marked by whether anyone told the session to go on."""
    from core import delegations
    if d.get("state") == "stopped" and not _guess(st, sess, msg):
        delegations.continued(st, sess["name"], None, {"ts": ts}, d["id"])
        d["broke"] = OWN if not marker or msg.get("hub_run") else True
    elif d.get("broke") == OWN and _word(st, msg, d):
        d["broke"] = True   # told to go on in the middle of its own turn


def on_result(st, ev, data, ctx):
    """delegations.on_result. A session whose letter rode in with the hub's (queuebatch) and that waits (`hub waiting`)
    gets the text as before, though the turn is now the task's."""
    from core import delegations
    sess = st["sessions"].get(ev.get("entity")) or {}
    d = st["delegations"].get(sess.pop("resumed", None) or "")
    waits = d and sess.get("answer_to")
    delegations.on_result(st, ev, data, ctx)
    if waits:
        sess["answer_to"] = waits
        delegations._relay_result(st, sess, ev, data, ctx, skip={d.get("for_session")})


def over(st, sess, tasks, ev, data, term):
    """Of the turn's tasks, those its result ends (netcut.over leaves out the ones that stay in work over a cut): one back
    in work that broke again, or had nothing to say ("nothing to continue"), is broken as before, and whoever set it, told
    already, is not told anew. After a turn of its own (OWN) it is broken again before the result is applied, so the result
    goes the way of a broken task's: a report is the reply, a line held for a background leaves it broken till that ends or
    the hold's term is up, an error is no news."""
    from core.delegations import nothing
    said = not data.get("is_error") and (data.get("text") or "").strip() and not nothing(data.get("text"))
    ended = netcut.over(st, sess, tasks, ev, term)
    for did in ended:
        d = st["delegations"].get(did or "") or {}
        mark = d.pop("broke", None)
        if mark and d["state"] == "working" and (mark == OWN or not said):
            d["state"] = decide(DELEGATION, d["state"], "_errored")[0]
    return ended


def _broken(st, sess):
    return [d for d in st["delegations"].values() if d["session"] == sess["name"] and netcut.broke_at(d) is not None]


def _guess(st, sess, msg):
    """A letter that names no task, with several broken off: which one it continues is not known, none is marked."""
    return bool(msg.get("sender")) and not forms.is_core(msg) and not msg.get("about") and len(_broken(st, sess)) > 1


def _steers(st, msg):
    """The letter is the hub's or the owner's: they may take anyone's task back to work, a stranger may not."""
    hub = (st["sessions"].get(msg.get("sender") or "") or {}).get("kind") == "hub"
    return bool(hub or msg.get("from_owner")) and not forms.is_core(msg)


def _word(st, msg, d):
    """The letter tells the session to go on with task d: its raiser's, the hub's or the owner's, or the core's about it."""
    return bool(msg.get("sender") and msg["sender"] == d.get("for_session") or _steers(st, msg)
                or msg.get("for_delegation") == d["id"] and not msg.get("hub_run"))


def _named(st, sess, msg, fresh):
    """The broken task the hub's or the owner's letter to an executor takes back to work, or None. The one `--about` names;
    without it only for the letter that starts the turn, and only the executor's sole broken task, its latest one: a letter
    after a later task is about that. The raiser's letter is delegations._followup's."""
    from core import delegations
    if sess.get("role") != "executor" or not _steers(st, msg) or taskabout._direct(st, sess):
        return None
    got = _broken(st, sess)
    if msg.get("about"):
        got = [d for d in got if d["id"] == msg["about"]]
    elif not fresh or got != [max((d for d in st["delegations"].values() if d["session"] == sess["name"]),
                                  key=delegations.born, default=None)]:
        return None
    # whoever set it is gone: the result would reach nobody, the letter's own answer goes to the hub as before
    return next((d for d in got if not d.get("for_session")
                 or (st["sessions"].get(d["for_session"]) or {}).get("state") not in GONE), None)
