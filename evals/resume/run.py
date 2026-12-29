#!/usr/bin/env python3
"""How well «Continue where you left off» (core/resumescan.py, core/resumepick.py) finds what was left unfinished: made-up
conversations are written to a home folder of the run as the program writes them, read by the core's own reading and gone
through by the real model.

    evals/resume/run.py [--service claude|codex] [--runs 3] [--jobs 6] [--model M] [--lang en] [--story WORDS]

Counted over a whole pass of the stories: found - of what is unfinished; extra - offered although it is finished or was
never begun; wrong folder - offered in a folder of another conversation (must be 0). The goal: 0 wrong, at least 8 of 10
found, at most 1 extra. Claude runs as the caller's own `claude`; Codex as this hub's critic does (its CODEX_HOME)."""
import argparse
import concurrent.futures
import contextlib
import importlib.util
import os
import shutil
import sys
import tempfile
import time
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]
from core import codexmodel, modelcall, realclaude, resumepick, resumescan  # noqa: E402
from stories import STORIES  # noqa: E402
_spec = importlib.util.spec_from_file_location("talks", os.path.join(sys.path[0], "tests", "fakes", "talks.py"))
talks = importlib.util.module_from_spec(_spec)   # by its file: the package `tests` turns the live model off
_spec.loader.exec_module(talks)

NOW = time.time()


def disk(home, story, service):
    for folder, days, words, *more in story:
        path = os.path.join(home, *folder.split("/"))
        turns = [("assistant" if n % 2 else "user", w) for n, w in enumerate(words)]
        talks.WRITE[service](home, path, NOW - days * 86400, turns)
        if not (more and more[0].get("gone")):
            os.makedirs(path, exist_ok=True)


def codex_ask(prompt, text, model, schema, tokens, timeout, state_dir=None, by=None):
    """codexmodel.ask as this hub's critic starts Codex: its own CODEX_HOME, no saved thread, the shell off. (The core's
    call also waits for its hook to be trusted there, which a hub on Claude has no need to set up.)"""
    from hosts import codex_set
    state = codexmodel.state_dir_of(None)
    model = codexmodel.picks(state)["session"][0] or resumepick.codex_model(state)
    got, spent = codexmodel.run([codexmodel.binary()], text, prompt, schema, model, "medium", timeout,
                                codexmodel.env(state), extra=codex_set.core_model_args())
    return {"json": got, "usd": None, "model": f"{model} ({spent[0]}+{spent[1]} tokens)"}


@contextlib.contextmanager
def programs():
    """`claude` of the caller (in a hub's session - its wrapper, which knows the sign-in), and Codex as above."""
    with mock.patch.object(realclaude, "find", return_value=os.environ.get("EVAL_CLAUDE") or shutil.which("claude")), \
            mock.patch("modules.watch.watch.model_env", lambda **kw: dict(os.environ)), \
            mock.patch.object(modelcall, "call_codex", codex_ask):
        yield


def one(n, a):
    name, story, want = STORIES[n]
    home = tempfile.mkdtemp(prefix="resume-eval-")
    try:
        disk(home, story, a.service)
        got = resumescan.read(a.service, os.path.join(home, ".hub-core"), NOW, {"HOME": home})
        began = time.monotonic()
        deals, gone, spent = resumepick.pick(a.service, got, a.lang, NOW, cfg={"model": a.model}, home=home) if got else ([], [], {})
        return {**score(name, home, story, want, deals, gone, a.lang == "en"), "usd": spent.get("usd") or 0, "model": spent.get("model"),
                "s": time.monotonic() - began}
    except resumepick.Failed as e:
        return {"name": name, "want": len(want), "found": 0, "extra": 0, "wrong": 0, "said": [f"FAILED: {e.code}"], "usd": e.usd or 0,
                "model": None, "s": 0}
    finally:
        shutil.rmtree(home, ignore_errors=True)


def score(name, home, story, want, deals, gone, words=True):
    """words False - another language than the stories' keywords: by the folder alone, the lines are read by eye."""
    rel = lambda p: os.path.relpath(p, home).replace(os.sep, "/")   # noqa: E731
    lost = {f for f, _, _, *more in story if more and more[0].get("gone")}
    left, found, extra = [w for w in want], 0, 0
    for folder, said in [(rel(d["folder"]), f"{d['do']} {d['was']}".casefold()) for d in deals] + [(rel(g), "") for g in gone]:
        hit = next((w for w in left if w[0] == folder and (folder in lost or not words or any(k in said for k in w[1].split()))), None)
        found, extra = found + bool(hit), extra + (not hit)
        if hit:
            left.remove(hit)
    wrong = sum(rel(d["folder"]) not in {f for f, *_ in story} or rel(d["folder"]) in lost for d in deals)
    return {"name": name, "want": len(want), "found": found, "extra": extra, "wrong": wrong,
            "said": [f"{d['label']}: {d['do']} | {d['was']}" for d in deals] + [f"gone: {rel(g)}" for g in gone]}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--service", choices=("claude", "codex"), default="claude")
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--jobs", type=int, default=6)
    p.add_argument("--model", help="Claude's model; none - what a session of a new hub runs on")
    p.add_argument("--lang", default="en")
    p.add_argument("--story", help="only the stories whose name holds these words")
    a = p.parse_args()
    which = [n for n, s in enumerate(STORIES) if not a.story or a.story in s[0]]
    total, bad = 0.0, False
    with programs(), concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        done = [[pool.submit(one, n, a) for n in which] for _ in range(a.runs)]
        for r, jobs in enumerate(done, 1):
            got = [j.result() for j in jobs]
            want, found, extra, wrong = (sum(g[k] for g in got) for k in ("want", "found", "extra", "wrong"))
            usd = sum(g["usd"] for g in got)
            total += usd
            ok = not wrong and extra <= 1 and found >= 0.8 * want
            bad |= not ok
            print(f"run {r}: found {found} of {want}, extra {extra}, wrong folder {wrong}, ${usd:.2f}, slowest {max(g['s'] for g in got):.0f} s, "
                  f"{next((g['model'] for g in got if g['model']), None)}: {'OK' if ok else 'BELOW THE GOAL'}")
            for g in got:
                if r == 1 or g["found"] < g["want"] or g["extra"] or g["wrong"]:
                    print(f"  {'ok ' if g['found'] == g['want'] and not g['extra'] else 'BAD'} {g['name']}: {' / '.join(g['said']) or 'nothing'}")
    print(f"${total:.2f} in all")
    return bad


if __name__ == "__main__":
    sys.exit(main())
