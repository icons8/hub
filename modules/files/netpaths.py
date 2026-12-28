"""Which paths of an address or a text "Files", the page and Telegram take, told by the text of the path.

A module of its own, not a part of paths.py: a process that started before an update holds the earlier paths.py and loads
the new code of its neighbours lazily (tests/test_mixed_versions.py)."""
import os
from urllib.parse import parse_qs

from modules.files import paths


def remote(path):
    """A network path (Windows), told by its text: as written and as the lookup makes it ("/./x" is "/x")."""
    if os.sep != "\\":
        return False
    path = os.path.expanduser(path)
    return any(p.replace("/", "\\").startswith(("\\\\", "\\??\\")) for p in (path, os.path.normpath(path)))


def leaves(rel):
    """rel is no inner path: it is absolute or names a disk."""
    return os.path.isabs(rel) or bool(os.path.splitdrive(rel)[0])


def inner(rel):
    """rel, or "" (the folder itself) when joined onto a folder it would leave it."""
    return "" if leaves(rel) else rel


def reachable(path, roots):
    """False for a network path outside every root that is itself on the network (compared as text). roots() ->
    {name: base}, called only for a network path."""
    if not remote(path):
        return True

    def plain(p):
        return os.path.normcase(os.path.normpath(os.path.expanduser(p)))
    shared = {name: plain(base) for name, base in roots().items() if remote(base)}
    return bool(paths.deepest(plain(path), shared, {}))


def kept(path, roots):
    """path, or "" for none and for one that is not reachable."""
    return path if path and reachable(path, roots) else ""


def query(raw, roots):
    """The query of a GET as {name: first value}; a network path that is not reachable is dropped."""
    q = {k: v[0] for k, v in parse_qs(raw).items()}
    return {k: v for k, v in q.items() if reachable(v, roots)}
