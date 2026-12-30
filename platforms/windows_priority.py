"""The priority part of the Windows adapter (platforms/windows.py): who gets the processor first."""
import ctypes
from ctypes import wintypes

# Priority classes (creationflags). The Task Scheduler starts the hub task at priority 7 (below normal), and every child
# inherits it: under a full CPU (a heavy program rendering at normal priority) the core, the page and Telegram got no
# processor for minutes (no journal event at all, the page and the bot silent). The hub's own parts run at
# normal priority; sessions and plugin processes (their heavy commands: whisper, Chrome, ffmpeg) stay below normal, so
# the owner's work in other programs still comes first.
NORMAL = 0x00000020
BELOW_NORMAL = 0x00004000
ABOVE_NORMAL = 0x00008000
CLASSES = 0x00000020 | 0x00000040 | 0x00000080 | 0x00000100 | 0x00004000 | 0x00008000
_PROCESS_SET_INFORMATION = 0x0200


def go_first(pid):
    """The process goes before the hub's own work - its sessions' tests, builds, browsers: above normal priority. -> it does."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    for name, args, res in (("OpenProcess", (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD), wintypes.HANDLE),
                            ("SetPriorityClass", (wintypes.HANDLE, wintypes.DWORD), wintypes.BOOL),
                            ("CloseHandle", (wintypes.HANDLE,), wintypes.BOOL)):
        fn = getattr(k32, name)
        fn.argtypes, fn.restype = args, res
    proc = k32.OpenProcess(_PROCESS_SET_INFORMATION, False, int(pid))
    if not proc:
        return False
    try:
        return bool(k32.SetPriorityClass(proc, ABOVE_NORMAL))
    finally:
        k32.CloseHandle(proc)
