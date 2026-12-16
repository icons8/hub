"""The address of a page plugin's files with their version in it: /ext/<name>/~<tag>/<file>.

Safari keeps a plugin's module from its cache even after a reload, whatever Cache-Control says, so a plugin updated in
place (a new commit, a local edit) kept running its old code there. The tag is taken from the files of the plugin folder
(their names, sizes and change times): any change gives a new address, the browser fetches it anew, and the plugin's own
relative imports (./x.js) resolve under the same tag. The server takes the tag off (strip) and serves the file as before;
the plain /ext/<name>/<file> keeps working for clients that build it themselves."""

import hashlib
import os
import re
import time

SKIP = {".git", "__pycache__", "node_modules", ".claude"}
MAX_FILES = 3000    # a folder with more files is tagged by the first ones: enough for the code a page loads
TTL = 2.0           # the snapshot is built often: a folder is walked at most once in this many seconds
TAG = re.compile(r"~[0-9a-f]{12}/")

_seen = {}          # folder -> (when, tag)


def tag(path):
    """The tag of a plugin folder: 12 hex characters, the same while its files do not change."""
    now = time.monotonic()
    hit = _seen.get(path)
    if hit and now - hit[0] < TTL:
        return hit[1]
    h, n = hashlib.sha256(), 0
    for root, dirs, files in os.walk(path):
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        for f in sorted(files):
            try:
                st = os.stat(os.path.join(root, f))
            except OSError:
                continue
            h.update(f"{os.path.relpath(os.path.join(root, f), path)}\0{st.st_size}\0{st.st_mtime_ns}\n".encode())
            n += 1
            if n >= MAX_FILES:
                break
        if n >= MAX_FILES:
            break
    out = h.hexdigest()[:12]
    _seen[path] = (now, out)
    return out


def base(name, path):
    """The folder address the page loads a plugin from."""
    return f"/ext/{name}/~{tag(path)}/"


def strip(rel):
    """A file path under /ext/<name>/ without the tag in front of it, if there is one."""
    return rel[TAG.match(rel).end():] if TAG.match(rel) else rel
