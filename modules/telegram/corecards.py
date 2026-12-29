"""The core's own cards in the owner's Telegram: the card "make this folder a git repository" (core/repocard.py) and a
secret card (core/secretcard.py, spec d3701002). Both are asks of a session with the mark hubbus.kind, numbered by the
fact that opened them; the bot shows them as a form of buttons only (options_only), and a secret card says in its
question where its value can be typed: never here (Telegram does not encrypt to this machine). A secret card the core
closed by a value put in — on its own page field, the same name saved by the owner on the tab, a second session's card
of that name — loses its buttons here too, with the key's name as its line (gone)."""

EVENTS = ("session.parallel_set", "session.folder", "secret.asked", "secret.saved", "question.reopened")
KINDS = ("repo", "secret")
PREFIX = "secret:"


def core_card(bot, st, kind, data, ev):
    """(kind, session, data) as a form event for the core card this fact opened (the number meeting a folder that is not
    git, whichever came last; a secret asked) -> permission.requested; None — no card to show. A fact of the secrets also
    closes here the secret cards gone from the core (gone)."""
    if kind.startswith("secret."):
        gone(bot, st, data)
    if kind == "secret.saved":
        return None
    if kind == "question.reopened":
        return _back(bot, st, ev.get("entity"), data.get("id"))
    qid = f"q{ev.get('seq')}"
    for sname, sess in st["sessions"].items():
        for a in sess.get("asks") or []:
            if a.get("id") == qid and (a.get("hubbus") or {}).get("kind") in KINDS:
                return "permission.requested", sname, {"request_id": a["request_id"], "tool": "AskUserQuestion",
                                                       "input": a.get("input") or {}, "interactive": True}
    return None


def _back(bot, st, name, qid):
    """A session's card the owner's words had closed is open again (core/cardback.py): sent anew, once - while the one
    already in the chat still has its buttons, nothing is sent; the closed one stays there as it is."""
    ask = next((a for a in (st["sessions"].get(name) or {}).get("asks") or [] if a.get("id") == qid), None)
    if ask is None:
        return None
    for key, had in list(bot.st["asks"].items()):
        if (had.get("session"), had.get("request_id")) == (name, ask["request_id"]):
            if not had.get("done"):
                return None
            del bot.st["asks"][key]
    return "permission.requested", name, {"request_id": ask["request_id"], "tool": "AskUserQuestion",
                                          "input": ask.get("input") or {}, "interactive": True}


def gone(bot, st, data):
    """The secret cards the bot shows that the core closed by a value put in (the answer's record marks it: secret, with
    the card's own name) lose their buttons with "🔑 <that name>" as their line. Any other closing (withdrawn, the session
    gone, a stale one asked again) is the bot's sweep_asks's, with its neutral line; and nothing while the bot's outbox
    holds an event: a half-sent card closed now would come back with the repeat (as sweep_asks)."""
    if getattr(bot, "outbox", None):
        return
    for ask in list((bot.st.get("asks") or {}).values()):
        rec = _put_in(st, ask)
        if rec is not None:
            bot.close_ask(ask["session"], {"request_id": ask["request_id"], "channel": "web", "behavior": "allow",
                                           "answers": {"": "🔑 " + str(rec.get("item") or data.get("item") or "")}})


def _put_in(st, ask):
    """The core's record of a value put into this secret card the bot still shows, or None."""
    rid = ask.get("request_id")
    if not (isinstance(rid, str) and rid.startswith(PREFIX)) or ask.get("done"):
        return None
    sess = st["sessions"].get(ask.get("session") or "") or {}
    return next((r for r in sess.get("answered") or [] if r.get("request_id") == rid and r.get("secret")), None)
