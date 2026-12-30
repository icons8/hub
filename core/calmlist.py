"""The session list of a hub born with the new first run, while there is next to nothing in it.

A person who has just installed the hub saw buttons to group and filter rows, with nothing of their own to arrange. So on
such a hub (st["first_run"], core/firstrun.py) the page shows no buttons that arrange rows (`calm_list`) until there is a
second row of the owner's own. The matters of "Continue where you left off" (core/resume.py) are one answer of theirs: none
of them counts.

Hub Developer and Agent Developer stand in the list from the start and do not count: the person did not make them. Every
other hub has no such field: its list stays as it was."""
from core import dev, i18n
from modules.agent_dev import agent


def _system(st, name):
    return name in (st.get("system") or ())


def row(st, sess):
    """What the snapshot's row of a system agent says of it: {"about": …} in the hub's language, or {}. The core makes these
    agents at its first start, before a page has told the language, so the record holds the English text; one's own stays."""
    about = sess.get("about")
    if not about or not _system(st, sess["name"]):
        return {}
    key = next((k for k in (dev.ABOUT, dev.APP_ABOUT, agent.ABOUT) if about == i18n.tr(i18n.SOURCE, k)), None)
    return {"about": i18n.t(key)} if key else {}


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
