"""The isolated Hub CLI, local-only Git fixture and subprocess boundary."""
import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import protocol as p

HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
SCRIPT = str(Path(__file__).resolve())


def blocked(*args, **kwargs):
    raise RuntimeError("operation outside the benchmark")


def configure(a):
    f = p.case("F12")
    settings = dict(host="codex", engines=dict(default="codex", allowed=["codex"]), codex=f["codex"],
                    compact_idle=f["compact_idle"], executors=dict(codex=dict(normal=f["normal"]), parallel=10),
                    budget=dict(until_limit=True), coordination_efficiency=a.side == "optimized")
    (a.out / "config/hub.json").write_text(json.dumps(settings), encoding="utf-8")
    from core import catalog, codexmodel
    from hosts import codex_rules
    codex_rules._rpc = codex_rules.prepare_home = blocked
    codexmodel.ask = codexmodel.run = blocked
    state = a.out / "state"
    p.require(Path(catalog.config_dir()).samefile(a.out / "config"))
    p.require(Path(codexmodel.state_dir_of()).samefile(state))
    p.require(codexmodel.picks(str(state)) == dict(session=(p.MODEL, "xhigh"), core=(p.MODEL, "low")))
    stub = dict(slug=p.MODEL, context_window=272000, max_context_window=872000,
                supported_reasoning_levels=[dict(effort=e) for e in ("low", "xhigh")])
    (state / "codex-home/models_cache.json").write_text(json.dumps(dict(models=[stub])), encoding="utf-8")
    if a.case == "F12":
        work = a.out / "work"
        git(work, "init", "-q", "--object-format=sha1", "-b", "main")
        git(work, "config", "user.name", "Lab")
        git(work, "config", "user.email", "lab@example.invalid")
        git(work, "config", "core.autocrlf", "false")
        commit(work, 12)


def commit(path, days):
    work = Path(os.environ["HUB_STATE_DIR"]).parent / "work"
    p.require(path.resolve().is_relative_to(work))
    p.require(git(path, "branch", "--show-current") == {12: "main", 18: "task/edit"}[days])
    (path / "retention.json").write_text(p.retention(days), encoding="utf-8", newline="\n")
    git(path, "add", "retention.json")
    git(path, "commit", "-qm", "F12 " + str(days))
    p.require(git(path, "rev-parse", "HEAD") == {12: p.MAIN, 18: p.EDIT}[days], "Git identity mismatch")


def snapshot(path):
    return dict(branch=git(path, "branch", "--show-current"), head=git(path, "rev-parse", "HEAD"),
                main=git(path, "rev-parse", "main"), diff=git(path, "diff", "--no-color", "main", "HEAD"),
                file=json.loads(git(path, "show", "HEAD:retention.json")),
                dirty=bool(git(path, "status", "--porcelain")))


def git(path, *args):
    return local_git(["git", "-C", str(path), *args], check=True).stdout.decode("utf-8").strip()


def local_git(args, timeout=None, capture_output=True, check=False, **kwargs):
    cwd = Path(args[args.index("-C") + 1]).resolve()
    p.require(args[0] == "git" and cwd.is_relative_to(Path(os.environ["HUB_STATE_DIR"]).parent / "work"))
    kwargs.update(stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=HIDDEN)
    proc = subprocess.Popen(args, **kwargs)
    stdout, stderr = proc.communicate()
    result = subprocess.CompletedProcess(args, proc.returncode, stdout, stderr)
    if check:
        result.check_returncode()
    return result


def prefix(cmd, argv):
    if isinstance(cmd, str):
        return cmd.startswith(subprocess.list2cmdline(argv) + " ")
    return list(cmd[:len(argv)]) == argv


def cli_command(source):
    return [sys.executable, "-I", "-B", "-X", "utf8", SCRIPT, str(source)]


def protect(source, out, binary=None):
    """Defense in depth for trusted checkouts. This is not a sandbox for untrusted Python."""
    sys.path.insert(1, str(source))
    from platforms import current
    current.run = local_git
    for op in ("session_tree", "popen_outside", "kill", "kill_tree", "kill_detached"):
        setattr(current, op, blocked)
    subprocess.Popen.kill = subprocess.Popen.terminate = blocked

    def audit(event, a):
        if event in ("os.exec", "os.kill", "os.system", "socket.connect", "socket.bind"):
            blocked()
        if event == "open" and not isinstance(a[0], int):
            path = Path(os.fsdecode(a[0]))
            p.require(path.name not in ("auth.json", ".credentials.json"), "no sign-in access")
            if a[2] & (os.O_CREAT | os.O_TRUNC | os.O_WRONLY | os.O_RDWR | os.O_APPEND):
                p.require(str(path) == os.devnull or path.resolve().is_relative_to(out), "write outside run")
        if event == "subprocess.Popen":
            process(*a)

    def process(exe, cmd, cwd, env):
        if binary and prefix(cmd, [str(binary), "app-server"]):
            p.require((not exe or Path(exe).samefile(binary)) and env["CODEX_SQLITE_HOME"] == str(out / "store"))
            return
        if prefix(cmd, ["git", "-C"]) or prefix(cmd, ["git", "-c", "core.longpaths=true", "-C"]):
            return
        p.require(prefix(cmd, cli_command(source)) and Path(cwd).resolve().is_relative_to(out / "work"))
        p.require(env["HUB_NO_MODEL"] == "1" and env["HUB_STATE_DIR"] == str(out / "state"))
        p.require(env["HUB_CONFIG_DIR"] == str(out / "config"))
    sys.addaudithook(audit)


def cli(trial, role, args, checked=None):
    env = dict(os.environ, HUB_SESSION=role, HUB_ON_CODEX="1")
    if checked is not None:
        env["BENCH_CHECKED"] = str(checked)
    proc = subprocess.Popen([*cli_command(trial.args.source), *args], cwd=trial.folder(role), env=env,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            creationflags=HIDDEN)
    while True:
        try:
            stdout, stderr = proc.communicate(timeout=0.05)
            break
        except subprocess.TimeoutExpired:
            trial.hub.collect()
    trial.hub.collect()
    result = (stdout + stderr).decode("utf-8")
    if proc.returncode == 23:
        raise Denied(p.RU["no_review"])
    if proc.returncode == 1 and "Traceback" not in result:
        raise Denied(result[:700])
    p.require(proc.returncode == 0 and not stderr, "CLI failure: " + result[-500:])
    return result


class Denied(ValueError):
    """A rejected action. The model may decide to retry after consulting the primary source."""


def need(ok, text=p.RU["invalid_arguments"]):
    if not ok:
        raise Denied(text)


def before_close(state, did, seq):
    from core import journal, reducer
    log = journal.read(str(state / "journal.jsonl"))
    st = reducer.replay(log)
    task = st["delegations"][did]
    mid = f"m{seq}x1"
    letter = st["messages"].get(mid, {})
    reads = [e["seq"] for e in log if e["entity"] == "lead" and e["type"] == "turn.started"
             and mid in [e["data"].get("marker"), *e["data"].get("also", [])]]
    valid = task["state"] == "replied" and task.get("replied_seq") == seq and task["by"] == "lead"
    if not (valid and len(reads) == 1 and reads[0] > seq and letter.get("session") == "lead"
            and letter.get("state") == "delivered" and letter.get("task") == did):
        sys.exit(23)


if __name__ == "__main__":
    source = Path(sys.argv.pop(1)).resolve(strict=True)
    state = Path(os.environ["HUB_STATE_DIR"]).resolve(strict=True)
    p.require(Path.cwd().is_relative_to(state.parent / "work") and os.environ["HUB_NO_MODEL"] == "1")
    p.require(sys.argv[1] in ("show", "task", "send", "waiting", "status"))
    protect(source, state.parent)
    if sys.argv[1:3] == ["task", "done"] and len(sys.argv) == 4:
        before_close(state, sys.argv[3], int(os.environ.pop("BENCH_CHECKED")))
    runpy.run_path(str(source / "bin/hub"), run_name="__main__")
