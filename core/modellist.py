"""The models of each engine as the engine itself lists them (spec d3193556 §2): no model id, name or description of the
core's own. Codex — `model/list` of the hub's Codex (core/codexcli.fetch_models); Claude Code — the `models` of its
answer to the SDK's `initialize` (a short `claude -p` in the stream-json form: no turn, no model call). Each list is a
file in the state folder, read by whatever shows models — the model menu, «Settings», the critic, the CLI:

  <state>/codex-models.json   (the name and the form core/codexcli has kept since Codex came: a core of the previous
  <state>/claude-models.json   release reads the first and passes over the fields it does not know)
  {"ts": <when read>, "models": [{"id", "title", "description", "efforts", "notes", "effort", "default", "resolved"}]}

id — what a session's model is set to (codex/<id> for Codex, as the core names it; Claude's own value: an alias or a
full id); efforts — the levels the model takes, in the engine's order; notes — the engine's words for each level, when
it has them (Codex does, Claude Code does not); effort — the model's own default level, when the engine names one;
default — the engine's default model; resolved — the wire id an alias stands for now (Claude Code).

A list is read anew when it is older than FRESH or older than a file whose change may change it — the engine's program
(an update), its sign-in, the pool's active account (stale): the list of 06:33 that the first reading of a fresh Codex
folder gave before Codex fetched its catalog (d3193556 §1) lasts until the sign-in, not six hours. A failed or empty
reading keeps the list read before."""
import json
import os
import queue
import re
import subprocess
import threading
import time

from core import engines, modelcwd

FRESH = 15 * 60   # s; Codex keeps its own catalog for 5 min, a short process per engine every 15 min while a page is open
CLAUDE_FILE = "claude-models.json"
# a Claude model the list may name: an alias (opus, sonnet[1m]) or a full id; checked again by the fold's own rule
CLAUDE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:\-\[\]]{0,79}$")
EFFORT = re.compile(r"^[a-z][a-z0-9_-]{0,15}$")   # a level's form (the engine names it, the core only checks the form)
TIMEOUT = 30   # s for Claude Code's answer to initialize


def path(state_dir, engine):
    if engine == engines.CODEX:
        from core import codexcli
        return codexcli.models_path(state_dir)
    return os.path.join(state_dir, CLAUDE_FILE)


def read(state_dir, engine):
    """(models, when read) of an engine from its file; (None, None) — not read yet or broken."""
    if engine == engines.CODEX:
        from core import codexcli
        return codexcli.models(state_dir)
    try:
        with open(path(state_dir, engine), encoding="utf-8") as f:
            got = json.load(f)
        listed = [m for m in (entry(x, CLAUDE_ID) for x in got["models"]) if m]
        return (listed, float(got["ts"])) if listed else (None, None)
    except (OSError, ValueError, KeyError, TypeError):
        return None, None


def entry(m, form):
    """An entry of a file as write() puts it; anything else (a hand edit) is None."""
    if not isinstance(m, dict) or not isinstance(m.get("id"), str) or not form.match(m["id"]):
        return None
    text = lambda k: m[k] if isinstance(m.get(k), str) else None   # noqa: E731
    efforts = [e for e in (m.get("efforts") if isinstance(m.get("efforts"), list) else []) if isinstance(e, str)
               and EFFORT.match(e)]
    notes = m.get("notes") if isinstance(m.get("notes"), dict) else {}
    return {"id": m["id"], "title": text("title") or m["id"], "description": text("description"), "efforts": efforts,
            "notes": {e: v for e, v in notes.items() if e in efforts and isinstance(v, str)},
            "effort": text("effort"), "default": m.get("default") is True, "resolved": text("resolved")}


def write(state_dir, engine, models, account=None):
    """The list into its file through a replace (a reader never sees half of it); an empty one writes nothing. account —
    the pool's account it was read under (Claude Code's list is that account's: another one reads it anew, stale)."""
    if not models:
        return
    p = path(state_dir, engine)
    tmp = f"{p}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"ts": time.time(), "models": models, **({"account": account} if account else {})}, f,
                  ensure_ascii=False)
    os.replace(tmp, p)


def account_of(state_dir, engine):
    """The pool's account a list was read under (write's account), None — none named or no file."""
    try:
        with open(path(state_dir, engine), encoding="utf-8") as f:
            got = json.load(f).get("account")
        return got if isinstance(got, str) else None
    except (OSError, ValueError, AttributeError):
        return None


def sources(state_dir, engine):
    """The files whose change may change the engine's list: its program (an update; the real file behind a link — the
    standalone Codex moves its `current` link), its sign-in; for Codex the pool's active account (codex-active.json —
    Claude Code's is the account the list was read under, compared by the caller: stale's account)."""
    if engine == engines.CODEX:
        from core import codexcli
        from hosts.codex import codex_bin
        exe = codex_bin(state_dir)
        home = codexcli.home_of(state_dir)
        return [os.path.realpath(exe) if os.path.isabs(exe) else exe, os.path.join(home, "auth.json"),
                os.path.join(state_dir, codexcli.ACTIVE)]
    from core import catalog, realclaude
    exe = realclaude.find()
    return [os.path.realpath(exe) if exe and os.path.isabs(exe) else exe,
            os.path.join(catalog._claude_dir(), ".credentials.json"), os.path.join(catalog.config_dir(), "accounts.json")]


def stale(state_dir, engine, ts, now=None, account=None):
    """Whether a list read at ts is to be read anew: none, older than FRESH, older than one of its sources, or read under
    another pool account than `account` (the active one now; None — not compared)."""
    now = time.time() if now is None else now
    if not ts or now - ts > FRESH:
        return True
    if account is not None and account != account_of(state_dir, engine):
        return True
    for p in sources(state_dir, engine):
        try:
            if p and os.path.getmtime(p) > ts:
                return True
        except OSError:
            continue
    return False


def fetch(state_dir, engine, account=None):
    """Read the engine's list now and keep it -> the list ([] — nothing read; the file stays as it was)."""
    if engine == engines.CODEX:
        from core import codexcli
        return codexcli.fetch_models(state_dir)
    got = fetch_claude(account=account)
    write(state_dir, engine, got, account)
    return got


# the levels weaker to stronger, as both engines name them (Codex: none…ultra; Claude Code: low…max)
ORDER = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")


def fit(levels, effort):
    """The level to run a model with: the wanted one if the model has it (or its levels are unknown), else the strongest
    it has that is not stronger, else its weakest; a word that is no level (a hand edit, a typo) — None: the engine's own
    default, not silently its weakest."""
    if not effort or not levels or effort in levels:
        return effort
    if effort not in ORDER:
        return None
    weaker = [e for e in levels if e in ORDER and ORDER.index(e) <= ORDER.index(effort)]
    return weaker[-1] if weaker else levels[0]


def known_levels(state_dir):
    """Every level a listed model of either engine takes, and Claude Code's levels before its list (catalog.EFFORTS),
    weaker to stronger: what a person may type (`hub session effort`) — the fold takes any word, a typo is caught here."""
    from core import catalog
    seen = set(catalog.EFFORTS)
    for engine in (engines.CLAUDE, engines.CODEX):
        seen.update(e for m in read(state_dir, engine)[0] or [] for e in m["efforts"])
    return sorted(seen, key=lambda e: (ORDER.index(e) if e in ORDER else len(ORDER), e))


def levels_of(state_dir, engine, model):
    """The levels a model takes by its engine's list (None — the list or the model unknown); no model — the engine's
    default model's."""
    listed = read(state_dir, engine)[0] or []
    own = next((m for m in listed if m["id"] == model or model and m.get("resolved") == model), None) if model else \
        next((m for m in listed if m["default"]), None)
    return (own or {}).get("efforts") or None


# --- Claude Code: the models of its answer to initialize -------------------------------------------------------------
def claude_command(exe):
    """A Claude Code that only answers the SDK's control requests: no tools, no MCP, no settings files, nothing kept."""
    return [exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--setting-sources", "", "--strict-mcp-config", "--tools", "", "--no-session-persistence"]


def claude_env(account=None):
    """The environment the hub's sessions sign in with (the owner's login and network, the pool's account — the core's
    own claude -p, modules/watch.model_env) and the model remap they have (ANTHROPIC_DEFAULT_*_MODEL…): the list is the
    one a session would see."""
    from core import catalog, ownclaude
    from modules.watch.watch import model_env
    full = {**os.environ, **catalog.user_env()}
    env = {**{k: v for k, v in full.items() if catalog.model_remap(k)}, **model_env(account=account)}
    return {**{k: v for k, v in env.items() if not k.startswith("HUB_")}, **ownclaude.ENV}


def fetch_claude(account=None, spawn=None, timeout=TIMEOUT):
    """Claude Code's models: one `initialize`, its answer, the process stopped -> [entry]. spawn(cmd, env) -> a process
    with stdin and stdout (tests); without one under HUB_NO_MODEL (the tests' own) — nothing is started."""
    if spawn is None:
        if os.environ.get("HUB_NO_MODEL"):
            return []
        from core import realclaude
        import platforms
        cmd, env = claude_command(realclaude.find()), claude_env(account)
        spawn_now = lambda: subprocess.Popen(  # noqa: E731
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            encoding="utf-8", errors="replace", cwd=modelcwd.folder(), env=env, **platforms.current.background())
    else:
        spawn_now = lambda: spawn(claude_command("claude"), {})   # noqa: E731
    try:
        p = spawn_now()
    except OSError:
        return []
    lines = queue.Queue()

    def pump():
        try:
            for line in p.stdout:
                lines.put(line)
        except (OSError, ValueError):
            pass
        lines.put(None)
    threading.Thread(target=pump, daemon=True).start()
    try:
        p.stdin.write(json.dumps({"type": "control_request", "request_id": "hub-models",
                                  "request": {"subtype": "initialize"}}) + "\n")
        p.stdin.flush()
        end = time.monotonic() + timeout
        while True:
            try:
                line = lines.get(timeout=max(0.0, end - time.monotonic()))
            except queue.Empty:
                return []
            if line is None:
                return []
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            res = msg.get("response") if isinstance(msg, dict) and msg.get("type") == "control_response" else None
            if isinstance(res, dict) and res.get("request_id") == "hub-models":
                return claude_models(res.get("response") if res.get("subtype") == "success" else None)
    except (OSError, ValueError):
        return []
    finally:
        try:
            p.kill()
            p.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass


def claude_models(answer):
    """initialize's answer -> [entry]: its models but the "default" row (the hub has a "Default" of its own; the model
    it stands for is marked default), the disabled ones and names out of form left out."""
    rows = (answer or {}).get("models") if isinstance(answer, dict) else None
    rows = [r for r in rows if isinstance(r, dict) and isinstance(r.get("value"), str)] if isinstance(rows, list) else []
    dflt = next((r.get("resolvedModel") for r in rows if r["value"] == "default"), None)
    out, seen = [], set()
    for r in rows:
        mid = r["value"]
        if mid == "default" or r.get("disabled") is True or not CLAUDE_ID.match(mid) or mid in seen:
            continue
        seen.add(mid)
        levels = r.get("supportedEffortLevels") if r.get("supportsEffort") is not False else []
        got = entry({"id": mid, "title": r.get("displayName"), "description": r.get("description"),
                     "efforts": levels if isinstance(levels, list) else [], "resolved": r.get("resolvedModel")},
                    CLAUDE_ID)
        got["default"] = bool(dflt) and r.get("resolvedModel") == dflt and not any(m["default"] for m in out)
        out.append(got)
    return out
