"""Is what a "waits for you" mark would say already asked of the owner? The open cards and to-do items (core/asked.py) that share
words with the mark's line go to the model with it: it splits the line into separate requests and names, for each, the listed
thing that asks for the same. Only what is left makes a mark; a mark whose request becomes a card or an item later goes.

The question whether a result waits for the owner (watch.NEEDS_PROMPT) does not see the list: with it in the same question the
model called one real request in ten "nothing needed". So this is a question of its own, and only for a mark that is
decided and has something like it on the list."""
import collections
import fnmatch
import os
import time

from core import asked, modrun, queuebatch, spool

PROMPT = (
    "The owner of a hub of agent sessions has a list of things already asked of him: question cards and to-do items (LIST)."
    " One more line is about to be shown to him (REQUEST); CONTEXT is the end of the report it comes from. Find what in "
    "REQUEST the list already asks. Split REQUEST into separate requests, none left out, nothing added from CONTEXT; how, "
    "where, when, with what to do a thing, what to look at while doing it, and what it is for belong to that request and "
    "are not requests of their own. For each: what - the request in its words; deed - true if he is to carry something out "
    "(send, pay, sign, save, press, open, log in, bring), false if he is to answer, choose, decide, agree or approve; id - "
    "the closest line of LIST, or an empty string; line - what that line itself asks him to do, in a few words; same - true"
    " if doing what the line says, or answering its question, settles this request too, so that showing both is showing one"
    " thing twice: other words, a reminder, more or fewer details, one step of the line's own action, a choice between "
    "options of the very question the line puts. same is false if after that the request would still wait for him: another "
    "action (to decide or approve is not to do, send, pay or sign it; to say, show or check one thing is not to do "
    "another), another question, object, amount or addressee, or something the line only mentions. A common person, project"
    " or subject is not enough. In doubt - false. Answer with JSON only.")
SCHEMA = {"type": "object", "required": ["asks"], "properties": {
    "asks": {"type": "array", "items": {"type": "object", "required": ["what", "deed", "id", "line", "same"], "properties": {
        "what": {"type": "string"}, "deed": {"type": "boolean"}, "id": {"type": "string"},
        "line": {"type": "string"}, "same": {"type": "boolean"}}}}}}

# needs - is there anything left to mark; ask - the line of the mark
Left = collections.namedtuple("Left", "needs ask")
NOTHING = Left(False, "")


def model(text, careful=False):
    """Haiku: the requests of the line, each with the listed thing that asks for the same → {"asks": [...]}. careful - with
    thinking (compare)."""
    from modules.watch import watch
    return watch._claude(text, PROMPT, SCHEMA, quick=not careful)


def question(things, ask, context):
    """The input of the question."""
    rows = [f"- {it['id']} (session {it['session'] or '-'}): {it['title']}" + (f" - {it['need']}" if it["need"] else "")
            for it in things]
    return "LIST:\n" + "\n".join(rows) + f"\n\nREQUEST:\n{ask}\n\nCONTEXT:\n{context}"


def split(op, things):
    """(the requests of the model's answer, those of them nothing listed asks for). A match counts only for a listed
    thing the request shares a word with or names by its id: a wrong id must not hide a request (matched)."""
    by_id = {it["id"]: it for it in things}
    asks = [a for a in op.get("asks") or () if isinstance(a, dict) and str(a.get("what") or "").strip()]
    return asks, [str(a["what"]).strip() for a in asks if not matched(a, by_id.get(str(a.get("id") or "").strip()))]


def matched(a, it):
    """The request a of the model's answer is what the listed thing it already asks. A deed is never covered by a question
    that waits for an answer: the answer decides, it does not do."""
    return a.get("same") is True and not (a.get("deed") and it and it["question"]) and asked.same(str(a["what"]), it)


def compare(w, things, ask, context):
    """split of the model's answer about the line (w - the Watcher). It did not answer - ([], []): the line stays as it
    is, a line too many is better than a lost request. The quick answer alone hides nothing: when it finds a match, the
    careful one decides (of the real requests the quick one hid in a month's marks, it gave most back)."""
    text = question(things, ask, context)
    try:
        asks, rest = split(w.covers(text), things)
        return split(w.covers(text, careful=True), things) if len(rest) < len(asks) else (asks, rest)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"watch: the model did not compare a mark with the open items ({e!r})", flush=True)
        return [], []


def seen(w):
    """The hub's state with only the lists the owner still sees: written by the present launch of a module that runs. What a
    module switched off or stopped after failures had published stays in the state and covers nothing."""
    recs, mods = w.state.get("modules") or {}, {}
    for name, mine in (w.state.get("mods") or {}).items():
        lists = {k: mine[k] for k in asked.KEYS if mine.get(k)}
        rec = recs.get(name) or {}
        if lists and rec.get("ready") and rec.get("state") not in modrun.STOPPED \
                and rec["ready"] == (modrun.run_of(w.state_dir, name) or {}).get("launch"):
            mods[name] = {k: r for k, r in lists.items() if r.get("launch") == rec["ready"]}
    return {**w.state, "mods": mods}


def left(w, name, ask, text, now):
    """What of the line ask of the result text of the session name is still to be asked → Left."""
    ask = " ".join(str(ask or "").split())
    things = asked.near(seen(w), name, ask, now)
    asks, rest = compare(w, things, ask, text) if things else ([], [])
    if len(rest) == len(asks):
        return Left(True, ask)
    return Left(bool(rest), "; ".join(rest))


def mark(w, name, res, op, end, now):
    """The model's answer op about the end of a result becomes a mark, less what is already asked (left)."""
    rest = left(w, name, op.get("ask"), end, now) if op.get("needs") else NOTHING
    w.refresh(now)   # while the model read the result, the session could have started working again
    if not w.waiting(name, res):
        return
    del w.results[name]
    if not rest.needs:
        return
    from modules.watch import watch
    ask = rest.ask[:200] or None
    print(f"{time.strftime('%H:%M:%S')} watch: {name} — the result waits for the owner: {ask or ''}", flush=True)
    spool.put(os.path.join(w.state_dir, "spool"), "watch.needs_owner", name, {
        "p": 1.0, "ask": ask, "text": watch.tail(res["text"]), "seen_at": w.seen_at, "channel": "cli", "owner": True}, src="watch")


def recheck(w, now):
    """A standing mark whose request has since become a card or an item goes. The model is asked only when a thing newer than
    the mark shares words with its line, once per thing."""
    for name, sess in list(w.state["sessions"].items()) if w.needs else ():
        mark = sess.get("attention")
        if not mark or sess["state"] != "idle":
            continue
        ask = str(mark.get("ask") or mark.get("text") or "")
        things = [it for it in asked.near(seen(w), name, ask, now) if it["since"] > mark["since"]]
        fresh = {(name, mark["since"], it["id"]) for it in things} - w.compared
        if not fresh:
            continue
        w.compared |= fresh
        asks, rest = compare(w, things, ask, str(mark.get("text") or ""))
        if asks and not rest:
            print(f"{time.strftime('%H:%M:%S')} watch: {name} — what it asked is now a card or an item, the mark goes", flush=True)
            spool.put(os.path.join(w.state_dir, "spool"), "session.attention_off", name, {
                "since": mark["since"], "channel": "cli", "owner": True}, src="watch")


def owner_turn(st, head):
    """Is the turn (its turn.started) on the owner's own message, alone or in a batch; None - its messages are not known."""
    began = [st["messages"].get(m or "") for m in queuebatch.with_head(st, (head.get("data") or {}).get("marker"))]
    return any(m.get("from_owner") for m in began if m) if any(began) else None


def retells(w, name):
    """A result of a reviewer in a turn the owner did not start (one whose start is not known is judged as usual)."""
    return w.by_owner.get(name) is False and reviewer(name, w.cfg)


def reviewer(name, cfg=None):
    """Is the session one of watch.json `reviewers` (names, "critic-*"): it checks the cards and items of others, so what its result
    says the owner has to do is theirs. Its own cards and items work as before."""
    if cfg is None:
        from modules.watch import watch
        cfg = watch.config()
    names = cfg.get("reviewers")
    return isinstance(names, list) and any(isinstance(n, str) and n and fnmatch.fnmatchcase(name, n) for n in names)
