"""The machine's processes with their command lines, for a command that looks for what a hub left running
(modules/browser/leave.py): on Windows it takes seconds — not for a tick."""
import os
import subprocess

from platforms import current

# UTF-8 said aloud: a pipe gets the OEM code page, which loses the letters of a folder's name
WINDOWS = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-CimInstance Win32_Process | "
           "Where-Object { $_.CommandLine } | ForEach-Object { \"$($_.ProcessId) $($_.CommandLine)\" }")


def processes():
    """[(pid, command line)], one whose line cannot be read left out; None when they cannot be listed. Linux: /proc (a
    container may have no `ps`); macOS: ps, -ww: whole lines."""
    if os.path.isdir("/proc/self"):
        try:
            return [(int(n), line) for n in os.listdir("/proc") if n.isdigit() for line in [current.command_line(n)] if line]
        except OSError:
            return None
    cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command", WINDOWS] if os.name == "nt" \
        else ["ps", "-axww", "-o", "pid=,command="]
    try:   # a program opened from the Dock has no LANG, and ps of macOS escapes every other letter in the C locale
        r = subprocess.run(cmd, capture_output=True, timeout=60, stdin=subprocess.DEVNULL,
                           env={**os.environ, "LC_ALL": "en_US.UTF-8"})
    except (OSError, subprocess.SubprocessError):
        return None
    rows = [line.strip().partition(" ") for line in r.stdout.decode("utf-8-sig", "replace").splitlines()]
    return [(int(pid), cmd.strip()) for pid, _, cmd in rows if pid.isdigit()] or None
