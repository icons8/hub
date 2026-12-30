"""What the page answers while its reader (core/tail.Tail) is not there yet: "later", never an empty hub.

After a start the list is the core's at once (core/tailstart.bare) and the feeds follow in a minute or so; with no state
of the core to take, nothing is known until the journal is read. An empty snapshot in that time said "No sessions" to an
owner of hundreds. A module of its own: a page server of an earlier release has core/tailstart in memory without this."""
import time


class Busy(Exception):
    """The reader has no answer yet: the page's 503 with Retry-After (modules/web/server.py)."""


def is_bare(tail):
    """The tail's reader has no feeds yet: a feed asked for is "later", not an empty one."""
    return getattr(tail.reader, "bare", False)


def feeds(reader):
    """The rows of every chat (views.Reader.timelines), or Busy."""
    if getattr(reader, "bare", False):
        raise Busy()
    return reader.timelines


def unread(tail):
    """Nothing of the journal is published yet and its first read goes on: the snapshot is an empty hub's, not this one's."""
    return not (tail.ready or tail.published or tail.failed)


def shown(tail):
    """(snapshot, module records) of one journal poll; Busy — the journal is not read yet."""
    if unread(tail):
        raise Busy()
    with tail.changed:   # they change as a pair
        return tail.snapshot, tail.records


def until_read(tail, stop, ping):
    """A stream waits that read out, with a ping every few seconds, not the empty snapshot -> time.monotonic() then."""
    try:
        while unread(tail) and not stop.is_set():
            ping()
            with tail.changed:
                if unread(tail):
                    tail.changed.wait(2)
    except OSError:
        pass   # the client left: the stream's own write finds it
    return time.monotonic()
