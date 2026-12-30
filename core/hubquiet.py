"""hub.json `hub_quiet_minutes` (0, off, by default): what asks nothing of the hub does not take a turn of it.

A busy hub gets messages that only tell: "took it", "sent", a check of its own `hub wait` that found its minute. Each is
a message of its own in the queue and a turn of its own, and the owner's words stand among them. With the key such a
message waits aside, as `hub send --fyi` does, and rides with the hub's next turn (reducer._ride):
  - a due check of the hub's own `hub wait` (wait): not a schedule of the owner's, not a job with a precheck;
  - a plain letter of a session (letter) in whose text nothing says the hub is needed (tells): no question, no trouble,
    no request, no result, and it is not the answer to what the hub asked. The words are taken wide on purpose: a letter
    that wakes the hub for nothing costs a turn, one that waits costs work. A letter in a language whose words are not
    known here (English in the code, others in i18n/data, `words.hub_needed`) is always an ordinary message.
Results of tasks, questions of executors, cards, the bus, the scripts of the schedule go their own way and are not here.

What waits aside at the hub starts no turn by itself, with fyi_when_free on too, until the oldest of it has waited the
minutes (timer): then a free hub gets all of it in one turn (fyifree.give), a busy one when its turn has ended, and one
that has gone to sleep meanwhile gets it as an ordinary message, which wakes it. The owner's own "FYI" does not wait.
Other sessions keep fyi_when_free as it is. The key turned off: what it put aside becomes ordinary messages.

The state changes only by the key in `owner.settings`, which the daemon writes only once it is set: a journal of a hub
that never set it folds as before."""
import re

from core import cutturn, forms, langdata, ownerlang, sessionrows
from core.coretext import T

KEY = "hub_quiet_minutes"
MARK = "hub_quiet"          # the message's mark: put aside by this module, not by its sender
FIRED = "hub_quiet_due"     # its term has fired: the timer is not set again while the hub is busy
TIMER = "hubquiet"
MAX = 1440
LIVE = ("idle", "busy", "dialog", "starting")
# the check of a wait that rides with other messages: "end the turn with a dash" of the ordinary one (bin/hub wait_cmd)
# would speak of the whole turn, the owner's words in it included
WAIT_DUE = T("core.msg.hub_wait_due", "Your wait is due: {what}. Check it along with the rest. If the reply has come, run "
                                      "`hub wait done {tag}` and go on with it; if not, nothing is needed about it.")

# any of these leaves the letter an ordinary message; the words of other languages are fragments of their data
NEEDED = re.compile("|".join((
    r"[?\uff1f\U0001f6a8\u26a0\u2757\U0001f198\u26d4\u274c\U0001f534]",   # a question mark, a warning sign
    r"\b[a-z]:[/\\]|(?:^|[\s`(\"])[/~\\][^\s/\\]+[/\\]|https?://",   # a file or a page it hands over: a path, a link
    r"\b(?:error|fail|broke|block|stop|refus|reject|denied|stuck|hang|hung|crash|cannot|can.?t\b|could ?n.?t|unable|"
    r"problem|urgent|missing|lost)",   # trouble
    r"\b(?:need|wait|please|ask|decid|decision|pass (?:it|this|on)|give|restart|install|put\b|owner|confirm|approv|allow|"
    r"agree|clarif|answer|tell|check\b|send\b|show\b|run\b|question|card\b|should|must)",   # a request, a wait, a decision
    r"\b(?:result|ready|done|handed|finish|complet|deliver|summary|fixed|passed|released|deployed|prod\b)",   # a result
    langdata.alt("words", "hub_needed"))), re.I)
# Latin script is many languages: English is told by its everyday words
ENGLISH = re.compile(r"\b(?:the|is|it|and|of|at|will|with|this|that|for|has|have|was|are)\b", re.I)
# the hub asked for a word back: the next letter of that session is the answer, whatever is in it
ASKED = re.compile(r"[?\uff1f]|\b(?:answer|reply|tell|name|write|send|report|let me|me\b)|"
                   + langdata.alt("words", "hub_asked"), re.I)
ASKED_FOR = 2 * 3600   # and this long it is waited for


# --- the key ---------------------------------------------------------------------------------------------------

def minutes_of(value):
    """hub.json hub_quiet_minutes as whole minutes: 1..1440; anything else is off, 0."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value >= 1:
        return 0
    return int(min(value, MAX))


def setting(cfg, own, want):
    """hub.json → the owner.settings the daemon writes (Hub.load_catalog): the key only if set, or set before. Returns
    the value the state should hold."""
    value = minutes_of(cfg.get(KEY))
    if value or own.get(KEY):
        want[KEY] = value
    return value


def configure(st, data):
    """owner.settings → the state: the key only while it is on; off — what it put aside goes on as ordinary messages."""
    if KEY not in data:
        return
    value = minutes_of(data[KEY])
    if value:
        st["owner"][KEY] = value
        return
    st["owner"].pop(KEY, None)
    for m in st["messages"].values():
        if m["state"] == "aside" and m.get(MARK) and not m.get("with"):
            _ordinary(m)


def minutes(st):
    """The term of the state, 0 is off."""
    return (st.get("owner") or {}).get(KEY) or 0


# --- what waits aside ------------------------------------------------------------------------------------------

def tells(text):
    """Does the letter only tell: it is in a language whose words are known here, and none of them asks for the hub."""
    text = str(text or "")
    lang = ownerlang.detect(text)
    known = ENGLISH.search(text) if lang == "latin" else lang in langdata.LANGS and langdata.get(lang, "words", "hub_needed")
    return bool(known) and not NEEDED.search(text)


def answers(st, hub, sender, ts):
    """Is the letter of `sender` the first since the hub wrote to it asking for a word back."""
    asked = [m["created"] for m in st["messages"].values() if m.get("sender") == hub and m["session"] == sender
             and ts - m["created"] < ASKED_FOR and ASKED.search(str(m["text"]))]
    return bool(asked) and not any(m.get("sender") == sender and m["session"] == hub and m["created"] > max(asked)
                                   for m in st["messages"].values())


def _hub(st, name):
    sess = st["sessions"].get(name) or {}
    return bool(minutes(st)) and sess.get("kind") == "hub" and sess["state"] in LIVE


# what makes a letter more than a plain one: about a task, to an executor through the hub, an answer, the owner's words
MORE = ("now", "for", "about", "wake", "slash", "card", "action", "comment", "quote", "reply_to", "attachments",
        "attach_failed", "schedule_job", "owner", "l10n", "fyi")


def letter(st, name, data, ts, rest=()):
    """The new_message fields of a session's letter to the hub: aside with the mark, or none. rest — what the reducer
    found about it (its task, a command, the session it was meant for): any of them, and it is an ordinary one."""
    if not _hub(st, name) or data.get("channel") != "session" or data.get("sender") in (None, "", name) \
            or any(data.get(k) for k in MORE) or any(rest) or not tells(data.get("text")) \
            or answers(st, name, data["sender"], ts):
        return {}
    return {"fyi": True, MARK: True}


def wait(st, job, wait_id):
    """(new_message fields, the text) of a due check of the hub's own `hub wait`, or ({}, None): the job as it is.
    wait_id is schedule.WAIT_ID (this module does not import the schedule); a job of an older core keeps no `wait`."""
    m = wait_id.match(job["id"])
    if not m or not job.get("wait") or job.get("kind") != "at" or job.get("check") or job.get("command") \
            or not _hub(st, job["session"]):
        return {}, None
    return {"fyi": True, MARK: True}, WAIT_DUE.format(what=job["wait"], tag=m[1].rsplit("-", 1)[1])


# --- its term --------------------------------------------------------------------------------------------------

def _ordinary(m):
    """What waited aside is typed in its turn, as if the key had not touched it."""
    m["state"] = "queued"
    for k in ("fyi", MARK, FIRED):
        m.pop(k, None)


def _term(st, msg):
    """When what waits aside at the hub may start a turn; None — not held here (another session, the owner's own)."""
    if msg.get("from_owner") or not minutes(st) or (st["sessions"].get(msg["session"]) or {}).get("kind") != "hub":
        return None
    return msg["created"] + minutes(st) * 60


def starts(st, msg, ts, free):
    """May this "FYI" give its free session a turn now (fyifree.give); free — fyi_when_free is on."""
    term = _term(st, msg)
    if term is None:
        return free
    return bool((free or msg.get(MARK)) and (msg.get(FIRED) or ts >= term))


def _held(st):
    """[(term, message)] aside at the hub with their term not fired."""
    if not minutes(st) or "sessions" not in st:
        return []
    free = bool(st["owner"].get("fyi_when_free"))
    return [(_term(st, m), m) for m in cutturn.on_its_way(sessionrows.pending(st))
            if m["state"] == "aside" and not m.get("with") and not m.get(FIRED) and _term(st, m) is not None
            and (m.get(MARK) or free and not forms.is_core(m))]


def timer(st):
    """[(term, TIMER, 0)] of the oldest: with nothing else happening a free hub would get it with the next event only."""
    held = _held(st)
    return [(min(t for t, _ in held), TIMER, 0)] if held else []


def fired(st, ts):
    """timer.fired TIMER: every term passed fires once; fyifree.give after it, or after the hub's turn, gives it all. A
    hub asleep is given nothing by fyifree: what this module put aside goes to it as an ordinary message."""
    for term, m in _held(st):
        if term > ts + 1:
            continue
        if m.get(MARK) and st["sessions"][m["session"]]["state"] not in LIVE:
            _ordinary(m)
        else:
            m[FIRED] = True


# timers that only end a wait: the core has stood, so the continuations that waited go; what waited aside at the hub is due
TERMS = {cutturn.TIMER: cutturn.settled, TIMER: fired}
