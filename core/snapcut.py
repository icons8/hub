"""What the page's snapshot leaves out of two sections that only grow on a long-lived hub (core/views.Reader.snapshot):
delivered messages and finished schedule jobs. Their records no longer change, and with thousands of them they were most
of the snapshot sent on every connect. The page reads the rest on demand: the feed rows bring their messages' records
(Reader.message_records), the schedule screen reads every finished job (`GET /api/schedule/ended`)."""

from core import reducer, restart, spoken

MESSAGES_SETTLED_SHOWN = 400  # delivered messages whose records a snapshot carries (the newest by delivery)
LIVE_JOBS = ("active", "paused", "expired")   # the jobs a screen acts on; expired waits for a decision
SCHEDULE_ENDED_SHOWN = 30   # finished jobs (done, removed) a snapshot carries: the newest by the time they ended


def messages(rows):
    """The messages whose records a snapshot carries: every one not delivered yet (queued, typing, failed, aside) and the
    newest MESSAGES_SETTLED_SHOWN delivered."""
    rows = list(rows)
    settled = [(m.get("delivered_at") or 0, i, m["id"]) for i, m in enumerate(rows) if m["state"] == "delivered"]
    if len(settled) <= MESSAGES_SETTLED_SHOWN:
        return rows
    settled.sort(reverse=True)   # the same second: the later arrival is the newer
    old = {mid for _, _, mid in settled[MESSAGES_SETTLED_SHOWN:]}
    return [m for m in rows if m["id"] not in old]


def outrun(line, shown, edit, limit):
    """Whether a page that knows live timeline line up to this edit has no row in common with it: the timeline is full
    (cut to limit) and every row is newer, so rows between the two are gone from here - added to the page's, it would
    leave a hole. A short timeline (a renamed session's, one emptied by a rotation) was not cut: nothing is missing.
    shown — the rows of it a page gets: with none (service rows alone) the page keeps what it has, not an empty feed."""
    return bool(shown) and len(line) >= limit and all(it.get("rev", 0) > edit for it in line)


def _unread(st):
    """Inserted mid-turn and no turn with its mark has started yet (insertback.unread): Claude Code reads stdin only between
    steps, so "delivered" would say more than the core knows."""
    return {i for s in st["sessions"].values() for i in s.get("inserted_unread") or ()
            if (st["messages"].get(i) or {}).get("state") == "delivered"}


def records(st, rows, labels, now=None):
    """The delivery records of these messages as the page reads them (the snapshot's messages, the feed's own records);
    labels — views.MESSAGE_LABELS; now — the snapshot's clock (without it nothing is said about the restart hold)."""
    unread = _unread(st) if rows else set()
    return {m["id"]: {"state": m["state"], "inserted_unread": m["id"] in unread,
                      # put there by the core itself while a command runs (core/fyistep.py): nobody hurried the session
                      **({"in_step": True} if m.get("in_step") and m["id"] in unread else {}),
                      "label": labels.get("unread" if m["id"] in unread else m["state"], m["state"]),
                      "reason": m.get("reason"), "attempt": m["attempt"],
                      "delivered_at": m.get("delivered_at"),  # where the message takes its place in the timeline
                      # queued: Haiku's "urgent?" estimate and whether it can be injected mid-turn (owner decision 2026-10-01)
                      "urgency": m.get("urgency"), "injectable": reducer.injectable(m) and not m.get("held"),   # held: the hub decides first (inject_refused)
                      # an "FYI" that is already being typed together with its carrier cannot be removed
                      "removable": reducer.removable(m) and (st["messages"].get(m.get("with") or "") or {})
                      .get("state") != "typing",
                      "command": bool(m.get("command")),   # /compact etc.: typed means it is being executed
                      "fyi": bool(m.get("fyi")),   # `hub send --fyi`: does not start a turn, rides with the next one
                      # a waiting hub restart keeps it from a free session until then (the strip says why it waits)
                      **({"held_until": end} if (end := restart.held_until(st, m, now)) else {}),
                      **spoken.fields(m)}   # said aloud or dictated: "Send again" says so too (js/strip.js resend)
            for m in rows}


def ended(jobs):
    """The finished jobs among these (done, removed)."""
    return [j for j in jobs if j["state"] not in LIVE_JOBS]


def jobs(rows):
    """The schedule jobs a snapshot carries: every live one and the newest SCHEDULE_ENDED_SHOWN finished, ordered as the
    schedule screen orders its finished list."""
    rows = list(rows)
    done = ended(rows)
    if len(done) <= SCHEDULE_ENDED_SHOWN:
        return rows
    key = lambda j: j.get("since") or j.get("last_run") or 0   # noqa: E731
    old = {j["id"] for j in sorted(done, key=key, reverse=True)[SCHEDULE_ENDED_SHOWN:]}
    return [j for j in rows if j["id"] not in old]
