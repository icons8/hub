"""The card "a secret from the owner" (spec d3701002): a session lacks a key or a password, `hub secret ask` puts a card
into its feed, the owner types the value right there, and the value goes into the hub's vault — never into the journal,
an answer of the card or the session's conversation. The session gets the core's message with the secret's name, its
sites and whether commands may have it, and uses it as any secret (`hub secret fill`, `hub secret exec`).

- secret.asked (the session, modules/secrets/askcli.py): the card is an ask of the session itself with the mark
  hubbus.kind "secret", the way the core's other cards are (core/repocard.py, core/buscards.py): only its button
  «Won't give it» answers it, never words; the hub does not answer it for an owner who is away and no deputy takes it
  (reducer._owners_own, deputyroute.bus_gate). One card per session and name at a time: asked again, the core names the
  open one. Not for the liaison (other hubs ask it, they get no keys of the owner) and not for a mini-hub's executor (it
  asks the owner nothing: its lead puts the card up).
- The value never comes here: the page sends it to its own process (POST /api/secrets/card, modules/web/
  secretcardweb.py), which writes the vault and then the fact secret.saved with the card's number, the final sites and
  switch — no value. That fact closes the card; the same fact again (the page repeated it) is dropped; a save after the
  owner's «No» or close tells the session "after all" (the journal's order is the outcome). A save of the same name
  another way (the tab, `hub secret add`) closes it only with a new value: a note or a site edited is no key.
- «Won't give it» and the close button (busstate.card_answered) tell the session so; a withdrawal (the session itself)
  says nothing.

Values the card shows (sites, the switch, the secret's fields) are names the session read from the vault's metadata, as
`hub secret list` does; the page's process decides again under the vault's lock when the owner saves."""
import re

from core import askshow, i18n, owner, questions
from core.coretext import T
from core.tools import Rejected

KIND = "secret"
NO = "no"
WHY_MAX = 200       # the note of a new secret is the why: modules/secrets/vault.NOTE_MAX
SITES_MAX = 20      # vault.SITES_MAX
FIELDS_MAX = 14     # the login, the password and vault.FIELDS_MAX fields of its own
ITEM = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")       # vault.NAME (the core does not import the module)
ORIGIN = re.compile(r"^https?://[A-Za-z0-9._\[\]:-]{1,253}$")   # what vault.origin_of gives; the vault checks it again
REV = re.compile(r"^([0-9a-f]{8})?$")
FIELD = re.compile(r"^[a-z][a-z0-9-]{0,23}$")
CARD = re.compile(r"^secret:[A-Za-z0-9][A-Za-z0-9._-]{0,79}:\d{1,15}$")   # the request id: secret:<session>:<seq>

NOT_SESSION = T("core.secretcard.not_session", "a secret card is asked by a session, for itself")
NO_LIAISON = T("core.secretcard.no_liaison", "the liaison does not ask for secrets: other hubs get no keys of the owner")
ASK_BOSS = T("core.secretcard.ask_boss",
             "you are an executor of the mini-hub {boss}: ask it in words — `hub send {boss} \"I need the key … for …\"` — "
             "it puts the card up and passes you its answer")
ALREADY = T("core.secretcard.already", "card {id} for {item} is already open")
BAD = T("core.secretcard.bad", "hub secret ask: {what}")
GONE = T("core.secretcard.gone", "the session is not running")
OWN = T("core.secretcard.own", "the owner's secret: only the owner types the value")
SAVED = T("core.secretcard.saved",
          "The owner put the secret {item} into the hub (card {id}; sites: {sites}; commands: {commands}). Use it without "
          "seeing it: `hub secret exec --env VAR={item} -- <command>`, `hub secret fill {item}`.")
AFTER_ALL = T("core.secretcard.after_all",
              "The owner put the secret {item} into the hub after all (card {id}; sites: {sites}; commands: {commands}). "
              "Use it without seeing it: `hub secret exec --env VAR={item} -- <command>`, `hub secret fill {item}`.")
ELSEWHERE = T("core.secretcard.elsewhere",
              "The owner put a value of the secret {item} into the hub (card {id} is closed): `hub secret list` names its "
              "sites. Use it without seeing it: `hub secret exec --env VAR={item} -- <command>`, `hub secret fill {item}`.")
DECLINED = T("core.secretcard.declined",
             "The owner declined the secret {item} (card {id}). Do not ask for it again in this task: tell the owner what "
             "you cannot do without it.")
DISMISSED = T("core.secretcard.dismissed", "The owner closed the card for {item} ({id}) without an answer.")
STALE_ROW = T("core.secretcard.stale_row",
              "the key {item} (a `hub secret ask` card): if it is still needed, ask again with `hub secret ask {item}`, "
              "never with a form")
WORDS = T("core.secretcard.words", "a secret card is answered by its value field or its button, never by words")
NONE = T("core.secretcard.none", "none")
YES, NO_WORD = T("core.secretcard.yes", "yes"), T("core.secretcard.no_word", "no")


def is_card(ask):
    return ((ask or {}).get("hubbus") or {}).get("kind") == KIND


def _clean(data):
    """The request's fields checked (Rejected with the first that does not hold): {item, why, sites, commands, login,
    exists, rev, now_sites, now_commands, now_fields}."""
    item, why = data.get("item"), data.get("why")
    if not (isinstance(item, str) and ITEM.match(item)):
        raise Rejected(BAD.format(what="the name is Latin letters, digits, . _ -, up to 40 characters"))
    if not (isinstance(why, str) and why.strip() and len(why) <= WHY_MAX and why.isprintable()):
        raise Rejected(BAD.format(what=f"--why is one line of 1 to {WHY_MAX} characters"))
    out = {"item": item, "why": " ".join(why.split())}
    site = f"--site is an origin (https://host), up to {SITES_MAX}"
    for key, pattern, most, what in (("sites", ORIGIN, SITES_MAX, site), ("now_sites", ORIGIN, SITES_MAX, site),
                                     ("now_fields", FIELD, FIELDS_MAX, "the secret's fields")):
        out[key] = _names(data.get(key) or [], pattern, most, what)
    for key in ("commands", "login", "exists", "now_commands"):
        if not isinstance(data.get(key, False), bool):
            raise Rejected(BAD.format(what=key))
        out[key] = data.get(key, False)
    rev = data.get("rev", "")
    if not (isinstance(rev, str) and REV.match(rev)):
        raise Rejected(BAD.format(what="rev"))
    out["rev"] = rev
    return out


def _names(got, pattern, most, what):
    """A list of up to `most` names that all match `pattern`, without repeats."""
    if not (isinstance(got, list) and len(got) <= most and all(isinstance(s, str) and pattern.match(s) for s in got)):
        raise Rejected(BAD.format(what=what))
    return list(dict.fromkeys(got))


def asked(st, ev, data, ctx):
    """secret.asked: the session's request -> its card (or the reason it gets none)."""
    from core import delegations
    name = ev.get("entity")
    sess = _asker(st, name, data)
    req = _clean(data)
    mine = [a for a in sess.get("asks") or [] if is_card(a) and a["hubbus"].get("item") == req["item"]]
    live = owner.open_asks({"asks": mine}, ev["ts"])
    if live:
        raise Rejected(ALREADY.format(id=live[0]["id"], item=req["item"]))
    for a in mine:   # a stale one of this name (askexpired told the session to ask again): the new card takes its place
        sess["asks"].remove(a)
        st["owner"]["reminders"].pop(f"q:{name}:{a['request_id']}", None)
    lang = i18n.state_lang(st) or i18n.SOURCE
    card = form(lang, name, req)
    did, _ = delegations.open_task(st, name)
    sess.setdefault("asks", []).append({
        "id": f"q{ev['seq']}", "request_id": f"secret:{name}:{ev['seq']}", "tool": "AskUserQuestion",
        "input": card["input"], "interactive": True, "since": ev["ts"], **({"delegation": did} if did else {}), **askshow.field(st, sess, did),
        "hubbus": {"kind": KIND, "labels": card["labels"], "session": name, "of": name, "item": req["item"]}})
    questions.asked(st, ev, sess, sess["asks"][-1])


def _asker(st, name, data):
    """The session that may ask (its own request, running, not the liaison, not a mini-hub's executor), or Rejected."""
    from core import liaison, minihub
    sess = st["sessions"].get(name or "")
    if data.get("channel") != "session" or data.get("sender") != name or sess is None:
        raise Rejected(NOT_SESSION)
    if sess["state"] in minihub.GONE:
        raise Rejected(GONE)
    if liaison.is_liaison(st, name):
        raise Rejected(NO_LIAISON)
    boss = minihub.boss(st, sess)
    if boss:
        raise Rejected(ASK_BOSS.format(boss=boss))
    return sess


def form(lang, name, req):
    """The ask's input in the owner's language and the label by which its one button is told. The page draws the value
    field from the `secret` block of the question (modules/web/static/js/secretcard.js); Telegram and an older page show
    the question, which says where the value can be typed, and the button."""
    t = lambda key, **p: i18n.tr(lang, key, **p)  # noqa: E731
    replace = req["exists"]
    header = t("core.secretcard.header_replace" if replace else "core.secretcard.header", name=name, item=req["item"])
    question = t("core.secretcard.question_replace" if replace else "core.secretcard.question", name=name,
                 item=req["item"], why=req["why"])
    labels = {NO: t("core.secretcard.no")}
    block = {"item": req["item"], "exists": replace, "rev": req["rev"], "login": req["login"], "note": req["why"],
             "sites": req["sites"], "commands": req["commands"]}
    if replace:
        block.update(now_sites=req["now_sites"], now_commands=req["now_commands"], now_fields=req["now_fields"],
                     more_sites=[s for s in req["sites"] if s not in req["now_sites"]])
    return {"input": {"questions": [{"question": question, "header": header, "multiSelect": False,
                                     "options_only": True, "secret": block,
                                     "options": [{"label": labels[NO], "description": t("core.secretcard.no_why", name=name)}]}]},
            "labels": labels}


def _tell(st, ev, name, text):
    """The core's message to the session that asked; its turn continues its task (the result goes to whoever set it). A
    session gone (removed, closed, failed) gets nothing. Two in one event get their own numbers (new_message)."""
    from core import delegations, forms, minihub, reducer
    sess = st["sessions"].get(name or "")
    if sess is None or sess["state"] in minihub.GONE:
        return
    before = set(st["messages"])
    reducer.new_message(st, f"m{ev['seq']}", name, text, ev["ts"], origin=forms.ORIGIN_CORE)
    mid = next((m for m in st["messages"] if m not in before), None)
    did, _ = delegations.open_task(st, name)
    if did and mid:
        delegations.continued(st, name, mid, ev, did)


def _words(data):
    sites = data.get("sites") if isinstance(data.get("sites"), list) else []
    return {"sites": ", ".join(str(s) for s in sites[:SITES_MAX]) or NONE,
            "commands": YES if data.get("commands") is True else NO_WORD}


def answered(st, ev, ask, pick, actions):
    """«Won't give it», the close button or a withdrawal (busstate.card_answered has already taken the card off and
    written how it closed): the session learns which; a withdrawal is its own doing."""
    if ev["type"] == "question.withdrawn":
        return
    if ev["type"] == "permission.answered" and pick != NO and _worded(ev.get("data") or {}):
        raise Rejected(WORDS)   # words (a value typed as an answer?): not this card's way; a "deny" is a «No»
    text = DISMISSED if ev["type"] == "question.dismissed" else DECLINED
    _tell(st, ev, ask["hubbus"].get("session"), text.format(item=ask["hubbus"].get("item"), id=ask["id"]))


def _worded(data):
    """An answer with text of its own (not a deny, not empty)."""
    answers = data.get("answers") if isinstance(data.get("answers"), dict) else {}
    return data.get("behavior") != "deny" and any(str(v).strip() for v in answers.values())


def saved(st, ev, data, ctx=None):
    """secret.saved: the card's own save (card) closes it; the same name saved another way with a new value closes the
    open cards of that name; a note, a site or a field edited closes nothing."""
    from core import tools
    item, card = data.get("item"), data.get("card")
    if not (isinstance(item, str) and ITEM.match(item)):
        return
    own = isinstance(card, str) and CARD.match(card) and tools.from_owner(data) and data.get("channel") == "web"
    if own:
        _own(st, ev, data, card, item)
    elif not ((tools.from_owner(data) or data.get("by") == "terminal") and {"value", "new"} & set(data.get("changed") or [])):
        return   # a session's own `hub secret add` is no owner's answer (the terminal's is): the owner still decides
    while True:   # the other open cards of this name: the value is there now
        holder, ask = _find(st, lambda a: is_card(a) and a["hubbus"].get("item") == item)
        if ask is None:
            return
        _close(st, ev, holder, ask)
        text = SAVED.format(item=item, id=ask["id"], **_words(data)) if own else ELSEWHERE.format(item=item, id=ask["id"])
        _tell(st, ev, ask["hubbus"]["session"], text)


def _own(st, ev, data, card, item):
    """The card's own save: the card open — closed and the session told; closed already — _late."""
    holder, ask = _find(st, lambda a: a.get("request_id") == card and is_card(a) and a["hubbus"].get("item") == item)
    if ask is None:
        return _late(st, ev, data, card, item)
    _close(st, ev, holder, ask)
    _tell(st, ev, ask["hubbus"]["session"], SAVED.format(item=item, id=ask["id"], **_words(data)))


def _late(st, ev, data, card, item):
    """The card's own save came after the card closed: a repeat of the same save (already answered by it) — nothing; a
    save after the owner's «No» or close — "after all"; a card withdrawn or of a session gone — nothing."""
    name = card.split(":")[1]
    sess = st["sessions"].get(name)
    rec = next((r for r in (sess or {}).get("answered") or [] if r.get("request_id") == card), None)
    if sess is None or rec is None or rec.get("secret") or rec.get("how") == "withdrawn":
        return
    rec["secret"] = True
    _tell(st, ev, name, AFTER_ALL.format(item=item, id=rec.get("id") or card, **_words(data)))


def _find(st, match):
    for holder in st["sessions"].values():
        for a in holder.get("asks") or []:
            if match(a):
                return holder, a
    return None, None


def _close(st, ev, holder, ask):
    """The card is answered by the value put in: off its holder, the answer recorded without the value."""
    from core import reducer
    holder["asks"].remove(ask)
    st["owner"]["reminders"].pop(f"q:{holder['name']}:{ask['request_id']}", None)
    reducer._answered(holder, ev, {**(ev.get("data") or {}), "request_id": ask["request_id"]}, "allow", ask=ask)
    holder["answered"][-1].update(secret=True, item=ask["hubbus"].get("item"))   # Telegram's line names the key
    q = (st.get("questions") or {}).get(ask["id"])
    if q is not None and ask["id"] in (st.get("questions_open") or []):   # the registry (core/questions.py): answered,
        st["questions_open"].remove(ask["id"])                           # not closed — its settle sees no answers here
        q.update(state="answered", answer="🔑 " + ask["hubbus"].get("item", ""), closed_ts=ev["ts"])


def stale_row(ask):
    """The row of a stale card in the core's "your questions went stale" message: a secret card is asked again with
    `hub secret ask`, never with a form (the form would carry the value through the journal); None for any other card."""
    return STALE_ROW.format(item=ask["hubbus"].get("item")) if is_card(ask) else None
