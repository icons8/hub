"""The folder the core's own short model calls work in (`claude -p`, Codex's app-server outside a session): empty, private
and always the same one.

Claude Code lists the files of its folder when it starts, whatever its tools and settings (`rg --files --hidden`): a call
from the machine's temp folder read all that has piled up there — tens of thousands of entries, several seconds of
processor time for one short answer. A folder of the hub's own holds nothing to list, and nobody else can put a CLAUDE.md
or an .mcp.json there.
"""
import os
import tempfile

# in the state folder's cache/: a move of the hub to another machine leaves it out (core/hubexport.NOT_NEEDED)
PLACE = ("cache", "model-cwd")


def in_repo(path):
    """A `.git` in the folder or above it: Claude Code would take that repository for its project and list it whole."""
    while True:
        if os.path.lexists(os.path.join(path, ".git")):
            return True
        up = os.path.dirname(path)
        if up == path:
            return False
        path = up


def folder(state_dir=None):
    """The empty folder, made when it is not there. The temp folder, as before it, when there is no state folder, it cannot
    be made or read, or the state folder lies in a repository: a call is never lost over its folder."""
    from core import runtime
    import platforms
    state_dir = state_dir or runtime.state_dir()
    if not state_dir:
        return tempfile.gettempdir()
    path = os.path.join(os.path.realpath(state_dir), *PLACE)
    try:
        platforms.current.makedirs_private(path)
        if os.access(path, os.R_OK | os.X_OK) and not in_repo(path):
            return path
    except (OSError, ValueError):
        pass
    return tempfile.gettempdir()
