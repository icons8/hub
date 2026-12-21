"""Version 2 of the main model's recap. Structural checks only.

The indivisible units are either the author's complete selection, or the
entire unchanged answer. Never fall back from a broken selection to prose.
"""
from core import journal, redact

# Values are ordinary prose tokens, not arbitrary command lines, paths or
# URLs. A fraction is numeric on both sides. A named setting may have a
# short word as its value, never a free-form string or numeric identifier.
PUNCT = ".,:!?，。、！？؟।()（）"
END = (".", "!", "?", "。", "！", "？", "؟", "।", "۔")
BULLET = "- **"


def _word(token):
    if len(token) >= 40 and token.isascii():
        return False
    token = token.strip(PUNCT)
    if "/" in token:
        top, _, bottom = token.partition("/")
        return top.isdecimal() and bottom.isdecimal()
    if "=" in token:
        key, _, value = token.partition("=")
        return (key.isidentifier() and not redact.secret_key(key)
                and value.isalpha() and len(value) <= 16)
    return True


def _plain(line):
    """Validate Markdown delimiters on a copy. Return the original in the quote."""
    for delim in ("**", "`"):
        parts = line.split(delim)
        if len(parts) % 2 == 0:
            return ""
        for value in parts[1::2]:
            if not value or value != value.strip():
                return ""
            if delim == "`" and not _literal(value):
                return ""
        line = "".join(parts)
    return line


def _literal(value):
    return (len(value) <= 32 and (value.isidentifier() or "=" in value or "/" in value)
            and _word(value) and not redact.secret_key(value))


def _safe(raw):
    line = _plain(raw)
    if not line or line != line.strip() or not line.isprintable() or not line[0].isalnum():
        return False
    if line.endswith((":", "…", "...")) or "--" in line or "  " in line:
        return False
    return (not any(c in line for c in "\\`@<>|~{}[]*#\"«»“”$&;^%")
            and not any(line[i:i+10].isdecimal() for i in range(len(line) - 9))
            and _words(line) and redact.mask(line) == line and redact.mask(raw) == raw)


def _words(line):
    for separator in ("/", "="):
        line = line.replace(" " + separator + " ", separator)
    return all(_word(t) for t in line.replace(",", " ").replace("，", " ").split())


def _table(rows):
    if len(rows) < 3 or not all(row.endswith("|") for row in rows):
        return False
    cells = [[c.strip() for c in row[1:-1].split("|")] for row in rows]
    width = len(cells[0])
    if width < 2 or any(len(row) != width for row in cells):
        return False
    if not all(c.strip(":") and not c.strip(":").strip("-") for c in cells[1]):
        return False
    return all(_safe(c) for row in cells[:1] + cells[2:] for c in row)


def _whole(lines, text):
    # A complete plain answer, including a complete table in context.
    # No protocol payload, open-ended heading or standalone assignment.
    if len(text) > 540 or not text.endswith(END) or not lines[0] or lines[0].startswith("|"):
        return None
    table = []
    for line in lines:
        if line.startswith("|"):
            table.append(line)
            continue
        if line and not _sentence(line):
            return None
        if table and not _table(table):
            return None
        table = []
    if not table:
        return [], [text]


def _sentence(line):
    if line.startswith("`") or "=" in line.partition(" ")[0]:
        return False
    return _safe(line.removeprefix("- "))


def _selected(lines, marked):
    first, last = marked
    if last != len(lines) - 1 or first not in (0, 2):
        return None
    if first and lines[1]:
        return None
    if any(not lines[i].startswith(BULLET) or not lines[i].endswith("**") for i in marked):
        return None
    if lines[first+1] != lines[first+1].lstrip():
        return None  # indented continuation could qualify the preceding bullet
    rows = [0, *marked] if first else marked
    values = [lines[i][4:-2] if i in marked else lines[i] for i in rows]
    if _fits(values, first):
        return rows, values


def _fits(values, title):
    return ((not title or len(values[0]) <= 160) and sum(map(len, values)) <= 540
            and len(set(values)) == len(values) and all(map(_safe, values)))


def fragments(text):
    from core import reducer
    if not isinstance(text, str) or not text or len(text) > journal.TEXT_MAX or "\r" in text:
        return None
    if text.lstrip().startswith((reducer.HANDOFF_MARK, reducer.DONE_MARK)):
        return None  # reserved hub protocol, including its body on subsequent lines
    lines = text.rstrip("\n").split("\n")
    if any(line.lstrip().startswith(("```", "~~~", ">", "<")) for line in lines):
        return None
    marked = [i for i, line in enumerate(lines) if line.lstrip().startswith(BULLET)]
    if not marked:
        return _whole(lines, text)
    if len(marked) == 2:
        return _selected(lines, marked)


def quote(parts):
    rows, values = parts
    out = []
    for i, value in enumerate(values):
        if i and rows[i] > rows[i-1] + 1:
            out.append("…")
        out.append(f"«{value}»")
    return "\n".join(out)
