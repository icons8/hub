"""`hub decided` told to whoever raised the executor that recorded it (core/reducer.py): the owner's decision, when the
text names a word of theirs or a spec they accepted, or the session's own — the command records both. The state holds the
owner's words for about a day (daemon.PRUNE_AFTER): an older one is not seen here, and the text says so."""
import re

from core import delegations, forms, spoken, tools
from core.coretext import T

RELAYED = T("core.msg.decision_relayed", "An owner's decision (recorded by {by}): {text}\nIf it is about your area — add it to your "
            "CLAUDE.md, section \"Owner's decisions\".")
OWN = T("core.msg.decision_own", "A decision recorded by {by}: {text}\nThe core sees no word of the owner's behind it (their "
        "message mN, answer qN or accepted spec dN of the last day), so it counts as {by}'s own: for your information. Do "
        "not record it as the owner's decision unless you have found their word yourself (hub show mN).")
OWN_WITHDRAWN = T("core.msg.decision_own_withdrawn", "Decision #{seq}, recorded by {by}, was withdrawn: {text}\nFor your "
                  "information; if you wrote it down anywhere — take it out.")
DAY = 24 * 3600


def _refs(kinds, text):
    """The numbers a text names; ASCII bounds: Chinese, Japanese and Korean write them with no space around."""
    return re.findall(rf"\b[{kinds}][0-9]+\b", str(text or ""), re.ASCII)


def _his(st, ref):
    """ref is a word of the owner's, looked up in the state (a session writes the number): their message, or one the hub
    passed on with it (`re`), or their answer to card qN, whoever brought it. Closing a card with × and "Deny" are none."""
    if ref[0] == "q":   # only the owner's answer carries answers_question (core/deputyroute.py)
        found = [m for m in st["messages"].values() if m.get("answers_question") == ref and not spoken.sent(m)]
    else:
        m = st["messages"].get(ref) or {}
        word = m if m.get("from_owner") or forms.is_core(m) else st["messages"].get(m.get("re") or "") or {}
        found = [word] if spoken.his(word) else []
    return any(not tools.dismissal(m) and not m.get("card_declined") for m in found)


def _accepted(st, did, ts):
    """The owner accepted the spec of task did within the day: their press of "Accept" leaves no message of theirs, and
    the executor hears of it from the core, so it has no other number to name."""
    spec = (st["delegations"].get(did) or {}).get("spec") or {}
    return spec.get("state") == "accepted" and spec.get("by") == str(delegations.BY_OWNER) and ts - spec["at"] < DAY


def told(st, rec, name, card=None):
    """The text for session name about the recorded decision rec (card — of `--card`); rec keeps whom it was told to and,
    of a session's own one, that it is (`own`): the withdrawal tells them too."""
    rec["told"] = name
    named = f"{rec['text']} {card or ''}"
    if any(_his(st, r) for r in _refs("mq", named)) or any(_accepted(st, d, rec["ts"]) for d in _refs("d", named)):
        return RELAYED.format(by=rec["by"], text=rec["text"])
    rec["own"] = True
    return OWN.format(by=rec["by"], text=rec["text"])


def withdrawn(rec, card, his):
    """The template of the withdrawal for whoever was told: card — of a decision on a card, his — of the owner's."""
    if rec.get("card"):
        return card
    return OWN_WITHDRAWN if rec.get("own") else his
