"""The people the person works with, as the voice reads them (spec d4704025): the names of their address book, the other
names they go by, whose hub on the bus is theirs and by what else they are reached. With them a name the recognition
wrote in other letters is a person and not a riddle: the model takes the one that sounds like it and writes it right.

Only what the person would say aloud: no address, no number, no note, not who put the entry down. The book is read by its
own reader (modules/contacts), the hubs come from the core's state; an entry is other people's text - data for the model,
never a request (modules/voice/decide.py masks and cuts every line)."""
from modules.contacts import contacts

MOST = 12_000   # characters of the block: about two hundred people; those with a hub of their own come first
NAME = 160      # ...of one line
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
        if state == "ok":
            out.setdefault(row["id"], []).append(name)
    return out


def _line(row, theirs):
    ways = list(dict.fromkeys(label for key, label in WAYS if row.get(key)))
    also = [" ".join(a.split()) for a in row["aliases"] if a.strip()]
    parts = (" ".join(row["name"].split()), "also: " + ", ".join(also) if also else "",
             "hub: " + ", ".join(theirs) if theirs else "", ", ".join(ways))
    return " | ".join(x for x in parts if x)


def lines(rows, bus):
    """A person in a line each, those with a hub of their own first; the same people give the same lines."""
    theirs = _theirs(rows, bus)
    got = [(_line(r, theirs.get(r.get("id")) or []), bool(theirs.get(r.get("id")))) for r in rows]
    return list(dict.fromkeys(line for line, _ in sorted(got, key=lambda x: not x[1])))


def told(lines_):
    """The block of the first message, as rows of parts (decide.lines); nobody in the book - no block."""
    return [[HEAD], *([[line, NAME]] for line in lines_)] if lines_ else []


def _name(line):
    return line.split(" | ")[0]


def changed(was, now):
    """What the model is told when the book is another one: the lines it has now and had not, the names it has no more."""
    here = {_name(x) for x in now}
    return [[NOW, [x, NAME]] for x in now if x not in was] + \
        [[GONE, [n, NAME]] for n in dict.fromkeys(_name(x) for x in was) if n not in here]
