"""A question of a session that works for the owner through the hub stands in the hub's own chat at once.

On a new hub a person talks to the hub and does not open the sessions it raises: a question asked in a session's chat is not
seen. The model of the hub could show it (`hub question show`), but only if it thought of it. So the core does: the card is
one, in the session's chat and in the hub's (`shown`, as question.shown sets it), an answer from any place closes both.

Whose question: a helper raised on the first screen (its record names the hub: `in_feed`), or an executor the hub raised in a
chain the owner's own message began (core/chain.root), not a firing of the schedule. Only on a hub born with the new first
run (st["first_run"]): on every other one the chats stay as they were."""
from core import chain


def _is_hub(st, name):
    return (st["sessions"].get(name or "") or {}).get("kind") == "hub"


def hub_for(st, sess, did):
    """The hub whose chat shows a question `sess` asks now on the task `did`, or None."""
    if not st.get("first_run"):
        return None
    if _is_hub(st, sess.get("in_feed")):
        return sess["in_feed"]
    up = sess.get("raised_by")
    if sess.get("role") != "executor" or not _is_hub(st, up):
        return None
    d = st["delegations"].get(did or "") or {}
    return up if chain.task_root(d) and not d.get("via_schedule") else None


def field(st, sess, did):
    """The field of a new card: {"shown": hub} or {}."""
    hub = hub_for(st, sess, did)
    return {"shown": hub} if hub else {}
