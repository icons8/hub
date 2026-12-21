# Coordination benchmarks

This driver exercises the three workloads used for the [historical comparison](results/README.md).
The tasks use invented data. T14 exercises changes during an active QA turn, F12 exercises
acceptance of a particular Git result, and O31 checks a small calculation with one clarification.

## Start offline

Use a full PR checkout with [the input files](../../../docs/coordination/inputs/README.md).
`tools/publish.sh` omits `docs/` from the published snapshot. All scenario commands, including
the offline checks, read these files. The historical recount works independently of `docs/`.

Run from the checkout root with Python 3.12 or later. These two commands need only the standard library.
The first command reads the fixtures, checks the protocol and exercises rejection cases in memory.
The second recomputes the archived observations from the published tables. Neither invokes Git, a Hub,
a browser, a model or a network service.

```sh
python -I -B -X utf8 tools/benchmarks/coordination/run.py
python -I -B -X utf8 tools/benchmarks/coordination/results/recount.py
```

[Original inputs](../../../docs/coordination/inputs/) include the exact Russian task text, source rows, ordered stages,
decision instructions and dynamic tool schemas. [English translation](TRANSLATION.md) is for review.
Translating the prompts at runtime would change the experiment. [Protocol and review criteria](PROTOCOL.md)
describe the timing, branch fixture, accounting and known quality limitations.

## Exercise both sides without a model

Use the same driver for both trees. A source tree is **trusted executable code**. Use two clean checkouts
of the public base and the proposed change, or the same checkout of the port with the setting off and on.
The public base of this port is `a4d687ef7c985ec51a4b61299298655996a5bc01`. Use a short local path
and Git with SHA-1 repository support. Run sequentially. Every output directory must be new, outside
the checkout, with a private existing parent directory. Replace the example paths as needed. For a
comparison, capture the [revision evidence](#pin-the-source-and-driver) around **each** command.

```sh
python -I -B -X utf8 tools/benchmarks/coordination/run.py --source ../base --side public --case T14 --out ../public-t14
python -I -B -X utf8 tools/benchmarks/coordination/run.py --source ../base --side public --case F12 --out ../public-f12
python -I -B -X utf8 tools/benchmarks/coordination/run.py --source ../base --side public --case O31 --out ../public-o31
python -I -B -X utf8 tools/benchmarks/coordination/run.py --source . --side optimized --case T14 --out ../port-t14
python -I -B -X utf8 tools/benchmarks/coordination/run.py --source . --side optimized --case F12 --out ../port-f12
python -I -B -X utf8 tools/benchmarks/coordination/run.py --source . --side optimized --case O31 --out ../port-o31
```

`--side` selects the expected protocol, tool schemas, isolated Hub configuration and Codex host mode.
The driver checks the actual startup flags. On the port it sets `coordination_efficiency` to false or true
inside the new run directory. The latter uses paired summaries. It never writes to the selected checkout.
The historical primary tree also needs pair mode selected explicitly on the test host.

These runs use the selected Hub's event reducer, host formatting, CLI and Git worktrees. They supply
scripted actors, deterministic Watch actions where needed, virtual T14 delays and in-memory RPC.
No Codex binary, sign-in or installed Hub is needed. Synthetic tokens, checks and timings are excluded
from the reported measurements. A failed gate returns a nonzero exit. The output shows how many roles
matched both historical instruction and tool hashes. A difference on another tree is a useful result.

For a separate delivery regression, append `--fyi-probe` to a synthetic T14 command and choose a new output
directory. This adds one explicit FYI after Q32. On the port with default FYI settings it travels with the
next ordinary question and should cause no independent input. The original task still requires two decisions.
None of the four historical T14 runs selected FYI for either request.

### Pin the source and driver

The run directory also holds private logs. Keep its revision evidence locally alongside it.
The following POSIX shell example binds one trial to a clean source checkout and the checkout
containing this driver. Use a different label for each invocation. The `public` side below runs
against the checkout in `../base`. For the port use the port checkout and `optimized`.
Run in a private directory tree. Avoid making changes to either checkout during a trial.

```sh
set -eu
umask 077
src=../base
case_id=T14
side=public
out=../public-t14-first
mkdir "$out.evidence"
snapshot() {
    git --no-optional-locks -C "$1" rev-parse HEAD 'HEAD^{tree}' > "$2.rev"
    git --no-optional-locks -C "$1" status --porcelain=v1 --untracked-files=all > "$2.status"
    git --no-optional-locks -C "$1" ls-files --stage > "$2.files"
    test ! -s "$2.status"
}
snapshot "$src" "$out.evidence/source-before"
snapshot . "$out.evidence/driver-before"
rc=0
python -I -B -X utf8 tools/benchmarks/coordination/run.py --source "$src" --side "$side" --case "$case_id" --out "$out" || rc=$?
snapshot "$src" "$out.evidence/source-after"
snapshot . "$out.evidence/driver-after"
for tree in source driver; do
    for data in rev status files; do
        cmp "$out.evidence/$tree-before.$data" "$out.evidence/$tree-after.$data"
    done
done
python -I -B -c 'from pathlib import Path; import hashlib,sys; print(hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest())' "$out/trial.json" > "$out.evidence/trial.sha256"
exit "$rc"
```

The two lines of each `.rev` are the commit and tree IDs. The file manifests list the paths, modes
and Git blob IDs in the clean index. On Windows the same three Git commands work with explicit paths
and file redirection. Use `Get-FileHash -Algorithm SHA256` for the local trial digest. Require both
status files empty and all before/after records identical. A missing result or changed checkout disqualifies
the run. For paid repetitions add the explicit arguments below only to the driver invocation. Keep
the command with the evidence using variables for local paths. Never publish local account paths or logs.

## Optional paid experiment

**This sends prompts, tool replies, generated text and service inputs to the Codex provider and consumes
the tester's allowance.** Run it only by deliberate choice, on an isolated machine or disposable user account
with no personal projects, user instructions, hooks, connectors or secrets in scope. Use a trusted native
Codex executable that supports the app-server methods and fields used by [rpc.py](rpc.py).
Use a separate, already signed-in test `CODEX_HOME` outside the source and output trees. Supply both paths
explicitly. Do not copy credentials into this package. The harness checks the presence of the sign-in file,
never reads or copies it, and passes the supplied path only to Codex. Codex may update its own test home.
Use an ordinary ChatGPT subscription with no available credits. If model, effort, context window, billing,
hook trust or account checks fail, stop and retain the incomplete run separately.

Only the combination of `--paid`, `--accept-charges`, `--codex-home` and `--codex-bin` enables this path.
There is no automatic paid suite or retry. These examples use shell variables pointing to the tester's
own dedicated paths for a single workload.

```sh
python -I -B -X utf8 tools/benchmarks/coordination/run.py --source ../base --side public --case T14 --out ../new-public-t14 --paid --accept-charges --codex-home "$TEST_CODEX_HOME" --codex-bin "$TEST_CODEX_BIN"
python -I -B -X utf8 tools/benchmarks/coordination/run.py --source . --side optimized --case T14 --out ../new-port-t14 --paid --accept-charges --codex-home "$TEST_CODEX_HOME" --codex-bin "$TEST_CODEX_BIN"
```

For each side use T14, F12, O31 in that order. Change both `--case` and `--out` for every invocation.
On PowerShell use `$env:TEST_CODEX_HOME` and `$env:TEST_CODEX_BIN`. Repeat a full series in new
directories to measure spread. Record the exact source revision, CLI version, Git and Python versions,
platform and any deviation. Do not combine retries into a completed trio.

The app-server transport starts fresh ephemeral threads. The local PreToolUse hook allows only the role's
benchmark tools and denies all tools to services. Shell tools, web search, image generation, plugins and MCP
servers are disabled. The dynamic dispatcher validates each operation against its role's schema.
The Python process uses a stripped environment, a new Hub config and state, a separate work directory,
and a separate CLI store. It never launches a Hub service, accepts remote commands or pushes the fixture.
This isolation assumes a trusted source tree, Git, Python and Codex binary. It does not sandbox arbitrary code.

## Read the result

Treat every generated directory as private. It can contain machine paths, local event IDs and model output.
Do not attach it to a PR. Inspect `trial.json`, `state/journal.jsonl`, the task records in `state/tasks`
and, for F12, the Git fixture in `work`. The output separates protocol completion from human review.
A missing file or `completed: false` means incomplete. Keep its known spend separate.
In a paid result `usage` has one row per distinct response and `totals` gives the sum.
`services` contains subsets of the same rows, including diagnostics. Never add those rows a second time.
Inspect post-release errors and the Watch tail even when the main task succeeded.
Use the [review checklist](PROTOCOL.md#review-each-attempt) before counting a run as successful.

The portable transport was exercised with synthetic events. No paid validation run was made for this port.
It uses the tester's model catalog, an explicit model window and a local benchmark hook. The historical harness
also pinned private catalog snapshots, checked its own account continuously and used an additional Hub hook.
Here the app-server checks subscription limits before a thread and on updates. In this driver a question's
tool receipt is held until the actual read event. The original T14/O31 driver released it at the steer
acknowledgement. Both deliver the decision through Hub input only. These controls can change timing.
New measurements must be labelled separately even if all role hashes match.
