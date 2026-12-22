"""A read command (`hub status`, `hub task list`, …) asks the running hubd for the part of the state it shows.

hubd holds the folded state in memory. A command that reads it from the disk parses the whole state file (tens of MB on
a big hub) and folds the journal after it, to print a few lines. Here the command leaves a request in `ask/` in the state
folder, hubd answers between the steps of its tick with only the records that command needs.

- Files, not a socket: the same on every OS, no thread in hubd, no port. The folder is the person's own (0700).
- The mark `ask/hubd` says that hubd answers and in which format; it is touched only by the code that answers, so a hubd
  busy in a long step, a stopped one and one from before this module all look the same: no fresh mark. Then, and on any
  other trouble (a read-only folder, no answer in WAIT), the command reads the files itself, as before.
- A part never lies about what it leaves out: a top-level key that was not sent is read from the files when it is
  touched (Part). Inside a sent key the records left out are the ones the command does not show (the functions below).
- hubd itself and what runs inside it never ask: it would wait for itself. Only bin/hub does.
"""
import json
import os
import re
import secrets
import stat
import tempfile
import time

import platforms
from core import i18n, journal, reducer, taskrec

FORMAT = 1     # of the requests and answers; another one on the other side — the command reads the files
FOLDER = "ask"
MARK = "hubd"
FRESH = 5.0    # seconds: an older mark — hubd is in a long step, stopped, or gone
WAIT = 5.0     # seconds a command waits for its answer; the files cost it more than that on a loaded computer
POLL = 0.02
TOUCH = 1.0    # seconds between the touches of the mark
PACE = 0.05    # seconds between two looks into the folder while a tick runs
ASKED_MAX = 4096   # bytes of a request: a name or a number; a longer question is not asked, a longer file is not one
OLD = 60.0     # seconds: an answer nobody took, a request nobody waits for
REQUEST = re.compile(r"([0-9a-f]{16})\.q")
# heavy top-level keys `hub status` has no use for; touched after all (a restart that waits reads the schedule) — they
# are read from the files
NOT_IN_STATUS = ("feeds", "bus", "aliases", "hub_runs", "mods", "schedule", "decisions", "critics", "boards", "news")

# heavy fields of the other sessions the head of `hub show` has no use for
NOT_IN_HEAD = ("kit", "engine_log", "info")


# --- what each command needs -------------------------------------------------------------------------------------

def _lang(st):
    return {"owner": st.get("owner"), "ui_lang_default": st.get("ui_lang_default")}


def _list(st, everything=False):
    """`hub task list`: the row's fields; of the hidden tasks only what counts them."""
    out = {}
    for did, d in st["delegations"].items():
        if everything or d["state"] not in ("done", "archived"):
            out[did] = {**{k: d.get(k) for k in ("id", "session", "for", "state")},
                        "words": (d.get("words") or d.get("context") or "")[:60]}
        elif d["state"] == "archived":
            out[did] = {"id": did, "state": "archived"}
    return {**_lang(st), "delegations": out}


def _task(st, ref=None, me=None):
    """`hub task show|note|head`: the task the reference (or the asking session) means, that session's open ones, and
    what was raised for them (minihub.waiting_on)."""
    tasks, sessions = st["delegations"], st["sessions"]
    ref = ref if ref in tasks or ref in sessions else None
    ids = {taskrec.resolve(st, ref, me), taskrec.resolve(st, ref, me, latest=True),
           *(d["id"] for d in taskrec.open_of(st, me))} - {None}
    subs = _of(tasks, "parent", ids)
    names = {ref, me, *(d["session"] for d in subs.values())}
    return {**_lang(st), "delegations": {did: d for did, d in tasks.items() if did in ids or did in subs},
            "sessions": {n: s for n, s in sessions.items() if n in names or s.get("task_parent") in ids},
            "runs": _of(st.get("runs") or {}, "parent", ids)}


def _of(records, field, ids):
    return {k: r for k, r in records.items() if r.get(field) in ids}


def _status(st):
    """`hub status`: everything but the removed sessions, the finished tasks and the messages that are neither on their
    way nor among the last ten."""
    last = {m["id"] for m in sorted(st["messages"].values(), key=lambda m: (m["created"], m["id"]))[-10:]}
    return {**{k: v for k, v in st.items() if not k.startswith("_") and k not in NOT_IN_STATUS},
            "sessions": {n: s for n, s in st["sessions"].items() if s["state"] != "removed"},
            "delegations": {i: d for i, d in st["delegations"].items() if d["state"] not in ("done", "archived")},
            "messages": {i: m for i, m in st["messages"].items() if m["state"] in ("queued", "typing") or m["id"] in last}}


def _session(st, name):
    """Whether there is such a session (a removed one counts), for `hub show`."""
    return {"known": name in st["sessions"]}


def _show(st, name):
    """The head of `hub show <session>`: its record, and of the others what its status line counts (views.snapshot)."""
    return {**_lang(st), "runs": st.get("runs") or {}, "hub_runs": st.get("hub_runs") or {},
            "sessions": {n: s if n == name else {k: v for k, v in s.items() if k not in NOT_IN_HEAD}
                         for n, s in st["sessions"].items() if s["state"] != "removed"},
            "delegations": {i: d for i, d in st["delegations"].items() if d["state"] not in ("done", "archived")}}


def _entry(st, ref, name=None, form=None):
    """`hub show mN|qN|dN` (views.entry): the message or the task; of a question card (the event's session and form) — the
    sessions that may hold it, by its number too (a card of the bus names no session), the words that answered it, and
    whether each other name is the hub's (who answered)."""
    if ref[0] != "q":
        table = "messages" if ref[0] == "m" else "delegations"
        return {**_lang(st), table: {k: v for k, v in st[table].items() if k == ref}}

    def about(s):
        return s["name"] == name or name in (s.get("was") or []) or any(
            a.get("id") == ref for a in [*(s.get("asks") or []), *(s.get("answered") or [])])
    return {**_lang(st), "sessions": {n: s if about(s) else {"name": n, "state": s["state"], "kind": s.get("kind")}
                                      for n, s in st["sessions"].items()},
            "messages": {i: m for i, m in st["messages"].items()
                         if m.get("answers_question") == ref or form and m.get("answered_form") == form}}


def _part(make):
    """A part of the state with the names of the keys it leaves out: the command must know what it was not told."""
    def made(st, **args):
        part = make(st, **args)
        return {"part": part, "left_out": [k for k in st if k not in part and not k.startswith("_")]}
    return made


WANTS = {"list": _part(_list), "task": _part(_task), "status": _part(_status), "session": _session, "lang": _lang,
         "show": _show, "entry": _entry}


# --- hubd ----------------------------------------------------------------------------------------------------------

class Answers:
    """hubd's side: looks into the folder and answers. No trouble here may stop a tick."""

    def __init__(self, state_dir):
        self.folder = os.path.join(state_dir, FOLDER)
        self.mark = os.path.join(self.folder, MARK)
        self.up = False       # the folder is there and the mark is ours
        self.touched = self.looked = -1e9

    def open(self):
        platforms.current.makedirs_private(self.folder)
        _write(self.mark, str(FORMAT).encode())
        self.up = True

    def close(self):
        """hubd stops: a command does not wait for it."""
        self.up = False
        _drop(self.mark)

    def look(self, state, pace=0.0):
        now = time.monotonic()
        if not self.up or now - self.looked < pace:
            return
        self.looked = now
        try:
            names = os.listdir(self.folder)
            if now - self.touched >= TOUCH:
                # a link put in its place is not touched through (Windows cannot tell them apart here)
                os.utime(self.mark, follow_symlinks=os.utime not in os.supports_follow_symlinks)
                self.touched = now
                self._sweep(names)
            made = {}   # the same question of several commands in one look: one answer
            for name in names:
                if REQUEST.fullmatch(name):
                    self._answer(state, name, made)
        except OSError as e:
            self.up = False   # the folder was removed under it: the next rest makes it again
            print(f"hubd: ask — {e!r}", flush=True)

    def _answer(self, state, name, made):
        path = os.path.join(self.folder, name)
        try:
            asked = _read(path, ASKED_MAX)
        except (FileNotFoundError, PermissionError):
            return   # the command gave up and took it back; Windows: being put in place
        except (OSError, ValueError):
            _drop(path)   # not a request: a pipe, a link, a huge file, not UTF-8
            return
        if asked not in made:
            try:
                q = json.loads(asked)
                made[asked] = json.dumps(WANTS[q["want"]](state, **q["args"]), ensure_ascii=False, separators=(",", ":")).encode()
            except Exception as e:  # noqa: BLE001 — a question of another version: that command reads the files
                print(f"hubd: ask — {e!r}", flush=True)
                made[asked] = b"null"
        _drop(path)
        _write(path[:-2] + ".a", made[asked])

    def _sweep(self, names):
        for name in names:
            path = os.path.join(self.folder, name)
            try:
                if name != MARK and time.time() - os.lstat(path).st_mtime > OLD:
                    _drop(path)
            except OSError:
                pass


def answers(hub):
    """hubd's Answers, made at the first use."""
    return vars(hub).setdefault("asks", Answers(hub.state_dir))


def between(hub, steps):
    """The steps of a tick, with the questions answered before each."""
    for step in steps:
        answers(hub).look(hub.state, PACE)
        yield step


def rest(hub, seconds, parts=3):
    """The pause between two ticks, with the questions answered in it."""
    asks = answers(hub)
    try:
        if not asks.up:
            asks.open()
    except OSError as e:
        print(f"hubd: ask — {e!r}", flush=True)
    for _ in range(parts):
        asks.look(hub.state)
        time.sleep(seconds / parts)
    if hub.stopping:
        asks.close()


def _drop(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _read(path, most=None):
    """The text of a plain file of at most `most` bytes; anything else under that name is a ValueError or an OSError. It
    never waits (a pipe) and follows no link where the system can tell."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("not a plain file")
        with open(fd, "rb", closefd=False) as f:
            raw = f.read() if most is None else f.read(most + 1)
    finally:
        os.close(fd)
    if most is not None and len(raw) > most:
        raise ValueError("too long")
    return raw.decode()


def _write(path, data):
    """Whole or not at all: the other side polls for the name. The temp file is always a new one under a name nobody
    knows (mkstemp), and the replace takes the name itself: a link planted in the folder is never written through."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=os.path.basename(path) + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        platforms.current.replace(tmp, path)
    except BaseException:
        _drop(tmp)
        raise


# --- the command ----------------------------------------------------------------------------------------------------

def ask(state_dir, want, **args):
    """hubd's answer, or None: read the files."""
    folder = os.path.join(state_dir, FOLDER)
    path = os.path.join(folder, secrets.token_hex(8))
    try:
        mark = os.path.join(folder, MARK)
        if abs(time.time() - os.stat(mark).st_mtime) > FRESH:
            return None
        if _read(mark, ASKED_MAX) != str(FORMAT):
            return None
        asked = json.dumps({"want": want, "args": args}, ensure_ascii=False, sort_keys=True).encode()
        if len(asked) > ASKED_MAX:
            return None
        _write(path + ".q", asked)
    except (OSError, ValueError):   # ValueError: an argument that is not UTF-8, a mark that is not ours
        return None
    end = time.monotonic() + WAIT
    try:
        while time.monotonic() < end:
            try:
                return json.loads(_read(path + ".a"))
            except (FileNotFoundError, PermissionError):   # not yet; Windows: being put in place
                time.sleep(POLL)
        return None
    except (OSError, ValueError):
        return None
    finally:
        _drop(path + ".q")
        _drop(path + ".a")


class Part(dict):
    """A state with some top-level keys not sent: touching one reads the whole state from the files, once."""

    def __init__(self, sent, left_out, whole):
        super().__init__(sent)
        self.left_out, self.whole = set(left_out), whole

    def _need(self, key):
        if key in self.left_out:
            self.left_out = set()
            self.update(self.whole())

    def __getitem__(self, key):
        self._need(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        self._need(key)
        return super().get(key, default)

    def __contains__(self, key):
        self._need(key)
        return super().__contains__(key)


def told(state_dir, want, **args):
    """A state with only the records hubd sent, the rest of it empty; None — it did not answer: read the files."""
    got = ask(state_dir, want, **args)
    return reducer.loaded({**reducer.empty(), **got}) if isinstance(got, dict) else None


def current(state_dir, want=None, **args):
    """The state for a command: the part it wants from hubd, otherwise the whole one from the files. The language of the
    command's output is chosen from the same state: the state file is not parsed a second time for it."""
    got = ask(state_dir, want, **args) if want else None
    if isinstance(got, dict):
        # through the load every state goes through: a hubd not restarted since an update may hold an older form
        st = reducer.loaded({**reducer.empty(), **got["part"]})
        st = Part({k: v for k, v in st.items() if k not in got["left_out"]}, got["left_out"],
                  lambda: journal.load_state(state_dir))
    else:
        st = journal.load_state(state_dir)
    i18n.offer(i18n.lang_facts(st))
    return st


def lang(state_dir):
    """What the choice of the language needs, from hubd; None — read the state file."""
    got = ask(state_dir, "lang")
    return i18n.lang_facts(got) if got else None
