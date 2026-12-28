"""The recording of the site demo: for each branch of the story a fresh stand (tools/sitedemo/stand.py), the recording
proxy in front of it and a headless Chrome that plays the scenes (tests/e2e/cdp.mjs steps); after the visitor's step of
a scene the stand records what the agents do. Each branch runs the whole story from the start on its own stand: the
branches are independent and the player starts each from the full snapshot of its own recording.

Everything runs with an empty HOME, its own temporary folders and no HUB_* of the machine's hub."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STAND = os.path.join(ROOT, "tools", "sitedemo", "stand.py")
CDP = os.path.join(ROOT, "tests", "e2e", "cdp.mjs")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools", "dev"))


class Stand:
    """A stand hub in its own process; `tell` sends it a command and waits for its answer."""

    def __init__(self, work, hub, env, lib=""):
        self.root = os.path.join(work, f"stand-{hub}")
        os.makedirs(self.root, exist_ok=True)
        if lib:   # the bus's library where the hub looks first (<state>/pylib): a copy, nothing is downloaded
            shutil.copytree(lib, os.path.join(self.root, "state", "pylib"), dirs_exist_ok=True)
        self.log = open(os.path.join(self.root, "log"), "w", encoding="utf-8")
        self.p = subprocess.Popen([sys.executable, "-I", STAND, self.root, hub, hub], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=self.log, text=True, env=env, cwd=ROOT)
        first = self.p.stdout.readline()
        if not first.strip().isdigit():
            self.stop()
            with open(os.path.join(self.root, "log"), encoding="utf-8") as f:
                raise SystemExit(f"the stand {hub} did not start: {first!r}\n{f.read()[-2000:]}")
        self.port = int(first)
        self.files_port = int(self.p.stdout.readline())   # its "Files"

    def tell(self, **cmd):
        self.p.stdin.write(json.dumps(cmd) + "\n")
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline() or "{}")

    def stop(self):
        try:
            self.p.stdin.close()
            self.p.wait(30)
        except (OSError, subprocess.TimeoutExpired):
            self.p.kill()
            self.p.wait(10)
        self.p.stdout.close()
        self.log.close()


def stand_env(work):
    """The environment of a stand: an empty HOME, a `claude` program that only exists (the page shows an installed hub)."""
    from readme_demo import clean_env
    home = os.path.join(work, "home")
    os.makedirs(home, exist_ok=True)
    stub = os.path.join(work, "bin", "claude")
    os.makedirs(os.path.dirname(stub), exist_ok=True)
    with open(stub, "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\necho 2.9.0\n")
    os.chmod(stub, 0o755)
    env = clean_env(dict(os.environ), home)
    env.update(HUB_CLAUDE=stub, PYTHONPATH=ROOT, LANG="en_US.UTF-8")
    return env


class Browser:
    """A headless Chrome of its own (its profile in `work`) at the size the scenes are recorded at."""

    def __init__(self, work, lang="en", size=(1280, 800), agent=None, flags=()):
        from modules.testchrome import chrome as testchrome, litter
        from readme_demo import free_port, wait_port
        self.bin = testchrome.find()
        if not self.bin or not shutil.which("node"):
            raise SystemExit(f"node and headless Chrome are needed. {testchrome.INSTALL}")
        self.cdp = free_port()
        root = ["--no-sandbox"] if testchrome.sandbox_blocked() or (hasattr(os, "geteuid") and os.geteuid() == 0) else []
        self.profile = profile = litter.profile()   # marked with our pid: killed before stop(), it does not live on
        try:
            self._start(profile, root, size, lang, agent, flags)
            wait_port(self.cdp, self.p)
        except BaseException:   # nobody has this object yet to stop it
            self.stop()
            raise

    def _start(self, profile, root, size, lang, agent, flags):
        from modules.testchrome import chrome as testchrome
        self.p = subprocess.Popen([self.bin, "--headless=new", *testchrome.NO_AUDIO, *root,
                                   f"--remote-debugging-port={self.cdp}", f"--user-data-dir={profile}",
                                   f"--window-size={size[0]},{size[1]}", f"--lang={lang}", f"--accept-lang={lang}",
                                   *([f"--user-agent={agent}"] if agent else []), *flags,
                                   "--disable-component-update", "--disable-background-networking", "--no-first-run",
                                   "--no-default-browser-check", "about:blank"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    def steps(self, base, items):
        items = [{**s, "go": base + s["go"].lstrip("/")} if "go" in s else s for s in items]
        r = subprocess.run(["node", CDP, str(self.cdp), json.dumps(items)], capture_output=True, text=True, timeout=180)
        if r.returncode:
            raise SystemExit(f"a scene step failed: {r.stdout[-1500:]}\n{r.stderr[-1500:]}")
        return json.loads(r.stdout)

    def stop(self):
        """The test Chrome's own stop: asked to close by its profile, its whole tree if it does not (modules/testchrome)."""
        from modules.testchrome import chrome as testchrome, litter
        if getattr(self, "p", None):
            testchrome.stop(self.p, profile=self.profile)
        litter.drop(self.profile)


def timelines(port, sessions):
    """The whole feed of each session as the stand has it now (the player answers any /api/timeline from these)."""
    import http.client
    out = {}
    for name in sessions:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        c.request("GET", f"/api/timeline?session={name}&since=0&epoch=", headers={"Host": f"127.0.0.1:{port}"})
        r = c.getresponse()
        body = r.read().decode("utf-8")
        c.close()
        if r.status == 200:
            out[name] = json.loads(body)
    return out


# the reads of the page's «Hubs» (modules/web/busweb.py: POST, but they change nothing): the player answers them from the
# newest scene played, as a feed — the thread of the two hubs as it stood at the end of each scene
BUS_READS = ({"op": "view"}, {"op": "people"})


def bus_reads(port):
    """What the page's «Hubs» reads now, as recorded answers of the page's own requests: the contacts, the book of
    people, each contact's history (its thread), the step of a link job it polls — [(path, body, status, answer)]."""
    from tools.sitedemo import link
    out = []
    for body in BUS_READS:
        status, got = link.ask(port, "/api/bus/act", body)
        out.append(("/api/bus/act", body, status, got))
    for c in next((got.get("contacts") or [] for _, body, _, got in out if body["op"] == "view"), []):
        body = {"op": "history", "name": c["name"]}
        out.append(("/api/bus/act", body, *link.ask(port, "/api/bus/act", body)))
    out.append(("/api/bus/job", {}, *link.ask(port, "/api/bus/job", {})))
    return out


def localized(port, langs=("ru",)):
    """index.html and the page strings in other languages, as the stand's server renders them for such a browser (the
    story itself stays as recorded)."""
    import http.client
    out = {}
    for lang in langs:
        got = {}
        for path in ("/", "/i18n.json"):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            c.request("GET", path, headers={"Host": f"127.0.0.1:{port}", "Accept-Language": lang})
            got[path] = c.getresponse().read().decode("utf-8")
            c.close()
        out[lang] = got
    return out


def both(do, hubs):
    """do(hub) for the hubs at once; the first error is the caller's."""
    import concurrent.futures
    hubs = list(hubs)
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(hubs) or 1) as pool:
        for done in [pool.submit(do, hub) for hub in hubs]:
            done.result()


class Pass:
    """One pass of the story: both hubs on fresh stands linked through a relay, a recording proxy and a browser each
    (Theo's is his phone), the prelude over the bus, then the scenes of `plan` [(scene, branch key, steps, after)]."""

    def __init__(self, work):
        from tools.sitedemo import link, proxy, scenes
        os.makedirs(work, exist_ok=True)
        self.work, self.hubs, self.got = work, (scenes.NORA, scenes.THEO), {}
        self.relay = link.Relay(work)
        self.stands, self.recs, self.servers, self.browsers, self.bases = {}, {}, {}, {}, {}
        try:
            for hub in self.hubs:
                env = stand_env(os.path.join(work, hub))
                env["SITEDEMO_BUS"] = "1"
                self.stands[hub] = Stand(os.path.join(work, hub), hub, env, lib=link.require())
            link.link(self.stands[scenes.NORA].port, self.stands[scenes.THEO].port, self.relay)
            self.after(scenes.prelude())
            for hub in self.hubs:
                self.after(scenes.comment_thread(hub))
            for hub in self.hubs:
                self.recs[hub] = proxy.Recording()
                self.servers[hub] = proxy.start(self.stands[hub].port, self.recs[hub])
                self.bases[hub] = f"http://127.0.0.1:{self.servers[hub].server_address[1]}/"
                phone = hub in scenes.AGENTS_UA
                self.browsers[hub] = Browser(os.path.join(work, hub), size=(390, 844) if phone else (1280, 800),
                                             agent=scenes.AGENTS_UA.get(hub))
        except BaseException:
            self.stop()
            raise

    def after(self, items):
        """What follows a step: events of a hub, or a wait until a hub got its next item over the bus (counted here: an
        item that came quicker than the wait began is not waited for again)."""
        for item in items:
            if item[0] == "restart":
                self.restart(item[1])
            elif item[0] == "comment":
                self.stands[item[1]].tell(comment=item[2])
            elif item[0] == "inbox":
                self.got[item[1]] = self.got.get(item[1], 0) + 1
                done = self.stands[item[1]].tell(until_inbox=self.got[item[1]])
                if done["inbox"] < self.got[item[1]]:
                    raise SystemExit(f"{item[1]} got nothing over the bus (see {self.stands[item[1]].root}/log)")
            else:
                self.stands[item[0]].tell(wait=1.5)   # the page's request reaches the core first (the mailbox)
                self.stands[item[0]].tell(record=item[1])

    def restart(self, hub):
        """The hub restarts as a hub does: its process goes, a new one comes up on the same folders (the journal holds
        everything) on a new port; the page loses its stream and connects again through the proxy."""
        from tools.sitedemo import link
        self.stands[hub].stop()
        time.sleep(2)   # the page sees the hub away for a moment
        env = stand_env(os.path.join(self.work, hub))
        env["SITEDEMO_BUS"] = "1"
        self.stands[hub] = Stand(os.path.join(self.work, hub), hub, env, lib=link.require())
        self.recs[hub].upstream = self.stands[hub].port
        self.stands[hub].tell(wait=6)   # the page's retry finds it and gets the full snapshot

    def scene(self, scene, page, key, steps, items, settle=2.5):
        from tools.sitedemo import scenes
        for rec in self.recs.values():
            rec.mark(scene, key)
        if scene == "load":   # each browser opens its own hub's page
            for hub in self.hubs:
                self.browsers[hub].steps(self.bases[hub], steps if hub == page else [
                    {"go": scenes.OPENS[hub], "look": None, "feed": None}, {"sleep": 2000}])
        elif steps:
            self.browsers[page].steps(self.bases[page], steps)
        self.after(items)
        if steps or items:   # a scene this pass has no story of: nothing to wait for
            self.settle(settle)
        for hub in self.hubs:
            self.keep(hub)

    def settle(self, seconds=2.5):
        """The hubs take in what the scene left, both at once: each stand is a process of its own."""
        both(lambda hub: self.stands[hub].tell(wait=seconds), self.hubs)
        time.sleep(0.5)

    def keep(self, hub):
        """The feeds of a hub and what its «Hubs» reads, as they stand at the end of the scene."""
        from tools.sitedemo import scenes
        self.recs[hub].add(timelines=timelines(self.stands[hub].port, scenes.sessions(hub)))
        for path, body, status, got in bus_reads(self.stands[hub].port):
            self.recs[hub].add(method="POST", path=path, body=json.dumps(body), status=status,
                               type="application/json", resp=json.dumps(got, ensure_ascii=False))

    def look(self, looks):
        """The visitor's own look: each hub's page is walked in its own browser, both at once — nothing of the story goes
        on, and a hub's recording holds the walk of its own page only (the other hub's look is there with its feeds)."""
        for scene, page, key, _, _ in looks:
            self.recs[page].mark(scene, key)
        walks = {page: steps for _, page, _, steps, _ in looks if steps}
        both(lambda hub: self.browsers[hub].steps(self.bases[hub], walks[hub]), walks)
        if walks:
            self.settle()
        for scene, page, key, _, _ in looks:
            self.keep(page)
        for scene, page, key, _, _ in looks:
            for hub in self.hubs:
                if hub != page:
                    self.recs[hub].mark(scene, key)
                    self.keep(hub)

    def run(self, plan, files=False):
        """The scenes of the plan; `files` — and "Files" of the hubs that show them (one pass records them: they do not
        depend on the story's branches)."""
        from tools.sitedemo import scenes
        looks = [one for one in plan if one[0].startswith("look-")]   # the last scenes (scenes.scenes)
        for scene, page, key, steps, items in plan[:len(plan) - len(looks)]:
            self.scene(scene, page, key, steps, items)
        self.look(looks)
        for hub in self.hubs:
            self.recs[hub].add(localized=localized(self.stands[hub].port))
            if files and hub in scenes.FILES:
                self.recs[hub].add(files=self.files(hub))
        return {hub: rec.entries for hub, rec in self.recs.items()}

    def files(self, hub):
        """A hub's "Files" as the visitor sees them: its page opened from a link of the hub page and walked in the
        browser through a recording proxy of its own, then every folder and file of its roots asked as the page asks
        them (the visitor may open any), the page in other languages."""
        from tools.sitedemo import files as walk, proxy
        stand = self.stands[hub]
        rec = proxy.Recording(walk.KEPT)
        srv = proxy.start(stand.files_port, rec)
        try:
            base = f"http://127.0.0.1:{srv.server_address[1]}/"
            self.browsers[hub].steps(base, walk.steps(hub, os.path.join(stand.root, "work")))
            walk.everything(base, rec)
        finally:
            srv.shutdown()
        return {"entries": rec.entries, "localized": localized(stand.files_port, ("en", "ru")),
                "at": round(time.time(), 3)}

    def stop(self):
        for b in self.browsers.values():
            b.stop()
        for s in self.servers.values():
            s.shutdown()
        for s in self.stands.values():
            s.stop()
        self.relay.stop()


def plans(scene_list):
    """The passes that cover every branch once: the first pass takes the first branch of every scene, each other pass
    one other branch of one scene (and the first ones elsewhere). The story's branches touch different sessions, so a
    pass per combination would only repeat what is already recorded (the player keeps the latest choice). A scene that
    `needs` a branch of an earlier one is empty in a pass without that branch, and its own branches take it. The
    visitor's own look (look-<hub>, two minutes of a walk) has steps in the first pass only: the pack keeps no other
    pass's (bundle.shared_look)."""
    ids = [s["id"] for s in scene_list]

    def plan(chosen):
        out = []
        for s in scene_list:
            need = s.get("needs")
            if need and chosen.get(need[0]) != need[1]:
                out.append((s["id"], s["page"], "", [], []))
                continue
            key = chosen.get(s["id"], s["branches"][0][0])
            out.append((s["id"], s["page"], *next(b for b in s["branches"] if b[0] == key)))
        return out
    out = [plan({})]
    for s in scene_list:
        for b in s["branches"][1:] if not s.get("needs") else s["branches"]:
            chosen = {s["id"]: b[0], **({s["needs"][0]: s["needs"][1]} if s.get("needs") else {})}
            got = plan(chosen)
            if got not in out:
                out.append(got)
    assert all(len(p) == len(ids) for p in out)
    return out[:1] + [[(s, page, key, [] if s.startswith("look-") else steps, items) for s, page, key, steps, items in p]
                      for p in out[1:]]


def one_pass(work, out, n, plan, tries=2):
    """Record pass n into `out` (recording-<hub>-<n>.json): {hub: path}. A pass that failed (a relay or a browser too
    slow on a loaded machine) is recorded once more on fresh stands."""
    for attempt in range(tries):
        where = os.path.join(work, f"pass-{n}" + (f"-again{attempt}" if attempt else ""))
        try:
            run = Pass(where)
        except (SystemExit, OSError):
            if attempt + 1 == tries:
                raise
            continue
        try:
            entries = run.run(plan, files=n == 0)
            break
        except (SystemExit, OSError):
            if attempt + 1 == tries:
                raise
        finally:
            run.stop()
    paths = {}
    for hub, got in entries.items():
        paths[hub] = os.path.join(out, f"recording-{hub}-{n}.json")
        with open(paths[hub], "w", encoding="utf-8") as f:   # work: the stand's folders, which clean.py takes out
            json.dump({"plan": [[s, k] for s, _, k, _, _ in plan], "entries": got, "work": where}, f,
                      ensure_ascii=False)
    return paths


def record(out, keep=False, jobs=None):
    """Record every pass of the story into `out`, `jobs` passes at once (SITEDEMO_JOBS, 3 by default: each pass is two
    hubs, a relay and two browsers; the first, with the walk, lasts about as long as two of the others); returns {hub: [paths in the order of the passes]}."""
    import concurrent.futures
    from tools.sitedemo import scenes
    work = tempfile.mkdtemp(prefix="site-demo-rec-")
    jobs = jobs or int(os.environ.get("SITEDEMO_JOBS") or 3)
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
            done = list(pool.map(lambda np: one_pass(work, out, *np), enumerate(plans(scenes.scenes()))))
    finally:
        if not keep:
            shutil.rmtree(work, ignore_errors=True)
    paths = {}
    for got in done:
        for hub, path in got.items():
            paths.setdefault(hub, []).append(path)
    return paths
