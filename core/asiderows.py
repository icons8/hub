"""Timeline rows between the core and a session that are no words for the owner: the core's order to the hub session to
greet a new owner, and a handover of work before sleep (the request, the words and steps that answer it, the line to the
hub).

A row gets the field `aside` (its kind: "invite" or "handover"). It stays in the timeline: `hub show` prints it, and the
page needs its place, a message begins a turn. The page draws no such row (static/js/asides.js), a search does not find
it. The fold asks the same question (handover, through ownturns.settle): such a result is no "new" of the session.

No import of core.reducer: it comes here itself. The texts are the reducer's; a test holds them equal."""
from core import forms, machines

INVITE = "The hub has started for the first time and the owner has not written yet."   # reducer.INVITE
ASKED, DONE = "HANDOFF-REQUEST", "HANDOFF-DONE"   # reducer.HANDOFF_MARK, DONE_MARK


def mark(msg):
    """{"aside": kind} for a message the core or the hub's closing wrote (views.core_row), {} for any other."""
    kind = (forms.sender(msg) or {}).get("kind")
    text = str(msg.get("text") or "")
    if kind == "core" and text.startswith(INVITE):
        return {"aside": "invite"}
    if kind == "core" and text.startswith(DONE) or kind == "hub" and text.startswith(ASKED):
        return {"aside": "handover"}
    return {}


def searched(it, shown):
    """A row a search on the page may find: shown there (views.shown_line) and not aside."""
    return shown(it) and not it.get("aside")


def handover(st, sess, seq, data):
    """The result of a session that handed its work over and went to sleep (the fold has put it there already), and not
    the answer to a task: then it is the only place of that answer."""
    return bool(sess) and str((data or {}).get("text") or "").lstrip().startswith(DONE) \
        and sess.get("state") in machines.SLEEP and not any(d.get("replied_seq") == seq for d in st["delegations"].values())


def handed_over(reader, name, event):
    """turn.result of a handover: its text and the steps before it are aside. Not on the owner's own turn (owner_reply)."""
    st, seq, data = reader.state, event["seq"], event.get("data") or {}
    sess = st["sessions"].get(name) or {}
    if sess.get("owner_reply") == seq or not handover(st, sess, seq, data):
        return False
    for row in _rows(reader.timelines.get(name) or [], sess.get("turn_seq") or 0, str(data["text"]).rstrip()):
        row["aside"] = "handover"
        reader.touch(name, row)
    return True


def _rows(line, start, said):
    """The turn's rows from its end: the result's own text (said) and the steps, up to its message or to other words of the
    turn (work the session finished first: those are for the owner)."""
    for row in reversed(line):
        if row["seq"] < start or row["kind"] == "in":
            return
        if row["kind"] == "out":
            if not said or row.get("error") or not said.endswith(str(row.get("text") or "").strip()):
                return
            said = ""   # once
        if row["kind"] in ("out", "tool"):
            yield row
