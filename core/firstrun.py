"""The first run of a new hub: from its first start until the person's words get their first answer.

By a core that says so in core.started (MARK). A hub that has nothing yet - no session, no message, no task - becomes
new then: st["first_run"] = {since, seq}, kept for good (the list of a new hub stays calm: the page asks `new`). It
ends with the first answer to the person, whoever gives it (on_result): a turn of the hub on their words, the first
result of a session raised from the first screen, or their card of unfinished work closed or answered (end). A hub an
earlier core started, or one with a history, never gets the field: the page shows it nothing new.

rules(st): the fold rules that came with it hold only after such a start, an earlier journal folds as before. A
rollback leaves the fields in the snapshot; the earlier core moves started_seq on, so the rules do not hold there, and a
first run it answered meanwhile ends at the next start of this one."""
from core import coretext, forms, i18n, ownturns, tools

T = coretext.T
# icons Clean has a character for (modules/web/static/clean/faces.js FACES, TAGS; a test holds them to it)
KNOWN = {"disk": "\U0001F575", "downloads": "\U0001F9E9", "document": "\U0001F50D"}
FACES = ("\U0001F680", "\U0001F9ED", "\U0001F4CA", "\U0001F52C", "\U0001F9EA", "\U0001F58C", "\U0001F4AC", "\U0001F41B",
         "\U0001F319", "\U0001F30A", "\U0001F3A7", "\U0001F9CA")
MARK = "first_run"        # core.started: this core knows the first run
RULES = "first_rules"     # the state: the seq of such a start


def started(st, data):
    """core.started (before the fold writes anything else of it): the rules, and a hub with nothing in it is new."""
    if not data.get(MARK):
        st.pop(RULES, None)
        return
    st[RULES] = st["started_seq"]
    if MARK not in st and not (st["sessions"] or st["messages"] or st["delegations"]) and not met(st):
        st[MARK] = {"since": st["started"]}
    elif on(st) and any(s.get("owner_reply") for s in st["sessions"].values()):
        end(st, st["started"], "earlier core")   # answered while an earlier core ran


def met(st):
    o = st["owner"]
    return bool(o.get("greeted") or o.get("invited") or o.get("seen"))


def rules(st):
    return RULES in st and st[RULES] == st.get("started_seq")


def new(st):
    """A hub born with the first run, also after it is over."""
    return bool(st.get(MARK))


def on(st):
    """Nobody has answered the person yet."""
    return new(st) and "ended" not in st[MARK]


def end(st, ts, why):
    """The first answer: the first run is over (once)."""
    if on(st):
        st[MARK].update(ended=ts, why=why)


def on_engine(st, main, allowed):
    """engines.set: a session whose engine is off now and that has never run waits for the sign-in of the new one, no
    conversation ties it to the old (a task given before any sign-in, then "ChatGPT" chosen). -> the other sessions."""
    rest = []
    for sess in st["sessions"].values():
        if sess.get("state") != "removed" and sess.get("engine") not in (None, *allowed) and never_ran(st, sess):
            sess["engine"] = main
            sess.pop("model", None)
        else:
            rest.append(sess)
    return rest


def on_result(st, sess, ev):
    """turn.result, after the fold has put it where it goes: an answer to the person ends the first run. Not words said
    on the way, not a failure (a limit, a sign-in refused): neither is an answer."""
    from core import infeed
    ownturns.over(sess)
    said = infeed.landed(st, ev["seq"])
    if sess and not (ev.get("data") or {}).get("is_error") and (said or sess.get("owner_reply") == ev["seq"]):
        end(st, ev["ts"], "answer")


def face(st, raiser, name):
    """The own icon of an executor at its birth: its raiser's. On a hub born with the first run an executor of the hub gets
    one of its own (Clean draws its character by it): the person meets it in the hub's feed, not as one more hub. The
    known task words have theirs, any other name the first free one from its place in the list."""
    if not (rules(st) and new(st) and raiser.get("kind") == "hub"):
        return raiser.get("own_icon")
    known = KNOWN.get(name.rstrip("0123456789").rstrip("-"))
    if known:
        return known
    used = {s.get("own_icon") or s.get("icon") for s in st["sessions"].values() if s.get("state") != "removed"}
    at = sum(map(ord, name)) % len(FACES)
    order = FACES[at:] + FACES[:at]
    return next((e for e in order if e not in used), order[0])


def shown(st, sess, row):
    """The state fields of a snapshot row: in the first run a session that waits for the program or the sign-in (signin:
    true), or beside one the service refused, is quiet, not "starting" - the person would read it as "it begins now"."""
    from core import sessionrows, trouble
    if row["state"] != "starting" or not on(st):
        return row
    held = [x for _, s in sessionrows.listed(st) if s.get("engine") == sess.get("engine")
            for x in [trouble.view(st, s).get("trouble") or {}]]   # what stopped another session of its service
    limit = next((x for x in held if x.get("kind") == "limit"), None)
    if never_ran(st, sess) and (st.get("login_missing") or st.get("claude_missing")) or any(
            x.get("kind") in ("plan", "auth") for x in held):
        return {**row, "state": "idle", "label": i18n.t("core.views.state.signin"), "signin": True}
    return {**row, "state": "idle", "label": i18n.t("core.views.state.idle"), "trouble": limit} if limit else row


def view(st):
    """{"first_run": {on, since}} of the snapshot, {} for any other hub."""
    return {MARK: {"on": on(st), "since": st[MARK]["since"], **({"signed": True} if on(st) and signed(st) else {})}} if new(st) else {}


def signed(st):
    """A session has come up and nothing says the sign-in is lost since. The page looks at the sign-in by itself, every
    two seconds, and may be behind: it does not ask to sign in on such a word of the core."""
    live = [s for s in st["sessions"].values() if s.get("state") != "removed"]
    return any(s.get("ever_started") for s in live) and not (st.get("login_missing") or st.get("claude_missing")) \
        and not any((s.get("trouble") or {}).get("kind") in ("plan", "auth") for s in live)


def never_ran(st, sess):
    """No process of this session has ever come up: it waits for the program or the sign-in of a new hub. A start of
    the hub meanwhile is no crash of it, and no conversation ties it to an engine. The liaison and a critic are the core's."""
    return rules(st) and not sess.get("ever_started") and not sess.get("has_history") and not sess.get("spawned") \
        and not sess.get("liaison") and not sess.get("critic")


def launch(st, action, codex_signed):
    """A held launch on an engine the hub has turned off, of a session that never ran and is on another one now
    (on_engine): a launch anew on that one once it has a sign-in (codex_signed; Claude Code is asked at the launch itself);
    till then the old action, for the choice taken back or the restart onto the new engine. None - not such a session."""
    from core import engines, reducer
    sess = st["sessions"].get(action["session"]) or {}
    if not never_ran(st, sess) or sess.get("engine") in (None, action.get("engine")):
        return None
    if sess["engine"] == engines.CODEX and not codex_signed():
        return action
    return reducer.spawn_action(reducer.copy_state(sess), st=st)


def crash(st, sess, data):
    """Does this respawn count toward the raises in a row without a start (machines.MAX_RESTARTS)?"""
    return 0 if data.get("why") == "reconcile" and never_ran(st, sess) else 1


# --- the greeting of an earlier core: written by it, folded here (a journal, a rollback) ---------------------------------
INVITE = T("core.msg.invite",
           "The hub has started for the first time and the owner has not written yet. Greet them first, now, without "
           "waiting for their word: introduce yourself and the hub following ONBOARDING.md (next to your CLAUDE.md), "
           "steps 1 to 4 only, the address book step waits for their first word. Your answer is that one greeting: short "
           "blocks, no long dashes (never the character —, use a comma, a colon or a full stop), no remarks on what you "
           "are doing. Write in {language}. If they write before you finish, answer them in the same turn.")
AFTER_INVITE = (", the first message, you have greeted them already: no second introduction, only the address book "
                "step of ONBOARDING.md (step 6), quietly, and answer their words")


def introduction(st, data, first_word):
    """What an earlier core added to the label of the person's first message; nothing now: it is a task, do it. A reply
    to an answer had none: the conversation is already going."""
    if rules(st) or data.get("quote") or data.get("reply_to") or not first_word(st):
        return ""
    return AFTER_INVITE if st["owner"].get("invited") else \
        ", the first message: first introduce the owner to the hub following ONBOARDING.md"


def invited(st, ev, data, hub, new_message, first_word):
    """owner.invited: the earlier core's order to greet, one message, and only while nobody has written."""
    if data.get("channel") != "core":
        raise tools.Rejected(T("core.reducer.invite_who", "the core invites the owner"))
    if not hub or st["owner"].get("invited") or not first_word(st):
        return   # a fact with no consequences: the invitation was made, or the owner has already written
    st["owner"]["invited"] = ev["ts"]
    new_message(st, f"m{ev['seq']}", hub, INVITE.format(language=i18n.name(data.get("lang"))), ev["ts"],
                origin=forms.ORIGIN_CORE)
