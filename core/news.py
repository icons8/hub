"""CHANGES.md: what is new for the owner and what changed for sessions (the "### For sessions" subsection under a date;
released files have its earlier Russian heading, forms.SESSION_SECTIONS). The core attaches the items for sessions to each session's next message — only unseen ones (owner decision 2026-10-05)."""

import difflib
import hashlib
import re

from core import forms

SECTIONS = forms.SESSION_SECTIONS   # and a future "### For sessions": released CHANGES files have the earlier one
KEEP = 100   # how many items the core remembers (plus every item the file still lists: a forgotten one reads as new)
SHOW = 15    # how many to attach at a time (after a long sleep — the last ones)
ITEM_MAX = 3000     # an item in a fact or a release entry (the file's longest runs to 2.5 thousand characters)
NOTICE_ITEM = 600   # an item in the update notice (the page's "Updates" has it whole); a Telegram notice of 12 whole items is pages long

# the texts a session reads at the end of its next message (the items themselves are as CHANGES.md has them)
UPDATED = "The hub was updated — what changed for sessions:"
DO_SO = "Do it this way, even if earlier in the conversation it was different."
RULES_CHANGED = "This hub's rules (from the owner, for all sessions) have changed — now they are:"
RULES_REMOVED = "This hub's rules (from the owner, for all sessions) are removed — the earlier ones no longer apply."
RULES_DIFF = ("This hub's rules (from the owner, for all sessions) have changed — only the difference is below, "
              "every other rule stays as it was:")
RULES_ADDED = "Added:"
RULES_EDITED = "Changed (the new text in full):"
RULES_DROPPED = "Removed (no longer applies):"
RULES_SETS = 10     # how many recent sets the core keeps to tell a session the difference from the set it had
RULES_LIKE = 0.6    # how alike two texts are to be one rule edited (difflib ratio) when its title changed too
LIKE_HEAD = 160     # only the start of each text is compared for likeness: difflib is quadratic in pure Python
LIKE_PAIRS = 100    # and at most this many pairs: beyond, the rest reads as added and removed (the texts still all arrive)
TITLE_MAX = 120     # a removed rule is named by its title, or by its text cut here when the title says nothing


def parse(text):
    """(date, for_sessions, item, raw) in file order. A date heading comes as (date, None, None, None); an item is its "- "
    line and every indented line after it up to the next "- ", heading or blank line (a nested "  - " belongs to it): item
    is those lines joined with a space (a re-wrapped item reads the same), raw — the lines as the file has them."""
    date, ours, cur = None, False, None
    for line in (text or "").splitlines() + [""]:
        if cur is not None and line.strip() and line[:1] in " \t":
            cur.append(line)
            continue
        if cur is not None:
            yield date, ours, " ".join(x.strip() for x in cur)[2:].strip(), "\n".join(cur)
            cur = None
        if line.startswith("## "):
            date, ours = line[3:].strip(), False
            yield date, None, None, None
        elif line.startswith("### "):
            ours = line.strip() in SECTIONS
        elif line.startswith("- ") and date:
            cur = [line]


def _walk(text):
    """(date, for_sessions, item) for each list item."""
    for date, ours, item, _ in parse(text):
        yield date, ours, item


def bullets(notes, count=12, total=None):
    """The update notice's list: a "• " line for each of the first `count` items, a long item cut at a word; with `total`,
    items are added while the text stays within it (the first always goes: a message with a button must fit one message)."""
    out, size = [], 0
    for n in notes[:count]:
        line = f"• {shorten(str(n), NOTICE_ITEM)}"
        if total and out and size + len(line) + 1 > total:
            break
        out.append(line)
        size += len(line) + 1
    return "\n".join(out)


def shorten(text, limit):
    """The text up to limit characters; cut at a word, with "…" (a notice must not end in the middle of a word)."""
    if len(text) <= limit:
        return text
    cut = text[:limit - 1]
    if text[limit - 1:limit].strip() and " " in cut:   # the cut falls inside a word: back to the space before it
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip() + "…"


def session_heads(text):
    """For each of session_notes(text), in its order: the item's first line when it runs over several lines, else "" — what
    a hub before 2026-11-08 remembered of it (news.load)."""
    return [raw.split("\n")[0].strip()[2:].strip() if "\n" in raw else "" for _, ours, _, raw in parse(text) if ours]


def session_notes(text):
    return [item for _, ours, item in _walk(text) if ours]


def changes(text, limit=30):
    """What is new for the owner — by date, without the items for sessions."""
    out = []
    for date, ours, item in _walk(text):
        if item is None:
            if len(out) == limit:
                break
            out.append({"date": date, "items": []})
        elif not ours:
            out[-1]["items"].append(item)
    return out


def load(st, ev, data):
    """news.loaded: the core read CHANGES.md at start — remember the new items with the event number.
    The file lists the newest first: append from the oldest, so the newest end up last (the tail is what a session is
    shown). Only items the file no longer lists are forgotten, oldest first, beyond KEEP — an item forgotten while still
    in the file would read as new at every start."""
    known = st.setdefault("news", [])
    texts = {n["text"] for n in known}
    notes = [str(t) for t in data.get("notes") or []]
    listed = set(notes)
    heads = data.get("heads") if isinstance(data.get("heads"), list) and len(data["heads"]) == len(notes) else [""] * len(notes)
    head_of = dict(zip(notes, map(str, heads)))   # the first line of an item that runs over several lines
    for t in reversed(notes):
        if t not in texts:
            # a hub before 2026-11-08 remembered only the first line of an item: the same item, now whole (not new to sessions)
            was = next((n for n in known if head_of[t] and n["text"] == head_of[t] and n["text"] not in listed), None)
            if was:
                texts.discard(was["text"])
                was["text"] = t
            else:
                known.append({"text": t, "seq": ev["seq"]})
            texts.add(t)
    extra = len(known) - KEEP
    if extra > 0:
        kept = []
        for n in known:
            if extra > 0 and n["text"] not in listed:
                extra -= 1
            else:
                kept.append(n)
        known[:] = kept


def rules(st, ev, lines):
    """rules.reviewed: the hub rules (hub.json `rules`) changed. A running session read them at process start and would
    live by the old ones until restart — what changed since the set it had is attached to its next message next to the
    "### Sessions" items (rules_text). The core keeps the last RULES_SETS sets as lists of text digests, the texts once
    each; `text` is the whole current list, as an earlier core reads it after a rollback."""
    lines = [str(r) for r in lines]
    text = (RULES_CHANGED + "\n" + "\n".join(f"- {r}" for r in lines)) if lines else RULES_REMOVED
    old = st.get("rules_note") or {}
    sets = list(old.get("sets") or [])[-(RULES_SETS - 1):]   # a note of an earlier core has no sets: the set before is unknown
    sets.append({"seq": ev["seq"], "ids": [_digest(r) for r in lines]})
    pool = {**(old.get("texts") or {}), **{_digest(r): r for r in lines}}
    used = {i for s in sets for i in s["ids"]}
    st["rules_note"] = {"text": text, "seq": ev["seq"], "sets": sets, "texts": {i: t for i, t in pool.items() if i in used}}


def _digest(text):
    return hashlib.sha1(text.encode()).hexdigest()[:12]


def _title(text):
    """A rule's name: its text up to the first colon or end of sentence (a period, "!" or "?" followed by a space), without
    the leading marks (📌, ⛔) — the part an owner rarely rewrites when editing the rule."""
    head = re.split(r"[:.!?](?:\s|$)", text.strip(), maxsplit=1)[0]
    return re.sub(r"^\W+", "", head).strip()


def _key(text):
    """The title folded for matching; "" when it has no letters ("1. …", "2) …": a number names no rule)."""
    key = " ".join(_title(text).casefold().split())[:80]
    return key if re.search(r"[^\W\d_]", key) else ""


def _name(text, keys):
    """How a removed rule is named: its title when that is unique among `keys` (the titles of both sets), else its text
    cut at TITLE_MAX — a repeated title ("Important: …" twice) or a bare number would not say which rule went."""
    key = _key(text)
    if key and keys.count(key) == 1:
        return shorten(_title(text), TITLE_MAX)
    return shorten(" ".join(text.split()), TITLE_MAX)


def rules_diff(old, new):
    """(added, changed, removed) between two sets of rules: the same text is the same rule; then a rule with the same title
    (_key) is one rule edited; then the most alike of the rest by their first LIKE_HEAD characters, when alike enough
    (RULES_LIKE) — its title changed too. added and changed in the new set's order, removed in the old one's; the order
    alone is no change."""
    same = set(old) & set(new)
    gone = [t for t in old if t not in same]
    came = [t for t in new if t not in same]
    pairs = {}   # new text -> old text: one rule edited
    for n in came:
        o = next((o for o in gone if o not in pairs.values() and _key(n) and _key(o) == _key(n)), None)
        if o is not None:
            pairs[n] = o
    rest_o = [o for o in gone if o not in pairs.values()]
    rest_n = [n for n in came if n not in pairs]
    if rest_o and rest_n and len(rest_o) * len(rest_n) <= LIKE_PAIRS:
        alike = []
        for n in rest_n:
            for o in rest_o:
                m = difflib.SequenceMatcher(None, o[:LIKE_HEAD], n[:LIKE_HEAD], autojunk=False)
                if m.real_quick_ratio() >= RULES_LIKE and m.quick_ratio() >= RULES_LIKE:
                    r = m.ratio()
                    if r >= RULES_LIKE:
                        alike.append((-r, new.index(n), old.index(o), n, o))
        for _, _, _, n, o in sorted(alike):
            if n not in pairs and o not in pairs.values():
                pairs[n] = o
    added = [n for n in came if n not in pairs]
    changed = [n for n in came if n in pairs]
    removed = [o for o in gone if o not in pairs.values()]
    return added, changed, removed


def rules_text(note, seen, full=False):
    """What a session that has seen everything up to event `seen` reads about the rules: the difference from the set it
    had (the newest kept set not newer than `seen`); the whole list when that set is not known (it predates the kept
    sets or an earlier core's journal, or it was empty) or when `full` (its conversation was compacted or cleared since:
    only the system prompt's set is left in it); None when only the order changed. The difference is counted once per
    pair of sets and kept in the note (`diffs`, by the base set's seq): this runs on every message a session is typed."""
    sets = note.get("sets")
    if not sets or full:   # no sets: a note of an earlier core
        return note.get("text")
    texts = note.get("texts") or {}
    cur = [texts.get(i, "") for i in sets[-1]["ids"]]
    if not cur:
        return RULES_REMOVED
    base = next((s for s in reversed(sets[:-1]) if s["seq"] <= seen), None)
    if not base or not base["ids"] or any(i not in texts for i in base["ids"]):
        return note.get("text")
    old = [texts[i] for i in base["ids"]]
    diffs = note.setdefault("diffs", {})
    if str(base["seq"]) not in diffs:
        diffs[str(base["seq"])] = [[_digest(t) for t in part] for part in rules_diff(old, cur)]
    added, changed, removed = ([texts[i] for i in part] for part in diffs[str(base["seq"])])
    if not (added or changed or removed):
        return None
    keys = [_key(t) for t in dict.fromkeys(old + cur)]
    out = [RULES_DIFF]
    for head, items in ((RULES_ADDED, added), (RULES_EDITED, changed),
                        (RULES_DROPPED, [_name(t, keys) for t in removed])):
        if items:
            out += [head] + [f"- {t}" for t in items]
    return "\n".join(out)


def _rules_seq(st):
    return (st.get("rules_note") or {}).get("seq", 0)


def latest(st):
    return max([n["seq"] for n in st.get("news") or []] + [_rules_seq(st)])


def forgot(st, sess):
    """session.compacted (ok) or /clear: the conversation keeps only the system prompt's set, the rules notes before are
    summarized away — the next note is the whole list, not a difference on top of a set the session no longer has."""
    if st.get("rules_note"):
        sess["rules_full"] = True


def unseen(st, sess):
    """Text for the session's next message or None; marks it as seen."""
    seen = sess.get("news_seen", 0)
    fresh = [n["text"] for n in st.get("news") or [] if n["seq"] > seen][-SHOW:]
    note = None
    if _rules_seq(st) > seen:
        note = rules_text(st["rules_note"], seen, full=sess.pop("rules_full", False))
    sess["news_seen"] = latest(st)
    if not fresh and not note:
        return None
    out = [(UPDATED + "\n" + "\n".join(f"• {t}" for t in fresh))] if fresh else []
    out += [note] if note else []
    return "\n\n(" + "\n\n".join(out) + "\n" + DO_SO + ")"
