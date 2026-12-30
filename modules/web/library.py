"""GET /api/library — the files library on the page (core/library.py gathers the appearances): the section "Files" (every
chat) and a chat's "Files" panel (?session=). Tiles are files, grouped by agent (an executor's files are its agent's),
filtered by tab (core/library.TYPES), searched, sorted, and given in pages of one sorted snapshot: a page never repeats
or loses a tile while the library grows (it says how many files came since: `changed`).

A tile is shown only the way its feed row is: /api/file serves it (an owner attachment, what a session showed —
web.own_file/web.shown_file) or "Files" opens it for this client (Files.locate: the project folders from the tailnet,
the whole disk from the machine itself). A file neither serves for this client is not listed for it. A written file
inside a git repository is code of a branch, not listed (its folder is in "Files"); off with files.library: false.
"""
import codecs
import json
import os
import random
import re
import threading
import time
import uuid
from urllib.parse import parse_qs, urlparse

from core import langdata, library
from modules.files import netpaths
from modules.web import attach

PAGE = 60
RECENT = 7 * 86400
SNAPSHOTS = 8          # sorted snapshots kept for paging, per page process (a page of a gone one says `expired`)
SNAPSHOT_TTL = 600     # seconds a snapshot lives after its last page
CHANGED_EVERY = 10     # seconds between two counts of what came since a snapshot
SORTS = ("new", "old", "name")
TABS = (*library.TYPES, "other")
AGENT_ROLES = ("agent", "worker")
_lock = threading.Lock()
_snaps = {}            # id -> {"made", "used", "gen", "keys", "files", "counts", "groups"}
_WORKTREES = {}        # Files' worktree cache, shared by the requests
DISK_TTL = 300         # seconds (to twice that, spread) what the disk said of a file holds: one removed opens as gone
MADE_TTL = 60          # seconds a list of tiles is answered again while its library has not changed
NONE_TTL = 10          # seconds "not listed" of a missing file holds; made by other than a Write (no new row), it shows
                       # once the list itself is made again (MADE_TTL)
HEAD = 64 << 10        # bytes of a sent file's source read to tell a text from an archive
_DISK = {}             # (library, key, path, copy, written, local) -> (until when, (ways, size) or None)
_MADE = {}             # (library, session, local) -> (its generation, its people, when, tiles): _tiles of an unchanged library


def enabled(web):
    files = web.config().get("files")
    return not isinstance(files, dict) or files.get("library", True) is not False


def _query(path):
    q = {k: v[0] for k, v in parse_qs(urlparse(path).query).items() if v}
    page = q.get("page", "")
    return {"session": q.get("session") or None, "group": q.get("group") or "all", "type": q.get("type") or "all",
            "q": q.get("q") or "", "sort": q.get("sort") if q.get("sort") in SORTS else "new",
            "snap": q.get("snap") or None, "page": int(page) if re.fullmatch(r"[0-9]{1,6}", page) else 0}


# --- who is whose agent ------------------------------------------------------------------------------------------------

def renamer(state):
    """A session's name now: a renamed one's earlier names ("was:<old>" aliases) lead to the current."""
    was = {k[4:]: v for k, v in (state.get("aliases") or {}).items() if k.startswith("was:") and isinstance(v, str)}

    def now(name):
        seen = set()
        while name in was and name not in seen and name not in state.get("sessions", {}):
            seen.add(name)
            name = was[name]
        return name
    return now


def agent_of(state, name):
    """(the agent a session belongs to, whether that agent is gone): an executor's or a fork's agent is whoever raised
    it, up the chain; the hub and agents are their own."""
    sessions = state.get("sessions") or {}
    seen = set()
    while name in sessions and name not in seen:
        seen.add(name)
        s = sessions[name]
        if s.get("kind") == "hub" or s.get("role") in AGENT_ROLES or not s.get("raised_by"):
            return name, s.get("state") == "removed"
        name = s["raised_by"]
    return name, name not in sessions or sessions[name].get("state") == "removed"


# --- which files a client sees -----------------------------------------------------------------------------------------

class Gate:
    """How this client may open a file — only the ways its feed row has (module doc). Stats and lookups are kept for
    the request."""

    def __init__(self, web, local):
        self.web, self.local, self._files, self.read = web, local, None, False
        self.cfg = cfg = web.config()   # one read: the folders "Files" serves key what is kept, and are the ones used
        self.roots_sig = json.dumps([cfg.get("projects"), (cfg.get("files") or {}).get("roots")], sort_keys=True, default=str)
        self.git = {}

    @property
    def files(self):
        """"Files" with its roots read once — at the first file not known from before (_DISK): most requests need none."""
        if self._files is None:
            from modules.files.server import Files
            cfg = self.cfg
            self._files = Files(config=lambda: cfg, state_dir=self.web.state_dir)
            self._files._worktrees = _WORKTREES   # `git worktree list` per project: cached across requests (Files' own TTL)
            roots = self._files.roots(self.local)
            self._files.roots = lambda local=False: roots   # once per request, not three times per file
        return self._files

    def _isfile(self, p):
        try:
            return bool(p) and os.path.isfile(p)
        except (OSError, ValueError):
            return False

    def in_git(self, path):
        """Inside a git working tree (a .git above it, up to the home folder): a branch's code."""
        stop = {os.path.dirname(os.path.expanduser("~")), os.path.expanduser("~"), os.sep}
        try:
            d, walked, hit = os.path.dirname(os.path.realpath(path)), [], False
        except (OSError, ValueError):   # a path no disk takes (a NUL in it): not a file to list
            return True
        while d and d not in stop:
            if d in self.git:
                hit = self.git[d]
                break
            walked.append(d)
            if os.path.exists(os.path.join(d, ".git")):
                hit = True
                break
            if os.path.dirname(d) == d:
                break
            d = os.path.dirname(d)
        for w in walked:
            self.git[w] = hit
        return hit

    def _shown(self, p):
        """web.shown_file, with the journal read on once per request, not once per file (a listing of the archives
        each time while one is being written)."""
        fresh, self.read = not self.read, True
        return self.web.shown_file(p, fresh=fresh)

    def _reads(self, path):
        """Whether "Files" shows this file rather than says it cannot: a picture, a video, a sound, a pdf, or text of a size
        it reads (Files.read). Its start is enough to tell a text from an archive."""
        from modules.files import server
        if server.kind_of(path) == "pdf" or library.kind_of(path) in ("image", "media"):   # not a .psd: no browser draws it
            return True
        try:
            if os.path.getsize(path) > server.MAX_READ:
                return False
            with open(path, "rb") as f:
                head = f.read(HEAD)
            codecs.getincrementaldecoder("utf-8")().decode(head)   # a letter cut at the end of the head is no error
        except (OSError, UnicodeDecodeError):
            return False
        return b"\0" not in head

    def _source_opens(self, source):
        """Whether the feed's link of a sent file (/open of its source, sentfile.js) shows it to this client."""
        return bool(netpaths.reachable(source, lambda: self.files.roots(self.local)) and self._isfile(source)
                    and self.files.locate(source, self.local) and self._reads(source))

    def ways(self, path, copy=None, source=None):
        """{"api": the path /api/file serves, "files": whether "Files" opens it} — empty when neither: not listed. source:
        what a sent file (path is its copy) was made of; "Files" opens that one, as from the feed."""
        path = os.path.expanduser(str(path))
        out = {}
        for p in (path, copy):
            if p and self._isfile(p) and (self.web.own_file(p) or self._shown(p)):
                out["api"] = p
                break
        here = path if self._isfile(path) else copy if copy and self._isfile(copy) else None
        if here and self.files.locate(here, self.local) or source and self._source_opens(source):
            out["files"] = True
        return out


# --- tiles -------------------------------------------------------------------------------------------------------------

def _rank(how):
    return library.ORDER.index(how) if how in library.ORDER else len(library.ORDER)


def files_of(apps, session=None):
    """Appearances -> files: {key: {apps, last, how, caption}}; session — only the appearances in that chat."""
    out = {}
    for a in apps:
        if session and a["session"] != session:
            continue
        key = os.path.normpath(os.path.expanduser(a["key"]))   # "~/x.md" in words and /home/u/x.md of a Write: one file
        f = out.setdefault(key, {"key": key, "apps": []})
        f["apps"].append(a)
    for f in out.values():
        f["apps"].sort(key=lambda a: (a.get("ts") or 0, a.get("seq") or 0))
        last = f["apps"][-1]
        f["last"] = last
        f["ts"] = last.get("ts") or 0
        f["how"] = min((a["how"] for a in f["apps"]), key=_rank)
        f["caption"] = last.get("caption") or next((a["caption"] for a in reversed(f["apps"]) if a.get("caption")), "")
    return out


def _short(path):
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path == home or path.startswith(home + os.sep) else path


def _source(f):
    """The file a sent one was copied from (its path is the copy, its key the source: core/library._sent), or None."""
    return f["key"] if f["last"].get("copy") else None


def _held(k, now, source, gate):
    """What _disk keeps under k, or None. Not for a sent file whose source is gone since, asked from off the machine:
    its copy is downloaded, the link of the source would open nothing (on the machine that link opens the copy). A source
    on the network is not looked at again: that may hang."""
    with _lock:
        held = _DISK.get(k)
    if not held or now >= held[0]:
        return None
    by_source = source and not gate.local and held[1] and held[1][0].get("files") and not netpaths.remote(source)
    return None if by_source and not gate._isfile(source) else held


def _disk(f, gate, copy, kind):
    """(ways, size, its pixels or None) of the file — what the disk and the gate say, None when it is not listed; kept
    DISK_TTL to twice that (each its own, so they do not all run out at one request) per file as asked (its last path,
    its copy, written or not, this client's kind, the folders "Files" serves): a library of thousands of files is not
    looked up on the disk (nor its pictures opened) again at every page and every look for new files. "Not listed"
    holds NONE_TTL only: a file named before it is written comes in as soon as it is there."""
    last = f["last"]
    if not netpaths.reachable(last["path"], lambda: gate.files.roots(gate.local)):
        return None
    # its appearances' count too: a Write of a file named before it existed is a new answer, not the cached "not listed"
    k = (gate.web.library, f["key"], last["path"], copy, f["how"] == "written", len(f["apps"]), gate.local, gate.roots_sig)
    now = time.monotonic()
    held = _held(k, now, _source(f), gate)
    if held:
        return held[1]
    got = None
    if not (f["how"] == "written" and gate.in_git(os.path.expanduser(f["key"]))):
        ways = gate.ways(last["path"], copy, _source(f))
        if ways:
            try:
                size = os.path.getsize(ways.get("api") or os.path.expanduser(last["path"]))
            except OSError:
                size = None
            # a picture's (or video's) pixels, as the feed's rows say them: the page keeps the box before the preview
            # arrives — the tiles stand in columns of their own height, one that grew moved every tile below it
            wh = attach.image_size(ways.get("api") or os.path.expanduser(last["path"])) if kind in ("image", "media") else None
            got = (ways, size, wh)
    # "not listed" of a file that is there (a branch's code, outside this client's folders) is as lasting as a yes
    there = got or os.path.exists(os.path.expanduser(last["path"])) or (copy and os.path.exists(copy))
    with _lock:
        _DISK[k] = (now + (DISK_TTL * (1 + random.random()) if there else NONE_TTL), got)
    return got


def tile(f, gate, state):
    """A file as the page shows it, or None when this client may not open it (or it is a branch's code)."""
    last = f["last"]
    copy = next((a["copy"] for a in reversed(f["apps"]) if a.get("copy")), None)   # a sent copy, also from before
    name = last.get("name") or os.path.basename(f["key"].replace("\\", "/"))
    kind = library.kind_of(name, last.get("mime"))
    disk = _disk(f, gate, copy, kind)
    if not disk:
        return None
    ways, size, wh = disk
    author = last.get("by") if last.get("by") in (state.get("sessions") or {}) else last["session"]
    agent, gone = agent_of(state, author)
    out = {"key": f["key"], "name": name, "path": _source(f) or os.path.expanduser(last["path"]), "copy": copy,
           "kind": kind, "how": f["how"], "caption": f["caption"],
           "folder": _short(os.path.dirname(os.path.expanduser(f["key"]))), "ts": f["ts"], "session": last["session"],
           "seq": last.get("seq"), "by": last.get("by"), "agent": agent, "gone": gone, "size": size, **ways}
    return {**out, "w": wh[0], "h": wh[1]} if wh else out


def _match(t, q):
    if not q:
        return True
    text = " ".join(str(t.get(k) or "") for k in ("name", "caption", "agent", "by", "session", "folder"))
    return all(w in langdata.fold(text.lower()) for w in langdata.fold(q.lower()).split())


def _group(t, group, now):
    if group == "all":
        return True
    if group == "recent":
        return now - (t["ts"] or 0) <= RECENT
    if group == "sent":
        return t["how"] == "sent"
    if group == "removed":
        return t["gone"]
    if group.startswith("agent:"):
        return t["agent"] == group[6:] and not t["gone"]
    if group.startswith("executors:"):   # the agent's executors only
        return t["agent"] == group[10:] and t["session"] != t["agent"] and (t.get("by") or t["session"]) != t["agent"]
    return False


def _sorted(tiles, sort):
    if sort == "name":
        return sorted(tiles, key=lambda t: (t["name"].lower(), t["key"]))
    return sorted(tiles, key=lambda t: (t["ts"], t["seq"] or 0, t["key"]), reverse=sort == "new")


def groups(tiles):
    """The left column's counts: every file, the recent, the sent, each agent (and its executors), the removed."""
    now, agents = time.time(), {}
    for t in tiles:
        if t["gone"]:
            continue
        a = agents.setdefault(t["agent"], {"name": t["agent"], "n": 0, "executors": 0})
        a["n"] += 1
        a["executors"] += _group(t, "executors:" + t["agent"], now)
    return {"all": len(tiles), "recent": sum(1 for t in tiles if _group(t, "recent", now)),
            "sent": sum(1 for t in tiles if t["how"] == "sent"), "removed": sum(1 for t in tiles if t["gone"]),
            "agents": sorted(agents.values(), key=lambda a: (-a["n"], a["name"]))}


# --- snapshots ---------------------------------------------------------------------------------------------------------

def _people(state):
    """What tiles need of the state, copied under the reader's lock: who is whose, who is gone, the renames."""
    keep = ("kind", "role", "raised_by", "state")
    return {"sessions": {n: {k: s.get(k) for k in keep} for n, s in (state.get("sessions") or {}).items()},
            "aliases": dict(state.get("aliases") or {})}


def _tiles(web, session, local, reading):
    """Every tile this client may open (of one chat, or of all) — the same list again while the library and its people
    did not change (for MADE_TTL at most): a tab, a search, the next page and a look for new files cost no rebuild.
    The library's generation is read before its appearances: one coming in meanwhile makes the next request build."""
    with reading():   # the reader's lock only for the copies: the files' stats below do not hold the page's reader
        state = _people(web.tail.reader.state)
    gate = Gate(web, local)
    web.library.settle()   # a Write that ended in place raises gen now, not at the next new row
    # the library itself in the key: another hub's (a test's) is not this one
    gen, now, mine = web.library.gen, time.monotonic(), (web.library, session, local, gate.roots_sig)
    with _lock:
        held = _MADE.get(mine)
    if held and held[0] == gen and held[1] == state and now - held[2] < MADE_TTL:
        return held[3]
    apps = web.library.all(renamer(state))
    made = [t for t in (tile(f, gate, state) for f in files_of(apps, session).values()) if t]
    with _lock:
        for k in [k for k, v in _DISK.items() if now >= v[0]]:
            del _DISK[k]
        for k in [k for k, v in _MADE.items() if now - v[2] >= MADE_TTL]:
            del _MADE[k]
        _MADE[mine] = (gen, state, now, made)
    return made


def _pick(made, q):
    """The group and the search, then the counts of each tab, then the tab: (tiles, counts)."""
    now = time.time()
    picked = [t for t in made if _group(t, q["group"], now) and _match(t, q["q"])]
    counts = {"all": len(picked), **{k: 0 for k in TABS}}
    for t in picked:
        counts[t["kind"]] += 1
    return (picked if q["type"] == "all" else [t for t in picked if t["kind"] == q["type"]]), counts


def _keep(snap):
    now = snap["made"]
    with _lock:
        for k in [k for k, s in _snaps.items() if now - s["used"] > SNAPSHOT_TTL]:
            del _snaps[k]
        while len(_snaps) >= SNAPSHOTS:
            del _snaps[min(_snaps, key=lambda k: _snaps[k]["used"])]
        _snaps[snap["id"]] = snap


def _build(web, q, local, reading):
    """A sorted snapshot for the query, not kept (_snapshot keeps it)."""
    made = _tiles(web, q["session"], local, reading)
    gen = web.library.gen   # after the tiles: all() may have raised it (a Write that ended)
    shown, counts = _pick(made, q)
    now = time.time()
    snap = {"id": uuid.uuid4().hex[:12], "made": now, "used": now, "gen": gen, "query": {**q, "snap": None, "page": 0},
            "local": local, "files": _sorted(shown, q["sort"]), "counts": counts,
            "groups": None if q["session"] else groups(made)}
    snap["keys"] = {t["key"] for t in snap["files"]}
    return snap


def _snapshot(web, q, local, reading):
    snap = _build(web, q, local, reading)
    _keep(snap)
    return snap


def _changed(web, snap, reading):
    """Files in the library now that the snapshot does not have (the pill "new files: N"); 0 while nothing changed.
    A count is a whole new snapshot (never kept: it must not push another client's out): again only when the library
    moved past the last count, and at most every CHANGED_EVERY seconds."""
    gen = web.library.gen
    if gen == snap.get("counted", snap["gen"]) or time.time() - snap.get("checked", 0) < CHANGED_EVERY:
        return snap.get("changed", 0)
    fresh = _build(web, snap["query"], snap["local"], reading)
    snap["checked"], snap["counted"], snap["changed"] = time.time(), fresh["gen"], len(fresh["keys"] - snap["keys"])
    return snap["changed"]


def get(web, req):
    """The request: (code, body)."""
    if not enabled(web):
        return 404, json.dumps({"off": True})
    if not web.tail.ready:   # the page's first read of the journal is not done: the library starts after it
        return 200, json.dumps({"building": True, "items": [], "more": False})
    from modules.tailnet import access
    local = access.local(req.headers.get("Host"), req.client_address[0], headers=req.headers)
    q = _query(req.path)
    web.library.started()
    # what is gathered, taken before the tiles: a part that comes in while they are made is not in them, and an answer
    # saying "all gathered" with it missing stops the page asking again (it waits for the pill instead)
    done, total, live = web.library.progress()
    if web.library.live_pending():
        # the live journal has the newest files: tiles without it would get them on top of the list a moment later, the
        # list and the counts changing under the eyes. The tiles' disk stats are done meanwhile (kept for DISK_TTL)
        _tiles(web, q["session"], local, req.reading)
        return 200, json.dumps({"building": True, "items": [], "more": False,
                                "progress": {"done": done, "total": total, "live": live}})
    snap = None
    if q["snap"]:
        with _lock:
            snap = _snaps.get(q["snap"])
        if snap and (snap["local"] != local or snap["query"] != {**q, "snap": None, "page": 0}):
            snap = None   # another client's kind, or the filters changed: a new snapshot from the first page
    # a snapshot named and gone (pushed out, or the filters changed): said so, and the answer's snapshot is not kept —
    # the page asks again without one (its list starts over instead of appending the first tiles twice, and a look
    # for new files does not push other clients' snapshots out)
    expired = bool(q["snap"]) and snap is None
    snap = snap or (_build if expired else _snapshot)(web, q, local, req.reading)
    snap["used"] = time.time()
    start = q["page"] * PAGE if snap["id"] == q["snap"] else 0
    body = {"snap": snap["id"], "page": start // PAGE, "expired": expired, "items": snap["files"][start:start + PAGE],
            "more": start + PAGE < len(snap["files"]), "counts": snap["counts"], "groups": snap["groups"],
            "changed": _changed(web, snap, req.reading) if q["snap"] else 0,
            "progress": {"done": done, "total": total, "live": live}}
    return 200, json.dumps(body, ensure_ascii=False)
