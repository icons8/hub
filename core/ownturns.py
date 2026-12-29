"""Turns that are a session's own work, not output for the owner.

turn.started marks the turn (reducer._turn_started); turn.result then gives the owner no "new", no reply, no gist and
no tail line of it (reducer._turn_result); the page draws such a turn's text as a quiet «—» (views), Telegram does
not send it.

turn_service — a turn only on the core's notes about another session's hand-in (lessons). The owner's "Send now" of
the "FYI" (_fyi_now) is about no task, but its result is his: he asked.
turn_away — a turn only on the core's "the owner is away, card qN" (AWAY_CARD, AWAY_OPEN), with no "FYI" in the same
input and no background job's notice (_more: what the hub says may be about those, and the owner has to hear it):
what the hub does that matters (hub answer) is in his return summary, and a line before its «—» ("I leave qN to you")
only sends him after a card the session may withdraw. The mark is of that one turn (over): a built-in command after it
(/usage) has no turn.started, only its text and its result, and those are the owner's.
"""

from core import asiderows, delegations, forms

OWN_TURNS = {"turn_service": lambda m: delegations._service(m) and not m.get("fyi_now"),
             "turn_away": lambda m: forms.is_core(m) and m.get("away_card") is not None}


def _more(took, data):
    """The input held something its marks do not name: "FYI" messages riding with one of the messages (reducer._ride
    leaves their text on the carrier, fyi_note), or a background job's notice (an older hook: the prompt's head)."""
    return any(m.get("fyi_note") for m in took) or data.get("notice") is not None \
        or (data.get("prompt_head") or "").lstrip().startswith("<task-notification>")


def mark(sess, took, fresh, data):
    """turn.started: each kind holds when every message the turn took is of it. Another message taken in, an insertion
    mid-turn too, makes it an ordinary turn. A new turn without a marker (Claude Code woke it: a background job of some
    earlier turn ended) is ordinary: its result may be the owner's. turn_away ends also by what comes with no mark of
    its own: an "FYI" in the same input, a notice in the middle of the turn (_more); turn_service does not look at
    those."""
    for key, own in OWN_TURNS.items():
        more = key == "turn_away" and _more(took, data)
        if took and all(m and own(m) for m in took) and (fresh or sess.get(key)) and not more:
            sess[key] = True
        elif took or fresh or more:
            sess.pop(key, None)   # no key on ordinary turns: the state (and a snapshot of it) stays as it was


def over(sess):
    """turn.result is counted, whatever it was («—», an empty one and a failure too): the turn is over, and the mark of
    a turn on the away card with it. Not at turn.stopped: it comes before the result. turn_service stays until the
    next turn.started."""
    if sess:
        sess.pop("turn_away", None)


def began(sess, data):
    """session.started: a turn cut with its process (a crash, a restart) or by /clear has no result, so its mark goes
    here. A compaction is no such end: Claude Code may do it in the middle of the turn."""
    if data.get("source") != "compact":
        over(sess)


def _away(st, sess):
    """A turn on the away card while he is still away: back mid-turn, what it says is for him."""
    return bool(sess.get("turn_away")) and st["owner"].get("state") == "away"


def own_work(st, sess):
    """The current turn is the session's own work (OWN_TURNS): its result is not for the owner."""
    return bool(sess.get("turn_service")) or _away(st, sess)


def settle(st, sess, seq, data, his):
    """turn.result with an answer, the core's verdict once: is the result the session's own work, not one for the owner
    (not his turn, not an answer to his task — `his`)? The result of a quiet away turn (a model's answer, not a
    command's output) is marked quiet_out besides: Telegram reads the mark, as owner_reply. A handover before sleep is
    the session's own work too: the page does not show it (asiderows), so it is no "new" and no line in the list."""
    service = (own_work(st, sess) or asiderows.handover(st, sess, seq, data)) and not his
    if service and _away(st, sess) and data.get("turns") != 0:
        sess["quiet_out"] = seq
    return service


def quiet_row(st, name):
    """The page: a text of a quiet away turn may be the reply of its turn — the row is marked; the page does not take
    such a turn's last text as a reply (no reply, as after a «—»), its words stay in the steps."""
    return {"quiet": True} if _away(st, st["sessions"].get(name) or {}) else {}


def told(row, turns):
    """The page: the core counted the turn's result as "new" for the owner, so its last text is the reply. Its row may
    be marked quiet all the same: he came back, or a background job's notice came, after the text and before the result.
    A built-in command's output (turns 0) changes no quiet row: on Codex it has no row of its own, and the last text is
    of the away turn before it, however that one ended."""
    row["news"] = True
    if turns != 0:
        row.pop("quiet", None)


def quiet_data(sess, seq, data):
    """Telegram, as of the result (its send queue): a result marked quiet_out goes on as a «—», a quiet one."""
    return {**(data or {}), "text": "—"} if sess.get("quiet_out") == seq else data
