"""The icon of a direction's tile by a word (core/diricon.py): `hub session icon <name> --picture "<words>"` and
`hub direction new <slug> --icon "<words>"`. The same search and the same kept file as the page's picker (modules/web/iconsearch.py)."""
import threading
import time

from core import coretext, diricon, i18n, layout
from modules.web import iconsearch

WAIT = 10    # seconds for the words, the search and the picture together
WORDS = 3


def find(words, state_dir, wait=WAIT):
    """({id, name}, None) — the first icon of the first word that finds any, its file kept; (None, "none" | "offline")."""
    words = [w for w in (" ".join(x.split()) for x in str(words or "").split(",")) if w][:WORDS]
    got, answers = [(None, "offline")], {}

    def ask(word):
        answers[word] = iconsearch.search(word)

    def look():
        # together: three words one after another do not fit into the wait (a search takes 3 s, the picture as much)
        asked = [threading.Thread(target=ask, args=(word,), daemon=True) for word in words]
        for t in asked:
            t.start()
        fail, until = "none", time.monotonic() + wait * 0.6   # the rest is for the picture
        for word, t in zip(words, asked):
            t.join(max(0, until - time.monotonic()))   # one that hangs does not take the others
            status, body = answers.get(word, (0, {}))
            if status == 200 and body["icons"]:
                if iconsearch.keep(state_dir, body["icons"][0]["id"]):
                    got[0] = (body["icons"][0], None)
                return
            fail = fail if status == 200 else "offline"
        got[0] = (None, fail)
    # a thread: the limit of a request is per read, and a name lookup has none
    t = threading.Thread(target=look, daemon=True)
    t.start()
    t.join(wait)
    return got[0]


def name(session, words, put, refused, state, state_dir, who):
    """The picture of `session` by the words; who — the sender as the core sees it; put(type, entity, data) → seq
    or None, refused — the seqs the core refused (put has said why).
    Returns the exit code; what came of it is printed. A person's emoji stays: the event names the whole look."""
    why = diricon.refusal(state(), session, who)
    if why:
        print(coretext.human(why))
        return 2
    pic, fail = find(words, state_dir)
    if not pic:
        print(i18n.t("cli.direction.icon_none" if fail == "none" else "cli.direction.icon_offline"))
        return 2
    sess = state()["sessions"].get(session) or {"state": "removed"}
    look = {"icon": sess.get("own_icon")} if who.get("owner") and sess["state"] != "removed" else {}
    seq = put("session.iconed", session, {**look, "picture": pic})
    if seq is None or seq in refused:
        return 2
    print(i18n.t("cli.direction.icon_set", name=pic["name"]))
    return 0


def led(session, names, given, handed, words, put, refused, state, state_dir, who):
    """The end of `hub direction new` and `lead` (handed): the direction's session, which may not be there yet, and for a new
    direction its icon by --icon; without it, where icons are named by the sessions, how to. names — the direction's, the
    former ones too; given — the command has named its lead (the owner's terminal without --session names none, and the icon
    makes no lead of a session called as the direction). Nothing here fails the command."""
    st = state()
    if layout.who_may(st, who) and who.get("sender") != session:
        return   # the core has refused this lead already
    sess = st["sessions"].get(session) or {}
    gone = sess.get("state", "removed") == "removed"
    if gone:
        print(i18n.t("cli.direction.no_lead_yet", name=session, slug=names[0]))
    if handed:
        return
    if words and not given and (gone or sess.get("backlog") not in names):
        print(i18n.t("cli.direction.icon_no_lead", slug=names[0]))
    elif words:
        name(session, words, put, refused, state, state_dir, who)
    elif not who.get("owner") and diricon.on(st) and not diricon.refusal(st, session, who):
        print(coretext.human(diricon.HOW.format(name=session)))
