"""The agents' Chrome goes with its hub (`hub uninstall`, core/uninstall.halt). It is started apart from hub-up and
outlives it on purpose — a restart of the hub keeps its tabs and sign-ins; a hub taken off the machine left it running
for good, on its port, and it made its profile's folder again after --purge had deleted the state."""
import http.client
import os
import re
import time

import platforms
from modules.browser import browsers, run
from platforms import listing

PORT = re.compile(r"--remote-debugging-port=(\d+)")
SHELL = re.compile(r"""["']?-?(?:[^"'\s]*[/\\])?(?:sh|bash|dash|zsh|ksh|fish|cmd|powershell|pwsh|ssh)(?:\.exe)?["']?(?:\s|$)""", re.I)


def is_chrome(cmd):
    """The main process of a Chrome. A shell or ssh whose text names a profile is none (`sh -c "chrome
    --user-data-dir=…; hub uninstall"` runs this very command)."""
    return run._main_chrome(cmd) and not SHELL.match(cmd)


def _inside(cmd, roots):
    """The command line's --user-data-dir lies in one of these folders."""
    fold = os.path.normcase(cmd)   # Windows: any case and slash
    return any(os.path.normcase(f"--user-data-dir={os.path.join(root, '')}") in fold for root in roots)


def _away(state, cfg):
    """The configured browsers by (profile, port), as patterns of a command line; a wrong entry of hub.json is left out."""
    out = []
    for name, b in (cfg.get("browsers") or {}).items():
        try:
            b = browsers.configured({**cfg, "browsers": {name: b}})[name]
            if b.get("kind") == "local" and not b.get("problem"):
                out.append((run._flag("user-data-dir", browsers.profile_dir(state, name, b)),
                            run._flag("remote-debugging-port", b["port"])))
        except (ValueError, TypeError, AttributeError):
            continue
    return out


def chromes(state, cfg, procs):
    """{pid: command line} of this hub's Chromes: the main process of each whose profile lies in the state folder, and of
    a configured browser with a profile elsewhere — only with its port too, a person may open that profile themselves."""
    roots, away = {state, os.path.realpath(state)}, _away(state, cfg)
    return {pid: cmd for pid, cmd in procs if is_chrome(cmd)
            and (_inside(cmd, roots) or any(d.search(cmd) and p.search(cmd) for d, p in away))}


def _close(url):
    try:
        return browsers.close_browser(url)
    except (OSError, ValueError, http.client.HTTPException):   # a Chrome on its way out, or no Chrome at the port
        return False


def ask(ours, procs, close=_close):
    """Ask each to close itself (its tabs and cookies are written then) — by its port, so not where another program's
    Chrome was started on the same one: the request would reach that."""
    others = {m.group(1) for pid, cmd in procs if pid not in ours and is_chrome(cmd) for m in [PORT.search(cmd)] if m}
    ports = {m.group(1) for cmd in ours.values() for m in [PORT.search(cmd)] if m}
    return [port for port in sorted(ports - others - {"0"}) if close(f"http://127.0.0.1:{port}")]


def stop(state, cfg, wait=run.CLOSE_WAIT):
    """Close this hub's Chromes; what does not leave by itself in `wait` s is stopped with its tree. -> the pids still
    alive (None: the machine's processes cannot be listed)."""
    plat = platforms.current
    procs = listing.processes()
    if procs is None:
        return None
    ours = chromes(state, cfg, procs)
    born = {pid: plat.process_start(pid) for pid in ours}

    def left():   # by pid and start time: a freed number may be another program's by now
        return [pid for pid in ours if plat.alive(pid) and plat.process_start(pid) == born[pid]]
    if ours and ask(ours, procs):
        until = time.monotonic() + wait
        while left() and time.monotonic() < until:
            time.sleep(0.2)
    return plat.stop_processes(left()) if left() else []
