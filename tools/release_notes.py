#!/usr/bin/env python3
"""The text of a GitHub release: the CHANGES.md items since the previous release, as they are (each item of someone else's
pull request already ends with its "thanks: @login" line, so there is no list of names here).

    tools/release_notes.py <tag> --repo <git folder or address> [--out <file>]

The tag's own CHANGES.md against the one of the nearest lower release tag of the repository (tools/release.py notes() — the
text of the tag message); no earlier release — the last day. A folder is read as it is, an address is cloned bare into a
temporary folder first. The text goes to --out (it is what `tools/package/upload.py <repo> <tag> <files> --notes <file>`
takes) or to the screen. Stdlib only."""
import argparse
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools import release  # noqa: E402


def of(repo, tag):
    """The release text of the tag in a git folder; a tag that is no release number or not there — release.Refused."""
    number = release.number(tag)
    if not number:
        raise release.Refused(f"{tag}: not a release number vX.Y.Z")
    current = release.git(repo, "show", f"refs/tags/{tag}:CHANGES.md", check=False)
    if not current:
        raise release.Refused(f"{tag}: no CHANGES.md at the tag of {repo}")
    before = [name for num, name, _ in release.releases(repo) if num < number]
    return release.notes(current, release.git(repo, "show", f"refs/tags/{before[-1]}:CHANGES.md", check=False) if before else "")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="release_notes.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("tag")
    ap.add_argument("--repo", required=True, help="a git folder, or an address to clone bare")
    ap.add_argument("--out", help="write the text here (default: the screen)")
    a = ap.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="release-notes-") as tmp:
        repo = a.repo
        try:
            if not os.path.isdir(repo):
                repo = os.path.join(tmp, "repo.git")
                release.git(tmp, "clone", "-q", "--bare", a.repo, repo)
            text = of(repo, a.tag)
        except release.Refused as e:
            print(f"release_notes.py: {e}", file=sys.stderr)
            return e.code
    if a.out:
        with open(a.out, "w", encoding="utf-8", newline="") as f:   # no \r\n on Windows: the body is the same everywhere
            f.write(text + "\n")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
