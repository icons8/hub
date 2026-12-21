"""Recompute the archived coordination measurements with the standard library."""
from collections import Counter
from decimal import Decimal
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve().parent
WORK = ("lead", "edit", "qa")
SERVICES = ("watch", "recap")
SOURCES = {k: (k,) for k in (*WORK, "recap")}
SOURCES["watch"] = ("owner_needed", "inject", "decide")
SCENARIOS = ("T14", "F12", "O31")
SIDES = ("public", "primary")
# Independent controls per attempt, in file order. Weight is in millionths.
CONTROLS = {
    # responses, total tokens, weight, unmatched last counters
    "public-T14-1": (53, 726796, 31009280, 0),
    "public-T14-2": (50, 677873, 27157910, 0),
    "public-F12-1": (90, 1434440, 51649540, 0),
    "public-O31-1": (31, 375009, 19643900, 0),
    "public-O31-2": (31, 378738, 18704260, 0),
    "primary-T14-1": (26, 346823, 15645890, 0),
    "primary-F12-1": (40, 575329, 25330590, 0),
    "primary-O31-1": (19, 241804, 11989460, 0),
    "primary-T14-2": (27, 367004, 14767680, 0),
    "primary-F12-2": (38, 552469, 26174900, 0),
    "primary-O31-2": (19, 241963, 12117120, 0),
    "stopped-F12-1": (47, 694984, 24904770, 1),
    "stopped-F12-2": (50, 741603, 25520640, 0),
    "prior-T14-1": (14, 190479, 9536870, 0),
    "prior-T14-2": (10, 140442, 7568070, 1),
    "prior-F12-1": (23, 343453, 13935510, 0),
}
FINISHED = tuple(k for k in CONTROLS if k.split("-")[0] in SIDES)
USAGE = "run ordinal role source turn ms input cached output reasoning total last"
RUNS = ("run duration events ticks tools exec wait reads repeat same failed tool_errors deliveries "
        "markers steers reports recaps errors decisions lag edit_done qa_done lead_final")
METRICS = "calls fresh cached output reasoning total weight".split()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def parse(text, schema):
    lines = text.splitlines()
    fields = schema.split()
    require(text.isascii() and lines and lines[0] == ",".join(fields), "unexpected CSV header")
    for line in lines[1:]:
        row = dict(zip(fields, line.split(","), strict=True))
        require(row["run"] in CONTROLS, "unknown attempt")
        for field in fields:
            if field not in ("run", "role", "source"):
                require(re.fullmatch(r"0|[1-9][0-9]{0,5}", row[field]), "expected unsigned integer")
                row[field] = int(row[field])
        yield row


def verify_turns(group):
    turns = Counter()
    previous = 0
    for row in group:
        role = row["role"]
        require(row["source"] in SOURCES.get(role, ()), "unexpected role or trigger")
        require(previous < row["ms"], "out-of-order response")
        previous = row["ms"]
        current = turns[role]
        advance = row["turn"] - current
        require(advance == 1 or (advance == 0 and current and role in WORK), "invalid turn")
        turns[role] = row["turn"]
        if role in WORK and current == 0:
            require(row["cached"] == 0, "unexpected worker cache on first response")


def verify_counters(name, group):
    for i, row in enumerate(group, 1):
        require(row["ordinal"] == i, "duplicate, missing or unordered response")
        require(row["input"] + row["output"] == row["total"], "inconsistent token total")
        require(row["cached"] <= row["input"], "cache exceeds input")
        require(row["reasoning"] <= row["output"], "reasoning exceeds output")
        require(row["last"] in (0, 1), "invalid last counter flag")
    m = usage(group)
    missing = len(group) - sum(r["last"] for r in group)
    require((m["calls"], m["total"], m["weight"] * 1000000, missing) == CONTROLS[name],
            "recorded totals differ")


def verify_run(run, group):
    name = run["run"]
    require(run["same"] <= run["repeat"] <= run["reads"], "inconsistent read counts")
    require(run["failed"] <= run["reads"] and run["ticks"] > 0, "invalid observation")
    require(0 < run["lag"] <= run["decisions"] < run["lead_final"] < run["duration"],
            "invalid event times")
    require(group[-1]["ms"] <= run["duration"], "response outside measurement")
    require(run["deliveries"] == run["steers"] + turns(group), "delivery count mismatch")
    f12 = "F12" in name
    require(run["markers"] == run["deliveries"] + int(f12), "marker count mismatch")
    require(run["reports"] == 1 + int(f12) + int(name == "public-F12-1"), "report count mismatch")
    if f12:
        require(0 < run["edit_done"] < run["qa_done"] < run["lead_final"], "invalid acceptance times")
    else:
        require(run["edit_done"] == run["qa_done"] == 0, "unexpected closure")
    require(run["errors"] == (2 if name == "public-F12-1" else 0), "host error count mismatch")
    if name.startswith("public-"):
        require(run["recaps"] == sum(x["role"] == "recap" for x in group), "recap count mismatch")
    else:
        require(all(x["role"] != "recap" for x in group), "unexpected recap generation")


def load(sample, meta):
    groups = {k: [] for k in CONTROLS}
    expected = [k for k, controls in CONTROLS.items() for _ in range(controls[0])]
    for name, row in zip(expected, parse(sample, USAGE), strict=True):
        require(name == row["run"], "unexpected attempt order")
        groups[name].append(row)
    for name, group in groups.items():
        verify_turns(group)
        verify_counters(name, group)
    runs = {}
    for name, row in zip(FINISHED, parse(meta, RUNS), strict=True):
        require(name == row["run"], "unexpected run order")
        verify_run(row, groups[name])
        runs[name] = {k: v for k, v in row.items() if k != "run"}
    return groups, runs


def usage(rows):
    fresh = sum(x["input"] - x["cached"] for x in rows)
    cached = sum(x["cached"] for x in rows)
    output = sum(x["output"] for x in rows)
    reasoning = sum(x["reasoning"] for x in rows)
    weight = Decimal(200 * fresh + 10 * cached + 1000 * output) / 1000000
    return dict(calls=len(rows), fresh=fresh, cached=cached, output=output,
                reasoning=reasoning, total=fresh + cached + output, weight=weight)


def turns(rows):
    return len({(x["role"], x["turn"]) for x in rows if x["role"] in WORK})


def measures(rows, run):
    services = [r for r in rows if r["role"] in SERVICES]
    tally = Counter(x["source"] for x in rows)
    return dict(**usage(rows), **run, turns=turns(rows), seconds=Decimal(run["duration"]) / 1000,
                worker_calls=len(rows) - len(services), watch=tally["owner_needed"] + tally["decide"] + tally["inject"],
                recap=tally["recap"], checks=tally["owner_needed"], urgency=tally["inject"],
                diagnostics=tally["decide"], first_cache=sum(x["cached"] for x in services))


def combine(items, operation=sum):
    return {k: operation([a[k] for a in items]) for k in items[0]}


def means(items):
    return combine(items, lambda xs: Decimal(sum(xs)) / len(xs))


def matching(data, side, case):
    return [v for k, v in data.items() if k.startswith(f"{side}-{case}-")]


def normalized(data, side):
    return combine([means(matching(data, side, case)) for case in SCENARIOS])


def fmt(value):
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    return str(value)


def saving(old, new):
    if not old:
        return "n/a"
    return f"{Decimal(old - new) * 100 / old:.2f}%"


def table(title, header, rows):
    lines = [f"## {title}", "", "| " + " | ".join(header.split()) + " |",
             "|" + "---|" * len(header.split())]
    for row in rows:
        lines.append("| " + " | ".join(map(fmt, row)) + " |")
    return "\n".join(lines)


def values(m, keys=METRICS):
    return [m[k] for k in keys]


def scenario_tables(data):
    spread = []
    summary = []
    for case in SCENARIOS:
        sides = [matching(data, side, case) for side in SIDES]
        for side, points in zip(SIDES, sides):
            spread.append([case, side, len(points), "mean", *values(means(points)), means(points)["seconds"]])
            if len(points) > 1:
                span = combine(points, lambda xs: max(xs) - min(xs))
                spread.append([case, side, len(points), "range", *values(span), span["seconds"]])
        summary.append((case, *map(means, sides)))
    both = [combine([means(matching(data, side, case)) for case in ("T14", "O31")]) for side in SIDES]
    summary.append(("T14 + O31", *both))
    summary.append(("Sum of means", *(normalized(data, side) for side in SIDES)))
    deltas = []
    for case, before, after in summary:
        for metric in ("calls", "total", "weight", "seconds"):
            old, new = before[metric], after[metric]
            deltas.append([case, metric, old, new, old - new, saving(old, new)])
    return [table("Completed scenarios", "Case Metric Public Primary Difference Reduction", deltas),
            table("Scenario means and observed ranges",
                  "Case Hub n Statistic Calls Fresh Cached Output Reasoning Tokens Weight Seconds", spread)]


def breakdown(data):
    old, new = [normalized(data, s) for s in SIDES]
    fields = METRICS + ["seconds", "worker_calls", "watch", "checks", "urgency", "diagnostics", "recap",
                        "turns", "steers", "tools", "exec", "wait", "reads", "repeat", "same", "failed", "tool_errors",
                        "deliveries", "markers", "reports", "events", "ticks", "recaps", "errors",
                        "decisions", "lag", "first_cache"]
    for row in (old, new):
        row["first_cache_as_fresh"] = row["weight"] + Decimal(190 * row["first_cache"]) / 1000000
    changes = [[k, old[k], new[k], old[k] - new[k], saving(old[k], new[k])] for k in fields + ["first_cache_as_fresh"]]
    for k, factor in (("fresh", 200), ("cached", 10), ("output", 1000)):
        a, b = [m[k] * factor / 1000000 for m in (old, new)]
        changes.append([k + "_weight", a, b, a - b, saving(a, b)])
    return table("Sum of scenario means", "Metric Public Primary Difference Reduction", changes)


def role_tables(groups):
    summaries, detail = [], []
    roles = {role: (role,) for role in (*WORK, *SERVICES)}
    for role, included in {**roles, "workers": WORK, "services": SERVICES}.items():
        data = {n: usage([x for x in groups[n] if x["role"] in included]) for n in FINISHED}
        before, after = [normalized(data, side) for side in SIDES]
        row = [role]
        for k in ("calls", "total", "weight"):
            row += [before[k], after[k], before[k] - after[k], saving(before[k], after[k])]
        summaries.append(row)
        for name, m in data.items():
            if m["calls"] and role in roles:
                detail.append([name, role, *values(m)])
    header = "Role Calls-Public Calls-Primary Fewer Reduction Tokens-Public Tokens-Primary Fewer Reduction"
    return [table("Role contributions to the sum of means", header + " Weight-Public Weight-Primary Lower Reduction", summaries),
            table("Completed runs by role", "Run Role Calls Fresh Cached Output Reasoning Tokens Weight", sorted(detail))]

def slices(groups, runs):
    result = []
    for name in FINISHED:
        if "F12" not in name:
            continue
        rows = groups[name]
        for field in ("edit_done", "qa_done", "lead_final"):
            tail = [x for x in rows if x["ms"] > runs[name][field]]
            result.append([name, "after " + field, *values(usage(tail))])
        for role, turn in (("edit", 3), ("qa", 2)):
            handoff = [x for x in rows if x["role"] == role and x["turn"] == turn]
            result.append([name, role + " handoff", *values(usage(handoff))])
        diagnostic = [x for x in rows if x["source"] == "decide"]
        result.append([name, "Watch diagnostic", *values(usage(diagnostic))])
    return table("Overlapping F12 slices", "Run Scope Calls Fresh Cached Output Reasoning Tokens Weight", result)


def inventory(groups):
    rows = []
    for label in (*SIDES, "stopped", "prior"):
        attempts = [g for k, g in groups.items() if k.startswith(label + "-")]
        points = [x for group in attempts for x in group]
        rows.append([label, len(attempts), *values(usage(points)), sum(x["last"] for x in points)])
    return table("Raw inventory across unequal samples",
                 "Group Attempts Calls Fresh Cached Output Reasoning Tokens Weight Matched-last", rows)


def run_tables(groups, data):
    measures_by_run = [[k, *values(m), m["seconds"]] for k, m in data.items()]
    trios = []
    for number in ("1", "2"):
        trio = [v for k, v in data.items() if k.startswith("primary-") and k.endswith(number)]
        sums = combine(trio)
        trios.append(sums)
        measures_by_run.append(["primary trio " + number, *values(sums), sums["seconds"]])
    span = combine(trios, lambda xs: max(xs) - min(xs))
    measures_by_run.append(["primary trio mean", *values(means(trios)), means(trios)["seconds"]])
    measures_by_run.append(["primary trio range", *values(span), span["seconds"]])
    fields = "turns steers worker_calls checks urgency diagnostics recap first_cache events ticks".split()
    actions = "tools exec wait reads repeat same failed tool_errors deliveries markers reports recaps errors decisions lag".split()
    incomplete = [[k, *values(usage(rows)), sum(r["last"] for r in rows), rows[-1]["ms"]]
                  for k, rows in groups.items() if k not in FINISHED]
    return [
        table("Completed runs and observed trios", "Run Calls Fresh Cached Output Reasoning Tokens Weight Seconds",
              measures_by_run),
        table("Turns and services", "Run " + " ".join(fields), [[k, *values(v, fields)] for k, v in data.items()]),
        table("Tools and delivery", "Run " + " ".join(actions), [[k, *values(v, actions)] for k, v in data.items()]),
        table("Excluded attempts", "Run Calls Fresh Cached Output Reasoning Tokens Weight Matched-last Last-response-ms",
              incomplete),
    ]


def render(groups, runs):
    data = {n: measures(groups[n], runs[n]) for n in FINISHED}
    sections = ["# Historical coordination measurements",
                "[Method, definitions and limitations](README.md). Positive differences mean lower use on primary.",
                *scenario_tables(data), breakdown(data), *run_tables(groups, data), *role_tables(groups),
                slices(groups, runs), inventory(groups)]
    return "\n\n".join(sections) + "\n"


def main():
    sample = (HERE / "responses.csv").read_text(encoding="ascii")
    meta = (HERE / "runs.csv").read_text(encoding="ascii")
    result = render(*load(sample, meta))
    expected = (HERE / "TABLES.md").read_text(encoding="utf-8")
    require(result == expected, "recomputed tables differ from TABLES.md")
    print(result, end="")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError):
        sys.exit("Historical measurement check failed. Check the two CSV files and TABLES.md.")
