"""`hub decided` told to whoever raised the executor that recorded it (core/reducer.py): the owner's decision, when the
text names a word of theirs or a spec they accepted, or the session's own — the command records both. The state holds the
owner's words for about a day (daemon.PRUNE_AFTER): an older one is not seen here, and the text says so."""
import re

from core import delegations, spoken
from core.coretext import T

RELAYED = T("core.msg.decision_relayed", "An owner's decision (recorded by {by}): {text}\nIf it is about your area — add it to your "
            "CLAUDE.md, section \"Owner's decisions\".")
OWN = T("core.msg.decision_own", "A decision recorded by {by}: {text}\nThe core sees no word of the owner's behind it (their "
        "message mN, answer qN or accepted spec dN of the last day), so it counts as {by}'s own: for your information. Do not record it as "
        "the owner's decision unless you have found their word yourself (hub show mN).")
OWN_WITHDRAWN = T("core.msg.decision_own_withdrawn", "Decision #{seq}, recorded by {by}, was withdrawn: {text}\nFor your "
                  "information; if you wrote it down anywhere — take it out.")
DAY = 24 * 3600


def _accepted(st, rec):
    """The text names a task whose spec the owner accepted within the day: their press of "Accept" leaves no message of
    theirs, and the executor hears of it from the core, so it has no other number to name."""
    specs = [(st["delegations"].get(d) or {}).get("spec") or {} for d in re.findall(r"\bd\d+\b", str(rec["text"] or ""))]
    return any(s.get("state") == "accepted" and s.get("by") == str(delegations.BY_OWNER) and rec["ts"] - s["at"] < DAY
               for s in specs)


def told(st, rec, name):
    """The text for session name about the recorded decision rec; rec keeps whom it was told to and, of a session's own
    one, that it is (`own`): the withdrawal tells them too."""
    rec["told"] = name
    if spoken.names_his(st, rec["text"]) or _accepted(st, rec):
        return RELAYED.format(by=rec["by"], text=rec["text"])
    rec["own"] = True
    return OWN.format(by=rec["by"], text=rec["text"])


def withdrawn(rec, card, his):
    """The template of the withdrawal for whoever was told: card — of a decision on a card, his — of the owner's."""
    if rec.get("card"):
        return card
    return OWN_WITHDRAWN if rec.get("own") else his
