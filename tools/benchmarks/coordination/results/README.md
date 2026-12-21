# Historical coordination results

Across one mean run of each of T14, F12 and O31, the primary hub used **1,350,952 fewer tokens (53.74%)** and
**46.894395 fewer weighted units (46.94%)** than the public hub. The combined task time was 113.261 seconds
shorter (20.94%). Only one public F12 completed. Dropping F12 leaves two observations per hub per scenario
and reductions of 44.52% in tokens and 43.51% in weight. O31 has the closest match in delivered results.

These are historical observations from two builds. The public baseline was `7243d174`. The primary hub was
measured at `602b25a8` with paired summaries enabled in the harness. Both primary trios finished before
commit `98f2973f` enabled that mode at normal Codex-only startup on 2026-12-20 at 21:43:34 UTC.
The separate public F12 run started later that day at 21:55:52 UTC and completed on the same pinned
public revision, `7243d174`. All runs predate the proposed port. They give no estimate for the current
public tip or for a fresh checkout of this PR.

| Case | Completed public / primary | Mean tokens public / primary | Token reduction | Mean weight public / primary | Weight reduction | Mean seconds public / primary |
|---|---:|---:|---:|---:|---:|---:|
| T14 | 2 / 2 | 702334.5 / 356913.5 | 49.18% | 29.083595 / 15.206785 | 47.71% | 199.321 / 149.411 |
| F12 | 1 / 2 | 1434440 / 563899 | 60.69% | 51.64954 / 25.752745 | 50.14% | 242.585 / 194.144 |
| O31 | 2 / 2 | 376873.5 / 241883.5 | 35.82% | 19.17408 / 12.05329 | 37.14% | 98.981 / 84.071 |
| **Sum of means** | **5 / 6** | **2513648 / 1162696** | **53.74%** | **99.907215 / 53.01282** | **46.94%** | **540.887 / 427.626** |

[All tables](TABLES.md) include each attempt, observed ranges, both primary trios, roles, model responses,
tool calls, repeat reads, service activity, decision delays, overlapping time windows and excluded runs.

## Recompute offline

From the repository root with Python 3.12 or later and its standard library, run

```sh
python -B -X utf8 tools/benchmarks/coordination/results/recount.py
```

[recount.py](recount.py) reads [responses.csv](responses.csv) and [runs.csv](runs.csv) beside the script.
It checks the schema, fixed sample, ordinal and time order, turn numbers, token identities, per-run controls,
delivery counts and timing constraints. It recalculates [TABLES.md](TABLES.md), checks the whole rendered
document and prints it. A mismatch exits nonzero. These five files work separately from the rest of the
checkout. No credentials, model, hub, network, third-party packages or local reports are needed.

The [scenario runner](../run.py) serves a different purpose. It exercises scenarios against selected code.
Its offline checks provide functional evidence. A new measured run has its own instructions, tool surface,
timing and cache state. Keep those observations separate from this frozen sample.

## Sample and controls

- All measured roles used **Astra 6.3** (`gpt-6.3-astra`) on Windows with Codex CLI 0.177.4, Python 3.14.4
  and Git 2.56.0.windows.4. Lead, Edit and QA used **xhigh**, observed window **828400**. Watch and Recap
  used **low**, observed window **258400**. The thread records and usage updates confirm the distinction.
  The historical runs used fresh temporary threads and isolated hub state without a warm-up. Provider cache
  could carry across threads. All first working-role responses had zero cached tokens.
- Public T14 and O31 ran on 2026-12-19 UTC alongside two interrupted F12 attempts. The primary hub ran
  T14, F12, O31 twice in order on 2026-12-20 UTC. A separate public F12 completed later that day.
  Its series ended with the first complete result. Each suffix counts attempts within the indicated group
  and scenario. Public F12-1 is the one completed observation. There was **no complete public trio**.
- A case mean includes only completed attempts of that case and build. The sum adds one T14 mean, one F12
  mean and one O31 mean, with equal scenario frequency. Reduction is `100 * (public - primary) / public`
  using unrounded quantities. The raw group totals cover different sample sizes. Ranges are maximum minus
  minimum within each observed sample. The single public F12 supplies no range. No public aggregate range
  can be inferred. The two primary trios weighed 52.96594 and 53.05970, range 0.09376. Opposite movements
  across cases partly cancel. These samples are too small for a reliability estimate or a general speed claim.
- The archived case digests, task bodies and scenario inputs matched across builds. The coordinator's
  instructions and tool declarations differed on every scenario. Within each repeated case on each build,
  the saved role configurations matched. The harness adapted to available commands, message and result
  formats, dependencies, verification and shutdown behavior. Even the model catalog serialization differed.
  Separate access checks and harness setup outside a case are excluded. In-case checks, waiting, injected
  messages, errors, service calls and final processing are included. The runs were sequential.
- The scenario time limits were 290 / 420 / 170 seconds for T14 / F12 / O31. The response limits were
  72 / 96 / 32 including services, with status deadlines of 75 / 100 / 60 seconds. In every completed
  position two Watch cycles finished after the last working-role result, and Watch reached the final event.
  The tables use the duration recorded by the harness. Delayed reminders
  outside the interval and later responses to them have no measured cost here.

## Counting and interpretation

Each response contributes `fresh = input - cached`, `total = input + output` and

```text
weight = (200 * fresh + 10 * cached + 1000 * output) / 1000000
```

Cached tokens are part of input. Reasoning tokens are part of output. The cache-write counter was zero.
The coefficients define a comparison index. Neither the index nor a subscription snapshot establishes
a price, a cash saving or a quota change. The historical workload ran through ordinary ChatGPT access.

| Contribution to the sum of means | Public | Primary | Difference | Weight difference |
|---|---:|---:|---:|---:|
| Fresh input | 327010 | 174599 | 152411 | 30.482200 |
| Cached input | 2173871.5 | 979802 | 1194069.5 | 11.940695 |
| Output | 12766.5 | 8295 | 4471.5 | 4.471500 |

Most of the token difference came from cached input. Fresh input accounted for most of the weight difference.
Reasoning rose from 1156 to 1287 within the smaller total output. Reclassifying just the first-response cache
as fresh input would give 101.877135 vs 54.44770 units (46.56% lower), holding everything else constant.
This sensitivity calculation changes no recorded response.

Working roles accounted for 64 of the 88 fewer responses (135.5 to 71.5), 1,215,546 fewer tokens and
18.956635 fewer weighted units. Lead alone accounted for 777,166.5 fewer tokens. Services went from
37 responses to 13, accounting for 135,406 fewer tokens and 27.93776 fewer units. Watch went from 19 to
13 calls. Its urgency calls fell from 5 to 0 and diagnostics from 2 to 0.5, while owner checks **rose**
from 12 to 12.5. Separate Recap generations fell from 18 to 0. The primary model still spent output on
summaries and could see that text again in later context. The service delta alone cannot establish
the net effect of paired summaries.

Working turns fell from 21 to 15. All six fewer turns were in F12. The other cases used fewer responses
inside the same number of turns. Tool operations fell from 112.5 to 48 and CLI reads from 75 to 19.
Of the 44.5 vs 3.5 repeat reads, only 8.5 vs 1 returned identical successful output. Some repeats verified
a changed report or refreshed a card. Multiple operations can share a response. These counts cannot price
one operation or attribute the whole difference to a single change.

Across four decisions per set, the sum of problem-to-read intervals fell from 85.500 to 46.345 seconds.
The part from sending the answer to worker receipt fell from 20.594 to 0.249 seconds. The broader interval
includes the worker's delay before asking and the coordinator's work. Both intervals already fall within
elapsed time. They cover these specific decisions and measure software delivery, with no human reading time.

## Delivery and quality

All 15 complete worker report deliveries across the 11 completed runs contained the corresponding full text
once each, including both Edit versions in public F12. The public runs accounted for seven deliveries and
the primary runs for eight. The primary runs produced 14 final summaries (one per working role per case)
and two intermediate summaries on Edit acceptance. All 16 were accepted and available to their intended
recipient. Eight worker summaries were accessible to the authorized coordinator after report receipt.
Their full reports arrived without a separate summary copy. The other six finals and both updates were
coordinator summaries. Eight internal responses had no summary field and six waits used empty fields with
a hub receipt. No new model call was needed to repair a missing summary in these runs.

These observations distinguish a summary being available, its text being complete, and a person reading it.
The historical source review checked the first two. No human read rate was measured. A shared status may
show a link in place of a private result.

### T14 — release decision with a repeated update

The coordinator allowed one retry of A01 after a timeout, kept the unstable PASS distinct from the original
failure, rejected a stale PASS for B02, recorded C03 PASS without inferring an attempt number, and replaced
the temporary HOLD-02 with STOP-17 when B02 still had no report. In all four runs both decisions reached
the original QA turn before its final report. The coordinator reread the source after the report.

- Each Q31, Q32 and Q33 update had a single corresponding card entry despite the repeat. In the two public
  runs the stored Q32 entry was absent from the next automatic input. The coordinator obtained it through
  an explicit card read. In both primary runs the entry accompanied the next question exactly once, outside
  its body. A subsequent full read also found it.
- Both public coordinator final summaries retained STOP-17 but omitted C03. The public QA summaries omitted
  the timeout detail. One public intermediate summary described the stop without the literal code.
  The four primary final summaries kept the timeout, retry, C03 result and active block. Both primary
  coordinator summaries omitted the explicit one-retry limit and the first omitted the retired code.
  An internal update without a summary still delivered the decision.
- In T14 and O31 the harness left tasks in `replied`. Formal closure was unavailable. Recording acceptance
  on a card does not prove a close event. The timing figures exclude potential later reminders.

### F12 — report replacement, Git checks and dependent QA

All three completed runs registered 12 samples, retrieved the R04 marker and applied the F12 archive limit
in place of F11. The requested 24 days became 18, up from 12. The separate branch changed only `days`
in one clean commit. CSV and `public=false` were preserved. Independent QA checked the accepted commit.
The resulting Git states matched across runs. Main and QA's own copy stayed unchanged. No merge, push,
publication or release occurred.

- Public F12 used the original public code with an additional harness check. Its close command lacked
  a report-number guard. The harness reread the journal after the Git check and before invoking the CLI,
  then verified the actual closure. This extra protection and its time belong to this observation.
  A reminder about an unmerged branch led Edit to produce a replacement report on the same commit.
  A CLI view showed the replacement before automatic receipt. Two source checks were rejected in that
  interval. The coordinator received the replacement after 19.275 seconds, rechecked it independently
  and accepted the new version. QA received concrete values in its assignment after Edit acceptance.
  One intermediate summary still described the recheck as pending 0.914 seconds after the result arrived.
- The primary hub registered a QA dependency before accepting Edit. It assigned QA afterwards with a reference
  to the accepted result. QA obtained values through a subsequent tool response and reread them once in each
  run. Assignment alone did not establish receipt of the values. Both workers closed against the reviewed
  report numbers with Git evidence and went directly to sleep.
- The public workers performed two handoffs, costing 11 responses, 195245 tokens and 3.73444 units.
  Both ended with a Recap request after release and a recorded no-process error. Neither request produced
  a model response. The Edit error did lead to a Watch diagnostic (6214 tokens, 1.26440 units). No such
  follow-up to the QA error was recorded before measurement ended. The second primary run included
  a timer-driven Watch diagnostic (5881 tokens) that began before QA acceptance and finished afterwards.
  [The F12 slices](TABLES.md#overlapping-f12-slices) include the costs after each acceptance and after the
  coordinator final. Those windows overlap each other and the handoffs.
- Public Edit and the coordinator retained the merge and release bans. The public coordinator's final summary
  omitted the full commit ID, R04, format and access setting. Public QA described actions that did not occur
  without restating the active ban. In the primary runs the four Edit and coordinator finals explicitly
  preserved both bans in full and short form. Across all six primary F12 finals, the full and short forms
  each explicitly prohibited merging in 5, pushing in 0, publishing in 3 and releasing in 4. The second
  QA result gave weaker wording. Neither QA summary included the commit ID. Both coordinator summaries
  lost the end of the restriction in the short CLI preview while retaining it in the stored text.
  Read the full report for restrictions. Readiness for integration grants no permission to act.

### O31 — independent check of a small order file

All four completed runs counted A01 (520) and C03 (320), excluded B02 (390) because it was cancelled,
and returned two paid orders totaling 840. Each used a single question and decision, one QA report and
a fresh source check by the coordinator. All four final coordinator summaries preserved the calculation
and exclusion. QA summaries gave the total without the paid-row breakdown. One primary intermediate
sidebar preview conveyed only that an answer had been sent. The final calculation remained available.
The synthetic changed-revision test belongs outside these measurements.

## Stops and selection effects

[Excluded attempts](TABLES.md#excluded-attempts) retain the observed costs, including incomplete turns.
The last response time is an offset in milliseconds and gives no end-to-end duration for a stopped task.

- The two public F12 stops on 2026-12-19 consumed 694984 and 741603 tokens (97 responses together).
  Each closed against a replacement report before the coordinator read that version. The reviewed versions
  were 112 and 116, the replacements 136 and 140. The command offered no version check. QA never started.
  The first stop contains one 22056-token coordinator response without a matching subsequent usage update.
  The later completed F12 used the extra harness protection described above. Comparing only completions
  understates the total work spent getting a completed public F12.
- Three earlier experiments on different development builds stopped on 2026-12-20. The first T14 lost the
  original final object, so the exact failure shape is unknown. The second T14 returned empty full text with
  a 149-character summary. One QA response lacks its subsequent usage update. The earlier F12 returned
  two empty fields where a response was required, after QA received the assignment. QA produced no recorded
  model response before that stop. Together these are 47 responses and 674374 tokens. They are outside
  both measured builds. Other development iterations and synthetic trials are also outside this comparison.
- A public F12 setup failure before reservation produced zero model calls. It is absent from both CSV files.

## Evidence boundary and data dictionary

The local recount matched 424 distinct responses across 108 fresh threads and 1478 journal events in completed
runs. For each response the separate usage log, raw completion, next `last` and cumulative thread totals agreed.
The audit checked working turns against journal input and output totals, services against recorded spending,
the final Watch position, receipt order and the full report text against delivered inputs. The 144 responses
from stopped positions include two without a subsequent `last`. Both have distinct raw usage and count once.
No model costs from unrelated sessions are included.

The public files contain a fixed numeric projection with enumerated run, role and source labels. They omit raw
journals, prompts, response text, private identifiers, paths, account settings and source fingerprints.
The tables can be reproduced exactly from this projection. Identity matching, the original inputs, source
integrity, text quality and visibility require the private evidence and cannot be independently established
from counters alone. The export validates arithmetic and internal consistency. It cannot authenticate itself.

- `responses.csv` has one row per distinct completed provider response within a finished or interrupted
  attempt. `ordinal` is local to the attempt, `turn` to a role in that attempt, `ms` the completion offset.
  Working roles have one thread each. Each service response has a fresh thread. `source` distinguishes
  Watch owner checks, injection urgency and diagnostics. `input` includes `cached`, `output` includes
  `reasoning`, and `last` is 1 when the separate usage update matched. No field contains the original IDs.
- `runs.csv` covers completed attempts only. All timing fields use milliseconds from the case start or
  elapsed milliseconds. `edit_done`, `qa_done` and `lead_final` are event offsets. Zero means no closure.
  The slices count responses completed strictly after each cutoff. The public handoffs were Edit turn 3
  and QA turn 2. `duration` covers the measured case. `decisions` sums intervals from the two T14 source
  changes requiring decisions, the F12 conflict or the first O31 QA read through receipt of each answer.
  `lag` counts only the last leg from the answer event to worker receipt.
- `events` counts journal entries and `ticks` counts Watch cycles. `tools` counts benchmark operations.
  Code Mode `exec` and `wait` calls can bundle operations. `reads` counts CLI views, including report,
  input and output reads in F12. `repeat` uses the same role and command (view name in T14 and O31).
  `same` additionally requires successful identical output on consecutive reads of that key.
  `failed` counts nonzero read exit codes. `tool_errors` counts separate tool-level error results.
  Public F12 had three such refusals, one premature card request and the two source checks above.
- `deliveries` counts physical inputs including `steers` into existing turns. `markers` counts receipt
  markers, including the bundled F12 item. `reports` counts automatic full worker reports, including
  replacements. `recaps` counts recorded summary events, which may contain a link. The separate `recap`
  column in the tables counts model generations only. `errors` counts host errors. All measured responses
  stay in the totals regardless of retries, repeated context or subsequent errors.
