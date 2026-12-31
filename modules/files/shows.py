"""What "Files" shows of a file, and what it only offers to download: for whoever leads to it (the files library's tiles),
so that a link is given exactly where something will be seen. By the server's own limits (server.py), the same way its page
goes (static/files.js): an html file is a page (/render), a picture, a video, a sound and a pdf are the browser's (/raw),
anything else is a text it reads (Files.read)."""
import codecs
import os

from core import library

HEAD = 64 << 10   # bytes read to tell a text from an archive


def shows(path):
    """Whether a person sees the file at this path; whether this client may open it is asked apart (Files.locate,
    sentcopy.locate). A link is the file it leads to: "Files" opens it by that name."""
    from modules.files import server   # not at the top: the page loads this file at its start, the server at the first need
    try:
        path = os.path.realpath(path)
        size = os.path.getsize(path)
        if path.lower().endswith((".html", ".htm")):   # files.js HTML: whatever is in it, the browser draws it
            return size <= server.MAX_RENDER
        if server.kind_of(path) == "pdf" or library.kind_of(path) in ("image", "media"):   # not a .psd: no browser draws it
            return True
        if size > server.MAX_READ:
            return False
        with open(path, "rb") as f:
            head = f.read(HEAD)
        codecs.getincrementaldecoder("utf-8")().decode(head)   # a letter cut at the end of the head is no error
    except (OSError, ValueError):
        return False
    return b"\0" not in head
