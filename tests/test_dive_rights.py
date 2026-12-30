"""What a press by voice writes to the hub at once and what stands on the plate first (modules/web/bundled/dive/rights.js, spec
d4704025): every path of the core stands here as one or the other. A new one is in neither: the test asks which."""
import tests  # noqa: F401 - keep the machine's settings out
import json
import os
import pathlib
import subprocess
import unittest

from core import modclaims
from modules.testchrome import chrome
from modules.web import modinfo, settings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIGHTS = os.path.join(ROOT, "modules", "web", "bundled", "dive", "rights.js")
NODE = (chrome.node() or (None,))[0]

# what stands on the plate first: the same control does not take it back, or work stops, or somebody gets rights, or code comes in
WAITS = """session/remove session/fire schedule/remove plugins/remove modules/forget queue/cancel question/dismiss codex/logout signout
interrupt session/close session/stop session/reload session/compact restart accounts/use setup/host
tools tools/grant tools/revoke permission session/role session/train resume page-key plugins/fix plugins/review update/fix
tools/add plugins/update update/install update/rollback update/local-edits app/restore app/undo plugins/install spec
bus/start bus/act connect/pair connect/revoke connect/off connect/install instances secrets secrets/fill send""".split()
# what is done at once
NOW = """first/task first/drop first/sign seen hold paths dismiss layout react errand backlog upload upload/raw voice voice/draft voice/raw voice/failed send/receipt owner/back away inject fyi/send
dive dive/start dive/sound dive/ask dive/tool dive/drop dive/stop dive/log dive/trace dive/read dive/model bus/job mcp/dismiss mcp/link mcp/login mcp/callback tools/link tools/suggest accounts/probe setup setup/run setup/cancel setup/input
session/icon session/model session/effort session/parallel session/solo session/spec session/resume session/kit schedule/retarget settings/title settings/set modules/toggle modules/enable modules/model modules/reset plugins/toggle
update/check feed/post app/hello module-model stats push/register connect connect/use connect/direct connect/switch voice/local engines codex/login codex/add signin""".split()
HAND = ["answer"]   # an answer to a card has a line of its own (reply.js); its buttons are not pressed
# only read by the page: nothing is written there
READ = "about dive/events feed file health history history/files history/search keyboards library marketplaces marketplaces/icon mod modules plugins/icon profile schedule schedule/runs snapshot stream subagent themes themes/art themes/file timeline usage".split()


@unittest.skipUnless(NODE, "node is needed")
class Rights(unittest.TestCase):
    def weigh(self, *asked):
        code = f"const {{ weigh }} = await import({json.dumps(pathlib.Path(RIGHTS).as_uri())}); console.log(JSON.stringify({json.dumps(asked)}.map(([p, b]) => weigh(p, b === undefined ? undefined : typeof b === 'string' ? b : JSON.stringify(b)))));"
        r = subprocess.run([NODE, "--input-type=module", "-e", code], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_every_path_of_the_core_waits_or_is_done_at_once(self):
        paths = {p.removeprefix("/api/") for p in modclaims.CORE_PATHS}
        self.assertEqual(paths - set(WAITS) - set(NOW) - set(HAND) - set(READ), set(), "a new path of the page: done by voice at once, or on the plate first? Name it in rights.js and here")
        self.assertEqual(set(WAITS) & set(NOW), set())
        for want, some in (("wait", WAITS), ("", NOW), ("words", HAND)):
            self.assertEqual([(p, got) for p, got in zip(some, self.weigh(*[[f"/api/{p}", {}] for p in some])) if got != want], [])

    def test_any_setting_and_any_switch_is_changed_at_once(self):
        # the owner, 2026-12-30: any setting can be pressed by voice. Those that open the hub or spend too: the same control takes them back
        self.assertEqual({*self.weigh(*[["/api/settings/set", {"key": k, "value": True}] for k in sorted(settings.KEYS)])}, {""})
        self.assertEqual({*self.weigh(*[["/api/modules/toggle", {"id": i, "enabled": on}] for i in sorted(modinfo.TOGGLES) for on in (True, False)])}, {""})

    def test_what_one_path_does_is_told_by_what_is_sent(self):
        now = [["/api/plugins/install", {"entry": "x", "preview": True}], ["/api/modules/enable", {"name": "x", "enabled": True}], ["/api/spec", {"action": "peek"}], ["/api/bus/act", {"op": "rename"}], ["/api/bus/act", {"op": "mode", "mode": "secretary"}],
               ["/api/away", {"hours": 2}], ["/api/send", {"spoken": "sent"}], ["/api/answer", {"spoken": "voice"}], ["/api/voice/local", {"on": True, "model": "cloud"}], ["/api/voice/local", {"on": False, "keep": True}], ["/api/engines", {"do": "deny", "engine": "codex"}],
               ["/api/setup/run", {"step": "codex"}], ["/api/dive/model", {"get": True}], ["/api/secrets/copy", {"name": "x"}], ["/api/secrets/pin", {"op": "open"}], ["/api/instances", {"op": "clear"}], ["/api/mcp/login", {"server": "x"}]]
        waits = [["/api/plugins/install", {"entry": "x"}], ["/api/spec", {"action": "accept"}], ["/api/bus/act", {"op": "unlink"}], ["/api/bus/act", {"op": "chat"}], ["/api/bus/act", {"op": "mode", "mode": "remote"}], ["/api/away", {"deputies": True}],
                 ["/api/send", {"text": "x"}], ["/api/voice/local", {"remove": True}], ["/api/engines", {"do": "main", "engine": "codex"}], ["/api/engines", {"do": "deny", "engine": "codex", "move": True}], ["/api/secrets/remove", {"name": "x"}], ["/api/secrets/save", {"name": "x"}],
                 ["/api/secrets/pin", {"op": "change"}], ["/api/instances", {"op": "remove"}], ["/api/mcp/login", {"server": "x", "confirmed": True}]]
        self.assertEqual([a for a, got in zip(now, self.weigh(*now)) if got], [])
        self.assertEqual([a for a, got in zip(waits, self.weigh(*waits)) if got != "wait"], [])

    def test_a_path_of_a_plugin_or_a_module_waits_by_the_word_in_it(self):
        self.assertEqual(self.weigh(["/api/mod/tiles/view", {}], ["/api/mod/tiles/delete", {}], ["/api/mod/tiles/act", {"op": "remove"}], ["/api/tiles/pin", {"id": 3}], ["/api/tiles/pay", {}], ["/api/mod/tiles/act", {"do": "sort"}],
                                    ["/api/tiles/resort", {}], ["/api/settings/set", "not json"]), ["", "wait", "wait", "", "wait", "", "", ""])


if __name__ == "__main__":
    unittest.main()
