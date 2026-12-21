"""Technical literals in an independently written pair summary.

Check token boundaries against the full reply at the transport, then check
Git and typed facts at the recipient boundary. A plausible relative path
is not evidence of a branch. No text is reconstructed or reworded here.
"""
import re

from core import recapformat, redact, taskflow, taskmail

PART = r"[^\W_][\w-]*(?:\.[\w-]+)*"
BRANCH = re.compile(rf"{PART}(?:/{PART})+")
OBJECT = re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64})")
FILE = re.compile(rf"{PART}\.[^\W\d_]\w*")
NUMBER = re.compile(r"[^\W\d]\w*=[0-9]{1,3}")
LEFT = "（("
RIGHT = "，。、,.!?！？؟।)）:"
BOUNDARY = re.compile(r"[\s,，、|]+")
CREDENTIAL = re.compile(r"(?:^|\s)[\w.-]+:[^\s\d]")
OPAQUE = re.compile(r"[!-~]{40,}")


def active(st):
    return bool(st.get("model_recap_v3") and st.get("started_seq") == st.get("pair_literals_seq"))


def _atom(token):
    word = token.lstrip(LEFT).rstrip(RIGHT)
    if len(word) > 2 and word[0] == word[-1] == "`":
        word = word[1:-1]
    return word


def _kind(word):
    if OBJECT.fullmatch(word):
        return "head"
    if NUMBER.fullmatch(word) and not redact.secret_key(word.partition("=")[0]):
        return "number"
    if len(word) > 96 or "--" in word or any(redact.secret_key(t) for t in re.split(r"[/.-]", word)):
        return None
    if BRANCH.fullmatch(word):
        return "branch"
    if FILE.fullmatch(word) and not OPAQUE.search(word):
        return "file"


def _exception(token):
    atom = _atom(token)
    kind = _kind(atom)
    if kind == "file" and "`" not in token:
        return None  # ordinary prose already allows a bare file name
    if kind == "branch" and all(c.isdecimal() for c in atom.split("/")):
        return None  # preserve the normal rules for fractions
    return (kind, atom) if kind else None


def _safe(text):
    # A long ASCII credential does not become prose beside Unicode punctuation.
    return not OPAQUE.search(text) and recapformat._safe(text)


def required(full, short):
    """None means unsafe. Return the facts still needed from the core.
    Validate on a copy, preserving every word of the original for display."""
    if CREDENTIAL.search(short) or redact.mask(short) != short or not short.isprintable() or short.endswith(("...", ":", "…")):
        return None
    if _safe(short):
        return set()
    originals = {_atom(t) for t in BOUNDARY.split(full)}
    needs = set()
    projected = []
    for token in short.split(" "):
        check = _exception(token)
        if not check:
            projected.append(token)
            continue
        kind, atom = check
        if atom not in originals:
            return None
        if kind != "file":
            needs.add(check)
        projected.append(token.replace(atom, "x").replace("`", ""))
    if _safe(" ".join(projected)):
        return needs
    return None


def _linked(st, job):
    """Only results pinned for this task when it started, under the same setter."""
    for ref, seal in job["flow"]["use"].items():
        prior = st["delegations"].get(ref.partition(".")[0])
        if (prior and prior.get("state") == "done" and prior.get("by") == job["by"]
                and prior.get("flow_seal") == seal and prior.get("success_seq") == prior.get("report_seq")
                and taskflow.verified(st, prior, taskflow.recorded_proof(prior))):
            yield prior


def _facts(st, job):
    info = st["sessions"][job["session"]]["worktree"]
    yield "branch", info["branch"]
    yield "head", taskflow.recorded_proof(job)["head"]
    for key, row in job["outputs"].items():
        values = row["value"] if key == "result" else {key: row["value"]}
        for field, value in values.items():
            if type(value) is int:
                yield "number", f"{field}={value}"


def evidence(st, job, *, submitted=False):
    if not job or not job.get("flow") or not taskflow.current(st, job):
        return set()
    proof = taskflow.recorded_proof(job)
    ready = taskflow.complete(st, job, proof) if submitted else taskflow.verified(st, job, proof)
    if not ready:
        return set()
    facts = set(_facts(st, job))
    for prior in _linked(st, job):
        # A Git input is not permission to read unrelated step values.
        facts.update(pair for pair in _facts(st, prior) if pair[0] != "number")
    return facts


def revision(st, job):
    return taskmail.token(sorted(evidence(st, job, submitted=True)))


def permits(st, job, full, short, *, submitted=False):
    needed = required(full, short)
    return needed is not None and (not needed or needed <= evidence(st, job, submitted=submitted))
