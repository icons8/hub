"""What the site demo may not carry (spec d3646897 §3.3, §3.4), taken out of the recording before it becomes a pack:

- the account pool: the owner keeps it out of the demo whole — the `pool` field of the engines, the pool's own sections
  of the snapshot and every page string about it;
- the stand's own places: its temporary folders and its local addresses;
- the core's words to a session under the owner's comment on a file (the visitor sees the comment as written);
- this machine's names (the OS user, the host, the live hub's name, the git name) and the forms publishing refuses —
  the same check as the README shots (tools/dev/readme_demo.py); anything found stops the build."""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools", "dev"))

POOL = re.compile(r"(?<![a-z])pool|free account|spare account", re.I)
SECTIONS = ("accounts", "account", "codex_pool")   # the pool's own sections of the snapshot (null in a build without it)
LOCAL = re.compile(r"https?://(?:127\.0\.0\.1|localhost)(?::\d+)?")
HOME = "/home/x/hub"
STORY = "/work"
PRODUCT = {"hub-core"}
# the signature of an item of CHANGES.md from someone's PR: "thanks: @login, @login"
THANKS = re.compile(r"(?<![a-z])thanks:\s*@[a-z0-9-]+(?:,\s*@[a-z0-9-]+)*(?![\w@/-]|\.\w)", re.I)


CLAUSE = re.compile(r"(?<=[.;:,])\s+")


def scrub(s):
    """A text without its clauses about the pool (a hint that also names the pool keeps the rest of what it says)."""
    if not POOL.search(s):
        return s
    kept = [c for c in CLAUSE.split(s) if not POOL.search(c)]
    return " ".join(kept).rstrip(",;: ")


def _session_tails():
    """What the core adds after the owner's comment on a file for the session to read (modules/files/server.py FIRST and
    AGAIN: where the turn's result shows, the comment's scope) — in English, as the session reads it."""
    with open(os.path.join(ROOT, "i18n", "en.json"), encoding="utf-8") as f:
        en = json.load(f)
    return tuple(en[k].split("{text}", 1)[1] for k in ("core.files.comment", "core.files.reply"))


TAILS = _session_tails()


def spoken(s):
    """The owner's comment on a file as the owner wrote it: the core's words to the session after it are not the story,
    and the file's path in the core's line above the words is plain text (the owner's words are not markdown: its
    backticks would show as they are); the words themselves stay as written."""
    for tail in TAILS:
        i = s.find(tail)
        if i >= 0:
            head, sep, words = s[:i].partition("\n\n")
            return re.sub(r"`([^`\n]+)`", r"\1", head) + sep + words
    return s


def deep(value):
    """Every text inside a value scrubbed; keys named after the pool dropped."""
    if isinstance(value, str):
        return spoken(scrub(value))
    if isinstance(value, list):
        return [deep(v) for v in value]
    if isinstance(value, dict):
        return {k: deep(v) for k, v in value.items() if not POOL.search(k)}
    return value


def strings(catalog):
    """The page strings without the pool: its own strings go (the key names it), others lose the clause about it."""
    out = {}
    for k, v in catalog.items():
        if POOL.search(k):
            continue
        v = deep(v)
        if v != "":
            out[k] = v
    return out


def snapshot(section_map):
    """A snapshot or a patch without the pool: no pool sections, no `pool` fields, no words about it."""
    return deep({k: (None if k in SECTIONS else v) for k, v in section_map.items()})


def real_home():
    """The user's own home, whatever the environment says (a test run gives HOME a temporary folder)."""
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_dir
    except (ImportError, KeyError, AttributeError):
        return os.path.expanduser("~")


def text(s, work):
    """A recorded text with the stand's places replaced: its folders by a neutral path, its addresses by none, and the
    machine's own home (the programs a stand names: its Python, a package tool) by a neutral one."""
    if work:
        # both names of the stand's folder, the longer first: on macOS /var/… is inside /private/var/…, and the shorter
        # one taken first leaves "/private" in front of the neutral path
        places = sorted({work, os.path.realpath(work)}, key=len, reverse=True)
        # the story's folders (/work/<name>: tools/sitedemo/stand.py projects) first, then the rest of the stand's
        for w in places:
            s = re.sub(re.escape(w) + r"/[^/\"]+/stand-[^/\"]+/work(?![\w.-])", STORY, s)
        for w in places:
            s = s.replace(w, HOME)
    # the longest first: the tree inside the home, the interpreter's folder, then the home itself
    for real, neutral in ((ROOT, "/opt/hub"), (os.path.dirname(os.path.dirname(sys.executable)), "/usr"),
                          (real_home(), "/home/x"), (os.path.expanduser("~"), "/home/x")):
        if len(real) > 1:
            s = s.replace(real, neutral)
    return LOCAL.sub("", s)


URL = re.compile(r"https?://([a-z0-9-]+(?:\.[a-z0-9-]+)+)", re.I)
RESERVED = ("example", "test", "invalid", "localhost", "local")
# a tailnet's addresses (the shared address space of RFC 6598): a machine of this team, never the demo's
TAILNET = re.compile(r"(?<![\d.])100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}(?![\d])")


def company_domains():
    """The company's own domains: those of the addresses in a build's embed (embed/<name>/, the build's servers: its
    hub-connect, its statistics) that the open tree never names. Read from the embed itself — no company address is
    written here; no embed (the open tree) — none."""
    import subprocess
    found = set()
    for top, dirs, names in os.walk(os.path.join(ROOT, "embed")):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in names:
            try:
                with open(os.path.join(top, name), encoding="utf-8", errors="ignore") as f:
                    found |= {h.lower() for h in URL.findall(f.read())}
            except OSError:
                continue
    if not found:
        return set()
    tree = subprocess.run(["git", "grep", "-ohIE", r"https?://[a-zA-Z0-9.-]+"], cwd=ROOT, capture_output=True,
                          text=True).stdout
    domain = lambda h: ".".join(h.split(".")[-2:])   # noqa: E731
    public = {domain(h.lower()) for h in URL.findall(tree)}
    return {domain(h) for h in found if domain(h) not in public and h.split(".")[-1] not in RESERVED}


def check(blob, domains=None):
    """The names of this machine, the forms publishing refuses, the company's own addresses (company_domains) and a
    tailnet's, found in the pack's text; [] — clean. A contributor's signature (THANKS) is not a name of this machine."""
    from readme_demo import FLEET_WORDS, forbidden, live_names
    # the product's own folder names (`~/.hub-core`, `~/.config/hub-core` in the page's help texts) are not a name of
    # this machine even when its hub is called so
    names = {n for n in live_names() if n and len(n) > 2 and n.lower() not in FLEET_WORDS | PRODUCT}
    found = forbidden(blob, ())
    found += [f for f in forbidden(THANKS.sub("thanks", blob), names) if f not in found]
    if POOL.search(blob):
        found.append(f"the account pool: {POOL.search(blob).group(0)!r}")
    return found + addresses(blob, company_domains() if domains is None else domains)


def addresses(blob, domains):
    """The company's own addresses (a host of `domains`) and a tailnet's found in a text; [] — none."""
    found = []
    for d in sorted(domains):
        got = re.search(r"[a-z0-9.-]*(?<![a-z0-9-])" + re.escape(d) + r"(?![a-z0-9-])", blob, re.I)
        if got:
            found.append(f"a company address: {got.group(0)!r}")
    if TAILNET.search(blob):
        found.append(f"a tailnet address: {TAILNET.search(blob).group(0)!r}")
    return found


def pack_text(pack):
    return json.dumps(pack, ensure_ascii=False)
