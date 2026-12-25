"""The core's word to a session whose turn went with its process: continue (reducer._session_started).

A core that crashes soon after every start said it after each of them: the turn that began on this very word was cut by
the next crash, the next start took it for cut work and said the word again — a model turn per crash, hundreds in a night,
with no work in them. So a continuation that a crash cut within SETTLE of its start is followed by one that waits in the
queue (`settle` on the message) until the core has lived for SETTLE; what the later crashes find is a free session with
its line in the queue, and they add none. Work the turn had besides (the owner's words read in it, another message's
turn) is continued at once, as after a single crash or a restart. A waiting line is not on its way to the session: what
judges a queued line as the start of the next turn (typing, a relaunch, "FYI", a network cut) passes it (on_its_way).

The line is created by the same event and under the same number as before, only typed later: a journal of an earlier
core, which typed it at once, folds to the same deliveries, and an earlier core over this state types it at once."""
from core import forms
from core.coretext import T

NOTHING = "nothing to continue"   # as reducer.NOTHING: a literal, the evals read the texts from this file's source
SETTLE = 10 * 60   # seconds the core has to live before a session is told again
TIMER = "restart:settle"   # hubd's timer at the end of it (reducer.pending_timers)

CUT_TURN = T("core.msg.cut_turn",
             "A hub restart cut off your turn or background work. Look at where you stopped: the last step and the result of "
             "a background task or agent that may have come in the cut turn — and continue the work. Nothing to continue — "
             "answer with one line «{nothing}».", nothing=NOTHING)
CUT_CRASH = T("core.msg.cut_crash",
              "The hub stopped without a clean shutdown (the machine or the hub process crashed) and that cut off your turn or "
              "background work. Look at where you stopped: the last step and the result of a background task or agent that may "
              "have come in the cut turn — and continue the work. Nothing to continue — answer with one line «{nothing}».",
              nothing=NOTHING)
BG_CUT_TOO = T("core.msg.bg_cut_turn", " Background work was running and is cut off: {bg} — start it again if it is "
                                       "still needed.")


def record(st, sess, data, ts, background):
    """session.exited with a turn or background work: what the continuation is written by (sess["cut_turn"]). again —
    the crash cut nothing but an earlier continuation that had just begun."""
    crash = bool(data.get("crash"))
    return {"ts": ts, "background": background, **({"crash": True} if crash else {}),
            **({"again": True} if crash and _only_continued(st, sess, ts) else {})}


def _only_continued(st, sess, ts):
    """The session's last turn began on the core's word to continue less than SETTLE ago, and nothing else reached the
    session since: no insertion, no "FYI" but the core's own (it may come at every start). A notice with no marker in the
    middle of it is no other work: the continuation tells to look at its result."""
    began = sess.get("turn_ts") or 0
    return ts - began < SETTLE and _continuation(st["messages"].get(sess.get("turn_head") or "")) \
        and all(_continuation(m) or forms.is_core(m) and m.get("fyi") for m in st["messages"].values()
                if m["session"] == sess["name"] and (m.get("delivered_at") or 0) >= began)


def _continuation(msg):
    return bool(msg) and forms.is_core(msg) and str(msg["text"]).startswith((str(CUT_TURN), str(CUT_CRASH)))


def text(cut, bg):
    """After a stop with no clean shutdown (the machine or hubd crashed) nobody restarted the hub: the text says so."""
    return (CUT_CRASH if isinstance(cut, dict) and cut.get("crash") else CUT_TURN) \
        + (BG_CUT_TOO.format(bg="; ".join(bg)) if bg else "")


def settling(cut):
    """The fields of a continuation that waits for the core to settle; none on any other."""
    return {"settle": True} if isinstance(cut, dict) and cut.get("again") else {}


def waiting(st, sess, cut, bg, to):
    """The continuation this session already has in the queue, about the same matter (to — its address: the task or the
    owner's words) and in the same chain: one more would only repeat it. Not when background work is to be named."""
    if bg or not settling(cut):
        return None
    to = to if isinstance(to, dict) else {}
    return next((m for m in _waiting(st) if m["session"] == sess["name"] and m.get("root") == sess.get("turn_root")
                 and all(m.get(k) == to.get(k) for k in ("re", "for_delegation"))), None)


def waits(m):
    """The line waits for the core to settle; one sent at once by hand (`hub route`: urgent) does not."""
    return m.get("settle") is True and m["state"] == "queued" and not m.get("urgent")


def _waiting(st):
    return [m for m in (st.get("messages") or {}).values() if waits(m)]


def on_its_way(messages):
    """The messages without the lines that wait for the core to settle."""
    return [m for m in messages if not waits(m)]


def typable(m):
    """A queued message that may be typed now: not one an executor takes, nor one that waits for the core to settle."""
    return m["state"] == "queued" and not m.get("handover") and not waits(m)


def timer(st):
    """[(when, TIMER, 0)] while a continuation waits; counted anew from every start of the core."""
    return [((st.get("started") or 0) + SETTLE, TIMER, 0)] if _waiting(st) else []


def settled(st, ts):
    """timer.fired TIMER: the core has stood, the waiting ones are ordinary messages from now on (reducer._pump)."""
    for m in _waiting(st):
        m["settle"] = ts


def queued_since(m):
    """For the watchdog: a line is late from the moment it could be typed."""
    return m["settle"] if m.get("settle") not in (None, True) else m["created"]


def silent_since(st, name, ts):
    """For the watchdog: since when a session cut at ts is silent; not before its continuation could be typed."""
    return max([ts, *((st.get("started") or 0) + SETTLE if waits(m) else m["settle"] for m in st["messages"].values()
                      if m.get("settle") and m["session"] == name and m["state"] in ("queued", "typing"))])
