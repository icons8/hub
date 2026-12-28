"""Claude decides what a phrase of voice control asks for (modules/voice/decide.py): a Claude Code kept warm while the
microphone is on, one request a phrase. It has no tools, no settings, no MCP and an empty folder, keeps no conversation on
the disk, and forgets each phrase right after its answer (/clear), so the next one knows nothing of it.

Two processes: a phrase said while the model still answers the one before it goes to the other. An answer nobody waits for any
more is dropped when it comes. The sign-in is the hub's sessions' own (the active account of the pool)."""
import collections
import json
import os
import subprocess
import tempfile
import threading
import time

MODELS = ("sonnet", "opus")   # Claude Code's names: the latest of the family
WARM, MOST = 2, 3        # processes kept, processes at once
STUCK = 20               # s one answer may take: a process that hangs is ended, and the next phrase gets another
GONE = 60                # s without a word from the page: it is closed, and nobody has said so
TOKENS = "300"


def command(exe, model, prompt):
    return [exe, "-p", "--model", model, "--effort", "low", "--tools", "", "--setting-sources", "", "--strict-mcp-config",
            "--no-session-persistence", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--system-prompt", prompt]


def _spawn(model, prompt, account):
    import platforms
    from core import modellist, realclaude
    if os.environ.get("HUB_NO_MODEL"):   # tests: no live model
        raise OSError("no model")
    env = {**modellist.claude_env(account), "CLAUDE_CODE_MAX_OUTPUT_TOKENS": TOKENS, "DISABLE_NON_ESSENTIAL_MODEL_CALLS": "1",
           "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
    return subprocess.Popen(command(realclaude.find(), model, prompt), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", bufsize=1,
                            cwd=tempfile.gettempdir(), env=env, **platforms.current.background())


def why(text):
    """The reason of a failed answer, one the page has words for (web.dive.why_<code>)."""
    low = str(text or "").lower()
    if "limit" in low or "quota" in low:
        return "limit"
    return "no_login" if "401" in low or "log in" in low or "/login" in low or "authenticat" in low else "failed"


class _Process:
    """One Claude Code; every line sent to it brings one result, in the order they were sent."""

    def __init__(self, proc, done):
        self.proc, self.done, self.waits, self.lock, self.since = proc, done, collections.deque(), threading.Lock(), 0
        threading.Thread(target=self._read, daemon=True).start()

    def alive(self):
        return self.proc.poll() is None

    def busy(self):
        return any(no is not None for no in list(self.waits))

    def ask(self, no, body):
        """False — it is gone. The conversation is cleared right after the answer."""
        try:
            self.since = time.monotonic()
            with self.lock:
                for n, text in ((no, body), (None, "/clear")):
                    self.waits.append(n)
                    self.proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n")
                self.proc.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    def _read(self):
        try:
            for raw in self.proc.stdout:
                try:
                    m = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(m, dict) or m.get("type") != "result" or not self.waits:
                    continue
                no, said = self.waits.popleft(), m.get("result")
                if no is not None:
                    self.done(no, "", why(said)) if m.get("is_error") else self.done(no, said, "")
        except (OSError, ValueError):
            pass
        for no in list(self.waits):   # the process is over: nobody else answers these
            if no is not None:
                self.done(no, "", "failed")
        self.waits.clear()

    def leave(self):
        """Ends when what it was asked is answered, or not at all in a while."""
        for _ in range(100):
            if not self.busy():
                break
            time.sleep(0.2)
        self.end()

    def end(self):
        try:
            self.proc.kill()
            self.proc.stdin.close()
        except (OSError, ValueError):
            pass


class Head:
    """done(no, line, why) — the answer about phrase no, from a thread of its own; why — a code, when there is none.
    account() — the sign-in to start with, asked at each phrase: the pool may have gone over to another one meanwhile."""

    def __init__(self, model, prompt, done, account=None, spawn=None):
        self._account = account or (lambda: None)
        self._with, self.seen = self._account(), time.monotonic()
        self._new = spawn or (lambda: _spawn(model, prompt, self._with))
        self._done, self._dropped, self._all, self._over = done, set(), [], False
        self._lock = threading.Lock()
        threading.Thread(target=self._warm, daemon=True).start()
        threading.Thread(target=self._watch, daemon=True).start()

    @property
    def over(self):
        return self._over

    def touch(self):
        """The page is there."""
        self.seen = time.monotonic()

    def _watch(self):
        while not self._over:
            time.sleep(1)
            now = time.monotonic()
            if now - self.seen > GONE:
                self.end()
            for p in list(self._all):
                if p.busy() and now - p.since > STUCK:
                    p.end()   # its phrase is told of as failed

    def _renewed(self):
        """The processes of the sign-in of before go, those at work after their answer."""
        now = self._account()
        if now == self._with:
            return
        with self._lock:
            self._with, old, self._all = now, self._all, []
        for p in old:
            p.end() if not p.busy() else threading.Thread(target=p.leave, daemon=True).start()
        threading.Thread(target=self._warm, daemon=True).start()

    def _warm(self):
        """The first request of a process takes longer than the next ones: it is asked about nothing, before the person has
        spoken."""
        for _ in range(WARM):
            p = self._add()
            if p:
                p.ask(0, json.dumps({"text": ""}))

    def _add(self):
        try:
            p = _Process(self._new(), self._answer)
        except OSError:
            return None
        with self._lock:
            if self._over:
                p.end()
                return None
            self._all.append(p)
        return p

    def _answer(self, no, said, code):
        with self._lock:
            if self._over or no == 0 or no in self._dropped:
                self._dropped.discard(no)
                return
        self._done(no, said, code)

    def ask(self, no, body):
        self._renewed()
        with self._lock:
            self._all = [p for p in self._all if p.alive()]
            free = next((p for p in self._all if not p.busy()), None)
            few = len(self._all) < MOST
            least = min(self._all, key=lambda p: len(p.waits), default=None)
        p = free or (self._add() if few else None) or least
        if not p or not p.ask(no, body):
            self._answer(no, "", "failed")

    def drop(self, no):
        with self._lock:
            self._dropped.add(no)

    def end(self):
        with self._lock:
            self._over, gone, self._all = True, self._all, []
        for p in gone:
            p.end()
