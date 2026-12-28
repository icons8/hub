"""What the person said to voice control, kept by the page's server: whose words a message by voice is made of.

The model of voice control talks with the person and writes the errand they come to itself (`pass <id> | <words>`): what to do,
what was decided, the numbers. That is the message, for the session and for the feed. But the model has the feeds of other
sessions before it, and a line there could make it write "delete it all", while what is said by voice is the owner's word with
full rights (core/spoken.py). So the phrases the errand is made of go beside it, as they were said, and those are what the gates
read. Words that are what the person said go alone, as typed ones. Nothing waits, and nobody is asked."""
import threading
import unicodedata

RUNS = 4        # conversations kept: words of the one before may still be on their way
MOST = 200      # phrases of one
NAMED = 40      # phrases one message is made of, the newest: what was said long before is not his word for now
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
    """Letters, digits and what the numbers need only, small."""
    s = unicodedata.normalize("NFKC", str(text)).casefold().translate(SAME)
    s = " ".join("".join("-" if c == MINUS or unicodedata.category(c) == "Pd" else c for c in s).split())
    out, run, last = "", "", ""
    for c in s:
        if unicodedata.category(c)[0] in "LNM":
            out, run, last = out + (_of_number(run, last, c) if run else "") + c, "", c
        else:
            run += c
    return out + (_of_number(run, last, "") if run else "")


def same(words, said):
    """The words are the whole of what was said, whatever the case, the marks and the spaces."""
    return bool(_plain(words)) and _plain(words) == _plain(said)


def checked(said, words):
    """The words of a message by voice against the talk. said - what the page of voice control names: {run, no: [the phrases
    they are made of, the one answered the last]}, or {field: true} - the message field, the person's own text; nothing -
    another client's own ears. -> {} - they are all of what the person said there (a part is not: "do not", a pause, "delete it"); {text,
    retold} - the model's own writing (retold) and the phrases, a line each (text); None - what was said is not known here any
    more."""
    if not isinstance(said, dict) or said.get("field") is True:
        return {}
    with _lock:
        talk = list(_runs.get(said.get("run")) or ())
    asked = said.get("no") if isinstance(said.get("no"), list) else []
    his = [text for no, text in talk if no in asked][-NAMED:]
    if not his:
        return None
    if same(words, " ".join(his)):
        return {}
    return {"text": "\n".join(his), "retold": str(words)}
