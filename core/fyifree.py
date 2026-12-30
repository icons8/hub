"""hub.json `fyi_when_free` (off by default): an "FYI" (`hub send --fyi`) goes to a free session by itself, as if the
owner pressed "Send now" on its "FYI" rows (reducer._fyi_now); the core's own aside notes go with it, not alone.

Without the key an "FYI" starts no turn: it waits aside and rides with the session's next message (reducer._ride), and
an important one lay for hours at a free session until the owner pressed the button. With it on, the core gives a
free session's "FYI" now (give, after reducer._pump on every event): arrived while the session is free — at once; arrived mid-turn — when the turn has ended and
nothing else waits in its queue (anything queued is typed first, and the "FYI" rides with it as before).

"Free" is the session machine's idle with nothing queued or typed to it: a busy session finishes its turn first; one
asking a card (dialog), coming up or asleep (asleep, parked, retired, stopped) is not woken by it — the "FYI" waits for
its next turn, as without the key (a wake costs a process start and the prompt cache). A session whose stdin may still
hold a line it has not read (stdin_unread: a typed line given up, an insertion the ended turn did not take) gets
nothing either: its next ordinary message carries the "FYI", and a session that does not read its input is not typed
a note again and again. Nor does a free session whose next line would first relaunch its process (a reset browser, a
move to another account): the "FYI" is not worth the prompt cache.

A session with new tools, a mini-hub change or a reset browser whose relaunch waits for its background work is free all
that time, for hours: the note goes to the process that runs, the relaunch waits on (worth_relaunch), and so with the
owner's "Send now" - before, the button ended the process and the background work with it, and by itself nothing came.
Only by a core that says so in core.started (MARK): an earlier journal folds as it did.

The note is the "Send now" one (fyi_now: the readers — the board, delegations._service, "the result is the owner's" —
treat it alike), with its own text (the owner did not press anything) and a mark fyi_free; the turn it starts counts
as raised by the hub (forms.turn_cause: other). Once: the note is a message in the state, so while it is queued, typed
or delivered the "FYI" rows carry its id (with) and no second note is made; a replay of the journal folds the same."""
from core import cutturn, forms, sessionrows
from core.coretext import T

KEY = "fyi_when_free"
MARK = "fyi_flow"   # core.started and the state: the note relaunches no session with background work; fyistep's rules
NOTE = T("core.msg.fyi_free", "What waited for you \"for your information\" came now, while you have no turn running "
                              "(the owner's setting).")
NOTE_IN_TURN = T("core.msg.fyi_in_turn", "What waited for you \"for your information\" came now, while your turn stands on "
                                         "a long command (the owner's setting).")


def started(st, data):
    """core.started: the note keeps the process from here on; with the seq of this start (as queuebatch.started: a core
    rolled back to leaves the field in its snapshots but moves started_seq on)."""
    if data.get(MARK):
        st[MARK] = st["started_seq"]
    else:
        st.pop(MARK, None)


def marked(st):
    return MARK in st and st[MARK] == st.get("started_seq")


def worth_relaunch(st, mine):
    """[messages] of a session's queue that go with a new process when its relaunch waits for its background work
    (reducer._relaunch_waits): what would be typed now, but not the note that carries an "FYI"."""
    keep = marked(st)
    return [m for m in mine or () if not m.get("held") and not m.get("handover") and not (keep and m.get("fyi_now"))]


def setting(cfg, own, want):
    """hub.json → the owner.settings the daemon writes (Hub.load_catalog): the key only if set, or set before — the
    journal of a hub without it stays as it was. Returns the value the state should hold."""
    value = cfg.get(KEY) is True
    if value or own.get(KEY):
        want[KEY] = value
    return value


def on(st):
    """Is the key on (owner.settings keeps it in the state only as set: a hub that never set it folds as before)."""
    return bool((st.get("owner") or {}).get(KEY))


def due(sess):
    """May this session get its "FYI" now: free (idle; not stopped, not being put to sleep after its turn) and its
    stdin holds no unread line."""
    return sess["state"] == "idle" and not sess.get("stopped") and sess.get("closing") in (None, "none") \
        and not sess.get("stdin_unread")


def give(st, ev, new_message, pump, held):
    """After reducer._pump on every event (its pass has freed the rows of a carrier that did not arrive and moved those
    of an executor that handed in to its raiser): each free session (due) with an "FYI" not given to a carrier and
    nothing queued or typed to it gets the "Send now" note, queued, and pump([(name, session), …]) — _pump over those
    sessions alone — types it now; every "FYI" waiting at the session rides with it (reducer._ride).
    Only someone's "FYI" starts it — a session's, the hub's, the owner's, a module's: the core's own aside notes ride
    along but start no turn by themselves, as they wake no one (reducer.fyi_wakes). A week of a hub's journal: 73 turns
    with them, 43 of them on "the core fast-forwarded your folder" alone; 24 without.
    A message handed to an executor (handover) is never typed to this session, so it does not count. held(session):
    its next line would first relaunch it (reducer._fyi_held) — no note, it waits for a message.
    new_message is reducer.new_message (this module does not import the reducer)."""
    if not on(st):
        return
    aside, busy = set(), set()
    for m in cutturn.on_its_way(sessionrows.pending(st)):
        if m["state"] == "aside" and not m.get("with") and not forms.is_core(m):
            aside.add(m["session"])
        elif m["state"] in ("queued", "typing") and not m.get("handover"):
            busy.add(m["session"])
    given = []
    for name in sorted(aside - busy):
        sess = st["sessions"].get(name)
        if sess and due(sess) and not held(sess):
            new_message(st, f"m{ev['seq']}", name, NOTE, ev["ts"], origin=forms.ORIGIN_CORE, fyi_now=True,
                        fyi_free=True)
            given.append((name, sess))
    if given:
        pump(given)
