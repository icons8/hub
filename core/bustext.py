"""The words the liaison sends, read as text (moved out of core/busstate.py, which re-exports them): the core's marks it
copied from its prompt (own_words), whether a text stands in another, word for word (verbatim, stands), and how much of
it (place, most) went out (went). stdlib only."""
import re

# the core's own marks the liaison reads in its prompt: the label of a message (reducer.MARKER: [hub:mN], [hub:mN from
# X, …]) and the fence lines around another hub's words (liaison.fence: <<<bus-… / bus-…>>>) — this hub's frame, not
# words; they do not go out in the liaison's own text (own_words). A session's words by reference go as written
CORE_LINE_LABEL = re.compile(r"(?m)^([ \t]*)(?:\[hub:m\d+[^\]\n]*\][ \t]*)+(\r?\n|\Z)?")
CORE_LABEL = re.compile(r"[ \t]*\[hub:m\d+[^\]\n]*\]")
CORE_FENCE = re.compile(r"<<<bus-[0-9a-f]{8}[ \t]*(?:\r?\n)?|(?:\r?\n)?[ \t]*bus-[0-9a-f]{8}>>>")
QUOTES = (("«", "»"), ("\"", "\""))   # around the words the liaison sends of a message without --to


def own_words(text):
    """The liaison's own text without the core's marks it copied from its prompt (CORE_LABEL, CORE_FENCE): only those
    forms go — labels at a line's start with the spaces after them (the indent stays; a line of labels only goes
    whole), a label inside a line with the spaces before it; every word of its and the layout stay."""
    if not isinstance(text, str) or not (CORE_LABEL.search(text) or CORE_FENCE.search(text)):
        return text
    text = CORE_LINE_LABEL.sub(lambda m: "" if m.group(2) is not None else m.group(1), text)
    return CORE_FENCE.sub("", CORE_LABEL.sub("", text)).strip("\r\n")


def verbatim(said, text):
    """The words of a message without --to the liaison sends with --text-from mN --text "…": its text, stripped and
    with the quotes around it off, as it stands in the message (said); else the whole text as it stands there; None —
    the message does not hold it. The quotes come off only as a pair: none of their kind left unmatched inside
    («A» or «B» is two quotes, not one). The text stands there in whole words (stands): a piece of a word is not the
    author's words."""
    if not isinstance(said, str) or not isinstance(text, str):
        return None
    text = text.strip()
    if len(text) >= 2 and (text[0], text[-1]) in QUOTES and _paired(text[1:-1], text[0], text[-1]):
        inner = text[1:-1].strip()
        if not inner or stands(inner, said):
            return inner
    return text if not text or stands(text, said) else None


def _paired(inside, opening, closing):
    """No quote of this kind is left unmatched inside a pair: «…» open and close in order; a straight quote, the same
    on both sides, has no pair of its own to tell, so none may be inside."""
    if opening == closing:
        return opening not in inside
    depth = 0
    for ch in inside:
        depth += (ch == opening) - (ch == closing)
        if depth < 0:
            return False
    return depth == 0


def stands(text, said):
    """text stands in said with no letter, digit or _ right before or after it: whole words, never a piece of one."""
    return _find(text, said) is not None


def _find(text, said):
    return re.search(r"(?<!\w)" + re.escape(text) + r"(?!\w)", said)


def place(text, said):
    """Where a text stands in said (stands), spaces and line breaks aside: [its start, its end, the length of said];
    None — it does not stand there."""
    text, said = (" ".join((x or "").split()) for x in (text, said))
    found = _find(text, said) if text else None
    return [*found.span(), len(said)] if found else None


def places(text, said):
    """Of the texts said ({key: words}), those a text stands in: {key: its place there}."""
    return {k: at for k, words in said.items() if (at := place(text, words))}


def _held(places):
    return {i for start, end, _ in places for i in range(start, end)}


def most(places):
    """Do these places of one text (place) hold more than a half of it together? What overlaps counts once."""
    return bool(places) and 2 * len(_held(places)) > places[0][2]


def again(at, places):
    """Did most of the part at of a request's words go with the letters of these places (it was sent again)?"""
    return 2 * len(_held([at]) & _held(places)) > at[1] - at[0]


def went(out, mid, lost=None):
    """Did most of request mid's words go to its hub with these outgoing messages (busstate._words_of)? Not when a part
    of them was sealed and then lost, and the others do not carry most of that part (it was sent again, in two letters
    or without the notes around it). lost — a message being lost right now: did they go before it was?"""
    gone, missing = [], []
    for o in out.values():
        at = (o.get("words_of") or {}).get(mid)
        if at and (o is lost or o.get("status") in ("signed", "handed", "delivered")):
            gone.append(at)
        elif at and o.get("signed"):
            missing.append(at)
    return most(gone) and (lost is not None or all(again(at, gone) for at in missing))
