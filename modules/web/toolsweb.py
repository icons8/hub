"""The page's actions on a session's tools (spec d3716993): give, take back, the owner's answer on a card, "Not needed"
on the hub's advice. Every one is the owner's word (channel web) and the core decides it: these handlers only check the
shape and pass what the owner was shown (`fp` of the catalog entry, `rid` of a card's request), so the core grants only
while that still holds (core/tools.shown_now).

- POST /api/tools/grant {session, tool, fp?} — as `hub tools grant` from his terminal ("Give to a session…", the panel,
  the band of the hub's advice); POST /api/tools/revoke {session, tool} — as `hub tools revoke`. One function for both
  (give_or_take, from icons8/hub#180): no tool named — 400, one the catalog lacks on a grant — 409.
- POST /api/tools {session, tool, action: approve|deny, rid?, fp?, reason?} — his answer on a tool card; with
  `items: [{tool, rid, fp}]` and action approve — "Connect all shown": each one the core still holds as shown, the answer
  says how each went.
- POST /api/tools/suggest {session, tool, action: dismiss} — "Not needed" on the hub's advice."""

from core import spoken
from modules.web import spokenweb

FP_MAX = 32


def _shown(item):
    """What the owner was shown, as the core compares it: a short fingerprint and a request's id, nothing else."""
    out = {}
    if isinstance(item.get("fp"), str) and 0 < len(item["fp"]) <= FP_MAX:
        out["fp"] = item["fp"]
    if isinstance(item.get("rid"), int) and not isinstance(item.get("rid"), bool):
        out["rid"] = item["rid"]
    return out


def act(web, path, body, name, sessions, snap):
    """(code, answer) of one of the tool actions, or None for another path."""
    f, no = ROUTES.get(path), spokenweb.refused(web, body)
    if no:
        return no
    risky = path == "/api/tools" or ((snap.get("catalog") or {}).get(str(body.get("tool"))) or {}).get("risk")   # a card is up only for a risky one
    if (path == "/api/tools/grant" or body.get("action") == "approve") and spoken.by_hand(body, risky and "tool"):
        return 409, {"error": web.said(spoken.HAND), "code": spoken.CODE}
    return f(web, body, name, sessions, snap) if f else None


def give_or_take(web, path, name, tool, catalog, shown=None):
    """POST /api/tools/grant and /api/tools/revoke: the owner gives a session a tool or takes it back from the page
    (Settings -> Plugins "Give to a session…", the Tools panel, the band of the advice), as hub tools grant / revoke in
    the terminal; the core decides. shown — what the owner saw (fp), for a grant."""
    grant = path == "/api/tools/grant"
    if not isinstance(tool, str) or not tool:
        return 400, web.t("web.srv.tool_missing")
    if grant and tool not in catalog:
        return 409, web.t("web.srv.tool_not_in_catalog", tool=tool)
    code, out = web.put_decided("tools.granted" if grant else "tools.revoked", name, {"tool": tool, **(shown or {})})
    if out != "ok":
        return code, out
    said = web.t("web.srv.tool_granted" if grant else "web.srv.tool_revoked", tool=tool, name=name)
    return code, {"ok": True, "text": said}


def _give(web, body, name, sessions, snap):
    return give_or_take(web, "/api/tools/grant", name, body.get("tool"), snap.get("catalog") or {}, _shown(body))


def _take(web, body, name, sessions, snap):   # the core refuses a base one in words
    return give_or_take(web, "/api/tools/revoke", name, body.get("tool"), snap.get("catalog") or {})


def _suggest(web, body, name, sessions, snap):
    if body.get("action") != "dismiss" or not isinstance(body.get("tool"), str):
        return 400, web.t("web.srv.no_action")
    return web.put_decided("tools.suggest_dismissed", name, {"tool": body["tool"]})


def _card(web, body, name, sessions, snap):
    if isinstance(body.get("items"), list) and body.get("action") == "approve":
        return _approve_shown(web, name, body["items"])
    return _answer(web, name, sessions, body)


def _answer(web, name, sessions, body):
    """His answer on one tool card, as before; with the card's `rid` and `fp` the core checks it is the one shown."""
    tool, action = body.get("tool"), body.get("action")
    waiting = [r for r in sessions[name].get("requests") or [] if r["tool"] == tool and r["state"] == "needs-owner"]
    if action not in ("approve", "deny") or not waiting:
        return 409, web.t("web.srv.request_decided")
    if action == "approve" and _shown(body):
        return web.put_decided("tools.approved", name, {"tool": tool, **_shown(body)})
    web.put("tools.approved" if action == "approve" else "tools.denied", name,
            {"tool": tool, "reason": (body.get("reason") or "").strip() or None})
    return 202, "ok"


def _approve_shown(web, name, items):
    """ "Connect all shown": the rows that were on the screen, each with its request's id and fingerprint; the core
    approves only what it still holds as shown. The answer: {tool: "ok" | the core's refusal}."""
    got = {}
    for item in items[:20]:   # a request without an id (a lead's card, one from before the update) goes by its fp alone
        if not isinstance(item, dict) or not isinstance(item.get("tool"), str) or not _shown(item):
            continue   # nothing of what was shown: not an answer to rows on a screen
        code, out = web.put_decided("tools.approved", name, {"tool": item["tool"], **_shown(item)})
        got[item["tool"]] = "ok" if code == 202 else out
    return (202 if got else 409), {"ok": bool(got), "items": got}


ROUTES = {"/api/tools/grant": _give, "/api/tools/revoke": _take, "/api/tools/suggest": _suggest, "/api/tools": _card}
