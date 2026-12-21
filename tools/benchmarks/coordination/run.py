"""Check offline by default. Import the selected checkout only inside an isolated run."""
import argparse
import os
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import checks
import protocol as p


def options(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, help="trusted clean Hub checkout")
    parser.add_argument("--case", choices=p.CASES)
    parser.add_argument("--side", choices=["public", "optimized"])
    parser.add_argument("--out", type=Path, help="new, private directory outside the checkout")
    parser.add_argument("--fyi-probe", action="store_true", help="separate synthetic T14 probe")
    parser.add_argument("--paid", action="store_true", help="connect to Codex and incur usage")
    parser.add_argument("--accept-charges", action="store_true")
    parser.add_argument("--codex-home", type=Path)
    parser.add_argument("--codex-bin", type=Path)
    a = parser.parse_args(argv)
    if not argv:
        return None
    if not all([a.source, a.side, a.case, a.out]):
        parser.error("specify --case, --side, --source and --out together")
    paid = [a.paid, a.accept_charges, a.codex_home, a.codex_bin]
    if any(paid) and not all(paid):
        parser.error("paid runs require --paid --accept-charges --codex-home --codex-bin")
    if a.fyi_probe and (a.case != "T14" or a.paid):
        parser.error("the FYI probe is synthetic and separate from measured T14")
    if not sys.flags.isolated or not sys.flags.utf8_mode:
        parser.error("use python -I -B -X utf8 for runs with a checkout")
    return a


def isolate(args):
    args.source = args.source.resolve(strict=True)
    p.require((args.source / "bin/hub").is_file(), "not a Hub tree")
    p.require(not args.out.is_symlink() and not args.out.exists(), "choose a fresh output directory")
    args.out = args.out.resolve()
    for path in (args.source, p.HERE, p.DATA):
        p.require(not args.out.is_relative_to(path), "output inside code")
    if args.paid:
        args.codex_bin = args.codex_bin.resolve(strict=True)
        args.codex_home = args.codex_home.resolve(strict=True)
        p.require(args.codex_bin.is_file() and args.codex_home.is_dir())
        p.require(not args.out.is_relative_to(args.codex_home))
        p.require(not args.codex_home.is_relative_to(args.source))
        p.require(not args.codex_home.is_relative_to(p.HERE))
        p.require(not args.codex_home.is_relative_to(p.DATA))
        p.require((args.codex_home / "auth.json").is_file(), "provide a separate, signed-in test home")
        p.require(not any((args.codex_home / x).exists() for x in
                          ("hooks.json", "config.toml", "AGENTS.md", "AGENTS.override.md", "skills", "plugins")),
                  "use an isolated test home without user configuration, hooks, instructions or plugins")
    args.out.mkdir(mode=0o700)
    for name in ("config", "state", "store", "work", "state/codex-home"):
        (args.out / name).mkdir()
    clean_environment(args.out)


def clean_environment(out):
    keep = "PATH SYSTEMROOT WINDIR COMSPEC SYSTEMDRIVE PATHEXT PROCESSOR_ARCHITECTURE NUMBER_OF_PROCESSORS"
    keep += " PROGRAMFILES PROGRAMFILES(X86) PROGRAMDATA"
    env = {k: v for k, v in os.environ.items() if k.upper() in keep.split()}
    os.environ.clear()
    os.environ.update(env)
    for key in "HOME USERPROFILE TEMP TMP APPDATA LOCALAPPDATA XDG_CONFIG_HOME XDG_DATA_HOME".split():
        os.environ[key] = str(out)
    os.environ.update(HUB_CONFIG_DIR=str(out / "config"), HUB_STATE_DIR=str(out / "state"),
                      CODEX_HOME=str(out / "state/codex-home"), CODEX_SQLITE_HOME=str(out / "store"),
                      HUB_NO_MODEL="1", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
                      GIT_CEILING_DIRECTORIES=str(out), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                      GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="file", GIT_OPTIONAL_LOCKS="0",
                      GIT_AUTHOR_DATE="2025-01-01T00:00:00Z", GIT_COMMITTER_DATE="2025-01-01T00:00:00Z")
    tempfile.tempdir = str(out)
    os.chdir(out / "work")


def main(argv):
    if not __debug__:
        raise SystemExit("use Python without optimization")
    args = options(argv)
    checks.run()
    if args is None:
        return
    isolate(args)
    import workspace
    workspace.protect(args.source, args.out, args.codex_bin)
    workspace.configure(args)
    from driver import Trial
    trial = Trial(args)
    trial.run()


if __name__ == "__main__":
    main(sys.argv[1:])
