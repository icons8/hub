"""The list, the header and the line under the field of a new hub in Chrome (static/js/calmlist.js, trouble.js): nothing that
arranges rows while the owner made one at most, everything there with the second; an executor that handed in stays in its group; a question
of an executor in the hub's chat; an account that was not let in, in plain words. And an earlier hub, where none of it shows."""
import tests  # noqa: F401 — hide the machine's settings
import json
import os
import unittest
from unittest import mock

from tests import test_web_e2e as E

OWNER = {"channel": "web", "owner": True}
CORE = {"channel": "core", "owner": False}
CLEAN = {"hub.theme": '{"id":"core:clean"}'}
CLASSIC = {"hub.theme": '{"id":"core:classic"}'}
ABOUT = {"hub-dev": "Looks after the hub's code", "agent-dev": "Makes new agents"}
# what a person sees: the names of the rows, the buttons of the list and of the header, the line under the field
SEEN = """(() => { const on = (n) => !!n && n.checkVisibility(); const all = (q) => [...document.querySelectorAll(q)].filter(on);
  return { rows: all('#list .srow').map((r) => r.querySelector('.nm').textContent.replace(/[^a-zA-Z0-9 -]/g, '').trim().toLowerCase()), tools: all('#list .g-tools button').length,
    menus: all('#list .gmore').length, chips: all('#active-bar button').length, seg: all('.head .seg.fold-seg button').length, status: all('.dock .status > *').length,
    find: document.querySelector('#filter').placeholder, wide: document.documentElement.scrollWidth > innerWidth }; })()"""


@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class Hub(E.PageInChrome):
    born = True

    def setUp(self):
        super().setUp()
        cfg = os.path.join(self.state, "hub-lang.json")
        with open(cfg, "w", encoding="utf-8") as f:
            json.dump({"update": {"enabled": False}, "language": "en"}, f)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": cfg})
        env.start()
        self.addCleanup(env.stop)
        self.ev("core.started", None, i18n=1, **({"first_run": 1} if self.born else {}))

        self.ev("session.requested", "hub", session_id="s-hub", cwd="/h", kind="hub", **OWNER)
        self.ev("session.started", "hub", session_id="s-hub")

    def crew(self, *mine):
        for name in ("hub-dev", "agent-dev"):
            self.ev("session.requested", name, session_id=f"s-{name}", cwd="/s", role="agent", about=ABOUT[name], **CORE)
            self.ev("session.started", name, session_id=f"s-{name}")
        self.ev("agents.system", None, names=["hub-dev", "agent-dev"], trainer="agent-dev", **CORE)
        for name in mine:
            self.ev("session.requested", name, session_id=f"s-{name}", cwd="/w", icon="🧩", **OWNER)
            self.ev("session.started", name, session_id=f"s-{name}")

    def at(self, name, local=CLEAN, size=(1300, 900)):
        return ({"size": list(size)}, {"go": "about:blank"}, {"local": local}, {"go": f"http://127.0.0.1:{self.port}/#/s/{name}"},
                {"until": "!!document.querySelector('#list .srow') && !!document.querySelector('.head')", "ms": 8000}, {"sleep": 300})

    def seen(self, name, *more, **kw):
        got = self.page(*self.at(name, **kw), *more, {"eval": SEEN})
        self.assertNotIn(False, [s["until"] for s in got if "until" in s], got)
        return got[-1]["eval"]


class ANewHub(Hub):
    def test_the_hub_its_two_agents_and_no_buttons(self):
        self.crew()
        for local in (CLEAN, CLASSIC):
            for size in ((1300, 900), (390, 844), (320, 700)):
                with self.subTest(theme=local, size=size):
                    got = self.seen("hub", local=local, size=size)
                    if size[0] > 760:   # a phone shows the chat alone, its list is another screen
                        self.assertEqual(got["rows"], ["hub", "hub-dev", "agent-dev"])
                        self.assertEqual(self.counts(local), "3 idle")
                    self.assertEqual((got["tools"], got["menus"], got["chips"], got["seg"], got["status"], got["wide"]), (0, 0, 0, 0, 0, False))
                    self.assertEqual(got["find"], "Find…")

    def test_the_second_row_brings_them_back(self):
        self.crew("disk")
        self.assertEqual(self.seen("hub")["tools"], 0)
        self.ev("session.requested", "downloads", session_id="s-downloads", cwd="/w", **OWNER)
        got = self.seen("hub")
        self.assertEqual(sorted(got["rows"]), ["agent-dev", "disk", "downloads", "hub", "hub-dev"])
        self.assertGreater(got["tools"], 0)
        self.assertGreater(got["menus"], 0)
        self.assertEqual((got["chips"], got["seg"]), (2, 2))

    def counts(self, local):
        return self.page(*self.at("hub", local=local), {"eval": "document.querySelector('#aside-foot .counts').textContent"})[-1]["eval"]

    def test_the_row_of_an_agent_says_what_it_is_for(self):
        self.crew()
        for local in (CLEAN, CLASSIC):
            got = self.page(*self.at("hub", local=local), {"eval": "[...document.querySelectorAll('#list .srow')].map((r) => r.querySelector('.lb').textContent)"})
            self.assertIn("idle, Looks after the hub's code", got[-1]["eval"])

    def test_brief_and_detailed_are_in_more(self):
        self.crew()
        got = self.page(*self.at("hub"), {"eval": "document.querySelector('.head .menu-btn').click(), 1"}, {"sleep": 300},
                        {"eval": "[...document.querySelectorAll('[role^=menuitem]')].filter((n) => n.checkVisibility()).map((n) => n.textContent.trim())"})
        self.assertIn("Brief", " ".join(got[-1]["eval"]))
        self.assertIn("Detailed", " ".join(got[-1]["eval"]))

    def executors(self, n):
        for i in range(n):
            name = f"job-{i}"
            self.ev("session.requested", name, session_id=f"s-{name}", cwd="/w", executor=True, raised_by="hub", channel="core", owner=False)
            self.ev("session.started", name, session_id=f"s-{name}")
            self.ev("turn.started", name, marker=None, prompt_head="x")
            self.ev("turn.result", name, text=f"done {i}")
            self.ev("turn.stopped", name)
            # the first four at one moment: a fast disk writes several events in a millisecond
            self.j.append("session.close_requested", name, {"retire": True, "channel": "core", "owner": False}, ts=self.at_once + max(0, i - 3))

    at_once = 1790000000.0

    def test_an_executor_that_handed_in_stays_in_its_group(self):
        self.crew()
        self.executors(7)
        shown = ("[[...document.querySelectorAll('#list > section .srow')].filter((n) => n.checkVisibility()).map((r) => r.querySelector('.nm').textContent.replace(/[^a-z0-9-]/g, ''))"
                 ".filter((n) => n.startsWith('job')).sort().join(' '), document.querySelector('#list > details.resting .gcount')?.textContent].join(': ')")
        want = "job-2 job-3 job-4 job-5 job-6: 2"
        # the page may open while the server still reads the journal: the list is looked at once all of it is there
        got = self.page(*self.at("hub"), {"until": f"{shown} === {json.dumps(want)}", "ms": 8000}, {"eval": shown},
                        {"eval": "fetch('/api/snapshot', { headers: { 'X-Hub': '1' } }).then((r) => r.json()).then((s) => { window.rows = s.sessions.map((x) => [x.name, x.status, x.retired, x.since]); }), 1"},
                        {"until": "window.rows"})
        self.assertEqual(got[-3]["eval"], want, got[-1])

    def answered(self):
        """The first run is over: the hub answered the owner."""
        self.ev("message.received", None, to="hub", text="sort out Downloads", **OWNER)
        self.ev("turn.started", "hub", marker=f"m{self.j.seq}", prompt_head="sort out Downloads")
        self.ev("turn.result", "hub", text="downloads takes it")
        self.ev("turn.stopped", "hub")

    CARD = "(() => { const c = document.querySelector('main .trouble-card'); return c && [c.dataset.kind, c.textContent]; })()"

    def test_a_refused_account_and_a_limit_are_said_in_words(self):
        self.crew("disk")
        self.answered()
        self.ev("turn.started", "disk", marker=None, prompt_head="x")
        self.ev("turn.result", "disk", text="Claude Code can't use your Claude subscription, usually because your plan has ended", is_error=True, turns=0)
        self.ev("turn.stopped", "disk")
        got = self.page(*self.at("disk"), {"until": "!!document.querySelector('.trouble-card')", "ms": 5000}, {"eval": self.CARD},
                        {"eval": "document.querySelector('main .feed').innerText"}, *self.shot("plan"))
        kind, text = next(s["eval"] for s in got if isinstance(s.get("eval"), list))
        self.assertEqual(kind, "plan")
        self.assertTrue(text.startswith("Claude did not let this account in. Its plan may not include access"), text)
        feed = next(s["eval"] for s in got if isinstance(s.get("eval"), str))
        self.assertNotIn("subscription", feed)
        self.assertEqual(feed.count("did not let this account in"), 1, "said once")

    def test_whoever_stands_beside_a_refused_one_does_not_look_at_work(self):
        for name in ("disk", "downloads"):
            self.ev("session.requested", name, session_id=f"s-{name}", cwd="/w", task=f"look at {name}", deliver=True, in_feed=True, words=True, **OWNER)
            if name == "disk":
                said = f"m{self.j.seq}"
                self.ev("session.started", "disk", session_id="s-disk")
                self.ev("turn.started", "disk", marker=said, prompt_head="x")
                self.ev("turn.result", "disk", text="Claude Code can't use your Claude subscription, usually because your plan has ended", is_error=True, turns=0)
                self.ev("turn.stopped", "disk")
        row = "document.querySelector('.first-who[data-key=\"first-who:downloads\"]')"
        for local in (CLEAN, CLASSIC):
            got = self.page(*self.at("hub", local=local), {"until": f"!!{row}", "ms": 5000}, {"eval": f"[{row}.dataset.st, {row}.innerText]"}, {"eval": "document.querySelector('.dock').innerText"})
            self.assertEqual(got[-2]["eval"][0], "wait")
            self.assertIn("Waits for the sign-in", got[-2]["eval"][1])
            self.assertNotIn("broke off", got[-1]["eval"], "the core's note to the hub")

    def test_beside_one_the_network_holds_nobody_waits_for_a_sign_in(self):
        self.web._setup.auth = lambda: {"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "max"}
        for name in ("disk", "downloads"):
            self.ev("session.requested", name, session_id=f"s-{name}", cwd="/w", task=f"look at {name}", deliver=True, in_feed=True, words=True, **OWNER)
            if name == "disk":
                said = f"m{self.j.seq}"
                self.ev("session.started", "disk", session_id="s-disk")
                self.ev("turn.started", "disk", marker=said, prompt_head="x")
                self.ev("turn.result", "disk", text="API Error: 403 Request not allowed", is_error=True, turns=0)
                self.ev("turn.stopped", "disk")
        row = "document.querySelector('.first-who[data-key=\"first-who:downloads\"]')"
        got = self.page(*self.at("hub"), {"until": f"!!{row}", "ms": 5000}, {"eval": f"{row}.innerText"})
        self.assertIn("does not answer from this network", got[-1]["eval"])

    def test_an_executors_question_stands_in_the_hubs_chat(self):
        self.crew()
        self.ev("message.received", None, to="hub", text="sort out Downloads", **OWNER)
        mid = f"m{self.j.seq}"
        self.ev("turn.started", "hub", marker=mid, prompt_head="sort out Downloads")
        self.ev("session.requested", "downloads", session_id="s-dl", cwd="/w", executor=True, raised_by="hub", channel="core", owner=False)
        self.ev("delegation.created", None, session="downloads", for_session="hub", context="look through Downloads", channel="session", owner=False, sender="hub")
        task = f"m{self.j.seq}"
        self.ev("session.started", "downloads", session_id="s-dl")
        self.ev("turn.result", "hub", text="downloads takes it. The answer comes here")
        self.ev("turn.stopped", "hub")
        self.ev("turn.started", "downloads", marker=task, prompt_head="look")
        self.ev("permission.requested", "downloads", request_id="r1", tool="AskUserQuestion", interactive=True, input={"questions": [
            {"question": "Installers older than six months take up 41 GB. How do I put them in the plan?",
             "options": [{"label": "Show the list first"}, {"label": "In one line, without a list"}, {"label": "Leave them out of the plan"}]}]})
        got = self.page(*self.at("hub"), {"until": "!!document.querySelector('main .ask-card')", "ms": 5000},
                        {"eval": "[document.querySelectorAll('main .ask-card').length, document.querySelector('main .ask-card h3').textContent]"}, *self.shot("ask"),
                        {"mclick": "main .ask-card .opt"})
        self.assertEqual(next(s["eval"] for s in got if "eval" in s), [1, "downloads is waiting for your answer"])
        (data,) = [e["data"] for e in self.spooled_until(lambda es: any(e["type"] == "permission.answered" for e in es)) if e["type"] == "permission.answered"]
        self.assertEqual((data["request_id"], list(data["answers"].values())), ("r1", ["Show the list first"]))

    def shot(self, name):
        """A picture for a person to look at, when a folder is named (HUB_TEST_SHOTS)."""
        folder = os.environ.get("HUB_TEST_SHOTS")
        return [{"shot": os.path.join(folder, f"{name}.png")}] if folder else []


class AnEarlierHub(Hub):
    born = False

    def test_all_of_it_is_there(self):
        self.crew()
        for local in (CLEAN, CLASSIC):
            got = self.seen("hub", local=local)
            self.assertEqual(len(got["rows"]), 3)
            self.assertGreater(got["tools"], 0)
            self.assertEqual((got["chips"], got["seg"]), (2, 2))
            self.assertGreater(got["status"], 0)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(c(n) for c in (ANewHub, AnEarlierHub) for n in vars(c) if n.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
