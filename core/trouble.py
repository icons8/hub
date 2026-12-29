"""A turn the Claude or ChatGPT account did not let through, said in plain words on a hub born with the new first run
(st["first_run"], core/firstrun.py): the page showed a person the raw English line of the API ("API Error: 403 ...").

- `trouble` of a snapshot's row: {"kind", "engine", "until"?}, while it holds. "plan": the account has no access (its plan);
  "auth": the sign-in is over; "net": the network is down, it goes on by itself; "limit": the window is used up, `until` when it renews, None when nobody said. The page has the
  words and the buttons (static/js/trouble.js).
- another account signed in after "plan" or "auth" (claude.signed_in, written by the setup's sign-in step), or the hub moved to
  the other engine: the core gives the refused message to the session again. Nothing of it was done.

The words of a refusal (Claude Code's error reference and its FAQ, 28.12; the first is in the program 2.1.358 too):
- "Claude Code can't use your Claude subscription, usually because your plan has ended or a payment is past due";
- "Your organization has disabled Claude subscription access for Claude Code" (code oauth_org_not_allowed);
- "Claude Max, Ultra, or Pro is required to connect to Claude Code"; "Claude Code access has not been granted for this account".
"API Error: 403 Request not allowed" is said both of a plan with no Claude Code and of a network the API refuses (a VPN,
reducer.NO_ROUTE_TEXT). `maybe` marks it: the page calls it the plan only when the sign-in names no paid one. Not tried on a
real account of the free plan.

On any other hub nothing here acts: its rows and state stay as they were."""
import re

from core import forms, limitresume, taskcarry
from core.coretext import T

SIGNED_IN = "claude.signed_in"
PLAN = re.compile(r"can.t use your claude subscription|disabled claude subscription access|oauth_org_not_allowed"
                  r"|\bclaude\b.{0,40}\bis required to connect to claude code|claude code access has not been granted"
                  r"|organization has been disabled", re.I)
AGAIN = T("core.msg.signed_in_again",
          "The account that was signed in refused your last turn before any of it was done; another one is signed in now. The "
          "message that turn was on, do it now:\n\n{text}")
OPEN = ("idle", "busy", "dialog", "starting", "parked")   # a session a person put to sleep stays asleep


def kind(data):
    """What refused a failed turn: {"kind", "maybe"?}, or None when it is something else."""
    from core import reducer
    text = data.get("text") or ""
    if not data.get("is_error") or reducer.LIMIT_TEXT.search(text) or reducer.login_race(None, data):
        return None
    if PLAN.search(text):
        return {"kind": "plan"}
    if reducer.NO_ROUTE_TEXT.search(text):
        return {"kind": "plan", "maybe": True}
    if data.get("auth_lost") or reducer.AUTH_TEXT.search(text) or "not logged in" in text.lower():
        return {"kind": "auth"}
    return None


def on_result(st, sess, data):
    """A turn's result: what stands in the session's way now, or nothing."""
    if not st.get("first_run") or not sess:
        return
    got = kind(data)
    if got:
        from core import reducer
        head = reducer._head(sess)
        sess["trouble"] = {**got, "engine": reducer.engine_of(st, sess), "head": head,
                           **reducer._continues(st, head, sess.get("delegation"))}
    elif not data.get("is_error"):
        sess.pop("trouble", None)


def on_turn(sess):
    """A turn began: it will tell by itself, and one the network cut is not continued any more."""
    sess.pop("trouble", None)
    sess.pop("net_cut", None)


def view(st, sess):
    """The field of a snapshot's row: {"trouble": {...}} or {}."""
    if not st.get("first_run"):
        return {}
    cut = sess.get("limit_cut")
    if isinstance(cut, dict):
        return {"trouble": {"kind": "limit", "engine": cut.get("engine") or "claude", "until": limitresume.view(cut)["resets"]}}
    got = sess.get("trouble")
    if not got and sess.get("net_cut"):   # it goes on by itself once the API answers (reducer._net_resume)
        return {"trouble": {"kind": "net", "engine": "claude"}}
    return {"trouble": {k: got[k] for k in ("kind", "engine", "maybe") if k in got}} if got else {}


def words(st, data):
    """The feed's row of a failed turn: its own text; on a new hub what happened instead of the API's raw line."""
    from core import i18n, reducer
    label, _ = st.get("first_run") and reducer.failure(data) or ("", None)
    if label in ("", i18n.t("core.failure.other")):
        return reducer.shown_text(data.get("text")) or i18n.t("core.views.turn_error")
    return label[:1].upper() + label[1:]


PAID = re.compile(r"pro|max|ultra|team|enterprise", re.I)


def refused(rows, account):
    """Does a session (the snapshot's rows) stand because the sign-in is refused now? Then the page asks to sign in at once,
    whatever the sessions answered last week. account() - what `claude auth status` says: with a paid plan a 403 is the
    network's."""
    found = [r["trouble"] for r in rows if (r.get("trouble") or {}).get("kind") in ("plan", "auth") and r["trouble"].get("engine") == "claude"]
    return any(not x.get("maybe") for x in found) or bool(found) and not PAID.match(str((account() or {}).get("subscriptionType") or ""))


def signed_in(st, ev, engines=False):
    """Another Claude account is signed in, or (engines) the hub's engines changed: each refused message goes to its session
    again, once."""
    if not st.get("first_run"):
        return
    from core import reducer
    main, has = reducer.hub_engines(st)
    for sess in list(st["sessions"].values()):
        got = sess.get("trouble")
        if got and sess["state"] in OPEN and (got["engine"] not in has if engines else got["engine"] == "claude"):
            _moved(st, ev, sess, main, has)
            _again(st, ev, sess, got)


def _moved(st, ev, sess, main, has):
    """It has done nothing yet: nothing holds it on an engine that is off."""
    from core import reducer
    was = reducer.engine_of(st, sess)
    if was not in has:
        sess["engine"] = main
        sess.pop("model", None)
        reducer._engine_switched(st, ev, sess, was)


def _again(st, ev, sess, got):
    from core import reducer
    name, head = sess["name"], st["messages"].get(got.get("head") or "")
    sess.pop("trouble")
    sess.pop("net_cut", None)   # the same refusal taken for the network's (NO_ROUTE_TEXT): one continuation, not two
    reducer._respawn(sess)
    if not head or any(limitresume._ends_cut(m) for m in st["messages"].values() if m["session"] == name):
        return   # the person has written again: that message starts the turn
    go = reducer.new_message(st, f"m{ev['seq']}s-{name}", name, AGAIN.format(text=head["text"]), ev["ts"],
                             origin=forms.ORIGIN_CORE, cause=forms.LIMIT,
                             **({"root": sess["turn_root"]} if sess.get("turn_root") else {}),
                             **({"attachments": head["attachments"]} if head.get("attachments") else {}))
    go.update(taskcarry.cut_fields(got))
