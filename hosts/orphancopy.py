"""A copy's folder that git no longer knows — an orphan: <copies>/<name> with no .git in it and no record of it in
`git worktree list`. `git worktree add` failed (a full disk) and the hub died in the middle of removing the half copy, or
a cleanup was cut off after git had dropped the copy's link: the folder stays, and prepare took it for a made copy whose
checks failed on every try under that name (its root is the parent repo, no branch, not listed), nothing removed it.

Whose work is in it can't be told from the folder: a half checkout holds only the branch's files, but a session's copy
whose .git went holds what it had not committed. So the folder is not erased: it moves whole to the hub's kept files —
<state>/kept/<name>-<time>/files, kept.json beside it (as core/keptfiles: one disk, `os.replace` of the folder itself,
its contents are not copied — a full disk needs only a folder and a small note for it; a state on another disk — the
repo's <git-common-dir>/hub-kept). A rename does not walk into the folder: a link or a Windows junction in it moves as
itself, its target is not touched. A folder of nothing but empty folders is erased instead. The branch task/<name>
stays as git left it: prepare takes it as it takes a branch whose copy is gone (whose commits they are can't be told
either).

Left alone, as before: a folder git still lists (a half copy is _redo_or_unlock's), one with a .git of its own (another
repo's copy, a clone), one holding a linked working copy of another repository (git's record there names that place,
as core/keptfiles refuses), a link or a mount point in place of the copy or of an instance's @<space>, anything but a
folder right in the copies' folder (the copies' folder itself may be a link: the hub's copies live where it leads), a
folder git could not answer for, and one that cannot be moved now (a program stands in it on Windows): the refusal
names it, a full disk as a full disk. Another hub's copy is refused by prepare first when it knows it: by its mark (an
orphan has none: it is read through .git) or a live session there. An orphan of a hub of an earlier core under the
plain name, with no live session, is not told from this hub's own: it moves to this hub's kept files, not erased."""
import os

import platforms
from core.coretext import T
from hosts import worktree

MOVED = T("core.orphancopy.moved", "{path} had neither .git nor a record in git worktree list (a copy whose making or "
          "removal was cut off): its files were moved to {dest}")
LEFT = T("core.orphancopy.left", "{path} has neither .git nor a record in git worktree list, and its files could not be "
         "moved aside ({error}) — move or delete the folder, then run the task again")
NESTED = T("core.orphancopy.nested", "{path} has neither .git nor a record in git worktree list, and it holds a working "
           "copy of another repository ({file}): moving it would cut that copy from its repo — move or delete the "
           "folder, then run the task again")


def _same(path):
    return os.path.normcase(os.path.realpath(path))


def _plain_folder(path):
    return os.path.isdir(path) and not (os.path.islink(path) or os.path.isjunction(path) or os.path.ismount(path))


def _in_copies(top, path, state, clouds):
    """Whether path is a folder right in the repo's copies' folder (in the repo or outside it), or in an instance's
    @<space> there."""
    up = os.path.dirname(os.path.abspath(path))
    if os.path.basename(up).startswith("@"):
        if not _plain_folder(up):   # an instance's folder that leads elsewhere: whatever is there is not a copy
            return False
        up = os.path.dirname(up)
    return _same(up) in {_same(worktree.copies_dir(top)), _same(worktree.copies_dir(top, state, clouds))}


def orphan(top, path, state=None, clouds=()):
    """Whether the folder at path is an orphan copy of the repo at top (the module's note)."""
    if not _plain_folder(path) or not _in_copies(top, path, state, clouds) \
            or os.path.lexists(os.path.join(path, ".git")):
        return False
    code, out, _ = worktree._git(top, "worktree", "list", "--porcelain")
    if code != 0 or not out:   # git did not answer (a repo always lists its own main copy): do not guess
        return False
    want = _same(path)   # git on Windows prints C:/…
    if any(_same(x[9:]) == want for x in out.splitlines() if x.startswith("worktree ")):
        return False
    return worktree._record_dir(top, path) is None   # nor a record whose gitdir names it


def _root(top, path, state):
    """Where the folder goes: <state>/kept on its disk, else the repo's <git-common-dir>/hub-kept on it, else None."""
    from core import keptfiles   # it imports this module's neighbour: not at the top
    if state and keptfiles._same_disk(path, state):
        return os.path.join(state, keptfiles.FOLDER)
    common = worktree.common_dir(top)
    return os.path.join(common, keptfiles.REPO_FOLDER) if common and keptfiles._same_disk(path, common) else None


def _linked_inside(path):
    """The first folder under path that is a linked working copy of a repository (its .git is a file: the record in
    that repo names this place, a move would cut the copy from it), or None. Not os.walk: on Windows it walks into
    junctions; a link and a junction are not entered."""
    stack = [path]
    while stack:
        here = stack.pop()
        try:
            with os.scandir(platforms.current.long_path(here)) as it:
                entries = list(it)
        except OSError:
            continue   # what can't be read moves as it is
        for e in entries:
            if e.name == ".git" and e.is_file(follow_symlinks=False):
                return here
            if e.is_dir(follow_symlinks=False) and not (e.is_symlink() or e.is_junction()):
                stack.append(os.path.join(here, e.name))
    return None


def _refused(path, e):
    """The refusal for a move that failed with e: a full disk says so (the owner hears of the disk, not of a folder)."""
    if worktree.no_room(repr(e)):
        return worktree.disk_full(worktree.nearest(path))
    return LEFT.format(path=path, error=e.strerror or e)


def clear(top, path, name, info, state=None, clouds=()):
    """An orphan at path out of the copy's way -> (a note of where its files went or None, the refusal or None). Not an
    orphan: (None, None), nothing touched."""
    if not orphan(top, path, state, clouds):
        return None, None
    if worktree.only_folders(path) and worktree.erase_empty(path):   # checked whole first: no empty folder of work goes
        return None, None
    nested = _linked_inside(path)
    if nested:
        return None, NESTED.format(path=path, file=os.path.relpath(nested, path).replace(os.sep, "/"))
    from core import keptfiles
    root = _root(top, path, state)
    if not root:
        return None, LEFT.format(path=path, error="no folder for kept files on its disk")
    try:
        # a name that is not UTF-8 (POSIX bytes) is written escaped: json would refuse it, and the move with it
        names = sorted(n.encode("utf-8", "backslashreplace").decode("utf-8") for n in os.listdir(path))
        dest = keptfiles._folder(root, name)
    except OSError as e:
        return None, _refused(path, e)
    try:
        keptfiles._write_info(dest, name, info, names, True)
    except ValueError:   # a path that is not UTF-8: the files move without the note
        _drop(dest, keptfiles.INFO)
    try:
        os.replace(platforms.current.long_path(path), platforms.current.long_path(os.path.join(dest, keptfiles.FILES)))
    except OSError as e:
        _drop(dest, keptfiles.INFO)
        worktree.erase_empty(dest)
        return None, _refused(path, e)
    return MOVED.format(path=path, dest=dest), None


def _drop(dest, name):
    try:
        os.remove(os.path.join(dest, name))
    except OSError:
        pass
