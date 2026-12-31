"""What the owner is already asked for: the open question cards of the sessions and the items of the to-do lists the
modules publish. The watchdog compares a "waits for you" mark with them (modules/watch/covered.py), so that it does not ask
a second time for what an item or a card already asks.

A module publishes its list in its state key `todo` (EXTENDING.md, as for owner.item_card) and what it keeps for later -
an item put off, one that shows on its day - in the key `todo_later`: [{id, title, session?, need?, since?}]. A hub without
such a module has only the cards here. Items made of the marks themselves (kind "attention") ask nothing of their own."""
import re

from core import owner

KEYS = ("todo", "todo_later")
STEM = 5            # letters of a word that count: the endings of a word differ between a title and its retelling
WORD = re.compile(r"[^\W_]{4,}")
MOST = 12           # items compared with one request


def stems(text):
    """The words of a text (4 letters and more, any script) by their beginnings."""
    return {w[:STEM] for w in WORD.findall(str(text or "").casefold().replace("\u0451", "\u0435"))}


def _line(value, limit):
    return " ".join(str(value or "").split())[:limit]


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def items(st):
    """{id: {id, session, title, need, since, question, refs}} - the items of the lists the modules publish, open and put
    off; question - it waits for an answer, not for a deed."""
    out = {}
    for key in KEYS:
        for state in (st.get("mods") or {}).values():
            rows = (state.get(key) or {}).get("value")
            for row in rows if isinstance(rows, list) else ():
                ident = row.get("id") if isinstance(row, dict) else None
                if isinstance(ident, str) and ident and row.get("kind") != "attention" and _line(row.get("title"), 1):
                    out.setdefault(ident, {"id": ident, "session": str(row.get("session") or ""),
                                           "title": _line(row["title"], 200),
                                           "need": _line(row.get("need") or row.get("what"), 700),
                                           "since": _number(row.get("since")), "question": row.get("kind") == "question",
                                           "refs": {ident, str(row.get("card") or ident)}})
    return out


def everything(st, name, now):
    """items and the open cards of the sessions other than name, a card once: a list may carry it as an item too, and its row may
    be cut, so the words are the card's own."""
    out = items(st)
    listed = {ref: it for it in out.values() for ref in it["refs"]}
    for sess in st["sessions"].values():
        if sess["name"] == name or sess.get("state") == "removed":
            continue
        for ask in owner.open_asks(sess, now):
            it = listed.get(ask["id"]) or listed.get(f"q:{sess['name']}:{ask['request_id']}")
            if it is None:
                it = out[ask["id"]] = {"id": ask["id"], "since": owner.ask_since(ask), "need": "", "refs": {ask["id"]}}
            it.update(session=sess["name"], title=_line(owner.question_text(ask), 700), question=True)
    return out


def named(ident, text):
    """The text names the item by its id, as a whole word."""
    return bool(re.search(r"(?<![\w:-])" + re.escape(ident) + r"(?![\w-])", text))


def near(st, name, text, now):
    """The things already asked that the text may be about, the closest first, up to MOST: named by the id or sharing
    a word with it."""
    said, out = stems(text), []
    for it in everything(st, name, now).values():
        common = len(said & stems(f"{it['title']} {it['need']}"))
        cited = any(named(i, text) for i in it["refs"])
        if cited or common:
            out.append((not cited, -common, it["id"], it))
    return [row[-1] for row in sorted(out, key=lambda r: r[:3])[:MOST]]


def same(ask, it):
    """May the request be the thing it (None - no): they share a word, or the request names it by its id."""
    return bool(it) and (any(named(i, ask) for i in it["refs"]) or bool(stems(ask) & stems(f"{it['title']} {it['need']}")))


def off(sess, data, itself):
    """The mark of a session goes by a session.attention_off fact (itself - the session's own word, which also holds for a turn
    not marked yet). A fact with `since` is about the mark of that time (the watchdog compared it with a new item): if a newer mark
    has replaced it, nothing is done."""
    if "since" in data and data["since"] != (sess.get("attention") or {}).get("since"):
        return
    if sess.pop("attention", None) or itself:   # a mark is always of the latest turn: turn.started drops it
        sess["attention_off"] = sess.get("turn_seq")
