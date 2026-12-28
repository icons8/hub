"""A thin first snapshot for /api/stream?delta=2&lean=thin (feature `stream.lean`).

On a long-lived hub most of the first `snapshot` event is executors that handed in their work (`retired`): a thousand
and more of them, almost none on a phone's first screen, and the phone draws nothing before it has the whole event. A
stream that asks `lean=thin` gets the same sections and every session in its first snapshot; a quiet retired session
(nothing for the owner: read, no card, no question) is cut to THIN, the fields that place its row and name it. One that
wants the owner's eye goes whole, so the list's sections ("Waiting", "Answered you", "Sent on their own") are those of
the whole snapshot. Right after it (REST_AFTER, a wait tests use to hold it back) the next `patch` brings the cut
sessions whole as an ordinary item delta (stream_delta.py). A client that applies delta patches needs nothing new: the snapshot plus that patch is the snapshot
a plain stream sends.

The cut happens only when it pays: with fewer than MIN retired sessions the first snapshot goes whole, as it does to a
stream that does not ask. Works on the JSON the stream has already built; nothing is kept per connection.
"""
import json
from urllib.parse import parse_qs, urlsplit

from modules.web import stream_delta

# what a quiet retired session keeps in the first snapshot: what names its row (name, label, status, stopped, the icon),
# where the row stands and its time (role, kind, raised_by, backlog, system, since, out_head_ts, state) and its marks
# (unread, seen, last_out); its task (about) comes with the rest, as agreed: the bulk of the text
THIN = frozenset(("name", "state", "since", "out_head_ts", "role", "kind", "raised_by", "backlog", "retired", "label",
                  "status", "stopped", "icon", "own_icon", "own_picture", "system", "last_out", "seen", "unread", "cwd",
                  "engine", "model"))
MIN = 200          # retired sessions below which the first snapshot goes whole: the cut would save little
REST_AFTER = 0    # seconds between the first snapshot and the patch with the rest: none measured better (see the PR)


def asked(path):
    """Whether the stream at this request path asked for a thin first snapshot (?delta=2&lean=thin): only a delta
    stream can take the rest as an item delta."""
    query = parse_qs(urlsplit(path).query)
    return query.get("delta") == ["2"] and query.get("lean") == ["thin"]


def start(put, flush, parts, news, lean, stop):
    """Send the start of a stream: the first snapshot built from parts ({section: its JSON}) and the feed posts that
    follow it (stream_feed.py). A lean stream whose snapshot was cut gets the rest as patch 1, REST_AFTER seconds after
    the first one went out (flush), unless the hub stops (stop, an Event) meanwhile. The frame number reached."""
    first = (thin(parts) if lean else None) or parts
    put(("event: snapshot\ndata: {" + ",".join(f"{json.dumps(k)}:{v}" for k, v in first.items()) + "}\n\n").encode())
    for event in news:
        put(event)
    if first is parts:
        return 0
    flush()
    if REST_AFTER and stop.wait(REST_AFTER):
        return 0
    rest = stream_delta.patch(first, parts, 1)
    if not rest:
        return 0
    put(f"event: patch\ndata: {rest}\n\n".encode())
    return 1


def quiet(s):
    """A retired session with nothing for the owner: what puts a row into the list's sections of what needs him (an
    unread result, a card or a question, a terminal window, a tool request for him) is absent."""
    return (s.get("retired") is True and not s.get("unread") and not s.get("attention") and not s.get("pending")
            and not s.get("terminal") and s.get("status") != "waiting"
            and not any(isinstance(r, dict) and r.get("state") == "needs-owner" for r in s.get("requests") or []))


def thin(parts, least=None):
    """parts: {section: its JSON} of the first snapshot. The same parts with every quiet retired session cut to THIN,
    or None when there is nothing worth cutting (fewer than `least` retired sessions, or `sessions` is not a list of
    objects)."""
    text = parts.get("sessions")
    if not text:
        return None
    try:
        sessions = json.loads(text)
    except ValueError:
        return None
    if not isinstance(sessions, list) or not all(isinstance(s, dict) for s in sessions):
        return None
    if sum(1 for s in sessions if s.get("retired") is True) < (MIN if least is None else least):
        return None
    cut = [{k: v for k, v in s.items() if k in THIN} if quiet(s) else s for s in sessions]
    return {**parts, "sessions": json.dumps(cut, ensure_ascii=False)}
