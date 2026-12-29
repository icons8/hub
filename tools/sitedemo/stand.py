"""A stand hub of the site demo: one process — the core (core.daemon.Hub over a host whose sessions are only names), its
page server, its "Files" (modules/files) and, when a relay is named, its bus transport. It prints the page's port and
the port of "Files", one a line, then reads commands from stdin, one JSON per line, until stdin closes:

    {"record": [[kind, session, data], …]}   events into the core (the story of a scene; recorded as the owner's hub would)
    {"comment": {root, path, quote, session, text}}   the owner's comment on a file in "Files"
    {"wait": seconds}                         let the core and the transport work that long

Its folders, HOME and settings are the ones it is started with (record.py gives it an empty temporary root), so nothing
of the machine's hub reaches it.

    python3 tools/sitedemo/stand.py <root> <label> <hub>"""
import json
import os
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class Host:
    """Every host call answers; the processes are only names (the demo's sessions never run a model)."""

    def __init__(self):
        self.calls = []

    def alive(self, name):
        return True

    def liaison_settings(self):
        return "liaison-settings.json"

    def __getattr__(self, do):
        def call(name, **kw):
            self.calls.append((do, name, kw))
            return {"spawn": "spawned", "type": "sent"}.get(do, "ok")
        return call


def folders(root):
    state, config = os.path.join(root, "state"), os.path.join(root, "config")
    os.makedirs(state, exist_ok=True)
    os.makedirs(config, exist_ok=True)
    os.environ.update(HUB_STATE_DIR=state, HUB_CONFIG_DIR=config, HUB_CONTACTS=os.path.join(config, "contacts.json"),
                      HUB_CONFIG=os.path.join(config, "hub.json"))
    return state, config


def keys_in_files():
    """A stand is a throwaway hub: on macOS its vault's key is a file in its own settings folder, as on Linux, never an
    item of the person's Keychain (with the stand's empty HOME macOS finds no Keychain at all and may ask the person about
    it). Replaced in this process, which is the stand's alone: platforms.posix.secret_key calls /usr/bin/security by its
    full path, so nothing outside the process could stand in for it (tests/__init__.py does the same for the tests)."""
    import platforms
    if sys.platform != "darwin":
        return
    key, drop, path = (platforms.current.secret_key, platforms.current.drop_secret_key, platforms.current.secret_key_file)
    platforms.current.secret_key = lambda account, folder, create=False, platform=None, run=None, value=None: \
        key(account, folder, create, "linux", run, value)
    platforms.current.drop_secret_key = lambda account, folder, platform=None, run=None: drop(account, folder, "linux", run)
    platforms.current.secret_key_file = lambda folder, platform=None: path(folder, "linux")


def settings(config, hub, work):
    """hub.json of the stand: the hub's title and the page as a fresh install shows it (no plugins of the machine); the
    agents' folders are the roots of "Files"."""
    path = os.path.join(config, "hub.json")
    if not os.path.exists(path):
        from tools.sitedemo import scenes
        cfg = scenes.config(hub)
        if hub in scenes.FILES:
            cfg["files"] = {"roots": {os.path.basename(cwd): os.path.join(work, os.path.basename(cwd))
                                      for _, _, cwd in scenes.AGENTS[hub]}}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=1, ensure_ascii=False)


def projects(root, hub):
    """The agents' folders of the story (/work/<name>) as real folders of the stand (<root>/work/<name>): "Files" opens
    them, the page names them; the invented files of tools/sitedemo/files/<hub> in them. The recording names them
    /work/<name> again (clean.text)."""
    import shutil
    from tools.sitedemo import scenes
    work = os.path.join(root, "work")
    for _, _, cwd in scenes.AGENTS[hub]:
        os.makedirs(os.path.join(work, os.path.basename(cwd)), exist_ok=True)
    kept = os.path.join(ROOT, "tools", "sitedemo", "files", hub)
    if os.path.isdir(kept):
        shutil.copytree(kept, work, dirs_exist_ok=True)
    return work


def on_disk(value, work):
    """An event's value with the story's folders (/work/…) at their place on the stand: a value that is a path, and a
    path inside an agent's words (a link the page resolves)."""
    if isinstance(value, str):
        import re
        return re.sub(r"(?<![\w./-])" + re.escape(STORY), lambda m: work + "/", value)
    if isinstance(value, list):
        return [on_disk(v, work) for v in value]
    if isinstance(value, dict):
        return {k: on_disk(v, work) for k, v in value.items()}
    return value


STORY = "/work/"   # the story's folders (scenes.AGENTS)


def files_server(state):
    """The "Files" of the stand, as the hub runs it (modules/files/server.py), with the roots of hub.json only: a
    request from this machine would also get its disks, and the demo shows the story's folders, nothing of the
    machine. No file manager to show a file in (a desktop of the machine)."""
    from modules.files.server import Files

    class StoryFiles(Files):
        def roots(self, local=False):
            return super().roots(False)

    files = StoryFiles(state_dir=state)
    files.desktop = None
    return files


class Stand:
    def __init__(self, root, label, hub):
        sys.path.insert(0, ROOT)
        keys_in_files()
        from core.daemon import Hub
        from modules.web.server import Web
        from tools.sitedemo import scenes
        self.state, self.config = folders(root)
        self.work = projects(root, hub)
        settings(self.config, hub, self.work)
        os.environ.pop("HUB_NO_SYSTEM_AGENTS", None)   # the liaison is a system agent: the bus needs it
        self.lock = threading.Lock()   # the core is one: the page's requests come through the mailbox, the story here
        journal = os.path.join(self.state, "journal.jsonl")
        fresh = not (os.path.exists(journal) and os.path.getsize(journal))   # a restart keeps its story (the journal)
        self.hub = Hub(self.state, Host())
        if fresh:
            self.record(scenes.seed(hub, label))
            self.phone(scenes.PHONE.get(hub))
            self.catalog(scenes.CATALOG.get(hub))
        self.transport = self.bus_transport() if os.environ.get("SITEDEMO_BUS") else None
        self.web = Web(self.state)
        self.web.bus.config_dir = self.config
        self.web.bus.idle = lambda: time.sleep(0.2)
        self.server = self.web.serve(port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.files = files_server(self.state)
        self.files_server = self.files.serve(port=0)
        threading.Thread(target=self.files_server.serve_forever, daemon=True).start()
        threading.Thread(target=self.web.tail.run, args=(self.web.stop,), daemon=True).start()

    def next_message(self, session):
        """The id of the oldest message to `session` its turn has not taken yet (a real session's hook names it in its
        turn; the story only says "the next one")."""
        waiting = [m for m in (self.hub.state.get("messages") or {}).values()
                   if m.get("session") == session and m.get("state") not in ("delivered", "failed")]
        waiting.sort(key=lambda m: int(str(m.get("id", "m0"))[1:] or 0))
        return waiting[0]["id"] if waiting else None

    def newest(self, kind):
        """What only the core knows by the time the story needs it: the newest message to the liaison ("msg"), the newest
        item that came over the bus ("inbox") and its thread ("thread")."""
        st = self.hub.state
        if kind == "msg":
            got = [m for m in (st.get("messages") or {}).values() if m.get("session") == "liaison"]
            got.sort(key=lambda m: int(str(m.get("id", "m0"))[1:] or 0))
            return got[-1]["id"] if got else None
        inbox = (st.get("bus") or {}).get("inbox") or {}
        if not inbox:
            return None
        bid = max(inbox, key=lambda b: int(b[1:] or 0))
        return bid if kind == "inbox" else inbox[bid].get("thread")

    def resolved(self, session, data):
        """The story's placeholders filled in: "@next" (the marker of a turn), "@msg", "@inbox", "@thread"."""
        out = dict(data)
        for k, v in data.items():
            if v == "@next":
                out[k] = self.next_message(session)
            elif isinstance(v, str) and v in ("@msg", "@inbox", "@thread"):
                out[k] = self.newest(v[1:])
        return {k: v for k, v in out.items() if v is not None}

    def record(self, events):
        with self.lock:
            for kind, session, data in events:
                self.hub.record(kind, session, on_disk(self.resolved(session, data), self.work))

    def comment(self, body):
        """The owner's comment on a file in "Files" (as its page sends it): a thread there and a message to the session;
        the core takes the message at the next step."""
        code, got = self.files.comment(body)
        if code != 202:
            raise RuntimeError(f"the comment was not taken: {code} {got}")

    def phone(self, spec):
        """A phone paired with this hub through a hub-connect server, as the pairing leaves it: the device in
        connect.json (the settings folder) and the page's line to the server "online" (connect-status-page.json, what
        the page process's link writes). The stand runs no link: nothing goes to the server. A hub with no phone gets
        the invented server too, as its owner sets one (`hub remote connect server`): a company build's own address (its
        embed) is not for the public demo."""
        from tools.sitedemo import scenes
        if not spec:
            with open(os.path.join(self.config, "connect.json"), "w", encoding="utf-8") as f:
                json.dump({"server": scenes.CONNECT}, f)
            os.chmod(os.path.join(self.config, "connect.json"), 0o600)
            return
        now = time.time()
        dev = spec["device"]
        with open(os.path.join(self.config, "connect.json"), "w", encoding="utf-8") as f:
            json.dump({"enabled": True, "server": spec["server"], "devices": {dev["id"]: {
                "name": dev["name"], "model": dev["model"], "os": dev["os"], "paired": now - 3 * 86400,
                "last": now - 120}}}, f)
        os.chmod(os.path.join(self.config, "connect.json"), 0o600)
        with open(os.path.join(self.state, "connect-status-page.json"), "w", encoding="utf-8") as f:
            json.dump({"online": True, "since": now - 3600}, f)

    def catalog(self, folder):
        """A catalog of plugins connected as the owner connects one (`hub marketplace add <folder>`): the invented
        catalog of tools/sitedemo copied into a git repository of the stand, read from there — no network."""
        if not folder:
            return
        import shutil
        import subprocess
        from core import marketplaces
        repo = os.path.join(os.path.dirname(self.state), "catalog")
        shutil.copytree(os.path.join(ROOT, "tools", "sitedemo", folder), repo, dirs_exist_ok=True)
        git = {**os.environ, "GIT_AUTHOR_NAME": "demo", "GIT_AUTHOR_EMAIL": "demo@example.com",
               "GIT_COMMITTER_NAME": "demo", "GIT_COMMITTER_EMAIL": "demo@example.com"}
        for cmd in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "catalog"]):
            subprocess.run(["git", *cmd], cwd=repo, env=git, check=True, capture_output=True)
        marketplaces.add(self.state, os.environ["HUB_CONFIG"], repo)

    def bus_transport(self):
        """The relay transport of this hub (modules/bus_relay), as the hub runs it: what the core seals goes to the relay,
        what the relay holds for this hub comes in (tests/bus_stand.py does the same)."""
        from modules.bus_relay.run import Transport

        def put(kind, data):
            with self.lock:
                self.hub.record(kind, None, data, src="bus-relay")
        t = Transport(self.state, self.config, put=put, log=lambda text: None)
        t.stop.wait = lambda s: None
        return t

    def step(self):
        from core import busd
        with self.lock:
            self.hub.ingest()
            self.hub.__dict__.pop("bus_link_tried", None)
            busd.tick(self.hub)
            busd.write_view(self.hub)
        if self.transport:
            v = self.transport.view()
            if v is not None:
                self.transport.job_tries.clear()
                self.transport.hand(v)
                self.transport.take(v, wait=0)

    def inbox_count(self):
        return len(((self.hub.state.get("bus") or {}).get("inbox")) or {})

    def command(self, line):
        cmd = json.loads(line)
        if "comment" in cmd:
            self.comment(cmd["comment"])
        if "record" in cmd:
            self.record(cmd["record"])
        if "wait" in cmd:
            end = time.time() + float(cmd["wait"])
            while time.time() < end:
                self.step()
                time.sleep(0.2)
        if "until_inbox" in cmd:   # until the bus brought that many items (the relay takes seconds, more on a busy machine)
            end = time.time() + float(cmd.get("ms", 120000)) / 1000
            while self.inbox_count() < int(cmd["until_inbox"]) and time.time() < end:
                self.step()
                time.sleep(0.2)
        print(json.dumps({"done": True, "inbox": self.inbox_count()}), flush=True)

    def run(self):
        print(self.server.server_address[1], flush=True)
        print(self.files_server.server_address[1], flush=True)
        stop = threading.Event()
        queue = []

        def read():
            for line in sys.stdin:
                if line.strip():
                    queue.append(line)
            stop.set()
        threading.Thread(target=read, daemon=True).start()
        while not stop.is_set() or queue:
            try:
                while queue:
                    self.command(queue.pop(0))
                self.step()
            except Exception as e:  # noqa: BLE001 — the stand keeps going; the recording shows what the page saw
                print(f"stand: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            stop.wait(0.3)
        self.web.stop.set()
        self.server.shutdown()
        self.files_server.shutdown()


if __name__ == "__main__":
    Stand(sys.argv[1], sys.argv[2], sys.argv[3]).run()
