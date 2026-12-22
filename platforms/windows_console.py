"""The console part of the Windows adapter (platforms/windows.py): whether a person can type into a stream."""
import ctypes
import re
from ctypes import wintypes

_FILE_TYPE_PIPE, _FILE_NAME_INFO = 3, 2
_PTY_PIPE = re.compile(r"\\(?:msys|cygwin)-[0-9a-f]+-pty\d+-(?:from|to)-master(?:-nat)?", re.I)


def is_terminal(stream):
    """A person may be typing into this standard stream: a console, or the pipe a Git Bash (MSYS) or Cygwin window gives
    a native program. isatty() is wrong both ways here: it is True for NUL (a script with no input) and False for that pipe."""
    import msvcrt
    handle, k32 = msvcrt.get_osfhandle(stream.fileno()), _kernel32()
    if k32.GetConsoleMode(handle, ctypes.byref(wintypes.DWORD())):
        return True
    return k32.GetFileType(handle) == _FILE_TYPE_PIPE and bool(_PTY_PIPE.fullmatch(_pipe_name(k32, handle)))


def _pipe_name(k32, handle):
    """The pipe's own name without the device ("" — not told): FILE_NAME_INFO is a length in bytes and the characters."""
    buf = ctypes.create_string_buffer(4 + 2 * 1024)
    if not k32.GetFileInformationByHandleEx(handle, _FILE_NAME_INFO, buf, len(buf)):
        return ""
    size = int.from_bytes(buf.raw[:4], "little")
    return buf.raw[4:4 + size].decode("utf-16-le", "replace")


def _kernel32():
    """A handle is a pointer: without the prototypes ctypes would pass it as a 32-bit int."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    for name, args, res in (("GetConsoleMode", (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)), wintypes.BOOL),
                            ("GetFileType", (wintypes.HANDLE,), wintypes.DWORD),
                            ("GetFileInformationByHandleEx", (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                                              wintypes.DWORD), wintypes.BOOL)):
        fn = getattr(k32, name)
        fn.argtypes, fn.restype = args, res
    return k32
