"""What `hub` lets the bus's liaison run (core/liaison.py): the second wall behind its shell guard
(hooks/liaison_guard.py), the same on Claude and on Codex. The guard sees only the words of a command; here stands what
the words do not say — whose card `hub show qN` is. The liaison reads another hub's words, so a card it did not ask
itself is never printed, and the refusal does not tell a foreign card from a number that is none."""
import sys

from core import i18n, journal, liaison


def run(argv, state_dir):
    """The liaison called `hub <argv>`: True — done here; False — the command is its own, `hub` goes on; a closed one
    ends the process with the list of what is open. `hub contacts` refuses it itself, with its own reason."""
    if liaison.shows_own(argv):
        lines = own_card(state_dir, argv[1])
        if lines:
            print("\n".join(lines))
            return True
    elif argv[0] in (*liaison.COMMANDS, "contacts") or liaison.may_run(argv):
        return False
    sys.exit(i18n.t("cli.bus.liaison_closed", cmd=" ".join(argv[:2]) if liaison.shows_own(argv) else argv[0]))


def own_card(state_dir, qid):
    """The lines of card qid if the liaison asked it itself, else []. Its own is what the core's state holds among the
    cards of the system liaison's session (open, or one of its last closed: an earlier session of that name, a removed
    one and any other session are not it) and what the journal has as its form. A card of the core put on it (a held
    message, an outgoing text) is the owner's: it carries another session's or another hub's words."""
    st = journal.load_state(state_dir)
    sess = (st.get("sessions") or {}).get(liaison.NAME) or {}
    if not liaison.is_liaison(st, liaison.NAME) or sess.get("state") == "removed":
        return []
    held = next((a for a in [*(sess.get("asks") or []), *(sess.get("answered") or [])] if a.get("id") == qid), None)
    if held is None or held.get("hubbus"):
        return []
    ev = journal.event_at(state_dir, int(qid[1:]), accepted=True) or {}
    if ev.get("type") != "permission.requested" or ev.get("entity") != liaison.NAME \
            or (ev.get("data") or {}).get("tool") != "AskUserQuestion":
        return []
    from types import SimpleNamespace

    from core import views
    return views.entry(state_dir, qid, SimpleNamespace(state=st))
