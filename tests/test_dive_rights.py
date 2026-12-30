"""What voice control does not do by itself (modules/web/bundled/dive/rights.js, spec d4704025): a list of what is refused, so
every path and every setting of the core stands here as refused or open. A new one is in neither: the test asks which."""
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

REFUSED = {
    "delete": "session/remove session/fire schedule/remove plugins/remove modules/forget modules/reset",
    "ask": "interrupt session/close session/compact queue/cancel question/dismiss",
    "stop": "session/stop session/reload",
    "restart": "restart accounts/use",
    "right": "resume session/role tools tools/grant tools/revoke tools/suggest permission modules/model spec bus/act bus/start push/register instances connect connect/direct connect/install connect/off connect/pair "
             "connect/revoke connect/switch connect/use settings/set modules/toggle",
    "install": "tools/add plugins/install plugins/update plugins/fix plugins/review modules/enable setup/run setup/host voice/local dive/model update/install update/rollback update/fix update/local-edits app/restore app/undo",
    "secret": "secrets secrets/fill setup/input page-key",
    "signin": "engines codex/login codex/logout codex/add signin signout mcp/login mcp/callback",
    "words": "send answer session/train",
}
OPEN = ("first/task first/drop first/sign seen hold paths dismiss layout react errand backlog upload upload/raw voice voice/draft voice/raw voice/failed send/receipt owner/back away inject fyi/send dive dive/start dive/sound dive/ask dive/tool dive/drop dive/stop dive/log "
        "dive/trace dive/read bus/job mcp/dismiss mcp/link tools/link accounts/probe setup setup/cancel session/icon session/model session/effort session/parallel session/solo session/spec session/resume session/kit "
        "schedule/retarget settings/title plugins/toggle update/check feed/post app/hello module-model stats").split()
# only read by the page: nothing is written there
READ = "about dive/events feed file health history history/files history/search keyboards library marketplaces marketplaces/icon mod modules plugins/icon profile schedule schedule/runs snapshot stream subagent themes themes/art themes/file timeline usage".split()
# settings the voice does not change, and the rest, which it does
SETTINGS_REFUSED = {"permissions.auto_allow", "setting_sources", "connectors", "admit.mode", "claude_source", "codex_source", "update.branch", "budget.owner_gate", "budget.until_limit",
                    "executors.remove_after_hours", "secrets.enabled", "tailnet.enabled", "gateway.enabled", "stats.enabled"}
SETTINGS_OPEN = set("""title sidebar.roles timezone language journal.rotate_mb journal.compress journal.compress_after_days web.upload_max_mb restart_wait_minutes question_links_days model effort codex.model codex.effort
park_after_hours no_card_after_words board.start_cards fyi_when_free compact_idle.on_wake compact_idle.after_minutes codex.context_window compact_idle.main_min_tokens compact_idle.min_tokens agents.profile_max_kb
watch.recap_steps watch.recap_task plugin_update_restart mcp_reconnect_hold fork_subagents critic.use.model critic.use.effort telegram.quiet telegram.drop_answered telegram.fold_long telegram.page_results telegram.back_summary
telegram.digest telegram.digest_minutes telegram.receipts push.summarize voice.live voice_reply.voice update.every update.manual update.tests_timeout update.report critic.enabled video.enabled voice_reply.enabled update.enabled push.enabled
reactions.enabled watch.off watch.surrender watch.promise executors.normal.model executors.normal.effort executors.risky.model executors.risky.effort executors.economy.model executors.economy.effort budget.economy_at
executors.max_live executors.parallel""".split())


@unittest.skipUnless(NODE, "node is needed")
class Rights(unittest.TestCase):
    def danger(self, *asked):
        code = f"const {{ danger }} = await import({json.dumps(pathlib.Path(RIGHTS).as_uri())}); console.log(JSON.stringify({json.dumps(asked)}.map(([p, b]) => danger(p, b === undefined ? undefined : typeof b === 'string' ? b : JSON.stringify(b)))));"
        r = subprocess.run([NODE, "--input-type=module", "-e", code], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_every_path_of_the_core_is_refused_or_open(self):
        refused = {p: kind for kind, all_ in REFUSED.items() for p in all_.split()}
        known = set(refused) | set(OPEN) | set(READ)
        paths = {p.removeprefix("/api/") for p in modclaims.CORE_PATHS}
        self.assertEqual(paths - known, set(), "a new path of the page: may the voice cause it? Name it in rights.js and here")
        self.assertEqual(self.danger(*[[f"/api/{p}", {}] for p in refused]), list(refused.values()))
        self.assertEqual([p for p, got in zip(OPEN, self.danger(*[[f"/api/{p}", {}] for p in OPEN])) if got], [])

    def test_every_setting_of_the_hub_is_refused_or_open(self):
        keys = set(settings.KEYS)
        self.assertEqual(keys - SETTINGS_REFUSED - SETTINGS_OPEN, set(), "a new setting: may the voice change it? Name it in rights.js (SETTINGS) and here")
        for want, some in (("right", sorted(SETTINGS_REFUSED)), ("", sorted(SETTINGS_OPEN))):
            self.assertEqual([(k, got) for k, got in zip(some, self.danger(*[["/api/settings/set", {"key": k, "value": True}] for k in some])) if got != want], [])
        # the switch of a module writes one of those settings: refused or open with it
        ids = sorted(modinfo.TOGGLES)
        self.assertEqual([bool(x) for x in self.danger(*[["/api/modules/toggle", {"id": i, "enabled": True}] for i in ids])], [modinfo.TOGGLES[i] in SETTINGS_REFUSED for i in ids])

    def test_what_one_path_does_is_told_by_what_is_sent(self):
        asked = [["/api/plugins/install", {"entry": "x", "preview": True}], ["/api/plugins/install", {"entry": "x"}], ["/api/modules/enable", {"name": "x", "enabled": False}], ["/api/modules/enable", {"name": "x", "enabled": True}],
                 ["/api/spec", {"action": "peek"}], ["/api/spec", {"action": "accept"}], ["/api/bus/act", {"op": "rename"}], ["/api/bus/act", {"op": "unlink"}], ["/api/away", {"hours": 2}], ["/api/away", {"deputies": True}],
                 ["/api/send", {"spoken": "sent"}], ["/api/send", {"text": "x"}], ["/api/answer", {"spoken": "voice"}], ["/api/answer", {}], ["/api/setup/run", {"step": "doctor"}], ["/api/setup/run", {"step": "codex"}], ["/api/secrets/copy", {}],
                 ["/api/dive/model", {"get": True}], ["/api/dive/model", {"cancel": True}]]   # the model the voice hears with: the download is the person's press, its cancel may be said
        self.assertEqual(self.danger(*asked), ["", "install", "", "install", "", "right", "", "right", "", "right", "", "words", "", "words", "", "install", "secret", "install", ""])

    def test_a_path_of_a_plugin_or_a_module_is_judged_by_the_word_in_it(self):
        self.assertEqual(self.danger(["/api/mod/tiles/view", {}], ["/api/mod/tiles/delete", {}], ["/api/mod/tiles/act", {"op": "remove"}], ["/api/tiles/pin", {"id": 3}], ["/api/tiles/pay", {}], ["/api/mod/tiles/act", {"do": "sort"}],
                                     ["/api/tiles/resort", {}], ["/api/settings/set", "not json"]), ["", "verb", "verb", "", "verb", "", "", "right"])


if __name__ == "__main__":
    unittest.main()
