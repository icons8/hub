"""A secret of the Secrets to another hub over the bus (core/bussecret.py), the page's two ways — no value goes through
the browser in either: the page names a secret, the core reads and seals it.

- POST /api/secrets/send {card, pick: give|no, plain?, pin?}: the owner's answer to a session's card. «Give» counts only
  here — the general answer of a card, Telegram and words give nothing; with the tab's PIN set it needs the PIN, checked
  for this press alone (a try counted as on the tab; the browser stays closed). The fact secret.send_answered carries the
  card, the pick and whether the page drew the card as it is written (`plain`, core/busgate.py), never the PIN.
- POST /api/secrets/give {name, contact, text}: the owner's own press on the Secrets tab ("Give to a hub…"), behind the
  tab's PIN as any action of the tab: the request bus.secret_requested with the press of the owner, the secret's version
  and what it holds as the vault names them.
Both are the owner's press each time: with the mark of the voice (`spoken`, core/spoken.py RIGHTS) the answer is 409
{code: "spoken_route"}, before the PIN is asked for; «Do not give» goes by voice too.
The core decides both (the fold); the page gets its refusal in words."""
import json

from core import secretpin, spoken
from modules.secrets import vault
from modules.web import secretcardweb, secretsweb, spokenweb


def _answer(code, out):
    return code, json.dumps(out, ensure_ascii=False)


def _decided(web, kind, data):
    seq, why, _ = web.decide(kind, None, data)
    if why:
        said = spokenweb.why(web, why) if data.get("spoken") else web.said(why)
        return _answer(409, said if isinstance(said, dict) else {"error": said})
    if seq is None:
        return _answer(202, {"ok": True, "queued": True})
    return _answer(200, {"ok": True, "seq": seq})


def _by_voice(web, body, gives=True):
    """Why an answer with the mark of the voice is not taken, or None. A press names nothing of core/spoken.py: this module is
    loaded at the first of them, by a page server that may hold the spoken.py of before an update until its restart."""
    if body.get("spoken") is None:
        return None
    no = spokenweb.refused(web, body)
    if no:
        return _answer(no[0], no[1] if isinstance(no[1], dict) else {"error": no[1]})
    return _answer(409, spokenweb.why(web, spoken.press())) if gives and spoken.by_hand(body, "secret") else None


def _marks(body):
    return spoken.marks(body) if body.get("spoken") else {}


def send(web, handler, body):
    """The answer to a card for a secret to a hub. -> (code, body as a JSON string)."""
    card, pick = body.get("card"), body.get("pick")
    if not (isinstance(card, str) and card[:1] == "q" and card[1:].isdigit() and pick in ("give", "no")):
        return _answer(400, {"error": web.t("web.srv.no_action")})
    refused = _by_voice(web, body, pick == "give") or (secretcardweb._pin(web, body) if pick == "give" else None)
    return refused or _decided(web, "secret.send_answered", {"card": card, "pick": pick, **_marks(body),
                                                             **({"plain": True} if body.get("plain") is True else {})})


def give(web, handler, body):
    """The owner's own press on the tab: the secret's name, the contact, his words to that hub."""
    from core import bussecretcli
    no = _by_voice(web, body)
    if no:
        return no
    if secretpin.state() != "unset" and not secretpin.opened(handler.headers, touch=True):
        return secretsweb.pin_refused(web)
    name, contact, text = body.get("name"), body.get("contact"), body.get("text")
    if not (isinstance(name, str) and vault.NAME.match(name) and isinstance(contact, str) and contact
            and isinstance(text, str) and text.strip()):
        return _answer(400, {"error": web.t("web.secrets.give_args")})
    try:
        meta = vault.items(web.state_dir).get(name)
    except vault.Error as e:
        return _answer(502, secretsweb._err(web, e))
    if meta is None:
        return _answer(404, {"error": web.t("cli.secrets.not_listed")})
    bad = bussecretcli.unfit(name, meta)
    if bad:
        return _answer(409, {"error": web.t(bad[0], **bad[1])})
    return _decided(web, "bus.secret_requested", {"press": True, "contact": contact, "text": text, "item": name,
                                                  "as": name, "rev": meta["rev"],
                                                  "parts": bussecretcli.parts_of(meta), **_marks(body)})
