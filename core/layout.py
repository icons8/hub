"""Layout of the session list (groups, who is where, order) and a session's own icon — docs/spec-session-groups.md.

The page sends the whole layout (layout.set) with the revision it computed it from (base): another tab's edit cannot
be silently overwritten. No st["layout"] — it was never touched, the view is the default; {"rev"} without groups —
"Reset" after edits. Here only validation and normalisation: what to show where is decided by the page."""
import re
import unicodedata

from core.coretext import T
from core.guards import HUB_OR_OWNER, from_owner, from_owner_or_hub

# default groups: the same keys as hub.addOrder on the page; if the layout was never touched, these are visible. The
# title is the page's catalog key (modules/web/static/js/groups.js): default_groups(lang) gives the texts
DEFAULT_GROUPS = [{"id": "agents", "title": "web.sidebar.group_agents"},
                  {"id": "directions", "title": "web.sidebar.group_directions"},
                  {"id": "workers", "title": "web.sidebar.group_workers"}]
GROUP_ID = re.compile(r"[A-Za-z0-9_-]{1,40}")
# keys the page already uses itself (hub on top, "Asleep or crashed", "No group"), and JS object property names:
# a group with such an id would break the list
LOOSE = "none"   # the "outside groups" place is not a group: the id is taken, but allowed in place and order
RESERVED = {"top", "rest", "none", "__proto__", "constructor", "hasOwnProperty", "isPrototypeOf",
            "propertyIsEnumerable", "toLocaleString", "toString", "valueOf", "__defineGetter__", "__defineSetter__",
            "__lookupGetter__", "__lookupSetter__"}
TITLE_MAX, GROUPS_MAX, ORDER_MAX, ICON_MAX = 60, 50, 500, 16


# The icons a session may wear: the hub's characters (the pictures of modules/web/static/clean/a, js faces.js FACES), by name.
# The value kept in a session is the emoji that stands for the character (the key the page looks its picture up by, and the
# one older clients send); it is never drawn as an emoji where the page has the pictures. Any other emoji is not an icon.
ICON_SET = {
    "coral-beanie": "🤖", "mustard-headset": "🧭", "violet-scarf": "🧑\u200d💻", "sky-cap": "🔬", "tomato-glasses": "🎨",
    "teal-earmuffs": "🧪", "mint-souwester": "🧩", "peach-bandana": "🖌", "indigo-beret": "✍", "bubblegum-sunglasses": "⚙",
    "lemon-party-hat": "🛠", "sage-goggles": "💬", "lilac-daisies": "📊", "cocoa-trapper": "🔎", "aqua-hard-hat": "🚀",
    "ivory-captain": "⚡", "plum-crown": "🧊", "forest-sweatband": "🌙", "slate-bow": "🌊", "lime-propeller": "🎉",
    "magenta-cat-ears": "🐛", "sand-straw-hat": "🎧", "powder-headlamp": "🔮", "cherry-sailor": "🐜",
}
ICON_NAMES = ", ".join(ICON_SET)
_BARE = {e.replace("\ufe0f", ""): e for e in ICON_SET.values()}   # an emoji with and without U+FE0F is one icon


def icon_pick(value):
    """What a session may wear for a given value: a character's name ("coral-beanie", "clay-coral-beanie") or its emoji
    (with or without U+FE0F) -> the stored emoji; anything else (another emoji, text) -> None."""
    if not isinstance(value, str):
        return None
    name = value.removeprefix("clay-")
    if name in ICON_SET:
        return ICON_SET[name]
    return value if value.replace("\ufe0f", "") in _BARE else None


def icon_shown(icon):
    """The icon as it is read: a stored value that is not one of the characters (an emoji an earlier version took) is
    not an icon — the page and the snapshot go by the role or the default instead. No migration: the value stays in
    the state."""
    return icon if icon_pick(icon) == icon else None


class Bad(ValueError):
    """A wrong layout: str() gives the reason itself, with the marks of the core's phrases (core/coretext.py)."""
    def __str__(self):
        return self.args[0] if len(self.args) == 1 and isinstance(self.args[0], str) else super().__str__()


def default_groups(lang):
    """DEFAULT_GROUPS with their titles in the language: i18n.current() to print them, i18n.owner() when they go into the
    journal (the first `hub layout move` writes the whole layout: the page shows the stored titles)."""
    from core import i18n
    return [{"id": g["id"], "title": i18n.tr(lang, g["title"])} for g in DEFAULT_GROUPS]


def used_default_groups(st, lang, directions=()):
    """default_groups(lang) without the ones nobody stands in. A layout nobody touched shows only the standard groups with
    someone in them (the page hides the empty ones); the first `hub layout move` writes the whole layout, and an explicit
    layout draws an empty group too — so it takes along only those the page was showing. Who stands where is the page's
    rule (sidebar.js natural): a permanent agent — "agents"; a session with a backlog or a board — "directions"; any other
    session but the hub — "workers". A guess leans to keeping a group (an executor under its parent counts too; unknown boards keep "directions"): a
    dropped group would throw its sessions outside groups."""
    live = [(n, s) for n, s in st["sessions"].items() if s.get("state", "removed") != "removed" and s.get("kind") != "hub"]
    agent = lambda s: s.get("role") == "agent"
    direction = lambda n, s: not agent(s) and (bool(s.get("backlog")) or n in (directions or ()))
    has = {"agents": any(agent(s) for _, s in live),
           "directions": directions is None or any(direction(n, s) for n, s in live),   # None: the boards are unknown
           "workers": any(not agent(s) and not direction(n, s) for n, s in live)}
    return [g for g in default_groups(lang) if has.get(g["id"], True)]


def on_his_words(st, data):
    """The session is in a turn on the owner's own words (turn_his is left over after the turn: only a running one counts;
    a schedule job on its behalf is not its turn)."""
    from core import chain
    sess = st["sessions"].get(data.get("sender") or "") or {}
    return bool(sess.get("turn_his")) and sess.get("state") in chain.BUSY and not data.get("schedule_job")


def who_may(st, data):
    """The layout and icons are changed by the owner (page, terminal) and the hub — the refusal reason or None."""
    return HUB_OR_OWNER if from_owner_or_hub(st, data) else None


def icon_ok(icon):
    """A custom icon: an emoji or a sign, not text — up to 16 code points (a family emoji — up to 11), no spaces, control
    characters, Latin letters or digits. A lone surrogate (it cannot be written to the journal as UTF-8) and U+FFFD (what
    the spool turns a lone surrogate into) are refused."""
    if not isinstance(icon, str) or not icon or len(icon) > ICON_MAX:
        return False
    for ch in icon:
        if ch.isspace() or ch == "\ufffd" or (ch.isascii() and ch.isalnum()) \
                or (unicodedata.category(ch) in ("Cc", "Cf", "Co", "Cs", "Cn") and ch not in "\u200d"):
            return False
    return True


def normalize(st, layout):
    """Layout from the event → state; a wrong shape — Bad. Foreign group ids and names the core does not know at all are
    dropped; deleted sessions stay (revive returns them to the same group)."""
    if not isinstance(layout, dict) or not isinstance(layout.get("groups"), list):
        raise Bad(T("core.layout.shape", "a layout is an object with groups: [{{id, title}}]").format())
    groups, seen = [], set()
    if len(layout["groups"]) > GROUPS_MAX:
        raise Bad(T("core.layout.too_many", "more than {max} groups").format(max=GROUPS_MAX))
    for g in layout["groups"]:
        if not isinstance(g, dict) or not isinstance(g.get("id"), str) or not GROUP_ID.fullmatch(g["id"]):
            raise Bad(T("core.layout.bad_id", "a group id is Latin letters, digits, hyphen, up to 40 characters"))
        if g["id"] in RESERVED:
            raise Bad(T("core.layout.reserved", "group id {id} is taken by the page — pick another").format(id=g["id"]))
        title = g.get("title").strip() if isinstance(g.get("title"), str) else ""
        if not title or len(title) > TITLE_MAX:
            raise Bad(T("core.layout.bad_title", "a group title is 1–{max} characters").format(max=TITLE_MAX))
        if g["id"] in seen:
            raise Bad(T("core.layout.twice", "group {id} twice").format(id=g["id"]))
        seen.add(g["id"])
        groups.append({"id": g["id"], "title": title})
    place, order = layout.get("place", {}), layout.get("order", {})
    if not isinstance(place, dict) or not isinstance(order, dict):
        raise Bad(T("core.layout.objects", "place and order are objects"))
    known = st["sessions"]
    seen = seen | {LOOSE}   # "outside groups": the session sits in the list on top, without a group (owner decision 2026-10-15)
    out_place = {n: g for n, g in place.items() if n in known and isinstance(g, str) and g in seen}
    out_order = {}
    for g, names in order.items():
        if not isinstance(names, list):
            raise Bad(T("core.layout.order", "order is {{group: [sessions]}}").format())
        if g not in seen:
            continue
        keep = list(dict.fromkeys(n for n in names if isinstance(n, str) and n in known))[:ORDER_MAX]
        if keep:
            out_order[g] = keep
    return {"groups": groups, "place": out_place, "order": out_order}


def rev(st):
    return (st.get("layout") or {}).get("rev", 0)


def set_layout(st, ev, data):
    """layout.set: the whole layout or None ("Reset") from base; the layout revision is the event seq, only grows."""
    why = who_may(st, data)
    if why:
        return why
    # a session — the hub: groups are the owner's, it arranges them on his word: a turn on his own words (the page's "Auto"
    # sends him one) or `--for mN`, as for the other gates of his word. Only on a core that says so in core.started
    # (owner_layout): an earlier core's arrangement folds by its rules, or a replay leaves the revision behind
    if st.get("owner_layout") and from_owner(st, data) is not None and not on_his_words(st, data):
        from core import tools
        try:
            tools.owner_word(st, data, ev["ts"], cards=True)
        except tools.Rejected as e:
            return T("core.layout.owner_word", "the groups of the session list are the owner's: {why}").format(why=e)
    if data.get("base") != rev(st):
        return T("core.layout.stale", "the layout was changed already (another tab or the hub) — reload the page and try again")
    if data.get("layout") is None:
        st["layout"] = {"rev": ev["seq"]}
        return None
    try:
        st["layout"] = {"rev": ev["seq"], **normalize(st, data["layout"])}
    except Bad as e:
        return str(e)
    return None


def rename(st, old, new, seq):
    """A session was renamed: its place and order go under the new name; the revision grows (a tab with the old name is refused).
    The new name is already in the layout (left from a deleted session) — forget it first: place and order belong only to the renamed one."""
    lay = st.get("layout")
    if not lay or "groups" not in lay:
        return
    forget(st, new, seq)
    hit = old in lay["place"]
    if hit:
        lay["place"][new] = lay["place"].pop(old)
    for names in lay["order"].values():
        if old in names:
            hit = True
            names[names.index(old)] = new
    if hit:
        lay["rev"] = seq


def forget(st, name, seq):
    """The name starts clean: no place or order of a former session under it; if it was in the layout — the revision grows."""
    lay = st.get("layout")
    if not lay or "groups" not in lay:
        return
    hit = lay["place"].pop(name, None) is not None
    for g in list(lay["order"]):
        if name in lay["order"][g]:
            hit = True
            lay["order"][g] = [n for n in lay["order"][g] if n != name]
            if not lay["order"][g]:
                del lay["order"][g]
    if hit:
        lay["rev"] = seq


def keeps_place(st, sess):
    """Starting under the old name with a new conversation keeps the icon and place only for the hub and system agents
    (core/system.py): for the owner it is the same session. Any other is new, starting clean."""
    return sess.get("kind") == "hub" or sess["name"] in (st.get("system") or [])
