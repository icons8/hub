"""Whether a start after a crash needs a state snapshot of its own (Hub.start).

After an unclean stop the journal's readers (the page, the bot, the watchdog) would fold the events since the last
snapshot by the code of now, and the core folded them by the code of then: hubd writes its state as a snapshot for them.
When the last snapshot and everything after it are of this very code, the readers get the same state without one. A
snapshot is the whole state, tens of MB: a hubd that crashed soon after every start wrote one more each time, the
rotation threshold (Hub.too_big) took them for growth, and every second start moved the journal to the archive with
nothing new in it, until the disk was full.

The code that folded is written with the fact: a "code" field of hubd's snapshots and of core.started. A core without
the field between them (an update, a rollback) is another code: the snapshot is written, as before."""
import functools
import hashlib
import os
import re
import sys
from pathlib import Path

_CODE = re.compile(rb'"code":"([0-9a-f]+)"')
_HEAD = 400   # of a snapshot's line: its fields before the state (tens of MB)
# snapshots a hubd writes and goes on; the rotation of `hub journal scrub` over a stopped hub writes no code
_LIVE = re.compile(rb'"why":"(?:start"|periodic"|rotate","archive":"[^"]+"(?:,"compact":true)?,"code":)')
_before = []


def unclean(head):
    """Whether the hubd whose last journal line begins with head left without writing a stop snapshot. The snapshots it
    writes at its start and as it runs are no stop: a crash right after one was taken for a clean stop, and the sessions
    it cut were told of a restart."""
    return bool(head.strip()) and (b'"type":"core.snapshot"' not in head or bool(_LIVE.search(head)))


def code_signature():
    """All fold/view dependencies, catalogs and language data, not only the entry-point mtimes."""
    root = Path(__file__).resolve().parent.parent
    files = (sorted((root / "core").rglob("*.py")) + sorted((root / "i18n").glob("*.json"))
             + sorted((root / "i18n" / "data").glob("*.json")))
    if not files or not (root / "core" / "views.py").is_file():
        raise OSError("Reader sources unavailable")
    digest = hashlib.sha256(repr(sys.version_info[:3]).encode())
    for path in files:
        digest.update(str(path.relative_to(root)).replace(os.sep, "/").encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def loading():
    """bin/hubd, before it imports the core: the sources as they are now (mark compares). This module imports nothing of
    the core for that."""
    try:
        _before[:] = [code_signature()]
    except OSError:
        _before[:] = [None]


@functools.lru_cache(maxsize=None)
def mark():
    """{"code": the fold's code this process runs}, asked for first when hubd starts; {} — not known: its sources cannot be
    read, or they changed while it loaded them (an update into the folder it runs from) — the next start knows its own."""
    try:
        code = code_signature()
    except OSError:
        return {}
    return {"code": code[:16]} if _before in ([], [code]) else {}


def covered(path, code):
    """Whether the journal's last snapshot, and every core started after it, is of this code (mark())."""
    mine, same = code.get("code", "").encode(), False
    if not mine:
        return False
    with open(path, "rb") as f:
        for line in f:
            head = line[:200]
            if b'"type":"core.snapshot"' in head:
                same = _of(line[:_HEAD].split(b'"state":')[0]) == mine
            elif same and b'"type":"core.started"' in head:
                same = _of(line) == mine
    return same


def _of(line):
    found = _CODE.search(line)
    return found and found[1]
