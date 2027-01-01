"""What the coach needs of the journal, each archive read once: its facts go to a file next to it (<archive>.coach.json),
as core/usage.py and core/uses.py keep theirs. An archive does not change, so the next `hub coach` reads the files, the new
archives and the live journal. Before that every run decompressed and parsed every line of every archive: 13 minutes on a
hub with 379 of them (9 GB), without a word.

The facts are kept as they happened and nothing is decided here: how old a fact is, whether the core rejected it in a
later archive, whose failure it was — the coach decides on every run."""
import json
import os
import sys
import tempfile
import time

import platforms
from core import archivefile, i18n, journal, usage

SIDE = ".coach.json"
FORMAT = 1   # what _row keeps changed — FORMAT + 1; the set of types is checked by the file itself
# type -> the fields of data the coach reads (coach._sessions)
KEEP = {"core.rejected": ("of",), "delegation.created": ("session",),
        "task.backlog": ("slug", "sender"), "task.backlog_closed": ("slug", "slugs"),
        "task.backlog_dropped": ("slug", "slugs", "session", "sender", "channel"),
        "session.requested": ("channel", "sender", "cwd", "kind", "fork_of", "executor", "raised_by", "role"),
        "session.role_set": ("role",), "task.adopted": ("raised_by", "backlog"), "session.renamed": ("to",),
        "session.wake_requested": (), "turn.started": (), "turn.tool": (), "session.compacted": (),
        "watch.alert": ("reason", "why", "tail"), "turn.result": ("is_error", "text", "api_error_code")}
KINDS = sorted(KEEP)
TYPES = tuple(f'"type":"{t}"'.encode() for t in KINDS)
FIRST_WORD, NEXT_WORD = 2, 30   # seconds of reading before the first line about it, and between the next ones


def _row(e):
    """[seq, ts, type, entity] of an event, and its data when the coach reads any; None — not needed."""
    kind, data = e["type"], e.get("data") or {}
    if kind not in KEEP or kind == "turn.result" and not data.get("is_error"):   # of results only the failed ones count
        return None
    kept = {k: data[k] for k in KEEP[kind] if data.get(k) is not None}
    return [e["seq"], e["ts"], kind, e.get("entity"), *([kept] if kept else [])]


def _sound(row):
    return isinstance(row, list) and len(row) in (4, 5) and type(row[0]) is int and isinstance(row[1], (int, float)) \
        and row[2] in KINDS and (row[3] is None or isinstance(row[3], str)) and (len(row) == 4 or isinstance(row[4], dict))


def _load(path):
    """The rows kept next to the archive; None — none, broken, of another format or of another content."""
    try:
        with open(path + SIDE, encoding="utf-8") as f:
            got = json.load(f)
        if (got["format"], got["types"], got["size"]) == (FORMAT, KINDS, archivefile.size(path)) \
                and all(map(_sound, got["facts"])):
            return got["facts"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _version(st):
    return st.st_ino, st.st_size, st.st_mtime_ns


def _save(path, opened, rows):
    """Atomic; a folder that cannot be written — the archive is read again next time. opened — the stat of the archive that
    was read: another file lies there now (`hub journal scrub` cleaned it and dropped its parses) — what was read of the old
    one is not written."""
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=os.path.basename(path) + SIDE + ".", suffix=".tmp")
        with open(fd, "w", encoding="utf-8") as f:
            json.dump({"format": FORMAT, "types": KINDS, "size": opened.st_size, "facts": rows}, f, ensure_ascii=False,
                      separators=(",", ":"))
        with archivefile.replacing(path):
            if _version(archivefile.stat(path)) == _version(opened):
                platforms.current.replace(tmp, path + SIDE)
                tmp = None
    except (OSError, ValueError):
        pass
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _read(path):
    """The archive read whole; its rows are written next to it."""
    rows = []
    with archivefile.open_archive(path) as f:
        opened = archivefile.stat_of(f)   # the size is the content's: the same once the archive is compressed
        usage._scan(f, rows.append, TYPES, _row)
    _save(path, opened, rows)
    return rows


def _files(state_dir):
    """(the rows of a journal, the number of its last event) in order: the archives, then the live journal."""
    paths = journal.archives(state_dir)
    word = time.monotonic() + FIRST_WORD
    for n, path in enumerate(paths, 1):
        rows = _load(path)
        if rows is None:
            if time.monotonic() >= word:
                print(i18n.t("cli.coach.reading", n=n, total=len(paths)), file=sys.stderr, flush=True)
                word = time.monotonic() + NEXT_WORD
            try:
                rows = _read(path)
            except FileNotFoundError:   # removed meanwhile
                continue
        yield rows, journal.archive_last(path)
    rows = []
    try:
        with open(os.path.join(state_dir, "journal.jsonl"), "rb") as f:
            usage._scan(f, rows.append, TYPES, _row)
    except FileNotFoundError:
        return
    yield rows, 0


def events(state_dir):
    """The events the coach needs, of all journals in order, without repeats (the archive tail is carried over into the new
    journal), data cut to what it reads."""
    seen = 0
    for rows, last in _files(state_dir):
        for seq, ts, kind, entity, *data in rows:
            if seq > seen:
                seen = seq
                yield {"seq": seq, "ts": ts, "type": kind, "entity": entity, "data": data[0] if data else {}}
        seen = max(seen, last)   # the archive's own last event may be one the coach does not need
