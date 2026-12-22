"""What a critic may read (core/critic.py raises the critic, core/criticroute.py asks here before each request).

A critic reads the draft, the --evidence files and the folder it was given (--dir, else the asking session's own) and
nothing else. This module only names that list, by real paths; it is held by the engine's own means, not by the critic's
prompt: on Claude by the critic's hook (hooks/critic_guard.py), on Codex by its sandbox (hosts/codex_critic.py).

Paths are compared by the files themselves (samefile), not by letters: a link, `..`, another letter case on macOS and
Windows are the same folder. Only light imports here: the critic's hook takes this file on every tool call."""
import json
import os
import re

READ_ENV = "HUB_CRITIC_READ"   # the list of a Claude critic, set at its launch, read by its hook
TOO_WIDE = "{} is too wide for a critic: it holds the home folder, conversations or keys — name a narrower one"
VERSION = 2                   # of the list's meaning: a conversation from an earlier one is not continued


def real(path):
    return os.path.realpath(os.path.expanduser(str(path)))


def same(a, b):
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        return os.path.normcase(a) == os.path.normcase(b)


def inside(path, root):
    """Whether the real path is root or lies under it. Both are followed to the end; a path not there yet is judged by
    its nearest folder that is."""
    path, root = real(path), real(root)
    while True:
        if same(path, root):
            return True
        up = os.path.dirname(path)
        if up == path:
            return False
        path = up


def allowed(path, roots):
    """Whether a critic with this list may read the path. roots are real paths already and stay as written: one
    replaced by a link since then leads elsewhere, so it opens nothing (its real path is no longer itself)."""
    return any(real(r) == r and inside(path, r) for r in roots)


# --- folders too wide to give ----------------------------------------------------------------------------------------

def _closed(state_dir):
    """Folders of conversations, the journal and keys: a critic gets neither them nor a folder that holds them."""
    home, state = os.path.expanduser("~"), state_dir or os.environ.get("HUB_STATE_DIR") or ""
    out = [os.path.join(home, *p) for p in ((".ssh",), (".gnupg",), (".aws",), (".codex",), (".claude", "projects"))]
    out += [os.path.join(state, p) for p in ("journal.jsonl", "journal-archive", "sessions", "codex-home", "spool",
                                             "secrets")] if state else []
    try:
        from core import catalog
        out.append(catalog.config_dir())   # hub.json: tokens
    except Exception:  # noqa: BLE001 — no settings folder known
        pass
    return out


def wide(folder, state_dir=None):
    """Whether a folder is too wide for a critic: the home folder, one above it, one with the hub's journal, sessions'
    conversations or keys in it (or inside those)."""
    if inside(os.path.expanduser("~"), folder):
        return True
    return any(inside(c, folder) or inside(folder, c) for c in _closed(state_dir))


def empty(state_dir):
    """The core's own empty folder: where a critic with no folder of its own works."""
    import platforms   # not at the top: the hook takes this file on every tool call
    path = os.path.join(state_dir, "critics", "empty")
    platforms.current.makedirs_private(path)
    return real(path)


def place(folder, state_dir):
    """The folder a critic process starts in: its own, or the empty one when it is gone or too wide — never the home
    folder, where other sessions start then (hosts/common.existing_cwd)."""
    if folder and os.path.isdir(folder) and not wide(folder, state_dir):
        return real(folder)
    return empty(state_dir)


def readable(cwd, dirs, state_dir):
    """The whole list of a critic at its launch: its folder, the files and folders of its request. A folder too wide —
    of a critic made by an earlier core — is dropped."""
    out = [cwd]
    for d in dirs or ():
        if d not in out and os.path.exists(d) and not (os.path.isdir(d) and wide(d, state_dir)):
            out.append(d)
    return out


# --- one request -----------------------------------------------------------------------------------------------------

def request(req, state_dir):
    """What a request opens: {draft, evidence, folder, dirs, empty, why}. folder — --dir as given; without it the asking
    session's own, or the empty one (empty: true) for a session that works in a folder too wide; dirs — the files and
    folders beside it; why — the request cannot be taken: a folder named in it is too wide."""
    files = [real(req["draft"]), *(real(p) for p in req.get("evidence") or [])]
    named, folder = bool(req.get("dir")), req.get("folder")
    shut = next((p for p in [*files, *([folder] if named else [])] if os.path.isdir(p) and wide(p, state_dir)), None)
    none = not folder or not named and wide(folder, state_dir)
    if none:
        folder = empty(state_dir)
    elif os.path.isdir(folder):
        folder = real(folder)
    return {"draft": files[0], "evidence": files[1:], "folder": folder, "empty": none,
            "dirs": sorted({p for p in files if not inside(p, folder)}), "why": shut and TOO_WIDE.format(shut)}


# --- the Claude critic's hook ----------------------------------------------------------------------------------------

def claude_env(cwd, dirs, state_dir):
    """The environment of a Claude critic: its list for the hook; no memory of the folder's other conversations; an
    @path in the text stays text (Claude Code would put the file in with no tool call, so past the hook)."""
    return {READ_ENV: json.dumps(readable(cwd, dirs, state_dir)), "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
            "CLAUDE_CODE_DISABLE_FILE_MENTIONS": "1"}


def roots_of(env):
    """The list the launch gave; none or a broken one — nothing is open."""
    try:
        roots = json.loads(env.get(READ_ENV) or "[]")
    except ValueError:
        return []
    return [r for r in roots if isinstance(r, str) and os.path.isabs(r)] if isinstance(roots, list) else []


def asked(tool, tool_input, cwd):
    """The path a reading tool would open: Read's file, Grep's and Glob's folder, with a Glob pattern's own fixed start.
    None — it cannot be told for sure (then the call is refused)."""
    path = tool_input.get("file_path") if tool == "Read" else tool_input.get("path") or cwd
    pattern = tool_input.get({"Glob": "pattern", "Grep": "glob"}.get(tool, "")) or ""
    if not path or not _plain(path) or not _plain(pattern) or ".." in pattern or pattern.startswith("~"):
        return None
    fixed = re.split(r"[*?\[{!]", pattern, maxsplit=1)[0]
    fixed = fixed if fixed == pattern else os.path.dirname(fixed)
    if tool == "Grep":
        fixed = fixed.lstrip("/\\")   # its glob counts from its folder, with a leading slash too
    path = os.path.join(cwd or "", os.path.expanduser(path), fixed)   # a pattern may start in a link that leads outside
    return path if os.path.isabs(path) else None


def _plain(text):
    """Claude Code trims a path: what is judged here must be what it opens."""
    return isinstance(text, str) and text == text.strip() and "\0" not in text
