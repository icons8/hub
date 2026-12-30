"""A turn the Claude or ChatGPT account did not let through, said in plain words on a hub born with the new first run
(st["first_run"], core/firstrun.py): the page showed a person the raw English line of the API ("API Error: 403 ...").

- `trouble` of a snapshot's row: {"kind", "engine", "until"?, "own"?}, while it holds. `own`: refused again after another
  session's turn went through - the refusal is of this session alone (a key in its project), until its own turn goes
  through or another sign-in (`refused_alone` of the session: the engine). "plan": the account has no access (its plan);
  "auth": the sign-in is over; "net": the network is down, it goes on by itself; "limit": the window is used up, `until` when it renews, None when nobody said. The page has the
  words and the buttons (static/js/trouble.js).
- the way is open again after "plan" or "auth": another sign-in (claude.signed_in, written by the setup's step; codex.login), the
  session moved to the other engine, or another session's turn went through (a plan paid for, a sign-in from a terminal). Then
  the core gives the refused messages to the session again, or tells it to go on when it had begun.

The words of a refusal (Claude Code's error reference and its FAQ, 28.12; the first is in the program 2.1.358 too):
- "Claude Code can't use your Claude subscription, usually because your plan has ended or a payment is past due";
- "Your organization has disabled Claude subscription access for Claude Code" (up to 2.1.3xx, for the same answer of the API);
- "Claude Max, Ultra, or Pro is required to connect to Claude Code"; "Claude Code access has not been granted for this account".
"API Error: 403 Request not allowed" is said both of a plan with no Claude Code and of a network the API refuses (a VPN,
reducer.NO_ROUTE_TEXT). `maybe` marks it: the page calls it the plan only when the sign-in names no paid one. Not tried on a
real account of the free plan.

On any other hub the rows and the state stay as they were. One thing here is every hub's: an account of the pool whose plan has
ended is a refused account (no_plan, held; reducer._login_refused, _refuse_login) - the pool takes the next one."""
import re

from core import codexshared, forms, limitresume, taskcarry
from core.coretext import T

SIGNED_IN = "claude.signed_in"
PLAN = re.compile(r"can.t use your claude subscription|disabled claude subscription access"
                  r"|oauth_(?:org_not_allowed|not_allowed_for_organization)"
                  r"|\bclaude\b.{0,40}\bis required to connect to claude code|claude code access has not been granted"
                  r"|organization has been disabled", re.I)
AGAIN = T("core.msg.signed_in_again",
          "The account that was signed in refused your last turn before any of it was done; another one is signed in now. The "
          "message that turn was on, do it now:\n\n{text}")
GO_ON = T("core.msg.signed_in_go_on",
          "The account refused your last turn in the middle of it; the way is open again. Look at where you stopped and "
          "continue the work from there, without repeating what is done.")
# a session put to sleep stays asleep; an executor that stopped on this does not fall asleep by itself (executors._asks)
OPEN = ("idle", "busy", "dialog", "starting", "parked")
AFTER = (forms.LIMIT, forms.NETWORK, forms.RESTART)   # the causes of the core's own "go on" after a cut: not what was asked


# how long the pool leaves an account whose plan has ended: a plan does not come back in minutes as a sign-in does. An hour the
# first time (just paid for), a day when it is refused again after that: with every account like this, or the others at their
# limit, the pool would otherwise go round them each hour. An answer on the account (a turn, "Refresh") ends it at once; so does
# the owner's "use it anyway" (asked_anyway)
HOLD, HOLD_AGAIN = 3600, 86400


def code(msg):
    """The API's own code of a failed turn from Claude Code's result line (2.1.302 and later), for turn.result: it stays when
    the words change with the program's version."""
    got = msg.get("api_error_code")
    return {"api_error_code": got[:80]} if msg.get("is_error") and isinstance(got, str) and got else {}


def said(data):
    """A failed turn's words with the API's code after them: what the patterns of the failures read."""
    return f"{data.get('text') or ''} {data.get('api_error_code') or ''}".strip()


def no_plan(data):
    """Was the turn refused because the account has no access to Claude Code (its plan ended, was never paid for)?"""
    return bool(data.get("is_error") and PLAN.search(said(data)))


def held(was, data, ts, gen):
    """The pool's record of an account whose sign-in was refused (st["account"]["refused"]): until when it is left alone; was -
    the record before, or None. gen - the token's generation: a fresh token of a command may be of another account, its
    refusal for the plan is a first one. A late process's other words within a plan's hold change nothing."""
    was = was or {}
    if was.get("plan", gen) != gen:
        was = {}
    if no_plan(data):
        return _plan_held(was, ts, gen)
    if "plan" in was and ts < was["until"]:
        return was
    return _token_held({} if "plan" in was else was, ts)


def _plan_held(was, ts, gen):
    again = "plan" in was and ts >= was["until"]
    return {"until": max(ts + (HOLD_AGAIN if again else HOLD), was.get("until") or 0), "revoked": False, "plan": gen}


def _token_held(was, ts):
    """The token itself: revoked only when refused again after the hold, with no success in between; a refusal within the hold
    is the same episode, of the same kind."""
    from core import reducer
    revoked = bool(was) and (bool(was.get("revoked")) or ts >= (was.get("until") or 0))
    return {"until": max(ts + (reducer.AUTH_REVOKED if revoked else reducer.AUTH_HOLD), was.get("until") or 0), "revoked": revoked}


def asked_anyway(acc, name, now):
    """`hub accounts use <name> --force`: the "busy" mark goes. On an account refused for its plan (paid for since; the computer's
    own sign-in has no "Refresh") the refusal goes too, and the mark stays for the pool to lift: it then goes on with the turns
    cut on this account (accounts.decide: free). Refused again for the plan - a day at once, the hold is over from now."""
    seen = (acc.get("seen") or {}).get(name) or {}
    if not seen.get("plan"):
        (acc.get("blocked") or {}).pop(name, None)
        return
    acc["seen"][name] = {"status": None, "type": None, "windows": {}, "ts": seen["ts"]}
    if name in (acc.get("refused") or {}):
        acc["refused"][name]["until"] = min(acc["refused"][name]["until"], now)


def plan_mark(held):
    """The mark of the account's reading for the pool and the page: refused for the plan, not for the token."""
    return {"plan": True} if "plan" in held else {}


def kind(data):
    """What refused a failed turn: {"kind", "maybe"?}, or None when it is something else."""
    from core import reducer
    text = data.get("text") or ""
    if not data.get("is_error") or reducer.LIMIT_TEXT.search(text) or reducer.SUSPENDED_TEXT.search(text) or reducer.login_race(None, data):
        return None   # a limit, a model suspended for a while, a sign-in being renewed: the account is fine
    if no_plan(data):
        return {"kind": "plan"}
    if reducer.NO_ROUTE_TEXT.search(text):
        return {"kind": "plan", "maybe": True}
    if data.get("auth_lost") or reducer.AUTH_TEXT.search(text) or "not logged in" in text.lower():
        return {"kind": "auth"}
    return None


def _asked(st, sess):
    """What the failed turn was on: its messages' words, files and address; begun - it had done something already."""
    from core import reducer
    took = [m for m in (st["messages"].get(mid) for mid in reducer._took(sess)) if m]
    was, begun = sess.get("failed_ask"), bool(sess.get("turn_tools"))
    if was and took and all(forms.is_core(m) and m.get("cause") in AFTER for m in took):
        return {**was, "begun": was["begun"] or begun}   # failed again on the core's own "go on": what was asked is before it
    return {"text": "\n\n".join(str(m["text"]) for m in took), "files": [f for m in took for f in m.get("attachments") or []],
            "begun": begun, **reducer._continues(st, reducer._head(sess), sess.get("delegation"))}


def on_result(st, sess, ev):
    """A turn's result: what stands in the session's way now, or nothing. A turn that went through opens the way for the others."""
    data = ev.get("data") or {}
    if not st.get("first_run") or not sess:
        return
    from core import infeed, reducer
    engine = (sess.get("engine_switch") or {}).get("from") or reducer.engine_of(st, sess)   # the one the turn ran on
    if data.get("is_error"):
        got, sess["failed_ask"] = kind(data), _asked(st, sess)
        if got:
            sess["trouble"] = {**got, "engine": engine, "ts": ev["ts"]}
            if sess["failed_ask"].get("tried"):
                sess["refused_alone"] = engine
        if reducer.net_cut(data) and not sess.get("net_cut") and sess.get("net_tries", 0) >= reducer.NET_TRIES:
            infeed.gave_up(st, sess, ev)
    elif data.get("turns") != 0:   # (a built-in command asks nobody)
        sess.pop("trouble", None), sess.pop("failed_ask", None), sess.pop("refused_alone", None)
        signed_in(st, ev, engine, before=sess.get("turn_ts") or 0)


def on_turn(sess):
    """A turn began: it will tell by itself, and one the network cut is not continued any more."""
    sess.pop("trouble", None)
    sess.pop("net_cut", None)


def view(st, sess):
    """The field of a snapshot's row: {"trouble": {...}} or {}."""
    if not st.get("first_run"):
        return {}
    got, cut = sess.get("trouble"), sess.get("limit_cut")
    if got:   # before the cut: with a pool of accounts a refused sign-in is a cut too
        own = {"own": True} if sess.get("refused_alone") == got["engine"] else {}
        return {"trouble": {**{k: got[k] for k in ("kind", "engine", "maybe") if k in got}, **own}}
    if isinstance(cut, dict):
        return {"trouble": {"kind": "limit", "engine": cut.get("engine") or "claude", "until": limitresume.view(cut)["resets"]}}
    if sess.get("net_cut"):   # it goes on by itself once the API answers (reducer._net_resume)
        return {"trouble": {"kind": "net", "engine": "claude"}}
    return {}


def stands(data):
    """A failed turn whose session only waits: for a sign-in, a limit's end or the network."""
    from core import reducer
    return bool(data.get("is_error") and (kind(data) or reducer.LIMIT_TEXT.search(data.get("text") or "") or reducer.net_cut(data)))


def row(st, data):
    """The words of a failed turn's row in the feed: its own text; on a new hub what happened instead of the API's raw line,
    `raw` - the line itself: the host has written it as a reply too, that row becomes this one (views.Reader._place)."""
    from core import i18n, reducer
    label, _ = st.get("first_run") and reducer.failure(data) or ("", None)
    if not label or not stands(data):   # its own words tell more
        return {"text": reducer.shown_text(data.get("text")) or i18n.t("core.views.turn_error")}
    return {"text": label[:1].upper() + label[1:], "raw": reducer.shown_text(data.get("text"))}


PAID = re.compile(r"pro|max|ultra|team|enterprise", re.I)


def unpaid(account):
    """A claude.ai sign-in that names no paid plan (`claude auth status`): a 403 is then about the plan. Not a key and not a
    cloud provider: they have no plan to name, a 403 is the network's."""
    account = account or {}
    return account.get("authMethod") == "claude.ai" and not PAID.match(str(account.get("subscriptionType") or ""))


def refused(rows, engine, account):
    """Does a session (the snapshot's rows) stand because the sign-in of this engine is refused now? Then the page asks to
    sign in at once, whatever the sessions answered last week. One refused on its own (`own`) says nothing of the hub's
    sign-in: another one would not help it. account() - what `claude auth status` says."""
    found = [x for x in (r.get("trouble") or {} for r in rows)
             if x.get("kind") in ("plan", "auth") and x.get("engine") == engine and not x.get("own")]
    return any(not x.get("maybe") for x in found) or bool(found) and unpaid(account())


def after(st, ev, done):
    """A fact of the engines has been folded (done): ChatGPT signed in."""
    if ev["type"] in codexshared.FACTS:
        codexshared.moved(st, ev.get("data") or {})
    if ev["type"] == "codex.login":
        signed_in(st, ev, "codex")
    return done


def moved(st, ev, done):
    """A session went to another engine (done) with its model."""
    signed_in(st, ev)
    return done


def signed_in(st, ev, engine=None, before=None):
    """The way of an engine is open again (None: the engines changed, whoever is on another one now): each refused message
    goes to its session again. before: told by another session's turn - of what was refused by then, once: the refusal may
    be that session's own (a key in its project)."""
    if not st.get("first_run"):
        return
    from core import reducer
    main, has = reducer.hub_engines(st)
    for sess in list(st["sessions"].values()):
        if before is None and engine:
            _anew(st, sess, engine)
        got = sess.get("trouble")
        if not got or (before is not None and (got["ts"] > before or sess["failed_ask"].get("tried"))):
            continue
        if got["engine"] == engine or engine is None and (got["engine"] not in has or reducer.engine_of(st, sess) != got["engine"]):
            sess.pop("trouble")
            _moved(st, ev, sess, main, has)
            _again(st, ev, sess, before is not None)


def _anew(st, sess, engine):
    """Another sign-in of the engine: what was tried and refused on the one before says nothing of it. The message given
    again may still wait for its turn: there is no trouble to lift then, only the mark."""
    from core import reducer
    if sess.get("refused_alone") == engine:
        sess.pop("refused_alone")
    if reducer.engine_of(st, sess) == engine:
        (sess.get("failed_ask") or {}).pop("tried", None)


def _moved(st, ev, sess, main, has):
    """Its engine is off: it goes on on the main one."""
    from core import reducer
    was = reducer.engine_of(st, sess)
    if was not in has:
        sess["engine"] = main
        sess.pop("model", None)
        reducer._engine_switched(st, ev, sess, was)


def _again(st, ev, sess, tried):
    from core import reducer
    name, asked = sess["name"], sess["failed_ask"]
    asked.pop("tried", None)   # before the returns: a later "go on" of the core's takes `asked` over (_asked)
    sess.pop("net_cut", None)   # the same refusal taken for the network's (NO_ROUTE_TEXT): one continuation, not two
    if sess["state"] not in OPEN or sess.get("limit_cut"):
        return   # asleep: whoever wakes it says what to do; a pool's cut: the pool goes on with it on another account
    reducer._respawn(sess)
    if not asked["text"] or any(limitresume._ends_cut(m) for m in st["messages"].values() if m["session"] == name):
        return   # the person has written again: that message starts the turn
    if tried:
        asked["tried"] = True
    text, files = (GO_ON, []) if asked["begun"] else (AGAIN.format(text=asked["text"]), asked["files"])
    go = reducer.new_message(st, f"m{ev['seq']}s-{name}", name, text, ev["ts"], origin=forms.ORIGIN_CORE, cause=forms.LIMIT,
                             **({"root": sess["turn_root"]} if sess.get("turn_root") else {}), **({"attachments": files} if files else {}))
    go.update(taskcarry.cut_fields(asked))
