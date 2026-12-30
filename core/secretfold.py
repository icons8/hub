"""The fold of the "Secrets" facts (modules/secrets): the last hand-out of each secret for its tab — names, never values —
and the owner's secret cards (core/secretcard.py). A hand-out is recorded before the value leaves (secret.requested) and
after: one without an outcome stays "outcome unknown"."""
from core import i18n, secretcard

HANDOUTS = ("secret.requested", "secret.filled", "secret.failed", "secret.used", "secret.copied", "secret.removed",
            "secret.denied")
KINDS = (*HANDOUTS, "secret.asked", "secret.saved", "secret.send_answered")


def apply(st, ev, kind, data, ctx, actions=None):
    """One fact of the "Secrets" (KINDS)."""
    if kind == "secret.asked":
        return secretcard.asked(st, ev, data, ctx)
    if kind == "secret.saved":
        return secretcard.saved(st, ev, data, ctx)
    if kind == "secret.send_answered":   # the owner's «Give» to another hub, by the card's own path (core/bussecret.py)
        from core import bussecret
        return bussecret.send_answered(st, ev, data, actions if actions is not None else [])
    return _handout(st, ev, kind, data) if kind in HANDOUTS else None


def _handout(st, ev, kind, data):
    """A hand-out of a secret (HANDOUTS): its last one for the tab."""
    item = data.get("item")
    if not (isinstance(item, str) and item):
        return None
    last = st.setdefault("secrets_last", {})
    if kind == "secret.removed":
        last.pop(item, None)
        return None
    if kind == "secret.denied":   # a refusal before any hand-out is no use; after one (the cursor moved) it ends it
        was = last.get(item)
        if was and was["outcome"] == "pending" and was["who"] == ev.get("entity"):
            was["outcome"] = "failed"
        return None
    how = "copy" if kind == "secret.copied" else "exec" if data.get("env") else "fill"
    outcome = {"secret.requested": "pending", "secret.failed": "failed", "secret.copied": "ok"}.get(
        kind, "ok" if kind == "secret.filled" or data.get("code") == 0 else "exit")
    last[item] = {"ts": ev["ts"], "who": ev.get("entity"), "how": how, "outcome": outcome,
                  "where": data.get("origin") or data.get("program") or "",
                  **({"code": data["code"]} if isinstance(data.get("code"), int) else {})}
    return None


ROWS = ("secret.filled", "secret.used", "secret.saved")   # the facts with a line in the session's feed


def row(kind, data):
    """That line. "Secrets" (modules/secrets): what the session got out of the hub's vault, by name - the owner sees each
    use; or what `hub secret add` or the owner's card put in."""
    if kind == "secret.saved":
        return saved_line(data)
    item, field = str(data.get("item") or ""), str(data.get("field") or "")
    if field not in ("", "password", "username"):   # a field of the secret's own (spec d3178582 §2.7): "aws (otp)"
        item = f"{item} ({field})"
    if kind == "secret.filled":
        return i18n.t("core.views.secret.filled", item=item, origin=str(data.get("origin") or ""))
    return i18n.t("core.views.secret.used", item=item, program=str(data.get("program") or ""))


def saved_line(data):
    """The session's feed line of secret.saved: the owner's value from a card (spec d3701002), or `hub secret add` — a
    value the session put in or changed, and from which file (spec d2441132; the previous value stays for "Return")."""
    item = str(data.get("item") or "")
    if data.get("card"):
        return i18n.t("core.views.secret.card", item=item)
    source, key = str(data.get("source") or ""), str(data.get("key") or "")
    source = f"{source} ({key})" if key else source   # a file and its line: "path (KEY)"
    return i18n.t("core.views.secret.added", item=item, source=source) if "new" in (data.get("changed") or []) \
        else i18n.t("core.views.secret.changed", item=item, source=source)
