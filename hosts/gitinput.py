"""What git reads from its stdin comes from a file without a name, not from a pipe.

With a pipe for the input and one for the output, one side must never block in a write. subprocess asks select first, but
on macOS select counts the size a pipe may still grow to: when the kernel is out of memory for pipes, it does not grow,
and the write blocks. git, whose output nobody reads meanwhile, blocks in its own write, and the call's timeout is never
looked at (2026-12: `git cat-file --batch` over a big repo's small blobs hung for hours under the repo's lock). A file is
read at git's own pace, only the output goes through pipes.
Not for a secret: the text is on the disk while git runs (platforms' run(input=) keeps to a pipe)."""
import tempfile

import platforms


def run(args, timeout, input=None, **kw):
    """platforms.current.run with input (bytes, or a text written as UTF-8) from a temporary file; None — as it is."""
    if input is None:
        return platforms.current.run(args, timeout, **kw)
    with tempfile.TemporaryFile() as f:
        f.write(input if isinstance(input, bytes) else input.encode("utf-8", "replace"))
        f.seek(0)
        return platforms.current.run(args, timeout, stdin=f, **kw)
