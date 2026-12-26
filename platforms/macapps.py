"""macOS: the apps a session opened for the person (`open -a Demo`), told from the session's own processes.

`open` hands the caller's environment to the app, the session's tree marker (platforms.TREE_ENV) and all, and the cleanup of
a session that left for good (posix.end_tagged: an executor handed in or was stopped, a session was closed or deleted, `hub
stop`) closed the app like a forgotten dev server: a meeting recorder was stopped this way. The app's parent is launchd (1),
but so is that of every orphaned command, so launchd itself is asked: what LaunchServices started (`open`, Finder, the Dock)
is a job "application.<bundle id>.<numbers>" there, and an app whose binary was run directly is none. The app's own
XPC_SERVICE_NAME holds the same label, but does not replace the question: ps shows no environment of an app whose launcher
is a script for /bin/sh, and in what an app started the variable is "0", as in any command of the session.

posix.py imports this module, so it imports nothing of posix: what it needs comes as arguments."""
import os
import re
import subprocess
import sys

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
    """The outermost .app folder whose own code the executable path is, or "". By the whole path: an app may carry tools that
    are not it (the python3 of Xcode.app is under Contents/Developer), and macOS's Python is an .app inside a framework
    (Python.framework/…/Python.app), so an orphaned server in either is no app. Chrome's helpers are inside a framework
    too, and they are the app."""
    m = re.match(r"(/.*?\.app)/Contents/(?:MacOS|Frameworks|Helpers|Library|PlugIns|XPCServices)/", path or "")
    return m.group(1) if m and not re.search(r"/Python\w*\.framework/", path) else ""


def _one_path(text):
    """Whether text, cut from a command line, is one path with spaces in it ("/Users/x/My Apps/Demo.app/…") and not a script
    with arguments: ps puts nothing between the two. After a space an argument is told by how it begins (an option, a
    path) or by "=" or "://" in it, and the script before it by its extension (drive.js)."""
    words = text.split(" ")
    return not (any(re.match(r"[-/]|.*(?:=|://)", w) for w in words[1:])
                or any(re.search(r"\.(?!app$)[a-z]\w{0,3}$", w) for w in words[:-1]))


def _home(argv0, command):
    """The .app a process was started as, or "". An app whose executable is a script runs as its interpreter: the bundle is
    then in the script's path, the first argument after at most one flag of the "#!" line; an app among the script's own
    arguments is not it."""
    if bundle(argv0) or not command.startswith(argv0):
        return bundle(argv0)
    m = re.match(r"\s+(?:-(?!c\s)\S+\s+)?(/.*?\.app/Contents/MacOS/)", command[len(argv0):])
    return bundle(m.group(1)) if m and _one_path(m.group(1)) else ""


def temporary(folder, command):
    """An app the session opened for a trial, not for the person: its bundle is in a temporary or a build folder, or it is a
    browser with a profile of its own. By the path's text alone: a look at the disk (is it a git copy?) may hang on a
    folder macOS guards or a network one. AppTranslocation is where macOS runs a downloaded app from: the person's."""
    if re.search(r"\s--user-data-dir[=\s]", command or ""):
        return True
    if "/AppTranslocation/" in folder:
        return False
    return folder.startswith(TEMP_FOLDERS) or not BUILD_FOLDERS.isdisjoint(folder.lower().split("/")[:-1])


def _hidden(pids):
    """Those of pids whose environment ps does not show (macOS's own binaries, such as a /bin/sh): the same line with -E and
    without. ps did not answer — none."""
    lines = []
    for flags in ("-ww", "-wwE"):
        try:
            out = subprocess.run(["ps", flags, "-o", "pid=,command=", "-p", ",".join(map(str, sorted(pids)))],
                                 capture_output=True, text=True, errors="replace", timeout=20).stdout
        except (OSError, subprocess.SubprocessError):
            return set()
        lines.append({line.strip() for line in out.splitlines()})
    return {int(line.split(None, 1)[0]) for line in lines[0] & lines[1] if line}


def _chain(pid, table):
    """pid and what is above it, up to the one under launchd; [] — the way does not lead there."""
    way = [pid]
    while pid in table and table[pid][0] != 1:
        pid = table[pid][0]
        if pid in way:
            return []
        way.append(pid)
    return way if pid in table else []


def _tops(found, marked, skip, table):
    """{pid of found: its ancestor under launchd}. The way up goes through the session's own processes: the marked ones and
    those that show no environment. Any other one, or one of skip (the caller and what is above it), ends it: the hub's
    own process is there, and an app the hub runs in, such as a terminal, is not opened by the session."""
    ways = {p: _chain(p, table) for p in found}
    unknown = {q for way in ways.values() for q in way if q not in marked and q not in skip}
    passed = (set(marked) | (_hidden(unknown) if unknown else set())) - set(skip)
    return {p: way[-1] for p, way in ways.items() if way and passed.issuperset(way)}


def _apps(tops, homes, lines):
    """{pid: name} of the apps opened for the person among tops ({pid: argv[0]}, the processes under launchd). launchd gave
    no answer — whatever runs from an .app: better a window left open than the person's app closed."""
    jobs = launched()
    if jobs is None:
        jobs = {p: "app" for p in tops if homes[p]}
    return {p: os.path.basename(homes[p]) or jobs[p] for p in tops if p in jobs and not temporary(homes[p], lines[p])}


def _beside(pid, apps, tops, homes):
    """The app a helper that left its parent (a crash handler) belongs to, or None: another executable of the same bundle.
    The app's main executable under launchd is a copy the session ran itself; any other program of the bundle's own code
    that the session left running (a crash handler of that copy) is not told from the app's own and stays."""
    home = bundle(tops[pid])
    return next((a for a in apps if home and homes[a] == home and tops[a] != tops[pid]), None)


def opened(found, marked, skip, procs, table, command_line):
    """{pid: the app's name} for those of the marked processes found that are apps opened for the person and what these
    started. marked — every process with a tree marker, skip — the caller and its ancestors; procs, table, command_line —
    the functions of posix.py. An app that shows no marker itself (its launcher is a script for /bin/sh) is told by what
    it started. launchctl is run once, and only when some of found lead up to launchd. Not macOS — none."""
    if sys.platform != "darwin" or not found:
        return {}
    above = _tops(found, marked, skip, table())
    tops = {p: argv0 for p, (_, argv0) in procs(sorted(set(above.values()))).items()} if above else {}
    if not tops:
        return {}
    lines = {p: command_line(p) for p in tops}
    homes = {p: _home(argv0, lines[p]) for p, argv0 in tops.items()}
    apps = _apps(tops, homes, lines)
    owner = {p: p if p in apps else _beside(p, apps, tops, homes) for p in tops}
    return {p: apps[owner[top]] for p, top in above.items() if owner.get(top)}
