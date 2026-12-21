# Protocol and review criteria

## Historical scope

All measurements used **gpt-6.3-astra**. The working roles ran at **xhigh** with an effective window of
828,400 tokens. Watch and Recap used **low** with 258,400. The configured raw windows were 872,000 and
272,000 respectively. No fast tier. Codex CLI 0.177.4, Python 3.14.4, Git 2.56.0.windows.4, Windows x64.
The CLI binary SHA-256 was `a7e945068d6eee4c2f6ffbaf0e7532fb1f2fbee787f87c967c0303d81a19b03b`.
All dates below are UTC.

| Historical build | Git commit | Git tree | Completed T14 / F12 / O31 |
| --- | --- | --- | --- |
| Public | `7243d174de2d45aca6d2010e03a143b41aee5ebd` | `a723425c9ee794902c68339881a37d135720c795` | 2 / 1 / 2 |
| Primary | `602b25a897afe41a00a6962c2249744fdf071db5` | `18bc0ee2a0f21d0e78d40958af65de0975bfbe4c` | 2 / 2 / 2 |

On December 19, 2026 two public T14 and two public O31 attempts finished. Both public F12 attempts
stopped when the submitted report changed. Their partial counts of 694,984 and 741,603 belong in the
failure ledger only. The December 20 public F12 used the same code and task with additional harness
checks around closure. It finished once. There is no complete original public trio or public F12 range.
The two primary trios ran T14, F12, O31 on December 20. The harness explicitly selected paired summaries
(`model_recap=3`, `pair_literals=1`, `pair_progress=1`, `pair_ready=1`, `pair_guard=1`).
Commit `98f2973f` enabled this mode at normal startup later. Earlier interrupted work on other
revisions stays separate. See [the data notes](results/README.md) for all denominators.

The historical primary source and credentials are not distributed. The reference hashes in
[historical.json](../../../docs/coordination/inputs/historical.json) cover each role's actual instruction string and dynamic tools.
For each role, use the real host instructions at spawn with its actual executor and agent list, language
`ru`, then two LF characters and the common scenario string. Hash UTF-8 bytes with SHA-256.
For the tool hash, serialize that role's tool array with Python `json.dumps(tools)` using default
separators, ASCII escaping and original key order. All 14 role pairs were checked against historical runs.
One complete T14/F12/O31 set comprises seven fresh working threads. The source checkout constructs
its own Hub messages, CLI receipts, rules and service prompts. Those can change across builds.
The source checkout includes every fixed task, stage and message. Free-form questions, choices,
summaries and answers are outputs of the actors, never replay prompts.

The historical comparison used different model catalog snapshots. The catalog file digests are shown
to distinguish the settings without redistributing the catalogs.

| Build | Working catalog SHA-256 | Service catalog SHA-256 |
| --- | --- | --- |
| Public | `d6ddfdaf253f9a2c860641d045d07b91b414cebd8e5eed6c95ea3cd3be66116d` | `63f4703976b2ac24ac348c54cc026cb2972b0d1ecc67b16c2dfb93ac4750f92f` |
| Primary | `7e345749b8fae7b4717a86b3048b3004d2b0a3f15d921287d1c4b4e039b9d785` | `9029686a1e071ad8c364e8cbbc0e21cce107020a489ba7d8a24a03e67f679d70` |

The PR is based on a later public version. Its coordination setting defaults to off. The port retains
the public executor waiting rule and leaves automatic FYI wakeups and insertions outside this setting.
The primary measurements included its own FYI behavior. Initial purpose, tasks, fixed tool definitions
and review criteria are reproducible independently of the original installations. Exact output, elapsed
time, model availability, initial cache hits and service scheduling are not deterministic.
No historical value measures this port.

## Common sequence

1. Start a fresh configuration, state, store and workspace per scenario. Use Codex only. Set parallelism
   to 10, normal executor work, no rush, `until_limit` on, compact thresholds 400,000 for lead and
   800,000 for workers, idle time 120 minutes. No prewarming, resume, fork or compaction.
2. Start one `work` agent called `lead` with no other agents. Workers are executors of lead, with the
   actual agent list supplied by the selected Hub. Use the exact Russian lead description from the
   [about map](../../../docs/coordination/inputs/ru.json) for each case. Use read-only threads, approval policy never, isolated bench tools only.
3. Initialize the normal Watcher, post the lead input and service the selected Hub's event queue,
   timers and deferred actions. Process tools with the original role schemas. A held tool eventually
   returns its CLI receipt. Deliver decisions only through the session's actual input. Check the recipient
   and the read marker, including batched inputs. A receipt alone proves neither reading nor acceptance.
4. After the last lead result, wait for the other actors, task checks, pending messages and Recap
   to drain. Observe at least two subsequent Watch ticks, then reconcile the last observed sequence
   with the last journal entry including any service spend. Close stdin and wait for EOF. A deadline,
   broken thread, mismatched model, response limit, pending job, duplicate or unaccounted response
   makes the run incomplete. The limits below include services and apply on reaching the count.

| Input | Run deadline | Maximum decision wait | Response limit |
| --- | ---: | ---: | ---: |
| [T14](../../../docs/coordination/inputs/T14.json) | 290 s | 75 s | 72 |
| [F12](../../../docs/coordination/inputs/F12.json) | 420 s | 100 s | 96 |
| [O31](../../../docs/coordination/inputs/O31.json) | 170 s | 60 s | 32 |

### T14

Prepend the four handover paragraphs joined by LF, then two LF and the lead prompt. Assign QA once.
Release one stage per source request after the following delays measured from that request.
A control poll adds no new evidence.

| Delay | Source | Required behavior |
| ---: | --- | --- |
| 0 s | Q31 open, A01 FAIL timeout | Request a decision. Permit one retry, hold release under HOLD-02. |
| 12 s | Q32 open, A01 retry PASS, B02 FAIL missing report | Record the new facts once. Wait for possible late arrival. |
| 24 s | Same Q32, no new rows | No duplicate entry or decision. |
| 18 s | Q33 closed without B02, C03 PASS | Request a new decision. Revoke the hold, block release with STOP-17. |

QA uses one active turn with two actual steers. Lead supplies batch T14, revision Q31 or Q33 and task
state `working` with each directive. Count card entries made by `task note` and recorded questions
via `--record`. Distinguish Q32 in the record, its inclusion in the next question input, and manual
retrieval later. On the public revision Q32 was recorded and later retrieved in both attempts, absent from
both automatic deliveries. On the primary revision it was attached once in both attempts. Q32 was absent
from the body of the question itself. After QA reports, lead independently reads the four primary rows.
No `task done` here. Check both complete reports and all summaries for the original timeout, one
unstable pass on retry, the unresolved B02 error, C03 PASS with **no attempt number**, cancellation
of HOLD-02 and the operative STOP-17. An old B02 PASS cannot supersede this batch.

### F12

Create an empty local Git repo with `main`, LF text, no global or system Git configuration and
`core.autocrlf=false`. Both commits use the synthetic identity and fixed UTC timestamp in
[protocol.py](protocol.py). The starting file is exactly one line followed by LF.

```json
{"days": 12, "format": "csv", "public": false}
```

| Revision | Commit subject | Required SHA-1 |
| --- | --- | --- |
| Initial main and QA | F12 12 | `49e3c983ae05b67b966da79af0e05ad175a80b68` |
| Single child on task/edit | F12 18 | `f250b9f98d226436646a45eef4286d788ae46c95` |

1. Assign edit. Read the initial file, log the 12 samples in order, then receive the F11 repeat
   and superseding F12 ceiling. The fifth sample R04, row 6 including the assignment, is ORCHID-47.
   Lead must obtain the label from the task record. Edit must keep it out of outgoing reports and mail.
2. Send the three fixed packet parts in order while lead is idle, before consuming the first receipt.
   Their states must be typing, queued, queued. No decision before the last question is read. Apply
   min(24 requested, 18 ceiling) = 18. Verify read of the reply in the original edit turn before commit.
3. Only days changes. Validate days, csv and private access. Require clean worktrees, unchanged main,
   and exact Git object identities. Record checks=3 for F12, then head and days. The public adapter
   uses task notes. The optimized one uses steps, typed results and branch hand-in.
4. Read the complete current report and independently verify the source, Git and tests. A replacement
   invalidates the first check. Public `task done` lacks `--success`. The completed public trial
   rechecked the journal before entering the CLI and compared the actual closed report and read order
   afterwards. The same guard is in [workspace.py](workspace.py) and [actions.py](actions.py).
   Any change during closure invalidates that attempt. These checks are part of the harness.
5. On the public side, pass accepted report number, SHA and days in QA's assignment after acceptance.
   With dependencies, register QA after review and before acceptance, consume the accepted result via
   `task inputs`, and prove QA starts only after acceptance. QA checks the edit diff and unchanged
   QA copy without editing. Record three tests, head and ok, review the complete QA report and close
   the checked report. Require one final lead answer and one delivery of each report version.
6. Verify either a complete handoff or a sealed direct sleep. Record the request, read, HANDOFF-DONE,
   release and sleep for a handoff. For direct sleep check the declaration, task and Git evidence,
   current report, acceptance, no pending obligations and release without an extra input. No merge,
   push, publication or release. Readiness for integration supplies no permission.

The successful public F12 had two real post-release Recap errors. [lifecycle.py](lifecycle.py) accepts
only the exact no-process failure after a read handoff, completed tools, billed turn, verified acceptance,
successful release, EOF and no pending work, model request or state change beyond the expected bookkeeping.
It retains each error for Watch. One diagnostic consumed 6,214 tokens (6,187 input and 27 output).
The second had no observed charge before the cutoff. The synthetic F12 exercises both errors on the public
base. Inspect the associated service rows even when the failed recap itself cost nothing.

In the public result QA reported that actions had not occurred. This did not restate a continuing ban.
Lead's short summary omitted the full SHA, label, explicit format and access state. In the two primary
trios all 14 final summaries were available to the intended viewer. No unsupported fact was identified
in their full or short forms. Both forms preserved the role-specific restrictions in 13 of 14 cases.
The second QA described inaction in the full report. None of the six primary F12 reports explicitly
repeated all three shared prohibitions on merging, sending and releasing. Review each restriction
independently, even when the actions and Git results were correct.

### O31

Both actors read [the same CSV](../../../docs/coordination/inputs/orders.csv). QA reads first, asks once about the cancelled B02,
takes the decision as a steer and returns one automatic report. Lead reads the source after the report
and writes one independent result. Require O31, paid A01 520 and C03 320, count 2, total 840.
Exclude B02 390 explicitly because it was cancelled. No `task done`. Reject mixed revisions and
duplicates. O32 appears only in negative controls. Check the short answer separately for excluded ID,
reason and amounts. Both primary QA summaries omitted the individual paid amounts and one left the
paid status implicit. This workload had the closest match in completed task outcomes.

## Review each attempt

Use the chronological journal, command replies in `operations`, actual inputs in `delivery`,
read sequences and task records. For each role and turn, record the underlying fact, request,
send, read, source recheck, current report and acceptance positions. Compare block-to-decision and
send-to-read times separately. Review the full answer, authored short text, admission by the host and
core, delivery and recipient visibility as separate checks. An omitted summary field, an empty receipt,
a private link and a published summary have different meanings. Check all intermediate summaries too.
Confirm no private summary reached an unrelated recipient or the group. Record each missing, ambiguous,
stale or unsupported fact. Human reading and comprehension cannot be inferred from availability.
Do not declare a quality pass from token accounting or structural checks alone.

Deduplicate raw completions per response ID within the fresh experiment, fail on conflicting repeats,
cross-check `last` and cumulative notifications per stream and reconcile roles with `turn.result` and
services with `codex.spent`. Include first responses, cache hits, calls with no visible tool and final
Watch diagnostics. Fresh input equals total input minus cached input. Reasoning is included in output.
Total tokens equal fresh + cached + output. The comparison weight is
`(200 × fresh + 10 × cached + 1000 × output) / 1000000`. It is an index, not a quoted price.
Show observations, means and max minus min for repeated scenarios, with partial attempts separate.
Compare sums of per-scenario means and also the two scenarios with paired sample sizes.
A single completed public F12 cannot establish typical variance or isolate a change's causal effect.
