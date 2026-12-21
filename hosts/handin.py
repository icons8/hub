"""Git evidence for branch hand-in and repeated unmerged results."""
import hashlib
import json
import os
import stat
import subprocess


MERGE_BYTES = 8 << 20
MERGE_FILES = 128


def _merge_stat(path):
    s = os.lstat(path)
    if stat.S_ISLNK(s.st_mode) or getattr(s, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError
    return s


def _merge_path(root, rel):
    """No links, including a Windows junction in an intermediate component."""
    path = root
    entry = _merge_stat(path)
    for part in rel.decode("utf-8").split("/"):
        if part in ("", ".", "..") or os.path.basename(part) != part or os.path.splitdrive(part)[0]:
            raise ValueError
        path = os.path.join(path, part)
        entry = _merge_stat(path)
    return path, entry


def _merge_file(root, rel, deleted, left):
    """Check the opened file against the directory entry before reading it, and both again afterwards."""
    try:
        path, before = _merge_path(root, rel)
    except FileNotFoundError:
        if deleted:
            return b""
        raise
    if deleted or not stat.S_ISREG(before.st_mode) or before.st_size > left:
        raise ValueError

    def identity(s):
        return s.st_dev, s.st_ino, s.st_mode, s.st_size, s.st_mtime_ns

    def unchanged(old, now):
        # Windows Python can give different ctimes for lstat and fstat. Compare like with like.
        return identity(old) == identity(now) and old.st_ctime_ns == now.st_ctime_ns

    flags = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with open(path, "rb", opener=lambda name, mode: os.open(name, mode | flags)) as f:
        opened = os.fstat(f.fileno())
        if identity(opened) != identity(before):
            raise ValueError
        content = f.read(before.st_size + 1)
        if (len(content) != before.st_size or not unchanged(opened, os.fstat(f.fileno()))
                or not unchanged(before, _merge_stat(path))):
            raise ValueError
    return content


def _changed_paths(changes):
    return ([r[2:-1] for r in changes if r.startswith(b"? ") and r.endswith(b"/")])


def _merge_snapshot(info, timeout, hand_in=False):
    """The refs, copy and index seen by git. Porcelain v2 includes the index blob ids and modes but only
    status letters for unstaged edits and names for new files. Keep those paths in the worker for _merge_digest."""
    from hosts import worktree
    repo, path = info["repo"], info["path"]
    branch, base = info["branch"], info["base"]
    root = _merge_stat(path)

    def read(cwd, *args):
        code, out, err = worktree._git(cwd, *args, binary=True, timeout=timeout)
        if code or err:
            raise ValueError
        return out

    common, head, target = read(repo, "rev-parse", "--git-common-dir", f"refs/heads/{branch}",
                                f"refs/heads/{base}").decode("utf-8").splitlines()
    top, shared, gitdir = read(path, "rev-parse", "--show-toplevel", "--git-common-dir",
                               "--absolute-git-dir").decode("utf-8").splitlines()
    if not os.path.samefile(top, path) or not os.path.samefile(os.path.join(repo, common), os.path.join(path, shared)):
        return None
    if os.path.lexists(os.path.join(gitdir, "index.lock")):
        return None

    def status(untracked):
        raw = read(path, "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false", "status", "--porcelain=v2",
                   "-z", "--branch", "--no-ahead-behind", "--no-renames", "--untracked-files=" + untracked,
                   "--ignore-submodules=none", "--", ":(top,exclude).claude/worktrees")
        if len(raw) > 1 << 20 or not raw.endswith(b"\0"):
            raise ValueError
        entries = raw[:-1].split(b"\0")
        if entries[:2] != [f"# branch.oid {head}".encode(), f"# branch.head {branch}".encode()]:
            raise ValueError
        changes = [r for r in entries[2:] if not r.startswith(b"# branch.")]
        if len(changes) > MERGE_FILES:
            raise ValueError
        return raw, changes

    raw, changes = status("normal")
    # Don't ask git to expand a huge new directory. Count entries only, then let git exclude ignored files.
    folders = _changed_paths(changes)
    if folders:
        left = MERGE_FILES
        while folders:
            rel = folders.pop()
            with os.scandir(_merge_path(path, rel)[0]) as entries:
                for entry in entries:
                    left -= 1
                    if left < 0:
                        return None
                    if stat.S_ISDIR(_merge_stat(entry.path).st_mode):
                        folders.append(rel + b"/" + entry.name.encode("utf-8"))
        raw, changes = status("all")
    identity = [top, gitdir, root.st_dev, root.st_ino, branch, head, base, target]
    if hand_in:
        if changes or flow_owner(path) != info["flow_owner"] or any(
                os.path.lexists(os.path.join(gitdir, k)) for k in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD",
                                                                   "rebase-merge", "rebase-apply", "sequencer",
                                                                   "BISECT_LOG", "HEAD.lock")):
            return None
        return dict(head=head, target=target, fingerprint=hashlib.sha256(json.dumps(identity).encode() + raw).hexdigest())
    return hashlib.sha256(json.dumps(identity).encode() + b"\0" + raw).digest(), changes


def flow_owner(path):
    """Bind the physical copy and its hub mark, including an unmarked single-hub checkout."""
    from hosts import worktree
    folder = worktree._copy_gitdir(path)
    if not folder:
        raise ValueError("not a linked copy")
    mark = worktree.owner_of(path)
    if mark is None and os.path.lexists(os.path.join(folder, worktree.OWNER_MARK)):
        raise ValueError("unreadable copy owner")
    root = _merge_stat(path)
    identity = [os.path.realpath(folder), root.st_dev, root.st_ino, mark]
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def flow_stamp(info):
    """Cheap invalidation between the worker and the tick, never positive evidence on its own."""
    from hosts import worktree
    try:
        path = info["path"]
        folder = worktree._copy_gitdir(path)
        common = os.path.dirname(os.path.dirname(folder))
        paths = [path, folder, os.path.join(folder, "HEAD"), os.path.join(folder, "index"),
                 os.path.join(common, "packed-refs"),
                 *(os.path.join(common, "refs", "heads", info[k]) for k in ("branch", "base"))]
        stamps = [flow_owner(path)]
        for item in paths:
            try:
                s = _merge_stat(item)
                stamps.append((s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns))
            except FileNotFoundError:
                stamps.append(None)
        return stamps
    except (OSError, ValueError, KeyError, TypeError):
        return None


def flow_proof(info, timeout=10):
    """Only a stable, clean, attached checkout counts. Always use actual Git refs, even for a pushed branch."""
    from hosts import worktree
    try:
        before = _merge_snapshot(info, timeout, hand_in=True)
        if not before or not worktree.ancestor(info["repo"], info["flow_start"], before["head"]):
            return None
        code, count, err = worktree._git(info["repo"], "rev-list", "--count", before["target"] + ".." + before["head"],
                                timeout=timeout)
        if not code and not err and count.isdigit() and before == _merge_snapshot(info, timeout, hand_in=True):
            return dict(before, ahead=int(count))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        pass
    return None


def _merge_digest(path, snapshot):
    meta, changes = snapshot
    digest = hashlib.sha256(meta)
    left = MERGE_BYTES
    for record in changes:
        if record.startswith(b"? "):
            rel, deleted = record[2:], False
        elif record.startswith(b"1 "):
            _, xy, sub, _, _, _, _, _, rel = record.split(b" ", 8)
            if sub != b"N...":
                return None   # a submodule's own changes are not in this report
            deleted = b"D" in xy
        else:
            return None   # conflicts or a format we don't understand
        content = _merge_file(path, rel, deleted, left)
        left -= len(content)
        digest.update(hashlib.sha256(content).digest())
    return digest.hexdigest()


def merge_check(info, timeout=10):
    """Bracket the original merge check: a racing or incomplete snapshot cannot suppress a known warning.
    Only a failure of merged itself is a reason for the daemon to retry instead of recording the verdict."""
    from hosts import worktree
    try:
        before = _merge_snapshot(info, timeout)
        digest = _merge_digest(info["path"], before) if before else None
    except Exception:   # noqa: BLE001 — optional evidence must never take down the merge check
        digest = None
    ahead, dirty, err = worktree.merged(info, timeout)
    if (ahead or dirty) and digest and bool(before[1]) == dirty:
        try:
            # Reverse order: the last git observation must also cover files created during the second read.
            if digest == _merge_digest(info["path"], before) and before == _merge_snapshot(info, timeout):
                return ahead, dirty, err, digest
        except Exception:   # noqa: BLE001 — a known warning without a fingerprint is still a warning
            pass
    return ahead, dirty, err, None
