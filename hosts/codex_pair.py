"""Opt-in final-answer transport for isolated Codex hosts.

The transport has no user-visible delimiter. Only a turn with our output
schema owns its random property name. Never mutate the wire/history buffer.
"""
import hashlib
import json
import re
import uuid
from dataclasses import dataclass

from core import modelrecap, pairguard, taskmail

GIST = ("Exact formats. >160: plain gist first (20-160), outcome/action due. Field 1: verbatim reply incl JSON/code. "
        "must_*,full_* NEVER blank, even waiting. init_* only: needs_owner=yes if needed/unsure else no. "
        "Only pure worker wait (no ask/decision/issue): needs_owner=wait, init_*=summary=\"\". "
        "info_*=summary=\"\" only for silent FYI. Plain standalone summary (user language, ≤480) for results, "
        "milestones, changed decisions, restrictions, blockers or acceptance even while waiting. "
        "Bans, conditions, caveats, pending actions, checks, numbers. No guesses/secrets. "
        "Empty summary for routine waits, relays, protocols. New job w/o result: hub gist \"<work>\" + tools.")

NEEDS = ("yes", "no", "wait")
PREFIX = {"owner": "init_", "fyi": "info_", "mail": "full_", None: "must_"}


def enabled(host):
    return getattr(host, "model_recap", None) == "pair"


def instructions(host, rule):
    return {"gist": GIST} if rule and enabled(host) else rule


@dataclass
class Info:
    """Local only. An automatic FYI can legitimately produce no authored message."""
    marker: str
    prompt_hash: str
    user: str = ""
    agent: str = ""
    completed: bool = False

    def observe(self, item):
        kind = item.get("type")
        if kind == "reasoning":
            return True
        key = item.get("id")
        if not key or not isinstance(key, str):
            return False
        if kind == "agentMessage":
            self.agent = self.agent or key
            return key == self.agent and item.get("phase") in (None, "final_answer")
        if kind != "userMessage":
            return False
        self.user = self.user or key
        content = item.get("content")
        return (key == self.user and isinstance(content, list) and len(content) == 1 and isinstance(content[0], dict)
                and content[0].get("type") == "text" and taskmail.token(content[0].get("text")) == self.prompt_hash)


@dataclass
class Frame:
    thread: str
    sid: str
    key: str
    rpc: int
    turn: str = ""
    expected: str = ""
    reads: int = 0
    invalid: bool = False
    missing: bool = False
    seen: tuple | None = None
    copied: set | None = None
    owner: str = ""
    clean: bool = True
    info: Info | None = None
    full_only: bool = False

    def schema(self):
        names = [self.key] if self.full_only else [self.key, "summary"]
        props = {k: {"type": "string"} for k in names}
        if self.owner:
            names.append("needs_owner")
            props["needs_owner"] = {"type": "string", "enum": list(NEEDS)}
        return {"type": "object", "properties": props, "required": names, "additionalProperties": False}


class _Input(list):
    """Local only. JSON gets the very same array. Consume the hint once, including a refused steer."""
    route = None


def routed(proc, inp, message, route, original):
    if (route and route[1:] == (proc.session_id, message) and enabled(proc.host)
            and inp == [{"type": "text", "text": original}]):
        inp = _Input(inp)
        inp.route = route
    return inp


def _route(proc, method, params):
    if method == "turn/steer":
        frame = getattr(proc, "pair_frames", {}).get(params.get("expectedTurnId")) or getattr(proc, "pair_next", None)
        if frame:
            frame.clean = False
    inp = params.get("input")
    if not isinstance(inp, _Input) or not inp.route:
        return None, ""
    kind, sid, mid = inp.route
    inp.route = None
    if proc.backlog or params.get("additionalContext"):
        return None, ""
    if method == "turn/start" and sid == proc.session_id and proc.message_of.get(id(inp)) == mid:
        return kind, mid
    return None, ""


def _work(params):
    from core import reducer
    text = next((it["text"] for it in params.get("input", ()) if it.get("type") == "text"), "")
    if text.startswith("[hub:"):
        text = text.partition("]")[2].lstrip()
    return bool(text and not text.startswith(("/", "<", reducer.HANDOFF_MARK, reducer.DONE_MARK)))


def _new_frame(proc, params, kind, mid):
    # The field names communicate the contract. Only the local route can grant an exception.
    info = Info(mid, taskmail.token(params["input"][0]["text"])) if kind == "fyi" else None
    key = PREFIX.get(kind, PREFIX[None]) + uuid.uuid4().hex[:16]
    return Frame(proc.thread, proc.session_id, key, proc.next_id, owner=mid if kind == "owner" else "",
                 info=info, full_only=kind == "mail")


def request(proc, method, params):
    kind, mid = _route(proc, method, params)
    if method != "turn/start" or not enabled(getattr(proc, "host", None)):
        return params
    proc.pair_next = None
    intro = (proc.start_params or {}).get("developerInstructions") or ""
    if (GIST not in intro or not proc.thread or proc.thread != params.get("threadId")
            or "outputSchema" in params or not _work(params)):
        return params
    proc.pair_next = _new_frame(proc, params, kind, mid)
    return {**params, "outputSchema": proc.pair_next.schema()}


def write(proc, rpc):
    try:
        proc.write(rpc)
    except BaseException:
        if rpc["method"] == "turn/start" and getattr(proc, "pair_next", None):
            proc.pair_next = None
        raise


def reply(proc, msg):
    rid = msg.get("id")
    method, params = proc.calls.pop(rid, (None, None))
    if method == "turn/start" and enabled(getattr(proc, "host", None)):
        pending = getattr(proc, "pair_next", None)
        frames = getattr(proc, "pair_frames", {})
        frame = next((f for f in [pending, *frames.values()] if f and f.rpc == rid), None)
        if frame:
            expected = ((msg.get("result") or {}).get("turn") or {}).get("id")
            frame.expected = expected
            if "error" in msg or not expected or frame.turn and frame.turn != expected:
                frame.invalid = True
    return method, params


def _frame(proc, method, p):
    tid = (p.get("turn") or {}).get("id") if method.startswith("turn/") else p.get("turnId")
    if not tid or not isinstance(tid, str):
        return None
    frames = vars(proc).setdefault("pair_frames", {})
    pending = getattr(proc, "pair_next", None)
    if method == "turn/started" and pending and p.get("threadId") == pending.thread and tid not in frames:
        proc.pair_next = None
        pending.turn = tid
        if pending.expected and pending.expected != tid:
            pending.invalid = True
        frames[tid] = pending
        if len(frames) > 16:
            del frames[next(iter(frames))]
    return frames.get(tid)


def _fields(raw, owner):
    fields = json.loads(raw, object_pairs_hook=list)
    if len(fields) != (3 if owner else 2) or fields[1][0] != "summary" or not isinstance(fields[1][1], str):
        return None
    if owner and (fields[2][0] != "needs_owner" or fields[2][1] not in NEEDS):
        return None
    return fields[1][1], fields[2][1] if owner else None


def _decode(raw, key, owner=False):
    """Recognise only a root object starting with our property. Independently
    decode its first value so damage to the recap cannot erase the answer."""
    data = raw.lstrip()
    if not data.startswith("{"):
        return None
    data = data[1:].lstrip()
    if not data.startswith('"' + key + '"'):
        return _out_of_order(raw, key)
    colon = data[len(key) + 2:].lstrip()
    if not colon.startswith(":"):
        return "", None
    try:
        full, _ = json.JSONDecoder().raw_decode(colon[1:].lstrip())
        if not isinstance(full, str):
            return "", None
        full.encode("utf-8")
    except (ValueError, RecursionError):
        return "", None
    try:
        return full, _fields(raw, owner)
    except (ValueError, RecursionError):
        pass
    return full, None


def _out_of_order(raw, key):
    try:
        pairs = json.loads(raw, object_pairs_hook=list)
        for k, text in pairs:
            if k == key:
                if not isinstance(text, str):
                    return "", None
                text.encode("utf-8")
                return text, None
    except (ValueError, RecursionError):
        return "", None
    return None


def _identity(item):
    digest = hashlib.sha256(item["text"].encode("utf-8", "surrogatepass")).hexdigest()
    return item.get("id"), item.get("phase"), digest


def _orphan_fields(text):
    """A control-only object or a switched prefix cannot serve as an authored answer."""
    try:
        fields = json.loads(text)
    except (ValueError, RecursionError):
        return None
    if fields.keys() <= {"summary", "needs_owner"} or any(k[:5] in PREFIX.values() and re.fullmatch(r"[0-9a-f]{16}", k[5:])
                                                         for k in fields):
        return "", None


def _decoded(proc, frame, text):
    if frame.copied and hash(text) in frame.copied:
        return None
    if frame.key in text and (decoded := _decode(text, frame.key, frame.owner)):
        return decoded
    if text.lstrip().startswith("{"):
        for old in proc.pair_frames.values():
            if old is not frame and old.key in text and (prior := _decode(text, old.key)):
                frame.invalid = True
                return prior[0], None
        return _orphan_fields(text)
    return None


def _examples(frame, item):
    """Prevent reinterpreting a literal example supplied as input. A
    mention of the key alone must not disable transport decoding."""
    data = json.dumps(item, ensure_ascii=False)
    if frame.key not in data:
        return
    if not frame.full_only:
        frame.invalid = True
    if frame.copied is None:
        frame.copied = set()
    values = [item]
    while values and len(frame.copied) < 64:
        value = values.pop()
        if isinstance(value, dict):
            values.extend(value.values())
        elif isinstance(value, list):
            values.extend(value)
        elif isinstance(value, str) and frame.key in value:
            frame.copied.add(hash(value))


def _mail_value(frame, raw):
    """Only one unambiguous full value. Never read a summary from a single-field response."""
    if not raw.lstrip().startswith("{") or frame.copied and hash(raw) in frame.copied:
        return ""
    try:
        fields = json.loads(raw, object_pairs_hook=list)
        full, = [value for key, value in fields if key == frame.key]
        if not isinstance(full, str) or not full.strip():
            return ""
        full.encode("utf-8")
    except (ValueError, RecursionError):
        return ""
    return full


def _mail_text(frame, item):
    """Keep the first complete answer even if an unphased final is followed by commentary."""
    raw = item.get("text")
    if not isinstance(raw, str) or frame.seen:
        return ""
    if item.get("phase") == "commentary":
        return "" if frame.key in raw else raw
    if not frame.reads or frame.invalid or item.get("questions") or item.get("phase") not in (None, "final_answer"):
        return ""
    if full := _mail_value(frame, raw):
        frame.seen = (_identity(item), full, None)
    return full


def _after_answer(frame, item):
    """Keep the original final, including an unphased answer. A conflict voids its metadata."""
    if not frame.seen or not frame.seen[1].strip() or frame.seen[0][1] not in (None, "final_answer"):
        return False
    if item.get("phase") != "commentary" and _identity(item) != frame.seen[0]:
        frame.invalid = True
    return True


def _item(proc, frame, item):
    if not isinstance(item, dict):
        return item
    _observe(frame, item)
    kind = item.get("type")
    if kind != "agentMessage":
        if kind in ("userMessage", "commandExecution", "dynamicToolCall", "mcpToolCall"):
            _examples(frame, item)
        return item
    if frame.full_only:
        return {**item, "text": _mail_text(frame, item)}
    raw = item.get("text")
    if not isinstance(raw, str) or _after_answer(frame, item):
        return {**item, "text": ""}
    decoded = _decoded(proc, frame, raw)
    if decoded is None:
        return item
    full, short = decoded
    record = (_identity(item), full, short)
    if frame.seen is not None and frame.seen != record:
        frame.invalid = True
        if frame.seen[0][0] == item.get("id"):
            return {**item, "text": frame.seen[1]}
    if not full.strip():
        frame.missing = True
    frame.seen = record
    if item.get("phase") not in (None, "final_answer") or item.get("questions"):
        frame.invalid = True
    return {**item, "text": full}


def _observe(frame, item):
    from hosts import codex_items
    if frame.info and not frame.info.observe(item):
        frame.clean = False
    if (frame.owner or frame.info) and (item.get("questions") or item.get("success") is False
                                        or item.get("exitCode") not in (0, None) or item.get("error")
                                        or item.get("status") in codex_items.NOT_DONE):
        frame.clean = False


def _confirm(proc, frame, item):
    if isinstance(item, dict):
        _observe(frame, item)
        if frame.owner and item.get("type") in ("userMessage", "commandExecution", "dynamicToolCall", "mcpToolCall"):
            _examples(frame, item)
    if not isinstance(item, dict) or item.get("type") != "agentMessage" or item.get("phase") == "commentary":
        return item
    if (frame.seen and isinstance(item.get("text"), str) and _identity(item) == frame.seen[0]):
        return {**item, "text": frame.seen[1]}
    frame.invalid = True
    return {**item, "text": ""}


def _request_wait(frame):
    return bool(frame and frame.owner and frame.seen and frame.seen[1:] == ("", ("", "wait")))


def present(proc, item):
    if (item.get("text") or "").strip():
        return True
    frame = getattr(proc, "pair_frames", {}).get(proc.turn)
    return _request_wait(frame) and item.get("id") == frame.seen[0][0]


def _answered(proc, frame):
    # Raw literals outside the envelope retain their usual presentation. Neither a progress
    # message nor a partial view of a final can stand in for the required answer.
    if _request_wait(frame):
        return True
    return any(text.strip() and (frame.seen or phase in (None, "final_answer"))
               for _, _, phase, text in proc.answer_items.values())


def completion(proc, name, params, facts):
    from hosts import codex_items
    turn = params.get("turn") or {}
    frame = getattr(proc, "pair_frames", {}).get(proc.turn)
    if frame and frame.info and frame.missing and turn.get("status") == "completed":
        if _silent(proc, frame, turn):
            info = frame.info
            proof = pairguard.fyi_stamp(frame.sid, frame.thread, frame.turn, info.marker, info.prompt_hash)
            return turn, {"pair_fyi": proof, "recap_empty": True}
        return _incomplete(turn), {}
    selection = codex_items.completion(proc, name, params, facts)
    missing = frame and not _answered(proc, frame)
    if turn.get("status") == "completed" and (missing or _request_wait(frame) and not selection):
        turn = _incomplete(turn)
    return turn, selection


def _silent(proc, frame, turn):
    from hosts import codex_items
    if frame.invalid or not frame.clean or frame.reads != 1 or not frame.info.completed or not proc.had_input:
        return False
    if not (turn.get("id") == frame.expected == frame.turn and proc.thread == frame.thread and not turn.get("error")):
        return False
    if proc.texts or proc.last_text or not frame.seen or frame.seen[1:] != ("", ("", None)):
        return False
    return codex_items._finals(turn, ("final_answer", None)) is not None


def _incomplete(turn):
    return {**turn, "status": "failed", "error": {"message": pairguard.INCOMPLETE}}


def _checked_end(proc, frame, turn):
    error = turn.get("error")
    if frame.full_only and turn.get("status") == "completed" and (not frame.seen or error):
        return _incomplete(turn)
    if turn.get("status") != "completed":
        # A provider error may echo the private packet, including via the last error notification.
        info = error if isinstance(error, dict) else {}
        if frame.key in str(info.get("message") or proc.last_text):
            return {**turn, "error": {**info, "message": pairguard.INCOMPLETE}}
    return turn


def _end(proc, frame, turn):
    items = turn.get("items")
    if isinstance(items, list):
        check = _confirm if frame.seen or turn.get("itemsView", "full") != "full" else _item
        turn = {**turn, "items": [check(proc, frame, it) for it in items]}
    if frame.missing and not frame.info and not _request_wait(frame) and turn.get("status") == "completed":
        return _incomplete(turn)
    return _checked_end(proc, frame, turn)


def _unbound(proc, method, params):
    """An incomplete or stale envelope is never an ordinary public message."""
    if method not in ("item/completed", "turn/completed"):
        return params
    raw = json.dumps(params, ensure_ascii=False)
    pending = getattr(proc, "pair_next", None)
    candidates = [pending, *getattr(proc, "pair_frames", {}).values()]
    for known in candidates:
        if known and known.key in raw:
            orphan = Frame(known.thread, known.sid, known.key, known.rpc, invalid=True, full_only=known.full_only)
            if method == "item/completed":
                return {**params, "item": _item(proc, orphan, params.get("item"))}
            return {**params, "turn": _end(proc, orphan, params.get("turn") or {})}
    return params


def receive(proc, method, params):
    """Only intercept messages for an outstanding pair. This runs before
    stale-packet handling as late text is recorded by the hub too."""
    if not proc or not method or not (getattr(proc, "pair_next", None) or getattr(proc, "pair_frames", None)):
        return params
    frame = _frame(proc, method, params)
    if not frame:
        return _unbound(proc, method, params)
    if frame.thread != params.get("threadId") or frame.sid != proc.session_id:
        if frame.full_only:
            return _unbound(proc, method, params)
        frame.invalid = True
    if method in ("item/completed", "item/started"):
        return _receive_item(proc, frame, method, params)
    if method != "turn/completed":
        return params
    return {**params, "turn": _end(proc, frame, params["turn"])}


def _receive_item(proc, frame, method, params):
    item = params.get("item") or {}
    if method == "item/started" and item.get("type") == "userMessage":
        frame.reads += 1
    if item.get("type") == "agentMessage" and method == "item/started":
        if frame.info:
            _observe(frame, item)
        return params
    decoded = _item(proc, frame, item)
    if frame.info and item.get("type") == "agentMessage":
        if decoded is item or not frame.reads:
            frame.clean = False
        else:
            frame.info.completed = True
    return {**params, "item": decoded}


def bind(proc, data):
    if proc.active_input:
        data["codex_turn"] = proc.active_input
    frame = getattr(proc, "pair_frames", {}).get(proc.active_input)
    if frame and frame.reads and not frame.invalid:
        data["recap_thread"] = frame.thread
        if frame.owner and frame.owner != data.get("marker"):
            frame.clean = False
        if frame.info and (frame.info.marker != data.get("marker") or data.get("also")):
            frame.clean = False


def _offer(frame, full, fields):
    if fields is None:
        return {}
    short, value = fields
    offer = {}
    if short == "":
        offer["recap_empty"] = True
        if _request_wait(frame):
            offer["receipt_requested"] = True
    elif modelrecap.valid_summary(full, short):
        offer["model_recap"] = modelrecap.pair_stamp(full, frame.sid, frame.thread, frame.turn, short)
    if offer and frame.owner and frame.clean and frame.reads == 1 and frame.expected == frame.turn:
        offer["needs_owner"] = pairguard.stamp(frame.sid, frame.thread, frame.turn, frame.owner, full, short, value)
    return offer


def offer(proc, rows):
    frame = getattr(proc, "pair_frames", {}).get(proc.turn)
    seen = getattr(proc, "answer_items", {})
    if not frame or not frame.seen or frame.invalid or not frame.reads or len(seen) != 1:
        return {}
    (key, phase, _), full, short = frame.seen
    if not key or seen.get(key) != (frame.thread, frame.turn, phase, full) or proc.last_text != full:
        return {}
    if rows and (rows[0].get("id") != key or rows[0].get("text") != full):
        return {}
    return _offer(frame, full, short)
