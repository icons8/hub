"""The icon of a plugin installed from a marketplace is the one of its catalog entry: a catalog can give its plugins new
icons at once, and the list of the installed shows them without a new version of each plugin. No catalog, entry, icon or
file — the icon of the plugin's own folder, as it was.

The plugins go with every snapshot of the page, so git is read once per state of the catalogs and the installs (a new
catalog commit, an install), not per plugin or request: the catalog file, the list of the icons, the icons in one call.
What was read stays in memory, and the page's <img> takes it from there.

The rows of the catalog itself get only whether the icon is a tile (entries): read once per catalog commit too."""
import json
import os
import threading
import time
from urllib.parse import quote

from core import catalog, codestore, marketplace, marketplaces, pluginicon

RETRY = 60        # seconds until a catalog that did not read is tried again
WAIT = 1.0        # seconds a snapshot waits for a read, counted from its start: a hung git does not hold the page
BATCH = 100       # icons per git call: a command line has a limit (32K characters on Windows)
_LOCK = threading.Lock()
_READING = {}     # state folder -> (set when the read is over, until when to wait for it)
_READS = {}       # state folder -> how many reads have ended
_NOTHING = {"rows": {}, "files": {}, "cats": {}, "exts": {}}
_TILES = {}       # (state folder, catalog) -> {"key", "at", "failed", "names": the entries whose icon is a tile}
_HELD = {}        # state folder -> {"key", "at", "failed", "rows": {plugin: (catalog, entry)}, "files": {(catalog, commit, entry): (bytes, ext)}}


def _installs(cfg):
    """The extensions installed from a catalog: {key: what matches them to an entry}."""
    exts = cfg.get("extensions") if isinstance(cfg.get("extensions"), dict) else {}
    return {k: {f: x[f] for f in ("source", "subdir", "market", "entry") if f in x} for k, x in exts.items()
            if isinstance(x, dict) and isinstance(x.get("market"), str) and isinstance(x.get("source"), str)}


def _catalogs(cfg, names):
    """The records of the connected catalogs with these names, without what changes at every check (the time)."""
    mps = cfg.get("marketplaces") if isinstance(cfg.get("marketplaces"), dict) else {}
    return {n: {f: m.get(f) for f in ("source", "commit", "official")} for n, m in sorted(mps.items())
            if n in names and isinstance(m, dict) and isinstance(m.get("source"), str) and isinstance(m.get("commit"), str)}


def _entries(name, m, cat, exts):
    """{plugin: its entry with an icon}. The entry named by the install must also be of the same repo: a namesake
    the catalog took from another one does not give its icon."""
    out = {}
    for e, _, key, _ in marketplaces.installed({"extensions": exts}, name, m["source"], m["commit"], cat):
        src, x = marketplace.source_of(m["source"], m["commit"], e), exts[key]
        if e.get("icon") and marketplaces.same(marketplaces._installed_url(x["source"]), src["url"]) \
                and (x.get("subdir") or None) == src.get("subdir"):
            out[key] = e
    return out


def _git(repo, *args):
    r = codestore.git(f"--git-dir={repo}", *args, binary=True)
    if r.returncode:
        raise RuntimeError(f"git: {codestore.said(r)}")
    return r.stdout


def _blobs(repo, commit, paths):
    """{path: bytes} of the files at the commit, up to ICON_MAX each; one that is not there is left out."""
    found, out = {}, {}
    for row in _git(repo, "ls-tree", "-z", "-l", "--full-tree", commit, "--", *paths).decode("utf-8", "replace").split("\0"):
        head, _, path = row.partition("\t")
        mode, kind, sha, size = (head.split() + [""] * 4)[:4]
        if kind == "blob" and mode != "120000" and int(size) <= marketplaces.ICON_MAX:
            found[path] = (sha, int(size))
    sizes = dict(found.values())
    data, at = _git(repo, "show", "--no-textconv", *sizes) if sizes else b"", 0
    if len(data) != sum(sizes.values()):
        raise RuntimeError("git: the icons came in another size than the catalog lists")
    for sha, size in sizes.items():   # one after another, in the order asked
        out[sha] = data[at:at + size]
        at += size
    return {path: out[sha] for path, (sha, _) in found.items()}


def _icons(state_dir, name, commit, entries):
    """{entry's name: (bytes, extension)} of the entries whose icon is in the catalog at the commit."""
    paths, blobs = sorted({e["icon"] for e in entries}), {}
    for i in range(0, len(paths), BATCH):
        blobs.update(_blobs(marketplace._repo(state_dir, name), commit, paths[i:i + BATCH]))
    return {e["name"]: (blobs[e["icon"]], os.path.splitext(e["icon"])[1].lower()) for e in entries if e["icon"] in blobs}


def _tile(data, ext):
    return ext == ".svg" and bool(pluginicon.svg_source(data))


def _kept(was, name, cats, exts):
    """(rows, files) held of a catalog that did not read now: of the same source, for the installs that did not change."""
    if (was["cats"].get(name) or {}).get("source") != cats[name]["source"]:
        return {}, {}
    rows = {k: r for k, r in was["rows"].items() if r[0] == name and k in exts and exts[k] == was["exts"].get(k)}
    return rows, {f: icon for f, icon in was["files"].items() if (f[0], f[2]) in rows.values()}


def _load(state_dir, cats, exts, was):
    """(rows, files, failed) of every catalog; one that does not read keeps what was held of it, and with nothing held its
    plugins have their own icons."""
    rows, files, failed = {}, {}, False
    for name, m in cats.items():
        try:
            cat, _ = marketplaces._read(state_dir, name, m)
            entries = _entries(name, m, cat, exts) if cat else {}
            icons = _icons(state_dir, name, m["commit"], list(entries.values()))
        except (RuntimeError, ValueError, OSError):
            cat = None
        if cat is None:
            failed = True
            kept = _kept(was, name, cats, exts)
            rows.update(kept[0])
            files.update(kept[1])
            continue
        for key, e in entries.items():
            if e["name"] in icons:
                rows[key] = (name, e["name"])
                files[(name, m["commit"], e["name"])] = icons[e["name"]]
    return rows, files, failed


def _renew(state_dir, key, cats, exts, was, done):
    """The thread that reads: git runs here, never under the lock a snapshot takes."""
    rows, files, failed = {}, {}, True
    try:
        rows, files, failed = _load(state_dir, cats, exts, was)
    finally:
        with _LOCK:
            _HELD[state_dir] = {"key": key, "at": time.monotonic(), "failed": failed, "rows": rows, "files": files,
                                "cats": cats, "exts": exts}
            _READING.pop(state_dir, None)
            _READS[state_dir] = _READS.get(state_dir, 0) + 1
        done.set()


def reads(state_dir):
    """How many reads have ended: part of the stream's key, for no journal event tells an open page of the new icons."""
    return _READS.get(state_dir, 0)


def _held(state_dir, cfg):
    """What was read for this state of the catalogs and the installs. A new state is read in a thread and waited for up to
    WAIT from its start; a git slower than that leaves the snapshot what was held before, a later one takes the new."""
    exts = _installs(cfg)
    cats = _catalogs(cfg, {x["market"] for x in exts.values()})
    key = json.dumps([cats, exts], sort_keys=True)
    with _LOCK:
        got, reading = _HELD.get(state_dir), _READING.get(state_dir)
        if got and got["key"] == key and not (got["failed"] and time.monotonic() - got["at"] >= RETRY):
            return got
        got = got or _NOTHING
        if not cats:   # nothing to read: no thread for a hub without plugins from catalogs
            return _NOTHING
        if not reading:
            reading = (threading.Event(), time.monotonic() + WAIT)
            try:
                threading.Thread(target=_renew, args=(state_dir, key, cats, exts, got, reading[0]), name="catalogicon", daemon=True).start()
            except RuntimeError:   # no thread to be had: the next snapshot tries again
                return got
            _READING[state_dir] = reading
    done, until = reading
    done.wait(max(0.0, until - time.monotonic()))
    with _LOCK:
        return _HELD.get(state_dir) or _NOTHING


def over(plugins, state_dir, cfg):
    """The rows of Web.plugins() with the catalog's icon where there is one: `icon` and `tile` are its, `icon_own` and
    `tile_own` — the plugin's, for a page that could not load it. The address names the commit: a new icon is a new one."""
    got = _held(state_dir, cfg)
    commits = {(name, entry): commit for name, commit, entry in got["files"]}
    for p in plugins:
        if p["name"] in got["rows"]:
            name, entry = got["rows"][p["name"]]
            data, ext = got["files"][(name, commits[(name, entry)], entry)]
            p.update(icon_own=p["icon"], tile_own=p["tile"], tile=_tile(data, ext),
                     icon=f"/api/marketplaces/icon?catalog={quote(name)}&entry={quote(entry)}&v={commits[(name, entry)][:12]}")
    return plugins


def _tiles(state_dir, name, m):
    """The names of the catalog's entries whose icon is a tile; a catalog that did not read has none until RETRY."""
    key, got = json.dumps(m, sort_keys=True), _TILES.get((state_dir, name))
    # no lock: a git that hangs on one catalog holds nobody else, and two that read the same write the same
    if not got or got["key"] != key or got["failed"] and time.monotonic() - got["at"] >= RETRY:
        try:
            cat, _ = marketplaces._read(state_dir, name, m)
            icons = _icons(state_dir, name, m["commit"], [e for e in (cat or {}).get("entries", []) if e.get("icon")])
            names, failed = {n for n, i in icons.items() if _tile(*i)}, cat is None
        except (RuntimeError, ValueError, OSError):
            names, failed = set(), True
        got = _TILES[(state_dir, name)] = {"key": key, "at": time.monotonic(), "failed": failed, "names": names}
    return got["names"]


def entries(got, state_dir, cfg):
    """marketplaces.page() with `tile` in every entry: the page draws a tile without the box of a picture. The address
    names the commit here too: a catalog changes an icon without a new version of the plugin."""
    cats = _catalogs(cfg, {e["catalog"] for e in got["entries"] if e["icon"]})
    tiles = {name: _tiles(state_dir, name, m) for name, m in cats.items()}
    for e in got["entries"]:
        e["tile"] = e["name"] in tiles.get(e["catalog"], ())
        if e["icon"] and e["catalog"] in cats:
            e["icon"] += f"&v={cats[e['catalog']]['commit'][:12]}"
    return got


def file(state_dir, cfg, name, entry, v=""):
    """The icon of a catalog entry -> (bytes, extension) or None: from memory for the installed, else from the clone. v — the
    commit the address names: an icon held while a new commit does not read is served from memory too."""
    m = _catalogs(cfg, {name}).get(name)
    held = (_HELD.get(state_dir) or _NOTHING)["files"] if m else {}
    got = next((icon for (n, commit, e), icon in held.items() if (n, e) == (name, entry) and commit.startswith(v or m["commit"])), None)
    return got or marketplaces.icon(state_dir, catalog.config_path(state_dir), name, entry)
