"""POST /api/send with `spoken` (core/spoken.py): the words were dictated through the page's voice control.

{spoken: "voice" | "sent" | "draft", client_id} — "voice": said and sent by voice, the owner's word; "sent": the same of an
earlier page, the core takes it so too; "draft": a person pressed Send. client_id is a must: one number is one message, and GET /api/send/receipt tells by it whether the message got there. A refusal of the core is
409 {receipt: "refused", code: "spoken_route", error}: nothing was sent, the draft stays in the field.
"""
from core import spoken


def _known(web):
    """The running core folds the field: it said so in core.started. A page server newer than the core (`hub restart web`)
    would otherwise send words by voice that an earlier core takes for the owner's typed ones."""
    return bool(web.tail.reader.state.get(spoken.MARK))


def features(web):
    return [f for f, mark in ((spoken.FEATURE, spoken.MARK), (spoken.FULL, spoken.WORD)) if web.tail.reader.state.get(mark)]


def send(web, name, body, data):
    """The end of /api/send: the message as before, or with the mark of the voice."""
    how = body.get("spoken")
    if how is None:
        return web.send_receipt(name, data)
    if how not in (spoken.VOICE, spoken.SENT, spoken.DRAFT) or "client_id" not in data:
        return 400, web.t("web.srv.spoken_bad")
    if how == spoken.SENT and not _known(web) or how == spoken.VOICE and spoken.FULL not in features(web):
        return 409, {"ok": False, "receipt": "refused", "error": web.t("web.srv.spoken_old"), "code": spoken.CODE,
                     "client_id": data["client_id"]}
    return web.send_receipt(name, {**data, "spoken": how})
