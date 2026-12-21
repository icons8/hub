"""A command job's failed run is told (schedule.ran with a code other than 0, or a timeout). The schedule clock ran the
command, it failed, and the core only recorded last_exit: a daily job of a removed executor failed three days running
(journal 15-17.12), and its lead heard of it from the owner. Now one core message: the job's id, how it failed, how long
it took and the last lines of this run's output (the clock sends them, masked before the cut:
modules/scheduler/clock.py). The same failure again — the same code, the same command, the same reader — is not told
until the command succeeds: a command failing every 5 minutes is one message, not 288 a day.

Whom: the session the job is handed to or that set it (its session, otherwise by) while it is there (not gone, as for
`hub run`: core/hubrun.GONE); otherwise whoever raised that one, while it is there; otherwise the hub, with a word on who
set it. A run whose outcome is unknown is told to the hub as before (schedule.RAN_UNKNOWN), a milestone's silence to its
setter (schedule.milestone_ran).

Only on a core that says so in core.started (ran_told, core/daemon.started_data): the failures an earlier core accepted
fold by its rules — a replay of its journal sends nothing it never sent."""
import hashlib

from core import coretext, forms, hubrun, passive
from core.coretext import T

MARK = "ran_told"
OUT = 2000   # characters of the output's tail the clock sends with a failure (masked over a longer piece first)

FAILED = T("core.schedran.failed", "[⏰ schedule {id}] The job's command failed ({how}) after {took}{who}. Its whole "
           "output is logs/schedule/{id}.log in the hub's state folder. Fix the command or remove the job "
           "(hub schedule rm {id}); the same failure again is not told until the command succeeds.")
HOW_EXIT = T("core.schedran.how_exit", "exit {code}")
HOW_TIMEOUT = T("core.schedran.how_timeout", "stopped at the clock's time limit")
FOR_GONE = T("core.schedran.for_gone", "; it is the job of session {name}, which is {state}")


def outcome(st, job, ev, data, ctx):
    """A previous clock reports its old slot after a newer slot became due."""
    if data.get("exit") != "unknown":
        return data
    slot = data["slot"]
    if job.get("restart_slot") == slot:   # the command restarted the hub and the clock with it
        return {"slot": slot, "exit": 0}
    if slot == job["run_slot"] or not passive.enabled(st):
        return data
    job["late_unknown_slot"] = slot
    if job["state"] != "removed":
        passive.keep(st, ctx["hub"](st), ev, f"schedule {job['id']} slot {slot} outcome unknown")
    return None


def _remember(st, job, ev, told):
    to = told["to"]
    told["sid"] = st["sessions"][to].get("session_id")
    previous = job.get("fail_told") or {}
    if all(previous.get(k) == v for k, v in told.items()):
        return
    told["seq"] = ev["seq"]
    job["fail_told"] = told
    code = told["code"]
    status = "timeout" if code == "timeout" else f"exit {code}"
    passive.keep(st, to, ev, f"schedule {job['id']} failed ({status})", failure=told)


def ran(st, job, data, ev, ctx):
    """schedule.ran of a command job that is not a milestone, with a known code (schedule._ran)."""
    code = data.get("exit")
    if code == 0:
        job.pop("fail_told", None)   # it works again: the next failure is told
        return
    if not st.get(MARK) or code is None or job["state"] == "removed":   # a removed job asks for no fix
        return
    to, who = whom(st, job, ctx)
    told = {"code": code, "to": to, "cmd": _cmd(job)}
    if not to or job.get("fail_told") == told:
        return
    if passive.enabled(st):
        return _remember(st, job, ev, told)
    how = HOW_TIMEOUT if code == "timeout" else HOW_EXIT.format(code=code)
    text = FAILED.format(id=job["id"], how=how, took=hubrun.took_text(data.get("took")), who=who)
    tail = data.get("out")
    if isinstance(tail, str) and tail.strip():
        text = coretext.join(text, "\n", hubrun.LAST_LINES, "\n```\n", tail.rstrip("\n").replace("```", "'''"), "\n```")
    # a core text to a session goes into the journal: the language is explicit, the owner sees it in his from the marks
    if ctx["new_message"](st, f"m{ev['seq']}", to, text, ev["ts"], origin=forms.ORIGIN_CORE):
        job["fail_told"] = told


def _cmd(job):
    return hashlib.sha1(job["command"].encode()).hexdigest()[:12]


def told(job, code):
    """This failure of this command was told already: the clock sends no output, no message comes of it. A new reader
    alone the clock does not know (whom needs the hub): that one's message comes without the last lines, with the log's path."""
    seen = job.get("fail_told") or {}
    return seen.get("code") == code and seen.get("cmd") == _cmd(job)


def _here(sess):
    return sess is not None and sess["state"] not in hubrun.GONE


def whom(st, job, ctx):
    """(whom to tell, a word on whose job it is — for one who is not its session), (None, "") — nobody."""
    from core import schedule
    name = job.get("session") or job.get("by") or ""
    sess = st["sessions"].get(name)
    if _here(sess):
        return name, ""
    state = schedule.GONE_WORDS.get((sess or {}).get("state"), schedule.SETTER_UNLISTED)
    up = (sess or {}).get("raised_by") or ""
    if _here(st["sessions"].get(up)):
        return up, FOR_GONE.format(name=name, state=state)
    hub = ctx["hub"](st)
    if not hub:
        return None, ""
    return hub, "; " + (schedule.SET_BY.get(name) or schedule.SET_BY_SESSION.format(name=name, state=state))
