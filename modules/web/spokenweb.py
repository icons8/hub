"""POST /api/send with `spoken` (core/spoken.py): the words were dictated through the page's voice control.

{spoken: "voice" | "sent" | "draft", client_id} — "voice": said and sent by voice, the owner's word; "sent": the same of an
earlier page, the core takes it so too; "draft": a person pressed Send. client_id is a must: one number is one message, and GET /api/send/receipt tells by it whether the message got there. A refusal of the core is
409 {receipt: "refused", code: "spoken_route", error}: nothing was sent, the draft stays in the field.
said - the phrases the words by voice come from (modules/voice/heard.py): written by the model of voice control otherwise than
the person said them, they go as `retold`, and the text of the message is what was said.
"""
from core import forms, owner, spoken
from modules.voice import heard


def _known(web):
    """The running core folds the field: it said so in core.started. A page server newer than the core (`hub restart web`)
    would otherwise send words by voice that an earlier core takes for the owner's typed ones."""
    return bool(web.tail.reader.state.get(spoken.MARK))


def features(web):
    return [f for f, mark in ((spoken.FEATURE, spoken.MARK), (spoken.FULL, spoken.WORD)) if web.tail.reader.state.get(mark)]


def refused(web, body):
    """An answer of the page (a card, a permission, a tool) with the mark of the voice: why it is not taken, or None. A client
    that writes the mark otherwise, or a core that would take the answer for a press, gets none in."""
    if body.get("spoken") is None:
        return None
    if not spoken.aloud(body):
        return 400, web.t("web.srv.spoken_bad")
    return None if spoken.FULL in features(web) else (409, {"error": web.t("web.srv.spoken_old"), "code": spoken.CODE})


def answer(web, path, body, name, sess):
    """POST /api/answer, /api/permission, /api/question/dismiss: by a press or by voice."""
    return refused(web, body) or web.answer(path, body, name, sess)


def answers(web, body, req):
    """(the answers of /api/answer for card req, None - it is closed; why they are not taken, or None). By voice an option is
    the card's own text, and words of their own are what the person said (heard.checked), not what a model made of it."""
    given = body.get("answers") or {}
    if not isinstance(given, dict):
        return None, (400, web.t("web.srv.answer_each"))
    if not req:
        return given, None
    asks = {q["question"]: q for q in req["input"].get("questions", [])}
    if set(given) != set(asks) or not all(str(v).strip() for v in given.values()):
        return None, (400, web.t("web.srv.answer_each"))
    if spoken.aloud(body):
        given = {k: v if q.get("options") and not owner.own_words({"input": {"questions": [q]}}, {k: v}) else _theirs(body, v)
                 for k, q in asks.items() for v in [given[k]]}
        if None in given.values():
            return None, (409, {"error": web.t("web.srv.spoken_lost"), "code": spoken.CODE})
    return given, None


def _theirs(body, words):
    got = heard.checked(body.get("said"), words)
    return None if got is None else got.get("text", words)


def why(web, reason):
    """The core's refusal of an answer: with the code when it waits for a press."""
    said = web.said(reason)
    return {"error": said, "code": spoken.CODE} if forms.code_of(reason) == spoken.CODE else said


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
    if how == spoken.DRAFT:   # "Send again" of words by voice: with the wording they had
        theirs = {"retold": body["retold"]} if isinstance(body.get("retold"), str) else {}
    else:   # a core before the words by voice were his drops the wording, and takes them for nobody's yes: they go to it as they are
        theirs = heard.checked(body.get("said"), data.get("text")) if spoken.FULL in features(web) else {}
    if theirs is None:
        return 409, {"ok": False, "receipt": "refused", "error": web.t("web.srv.spoken_lost"), "code": spoken.CODE,
                     "client_id": data["client_id"]}
    # "voice" goes into the journal as "sent": this core takes them for one, and an earlier one, after a rollback, knows only that
    return web.send_receipt(name, {**data, "spoken": spoken.SENT if how == spoken.VOICE else how, **theirs})
