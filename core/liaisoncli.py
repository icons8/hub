"""What `hub` lets the bus's liaison run (core/liaison.py): the second wall behind its shell guard
(hooks/liaison_guard.py), the same on Claude and on Codex. The guard sees only the words of a command; here stands what
the words do not say — whose card `hub show qN` is. The liaison reads another hub's words, so a card it did not ask
itself is never printed, and the refusal does not tell a foreign card from a number that is none."""
import sys

from core import i18n, journal, liaison


def run(me, argv, state_dir):
    """The session `me` called `hub <argv>`: True — done here; False — `hub` goes on (another session, or a command of
    the liaison's own); a command closed to the liaison ends the process with the list of what is open. Local commands
    (a browser, a file copy) never reach the core's checks, so they are refused here. `hub contacts` refuses it itself,
    with its own reason."""
    if me != liaison.NAME:
        return False
    if not liaison.shows_own(argv):
        if argv[0] in (*liaison.COMMANDS, "contacts") or liaison.may_run(argv):
            return False
        sys.exit(i18n.t("cli.bus.liaison_closed", cmd=argv[0]))
    lines = own_card(state_dir, argv[1])
    if not lines:
        sys.exit(i18n.t("cli.bus.liaison_closed", cmd=" ".join(argv)))
    print("\n".join(lines))
    return True


def own_card(state_dir, qid):
    """The lines of card qid if the liaison asked it itself, else []: the core's state holds it as the card of the
    system liaison's session, and the journal has it as that session's form."""
    st = journal.load_state(state_dir)
    if not _held(st, qid) or not _its_form(journal.event_at(state_dir, int(qid[1:]), accepted=True) or {}):
        return []
    from types import SimpleNamespace

    from core import views
    return views.entry(state_dir, qid, SimpleNamespace(state=st))


def _held(st, qid):
    """Card qid is known to the state as one of the liaison's: open, one of its last closed, or answered by the owner's
    words to it (such a card leaves no record of its own, the message names it). An earlier session of that name, a
    removed one and any other session are not it. Not a card of the core put on it (a held message, an outgoing text):
    that is the owner's and carries another session's or another hub's words."""
    sess = (st.get("sessions") or {}).get(liaison.NAME) or {}
    if not liaison.is_liaison(st, liaison.NAME) or sess.get("state") == "removed":
        return False
    for card in [*(sess.get("asks") or []), *(sess.get("answered") or [])]:
        if card.get("id") == qid:
            return not card.get("hubbus")
    return any(m.get("answers_question") == qid and m.get("session") == liaison.NAME
               for m in (st.get("messages") or {}).values())


def _its_form(ev):
    """The journal's event is a form the liaison put to the owner (a card of the core is an event of another kind)."""
    return ev.get("type") == "permission.requested" and ev.get("entity") == liaison.NAME \
        and (ev.get("data") or {}).get("tool") == "AskUserQuestion"
