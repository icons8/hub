"""The sign-in shared with the Codex of this computer (core/codexshared.py) on a Codex version, without a model (a check of
tools/codex_compat.py and of tests/test_codex_shared_real.py): the hub's Codex folder has a link in place of auth.json, to
the file of a personal one, and the refresh token in it is good for one use. A version that puts a file in place of the
link, or a process that is left with a spent token, would sign one of the two out.

The sign-in and its issuer are stand-ins; both folders are inside the run's."""
import base64
import contextlib
import json
import os
import subprocess
import sys
import threading
import time

from tools import codex_compat, codex_critic_compat


OFFLINE = {**dict.fromkeys(("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"), "http://127.0.0.1:9"),
           "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}


EMAIL = "person@example.com"


class Issuer(codex_compat.FakeApi):
    """The issuer of tokens and the model in one: a refresh token works once, an access token until the next one is
    given out. `meet` — that many refreshes wait for each other before the first is answered. The account's backend stands
    apart (codex_critic_compat.Backend): a model at its address would be asked at the workspace's own, a real one."""

    def __init__(self):
        super().__init__()
        self.lock, self.n, self.current, self.refused, self.revoked = threading.Lock(), 0, None, 0, 0
        self.meet = None
        handler = self.server.RequestHandlerClass
        model = handler.do_POST
        handler.do_POST = lambda h: self.post(h, model)
        self.root = self.url.removesuffix("/v1")
        self.issue()

    def issue(self, left=864000):
        self.n += 1
        self.current = {"id_token": _jwt({"email": EMAIL, "n": self.n, "https://api.openai.com/auth": {
                            "chatgpt_plan_type": "pro", "chatgpt_account_id": codex_critic_compat.ACCOUNT,
                            "chatgpt_user_id": "compat-user"}}),
                        "access_token": _jwt({"n": self.n, "exp": int(time.time()) + left}),
                        "refresh_token": f"compat-refresh-{self.n}"}
        return self.current

    def post(self, handler, model):
        if handler.path.endswith("/oauth/revoke"):
            self.revoked += 1
            return handler._send(200, b"{}")
        if not handler.path.endswith("/oauth/token"):
            if handler.path.rstrip("/").endswith("/responses") and \
                    handler.headers.get("authorization") != f"Bearer {self.current['access_token']}":
                handler.rfile.read(int(handler.headers.get("content-length") or 0))
                return handler._send(401, b'{"error": {"message": "token expired", "code": "token_expired"}}')
            return model(handler)
        body = json.loads(handler.rfile.read(int(handler.headers.get("content-length") or 0)))
        if self.meet:
            try:
                self.meet.wait(timeout=10)
            except threading.BrokenBarrierError:
                pass
        with self.lock:
            if body.get("refresh_token") != self.current["refresh_token"]:
                self.refused += 1
                return handler._send(401, b'{"error": {"code": "refresh_token_reused", "message": "used"}}')
            return handler._send(200, json.dumps(self.issue()).encode())


def _jwt(claims):
    def part(value):
        return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()
    return ".".join((part({"alg": "none", "typ": "JWT"}), part(claims), "x"))


def write(path, tokens):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"auth_mode": "chatgpt", "OPENAI_API_KEY": None, "last_refresh": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                   "tokens": {**tokens, "account_id": codex_critic_compat.ACCOUNT}}, f)


class Pair:
    """Two running Codexes on one sign-in: the person's own folder and the hub's, with a link in it."""

    def __init__(self, binary, run, timeout, personal=None):
        self.work, own, hub = (os.path.join(run, d) for d in ("work", "personal", "hub"))
        for folder in (self.work, own, hub):
            os.makedirs(folder)
        self.file, self.link = os.path.join(own, "auth.json"), os.path.join(hub, "auth.json")
        os.symlink(self.file, self.link)
        self.issuer, self.backend = Issuer(), codex_critic_compat.Backend()
        self.backend.server.RequestHandlerClass.do_GET = lambda handler: self.account(handler)
        write(self.file, self.issuer.current)
        # whatever is not on this computer has no way out: the sign-in is made up, nobody else is to be asked about it
        env = {**codex_compat.isolated_env(run), **OFFLINE, "CODEX_REFRESH_TOKEN_URL_OVERRIDE": self.issuer.root + "/oauth/token",
               "CODEX_REVOKE_TOKEN_URL_OVERRIDE": self.issuer.root + "/oauth/revoke"}
        flags = [x.replace("requires_openai_auth=true", "requires_openai_auth=true,request_max_retries=0,stream_max_retries=0")
                 for x in codex_critic_compat.flags(self.issuer.root, self.backend.url)]
        self.apps, self.found = {}, []
        for name, home, program in (("personal", own, personal or binary), ("hub's", hub, binary)):
            self.apps[name] = codex_compat._App(program, home, env, flags, self.work, timeout), None
        self.again = lambda: codex_compat._App(binary, hub, env, flags, self.work, timeout)   # the hub's, started anew

    def account(self, handler):
        """The account's backend lets in with the access given out last, as the real one answers 401 to a revoked one."""
        if handler.headers.get("authorization") != f"Bearer {self.issuer.current['access_token']}":
            return handler._send(401, b'{"error": {"message": "token revoked", "code": "token_revoked"}}')
        return self.backend.get(handler)

    def start(self):
        for name, (app, _) in list(self.apps.items()):
            got = app.call("thread/start", {"cwd": self.work, "approvalPolicy": "never", "sandbox": "read-only",
                                            "model": "fake-model"})
            if "error" in got:
                raise RuntimeError(f"thread/start: {got['error'].get('message')}")
            self.apps[name] = app, got["result"]["thread"]["id"]
            self.turn(name, "at the start")

    def turn(self, name, when):
        app, thread = self.apps[name]
        try:
            app.turn(thread, when)
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            raise RuntimeError(f"{when}, the {name} one gave no answer — {e}") from e

    def refresh(self, name):
        """Codex is asked to renew the sign-in now; what came of it is seen at the issuer and in the file."""
        with contextlib.suppress(RuntimeError, subprocess.TimeoutExpired):
            self.apps[name][0].call("account/read", {"refreshToken": True})

    def refresh_both(self):
        self.issuer.meet = threading.Barrier(2)
        both = [threading.Thread(target=self.refresh, args=(name,)) for name in self.apps]
        for t in both:
            t.start()
        for t in both:
            t.join()
        self.issuer.meet = None

    def kept(self, when):
        if not os.path.islink(self.link):
            self.found.append(f"{when}, a file stands in place of the link")
        with open(self.file, encoding="utf-8") as f:
            if json.load(f)["tokens"]["refresh_token"] != self.issuer.current["refresh_token"]:
                self.found.append(f"{when}, the shared file has a spent token")

    def close(self):
        for app, _ in self.apps.values():
            app.close()
        self.issuer.stop()
        self.backend.stop()


def _one_after_another(pair):
    for first, second in (("hub's", "personal"), ("personal", "hub's")):
        before, when = pair.issuer.n, f"after the {first} one refreshed"
        pair.refresh(first)
        if pair.issuer.n == before:
            pair.found.append(f"{when}: nothing was refreshed")
        pair.kept(when)
        pair.turn(second, when)
        pair.turn(first, when)


def _at_once(pair):
    before, was, when = pair.issuer.n, pair.issuer.refused, "after both refreshed at once"
    pair.refresh_both()
    given, refused = pair.issuer.n - before, pair.issuer.refused - was
    if (given, refused) != (1, 1):
        pair.found.append(f"{when}: {given} given out, {refused} refused — they did not meet")
    pair.kept(when)
    for name in pair.apps:
        pair.turn(name, when)
        pair.turn(name, when + ", a second turn")
    pair.kept("at the end")


def _dead(pair):
    """What the core asks before it takes a sign-in (codexcli.account): a live one is named; one whose token is spent is
    refused, whether its access has run out or only the issuer knows."""
    from core import codexcli

    def named():
        app = pair.again()
        try:
            got = app.call("account/read", {})
        finally:
            app.close()
        return ((got.get("result") or {}).get("account") or {}).get("email"), (got.get("error") or {}).get("message")
    if named() != (EMAIL, None):
        pair.found.append(f"a live sign-in is not taken: {named()}")
    for what, left in (("with its access still in time", 864000), ("with its access run out", -60)):
        spent = pair.issuer.issue(left)
        pair.issuer.issue()
        write(pair.file, spent)
        who, error = named()   # refused, or nobody is signed in with it
        if who or error and not codexcli.dead_token(error):
            pair.found.append(f"a dead sign-in {what} is not refused: {who or error}")


def problems(binary, run, timeout=60, personal=None):
    """[] — either process refreshes and the other goes on, both refresh at one moment and both go on, the link stays, a dead
    sign-in is told. personal — the person's own codex when it is another version than the hub's."""
    try:
        pair = Pair(binary, run, timeout, personal)
    except OSError as e:   # Windows without the right to make links: the core takes the sign-in by a code there
        return [f"{codex_compat.NOTE}shared sign-in: no link to a file can be made here — {type(e).__name__}"]
    try:
        pair.start()
        _one_after_another(pair)
        _at_once(pair)
        _dead(pair)
    except RuntimeError as e:   # what comes after stands on it
        pair.found.append(str(e))
    finally:
        pair.close()
    return [f"shared sign-in: {x}" for x in pair.found]


if __name__ == "__main__":
    sys.exit("a part of tools/codex_compat.py")
