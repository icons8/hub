"""hub.json `owner_first` and `owner_glue_seconds` (both off by default): the owner's words in a session's queue.

Without the keys a busy session's queue goes by age: a word of the owner's waits behind every service letter that came
before it, and whether it enters the running turn is a model's estimate. With `owner_first` on, his words go before
the rest of the queue (reducer.queue_key; only an urgent line and an engine switch's note go before them), and the
watchdog puts them into the running turn by a rule, asking no model (modules/watch/hiswords.py).

`owner_glue_seconds` at N, read only while `owner_first` is on: what the owner writes to one session in a row goes to
it as one message. Three remarks in half a minute, one of them by voice, were each typed or inserted apart, so the
session answered the first before it read the third. Now a message waits in the queue until N seconds have passed since
the last one to that session, and while a page records a voice message (page.held); then all that waits there goes in
one input, in order, each with its own mark at a line start: typed to a free session, inserted into the turn of a busy
one. Meanwhile nothing else is typed to a free session. The wait ends CAP seconds after the first message whatever a tab
says, so a forgotten recording holds nothing.

In the state: owner_first on the messages of the owner's that came with the key on (or were queued when it was turned
on), their place in the queue; on the session's record owner_glue {first, last, voice}, the open window, and glue_due:
it ended and the turn could not take the words. The window opens and moves on the owner's messages and the page's
holds, and closes on the first event at or after its end: hubd's own timer (timers) if nothing else happens. It closes
at once on "Send now", and when something comes that does not wait: a command, a page button, an answer to a card, a
task. All times are the events'. The keys reach the state by owner.settings alone, written only when set or set before:
that event is the boundary in the journal, and what is before it, or a hub without the keys, folds as it did.

The riders of an input are those of the core's batch (core/queuebatch.py): the message that carries them holds batch,
batch_note and here batch_files, they hold batch_of. The two differ in what may ride: there everything of one route
except the owner's words, here only those."""
from core import forms, parking, queuebatch, sessionrows

KEY = "owner_first"          # hub.json, owner.settings, the state's owner, and the mark on a message
GLUE = "owner_glue_seconds"
MOST = 300        # a longer silence is no "in a row"
CAP = 600         # the first message waits no longer than this, whatever is being recorded
TIMER = "glue:"   # hubd's timer at the end of a session's window
HEAD = ("The owner sent the messages below right after this one, in this order. Read them all as one request before you "
        "act: a later one may add to an earlier one or correct it.")
# what of the owner's decides a turn by itself, as in queuebatch.key: it neither waits nor rides
ALONE = ("command", "builtin", "delegation", "answers_question", "spec_card", "card_declined", "action", "schedule",
         "handover", "held", "fyi", "no_tty", "own_turn")


# --- the keys --------------------------------------------------------------------------------------------------

def seconds_of(value):
    """hub.json value → seconds of silence, 0 is off."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
        return 0
    return min(value, MOST)


def setting(cfg, own, want):
    """hub.json → the owner.settings the daemon writes (Hub.load_catalog): the keys only if set, or set before; the
    journal of a hub without them stays as it was. Returns what kept() of the state should be."""
    first = cfg.get(KEY) is True
    glue = seconds_of(cfg.get(GLUE)) if first else 0
    if first or own.get(KEY):
        want[KEY], want[GLUE] = first, glue
    return first, glue


def kept(own):
    """The keys as the state's owner record holds them."""
    return bool(own.get(KEY)), own.get(GLUE, 0)


def configure(st, data):
    """owner.settings → the state: a key only while it is on. What already waits takes or loses its place; with the
    glue off the open windows go."""
    if KEY not in data:
        return
    first = data[KEY] is True
    glue = seconds_of(data.get(GLUE)) if first else 0
    for key, value in ((KEY, first), (GLUE, glue)):
        if value:
            st["owner"][key] = value
        else:
            st["owner"].pop(key, None)
    for m in st["messages"].values():
        if m["state"] == "queued" and first and m.get("from_owner"):
            m[KEY] = True
        elif m["state"] == "queued":
            m.pop(KEY, None)
    if not glue:
        for sess in st["sessions"].values():
            sess.pop("owner_glue", None)
            sess.pop("glue_due", None)


def first_on(st):
    """Do the owner's words go first (owner_first)."""
    return bool((st.get("owner") or {}).get(KEY))


def glue_on(st):
    return bool((st.get("owner") or {}).get(GLUE))


# --- whose words -----------------------------------------------------------------------------------------------

def his(st, m):
    """Does the message go together with the owner's others: words written or said on the page or in Telegram."""
    return glue_on(st) and bool(m.get("from_owner")) and m.get("channel") in ("web", "telegram") \
        and not any(m.get(k) for k in ALONE)


def waits(st, m):
    """Is the window at the message's session still open (the watchdog does not insert it before the end)."""
    return "owner_glue" in (st["sessions"].get(m.get("session")) or {}) and his(st, m)


def _order(m):
    from core import reducer   # it imports this module
    return reducer.queue_key({**m, "urgent": None})   # one pushed through keeps its place among the owner's words


def _queued(st, name):
    return sorted((m for m in st["messages"].values() if m["state"] == "queued" and m["session"] == name and his(st, m)),
                  key=_order)


# --- the window ------------------------------------------------------------------------------------------------

def _voice(st):
    """Until when the tabs that record a voice message are believed (restart.held), 0 if none does."""
    return max((t["until"] for t in (st.get("page_holds") or {}).values() if "voice" in t["holds"]), default=0)


def _end(st, w):
    quiet = w["last"] + st["owner"][GLUE]
    if w.get("voice"):
        quiet = max(quiet, _voice(st))
    return min(quiet, w["first"] + CAP)


def timers(st):
    """For reducer.pending_timers: the end of each open window."""
    if not glue_on(st):
        return []
    return [(_end(st, s["owner_glue"]), TIMER + n, 0) for n, s in sessionrows.listed(st) if "owner_glue" in s]


def step(st, ev, actions):
    """After an event is folded, before reducer._pump: the place of the owner's new message in the queue; the windows
    open, move or close."""
    if not first_on(st):
        return
    ts = ev["ts"]
    m = st["messages"].get(f"m{ev['seq']}")   # what the owner wrote, or the answer a press on a card made
    if m and m.get("from_owner"):
        m[KEY] = True
    if not glue_on(st):
        return
    if m:
        _received(st, m, ts, actions, ev["type"] == "message.received")
    for name, sess in sessionrows.listed(st):   # not the thousands of removed ones: it is a pass on every event
        w = sess.get("owner_glue")
        if not w:
            if sess.get("glue_due"):
                close(st, name, ts, actions)   # the turn could not take the words at the end of the window
            continue
        if _voice(st) > ts:
            w["voice"] = True
        elif w.pop("voice", None):
            w["last"] = ts   # the recording ended: its message is on the way (sent, recognized)
        if ts >= _end(st, w):
            close(st, name, ts, actions)


def _received(st, m, ts, actions, wrote):
    if m["state"] != "queued" or not m.get("from_owner"):
        return
    sess = st["sessions"].get(m["session"])
    if sess is None:
        return
    if not his(st, m) or m.get("urgent"):
        close(st, m["session"], ts, actions)   # it does not wait, and what was written before it goes before it
        return
    if not wrote:
        return
    w = sess.setdefault("owner_glue", {"first": ts})
    w["last"] = ts


def close(st, name, ts, actions):
    """The end of a window: a busy session gets the words in its turn now; a free one is typed them by _pump. A turn
    that cannot take them now (it asks with a form, a dark wake) gets them on the first event when it can: glue_due."""
    sess = st["sessions"][name]
    if sess.pop("owner_glue", None) is None and not sess.get("glue_due"):
        return
    if "dark" not in st and not parking.compacting(sess, ts):
        _insert_all(st, name, ts, actions)
    if sess["state"] in ("busy", "dialog") and _queued(st, name):
        sess["glue_due"] = True
    else:
        sess.pop("glue_due", None)


def _insert_all(st, name, ts, actions):
    """All that waits of the owner's at a busy session goes into its turn: one input, more only past the limits of ride."""
    from core import reducer
    while mine := [m for m in _queued(st, name) if not reducer.inject_refused(st, m)]:
        into_turn(st, mine[0], ts, actions)


def into_turn(st, msg, ts, actions):
    """Insert a queued message into the turn of its busy session, with what rides in the same input."""
    from core import reducer
    reducer._msg_move(msg, "_inject", ts)
    msg["injected"], msg["delivered_at"] = True, ts
    reducer._ride(st, msg)
    reducer._unread(st, msg)
    ride(st, msg, ts, "_inject")
    reducer._typed(msg, ts, actions, note=reducer.MID_TURN)


def pushed(st, m, data, ts, actions):
    """message.inject of a message of the owner's, or one made urgent: True means nothing is left to do. The watchdog's
    (seen_at) was decided before the next words came: the window stands. The owner's own "Send now" closes it, and all
    of the owner's that waits there goes at once: into the turn of a busy session, typed to a free one by _pump. False
    leaves it to the usual rules."""
    from core import reducer
    if not m or m["state"] != "queued" or not his(st, m):
        return False
    if waits(st, m) and "seen_at" in data:
        return True
    waited = st["sessions"][m["session"]].pop("owner_glue", None)
    if reducer.inject_refused(st, m):
        return waited is not None
    _insert_all(st, m["session"], ts, actions)
    return True


# --- the input -------------------------------------------------------------------------------------------------

def ready(sess, mine):
    """reducer._pump: what may be typed to this free session now, of its messages mine. In a window only what is
    urgent."""
    return [m for m in mine if m["state"] == "queued" and not m.get("handover")
            and ("owner_glue" not in sess or m.get("urgent"))]


def head(st, msg, queued):
    """The message that carries the owner's others when msg goes: the earliest of them. Another's goes as it is."""
    return min((m for m in queued if his(st, m)), key=_order) if his(st, msg) else msg


def _block(m, files):
    from core import reducer
    return "\n\n" + reducer.MARKER.format(id=m["id"], origin=m.get("origin", "")) + forms.quote_labels(
        m["text"] + ("\n\nThe core's service note:\n" + m["routing_note"] if m.get("routing_note") else "")
        + reducer.attachments_note(files) + reducer.failed_note(m.get("attach_failed")))


def notes(msg):
    """reducer._typed: ("FYI" of this input before its riders, the riders and what goes after them). The "FYI" that rides
    with the owner's words in a row goes after the last of them, not between the first and the second."""
    fyi, batch = msg.get("fyi_note") or "", msg.get("batch_note") or ""
    return ("", batch + forms.quote_labels(fyi)) if batch and msg.get("from_owner") else (fyi, batch)


def _others(st, msg):
    """What of the owner's is queued at the session of msg besides it, in order: what goes alone too."""
    return sorted((m for m in st["messages"].values() if m["state"] == "queued" and m["session"] == msg["session"]
                   and m.get("from_owner") and m is not msg), key=_order)


def ride(st, msg, ts, how):
    """The owner's other queued messages to the session go in the input of msg (head), after it, each as the core sends
    one alone: its mark, its words, the core's notes on it and its files. how is the queue's move: "_pump" (typed: they
    follow the carrier, as a batch's riders do) or "_inject" (put into the turn: delivered with it). False: not the
    owner's words, the batch of others decides. Something of the owner's that goes alone stands between them, or a
    comment of another thread (its turn's result is that thread's answer): what comes after waits for the next input."""
    from core import reducer
    if not his(st, msg):
        return False
    note, files, size = [], [], 0
    for m in _others(st, msg):
        if not his(st, m) or m.get("comment") != msg.get("comment") or len(note) + 1 >= queuebatch.MAX:
            break
        own = reducer.clean_attachments(m.get("attachments"))
        block = _block(m, own)
        size += len(block)
        if size > queuebatch.CHARS:
            break
        reducer._msg_move(m, how, ts)
        m["deadline"], m["batch_of"] = None, msg["id"]
        if how == "_inject":
            m["injected"], m["delivered_at"] = True, ts
            reducer._unread(st, m)
        note.append(block)
        files += own
        msg.setdefault("batch", []).append(m["id"])
    if note:
        msg["batch_note"] = "\n\n" + HEAD + "".join(note)
        if files:
            msg["batch_files"] = files
    return True
