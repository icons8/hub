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
  another, and the asking starts anew. With the setting off it takes the picture off."""
from core import layout
from core.coretext import T
from core.guards import from_owner

KEY = "dir_auto_icon"   # owner.settings, st["owner"]: only while true
ASKS = 3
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
    return bool(sess.get("backlog")) and sess.get("role") != "agent" and sess.get("kind") != "hub"


def drawn(icon):
    """Does the tile draw this own icon (faces.js tileOf, isEmoji): an emoji without a Forma icon is a compass there."""
    icon = (icon or "").replace("\ufe0f", "")
    return bool(icon) and (icon in PAIRED or not any(
        ord(c) >= 0x1F000 or 0x2600 <= ord(c) <= 0x27BF or 0x2B00 <= ord(c) <= 0x2BFF or 0x2300 <= ord(c) <= 0x23FF for c in icon))


def _by_hand(sess):
    """A person chose what the tile shows, and has not given the choice up ("Pick automatically")."""
    pic = sess.get("own_picture")
    if pic:
        return pic.get("by") != "auto"
    return not (sess.get("icon_ask") or {}).get("want") and drawn(sess.get("own_icon"))


def _waiting(st, name):
    """The direction with no session yet (task.backlog): its entry, where the picture waits."""
    entry = (st.get("pending_backlogs") or {}).get(name)
    return entry if isinstance(entry, dict) else None


def refusal(st, name, data):
    """Why the sender may not name a picture for the direction of session `name`, or None. The command asks the same before
    it goes to the network."""
    sess = st["sessions"].get(name)
    if not sess or sess["state"] == "removed":
        sess = None
        if _waiting(st, name) is None:
            return "unknown session"
        if why := layout.who_may(st, data):
            return why
    if from_owner(st, data) is None:
        return None
    if sess and (not leads(sess) or data.get("sender") != name and layout.who_may(st, data) or data.get("channel") != "session"):
        return NOT_LEAD
    if not on(st):
        return OFF
    return PICKED if _by_hand(sess or _waiting(st, name)) else None


def iconed(st, name, data):
    """session.iconed: None, or why not."""
    sess = st["sessions"].get(name)
    if not sess or sess["state"] == "removed":
        return _named(st, name, data, None)
    return _named(st, name, data, sess) if "picture" in data and from_owner(st, data) else _look(st, sess, data)


def _named(st, name, data, sess):
    """A picture alone: a session's, or for a direction whose session (sess) is not there yet."""
    pic = layout.picture(data.get("picture"))
    why = refusal(st, name, data) or (None if pic and "icon" not in data else "not a picture of an icon")
    if not why:
        (sess or _waiting(st, name))["own_picture"] = {**pic, "by": "auto" if from_owner(st, data) else "owner"}
        if sess:
            sess.pop("icon_ask", None)
    return why


def _look(st, sess, data):
    """The whole look (layout.set_icon): a person's event, or an emoji from the hub."""
    person = from_owner(st, data) is None
    given_up = person and _given_up(st, sess, data)
    was = sess.get("own_picture") or {}
    kept = given_up or not person and _kept(sess)
    why = layout.who_may(st, data) or layout.set_icon(sess, {**data, "picture": was or None} if kept else data)
    if why:
        return why
    if sess.get("own_picture"):
        sess["own_picture"]["by"] = "auto" if given_up else kept and was.get("by") or "owner"
    if given_up:
        sess["icon_ask"] = {"n": 0, "want": True}
    elif not kept:
        sess.pop("icon_ask", None)
    return None


def _given_up(st, sess, data):
    """"Pick automatically" of the picker, for a direction whose lead can be asked."""
    return "picture" in data and data["picture"] is None and on(st) and leads(sess)


def _kept(sess):
    """An emoji from the hub leaves the picture a person picked, and what a person asked for with the button."""
    return bool((sess.get("icon_ask") or {}).get("want")) or bool(sess.get("own_picture")) and _by_hand(sess)


def handed(st, slug, target):
    """task.backlog: the direction is given to session `target`, or waits for one (None). Its icon goes along, from the entry
    where it waited (taken out: now it is clear whose the direction is) or from a session that leads it already. What a
    person picked for the target stays. Returns the look for an entry that waits."""
    had = _taken_out(st.get("pending_backlogs") or {}, slug)
    had += [s for s in st["sessions"].values() if s.get("backlog") == slug and s is not target]
    pics = sorted((x["own_picture"] for x in had if x.get("own_picture")), key=lambda p: p.get("by") == "auto")   # a person's first
    if target:
        _take(target, slug, pics)
    return {"own_picture": dict(pics[0])} if pics else {}


def _taken_out(waiting, slug):
    keys = [k for k, v in waiting.items() if (v.get("slug") if isinstance(v, dict) else k) == slug]
    return [v for v in (waiting.pop(k) for k in keys) if isinstance(v, dict)]


def _take(sess, slug, pics):
    """A lead named again keeps its icon; what a session named or was asked for another direction is not of this one."""
    if _by_hand(sess):
        return
    if sess.get("backlog") != slug:
        sess.pop("own_picture", None)
        sess.pop("icon_ask", None)
    if pics and not sess.get("own_picture"):
        sess["own_picture"] = dict(pics[0])
        sess.pop("icon_ask", None)


def born(sess, waited, before):
    """The session a direction waited for is there: the direction is its, with the picture named before it."""
    old = not isinstance(waited, dict)   # old journals: the name is the direction
    sess["backlog"] = sess["name"] if old else waited["slug"]
    if not old and waited.get("own_picture"):
        sess["own_picture"] = waited["own_picture"]
        before.pop("own_picture", None)   # of the removed session it was: brought back, it takes the look of its direction now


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
