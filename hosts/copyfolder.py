"""The folder of an executor's copy for hosts/worktree.prepare: a half copy git did not finish is made again, a folder git
no longer knows moves to the kept files (hosts/orphancopy), and a missing one is added (`git worktree add`). Apart from
hosts/worktree for its size (tools/code_size.py); it calls the names there through the module, so a test that patches
worktree._add or worktree._git patches them here too."""
import os
import re
import subprocess

from core import coretext
from hosts import orphancopy, worktree

BLOCK = 4096   # bytes: a file takes at least one block of the disk (ext4, APFS, NTFS)
POINTER = range(100, 201)   # bytes: the size of a Git LFS pointer blob (the spec's three lines: about 130)
LFS = b"version https://git-lfs.github.com/spec/v1\n"
LFS_SIZE = re.compile(rb"^size (\d+)$", re.M)
LFS_OID = re.compile(rb"^oid sha256:([0-9a-f]{64})$", re.M)


def make(top, here, path, info, from_main, name, state, clouds):
    """The copy's folder for prepare -> (made: the branch created here and its start, for _drop_half if the rest fails —
    None when the copy was there; the refusal or None)."""
    branch, note = info["branch"], None
    # the previous git was killed halfway (a hub restart in the middle of checkout): the record is locked "initializing"; redo it
    if worktree._redo_or_unlock(top, path):
        worktree._drop_half(top, path)   # keeping the branch: its commit is HEAD, add will take it
    elif os.path.lexists(path):   # a folder git no longer knows goes to the kept files
        note, err = orphancopy.clear(top, path, name, info, state, clouds)
        if err:
            return None, err
        if note:
            info["checks"].append([note, True])
    if os.path.exists(path):
        return None, None
    worktree.hide_copies(top)
    worktree._note_repo(path, top)
    # a branch from origin without a local one: git creates its own, tracking it
    has_branch = info.get("keep_branch") or worktree._git(top, "rev-parse", "--verify", "--quiet", branch)[0] == 0
    start = None if has_branch else worktree._start(here, from_main, info)
    err = worktree._add(top, path, branch, has_branch, start)
    if err and note:   # the refusal is all the caller records: where the files went goes with it
        err = coretext.join(err, "; ", note)
    return (None, err) if err else ((None if has_branch else branch, start), None)


def _blocks(size):
    return -(-size // BLOCK) * BLOCK


def checkout_bytes(top, rev):
    """Bytes the files of the commit rev take checked out, each rounded up to a block, a Git LFS pointer as the file it
    names when the checkout smudges it (_pointed); None when git does not say (no such commit here: a branch only on
    origin) or would download to say: a partial clone (`clone --filter`) fetches a missing blob to tell its size. None
    for a sparse checkout too: `git worktree add` copies its patterns, the copy writes only part of the tree."""
    try:
        if worktree._git(top, "config", "--get", "extensions.partialClone")[0] == 0:
            return None
        if worktree._git(top, "config", "--get", "--bool", "core.sparseCheckout")[1].strip() == "true":
            return None
        code, out, _ = worktree._git(top, "ls-tree", "-r", "-l", "-z", rev, raw=True)
    except (OSError, subprocess.SubprocessError):
        return None
    if code != 0:
        return None
    total, small = 0, {}
    for entry in out.split("\0"):
        head = entry.split("\t", 1)[0].split()
        if len(head) != 4 or not head[3].isdigit():   # a submodule's size is "-"
            continue
        if int(head[3]) in POINTER:
            small[head[2]] = small.get(head[2], 0) + 1
        else:
            total += _blocks(int(head[3]))
    # a blob at several paths: a file at each, its LFS object downloaded into the store once
    return total + sum(_blocks(file) * small[sha] + store for sha, (file, store) in _pointed(top, list(small)).items())


def _pointed(top, shas):
    """{sha: (bytes of its file, bytes its LFS object adds to the store)} of small blobs (`git cat-file --batch`): a Git
    LFS pointer the checkout smudges as the file it names (_lfs_bytes), one it does not smudge (git-lfs not set up,
    skipping) as itself; git that does not answer — each as the biggest pointer."""
    sizes = dict.fromkeys(shas, (POINTER.stop, 0))
    if not shas:
        return sizes
    try:
        code, out, _ = worktree._git(top, "cat-file", "--batch", binary=True, input="".join(f"{s}\n" for s in shas).encode())
    except (OSError, subprocess.SubprocessError):
        return sizes
    out = out if code == 0 else b""
    smudged = LFS in out and _smudged(top)
    try:
        common = worktree.common_dir(top) if smudged else None   # None: no store known, every object is downloaded
    except (OSError, subprocess.SubprocessError):
        common = None
    try:
        for sha, body in _blobs(out):
            sizes[sha] = _lfs_bytes(body, common) if smudged and body.startswith(LFS) else (len(body), 0)
    except ValueError:   # an output cut short: the rest stay the biggest pointer
        pass
    return sizes


def _blobs(out):
    """(sha, content) of each blob in the output of `git cat-file --batch` ("<sha> blob <size>", the content, a newline);
    "<sha> missing" is skipped: it stays the biggest pointer."""
    at = 0
    while at < len(out):
        nl = out.index(b"\n", at)
        head = out[at:nl].split()
        if len(head) < 3 or head[1] != b"blob":
            at = nl + 1
            continue
        size = int(head[2])
        yield head[0].decode("ascii"), out[nl + 1:nl + 1 + size]
        at = nl + 2 + size


def _smudged(top):
    """Whether a checkout here writes the files Git LFS pointers name: git-lfs's filter is set up and not told to skip
    (GIT_LFS_SKIP_SMUDGE, `git lfs install --skip-smudge`: `--skip` in the filter). git that does not answer — yes: a
    count too high, not one that lets the disk fill."""
    if os.environ.get("GIT_LFS_SKIP_SMUDGE", "0") not in ("", "0"):
        return False
    try:
        values = worktree._git(top, "config", "--get-regexp", r"^filter\.lfs\.(smudge|process)$")[1]
    except (OSError, subprocess.SubprocessError):
        return True
    return bool(values) and "--skip" not in values


def _lfs_bytes(body, common):
    """(file, store) of a smudged pointer: the size it names, and that again when its object is not in the repo's LFS
    store yet (<git-common-dir>/lfs/objects; common None — not known): the smudge downloads it there first."""
    size, oid = LFS_SIZE.search(body), LFS_OID.search(body)
    if not size:
        return len(body), 0
    oid = oid.group(1).decode("ascii") if oid else ""
    stored = common and oid and os.path.isfile(os.path.join(common, "lfs", "objects", oid[:2], oid[2:4], oid))
    return int(size.group(1)), 0 if stored else int(size.group(1))


def room(top, path, branch, has_branch, start):
    """None — there is room for a new copy at path (of the existing branch, else of start: HEAD when None), on the disk
    of its nearest existing folder (in the repo or, for a repo in a synced folder, under the hub's state): its checkout
    and ADD_MIN_FREE after it. Otherwise DISK_FULL. Measured every time: a tree of 60 000 files is listed in a fraction
    of a second, and a free space that looks big is no proof against a bigger checkout.
    2026-12: a constant 512 MB was less than a big repo's checkout; git filled the disk, and the hub's own journal could
    not be written. An unreadable disk is not a full one, a checkout git does not measure counts as nothing: git will say."""
    disk = worktree.nearest(path)
    free = worktree.free_space(disk)
    if free is None:
        return None
    rev = branch if has_branch else start or "HEAD"
    if free >= worktree.ADD_MIN_FREE and free >= worktree.ADD_MIN_FREE + (checkout_bytes(top, rev) or 0):
        return None
    return worktree.disk_full(disk, free)
