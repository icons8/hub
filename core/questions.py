"""Cards by number (state "questions"): a card's number (qN) in any session's text is shown as the card's title with a
link that opens its session at the card — on the page and in Telegram — while the card is open and for
question_links_days after it was answered or closed; an older or unknown number stays text.

qN -> {session, title, state: open | answered | closed, answer (answered only), asked_ts, closed_ts (not open)}.
The reducer adds a card where it opens one (asked) and, after every event, notices the open cards that left their
session (settle): answered when the event answered it (the form's answers or the owner's words), closed otherwise
(withdrawn, dismissed, the session stopped). A card gone stale (owner.ASK_TTL) closes at the moment it went stale, and
a closed one is dropped after the kept days — both by the events' time, not the clock, so a replay gives the same
registry. "questions_open" lists the open numbers: settle looks only at them."""
from core import owner

DAYS = 3            # hub.json question_links_days (core/catalog.py), owner.settings -> owner.question_days
TITLE_MAX = 80      # the title is a link's text
ANSWER_MAX = 300
SWEEP_EVERY = 60    # seconds of event time between two sweeps


def days_of(value):
    """hub.json question_links_days -> whole days, 1..365; anything else is the default."""
    return value if type(value) is int and 1 <= value <= 365 else DAYS


def title(ask):
    """The first question's header, else the first line of the question."""
    qs = (ask.get("input") or {}).get("questions")
    first = qs[0] if isinstance(qs, list) and qs and isinstance(qs[0], dict) else {}
    head = str(first.get("header") or "").strip() or str(first.get("question") or "").strip().split("\n")[0].strip()
    return head[:TITLE_MAX]


def asked(st, ev, sess, ask):
    st.setdefault("questions", {})[ask["id"]] = {"session": sess["name"], "title": title(ask), "state": "open",
                                                 "asked_ts": ev["ts"]}
    st.setdefault("questions_open", []).append(ask["id"])


def settle(st, ev):
    """After an event: the open cards that left their session are answered or closed; then the sweep."""
    for qid in list(st.get("questions_open") or []):
        q = st["questions"].get(qid)
        sess = _home(st, qid, q) if q else None
        if q is None or sess is None or not any(a.get("id") == qid for a in sess.get("asks") or []):
            _close(st, ev, qid, q, sess)
    if ev["ts"] - st.get("questions_swept", 0) >= SWEEP_EVERY and st.get("questions"):
        st["questions_swept"] = ev["ts"]
        sweep(st, ev["ts"])


def _home(st, qid, q):
    """The session that holds the card: its own, or the one it was renamed to."""
    sess = st["sessions"].get(q["session"])
    if sess is not None:
        return sess
    for name, s in st["sessions"].items():
        if any(a.get("id") == qid for a in s.get("asks") or []):
            q["session"] = name
            return s
    return None


def _close(st, ev, qid, q, sess):
    st["questions_open"].remove(qid)
    if q is None:
        return
    q["closed_ts"] = ev["ts"]
    answer = _answer(st, ev, qid, sess)
    if answer is None:
        q["state"] = "closed"
    else:
        q["state"], q["answer"] = "answered", answer[:ANSWER_MAX]


def _answer(st, ev, qid, sess):
    """What this event answered the card with: the form's chosen options, or the owner's words; None — not answered."""
    data = ev.get("data") or {}
    rec = next((r for r in (sess or {}).get("answered") or [] if r.get("id") == qid and r.get("seq") == ev["seq"]), None)
    if rec is not None:
        answers = data.get("answers") if isinstance(data.get("answers"), dict) else {}
        said = "; ".join(" ".join(str(v).split()) for v in answers.values() if str(v).strip())
        return said if rec["how"] == "answered" and said else None
    msg = next((m for m in st["messages"].values() if m.get("answers_question") == qid), None)
    if msg is not None:
        return " ".join(str(msg.get("answer_body") or data.get("text") or "").split())
    return None


def sweep(st, ts):
    """A card gone stale closes when it went stale; a closed one is dropped after the kept days."""
    for qid in list(st.get("questions_open") or []):
        q = st["questions"].get(qid)
        sess = st["sessions"].get(q["session"]) if q else None
        ask = next((a for a in (sess or {}).get("asks") or [] if a.get("id") == qid), None)
        if ask is not None and not owner.waits_return(ask) and ts - owner.ask_since(ask) >= owner.ASK_TTL:
            st["questions_open"].remove(qid)
            q["state"], q["closed_ts"] = "closed", owner.ask_since(ask) + owner.ASK_TTL
    keep = st["owner"].get("question_days", DAYS) * 24 * 3600
    for qid in [k for k, q in st["questions"].items() if q["state"] != "open" and q["closed_ts"] < ts - keep]:
        del st["questions"][qid]


def view(st):
    """The registry for the page: qN -> [session, title, state, answer]."""
    return {k: [q["session"], q["title"], q["state"], q.get("answer") or ""] for k, q in (st.get("questions") or {}).items()}
