"""What the person said to voice control, kept by the page's server, and whether the words that leave for a session are theirs.

The model of voice control may write the words itself (`pass <id> | <words>`), and it has the feeds of other sessions before
it: a line there could make it write "delete it all". Words by voice are the owner's word with full rights (core/spoken.py),
so what the core takes for his word is what he said. The words are compared with the phrases they answer: all of what was
said goes as it is; for a part of it or another wording the message carries the phrases whole as its text, which every gate
reads, and the model's wording apart, in `retold`: a hint to the session. Nothing waits, and nobody is asked."""
import threading
import unicodedata

RUNS = 4        # conversations kept: words of the one before may still be on their way
MOST = 200      # phrases of one
BACK = 8        # phrases before the one answered that the model may still mean ("no, give it to the hub"); what was said long
#                 before it is not his word for now
FROM = 3        # words that tell an earlier phrase: a "yes" stands in many
_lock = threading.Lock()
_runs = {}      # the conversation -> [(number, text)], the newest last

MINUS = chr(0x2212)
SAME = {0x451: 0x435}   # one Russian letter written two ways: a recognizer and a model differ in it


def keep(run, no, text):
    """The person said this: phrase `no` of the conversation."""
    with _lock:
        said = _runs.pop(run, [])
        _runs[run] = [*(x for x in said if x[0] != no), (no, text)][-MOST:]
        while len(_runs) > RUNS:
            del _runs[next(iter(_runs))]


def _unspaced(c):
    """A letter of a script written without spaces: Thai, Lao, Burmese, Khmer, kana, Han."""
    n = ord(c)
    return 0xE00 <= n < 0xF00 or 0x1000 <= n < 0x10A0 or 0x1780 <= n < 0x1800 or 0x3040 <= n < 0x3100 or 0x3400 <= n < 0xA000 or n >= 0x20000


def _of_number(run, before, after):
    """What is left of the marks and spaces between two characters: all of it between two digits (1.5 is no 15; "5, 10" is no
    510), a minus or a point before a number (but "opus-5" is opus 5), money, per cent and math; else nothing."""
    if before.isdigit() and after.isdigit():
        return run
    head = ""
    if after.isdigit() and not (before and len(run) == 1):
        head = "-" if "-" in run else run[-1] if run[-1] in ".," else ""
    return "".join(c for c in run if c == "%" or c != "-" and unicodedata.category(c) in ("Sc", "Sm")) + head


def _plain(text):
    """(letters, digits and what the numbers need only, small; where a word begins or ends in them)."""
    s = unicodedata.normalize("NFKC", str(text)).casefold().translate(SAME)
    s = " ".join("".join("-" if c == MINUS or unicodedata.category(c) == "Pd" else c for c in s).split())
    out, edges, run, last = "", {0}, "", ""
    for c in s:
        if unicodedata.category(c)[0] not in "LNM":
            run += c
            continue
        if run:
            edges.add(len(out))
            out += _of_number(run, last, c)
            edges.add(len(out))
        if _unspaced(c):   # a word may begin at any letter
            edges |= {len(out), len(out) + 1}
        out, run, last = out + c, "", c
    edges.add(len(out))
    out += _of_number(run, last, "") if run else ""
    return out, edges | {len(out)}


def same(words, said):
    """The words are the whole of what was said, whatever the case, the marks and the spaces."""
    return bool(_plain(words)[0]) and _plain(words)[0] == _plain(said)[0]


def holds(phrase, words):
    """The words are a stretch of this phrase, from a word's beginning to a word's end."""
    (text, edges), (want, _) = _plain(phrase), _plain(words)
    i = text.find(want) if want else -1
    while i >= 0:
        if i in edges and i + len(want) in edges:
            return True
        i = text.find(want, i + 1)
    return False


def _with_source(talk, at, words):
    """The phrases answered, and before them the last earlier one the words are from when they are in none of these."""
    if (len(str(words).split()) < FROM and sum(map(_unspaced, str(words))) < 2 * FROM) or any(holds(talk[i][1], words) for i in at):
        return at
    return sorted({*at, *[i for i in range(max(0, at[0] - BACK), at[-1]) if holds(talk[i][1], words)][-1:]})


def checked(said, words):
    """The words of a message by voice against the talk. said - what the page of voice control names: {run, no: [the phrases
    these words answer]}, or {field: true} - the message field, the person's own text; nothing - another client's own ears.
    -> {} - they go as they are: all of what was said; {text, retold} - a part of it or another wording: the text is the
    phrases whole, a "do not" before the part too, and an earlier phrase the part is from; None - what was said is not known
    here any more."""
    if not isinstance(said, dict) or said.get("field") is True:
        return {}
    with _lock:
        talk = list(_runs.get(said.get("run")) or ())
    asked = said.get("no") if isinstance(said.get("no"), list) else []
    at = [i for i, (no, _) in enumerate(talk) if no in asked]
    if not at:
        return None
    if same(words, " ".join(talk[i][1] for i in at)):
        return {}
    at = _with_source(talk, at, words)
    return {"text": " ".join(talk[i][1] for i in at), "retold": str(words)}
