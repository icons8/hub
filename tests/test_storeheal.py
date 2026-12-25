"""Installed code and catalogs come back by themselves (core/storeheal.py, core/marketplaces.lost): the state folder came
from a backup without the clones, or without a plugin's files — hub.json names the commits, and the start of the hub
puts exactly them back; a session's launch, versions and rights are not touched."""
import tests  # noqa: F401 — do not see the machine's settings
import os
import shutil
import subprocess
import sys
import unittest
from unittest import mock

from core import catalog, codestore, marketplace, marketplaces, modsrc, mpinstall, storeheal
from tests.test_marketplace import Catalog
from tests.test_modapi_sources import Hub, Source
from tests.test_mpinstall import OWL, cat, owl

FOREIGN = {"name": "skills", "plugins": [{"name": "maps", "source": "./maps"}]}
CLAUDE = {".claude-plugin/marketplace.json": FOREIGN, "maps/skills/tiles/SKILL.md": "---\nname: tiles\n---\n# Tiles\n"}


class Base(unittest.TestCase):
    def setUp(self):
        self.hub, self.said = Hub(self, {}), []
        self.src = Catalog(self, cat(owl()), {"plugins/owl/hub-plugin.json": {**OWL, "run": ["python3", "main.py"]},
                                              "plugins/owl/main.js": "export default function register() {}\n",
                                              "plugins/owl/main.py": "print(1)\n"})
        marketplaces.add(self.hub.state, self.hub.cfg_path, self.src.bare)
        patch = mock.patch.dict(os.environ, {"HUB_CONFIG": self.hub.cfg_path})
        patch.start()
        self.addCleanup(patch.stop)

    def owl(self):
        mpinstall.install(self.hub.state, self.hub.cfg_path, "owl@shop", accept=True)
        return self.hub.cfg()["extensions"]["shop:owl"]["path"]

    def raw(self):
        with open(self.hub.cfg_path, "rb") as f:
            return f.read()

    def start(self):
        with mock.patch.object(storeheal.subprocess, "Popen", side_effect=subprocess.Popen) as spawned:
            storeheal.at_start(self.hub.state, self.said.append)
        self.background = [c for c in spawned.call_args_list if c.args[0][-2:] == ["core.storeheal", "network"]]

    def store(self):
        return marketplace.plugins_store(self.hub.state)


class Start(Base):
    def test_lost_files_come_back_at_the_same_commit_without_the_network(self):
        path, before = self.owl(), self.raw()
        with open(os.path.join(path, "main.js"), "w") as f:
            f.write("// my edit\n")
        os.unlink(os.path.join(path, "main.py"))
        with open(os.path.join(path, "seen.json"), "w") as f:
            f.write("{}")                                                    # the plugin's own data
        os.rename(self.src.bare, self.src.bare + ".gone")                     # the source does not answer
        self.src.commit = None
        self.start()
        with open(os.path.join(path, "main.js")) as f:
            self.assertEqual(f.read(), "// my edit\n")                        # someone's edit: only a reinstall takes it away
        self.assertTrue(os.path.isfile(os.path.join(path, "main.py")))
        self.assertTrue(os.path.isfile(os.path.join(path, "seen.json")))
        self.assertEqual(self.background, [])
        self.assertEqual(self.raw(), before)
        self.assertEqual(len(self.said), 2, self.said)
        self.assertIn("main.js", self.said[0])
        self.assertIn("missing files restored", self.said[1])
        self.assertTrue(self.store().damage(self.src.bare, self.hub.cfg()["extensions"]["shop:owl"]["commit"]))

    def test_an_edit_alone_is_named_and_starts_no_process(self):
        path = self.owl()
        with open(os.path.join(path, "main.js"), "w") as f:
            f.write("// my edit\n")
        with mock.patch.object(storeheal.platforms.current, "run", side_effect=AssertionError("a process")):
            self.start()
        self.assertEqual((len(self.said), self.background), (1, []))
        self.assertIn("main.js", self.said[0])

    def test_an_edited_module_keeps_the_edit_and_gets_its_lost_file(self):
        src = Source(self)
        modsrc.add(self.hub.state, self.hub.cfg_path, src.bare)
        commit = self.hub.cfg()["modules"]["sources"][0]["commit"]
        folder = modsrc.commit_dir(self.hub.state, src.bare, commit)
        with open(os.path.join(folder, "main.py"), "w") as f:
            f.write("# my edit\n")
        os.unlink(os.path.join(folder, "module.json"))
        self.start()
        self.assertTrue(os.path.isfile(os.path.join(folder, "module.json")), self.said)
        with open(os.path.join(folder, "main.py")) as f:
            self.assertEqual(f.read(), "# my edit\n")
        self.assertIsNotNone(modsrc.damage(self.hub.state, src.bare, commit))   # still not the approved code

    def test_a_whole_hub_starts_no_process(self):
        self.owl()
        with mock.patch.object(storeheal.platforms.current, "run", side_effect=AssertionError("a process")):
            self.start()
        self.assertEqual((self.said, self.background), ([], []))

    def test_what_a_plugin_added_to_its_folder_stays(self):
        path = self.owl()
        extra = os.path.join(path, "generated.js")
        with open(extra, "w") as f:
            f.write("// written by the plugin\n")
        self.start()
        self.assertEqual(self.said, [])
        self.assertTrue(os.path.isfile(extra))

    def test_a_folder_gone_before_the_start_gets_its_process(self):
        path = self.owl()
        codestore.remove(path.split("/plugins/owl")[0] if os.sep == "/" else os.path.dirname(os.path.dirname(path)))
        with mock.patch("core.spool.put") as put:                           # hub-up read the extensions without the folder
            storeheal.main(self.hub.state, "local")
        self.assertEqual(put.call_args.args[3]["parts"], ["ext:shop:owl"])

    def test_a_plugin_whose_own_folder_inside_the_commit_was_gone_gets_its_process(self):
        path = self.owl()
        codestore.remove(path)                                               # the commit's folder around it is there
        self.assertTrue(os.path.isdir(next(iter(storeheal.installed(self.hub.state, self.hub.cfg())))))
        with mock.patch("core.spool.put") as put:
            storeheal.main(self.hub.state, "local")
        self.assertTrue(os.path.isfile(os.path.join(path, "main.py")))
        self.assertEqual(put.call_args.args[3]["parts"], ["ext:shop:owl"])

    def test_a_healing_cut_off_in_the_middle_of_a_file_leaves_no_half_of_it(self):
        path = self.owl()
        os.unlink(os.path.join(path, "main.py"))

        def half(_src, dst, **_kw):
            with open(dst, "w") as f:
                f.write("pr")
            raise OSError("no space left")

        with mock.patch.object(codestore.shutil, "copy2", side_effect=half):
            storeheal.heal(self.hub.state, say=self.said.append)
        storeheal.heal(self.hub.state, say=self.said.append)
        with open(os.path.join(path, "main.py")) as f:
            self.assertEqual(f.read(), "print(1)\n")

    def test_an_unreadable_file_list_is_damage(self):
        path = self.owl()
        ext = self.hub.cfg()["extensions"]["shop:owl"]
        folder = next(iter(storeheal.installed(self.hub.state, self.hub.cfg())))
        with open(folder + codestore.LISTING, "w") as f:
            f.write('{"files": {"main.js": null}}')
        self.start()
        self.assertIsNone(self.store().damage(self.src.bare, ext["commit"]))
        self.assertTrue(os.path.isfile(os.path.join(path, "main.js")))

    def test_a_folder_put_back_is_read_anew_for_what_it_runs(self):
        path = os.path.realpath(self.owl())
        was = codestore.listed(path)
        os.unlink(os.path.join(path, "main.py"))
        self.start()
        self.assertIsNotNone(was)
        self.assertNotEqual(codestore.listed(path), was)
        self.assertIsNone(codestore.listed(self.hub.state))

    def test_an_address_without_git_at_its_end_is_found(self):
        store, commit, url = self.store(), "a" * 40, "https://github.com/alice/x"
        rec = {"source": "alice/x", "commit": commit, "path": store.commit_dir(url, commit)}
        self.assertEqual(storeheal._plugin(store, rec), (url, commit, None))

    def test_a_skill_set_entry_whose_folder_is_gone_comes_back(self):
        src = Source(self, CLAUDE)
        marketplaces.add(self.hub.state, self.hub.cfg_path, src.bare)
        mpinstall.install(self.hub.state, self.hub.cfg_path, "maps@skills", accept=True)
        path, before = self.hub.cfg()["sets"][0]["path"], self.raw()
        codestore.remove(path)
        self.start()
        self.assertTrue(os.path.isfile(os.path.join(path, "skills", "tiles", "SKILL.md")), self.said)
        self.assertEqual(self.raw(), before)

    def test_a_folder_of_the_owner_and_a_record_without_a_commit_are_not_touched(self):
        path = self.owl()
        own = os.path.join(self.hub.state, "own")
        shutil.copytree(path, own)
        os.unlink(os.path.join(own, "main.js"))
        with catalog.edit_settings(self.hub.cfg_path) as raw:
            raw["extensions"]["shop:owl"]["path"] = own                       # someone else's folder, the same commit
            raw["extensions"]["mine"] = {"path": own}
            raw["extensions"]["typo"] = None
            raw["sets"] = [{"name": "x", "path": own}, 7]
        self.assertEqual(storeheal.installed(self.hub.state, self.hub.cfg()), {})
        self.start()
        self.assertEqual(self.said, [])
        self.assertFalse(os.path.exists(os.path.join(own, "main.js")))

    def test_broken_settings_do_not_stop_the_start(self):
        with open(self.hub.cfg_path, "w") as f:
            f.write("{")
        self.start()
        self.assertEqual(len(self.said), 1)


class Download(Base):
    def test_a_lost_clone_is_downloaded_at_the_installed_commit_not_the_new_one(self):
        path, before = self.owl(), self.raw()
        commit = self.hub.cfg()["extensions"]["shop:owl"]["commit"]
        self.src.commit(cat(owl(version="2.0.0")), {"plugins/owl/main.js": "// 2\n"})
        codestore.remove(self.store().base)
        self.start()                                                        # not in the way of the start: a process apart
        self.assertEqual(len(self.background), 1, self.said)
        self.assertLessEqual(len(storeheal.heal(self.hub.state, network=True, say=self.said.append)), 1)   # or it has done it
        with open(os.path.join(path, "main.js")) as f:
            self.assertIn("register", f.read())
        self.assertIn(commit, path)
        self.assertEqual(self.raw(), before)

    def test_its_process_is_asked_for_once_the_code_is_here(self):
        self.owl()
        codestore.remove(self.store().base)
        with mock.patch("core.spool.put") as put:
            storeheal.main(self.hub.state, "network")
        self.assertEqual(put.call_args.args[1], "hub.restart_requested")
        self.assertEqual(put.call_args.args[3]["parts"], ["ext:shop:owl"])

    def test_two_plugins_of_one_commit_both_get_their_process(self):
        self.owl()
        with catalog.edit_settings(self.hub.cfg_path) as raw:
            raw["extensions"]["shop:owl2"] = dict(raw["extensions"]["shop:owl"])
        codestore.remove(self.store().base)
        with mock.patch("core.spool.put") as put:
            storeheal.main(self.hub.state, "network")
        self.assertEqual(put.call_args.args[3]["parts"], ["ext:shop:owl", "ext:shop:owl2"])

    def test_a_clone_without_its_folders_or_files_is_made_anew(self):
        path = self.owl()
        repo = self.store().git_dir(self.src.bare)
        for spoil in (lambda: codestore.remove(os.path.join(repo, "refs")), self.drop_trees):
            spoil()
            os.unlink(os.path.join(path, "main.js"))
            storeheal.heal(self.hub.state, network=True, say=self.said.append)
            self.assertTrue(os.path.isfile(os.path.join(path, "main.js")), self.said)

    def test_a_full_disk_does_not_cost_the_clone(self):
        path, repo = self.owl(), self.store().git_dir(self.src.bare)
        os.unlink(os.path.join(path, "main.js"))
        os.rename(self.src.bare, self.src.bare + ".gone")                     # and the source is not there any more
        with mock.patch.object(codestore.Store, "unpack", side_effect=RuntimeError("unpacking: no space left")):
            self.assertEqual(storeheal.heal(self.hub.state, network=True, say=self.said.append), [])
        self.assertTrue(marketplace._have(repo, self.hub.cfg()["extensions"]["shop:owl"]["commit"]))
        storeheal.heal(self.hub.state, say=self.said.append)
        self.assertTrue(os.path.isfile(os.path.join(path, "main.js")), self.said)

    def test_a_spoiled_clone_stays_until_a_new_one_is_here(self):
        path, repo = self.owl(), self.store().git_dir(self.src.bare)
        self.drop_trees()
        os.unlink(os.path.join(path, "main.js"))
        os.rename(self.src.bare, self.src.bare + ".gone")
        self.assertEqual(storeheal.heal(self.hub.state, network=True, say=self.said.append), [])
        self.assertTrue(marketplace._have(repo, self.hub.cfg()["extensions"]["shop:owl"]["commit"]))
        self.assertEqual([n for n in os.listdir(os.path.dirname(repo)) if ".tmp-" in n], [])

    def test_a_swap_of_clones_that_fails_puts_the_old_one_back(self):
        path, repo = self.owl(), self.store().git_dir(self.src.bare)
        self.drop_trees()
        os.unlink(os.path.join(path, "main.js"))
        real = storeheal.platforms.current.replace

        def held(src, dst):
            if src.endswith("-new"):
                raise PermissionError("held by a process")
            real(src, dst)

        with mock.patch.object(storeheal.platforms.current, "replace", side_effect=held):
            self.assertEqual(storeheal.heal(self.hub.state, network=True, say=self.said.append), [])
        self.assertTrue(marketplace._have(repo, self.hub.cfg()["extensions"]["shop:owl"]["commit"]))
        self.assertEqual([n for n in os.listdir(os.path.dirname(repo)) if ".tmp-" in n], [])
        storeheal.heal(self.hub.state, network=True, say=self.said.append)
        self.assertTrue(os.path.isfile(os.path.join(path, "main.js")), self.said)

    def test_the_clone_is_judged_by_the_tree_that_is_unpacked(self):
        with mock.patch.object(codestore, "git", return_value=mock.Mock(returncode=0)) as run:
            storeheal._readable(self.store(), self.src.bare, "a" * 40, ("plugins/maps", "maps"))
            storeheal._readable(self.store(), self.src.bare, "a" * 40, None)
        self.assertEqual([c.args[-1] for c in run.call_args_list], ["a" * 40 + ":plugins/maps", "a" * 40])

    def drop_trees(self):
        """The commit object stays, everything else of the clone goes."""
        repo, commit = self.store().git_dir(self.src.bare), self.hub.cfg()["extensions"]["shop:owl"]["commit"]
        raw = codestore.git(f"--git-dir={repo}", "cat-file", "commit", commit, binary=True).stdout
        codestore.remove(os.path.join(repo, "objects"))
        os.makedirs(os.path.join(repo, "objects"))
        subprocess.run(["git", f"--git-dir={repo}", "hash-object", "-t", "commit", "-w", "--stdin"], input=raw, check=True,
                       capture_output=True)

    def test_one_that_does_not_download_does_not_hold_the_others(self):
        path, src = self.owl(), Source(self)
        modsrc.add(self.hub.state, self.hub.cfg_path, src.bare)
        commit = self.hub.cfg()["modules"]["sources"][0]["commit"]
        folder = modsrc.commit_dir(self.hub.state, src.bare, commit)
        codestore.remove(self.store().base)
        codestore.remove(os.path.join(self.hub.state, "modules"))
        os.rename(self.src.bare, self.src.bare + ".gone")
        self.assertEqual(storeheal.heal(self.hub.state, network=True, say=self.said.append), [(src.bare, True)])
        self.assertIsNone(modsrc.damage(self.hub.state, src.bare, commit))
        self.assertTrue(os.path.isfile(os.path.join(folder, "main.py")))
        self.assertFalse(os.path.exists(path))
        self.assertTrue(any("not restored" in x for x in self.said), self.said)


class LostCatalog(Base):
    def now(self):
        return self.hub.cfg()["marketplaces"]["shop"]["updated"] + 60

    def setUp(self):
        super().setUp()
        for name in ("OFFICIAL", "TEAM"):
            patch = mock.patch.object(marketplaces, name, None)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(marketplaces, "builtins", lambda: [])
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_catalog_without_its_clone_is_due_at_once_and_comes_back(self):
        state, now = self.hub.state, self.now()
        self.assertFalse(marketplaces.due(self.hub.cfg(), now, state))
        codestore.remove(marketplace.store_root(state))
        with mock.patch.object(marketplaces.subprocess, "Popen") as spawned:
            marketplaces.kick(state, None, now)
        self.assertEqual(spawned.call_count, 1)
        lines, ok = marketplaces.update(state, self.hub.cfg_path, now=now, auto=True)
        self.assertTrue(ok, lines)
        self.assertNotIn("unreadable", "\n".join(marketplaces.listing(state, self.hub.cfg_path)))
        self.assertFalse(marketplaces.due(self.hub.cfg(), now, state))

    def test_a_clone_without_the_recorded_commit_is_lost_too(self):
        with catalog.edit_settings(self.hub.cfg_path) as raw:
            raw["marketplaces"]["shop"]["commit"] = "a" * 40
        self.assertTrue(marketplaces.due(self.hub.cfg(), self.now(), self.hub.state))

    def test_a_git_that_hangs_is_not_a_lost_catalog(self):
        with mock.patch.object(marketplace, "_have", side_effect=RuntimeError("git: no answer within 5 s")):
            self.assertFalse(marketplaces.due(self.hub.cfg(), self.now(), self.hub.state))

    def test_a_source_that_does_not_answer_is_asked_again_by_the_usual_period(self):
        state, now = self.hub.state, self.now()
        codestore.remove(marketplace.store_root(state))
        os.rename(self.src.bare, self.src.bare + ".gone")
        self.assertFalse(marketplaces.update(state, self.hub.cfg_path, now=now, auto=True)[1])
        self.assertFalse(marketplaces.due(self.hub.cfg(), now + marketplaces.CHECK, state))
        self.assertTrue(marketplaces.due(self.hub.cfg(), now + marketplaces.REFRESH, state))


class HubUp(unittest.TestCase):
    def test_the_core_starts_after_the_look(self):
        from tests.test_hub_up_extensions import load_hub_up
        hub_up = load_hub_up()
        with mock.patch.object(hub_up, "drop_codex_restart"), mock.patch.object(storeheal, "at_start") as look, \
                mock.patch.dict(os.environ):
            os.environ.pop("HUB_UP_PARTS", None)
            hub_up.before_core()
        self.assertEqual(look.call_args.args[0], hub_up.default_state_dir())


if __name__ == "__main__":
    sys.exit(unittest.main())
