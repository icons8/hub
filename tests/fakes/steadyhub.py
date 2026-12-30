"""The hub the page is walked on (tests/test_page_steady.py, tools/page_steady.py): invented sessions, one of each look —
the hub, an agent that leads a direction with a board, executors, one that asks, one that sleeps, one that failed, a linked
hub, jobs of the schedule. The same events every time: the record of what moves is compared by name."""
import json
import os
import time

from tests.test_web_e2e import PageInChrome

with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "e2e", "steady.js"), encoding="utf-8") as f:
    WATCH = f.read()
EVENTS = ("nothing", "another", "said", "grows", "step", "ended", "own", "turn", "minute", "later", "again")
IN_MENU = ("nothing", "own", "minute")   # with a menu of the screen open
CARDS = (("To Do", "Draw the pier"), ("In Progress", "Check the tiles"), ("Done", "Name the bays"))
# a mouse whatever the machine says of itself (tests/test_web_e2e.py BoardKeepsCards)
MOUSE = ("--blink-settings=primaryHoverType=2,availableHoverTypes=2,primaryPointerType=4,availablePointerTypes=4",)
CLEAN, CLASSIC = "core:clean-light", "core:classic"


class SteadyHub(PageInChrome):
    """No tests of its own: the hub and the walk."""
    CHROME_FLAGS = MOUSE

    def session(self, name, **kw):
        self.ev("session.requested", name, session_id=f"s-{name}", cwd=f"/home/x/{name}", channel="cli", owner=True, **kw)
        self.ev("session.started", name, session_id=f"s-{name}")

    def stand_hub(self, more=0):
        self.picking_board(parallel=3, cards=CARDS)   # maps: an agent that leads a direction, and its executor maps-x
        self.ev("core.bus_enabled", None, fp="hb1-" + "a" * 26, sign_pub="QQ==", enc_pub="QQ==", lib="50", label="Mine")
        self.ev("core.bus_contact_added", None, name="atlas", fp="hb1-" + "b" * 26, label="Atlas hub", sign_pub="QQ==",
                enc_pub="QQ==", relays=[], agents={}, bus_v=2, status="known", verified=False)
        self.session("hub", kind="hub")
        self.session("docs")
        self.session("tiles")
        self.session("ferry")
        self.ev("turn.started", "docs", marker=None, prompt_head="Write the guide")
        self.ev("turn.tool", "docs", id="t1", name="TodoWrite", input={"todos": [
            {"content": "Read the notes", "status": "completed"}, {"content": "Write the guide", "status": "in_progress"}]})
        self.ev("turn.tool", "docs", id="t2", name="Bash", input={"command": "make guide"})
        self.ev("session.background", "maps", tasks=[{"id": "b1", "kind": "bash", "title": "Build the tiles"}])
        self.ev("session.folder", "maps", channel="core", git="ok", dirty=1)
        for i in range(6):
            self.ev("session.said", "maps", text=f"Noted: the bay {i} is on the map. " + "It took a while. " * 12)
        self.ev("permission.requested", "tiles", request_id="r1", tool="AskUserQuestion", interactive=True, input={
            "questions": [{"question": "Which colour?", "header": "Colour", "options": [{"label": "Blue"}, {"label": "Green"}]}]})
        self.ev("session.failed", "ferry", reason="no answer")
        for i, when in enumerate(({"every": "1h"}, {"at": time.time() + 19.5 * 60})):
            self.ev("schedule.set", f"maps-{i + 1}", session="maps", prompt=f"Walk the pier {i}", channel="cli", owner=True, **when)
        for i in range(more):   # a big hub: the price of an event grows with the list
            self.session(f"bay-{i:03}", **({"executor": True, "raised_by": "maps"} if i % 3 else {}))
            self.ev("turn.result", f"bay-{i:03}", text=f"The bay {i} is drawn", context=20000 + i * 100)
        self.settle()

    def open_hub(self, look=CLEAN, size=(1300, 900), extra=()):
        self.page({"size": list(size)}, {"local": {"hub.theme": json.dumps({"id": look}), "hub.settingsTab": "about"}}, {"go": "about:blank"},
                  {"go": f"http://127.0.0.1:{self.port}/#/s/maps", "look": None}, *extra,
                  {"until": "!!document.querySelector('main .feed .row') && !!document.querySelector('main > .head .chip.sched')", "ms": 20000},
                  {"eval": WATCH + "; window.__steady.ready.then(() => { window.__ok = 1; }); 1"}, {"until": "window.__ok === 1", "ms": 10000})
        return self.page({"eval": "window.__steady.tour()"})[0]["eval"]

    def at(self, address):
        return [{"hash": address}, {"sleep": 500}]

    def walk(self, address, events=EVENTS, wait=60000):
        got = self.page(*self.at(address), {"eval": f"window.__steady.walk({json.dumps(events)}, {json.dumps(IN_MENU)})"},
                        {"until": "window.__got", "ms": wait})[-1]["until"]
        self.assertTrue(got and "v" in got, f"{address}: {got}")
        return got["v"]
