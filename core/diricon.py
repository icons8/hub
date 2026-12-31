"""The icon of a direction's tile without a person (hub.json directions.auto_icon, off by default: a word goes to Icons8 with
nobody typing it). The session that leads the direction knows what it is about: it names a thing, the `hub` command finds the
Forma Regular icon of that word (modules/directions/icon.py; the core never goes to the network) and session.iconed carries it.

- Whose the picture is, the core says, not the event: own_picture.by — `owner` (the page, their terminal) or `auto` (a
  session). One with no `by` is of an earlier hub and is a person's: only a person could pick then.
- What a person picked is replaced by a person only. An emoji they gave counts when the tile draws it (its Forma icon, or a
  sign that is no emoji); one the tile shows as a compass does not, and it stays as it is for Classic and Telegram.
- A lead whose tile has no icon is asked with the next message it gets anyway (note, from reducer._pump): nobody is woken,
  no message is made for it, ASKS times at most.
- "Pick automatically" of the picker (a person's `picture: null`) gives the choice up: the picture stays until the lead names
  another, and the asking starts anew.
- The look goes with the direction (handed, born): what its tile shows, and a request to pick anew. Of two sessions that led it
  the one a person decided on last counts (icon_at, the seq of it), and one that leads it before one that did. With nobody
  leading it the look is in st["dir_looks"] by the direction's name (left).
- With the setting off all this is as in a hub without it (v1.22.0): the event names the whole look, the picture is a session's
  own and goes nowhere, no `by`, no other key. What was named while it was on stays as it is; only a direction that already
  waits with an icon still gives it to its session."""
import copy
import re

from core import layout
from core.coretext import T
from core.guards import from_owner

KEY = "dir_auto_icon"   # owner.settings, st["owner"]: only while true
ASKS = 3
# Extended_Pictographic and Regional_Indicator of Unicode 17, which Python's unicodedata does not have: the same class as in the
# regular expression of faces.js isEmoji (tests/clean/emoji-signs.json is read by the tests of both sides)
_EMOJI = re.compile("[" + "".join("-".join(f"\\U{int(end, 16):08x}" for end in span.split("-")) for span in (
    "a9 ae 203c 2049 2122 2139 2194-2199 21a9-21aa 231a-231b 2328 23cf 23e9-23f3 23f8-23fa 24c2 25aa-25ab 25b6 25c0 "
    "25fb-25fe 2600-2604 260e 2611 2614-2615 2618 261d 2620 2622-2623 2626 262a 262e-262f 2638-263a 2640 2642 "
    "2648-2653 265f-2660 2663 2665-2666 2668 267b 267e-267f 2692-2697 2699 269b-269c 26a0-26a1 26a7 26aa-26ab "
    "26b0-26b1 26bd-26be 26c4-26c5 26c8 26ce-26cf 26d1 26d3-26d4 26e9-26ea 26f0-26f5 26f7-26fa 26fd 2702 2705 "
    "2708-270d 270f 2712 2714 2716 271d 2721 2728 2733-2734 2744 2747 274c 274e 2753-2755 2757 2763-2764 2795-2797 "
    "27a1 27b0 27bf 2934-2935 2b05-2b07 2b1b-2b1c 2b50 2b55 3030 303d 3297 3299 1f004 1f02c-1f02f 1f094-1f09f "
    "1f0af-1f0b0 1f0c0 1f0cf-1f0d0 1f0f6-1f0ff 1f170-1f171 1f17e-1f17f 1f18e 1f191-1f19a 1f1ae-1f1ff 1f201-1f20f "
    "1f21a 1f22f 1f232-1f23a 1f23c-1f23f 1f249-1f25f 1f266-1f321 1f324-1f393 1f396-1f397 1f399-1f39b 1f39e-1f3f0 "
    "1f3f3-1f3f5 1f3f7-1f3fa 1f400-1f4fd 1f4ff-1f53d 1f549-1f54e 1f550-1f567 1f56f-1f570 1f573-1f57a 1f587 "
    "1f58a-1f58d 1f590 1f595-1f596 1f5a4-1f5a5 1f5a8 1f5b1-1f5b2 1f5bc 1f5c2-1f5c4 1f5d1-1f5d3 1f5dc-1f5de 1f5e1 "
    "1f5e3 1f5e8 1f5ef 1f5f3 1f5fa-1f64f 1f680-1f6c5 1f6cb-1f6d2 1f6d5-1f6e5 1f6e9 1f6eb-1f6f0 1f6f3-1f6ff "
    "1f7da-1f7ff 1f80c-1f80f 1f848-1f84f 1f85a-1f85f 1f888-1f88f 1f8ae-1f8af 1f8bc-1f8bf 1f8c2-1f8cf 1f8d9-1f8ff "
    "1f90c-1f93a 1f93c-1f945 1f947-1f9ff 1fa58-1fa5f 1fa6e-1faff 1fc00-1fffd"
).split()) + "]+")
_KEYCAP = re.compile("[#*0-9]\ufe0f?\u20e3")
_MARKS = re.compile("[\ufe0e\ufe0f\u200d\u20e3\U0001f3fb-\U0001f3ff\U000e0020-\U000e007f]")
# the emoji Clean draws as a Forma icon (static/clean/faces.js TILES and GLYPHS, without U+FE0F; a test compares them)
PAIRED = frozenset("🔍 🔎 📊 📈 🎨 🖌 ⚙ 🛠 🔧 🔑 📁 📂 🔗 ⭐ 🌟 👤 🔊 🎧 🌐 🧩 📋 ❓ ⚠ ℹ 🎤 🗑 🌙 😴 ⌨ 🎥 ✅ ⏰ 🔔 ⛔".split())
HOW = T("core.reducer.dir_icon_how", "`hub session icon {name} --picture \"<word>\"` — an English word or two for a thing that "
        "stands for what the direction is about, one that can be drawn (\"lighthouse\", \"paint roller\"); a second and a third "
        "choice go after commas. The words go to Icons8: no names of projects, companies or people in them. Run it once, along "
        "with your work; no need to speak of it in the result.")
ASK = T("core.reducer.dir_icon_ask", "(The core: the direction you lead has no icon in the session list yet. Name one: {how})")
ASK_AGAIN = T("core.reducer.dir_icon_again", "(The core: the owner asks for another icon for the direction you lead. Name one: {how})")
OFF = T("core.reducer.dir_icon_off", "icons are not picked automatically here (hub.json directions.auto_icon)")
PICKED = T("core.reducer.dir_icon_picked", "a person picked this icon: only a person changes it. Leave it as it is")
NOT_LEAD = T("core.reducer.dir_icon_not_lead", "a session names the icon of the direction it leads, and only the icon")


def setting(cfg, own, want):
    """hub.json → the owner.settings the daemon writes: the key only if set, or set before (as fyifree.setting)."""
    section = cfg.get("directions")
    value = isinstance(section, dict) and section.get("auto_icon") is True
    if value or own.get(KEY):
        want[KEY] = value
    return value


def features(cfg):
    """The snapshot's `features` of the page: the picker's "Pick automatically" asks the lead."""
    return ["auto_icon"] if setting(cfg, {}, {}) else []


def on(st):
    return bool((st.get("owner") or {}).get(KEY))


def leads(sess):
    """Is it drawn as a direction's tile: it leads one and is no specialist (those keep their heads) nor the hub."""
    return bool(sess.get("backlog")) and _tile(sess)


def is_emoji(icon):
    """faces.js isEmoji: a keycap, or nothing but emoji and flags once the selectors, joiners and skin tones are out."""
    return bool(_KEYCAP.fullmatch(icon) or _EMOJI.fullmatch(_MARKS.sub("", icon)))


def drawn(icon):
    """Does the tile draw this own icon (faces.js tileOf, isEmoji): an emoji without a Forma icon is a compass there."""
    return bool(icon) and (icon.replace("\ufe0f", "") in PAIRED or not is_emoji(icon))


def _tile(x):
    return x.get("role") != "agent" and x.get("kind") != "hub"


def _wanted(x):
    return bool((x.get("icon_ask") or {}).get("want"))


def _by_hand(sess):
    """A person chose what the tile shows, and has not given the choice up ("Pick automatically")."""
    pic = sess.get("own_picture")
    if pic:
        return pic.get("by") != "auto"
    return not _wanted(sess) and drawn(sess.get("own_icon"))


def _waiting(st, name):
    """The direction with no session yet (task.backlog): its entry, where the picture waits."""
    entry = (st.get("pending_backlogs") or {}).get(name)
    return entry if isinstance(entry, dict) else None


def refusal(st, name, data):
    """Why the sender may not name a picture for the direction of session `name`, or None. The command asks the same before
    it goes to the network."""
    sess = _alive(st, name)
    if not sess:
        if _waiting(st, name) is None:
            return "unknown session"
        if why := layout.who_may(st, data):
            return why
    if from_owner(st, data) is None:
        return None if sess or on(st) else OFF   # only with the setting on an icon waits for a session
    if sess and not _names_its_own(st, sess, data):
        return NOT_LEAD
    if not on(st):
        return OFF
    return PICKED if _by_hand(sess or _waiting(st, name)) else None


def _alive(st, name):
    sess = st["sessions"].get(name)
    return sess if sess and sess["state"] != "removed" else None


def _names_its_own(st, sess, data):
    return leads(sess) and data.get("channel") == "session" and (data.get("sender") == sess["name"] or not layout.who_may(st, data))


def iconed(st, name, data, seq):
    """session.iconed: None, or why not."""
    sess = _alive(st, name)
    if not sess:
        return _named(st, name, data, None, seq) if on(st) else "unknown session"
    if not on(st):
        why = layout.who_may(st, data) or layout.set_icon(sess, data)
        if not why:
            sess.pop("icon_ask", None)   # asked for while the setting was on: answered now
            if (sess.get("icon_at") or st.get("dir_looks")) and from_owner(st, data) is None:
                sess["icon_at"] = seq   # the setting was on before: of what was decided on then and now the last one counts
        return why
    return _named(st, name, data, sess, seq) if "picture" in data and from_owner(st, data) else _look(st, sess, data, seq)


def _named(st, name, data, sess, seq):
    """A picture alone: a session's, or for a direction whose session (sess) is not there yet."""
    pic, person = layout.picture(data.get("picture")), from_owner(st, data) is None
    why = refusal(st, name, data) or (None if pic and "icon" not in data else "not a picture of an icon")
    if not why:
        to = sess or _waiting(st, name)
        to["own_picture"] = {**pic, "by": "owner" if person else "auto"}
        to.pop("icon_ask", None)
        if person:
            to["icon_at"] = seq
    return why


def _look(st, sess, data, seq):
    """The whole look (layout.set_icon): a person's event, or an emoji from the hub."""
    person = from_owner(st, data) is None
    given_up = person and _given_up(st, sess, data)
    was = sess.get("own_picture")
    kept = given_up or not person and _kept(sess)
    why = layout.who_may(st, data) or layout.set_icon(sess, {**data, "picture": was} if kept else data)
    if why:
        return why
    if not kept:
        sess.pop("icon_ask", None)
    elif was:
        sess["own_picture"] = was   # with its `by`
    if person:
        _decide(sess, seq, given_up)
    return None


def _decide(sess, seq, given_up):
    sess["icon_at"] = seq
    if sess.get("own_picture"):
        sess["own_picture"]["by"] = "auto" if given_up else "owner"
    if given_up:
        sess["icon_ask"] = {"n": 0, "want": True}


def _given_up(st, sess, data):
    """"Pick automatically" of the picker, for a direction whose lead can be asked."""
    return "picture" in data and data["picture"] is None and leads(sess)


def _kept(sess):
    """An emoji from the hub leaves the picture a person picked, and what a person asked for with the button."""
    return _wanted(sess) or bool(sess.get("own_picture")) and _by_hand(sess)


def handed(st, slug, also, target):
    """task.backlog: the direction is given to session `target`, or waits for one (None). Its look goes along; also — the
    former names of the direction (hub direction rename): a session leads it under the one it took it by. Returns the look
    for an entry that waits."""
    waiting = st.get("pending_backlogs") or {}
    keys = [k for k, v in waiting.items() if (v.get("slug") if isinstance(v, dict) else k) == slug]
    names = {slug, *(n for n in (also if isinstance(also, list) else []) if isinstance(n, str))}
    src = _decided(st, names) if on(st) else {}
    for k in keys:   # the direction was waiting for another name; now it is clear whose it is
        del waiting[k]
    if not target:
        return _look_of(src)
    if on(st) and src is not target:
        _take(st, target, names, _look_of(src))
    elif not on(st) and target.get("backlog") != slug:
        target.pop("icon_ask", None)   # asked for while the setting was on, about another direction
    return {}


def _decided(st, names):
    """Whose look is the direction's now: a session that leads it or an entry that waits, else one that led it."""
    led = [s for s in st["sessions"].values() if s.get("backlog") in names]
    now = [v for v in (st.get("pending_backlogs") or {}).values() if isinstance(v, dict) and v.get("slug") in names]
    now += [s for s in led if s["state"] != "removed"]
    before = [s for s in led if s["state"] == "removed"] + closed(st, names)
    # reversed: of equals the later one
    return max(reversed(now or before), key=lambda x: (_at(x), _by_hand(x), bool(x.get("own_picture"))), default={})


def _at(x):
    return x.get("icon_at") or 0


def closed(st, names):
    """The looks kept for a direction nobody leads, taken out: it is given to somebody, or archived."""
    looks = st.get("dir_looks") or {}
    return [looks.pop(n) for n in names if n in looks]


def left(st, was):
    """A session (or an entry that waited) leads its direction no more: the look is kept for the next lead, unless a person
    decided later on the one kept already (it had two leads)."""
    slug = isinstance(was, dict) and (was.pop("backlog", None) or was.get("slug"))
    look = _look_of(was) if slug and on(st) else {}
    if look and _at(look) >= _at((st.get("dir_looks") or {}).get(slug) or {}):
        st.setdefault("dir_looks", {})[slug] = look


def returned(st, sess, old, slug):
    """A session brought back leads its direction again (session.requested): with what a person decided on meanwhile."""
    sess["backlog"] = slug
    for look in closed(st, [slug]) if on(st) else ():
        if _at(look) > _at(old) or _at(look) == _at(old) and not _by_hand(old):
            _put(sess, _fit(sess, look))


def _look_of(src):
    """What goes with the direction: what the tile shows (the picture, else an emoji or a sign it draws), a request to pick
    anew, and when a person decided on it."""
    look = {k: src[k] for k in ("own_picture", "icon_at") if src.get(k)}
    if not src.get("own_picture") and _tile(src) and drawn(src.get("own_icon")):
        look["own_icon"] = src["own_icon"]
    if _wanted(src):
        look["icon_ask"] = {"n": 0, "want": True}
    return copy.deepcopy(look)


def _take(st, sess, names, look):
    """What a session named or was asked for another direction is not of this one; what a person picked for it stays (_yields)."""
    look, led = _fit(sess, look), sess.get("backlog")
    moved = led not in names
    if moved:
        left(st, dict(sess))
    if _by_hand(sess) and not (moved and _yields(st, sess, look)):
        return
    if moved:
        for k in ("own_picture", "icon_ask", "icon_at"):
            sess.pop(k, None)
    _put(sess, look)


def _yields(st, sess, look):
    """A person decided on this direction later than on the session, and nothing is lost: an emoji stays under a picture, and the
    picture of a direction it led before is kept for that one (left). "Pick automatically" covers only an emoji nobody is
    known to have picked by hand (an executor is born with its raiser's)."""
    pic = sess.get("own_picture")
    if _wanted(look):
        return not pic and not _at(sess)
    return _by_hand(look) and _at(look) > _at(sess) and (
        not pic or bool(sess.get("backlog")) or any(x.get("own_picture") == pic for x in (st.get("dir_looks") or {}).values()))


def _fit(sess, look):
    """An emoji of the session's own stays, and a specialist gets none: it is its head."""
    return {k: v for k, v in look.items() if k != "own_icon" or not sess.get("own_icon") and _tile(sess)}


def _put(sess, look):
    if look.keys() - {"icon_at"}:
        for k in ("icon_ask", "icon_at", *(["own_picture"] if "own_icon" in look else [])):
            sess.pop(k, None)
        sess.update(look)


def born(st, sess, old, back):
    """session.requested, a new record over `old` (back: its conversation is brought back, and what `old` had is copied onto
    the record after this): the direction that waited for the session is its, with the icon named meanwhile."""
    waiting = st.get("pending_backlogs") or {}
    waited = waiting.pop(sess["name"], None)
    if waited is None:
        if not back:
            left(st, old)
        return
    if not isinstance(waited, dict):   # old journals: the name is the direction
        sess["backlog"] = sess["name"]
        return
    sess["backlog"] = waited["slug"]
    if old.get("backlog") != waited["slug"]:
        _left_for_another(st, old, waited)
    elif on(st) and not _look_of(waited):   # given while the setting was off: the entry took nothing along (handed)
        waited = {**waited, **_look_of(old)}
    if not back:
        _put(sess, _fit(sess, _look_of(waited)))
    elif not _by_hand(old) or _by_hand(waited) and _at(waited) >= _at(old):
        _put(old, _fit(old, _look_of(waited)))


def _left_for_another(st, old, waited):
    """The record of a removed session whose name leads another direction now: its icon is of the one it led. The same look in
    the entry: it is that direction, renamed."""
    if on(st) and old.get("backlog") and _look_of(waited) != _look_of(old):
        left(st, old)
        for k in ("own_picture", "icon_ask", *(["icon_at"] if old.get("own_picture") else [])):
            old.pop(k, None)


def note(st, sess, msg):
    """reducer._pump, for the message about to be typed: a lead with no icon is asked with it. A message typed again keeps
    its line; one of another session's (it moved) or a command goes without."""
    if not on(st) or not leads(sess) or msg.get("command") or (msg.get("icon_ask") or {}).get("to") == sess["name"]:
        return
    ask = sess.get("icon_ask") or {}
    if ask.get("n", 0) >= ASKS or not ask.get("want") and (sess.get("own_picture") or drawn(sess.get("own_icon"))):
        return
    sess["icon_ask"] = {**ask, "n": ask.get("n", 0) + 1}
    line = ASK_AGAIN if ask.get("want") else ASK
    # a tail of the typed input, plain: only the session's model reads it (as reducer._stale_tail)
    msg["icon_ask"] = {"to": sess["name"], "text": "\n\n" + str(line.format(how=HOW.format(name=sess["name"])))}


def text(msg):
    asked = msg.get("icon_ask")
    return asked["text"] if isinstance(asked, dict) and asked.get("to") == msg["session"] else ""
