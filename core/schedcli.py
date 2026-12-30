"""`hub schedule list` and `hub schedule show <id>`: a job as text, one code for both (bin/hub parses the words; the help
is in core/hubhelp.txt). `show` prints one job whole: a session that needs one does not read the list of them all."""
import time

from core import clihelp, i18n, identity, schedule, views

LIVE = ("active", "paused", "expired")   # an expired one can be extended for a week: listed without --all
CUT = 200


def cut(text, full):
    # 24.10: the command tail used to be cut silently, so an edit at the end of the text could not be seen
    return text if full or len(text) <= CUT else text[:CUT] + f"… (+{len(text) - CUT}, --full)"


def _check(job, full):
    values = {"check": cut(job["check"], full), "quiet": job.get("quiet", 0)}
    line = i18n.t("cli.schedule.list_check_last", code=job["last_check"], **values) if "last_check" in job else \
        i18n.t("cli.schedule.list_check", **values)
    limit = i18n.t("cli.schedule.list_check_timeout", seconds=job["check_timeout"]) if job.get("check_timeout") else ""
    return "\n" + line + limit


def row(st, job, now, full):
    if job.get("command"):
        whose = schedule.owner_of(st, job)
        to = i18n.t("cli.schedule.list_command") + (f" · {whose}" if whose else "")
        what = f"$ {cut(job['command'], full)}"
        if "last_exit" in job:
            what += i18n.t("cli.schedule.list_exit", code=job["last_exit"])
    else:
        to, what = job["session"], cut(job["prompt"], full)
    if job.get("check"):
        what += _check(job, full)
    tz = st["owner"]["tz"]
    return i18n.t("cli.schedule.list_row", id=job["id"], to=to, when=schedule.when_text(job, tz),
                  state=schedule.state_text(job, now, tz), by=views.job_by_word(job.get("by")), runs=job.get("runs", 0),
                  what=what)


def show_list(st, session, ended, full):
    names = (session, identity.known(st, session)) if session else ()
    jobs = [j for j in st.get("schedule", {}).values()
            if (ended or j["state"] in LIVE) and (not session or schedule.owner_of(st, j) in names)]
    if not jobs:
        print(i18n.t("cli.schedule.list_none"))
    now = time.time()
    for job in sorted(jobs, key=lambda j: j["id"]):
        print(row(st, job, now, full))


def show_one(st, jid, as_json):
    """The job, a finished one of the week too; as_json — the writer of JSON for scripts (bin/hub), None for text."""
    jobs = st.get("schedule", {})
    if jid not in jobs:
        near = clihelp.near(jid, jobs, cutoff=0.5)
        closest = f"\n  {clihelp.load().labels['near']} {', '.join(near)}" if near else ""
        raise SystemExit(i18n.t("core.machines.job_absent") + closest)
    print(as_json(jobs[jid]) if as_json else row(st, jobs[jid], time.time(), True))
