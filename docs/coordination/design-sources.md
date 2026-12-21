# Where the coordination design came from

Orca helped answer **which event needs a worker or coordinator to act**. T3 Code helped answer **what information that person or agent needs when work resumes**. Hub already had a journal, task records and a delivery queue. The changes here use those facilities to decide when prior work is still valid, which messages can travel together and when independent review is complete.

The links below distinguish working code, a community proposal and Hub's own decisions. They describe design influences. Hub implements these mechanisms in its own code. The change imports no Orca or T3 Code source, runtime, telemetry client or service. The benchmarks compare Hub revisions. They cannot establish a saving for an individual idea or a performance ranking of the three projects.

## What Hub already did

The public revision used for the measurements [already grouped compatible queued messages](https://github.com/icons8/hub/blob/7243d174de2d45aca6d2010e03a143b41aee5ebd/core/reducer.py#L9506-L9533). The [public base for this change](https://github.com/icons8/hub/commit/a4d687ef7c985ec51a4b61299298655996a5bc01) is a later revision. It retains that behavior and supplies the following starting points.

| Existing mechanism | Remaining cost or risk |
| --- | --- |
| [Task notes](https://github.com/icons8/hub/blob/a4d687ef7c985ec51a4b61299298655996a5bc01/core/reducer.py#L1020-L1031) already updated a record without starting a turn. [Mail, FYI and urgent delivery](https://github.com/icons8/hub/blob/a4d687ef7c985ec51a4b61299298655996a5bc01/core/hubhelp.txt#L194-L203) had distinct routes. | A worker writing progress as ordinary mail could still start a turn. A coordinator reading the record again could receive the same history. |
| [Idle queue batching](https://github.com/icons8/hub/blob/a4d687ef7c985ec51a4b61299298655996a5bc01/core/reducer.py#L9392-L9448) respected routing constraints. Codex could [steer a running turn](https://github.com/icons8/hub/blob/a4d687ef7c985ec51a4b61299298655996a5bc01/hosts/codex.py#L774-L787). | The generic batch excluded the hub session. Existing routing alone could not establish that several reports referred to the same current attempt. |
| [Background commands](https://github.com/icons8/hub/blob/a4d687ef7c985ec51a4b61299298655996a5bc01/core/hubrun.py#L220-L233) already returned outcomes to a designated reader. [Merge checks](https://github.com/icons8/hub/blob/a4d687ef7c985ec51a4b61299298655996a5bc01/core/executors.py#L631-L656) already warned about outstanding work. | A late result could belong to an earlier attempt. An intentionally separate branch could prompt a worker and its supervisor to explain the same plan again. |
| Hub had [spending reports](https://github.com/icons8/hub/blob/a4d687ef7c985ec51a4b61299298655996a5bc01/core/usage.py#L387-L400), [Watch checks](https://github.com/icons8/hub/blob/a4d687ef7c985ec51a4b61299298655996a5bc01/modules/watch/watch.py#L1158-L1176) and [Codex recaps](https://github.com/icons8/hub/blob/a4d687ef7c985ec51a4b61299298655996a5bc01/hosts/codex_life.py#L5-L9). | A separate summary request could reprocess the thread. Aggregate spend alone could not explain which turn, service or task incurred the cost. |

## Orca and event delivery

The primary review used [Orca v1.4.311](https://github.com/stablyai/orca/commit/5ab18171c12851e0b51cde5a23745be43c55a80e). [Orchestration v3](https://github.com/stablyai/orca/pull/36137) gives the earlier rationale for ending a coordinator turn while the system tracks the work. Its measurements concern Orca's own scenarios.

### Keep progress on the record and questions in the inbox

The initial Hub traces already showed repeated checks, separate wait calls and progress updates that needed no decision. The Orca review helped define the boundary. An active Orca worker sending an eligible status to its own coordinator can [record progress without creating mail](https://github.com/stablyai/orca/blob/5ab18171c12851e0b51cde5a23745be43c55a80e/src/main/runtime/rpc/methods/orchestration/messaging/worker-status-note.ts#L92-L151). The dispatch, sender, target and message shape matter. A threaded status or an item-specific message takes a different path.

Hub keeps the choice explicit. A routine update goes into `hub task note`. A worker can mark optional detail with `--progress`. Pending rows can accompany the next relevant work message. Hub tracks which rows reached that recipient for that attempt. It keeps two separate notes with identical words distinct. Ordinary mail stays mail. Automatically treating a plain status as disposable would have hidden real decision requests in the scenario that motivated this work.

Orca [creates a question bound to a dispatch](https://github.com/stablyai/orca/blob/5ab18171c12851e0b51cde5a23745be43c55a80e/src/main/runtime/rpc/methods/orchestration/messaging/ask-methods.ts#L164-L203), [routes its answer to the corresponding waiter or mailbox](https://github.com/stablyai/orca/blob/5ab18171c12851e0b51cde5a23745be43c55a80e/src/main/runtime/orchestration/mailbox/questions/question-answer-delivery.ts#L18-L46) and [distinguishes an identical retry from a conflicting answer](https://github.com/stablyai/orca/blob/5ab18171c12851e0b51cde5a23745be43c55a80e/src/main/runtime/orchestration/db/questions/question-threads.ts#L143-L180). Hub adapts that pattern to `--ask`, `--blocker` and `--answer`. An accepted question already tracks the wait. Ordinary mail can set an explicit wait in the sending action. A deadline alerts the asker once and leaves the decision open. A late answer still needs a valid assignment.

### Group compatible work and preserve receipts

Orca [briefly collects eligible informational mail before an idle start](https://github.com/stablyai/orca/blob/5ab18171c12851e0b51cde5a23745be43c55a80e/src/main/runtime/orchestration/mailbox/structured-mail/structured-mail-coalesce.ts#L4-L36) and [separates a complete delivery from an uncertain one](https://github.com/stablyai/orca/blob/5ab18171c12851e0b51cde5a23745be43c55a80e/src/main/runtime/orchestration/mailbox/structured-mail/structured-mail-custody.ts#L221-L286). Its two-second window would have missed the widely spaced progress messages in the original Hub trace.

Hub groups work already available for delivery, without adding that timer. The first task-specific version preceded the T3 review. A later pass addressed bursts of related reports and checks. For direct worker mail, Hub checks the assignment, attempt, sessions and conversation root. For reports it checks the actual report chain. A new task, owner instruction or incompatible route keeps its own delivery. A grouped input retains separate message identities and read receipts. A successful send alone cannot advance the reader's view.

### Return background results and start dependent work safely

Orca can [wake the worker that was waiting for a background command](https://github.com/stablyai/orca/blob/5ab18171c12851e0b51cde5a23745be43c55a80e/src/main/runtime/orchestration/workers/turn-stops/chat-worker-background-wake.ts#L33-L62). Its task store [promotes pending work when every dependency completes](https://github.com/stablyai/orca/blob/5ab18171c12851e0b51cde5a23745be43c55a80e/src/main/runtime/orchestration/db/tasks/task-store.ts#L214-L240). Hub uses the same event-driven approach with stricter evidence for dependent launches.

An outcome travels through Hub's existing run delivery path with its task, worker session and attempt. A stale completion cannot finish a replacement attempt. An explicit `hub task after` waits for the setter to review the exact report of each prerequisite and acknowledge it with `--success`. Ordinary closure, silence and a worker's declaration of readiness do not grant success. The existing queue, permissions and resource checks still apply.

### Recheck work that can go stale

Orca's [wait tracking](https://github.com/stablyai/orca/blob/5ab18171c12851e0b51cde5a23745be43c55a80e/src/main/runtime/orchestration/workers/turn-stops/chat-worker-model-wait.ts#L269-L315) distinguishes tool activity and pauses from model silence. Its [worker presence checks](https://github.com/stablyai/orca/blob/5ab18171c12851e0b51cde5a23745be43c55a80e/src/main/runtime/orchestration/workers/turn-stops/worker-presence-report.ts#L255-L292) account for an already reported stop and deliberate waiting. Hub uses its own journal events and deadlines for Watch. A repeated observation of the same stop need not raise a second alert. A new stop or an unresolved question still requires attention.

A separate influence came from Orca's [automatic chat naming](https://github.com/stablyai/orca/blob/5ab18171c12851e0b51cde5a23745be43c55a80e/src/main/native-chat/structured-chat-naming.ts#L63-L92). It checks that a generation request still applies before starting it and again before saving the name. Hub applied the idea to **recaps**. A thread tail that now belongs to another turn can be rejected before the model call. The core verifies the source again before publishing a bound recap and when replaying it. A result rejected after generation may already have incurred cost.

## T3 Code and the information carried forward

The original review followed links to the default branch. The code links here pin a [contemporaneous T3 Code snapshot](https://github.com/pingdotgg/t3code/commit/37a5312ce85669eaa145dcbdb99cede9972b7a65). The reviewed guides, orchestration instructions, usage code and handoff files have the same Git contents at [the earlier comparison point](https://github.com/pingdotgg/t3code/commit/c552dabc403b2d7a75b3058e4f351e0d33649bf0). The exact branch tip served for each original page view was not recorded.

### Make omitted history recoverable

T3 Code's [portable handoffs](https://github.com/pingdotgg/t3code/blob/37a5312ce85669eaa145dcbdb99cede9972b7a65/docs/user/portable-handoffs.md#L3-L12) preserve selected context when a provider session changes. [A reported problem](https://github.com/pingdotgg/t3code/issues/27072) showed how an unhelpful recovery hint could trigger a read from the beginning of a long thread. [The merged fix](https://github.com/pingdotgg/t3code/pull/34847) provides [bounded references to omitted items](https://github.com/pingdotgg/t3code/blob/37a5312ce85669eaa145dcbdb99cede9972b7a65/packages/provider-core/src/server/handoffBudget.ts#L256-L285) and [a targeted read instruction](https://github.com/pingdotgg/t3code/blob/37a5312ce85669eaa145dcbdb99cede9972b7a65/packages/provider-core/src/server/handoffBudget.ts#L325-L346). Its [orchestrator guidance](https://github.com/pingdotgg/t3code/blob/37a5312ce85669eaa145dcbdb99cede9972b7a65/packages/provider-core/src/server/orchestrationInstructions.ts#L33-L35) also limits repeated discovery and polling.

Hub adapted this to the **shared task record**. A bounded view can omit eligible intermediate progress rows, retain the first and latest checkpoints and identify the gaps. Decisions, restrictions and evidence belong in ordinary notes. A reader can request one row with `--item`, continue a long row with `--offset`, or request changes after a verified prefix with `--after`. An edited prefix invalidates the incremental read. An incomplete view points back to `--full`. Reading an excerpt neither acknowledges a delivery nor opens private correspondence. These rules leave the model's context window and the full record intact.

### Reuse declared results

[T3 Workflows](https://github.com/pingdotgg/t3code/blob/37a5312ce85669eaa145dcbdb99cede9972b7a65/skills/t3-workflows/SKILL.md#L128-L135) stores results under named steps. Its [workflow implementation](https://github.com/pingdotgg/t3code/blob/37a5312ce85669eaa145dcbdb99cede9972b7a65/apps/server/src/workflows/workflow.ts#L191-L225) journals typed values, and [agent steps validate submitted data](https://github.com/pingdotgg/t3code/blob/37a5312ce85669eaa145dcbdb99cede9972b7a65/apps/server/src/workflows/workflowAgent.ts#L383-L408). Its [replay rules](https://github.com/pingdotgg/t3code/blob/37a5312ce85669eaa145dcbdb99cede9972b7a65/skills/t3-workflows/SKILL.md#L363-L368) also explain why external effects can repeat after interruption.

Hub already had a dependency graph by this stage of development. It added optional named values and a typed final result to that graph. A worker records data against an input identifier and a verified Git state. An identical submission can reuse the value. Changed input, code, attempt or value invalidates reuse or raises a conflict. An authorized dependent task can select declared outputs with `--use` after review. The feature runs no workflow scripts and promises no exactly-once execution of external actions.

### Separate requests, turns and costs

T3 Code distinguishes [how work started](https://github.com/pingdotgg/t3code/blob/37a5312ce85669eaa145dcbdb99cede9972b7a65/apps/server/src/telemetry/ProviderUsageAnalytics.ts#L34-L59) from [turns, continuations and coverage in a run](https://github.com/pingdotgg/t3code/blob/37a5312ce85669eaa145dcbdb99cede9972b7a65/apps/server/src/telemetry/ProviderUsageAnalytics.ts#L318-L352). Hub uses this distinction for local Codex usage analysis. The report attributes observed counters to threads, turns, tasks and services where evidence permits. Cached input is part of input. A service can appear in both a service breakdown and a task total. Adding those views together would count it twice. Unknown coverage stays visible. No analytics events are sent to either reference project.

### A proposal that informed the review

[T3 Code discussion #51991](https://github.com/pingdotgg/t3code/discussions/51991) is a community proposal for optional controls over incoming messages and completion notifications. It provided a useful comparison for the Hub report burst. Hub's solution preserves each original message and its delivery evidence. We found no reason to adopt a blanket mute or to replace results with a periodic digest. The discussion is evidence of a design proposal only.

## Decisions specific to Hub

| Problem found during development | Hub's solution and its limit |
| --- | --- |
| A coordinator could read a current card twice, then answer after the card changed. | Bind the decision to the card, participants, attempt, question and relevant updates. Recheck under the write lock. After a conflict the recipient reviews the full record and makes a fresh decision. Only explicit `--record` shares a letter on the task record. |
| A clean separate branch still looked like an unfinished merge. | Declare the expected deliverable up front. A merge, a branch for later integration and research on the unchanged commit have different Git checks. Repeated merge warnings require consecutive matching evidence for the same task and recipient. Uncertainty breaks the match. |
| A worker that had already submitted everything could be called back just to confirm it was finished. | A first submission can declare `--no-open-work`. Only independent acceptance of the delivered report, a matching record, an idle worker and checks for outstanding obligations allow the core to put the worker to sleep in the same transition. |
| An owner could receive a complete answer while a second session woke to restate it. | Attach review references to the task and carry them on existing work. Bind them to the author, recipient, attempt and report version. A distinct route permits review of that exact direct reply with `--report` without authorizing dependent work. Corrections and blockers retain their delivery paths. |
| A separate summary request could repeat context and lose an important qualification. | For eligible Codex turns, ask the author for the full answer and a short summary in one response. Check the original input, turn and final output, and verify technical facts where possible. Retain the full answer. A summary cannot prove review or replace the source. Routine waiting can use a verified core receipt. Ambiguous text retains the ordinary checks. |

## How to interpret the experiments

Fewer wake-ups did not always mean fewer requests. In one intermediate version the coordinator woke less often but read the card again and registered waits after replying. A stricter instruction to send first improved the order of urgent actions in one trial while total usage rose. It was left out of that iteration. The first combined history and workflow trial also cost more on the short task. That run exercised neither a burst of compatible reports nor the transfer of named outputs. Subsequent work focused on proving which information had already arrived and keeping explicit checks available.

The measured outcome belongs to the **whole Hub configuration and scenario**. The design references below establish provenance. They provide no independent estimate of token savings.

## Source credits

- [Orca](https://github.com/stablyai/orca/tree/5ab18171c12851e0b51cde5a23745be43c55a80e) — [MIT license and copyright notice](https://github.com/stablyai/orca/blob/5ab18171c12851e0b51cde5a23745be43c55a80e/LICENSE#L1-L9).
- [T3 Code](https://github.com/pingdotgg/t3code/tree/37a5312ce85669eaa145dcbdb99cede9972b7a65) — [MIT license and copyright notice](https://github.com/pingdotgg/t3code/blob/37a5312ce85669eaa145dcbdb99cede9972b7a65/LICENSE#L1-L9).
