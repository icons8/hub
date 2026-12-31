"""The offers of a direction and of a specialist in hubd (core/teach.py is the fold): the look at the folder of a case, the
name of a direction just made, the look whether what was promised is written down, and an offer that has stood for a day."""
import glob
import os
import subprocess

from core import reducer, teach
from hosts import worktree


def fit(folder, state_dir, hub_cwd):
    """A project's folder: git with a commit; not the hub's own, and not a repository of the whole home folder (a
    person's settings kept in git: every folder of theirs would be that one project)."""
    try:
        if worktree.folder(folder)[0] != "ok" or worktree.hub_folder(folder, state_dir, hub_cwd):
            return False
        return not worktree.same(worktree.top_of(folder) or "", os.path.expanduser("~"))
    except (OSError, subprocess.SubprocessError, ValueError):   # git did not answer: another result will come
        return False


def make(hub, offer):
    """The direction is led (task.backlog is folded): the folder's name for its session, then the word that it is made. A
    working one takes the name when its turn ends (reducer: rename_to)."""
    name = offer.get("name")
    working = (hub.state["sessions"].get(offer["session"]) or {}).get("state") in teach.WORKING
    said = lambda: hub.record("teach.made", (teach.record(hub.state).get("offer") or offer)["session"], {"id": offer["id"], "channel": "core"})   # noqa: E731
    if working:
        said()
    st = hub.state
    taken = (st["sessions"].get(name) or {}).get("state", "removed") != "removed" or name in (st.get("runs") or {})
    if name and not taken:   # else, or refused (work in the background): it keeps its own
        hub.record("session.renamed", offer["session"], {"to": name, "channel": "web", "owner": True})
    if not working:
        said()


def _own_file(hub, w):
    """Has the CLAUDE.md of a new specialist changed since it took the request. A template until then, put there before that (hosts:
    agent_file), so its being there says nothing; how it was written - by which tool, in which words - does not matter."""
    took = (hub.state["messages"].get(w["message"]) or {}).get("delivered_at")
    sess = hub.state["sessions"].get(w["session"]) or {}
    try:
        return took is not None and os.path.getmtime(os.path.join(hub.state_dir, "agents", str(reducer.profile_of(sess)), "CLAUDE.md")) > took
    except OSError:
        return False


def written(hub, w):
    """Is anything there of what the session was asked to write down; None - it cannot be looked at now."""
    if w["kind"] == "specialist":
        return _own_file(hub, w)
    from modules.directions import direction
    try:   # by the settings hubd holds: a hub.json broken meanwhile is no reason to fall
        path = direction.path_of(w["slug"], direction.root(getattr(hub, "config", None), hub.state_dir))
    except (OSError, ValueError):
        return None
    return any(glob.glob(os.path.join(glob.escape(path), "backlog", part, "*.md")) for part in ("tasks", "docs", "decisions"))


def tick(hub):
    """A step of hubd's tick. A case is looked at once: the next result is another one."""
    st, now = hub.state, hub.clock()
    offer, old, w = teach.record(st).get("offer"), teach.expired(st, now), teach.to_check(st)
    if offer and offer["state"] == "making":
        return make(hub, offer)
    there = written(hub, w) if w else None
    if there is not None:
        hub.record("teach.written", w["session"], {"message": w["message"], "ok": there, "channel": "core"})
        return
    if old:
        hub.record("teach.expired", old["session"], {"id": old["id"], "channel": "core"})
        return
    case = teach.due(st, now)
    if not case or hub.__dict__.get("teach_looked") == case["seq"]:
        return
    hub.teach_looked = case.pop("seq")
    if fit(case["folder"], hub.state_dir, (st["sessions"].get(reducer._hub(st) or "") or {}).get("cwd")):
        hub.record("teach.offered", case["session"], {**case, "channel": "core"})
