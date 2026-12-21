"""Watch predicates and evidence for a session in progress."""
import json
import re
from core import forms, reducer


SILENT = 600         # a turn is running but no lines for longer than this — ask (was 300; the same as the Bash command limit)
MAX_CHARS = 12000    # the tail of steps for the model (60 steps are usually 7–9 thousand characters)


def awake_quiet(st, since, now):
    """Seconds of [since, now] the hub lived: a sleep and a dark wake (reducer.paused) froze the session too, so a
    silence across them is no silence (2026-11-23: "silent mid-turn, last event 17 min ago" 10 s after a wake)."""
    return now - since - (reducer.paused(st, since, now) if st else 0)


WAIT_MARKS = forms.WAIT_MARKS  # the start of the `hub wait` check message (bin/hub), both forms
SCHEDULE_MARKS = forms.SCHEDULE_MARKS  # the label of a schedule job message, both forms


def _has(text, marks):
    return any(m in (text or "") for m in marks)
HUNG_MIN = 120       # "hung" — not earlier than this many seconds without events
HUNG_BROWSER = 200   # after a browser call — longer: its commands have their own timeout of about 3 minutes
HUNG_SCHEDULE = 600  # a scheduled turn: nobody waits for it, turns of 5–6 minutes without steps happen
HUNG_AGENT = 30 * 60  # a nested agent without background: its steps do not go to the journal, it works for tens of minutes
ERRORS_MIN = 2       # "stuck on errors" — at least this many errors among the last steps


EDITS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
LOOP_SAME = 3        # a loop — this many identical calls (name + input) in one turn without a file edit between them
LOOP_LIKE = 4        # ...or this many commands with one start ("corepack pnpm install" with different flags)


def _heads(cmd):
    """Command starts in a Bash line: three words of each part, without assignments (X=… cmd, export X=…)."""
    out = set()
    cmd = re.sub(r"\$\([^)]*\)|\"[^\"]*\"|'[^']*'", "''", cmd or "")
    for part in re.split(r"[;&|\n]+", cmd):
        words = [w for w in part.split() if not re.match(r"^[A-Za-z_][A-Za-z_0-9]*=", w)]
        if words and words[0] not in ("export", "cd", "mkdir", "echo", "set", "head", "tail", "grep", "cat"):
            out.add(" ".join(words[:3]))
    return out


def _work_edit(d):
    """An edit of a work file (not a temporary one): a command repeated between such edits is an "edit → check" cycle."""
    path = str((d.get("input") or {}).get("file_path") or (d.get("input") or {}).get("notebook_path") or "")
    return d.get("name") in EDITS and not path.startswith(("/tmp/", "/private/tmp/", "/var/folders/"))


def _current_turn(steps):
    """The start of the current turn and its steps (steps — a list or a deque of the watcher)."""
    steps = list(steps)
    i = max((k for k, e in enumerate(steps) if e["type"] == "turn.started"), default=-1)
    return (steps[i] if i >= 0 else None), steps[i + 1:]


def running(last):
    """How many seconds of silence are legitimate: the last step is a call without an answer, it is still within its timeout (2026-10-03..05: all three
    "hung" — a full test run longer than 5 minutes; for Bash the limit is its timeout, 2 minutes by default)."""
    if not last or last["type"] != "turn.tool":
        return 0
    d = last.get("data") or {}
    if d.get("name") == "Bash":
        try:
            limit = int((d.get("input") or {}).get("timeout") or 120000) / 1000
        except (TypeError, ValueError):
            limit = 120
        return min(limit, 600) + 60
    if d.get("name") in ("Agent", "Task"):
        return HUNG_AGENT
    return 0


def auto_allowed(e):
    """A request the core answered by itself (permissions.auto_allow): the host mark, as in core/reducer."""
    return e.get("type") == "permission.requested" and e.get("src") == "host" \
        and (e.get("data") or {}).get("auto") == "allow"


def plausible(kind, steps, now, sess=None, st=None):
    """Checking by facts what the models said (2026-09-30: five false alarms in an evening — "hung" on pauses of 4–7 s,
    deliberate waits in the browser, one command error; "hung" 73% on a session that waited 26 minutes for the owner's answer
    to a form question). Eval of 2026-10-03 over the journal 09-30..10-03: of 23 alarms 5 were right — the rules below.
    st — the core state: a silence counts awake time only (awake_quiet)."""
    sess = sess or {}
    if sess.get("kind") == "hub" and kind != "hung":
        return False  # the hub retells others' troubles — by its steps we judge only "hung" (eval 2026-10-03, item 1)
    if kind in ("hung", "silent") and (sess.get("pending") or sess.get("state") == "dialog"):
        return False  # waiting for the owner's answer — this is neither a hang nor a silence
    if kind == "silent" and steps and now - steps[-1]["ts"] >= SILENT > awake_quiet(st, steps[-1]["ts"], now):
        return False  # its silence is the machine's sleep: the session was frozen with it
    if kind == "hung":
        if sess.get("background"):
            return False  # waiting for its own background agent or command (eval 2026-10-03, item 5)
        head, cur = _current_turn(steps)
        asked = [e for e in cur if e["type"] in ("permission.requested", "permission.answered")
                 and not auto_allowed(e)]   # allowed by the core itself — does not wait for the owner
        if asked and asked[-1]["type"] == "permission.requested":
            return False  # a form question in the middle of a turn is still unanswered (eval 2026-10-03, case a)
        if any(e["type"] == "turn.tool_result" and "Async agent launched" in str((e.get("data") or {}).get("text"))
               for e in cur):
            return False  # its own background agent in this turn: Claude Code will wake it when it finishes (same place, case a)
        last = steps[-1] if steps else None
        if last and last["type"] == "permission.requested" and not auto_allowed(last):
            return False  # waiting for the owner's permission for a command (eval 2026-10-03, item 4)
        quiet = awake_quiet(st, last["ts"], now) if last else 0
        browser = last and last["type"] == "turn.tool" and "browser" in str((last.get("data") or {}).get("name"))
        scheduled = _has(((head or {}).get("data") or {}).get("prompt_head"), SCHEDULE_MARKS)
        # a scheduled turn is waited for by nobody: a long one is not yet trouble (eval 2026-10-03, case b)
        return quiet >= max(HUNG_SCHEDULE if scheduled else HUNG_BROWSER if browser else HUNG_MIN, running(last))
    if kind == "loop":
        # a loop — its own steps going in circles inside one turn (eval 2026-10-03, items 2–3): scheduled turns and hub wait checks
        # are never a loop; edit → test → edit is work; the last one — the process exit (a restart) — is not a loop
        if steps and steps[-1]["type"] in ("session.exited", "session.start_stuck"):
            return False
        head, cur = _current_turn(steps)
        prompt = ((head or {}).get("data") or {}).get("prompt_head") or ""
        if _has(prompt, SCHEDULE_MARKS + WAIT_MARKS):
            return False
        seen, like = {}, {}
        for e in cur:
            d = e.get("data") or {}
            if e["type"] != "turn.tool":
                continue
            if _work_edit(d):
                seen.clear()
                like.clear()
                continue
            sig = (d.get("name"), json.dumps(d.get("input"), sort_keys=True, ensure_ascii=False))
            seen[sig] = seen.get(sig, 0) + 1
            if seen[sig] >= LOOP_SAME:
                return True
            if d.get("name") == "Bash":  # 2026-09-30: nine pnpm install with different flags, a hook bypass by a script in /tmp
                for h in _heads((d.get("input") or {}).get("command")):
                    like[h] = like.get(h, 0) + 1
                    if like[h] >= LOOP_LIKE:
                        return True
        return False
    if kind == "errors":
        recent = steps[-12:]
        return sum(1 for e in recent if e["type"] == "turn.tool_result" and (e.get("data") or {}).get("error")) \
            + sum(1 for e in recent if e["type"] == "turn.result" and (e.get("data") or {}).get("is_error")) >= ERRORS_MIN
    return True


def calm(sess, steps):
    """The session is not in a turn, and the last thing is an ordinary end of a turn without errors: there is no loop, hang or silence here, and
    undelivered and interrupted are facts without a model. Such windows were the most frequent questions."""
    if sess.get("state") == "busy" or not steps:
        return False
    last = steps[-1]
    d = last.get("data") or {}
    if last["type"] == "turn.result":
        return not d.get("is_error")
    return last["type"] in ("turn.stopped", "session.said") and not any(
        e["type"] == "turn.result" and (e.get("data") or {}).get("is_error") for e in steps[-3:])


def _quiet_host_step(st, sess, steps, now, head, cur):
    return bool(head and head.get("src") == "host" and head["seq"] == sess.get("turn_seq")
                and head["seq"] > max(st["started_seq"], sess.get("card_epoch", 0))
                and not any(e["type"] not in ("turn.tool", "turn.tool_result", "session.said")
                            or (e.get("data") or {}).get("error") for e in cur)
                and not plausible("loop", steps, now, sess, st) and not plausible("errors", steps, now, sess, st))


def _current_silence(st, sess, steps, now, last, d):
    quiet = awake_quiet(st, last["ts"], now)
    if last["type"] == "turn.tool":
        limit = (d.get("input") or {}).get("timeout")
        if d.get("name") != "Bash" or type(limit) is not int or limit <= 0 or quiet >= running(last):
            return False
    elif last["type"] == "turn.tool_result" and d.get("error") is False and quiet < HUNG_MIN:
        prev = steps[-2] if len(steps) >= 2 else {}
        if prev.get("type") != "turn.tool" or prev.get("src") != "host" or prev["data"].get("parent") \
                or prev["data"].get("id") != d["id"]:
            return False
    else:
        return False
    head, cur = _current_turn(steps)
    return _quiet_host_step(st, sess, steps, now, head, cur)


def _working(st, sess, steps, now):
    """Direct host evidence of an in-time command or a fresh successful
    step. Keep the window due for the very first pass at expiry."""
    if not reducer.service_facts(st) or sess["state"] != "busy" or not steps or sess.get("background"):
        return False
    last = steps[-1]
    d = last.get("data") or {}
    if last.get("src") != "host" or not d.get("id") or d.get("parent"):
        return False
    return _current_silence(st, sess, steps, now, last, d)
