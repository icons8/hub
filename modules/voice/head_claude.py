"""Claude as the model of voice control (modules/voice/talk.py): one Claude Code for one conversation, kept while the
microphone is on. It has no tools, no settings, no MCP and an empty folder, and keeps no conversation on the disk. What it
answers comes a piece at a time (part), then whole (done), in the order the messages were sent.

The sign-in is the hub's sessions' own (the active account of the pool)."""
import collections
import json
import os
import subprocess
import threading

from core import modelcwd
from modules.voice import held

MODELS = ("sonnet", "opus")   # Claude Code's names: the latest of the family
TOKENS = "900"                # an answer is a few lines; an explanation asked for may take more


def command(exe, model, prompt):
    return [exe, "-p", "--model", model, "--effort", "low", "--tools", "", "--setting-sources", "", "--strict-mcp-config",
            "--no-session-persistence", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--include-partial-messages", "--system-prompt", prompt]


def _spawn(model, prompt, account):
    from core import modellist, realclaude
    if os.environ.get("HUB_NO_MODEL"):   # tests: no live model
        raise OSError("no model")
    env = {**modellist.claude_env(account), "CLAUDE_CODE_MAX_OUTPUT_TOKENS": TOKENS, "DISABLE_NON_ESSENTIAL_MODEL_CALLS": "1",
           "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
    p = subprocess.Popen(command(realclaude.find(), model, prompt), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", bufsize=1,
                         cwd=modelcwd.folder(), env=env)
    held.go_first(p)   # its answer is waited for; it counts nothing itself, so it takes nothing from the page
    return p


def why(text):
    """The reason of a failed answer, one the page has words for (web.dive.why_<code>)."""
    low = str(text or "").lower()
    if "limit" in low or "quota" in low:
        return "limit"
    return "no_login" if "401" in low or "log in" in low or "/login" in low or "authenticat" in low else "failed"


def _delta(m):
    """The piece of text a line of the stream carries, or ""."""
    ev = m.get("event") if m.get("type") == "stream_event" else None
    d = ev.get("delta") if isinstance(ev, dict) and ev.get("type") == "content_block_delta" else None
    return d.get("text") or "" if isinstance(d, dict) and d.get("type") == "text_delta" else ""


class Conversation:
    """send(text, part, done) - a message; part(piece) as the answer comes, done(answer, why) at its end: why - a code when
    there is none. An OSError from here - it could not start."""

    def __init__(self, model, prompt, account=None, spawn=None):
        self.proc = (spawn or _spawn)(model, prompt, account)
        self.waits, self.lock = collections.deque(), threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()

    def alive(self):
        return self.proc.poll() is None

    def send(self, text, part=None, done=None):
        """False - it is gone, and nobody will answer this."""
        try:
            with self.lock:
                self.waits.append((part, done))
                self.proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n")
                self.proc.stdin.flush()
            return True
        except (OSError, ValueError):
            with self.lock:
                if self.waits and self.waits[-1] == (part, done):
                    self.waits.pop()
            return False

    def _read(self):
        try:
            for raw in self.proc.stdout:
                try:
                    m = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(m, dict) or not self.waits:
                    continue
                piece = _delta(m)
                if piece and self.waits[0][0]:
                    self.waits[0][0](piece)
                if m.get("type") == "result":
                    _, done = self.waits.popleft()
                    if done:
                        done("", why(m.get("result"))) if m.get("is_error") else done(str(m.get("result") or ""), "")
        except (OSError, ValueError):
            pass
        while self.waits:   # the process is over: nobody else answers these
            _, done = self.waits.popleft()
            if done:
                done("", "failed")

    def end(self):
        try:
            self.proc.kill()
            self.proc.stdin.close()
        except (OSError, ValueError):
            pass
