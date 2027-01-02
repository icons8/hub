"""A Python program started through a shell by mistake (`bash bin/hub-up`) runs no command of its own documentation: to
the shell the docstring is a string in double quotes, and what stands there in backticks or $( ) is executed."""
import tests  # noqa: F401 — hide the machine's settings
import ast
import os
import re
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPAN = re.compile(r"`([^`]*)`|\$\(([^)]*)\)")
# a program that does something, where a command stands; its --help only prints
ACTS = re.compile(r"(?:^|[|;&(])\s*(?:hub|claude|npm|git|gh|kill|pkill|xargs|sed|python3?|ssh-keygen)\b(?!.*--help)", re.S)


def commands(source):
    doc = ast.get_docstring(ast.parse(source), clean=False) or ""
    return [m[0] for m in SPAN.finditer(doc) if ACTS.search(m[1] or m[2] or "")]


class DocstringCommands(unittest.TestCase):
    def test_no_program_has_a_command_in_backticks_in_its_docstring(self):
        self.assertEqual(commands(b'"""Stop: `hub stop`, $(npm i), `a | xargs kill`; `hub --help`, `name`."""'),
                         ["`hub stop`", "$(npm i)", "`a | xargs kill`"])
        names = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, encoding="utf-8", timeout=60)
        if names.returncode:
            self.skipTest("not a git tree")
        found, programs = {}, 0
        for name in filter(None, names.stdout.split("\0")):
            path = os.path.join(ROOT, name)
            if not os.path.isfile(path):
                continue
            with open(path, "rb") as f:
                source = f.read()
            if re.match(rb"#!.*python", source):
                programs += 1
                if got := commands(source):
                    found[name] = got
        self.assertGreater(programs, 50)
        self.assertEqual(found, {}, "write the command without backticks or $( ): 'hub stop'")
