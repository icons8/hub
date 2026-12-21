"""Codex PreToolUse hook for the isolated transport. Service calls have no tools."""
import json
import sys


def permitted(role, name):
    common = {"bench_show", "bench_note", "bench_source"}
    workers = {"bench_step", "bench_result"}
    allowed = {
        "lead": common | {"bench_assign", "bench_accept", "bench_rule", "bench_waiting", "bench_run", "bench_clarify"},
        "qa": common | workers | {"bench_status"},
        "edit": common | workers | {"bench_log", "bench_revision", "bench_packet", "bench_commit"},
    }
    return isinstance(name, str) and name in allowed.get(role, set())


if __name__ == "__main__":
    try:
        tool = json.loads(sys.stdin.buffer.read()).get("tool_name")
    except (ValueError, AttributeError):
        tool = None
    if len(sys.argv) != 2 or not permitted(sys.argv[1], tool):
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                "permissionDecisionReason": "Only local benchmark tools."}}))
