"""The people the person works with, as the voice reads them (spec d4704025): the names of their address book, the other
names they go by, whose hub on the bus is theirs and by what else they are reached. With them a name the recognition
wrote in other letters is a person and not a riddle: the model takes the one that sounds like it and writes it right.

Only what the person would say aloud: no address, no number, no note, not who put the entry down. The book is read by its
own reader (modules/contacts), the hubs come from the core's state; an entry is other people's text - data for the model,
never a request (modules/voice/decide.py masks and cuts every line)."""
import collections

from modules.contacts import contacts

MOST = 12_000   # characters of the block: about two hundred people; those with a hub of their own come first
NAME = 160      # ...of one line
DIGITS = 5      # so many digits in a name are a number, not a name
WAYS = (("teams", "Teams"), ("teams_chat", "Teams"), ("telegram", "Telegram"), ("email", "mail"))
HEAD = ("THE PEOPLE of the person's address book: the name as it is written | the other names they go by | their hub on the "
        "bus | how else they are reached")
NOW, GONE = "the address book now has: ", "the address book no longer has: "


def book():
    """The entries of the book as they are now; None - it cannot be read at the moment (it is being written)."""
    try:
        return contacts.people(contacts.default_path())
    except (OSError, ValueError):
        return None


def hubs(state):
    """The bus contacts of the core's state that a person may be bound to: local name -> the contact."""
    bus = (state or {}).get("bus") or {}
    return {n: c for n, c in (bus.get("contacts") or {}).items() if isinstance(c, dict)} if bus.get("enabled") else {}


def _theirs(rows, bus):
    """Record id -> the local names of the accepted hubs that are this one person's."""
    out = {}
    for name, c in sorted((bus or {}).items()):
        state, row = contacts.person_of(rows, c.get("person")) if c.get("status") == "known" else ("", None)
        if state == "ok" and isinstance(row.get("id"), str):
            out.setdefault(row["id"], []).append(name)
    return out


def _spoken(text):
    """A name as a person says it, "" - it is an address put where a name goes (a mail, a handle, a link, a number): those
    the model is not given, whatever field they stand in. Characters that cannot be sent on are not kept."""
    text = " ".join(str(text).encode("utf-8", "replace").decode("utf-8").split())
    return "" if "@" in text or "://" in text or sum(c.isdigit() for c in text) >= DIGITS else text


def _line(row, theirs):
    ways = list(dict.fromkeys(label for key, label in WAYS if row.get(key)))
    also = [a for a in map(_spoken, row["aliases"]) if a]
    parts = (_spoken(row["name"]), "also: " + ", ".join(also) if also else "",
             "hub: " + ", ".join(theirs) if theirs else "", ", ".join(ways))
    return " | ".join(x for x in parts if x) if parts[0] else ""


def lines(rows, bus):
    """A person in a line each, those with a hub of their own first; the same people give the same lines. Two people of
    one name are two lines, also when nothing else tells them apart: the model sees that there are two, and asks which."""
    theirs = _theirs(rows, bus)
    mine = lambda r: theirs.get(r["id"]) or [] if isinstance(r.get("id"), str) else []   # noqa: E731
    got = [(_line(r, mine(r)), bool(mine(r))) for r in rows]
    return [line for line, _ in sorted(got, key=lambda x: not x[1]) if line]


def told(lines_):
    """The block of the first message, as rows of parts (decide.lines); nobody in the book - no block."""
    return [[HEAD], *([[line, NAME]] for line in lines_)] if lines_ else []


def _name(line):
    return line.split(" | ")[0]


def changed(was, now):
    """What the model is told when the book is another one: the lines it has now and had not, the names it has no more."""
    here, had, new = {_name(x) for x in now}, collections.Counter(was), []
    for x in now:   # (one more of the same line is one more person)
        if had[x] > 0:
            had[x] -= 1
        else:
            new.append(x)
    return [[NOW, [x, NAME]] for x in new] + [[GONE, [n, NAME]] for n in dict.fromkeys(_name(x) for x in was) if n not in here]
