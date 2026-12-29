"""«Continue where you left off» in hubd (core/resume.py is the fold): whether there is something to read, the reading and
the model call after the person's press, and the sessions of the chosen matters.

What was read lives in this process's memory, in one thread, until the call is over: the journal gets the matters of the
card, the hub's log gets counts. An error is told by its kind only: its text may quote the conversations."""
import os
import threading
import time
import uuid
from urllib.parse import urlsplit

from core import firstrun, i18n, resume, resumepick, resumescan

LOOK_EVERY = 20   # seconds between two looks at the names and dates, while nobody has been answered yet


def elsewhere(service, account=None):
    """The hub's calls of this service go to another address (a proxy, a cloud provider): the button would name the wrong
    receiver, so there is no row."""
    if service != resumescan.CLAUDE:
        return False
    from core import modlaunch
    from modules.watch.watch import model_env
    try:
        env = model_env(account=account)
    except OSError:
        return True
    url = env.get("ANTHROPIC_BASE_URL")
    host = (urlsplit(url).hostname or "") if url else "anthropic.com"
    return bool(modlaunch.provider(env)) or not (host == "anthropic.com" or host.endswith(".anthropic.com"))


def account_of(st):
    return (st.get("account") or {}).get("active")


class Job:
    """hubd's part; tick() runs in its main thread and is the only one that writes facts."""

    def __init__(self, hub, read=resumescan.read, pick=resumepick.pick, there=resumescan.any_there):
        self.hub, self.read, self.pick, self.there = hub, read, pick, there
        self.look = self.job = None     # {"service", "thread", "result"}; the reading also {"run"}
        self.looked, self.tried = 0.0, set()

    def tick(self):
        st = self.hub.state
        if not firstrun.new(st) and not st.get("resume"):
            return
        if resume.card_stale(st, self.hub.clock()):
            self.hub.record("resume.expired", None, {"run": resume.record(st)["run"], "channel": "core"})
        self.reading(self.hub.state)
        self.offer(self.hub.state)
        self.deals(self.hub.state)

    def _start(self, name, work, **box):
        job = {"result": None, **box}
        job["thread"] = threading.Thread(target=work, args=(job,), name=name, daemon=True)
        job["thread"].start()
        return job

    def own(self):
        return {s.get("session_id") for s in self.hub.state["sessions"].values() if s.get("session_id")}

    # --- names and dates
    def offer(self, st):
        rec, service = resume.record(st), resume.service(st)
        may = resume.on(st) and resume.ready(st)
        if self.look and not self.look["thread"].is_alive():
            look, self.look = self.look, None
            if may and look["service"] == service:
                self._offer(rec, service if look["result"] else None)
                return
        if rec.get("offer") and (not may or rec["offer"] != service):
            self._offer(rec, None)   # signed out, or the hub went over to the other service: looked at anew below
            self.looked = 0.0
        now = time.monotonic()
        if may and not self.look and (not self.looked or now - self.looked >= LOOK_EVERY):
            self.looked, own, account = now, self.own(), account_of(st)

            def work(job):
                try:
                    job["result"] = self.there(service, self.hub.state_dir, own=own) and not elsewhere(service, account)
                except Exception as e:   # noqa: BLE001 - no row, and the tick goes on
                    print(f"hubd: resume: {type(e).__name__}", flush=True)
            self.look = self._start("resume-look", work, service=service)

    def _offer(self, rec, service):
        if rec.get("offer") != service:
            self.hub.record("resume.offered", None, {"service": service, "channel": "core"})

    # --- the reading
    def reading(self, st):
        rec = resume.record(st)
        if self.job and not self.job["thread"].is_alive():
            job, self.job = self.job, None
            if rec.get("state") == "reading" and rec.get("run") == job["run"]:
                self._read(job["run"], **(job["result"] or {"how": "failed"}))
                return
        if rec.get("state") != "reading" or self.job:
            return
        if rec["run"] < st.get("started_seq", 0):   # the hub was restarted under it: the row comes back
            self._read(rec["run"], how="cancelled")
            return
        cfg, own, account = dict(getattr(self.hub, "config", None) or {}), self.own(), account_of(st)
        lang = i18n.human(cfg, st)
        self.job = self._start("resume-read", lambda job: job.update(result={**self.work(rec["service"], own, account, cfg, lang), "lang": lang}),
                               run=rec["run"])

    def _read(self, run, **data):
        self.hub.record("resume.read", None, {"run": run, "channel": "core", **data})

    def work(self, service, own, account, cfg, lang):
        """{how, deals?, gone?}. The service is asked for once more right before the conversations go out."""
        began = time.monotonic()
        try:
            talks = self.read(service, self.hub.state_dir, own=own)
            if not talks:
                return {"how": "none"}
            if resume.service(self.hub.state) != service or elsewhere(service, account):
                return {"how": "changed"}
            deals, gone, spent = self.pick(service, talks, lang, time.time(), state_dir=self.hub.state_dir, account=account, cfg=cfg)
        except resumepick.Failed as e:
            print(f"hubd: resume: the model gave nothing ({e.code})", flush=True)
            return {"how": "failed"}
        except Exception as e:   # noqa: BLE001
            print(f"hubd: resume: {type(e).__name__}", flush=True)
            return {"how": "failed"}
        print(f"hubd: resume: {len(talks)} conversations, {len(deals)} matters, {spent.get('model')}, "
              f"${spent.get('usd') or 0:.3f}, {time.monotonic() - began:.0f} s", flush=True)
        return {"how": "found" if deals else "none", "deals": deals, "gone": gone}

    # --- the chosen matters
    def deals(self, st):
        run = resume.record(st).get("run")
        for n in resume.due(st):
            if (run, n) in self.tried:
                continue
            self.tried.add((run, n))
            st = self.hub.state
            d = resume.record(st)["deals"][n]
            if not os.path.isdir(d["folder"]):   # it stood there when the card was made
                self._lost(run, n, "gone")
                continue
            # the same fact as the page's own `session new`: the person pressed it. in_feed: its answer goes into the hub's
            # feed in its own words (core/infeed.py)
            self.hub.record("session.requested", resume.free_name(st, d["folder"]) if d["name"] in st["sessions"] else d["name"], {
                "cwd": d["folder"], "session_id": str(uuid.uuid4()), "icon": d["icon"], "about": d["do"],
                "task": resume.brief(st, n), "said": resume.said(st, n), "deliver": True, "in_feed": True, "channel": "web", "owner": True,
                "resume_deal": {"run": run, "n": n}})
            if resume.record(self.hub.state)["deals"][n]["state"] == "wait":   # refused: said, and the next one of the folder goes
                self._lost(run, n, "refused")

    def _lost(self, run, n, why):
        self.hub.record("resume.lost", None, {"run": run, "n": n, "why": why, "channel": "core"})


def tick(hub):
    """A step of hubd's tick."""
    if hub.state.get(resume.MARK):
        hub.__dict__.setdefault("resume", None)
        hub.resume = hub.resume or Job(hub)
        hub.resume.tick()
