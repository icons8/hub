"""Timeline rows between the core and a session that are no words for the owner: the core's order to the hub session to
greet a new owner, and a handover of work before sleep (the request, the words and steps that answer it, the line to the
hub).

A row gets the field `aside` (its kind: "invite" or "handover"). It stays in the timeline: `hub show` prints it, and the
page needs its place, a message begins a turn. The page draws no such row (static/js/asides.js), a search does not find
it. The fold asks the same question (handover, through ownturns.settle): such a result is no "new" of the session.

No import of core.reducer: it comes here itself. The texts are the reducer's; a test holds them equal."""
from core import forms, machines

INVITE = "The hub has started for the first time and the owner has not written yet."   # firstrun.INVITE
HANDED, REMOVED_OPEN = "core.msg.handed_head", "core.msg.removed_open_head"   # board.HANDED_HEAD, REMOVED_OPEN_HEAD: the keys
ASKED, DONE = "HANDOFF-REQUEST", "HANDOFF-DONE"   # reducer.HANDOFF_MARK, DONE_MARK


def mark(msg):
    """{"aside": kind} for a message the core or the hub's closing wrote (views.core_row), {"handed": [name, …]} for its
    note that executors handed in (the queue above the field says that alone), {} for any other."""
    kind = (forms.sender(msg) or {}).get("kind")
    text = str(msg.get("text") or "")
    if kind == "core" and text.startswith(INVITE):
        return {"aside": "invite"}
    if kind == "core" and text.startswith(DONE) or kind == "hub" and text.startswith(ASKED):
        return {"aside": "handover"}
    names = handed(msg) if kind == "core" else []
    return {"handed": names} if names else {}


def handed(msg):
    """Whose hand-ins the core's note to their raiser tells about (reducer._lessons_note; the late ones of a cleanup come
    glued into one message): by the marks of its phrases, not by the text. [] for any other message, and when one of them
    was removed with its task not done: that is said in full."""
    marks = [m for m in msg.get("l10n") or [] if isinstance(m, (list, tuple)) and len(m) == 4 and isinstance(m[3], dict)]
    keys = [m[2] for m in marks]
    if not marks or marks[0][0] != 0 or keys[0] != HANDED or REMOVED_OPEN in keys:
        return []
    return [str(m[3].get("name") or "") for m in marks if m[2] == HANDED]


def searched(it, shown, terminal=False):
    """A row a search may find: shown on the page (views.shown_line) and not aside; `hub show --grep` finds an aside one."""
    return shown(it) and (terminal or not it.get("aside"))


def handover(st, sess, seq, data):
    """The result of a session that handed its work over and went to sleep (the fold has put it there already), and not
    the answer to a task nor the session's first result (last_out): then it is the only place of that answer."""
    return bool(sess) and str((data or {}).get("text") or "").lstrip().startswith(DONE) \
        and sess.get("state") in machines.SLEEP and 0 < (sess.get("last_out") or 0) < seq and not any(d.get("replied_seq") == seq for d in st["delegations"].values())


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
    """The turn's rows from its end, up to its message: the result's own text (said; Codex writes each part of it as a row),
    the steps, a remark before a step. Words right above the result are kept with all before them: work the session
    finished first is for the owner."""
    step = False
    for row in reversed(line):
        if row["seq"] < start or row["kind"] == "in":
            return
        if row["kind"] not in ("out", "tool"):
            continue
        text = str(row.get("text") or "").strip()
        if row["kind"] == "tool":
            step = True
        elif text and said.endswith(text):
            said = said[:-len(text)].rstrip()
        elif row.get("error") or not step:
            return
        yield row
