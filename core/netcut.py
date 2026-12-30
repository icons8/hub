"""A turn the network cut: how it is told from other failures, and what becomes of it.

Claude Code retries for minutes and gives up; the core marks the session (net_cut), hubd fires the n: timer once the
Claude API answers again (core/netprobe.py) and the session goes on with the same matter (reducer._net_resume). Until then
the turn is not over: its task stays in work (_keep), so whoever set it is not told "stopped" about work that goes on, and
the core does not put the executor to sleep (executors._asks, waits): it keeps its place, and the queue behind it does not rise
into the same outage one request after another. After NET_TRIES cuts in a row the core goes on no more: the last cut ends
the task as any failed turn does.

_keep holds by a core that says so in core.started (MARK): a task in work refuses the sleep an earlier core's journal has
right after such a cut, so that journal folds as it was written."""
import re

MARK = "net_kept"   # core.started and the state: the task of a turn the network cut stays in work

# the API refused a request from a network outside the organization's allowed ones (the VPN is off): a 403 "Request not
# allowed" under the same "Failed to authenticate" prefix. The account and its token are fine: not a login refusal, the
# turn waits for the network like a cut one (net_cut). Narrow: another 403 (permission_error, a suspension) is the account's
NO_ROUTE_TEXT = re.compile(r"\b403\b.{0,60}request not allowed", re.I | re.S)
# Claude Code's own words for a network that is gone ("API Error: Can't reach the API server … (ENOTFOUND)", "API Error:
# Connection error."), for an answer that broke off or fell silent half way, its bare "Request timed out." (no prefix), and
# the accounts gateway's 502: it answers for a network that is gone. A certificate it does not trust is no outage
NET_TEXT = re.compile(r"^API Error\b.*(can't reach the api|\bE(NOTFOUND|AI_AGAIN|CONNREFUSED|CONNRESET|TIMEDOUT|NETUNREACH)\b"
                      r"|connection error|request timed out|fetch failed|socket hang up"
                      r"|connection (dropped|refused)|no internet route|unable to connect to api(?!:)"
                      r"|connection (to the api was )?lost|connection closed (before|mid)|computer went to sleep"
                      r"|response (stalled|stopped arriving)|part of the response never arrived"
                      r"|gateway: upstream unreachable(?! \(SSLCert))|^Request timed out\b", re.I | re.S)
NET_WAIT = (30, 60, 120, 300)   # seconds before the continuation after the 1st, 2nd… network cut in a row (then the last one)
NET_TRIES = 12   # network cuts in a row after which the core stops continuing by itself: the probe passes, the turns still fail
NET_TIMER = "n:"   # the timer of a network cut: n:<session>; hubd fires it only when the API answers (core/netprobe.py)
# the computer's Claude login refused a turn while its token was being refreshed: sessions raised together on one login
# refresh it at once, one process holds the refresh lock and another one whose token has run out gives up waiting for
# it ("Failed to refresh OAuth token: another Claude Code process is refreshing it or exited mid-refresh. This is
# usually transient; retry in a minute"); a minute later the login works. Not "this login reached its time limit and
# cannot be renewed": Claude Code says that only when the login server refused the very token still on disk — the login
# is over and a wait does not bring it back. A pool session runs on its account's token and refreshes nothing; without
# a pool the turn continues like a network cut
RACE_TEXT = re.compile(r"another Claude Code process is refreshing it", re.I)
RACE_TRIES = 2   # a refresh that keeps failing (a process stuck holding the lock): the core stops after this many continuations
RACE_WAIT = (60, 120)   # seconds before each of them: Claude Code itself says "retry in a minute"; the n: timer's network
                        # probe passes at once (the network is fine), so the pause is all the wait there is


def started(st, data):
    """core.started: kept with the seq of this start (as core/queuebatch.started: a core rolled back to leaves the field
    in its snapshots but moves started_seq on)."""
    if data.get(MARK):
        st[MARK] = st["started_seq"]
    else:
        st.pop(MARK, None)


def net_cut(data):
    """The turn result is a network cut (NET_TEXT): Claude Code could not reach the API and gave up; or the API refused the
    network itself (NO_ROUTE_TEXT: the VPN is off)."""
    text = data.get("text") or ""
    return bool(data.get("is_error") and (NET_TEXT.search(text) or NO_ROUTE_TEXT.search(text)))


def login_race(sess, data):
    """The turn result is the computer's login whose renewal another process held (RACE_TEXT), from a process on no pool
    account (the host's own account of the process when it wrote one: null — started without the account's token, as
    _off_pool)."""
    return bool(data.get("is_error") and not data.get("account", (sess or {}).get("account"))
                and RACE_TEXT.search(data.get("text") or ""))


def follow(sess, data, ts, address, taken):
    """A turn's result, before its tasks get it (delegations.on_result): the network cut it — the session is marked
    (net_cut) and goes on once the API answers; hubd fires the n: timer when the term is up and the API answers, the core
    says continue in the same matter (reducer._net_resume). A second result of the same turn is not a new cut. A login
    refresh lost to a parallel process (login_race) waits the same way, with its own count and pauses (network cuts before
    it do not use up its RACE_TRIES). address: the cut turn's own (reducer._continues). taken: the cut is somebody else's to
    go on with (an account's limit) or no turn at all (a hook refused the prompt)."""
    if not sess:
        return
    race = login_race(sess, data)
    if (net_cut(data) or race) and not taken and not sess.get("net_cut") and not sess.get("critic"):
        _mark(sess, data, ts, address, race)
    elif sess.get("net_cut") and net_cut(data) and NO_ROUTE_TEXT.search(data.get("text") or ""):
        sess["net_cut"]["route"] = True   # a later result of the same turn names the refused network: its probe, not the generic
    elif not data.get("is_error") and data.get("turns") != 0:   # (a built-in command is not a turn that went through)
        sess.pop("net_tries", None)   # a turn went through: the next network cut starts from the short pause again
        sess.pop("race_tries", None)
        sess.pop("let_in", None)


def _mark(sess, data, ts, address, race):
    count, waits, most = ("race_tries", RACE_WAIT, RACE_TRIES) if race else ("net_tries", NET_WAIT, NET_TRIES)
    tries = sess.get(count, 0)
    if tries >= most:
        return   # the core goes on no more: the turn ends as any failed one
    sess[count] = tries + 1
    sess["net_cut"] = {"ts": ts, "due": ts + waits[min(tries, len(waits) - 1)], **address, **({"login": True} if race else {})}
    if NO_ROUTE_TEXT.search(data.get("text") or ""):
        sess["net_cut"]["route"] = True   # the API refused the network: hubd asks a request it would refuse (netprobe.allowed)
        if sess.get("let_in"):
            sess["net_cut"]["plan"] = True   # refused though the probe had just been let in (waits)
    sess.pop("let_in", None)


def spent(sess, data):
    """The network cut the turn and the core goes on with it no more: its tries are over."""
    return net_cut(data) and not sess.get("net_cut") and sess.get("net_tries", 0) >= NET_TRIES


def waits(sess):
    """The session waits for the network, and its task and its place with it. Not over a "403 Request not allowed" that came
    again right after the probe was let in: that is likely the account's plan (core/trouble.py), so whoever set the task
    hears of it at once, though the core still tries."""
    cut = sess.get("net_cut")
    return bool(cut) and not cut.get("plan")


def over(st, sess, tasks, ev, term):
    """Of the turn's tasks (ids), those its result ends one way or another. Left out: the one kept in work over a cut
    (_keep), and the one whose session finds "nothing to continue" after it: the work was done as the network went, its
    result reached nobody — that line is no result, the core's reminder asks for one."""
    out = []
    for did in tasks:
        d = st["delegations"].get(did)
        cut = broke_at(d) if d and d["state"] == "working" else None
        if not _keep(st, sess, d, ev, term) and not (cut and _nothing(ev)):
            out.append(did)
    return out


def _nothing(ev):
    from core.delegations import nothing   # it imports this module
    return nothing((ev.get("data") or {}).get("text"))


def goes_on(st, sess, ts):
    """The core says "continue" (reducer._net_resume), or a letter began the turn first (trouble.on_turn): the kept task has
    its whole term and its reminders again. A TIMEOUT told while the network was gone is not the last word on it."""
    from core.delegations import TIMEOUT_SECONDS   # it imports this module
    cut = sess.get("net_cut") or {}
    d = st["delegations"].get(cut.get("for_delegation") or "")
    if d and d.get("cut_at"):
        d["deadline"], d["timed_out"] = ts + TIMEOUT_SECONDS, False
        d.pop("nudges", None), d.pop("nudged_at", None)


def resumed(st, sess, ts):
    """The probe passed: the core's "continue" goes out now."""
    goes_on(st, sess, ts)
    if sess["net_cut"].get("route"):
        sess["let_in"] = True


def _keep(st, sess, d, ev, term):
    """The turn's task d stays in work: the network cut the turn, and the core's "continue" carries this very task. True —
    kept, nobody is told. A task handed in already loses nothing by an error; an urgent one read in the same turn is not in
    the continuation: it is stopped, as before. term: how long the task may go without a result, anew from the cut."""
    if not d:
        return False
    d.pop("cut_at", None)
    if d["state"] not in ("working", "waiting-owner") or not (ev.get("data") or {}).get("is_error") or MARK not in st \
            or st[MARK] != st.get("started_seq") or not waits(sess) or sess["net_cut"].get("for_delegation") != d["id"]:
        return False
    d["cut_at"], d["deadline"] = ev["ts"], max(d["deadline"], ev["ts"] + term)
    return True


def broke_at(d):
    """When the task's turn broke off with no result since: stopped, or kept in work over a cut (_keep). None — it did not."""
    if not d:
        return None
    return d["since"] if d["state"] == "stopped" else d.get("cut_at") if d["state"] == "working" else None


def between_turns(d):
    """In work with no turn on it, its last one ended all the same: held for its background, or cut by the network."""
    return d["state"] == "working" and bool(d.get("bg_held") or d.get("cut_at"))


def resumable(d):
    """A turn the session began itself (a background helper finished) goes on with this task, its latest."""
    return d["state"] in ("replied", "spec") or broke_at(d) is not None
