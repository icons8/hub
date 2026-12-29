"""The ChatGPT sign-in shared with the Codex of this computer: a person who has signed in to Codex already presses
"Sign in" in the hub and is signed in, with no code.

It is one sign-in, not two. The refresh token is good for one use, so of two copies one dies at the first refresh; the
hub's Codex folder gets a link in place of auth.json, to the person's own file ($CODEX_HOME or ~/.codex), and Codex writes
a refreshed sign-in through a link (every version from core/codexinstall.MIN_CODEX on; tools/codex_shared_compat.py keeps
checking it, with two processes that refresh at one moment too). Nothing else of that folder comes into the hub.

- `take` - on a press only. The person's file has to hold a ChatGPT sign-in that Codex accepts now, asked in a folder made
  for that; anything else (no file: the sign-in is in the system's keychain; an API key; several accounts in it, which an
  older Codex of the hub would drop at a refresh; no right to make a link, as Windows has it for most users) is None, and
  the sign-in goes by a code, as it always did.
- `by_code` - another account while the link is there: the code's sign-in is made in a folder of its own and put in the
  link's place when it is whole. Codex in the hub's folder would write it through the link, into the person's file.
- `leave` - "Sign out", a hub that goes: the link alone. Codex's own sign-out revokes the token, the person's with it.
- `Watch` - hubd: the person signed out of Codex, signed in to another account or added one: the link goes and the hub
  asks to sign in (codex.auth_lost). It does not move to the other account by itself.

<state>/codex-home/shared.json: {"who"} while the link stands - whose sign-in was taken (a hash); {"left": why} after the watch
took it away, until the next sign-in. A link with no such file is one somebody made by hand: it is not watched."""
import contextlib
import hashlib
import json
import os
import secrets
import shutil
import time

import platforms
from core import jwt

AUTH = "auth.json"
NOTE = "shared.json"    # beside it: that folder is this computer's, no export and no import of a hub touches it
ROOM = "sign-in-"       # a folder of one sign-in, in the hub's Codex folder
HOLD = 5   # s: what the watch saw has to stay so. Codex before 0.167 writes the file in place, for a moment it is empty
GONE, CHANGED = "core.codex.shared_gone", "core.codex.shared_changed"   # catalog keys: why the hub asks to sign in


def _hub_file(state_dir, home=None):
    from core import codexcli
    return os.path.join(home or codexcli.home_of(state_dir), AUTH)


def linked(state_dir, home=None):
    """The sign-in of that Codex folder (the hub's by default) is another folder's: a link, whether it leads anywhere or not."""
    return os.path.islink(_hub_file(state_dir, home))


def personal(state_dir):
    """The sign-in file of the person's own Codex on this computer, as Codex looks for it; None - it would be the hub's."""
    home = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
    path = os.path.abspath(os.path.join(home, AUTH))
    inside = os.path.realpath(state_dir) + os.sep
    return None if os.path.realpath(path).startswith(inside) or path.startswith(inside) else path


def _signed(path):
    """The one ChatGPT sign-in of a Codex file as its tokens; None - there is no such, or not just one."""
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        tokens = doc.get("tokens")
        mode = doc.get("auth_mode") or ("apikey" if doc.get("OPENAI_API_KEY") else "chatgpt")   # as Codex tells it
        whole = mode == "chatgpt" and not doc.get("other_sessions") and all(
            isinstance(tokens.get(k), str) and tokens[k] for k in ("id_token", "access_token", "refresh_token"))
    except (OSError, ValueError, AttributeError):
        return None
    return tokens if whole else None


def who(path):
    """Whose sign-in the file holds, as a hash: the account and the person in it. It stays through a refresh."""
    tokens = _signed(path)
    if not tokens:
        return None
    claims = (jwt.parse(tokens["id_token"]) or ({}, {}))[1]
    claims = claims if isinstance(claims, dict) else {}
    openai = claims.get("https://api.openai.com/auth")
    account = tokens.get("account_id") or (openai.get("chatgpt_account_id") if isinstance(openai, dict) else None)
    return hashlib.sha256(json.dumps([account, claims.get("sub") or claims.get("email")]).encode()).hexdigest()


def _note_file(state_dir):
    return os.path.join(os.path.dirname(_hub_file(state_dir)), NOTE)


def note(state_dir):
    try:
        with open(_note_file(state_dir), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _put_note(state_dir, data):
    path = _note_file(state_dir)
    if not data:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(path)
        return
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f)
    platforms.current.replace(path + ".tmp", path)


@contextlib.contextmanager
def _room(state_dir):
    """A Codex folder for one sign-in; it goes with whatever is left in it, one of a sign-in that was cut off too."""
    from core import codexcli
    base = codexcli._prepare(state_dir)
    for name in os.listdir(base):
        old = os.path.join(base, name)
        with contextlib.suppress(OSError):
            if name.startswith(ROOM) and os.stat(old).st_mtime < time.time() - 2 * codexcli.LOGIN_WAIT:
                shutil.rmtree(old, ignore_errors=True)
    room = os.path.join(base, ROOM + secrets.token_hex(4))
    platforms.current.makedirs_private(room)   # not mkdtemp: on Windows its access goes along with the file moved out
    try:
        yield room
    finally:
        shutil.rmtree(room, ignore_errors=True)


def there(state_dir):
    """The hash of whoever is signed in to Codex on this computer, when their sign-in can be shared; None - it cannot."""
    path = personal(state_dir)
    whose = who(path) if path else None
    writable = whose and os.access(path, os.W_OK) and os.access(os.path.dirname(os.path.realpath(path)), os.W_OK)
    return whose if writable else None   # Codex writes a refreshed sign-in there


def take(state_dir):
    """(email, plan) - the hub is signed in with the person's own sign-in now; None - by a code."""
    from core import codexcli
    if os.path.lexists(_hub_file(state_dir)) and not linked(state_dir):
        return None   # the hub has a sign-in of its own
    path, whose = personal(state_dir), there(state_dir)
    if not whose:
        return None
    with _room(state_dir) as room:
        link = os.path.join(room, AUTH)
        try:
            os.symlink(path, link)
            rpc = codexcli.Rpc(state_dir, room)
            try:
                got = codexcli.account(rpc)   # a dead sign-in is refused here (tools/codex_shared_compat.py)
            finally:
                rpc.close()
            if not got:
                return None
            _put_note(state_dir, {"who": whose})
            platforms.current.replace(link, _hub_file(state_dir))
        except (OSError, RuntimeError, NotImplementedError):
            return None
    return got


def by_code(state_dir, home, sign_in):
    """A sign-in by a code in place of the link. sign_in(folder) -> (ok, email, plan, why); until it is done, and when it
    did not work, the hub stays with the sign-in it has."""
    with _room(state_dir) as room:
        got = sign_in(room)
        if got[0]:
            platforms.current.replace(os.path.join(room, AUTH), _hub_file(state_dir, home))
            forget(state_dir, home)
    return got


def forget(state_dir, home=None):
    """The hub's folder has a sign-in of its own, or none on the owner's word: what is known of a shared one goes."""
    if _hub_file(state_dir, home) == _hub_file(state_dir):
        _put_note(state_dir, None)


def leave(state_dir, home=None):
    """Take the link away, the person's file stays as it is. -> False: that folder's sign-in is its own."""
    shared = linked(state_dir, home)
    if shared:
        os.unlink(_hub_file(state_dir, home))
    forget(state_dir, home)
    return shared


def first(state_dir):
    """The hub has never signed in to Codex, nor out of it: its own first sign-in (modules/setup/auto.py begins one at
    every start of a hub on Codex) goes on the person's choice of ChatGPT. Later only a press takes their sign-in."""
    from core import journal
    try:
        st = (journal.read_state_file(state_dir) or {}).get("state") or {}
    except FileNotFoundError:
        return True   # a hub of a minute ago
    except (OSError, ValueError, AttributeError):
        return False
    return not (st.get("codex") or {}).get("since")


def fact(state_dir, had):
    """What a codex.login fact says more when the shared sign-in came or went (had - the note before it): the processes
    that run hold the previous one, `moved` raises them again."""
    return {"renew": True} if had or note(state_dir) else {}


def moved(st, data):
    """codex.login with `renew`, in the fold: every session on Codex gets a new process as soon as it is free."""
    from core import reducer
    if data.get("renew") is True:
        for sess in st["sessions"].values():
            if reducer.engine_of(st, sess) == "codex":
                reducer._respawn(sess)


def view(state_dir):
    """For "Settings -> Accounts": {"shared": true} | {"lost": {"why"}} - the watch took the link away | {}."""
    if linked(state_dir):
        return {"shared": True}
    left = note(state_dir).get("left")
    return {"lost": {"why": left}} if isinstance(left, str) and not os.path.lexists(_hub_file(state_dir)) else {}


class Watch:
    """hubd, at every tick: a stat of the shared file, and a look into it when it changed."""

    def __init__(self, state_dir, clock):
        self.state_dir, self.clock = state_dir, clock
        self.seen, self.since = None, None   # the file as it was found right; since when it is not
        self.link = None                     # the link looked at: a sign-in made meanwhile is another one

    def look(self):
        """The catalog key of what happened to the shared sign-in, or None."""
        path = _hub_file(self.state_dir)
        if not os.path.islink(path):
            self.seen = self.since = None
            return None
        self.link = os.lstat(path).st_ino
        try:
            st = os.stat(path)
            stamp = (st.st_ino, st.st_mtime_ns, st.st_size)
        except OSError:
            stamp = None
        if stamp and stamp == self.seen:
            return None
        whose = note(self.state_dir).get("who")
        if not whose or stamp and who(path) == whose:
            self.seen, self.since = stamp, None
            return None
        self.since = self.clock() if self.since is None else self.since
        if self.clock() - self.since < HOLD:
            return None
        self.since = None
        return CHANGED if stamp else GONE

    def tick(self, st, record):
        """The link goes; the fact is first: a hub that stopped between them says it again. -> True: it went."""
        from core import i18n
        key = self.look()
        if not key:
            return False
        why = i18n.tr(i18n.state_lang(st), key)
        rows = ((st.get("codex") or {}).get("pool") or {}).get("profiles") or []   # with a pool it is one of its accounts
        row = next(({"account": p["name"]} for p in rows if p.get("hub")), {})
        record("codex.auth_lost", None, {"why": why, "channel": "core", **row})
        path = _hub_file(self.state_dir)
        with contextlib.suppress(FileNotFoundError):
            if os.path.islink(path) and os.lstat(path).st_ino == self.link:
                os.unlink(path)
                _put_note(self.state_dir, {"left": why})
        return True


def tick(hub):
    """hubd's part of the watch (core/daemon.Hub.tick)."""
    if not hasattr(hub, "codex_shared"):
        hub.codex_shared = Watch(hub.state_dir, hub.clock)
    hub.codex_shared.tick(hub.state, hub.record)
