"""The owner's words that came through the page's voice control (specs d4041261, section 4, and d4704025, section 5): the
field `spoken` of a message.received, written by the page only.

- "voice": said and sent by voice. The owner's word with full rights (his decision of 28.12): every gate takes it as a typed
  one. It goes to the very session it names or nowhere (admitted refuses it with the code spoken_route) and closes no card
  that merely happens to be open: a card is answered by name - permission.answered with the same mark, or the hub's
  `--for mN --card qN`. The session reads the mark in the label and what dictation may have done in a service note (note).
  Only the rights in RIGHTS are given by a press.
- "sent": what the pages before that decision write for the same. A core that says so (WORD) takes it for "voice"; in the
  journal of an earlier core it stays what it was there: no word of the owner's for the gates that ask for it (his), since
  someone near the microphone could have said it.
- "draft": the words were dictated, a person pressed Send. The owner's word like any other, but it closes no card: a
  dictated errand is not taken for an answer to the one card that happens to be open.

`retold`: the page's voice model put the errand together from its talk with the owner (modules/voice/heard.py). In the event the
text stays what he said, so whoever reads it without knowing this field takes only his words; the message in the state is the
errand (its text: the session, the feed and a task made of it have it whole), with his phrases beside it in `own_words`. Whatever
decides by what the owner said reads them through words(), never the text (tests/test_spoken_words.py looks for one that does
not). The session finds them in the service note: what cannot be undone and is not in them it asks about.

A stored message by voice has `voice` beside "sent" (HIS): a core from before that decision, gone back to on this state, reads
"sent" and takes it for nobody's yes, never for a typed one. An errand has `own_words` and no `voice`: a core that does not know
that field would take its text, the model's writing, for the owner's word.

Without the field nothing changes. A page offers sending by voice only when the running core knows the field: it says so
in core.started (MARK, and WORD - by voice is the owner's word), and the page lists FEATURE and FULL."""
import re

from core import forms, i18n, identity, liaison, minihub, owner, specmode
from core.coretext import T

SENT, DRAFT, VOICE = "sent", "draft", "voice"
HIS = {"spoken": SENT, "voice": True}   # said by voice and the owner's word, as the state keeps it
MARK = "spoken"                 # core.started and the state: this core folds the field
WORD = "voice_word"             # the same: what is said by voice is the owner's word, his words name a model by its sound
FEATURE = "message.spoken"      # the snapshot's features (core/modclaims.CORE_FEATURES)
FULL = "message.voice"          # and by voice is the owner's word
# what is given by a press, not by words said by voice (the owner's decision of 28.12, spec d4704025 section 10, till the hub knows
# his voice). Voice control's press of the page's own button is a press: it has stood on the plate for five seconds with what is
# given and to whom (modules/web/bundled/dive/rights.js), and comes here with no mark. The one list of it: a word taken out here goes by voice too, an empty tuple - everything does.
# plugin - someone else's plugin or module connected, or new permissions of one (an update within those it has is by voice too);
# tool - a risky tool; deputy - a deputy and what they decide; standing - a permission that stays (what another hub may do
# from now on); secret - a secret of the Secrets to another hub, each one (his decision of 18.12, spec d3879759)
RIGHTS = ("plugin", "tool", "deputy", "standing", "secret")
CODE = "spoken_route"           # the code of every refusal here (POST /api/send -> 409 {code})
GONE = ("removed", "closed", "failed")
# what aims a message elsewhere or makes it more than plain words: set by a press, never by voice
AIMED = ("card", "quote", "reply_to", "for", "about", "wake", "now", "fyi", "slash", "action", "comment", "spec_card",
         "redirected", "bus_to", "attach", "schedule_job")

# the notes of a core before WORD: its journal folds with them
COPIED = "\n\n(Sent by voice: someone near the owner could have said it. It is not their yes to anything.)"
TAIL = ", sent by voice: someone nearby could have said it"
VOICED = ", by voice"
RULE = ("These words were dictated and sent by voice: the hub does not know whose voice it was, someone near the owner "
        "could have said them. Ordinary work — do it. Money, production, anything that cannot be undone and words to "
        "people outside — only after the owner's answer to a card (AskUserQuestion); this message is not their yes, and "
        "`--for` does not take it.")

HEARD = ("The owner said this by voice, and a name, a number or a word may have been heard wrong: what looks wrong, ask about "
         "before you act on it. Do the work at once, as on typed words. Production, money, deleting or anything else that "
         "cannot be undone, and words to people outside: do them when these very words name what is to be done (\"deploy "
         "maps to production\", \"pay the vendor's invoice\"); on a bare \"yes, go ahead\", \"roll it out\", \"delete "
         "it\", \"send it\", \"pay\" do not start it, even when only one such thing waits: ask in one line of text, with no card, what exactly to "
         "do.")

RELAYED = "The owner's own words behind this message ({id}), said by voice and as heard: «{own}»."
HANDED = ("Whatever else it says is the hub's or the page's voice control's. Production, money, deleting or anything else that "
          "cannot be undone, and words to people outside: do them when the owner's own words name what is to be done; on a bare "
          "\"yes, go ahead\" there do not start it, ask in one line of text, with no card, what exactly to do. The rest do at "
          "once.")
CUT = "(the start is cut, the whole: hub show {id}) \u2026"

OWN_MAX = 4000
GATHERED = ("The owner talked this over by voice, and the page's voice control put the message together from the talk. What the "
            "owner said themselves, as heard:")
APART = ("Do the work at once, as on typed words, with all that the message says; a name, a number or a word may have been heard "
         "wrong: what looks wrong, ask about before you act on it. Production, money, deleting or anything else that cannot be "
         "undone, and words to people outside: do them when the owner's own words above name what is to be done. Named in the "
         "message alone, or on a bare \"yes, go ahead\", \"let them do it\": leave that step, do the rest, and ask in one line "
         "of text, with no card, what exactly to do. `--for mN` with this message's number counts the own words alone: a model, "
         "a level or a tool that only the message names is not the owner's choice, do that work with your usual ones.")

BAD = T("core.spoken.bad", "spoken is \"voice\", \"sent\" or \"draft\", on the owner's own message only")
COMMAND = T("core.spoken.command", "A command is not sent by voice: press Send")
AIM = T("core.spoken.aim", "An answer, a quote or a card is not sent by voice: press Send")
NOBODY = T("core.spoken.nobody", "{name} is not here any more, so nothing was sent")
LIAISON = T("core.spoken.liaison", "Words to other hubs are not sent by voice: press Send")
PASSED_ON = T("core.spoken.passed_on", "{name} would not get this itself, it would go to {up}: press Send, or open {up}")
NOT_HIS = T("core.spoken.not_his", "it was sent by voice, someone nearby could have said it — ask the owner with a card")
# only in the fold of a journal without WORD, as NOT_HIS
PRESS = T("core.spoken.press", "it was said by voice, and this right is given by a press: put up a card for the owner, their "
                               "press on its button is the yes")
HAND = T("core.spoken.hand", "This right is given by hand: press the button on the card")
NO_CARD = T("core.spoken.no_card", "--card {card}: {id} was dictated, so it answers no card. Pass it on without --card; "
                                   "the card waits for the owner")


def sent(x):
    """Sent by voice while that was no word of the owner's: x is the event's data or the stored message."""
    return (x or {}).get("spoken") == SENT and not (x.get("voice") or x.get("own_words"))


def voiced(x):
    """Said and sent by voice, the owner's word."""
    return (x or {}).get("spoken") == VOICE or (x or {}).get("spoken") == SENT and bool(x.get("voice") or x.get("own_words"))


def aloud(x):
    """Said and sent by voice, whichever of the two values the page writes for it (a message.received event, a request)."""
    return sent(x) or voiced(x)


def his(msg):
    """The message is the owner's word for a gate that asks for it."""
    return bool(msg.get("from_owner")) and not sent(msg)


def words(msg):
    """What the owner himself said or typed, of a stored message of his: the one thing a gate reads. The text of a message by
    voice may be the page's voice model's writing."""
    return str(msg.get("own_words") or msg.get("text") or "")


def text(data):
    """The words of a message.received as the session and the feed have them."""
    return data["retold"] if data.get("spoken") and data.get("retold") else data.get("text") or ""


def by_hand(x, right):
    """Said by voice, and the right (RIGHTS; None - the gate gives none) is given by a press."""
    return right in RIGHTS and aloud(x)


def why_not_his(msg, otherwise, right=None):
    """Why the message is no word of the owner's for this gate: sent by voice (a right it gives - a press), else the gate's
    own reason; None - it is."""
    if his(msg):
        return PRESS if by_hand(msg, right) else None
    return NOT_HIS if sent(msg) else otherwise


def press():
    """The refusal of the owner's own answer by voice, with its code."""
    return forms.Why(HAND, CODE)


def press_only(data, right):
    """The owner's own answer that gives a right: by voice - Rejected, and the card stays open for the press."""
    if by_hand(data, right):
        from core.tools import Rejected   # core.tools imports this module
        raise Rejected(press())


def standing(data, pick):
    """The owner's answer on a card of the core (core/buscards.py; pick - the button it stands for): another hub made a
    contact and a session let write to it unasked from now on are a press."""
    if pick in ("accept", "link", "always"):
        press_only(data, "standing")


def risk(info):
    """The right a tool of the catalog gives: "tool" a risky one, None any other."""
    return "tool" if info.get("risk") else None


def gives_tools(st, sess, word):
    """The hub's `--for` on `hub task run --tools` (word: what tools.owner_word found) gives the risky ones too; by voice
    they wait on the owner's card, as without a word."""
    return sess.get("kind") == "hub" and not by_hand(st["messages"].get(word["message"]), "tool")


def no_card(st, msg):
    """Dictated words the hub passes on answer no card: so it was before the core took what is said by voice for the
    owner's word. Now a card the hub names (`--for mN --card qN`) is answered by them, as by typed ones."""
    return bool(msg.get("spoken")) and not st.get(WORD)


def started(st, data):
    """core.started of a core that takes words by voice for the owner's (WORD): those the state holds become his too - he said
    them within the day a gate looks back (tools.OWNER_WORD_TTL). Its own events tell when, so a replay does the same. Not one
    with `own_words`, the mark of a later core gone back from: its text is the voice model's writing."""
    if not data.get(WORD):
        return
    for m in st["messages"].values():
        if sent(m) and not m.get("own_words"):
            m.update(HIS)
            if m["state"] in ("queued", "typing"):   # not read yet, or typed again: with the note and the label of now
                m["routing_note"] = str(m.get("routing_note") or "").replace(RULE, HEARD)
                m["origin"] = str(m.get("origin") or "").replace(TAIL, VOICED)
    for s in st["sessions"].values():
        s.pop("turn_spoken", None)


def marks(body):
    """What the page says of an answer to a card given by voice (POST /api/answer), for its event."""
    return {"spoken": VOICE} if aloud(body) else {}


def answered(data):
    """The mark on the message an answer to a card given by voice makes."""
    return dict(HIS) if aloud(data) else {}


def fields(data):
    """The mark kept on the stored message, with the owner's own phrases; nothing without it."""
    return {k: data[k] for k in ("spoken", "voice", "own_words") if data.get(k)} if data.get("spoken") else {}


def row(data):
    """The mark on the message's feed row: only of one sent by voice (a dictated one the owner sent by a press). One value
    for clients, whichever the page wrote."""
    return {"spoken": SENT} if aloud(data) and data.get("owner") is True else {}


def tail(data):
    return TAIL if sent(data) else VOICED if voiced(data) else ""


def note(data):
    """The service notes a message starts with: what the session is to know of words said by voice. data - the event's, or
    the stored message a task is made of."""
    return [RULE] if sent(data) else [_gathered(data["own_words"])] if data.get("own_words") else [HEARD] if voiced(data) else []


def _gathered(own):
    """The phrases a line each, the newest that fit."""
    own = own if len(own) <= OWN_MAX else "\u2026" + own[-OWN_MAX:]
    return "\n".join([GATHERED, *(f"> {' '.join(x.split())}" for x in own.splitlines() if x.strip()), APART])


def _quoted(text):
    """Words in quotes they cannot close, the newest that fit."""
    return " ".join(text.translate({0xAB: '"', 0xBB: '"'}).split())[-OWN_MAX:]


def handed(msg, to=None):
    """The note on the owner's words by voice the hub hands to a session, `hub task new` or `hub send` with --for mN (to - the
    message made of them): his words apart from the hub's, a bare "yes" is one there too. None on his answer to a card: the
    card names what the yes is to (and none stays on words that answer one by --card, reducer)."""
    if not voiced(msg) or msg.get("answers_question") or (to or {}).get("command"):
        return {}
    own, whole = _quoted(words(msg)), " ".join(words(msg).split())
    line = f'{RELAYED.format(id=msg["id"], own=own if len(own) == len(whole) else CUT.format(id=msg["id"]) + own)} {HANDED}'
    return {"routing_note": "\n".join([*filter(None, [(to or {}).get("routing_note")]), line])}


def apart(data):
    """`hub show mN` under an errand voice control put together: what the owner said themselves, which is all --for takes."""
    return ["", i18n.t("cli.show.own_words"), *str(data.get("text") or "").splitlines()] if data.get("spoken") and data.get("retold") else []


def whose(msg):
    """How a task made of the owner's message calls the words it quotes."""
    return "Put together by voice control from their talk with it" if (msg or {}).get("own_words") else "Their words"


def copied(data):
    """The mark under a copy of the words to another session (reducer.SPEC_OWNER_COPY): for its information, not the
    rule, which tells the one they were said to to do the work."""
    return COPIED if sent(data) else ""


def shown(row):
    """The mark in a line of `hub show`: sessions read the owner's words there too."""
    return f", {i18n.t('web.feed.spoken')}" if aloud(row) else ""


def on_turn(st, sess, took, fresh):
    """The turn took (started with, read along, got inserted) words sent by voice, or continues them (a core message with
    `re`): sess["turn_spoken"], no key on other turns. It stays on the turns that go on with the same matter — one
    Claude Code began itself (its background ended), one on the core's own notes (a cut turn continued) — until the
    session takes someone's words again."""
    said = any(sent(m) or sent(st["messages"].get(m.get("re") or "")) for m in took)
    anew = fresh and any(m and not forms.is_core(m) for m in took)
    if said or (sess.get("turn_spoken") and not anew):
        sess["turn_spoken"] = True
    else:
        sess.pop("turn_spoken", None)


def stay(st, name, fail):
    """Executor name is stopped and its queue goes to whoever raised it, what the owner said by voice too. Words of a journal
    before WORD do not, they were for it alone. Undelivered, with the reason, on its page: the owner sends them again or not."""
    for m in st["messages"].values():
        if sent(m) and m["session"] == name and m["state"] == "queued":
            fail(m)
            m["reason"] = "session stopped"


def decided(st, data):
    """`hub decided` on words sent by voice (a message it names, or the turn it runs) with no word of the owner's named
    beside them: the session's own decision. It stays in the list, but is no decision of the owner's for others."""
    from core import tools
    refs = re.findall(r"\b[mq]\d+\b", str(data.get("text") or ""))
    msgs = [st["messages"].get(r) or {} if r[0] == "m" else tools.card_answer(st, r) or {} for r in refs]
    if any(map(his, msgs)):
        return False
    sess = st["sessions"].get(data.get("sender") or "") or {}
    return any(map(sent, msgs)) or bool(sess.get("turn_spoken"))


def admitted(st, data, now):
    """The data of a message.received the core goes on with. Rejected: a value it does not know, and a message sent by
    voice that would not reach the very session it names, or would do more than say words to it."""
    from core.tools import Rejected, from_owner   # core.tools imports this module
    if "spoken" not in data:
        return data
    if data["spoken"] not in (SENT, DRAFT, *([VOICE] if st.get(WORD) else [])) or not from_owner(data):
        raise Rejected(BAD)
    data = {k: v for k, v in data.items() if k not in ("voice", "own_words")}   # the core's own fields: nobody writes them
    if aloud(data) and st.get(WORD):
        data.update(HIS)
    elif aloud(data):
        data.pop("retold", None)   # nobody's word here, and no errand of his
    if not isinstance(data.get("retold", ""), str):
        raise Rejected(BAD)
    if data["spoken"] == DRAFT:
        return _put(data, "card")   # his words, an answer to no card
    whole = _put(data)
    why = _elsewhere(st, whole, now)   # what goes: the talk behind it may have read a card aloud
    if why:
        raise Rejected(forms.Why(why, CODE))
    return whole


def _put(data, *drop):
    """The event's data as the core keeps it: the errand is the text, the owner's phrases go beside it and mark it his."""
    if not data.get("retold"):
        return {k: v for k, v in data.items() if k not in drop} if drop else data
    return {**{k: v for k, v in data.items() if k not in ("retold", "voice", *drop)}, "text": data["retold"], "own_words": data["text"]}


def _elsewhere(st, data, now):
    """Why a message sent by voice is not taken, or None."""
    if str(data.get("text") or "").lstrip().startswith("/"):   # any "/", not only a command the core knows
        return COMMAND
    if any(data.get(k) for k in AIMED):
        return AIM
    to = str(data.get("to") or "").strip()
    name, sess = _named(st, to)
    if not sess:
        return NOBODY.format(name=to or "?")
    if name == liaison.NAME and not voiced(data):
        return LIAISON
    up = _instead(st, name, sess)
    if up:
        return PASSED_ON.format(name=name, up=up)
    # an open card copied into the words: the core would take them for its answer
    if owner.quoted_card(st, data.get("text"), now, only=None if sess.get("kind") == "hub" else name):
        return AIM
    return None


def _named(st, to):
    """(name, session) the words were said to, or (None, None): nobody. A removed executor's name leads to whoever raised
    it (identity.resolve) — not the one he spoke to."""
    name = identity.address(st, to) if to else None
    sess = st["sessions"].get(name)
    if not sess or sess["state"] in GONE or (to in st["sessions"] and name != to):
        return None, None
    return name, sess


def _instead(st, name, sess):
    """Who would get the words instead of session name (reducer._received): the mini-hub of its executor, whoever raised
    an executor that handed in; None — the session itself. An executor with an open spec talks to the owner itself."""
    up = minihub.hub_of(st, sess)
    if up and not specmode.direct(sess, specmode.open_of(st, name)):
        return up
    if sess["state"] == "retired":   # executors.dormant
        return sess.get("raised_by") or next((n for n, s in st["sessions"].items() if s.get("kind") == "hub"), "hub")
    return None
