#!/usr/bin/env python3
"""The record of what still moves under a redraw of the page (tools/page_steady.json), for tests/test_page_steady.py.

  python3 tools/page_steady.py            walk the page and take the names that no longer move off the record
  python3 tools/page_steady.py --grow     write down the new ones too (a new way of the walk, not a new blink)

The walk needs Chrome and node, about a minute."""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "tools", "page_steady.json")
OUT = "HUB_TEST_STEADY_OUT"   # a folder: the walk writes what it saw there instead of comparing
EMPTY = ("flow", "browsers")   # the addresses that only lead to another screen


def load():
    with open(PATH, encoding="utf-8") as f:
        return json.load(f)


def compare(had, moves, builds):
    """(what is not on the record, what the record has for nothing)."""
    new = [f"{x} — {at}" for x, at in sorted(moves.items()) if x not in had["moves"]]
    new += [f"builds with nothing new: {f} — {at}" for f, at in sorted(builds.items()) if f not in had["builds"]]
    gone = [x for x in had["moves"] if x not in moves] + [f"builds with nothing new: {f}" for f in had["builds"] if f not in builds]
    return new, gone


def check(test, name, moves, builds):
    out = os.environ.get(OUT)
    if out:
        with open(os.path.join(out, name + ".json"), "w", encoding="utf-8") as f:
            json.dump({"moves": moves, "builds": builds}, f)
        return
    new, gone = compare(load()[name], moves, builds)
    test.assertEqual(new, [], "an element is put in anew under a redraw, or a file builds what has not changed:\n" + "\n".join(new))
    test.assertEqual(gone, [], "no longer moves — python3 tools/page_steady.py takes it off the record:\n" + "\n".join(gone))


def main(argv):
    grow = "--grow" in argv
    with tempfile.TemporaryDirectory() as d:
        runs = [subprocess.Popen([sys.executable, "-m", "unittest", f"tests.test_page_steady.Walk.{t}"], cwd=ROOT, env={**os.environ, OUT: d})
                for t in ("test_clean", "test_classic", "test_clean_on_a_phone")]
        if any([r.wait() for r in runs]):
            return 1
        had = load() if os.path.exists(PATH) else {}
        now = {}
        for n in ("clean", "classic", "phone"):
            with open(os.path.join(d, n + ".json"), encoding="utf-8") as f:
                got = json.load(f)
            was = had.get(n, {"moves": [], "builds": []})
            now[n] = {k: sorted(x for x in got[k] if grow or x in was[k]) for k in ("moves", "builds")}
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(now, f, indent=1)
        f.write("\n")
    print({n: {k: len(v) for k, v in r.items()} for n, r in now.items()})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
