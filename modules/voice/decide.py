"""The deciding part of voice control (spec d4704025, section 4): one request, one line back. Whoever decides - Claude
(modules/voice/head_claude.py) or ChatGPT (the slot "listen" of a build's embed) - gets the same instruction (decide.txt) and
the same request, and the page does what the line says (modules/web/bundled/dive/decide.js). No tools and no second look: the
page in words comes with the phrase, ready beforehand (dive/screen.js).

What stays the same for the whole conversation, the rules and the names, is the instruction; what changes, the state and the
phrase, is the request: the model reads the first part from its cache."""
import os
import re

HEADS = ("sonnet", "opus", "luna")   # those that passed the probes; the first two are Claude's
AUTO = "auto"
TEXT_MAX, TITLE_MAX, SESSIONS_MAX, PLACES_MAX, STATE_MAX, LINE_MAX = 2000, 80, 160, 80, 6000, 600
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


def request(text, ctx):
    ctx = ctx if isinstance(ctx, dict) else {}
    state = ctx["state"][:STATE_MAX] if isinstance(ctx.get("state"), str) else ""
    near = [x for x in ctx["near"] if isinstance(x, str) and ID.fullmatch(x)][:5] if isinstance(ctx.get("near"), list) else []
    return f"STATE\n{state}\n\n" + (f"Names that sound like words of the phrase: {', '.join(near)}\n\n" if near else "") + f"SAID\n{text[:TEXT_MAX]}"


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
