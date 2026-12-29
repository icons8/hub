"""The person's own recent conversations, for "Continue where you left off" of the first run (core/resume.py).

Two steps, and the line between them is what the person allowed. `listed` looks at names and dates only: it opens no
file of a conversation, so the page may offer the row before anything was read. `read` is the person's press: from each
conversation the first request, the last three things they said and the last answer, masked (core/redact.mask) and cut.
What comes out of `read` lives in memory for one model call (core/resumepick.py) and is never written down or logged.

Where they lie: Claude Code - <its folder>/projects/<folder's slug>/<id>.jsonl; the subagents' files are deeper, in a
folder of the conversation, and are not looked at. Codex - ~/.codex/sessions/YYYY/MM/DD/rollout-<time>-<id>[_<rollout>]
.jsonl, a cold one compressed (.zst); a hub on Codex keeps its own sessions in a CODEX_HOME of its own.

Not taken: the conversations of hubs (by their ids, by folders inside a hub's state, by the core's label on the first
message), subagents, headless runs (`claude -p`, the Agent SDK, `codex exec`: a program's words, not a person's), working copies, and
whatever has no words of a person. A link is never followed: neither a folder nor a file."""
import datetime
import json
import os
import re
import stat
import time

from core import catalog, redact

CLAUDE, CODEX = "claude", "codex"
DAYS = 14
TALKS = 20              # conversations that go to the model
OPENED = 120            # files opened at most: most of them may be a hub's or have no words of a person
SECONDS = 10            # the whole reading
EACH, ALL = 3000, 60_000   # characters of one conversation, of all of them
FIRST, SAID, REPLY = 800, 500, 700   # of the first request, of each of the last three messages, of the last answer
LAST = 3
HEAD, TAIL, CHUNK = 8 << 20, 16 << 20, 1 << 18   # bytes read from the start, from the end, at a time
RAW = 20_000            # characters of one message looked at from each end: the mask runs before the cut
UNPACKED = 64 << 20     # bytes of a compressed file

_CLAUDE_ID = re.compile(r"([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})\.jsonl")
_ROLLOUT = re.compile(r"rollout-\d{4}-\d\d-\d\dT\d\d-\d\d-\d\d-([0-9a-fA-F-]{36})(?:_[0-9a-fA-F-]{36})?\.jsonl(?:\.zst)?")
_HUBS = re.compile(r"\s*\[hub:m\d+")   # the core's label (core/forms.MARKER): the conversation is a hub's session
# what Claude Code, Codex and the editors put into a message beside the person's words: whole blocks go
_SERVICE = (("system-reminder", "ide_opened_file", "ide_selection", "ide_diagnostics", "bash-input", "bash-stdout",
                      "bash-stderr", "local-command-stdout", "local-command-stderr", "local-command-caveat", "command-name",
                      "command-message", "command-contents", "task-notification", "environment_context", "user_instructions",
                      "skill", "turn_aborted", "subagent_notification", "user_shell_command", "attached_files",
                      "teammate-message", "user-prompt-submit-hook", "tool_result"))
_BLOCK = re.compile(rf"<({'|'.join(_SERVICE)})(?:\s[^<>]*)?>.*?(?:</\1>|\Z)", re.S)
_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.S)
_FENCE = re.compile(r"(?ms)^[ \t]*(`{3,}|~{3,}).*?(?:^[ \t]*\1[`~]*[ \t]*$|\Z)")   # code, a command's output, a file
_NOT_WORDS = ("[Request interrupted", "Caveat: The messages below", "This session is being continued from a previous",
              "# AGENTS.md instructions", "API Error", "Please continue the conversation from where we left")


def _own_folder(env, name, usual, state_dir):
    """The program's folder of the person: the one their environment names, but never the hub's own inside its state (the
    hub gives it to its processes), else the usual one in the home folder."""
    got = env.get(name)
    return got if got and not _under(got, state_dir) else os.path.join(_home(env), usual)


def claude_roots(state_dir, env=None):
    """hub.json claude_config_dir puts its folder into the variable and keeps what stood there (catalog.pin_claude_dir):
    that folder may be the person's or the hub's own, so both are looked in - a hub's conversations are told anyway."""
    env = os.environ if env is None else env
    found = [_own_folder(e, "CLAUDE_CONFIG_DIR", ".claude", state_dir) for e in (
        env, {**env, "CLAUDE_CONFIG_DIR": env.get(catalog.OWNER_CLAUDE_DIR, env.get("CLAUDE_CONFIG_DIR"))})]
    return [os.path.join(f, "projects") for f in dict.fromkeys(found)]


def codex_root(state_dir, env=None):
    return os.path.join(_own_folder(os.environ if env is None else env, "CODEX_HOME", ".codex", state_dir), "sessions")


def _home(env):
    return env.get("HOME") or os.path.expanduser("~")


def _plain(path):
    return os.path.normcase(os.path.normpath(path)).replace("\\", "/").rstrip("/")


def _under(path, top):
    """path is top or lies inside it, by the names as written."""
    a, b = _plain(path), _plain(top)
    return a == b or a.startswith(b + "/")


def hub_folders(state_dir):
    """The state folders of the hubs of this machine: what works inside them is a hub's, not the person's."""
    from core import instance
    found = [state_dir, instance.main_state()]
    try:
        found += [e.get("state") for e in (*instance.entries(), *instance.siblings())]
    except (OSError, ValueError):
        pass
    return sorted({f for f in found if isinstance(f, str) and f})


# --- before the press: names and dates --------------------------------------------------------------------------------

def _entries(path):
    """The entries of a real folder (a link to one is not opened)."""
    try:
        with os.scandir(path) as it:
            return list(it)
    except OSError:
        return []


def _folder(entry):
    try:
        return entry.is_dir(follow_symlinks=False) and not entry.is_junction()
    except OSError:
        return False


def _dated(entry):
    """mtime of a plain file, or None."""
    try:
        st = entry.stat(follow_symlinks=False)
    except OSError:
        return None
    return st.st_mtime if stat.S_ISREG(st.st_mode) and st.st_size else None


def _claude_files(root, hubs):
    from hosts import worktree
    within = lambda name, s: name == s or name.startswith(s + "-")   # noqa: E731
    own = [(worktree.slug(h), [worktree.slug(e.path) for e in _entries(os.path.dirname(h))]) for h in map(os.path.realpath, hubs)]

    def hubs_own(name):
        """In a hub's state folder by its slug, where "/" and "-" look alike: ~/hub-website beside a hub in ~/hub is not."""
        return any(within(name, s) and not any(x != s and within(x, s) and within(name, x) for x in beside) for s, beside in own)
    for folder in _entries(root):
        if not _folder(folder) or hubs_own(folder.name) or "--claude-worktrees-" in folder.name:
            continue
        for f in _entries(folder.path):
            m = _CLAUDE_ID.fullmatch(f.name)
            if m:
                yield f, m.group(1), folder.name


def _codex_files(root, since):
    """Codex keeps a day's conversations in a folder of the day they began, and one that goes on for weeks stays there:
    the folder's date tells nothing, the file's does. Years before the last one are not looked at."""
    year = time.gmtime(since).tm_year - 1
    for y in _entries(root):
        if not _folder(y) or not re.fullmatch(r"\d{4}", y.name) or int(y.name) < year:
            continue
        for m in filter(_folder, _entries(y.path)):
            for d in filter(_folder, _entries(m.path)):
                for f in _entries(d.path):
                    got = _ROLLOUT.fullmatch(f.name)
                    if got:
                        yield f, got.group(1), None


def listed(service, state_dir, now=None, env=None, own=()):
    """[{path, id, mtime, slug}] of the conversations changed in the last DAYS, the newest first; own - the ids of this
    hub's sessions. No file is opened."""
    now = time.time() if now is None else now
    since = now - DAYS * 86400
    files = [x for root in claude_roots(state_dir, env) for x in _claude_files(root, hub_folders(state_dir))] if service == CLAUDE \
        else _codex_files(codex_root(state_dir, env), since)
    out, own = {}, set(own)
    for f, cid, slug in files:
        at = _dated(f)
        if at is None or at < since or cid in own:
            continue
        if cid not in out or at > out[cid]["mtime"]:   # a reverted Codex thread is several files of one conversation
            out[cid] = {"path": f.path, "id": cid, "mtime": min(at, now), "slug": slug}
    return sorted(out.values(), key=lambda r: -r["mtime"])


def any_there(service, state_dir, now=None, env=None, own=()):
    """Whether the page may offer to read them."""
    return bool(listed(service, state_dir, now, env, own))


# --- after the press --------------------------------------------------------------------------------------------------

class _Over(Exception):
    """The time of the reading is up."""


def _open(path):
    """The file for reading, never through a link and never a pipe put in its place."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode) or os.path.islink(path):
            raise OSError("not a plain file")
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def _unpacked(f):
    try:
        from compression import zstd   # Python 3.14, the hub's own runtime; without it a cold conversation is passed over
    except ImportError:
        raise OSError("compressed") from None
    try:
        return zstd.ZstdFile(f).read(UNPACKED)
    except (zstd.ZstdError, EOFError) as e:
        raise OSError("compressed") from e


def _record(line):
    if b'"user"' not in line and b'"assistant"' not in line and b'"session_meta"' not in line:
        return None
    try:
        got = json.loads(line)
    except (ValueError, RecursionError):
        return None
    return got if isinstance(got, dict) else None


def _forward(data, tick):
    for line in data.split(b"\n"):
        tick()
        yield line


def _backward(f, size, tick):
    """The whole lines of the file's end, the last one first."""
    at, rest, stop = size, b"", max(0, size - TAIL)
    while at > stop:
        tick()
        step = min(CHUNK, at - stop)
        at -= step
        f.seek(at)
        lines = (f.read(step) + rest).split(b"\n")
        rest = lines[0]
        yield from reversed(lines[1:])
    if at == 0:
        yield rest


def words(text):
    """A person's own words out of a message: without the blocks the programs put in, code and the mask's secrets."""
    text = str(text or "")
    args = _ARGS.search(text) if "<command-name>" in text else None
    if args:   # a slash command: what was typed after its name
        text = args.group(1)
    text = _BLOCK.sub("", text)
    text = re.sub(r"[ \t]+", " ", _FENCE.sub(" […] ", text)).strip()
    return "" if text.startswith(_NOT_WORDS) or not re.search(r"\w", text) else text


def cut(text, limit):
    """At most limit characters, the start and the end of a long text; masked before the cut, so that no half of a key
    is left which the mask would not know."""
    if len(text) > 2 * RAW:
        text = text[:RAW] + " … " + text[-RAW:]
    text = redact.mask(text)
    if len(text) <= limit:
        return text
    tail = limit // 3
    return text[:limit - tail - 3].rstrip() + " … " + text[-tail:].lstrip()


def _parts(content, kinds):
    if isinstance(content, str):
        return content
    if not isinstance(content, list) or any(isinstance(p, dict) and p.get("type") == "tool_result" for p in content):
        return ""
    return "\n".join(str(p.get("text") or "") for p in content if isinstance(p, dict) and p.get("type") in kinds)


def _claude_line(rec):
    """(who, words) of a line of Claude Code's file, or None."""
    who = rec.get("type")
    if who not in ("user", "assistant") or rec.get("isSidechain") or rec.get("isMeta") or rec.get("isCompactSummary") \
            or rec.get("isVisibleInTranscriptOnly") or rec.get("isApiErrorMessage"):
        return None
    message = rec.get("message") if isinstance(rec.get("message"), dict) else {}
    return who, _parts(message.get("content"), ("text",))


def _codex_line(rec):
    p = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
    if rec.get("type") != "response_item" or p.get("type") != "message" or p.get("role") not in ("user", "assistant"):
        return None
    marks = p.get("internal_chat_message_metadata_passthrough")
    kinds = marks.get("content_item_kinds") if isinstance(marks, dict) else None
    if p["role"] == "user" and isinstance(kinds, list) and kinds and "user.text" not in kinds:
        return None   # what Codex itself put in the person's place
    return p["role"], _parts(p.get("content"), ("input_text", "output_text", "text"))


def _claude_of_program(rec):
    """The conversation is a program's or a hub's: a headless run, a helper's."""
    return str(rec.get("entrypoint")).startswith("sdk-") or bool(rec.get("agentId"))


def _codex_of_program(meta):
    if meta.get("source") not in (None, "cli", "vscode") and not (
            isinstance(meta.get("source"), dict) and "custom" in meta["source"]):
        return True
    return meta.get("thread_source") not in (None, "user") or bool(meta.get("parent_thread_id"))


def _start(lines, service):
    """(the first request, the folder) from the lines of the file's start; the request "" - no person's words, a program's
    or a hub's conversation."""
    folder, line = None, _claude_line if service == CLAUDE else _codex_line
    for rec in filter(None, map(_record, lines)):
        if rec.get("type") == "session_meta" and folder is None:
            meta = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
            if _codex_of_program(meta):
                break
            folder = meta.get("cwd")
        got = line(rec)
        if not got:
            continue
        folder = folder or rec.get("cwd")
        if service == CLAUDE and _claude_of_program(rec) or got[0] == "user" and _HUBS.match(got[1]):
            break
        said = words(got[1]) if got[0] == "user" else ""
        if said:
            return said, folder
    return "", folder


def _stamp(rec):
    try:
        return datetime.datetime.fromisoformat(str(rec.get("timestamp")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _end(lines, service):
    """([(who, words)]: the last LAST messages of the person and the last answer, in their order; when the last of it was)."""
    line = _claude_line if service == CLAUDE else _codex_line
    keep, mine, reply, at = [], 0, False, None
    for rec in filter(None, map(_record, lines)):
        got = line(rec)
        said = words(got[1]) if got else ""
        if not said:
            continue
        mine += got[0] == "user"
        if got[0] == "user" and mine <= LAST or got[0] == "assistant" and not reply:
            keep.append((got[0], said))
            at = at or _stamp(rec)
        reply = reply or got[0] == "assistant"
        if mine >= LAST and reply or mine > 4 * LAST:   # an answer far above: the messages after it are what matters
            break
    return keep[::-1], at


def _talk(rec, service, tick):
    """One conversation as the model will see it, or None."""
    with _open(rec["path"]) as f:
        if rec["path"].endswith(".zst"):
            data = _unpacked(f)
            first, folder = _start(_forward(data, tick), service)
            last = _end(reversed(data.split(b"\n")), service) if first else None
        else:
            size = os.fstat(f.fileno()).st_size
            first, folder = _start(_forward(f.read(min(size, HEAD)), tick), service)
            last = _end(_backward(f, size, tick), service) if first else None
    if last is None or not isinstance(folder, str) or not folder:
        return None
    said, at = last
    if said and said[0] == ("user", first):
        said = said[1:]   # a short conversation: its first request is among the last messages
    return {"id": rec["id"], "folder": folder, "at": min(at or rec["mtime"], rec["mtime"]), "first": cut(first, FIRST),
            "said": [(who, cut(text, REPLY if who == "assistant" else SAID)) for who, text in said]}


def _copy(folder):
    from hosts import worktree
    p = _plain(folder) + "/"
    return "/.claude/worktrees/" in p or "/.codex/worktrees/" in p or worktree.is_copy(folder)


def size_of(talk):
    return len(talk["first"]) + sum(len(t) for _, t in talk["said"])


def read(service, state_dir, now=None, env=None, own=(), clock=time.monotonic):
    """[{id, folder, at, first, said: [(who, text)]}] - what the person allowed to read, the newest first."""
    now = time.time() if now is None else now
    until, hubs = clock() + SECONDS, hub_folders(state_dir)

    def tick():
        if clock() > until:
            raise _Over
    out, total = [], 0
    for rec in listed(service, state_dir, now, env, own)[:OPENED]:
        try:
            tick()
            talk = _talk(rec, service, tick)
        except _Over:
            break
        except (OSError, MemoryError):
            continue
        if talk is None or talk["at"] < now - DAYS * 86400 or _copy(talk["folder"]) \
                or any(_under(talk["folder"], h) for h in hubs):
            continue
        total += size_of(talk)
        if total > ALL:
            break
        out.append(talk)
        if len(out) >= TALKS:
            break
    return out
