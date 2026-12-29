"""Errands of the voice control on the page (core/errands.py). Every action is the owner's word; the core decides.

- POST /api/send with `errand` beside `spoken: "voice"`: true — the message starts an errand, "e123" — it adds to that
  one. Refused: 409 {code: "errand_bad"}, or {code: "errand_moved", to: <who has it now>} — ask the owner again.
- POST /api/errand {id, do: "hub"} — give it to the hub; {id, do: "forget"} — off the list, the work goes on; {id, do:
  "shown", rev} — this page told the owner of the change `rev`: {ok, already: true} — another tab did it first, keep quiet."""
import re

from core import errands, forms
from modules.web import spokenweb

ID = re.compile(r"e\d{1,15}")
DO = {"hub": "errand.pass_requested", "forget": "errand.forget_requested", "shown": "errand.shown"}


def features(web):
    """Only when the running core keeps errands: a page server newer than it would have them lost without a word."""
    return [errands.FEATURE] if web.tail.reader.state.get(errands.MARK) else []


def send(web, name, body, data):
    """The end of /api/send."""
    what = body.get("errand")
    if what is None:
        return spokenweb.send(web, name, body, data)
    if not (what is True or isinstance(what, str) and ID.fullmatch(what)) or not features(web):
        return 409, {"ok": False, "receipt": "refused", "error": web.said(errands.BAD), "code": errands.CODE,
                     **{k: data[k] for k in ("client_id",) if k in data}}
    code, out = spokenweb.send(web, name, body, {**data, "errand": what})
    if isinstance(out, dict) and out.get("code") == errands.MOVED_CODE:
        out = {**out, "to": (errands.records(web.tail.reader.state).get(what) or {}).get("to")}
    return code, out


def act(web, body):
    """POST /api/errand."""
    eid, kind, rev = body.get("id"), DO.get(str(body.get("do"))), body.get("rev")
    if not isinstance(eid, str) or not ID.fullmatch(eid) or not kind:
        return 400, web.t("web.srv.no_action")
    code, out = web.put_decided(kind, eid, {"rev": rev} if body["do"] == "shown" else {}, raw=True)
    if code != 409:
        return code, {"ok": True} if out == "ok" else out
    if forms.code_of(out) == errands.SHOWN_CODE:
        return 200, {"ok": True, "already": True}
    return 409, web.said(out)
