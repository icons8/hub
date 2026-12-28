"""The owner's words that came through the page's voice control (spec d4041261, section 4): the field `spoken` of a
message.received, written by the page only.

- "sent": the words were dictated and the command to send them was spoken too. Whoever is near the microphone could have
  said either, and the hub does not tell voices apart. Such a message goes to the very session it was written to or
  nowhere (admitted refuses it with the code spoken_route), answers no card or form, and is not the owner's word for the
  gates that ask for it (`--for mN`: his). The session reads the mark in the label and the rule in a service note (note).
- "draft": the words were dictated, a person pressed Send. The owner's word like any other, but it closes no card: a
  dictated errand is not taken for an answer to the one card that happens to be open.

Without the field nothing changes. A page offers sending by voice only when the running core knows the field: it says so
in core.started (MARK), and the page lists FEATURE."""
import re

from core import forms, i18n, identity, liaison, minihub, owner, specmode
from core.coretext import T

SENT, DRAFT = "sent", "draft"
MARK = "spoken"                 # core.started and the state: this core folds the field
FEATURE = "message.spoken"      # the snapshot's features (core/modclaims.CORE_FEATURES)
CODE = "spoken_route"           # the code of every refusal here (POST /api/send -> 409 {code})
GONE = ("removed", "closed", "failed")
# what aims a message elsewhere or makes it more than plain words: set by a press, never by voice
AIMED = ("card", "quote", "reply_to", "for", "about", "wake", "now", "fyi", "slash", "action", "comment", "spec_card",
         "redirected", "bus_to", "attach", "schedule_job")

COPIED = "\n\n(Sent by voice: someone near the owner could have said it. It is not their yes to anything.)"
TAIL = ", sent by voice: someone nearby could have said it"
RULE = ("These words were dictated and sent by voice: the hub does not know whose voice it was, someone near the owner "
        "could have said them. Ordinary work — do it. Money, production, anything that cannot be undone and words to "
        "people outside — only after the owner's answer to a card (AskUserQuestion); this message is not their yes, and "
        "`--for` does not take it.")

BAD = T("core.spoken.bad", "spoken is \"sent\" or \"draft\", on the owner's own message only")
COMMAND = T("core.spoken.command", "A command is not sent by voice: press Send")
AIM = T("core.spoken.aim", "An answer, a quote or a card is not sent by voice: press Send")
NOBODY = T("core.spoken.nobody", "{name} is not here any more, so nothing was sent")
LIAISON = T("core.spoken.liaison", "Words to other hubs are not sent by voice: press Send")
PASSED_ON = T("core.spoken.passed_on", "{name} would not get this itself, it would go to {up}: press Send, or open {up}")
NOT_HIS = T("core.spoken.not_his", "it was sent by voice, someone nearby could have said it — ask the owner with a card")
NO_CARD = T("core.spoken.no_card", "--card {card}: {id} was dictated, so it answers no card. Pass it on without --card; "
                                   "the card waits for the owner")


def sent(x):
    """Sent by voice: x is the event's data or the stored message."""
    return (x or {}).get("spoken") == SENT


def his(msg):
    """The message is the owner's word for a gate that asks for it: his, and not one sent by voice."""
    return bool(msg.get("from_owner")) and not sent(msg)


def why_not_his(msg, otherwise):
    """Why the message is no word of the owner's: sent by voice, else the gate's own reason."""
    return NOT_HIS if sent(msg) else otherwise


def fields(data):
    """The mark kept on the stored message; nothing without it."""
    return {"spoken": data["spoken"]} if data.get("spoken") else {}


def row(data):
    """The mark on the message's feed row: only of one sent by voice (a dictated one the owner sent by a press)."""
    return {"spoken": SENT} if sent(data) and data.get("owner") is True else {}


def tail(data):
    return TAIL if sent(data) else ""


def note(data):
    """The service notes a message starts with: the rule for the session."""
    return [RULE] if sent(data) else []


def copied(data):
    """The mark under a copy of the words to another session (reducer.SPEC_OWNER_COPY): for its information, not the
    rule, which tells the one they were said to to do the work."""
    return COPIED if sent(data) else ""


def shown(row):
    """The mark in a line of `hub show`: sessions read the owner's words there too."""
    return f", {i18n.t('web.feed.spoken')}" if sent(row) else ""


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
    """Executor name is stopped and its queue goes to whoever raised it: words sent by voice do not, they were for it
    alone. Undelivered, with the reason, on its page: the owner sends them again or not."""
    for m in st["messages"].values():
        if sent(m) and m["session"] == name and m["state"] == "queued":
            fail(m)
            m["reason"] = "session stopped"


def _named_words(st, text):
    """The messages a text names: mN, and qN — the owner's answer to that card."""
    from core import tools
    refs = re.findall(r"\b[mq]\d+\b", str(text or ""))
    return [st["messages"].get(r) or {} if r[0] == "m" else tools.card_answer(st, r) or {} for r in refs]


def names_his(st, text):
    """The text names a word of the owner's (mN, or qN he answered), checked in the state: a session writes the number."""
    return any(map(his, _named_words(st, text)))


def decided(st, data):
    """`hub decided` on words sent by voice (a message it names, or the turn it runs) with no word of the owner's named
    beside them: the session's own decision. It stays in the list, but is no decision of the owner's for others."""
    msgs = _named_words(st, data.get("text"))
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
    if data["spoken"] not in (SENT, DRAFT) or not from_owner(data):
        raise Rejected(BAD)
    if data["spoken"] == DRAFT:
        return {k: v for k, v in data.items() if k != "card"}   # his words, an answer to no card
    why = _elsewhere(st, data, now)
    if why:
        raise Rejected(forms.Why(why, CODE))
    return data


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
    if name == liaison.NAME:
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
