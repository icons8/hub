"""The feed rows of a card to the owner (a question or a permission form): asked (ask), answered (answer), and taken
off without an answer (gone) — withdrawn by the session that asked, the hub or the owner, or dismissed by the owner's x.
Without the gone row a reader had to guess a card's end from "no longer pending and no answer row", which also matches
a card whose answer it has not loaded yet. A card permitted on its own (auto allow) is a service row of views._items."""
from core import reducer, tools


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


def _gone(st, ev, base, name, data):
    if not name:
        return []
    # the closing record the fold just kept (reducer._answered) has the card's request and id; with none, what the fact names
    rec = next((r for r in (st["sessions"].get(name) or {}).get("answered") or [] if r.get("seq") == ev["seq"]), {})
    how = "withdrawn" if ev["type"] == "question.withdrawn" else "dismissed"
    why = str(data.get("why") or "").strip()[:reducer.ANSWERED_WHY] if how == "withdrawn" else ""
    by = "owner" if tools.from_owner(data) else data.get("sender") if isinstance(data.get("sender"), str) else None
    return [(name, {**base, "kind": "gone", "request_id": rec.get("request_id") or data.get("request_id"),
                    "id": rec.get("id") or data.get("id"), "how": how, "why": why or None, "by": by})]


ROWS = {"permission.requested": _ask, "permission.answered": _answer, "question.withdrawn": _gone,
        "question.dismissed": _gone}
KINDS = tuple(ROWS)


def rows(st, ev, base):
    """[(session, row)] of a card event of KINDS, by the state after it."""
    return ROWS[ev["type"]](st, ev, base, ev.get("entity"), ev.get("data") or {})
