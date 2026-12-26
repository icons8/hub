"""macOS: the apps a session opened for the person (`open -a Notes`), told from the session's own processes.

`open` hands the caller's environment to the app, the session's tree marker (platforms.TREE_ENV) and all, and the cleanup of
a session that left for good (posix.end_tagged: an executor handed in or was stopped, a session was closed or deleted, `hub
stop`) closed the app like a forgotten dev server: a meeting recorder was stopped this way. The app's parent is launchd (1), but so is that of every orphaned command, so launchd itself is asked: what
LaunchServices started (`open`, Finder, the Dock) is a job "application.<bundle id>.<numbers>" there, and an app whose
binary was run directly is none."""
import os
import re
import subprocess
import sys

from platforms import posix

LAUNCHCTL = "/bin/launchctl"
# where a session's own trial apps live: temporary folders, and by name the folders build tools put a bundle in
TEMP_FOLDERS = ("/tmp/", "/private/tmp/", "/var/folders/", "/private/var/folders/")
BUILD_FOLDERS = {"build", ".build", "deriveddata", "dist", "out", "target", "node_modules"}


def launched():
    """{pid: label} of the apps LaunchServices started; None — launchctl did not answer, or names no app at all: a hub started
    over ssh asks a launchd session of its own (`launchctl managername`: Background), which knows nothing of the desktop's
    apps and still answers with success."""
    try:
        r = subprocess.run([LAUNCHCTL, "list"], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                           timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode:
        return None
    rows = (line.split("\t") for line in r.stdout.splitlines())
    apps = {int(row[0]): row[2] for row in rows if len(row) == 3 and row[0].isdigit() and row[2].startswith("application.")}
    return apps or None


def bundle(path):
    """The outermost .app folder of an executable's path, or ""."""
    m = re.match(r"(/.*?\.app)/Contents/", path or "")
    return m.group(1) if m else ""


def temporary(folder, command):
    """An app the session opened for a trial, not for the person: its bundle is in a temporary or a build folder, or it is a
    browser with a profile of its own. By the path's text alone: a look at the disk (is it a git copy?) may hang on a
    folder macOS guards or a network one. AppTranslocation is where macOS runs a downloaded app from: the person's."""
    if re.search(r"\s--user-data-dir[=\s]", command or ""):
        return True
    if "/AppTranslocation/" in folder:
        return False
    return folder.startswith(TEMP_FOLDERS) or not BUILD_FOLDERS.isdisjoint(folder.lower().split("/")[:-1])


def _apps(tops):
    """{pid: name} of the apps opened for the person among tops ({pid: argv[0]}, the processes under launchd). launchd gave
    no answer — whatever runs from an .app: better a window left open than the person's app closed. Not from an .app inside
    a framework: macOS's Python is one (Python.framework/…/Python.app), and an orphaned server in it is no app."""
    jobs = launched()
    if jobs is None:
        jobs = {p: "app" for p, argv0 in tops.items() if bundle(argv0) and ".framework/" not in bundle(argv0)}
    return {p: os.path.basename(bundle(tops[p])) or jobs[p] for p in tops
            if p in jobs and not temporary(bundle(tops[p]), posix.command_line(p))}


def _above(pid, apps, table):
    """The app of apps that started pid, itself or through others, or None. Through every process of the table, not only the
    marked ones: ps shows no environment of macOS's own binaries, such as a /bin/sh in between."""
    seen = set()
    while pid not in apps and pid in table and pid not in seen:
        seen.add(pid)
        pid = table[pid][0]
    return pid if pid in apps else None


def _beside(pid, apps, tops):
    """The app a helper that left its parent (a crash handler) belongs to, or None: another executable of the same bundle.
    The app's main executable under launchd is a copy the session ran itself; a crash handler that copy left behind is not
    told from the app's own and stays."""
    home = bundle(tops.get(pid))
    return next((a for a in apps if home and bundle(tops[a]) == home and tops[a] != tops[pid]), None)


def opened(found):
    """{pid: the app's name} for those of the marked processes found that are apps opened for the person and their helpers.
    launchctl is run once, and only when some of them are under launchd. Not macOS — none."""
    if sys.platform != "darwin" or not found:
        return {}
    tops = {p: argv0 for p, (parent, argv0) in posix._procs(found).items() if parent == 1}
    apps = _apps(tops) if tops else {}
    if not apps:
        return {}
    table = posix._table()
    owners = {p: _above(p, apps, table) or _beside(p, apps, tops) for p in found}
    return {p: apps[a] for p, a in owners.items() if a}
