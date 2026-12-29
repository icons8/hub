#!/usr/bin/env python3
"""The color ratchet of the page: colors written by value may go, not come.

A color of the page has a name in modules/web/static/css/tokens.css (Clean's values: modules/web/static/clean/palette.css);
a rule reads the name, so a theme and a change of the palette reach it. A color written by value (`#e5484d`,
`rgb(0 0 0 / .2)`, `white`) stays as it is, most often in the dark scheme too; one with a value for each scheme
(`light-dark(#fff, #111)`) belongs in the same two files. The page still has some of both; tools/page_colors.json records
them by file and value, and tests/test_page_colors.py fails on one that is not there.

What is read: the CSS, JS and HTML of modules/web, the bundled plugins too (not vendor/ and not NAMES, the two files where
colors get their names). In CSS a color counts in a declaration, a fallback of var() too: the page's files are served
together, so its names are always defined. It does not count in a mask (there it means opacity) or in a color made of
another one (`oklch(from var(--primary) …)`). In JS and HTML a color counts inside a string; a word (`white`) only where a
property or an attribute is named next to it. Not read: SVG files, a url(…), the styles the server's Python writes.

A new color never goes into the record: read a token, or, when no token has the meaning, add one to NAMES. After a removal
or a move to another file `python3 tools/page_colors.py --update` rewrites the record; it refuses while there is a new color.
"""
import argparse
import json
import os
import re
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASELINE = os.path.join(ROOT, "tools", "page_colors.json")
WEB = "modules/web"
NAMES = ("modules/web/static/css/tokens.css", "modules/web/static/clean/palette.css")
SKIP = ("vendor", "__pycache__")
UPDATE = "`python3 tools/page_colors.py --update`"
# what a property paints -> the tokens for it, named in the failure
ROLES = ((re.compile(r"background"), r"--background-\w+-[\w-]+"), (re.compile(r"border|outline|column-rule"), r"--border-\w+-[\w-]+"),
         (re.compile(r"box-shadow"), r"--shadow-\w+"), (re.compile(r"fill|stroke"), r"--icon-\w+-[\w-]+"),
         (re.compile(r"color|caret-color|text-decoration"), r"--text-(?:base|neutral|primary|positive|warning|danger)-[\w-]+"))

FUNCTION = r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\((?:[^()]|\([^()]*\))*\)"
HEX = r"#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})(?![\w-])"
WORDS = """aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood cadetblue
chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey
darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray
darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia
gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki lavender
lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey lightpink
lightsalmon lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen magenta
maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise
mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid
palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red
rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey snow
springgreen steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen""".split()
COLOR = re.compile(rf"{FUNCTION}|{HEX}", re.I)
COLOR_OR_WORD = re.compile(rf"{FUNCTION}|{HEX}|(?<![\w-])(?:{'|'.join(WORDS)})(?![\w-])", re.I)
DECLARATION = re.compile(r"(?<![\w-])(--[\w-]+|-?[a-z][a-z-]*)\s*:\s*([^;{}]+)(?=[;}]|\Z)", re.I)
MASK = re.compile(r"(?:-webkit-)?mask(?:-|$)", re.I)
# a word is a color only where a color can stand: `animation: gold 1s` and `font-family: Tan` have none
PAINT = re.compile(r"--|(?:.*-)?color$|background|border|outline|box-shadow|text-shadow|filter$|fill$|stroke$|text-decoration|column-rule", re.I)
STRING = re.compile(r"\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`|//[^\n]*|/\*.*?\*/|<!--.*?-->"
                    # a regular expression: a quote inside it opens no string
                    r"|(?:(?<=[(,=:\[!&|?{;])|(?<==>)|(?<=\breturn))\s*/(?![*/])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/", re.S)
SELECTOR = re.compile(r"(?:\$|\b(?:querySelector(?:All)?|closest|matches))\(\s*$")   # `$("#add")` finds an element
NUMBER = re.compile(r"#\d{3,8}")   # "see #294" is a number; "#000" alone in its string is a color
# in a script: `color: ` or `fill="` inside the string before the color; `.style.color = `, `setAttribute("fill", ` and
# `setProperty("--x", ` in the code before the string
IN_STRING = re.compile(r"(?<![\w-])(-{0,2}[a-z][\w-]*)\s*:[^;:{}]*$|(?<![\w-])(fill|stroke|color|stop-color|flood-color)=\\?[\"']$", re.I)
SET_BY = re.compile(r"\.style\.(\w+)\s*=\s*$|setAttribute\(\s*[\"'](fill|stroke|color|stop-color|flood-color)[\"']\s*,\s*$"
                    r"|setProperty\(\s*[\"']([\w-]+)[\"']\s*,\s*$")


def _value(text):
    return re.sub(r"\s+", " ", text).strip().lower()


def _made_of_another(color):
    return "var(" in color or re.search(r"\(\s*from\s", color)


def _blank(m):
    """What a match held, as empty lines: the lines after it keep their numbers."""
    return " " + "\n" * m.group(0).count("\n")


def css_places(text):
    """[(property, color, line)] a stylesheet writes by value, in order."""
    text = re.sub(r"/\*.*?\*/", _blank, text, flags=re.S)
    text = re.sub(r"url\((?:\"[^\"]*\"|'[^']*'|[^)]*)\)|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'", _blank, text)
    out = []
    for m in DECLARATION.finditer(text):
        name, value = m.group(1).lower(), re.sub(r"--[\w-]+", lambda v: " " * len(v.group(0)), m.group(2))
        if MASK.match(name):
            continue
        for c in (COLOR_OR_WORD if PAINT.match(name) else COLOR).finditer(value):
            if not _made_of_another(m.group(2)[c.start():c.end()]):
                out.append((name, _value(c.group(0)), text.count("\n", 0, m.start(2) + c.start()) + 1))
    return out


def _property_of(before, body, at):
    """The property a color in a script's string is for, "" when the text does not tell. before — the code in front of the
    string, body — the string, at — where in it the color starts."""
    inside = IN_STRING.search(body[:at])
    if inside:
        return (inside.group(1) or inside.group(2)).lower()
    code = SET_BY.search(before)
    name = (code.group(1) or code.group(2) or code.group(3)) if code else ""
    return re.sub(r"[A-Z]", lambda c: "-" + c.group(0).lower(), name).lower()


def string_places(text):
    """[(property or "", color, line)] inside the strings of a JS or HTML file, in order. A word (`white`) and a number
    (`#000`, or is it issue 000?) count where the text says that a color is meant: a property, an attribute."""
    out = []
    for s in STRING.finditer(text):
        if s.group(0)[0] not in "\"'`":
            continue   # a comment, a regular expression
        body, before = s.group(0)[1:-1], text[max(0, s.start() - 80):s.start()]
        if SELECTOR.search(before):
            continue
        for m in COLOR_OR_WORD.finditer(body):
            prop, found = _property_of(before, body, m.start()), m.group(0)
            apart = COLOR.fullmatch(found) and (found == body.strip() or (
                not NUMBER.fullmatch(found) and (not m.start() or body[m.start() - 1] in " :(,")))
            if (PAINT.match(prop) or apart) and not MASK.match(prop) and not _made_of_another(found):
                out.append((prop, _value(found), text.count("\n", 0, s.start() + 1 + m.start()) + 1))
    return out


def places(rel, text):
    return (css_places if rel.endswith(".css") else string_places)(text)


def measure(root=ROOT):
    """{path: {color: how many times}} of the page's files that write a color by value."""
    out = {}
    for folder, dirs, names in os.walk(os.path.join(root, *WEB.split("/"))):
        dirs[:] = [d for d in dirs if d not in SKIP]
        for n in names:
            path = os.path.join(folder, n)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            if not n.endswith((".css", ".js", ".mjs", ".html")) or rel in NAMES:
                continue
            with open(path, encoding="utf-8") as f:
                found = Counter(color for _, color, _ in places(n, f.read()))
            if found:
                out[rel] = dict(found)
    return out


def load(path=None):
    with open(path or BASELINE, encoding="utf-8") as f:
        return json.load(f)


def save(found, path=None):
    """One color per line, sorted: two branches that touch different ones merge without a conflict."""
    files = [f" {json.dumps(rel)}: {{\n" + ",\n".join(f"  {json.dumps(c)}: {n}" for c, n in sorted(colors.items())) + "\n }"
             for rel, colors in sorted(found.items())]
    with open(path or BASELINE, "w", encoding="utf-8", newline="\n") as f:
        f.write("{\n" + ",\n".join(files) + "\n}\n")


def _more(a, b):
    """[(path, color, how many more a has than b)]"""
    return [(rel, c, n - b.get(rel, {}).get(c, 0)) for rel, colors in sorted(a.items()) for c, n in sorted(colors.items())
            if n > b.get(rel, {}).get(c, 0)]


def _read(rel, root):
    try:
        with open(os.path.join(root, *rel.split("/")), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _same(color):
    """One spelling for the ways to write a color: `white` and `#fff` are `#ffffff`."""
    color = {"white": "#fff", "black": "#000"}.get(color, color)
    return "#" + "".join(c * 2 for c in color[1:]) if re.fullmatch(r"#[0-9a-f]{3,4}", color) else color


def _tokens(root):
    """[[(token, its value)] of each file of NAMES]"""
    return [re.findall(r"(--[\w-]+)\s*:\s*([^;{}]+)", re.sub(r"/\*.*?\*/", " ", _read(n, root), flags=re.S)) for n in NAMES]


def _fitting(props, tokens):
    """The tokens for what these properties paint."""
    fit = [names for paints, names in ROLES if any(map(paints.match, props))]
    return sorted({name for name, _ in tokens if any(re.fullmatch(f, name) for f in fit)})


def advice(rel, color, root=ROOT):
    """(lines, what to read instead): the tokens with this very value, and the ones for the properties the color stands in."""
    used = [(prop, line) for prop, c, line in places(rel, _read(rel, root)) if c == color]
    names = _tokens(root)
    same = sorted({name for part in names for name, value in part if _same(_value(value)) == _same(color)})
    listed = _fitting([p for p, _ in used], names[0])
    say = (f"read a token instead, var(--…): {', '.join(listed) or '--background-*, --text-*, --icon-* or --border-* by what it paints'}"
           + (f" (the same value today: {', '.join(same)})" if same else "")
           + f"; none has this meaning — add one to {NAMES[0]} (its value in Clean: {NAMES[1]})")
    return ", ".join(str(line) for _, line in used), say


def compare(now, base, root=ROOT):
    """(new colors, records the tree does not use), a line each. A color that left one file for another is a move: only the
    record is behind."""
    gone = Counter()
    for _, color, n in _more(base, now):
        gone[color] += n
    new = []
    for rel, color, n in _more(now, base):
        paid = min(n, gone[color])
        gone[color] -= paid
        if n > paid:
            lines, say = advice(rel, color, root)
            new.append(f"{rel}: `{color}` is a new color written by value (the file has it on line {lines}); {say}")
    return new, [f"{rel}: `{color}` is recorded and no longer there; rewrite the record: {UPDATE}" for rel, color, _ in _more(base, now)]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--update", action="store_true", help="rewrite the record after a removal or a move (refused while there is a new color)")
    p.add_argument("--init", action="store_true", help="write the first record (refused when there is one)")
    a = p.parse_args(argv)
    now = measure()
    if a.init:
        if os.path.exists(BASELINE):
            print(f"{os.path.relpath(BASELINE, ROOT)} exists: --update rewrites it after a removal; a new color reads a token")
            return 2
        save(now)
        return 0
    new, stale = compare(now, load())
    if a.update and not new:
        save(now)
        print(f"recorded: {sum(sum(c.values()) for c in now.values())} colors in {len(now)} files")
        return 0
    for line in new + stale:
        print(line)
    return 1 if new or stale else 0


if __name__ == "__main__":
    sys.exit(main())
