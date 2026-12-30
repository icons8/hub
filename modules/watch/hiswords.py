"""hub.json owner_first (core/ownerwords.py): the owner's words that wait at a busy session go into its turn now, by a
rule; no model is asked about them.

The urgency model rates most of them low, so they lay until the end of the turn, and they waited for the pass's other
questions to the model (a line per busy session). So the watchdog looks for them before each question it asks, not
once per pass. Without the key it does here what it did in that place before: reads the journal, or nothing."""
import os
import time

from core import forms, hold, ownerwords, reducer, spool


def of_owner(m):
    """Is the message the owner's: the field, without it the label (both forms of core/forms.py)."""
    f = forms.sender(m)
    return bool(m.get("from_owner")) or (f["kind"] == "owner" if f else (m.get("origin") or "").startswith(forms.OWNER_ORIGINS))


def ruled(st, m):
    """Is the message put into the turn by the rule: the model is not asked about it."""
    return ownerwords.first_on(st) and of_owner(m)


def push(w, now, reread=False):
    """w is the Watcher; reread: read the journal here without the key too. In the order of the queue. The urgency is
    reported once per message, the insertion once per its wait in the queue. "off" in watch.json turns this off too."""
    on = ownerwords.first_on(w.state) and not (w.cfg if w.cfg is not None else w.config()).get("off")
    if on or reread:
        w.refresh(now)
    if not on:
        return
    if (w.hold.event or {}).get("type") == "message.received":   # the journal's last line waits for its verdict (core/hold.py):
        time.sleep(hold.HOLD_MIN + 0.02)                          # a tenth of a second here, or the model's whole answer
        w.refresh(now)
    box = os.path.join(w.state_dir, "spool")
    # the next one may still be on its way (hub.json owner_glue_seconds): the core inserts them together itself
    his = [m for m in w.state["messages"].values() if not reducer.inject_refused(w.state, m) and of_owner(m)
           and not ownerwords.waits(w.state, m) and (m["id"], m.get("since")) not in w.pushed]
    for m in sorted(his, key=reducer.queue_key):
        w.pushed.add((m["id"], m.get("since")))
        if m["id"] not in w.weighed:
            w.weighed.add(m["id"])
            spool.put(box, "message.weighed", m["id"], {"p": 1.0, "channel": "cli", "owner": True}, src="watch")
        spool.put(box, "message.inject", m["id"],
                  {"p": 1.0, "seen_at": w.seen_at, "channel": "cli", "owner": True}, src="watch")
