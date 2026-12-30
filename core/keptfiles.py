"""The files git ignores in the working copy of a removed executor (the remove_after_hours term, `hub session remove`):
`git worktree remove` erases them with the copy, and they may be the only copy of data, models or assets a session laid
next to its code (other copies link to them). Before the removal they move to <state>/kept/<session>-<time>/files/
under the same relative paths — `os.replace`, one disk, nothing is copied (a repo on another disk than the state: into
<the repo's shared .git>/hub-kept/ instead) — and kept.json next to files/ says where they came from (written before
the first move: a hub stopped in the middle leaves a folder that names its copy, and the next pass reports it). The
fact session.worktree_removed names the folder (kept_files) and whoever raised the session gets a line (an "FYI": it
rides with that session's next message, it does not wake it). What comes
back by itself goes with the copy as before: build junk and environments an install makes again (REBUILT), the repo's
own ignored files (.env from .worktreeinclude: the same bytes in the main checkout), its CLAUDE.local.md. A folder
ignored whole (.build/) moves whole, and such junk in it is erased once the copy is gone (_prune). The copy
stays where it is (the reason says why) when it has changes or untracked files (as before), its ignored files have no
folder on their disk, cannot be moved, or hold a working copy of a repository with anything to lose (moving it would
cut that copy from its repo; one with nothing to lose goes first, core/nestedtrees). A removal git refuses after the
move puts the files back, never over a file made there meanwhile; one that cut the copy and left a shell leaves them in
the folder. Nothing clears the folder by itself: the lead or the owner deletes it when the files are no longer needed
(the low-disk notice lists <state>/kept among the biggest folders of the state); `hub uninstall --purge` takes it with
the state, as the sessions' own folders. A repo's hub-kept is in neither: only the fact and the line name it."""
import json
import os
import subprocess
import time

import platforms
from core import coretext, forms, minihub, nestedtrees
from core.coretext import T
from hosts import worktree

FOLDER = "kept"   # <state>/kept: walkers of the state leave it alone (perms.SKIP, hubexport)
REPO_FOLDER = "hub-kept"   # <the repo's shared .git>/hub-kept: a copy on another disk than the state
FILES = "files"   # <state>/kept/<session>-<time>/files: the copy's paths; kept.json beside it, never among them
INFO = "kept.json"   # the session, its copy, its branch, when, which paths, whether the removal finished
NAMES = 3   # paths named in a reason
# besides the build junk (hosts/worktree.JUNK): environments and caches an install or a run makes again — moved, they
# would pile up gigabytes in the folder
REBUILT = worktree.JUNK | {".venv", "venv", ".tox", ".nox", ".eggs", ".terraform", ".ipynb_checkpoints", ".hypothesis",
                           "htmlcov", ".pnpm-store", "bower_components", ".angular", ".dart_tool", ".expo", "Pods",
                           "DerivedData"}
# the ones told by the name alone inside a folder ignored whole: "build" or "dist" in a folder of data may be data
INSIDE = REBUILT - worktree.SOURCE_TOO
XCODE = "DerivedData"
XCODE_LAYS = {"Build", "ModuleCache.noindex"}   # without them a folder of that name may be data
CLONES = {".terraform"}   # its modules are clones it made itself, no one's work (as the packages of an Xcode cache)

MOVED = T("core.keptfiles.moved", "the files git ignores in it ({names}) were moved to {path}")
OTHER_DISK = T("core.keptfiles.other_disk", "{path} holds files git ignores ({names}), and neither the hub's state nor "
               "the repo's .git is on its disk to move them to — keeping the copy")
NOT_MOVED = T("core.keptfiles.not_moved", "the files git ignores in {path} could not be moved aside ({error}) — "
              "keeping the copy")
FAILED = T("core.keptfiles.failed", "the removal of {path} failed ({error}) — keeping the copy")
KEPT_NOTE = T("core.msg.worktree_kept", "The working copy of the removed session {name} is kept: {why}.")
MOVED_NOTE = T("core.msg.worktree_moved", "The files git ignores in the working copy of the removed session {name} are "
               "in {path} now (kept.json says where they were). Delete the folder when they are no longer needed.")


def remove(info, state_dir, name, owner=None, foreign=None):
    """hosts/worktree.remove of a removed session's copy, its ignored files first moved aside (the module's note).
    -> (whether it is removed — None: later, as remove, what was done); a reason naming a folder that holds moved
    files (MOVED) gives it to the fact (field)."""
    earlier = _earlier(state_dir, name, info)   # moved by a pass a stopped hub did not finish
    ok, why = _remove_moving(info, state_dir, name, owner, foreign)   # this pass's folder first: field takes it
    for dest in earlier:
        if ok or not os.path.isdir(info.get("path") or ""):
            if not _prune(dest):   # the stop came before the junk was erased, and nothing else is there
                continue
            _finish(dest)
        why += _said(dest, _files(dest))
    return ok, why


def field(why):
    """{"kept_files": folder} when the reason of remove names one (the first: this pass's), else {} (the fact's new
    field)."""
    found = [args["path"] for _start, _length, key, args in getattr(why, "spans", ())
             if key == MOVED.key and isinstance(args, dict) and isinstance(args.get("path"), str)]
    return {"kept_files": found[0]} if found else {}


def tell(st, ev, sess, data, ctx, first=True):
    """The fold of session.worktree_removed: a copy kept the first time (first: executors.worktree_result; a later look
    that keeps it again is silent) — a line to the hub, as before (its reason names a folder of moved files, if any);
    files moved aside — a line to whoever raised the session, whatever became of the copy (the hub, when it is gone or
    was the raiser, has it in the reason or in this line)."""
    if not data.get("ok"):   # the work stayed on disk; the hub should know where (why_l10n: in the owner's language)
        if not first:   # a later look keeps it again: told already (a folder a stopped pass left is named on every look)
            return
        ctx["notify"](ev, KEPT_NOTE.format(name=sess["name"], why=coretext.got(data, "why")))
    if not isinstance(data.get("kept_files"), str):
        return
    line = MOVED_NOTE.format(name=sess["name"], path=data["kept_files"])
    up = st["sessions"].get(sess.get("raised_by") or "") or {}
    if up and up.get("kind") != "hub" and up["state"] not in minihub.GONE:   # an "FYI": asks nothing, wakes nobody
        ctx["new_message"](st, f"m{ev['seq']}", up["name"], line, ev["ts"], origin=forms.ORIGIN_CORE, fyi=True)
    elif data.get("ok"):
        ctx["notify"](ev, line)


def _remove_moving(info, state_dir, name, owner, foreign):
    stays = nestedtrees.resume(info, owner, foreign)   # first: git lists what is there after it
    found = stays or _ignored(info, owner, foreign)
    if isinstance(found, tuple):
        return found
    path, root = info.get("path"), None
    if found:
        root = _root(state_dir, path)
        found, stays = _without_trees(info, found, root, owner, foreign)
        if stays:
            return stays
    if not found:
        return _remove(info, owner, foreign)
    dest = _folder(root, name)
    _write_info(dest, name, info, found, False)
    moved, error = _move(path, dest, found)
    if error:
        return False, NOT_MOVED.format(path=path, error=error) + _settle(path, dest, name, info, moved)
    try:
        ok, why = _remove(info, owner, foreign)
    except Exception as e:   # noqa: BLE001 — the files go back first; the reason as the daemon would give it
        return False, FAILED.format(path=path, error=f"{type(e).__name__}: {e}") + _settle(path, dest, name, info, moved)
    if ok or not os.path.lexists(_here(path, ".git")):   # removed, or git cut the copy and left a shell (it had .git):
        if not _prune(dest):                                    # the files stay in the folder, not in the shell
            return ok, why
        _write_info(dest, name, info, moved, True)
        return ok, why + _said(dest, moved)
    return ok, why + _settle(path, dest, name, info, moved)


def _without_trees(info, found, root, owner, foreign):
    """The working copies of other repositories among the ignored paths go, all of them and the copy checked before any
    (core/nestedtrees) -> (the paths still to move, None) or ([], the answer: the copy stays)."""
    path = info["path"]
    trees, stays = nestedtrees.check(info, found, _rebuilt, owner, foreign)
    if stays:
        return [], stays
    odd = next((rel for rel in found if trees and not os.path.lexists(_here(path, rel))), None)
    if odd:   # a name that is not UTF-8: it would not move, and the copy would stay without its trees
        return [], (False, NOT_MOVED.format(path=path, error=odd))
    moves = nestedtrees.stays(path, found, trees)
    if not moves or root:
        stays = nestedtrees.remove(info, trees, _rebuilt, owner, foreign)
        if stays:
            return [], stays
        moves = nestedtrees.left(path, found, trees)   # again: a file may have appeared beside a tree
    if moves and not root:
        return [], (False, OTHER_DISK.format(path=path, names=_names(moves)))
    return moves, None


def _settle(path, dest, name, info, moved):
    """The moved paths back into the copy that stays; the ones that cannot go back stay in dest, its pass done."""
    left = _back(path, dest, moved)
    if left:
        _write_info(dest, name, info, left, True)
    return _said(dest, left)


def _remove(info, owner, foreign):
    # a hub alone on the machine: the call as before M2 (no new arguments)
    return worktree.remove(info, owner=owner, foreign=foreign) if owner else worktree.remove(info)


def _ignored(info, owner, foreign):
    """The paths git ignores in the copy that do not come back by themselves -> [rel]; [] — nothing to move (remove
    answers: gone, a shell, not a copy, another hub's); (ok, why) — the answer itself, the copy stays."""
    path, repo = info.get("path"), info.get("repo")
    if not path or not repo or not os.path.isfile(os.path.join(path, ".git")):
        return []
    if owner and worktree._foreign(path, owner, foreign)[0]:
        return []
    worktree._unlock_own(repo, path)   # the session is gone: its lock goes, whatever becomes of the copy (as remove)
    try:
        # -uall: an untracked folder holding only bytecode comes file by file, not as one line; the explicit modes
        # make the owner's status.showUntrackedFiles=no no reason to miss an untracked file
        code, out, err = worktree._git(path, "status", "--porcelain", "-z", "--ignored=matching",
                                       "--untracked-files=all", raw=True, timeout=worktree.COPY_TIMEOUT, group=True)
    except subprocess.TimeoutExpired:   # nothing touched: the caller asks again later
        return None, worktree.STATUS_SLOW.format(path=path, minutes=worktree.COPY_TIMEOUT // 60)
    if code != 0:   # not a copy git answers for: nor would remove know its ignored files
        return False, worktree.DROP_GIT.format(error=err[:200])
    return _to_move(repo, path, out)


def _to_move(repo, path, out):
    """_ignored by the status of the copy (porcelain -z)."""
    found = []
    for entry in out.split("\0"):
        what, rel = entry[:2], entry[3:]
        if not entry or what == "??" and rel.endswith(".pyc") and "__pycache__" in rel.split("/"):
            continue   # compiled bytecode: remove deletes it (_bytecode_junk)
        if what != "!!":   # a change or an untracked file: the copy stays as it is, decided here once
            return False, worktree.KEPT_DIRTY.format(path=path)
        if not _comes_back(repo, path, rel):
            found.append(rel)
    return found


def _prune(dest):
    """The junk inside the folders moved whole goes once the copy is gone (git names .build/ alone, and an Xcode project
    keeps DerivedData in it: gigabytes). After the removal, never before: a copy that stays gets its folders back as they
    were. -> whether anything a person may need is left; False — dest is gone. What cannot be erased stays."""
    files, erased = platforms.current.long_path(os.path.join(dest, FILES)), False
    for d, dirs, names in os.walk(files):
        if nestedtrees.is_repo(dirs, names):
            dirs[:] = []   # stays whole: node_modules in it may be a branch or a source
            continue
        dirs[:] = nestedtrees.own_dirs(d, dirs)
        for x in [x for x in dirs if _is_cache(os.path.join(d, x))]:
            dirs.remove(x)
            try:
                platforms.current.cut_junctions(os.path.join(d, x))   # as before git worktree remove
                platforms.current.rmtree(os.path.join(d, x))
                erased = True
            except (OSError, RecursionError):
                pass
    if not erased or not worktree.only_folders(os.path.join(dest, FILES)):
        return True
    try:
        os.remove(os.path.join(dest, INFO))
    except OSError:
        pass
    return not worktree.erase_empty(dest)


def _is_cache(path):
    """A folder inside a moved one that an install or a build makes again: by its name (INSIDE), an Xcode one by what
    Xcode lays in it too. One with a repository in it (a package installed for editing) is not, unless CLONES."""
    name = os.path.basename(path)
    if name == XCODE or name.startswith(XCODE + "-"):   # DerivedData-tests: a second cache next to the first one
        try:
            return not XCODE_LAYS.isdisjoint(os.listdir(path))   # not isdir: macOS takes build for Build
        except OSError:
            return False
    if name not in INSIDE or name in CLONES:
        return name in CLONES
    unread = []
    for d, dirs, names in os.walk(path, onerror=unread.append):
        if nestedtrees.is_repo(dirs, names):
            return False
        dirs[:] = nestedtrees.own_dirs(d, dirs)
    return not unread   # a clone may be in what cannot be read


def _rebuilt(rel):
    """An ignored path that an install or a build makes again, by its name."""
    parts = rel.rstrip("/").split("/")
    return bool(REBUILT & set(parts)) or any(p.endswith(".egg-info") for p in parts)


def _comes_back(repo, path, rel):
    """Whether an ignored path of the copy comes back by itself (the copy may lose it); if not, it is to be moved: a
    folder whole, a clone of its own in it with it (a linked working copy in it is nestedtrees')."""
    return _rebuilt(rel) or not rel.endswith("/") and (worktree._same_as_repo(repo, path, rel)
                                                       or worktree._own_local_md(repo, path, rel))


def _same_disk(path, other):
    try:
        return os.stat(path).st_dev == os.stat(other).st_dev
    except OSError:
        return False


def _root(state_dir, path):
    """Where the folders go: <state>/kept on the copy's disk, else <the repo's shared .git>/hub-kept when that is on it
    (a repo on another disk than the state), else None — the copy stays."""
    if _same_disk(path, state_dir):
        return os.path.join(state_dir, FOLDER)
    common = worktree.common_dir(path)
    return os.path.join(common, REPO_FOLDER) if common and _same_disk(path, common) else None


def _folder(root, name):
    """A new folder <root>/<session>-<time> (-2, -3… when taken)."""
    base = os.path.join(root, f"{name}-{time.strftime('%Y%m%d-%H%M%S')}")
    os.makedirs(os.path.dirname(base), exist_ok=True)
    dest, n = base, 1
    while True:
        try:
            os.mkdir(dest)
            return dest
        except FileExistsError:
            n += 1
            dest = f"{base}-{n}"


def _here(root, rel):
    return platforms.current.long_path(os.path.join(root, *rel.rstrip("/").split("/")))


def _move(path, dest, rels):
    """Each path from the copy to dest/files, the same relative place. -> (moved, the error that stopped it or None)."""
    moved = []
    for rel in rels:
        try:
            target = _here(os.path.join(dest, FILES), rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            os.replace(_here(path, rel), target)
        except OSError as e:
            return moved, f"{rel}: {e.strerror or e}"
        moved.append(rel)
    return moved, None


def _back(path, dest, moved):
    """The moved paths back into the copy that stays — not over a path taken meanwhile (that one stays in dest); dest
    goes when they all went back. -> the paths left in dest."""
    left = []
    for rel in moved:
        target = _here(path, rel)
        try:
            if os.path.lexists(target):
                raise FileExistsError(target)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            os.replace(_here(os.path.join(dest, FILES), rel), target)
        except OSError:
            left.append(rel)
    if not left:
        try:
            os.remove(os.path.join(dest, INFO))
        except OSError:
            pass
        worktree.erase_empty(dest)
    return left


def _said(dest, rels):
    return "; " + MOVED.format(names=_names(rels), path=dest) if rels else ""


def _names(rels):
    return ", ".join(rels[:NAMES]) + (", …" if len(rels) > NAMES else "")


def _write_info(dest, name, info, rels, done):
    try:
        with open(os.path.join(dest, INFO), "w", encoding="utf-8") as f:
            json.dump({"session": name, "from": info.get("path"), "repo": info.get("repo"), "branch": info.get("branch"),
                       "at": time.time(), "files": rels, "done": done}, f, ensure_ascii=False, indent=1)
    except OSError:
        pass   # the files are there; the note is a help


def _read_info(dest):
    try:
        with open(os.path.join(dest, INFO), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _earlier(state_dir, name, info):
    """The folders of this session's copy a pass did not finish (done false: the hub stopped after the move), in the
    state's folder and in the repo's."""
    # the shared .git as _root found it (from the copy), or from the repo when the copy is gone
    commons = {worktree.common_dir(p) for p in (info.get("path"), info.get("repo")) if p and os.path.isdir(p)} - {None}
    out = []
    for root in [os.path.join(state_dir, FOLDER)] + [os.path.join(c, REPO_FOLDER) for c in sorted(commons)]:
        try:
            names = sorted(n for n in os.listdir(root) if n.startswith(f"{name}-"))
        except OSError:
            continue
        for n in names:
            data = _read_info(os.path.join(root, n))
            if data and data.get("session") == name and data.get("from") == info.get("path") \
                    and data.get("done") is False:
                out.append(os.path.join(root, n))
    return out


def _files(dest):
    """What a folder holds under files/ (its top level), for the reason."""
    try:
        return sorted(os.listdir(os.path.join(dest, FILES)))
    except OSError:
        return []


def _finish(dest):
    data = _read_info(dest)
    if data:
        _write_info(dest, data.get("session"), {"path": data.get("from"), "repo": data.get("repo"),
                                                "branch": data.get("branch")}, data.get("files") or [], True)
