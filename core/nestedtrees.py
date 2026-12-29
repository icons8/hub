"""The working trees of other repositories among the files git ignores in a removed executor's copy (core/keptfiles).

A repo that keeps a part of itself in a repository of its own (a private folder of documents, an embed) lays that part
in every copy from its post-checkout hook, as `git worktree add` of the main copy's nested repository: a folder whose
`.git` is a file, the repository itself lying outside the copy. Moving such a folder would cut it from its repository,
so keptfiles used to keep the whole copy for it, for good. Now one with nothing to lose goes by `git worktree remove`
(no --force; its branch stays in its repository), and the copy goes on as any other.

Nothing to lose is all of it at once (refusal): git's record of it names this very place, its repository is outside the
copy, it is not locked and not another hub's; no change, staged or not, no untracked file, no tracked file git was told
not to look at (assume-unchanged, skip-worktree); no ignored file but what an install or a build makes again
(keptfiles._rebuilt) or the nested repository's own folder holds too; HEAD in a branch or a remote branch; no merge,
rebase, cherry-pick, revert or bisect in it, no ref of its own; no repository inside, no submodule. Anything else, an
error and a git that does not answer included: the copy stays whole.
A clone of its own (.git a folder) is not this module's: it moves with its folder, as before.

A tree in the copy's own .claude/worktrees is a session's working copy, not a part laid by the repo: it keeps the copy.

The order (keptfiles._remove_moving): every nested tree is checked, then the copy itself for what git would refuse it
for (outer), and only then the trees go, the ignored files move and the copy goes: a copy that stays keeps its trees. A
hub stopped between the steps leaves a copy without some of its trees (their branches are in their repositories), and
the next look goes on from there. One stopped inside a removal leaves a tree half erased: STARTED in git's record of
the copy names it, and the next look writes back what git erased before it judges the tree anew; when git has already
dropped its record of the tree, what is left of it moves to the kept files as any ignored folder (resume)."""
import json
import os
import subprocess

import platforms
from core.coretext import T
from hosts import worktree

NESTED = T("core.keptfiles.nested", "{path} holds a working copy of a repository among the files git ignores ({file}) "
           "— keeping the copy")
STARTED = "hub-removing.json"   # in the copy's record: the tree whose removal began, every check passed
# in the record of a working tree: an operation not finished, an index being written now, submodules it checked out
BUSY = ("MERGE_HEAD", "MERGE_AUTOSTASH", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG", "BISECT_START",
        "rebase-merge", "rebase-apply", "sequencer", "index.lock", "modules")


def is_repo(dirs, names):
    """A folder with these in it is a repository, a bare one too."""
    return ".git" in dirs or ".git" in names or {"objects", "refs"} <= set(dirs) and "HEAD" in names


def own_dirs(d, dirs):
    """The folders of d that are its own: os.walk enters a junction, and what it leads to is another's."""
    return [x for x in dirs if not os.path.islink(os.path.join(d, x)) and not os.path.isjunction(os.path.join(d, x))]


def linked(path, rels):
    """The folders under the ignored paths of the copy whose `.git` is a file (what is inside one is refusal's). Build
    junk is entered too: a folder moves whole."""
    found = []
    for rel in rels:
        if not rel.endswith("/"):
            continue
        for d, dirs, names in os.walk(os.path.join(path, *rel.rstrip("/").split("/"))):
            if ".git" in names:
                found.append(d)
                dirs[:] = []
            dirs[:] = own_dirs(d, [x for x in dirs if x != ".git"])
    return found


def check(info, rels, rebuilt, owner=None, foreign=None):
    """The nested trees under the ignored paths of the copy, nothing removed yet -> (the trees, None — they can go, and
    the copy after them) or ([], why the copy stays: (False — or None: ask again later, the reason)): one of the trees
    (refusal) or the copy itself (outer)."""
    path = info["path"]
    try:
        trees = linked(path, rels)
        why = next(filter(None, (refusal(path, t, rebuilt, owner, foreign) for t in trees)), None) \
            or (outer(info) if trees else None)
    except (OSError, subprocess.SubprocessError) as e:
        why = _silent(e)
    return ([], _answer(why)) if why else (trees, None)


def _silent(e):
    """git did not answer: nothing is known."""
    return worktree.DROP_GIT.format(error=f"{type(e).__name__}: {e}"[:200])


def _answer(why):
    """A git that did not answer, a folder that does not go now: asked again later; anything else is the answer."""
    later = (worktree.DROP_GIT.key, worktree.STATUS_SLOW.key, worktree.NOT_WIPED.key)
    return None if worktree._key(why) in later else False, why


def _mark(path):
    record = worktree._copy_gitdir(path)
    return os.path.join(record, STARTED) if record else None


def _turn(info, common, owner):
    """Hubs of one machine (owner — more than one) take turns in a repository, in the nested one too; the turn of the
    copy's own repo the caller holds already."""
    own = owner and _same(common, worktree.common_dir(info["repo"]) or "")
    return worktree.repo_lock(common if owner and not own else None, worktree.COPY_TIMEOUT)


def _unmark(mark):
    try:
        os.remove(mark)
    except FileNotFoundError:
        pass


def _missing(tree):
    """Whether tracked files are not in the tree (a sparse checkout's do not count), or git does not say."""
    code, out, _ = worktree._git(tree, "ls-files", "-d", "-z", raw=True, timeout=worktree.COPY_TIMEOUT)
    return code != 0 or bool(out)


def resume(info, owner=None, foreign=None):
    """A tree of the copy whose removal was cut off (STARTED) is made whole again, to be judged anew; one git has no
    record of any more becomes an ordinary folder, which moves to the kept files. -> None, or (False — None: ask again
    later, the reason) when that did not work: the mark stays, or the missing files would pass for a person's
    deletions."""
    path = info.get("path")
    mark = _mark(path) if path else None
    if not mark or not os.path.lexists(mark) or worktree._foreign(path, owner, foreign)[0]:
        return None
    try:
        why = _resume(info, mark, owner, foreign)
    except (OSError, subprocess.SubprocessError) as e:
        why = _silent(e)
    return _answer(why) if why else None


def _resume(info, mark, owner, foreign):
    path = info["path"]
    try:
        with open(mark, encoding="utf-8") as f:
            data = json.load(f)
        tree, record, common = os.path.join(path, data["tree"]), data["record"], data["common"]
    except (ValueError, KeyError, TypeError):   # cut off as it was written: git had not begun
        return _unmark(mark)
    if os.path.lexists(os.path.join(tree, ".git")) and not _links(tree, record):
        why = None   # another tree at its place by now: refusal's
    elif not _names_it(record, tree):   # it went, or its name is of another copy's tree by now
        why = _nested(path, tree) if worktree._foreign(tree, owner, foreign)[0] else _cut(tree, record)
    elif _held(tree, record, owner, foreign):   # someone came to it since
        why = _nested(path, tree)
    else:
        with _turn(info, common, owner):
            why = _write_back(tree, record, common)
    return why or _unmark(mark)


def _links(tree, record):
    """Whether the tree's .git file names this record (which may be gone)."""
    try:
        with open(os.path.join(tree, ".git"), encoding="utf-8") as f:
            word, _, folder = f.readline().strip().partition(" ")
    except (OSError, UnicodeDecodeError):
        return False
    return word == "gitdir:" and _same(os.path.join(tree, folder), record)


def _cut(tree, record):
    """git drops its record of a tree it could not erase whole: what is left of it is an ordinary folder of the copy
    from here, and moves to the kept files with everything in it. -> None, or the reason it cannot be made one."""
    if _links(tree, record):
        try:
            os.remove(os.path.join(tree, ".git"))   # a link to nothing, or to another tree's record of the same name
        except OSError as e:
            return worktree.NOT_WIPED.format(path=tree, error=e.strerror or e)
    return None


def _write_back(tree, record, common):
    """What git erased of the tree comes back: the link to its record and the tracked files, only the missing ones
    (checkout-index without -f writes over nothing). A tree gone whole: its record goes."""
    if not os.path.lexists(tree):
        _, _, err = worktree._git(common, "worktree", "remove", tree)
        return worktree.DROP_GIT.format(error=err[:200] or "git worktree remove") if os.path.isdir(record) else None
    if not os.path.lexists(os.path.join(tree, ".git")):
        with open(os.path.join(tree, ".git"), "w", encoding="utf-8", newline="\n") as f:
            f.write(f"gitdir: {record.replace(os.sep, '/')}\n")
    _, _, err = worktree._git(tree, "checkout-index", "-a", "-q", timeout=worktree.COPY_TIMEOUT, group=True)
    return worktree.DROP_GIT.format(error=err[:200] or "git checkout-index") if _missing(tree) else None


def _same(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def _within(path, top):
    path, top = (os.path.normcase(os.path.realpath(p)) for p in (path, top))
    return path == top or path.startswith(top.rstrip(os.sep) + os.sep)


def _common(record):
    """The shared .git folder a working tree's record belongs to."""
    with open(os.path.join(record, "commondir"), encoding="utf-8") as f:
        return os.path.realpath(os.path.join(record, f.read().strip()))


def _names_it(record, tree):
    """Whether git's record is of the tree at this place: a tree copied or moved by hand carries the link of another."""
    try:
        with open(os.path.join(record, "gitdir"), encoding="utf-8") as f:
            return _same(os.path.join(record, f.read().strip()), os.path.join(tree, ".git"))
    except (OSError, UnicodeDecodeError):
        return False


def _nested(copy, tree):
    return NESTED.format(path=copy, file=os.path.relpath(tree, copy).replace(os.sep, "/"))


def refusal(copy, tree, rebuilt, owner=None, foreign=None):
    """Why the nested tree is not to be removed (the module's note), or None."""
    nested = _nested(copy, tree)
    record = worktree._copy_gitdir(tree)
    if not record or not _names_it(record, tree) or _within(_common(record), copy):
        return nested   # a submodule, a tree cut from its repository, a repository that would go with the copy
    if _within(tree, worktree.copies_dir(copy)):   # a session may work in it: hubd's own check leaves that folder out
        return nested                              # of the copy (worktree.in_tree)
    if _held(tree, record, owner, foreign) or _holds_repo(tree):
        return nested
    return _changed(tree, record, rebuilt) or _hidden(tree, nested) or _unheld(tree, nested)


def _held(tree, record, owner, foreign):
    """Whether the tree is another hub's, locked, or in the middle of something."""
    return bool(worktree._foreign(tree, owner, foreign)[0]) or os.path.lexists(os.path.join(record, "locked")) \
        or _busy(record)


def _busy(record):
    """Whether an operation is unfinished in the tree, or it has refs of its own (refs/worktree, refs/bisect)."""
    return any(os.path.lexists(os.path.join(record, x)) for x in BUSY) \
        or any(names for _, _, names in os.walk(os.path.join(record, "refs")))


def _holds_repo(tree):
    """Whether another repository lies anywhere in the tree, or a folder of it cannot be read."""
    top, unread = platforms.current.long_path(tree), []
    for d, dirs, names in os.walk(top, onerror=unread.append):
        if d != top and is_repo(dirs, names):
            return True
        dirs[:] = own_dirs(d, dirs)
    return bool(unread)


def _changed(tree, record, rebuilt):
    """The reason git's status of the tree gives to keep it, or None."""
    try:
        code, out, err = worktree._git(tree, "status", "--porcelain", "-z", "--ignored=matching",
                                       "--untracked-files=all", "--ignore-submodules=none", raw=True,
                                       timeout=worktree.COPY_TIMEOUT, group=True)
    except subprocess.TimeoutExpired:
        return worktree.STATUS_SLOW.format(path=tree, minutes=worktree.COPY_TIMEOUT // 60)
    if code != 0:
        return worktree.DROP_GIT.format(error=err[:200])
    main = os.path.dirname(_common(record))   # the nested repository's own folder: a second holder of its .env
    for entry in filter(None, out.split("\0")):
        if entry[:2] != "!!":
            return worktree.KEPT_DIRTY.format(path=tree)
        if not rebuilt(entry[3:]) and not worktree._same_as_repo(main, tree, entry[3:]):
            return worktree.DROP_IGNORED.format(path=tree, file=entry[3:])
    return None


def _hidden(tree, nested):
    """What status does not tell: a tracked file git was told not to look at, and a submodule (`git worktree remove`
    refuses a tree with one)."""
    code, out, err = worktree._git(tree, "ls-files", "-s", "-v", "-z", raw=True, timeout=worktree.COPY_TIMEOUT)
    if code != 0:
        return worktree.DROP_GIT.format(error=err[:200])
    for entry in filter(None, out.split("\0")):   # "H 100644 <sha> 0\t<path>"
        head, _, rel = entry.partition("\t")
        tag, mode = head.split()[:2]
        if mode == "160000":
            return nested
        # S with no file is a sparse checkout; with one, whatever is in it is seen by nobody
        if tag.islower() or tag == "S" and os.path.lexists(platforms.current.long_path(
                os.path.join(tree, *rel.split("/")))):
            return worktree.KEPT_DIRTY.format(path=tree)
    return None


def _unheld(tree, nested):
    """HEAD whose commit is in no branch and no remote branch of its repository: the tree is what holds it."""
    code, out, err = worktree._git(tree, "rev-list", "-n", "1", "HEAD", "--not", "--branches", "--remotes",
                                   timeout=worktree.COPY_TIMEOUT, group=True)
    if code != 0:   # no commit yet as well
        return worktree.DROP_GIT.format(error=err[:200])
    return nested if out else None


def outer(info):
    """What `git worktree remove` or hosts/worktree.remove would refuse the copy itself for, its status being checked
    already (keptfiles._ignored), or None: asked before its trees go."""
    path, repo = info["path"], info["repo"]
    record = worktree._copy_gitdir(path)
    if not record or worktree._registered(repo, path) is None:
        return worktree.NOT_A_COPY
    if os.path.lexists(os.path.join(record, "locked")):   # the hub's own lock is off by now
        return f"git worktree remove: {path} is locked: {worktree._lock_reason(repo, path) or ''}"
    code, out, err = worktree._git(path, "ls-files", "-s", "-z", raw=True, timeout=worktree.COPY_TIMEOUT)
    if code != 0:
        return worktree.DROP_GIT.format(error=err[:200])
    if os.path.lexists(os.path.join(record, "modules")) or any(x.startswith("160000 ") for x in out.split("\0")):
        return f"git worktree remove: {path} has submodules"
    return worktree._only_in_head(path)


def remove(info, trees, rebuilt, owner=None, foreign=None):
    """The checked trees go -> None, or (False — None: ask again later, the reason) at the first that did not. Each is
    checked again right before: git itself looks neither at ignored files nor at a HEAD no branch holds."""
    for tree in trees:
        record = worktree._copy_gitdir(tree)
        common = _common(record)
        with _turn(info, common, owner):
            try:
                why = refusal(info["path"], tree, rebuilt, owner, foreign)
            except (OSError, subprocess.SubprocessError) as e:
                why = _silent(e)
            why = _answer(why) if why else _remove(info["path"], tree, record, common)
        if why:
            return why
    return None


def _remove(path, tree, record, common):
    try:   # as hosts/worktree.remove: git on Windows walks through a junction and erases what it leads to
        platforms.current.cut_junctions(tree)
    except OSError as e:
        return False, worktree.KEPT_JUNCTION.format(path=tree, error=e)
    mark = _mark(path)
    with open(mark, "w", encoding="utf-8") as f:
        json.dump({"tree": os.path.relpath(tree, path), "record": record, "common": common}, f)
    try:
        code, _, err = worktree._git(common, "worktree", "remove", tree, english=True, timeout=worktree.COPY_TIMEOUT)
    except subprocess.TimeoutExpired:
        code, err = 1, "timed out"
    if os.path.isdir(record):   # git drops it once it has begun, whether it erased the tree whole or not
        if err == "timed out" or code < 0 or not os.path.lexists(os.path.join(tree, ".git")):
            # killed, in its own check or in the erase: the next look brings back what went and judges the tree anew
            return None, worktree.NOT_WIPED.format(path=tree, error=err or code)
        _unmark(mark)   # refused: a file missing later is a person's deletion
        return False, "git worktree remove: " + err
    why = _cut(tree, record)
    if why:
        return None, why
    _unmark(mark)
    if os.path.lexists(tree) and not worktree.erase_empty(tree):   # a program may hold it for a moment: again soon, and
        return None, worktree.NOT_WIPED.format(path=tree, error=err)   # what is left moves as any ignored folder
    return None


def left(path, rels, trees):
    """The ignored paths of the copy that still hold something once the trees went: a folder that was a tree is gone,
    one of nothing but empty folders goes here. A path that is not there for another reason (a name that is not UTF-8)
    stays in the list: the move fails on it, and the copy is kept."""
    out = []
    for rel in rels:
        full = os.path.join(path, *rel.rstrip("/").split("/"))
        if not os.path.lexists(full):
            gone = any(t == full or t.startswith(full + os.sep) for t in trees)
        else:
            # git lists an empty ignored folder too; checked whole first: an empty folder beside a file stays
            gone = rel.endswith("/") and worktree.only_folders(full) and worktree.erase_empty(full)
        if not gone:
            out.append(rel)
    return out


def stays(path, rels, trees):
    """The ignored paths that will still hold something besides the trees: known before the trees go."""
    return [rel for rel in rels if not trees or not rel.endswith("/")
            or _more(os.path.join(path, *rel.rstrip("/").split("/")), set(trees))]


def _more(top, trees):
    for d, dirs, names in os.walk(top):
        if d in trees:
            dirs[:] = []
        elif names or len(own_dirs(d, dirs)) < len(dirs):   # a file, a link or a junction
            return True
    return False
