"""What a critic may read (core/critic.py raises the critic, core/criticroute.py asks here before each request).

A critic reads the draft, the --evidence files and the folder it was given (--dir, else the asking session's own) and
nothing else. This module only names that list, by real paths; it is held by the engine's own means, not by the critic's
prompt: on Claude by the critic's hook (hooks/critic_guard.py), on Codex by its sandbox (hosts/codex_critic.py).

Paths are compared by the files themselves (samefile), not by letters: a link, `..`, another letter case on macOS and
Windows are the same folder. Only light imports here: the critic's hook takes this file on every tool call."""
import json
import os
import re
import unicodedata

from core import runtime

READ_ENV = "HUB_CRITIC_READ"   # the list of a Claude critic, set at its launch, read by its hook
TOO_WIDE = "{} is too wide for a critic: it holds the home folder, conversations or keys — name a narrower one"
CLOSED = "{} is closed to a critic: conversations, keys or the hub's own data lie there — name another one"
VERSION = 2                   # of the list's meaning: a conversation from an earlier one is not continued


def real(path):
    return os.path.realpath(os.path.expanduser(str(path)))


def same(a, b):
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        return os.path.normcase(a) == os.path.normcase(b)


def below(path, root):
    """The names that lead from root down to the real path ([] — root itself), or None: it does not lie there. Both are
    followed to the end; a path not there yet is judged by its nearest folder that is."""
    path, root, names = real(path), real(root), []
    while not same(path, root):
        up = os.path.dirname(path)
        if up == path:
            return None
        names.insert(0, os.path.basename(path))
        path = up
    return names


def inside(path, root):
    """Whether the real path is root or lies under it."""
    return below(path, root) is not None


def itself(path):
    """Whether a real path of the list is still one: replaced by a link since then, it leads elsewhere and opens nothing."""
    return real(path) == path


def allowed(path, roots):
    """Whether a critic with this list may read the path."""
    return any(itself(r) and inside(path, r) for r in roots)


# --- places never given ----------------------------------------------------------------------------------------------

# The hub's state folder is closed whole: its journal, keys, sign-ins and what modules keep. Open in it is only where
# sessions work and leave what a critic is asked about: folder -> how many levels under it have to be named, since the
# levels above hold many sessions' things. 0 — the folder itself is one session's. A new folder the core starts sessions
# in goes here (tests/test_critic_scope.Places takes them from the code that makes them).
COPIES, LAYERS = "worktrees", "layers"
OPEN = {"agent-dev": 0, "hub-home": 0, "own": 0, "plugins-dev": 0, "sandbox": 0,
        "agents": 1, "attachments": 1, "direction-repos": 1, "directions": 1, LAYERS: 1, "specs": 1, "tasks": 1,
        "workspaces": 1, COPIES: 2}   # worktrees/<repo id>/<copy>, an instance's — under its @<instance>


def _claude_dirs():
    """Claude Code's folders: the usual one and the one this machine names."""
    return [os.path.join(os.path.expanduser("~"), ".claude"), *filter(None, [os.environ.get("CLAUDE_CONFIG_DIR")])]


def _left_by_session(path):
    """Whether the path is a file Claude Code keeps beside the conversations for its session to read: a long output of a
    command (<conversation>/tool-results/…) or a note of its memory. Sessions name them as evidence; one such file is
    open, no folder and no conversation."""
    names = next(filter(None, (below(path, os.path.join(c, "projects")) for c in _claude_dirs())), None) or []
    return os.path.isfile(path) and (len(names) > 2 and names[1] == "memory" or len(names) > 3 and names[2] == "tool-results")


HOME_KEYS = (".ssh", ".gnupg", ".aws", ".codex", ".claude.json", ".netrc", ".git-credentials", ".config/git/credentials",
             ".config/gh", ".config/gcloud", ".azure", ".kube", ".docker/config.json", ".npmrc", ".pypirc",
             "Library/Keychains")
# in Claude Code's folder: the conversations, what was typed and pasted, the files it changed, copies of its settings
CLAUDE_KEYS = ("projects", ".credentials.json", ".claude.json", "history.jsonl", "paste-cache", "file-history", "backups",
               "sessions", "session-env", "shell-snapshots")


def _keys():
    """Conversations, keys and sign-ins outside the hubs' state folders."""
    home = os.path.expanduser("~")
    out = [os.path.join(home, *p.split("/")) for p in HOME_KEYS]
    out += [os.path.join(claude, n) for claude in _claude_dirs() for n in CLAUDE_KEYS]
    return out + [os.environ[k] for k in ("CODEX_HOME", "HUB_CONFIG") if os.environ.get(k)]


def _hubs(state):
    """(state folders, settings folders) of the hubs of this machine: this one, the main one, the others beside it."""
    import platforms   # not at the top: the hook takes this file on every tool call
    from core import catalog, instance
    states = [state, instance.main_state(), *(e["state"] for e in (*instance.siblings(), *instance.entries()))]
    states = list(dict.fromkeys(filter(None, states)))
    configs = [catalog.config_dir(), platforms.current.config_dir(), *(instance.config_dir(s) for s in states)]
    return states, list(dict.fromkeys(filter(None, configs)))


def _left_by_work(path, names):
    """Whether the path (names — from the state folder down) is a file a command leaves for its session to show: the
    output of a run (runs/<id>/out.log) or a proof (proof/…: a frame, a recording). Such a file is open, the folder is
    not: beside a run's output stand its command and its processes."""
    if not os.path.isfile(path):
        return False
    return len(names) > 1 and names[0] == "proof" or len(names) == 3 and (names[0], names[2]) == ("runs", "out.log")


def _shut_in_state(path, state):
    """Whether the path is a closed part of the state folder."""
    names = below(path, state)
    if names is None:
        return False
    if _left_by_work(path, names):
        return False
    top = next((p for p in OPEN if names and same(os.path.join(state, names[0]), os.path.join(state, p))), None)
    if top is None:
        return True
    under = names[1:]
    if top == COPIES and len(under) > 1 and under[1].startswith("@"):
        del under[1]
    if top == LAYERS and len(under) == 1 and not os.path.isdir(path):
        return True   # an installed version's record beside its folder: a delivery key may stand in it
    return len(under) < OPEN[top]


def refused(path, state_dir=None):
    """Why a critic does not get this file or folder, or None. Judged by its real path: one that holds the home folder,
    the hub's state or keys is too wide, one that lies in a closed place is closed."""
    states, configs = _hubs(state_dir or os.environ.get("HUB_STATE_DIR"))
    keys = [*_keys(), *configs]
    if os.path.isdir(path) and any(inside(c, path) for c in (os.path.expanduser("~"), *keys, *states)):
        return TOO_WIDE.format(path)
    if any(inside(path, c) for c in keys) and not _left_by_session(path) or any(_shut_in_state(path, s) for s in states):
        return CLOSED.format(path)
    return None


def empty(state_dir):
    """The core's own empty folder: where a critic with no folder of its own works."""
    import platforms   # not at the top: the hook takes this file on every tool call
    path = os.path.join(state_dir, "critics", "empty")
    platforms.current.makedirs_private(path)
    return real(path)


def place(folder, state_dir):
    """The folder a critic process starts in: its own, or the empty one when it is gone or not given — never the home
    folder, where other sessions start then (hosts/common.existing_cwd). One replaced by a link since the request is gone
    too."""
    if folder and os.path.isdir(folder) and itself(folder) and not refused(folder, state_dir):
        return folder
    return empty(state_dir)


def readable(cwd, dirs, state_dir):
    """The whole list of a critic at its launch, the same for both engines: its folder, the files and folders of its
    request. One no longer given — of a critic made by an earlier core, or replaced by a link since — is dropped."""
    out = [cwd]
    for d in dirs or ():
        if d not in out and os.path.exists(d) and itself(d) and not refused(d, state_dir):
            out.append(d)
    return out


# --- a worktree's history --------------------------------------------------------------------------------------------

def _line(path, start=""):
    """The one line of a git's pointer file after its start, or ""."""
    if not os.path.isfile(path):   # a pipe would hold the core
        return ""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            text = f.read(4096)
    except OSError:
        return ""
    return text[len(start):].strip("\r\n") if text.startswith(start) else ""


def history(folder, state_dir=None):
    """The git folder a worktree shares with its repo (<repo>/.git), or None: without it git does not work there. The
    worktree's own .git is a file a session may write, so its word is not enough: the git folder it names has to keep a
    record of this very worktree, which only `git worktree add` or one who writes to that folder makes, look like a git
    folder, and be open to a critic as any folder is. The repo's other files are not in it. Read by hand, no git is run."""
    link = os.path.join(real(folder), ".git")
    said = "" if os.path.islink(link) else _line(link, "gitdir: ")
    if not said:
        return None   # a repo with its .git inside, a subfolder of one, or no repo
    own = real(os.path.join(os.path.dirname(link), said))
    back, up = _line(os.path.join(own, "gitdir")), _line(os.path.join(own, "commondir"))
    if not back or not up:
        return None   # a submodule has no such record
    common = real(os.path.join(own, up))
    if not (same(os.path.join(own, back), link) and same(os.path.dirname(own), os.path.join(common, "worktrees"))
            and os.path.isfile(os.path.join(common, "HEAD"))
            and all(os.path.isdir(os.path.join(common, n)) for n in ("objects", "refs"))):
        return None
    return None if refused(common, state_dir) else common


# --- one request -----------------------------------------------------------------------------------------------------

def _works_in(req):
    """The folder a request is about. One that is gone is not promised to the critic: the session works in the folder the
    host starts it in then (its copy's repo, or home), and that one is judged; in place of --dir there is none."""
    folder = req.get("folder")
    if not folder or os.path.isdir(folder):
        return folder
    if req.get("dir"):
        return None
    from hosts import common   # not at the top: the hook takes this file on every tool call
    return common.existing_cwd(folder)


def request(req, state_dir=None):
    """What a request opens: {draft, evidence, folder, dirs, history, empty, why}. folder — --dir as given; without it the
    asking session's own, or the empty one (empty: true) for a session that works in a folder not given; dirs — the
    files beside it; history — the git folder of a folder that is a worktree, for a critic that can run git; why — the
    request cannot be taken: a file or a folder named in it is closed or too wide. No state_dir — a daemon of an earlier
    version took core/criticroute during an update: the hub's own."""
    state_dir = state_dir or runtime.state_dir()
    files = [real(req["draft"]), *(real(p) for p in req.get("evidence") or [])]
    named, folder = bool(req.get("dir")), req.get("folder")
    why = next(filter(None, (refused(p, state_dir) for p in [*files, *([folder] if named and folder else [])])), None)
    folder = _works_in(req)
    none = not folder or not named and refused(folder, state_dir) is not None
    if none:
        folder = empty(state_dir)
    elif os.path.isdir(folder):
        folder = real(folder)
    return {"draft": files[0], "evidence": files[1:], "folder": folder, "empty": none, "history": history(folder, state_dir),
            "dirs": sorted({p for p in files if not inside(p, folder)}), "why": why}


def beside(scope, engine):
    """What a critic on this engine reads besides its folder: the files and, where it has a shell to run git in (Codex),
    the history. A Claude critic only reads files: the git folder would tell it nothing and stays closed."""
    return sorted({*scope["dirs"], *([scope["history"]] if scope["history"] and engine == "codex" else [])})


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


def own_output(session, transcript):
    """[the folder where Claude Code puts the long answers of this very conversation, and tells the critic to read them
    there]: <project>/<session>/tool-results beside its <project>/<session>.jsonl. Both come from Claude Code with the
    call, not from the critic; they do not fit each other — []. Held as any folder of the list is: put in its place, or
    in it, a link opens nothing."""
    if not (isinstance(session, str) and isinstance(transcript, str) and re.fullmatch(r"[\w-]+", session)
            and os.path.isabs(transcript) and os.path.basename(transcript) == session + ".jsonl"):
        return []
    return [os.path.join(real(os.path.dirname(transcript)), session, "tool-results")]


def opens(path, roots):
    """allowed, for a path as a tool names it. Claude Code takes `..` out of the text before it follows a link, the system
    goes up from where the link leads; and it opens the name with its letters composed (NFC), which some systems tell
    apart. Every reading has to be open."""
    ways = {path, os.path.normpath(path)}
    return all(allowed(p, roots) for p in ways | {unicodedata.normalize("NFC", p) for p in ways})


def asked(tool, tool_input, cwd):
    """The path a reading tool would open: Read's file, Grep's and Glob's folder, with a Glob pattern's own fixed start.
    None — it cannot be told for sure (then the call is refused)."""
    path = tool_input.get("file_path") if tool == "Read" else tool_input.get("path") or cwd
    fixed = _fixed(tool, tool_input.get({"Glob": "pattern", "Grep": "glob"}.get(tool, "")) or "")
    if not path or fixed is None or not _plain(path) or _elsewhere(path):
        return None
    path = os.path.join(cwd or "", os.path.expanduser(path), fixed)   # a pattern may start in a link that leads outside
    return path if os.path.isabs(path) else None


def _fixed(tool, pattern):
    """The folder a pattern starts in by itself, before its first wildcard; None — it cannot be told for sure."""
    if not _plain(pattern) or ".." in pattern or pattern.startswith("~"):
        return None
    if tool == "Grep":
        pattern = pattern.lstrip("/\\")   # its glob counts from its folder, with a leading slash too
    elif _elsewhere(pattern):
        return None
    fixed = re.split(r"[*?\[{]", pattern, maxsplit=1)[0]   # not at a "!": to Claude Code it is a letter of a name
    return fixed if fixed == pattern else os.path.dirname(fixed)


def _elsewhere(path, paths=os.path):
    """A path Python and Claude Code take to different places: ~name (a user's home to one, a file's name to the other)
    and, on Windows, one that starts at a root with no drive (/c/work is C:\\work to Claude Code)."""
    if path.startswith("~"):
        return path[1:2] not in ("", "/", paths.sep)
    return paths.sep == "\\" and path[:1] in ("/", "\\") and not paths.splitdrive(path)[0]


def _plain(text):
    """Claude Code trims a path: what is judged here must be what it opens. So a path with a blank or an unseen character
    at an end is refused, whichever program cuts which (JavaScript's trim takes U+FEFF, Python's strip does not)."""
    return isinstance(text, str) and "\0" not in text and not any(map(_unseen, (text[:1], text[-1:])))


def _unseen(char):
    """A blank, a control or a format character, a lone surrogate, an unassigned one ("" — none)."""
    return bool(char) and (char.isspace() or unicodedata.category(char)[0] in "CZ")
