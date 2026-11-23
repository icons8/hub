"""What to call the owner: hub.json `owner.name` ("Anna"), and, for a language that bends names, `owner.cases`.

No name - everything reads as before ("the owner"). With a name:
- the page and the CLI of the owner's terminal say the name where the catalog text has an `{owner}` place
  (core/i18n.py): `{owner}` is the name (`cap`, `label`, `bare` too: they differ only in the default word),
  `{owner:pos}` "Anna's" (in English only); in a language with cases `{owner:gen}`, `{owner:dat}`, `{owner:acc}`,
  `{owner:ins}`, `{owner:prep}` are the forms `owner.cases` holds. A form that is not there stays the language's own
  word for the owner: a name in the wrong case would say something else than the text meant ("asks the owner" read as
  "the owner asks");
- every session gets one line (NOTE) and writes the name in its own words, in its own grammar.

The name is the owner's own word for themselves, one short line: control characters and line breaks are removed, so it
cannot carry an instruction into the prompt. `owner.cases` belongs to the name it was written for (`name` inside it): a
name changed on the page leaves the old forms unused. Stdlib only."""
MAX = 40
CASES = ("gen", "dat", "acc", "ins", "prep")   # the forms a name may carry; nominative is the name itself
NOTE = ("The owner's name is {name}: in texts to them and about them use the name, not \"the owner\" "
        "(in their language, in the case the sentence needs).")


def clean(value):
    """The name as one short line, or None: not a string, empty, longer than MAX, or only control characters."""
    if not isinstance(value, str):
        return None
    text = " ".join("".join(ch for ch in value if ch.isprintable() or ch.isspace()).split())
    return text if 1 <= len(text) <= MAX else None


def of(cfg):
    """(name, cases) from hub.json, or None when no name is set. cases: only the forms written for this very name."""
    box = (cfg or {}).get("owner")
    name = clean(box.get("name")) if isinstance(box, dict) else None
    if not name:
        return None
    raw = box.get("cases") if isinstance(box.get("cases"), dict) else {}
    cases = {k: clean(raw.get(k)) for k in CASES if raw.get("name") == name} if raw else {}
    return name, {k: v for k, v in cases.items() if v}


def note(cfg):
    """The line for every session's prompt, or None without a name."""
    got = of(cfg)
    return NOTE.format(name=got[0]) if got else None


def possessive(name):
    """The English "Anna's" / "James'"; other languages keep their own forms in the catalog."""
    return name + ("'" if name.endswith(("s", "S")) else "'s")


def word(name, cases, spec, lang="en"):
    """The name for a place `{owner:spec}` of a text in language lang, or None when the language's own word must stay
    (a form we do not have). `pos` is the English "Anna's": only an English text gets it, another language keeps its own
    word ("Anna's" inside a German or Japanese sentence is not German or Japanese)."""
    if spec in (None, "", "nom", "cap", "label", "bare"):
        return name
    if spec == "pos":
        return possessive(name) if str(lang or "").split("-")[0] == "en" else None
    return cases.get(spec)


def write(cfg, name, cases=None):
    """Put the name (and the forms for it) into the hub.json dictionary cfg; an empty name removes both. Returns
    (the name now kept or None, what is wrong or None)."""
    if name in (None, ""):
        box = cfg.get("owner")
        if isinstance(box, dict):
            for k in ("name", "cases"):
                box.pop(k, None)
            if not box:
                del cfg["owner"]
        return None, None
    got = clean(name)
    if not got:
        return None, "the name is one short line, up to %d characters" % MAX
    forms = {}
    for k, v in (cases or {}).items():
        if k not in CASES or not clean(v):
            return None, f"a form is one of {', '.join(CASES)} with a short text"
        forms[k] = clean(v)
    box = cfg["owner"] if isinstance(cfg.get("owner"), dict) else {}
    box["name"] = got
    if forms:
        box["cases"] = {"name": got, **forms}
    else:
        box.pop("cases", None)
    cfg["owner"] = box
    return got, None


def may_set(me, sessions):
    """Who changes the name from the CLI: the owner's terminal and the hub session; not a worker, not a plugin."""
    return not me or (sessions.get(me) or {}).get("kind") == "hub"
