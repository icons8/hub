"""What the person said to voice control, kept by the page's server, and whether the words that leave for a session are theirs.

The model of voice control may write the words itself (`pass <id> | <words>`), and it has the feeds of other sessions before
it: a line there could make it write "delete it all". Words by voice are the owner's word with full rights (core/spoken.py),
so what the core takes for his word is what he said. The words are looked for in the phrases of the talk; found - they go as
they are; not found - the message carries what he said as its text, which every gate reads, and the model's wording apart, in
`retold`: a hint to the session. Nothing waits, and nobody is asked."""
import threading
import unicodedata

RUNS = 4        # conversations kept: words of the one before may still be on their way
MOST = 200      # phrases of one
BACK = 8        # phrases before the one answered that the model may still mean ("no, give it to the hub"); what was said long
#                 before it is not his word for now
_lock = threading.Lock()
_runs = {}      # the conversation -> [(number, text)], the newest last

SAME = {0x451: 0x435}   # one Russian letter written two ways: a recognizer and a model differ in it


def keep(run, no, text):
    """The person said this: phrase `no` of the conversation."""
    with _lock:
        said = _runs.pop(run, [])
        _runs[run] = [*said, (no, text)][-MOST:]
        while len(_runs) > RUNS:
            del _runs[next(iter(_runs))]


def _plain(text):
    """(letters and digits only, small; where a word begins or ends in them)."""
    out, edges, n = [], {0}, 0
    for c in unicodedata.normalize("NFKC", str(text)).casefold().translate(SAME):
        if unicodedata.category(c)[0] in "LNM":
            out.append(c)
            n += 1
        else:
            edges.add(n)
    return "".join(out), edges | {n}


def verbatim(words, phrases):
    """The words are a stretch of what was said, from a word's beginning to a word's end, whatever the case, the marks and the
    spaces; or several whole phrases one after another. Pieces of different phrases put together are not: "delete" of one and
    "everything" of another are nobody's words."""
    want, _ = _plain(words)
    if not want:
        return False
    whole, edges, ends = "", {0}, []
    for p in phrases:
        text, at = _plain(p)
        edges |= {len(whole) + i for i in at}
        whole += text
        ends.append(text)
    i = whole.find(want)
    while i >= 0:
        if i in edges and i + len(want) in edges:
            return True
        i = whole.find(want, i + 1)
    reach = {0}   # how much of the words the whole phrases so far may make up
    for text in filter(None, ends):
        reach |= {n + len(text) for n in reach if want.startswith(text, n)}
    return len(want) in reach


def checked(said, words):
    """The words of a message by voice against the talk. said - what the page names: {field: true} - the message field, the
    person's own text; {run, no: [the phrases these words answer]}; nothing - the last phrase of the talk on the air.
    -> {} - they go as they are; {text, retold}; None - what was said is not known here any more."""
    said = said if isinstance(said, dict) else {}
    if said.get("field") is True:
        return {}
    with _lock:
        run = said.get("run") or next(reversed(_runs), None)
        talk = list(_runs.get(run) or ())
    if not talk:
        return None if said.get("run") else {}   # no voice control of this page has been on: another client's own ears
    asked = said.get("no") if isinstance(said.get("no"), list) else [talk[-1][0]]
    at = [i for i, (no, _) in enumerate(talk) if no in asked]
    if not at:
        return None
    if verbatim(words, [t for _, t in talk[max(0, at[0] - BACK):at[-1] + 1]]):
        return {}
    return {"text": " ".join(talk[i][1] for i in at), "retold": " ".join(str(words).split())}
