#!/usr/bin/env python3
"""A fake `codex app-server` for the sign-in alone (core/codexshared.py): what is in $CODEX_HOME/auth.json is who is signed
in, and a file is written the way Codex writes it: through a link, a new file in the place of the one the link leads to. A
refresh token "dead" is refused with Codex's words. account/login/start signs in as new@example.com ($FAKE_NO_CODE - nobody
enters the code). account/read {refreshToken: true} renews ($FAKE_NO_RENEWAL - in vain). $FAKE_CODEX_CALLS - a file of the requests: {"method", "home", "linked"}."""
import base64
import json
import os
import sys
import time

HOME = os.environ.get("CODEX_HOME") or ""
AUTH = os.path.join(HOME, "auth.json")


def b64(value):
    return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()


def sign_in(email, account="acc-1", refresh="rt-1", **more):
    """The text of a Codex sign-in file: every value of it is made up."""
    claims = {"email": email, "sub": "user-" + email, "https://api.openai.com/auth": {"chatgpt_account_id": account}}
    return {"auth_mode": "chatgpt", "OPENAI_API_KEY": None, "last_refresh": "2026-01-01T00:00:00Z",
            "tokens": {"id_token": ".".join((b64({"alg": "none"}), b64(claims), b64("x"))), "access_token": "at-" + refresh,
                       "refresh_token": refresh, "account_id": account}, **more}


def write(doc):
    path = os.path.realpath(AUTH)
    with open(path + ".new", "w", encoding="utf-8") as f:
        json.dump(doc, f)
    os.replace(path + ".new", path)


def account():
    try:
        with open(AUTH, encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        return {"account": None}
    tokens = doc.get("tokens") or {}
    if tokens.get("refresh_token") == "dead":
        raise RuntimeError("Your access token could not be refreshed because your refresh token was already used. Please log out and sign in again.")
    body = tokens["id_token"].split(".")[1]
    return {"account": {"type": "chatgpt", "planType": "pro",
                        "email": json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))["email"]}}


def out(msg):
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def answer(method, params):
    if method == "account/read":
        if params.get("refreshToken") and not os.environ.get("FAKE_NO_RENEWAL"):
            with open(AUTH, encoding="utf-8") as f:
                doc = json.load(f)
            doc["tokens"]["refresh_token"] += "+"
            write(doc)
        return account()
    if method == "account/logout":
        if os.path.lexists(AUTH):
            os.remove(AUTH)
    if method == "account/login/start":
        return {"type": "chatgptDeviceCode", "loginId": "l1", "userCode": "ABCD-1234", "verificationUrl": "https://auth.example.com/device"}
    return {}


def main():
    for line in sys.stdin:
        msg = json.loads(line)
        method, rid = msg.get("method"), msg.get("id")
        if rid is None:
            continue
        if os.environ.get("FAKE_CODEX_CALLS"):
            with open(os.environ["FAKE_CODEX_CALLS"], "a", encoding="utf-8") as f:
                f.write(json.dumps({"method": method, "home": HOME, "linked": os.path.islink(AUTH)}) + "\n")
        try:
            out({"id": rid, "result": answer(method, msg.get("params") or {})})
        except RuntimeError as e:
            out({"id": rid, "error": {"code": -32603, "message": str(e)}})
        if method == "account/login/start" and not os.environ.get("FAKE_NO_CODE"):
            time.sleep(0.2)
            write(sign_in("new@example.com", "acc-9", "rt-9"))
            out({"method": "account/login/completed", "params": {"success": True, "loginId": "l1"}})


if __name__ == "__main__":
    main()
