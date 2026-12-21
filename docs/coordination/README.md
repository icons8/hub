# Coordination across sessions

A coordinator should be able to answer one question, review one report and start the next task without
asking a model to reconstruct who is waiting for what. Hub keeps that information in the journal. A session
still decides what to do, checks the underlying work and signs off on the exact report it read.

[Design sources](design-sources.md) · [Scenario runner](../../tools/benchmarks/coordination/run.py) ·
[Historical measurements and recount](../../tools/benchmarks/coordination/results/README.md)

## Contract and scope

The proposed switch is the top-level boolean `coordination_efficiency` in `hub.json`. Omission keeps the
public behavior. Set it to `true` and restart to opt in. Delivery and task state belong to the core.
The paired response format belongs to the Codex-only host. It does not choose a model, effort or context
window. A mixed host takes a separate Codex selection path. A Claude session must never have to produce
a Codex envelope. Only a literal JSON boolean `true` enables the protocol. A missing key, a string, a
number, `null` or another type keeps the existing behavior.

Use ordinary addressed mail for actionable information. This option adds no automatic FYI turn or insertion.
The existing `fyi_when_free` option is independent. The shared skill keeps its executor waiting rule.
The core already checks `--about` at send time and keeps command results with their originating assignment.
Those guarantees apply with either value of this option.

The unit of work is an assignment **attempt** between particular sessions. A reusable name, matching prose,
a shared conversation root or the latest report on a task cannot stand in for that identity. Five facts have
different lifetimes.

| Fact | What the recipient can rely on | What still needs evidence |
| --- | --- | --- |
| Request accepted | The core recorded the request and its tracking information | Launch, allocation of a worker and reading the brief |
| Read | A specific session took a specific input, including identified messages within a batch | Understanding, agreement or complete coverage of a long record |
| Saved | A named row was recorded once with the given input and version | Truth of the value, completeness of the work |
| Git verified | The reported outputs and hand-in match a stable checkout and report | Independent review of the diff, evidence and full text |
| Accepted | The setter approved this report number for this attempt | Authority to publish, spend, deploy or approve unrelated work |

## Delivery and decisions

```mermaid
sequenceDiagram
    participant S as Setter
    participant H as Core and journal
    participant W as Worker
    S->>H: Assign work and optionally register a wait
    H-->>S: Request receipt and tracking status
    H->>W: Brief with task identity and record coverage
    W->>H: Blocker with a reply deadline
    H->>S: Question and version of the relevant record
    S-->>H: Input read with individual message identifiers
    S->>H: Answer that question
    alt Attempt, record or authority changed
        H-->>S: Conflict and reference for a fresh decision
    else Current and authorized
        H->>H: Commit answer and optional shared projection
        H-->>S: Answer identifier and record status
        H->>W: Deliver once to the original attempt
    end
```

1. **Dispatch.** A session may register `--waiting TEXT` with ordinary mail, `task new` or `task run`.
   The accepted operation and the wait share a transition. A queue receipt identifies pending work. A launch
   failure, cancellation or reply clears only the wait it belongs to. `hub waiting --clear` leaves the work,
   mail and addressed deadlines intact. Tracking internal work says nothing about an external reply.
2. **Queue.** A matching exchange may reach a running turn. Ordinary inbox delivery also has a 30-second
   timer. The timer triggers a delivery check. A host refusal, unread input,
   restart or conflicting work can defer it. Preserve the deadlines and original order of unread items.
   Retire only producer-identified obsolete notices. Keep their history and the actual reply.
3. **Batch.** A compatible contiguous group can share one input. Each message keeps its own identity, sender,
   deadline and read status. Owner input, commands, attachments, unrelated attempts and an unverified report
   can break the group. Stop at the first boundary or size limit. A host write alone cannot acknowledge a row.
   If a write is interrupted, retry the unread members. A repeated receipt must never deliver the others again.
4. **Context.** A task note adds evidence to the shared record without sending a separate letter. Use
   `--progress` for optional detail. Current material can accompany an input already due. A confirmed prefix
   lets the next input carry just the additions. The prefix includes the statement, prior rows and their
   attempt identities. An edited prefix, missing read marker, new session or partial excerpt prevents a claim
   of completeness. `hub task show d12 --full` recovers the record. `--after POSITION` checks the prefix.
   `--item POSITION.ROW --offset N` pages through a masked row. Running a read command alone advances no cursor.
5. **Decision.** Use `--ask` for a decision or `--blocker` for a blocked assignment. Only the original
   recipient can use `--answer mN` on a read question. `--within` accepts 1 through 86400 seconds and can notify
   the asker once. Expiry leaves the question open. These operations have their own tracking and do not take
   `--waiting`. The author of each side chooses `--record` independently. A public question never makes its
   private answer a shared row.
6. **Commit.** A question carries the task, attempt, participants, relevant orders, report, deadline, rights and
   normalized record fingerprint. The daemon snapshots the file under lock at the decision boundary. The fold
   uses journal data on replay. Unrelated traffic does not change this version. Missing evidence, a busy file
   or a conflicting change blocks a stale answer. An identical retry with the same visibility returns the
   original identifier. A different answer cannot overwrite it. Recover a shared row by message identifier
   if projection was interrupted after commit.

### Worked case — a changed scope

A worker asks `hub send lead --about d12 --blocker --within 300 --record "Include draft rows?"`.
The setter receives question `m31`. Someone narrows the task to published rows before the setter answers.
The stale decision fails. The setter reads `hub task show d12 --full`, checks the change and decides again.
`hub send worker --answer m31 --if VERSION "Use published rows only"` uses the newly displayed version.
Without `--record` this decision travels privately. To share it, the author must select `--record` on the
original send. A retry with changed visibility conflicts. The five-minute timer grants no permission.

## Dependencies and hand-in

```mermaid
flowchart TD
    A["Build d12 and record checks"] --> G["Stable Git proof and full report"]
    G --> R["Setter reviews report 47 and primary evidence"]
    R --> S["Explicit success for d12 report 47"]
    B["Review d14"] --> T["Explicit success for d14 report 53"]
    S --> J{"Same attempts and setter, both accepted?"}
    T --> J
    J -->|Yes| Q["Recheck admission, queue and budget"]
    Q --> C["Start verifier with selected inputs"]
    J -->|Pending| H["Show unmet prerequisites"]
    J -->|Invalidated| X["Cancel dependent launch with reason"]
    R -->|Plain close or rejection| X
```

A setter may refer only to distinct existing assignments of its own. No forward references, self-dependency
or dependency on a parent are allowed. The request captures the setter session and prerequisite attempts.
A stopped or replaced attempt, loss of authority or closure without explicit success invalidates it. A queue
override does not waive review. A ready dependency still needs normal admission and an available slot.

For example, the setter launches two independent jobs. The identifiers in this example are illustrative.
Register the dependent job after both assignments exist.

```sh
hub task run build "Prepare parser changes" --work normal --hand-in branch --steps tests:int --result files:int
hub task run audit "Review the existing fixtures" --work normal --hand-in research
hub task after verify d12,d14 "Check the proposed change against the fixtures" --work normal --use d12.tests,d12.result
```

The builder records `hub task step d12 tests unit 15` on its final clean commit and
`hub task result d12 '{"files":2}'`. The auditor can use `hub task result d14 --no-open-work` if the
declaration below is true. Both send full reports. The setter reads the reports, verifies the sources
and can inspect the submitted data with `hub task result d12`. Only then can it run the following.

```sh
hub task done d12 --success 47
hub task done d14 --success 53
```

The verifier can now read `hub task inputs d16` on its own assignment. It gets the selected values with
their provenance. A queued dependency, a reference in the brief, reading that reference and actually taking
the values are four different events. A dependent worktree does not acquire another branch's code by reading
a field. Integration still requires an authorized operation.

| Boundary | Rule | Failure behavior |
| --- | --- | --- |
| Output declaration | New executor Git copy, current setter session, no `--here`, `--branch` or `--spec` for a custom contract. Each schema has up to 16 distinct fields of type `str`, `int` or `bool`. | Reject invalid or undeclared fields and incompatible options. |
| Step | Current worker only, stable input identifier, exact type, attempt and Git proof. Omit JSON to read. | An identical retry returns the saved row. A changed value or commit needs a new attempt. |
| Result | Require all declared steps and the exact result object. Keep the full report separate. | A missing or changed output cannot release a dependent task. |
| Checkout | Check actual refs, clean attached copy, starting commit ancestry and matching snapshots around the check. | Preserve the report and a warning on uncertain or changed Git state. |
| Mode | `merge` requires no outstanding commits against the target, `branch` requires a separate commit for integration, `research` requires unchanged HEAD. | A clean tree alone cannot prove any of these contracts. |
| Acceptance | Seal the report number, text and outputs together. Compare the proof again at review. | A newer report requires fresh review. Plain `done` closes without success. |

## Completing the right work

- **No redundant handoff.** `--no-open-work` is a first-submission declaration by the worker that no work,
  promises or replies will remain after its report. The core cannot see promises made elsewhere. Before
  closing it checks the original attempt, record coverage and subsequent changes, matching read report,
  Git evidence and live obligations. Input, questions, tools awaiting approval, jobs, schedules, children,
  missing proof or a restart can prevent early sleep. A qualifying leaf worker takes the normal sleep
  transition at acceptance. Otherwise the ordinary handoff path remains. New input can still wake it.
- **Direct owner report.** Where the owner is already the recipient, the worker can put review material in
  the task record before answering. The setter receives a reference and can review the actual report once.
  `hub task done d12 --report 47` closes that reviewed owner reply without declaring prerequisite success.
  An ordinary message or shared note cannot stand in for that reply.
- **Late work.** A background outcome keeps its worker session, run, task and attempt. A later follow-up,
  scheduled command or reused worker must never inherit an unrelated reply. A historical fact may ride on
  a later input without scheduling one. An unmerged-result warning may be coalesced only with evidence of
  the same checkout and files for the same recipient and assignment. Missing evidence preserves the warning.

## Codex answers, summaries and Watch

The model writes the full answer once. When a short text is useful the same response can also carry a
standalone summary. This trades more output and possible repeated context for fewer requests to regenerate
a summary. The full answer, including code or JSON, is the source. It must remain available independently
of what the page, Telegram or a short CLI view can display.

```mermaid
flowchart TD
    I["Classify the actual input at turn start"] --> M{"Single proven worker letter?"}
    M -->|Yes| F["Require full answer only"]
    M -->|No| O{"Single owner input?"}
    O -->|No| P["Require full answer and a summary field"]
    O -->|Yes| A["Answer, summary field and owner decision flag"]
    A --> W{"Explicit wait with both texts empty?"}
    W -->|Yes| V["Recheck turn, assignment and wait"]
    V -->|Proved| R["Core receipt, recheck again at Watch"]
    V -->|Unproved| E["Visible warning and ordinary checks"]
    W -->|No| D["Check final item against the original schema"]
    P --> D
    F --> D
    D -->|Complete| L["Preserve answer, validate any summary separately"]
    D -->|Missing or contradictory| U["No invented answer or approval"]
    L --> B["Addressed summary, status or source reference"]
```

| Input at dispatch | Expected output | Guard |
| --- | --- | --- |
| Ordinary, mixed or uncertain | A nonempty `must_*` field and a `summary` field | The latter may be empty. A missing field is a different condition. |
| Proven single internal worker letter | One required `full_*` field | Matching sender, recipient and active attempt, no competing input. Never turn a later comment into the answer. |
| Direct owner turn | `init_*`, `summary` and `needs_owner` | A decision, issue or uncertainty must not be hidden by a wait. Only the explicit wait path can supply a core receipt. |

The suffix belongs to the individual request. Bind the schema to the session, thread, native turn and
actual delivery marker. Match the final item identifier and phase. A condensed history entry or
`notLoaded` is insufficient by itself. A separately received complete final can corroborate an abbreviated
view. A tool example, earlier turn, conflicting repeat, truncation or later insertion cannot authorize
silence. Preserve authored words. Failure to establish the required answer must be visible.

**Presentation.** A standalone summary has at most 480 characters. Reject unsafe formatting and sensitive
values. Check supported technical literals against the original and relevant task facts. A linked branch
or revision needs an accepted prerequisite with the matching seal. It gives no access to unrelated numeric
outputs. These checks do not prove that every condition, exception or prohibition survived paraphrasing.
When uncertain, keep a bounded reference to the original. Legacy quote selection keeps its own replay rules.
The 600-character envelope used by bounded extracts is separate from the model's limit.

A valid pair can supply presentation even at zero or one tool call. The normal generation threshold is
two. A missing short text does not prompt the worker again on the direct Codex path. Keep a pending
assignment, a submitted report awaiting review and an accepted result distinguishable. Expire stale
progress on a new turn. Check both the current status and any unread answer heading. Resolve a private
preview only for its intended reader, session, attempt and report at read time. Never copy that preview
into a shared status field. Short views can still clip the last line.

**Watch.** A successful, bound, empty owner wait can ask the core to render a receipt for tracked work.
Watch revalidates the same receipt and current assignment at the point where it would request an owner
check. A changed route, another question, an error, a nonempty answer or a missing proof keeps ordinary
checks. A receipt cannot answer a letter or a delegation. The guard does not guess intent from words.
Other service optimizations have separate conditions. A digest can reference an adjacent identical final
only when the source fits in the same window. Recent successful tool activity or an in-time command may
defer a stall check while evidence remains fresh. Keep loop, error and expiry checks. Ignore the repeated
journal tail after rotation only when its sequence has already been processed.

## State, authority and compatibility

The core owns the transitions. The host supplies delivery and completion facts. The CLI, Watch, page and
bot consume state. They cannot authorize a review. The diagram shows which protocol versions depend
on one another. All marked capabilities must belong to the same `core.started` event.

```mermaid
flowchart LR
    N["notice_delivery 2 and run_delivery"] --> C["coord_delivery 3"]
    C --> A["coord_actions"]
    A --> D["coord_dispatch then coord_mail then coord_decisions"]
    A --> T["task_dependencies"]
    D --> J["Decisions, dependencies and service_facts"]
    T --> J
    J --> B["coord_batch"]
    J --> F["task_flow"]
    J --> H["task_history then coord_evidence then coord_guard"]
    F --> K["coord_finish"]
    H --> K
    K --> L["coord_once with passive_delivery"]
    L --> P["Codex ready pair and wait checks"]
    M["model_recap 3, literals, progress, ready and guard"] --> P
```

| Journal boundary | Purpose | Evidence to retain |
| --- | --- | --- |
| `core.started` | Select protocols for this run, including report extraction and service handling | Start sequence, supported versions and host capabilities |
| `message.received`, host delivery and turn start | Address a question or answer, attach a record version, batch compatible items | Independent message IDs, read evidence, optional shared projection, due timer |
| `task.run_after`, `task.flow_requested`, `core.after_held` | Admit a dependent request or keep it held | Setter identity, attempt map, selected source IDs, reason for holding |
| `task.output` and `core.task_checked` | Record typed steps and a Git verdict outside model control | Input ID, typed value, checkout proof, report number and seal |
| `turn.result`, `core.late_result` | Keep a full reply, distinguish service facts and late work | Actual recipient, session, turn, attempt and original source |
| `delegation.done` and `delegation.reviewed` | Distinguish acceptance, ordinary closure and owner-report review | Exact reviewed sequence and authority, plus any remaining obligations |

The record is shared. Put only shareable evidence there. Without `--record` the message stays out of
the shared record. It persists in the existing journal. Treat inputs as data without execution rights.
Keep secrets out of typed fields, summaries, examples and artifacts. Session access to the filesystem
and configured providers is unchanged. The setting authorizes no external recipient. A session's existing
provider can see more work context in a single input. Larger batches, decision metadata, record locking,
Git checks and output schemas have costs. Neither reduced traffic nor an unchanged bill is guaranteed.

### Local usage detail

`hub usage [dN]` is a terminal view over recorded Codex usage. It groups observed updates by turn, thread,
source and task. Read compressed and current journal segments together and avoid duplicate observations
at a rotation boundary. Keep unknown coverage explicit. A task filter includes uniquely attributable work
and can omit mixed turns or unlinked services. A parent and its children can include the same work.
Neither task totals nor overlapping service views are additive. No telemetry service is added.

For a reproducible experiment, retain individual response identifiers separately from the human-facing
report. Account for fresh and cached input once each, and include reasoning within output once. Keep
the cache of each thread's first response visible. Compare an issue-to-read interval with the narrower
send-to-read interval. Record model calls caused by handoff separately from all work after acceptance,
because an individual response can belong to both groups.

### Runtime matrix

| Host or component | Opted-in behavior | Compatibility check |
| --- | --- | --- |
| Common core | `notice_delivery=2`, `coord_delivery=3`, `report_facts=2` and associated task, delivery and usage markers | Validate the start sequence on restore, leave automatic session FYI delivery inactive |
| Codex-only | `model_recap=3` with `pair_literals`, `pair_progress`, `pair_ready` and `pair_guard` | Validate complete current final items before using either field |
| Mixed | Codex selection route, without a paired schema on Claude | Keep the old selection and fragment evidence distinct from a pair |
| Page | A confirmed `gist.pair` can display the full short line. `gist.follows` relates it to an earlier answer heading. | Absent keys must preserve old-server behavior. Pending input and attention retain precedence. |
| Watch | Consider a service exception only with evidence from this start | Recheck before the call, including an assignment changing during refresh |

## Migration and rollback

1. Preserve a matching snapshot and journal. Upgrade the core, host and CLI together. Without the opt-in,
   historical inputs keep the rules recorded by their original start. An old client has supplied no
   declaration of completed work. Do not infer it from silence.
2. On a copied state, compare old and new folds before enabling. Check the unread queue, open questions,
   current attempts and worktrees. With the option enabled, verify the run markers and the actual host
   route. Missing or unknown versions must not validate a stale receipt stored in a snapshot.
3. Before disabling or downgrading, drain or explicitly resolve outstanding Git checks and dependent
   requests. Preserve their reports and selected inputs. Keep a record of what is still waiting. Avoid a
   mixed deployment in which a client assumes the daemon supports the new commands.
4. Remove the setting or set it to `false` and restart. For a binary rollback, use the previous compatible
   release with its saved state under the usual recovery procedure. Check unread rows and outstanding
   handoffs before resuming work. A restart invalidates prior evidence for early sleep. Older folds can
   require a handoff again. An interruption of task-flow support can invalidate automatic continuation
   even after re-enabling. Reconcile such work from the full reports before issuing fresh requests.
   Never discard newer journal entries to force a match.

## Review cases

These are acceptance criteria. The benchmark archive tests a particular historical configuration.
Neither a recount nor a source inspection certifies the current branch.

| Case | Expected observation | Regression surface |
| --- | --- | --- |
| Read only the second message, then restart | Only the unread item is retried. No false full-record receipt. | Batch ordering, read markers, session replacement |
| Attach a new note just before a blocker | The setter can see that row with the question or an explicit indication of missing context. | Task record coverage, truncation, card edits |
| Edit the brief after reading a question | A stale answer conflicts. One reviewed retry produces one answer and at most one shared row. | Version, privacy, lock contention, deadline |
| Replace a report during review | Acceptance of the former number fails. A downstream job never receives unreviewed output. | Git race, stale attempts, ordinary closure |
| New work arrives during acceptance | No early sleep while obligations remain. Later input can wake a released session. | Handoff and restart |
| Complete an unrelated scheduled job during a task | Each result returns to its own recipient. | Background work, late results, active follow-ups |
| Answer after a mid-turn insertion | Preserve the full answer. No stale empty-wait exemption. | Wrong thread, wrong phase, incomplete history |
| Show a report to two viewers | Only the intended reader receives the private preview. Check the full, short and shared views separately. | CLI truncation, page and Telegram rendering |
| Lose a prohibition from a summary | The original remains reviewable. Treat the omission as a quality defect even if every message arrived. | Human comparison of both texts and the source request |
| Compare modes or replay after rollback | Missing, false and malformed settings keep public behavior. No old start inherits a new capability. | Configuration, snapshots, journal rotation and older clients |

For a fresh comparison freeze both revisions, host configuration, task language, tools, role prompts,
working directories, model choices and admission criteria. Measure every role and auxiliary request,
including the time after acceptance. Review full texts, summaries and delivery independently.
Use the full PR checkout with [the original inputs](inputs/README.md). `tools/publish.sh` excludes
`docs/` from snapshots. The [historical recount](../../tools/benchmarks/coordination/results/recount.py)
works without these inputs.
Run `python -I -B -X utf8 tools/benchmarks/coordination/run.py` without arguments for the
[offline checks](../../tools/benchmarks/coordination/checks.py).

### Trace a risk from the symptom to the check

Each row names a place to inspect in the test tree. Test existence, passing a case and establishing
performance on a measured revision are separate claims.

| Symptom or cost | Mechanism and intended effect | Adverse case to check | Regression modules under `tests/` |
| --- | --- | --- | --- |
| An old start appears to enable a new option | Bind capabilities to the startup sequence so restored snapshots cannot silently opt in | Disable after a marked start, try a non-boolean value | `test_coord_optin.py`, `test_model_pair.py` |
| A late outcome starts an unrelated exchange | Keep the run and attempt identity through follow-ups, carry historical facts passively | Replace the worker, complete a scheduled job or cancel an unread letter | `test_core_notices.py`, `test_passive.py` |
| A provisional branch warning wakes the setter repeatedly | Check consecutive Git and file evidence before coalescing a repeat | File content changes without a new commit, or evidence is missing | `test_executor_unmerged.py` |
| A burst repeats the prompt | Batch compatible inputs with separate read markers | Only a later item was read, the host refused insertion or a new attempt arrived | `test_coord_batch.py` |
| A full read repeats old rows | Confirm coverage and fetch a delta or a named row | The first row changed, one row was clipped, or the recipient changed | `test_task_history.py`, `test_coord_delta.py`, `test_coord_evidence.py` |
| A follow-up overwrites an earlier decision | Guard the addressed answer and keep its wait separate | A deadline expires during an edit, the retry changes visibility, or a parallel order arrives | `test_coord_guard.py`, `test_coord_decisions.py`, `test_task_mail.py` |
| A consumer starts from a superseded result | Require an explicitly accepted revision, then expose selected typed inputs | Change the task, branch, schema, sender, proof or report at review | `test_task_dependencies.py`, `test_task_flow.py` |
| A worker wakes to restate a completed report | Recheck closure and outstanding obligations at acceptance | Another job arrives before closure or another recipient needs the original reply | `test_coord_finish.py`, `test_coord_once.py` |
| A summary presents a stale or unverified fact | Check the source, complete item, task evidence and reader | A technical identifier is absent, a turn changed or a shortened item conflicts | `test_pair_facts.py`, `test_model_pair.py`, `test_report_facts.py` |
| A receipt hides an actual question | Allow the service exception only for a still-confirmed empty wait | Reassign after the receipt or add an owner instruction during the turn | `test_pair_guard.py`, `test_service_facts.py` |
| A short status hides current progress | Prefer a proven continuation over its stale heading | Inspect a pending item and a genuinely unrelated unread result | `test_pair_status.py` |
| Multiple views count the same expense | Keep source attribution and task overlap visible | Include a compressed archive, an unknown source and an interrupted turn | `test_usage_detail.py` |

### Example of a useful short view

A test times out, passes on its only authorized retry and the release remains blocked because another
report is missing. A summary such as “Three checks reviewed” cannot answer the release question.
A useful short view is “Release blocked. A01 timed out and passed on its one retry. B02 has no report.
C03 passed. STOP-17 remains in force.” The lead still checks the underlying rows and the full answer.
The first failure, reason, active restriction and lack of an attempt number for C03 are all material.
This invented example illustrates the target for a short view.
