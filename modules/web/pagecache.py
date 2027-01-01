"""The page's files without a revalidation on every open.

index.html, as the server sends it, names a stylesheet or a script as /static/v/<assets>/<file>?v=<sum>: the sum is of
that file alone, so after an update a browser loads only the files that changed. An import map gives the same address to
both ways a module is imported — the plain /static/js/… (plugins, tests) and the relative "./x.js" of a module already
under /static/v/<assets>/ — so a changed module reaches everyone who imports it and none is loaded twice. What the page's
files name by an address next to their own and no map reaches (the fonts and pictures of a stylesheet, new URL("x.json",
import.meta.url)) stays under the same prefix by itself: <assets> is the content of exactly those files (assets()), which
seldom change; when one does, every address is new.
A file is cached for good (immutable) only when the bytes sent are the bytes its address names; otherwise (an update in the
middle of a load, a version that is not on disk) it goes as before, revalidated. /static/v/<version>/…, the version of the
whole folder, was the prefix of every file before: an earlier copy of the page (the phone app's) still asks for it. The
file on disk, index.html, stays with the plain addresses: a page server started before an update serves it as it is."""
import base64
import hashlib
import html.parser
import json
import os
import posixpath
import re
import threading
import time
from urllib.parse import urlsplit

PREFIX = "/static/v/"
FOREVER = "private, max-age=31536000, immutable"
MIXED = b"\n;globalThis.hubMixedFiles = true;\n"
FRESH = 2.0   # seconds a walk is reused by file requests; the page itself always walks anew
DOTS = re.compile(r"^(/(?:ext|mod)/)(?:\.%2F)+")
OWN = re.compile(r"[?&]v=([0-9a-f]{12})(?:&|$)")
NEXT_TO = {".css": re.compile(rb"""url\(\s*["']?([^"')?#]+)"""),   # what a file names by an address next to its own
           ".js": re.compile(rb"""new URL\(\s*["'`]([^"'`$?#]+)[^)]*?,\s*import\.meta\.url\)""")}
VERSIONED = re.compile(r"/(?:static|vendor)/v/([0-9a-f]{12})/([^?#]+)")

_lock = threading.Lock()
_walks = {}   # static folder -> (when the walk began, version, {relative path: ((size, mtime, ctime, inode), sha1, what it names)})


def plugin_path(target):
    """The path of a request for a plugin's file, still escaped (a ";" stays in the file name). "./" before the plugin's
    name, written exactly ".%2F", any number of times, is the same folder: the page asks so for code whose own address the
    browser remembers as failed (static/js/extretry.js). Nothing else is undone here: the name is compared as it came."""
    return DOTS.sub(r"\1", urlsplit(target).path)


def _names(rel, data):
    """The paths in static/ that the file rel names next to itself; one that ends in "/" is a folder."""
    look = NEXT_TO.get(posixpath.splitext(rel)[1])
    found = {u.decode(errors="replace") for u in look.findall(data)} if look else ()
    return tuple(sorted(posixpath.normpath(posixpath.join(posixpath.dirname(rel), u)) + "/" * u.endswith("/")
                        for u in found if not re.match(r"[a-z]+:|/", u)))


def _read(path, rel):
    """(sha1, what it names next to itself) of a file."""
    with open(path, "rb") as f:
        data = f.read()
    return hashlib.sha1(data).hexdigest(), _names(rel, data)


def assets(sums):
    """(version, the files) of what the page's files name next to themselves."""
    names = {n for entry in sums.values() for n in entry[2]}
    folders = tuple(n for n in names if n.endswith("/"))
    files = sorted(r for r in sums if r in names or r.startswith(folders))
    return hashlib.sha1("".join(f"{r}:{sums[r][1]}\n" for r in files).encode()).hexdigest()[:12], files


def own(sums, rel):
    """The version of one file, or None."""
    return sums[rel][1][:12] if rel in sums else None


def own_asked(path):
    """The file's own version in an address (…?v=<sum>), or None."""
    m = OWN.search(path)
    return m.group(1) if m else None


def walk(static, fresh=None):
    """(version, sums) of the static folder: sums maps a relative path ("js/main.js") to (its size, times and
    inode, the sha1 of its content, what it names next to itself). A file is read again only when the first changed.
    fresh — reuse a walk no older than that many seconds; None — walk now."""
    with _lock:
        got = _walks.get(static)
    if got and fresh is not None and time.time() - got[0] < fresh:
        return got[1], got[2]
    old = got[2] if got else {}
    began = time.time()
    h, sums = hashlib.sha1(), {}
    for base, dirs, files in os.walk(static):
        dirs[:] = sorted(x for x in dirs if not x.startswith(".") and x != "__pycache__")
        for f in sorted(files):
            if f.startswith("."):
                continue   # .DS_Store, editor swap files: not served, must not change the version
            path = os.path.join(base, f)
            rel = os.path.relpath(path, static).replace(os.sep, "/")
            try:
                st = os.stat(path)
                key = (st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino)
                entry = old.get(rel)
                if not entry or entry[0] != key:
                    entry = (key, *_read(path, rel))
            except OSError:
                continue
            sums[rel] = entry
            h.update(f"{rel}:{entry[1]}\n".encode())
    ver = h.hexdigest()[:12] if sums else None
    with _lock:
        # a walk that began before a newer one finished must not overwrite it (it may name the files before an update)
        if static not in _walks or _walks[static][0] <= began:
            _walks[static] = (began, ver, sums)
    return ver, sums


def forget(static):
    """The disk no longer matches the last walk: the next request walks anew."""
    with _lock:
        _walks.pop(static, None)


TAGS = re.compile(r'(<link rel="(?:stylesheet|modulepreload)" href="|<script src=")(/static/[^"?]+)"')
ENTRY = '<script type="module" src="/static/js/main.js"></script>'


def page(html, ver, vendor=None, hints=None, sums=None):
    """index.html with its files at their versions and the import map first in <head>; without a version — as it is.
    ver, sums — of the static folder (walk); ver goes into <meta name="hub-page-v">: js/api.js compares it with the
    snapshot's page_v. The entry module is imported by its plain address, through the map: a browser without import maps
    (Safari before 16.4) then loads every module by the plain addresses, as before — never one module twice, under two
    addresses. vendor — the version of the vendor/ folder, for its scripts. hints — a function of the address prefix
    ("/static/": the versions are put in here) returning the <link> tags that announce the page's module graph
    (preload.py): they replace the preload of the entry alone, and in a page without a version they still go before </head>."""
    tags = hints("/static/") if hints else ""
    if not ver or not sums or ENTRY not in html or "<head>" not in html:
        # an entry of another shape, or a page server of before the sums over this file: plain addresses, rather than one
        # module under two
        return html.replace("</head>", tags + "</head>", 1) if tags else html
    prefix = f"{PREFIX}{assets(sums)[0]}/"
    at = {"/static/" + rel: f"{prefix}{rel}?v={own(sums, rel)}" for rel in sums if rel.endswith((".js", ".css"))}
    imports = {name: to for plain, to in at.items() if plain.endswith(".js") for name in (plain, to.split("?")[0])}
    html = html.replace(ENTRY, '<script type="module">import "/static/js/main.js";</script>', 1)
    # the entry by its versioned address for the browser's preload scanner: an inline import is invisible to it, and
    # behind the parser-blocking vendor scripts the modules started a round trip later on an empty cache
    html = html.replace("<head>", "<head>\n" + (tags or '<link rel="modulepreload" href="/static/js/main.js">\n'), 1)
    # stylesheets and scripts — what the first screen waits for; icons keep their plain addresses: an installed app's
    # icon whose address changed with every update would ask the phone to update the app
    html = TAGS.sub(lambda m: f'{m.group(1)}{at.get(m.group(2), m.group(2))}"', html)
    if vendor:
        html = html.replace('src="/vendor/', f'src="/vendor/v/{vendor}/')
    table = json.dumps({"imports": imports}, separators=(",", ":"))
    return html.replace("<head>", f'<head>\n<meta name="hub-page-v" content="{ver}">\n'
                                  f'<script type="importmap">{table}</script>', 1)


class _Inline(html.parser.HTMLParser):
    """The texts of the <script> elements without a src attribute, as a browser reads the markup (attributes with ">"
    in quotes, comments, data-src): what its content policy hashes."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.found, self._open = [], None

    def handle_starttag(self, tag, attrs):
        if tag == "script" and not any(name == "src" for name, _ in attrs):
            self._open = []

    def handle_data(self, data):
        if self._open is not None:
            self._open.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._open is not None:
            self.found.append("".join(self._open))
            self._open = None


def inline_hashes(html_text):
    """The CSP hashes of the inline scripts of a page ('sha256-<base64>' each, in order, without repeats): the import
    map and the entry above. The desktop app puts them in its window's content policy (header X-Hub-Script-Hashes):
    the page itself sends no policy, so a browser is not changed."""
    p = _Inline()
    p.feed(html_text)
    p.close()
    out = []
    for body in p.found:
        h = "'sha256-" + base64.b64encode(hashlib.sha256(body.encode()).digest()).decode() + "'"
        if h not in out:
            out.append(h)
    return out


def split(path):
    """(version, relative path) of a versioned address (/static/v/… or /vendor/v/…), or None."""
    m = VERSIONED.fullmatch(path)
    return (m.group(1), m.group(2)) if m else None


def cache_for(folder, ver, rel, data, asked=None):
    """(Cache-Control, sha1) for the bytes data of folder/rel sent under version ver, or under its own one (asked):
    for good only if they are the bytes that address names."""
    cur, sums = walk(folder, FRESH)
    sha = hashlib.sha1(data).hexdigest()
    if asked:
        named, good = asked == own(sums, rel), asked == sha[:12]
    else:
        beside, files = assets(sums)
        named = ver == cur or (ver == beside and rel in files)
        good = named and own(sums, rel) == sha[:12]
    if good:
        return FOREVER, sha
    if named:
        forget(folder)   # the walk named this version, but the file is already another: walk anew next time
    return "no-cache", sha


def marked(rel, data, cache, sha):
    """(bytes, sum) to send for a file under a version: a script that is not that version's says so to the page. The phone
    app starts an earlier copy of the document, and what its cache has lost comes from here, from the files of today: such
    a page is made of two versions, and js/api.js loads it anew at once. The sum is another too: a 304 never makes marked
    bytes good for ever once the hub is back at that version."""
    if cache == FOREVER or not rel.endswith(".js"):
        return data, sha
    return data + MIXED, hashlib.sha1(sha.encode() + MIXED).hexdigest()
