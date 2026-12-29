"""What hubd says a new hub's sessions wait for before their process starts: Claude Code itself, its sign-in; and that a sign-in
went through (the setup's step), which a refused session waits for (core/trouble.py)."""
from core import trouble
from core.coretext import T
from core.tools import Rejected


def fold(st, ev, kind, data):
    if kind == trouble.SIGNED_IN:
        return trouble.signed_in(st, ev, "claude")
    if kind == "core.claude_missing":   # hubd: no Claude Code program — spawns wait for it (daemon.wait_claude); null — it is there
        path = data.get("path")
        if path is None:
            st.pop("claude_missing", None)
        elif isinstance(path, str) and path:
            st["claude_missing"] = {"path": path[:500], "since": (st.get("claude_missing") or {}).get("since", ev["ts"])}
        else:
            raise Rejected(T("core.reducer.claude_missing_path", "path is a string or null"))
        return
    # core.login_missing — hubd: Claude Code has no sign-in — spawns wait for it (daemon.wait_login); false — it has
    if not isinstance(data.get("missing"), bool):
        raise Rejected(T("core.reducer.login_missing_flag", "missing is true or false"))
    if data["missing"]:
        st["login_missing"] = {"since": (st.get("login_missing") or {}).get("since", ev["ts"])}
    else:
        st.pop("login_missing", None)
