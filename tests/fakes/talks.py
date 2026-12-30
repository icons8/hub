"""Made-up conversations on disk as Claude Code and Codex write them (checked against real runs of both with a stand-in
API: Claude Code 2.1.358, Codex 0.177.3, and against the source of Codex, codex-rs/rollout and codex-rs/protocol).

A conversation is {folder, at, turns: [(who, text)]}, who - "user" or "assistant", at - the time of its last turn."""
import datetime
import json
import os
import uuid

from hosts import worktree


def iso(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def dump(path, rows, at):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows)
    os.utime(path, (at, at))
    return path


def claude(home, folder, at, turns, cid=None, entrypoint="cli", extra=(), **fields):
    """One conversation of Claude Code; the output of a command stands before every answer, as in a real one."""
    cid = cid or str(uuid.uuid4())
    base = {"isSidechain": False, "userType": "external", "entrypoint": entrypoint, "cwd": folder, "sessionId": cid,
            "version": "2.1.358", "gitBranch": "main", **fields}
    rows, start = [{"type": "last-prompt", "lastPrompt": "x", "sessionId": cid}], at - 60 * len(turns)
    for n, (who, text) in enumerate(turns, 1):
        stamp = {"uuid": str(uuid.uuid4()), "timestamp": iso(start + 60 * n)}
        if who == "user":
            rows.append({"parentUuid": None, "type": "user", "message": {"role": "user", "content": text}, **stamp, **base})
            continue
        rows += [{"type": "assistant", "message": {"role": "assistant", "content": [
                     {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "cat notes OUTPUT-MARK"}}]}, **stamp, **base},
                 {"type": "user", "message": {"role": "user", "content": [
                     {"type": "tool_result", "tool_use_id": "t1", "content": "OUTPUT-MARK of a command"}]}, **stamp, **base},
                 {"type": "assistant", "message": {"role": "assistant", "content": [
                     {"type": "thinking", "thinking": "OUTPUT-MARK thoughts"}, {"type": "text", "text": text}]}, **stamp, **base}]
    return dump(os.path.join(home, ".claude", "projects", worktree.slug(folder), cid + ".jsonl"), [*rows, *extra], at)


def codex(home, folder, at, turns, cid=None, source="cli", thread="user", began=None, extra=(), **meta):
    cid, began = cid or str(uuid.uuid4()), began or at - 60 * len(turns)
    day = datetime.datetime.fromtimestamp(began, datetime.timezone.utc)
    said = lambda role, text, kind="input_text": {"type": "response_item", "payload": {   # noqa: E731
        "type": "message", "role": role, "content": [{"type": kind, "text": text}]}}
    rows = [{"type": "session_meta", "payload": {"id": cid, "session_id": cid, "cwd": folder, "originator": "codex_cli_rs",
                                                 "cli_version": "0.177.3", "source": source, "thread_source": thread, **meta}},
            said("developer", "You are Codex OUTPUT-MARK"),
            said("user", f"<environment_context>\n  <cwd>{folder}</cwd> OUTPUT-MARK\n</environment_context>")]
    for n, (who, text) in enumerate(turns, 1):
        if who == "assistant":
            rows += [{"type": "response_item", "payload": {"type": "function_call", "name": "shell", "arguments": "OUTPUT-MARK"}},
                     {"type": "response_item", "payload": {"type": "function_call_output", "output": "OUTPUT-MARK"}}]
        rows += [said(who, text, "output_text" if who == "assistant" else "input_text"),
                 {"type": "event_msg", "payload": {"type": "item_completed"}}]
    for n, r in enumerate(rows, 1):
        r["timestamp"] = iso(at - (len(rows) - n))
    name = f"rollout-{day:%Y-%m-%dT%H-%M-%S}-{cid}.jsonl"
    return dump(os.path.join(home, ".codex", "sessions", f"{day:%Y}", f"{day:%m}", f"{day:%d}", name), [*rows, *extra], at)


WRITE = {"claude": claude, "codex": codex}
