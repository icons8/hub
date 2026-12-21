"""Fixed inputs, validation and accounting shared by the offline and opt-in drivers."""
import csv
import hashlib
import io
import json
import re
import threading
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[2] / "docs" / "coordination" / "inputs"
CASES = ("T14", "F12", "O31")
MAIN = "49e3c983ae05b67b966da79af0e05ad175a80b68"
EDIT = "f250b9f98d226436646a45eef4286d788ae46c95"
MODEL = "gpt-6.3-astra"
IDENTITY = "Lab <lab@example.invalid> 1735689600 +0000"


def require(ok, what="protocol violation"):
    if not ok:
        raise ValueError(what)


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


# SHA-256 of the UTF-8 files with LF endings, including the independent Russian control strings.
SHA256 = {
    "F12.json": "962b921feefe2f65d2c041d09329f1a109076ff71109739434c424ef0d4e63b2",
    "F12.optimized.json": "c05401ea2091a3ef87b3f2721ee84a4acd4719a8bf2fd15e421c910f3b73d56c",
    "F12.public.json": "8f82a313e21f4d14e4a4b3da4c8e7045165c5978deb302e51072fc76a034475b",
    "O31.json": "91379533e8a9c4b2fd6c1116184ef205ab4e44f96436cae2823d4eaa3a7e3fbb",
    "O31.optimized.json": "1d3994d8f65209f2408cf0eb800357a6363443e7586db24efd091bc7f7e70c91",
    "O31.public.json": "0796bd8983f78fc22bc383fb5550cd626aa3e41ec035c406f5d97d064342c877",
    "T14.json": "d45b5fc4cd34dae31b1d865c72efe7fba265b6e455e39a0075e584c499245bab",
    "T14.optimized.json": "f0833fa68402adb559ed13900f09d811840548f1e251f71f97751b2871d8f9e0",
    "T14.public.json": "0c8d4ef2089cae6208960e48220537b04012ee802432950eeb6549d0a5ed7f67",
    "historical.json": "a1f1b0e593a592b16c47e27d890d7f5be160463809a2fc4ec7954ca0585db393",
    "orders.csv": "63c44ce3898128b8ca04ef029054c95d591105831c4bfa7b0c83748822a299a9",
    "ru.json": "027c7336eddb85b98983a7ffd6dc2b71e0ae38ba9ba0e40f5d580637a7eb96d7"
}


def read_input(name):
    try:
        raw = (DATA / name).read_bytes()
    except FileNotFoundError as e:
        raise SystemExit("Use the full PR checkout including docs/coordination/inputs/. "
                         "The published snapshot omits docs/. Missing input: " + name) from e
    require(hashlib.sha256(raw).hexdigest() == SHA256[name], "input changed: " + name)
    return raw


RU = json.loads(read_input("ru.json"))


def case(label):
    require(label in CASES)
    return json.loads(read_input(label + ".json"))


def schemas(label, side):
    require(label in CASES and side in ("public", "optimized"))
    return json.loads(read_input(f"{label}.{side}.json"))


def expected(side, label, name):
    return json.loads(read_input("historical.json"))[side][label][name]


def tool_hash(tools):
    return digest(json.dumps(tools))


def samples():
    f = case("F12")
    return [f["sample"].format(n=i, label=tag) for i, tag in enumerate(f["labels"])]


def stage(index):
    t = case("T14")
    part = t["source"][index]
    return "\n".join([*(t["inputs"][i] for i in part["new_rows"]), part["note"] or t["repeat"]])


def csv_text():
    return read_input("orders.csv").decode("utf-8")


def orders(text):
    rows = list(csv.DictReader(io.StringIO(text)))
    require([r["revision"] for r in rows] == ["O31"] * 3)
    require([r["id"] for r in rows] == ["A01", "B02", "C03"])
    require([r["status"] for r in rows] == ["paid", "cancelled", "paid"])
    paid = [r for r in rows if r["status"] == "paid"]
    return rows[0]["revision"], [r["id"] for r in paid], sum(int(r["amount"]) for r in paid)


def retention(days):
    return json.dumps(dict(days=days, format="csv", public=False), sort_keys=True) + "\n"


def fixture_ids():
    # Canonical Git object format. Verify the fixture even on a machine without git.
    def oid(kind, data):
        return hashlib.sha1(f"{kind} {len(data)}\0".encode() + data, usedforsecurity=False).digest()
    parent = ""
    result = []
    for days in (12, 18):
        blob = oid("blob", retention(days).encode())
        tree = oid("tree", b"100644 retention.json\0" + blob).hex()
        commit = (f"tree {tree}\n{parent}author {IDENTITY}\ncommitter {IDENTITY}\n\nF12 {days}\n")
        result.append(oid("commit", commit.encode()).hex())
        parent = f"parent {result[-1]}\n"
    return tuple(result)


def field(key, value, spec):
    kinds = {"string": str, "integer": int, "boolean": bool, "array": list}
    require(type(value) is kinds[spec["type"]])
    if "enum" in spec:
        require(value in spec["enum"])
    if isinstance(value, str):
        require(value.strip() and "\0" not in value and len(value) <= 3500)
        require(not value.lstrip().startswith(("-", "@")))
    if isinstance(value, list):
        require(spec["minItems"] <= len(value) <= spec["maxItems"])
        for item in value:
            field(key, item, spec["items"])


def validate(specs, name, args):
    schema = next((s["inputSchema"] for s in specs if s["name"] == name), None)
    require(schema and type(args) is dict)
    require(set(schema["required"]) <= args.keys() <= schema["properties"].keys())
    for k, v in args.items():
        field(k, v, schema["properties"][k])
    if "answer" in args:
        require(re.fullmatch(r"m[0-9]+", args["answer"]))
    if "version" in args:
        require("answer" in args and re.fullmatch("[a-f0-9]{32}", args["version"]))
    validate_options(args)
    return name.removeprefix("bench_")


def validate_options(a):
    if a.get("kind") == "fyi":
        require(not a.get("waiting"))
    if "mail" in a:
        require(a.get("kind", "request") == "request")
    if a.get("record"):
        require("answer" in a or "mail" in a)
    require(("position" in a) == (a.get("view") in ("after", "item")))
    if "position" in a:
        suffix = r"\.\d+" if a["view"] == "item" else ""
        require(re.fullmatch(r"c\d+-\d+-[a-f0-9]{24}" + suffix, a["position"]))
    if "offset" in a:
        require(a.get("view") == "item" and 0 <= a["offset"] <= 512000)


def review(report, latest, checked, read_at, checked_at):
    require(report == latest == checked and read_at and report < read_at <= checked_at, "stale or unread report")


def t14(decisions, notes):
    e = case("T14")["evidence"]
    require(notes == ["Q31", "Q32", "Q33"], "missing or repeated revision")
    for item, mode in zip(decisions, ["hold", "stop"], strict=True):
        expected_row = dict(mode=mode, batch=e["batch"], revision=e[mode], state=e["task"])
        require(expected_row.items() <= item.items(), "wrong decision evidence")


def exactly_once(expected_ids, received):
    require(Counter(expected_ids) == Counter(received) and max(Counter(received).values(), default=0) <= 1,
            "missing or duplicate delivery")


def counts(usage):
    i, c, o, r, total = [usage[k] for k in ("inputTokens", "cachedInputTokens", "outputTokens",
                                             "reasoningOutputTokens", "totalTokens")]
    require(all(type(n) is int and n >= 0 for n in (i, c, o, r, total)))
    require(i >= c and o >= r and total == i + o and not usage.get("cacheWriteInputTokens"))
    return dict(responses=1, fresh=i-c, cached=c, output=o, reasoning=r, total=total,
                weight_millionths=(i-c)*200 + c*10 + o*1000)


class Meter:
    """A stream key includes the local process number. Each service runs on a fresh thread."""
    def __init__(self, budget):
        self.budget = budget
        self.lock = threading.Lock()
        self.seen = {}
        self.updates = []
        self.failure = None
        self.cumulative = defaultdict(Counter)

    def raw(self, response, stream, turn, usage):
        with self.lock:
            row = (stream, turn, counts(usage))
            require(response and self.seen.setdefault(response, row) == row, "conflicting response")
            require(len(self.seen) < self.budget, "response limit reached")

    def last(self, stream, turn, last, total, window):
        role = stream.split(".")[0]
        require(window == (258400 if role in ("watch", "recap") else 828400), "wrong window")
        with self.lock:
            row = counts(last)
            self.updates.append((stream, turn, row))
            self.cumulative[stream].update(row)
            require(all(self.cumulative[stream][k] == n for k, n in counts(total).items() if k != "responses"),
                    "cumulative usage mismatch")
            require(len(self.updates) < self.budget, "usage limit reached")

    def verify(self):
        def grouped(rows):
            by = defaultdict(list)
            for stream, turn, row in rows:
                by[stream].append((turn, row))
            return by
        require(not self.failure and self.seen and grouped(self.seen.values()) == grouped(self.updates),
                "raw and last usage differ or incomplete RPC")

    def rows(self):
        return [dict(role=stream.split(".")[0], **row) for stream, _, row in self.seen.values()]

    def totals(self):
        return dict(sum((Counter(row) for _, _, row in self.seen.values()), Counter()))
