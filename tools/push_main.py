#!/usr/bin/env python3
"""The nightly of a repository with its own public history: the main copy's main goes to the open core's repository as
it is, and the main of the embed nested in it (core/embed.py, a repository of its own at embed/<name>) to the embed's
closed one — no snapshot, the commits themselves. All or nothing up to the first push.

  python3 tools/push_main.py <core-url> --embed <embed-url> [--check] [--no-suite]

- the main copy and the embed are clean, on main; the public main of each is in their history (a commit there that is
  not here — someone merged on GitHub — code 6: merge it here through the gate first);
- with new work in the core: the Claude Code the stable channel names written as CLAUDE_TESTED (tools/compat.py --pin;
  HUB_PIN_CLAUDE=<version> in the environment names a newer one by hand, and that one, marked so, stays over the
  next nightlies until stable passes it) and the contributors rebuilt (tools/contributors.py): what changed is one commit "Release metadata: …" before the
  checks — what goes out is what was checked; a new Claude Code alone sends nothing (hubs would restart onto an
  untested claude for nothing);
- the checks: new CHANGES.md lines under the day's heading (UTC; code 4) and the translations (tools/i18n.py check
  --release) first, a red one ends it at once; then three side by side: the leak gate over every commit the public main
  does not have and the tip as a tree (tools/leak_gate.py, in several processes), and the whole suite twice — on HEAD
  with the embed (the main copy's hub, a team build) and without it (an open hub; one after the other where the machine
  takes one full run at a time, core/testlock). Each says its result as it ends, all
  three are waited for, any red one refuses the push; a red suite is named with its tests, and the whole output of a
  red one is kept in logs/push_main/ of the state folder;
- the pushes: the embed first (nobody but the team's build reads it), then the core; never forced;
- published.json (tools/publish_state.py): sha and pub — HEAD, url, open, embed_url, embed_pub, embed_sha — the
  embed's HEAD (tools/release.py holds a release while the embed has commits after it).
--check runs the checks and sends nothing; the release metadata is not committed then (said).
Codes: 0 — pushed (checked with --check), 2 — wrong input, 3 — a check failed, 4 — CHANGES.md, 6 — a foreign commit,
11 — no Claude Code version for the pin."""
import argparse
import concurrent.futures
import contextlib
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools", "package")]
from core import appcode, embed as embeds, testlock  # noqa: E402
from tools import publish_state, release  # noqa: E402


class Refused(Exception):
    def __init__(self, text, code=3):
        super().__init__(text)
        self.code = code


def git(cwd, *args, check=True, data=None):
    r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       input=data, stdin=None if data is not None else subprocess.DEVNULL)
    if check and r.returncode:
        raise Refused(f"git {' '.join(args)} in {cwd}: {r.stderr.strip()[-300:]}")
    return r.stdout.strip() if check else r


SUITE_CORES = 8   # what a suite's processes take (tools/test.py jobs): the load does not show them yet as the gate starts


def gate(top, revs, beside=False):
    """beside — the suites start next to it."""
    from tools import leak_gate
    return leak_gate.range_problems(top, revs, workers=leak_gate.free_workers(kept=SUITE_CORES if beside else 0))


def translations(top):
    r = subprocess.run([sys.executable, os.path.join(top, "tools", "i18n.py"), "check", "--release"], cwd=top,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    return [] if r.returncode == 0 else ["translations: " + (r.stdout + r.stderr).strip()[-600:]]


def pin(tree):
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "compat.py"), "--pin", tree], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    if r.returncode:
        raise Refused(f"the Claude Code version for CLAUDE_TESTED is unknown: {(r.stderr or r.stdout).strip()[-300:]}", 11)


def credits(top):
    from tools import contributors
    contributors.write(top)


def log_path(what):
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    return os.path.join(release.state_dir(), "logs", "push_main", f"{stamp}-{what}.log")


def suite(tree, embed, sha=None, core="HEAD"):
    """The whole suite on the commit core of tree (push passes the one it gated and pushes: another session may move
    HEAD meanwhile), with the embed at sha (its HEAD by default: push passes the one it pushes) in embed/<name> or
    without one -> [what is red]."""
    import layer
    from tools import oss_open
    work = tempfile.mkdtemp(prefix="hub-push-suite-")
    try:
        out = os.path.join(work, "tree")
        layer.open_tree(tree, core, out, cut=False)
        if embed:
            # a repository of its own on main, as in the main copy: the tests tell a nested embed from one tracked in the
            # tree by its .git (a tracked one wants the move's shims, which the open history never had). No remote: a
            # git command of the suite in it reaches nothing outside
            dest = os.path.join(out, embeds.FOLDER, os.path.basename(embed))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            git(work, "clone", "-q", "--no-checkout", embed, dest)
            git(dest, "checkout", "-q", "-B", "main", sha or git(embed, "rev-parse", "HEAD"))
            git(dest, "remote", "remove", "origin")
            with open(os.path.join(out, ".git", "info", "exclude"), "a", encoding="utf-8") as f:
                f.write(f"/{embeds.FOLDER}/\n")   # nested, as in the main copy: not this repository's files
        which = "with" if embed else "without"
        return [f"{which} the embed: {x}" for x in oss_open.suite(out, log_path(f"{which}-embed"))]
    finally:
        appcode.remove_tree(work)


def remote_tip(cwd, url):
    """The commit url's main is at (fetched into cwd), or None: no main there yet."""
    r = git(cwd, "ls-remote", url, "refs/heads/main", check=False)
    if r.returncode:
        raise Refused(f"{url}: {r.stderr.strip()[-300:]}")
    if not r.stdout.strip():
        return None
    git(cwd, "fetch", "-q", url, "refs/heads/main")
    return git(cwd, "rev-parse", "FETCH_HEAD")


def ahead(cwd, tip, head):
    """The refusal when tip (a public main) has commits head has not, "" — it has none."""
    if not tip or git(cwd, "merge-base", "--is-ancestor", tip, head, check=False).returncode == 0:
        return ""
    lines = git(cwd, "log", "--format=  %h %an: %s", f"{head}..{tip}")
    return f"the public main of {cwd} has commits this main has not — merge them here through the gate first:\n{lines}"


def top_day(text):
    m = re.search(r"(?m)^## (\d{4}-\d{2}-\d{2})", text)
    return m.group(1) if m else None


def clean(cwd, what):
    if git(cwd, "status", "--porcelain", "--untracked-files=no"):
        raise Refused(f"{what} has uncommitted changes — commit first", 2)
    branch = git(cwd, "symbolic-ref", "--quiet", "--short", "HEAD", check=False).stdout.strip()
    if branch != "main":
        raise Refused(f"{what} is on {branch or 'a detached HEAD'}, not main", 2)


def metadata(top):
    """The Claude Code of the stable channel and the contributors into the working tree; what changed — committed.
    -> the commit's subject, or None."""
    pin(top)
    credits(top)
    names = set(git(top, "diff", "--name-only").splitlines())
    if not names:
        return None
    parts = []
    if "core/version.py" in names:
        m = re.search(r'^CLAUDE_TESTED = "([^"]+)"', open(os.path.join(top, "core", "version.py"), encoding="utf-8").read(),
                      re.M)
        parts.append(f"Claude Code {m.group(1) if m else '?'}")
    if names & {"README.md", "CONTRIBUTORS.md"}:
        parts.append("contributors")
    subject = "Release metadata: " + ", ".join(parts or ["refreshed"])
    git(top, "commit", "-q", "-a", "-F", "-", data=subject + "\n")
    return subject


def gate_kept(top, revs, beside):
    """The gate's problems, each named as the gate's; the list is kept as a red suite's output is."""
    bad = [f"the leak gate: {x}" for x in gate(top, revs, beside)]
    if bad:
        path = log_path("leak-gate")
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", errors="replace") as f:
                f.write("\n".join(bad) + "\n")
        except OSError as e:   # the refusal has the whole list anyway
            print(f"the leak gate's list is not saved: {e}", file=sys.stderr)
    return bad


def side_by_side(checks):
    """{name: a function giving what is red} at once -> everything red, in their order. Each result is said as it comes;
    a check that broke is red: what was not checked does not go."""
    began, red = time.monotonic(), {}
    with concurrent.futures.ThreadPoolExecutor(max(1, len(checks))) as pool:
        runs = {pool.submit(fn): name for name, fn in checks.items()}
        for run in concurrent.futures.as_completed(runs):
            name, broke = runs[run], run.exception()
            red[name] = [f"{name}: the check broke: {type(broke).__name__}: {broke}"] if broke else run.result()
            print(f"{name}: {'RED' if red[name] else 'green'}, {time.monotonic() - began:.0f} s"
                  + "".join(f"\n  {x}" for x in red[name]), flush=True)
    return [x for name in checks for x in red[name]]


def checked(repo, embed, head, embed_head, core_tip, new_core, run_suite):
    """The checks of what goes out: the core's head and the embed's -> [what is red]."""
    checks = {}
    if new_core:
        bad = translations(repo)
        if bad:
            return bad
        revs = [head] + ([f"^{core_tip}"] if core_tip else [])
        checks["the leak gate"] = lambda: gate_kept(repo, revs, run_suite)
    if run_suite:
        # one full run at a time on this machine (core/testlock, no test-lock.json): the second waits here, not in the
        # queue of tools/test.py, where its time limit would already run
        turn = contextlib.nullcontext() if testlock.settings() else threading.Lock()

        def tested(*args, **kw):
            with turn:
                return suite(repo, *args, **kw)
        checks["the suite with the embed"] = lambda: tested(embed, embed_head, head)
        checks["the suite without the embed"] = lambda: tested(None, core=head)
    else:
        print("the whole suite: NOT RUN (--no-suite)")
    return side_by_side(checks)


def push(core_url, embed_url, repo=ROOT, check=False, run_suite=True):
    roots = [d for _, d in embeds.roots(repo) if os.path.exists(os.path.join(d, ".git"))]
    if len(roots) != 1:
        raise Refused(f"{len(roots)} embeds in their own repository under {repo}/{embeds.FOLDER}: one is pushed", 2)
    embed = roots[0]
    clean(repo, "the main copy")
    clean(embed, "the embed")
    core_tip, embed_tip = remote_tip(repo, core_url), remote_tip(embed, embed_url)
    head, embed_head = git(repo, "rev-parse", "HEAD"), git(embed, "rev-parse", "HEAD")
    later = [x for x in (ahead(repo, core_tip, head), ahead(embed, embed_tip, embed_head)) if x]
    if later:
        raise Refused("\n".join(later), 6)
    new_core, new_embed = core_tip != head, embed_tip != embed_head
    if not (new_core or new_embed):
        print("nothing new in the core nor in the embed")
        return
    if new_core:
        old = git(repo, "show", f"{core_tip}:CHANGES.md", check=False).stdout if core_tip else ""
        now = git(repo, "show", "HEAD:CHANGES.md", check=False).stdout
        today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        if core_tip and old != now and top_day(now) != today:
            raise Refused(f'CHANGES.md: new entries are not under "## {today}" (the UTC day) — add the heading', 4)
        if check:
            print("the release metadata (Claude Code, contributors) is committed by the run without --check")
        else:
            made = metadata(repo)
            if made:
                head = git(repo, "rev-parse", "HEAD")
                print(f"committed: {made}")
    bad = checked(repo, embed, head, embed_head, core_tip, new_core, run_suite)
    if bad:
        raise Refused("not pushed:\n  " + "\n  ".join(bad))
    if check:
        print("the check passed, nothing sent")
        return
    if new_embed:
        git(embed, "push", "-q", embed_url, f"{embed_head}:refs/heads/main")   # what was tested, not a later HEAD
        print(f"pushed: the embed {embed_head[:12]} to {embed_url}")
    if new_core:
        # the gate ran above over this very range: the pre-push hook would archive every commit again; the sha the gate
        # and the suite saw, not a HEAD another session moved since
        git(repo, "push", "-q", "--no-verify", core_url, f"{head}:refs/heads/main")
        print(f"pushed: the core {head[:12]} to {core_url}")
    state = release.state_dir()
    mine = publish_state.address(state, repo)
    if mine and mine != core_url:
        print(f"the publishing state of this hub stays with {mine}; to move it here: git config hub.release-url {core_url}",
              file=sys.stderr)
        return
    publish_state.write(os.path.join(state, "published.json"), json.dumps(
        {"sha": head, "pub": head, "at": int(time.time()), "url": core_url, "open": True, "embed_url": embed_url,
         "embed_pub": embed_head, "embed_sha": embed_head}) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="push_main.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("url", help="the open core's repository")
    ap.add_argument("--embed", required=True, help="the embed's closed repository")
    ap.add_argument("--repo", default=ROOT, help=argparse.SUPPRESS)   # the main copy (tests)
    ap.add_argument("--check", action="store_true", help="the checks, nothing sent")
    ap.add_argument("--no-suite", action="store_true", help="without the whole suite (said)")
    a = ap.parse_args(argv)
    try:
        push(a.url, a.embed, os.path.abspath(a.repo), a.check, not a.no_suite)
    except Refused as e:
        print(str(e), file=sys.stderr)
        return e.code
    return 0


if __name__ == "__main__":
    sys.exit(main())
