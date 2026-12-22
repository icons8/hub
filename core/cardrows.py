"""The feed rows of a card to the owner (a question or a permission form): asked (ask), answered (answer), and taken
off without an answer (gone) — withdrawn by the session that asked, the hub or the owner, or dismissed by the owner's x.
Without the gone row a reader had to guess a card's end from "no longer pending and no answer row", which also matches
a card whose answer it has not loaded yet. The core's own cards (a secret, a repository, the bus) have no ask row, so no
gone row either. A card permitted on its own (auto allow) is a service row of views._items."""
from core import i18n, reducer, tools


def _ask(st, ev, base, name, data):
    return [(name, {**base, "kind": "ask", "request_id": data.get("request_id"), "tool": data.get("tool"),
                    "input": data.get("input") or {}})]


def _answer(st, ev, base, name, data):
    # the hub's answer for the owner while he was away (spec d2549241) is not his: its own channel mark
    # (only the hub's is accepted with a why from a session: the core refuses everyone else's, core/reducer._hub_answers)
    hub = data.get("channel") == "session" and bool(data.get("why"))
    return [(name, {**base, "kind": "answer", "request_id": data.get("request_id"),
                    "behavior": data.get("behavior"), "answers": data.get("answers"),
                    "channel": "hub" if hub else data.get("channel") or ev.get("src")})]


def _gone_text(qid, how, by, why):
    """The row in words, for a reader that does not know the kind (an open page of an earlier version, hub show)."""
    if how == "dismissed":
        text = i18n.t("core.views.card_dismissed", id=qid)
    elif by == "owner":
        text = i18n.t("core.views.card_withdrawn_owner", id=qid)
    else:
        text = i18n.t("core.views.card_withdrawn", id=qid, by=by)
    return text + (f": {why}" if why else "")


def _closing(st, name, seq):
    """The closing record the fold just kept (reducer._answered): the card's request and id; {} — none."""
    sess = st["sessions"].get(name) or {}
    return next((r for r in sess.get("answered") or [] if r.get("seq") == seq), {})


def _by(data):
    if tools.from_owner(data):
        return "owner"
    return data.get("sender") if isinstance(data.get("sender"), str) else None


def _gone(st, ev, base, name, data):
    rec = _closing(st, name, ev["seq"]) if name else {}
    if not name or rec.get("core"):
        return []   # a card the core put up itself (no permission.requested): the timeline has no ask row it would end
    how = "withdrawn" if ev["type"] == "question.withdrawn" else "dismissed"
    why = str(data.get("why") or "").strip()[:reducer.ANSWERED_WHY] if how == "withdrawn" else ""
    by = _by(data)
    qid = rec.get("id") or data.get("id")
    return [(name, {**base, "kind": "gone", "request_id": rec.get("request_id") or data.get("request_id"), "id": qid,
                    "how": how, "why": why or None, "by": by, "text": _gone_text(qid, how, by, why)})]


ROWS = {"permission.requested": _ask, "permission.answered": _answer, "question.withdrawn": _gone,
        "question.dismissed": _gone}
KINDS = tuple(ROWS)


def rows(st, ev, base):
    """[(session, row)] of a card event of KINDS, by the state after it."""
    return ROWS[ev["type"]](st, ev, base, ev.get("entity"), ev.get("data") or {})
