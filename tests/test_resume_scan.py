"""What «Continue where you left off» reads of the person's conversations (core/resumescan.py): nothing before the press but
names and dates; after it - a few of their own words, masked, of their own conversations only."""
import tests  # noqa: F401 - keep the machine's settings out
import builtins
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import platforms
from core import resumescan as scan
from tests import winsafe
from tests.fakes import talks

NOW = 1798552800.0   # 2026-12-29
DAY = 86400
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = "sk-" + "ant-" + "a1B2c3D4" * 6


class Disk(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="resume-"))
        self.addCleanup(platforms.current.rmtree, self.home)
        self.state = os.path.join(self.home, ".hub-core")
        self.env = {"HOME": self.home}
        for name, got in (("main_state", self.state), ("entries", []), ("siblings", [])):
            self.enterContext(mock.patch(f"core.instance.{name}", return_value=got))

    def folder(self, name):
        path = os.path.join(self.home, *name.split("/"))
        os.makedirs(path, exist_ok=True)
        return path

    def both(self, name, *turns, at=NOW - DAY, **more):
        for write in talks.WRITE.values():
            write(self.home, self.folder(name), at, turns or (("user", "Fix the tiles"), ("assistant", "Looking.")), **more)

    def read(self, service, **more):
        return scan.read(service, self.state, NOW, self.env, **more)

    def folders(self, service, **more):
        return [os.path.relpath(t["folder"], self.home) for t in self.read(service, **more)]


class BeforeThePress(Disk):
    def test_no_file_of_a_conversation_is_opened(self):
        self.both("maps")
        for name in ("open", "fdopen"):
            self.enterContext(mock.patch.object(os, name, side_effect=AssertionError("opened")))
        self.enterContext(mock.patch.object(builtins, "open", side_effect=AssertionError("opened")))
        self.enterContext(mock.patch.object(io, "open", side_effect=AssertionError("opened")))
        for service in talks.WRITE:
            self.assertTrue(scan.any_there(service, self.state, NOW, self.env))

    @unittest.skipUnless(shutil.which("strace"), "strace is needed")
    def test_the_system_sees_no_file_of_a_conversation_opened(self):
        self.both("maps")
        code = ("import sys; from core import resumescan as s; "
                f"print([s.any_there(x, {self.state!r}, {NOW}, {{'HOME': {self.home!r}}}) for x in ('claude', 'codex')])")
        r = subprocess.run(["strace", "-f", "-e", "trace=open,openat,openat2", sys.executable, "-c", code], cwd=ROOT,
                           capture_output=True, text=True, timeout=120)
        if "ptrace" in r.stderr and r.returncode:
            self.skipTest("no ptrace here")
        self.assertIn("[True, True]", r.stdout, r.stderr[-500:])
        self.assertIn(os.path.join(self.home, ".claude", "projects"), r.stderr)   # the folders were listed
        self.assertNotIn(".jsonl", r.stderr)

    def test_an_old_one_or_only_a_hubs_gives_no_row(self):
        self.both("maps", at=NOW - 15 * DAY)
        talks.claude(self.home, os.path.join(self.state, "hub-home"), NOW - 60, [("user", "x")])
        talks.claude(self.home, self.folder("shop-site"), NOW - 60, [("user", "x")], cid="0" * 8 + "-0000-4000-8000-" + "0" * 12)
        for service in talks.WRITE:
            self.assertFalse(scan.any_there(service, self.state, NOW, self.env, own={"0" * 8 + "-0000-4000-8000-" + "0" * 12}))

    def test_a_codex_conversation_that_goes_on_for_weeks_is_found_by_its_files_date(self):
        talks.codex(self.home, self.folder("maps"), NOW - DAY, [("user", "Fix the tiles")], began=NOW - 60 * DAY)
        self.assertTrue(scan.any_there("codex", self.state, NOW, self.env))


class Reading(Disk):
    def test_the_first_request_the_last_three_messages_and_the_last_answer(self):
        self.both("maps", *(x for n in range(1, 7) for x in (("user", f"ask {n}"), ("assistant", f"answer {n}"))))
        for service in talks.WRITE:
            [t] = self.read(service)
            self.assertEqual(t["first"], "ask 1", service)
            self.assertEqual(t["said"], [("user", "ask 4"), ("user", "ask 5"), ("user", "ask 6"), ("assistant", "answer 6")])
            self.assertEqual(t["folder"], os.path.join(self.home, "maps"))
            self.assertAlmostEqual(t["at"], NOW - DAY, delta=2)

    def test_an_answer_the_person_has_replied_to_stands_before_their_words(self):
        self.both("maps", ("user", "Fix the tiles"), ("assistant", "Which zoom?"), ("user", "All of them"))
        for service in talks.WRITE:
            self.assertEqual(self.read(service)[0]["said"], [("assistant", "Which zoom?"), ("user", "All of them")])

    def test_no_output_of_a_command_no_file_no_thought_no_code_goes_out(self):
        self.both("maps", ("user", "Fix this\n```\nOUTPUT-MARK\n```\nplease"),
                  ("assistant", "Here:\n~~~sh\nOUTPUT-MARK\n~~~\nDone"),
                  ("user", "<bash-input>ls</bash-input>"), ("user", "<bash-stdout>OUTPUT-MARK</bash-stdout><bash-stderr></bash-stderr>"),
                  ("user", "<ide_selection>OUTPUT-MARK</ide_selection>And the labels"),
                  ("user", "<system-reminder>OUTPUT-MARK without an end"))
        for service in talks.WRITE:
            [t] = self.read(service)
            self.assertNotIn("OUTPUT-MARK", json.dumps(t))
            self.assertIn("Fix this", t["first"])
            self.assertIn("please", t["first"])
            self.assertIn(("user", "And the labels"), t["said"])

    def test_a_key_is_masked_wherever_the_cut_falls(self):
        for pad in range(380, 560, 9):   # around the seam of a message cut to SAID characters
            self.assertNotIn(KEY[:24], scan.cut("w " * (pad // 2) + KEY + " w" * 4000, scan.SAID), pad)
        self.both("maps", ("user", f"use {KEY}"), ("assistant", f"password={KEY}"), ("user", f"again {KEY}"))
        for service in talks.WRITE:
            self.assertNotIn(KEY[7:20], json.dumps(self.read(service)))

    def test_the_limits(self):
        long = "word " * 20_000
        for n in range(30):
            self.both(f"p{n}", ("user", long), *((who, long) for _ in range(4) for who in ("user", "assistant")), at=NOW - 60 * n - 60)
        for service in talks.WRITE:
            got = self.read(service)
            self.assertLessEqual(len(got), scan.TALKS)
            self.assertLessEqual(max(map(scan.size_of, got)), scan.EACH)
            self.assertLessEqual(sum(map(scan.size_of, got)), scan.ALL)
            self.assertEqual(os.path.basename(got[0]["folder"]), "p0")   # the newest first

    def test_the_time_is_up(self):
        self.both("maps")
        ticks = iter([0, 0.0, 99, 99, 99, 99])
        self.assertEqual(self.read("claude", clock=lambda: next(ticks, 99)), [])

    def test_a_short_one_does_not_say_its_request_twice(self):
        self.both("maps", ("user", "Fix the tiles"))
        for service in talks.WRITE:
            self.assertEqual((self.read(service)[0]["first"], self.read(service)[0]["said"]), ("Fix the tiles", []))

    def test_a_slash_command_is_what_was_typed_after_it(self):
        self.both("maps", ("user", "<command-name>/plan</command-name>\n<command-args>a search by postcode</command-args>"))
        self.assertEqual(self.read("claude")[0]["first"], "a search by postcode")

    def test_a_file_cut_in_the_middle_of_a_line_and_garbage_are_read_as_far_as_they_go(self):
        path = talks.claude(self.home, self.folder("maps"), NOW - DAY, [("user", "Fix the tiles"), ("assistant", "Looking.")])
        with open(path, "ab") as f:
            f.write(b'\xff\xfe{"type":"user"\n[1]\n"user"\n{"type":"user","message":7}\n{"type":"user","mess')
        os.utime(path, (NOW - DAY, NOW - DAY))
        self.assertEqual(self.read("claude")[0]["said"], [("assistant", "Looking.")])

    @unittest.skipUnless(sys.version_info >= (3, 14), "zstd is in the library since 3.14")
    def test_a_cold_codex_conversation_is_unpacked(self):
        from compression import zstd
        path = talks.codex(self.home, self.folder("maps"), NOW - 8 * DAY, [("user", "Fix the tiles")])
        with open(path, "rb") as f:
            packed = zstd.compress(f.read())
        os.remove(path)
        with open(path + ".zst", "wb") as f:
            f.write(packed)
        os.utime(path + ".zst", (NOW - 8 * DAY, NOW - 8 * DAY))
        self.assertEqual(self.folders("codex"), ["maps"])


class NotTheirs(Disk):
    """What is not the person's own conversation."""

    def test_a_hubs_session_in_the_persons_folder(self):
        self.both("maps", ("user", "[hub:m12 from the owner] Fix the tiles"), ("assistant", "Done"))
        self.both("shop-site", ("user", "What does [hub:m12] mean?"))
        for service in talks.WRITE:
            self.assertEqual(self.folders(service), ["shop-site"])

    def test_another_hub_of_the_machine(self):
        other = os.path.join(self.home, ".hub-lab")
        self.both(".hub-lab/workspaces/maps")
        with mock.patch("core.instance.siblings", return_value=[{"state": other}]):
            for service in talks.WRITE:
                self.assertEqual(self.folders(service), [], service)

    def test_a_headless_run_a_subagent_a_working_copy(self):
        talks.claude(self.home, self.folder("maps"), NOW - DAY, [("user", "x")], entrypoint="sdk-cli")
        talks.claude(self.home, self.folder("maps"), NOW - DAY, [("user", "x")], entrypoint="sdk-py")
        talks.claude(self.home, self.folder("maps"), NOW - DAY, [("user", "x")], isSidechain=True)
        talks.claude(self.home, self.folder("maps"), NOW - DAY, [("user", "x")], agentId="a1")
        talks.claude(self.home, self.folder("maps/.claude/worktrees/fix"), NOW - DAY, [("user", "x")])
        for more in ({"source": "exec"}, {"source": "mcp"}, {"source": {"subagent": "review"}}, {"thread": "subagent"},
                     {"parent_thread_id": "1"}, {"thread": "guardian_review"}):
            talks.codex(self.home, self.folder("maps"), NOW - DAY, [("user", "x")], **more)
        talks.codex(self.home, self.folder(".codex/worktrees/ab12/maps"), NOW - DAY, [("user", "x")])
        for service in talks.WRITE:
            self.assertEqual(self.read(service), [], service)
        self.both("maps")
        for service in talks.WRITE:
            self.assertEqual(self.folders(service), ["maps"], service)

    def test_a_subagents_file_deeper_in_the_folder_is_not_looked_at(self):
        path = talks.claude(self.home, self.folder("maps"), NOW - DAY, [("user", "Fix the tiles")])
        deep = os.path.join(path[:-6], "subagents")
        if os.name == "nt":   # past the 260 characters a plain path may have there
            path, deep = ("\\\\?\\" + p for p in (path, deep))
        os.makedirs(deep)
        shutil.copy(path, os.path.join(deep, "11111111-1111-4111-8111-111111111111.jsonl"))
        self.assertEqual(len(self.read("claude")), 1)

    def test_no_words_of_a_person(self):
        self.both("maps", ("user", "<system-reminder>x</system-reminder>"), ("user", "[Request interrupted by user]"), ("assistant", "hello"))
        for service in talks.WRITE:
            self.assertEqual(self.read(service), [])

    def test_a_link_is_not_followed_to_a_file_or_a_folder(self):
        away = os.path.join(self.home, "away")
        real = talks.claude(away, self.folder("maps"), NOW - DAY, [("user", "Fix the tiles")])
        rollout = talks.codex(away, self.folder("maps"), NOW - DAY, [("user", "Fix the tiles")])
        projects, sessions = os.path.join(self.home, ".claude", "projects"), os.path.join(self.home, ".codex", "sessions")
        os.makedirs(os.path.join(projects, "-x"))
        os.makedirs(os.path.join(sessions, "2026", "12", "28"))
        winsafe.symlink(self, os.path.dirname(real), os.path.join(projects, "-y"))
        winsafe.symlink(self, real, os.path.join(projects, "-x", os.path.basename(real)))
        winsafe.symlink(self, rollout, os.path.join(sessions, "2026", "12", "28", os.path.basename(rollout)))
        for service in talks.WRITE:
            self.assertFalse(scan.any_there(service, self.state, NOW, self.env))
        with self.assertRaises(OSError):   # put in the file's place between the look and the reading
            scan._open(os.path.join(projects, "-x", os.path.basename(real)))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no pipes here")
    def test_a_pipe_in_a_files_place_does_not_hang_the_reading(self):
        path = os.path.join(self.home, "11111111-1111-4111-8111-111111111111.jsonl")
        os.mkfifo(path)
        with self.assertRaises(OSError):   # (without O_NONBLOCK the open itself waits for a writer for good)
            scan._open(path)

    def test_a_folder_that_only_begins_like_a_hubs_is_the_persons(self):
        hub = self.folder("hub")
        self.both("hub-website")
        talks.claude(self.home, self.folder("hub/hub-home"), NOW - DAY, [("user", "x")])
        with mock.patch("core.instance.siblings", return_value=[{"state": hub}]):
            self.assertEqual([r["slug"][-11:] for r in scan.listed("claude", self.state, NOW, self.env)], ["hub-website"])
            for service in talks.WRITE:
                self.assertEqual(self.folders(service), ["hub-website"])

    def test_the_persons_claude_folder_under_a_hub_with_one_of_its_own(self):
        self.both("maps")
        self.env.update(CLAUDE_CONFIG_DIR=os.path.join(self.home, ".claude-hub"), HUB_OWNER_CLAUDE_CONFIG_DIR="")
        self.assertEqual(self.folders("claude"), ["maps"])
        work = os.path.join(self.home, ".claude-work")   # or the setting names the person's own folder
        os.rename(os.path.join(self.home, ".claude"), work)
        self.env["CLAUDE_CONFIG_DIR"] = work
        self.assertEqual(self.folders("claude"), ["maps"])

    def test_the_hubs_own_folder_of_a_program_is_not_the_persons(self):
        self.both("maps")
        self.env.update(CODEX_HOME=os.path.join(self.state, "codex-home"), CLAUDE_CONFIG_DIR=os.path.join(self.state, "claude"))
        for service in talks.WRITE:
            self.assertEqual(self.folders(service), ["maps"])


if __name__ == "__main__":
    unittest.main()
