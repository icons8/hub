"""The owner's words that closed a card and turned out to be about something else: the session puts the card back.

Words the owner writes to a session with one card open are the answer to that card (reducer._received). Often they are
about another matter ("tell me point by point what is done"), and the question was gone unanswered. The core does not
guess which it was: the session that reads the words does. It is told how beside the words (HINT), and
`hub question back qN` (question.reopened) opens the same card again: its number, question, options, place, the time it
was first shown (so its 24 hours and its reminders go on, not anew). The words stay, as an ordinary message of the owner
that answers nothing: no gate finds an answer to qN in them.

Only the session's own card, closed by plain words: not by a button, an option typed as it is written, a card the owner
named or quoted, the hub's `--card`, a deputy; never a card of the core (the bus, a secret) or of the liaison, whose
cards are the bus's gate. While the session reads the words, or later, until the owner writes to it or presses
something again. What the closed card was lies on the message with the words (WAS) and goes with it."""
from core import budget, chain, coretext, delegations, deputyroute, errands, liaison, owner, questions
from core.coretext import T
from core.machines import DELEGATION, decide
from core.tools import Rejected

WAS = "card_was"     # on the words that closed a card: {ask, at, n?, l10n?} to open it again
BACK = "card_back"   # on the same message once the card is back: its number

# in the core's service note under the words, read by the session only
HINT = ("If these words are not about question {id}, put its card back first: hub question back {id} - then do what they "
        "ask. Do not ask the same question with a new card.")
WHO = T("core.cardback.who", "only the session that asked puts its card back, from its own turn")
NOT_WORDS = T("core.cardback.not_words",
              "{id} is not a card of yours that the owner's words in your chat closed: a button, an option or a card they "
              "named is their answer, and it stays")
OVER = T("core.cardback.over", "{id} is over: its time has run out, or there is nothing left to decide on it; still needed - ask again")
LATER = T("core.cardback.later", "the owner has written or answered to you since: {id} stays closed; still needed - ask again")


def _reducer():
    from core import reducer   # reducer imports this module
    return reducer


def command(rest, me, asker, put):
    """hub question withdraw <qN> ["why"] | back <qN> (bin/hub)."""
    verb, qid, *why = rest
    if verb == "back":
        put("question.reopened", me, {"id": qid})
    else:
        put("question.withdrawn", asker(qid), {"id": qid, "why": why[0] if why else ""})


def _key(sess, ask):
    return f"q:{sess['name']}:{ask['request_id']}"


def close(st, ev, sess, ask, msg, named):
    """The owner's words msg answer the card: it leaves the session, the message is marked. named - they named the card."""
    r = _reducer()
    was = {"ask": ask, "at": sess["asks"].index(ask), **({"l10n": msg["l10n"]} if msg.get("l10n") else {})}
    deputyroute.owner_answered(st, ev, sess, ask)   # a deputy's answer on it is no ground any more
    sess["asks"].remove(ask)
    n = st["owner"]["reminders"].pop(_key(sess, ask), None)
    msg["answers_question"] = ask["id"]
    r._worded(st, msg, ask, {"": msg["text"]})
    # the raw answer: the feed shows it on one line, without the "answer to question ..." prefix
    msg["answer_body"] = msg["text"]
    if ask.get("delegation"):
        msg["for_delegation"] = ask["delegation"]
    if not named and not liaison.is_liaison(st, sess["name"]) and owner.own_words(ask, {"": msg["text"]}):
        msg[WAS] = {**was, **({"n": n} if n else {})}
        msg["routing_note"] = r._join_note(msg.get("routing_note"), HINT.format(id=ask["id"]))
    coretext.prepend(msg, r.ANSWER_HEAD.format(id=ask["id"], question=owner.question_text(ask)[:120]) + " ")


def reopen(st, ev, data):
    """question.reopened: the card is open again, the words answer nothing. Open already - nothing changes."""
    sess, qid = st["sessions"].get(ev.get("entity") or ""), str(data.get("id") or "")
    if not sess or data.get("channel") != "session" or data.get("sender") != sess["name"]:
        raise Rejected(WHO)
    if any(a["id"] == qid for a in sess.get("asks") or []):
        return
    msg = _words(st, sess, qid)
    ask = msg[WAS]["ask"]
    if not owner.open_asks({"asks": [ask]}, ev["ts"]) or ask.get("budget_card") and not budget.gate(st):
        raise Rejected(OVER.format(id=qid))
    _put_back(st, sess, msg)
    errands.card_back(st, msg, qid, ev["ts"])
    _hub_told(st, ev, sess, ask, msg)
    _task_waits(st, ev, sess, ask, msg)


def _hub_told(st, ev, sess, ask, msg):
    """The owner is away: the hub gets the card as it gets the open ones, once in an absence."""
    if st["owner"]["state"] != "away" or not _reducer()._hub_sees(st, sess, ask):
        return
    if msg["created"] < (st["owner"].get("away_since") or 0):
        ask.pop("to_hub", None)   # what the hub was told in an earlier absence
    _reducer()._away_card(st, ev, sess, ask)


def _words(st, sess, qid):
    """The message whose words closed card qid, while it may still go back."""
    mine = _reducer()._messages_of(st, sess["name"])
    at = next((i for i, m in enumerate(mine) if m.get("answers_question") == qid and m.get(WAS)
               and m["state"] == "delivered"), None)
    if at is None:
        raise Rejected(NOT_WORDS.format(id=qid))
    if not _reading(sess, mine[at]) and any(_answers_anew(m) for m in mine[at + 1:]):
        raise Rejected(LATER.format(id=qid))
    return mine[at]


def _reading(sess, msg):
    """The session's turn that took these words is still running."""
    return sess["state"] in chain.BUSY and msg["id"] in (
        *_reducer()._took(sess), sess.get("turn_marker"), *(sess.get("inserted_unread") or ()))   # urgent words: typed into it


def _answers_anew(m):
    """The owner's later word to the session: written, pressed or passed on by the hub; a command is not one, nor one that
    never reached it (deleted from the queue)."""
    return bool(m.get("from_owner") or m.get("re")) and m["state"] != "failed" and not (m.get("command") or m.get("action"))


def _put_back(st, sess, msg):
    was = msg.pop(WAS)
    ask, asks = was["ask"], sess.setdefault("asks", [])
    asks.insert(min(was["at"], len(asks)), ask)
    if was.get("n"):
        st["owner"]["reminders"][_key(sess, ask)] = was["n"]
    msg.pop("l10n", None)
    msg.update(text=msg.pop("answer_body"), **({"l10n": was["l10n"]} if was.get("l10n") else {}))
    for k in ("answers_question", "for_delegation", "worded"):
        msg.pop(k, None)
    note = msg["routing_note"].replace(HINT.format(id=ask["id"]), "").strip()
    msg.pop("routing_note")
    msg.update({BACK: ask["id"], **({"routing_note": note} if note else {})})
    if sess.get("turn_worded") == ask["id"]:
        sess.pop("turn_worded")
    if (sess.get("card_owed") or {}).get("q") == ask["id"]:
        sess.pop("card_owed")
    questions.reopened(st, ask["id"])


def _task_waits(st, ev, sess, ask, msg):
    """The card's task waits for the owner again, and the turn on these words is no longer the task's: its result is the
    answer to them, as on any other message of the owner."""
    r, d = _reducer(), st["delegations"].get(ask.get("delegation") or "")
    if not d or d["session"] != sess["name"]:
        return
    if sess["state"] in chain.BUSY and r._head(sess) == msg["id"] and sess.get("delegation") == d["id"]:
        sess["delegation"] = sess["last_task"] = None
    if decide(DELEGATION, d["state"], "_asks_owner")[0] is not None:
        delegations.move(st, d, "_asks_owner", ev, {"new_message": r.new_message,
                                                    "notify": lambda e, text, **kw: r._notify_hub(st, e, text, **kw)})


def row(reader, ev):
    """The page's feed (views.Reader): the words' row is the owner's ordinary line again, not the answer to a card."""
    if ev["type"] != "question.reopened":
        return
    qid, msgs = (ev.get("data") or {}).get("id"), reader.state["messages"]
    for it in reader.timelines.get(ev.get("entity")) or []:
        msg = msgs.get(it.get("id") or "") if it.get("kind") == "in" else None
        if msg and msg.get(BACK) == qid and it.get("text") != msg["text"]:
            it["text"] = msg["text"]
            it.pop("label", None)
            reader.touch(ev["entity"], it)
