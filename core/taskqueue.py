"""Background verification and admission of queued executor requests."""
import threading
import time
from core import catalog, coretext, engines, executors, parking, workspace
from core import notices, taskflow
from hosts import handin, worktree
import subprocess


def _preparation_window(self):
    runs, until = self.state.get("runs") or {}, time.monotonic() + self.PREPARE_WAIT   # waiting for copies — for the whole tick
    self.admitted &= set(runs)   # the let-through of a request that is gone is forgotten
    self.admit_next = {n: t for n, t in self.admit_next.items() if n in runs}
    for name in [n for n, job in self.preparing.items() if n not in runs and job["done"].is_set()]:
        del self.preparing[name]   # the task was withdrawn while the copy was being checked out: the copy stays under its name
    return runs, until


def _failure(self, name, err, moved, info, base):
    if err and worktree.says_disk_full(err):
        # the owner hears it too, with what took the room (watch_disk), not only the raiser; the disk of the
        # copy's folder (outside a synced repo: the state's)
        self.disk_force = worktree.nearest(info["path"]) if info and info.get("path") else self.copy_disk(base)
    if err:   # the mini-hub's folder was already switched but the copy failed — report that too
        # the reason with the marks of its phrases (reason_l10n): the message about it reads in the owner's language
        self.record("task.run_failed", name,
                    coretext.put({}, "reason", coretext.join(err, f" ({moved})") if moved else err))
        return True
    return False


def _starting_point(self, name, run):
    if run.get("state", "ready") not in ("ready", "after_ready") or name in self.admit_wait \
            or executors.after_wait(self.state, run):
        return   # waits in the queue: for a slot, the budget or the owner's word; or is not asked yet (admit_pass)
    raiser = self.state["sessions"].get(run.get("by") or "") or {}
    base = self.executor_base(run, raiser, name)
    if self.busy_copy(name, run, base):
        return   # its copy is being cleaned by the background now — next tick
    if self.forwarding_into(base):
        return   # git is fast-forwarding the folder it starts from (forward_folders) — next tick
    return raiser, base


def _dispatch(self, name, run, cwd, base, raiser, info):
    have = catalog.repo_tools(run.get("tools") or [], self.tools or self.state["catalog"], self.config,
                              cwd or base, raiser.get("project") or "all")   # the folder's .mcp.json: no card for those
    for type, entity, data in executors.events_for(self.state, name, run, cwd=cwd or base,
                                                   worktree=info if cwd else None, here=bool(run.get("here")),
                                                   repo_tools=have):
        self.record(type, entity, data)
        if type == "session.requested" and \
                (self.state["sessions"].get(name) or {}).get("session_id") != data["session_id"]:
            # a rejection (the name was taken while the request waited) — withdraw the request, do not assign the task to another session
            # (10-05 analysis: otherwise a new task for that session every 0.3 s)
            self.record("task.run_failed", name, coretext.put({}, "reason", coretext.T(
                "core.daemon.name_taken", "name {name} is taken by another session").format(name=name)))
            break


def _admit_ready(self):
    self.admit_wait.clear()
    for name, run in list((self.state.get("runs") or {}).items()):
        if run.get("after_error"):
            self.record("task.run_failed", name, {"reason": run["after_error"], "channel": "core"})
        if run.get("after"):
            self.admitted.discard(name)
    self.admit_pass(held=True)   # modules with the task.admit point: lift or keep the holds (nothing raised before it)
    # a request waits on a ceiling while idle executors hold the places: the longest idle one is parked for it (the
    # process stops, the conversation stays, a message raises it); parking off (park_after_hours 0) — not this either
    hours = parking.park_hours(self.config.get("park_after_hours"))   # hand-written: "2" reads as 2, a word as the default
    for name in executors.yielders(self.state, self.clock()) if hours > 0 else ():
        self.record("session.parked", name, {"channel": "core", "why": "yield"})
    # queue: a slot freed up or the weekly window reset — start spawning (10-04)
    for name in executors.promotable(self.state, self.clock()):
        self.record("task.run_ready", name, {"channel": "core", "owner": False})
    self.admit_pass(held=False)   # and ask the ready ones, those just promoted too


def _checkout(self, name, run, raiser, base, until):
    moved = None
    job, key = self.preparing.get(name), self.prepare_key(run)
    if job and job["key"] != key:   # a checkout for a withdrawn task under the same name — not its result
        if not job["done"].is_set():
            return   # the same copy path: the new git goes after the old one
        del self.preparing[name]
        job = None
    if job is None:
        err, moved = self.free_branch(run, raiser, base) if run.get("branch") else (None, None)
        job = None if err else self.start_prepare(name, base, run.get("branch"), moved, key,
                                                  from_main=bool(run.get("from_main")),
                                                  **({"contract": True} if (run.get("flow") or {}).get("verify") else {}))
    if job is None:
        cwd, info = None, None
    elif not job["done"].wait(0 if job["waited"] else max(0, until - time.monotonic())):
        job["waited"] = True
        return   # git is still checking out the copy — the next tick will take the result
    else:
        del self.preparing[name]
        (cwd, info, err), moved = job["result"], job["moved"]
    return cwd, info, err, moved


def _prepare_one(self, name, run, until):
    from core import daemon
    point = _starting_point(self, name, run)
    if not point:
        return
    raiser, base = point
    moved = None
    try:
        if run.get("here"):   # right inside a ready copy: we do not make our own (mini-hubs, slice 3)
            (cwd, err), info = worktree.root(base), None
            err = err or executors.here_refused(self.state, cwd, run.get("by"), name, inside=daemon.in_tree)
        else:
            checkout = _checkout(self, name, run, raiser, base, until)
            if not checkout:
                return
            cwd, info, err, moved = checkout
            if run.get("branch") and not cwd and not err:
                err = coretext.T("core.daemon.not_git", "{base} is not git — an executor on branch {branch} needs a "
                                  "folder with the repo: --repo <path>").format(base=base, branch=run["branch"])
            if moved and info:
                info["checks"].append([moved, True])
    except (OSError, subprocess.SubprocessError) as e:
        cwd, info = None, None
        err = worktree.disk_full(self.copy_disk(base)) if worktree.no_room(repr(e)) else repr(e)[:300]
    if _failure(self, name, err, moved, info, base):
        return
    _dispatch(self, name, run, cwd, base, raiser, info)


def _admission_order(self, held, runs):
    asked = sorted(((n, r) for n, r in runs.items() if not r.get("wake") and bool(executors.module_hold(r)) == held
                    and not executors.after_wait(self.state, r)
                    and (held or (r.get("state", "ready") in ("ready", "after_ready") and n not in self.admitted
                                  and (n not in self.preparing or r.get("after")
                                       and self.preparing[n]["key"] != self.prepare_key(r))))),
                   key=lambda kv: kv[1].get("ts") or 0)
    return asked


def _apply_verdict(self, run, verdict, name, missed):
    old = executors.module_hold(run)
    fact = "core.after_held" if run.get("after") else "task.run_held"
    if verdict:
        self.admitted.discard(name)
    if verdict and (not old or (old["module"], old["reason"]) != verdict):
        self.record(fact, name, {"module": verdict[0], "reason": verdict[1], "channel": "core"})
    elif not verdict and old:
        self.record(fact, name, {"release": True, "channel": "core"})
    if verdict:
        self.admit_next[name] = time.monotonic() + self.ADMIT_EVERY
    else:
        self.admit_next.pop(name, None)
        if not missed:
            self.admitted.add(name)   # every module answered {}: not asked again before its copy is made


def _available_reviewers(names, missed):
    return ([m for m in names if m not in missed])


def _defer_admission(self, held, name):
    if not held:
        self.admit_wait.add(name)   # not asked yet: not raised in this tick


def _schedule_git_checks(self, seen, now):
    todo = []
    if taskflow.enabled(self.state):
        for seq, row in self.state.get("flow_checks", {}).items():
            d = self.state["delegations"].get(row["task"]) or {}
            name = d.get("session")
            info = (self.state["sessions"].get(name) or {}).get("worktree")
            todo.append((name, row["task"], int(seq), dict(info or {}), True))
    if engines.only(self.config, engines.CODEX):
        todo.extend((name, did, seq, dict(info), False) for name, did, seq, info in executors.unmerged_due(self.state)
                    if not ((seen.get(name) or (None,))[0] == seq and (seen[name][1] is None or seen[name][1] > now)))
    if todo:
        self.merged_worker = threading.Thread(target=self._check_merged, args=(todo,), name="check-merged",
                                              daemon=True)
        self.merged_worker.start()


def _record_merge_state(self, ahead, dirty, sess, info, name, seq, did, fingerprint):
    if ahead or dirty:   # gone — a line to whoever raised it (on_unmerged)
        if sess.get("worktree") != info:
            fingerprint = None
        self.record("executor.unmerged", name, {"branch": info.get("branch"), "base": info.get("base"),
                                                "ahead": ahead, "dirty": dirty, "seq": seq, "task": did,
                                                **({"fingerprint": fingerprint} if fingerprint else {}),
                                                "channel": "core", "owner": False})
    elif notices.coordination(self.state) and (sess.get("unmerged") or {}).get("warned"):
        self.record("executor.merged", name, {"seq": seq, "task": did, "channel": "core", "owner": False})


def _record_flow_check(self, did, seq, result, current):
    self.record("core.task_checked", did, {"report": seq, "proof": result.get("proof") if current else None})


class TaskQueue:
    def check_merged(self):
        """An executor's result — whether the branch of
        its copy is merged into the base (hosts/worktree.merged); not — the fact executor.unmerged (the fold reminds it,
        then tells whoever raised it). A merged result resets a previous warning, otherwise only the daemon remembers it; a
        git error is a log line and a retry in MERGED_RETRY, without a fact. git runs in the background, as the cleanup of
        copies (git status of a big copy takes seconds, the tick would stand); the next tick writes the result.
        For an explicit hand-in a failed check releases the original report with a warning instead of retrying."""
        from core import daemon
        if not engines.only(self.config, engines.CODEX) and not self.state.get("flow_checks"):
            return
        alive = self.merged_worker is not None and self.merged_worker.is_alive()   # before taking: it has handed its own in
        with self.merged_lock:
            done, self.merged_done = self.merged_done, []
        now, seen = self.clock(), self.merged_seen
        for name, did, seq, info, result in done:
            if isinstance(result, dict):
                current = result.get("stamp") and handin.flow_stamp(info) == result["stamp"]
                _record_flow_check(self, did, seq, result, current)
                continue
            ahead, dirty, err, fingerprint = result
            if err:
                if (seen.get(name) or (None,))[0] != seq:   # a log line once per result, not on every retry
                    print(f"hubd: cannot check whether {name} ({info.get('branch')} → {info.get('base')}) is merged: {err}",
                          flush=True)
                seen[name] = (seq, now + daemon.MERGED_RETRY)
                continue
            seen[name] = (seq, None)
            sess = self.state["sessions"].get(name)
            if not sess:
                continue
            _record_merge_state(self, ahead, dirty, sess, info, name, seq, did, fingerprint)
        if alive:
            return
        for name in [n for n in seen if n not in self.state["sessions"]]:
            del seen[name]
        _schedule_git_checks(self, seen, now)

    def _check_merged(self, todo):
        """The background of check_merged: only git and the list of results (under the lock)."""
        for name, did, seq, info, contract in todo:
            if self.stopping:
                return
            try:
                if contract:
                    got = {"stamp": handin.flow_stamp(info), "proof": handin.flow_proof(info)}
                elif notices.coordination(self.state):
                    got = handin.merge_check(info)
                else:
                    got = (*worktree.merged(info), None)
            except Exception as e:   # noqa: BLE001 — the background does not fail silently: a result with a reason, a retry later
                got = {} if contract else (None, None, f"{type(e).__name__}: {e}", None)
            with self.merged_lock:
                self.merged_done.append((name, did, seq, info, got))


    def executor_base(self, run, raiser, name):
        """Where an executor gets its working copy: the task's repo, the spawner's folder, else its own folder (core/workspace.py)."""
        return run.get("repo") or raiser.get("cwd") or workspace.path(self.state_dir, name)

    ADMIT_POINT = "task.admit"
    ADMIT_PASS = 5.0   # seconds: asking stops after this long in one pass, the rest is asked on the next tick
    ADMIT_EVERY = 2.0  # seconds: a held request is asked again no more often than this (a tick is 0.3 s)

    @staticmethod
    def prepare_key(run):
        key = (run.get("ts"), run.get("repo"), run.get("branch"))
        return key + (run["after_seq"],) if run.get("after") else key

    def admit_pass(self, held):
        """Admission of executors' launches (Module API 2.10, the task.admit point), before a copy is made. Two calls in
        run_tasks: held=True asks the requests a module holds — to lift the hold (task.run_held {release}: the request
        waits for room or rises as any other) or to update its reason; held=False asks the ready ones whose copy is not
        yet being made, in load order of the modules that declared the point. {hold: reason} from one of them writes
        task.run_held {module, reason}: the request goes back to the queue with the reason as its why. A module that is
        silent, failed, answered wrongly, is not ready or was removed never holds (a hold it had is lifted); the point's
        budget bounds a miss, a module that missed is not asked again in the same pass, and a pass stops asking after
        ADMIT_PASS seconds — a ready request not asked yet waits for the next tick (self.admit_wait), nothing is raised
        unasked. Wakes (a message to a sleeping executor) are not launches and are not asked; a request waiting for room
        is asked when it becomes ready. A fact is written only on a change."""
        runs = self.state.get("runs") or {}
        if not runs:
            return
        try:
            names = list(self.modules.mods.answering(self.ADMIT_POINT))
        except Exception as e:  # noqa: BLE001 — a module's records must not hold the queue
            print(f"hubd: {self.ADMIT_POINT} not asked: {e!r}", flush=True)
            names = []
        if not names and not held:
            return   # no module asks: the common case costs nothing
        asked = _admission_order(self, held, runs)
        now = time.monotonic()
        missed, until = set(), now + self.ADMIT_PASS
        for name, run in asked:
            if self.stopping:
                return
            if held and now < self.admit_next.get(name, 0):
                continue   # asked a moment ago
            if time.monotonic() > until:
                _defer_admission(self, held, name)
                continue
            verdict = None
            for module in _available_reviewers(names, missed):
                try:
                    got = self.modules.mods.call(module, self.ADMIT_POINT, {"run": self.admit_view(name, run)})
                except Exception as e:  # noqa: BLE001 — a crash of the call never holds
                    print(f"hubd: {self.ADMIT_POINT} {module}: {e!r}", flush=True)
                    got = None
                if got is None:
                    missed.add(module)
                elif got.get("hold"):
                    verdict = (module[:64], got["hold"])   # 64: as the fact keeps it (reducer, task.run_held)
                    break
            _apply_verdict(self, run, verdict, name, missed)

    def admit_view(self, name, run):
        """What a module is told about a request: who asks, the task, where it runs — not the owner's word or the tools."""
        return {"name": name, "by": run.get("by"), "task": str(run.get("task") or "")[:4000], "repo": run.get("repo"),
                "branch": run.get("branch"), "here": bool(run.get("here")), "work": run.get("work"),
                "ts": run.get("ts"), "held": bool(executors.module_hold(run))}

    def run_tasks(self):
        """An executor for a task (core/executors.py): its own working copy (branch task/<name>) and a spawn; on failure —
        task.run_failed, the reason goes to whoever spawned it."""
        _admit_ready(self)
        runs, until = _preparation_window(self)
        for name, run in list(runs.items()):
            if self.stopping:
                return   # a working copy is git, up to 30 s per call: the rest wait for the next run
            _prepare_one(self, name, run, until)

    # how long a tick waits for the executors' working copies (all together): a small repo — spawn in the same tick, a big one — git
    # continues in the background
    PREPARE_WAIT = 2
