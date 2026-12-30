"""A line of the journal the reader's code fails on makes no row, and the read goes on.

One such line ended the thread that reads the journal: the page stood still from it on, a restart read the same line
again, and the schedule clock fell on it too. The state is folded before the rows are made and reducer.reduce lets no
error out, so only the row is missing; what failed and where is in the log of the process."""
import os
import sys
import traceback

from core import startsnap

_said = set()   # one line of the log for each kind of event and place: a bug may meet thousands


def fed(reader, event, known=None):
    """views.Reader.feed: the event into the reader. Not passed over: a failure of the machine (core/tail.SYSTEM), the read
    is tried again; a snapshot — what comes after it would fold on another state."""
    try:
        reader._feed(event, known)
    except (OSError, MemoryError):
        raise
    except Exception as e:  # noqa: BLE001
        if event["type"] == "core.snapshot":
            raise
        reader.skips = skips(reader) + 1
        where = traceback.extract_tb(e.__traceback__)[-1]
        place = f"{os.path.basename(where.filename)}:{where.lineno}"
        if (event["type"], place) not in _said:
            _said.add((event["type"], place))
            sys.stderr.write(f"journal reader: no row for {event['type']} (#{event.get('seq')}) - {e!r} at {place}\n")


def stamp(count):
    """The mark of a saved reader or parse that went past events (count): the code that could not show them — other code
    may, and makes it anew. None — there were none."""
    return startsnap.mark().get("code", "?") if count else None


def skips(reader):
    """How many events it went past. No field of a reader that went past none: one saved by earlier code fits (tail._fits)."""
    return getattr(reader, "skips", 0)
