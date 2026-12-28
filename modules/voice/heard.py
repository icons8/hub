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


def _plain(text):
    """(letters and digits only, small; where a word begins or ends in them)."""
    out, edges, n = [], {0}, 0
    for c in unicodedata.normalize("NFKC", str(text)).casefold().translate(SAME):
        if unicodedata.category(c)[0] in "LNM":
            if _unspaced(c):   # a word may begin at any letter
                edges |= {n, n + 1}
            out.append(c)
            n += 1
        else:
            edges.add(n)
    return "".join(out), edges | {n}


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
