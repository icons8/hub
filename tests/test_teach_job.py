"""The offers of a direction and of a specialist on a core (core/teachjob.py: the look at the folder) and the press on the
page (modules/web/teachweb.py): the same session, the folder's name, a backlog on the disk."""
import tests  # noqa: F401 - keep the machine's settings out
import json
import os
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import platforms
from core import reducer, teach, teachjob, views
from core.daemon import Hub
from modules.directions import direction
from modules.web import teachweb
from modules.web.server import Web
from tests.test_hubbus_s1 import FakeHost

OWNER = {"channel": "web", "owner": True}
DAY = 86400


def repo(path, commit=True):
    os.makedirs(path)
    git = lambda *a: subprocess.run(["git", "-C", path, "-c", "user.name=x", "-c", "user.email=x@example.com", *a], check=True,   # noqa: E731
                                    capture_output=True)
    git("init", "-q")
    if commit:
        git("commit", "-q", "--allow-empty", "-m", "first")
    return path


class Page:
    """The page's server as far as a press goes: its facts are the core's at once."""
    said, t = Web.said, Web.t
    put_decided, queued = Web.put_decided, Web.queued

    def __init__(self, hub):
        self.hub, self.away = hub, False
        self.tail = SimpleNamespace(reader=SimpleNamespace(state=None))
        self.kept = []

    def lang_now(self):
        return "en"

    def decide(self, type, entity, data, wait=None):
        if self.away:
            self.kept.append((type, entity, data))
            return None, None, None
        ev = self.hub.record(type, entity, {**data, **OWNER})
        with open(os.path.join(self.hub.state_dir, "journal.jsonl"), encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.startswith("{")]
        no = [e["data"] for e in rows if e["type"] == "core.rejected" and e["data"].get("of") == ev["seq"]]
        from core import forms
        return ev["seq"], forms.Why(no[0]["reason"], no[0].get("code")) if no else None, None

    def post(self, **body):
        self.tail.reader.state = self.hub.state
        out = teachweb.act(self, body)
        teachjob.tick(self.hub)
        return out


class Live(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="teach-"))
        self.addCleanup(platforms.current.rmtree, self.dir)
        env = {**os.environ, "HUB_DIRECTIONS": os.path.join(self.dir, "directions"), "HUB_CONFIG_DIR": os.path.join(self.dir, "config"),
               "HUB_STATE_DIR": os.path.join(self.dir, "state")}
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.host, self.now = FakeHost(), 1_790_000_000.0
        self.hub = Hub(os.path.join(self.dir, "state"), self.host)
        self.hub.clock = lambda: self.now
        self.rec("core.started", None, pid=1, i18n=1, first_run=1, teach_on=1)
        self.rec("catalog.loaded", None, tools={"directions": {"kind": "plugin", "risk": [], "path": "/p"}})
        self.rec("session.requested", "hub", session_id="s-hub", cwd=os.path.join(self.dir, "home"), kind="hub", channel="core")
        self.rec("session.started", "hub", session_id="s-hub", source="startup")
        self.page = Page(self.hub)
        self.shop = repo(os.path.join(self.dir, "work", "shop-site"))

    @property
    def st(self):
        return self.hub.state

    def rec(self, type, entity=None, **data):
        self.now += 1
        return self.hub.record(type, entity, data)["seq"]

    def turn(self, name, text, mid):
        if not self.st["sessions"][name].get("ever_started"):
            self.rec("session.started", name, session_id=f"s-{name}", source="startup")
            self.rec("session.info", name, model="x")
        self.rec("turn.started", name, marker=mid)
        self.said = self.rec("session.said", name, text=text)
        seq = self.rec("turn.result", name, text=text)
        self.rec("turn.stopped", name)
        return seq

    def matter(self, name, cwd=None):
        self.rec("session.requested", name, session_id=f"s-{name}", cwd=cwd or self.shop, icon="x", task="Make the catalog page", deliver=True,
                 in_feed=True, words=True, **OWNER)
        mid = next(m["id"] for m in self.st["messages"].values() if m["session"] == name and m["state"] in ("queued", "typing"))
        return self.turn(name, "The catalog is ready", mid)

    def back(self, cwd=None, names=("catalog", "delivery")):
        self.matter(names[0], cwd)
        self.now += DAY
        return self.matter(names[1], cwd)

    def tick(self):
        teachjob.tick(self.hub)
        return teach.record(self.st).get("offer")

    def offer(self):
        return teach.record(self.st).get("offer")

    def boards(self):
        return sorted(os.listdir(direction.root())) if os.path.isdir(direction.root()) else []


class Look(Live):
    def test_a_project_folder_gets_its_offer(self):
        at = self.back()
        offer = self.tick()
        self.assertEqual((offer["kind"], offer["session"], offer["folder"], offer["at"]), ("direction", "delivery", self.shop, at))
        self.assertEqual(self.tick()["id"], offer["id"])   # once

    def test_a_folder_that_is_no_project_gets_none_and_is_looked_at_once(self):
        plain, empty = os.path.join(self.dir, "work", "photos"), repo(os.path.join(self.dir, "work", "empty"), commit=False)
        os.makedirs(plain)
        for n, cwd in enumerate((plain, empty, os.path.join(self.dir, "work", "gone"))):
            self.back(cwd, (f"a{n}", f"b{n}"))
            with mock.patch.object(teachjob, "fit", wraps=teachjob.fit) as fit:
                self.assertIsNone(self.tick())
                self.assertIsNone(self.tick())
            self.assertEqual(fit.call_count, 1, cwd)
            self.now += DAY

    def test_the_hubs_own_folder_and_a_home_kept_in_git_are_no_project(self):
        state, home = self.hub.state_dir, repo(os.path.join(self.dir, "person"))
        self.assertFalse(teachjob.fit(repo(os.path.join(state, "sandbox", "x")), state, None))
        self.assertTrue(teachjob.fit(self.shop, state, None))
        with mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}):
            os.makedirs(os.path.join(home, "notes"))
            self.assertFalse(teachjob.fit(os.path.join(home, "notes"), state, None))

    def test_a_day_later_it_is_over(self):
        self.back()
        self.tick()
        self.now += DAY
        self.assertIsNone(self.tick())


class Press(Live):
    def setUp(self):
        super().setUp()
        self.back()
        self.id = self.tick()["id"]

    def mine(self, name):
        return [m for m in self.st["messages"].values() if m["session"] == name and "hub direction decide" in str(m["text"])]

    def test_yes_the_same_session_under_the_folders_name_leads_it(self):
        sid = self.st["sessions"]["delivery"]["session_id"]
        self.assertEqual(self.page.post(id=self.id, action="yes"), (202, {"ok": True}))
        sess = self.st["sessions"]["shop-site"]
        self.assertEqual((sess["session_id"], sess["backlog"], sess["tools"]), (sid, "shop-site", ["directions"]))
        self.assertEqual(self.boards(), ["shop-site"])
        self.assertEqual(direction.load_meta(direction.home("shop-site"))["repo"], self.shop)
        self.assertEqual(len(self.mine("shop-site")), 1)
        self.assertEqual(teach.view(self.st)["teach"]["state"], "made")
        self.assertEqual(self.page.post(id=self.id, action="yes")[0], 409)   # another device: nothing is made twice
        self.assertEqual(self.boards(), ["shop-site"])

    def test_what_it_writes_down_is_said_in_its_own_chat(self):
        self.page.post(id=self.id, action="yes")
        name = "shop-site"
        self.rec("session.started", name, session_id="s-delivery", source="resume")
        self.rec("session.info", name, model="x")
        self.turn(name, "Wrote down 2 decisions and 1 matter", self.mine(name)[0]["id"])
        reader = views.Reader()
        with open(os.path.join(self.hub.state_dir, "journal.jsonl"), encoding="utf-8") as f:
            for line in f:
                if line.startswith("{"):
                    reader.feed(json.loads(line))
        lines = reader.snapshot()["timelines"]
        has = lambda who: any("Wrote down" in str(i.get("text")) for i in lines[who])   # noqa: E731
        self.assertEqual((has(name), has("hub")), (True, False))
        self.assertFalse([m for m in self.st["messages"].values() if m["session"] == "hub" and "Wrote down" in str(m["text"])])

    def test_the_name_is_taken_it_keeps_its_own(self):
        self.rec("session.requested", "shop-site", session_id="s-x", cwd="/x", **OWNER)
        self.rec("session.started", "shop-site", session_id="s-x", source="startup")
        self.assertEqual(self.page.post(id=self.id, action="yes")[0], 202)
        self.assertEqual(self.st["sessions"]["delivery"]["backlog"], "shop-site")
        self.assertEqual(teach.view(self.st)["teach"]["state"], "made")

    def test_a_working_session_takes_the_name_when_it_is_free(self):
        self.rec("turn.started", "delivery", marker=None)
        self.assertEqual(self.page.post(id=self.id, action="yes")[0], 202)
        self.assertEqual((self.st["sessions"]["delivery"]["backlog"], self.st["sessions"]["delivery"]["rename_to"]), ("shop-site", "shop-site"))

    def test_a_folder_with_no_latin_letters_gives_no_name(self):
        greek = "".join(map(chr, (0x3b1, 0x3b2)))
        self.st["teach"]["offer"]["folder"] = repo(os.path.join(self.dir, "work", greek))
        self.page.post(id=self.id, action="yes")
        self.assertEqual((self.st["sessions"]["delivery"]["backlog"], self.boards()), ("delivery", ["delivery"]))

    def test_an_archived_or_foreign_board_of_the_name_stays_whole(self):
        direction.new("shop-site", self.shop)
        self.page.post(id=self.id, action="yes")
        self.assertEqual(self.boards(), ["shop-site", "shop-site-2"])
        self.assertEqual(self.st["sessions"]["shop-site"]["backlog"], "shop-site-2")

    def test_the_folder_is_gone_the_line_stays_and_says_why(self):
        platforms.current.rmtree(self.shop)
        code, out = self.page.post(id=self.id, action="yes")
        self.assertEqual((code, out), (409, {"error": "the folder shop-site is no longer in its place", "code": "teach_folder"}))
        self.assertEqual((teach.view(self.st)["teach"]["state"], self.boards()), ("open", []))
        self.assertIn("delivery", self.st["sessions"])   # not renamed either

    def test_the_core_refuses_nothing_is_left_on_the_disk(self):
        old = self.st
        self.page.tail.reader.state = old
        self.rec("message.received", None, to="hub", text="And the prices?", **OWNER)   # the page has not seen it yet
        self.assertIsNone(teach.record(self.st).get("offer"))
        code, out = teachweb.act(self.page, {"id": self.id, "action": "yes"})
        self.assertEqual((code, out["code"]), (409, "teach_over"))
        self.assertEqual(self.boards(), [])
        self.assertIn("delivery", self.st["sessions"])   # and no new name

    def test_the_core_is_silent_the_press_is_not_lost_and_a_second_one_makes_no_second_direction(self):
        self.page.away = True
        for _ in range(2):
            code, out = self.page.post(id=self.id, action="yes")
            self.assertEqual((code, out["queued"]), (202, True))
        self.assertEqual(self.boards(), ["shop-site"])   # its facts wait in the mailbox: the backlog must be there
        self.page.away = False
        first, second = self.page.kept
        self.page.decide(*first)
        with open(os.path.join(direction.home("shop-site"), "backlog", "tasks", "task-1.md"), "w", encoding="utf-8") as f:
            f.write("x")
        self.assertIsNotNone(self.page.decide(*second)[1])
        self.tick()
        self.assertEqual((self.st["sessions"]["shop-site"]["backlog"], self.boards()), ("shop-site", ["shop-site"]))
        self.page.tail.reader.state = {**self.st, "teach": {**self.st["teach"], "offer": {**self.offer(), "state": "open", "session": "shop-site"}}}
        self.assertEqual(teachweb.act(self.page, {"id": self.id, "action": "yes"})[0], 409)   # a page that lags: refused
        self.assertTrue(os.path.exists(os.path.join(direction.home("shop-site"), "backlog", "tasks", "task-1.md")))   # and nothing is lost

    def test_the_look_whether_it_is_written_down(self):
        self.page.post(id=self.id, action="yes")
        name = "shop-site"
        self.rec("session.started", name, session_id="s-delivery", source="resume")
        self.rec("session.info", name, model="x")
        self.turn(name, "Done", self.mine(name)[0]["id"])
        self.tick()
        self.assertEqual(len(self.mine(name)), 2)   # nothing is there: once more
        self.assertIs(teachjob.written(self.hub, {"kind": "direction", "slug": "shop-site"}), False)
        direction.backlog(direction.home("shop-site"), ["task", "create", "The delivery page"], capture=True)
        self.assertTrue(teachjob.written(self.hub, {"kind": "direction", "slug": "shop-site"}))
        with mock.patch.dict(os.environ, {"HUB_DIRECTIONS": ""}), mock.patch.object(self.hub, "config", None, create=True), \
                mock.patch("core.catalog.load_config", side_effect=ValueError("hub.json")):   # broken by hand: later, not a crash
            self.assertIsNone(teachjob.written(self.hub, {"kind": "direction", "slug": "shop-site"}))

    def test_shown_no_undo(self):
        self.assertEqual(self.page.post(id=self.id, action="shown")[0], 202)
        self.assertEqual(self.page.post(id=self.id, action="no")[0], 202)
        self.assertEqual(teach.view(self.st)["teach"]["state"], "declined")
        self.assertEqual(self.page.post(id=self.id, action="yes")[1]["code"], "teach_over")
        self.assertEqual(self.page.post(id=self.id, action="undo")[0], 202)
        self.assertEqual(teach.view(self.st)["teach"]["state"], "open")
        self.assertEqual(self.page.post(id=self.id + 1, action="no")[1]["code"], "teach_over")

    def test_what_is_no_press(self):
        for body in ({}, {"id": self.id}, {"id": str(self.id), "action": "yes"}, {"id": True, "action": "no"}, {"id": self.id, "action": "drop"}):
            self.assertEqual(self.page.post(**body)[0], 400)


class Specialist(Live):
    def test_yes_the_same_session_and_its_role_out_of_the_matter(self):
        reviews = repo(os.path.join(self.dir, "work", "reviews"))
        mid = self.rec("message.received", None, to="hub", text="Hi", **OWNER)
        self.turn("hub", "Hello", f"m{mid}")
        for name in ("reviews", "reviews-2"):
            self.matter(name, reviews)
        self.st["teach"]["folders"][reviews]["no"] = ["direction"]
        self.matter("reviews-3", reviews)
        offer = self.tick()
        self.assertEqual((offer["kind"], offer["n"]), ("specialist", 3))
        self.assertEqual(self.page.post(id=offer["id"], action="yes"), (202, {"ok": True}))
        sess = self.st["sessions"]["reviews-3"]
        self.assertEqual((sess["role"], sess["about"]), ("agent", "Make the catalog page"))
        self.assertEqual(self.boards(), [])

    def test_its_rules_are_written_when_its_file_has_changed_since_it_was_asked(self):
        w = {"kind": "specialist", "session": "reviews", "message": "m1"}
        hub = SimpleNamespace(state_dir=self.dir, state={"messages": {"m1": {}}, "sessions": {"reviews": {"name": "reviews", "role": "agent", "profile": "p1"}}})
        path = os.path.join(self.dir, "agents", reducer.profile_of(hub.state["sessions"]["reviews"]), "CLAUDE.md")
        self.assertFalse(teachjob.written(hub, w))   # it has not taken the request
        hub.state["messages"]["m1"]["delivered_at"] = 1000.0
        self.assertFalse(teachjob.written(hub, w))   # no file at all
        os.makedirs(os.path.dirname(path))
        with open(path, "w", encoding="utf-8") as f:
            f.write("# Reviews")
        for at, there in ((999.0, False), (1002.5, True)):   # the template of its launch; what it wrote, by whatever tool
            os.utime(path, (at, at))
            self.assertIs(teachjob.written(hub, w), there)


class Names(unittest.TestCase):
    def test_a_directions_name_out_of_the_folders(self):
        greek = "".join(map(chr, (0x3b1, 0x3b2)))
        for words, slug in (("Shop Site_2", "shop-site-2"), (greek, None), ("x", None), ("list", None), ("a" * 60, "a" * 36)):
            self.assertEqual(teachweb.slug_of(words), slug)


if __name__ == "__main__":
    unittest.main()
