"""The deciding part of voice control (spec d4704025, section 4): one request, one line back. Whoever decides - Claude
(modules/voice/head_claude.py) or ChatGPT (the slot "listen" of a build's embed) - gets the same instruction (decide.txt) and
the same request, and the page does what the line says (modules/web/bundled/dive/decide.js). No tools and no second look: the
page in words comes with the phrase, ready beforehand (dive/screen.js).

What stays the same for the whole conversation, the rules and the names, is the instruction; what changes, the state and the
phrase, is the request: the model reads the first part from its cache.

The page sends the words of the screen as they are, a part at a time with how much of it is wanted. They leave the machine, so
the mask of keys (core/redact.py) goes first: an address without its "https://" or a key cut in the middle is known to it no
more. Only then a part is cleaned and cut (state())."""
import os
import re

from core import redact

HEADS = ("sonnet", "opus", "luna")   # those that passed the probes; the first two are Claude's
AUTO = "auto"
TEXT_MAX, TITLE_MAX, SESSIONS_MAX, PLACES_MAX, STATE_MAX, LINE_MAX = 2000, 80, 160, 80, 5000, 600
ROWS_MAX, PARTS_MAX, PART_MAX = 300, 60, 1500
ID = re.compile(r"[\w.@:-]{1,64}")


def _names(table, most):
    """{id: title} as the model reads it: "maps, set-look (Settings: Look)"."""
    rows = [(k, " ".join(v.split())[:TITLE_MAX]) for k, v in table.items() if isinstance(k, str) and ID.fullmatch(k) and isinstance(v, str)] \
        if isinstance(table, dict) else []
    return ", ".join(k if v in ("", k) else f"{k} ({v})" for k, v in rows[:most])


def prompt(known=None):
    """The rules, and the names that were on the page when the microphone was turned on."""
    known = known if isinstance(known, dict) else {}
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "decide.txt"), encoding="utf-8") as f:
        rules = f.read().strip()
    sessions, places = _names(known.get("sessions"), SESSIONS_MAX), _names(known.get("places"), PLACES_MAX)
    return rules + (f"\n\nThe sessions, by their ids: {sessions}" if sessions else "") + (f"\nThe places: {places}" if places else "")


# what a feed is written with and the model has no use for: tags, bold, the rest of an address (its host stays), numbers of the inside
_CLEAN = ((re.compile(r"</?(?:feed|b|i|code|pre|a|br|p|div|span|details|summary|system|[a-z]+(?:-[a-z]+)+)(?:\s[^<>]*)?>", re.I), " "),
          (re.compile(r'\{\s*"[^{}]*\}?'), " "), (re.compile(r"`+"), ""), (re.compile(r"(?<![\w*])(\*{1,3})(?=\S)([^*]+?)(?<=\S)\1(?![\w*])"), r"\2"),
          (re.compile(r"https?://(?:[^/\s)]*@)?([^/\s)]+)\S*"), r"\1"),
          (re.compile(r"\b(?:[mqd]\d{4,}(?:x\d+)?|(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40})\b"), ""))


def _part(x):
    """A part of a line: text of the page's own, or [text of the screen, how many characters of it]."""
    if isinstance(x, str):
        return redact.mask(x)[:PART_MAX]
    if not (isinstance(x, list) and len(x) == 2 and isinstance(x[0], str) and isinstance(x[1], int)):
        return ""
    most = max(0, min(x[1], PART_MAX))
    text = redact.mask_head(x[0], most * 3)
    for what, with_ in _CLEAN:
        text = what.sub(with_, text)
    # and again: without the marks around it a key is known that was not before; some only by the line they stand on, some only
    # when the lines are one
    text = redact.mask(" ".join(redact.mask(text).split()))
    return text if len(text) <= most else text[:most] + "\u2026"


def state(rows):
    """The page in words from what it has sent: [[part, …], …], as many whole lines from the first as there is room for."""
    out, left = [], STATE_MAX
    for row in rows[:ROWS_MAX] if isinstance(rows, list) else ():
        line_ = "".join(_part(x) for x in row[:PARTS_MAX]) if isinstance(row, list) else ""
        left -= len(line_) + 1
        if left < 0:
            break
        out.append(line_)
    return "\n".join(out)


def request(text, ctx):
    ctx = ctx if isinstance(ctx, dict) else {}
    near = [x for x in ctx["near"] if isinstance(x, str) and ID.fullmatch(x)][:5] if isinstance(ctx.get("near"), list) else []
    return f"STATE\n{state(ctx.get('state'))}\n\n" + (f"Names that sound like words of the phrase: {', '.join(near)}\n\n" if near else "") + f"SAID\n{redact.mask(text[:TEXT_MAX])}"


def line(said):
    """The first line of the answer, one line of it at most: the page reads no more."""
    return next((x.strip().strip("`").strip()[:LINE_MAX] for x in str(said or "").splitlines() if x.strip()), "")


def chosen(cfg):
    """What the owner has chosen in Settings: one of HEADS, or AUTO."""
    want = (cfg.get("voice_control") or {}).get("head") if isinstance(cfg.get("voice_control"), dict) else None
    return want if want in HEADS else AUTO


def head(cfg):
    """Who decides now: the chosen one, else the model of the hub's main engine."""
    from core import codexmodel
    want = chosen(cfg)
    return want if want != AUTO else "luna" if codexmodel.on_codex(cfg=cfg) else "sonnet"
