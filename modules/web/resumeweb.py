"""POST /api/resume {service: "claude" | "codex"} - the press on "Continue where you left off" of the first run
(core/resume.py): the person lets the hub read their recent conversations of the service whose name stood on the button.
202 - hubd reads; 409 {code: "service_changed"} - the hub answers through another service now, the row comes with its name;
409 - any other refusal of the core. The conversations are read by hubd, never here."""
from core import forms


def act(web, body):
    if body.get("service") not in ("claude", "codex"):
        return 400, web.t("web.srv.no_action")
    code, out = web.put_decided("resume.requested", None, {"service": body["service"]}, raw=True)
    if code != 409:
        return code, out
    return 409, {"error": web.said(out), **({"code": why} if (why := forms.code_of(out)) else {})}
