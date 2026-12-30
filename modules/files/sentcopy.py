"""The kept copy of a file a session sent (hub send-file), shown in "Files" to a client off the machine: the source is gone
or lies outside the project folders, and the attachments folder is no root of "Files".

One file by its own address, "#/sent:copy/<id>/<name>", and only one the page's /api/file already gives as sent: the same
index (core/shown.py) says so for exactly that path. Not a root: it is in no list of folders, lists nothing, and a neighbour
of the copy, another attachment or a link leading elsewhere answers "no file". To read only — writing, comments and
"show in the folder" ask Files.resolve, which does not know this address."""
import os

from core import shown
from modules.files import netpaths
from modules.web import attach

ROOT = "sent:copy"   # files.js COPY


def index(files):
    """What sessions showed, over the whole history; made at the first question (setdefault: two at once keep one)."""
    return files.__dict__.get("_shown") or files.__dict__.setdefault("_shown", shown.Index(files.state_dir))


def spelled(state_dir, path):
    """A file of the attachments as its address here names it — from the state folder of now: what find() asks the index
    by. An event of a state folder moved since has another spelling; whoever offers the link (library.Gate) asks by this
    one too, or it would promise what does not open. None: not a file of the attachments."""
    real = attach.inside(state_dir, path)
    root = attach.root(state_dir)
    return os.path.join(root, os.path.relpath(real, os.path.realpath(root))) if real else None


def find(files, rel):
    """The real path of the sent copy with this path inside the attachments, or None."""
    from modules.files.server import hidden
    parts = str(rel or "").split("/")
    if "\0" in rel or "\\" in rel or netpaths.leaves(rel) or any(p in ("", ".", "..") or hidden(p) for p in parts):
        return None
    asked = os.path.join(attach.root(files.state_dir), *parts)
    if os.path.realpath(asked) != os.path.join(os.path.realpath(attach.root(files.state_dir)), *parts):
        return None   # a link in it: the name asked is not the file that would be read
    return index(files).shown(asked)


def resolve(files, root, rel, local=False):
    """Files.resolve for reading: a file of a root, or a sent copy by its address."""
    return files.resolve(root, rel, local) or (find(files, rel) if root == ROOT and rel else None)


def locate(files, path, local=False):
    """Files.locate for reading: (root, inner path) of a file of a root, or of a sent copy."""
    if not path:
        return None
    hit = files.locate(path, local)
    kept = None if hit else spelled(files.state_dir, path)
    if not kept:
        return hit
    rel = os.path.relpath(kept, attach.root(files.state_dir)).replace(os.sep, "/")
    return (ROOT, rel) if find(files, rel) else None


def opened(files, found, alt, local=False):
    """What /open of a sent file leads to: its source, or the copy (alt) when the source is gone or is not this client's
    to open; alt is only ever a file of the attachments."""
    return locate(files, found, local) or locate(files, attach.inside(files.state_dir, alt) if alt else None, local)
