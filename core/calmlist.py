"""The session list of a hub born with the new first run, while there is next to nothing in it.

A person who has just installed the hub saw a list of three rows they had not made, with buttons to group and filter them.
So on such a hub (st["first_run"], core/firstrun.py):

- Hub Developer and Agent Developer have no row until the owner's words gave them work (`tucked` in the snapshot). They are
  there: a search, a link and a question of theirs show them (static/js/calmlist.js).
- until there is a second row of the owner's own, the page shows no buttons that arrange rows (`calm_list`). The matters
  of "Continue where you left off" (core/resume.py) are one answer of theirs: none of them counts.

Every other hub has neither field: its list stays as it was."""
from core import liaison


def _system(st, name):
    return name in (st.get("system") or ())


def on_turn(st, sess, root):
    """A turn began, `root`: the owner's message its chain started from, or None. Returns root (reducer writes it down)."""
    if root and st.get("first_run") and _system(st, sess["name"]):
        sess["worked"] = True
    return root


def row(st, sess):
    """The field of a snapshot's row: {"tucked": True} or {}. The liaison comes only when the owner turned the bus on."""
    hidden = st.get("first_run") and _system(st, sess["name"]) and not sess.get("worked") and not liaison.is_liaison(st, sess["name"])
    return {"tucked": True} if hidden else {}


def view(st):
    """{"calm_list": True} while the owner made fewer than two sessions here (one taken back before it started is none)."""
    if not st.get("first_run"):
        return {}
    made = 0
    for name, s in st["sessions"].items():
        if s.get("kind") != "hub" and not s.get("deal") and not _system(st, name) and (s["state"] != "removed" or s.get("ever_started")):
            made += 1
            if made > 1:
                return {}
    return {"calm_list": True}
