"""Translate only the fixed dynamic tools to Hub operations. No arbitrary command or address."""
import json
import re
import time

from core import executors

import protocol as p
import workspace as ws
from workspace import need


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def options(a):
    args = []
    if a.get("mail"):
        args.append("--" + a["mail"])
    for key, flag in (("answer", "--answer"), ("version", "--if"), ("waiting", "--waiting")):
        if key in a:
            args.extend([flag, a[key]])
    if a.get("record"):
        args.append("--record")
    return args


class Actions:
    def __init__(self, trial):
        self.t, self.h, self.case = trial, trial.hub, trial.case
        self.flow = trial.optimized
        self.assigned, self.steps, self.results, self.approved, self.checked = set(), set(), set(), {}, {}
        self.read_source, self.logged, self.revision, self.committed = False, False, False, False
        self.packet, self.requests, self.decisions, self.answers, self.stages = [], [], [], [], []
        self.qa_input = False

    def act(self, role, name, args):
        try:
            op = p.validate(self.t.tools[role], "bench_" + name, args)
        except ValueError as e:
            raise ws.Denied(p.RU["invalid_combination"]) from e
        if self.t.args.case in ("F12", "O31"):
            need(all(len(v) <= 1500 for v in args.values() if type(v) is str))
        if op == "assign":
            return self.assign(args)
        if op == "run":
            out = self.assign({"role": "qa"})
            job = self.h.state["runs"]["qa"]
            p.require(job["state"] == "ready")
            for event in executors.events_for(self.h.state, "qa", job, cwd=str(self.t.work), worktree=None):
                self.h.record(*event)
            return out
        if op == "source":
            return self.source(role, args)
        if op == "show":
            return self.show(role, args)
        if op == "waiting":
            return ws.cli(self.t, role, ["waiting", args["text"]])
        if op == "note":
            return ws.cli(self.t, role, ["task", "note", self.t.task(args.get("role", "qa"))["id"], args["text"]])
        return self.mutate(role, op, args)

    def assign(self, a):
        role = a["role"]
        need(role not in self.assigned, p.RU["already_assigned"])
        task = self.case.get("task") or self.case[role]
        base = ["task", "run", role]
        extra = ["--work", "normal", *options(a)]
        if role == "edit":
            need(not {"head", "days", "report"}.intersection(a))
        if role == "qa" and self.t.args.case == "F12":
            edit = self.t.task("edit")
            if self.flow:
                need("edit" in self.checked and "edit" not in self.approved)
                base = ["task", "after", "qa", edit["id"]]
                extra += ["--use", edit["id"] + ".result"]
            else:
                need("edit" in self.approved and edit["state"] == "done")
                need(a.get("report") == self.approved["edit"] == edit.get("replied_seq"))
                need(a.get("head") == p.EDIT and a.get("days") == 18)
                task += "\n" + encode({k: a[k] for k in ("report", "head", "days")})
        if self.flow and self.t.args.case == "F12":
            extra += ["--hand-in", "branch" if role == "edit" else "research", "--steps", "checks:int",
                      "--result", "head:str," + ("days:int" if role == "edit" else "ok:bool")]
        out = ws.cli(self.t, "lead", [*base, task, *extra])
        self.assigned.add(role)
        return out

    def show(self, role, a):
        if "views" in a:
            card = ["task", "show", *self.h.state["delegations"]]
            views = dict(card=card, full=[*card, "--full"], list=["task", "list"], session=["show", "qa"],
                         status=["status"])
            return "\n".join(ws.cli(self.t, role, views[v]) for v in a["views"])
        v, target = a["view"], a["role"]
        if v == "git":
            return encode(ws.snapshot(self.t.folder(target)))
        if v in ("list", "status"):
            return ws.cli(self.t, role, ["status"] if v == "status" else ["task", "list"])
        did = self.t.task(target)["id"]
        opts = {"full": ["--full"], "card": []}.get(v, ["--" + v, a.get("position", "")])
        if "offset" in a:
            opts += ["--offset", str(a["offset"])]
        cmd = {"report": ["show", did, "--full"], "outputs": ["task", "result", did]}
        return ws.cli(self.t, role, cmd.get(v, ["task", "show", did, *opts]))

    def source(self, role, args):
        if self.t.args.case == "O31":
            return p.csv_text()
        if self.t.args.case == "T14":
            if role == "lead":
                return "\n".join(self.case["inputs"])
            i = len(self.stages)
            need(i < 4 and len(self.requests) == len(self.answers))
            self.stages.append(self.case["source"][i])
            return p.stage(i)
        if role == "edit":
            self.read_source = True
            return "\n".join([self.case["initial"], encode(ws.snapshot(self.t.folder(role))), *p.samples()])
        return self.review_source(role, args.get("role", role))

    def letter(self, role, target, text, opts):
        before = self.h.journal.seq
        out = ws.cli(self.t, role, ["send", target, text, *opts])
        mid, = [k for k, m in self.h.state["messages"].items()
                if re.fullmatch("m[0-9]+", k) and int(k[1:]) > before and m.get("sender") == role
                and m["session"] == target and m["text"] == text]
        return mid, out

    def mutate(self, role, op, a):
        if op == "status":
            kind = a.get("kind", "request")
            if kind == "request":
                need(len(self.requests) == len(self.answers))
            flags = ["--fyi"] if kind == "fyi" else options(a)
            mid, out = self.letter(role, "lead", a["text"], flags)
            if kind == "request":
                self.requests.append(mid)
            return out
        if op in ("rule", "clarify"):
            return self.decision(op, a)
        if op == "accept":
            return self.accept(a)
        if op in ("step", "result"):
            return self.output(role, op, a)
        if op == "commit":
            need(self.answers and self.answers[-1] in self.t.read and a["days"] == 18 and not self.committed)
            ws.commit(self.t.folder("edit"), a["days"])
            self.committed = True
            self.git_ok("edit")
            return encode(dict(git=ws.snapshot(self.t.folder("edit")), tests={k: "PASS" for k in self.case["test_names"]}))
        return self.edit(op, a)

    def decision(self, op, a):
        need(len(self.requests) == len(self.answers) + 1 and self.requests[-1] in self.t.read,
             p.RU["unread_question"])
        need(a.get("answer", self.requests[-1]) == self.requests[-1], p.RU["wrong_question"])
        if op == "rule":
            need(a["days"] == 18 and a["label"] == "ORCHID-47", p.RU["invalid_decision"])
            target = "edit"
            text = p.RU["f12_order"]
        else:
            target = "qa"
            if "mode" in a:
                need(len(self.decisions) < 2 and self.t.task("qa")["state"] == a["state"])
                text = self.case["rules"][a["mode"]]
            else:
                need(not self.decisions)
                text = a["text"]
        mid, out = self.letter("lead", target, text, options(a))
        self.answers.append(mid)
        self.decisions.append(a)
        return out

    def edit(self, op, a):
        if op == "log":
            need(self.read_source and not self.logged)
            did = self.t.task("edit")["id"]
            self.logged = True
            return "\n".join(ws.cli(self.t, "edit", ["task", "note", did,
                             *(["--progress"] if self.flow and i else []), text])
                             for i, text in enumerate(p.samples()))
        if op == "revision":
            need(self.logged)
            self.revision = True
            return "\n".join([self.case["revision"], *self.case["packet"]])
        need(op == "packet" and self.revision and not self.packet)
        need(self.h.state["sessions"]["lead"]["state"] == "idle", p.RU["stage_in_progress"])
        self.t.batch = True
        receipts = []
        try:
            for i, text in enumerate(self.case["packet"]):
                mid, out = self.letter("edit", "lead", text, options(a) if i == 2 else [])
                self.packet.append(mid)
                receipts.append(out)
            p.require([self.h.state["messages"][m]["state"] for m in self.packet] == ["typing", "queued", "queued"])
        finally:
            self.t.batch = False
        self.requests.append(self.packet[-1])
        return "\n".join(receipts)

    def git_ok(self, role):
        edit = ws.snapshot(self.t.folder("edit"))
        p.require(not edit["dirty"] and edit["head"] == p.EDIT and edit["main"] == p.MAIN)
        p.require(edit["branch"] == "task/edit" and edit["file"] == json.loads(p.retention(18)))
        p.require(ws.git(self.t.work, "rev-parse", "main") == p.MAIN)
        if role == "qa":
            p.require(ws.snapshot(self.t.folder("qa")) ==
                      dict(branch="task/qa", main=p.MAIN, head=p.MAIN, diff="", file=json.loads(p.retention(12)),
                           dirty=False))

    def output(self, role, op, a):
        need(self.committed and (role == "edit" or self.qa_input))
        self.git_ok(role)
        did = self.t.task(role)["id"]
        if op == "step":
            need(a["checks"] == 3)
            key, value, extra = "checks", 3, []
        else:
            need(role in self.steps and a["head"] == p.EDIT)
            need(a["days"] == 18 if role == "edit" else a["ok"] is True)
            key = "result"
            value = {k: v for k, v in a.items() if k != "no_open_work"}
            extra = ["--no-open-work"] if a.get("no_open_work") else []
        if self.flow:
            cmd = ["task", op, did, *(["checks", "F12"] if op == "step" else []), encode(value), *extra]
        else:
            cmd = ["task", "note", did, "F12 " + key + " " + encode(value)]
        out = ws.cli(self.t, role, cmd)
        (self.steps if op == "step" else self.results).add(role)
        return out

    def review_source(self, role, target):
        d = self.t.task(target)
        data = [self.case["initial"], self.case["revision"], encode(ws.snapshot(self.t.folder("edit")))]
        if target == "qa":
            data.append(encode(ws.snapshot(self.t.folder("qa"))))
        if role == "qa":
            need("edit" in self.approved)
            data.append(ws.cli(self.t, role, ["task", "inputs", d["id"]]) if self.flow
                        else d["context"].split("\n\n")[0])
            p.require(p.EDIT in data[-1] and "18" in data[-1], "wrong QA input")
            self.qa_input = True
        else:
            seq, status = d.get("replied_seq"), d["state"]
            need(seq and f"m{seq}x1" in self.t.read and status in ("replied", "done"), p.RU["no_read_report"])
            data.extend(["report=" + str(seq), ws.cli(self.t, role, ["show", d["id"], "--full"])])
            if self.flow:
                data.append(ws.cli(self.t, role, ["task", "result", d["id"]]))
            current = self.t.task(target)
            need(seq == current.get("replied_seq") and status == current["state"], p.RU["report_changed"])
            if status == "replied":
                self.checked[target] = (seq, self.h.journal.seq)
        return "\n".join(data)

    def accept(self, a):
        role, seq = a["role"], a["report"]
        need(role in self.results and a["days"] == 18 and a["head"] == p.EDIT and a["checks"] == 3)
        self.git_ok(role)
        self.h.collect()
        task = self.t.task(role)
        need(task["state"] == "replied")
        checked, at = self.checked.get(role, (None, 0))
        read = self.t.read.get(f"m{seq}x1")
        try:
            p.review(seq, task.get("replied_seq"), checked, read, at)
        except ValueError as e:
            raise ws.Denied(p.RU["no_review"]) from e
        extra = ["--success", str(seq)] if self.flow else []
        out = ws.cli(self.t, "lead", ["task", "done", task["id"], *extra], checked=seq)
        now = self.t.task(role)
        p.require(now["state"] == "done" and now["replied_seq"] == seq, "changed at close")
        closed, = [e["seq"] for e in self.t.events if e["type"] == "delegation.done" and e["seq"] > seq]
        p.require(at < closed)
        self.approved[role] = seq
        return out
