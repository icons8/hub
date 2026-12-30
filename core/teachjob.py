"""The offers of a direction and of a specialist in hubd (core/teach.py is the fold): the look at the folder of a case, and
an offer that has stood for a day."""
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


def tick(hub):
    """A step of hubd's tick. A case is looked at once: the next result is another one."""
    st, now = hub.state, hub.clock()
    old = teach.expired(st, now)
    if old:
        hub.record("teach.expired", old["session"], {"id": old["id"], "channel": "core"})
        return
    case = teach.due(st, now)
    if not case or hub.__dict__.get("teach_looked") == case["seq"]:
        return
    hub.teach_looked = case.pop("seq")
    if fit(case["folder"], hub.state_dir, (st["sessions"].get(reducer._hub(st) or "") or {}).get("cwd")):
        hub.record("teach.offered", case["session"], {**case, "channel": "core"})
