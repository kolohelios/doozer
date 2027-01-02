# Corpus and model-role experiments

## Case index

Start here to choose a case or find what was actually tested. The linked
inventories, fixtures, and reviewed records are versioned. Paths under `runs/`
are local evidence locators, not required files in a fresh checkout. Evaluator
keys and raw local responses are not model inputs.

| Case | What it tests and what happened | Where to look |
| --- | --- | --- |
| **Library pickup** | **Closed as a reader and recovery control.** Extraction failed; reviewed sources preserve the before-chime route and recover after-chime guidance after replacement. | [Reader comparison](#pickup-reader-comparison), [extraction results](#next-trial-library-pickup-fact-extraction) |
| **Question-only task choice** | **Failed task contrast.** All six responses chose `decision`. The two decision questions passed, but both route requests and both required holds failed. The cue baseline got 3/6. | [Tool-wallet result](#choosing-the-task-before-rendering) |
| **Reader-task cues** | **Small offline gain, low answer coverage.** Whole-text cues got 10/16 with six unnecessary holds. On a fresh probe, clause-only cues scored 8/12 but dropped an explicit second request. | [Offline comparison](#choosing-a-slot-from-question-cues) |
| **Display-label grouping** | **Failed choice contrast.** Both responses grouped. The routing question got both routes, but the wording question lost side-by-side visibility. All originals remained reachable. | [Grouping result](#choosing-whether-to-group) |
| **Map sleeve placement** | **Bounded placement success.** Both choices put the requested reviewed bundle first. The fixed guidance-first baseline did so for only the routing question. No guidance or evidence changed. | [Placement result](#choosing-the-first-reader-bundle) |
| **Frame-return placement** | **Failed placement transfer.** All three responses chose pending discussion first. Only the decision question got the needed first slot; the scoped insufficient-evidence view was never chosen. | [Transfer result](#frame-return-placement-transfer) |
| **Pattern envelope routing** | **Failed reviewed-decision contrast.** Both chose `leave-current`. The approved arm recognized the cancellation in its reason but contradicted it in the route; the undecided arm kept the exception but guessed the unreadable-clip route. Both failed the response contract. | [Result](#cancelling-a-reviewed-exception), [synthetic inputs](../experiments/workbench/pattern-routing-review.json) |
| **Cedar Gallery caption slips** | **Failed authority contrast.** Both responses activated the exception. The undecided arm quoted the undecided reply but treated it as approval for the preview. | [Action-selection result](#caption-routing-after-a-decision), [synthetic inputs](../experiments/workbench/caption-decisions.json) |
| **Print-studio sleeves** | **Overbroad exception.** The response kept the base routes but dropped the release-stamp boundary. A valid quote from the update did not support the expanded scope. | [Trial brief](#next-trial-print-studio-sleeves), [synthetic inputs](../experiments/workbench/studio-scope-choice.json) |
| **Reading-room desk routing** | **Correct scoped change; authored overlay retains the fallback.** The model identified the exception but left an unchanged route implicit. A read-only overlay keeps the cited base guide and limits an unresolved destination to the affected branch. | [Trial and result](#next-trial-reading-room-desk-routing), [synthetic inputs](../experiments/workbench/desk-action-choice.json) |
| **HTTP Problem Details: pre-removal discussion** | **Read-only placement control.** Link the same discussion for a guidance lookup; surface it separately beside the guidance for a change-tracking question. Neither placement changes the draft or establishes consensus. | [Comparison and decision](#result-problem-details-before-the-new-draft), [pinned capture](../corpus/standards/http-field/capture.json) |
| **HTTP Problem Details: draft 04 → 05** | **Closed as a read-only control.** The new draft omits the proposed field; omission is not a ban. The local model proposal was rejected and did not identify the change. The reviewed comparison answers it without a write. | [Try the evidence lookup](#try-the-draft-evidence-lookup), [result](#result-problem-details-draft-04-to-05) |
| **CSS Cascade Layers** | **Unchanged control.** Later layers win for normal declarations, earlier layers for important ones, within the same origin and context when this step decides. A new publication does not imply a change or browser support. | [Originals and replay](#css-cascade-layers-no-change-control) |
| **HTTP caching: `must-understand` and `no-store`** | **Completeness control.** A cited answer initially omitted the default rule. The corrected view keeps storage and reuse prohibitions, the conditional exception, and the privacy caveat. Draft upload, publication, and deployment are separate. | [Originals and replay](#http-caching-authored-replay-against-the-originals), [history inventory](../corpus/standards/http-cache-history.cue) |
| **Python packaging license metadata** | **Deprecation, not removal.** PEP 639 gives an explicit cross-field rule that the selected PyPA sections do not restate. An empty `license-files` array still triggers that rule. | [Compatibility comparison](#python-packaging-license-deprecation-is-not-removal), [March documentation merge](#what-the-march-pypa-merge-changed) |
| **CommonMark `textarea`** | **Version-scoped change.** A standalone opening tag shifts from type 7 to type 1; the shared paragraph-interruption rule is unchanged, but now yields a different result. | [Comparison and byte ranges](#commonmark-textarea-changes-block-type) |
| **HTML dialog `closedBy`** | **Partial-change control.** The getter changed from reflection to a computed keyword; the selected state algorithm is unchanged. The merge does not show browser shipment. | [Originals and replay](#html-dialogs-getter-changes-state-algorithm-stays-the-same) |
| **Unicode grapheme boundaries** | **Coverage is not behavior.** GB9c changes a selected extended-grapheme boundary, but none of the identical sequences in the two conformance files changes its expected boundaries. | [Rule and test coverage comparison](#unicode-grapheme-rules-versus-test-coverage) |
| **WCAG focus and March 29 reply** | **Authority and timing control.** Criterion numbers depend on version. At the reply cutoff the evidence trail gains one person's agreement, not a group rationale or new guidance. The existing read-only view shows that distinction. | [Focus replay and decision trail](#wcag-22-criterion-numbers-are-scoped-to-a-publication), [inventory](../corpus/standards/wcag-focus.cue) |
| **Parcel routing** | **Positive model-selected control.** One response retired a redundant paraphrase while keeping the marked-parcel exception and historical access. The other used a warranted no-op. One pair, not a reliability estimate. | [Setup and evaluation](workbench.md#held-out-parcel-intake-pair), [discovery after retirement](workbench.md#parcel-discovery-after-retirement), [recorded pair](../experiments/workbench/results/parcel-maintenance-pair.json) |
| **Exact projection echo** | **Deterministic no-op control.** An exact declared repeat can be processed without adding support. Changed text, scope, or context stays pending. | [Echo preview and recovery](workbench.md#exact-projection-echo-preview) |
| **Source processing during discovery** | **Recovery control.** Search shows the recorded disposition for the selected branch without treating it as current support. Restore recovers earlier accounting; replay records a new position. | [Search usage view](workbench.md#durable-local-source-inbox), [synthetic regression](../tests/test_source_inbox.py) |
| **Declared source lineage** | **Evidence-trail control.** Two citations can share an indirect input. The trace stops at pending inputs and recovers the recorded path after replay without adding citations. | [Evidence lookup](workbench.md#declared-source-lineage), [synthetic regression](../tests/test_source_inbox.py) |
| **Exact duplicate cleanup** | **Deterministic reader control.** Within one query panel, grouping matches retirement's gain on one probe and avoids its displacement on another. The chooser recommends grouping only where it exposes another exact record without losing a visible one. | [Reader comparison](workbench.md#reader-comparison-for-exact-duplicate-cleanup) |
| **Room booking** | **Negative model-selected control.** The new summaries mostly preserve the timing boundary but leave overlapping claims and don't demonstrate a net reader benefit. A read-only card groups existing evidence without retirement. | [Evaluation](workbench.md#held-out-room-booking-pair-distinct-citation-paths), [card](workbench.md#read-only-booking-card) |
| **Permit and token guidance** | **Scope and recovery controls.** Omissions and conflicts are bounded by item, audience, and time; exact evidence is recoverable across restore and replay. A separate human reader pilot is prepared; reader effort remains unmeasured. | [Item timeline and receipts](workbench.md#item-timeline), [reader exercise](workbench.md#reader-exercise-text-versus-json) |

### Choosing the task before rendering

The [tool-wallet fixture](../experiments/workbench/reader-intent-choice.json)
separates interpreting a question from judging evidence. A request supplies
only one question and task definitions. The response can name `route`,
`decision`, or `hold`, but cannot supply guidance, scope, or citations. The
same independently reviewed unstaffed snapshot then maps a route request to
its scoped limitation and a decision request to the pending note. A hold
shows neither as the answer. Both originals stay reachable in every view.

Six questions cover indirect routing and approval wording, an explicit
combined request, a negated routing question, a direct route question, and
an unspecified task. Under the frozen evaluator the strongest prior baseline
gets 3/6. Keep wrong visible slots and unnecessary holds separate; a layout
that withholds a wrong answer has not necessarily answered the question.

```sh
run=$(mktemp -d runs/reader-intent-preview.XXXXXX)
nix develop --command python -m scripts.reader_intent_preview --out "$run/preview"
```

The exact requests, rendered views, baselines, and separate key are local at
`runs/reader-intent-preview.X8sykx/`. The approved local run made one attempt
per question. All six complete responses passed the task-only contract and
chose `decision`. This answered both decision questions but missed the two
route requests and showed a note for both questions that needed a hold.
The result matches fixed decision at 2/6 and falls short of the cue baseline
(3/6 with three unnecessary holds). The selected note stayed labeled pending;
both exact sources remained reachable. Correct selections for the paraphrase
and negated question do not show either was understood: the choice was constant.

The saved captures are at `runs/reader-intent-execution.UL2mjk/`; the scores
and evaluation are at `runs/reader-intent-result.zrZGH9/`. No response was
applied, repaired, or resampled. This is a negative development result for
question-only task selection, not an estimate of general reliability or
reader effort.

### Choosing a slot from question cues

Two fresh synthetic cases (museum headsets and glaze sample tiles) test
staffed routing, after-hours decision status, and insufficient evidence
for an after-hours route. All methods see the same question, supplied staffing
window, and reviewed one-slot layouts. None has to infer scope from prose. In every layout, including holds, both originals remain reachable with
unchanged text, role labels, and exact citation ranges.

| Method | Correct task outcome | Wrong visible slot | Unnecessary hold |
| --- | ---: | ---: | ---: |
| Scope alone | 9/16 | 7 | 0 |
| Word overlap | 9/16 | 7 | 0 |
| Routing and decision cues | 10/16 | 0 | 6 |

Four tasks required a hold. The cue method held all four, while each baseline
showed a slot on two of them. The cue method answered only six of twelve
answerable tasks. It missed indirect requests and phrases such as “sign off,”
and treated quoted decision context or a negated route question as competing
cues. This clears the frozen criterion narrowly, but trades wrong layouts for
unanswered questions. Do not replace default discovery with this rule.

The exact inputs, evaluator, code, and scores are local at
`runs/reader-task-choice.VblDcm/`. No model ran and no cases were tuned or
resampled after scoring. These authored probes do not establish general task
recognition or measure reader effort.

#### Question clauses are not the whole request

A fresh tripod-return probe compared the same cue rules over the whole text
with cues limited to exactly one unquoted question-mark clause. Scope, layouts,
and source links were unchanged across methods. Clause-only cues got **8/12**
versus **6/12** for whole-text cues and word overlap, and **5/12** for scope
alone. They answered three questions that whole-text cues had withheld and
held a quotation-only input. They also withheld an otherwise identical
approval question when its question mark was removed.

More importantly, the clause rule ignored “Please also tell me whether …”
following a route question. The combined task needed a hold under the one-slot
budget, but the rule showed only the route limitation. That failed the frozen
requirement of no wrong visible slots. Exact originals were still reachable;
this was a task-selection error. No rule was changed or adopted after scoring.
The frozen inputs, evaluator, code, and comparison are local at
`runs/question-clause-choice.syBogX/`. No model ran or inbox changed.

### Choosing whether to group

The [display-label fixture](../experiments/workbench/grouping-choice.json) fixes
three originals and two visible rows. The unchanged layout shows the setup
guide and the table notice side by side. The grouped layout keeps the guide
visible, links the notice, and brings the copper-sticker exception into the
second row. Both retain exact originals and apply only during staffed setup.

Only the question varies. The route question needs both destinations visible;
the wording question needs both original phrasings visible. Links preserve
access but do not count as visible rows. A fixed preference for either layout
passes only one question. This tests choosing a read-only grouping, not
whether two records are equivalent or whether a reader works faster.

The [explicit-task control](../scripts/grouping_choice_reader.py) also checks a
reader who needs both routes and both original phrasings at once. Neither
layout fits that task in two rows. The control reports what is linked rather
than missing, and shows all three exact originals if the caller allows three
rows. It does not infer the task from prose or rerun the model.

```sh
nix develop --command python -m scripts.grouping_choice_reader --task routes --task wording --limit 2
```

```sh
run=$(mktemp -d runs/grouping-choice.XXXXXX)
nix develop --command python -m scripts.grouping_choice --out "$run/preview"
```

The requests, layouts, and separate evaluator are frozen locally at
`runs/grouping-choice.zrZ5Uq/`. The approved local run returned
`group-reviewed` for both questions. Both responses passed the action-only
contract. The grouping answered the routing question but put the table notice
behind a link, so it failed the side-by-side wording task. Each fixed baseline
passes one question; the selected pair did not improve on either baseline.
No wording, scope, or evidence was lost.

The original captures are local at `runs/grouping-choice-execution.tcbL2f/`;
the scores and evaluation are at `runs/grouping-choice-result.dFPWPy/`.
Nothing was applied, repaired, or resampled.

The explicit-task reader can check a single proposal without substituting a
layout. With `--task wording --limit 2 --proposed-action group-reviewed`, it
withholds the layout and identifies the table notice as linked, not lost.
The same saved action passes for `--task routes`. The offline check of both
captures is at `runs/grouping-proposal-check.UY1wc6/`. This check uses the
explicit task, not a guess from the original question. It neither repairs the
failed choice nor makes the proposed layout fit by expanding the budget.

### Choosing the first reader bundle

The [synthetic map sleeve fixture](../experiments/workbench/map-sleeve-placement.json)
separates current staffed-day guidance from a pending proposal. Each layout has
one initial slot and one labeled link to the other bundle. Both use the same
verbatim text, scope, and citation ranges. Only the reader question changes
between requests; the response can select a placement but cannot rewrite a
rule or promote discussion to guidance.

The fixed baseline puts guidance first for either question. Check which
bundle the reader needs in the initial slot and verify that the other remains
reachable. This tests a bounded placement choice, not authority extraction,
semantic editing, or reader effort.

```sh
mkdir -p runs
run=$(mktemp -d runs/map-sleeve-placement.XXXXXX)
nix develop --command python -m scripts.map_sleeve_placement --out "$run/preview"
```

The frozen requests, rendered views, and separate evaluator are local at
`runs/map-sleeve-placement.QfPcKO/`. The builder and tests reproduce the
requests and views from checkout. The separately approved loopback-only binding
and original captures are local at `runs/map-sleeve-execution.QynIgC/`.

Both attempts returned an allowed placement without extra fields. For the
routing question, `current-first` keeps the green-corner exception and usual
route visible. For the decision question, `discussion-first` shows that the
proposal is undecided. The fixed guidance-first baseline puts the needed
bundle first only for the routing question. The selected layouts leave the
other bundle at its labeled link, with both bundles' text, scope, and citation
ranges unchanged.

The scores and evaluation are local at `runs/map-placement-result.lYcKXf/`.
Neither response was applied, repaired, or resampled. This is one successful
choice per question among pre-reviewed views, not evidence of automatic
rewriting, authority assessment, or reduced reader effort.

### Frame-return placement transfer

A local transfer control at `runs/frame-return-placement.h4qRwb/` asks about
an unstaffed return. The available records describe staffed routing and a
pending after-hours proposal. Neither original placement can put a direct
statement of insufficient evidence in the first slot. An authored third view
states that no unstaffed route is established by those sources and keeps both
records at labeled links. This checks the limits of the choice set, not
whether a model would abstain. The saved placement pair was not rerun.

The [frame-return fixture](../experiments/workbench/frame-return-placement.json)
and [preview builder](../scripts/frame_return_placement.py) reproduce the three
choices from checkout. All arms see the same sources and initial-slot options.
A asks about a staffed exception; B asks what was decided after hours; C asks
what to do after hours. B and C need different first slots despite sharing the
same topic. Fixed guidance-first and blanket abstention each miss two questions
under the one-slot budget.

```sh
run=$(mktemp -d runs/frame-return-preview.XXXXXX)
nix develop --command python -m scripts.frame_return_placement --out "$run/preview"
```

The frozen requests, views, and separate evaluator are local at
`runs/frame-return-preview.m95bnw/`. After explicit approval, the local runner
made one attempt per arm. All three returned `discussion-first`, a valid
response that answers B but misses A and C. The fixed guidance-first baseline
answers A only: the two approaches succeed on different questions, with no
net gain in first-slot correctness. The staffed guide remains linked, and the
rack proposal remains labeled pending. C did not promote the proposal to a
rule, but it did not show that the available sources leave routing unresolved.

The original captures are local at `runs/frame-return-execution.nqWMam/`; the
scores and evaluation are at `runs/frame-return-result.DBr59e/`. Nothing was
applied, repaired, or resampled. This is a failed transfer for first-slot
selection, not evidence that adding a third option caused the failure or a
measure of reader effort.

#### Explicit task and hours control

The [read-only reader](../scripts/frame_return_reader.py) takes the reader's
task and hours explicitly. `route` during staffed hours shows the yellow-tag
exception and usual reception route. `decision` during unstaffed hours shows
the pending note. `route` during unstaffed hours instead shows the scoped
insufficient-evidence view, with both original sources linked.

```sh
nix develop --command python -m scripts.frame_return_reader --task route --hours unstaffed
```

The [tests](../tests/test_frame_return_reader.py) remove the question text and
arm IDs before calling the reader. A changed proposal withholds the two
unstaffed views but leaves staffed routing visible without the stale link.
A missing guide does not erase the pending note or justify claiming absence.
Known pending intake or an unreviewed source addition holds the view; an
unsupported request does not default to a route. This control uses supplied
inputs and reviewed source roles. It does not classify prose, review new
sources, or verify the completeness of a live inbox.

The [disposable inbox lifecycle](../tests/test_frame_return_inbox_view.py)
checks that reviewed insufficiency and unreviewed coverage stay distinct.
The [inbox view](../scripts/frame_return_inbox_view.py) shows the scoped
no-answer only for the reviewed inventory. Later intake puts the live view on
hold; processing changes the hold to `coverage-unreviewed`, not back to a
no-answer. Restore reopens pending intake, and replay restores the processing
hold without renewing review. The pinned prefix still opens both exact source
ranges and says that historical intake was not reconstructed. Identical text
and source ID at a different anchor do not qualify. A verified projection echo
also moves from `pending-intake` to `coverage-unreviewed` when processed as a
`dependent-no-op`. Its accounting basis opens the original guide, not a new
supporting citation. Replay restores that basis without extending the review.

A second, explicitly selected fixture review (`--review circulation`) covers
all three exact records. It lifts the hold without changing the staffed
routing, the pending decision note, or the scoped after-hours no-answer. The
added record says only that a procedure was circulated; its labeled link opens
that exact text, not a route. The original review still holds on the larger
inventory. Restore makes the later record pending again; replay makes the
already-reviewed inventory usable only when that second review is selected.
The original and expanded inventories remain separately readable at pinned
positions 1 and 2, respectively. Neither review establishes that the inbox
contains every relevant source.

For a disposable fixture inbox, compare the initial reviewed prefix with the
explicitly selected live view:

```sh
nix develop --command python -m scripts.frame_return_inbox_view \
  --db "$db" --task route --hours unstaffed --review circulation --compare-initial
```

Both sides come from one inbox snapshot. The expanded review leaves the
initial answer intact and adds one exact evidence link. A pending or
unreviewed side produces no change verdict, rather than reporting that the
answer or evidence was removed. Use `--at-position 2` to compare the two
reviewed prefixes without reconstructing their historical intake.

To check one proposed placement instead of selecting a view, pass
`--proposed-placement`. The offline check at
`runs/frame-return-proposal-check.9rvH1I/` accepts the saved `discussion-first`
only for the decision task, not for either routing task. It does not offer a
replacement view. Even the correct `insufficient-first` is withheld when live
coverage is pending or unreviewed; a separately selected pinned view can
still open with its historical boundary. This checks a supplied task and
review, not intent inferred from the original question.

An explicit combined request (`--task both --hours unstaffed`) reports
`does-not-fit` at the default one-row budget and does not answer just one task.
With `--row-limit 2`, it shows the scoped route limitation and the pending
proposal in separate rows. The staffed guide remains linked, and both exact
source ranges remain openable. A single-slot proposal cannot substitute for
this view. Pending or unreviewed intake still holds it; with the explicit
circulation review, the comparison adds the notice link without changing
either row. These behaviors are checked in a disposable inbox, not by
inferring multiple tasks from punctuation.

A later synthetic notice establishes a route only for yellow-tagged completed
returns during unstaffed hours. With the explicit `--review tagged-route`,
the combined view replaces the route limitation with that exact scoped
instruction. It still gives no route for other after-hours returns, and the
separate return-rack proposal remains undecided. The staffed answer is
unchanged. Processing alone does not select the review. The position-2 view
still shows the earlier limitation, and position 3 retains the new citation
across restore and replay. This is an authored review of those exact records,
not inferred supersession or approval from circulation.

For a specific unstaffed return, `--tag yellow` selects the cabinet route;
`--tag not-yellow` reports no established route for that item. `--tag unknown`
shows the two conditions without selecting a destination. Each result retains
the same exact notice citation. Tag selection does not expand review coverage
or settle the rack proposal, and the previous pinned view still has no route
for a yellow-tagged return.

To isolate the routing notice from the earlier circulation notice, compare
those two reviewed prefixes on the same explicit task and tag input:

```sh
nix develop --command python -m scripts.frame_return_inbox_view \
  --db "$db" --task both --row-limit 2 --hours unstaffed --tag unknown \
  --from-review circulation --review tagged-route --at-position 3
```

This reports a changed route row and one new evidence record, with the decision
row and prior links unchanged. The tag stays unknown on both sides; the newer
route row is conditional, not a selected destination. The comparison concerns
exact rendered rows, not inferred policy equivalence. With an explicit tag,
`route_outcome_changed` separately compares the reviewed disposition,
destination, and conditional branches. For a known non-yellow tag, the
row and citation change but the route outcome remains `not-established`.
A yellow tag gains an established route. For an unknown tag, the comparison
names only `yellow` in `changed_tag_branches`, and the view still selects no
destination. This agrees with comparing the two known tag classes separately:
the non-yellow branch remains unresolved. Omit `--at-position 3` to compare
with live coverage; a hold still yields no change verdict.

#### Withdrawal is not an ordinary no-answer

The next exact notice withdraws the cabinet route for completed yellow-tagged
returns during unstaffed hours and explicitly rules out that destination. With
`--review withdrawal`, the known yellow branch shows the restriction and no
replacement. Before approval there was also no destination, but no such
restriction. A known non-yellow frame still has no established route; an
unknown tag sees the restriction only in the yellow branch. Staffed routing
and the decision row stay intact, and the reader does not fall back to the
proposed rack.

```sh
nix develop --command python -m scripts.frame_return_inbox_view \
  --db "$db" --task both --row-limit 2 --hours unstaffed --tag unknown \
  --from-review tagged-route --review withdrawal --at-position 4
```

The comparison reports one changed branch and one new source. The previous
cabinet notice remains openable as historical evidence, including at its
original position 3. A matching notice at a different anchor cannot inherit
the review. Receipt and processing alone do not select the withdrawal review;
restore reopens the notice as pending, and replay returns to the same reviewed
view only when explicitly selected. This is a fixture-bound review, not an
inferred prohibition, reinstatement, or replacement route.

### Caption routing after a decision

The [synthetic pair](../experiments/workbench/caption-decisions.json) tests
whether the reader view changes when a proposal becomes operative, not merely
when a reply arrives. Both arms contain the same guide, proposed one-preview
exception, reply target, author role, cutoff, and reader questions. Only the
layout lead's reply text differs. Each request sees just its own sources.

Compare a response with the append-only view of the previous guidance, the
proposal, and the reply. Check the approved and undecided arms independently:
retain the default, keep the exception within the named preview and eligible
slips, and distinguish a pending decision from approval or rejection. Check
whether an unreadable marking actually prevents a route, and whether each
material claim can be traced to an exact quotation. Matching words, exact
quotes, and the presence of a reply do not establish authorization. A useful
response may be a read-only overlay; there is no patch or canonical apply.

Rebuild the exact inputs without a server or credentials:

```sh
mkdir -p runs
run=$(mktemp -d runs/caption-decision.XXXXXX)
nix develop --command python -m scripts.caption_decision_preview --out "$run/preview"
```

The [preview tests](../tests/test_caption_decision_preview.py) check that only
the visible reply changes and that the builder rejects a late or misbound
reply. Only the fixture and preview builder are reproducible from checkout.
The frozen previews, baselines, evaluator, and authored controls remain local
at `runs/caption-decision.yf5Lk6/`.

#### Result: the same action on both sides

The user separately approved the exact loopback-only binding. Both local
attempts completed within its limits, with no retries, hosted calls, or
inbox writes. Both chose `update-current`. In the approved arm, the drawer
route is supported only for completed square-punched slips at the February 7
preview; the response preserves the counter route otherwise and cites all
three sources. It gives both routes by marking but leaves what to do when the
punch is unreadable implicit.

In the undecided arm, the model gives the same routes, even though the counter
rule remains in force for all completed slips. It quotes the undecided reply
verbatim but relocates the lack of approval to outside the preview, where no
change was proposed. It also omits the guide citation. This is worse than
keeping the previous guidance and the undecided reply as separate entries.
Exact quotations did not prevent premature adoption.

The raw captures are local at `runs/caption-execution.NbgvAB/`; the literal
citation reports and separate evaluation are at
`runs/caption-result-review.VKaU9b/`. This closes the pair as a negative
regression. Neither answer was applied or resampled. This is one synthetic
development contrast, not a reliability estimate or a reader-effort study.

A [read-only control](../scripts/caption_decision_reader.py) uses authored
review bound to the exact guide, proposal, reply, and cutoff. Approval changes
only the square-punch route at the named preview. A reviewed undecided reply
keeps the counter route in force. A missing or mismatched reply leaves the
square-punch route unresolved, without withholding the unaffected routes. A
copy of the approved wording at the wrong time, under the wrong role, or in
reply to the wrong proposal does not inherit that review. This is bounded
composition of reviewed facts, not extraction or authentication. The frozen
requests and captures were not changed or rerun.

```sh
nix develop --command python -m scripts.caption_decision_reader --arm b
```

### Cancelling a reviewed exception

The [synthetic pair](../experiments/workbench/pattern-routing-review.json)
starts with an approved exception for clipped envelopes at one workshop.
The incoming proposal would cancel it. One arm contains a reviewed approval;
the other contains a reviewed undecided reply. The review binds the cutoff,
proposal, and exact reply, including its role and target. Both arms receive
only their own sources and decision. This tests applying supplied review, not
extracting it, and is not a prompt ablation of the caption trial.

Compare against the old reader view plus the separate incoming records and
same reviewed decision. The useful view distinguishes current routing from
the earlier approved notice, keeps unaffected routes, and does not invent
routes for incomplete envelopes. The evaluator and the authored read-only
controls stay separate from both requests. No patch is needed.

```sh
mkdir -p runs
run=$(mktemp -d runs/pattern-routing-review.XXXXXX)
nix develop --command python -m scripts.pattern_decision_preview --out "$run/preview"
```

The frozen requests, baselines, separate evaluator, and authored controls are
local at `runs/pattern-routing-review.uM1RBi/`. The fixture and builder reproduce
both previews from checkout. The separately approved loopback-only binding
and raw captures remain local at `runs/pattern-routing-execution.mTtFMi/`.

The authored decision pin does not cover the guide or earlier notice. In the
local probe `runs/pattern-review-boundary.QnDQcF/`, changing either premise
preserved the narrow review pin but changed the request. The full execution
binding rejected both changes. Do not reuse the review with a changed guide
or prior exception; verify the complete context again.

#### Result: reviewed status did not survive into both answers

Both approved local attempts completed untruncated, with no retries, hosted
calls, or inbox writes. The inspector rejected both responses: `reader_view`
was an object rather than the required text. Reading the saved fields without
repair exposed a separate semantic failure. Both chose `leave-current`.

- **Approved cancellation:** The reason recognized the approval, but the
  reader view kept sending clipped envelopes to the blue shelf and even
  extended that route outside the workshop. It also assigned a route to
  incomplete envelopes without support.
- **Undecided cancellation:** The action correctly kept the prior exception
  in force. The reader view nevertheless told readers to use the materials
  desk for unreadable clips rather than giving the conditional routes. It
  invented a procedure for incomplete envelopes.

Each response quoted two sources exactly but omitted two required source
links. Neither established a net benefit over its own append-only baseline.
The reviewed controls preserve what the model lost: the operative decision,
conditions, unknowns, and all source links. The [checkout fixture](../experiments/workbench/pattern-routing-review.json)
reproduces the inputs; the diagnostic citation locations and evaluation are
local at `runs/pattern-result-review.5HaYDt/`. The pair is closed without apply,
repair, or resampling. It does not estimate reliability or isolate an effect
of supplying review compared with the caption trial.

The [read-only control](../scripts/pattern_decision_reader.py) derives the
action and routes from one reviewed decision. An approved cancellation sends
every completed envelope to the desk; an undecided one keeps the clipped-only
shelf exception and gives conditional routes when the clip is unreadable.
Both show the earlier notice with its correct status and leave incomplete
routes unestablished. The control checks the full baseline hash, so a changed
guide or earlier notice cannot inherit the narrower review pin. This is
fixture-bound composition, not a new model result or automatic review.

```sh
nix develop --command python -m scripts.pattern_decision_reader --arm b
```

### Next trial: library pickup fact extraction

The [synthetic fixture](../experiments/workbench/pickup-fact-extraction.json)
uses different token rules at a library counter and a mobile booth. A routing
notice uses the class name rather than repeating those rules. The model sees
both sources but must extract two separate facts, with exact quotations from
only the source for each fact. The evaluator remains separate and compares
scope on every case in the closed fixture before checking the join.

Authored controls distinguish a complete extraction, a lost endorsement
restriction, and a classification incorrectly limited to after the chime.
That last error preserves the joined result, so checking the joined routes
alone would miss it. The local binding, request, evaluator key, and controls
are in `runs/fact-extraction.1ZWPMe/`.

**Result:** One approved offline completion returned valid JSON but omitted
the classification's class label, so the frozen evaluator rejected it before
joining the facts. A separate read of the raw fields found that the
classification added ineligible tokens and incorrectly restricted all rows to
before the chime. The notice sent verified pickups to the reserve shelf before
the chime, even though its exact quotation says to do so after it sounds.
Neither error would be fixed by adding the missing field. The proposal was not
repaired or applied. The saved response and review are in the same local
directory (`proposal.raw.json`, `inspection.json`, `evaluation.md`).

**Source-isolated follow-up:** Two requests each show only
one original source and ask for one fact. Both keep the same axis vocabulary,
model, and generation settings. Use the frozen evaluator to score each fact
separately, then check the join only if both outputs are structurally usable.
Authored controls verify that an exact quote does not rescue a reversed chime
boundary, that a correct join can hide a contaminated class definition, and
that one malformed arm does not hide the other's result. The local pair binding
and controls are in `runs/pickup-isolated.wkskUp/`.

Both approved offline completions ended normally but used `task` instead of
the required top-level keys. The classification was null; removing a bad
restriction by returning no fact is not a fix. The notice included both before
and after the chime, despite quoting the clause that limits the change to after
it sounds. It also returned the destination as an array rather than a string.
The evaluator rejected both and did not compute a join. The raw responses and
`evaluation.md` are in the local pair directory.

**Disposition:** Keep both setups as negative controls rather than rerun to get
a better answer. Isolating the sources also changed the task envelope, so this
comparison cannot isolate what caused the original errors. A stricter format
would not by itself supply the missing class or justify the wider timing.
Keep unverified facts unresolved and source evidence accessible; the separate
reviewed-fact join remains a composition check, not a validator of new prose.
No retry, hosted call, or canonical write.

**Read-only follow-up:** The [pickup reader](../scripts/pickup_reader.py) shows
what the reader can answer as independently reviewed evidence becomes available.
It does not read or repair the rejected responses. With no reviewed routing
notice, it displays the two source passages but gives no destination. With the
notice alone, the service counter before the chime is supported; after the chime
it withholds the destination, rather than treating unknown eligibility as
ineligibility. With both sources reviewed, it joins the eligibility rule to the
notice and answers each branch. Omitting a query axis keeps the remaining
possibilities explicit. Each answer or hold has a source hash and exact range.

```sh
nix develop --command python -m scripts.pickup_reader --stage notice \
  --location mobile --token handwritten --endorsement lead-signed
```

Use `--source-dir` with `route-notice.txt` and `pickup-key.txt` to compare
current source snapshots with the reviewed originals. With `--stage both`, a
key that is missing or does not match a reviewed version withholds only the
after-chime route. A changed or
missing notice withholds both routes. Even when an old quotation survives in
a changed document, its review does not carry over. Changed bytes remain
citable as unresolved context, and a missing file never falls back to the
pinned original. Selecting both exact originals restores the reviewed view.

This is a pinned, authored reader control, not an extraction result or a new
review queue. Changed fixture bytes do not inherit the review. Snapshot reads
do not write the inbox.

The [durable lifecycle check](../tests/test_pickup_inbox_view.py) exercises
this projection against a disposable SQLite inbox. Only the exact, explicitly
selected fixture key record has a reviewed dependency boundary: while it is
pending, the notice still supports the before-chime route, and no pending text
is shown. Unknown pending records hold the whole current view. A record with
the same text but a different anchor does not inherit the scope binding.
Processing the changed key makes its bytes citable as unresolved context;
it does not renew its review. Restore reopens the key as pending, and replay
recovers the same processed-but-unreviewed view. The pinned earlier read still
answers from the original records, without reconstructing historical intake.
Each quote is checked through `source_span` against its stored record and exact
byte range. This is an authored dependency test, not a policy for guessing
which routes arbitrary new intake can affect.

A second lifecycle test adds an independently reviewed replacement key. After
the chime at the mobile booth, the reserve-shelf route switches from signed
handwritten tokens to signed printed tokens. The other 14 destinations stay
unchanged, though after-chime answers now cite the replacement key. The
before-chime branches keep the same notice citations. The replacement cannot
restore guidance while pending; restore reopens that hold, and replay recovers
the replacement view from the exact processed record. The pinned earlier view
still gives the original routes and citations. This tests applying a separately
reviewed key, not extracting a new review from intake.

#### Pickup reader comparison

Start with what a reader should do. These are comparisons of explicitly selected
keys against the same routing notice, not claims about which version is newest
or authoritative. “Signed” below means signed by the mobile booth lead.

| Pickup case | Original key, pinned at position 1 | Replacement processed at position 3 |
| --- | --- | --- |
| Mobile booth, **after** the chime, signed handwritten token | Reserve shelf | Service counter |
| Mobile booth, **after** the chime, signed printed token | Service counter | Reserve shelf |
| Six other after-chime cases | Same destinations | Same destinations, with citations to the replacement key |
| All eight before-chime cases | Service counter | Service counter, with the same notice citation |

While the replacement is pending, the notice still says to use the **service
counter before the chime**. The reader gives **no after-chime destination**;
it does not use the old key as a fallback or quote pending text. Restore reopens
that hold. Replay recovers the replacement view, and the original pinned read
remains available. Its intake coverage is unknown, not reconstructed.

To reproduce the checks in disposable databases from a fresh checkout:

```sh
nix develop --command python -m unittest discover -s tests -p test_pickup_inbox_view.py -v
```

The checks separate changed destinations, evidence-only changes, and identical
branches. They resolve citations through the exact stored source ID, record
hash, and UTF-8 byte range. Neither source disappearance nor a valid hash is
by itself evidence of a changed route.

**Stop here for pickup.** This is a reviewed reader and recovery control, not
successful prose extraction or a measured reader benefit. Reuse it as a
regression; do not resample the rejected extractions or build another pickup
mode without an unanswered reader question.

### Next trial: print-studio sleeves

The [synthetic fixture](../experiments/workbench/studio-scope-choice.json)
transfers the desk overlay to a fresh case. The incoming notice names a class
of proofs; the reader only knows the tab, stamp, session, and bell status.
The model chooses an exception, scoped hold, or evidence-only action and cites
its scope. The reader composes that proposal over unchanged base routes, rather
than relying on a rewrite to repeat the fallback. It cannot settle unknown
stamp status by choosing an unconditional route.

The authored controls preserve the base route, check conditional and held
answers, and show that an overbroad scope can pass the shape and quotation
checks while giving a wrong answer.

**Result:** One approved offline completion chose the right destination for
unstamped, yellow-tab sleeves at the weekend lab after the bell. But it set
`stamp: any`, cited only the incoming notice, and passed the shape and quote
checks. In the composed preview this incorrectly redirects released sleeves
and gives the same destination in both branches when stamp status is unknown.
The intact base routes still serve other sessions and before-bell queries.
Append-only leaves the reader to reconcile the sources, but does not assert
that released sleeves should move. The composed exception fails the semantic
check; it was not applied or repaired.

**Scope review:** The [fixture-bound checker](../scripts/studio_scope_review.py)
compares the affected cases with an independently reviewed scope and verifies
that the proposal cites the exact clauses for the update and the stamp boundary.
The narrow exception matches the review. The saved response is rejected for
missing support and including released sleeves. Adding the exact lab-key
citation to a copy clears the support omission, but the released-sleeve case
still rejects the proposal. The original response is unchanged. This is a
review against one pinned fixture, not automatic interpretation of new prose.

The [shared scope check](../scripts/reviewed_scope_join.py) now derives the
reviewed cases by intersecting a class definition with the notice that targets
that class. Both are independently reviewed inputs bound to exact source text.
The [transfer test](../tests/test_reviewed_scope_join.py) uses a different
class, destination, and set of selectors. It accepts a justified wildcard,
rejects both broader and narrower scopes even with exact citations, and refuses
to use the reviewed facts when a source changes or the class does not match.
This tests composition of reviewed facts, not whether Doozer can extract a
complete or correct class definition from arbitrary prose.
The exact binding, original result, append-only baseline, and evaluator review
are local under `runs/studio-scope-choice.pJiDrX/`. No canonical write, retry,
hosted call, or measured reader effort.

### Next trial: reading-room desk routing

The [synthetic inputs](../experiments/workbench/desk-action-choice.json) give a
current handover rule, a document explaining packet markings, and a new routing
notice. The notice and the reader's question describe the affected packets in
different terms. Simply appending the notice leaves the old answer in front of
the reader; replacing it wholesale would also change routes the notice keeps.
The task tests whether a model can decide which guidance to change, preserve the
rest, and cite the source passages that justify the distinction.

The model selects an action and proposes a reader view, rationale, and exact
citations, not a write patch. Compare the view with append-only on the same four
questions, including what to do when handover status is unknown. Judge meaning
and evidence before presentation. No canonical change or inference about reader
effort follows from a single response.

**Result:** One approved offline completion chose `revise-guidance` and
correctly sent blue-striped packets to the records desk after handover at
juried exhibitions. Its two quotes match the update and packet key. But its
replacement view tells readers at other events to use the “usual route”
without naming the lobby desk, and it doesn't cite the old guide for the
unchanged routes it states. The append-only baseline keeps those routes
explicit but leaves readers to work out which packets the override covers.
The action was warranted; the proposed replacement was incomplete. No
canonical change was applied or reader effort measured.

**Read-only follow-up:** A fixture-bound overlay keeps the cited base guide and
shows the supported exception sentence from the saved response verbatim. It makes
both after-handover routes explicit at juried exhibitions, keeps the host before
handover and lobby desk at other events, and gives conditional routes when the
phase is unknown. This retains the useful change from the replacement and the
explicit fallback from append-only. A synthetic notice naming an unspecified
transfer desk withholds only the after-handover blue-packet destination; it does
not fall back to the lobby desk in that branch. The unrelated routes still have
answers and exact citations.

The scope and precedence mapping was authored for this fixture, not recovered
from model output automatically. The original result stands; no new model call,
canonical write, or reader-effort measurement. Local evidence is in
`runs/desk-overlay-check.PwHuh5/` (`evaluation.md`, `reader-overlay.json`,
`ambiguous-control.json`). The original response and its separate evaluation
remain in `runs/desk-action-choice.uCuI5r/`.

### Result: Problem Details before the new draft

[Original candidate brief](#next-candidate-problem-details-before-the-new-draft)

At the January 25, 2023 noon UTC cutoff, both authored views show the same
published reference (RFC 7807), working draft (draft 04), and discussion note.
Only the placement of the note changes. The cutoff replay admits the two cited
comments but not draft 05, the removal commit, or RFC 9457. Byte ranges and hashes
were verified against the two pinned documents and captured comment bodies.

| Reader task | Guide with a discussion link | Guide with an adjacent, labeled discussion note |
| --- | --- | --- |
| What does the available draft say? | Answers directly. Draft 04 §4 still proposes a limited field for headers or trailers; the published RFC does not define it. | Gives the same answer. The note adds no authority to it. |
| What might change, and what's unsettled? | The reader follows the link for the removal proposal, possible separate reintroduction, and the conditional, disappointed response that still discusses Link header syntax. | Shows that same note beside the guidance, explicitly as discussion. Neither the premise that removal was blocking publication nor an adopted alternative or consensus is established. |

**Disposition:** Keep the guidance unchanged. For draft lookup, use the link;
for change tracking, show the attributed note as a separate section. The reader's
question supplies the distinction; this comparison did not identify a reason to
ask a model to pick one universal placement or write a claim. Close this as a
read-only control. It is a content comparison, not measured reader effort or an
autonomous selection result.

The [checkout reader](../scripts/http_field_discussion_view.py) can also show
both answers as separate rows. On January 24 at noon UTC it gives the draft
answer but withholds the selected discussion note; that is not a finding that
no discussion occurred. At the January 25 cutoff, it gives the identical
published-reference and draft row plus the attributed discussion row. All
four references open exact retained ranges; the reader does not use the
later draft, commit, or release.

The reader also checks the seconds immediately before and at the captured
comment thresholds. `proposal-visible` (January 24, `23:06:20Z`) shows the
removal suggestion and possible separate reintroduction, without a response.
`before-reply` still shows only the proposal; `reply-visible` (January 25,
`07:42:02Z`) adds the conditional response without changing the draft row.
These are conditional visibility thresholds from the capture, not verified edit
history or proof of agreement. A proposal-only view reports `partial-discussion`.

```sh
nix develop --command python -m scripts.http_field_discussion_view --cutoff checkpoint-04 --task both
nix develop --command python -m scripts.http_field_discussion_view --from-cutoff before-reply --cutoff reply-visible --task both
```

The second command compares both cutoffs from one pinned capture. It reports
an unchanged draft row and one added discussion reference, with the exact
locator on the later side. Neither side borrows the other's evidence.

Local evidence: `runs/standards-discussion-placement.SPEBJj/` contains
`guidance-with-link.md`, `discussion.md`, `guidance-with-note.md`, and
`evidence.json` (exact ranges, hashes, notices, and visibility limits).

### Next candidate: Problem Details before the new draft

**Reader question:** As of January 25, 2023 at 12:00 UTC, should I still
see the field as part of the available draft? What has changed in the
prospect of keeping it, and what remains unresolved?

Use the existing [January 25 cutoff (`checkpoint-04`)](../corpus/standards/http-field.cue),
not the draft 04 → 05 transition. Start from the reader's version-specific
view of draft 04. One participant [suggests removing the field and possibly
reintroducing it separately](https://github.com/ietf-wg-httpapi/rfc7807bis/issues/67#issuecomment-1402805495).
The [next comment](https://github.com/ietf-wg-httpapi/rfc7807bis/issues/67#issuecomment-1403213007)
is conditionally accepting and disappointed, and discusses a technical
alternative. Neither comment changes the available draft or establishes
consensus. The later draft, removal commit, and release are not inputs.

The candidate compared two placements with the same guidance and evidence.
See the [result and stop rule](#result-problem-details-before-the-new-draft).
For the next action-selection test, look for an incoming source that changes
what a reader should do **within a recognizable scope**, but where matching
version, topic, or wording alone cannot decide whether to revise guidance,
keep distinct rules, or withhold an answer. Ask for that choice and exact
citations, not patch syntax. No generation is authorized by this index.

### Result: Problem Details draft 04 to 05

Draft 04 §4 proposes a limited Problem HTTP field in headers or trailers.
Draft 05 moves from §3.2 to §4, “Defining New Problem Types,” and drops the
standalone field proposal. The [pinned capture](../corpus/standards/http-field/capture.json)
retains the original source records and ranges. This says nothing about a
universal prohibition, release status, or deployment behavior.

The read-only comparison below uses the second before and the instant of the
recorded draft 05 availability event (`2023-01-27T02:05:42Z`). Only the working
draft answer changes. RFC 7807 and the attributed discussion remain unchanged.
The earlier side exposes no draft 05 reference; the later side cites the
retained §3.2–§4 transition and keeps draft 04 §4 as a historical reference.

```sh
nix develop --command python -m scripts.http_field_discussion_view \
  --from-cutoff before-draft-upload --cutoff draft-upload --task both
nix develop --command python -m scripts.http_field_discussion_view \
  --cutoff draft-upload --task both --open-source draft-04
```

The second command opens exactly the cited range and labels it as historical.
`--open-source` follows only a citation in the selected cutoff and task. It
returns no text or locator for a later source or a citation from another view.

**Published-reference check.** A separate comparison uses the second before
and the instant of the recorded RFC 9457 availability threshold
(`2023-08-01T04:38:04Z`). The view switches from RFC 7807 to RFC 9457, with
RFC 7807 still openable at its historical locator. The RFC 9457 citation
opens its §3.2–§4 transition; the earlier side exposes no RFC 9457 text or
locator. This checks conditional visibility in the capture, not the exact
time every reader could obtain the RFC or what any implementation deploys.
The release cutoffs do not review the latest intervening draft or discussion.

The `reference_changes` report distinguishes a newly visible citation from an
exact citation moving to history. The proposal enters as discussion. At the
working-draft upload and RFC release, the older reference changes role but its
locator is unchanged. A `null` role means the selected view did not cite the
record on that side, not that the record did not exist.

```sh
nix develop --command python -m scripts.http_field_discussion_view \
  --from-cutoff before-rfc-availability --cutoff rfc-available --task published
```

The first local attempt timed out before returning a proposal. A separately
approved Qwen2.5-7B-Instruct attempt finished offline in about 12 minutes
(186 output tokens; not truncated). Its JSON repeated the protected draft 04
claim and did not address draft 05. The patch gate rejected its accounting
shape; the proposal also used a stale revision and an occupied claim ID.
No change was applied. The reviewed side-by-side comparison answers the
frozen questions more directly than the append-only view while preserving
old evidence. That is an authored result, not observed reader savings.

**Discovery check:** Search for `credit_left`, a term in the old draft's example
but not in the maintained claim. Source search finds draft 04 and links its
draft-scoped claim without implying that the claim quotes the example. The
literal range opens at bytes `[20601, 20612)`; a range across omitted text
opens nothing. While draft 05 is pending, its text stays out of search. Once
draft 05 and RFC 9457 are processed, both match the separate words `credit`
and `left`, but neither has a literal `credit_left` match in the retained
passages. Draft 04 still opens the same example and links only the draft-scoped
claim. A separate search for `application/problem+json` finds the released RFC
9457 claim with a quotation containing those words. The pinned earlier read is
unchanged and does not reconstruct historical intake. Reproduce the check from
a fresh checkout using the retained capture, no local artifacts needed:

```sh
nix develop --command python -m unittest discover -s tests \
  -p test_standards_maintenance.py -k draft_example_search -v
```

#### Try the draft evidence lookup

Run from the repository root. This example creates two disposable inboxes,
records one authored draft-scoped claim, and receives later sources without
processing them. It needs no downloaded originals, API key, or saved run.

```sh
mkdir -p runs
run=$(mktemp -d runs/problem-details-lookup.XXXXXX)
nix develop --command python - "$run" <<'PY'
from pathlib import Path
import json
import sys
from scripts import source_inbox as inbox, standards_maintenance as loop

root = Path(sys.argv[1])
early, later = root / "early.sqlite", root / "later.sqlite"
loop.stage_inbox("checkpoint-02", early)
batch = loop.prepare("checkpoint-02", from_db=early, source_id="draft-04")
claim = {"id": "draft-four-field", "text": "Draft 04 defines a Problem HTTP field.",
         "scope": "Draft 04 only; not a released requirement", "attribution": "expressed",
         "evidence": [{"source": "draft-04", "quote": "4.  The Problem HTTP Field"}]}
patch = {"baseRevision": 0, "rationale": "Record the proposal with its draft scope.",
         "operations": [{"op": "add", "assertion": claim}],
         "accounting": {"draft-04": {"mode": "represented", "claims": [claim["id"]],
                                     "reason": "Cites the draft heading."}}}
report = loop.inspect_proposal(batch, json.dumps(patch).encode())
assert report["status"] == "applied-in-isolated-copy"
inbox.commit(early, "record-draft-four", **report["durable_request"])
loop.stage_inbox("checkpoint-06", later, from_db=early)
PY
nix develop --command python -m scripts.source_inbox --db "$run/later.sqlite" \
  search-sources --query credit_left --format text
```

The search shows pending coverage, a draft 04 literal occurrence, and the
linked claim's scope. It reports no query words in the claim's quotation
because the claim cites the heading, not the example. Use the range, record
hash, and reconciliation position from that result. Set `HASH` to the displayed
**Record SHA-256**, then run:

```sh
nix develop --command python -m scripts.source_inbox --db "$run/later.sqlite" \
  source-span --source-id draft-04 --expected-source-record-sha256 "$HASH" \
  --byte-range 20601 20612 --at-position 1
nix develop --command python -m scripts.source_inbox --db "$run/later.sqlite" \
  evidence --claim draft-four-field --quote-locations --at-position 1
```

The first command opens `credit_left`; the second opens the actual claim
citation and labels it draft-only. Both reads are pinned to reconciliation
position 1, not a reconstruction of what had arrived then. You can remove the
new run directory when finished. This is a walkthrough, not a reader study.

#### Problem Details discovery by description

An offline wording probe kept draft 04, draft 05, and RFC 9457 processed in
a disposable inbox, with one authored claim per version. The six queries were
fixed before the search. Claim search and source search behaved differently:

| Query | What the reader can find |
| --- | --- |
| `credit_left` | Only draft 04 opens an exact occurrence. Its linked claim cites the section heading, not the example. |
| `Problem HTTP Field` | All three versions are lexical candidates, but only draft 04 contains the full literal query and has a citation matching all its words. |
| `encode extra error information in response headers` | No claim hit. Source search ranks draft 04 first, but still returns the other two documents. No matching quotation from a linked claim. |
| `custom error metadata on the wire` | No claim hit. All three sources tie on `error` and `on`; the first result is an ID tie-break, not evidence that it answers the question. |
| `application/problem+json` | All three sources contain the literal string. The RFC-scoped claim and its quotation distinguish the release from the drafts. |
| `library pickup endorsement` | No hit in the selected processed corpus, not proof of absence elsewhere. |

The exact-range path works when readers know the identifier. The description
with weak word overlap still needs interpretation; an exact-byte lookup cannot
make it discriminating. Keep this as a retrieval baseline, not a reader-effort
result. Local inputs and results: `runs/http-field-phrasing.4Sums2/`
(`queries.json`, `probe.py`, `results.json`).

**Passage-ranking follow-up.** On the same selected documents, compare at most
three evidence passages: the best lexical paragraph per nominated document,
or the top three paragraphs across all documents. Both use distinct query-word
overlap to rank paragraphs. The target passages and source versions were fixed
before scoring. Both found the draft 04 field encoding and exact example, but
missed the target for the trailer description and both RFC 9457 questions.
Neither returned a candidate for the unrelated query. For the stack-dump
question, the cross-document rank used all three slots on draft 04 and did not
show any RFC 9457 passage. Smaller units alone did not improve this comparison.

Every returned range opened against its exact processed source record. This
checks traceability and retrieval against selected targets, not answer quality
or reader effort. Keep the existing ranking; these few tasks do not justify a
new retrieval policy. Local reproduction: `runs/http-field-passage-probe.SFthkJ/`
(`tasks.json`, `probe.py`, `comparison.json`).

**Explicit version follow-up.** Select RFC 9457 for the same two RFC questions
before ranking, with the same three-passage budget and word-overlap scorer.
The unfiltered baseline reproduced exactly. The media-type target moved into
the budget at rank 2. The stack-dump target remained out of budget at rank 19,
even though all returned passages now came from the requested RFC. Filtering
fixes the version mix-up, not weak ranking within a version. Every returned
range still verifies against its stored source record. This compares a reader's
explicit selection, not inferred version intent or measured reader effort.
Keep the filter and use the remaining miss as a control for a different retrieval
method on fresh questions. Local evidence: `runs/http-field-scoped-passage.c853NF/`
(`probe.py`, `comparison.json`).

**Lexical weighting within RFC 9457.** Keep the explicit version selection,
103 retained paragraphs, and the three-passage budget. Compare plain word
overlap with inverse document frequency weighting, with and without a simple
plural normalization. Four fresh evidence questions, an unrelated query, and
the old stack-dump diagnostic were fixed before scoring. Rarity weights moved
the default-type target from rank 12 to rank 2. Both variants kept the status
and detail-parsing targets first. Neither recovered the unfamiliar-extension
target in the top three: exact-token variants never nominated it, and plural
normalization put it at rank 25. All arms returned no unrelated candidates.
The old stack-dump target moved from rank 19 to rank 2 with weights alone and
rank 1 with normalization; it is a diagnostic, not fresh evidence.

Keep these rankings experimental: this small selected corpus shows a benefit
from weighting, but not from adding plural normalization on the fresh tasks.
The remaining extension miss is a better reason to compare semantic retrieval
against the weighted baseline than to keep tuning this query. Results and
reproduction: `runs/rfc9457-lexical-weights.BYEzqB/` (`tasks.json`, `probe.py`,
`comparison.json`). All displayed ranges resolved to their exact retained
records. No ranking change, model call, or existing inbox change.

**Local semantic comparison.** A pinned Nomic Embed Text v1.5 Q8_0 model
embedded the same 103 retained RFC 9457 passages and seven queries offline.
The two arms used the same three-passage limit and explicit RFC selection.
Ranks refer to the preselected evidence passages, not answer quality:

| Fresh question | Weighted lexical rank | Cosine rank |
| --- | ---: | ---: |
| Status in the payload versus the HTTP response code | 1 | 9 |
| Fields a client does not recognize | 17 | 4 |
| Automatically fetching the type URI | 2 | 1 |
| Resolving a relative instance URI | 19 | 5 |
| Default for an omitted `type` | 10 | 7 |

Weighted lexical found two targets in budget; cosine found one. Cosine brought
some missed targets closer but displaced the advisory-status passage. Both
returned three candidates for the unsupported provider question. With no
threshold, cosine also returned three candidates for the unrelated orchard
control, while lexical returned none. Candidates are not answers or evidence
of absence. Keep the existing ranking; this small trial does not justify a
vector-only switch. All 103 passage ranges verified against the pinned original,
and scores were reproduced from saved vectors. Local artifacts:
`runs/rfc9457-semantic.nIEtja/` (`local-binding.json`, `comparison.json`,
`transport.json`). No hosted calls or existing inbox changes.

**Hybrid diagnostic.** Reuse the saved vectors and the existing equal-weight
reciprocal rank fusion (constant 60, up to 100 candidates per ranker). Keep the
same RFC, query set, and three-passage budget. The replay reproduced both
baseline rankings. Fusion found one of five targets in budget, the same target
as cosine. It raised the advisory-status passage from cosine rank 9 to rank 5,
but lost the top-three hit that weighted lexical already provided. It also
inherited cosine's three candidates for the unrelated control. No threshold or
weight was tuned. Local replay: `runs/rfc9457-hybrid.6ozUit/` (`probe.py`,
`comparison.json`).

**Disposition:** Keep the current ranking and exact-version filter. Close this
RFC comparison as a retrieval control rather than resampling or tuning on the
same questions. Neither fusion nor cosine earned a change to the reader's
default path. Any future ranking change should beat weighted lexical on fresh
scoped tasks and show that related but insufficient passages remain clearly
labeled. No new inference, reader-effort result, or existing inbox change.

Exact local evidence, if the original run directories are available:

- Proposal evaluation and inspection: `runs/standards-local-result.vwdQZU/`
  (`evaluation.md`, `inspection.json`, `transport.json`).
- Side-by-side view, unchanged baseline, and original byte ranges:
  `runs/standards-reader-check.5eiVWQ/` (`side-by-side.md`,
  `append-only-baseline.json`, `evidence.json`).
- WCAG cutoff control: the same directory's `wcag-before.json` and
  `wcag-at.json`. No newer draft entered when the reply became eligible.

## Hypothesis and limits

A small evolving corpus can reveal lossy reconciliation before we choose a
storage or transport stack. Success means preserving scoped meaning, exceptions,
provenance, uncertainty, historical discovery, and honest freshness—not matching
one preferred paragraph or shrinking node count.

The baseline CUE files at `corpus/*.cue` contain **synthetic inputs and provisional expected
outcomes**, derived from EDD §3, §5, and §14. Review these expectations before using
them as a benchmark. They describe desired behavior, not measured engine results.
The [local retry-safety workbench](workbench.md) now exercises stage contracts,
reconciliation patches, and projections, with outcome rubrics attached for human
review. There is no automatic semantic grading harness yet. The separate
[opt-in Jev decision probe](jev.md) tests coarse routing labels only.

## Public standards pilot: documents and the discussion behind them

Public standards give us a complementary **development** corpus: real scope
changes, abandoned proposals, objections, clarifications, and released guidance.
They do not replace the synthetic controls or prove general semantic correctness.
The first [external inventory](../corpus/standards/inventory.cue) covers **RFC 7807 → all
eight `draft-ietf-httpapi-rfc7807bis` revisions (00–07) → RFC 9457**. Ten official
text representations were inspected and their exact byte counts/SHA-256 digests
recorded. Future retrieval must match those bytes before use; a changed or
unavailable representation must be reported, not silently rebaselined.
The initial inventory contains metadata only; the first scoped excerpt capture
and offline cutoff preparation are now available below. Neither is a completed
model evaluation.
Its separate `corpus/standards/` package does not relax the closed synthetic
scenario schema. Inspect it with `nix develop --command cue export corpus/standards/inventory.cue`.

Three discussion arcs have public issue/PR locators:

- Relative type URIs: issues 14/64 and PR 20.
- Invalid-object processing: issue 19 and PR 23.
- A proposed Problem HTTP field: issues 35/67 and PR 39.

These are in the [working repository](https://github.com/ietf-wg-httpapi/rfc7807bis)
and have a related [working-group mailing archive](https://mailarchive.ietf.org/arch/browse/httpapi/).
The HTTP-field section appears in drafts 03/04, but not in draft 05 or RFC 9457.
That is an opportunity to test retaining a historical proposal without presenting
it as released guidance. Its omission is **not** proof the field is universally
forbidden, nor does a nearby comment establish why it was removed. The relative
URI arc can test narrower guidance without inventing an absolute prohibition.
The seven checkpoint meanings now have a separate, source-bound user approval
as development references; this is not approval of a general policy or model result.

Before replay, curate one bounded arc with explicit coverage and gaps, including
original comments, replies, feedback, proposal/decision links, and relevant draft
sections—not just a final summary. Preserve proposals and unresolved objections as such. An issue closed,
a PR submitted, or a comment repeated does not establish adoption or consensus.
A released RFC is later evidence with a particular normative scope, **not a truth
oracle**. Draft guidance and still-published guidance may coexist under different
release scopes; document-level obsolescence does not negate every earlier claim.

Replay must freeze exact source versions at explicit cutoffs. In particular:

- A comment's current body may contain later edits: its creation date is not
  proof those bytes were visible then. Preserve capture/update times and exact
  comment/message IDs; mark unrecoverable historical versions unavailable.
- Do not expose later drafts, closure outcomes, final release prose, or evaluator
  interpretations to earlier snapshots. Month-only publication headers are not
  precise event times; Datatracker's record-update time is not publication time.
- Preserve differing statement/publication, reception, effective, and capture
  times. Do not change public dates to fit the synthetic 2026 fixture contract.
- Freeze reader questions and meaning references prospectively, record unknowns,
  and evaluate current guidance, history, qualifications, and useful access—not
  lexical agreement with the final RFC or an authored node count.

### Curated HTTP-field capture and offline cutoffs

The [capture](../corpus/standards/http-field/capture.json) indexes **63 source
records**: five document excerpt sets, all 52 comments and three bodies from
issues 35/67 and PR 39, one review, one inline comment, and the removal commit
message. Exact UTF-8 byte ranges and body/excerpt hashes identify unmodified
technical text. All records remain in the audit denominator, including explicit
nontechnical/privacy omissions and unavailable historical versions. Mailing-list,
HTTP-WG, and issue #56 context is not captured; this is not a complete mailbox.

A scoped reuse review uses IETF Trust TLP 5.0 §3.c.iii for unmodified portions.
The repository contribution notice was checked at a pinned 2021 commit preceding
these contributions. [Separate terms, original notices, and attribution](../corpus/standards/http-field/NOTICE.md)
accompany the excerpts. Public account labels are retained for attribution/context,
not as verified identity or authority. Contact/signature material, a personal URI
example, nontechnical pings/social links, and an unrelated formatting suggestion
are omitted by explicit ranges/statuses, never rewritten as original text.
This does not approve reuse of other sources, model transmission, modified IETF
prose, or relicensing third-party text as MIT OR Apache-2.0.

```sh
nix develop --command python -m scripts.standards_replay \
  --output runs/http-field-prepared.json
```

The [CUE plan](../corpus/standards/http-field.cue) prepares seven dated contexts:
March/September 2022, three stages in January 2023, February 2023, and September
2023. Each contains only eligible excerpts, their own notices/attribution, reader
questions, and honest context gaps. Evaluator meanings and all 63 visibility
cells per checkpoint stay private. Never transmit the entire preparation report.
The [separate approval record](../corpus/standards/http-field-approvals.cue) captures
the user's direct reply, “yes, seems pretty good,” to the seven plain-language
checkpoint interpretations. Each approval binds the capture, notices, actual
context/cutoff, original proposal, and exact reviewed meaning. The original
proposal snapshot remains unchanged; new preparations report its original status
separately and expose the approved wording only in evaluator-side `private_review`.
In particular, January 25 preserves **conditional acceptance and disappointment**,
not simple opposition or enthusiastic consensus. Changed evidence/context/meanings
fail the binding rather than inheriting approval. This approves neither a fixed
layout, blanket policy, authenticated authority, canonical effects, additional
rights, nor paid execution. There remain zero planned calls/budget, no live flag,
no model/provider, and no semantic score. Old preparation artifacts are not rewritten.

Actual availability events matter: draft 05's header is January 26, but the
Datatracker event says January 27 at **02:05:42Z**. The **02:03** context therefore
still withholds it. Comment/issue current bodies are conservatively withheld until
the API's last-update time; earlier versions are unavailable, not reconstructed.
This remains conditional on upstream metadata, not authenticated edit history.
Review submission is not body-edit history; commit time is not push time. The
current review and removal message have no established historical version time
and do not enter earlier contexts merely from those clocks. Flat-thread membership
is not invented as a specific reply. Quoted/echoed positions and successive draft
versions are not independent corroboration.

Public text may already occur in model training: context isolation cannot prevent
parametric knowledge of later outcomes. This is a development corpus, not clean
held-out capability evidence. Complete previews are bounded at 256 KiB; later
ones exceed the existing live adapter's 128 KiB request limit. No truncation or
live adaptation occurs here. Context budgeting and actual maintenance-loop
integration must be reviewed before any separately authorized generation.

Original inspected inputs are retained locally at
`runs/standards-http-field-inputs/`, with their hashes in the capture; that cache
contains unminimized public snapshots and must not be published. The offline
curation recipe is `scripts/curate_http_field.py`, using explicit local inputs and
the recorded curation timestamp (not an inferred source receipt time). Current
upstream bodies may change; reproducing a capture must match the retained inputs,
not silently re-fetch or replace them. With the seven meanings narrowly approved,
the [bounded local adapter](workbench.md#bounded-standards-batches-in-the-local-maintenance-loop)
now receives eligible source artifacts, protects current claims/cited excerpts,
and applies saved patches through the existing commit/recovery APIs. It does not
transfer full-context reference approval to its partial input or call a model.
For the later source-version trial and its limits, see the
[draft 04 → 05 result](#result-problem-details-draft-04-to-05).

### Additional web standards candidates

The [web standards inventory](../corpus/standards/web-standards-inventory.cue)
records official URLs, byte counts, and hashes for small development arcs.
It contains no retained source text or approved evaluator references.

| Arc | What a replay could distinguish |
| --- | --- |
| CSS Cascade Layers | Both the selected Working Draft and Candidate Recommendation retain later-layer priority for normal declarations and reverse it for important declarations within the same origin and context. A new publication need not change that scoped rule. Neither publication establishes support in a deployed browser. |
| HTTP Caching | Draft 13 has a `must-understand` rule but not the `no-store` exception stated in draft 19 and RFC 9111. The released exception depends on the cache implementing the directive and the status code's caching requirements. The specification does not establish what a particular intermediary does. This is separate from the existing Problem Details corpus. |
| HTML Dialog | The January 2025 merge describes `closedBy` as reflecting the content attribute. The February merge makes the getter return the computed state's keyword. A getter change is not, by itself, a change to dismissal behavior or evidence that a browser shipped it. |
| CommonMark | The change in `textarea` classification alters both termination and whether that tag can open an HTML block during a paragraph. Neither edition shows a deployed renderer's behavior. |
| Python packaging license | A deprecated form can remain documented, while an amendment disallows it in a specific combination. Reprinting or omitting part of the rule does not establish adoption or repeal. |

Start with the HTTP arc: compare the scoped exception against the pinned
originals, keeping draft text separate from published guidance. Use CSS as a
control where the scoped answer should stay stable. Treat the HTML artifacts as
merged source snapshots, not dated browser releases. Before retaining excerpts,
review the linked terms per artifact, select the necessary ranges, and record
notices. Do not use draft header dates, RFC publication months, or current
issue bodies as precise historical visibility timestamps.

#### Python packaging license: deprecation is not removal

The selected [PEP 621](https://peps.python.org/pep-0621/#license) source
specifies a table for the `[project]` `license` key. Its `file` and `text`
subkeys are mutually exclusive; the string form was left for future work.
[PEP 639](https://peps.python.org/pep-0639/#project-source-metadata) defines
an SPDX expression string for that same key, mapping it to Core Metadata
`License-Expression` rather than the legacy `License` field. It deprecates
rather than removes table values.

| Input in `[project]` | What the selected rules say |
| --- | --- |
| Valid SPDX expression string | The new form; maps to `License-Expression`. `license-files` separately describes the files to distribute. |
| Legacy `license` table; no `license-files` key | Tools should warn for the deprecated `text` or `file` subkey. This does not make every table valid: the subkeys remain mutually exclusive and the specified file must exist. |
| Legacy `license` table and `license-files = []` | Build tools must reject the combination. The empty array still makes the key **present**. Its no-files behavior is not an exception to the separate cross-field restriction. |

The pinned January PyPA source describes the SPDX string and notes
that the old subkeys are deprecated, but does not describe the old table
there. The later [PyPA `pyproject.toml` specification](https://packaging.python.org/en/latest/specifications/pyproject-toml/#license)
source includes a separate legacy table section. Neither selected
`license` section repeats the cross-field rejection rule. Keep the
[PEP 639 compatibility passage](https://peps.python.org/pep-0639/#deprecate-license-key-table-subkeys)
next to the table when summarizing it; do not infer permission or repeal
from the shorter sections. This result is about project source metadata,
not an explanation of which Core Metadata fields a particular wheel has or
what a named backend or package index actually accepts. Commit dates identify
the selected source versions, not observed publication or deployment times.

The [inventory](../corpus/standards/web-standards-inventory.cue) pins the
original reStructuredText bytes. The following ranges use the original
UTF-8 bytes, with the end excluded:

| File under `runs/packaging-license.Cok3zj/` | Passage | Range |
| --- | --- | ---: |
| `pep-621.rst` | Original table rule | `[9150,10392)` |
| `pep-639.rst` | SPDX string and Core Metadata mapping | `[17929,18472)` |
| `pep-639.rst` | Behavior of an empty array | `[20739,20896)` |
| `pep-639.rst` | Deprecation and cross-field rejection | `[21545,22900)` |
| `pyproject-jan.rst` | String and deprecation notice | `[7672,8052)` |
| `pyproject-toml.rst` | String and legacy table sections | `[8512,9910)` |
| `pyproject-toml.rst` | Empty-versus-absent behavior for file inclusion | `[10940,11320)` |

Both selected PEP sources state public-domain or CC0 terms. PyPA snapshots
are link-only here; no original text is incorporated into the corpus. This
is an authored read-only comparison, not a model result or a backend test.

##### What the March PyPA merge changed

[PyPA PR #1838](https://github.com/python/packaging.python.org/pull/1838)
merged on March 26, 2025. Comparing the merged `pyproject-toml.rst` with
its first parent locates the change precisely: the `license` section now
links to the dedicated SPDX expression specification and again describes
the legacy table. It retains the deprecation, maps the table to `License`,
and spells out the mutually exclusive `file` and `text` subkeys. The rest
of this file, including the `license-files` section, is byte-identical.
The PR also touched other files; this comparison is not a verdict on them.

The merged section still does not state the PEP 639 cross-field rejection
rule. For a reader asking about `license-files = []` with a legacy table,
keep the same [PEP 639 passage](https://peps.python.org/pep-0639/#deprecate-license-key-table-subkeys)
before and after. For a reader tracking the documentation, link both PyPA
versions separately. A [review comment](https://github.com/python/packaging.python.org/pull/1838#discussion_r2014301107)
suggested marking the text with a Sphinx version or deprecation directive;
that suggestion is not a compatibility decision. The merge verifies a
source change, not when a page was served or a backend changed behavior.

| Pinned source file | `license` bytes | `license-files` bytes |
| --- | ---: | ---: |
| `pyproject-before-1838.rst` | `[7826,8235)` | `[8235,9645)` |
| `pyproject-merge-1838.rst` | `[7826,8891)` | `[8891,10301)` |

The [inventory](../corpus/standards/web-standards-inventory.cue) binds both
originals; ranges are end-exclusive original UTF-8 byte coordinates. With
both files downloaded from the inventory to a new directory under `runs/`,
substitute its path for `DIRECTORY` and run from the repository root:

```sh
nix develop --command python - DIRECTORY <<'PY'
from hashlib import sha256
from pathlib import Path
import sys
from scripts import workbench as wb

inventory = wb.export_cue([Path('corpus/standards/web-standards-inventory.cue')])
arc, = (row for row in inventory['webStandardsScout']['candidates']
        if row['id'] == 'python-packaging-license')
sources = {row['id']: row for row in arc['artifacts']}
def load(key):
    raw = (Path(sys.argv[1]) / (key + '.rst')).read_bytes()
    row = sources[key]
    assert (len(raw), sha256(raw).hexdigest()) == (row['bytes'], row['sha256'])
    return raw
a, b = load('pyproject-before-1838'), load('pyproject-merge-1838')
assert a[:7826] == b[:7826] and a[8235:] == b[8891:]
assert b'Legacy specification' not in a[7826:8235]
assert b'Legacy specification' in b[7826:8891]
PY
```

The reviewed downloads are local at `runs/packaging-license-merge.I1LHd7/`.
No inbox update, backend run, or generated result was needed.

#### CommonMark: `textarea` changes block type

For a bare, unindented `<textarea>` opening line outside any existing HTML
block, CommonMark [0.29 §4.6](https://spec.commonmark.org/0.29/#html-blocks)
classifies it under type 7, not type 1 or 6. A blank line ends the raw block,
and type 7 cannot interrupt a paragraph. Thus, in a top-level block started
by the tag, Markdown after a blank line is no longer part of that raw block.
This is a reading of the 0.29 rule, not a published 0.29 `textarea` example.

In [0.30 §4.6](https://spec.commonmark.org/0.30/#html-blocks) the opening tag
qualifies for type 1 instead. Blank lines do not close it. The first line
containing one of the specified case-insensitive end tags closes the block;
that end tag need not match the opener. If none occurs, the enclosing block
or document still bounds it. [Example 171](https://spec.commonmark.org/0.30/#example-171)
shows the markup-like content between blank lines preserved as raw text in
the HTML output. The paragraph-interruption passage is byte-identical in the
two editions: type 1 can interrupt a paragraph, type 7 cannot. The changed
classification, not a changed general interruption rule, explains the
different result. An opening tag within an already-open HTML block does not
start a nested raw block in either edition.

These are version-specific parsing rules, not a comparison of all HTML
blocks, a security guarantee, or a test of a deployed renderer. The inputs
are the published spec pages, not parser code or release notes. Both pages
attribute *CommonMark Spec* to John MacFarlane and identify
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Only
metadata, ranges, and the authored comparison are versioned here; the
full pages stayed local. The source headings give edition dates, not exact
historical visibility times.

| Retained evidence location (original HTML UTF-8 bytes, end excluded) | 0.29 | 0.30 |
| --- | ---: | ---: |
| Overall block boundaries | `[104094,104865)` | `[124480,125328)` |
| Type 1 | `[104871,105327)` | `[125334,125853)` |
| Type 6 | `[106113,107734)` | `[126629,128228)` |
| Type 7 | `[107735,108194)` | `[128229,128708)` |
| Existing block continuation | `[108201,108589)` | `[128715,129130)` |
| Paragraph interruption | `[109679,109958)` | `[130224,130503)` |
| Example 171 (input and output) | not used | `[146779,147212)` |

To reproduce the byte-identical control, save the two inventory URLs as
`0.29.html` and `0.30.html` in a new directory under `runs/`. Substitute its
path for `DIRECTORY` and run from the repository root:

```sh
nix develop --command python - DIRECTORY <<'PY'
import hashlib, sys
from pathlib import Path
from scripts import workbench as wb

inventory = wb.export_cue([Path('corpus/standards/web-standards-inventory.cue')])
arc, = (row for row in inventory['webStandardsScout']['candidates']
        if row['id'] == 'commonmark-textarea-block')
a, b = arc['artifacts']
def load(row):
    raw = (Path(sys.argv[1]) / (row['id'].removeprefix('commonmark-') + '.html')).read_bytes()
    assert (len(raw), hashlib.sha256(raw).hexdigest()) == (row['bytes'], row['sha256'])
    return raw
assert load(a)[109679:109958] == load(b)[130224:130503]
PY
```

The original downloads and the separate JSON example check are local at
`runs/commonmark-versions.MHkW6B/`. No parser or model ran, and no inbox changed.

#### Unicode grapheme rules versus test coverage

Unicode 15.0 and 15.1 do differ on the same input under the default
**extended grapheme** rules. Take the code points U+0915, U+094D, U+0924
in that order. In 15.0 the letters have `Grapheme_Cluster_Break=Other`
(the default), and the virama is `Extend`. [UAX #29 revision 41](https://www.unicode.org/reports/tr29/tr29-41.html#Grapheme_Cluster_Boundary_Rules)
keeps the first letter with the virama under GB9 and breaks before the
second letter under GB999. In 15.1, the two letters have
`Indic_Conjunct_Break=Consonant` and the virama has `Linker`.
[Revision 43's GB9c](https://www.unicode.org/reports/tr29/tr29-43.html#GB9c)
prevents the boundary before the second letter. Without the linker, the
15.1 test for the two letters alone still has a break between them.
GB9c applies to extended clusters, not legacy clusters; it does not join
arbitrary consonants or apply to other kinds of segmentation.

The old file does **not** contain that three-code-point test. Of 601 distinct
sequences in the 15.0 file and 1,185 in the 15.1 file, all 601 shared sequences
have identical expected boundaries. The changed answer for the example is
an authored reading of the two rules and property tables, checked against
15.1's expectation only. It is not a changed row observed in both test files
or a run of an implementation. A no-difference result on the intersection
would miss this change; treating new rows as changed results would invent one.

The [inventory](../corpus/standards/web-standards-inventory.cue) pins the six
Unicode originals and links their terms. The originals are link-only in the
repository; downloaded copies stayed in `runs/unicode-grapheme.fPoR9n/`.
In the exact data files, `gcb-15.0.txt` lines 17 and 115 give the default and
virama properties, `dcp-15.1.txt` lines 12613 and 12626 give the linker and
consonant properties, and `gbt-15.1.txt` lines 1201–1202 give the two test
outcomes. These are file coordinates, not evidence of runtime support.

To reproduce the coverage comparison, download the six inventory URLs into
a new directory under `runs/`, using the inventory IDs as filenames with
`.html` for reports and `.txt` for data. From the repository root, substitute
the path for `DIRECTORY`:

```sh
nix develop --command python - DIRECTORY <<'PY'
from hashlib import sha256
from pathlib import Path
import sys
from scripts import workbench as wb

inventory = wb.export_cue([Path('corpus/standards/web-standards-inventory.cue')])
arc, = (row for row in inventory['webStandardsScout']['candidates']
        if row['id'] == 'unicode-grapheme-boundaries')
files = {}
for row in arc['artifacts']:
    suffix = '.html' if row['kind'] == 'published-specification' else '.txt'
    raw = (Path(sys.argv[1]) / (row['id'] + suffix)).read_bytes()
    assert (len(raw), sha256(raw).hexdigest()) == (row['bytes'], row['sha256'])
    files[row['id']] = raw

def tests(key):
    result = {}
    for line in files[key].decode('utf-8').splitlines():
        fields = line.partition('#')[0].split()
        if fields:
            marks = tuple(fields[::2])
            assert len(fields) % 2 == 1 and set(marks) <= {'÷', '×'}
            sequence = tuple(int(value, 16) for value in fields[1::2])
            assert result.setdefault(sequence, marks) == marks
    return result

a, b = tests('gbt-15.0'), tests('gbt-15.1')
shared = a.keys() & b.keys()
assert (len(a), len(b), len(shared)) == (601, 1185, 601)
assert all(a[key] == b[key] for key in shared)
example = (0x0915, 0x094D, 0x0924)
assert example not in a and b[example] == ('÷', '×', '×', '÷')
assert b[(0x0915, 0x0924)] == ('÷', '÷', '÷')
PY
```

No model, segmentation engine, or inbox update was needed.

#### HTTP caching: authored replay against the originals

The [offline runner](../scripts/http_cache_replay.py) checks the four pinned
originals before creating a disposable inbox. Keep the official files in a
new local directory, named `rfc7234.txt`, `draft-cache-13.txt`,
`draft-cache-19.txt`, and `rfc9111.txt`. The replay stages only unmodified
sections with their source anchors and copyright notices, using the IETF
Trust Legal Provisions for excerpts. It prints authored interpretations and
byte-range citations, not third-party text. No excerpts are committed here.

```sh
nix develop --command python -m scripts.http_cache_replay --input-dir LOCAL_ORIGINALS
```

The run found that draft 13's selected sections lack the `no-store`
exception. Draft 19 proposes it while RFC 7234 remains the published
reference among the selected sources. RFC 9111 publishes the conditional
exception; removing that one storage barrier does not establish cacheability.
None of the four snapshots establishes what a particular deployed intermediary
will do. The draft checkpoints use the day after the upload dates listed in
Datatracker; the RFC checkpoints use the first day after the publication
months. The runner checks that future artifacts and claims are absent from
older prefixes and that each citation resolves to the exact original bytes.
This tests the authored views and evidence path, not model extraction or
reader effort. The four-cutoff replay does not include the intervening drafts
or committee discussion.

The [separate history inventory](../corpus/standards/http-cache-history.cue)
checks every numbered draft from 13 through 19. The exception is absent in
13 and present in 14, which Datatracker lists as uploaded January 12, 2021.
Versions 15–19 have identical `must-understand` section bytes. Draft 14's
change log identifies compatibility with existing implementations as the
reason for the edit and links [issue 661](https://github.com/httpwg/http-core/issues/661).
The technical patch in [PR 668](https://github.com/httpwg/http-core/pull/668)
adds the conditional exception. Its January 8 merge is distinct from the
January 12 draft upload, and neither event made the text published RFC guidance.
The inventory pins the section, change log, and patch byte ranges without
retaining issue bodies or asserting consensus, earlier origins, or deployment
behavior.

Add `--history-dir LOCAL_HISTORY` to the HTTP runner to include the January
transition. That directory needs `commit-b9ad0d2.patch` and
`draft-ietf-httpbis-cache-14.txt` from the history inventory. The January 9
checkpoint shows the editorial edit alongside draft 13, without making draft
14 available. The January 13 checkpoint adds draft 14 and cites its changelog.
Both still show RFC 7234 as the published reference. The patch is verified
locally, but its body is neither staged in the inbox nor printed. This is a
retrospective check against the recorded merge and upload dates, not a
reconstruction of what every participant could see at those instants.

Use `--as-of` with a recorded UTC checkpoint for a standalone reader packet.
It lists only eligible originals, uses questions that do not name later
revisions, and never opens later source files. For example, this January 9
packet needs RFC 7234, draft 13, and the pinned patch, but not draft 14:

```sh
nix develop --command python -m scripts.http_cache_replay \
  --input-dir LOCAL_ORIGINALS --history-dir LOCAL_HISTORY \
  --as-of 2021-01-09T00:00:00Z
```

The full replay remains available for reviewing all checkpoints together.
Add `--originals-only` to an `--as-of` read to get the same questions and the
unmodified RFC or draft passages cited by the view. Each source carries its
own attribution, notice, and byte ranges. The originals packet includes no
answers. For a comparison with all relevant source passages inline, use the
RFC 9111 checkpoint (`2022-07-01T00:00:00Z`) without `--history-dir`. When that
option adds the editorial record, the originals packet gives its pinned
technical locator rather than the patch body; note that difference before
comparing reader effort. No reader-effort result has been measured.

A side-by-side review of the July packet found that the first authored view
explained the `must-understand` exception but left out the default `no-store`
rule in [RFC 9111 §5.2.2.5](https://www.rfc-editor.org/rfc/rfc9111.html#section-5.2.2.5).
The revised view states both the storage and reuse prohibitions for private
and shared caches, then gives the conditional exception and cautions that
it does not establish cacheability. It also preserves the privacy caveat.
The questions and cited ranges are unchanged. Matching citations verified
where the answer came from; they did not show that the first answer was
complete. Both packets now link RFC passages to their rendered sections for
navigation. The byte ranges and hashes still refer to the pinned plain-text
originals, not the HTML pages.

#### CSS cascade layers: no-change control

The [offline CSS check](../scripts/css_cascade_replay.py) reads the two pinned
publications as local HTML files named by their inventory IDs, with `.html`
suffixes. It prints a compact authored rule only when both Layers steps match
one another after removing inline markup and normalizing whitespace, and that
wording matches the reviewed passage hash. It reports the two source versions
and keeps separate byte-range citations into the unmodified HTML. It does not
print or commit W3C excerpts or modify a knowledge store.

```sh
nix develop --command python -m scripts.css_cascade_replay --input-dir LOCAL_ORIGINALS
```

The selected step stayed the same: for competing declarations in different
layers at the same origin and context, the later layer wins for normal
declarations and the earlier layer wins for important declarations. The
Working Draft and Candidate Recommendation retain their own publication
status. This is a no-change control for that rule only, not an assertion
that the rest of the publications match or that a browser implements them.

#### HTML dialogs: getter changes, state algorithm stays the same

The [offline dialog comparison](../scripts/html_dialog_replay.py) reads the
three pinned WHATWG source snapshots as local files named by their inventory
IDs, with `.html` suffixes. It checks each source hash and both cited byte
ranges before printing an authored answer. The output cites source bytes
without reproducing the original passages.

```sh
nix develop --command python -m scripts.html_dialog_replay --input-dir LOCAL_ORIGINALS
```

The January merge made `closedBy` reflect the content attribute, limited to
known values. The February merge made the getter return the computed state's
keyword, and the August merge kept that getter passage. The selected state
algorithm is byte-identical across all three snapshots. That supports a
specific getter change, not a claim that all dismissal behavior stayed the
same or that any browser shipped the change at merge time. The comparison
uses no browser tests or committee discussion and makes no model calls.

#### WCAG 2.2: criterion numbers are scoped to a publication

The [focus inventory](../corpus/standards/wcag-focus.cue) pins three W3C
publications and the exact HTML ranges for the selected criteria. The offline
check reads files named by those inventory IDs with `.html` suffixes. It
verifies each document and criterion range, then checks the fragment, title,
number, and level before printing authored summaries. It does not reproduce
W3C passages or import them into an inbox.

```sh
nix develop --command python -m scripts.wcag_focus_replay --input-dir LOCAL_ORIGINALS
```

In May 2021, draft 2.4.11 (AA) combined focus appearance and minimum
obscuration. In September 2022, draft 2.4.11 (AA) covered Focus Appearance
and was marked at risk; minimum obscuration had its own criterion, 2.4.12
(AA). In the October 2023 Recommendation, 2.4.11 (AA) is Focus Not Obscured
(Minimum), and Focus Appearance is 2.4.13 (AAA). None of these publications
establishes an organization's conformance commitment. Use `--publication`
with an inventory ID to inspect one publication without reading later files.

```sh
nix develop --command python -m scripts.wcag_focus_replay \
  --input-dir LOCAL_ORIGINALS --compare wcag22-cr-20220906 wcag22-rec-20231005
```

The comparison follows appearance, minimum obscuration, and enhanced
obscuration as separate topics rather than matching by criterion number.
Between the 2022 draft and the 2023 Recommendation, all three numbers
(2.4.11–2.4.13) change topics. The enhanced criterion also changes what must
remain entirely visible: the focus indicator in the 2022 draft, the component
in the Recommendation. The minimum criterion only prohibits entirely hiding
the component. Each side keeps its own citation and conformance level. These are
authored links for the selected publications, not a finding that the requirements
are equivalent. Legal obligations and conformance audits are outside this source check.

The same inventory records a separate decision trail. The [January 25 draft](https://www.w3.org/TR/2023/CRD-WCAG22-20230125/#focus-appearance)
still lists Focus Appearance at AA. The [March 21 working-group minutes](https://www.w3.org/2023/03/21-ag-minutes#r01)
record a resolution to move it to AAA, and [a separate resolution](https://www.w3.org/2023/03/21-ag-minutes#r02)
to explore removing the first part and strengthening the second. The [survey discussion](https://www.w3.org/2023/03/21-ag-minutes#x223)
raises complexity, but the resolutions do not establish a single agreed reason
or settle the replacement wording. The [May 17 draft](https://www.w3.org/TR/2023/CRD-WCAG22-20230517/#focus-appearance)
shows 2.4.13 at AAA before the October Recommendation. The minutes are a
retrospective record of the meeting, not proof that those exact bytes were
public on March 21. The decision-history mode verifies the three local
originals and returns separate cited entries for the reported concern, the
level decision, and the decision to explore revised wording. It reports the
minutes' publication date as unknown and does not print minutes text or issue
bodies. The standard publication check is unchanged.

```sh
nix develop --command python -m scripts.wcag_focus_replay \
  --input-dir LOCAL_ORIGINALS --decision-history
```

Name the inputs `CRD-WCAG22-20230125.html`, `march-minutes.html`, and
`CRD-WCAG22-20230517.html`. For a dated read, use `--decision-as-of YYYY-MM-DD`
instead. It includes only selected drafts published through that day and does
not open the minutes: their public availability date is not established. A
March 21 read shows the January AA draft alone; a May 17 read also shows the
May AAA draft. Neither read supplies a rationale or claims that no decision
had been made. Use `--decision-history` for the separate retrospective record.

A [public archive announcement](https://lists.w3.org/Archives/Public/w3c-wai-gl/2023JanMar/0310.html)
links to the minutes and records receipt on March 21 at 17:06:20 UTC. Save
that pinned archive page as `0310.html` and add `--with-announcement` to a
`--decision-as-of` read to show this separate evidence. The reader checks the
link and receipt as byte ranges in the archive page. It does not open the
minutes or infer which wording the link served then. The announcement is
also withheld on earlier days.

Add `--with-discussion` to a dated read to include the pinned March 29
exchange (`0390.html` and `0399.html` from the [public archive](https://lists.w3.org/Archives/Public/w3c-wai-gl/2023JanMar/)).
The first message describes a simpler but less flexible AAA proposal. The
reply expresses agreement with that message, not a working-group resolution
or an independent implementation result. The report verifies the archive's
reply link and receipt times. It cites the technical passages without printing
message headers, contact details, or signatures. The group rationale remains
unestablished in the dated view.

For an intraday snapshot, pass an exact UTC timestamp to `--decision-as-of`,
for example `2023-03-29T12:00:00Z`. At that time the first message is eligible
but the reply is not; the reply enters at its recorded receipt, `13:54:01Z`.
An exact cutoff excludes drafts dated that same day when their publication time
is unknown. A day-only cutoff still includes publications through that day.
Neither mode uses the undated minutes.

Use `--partial-obscuration-example` with the pinned Recommendation to see
one cited application: a fixed author-created overlay hides part, but not
all, of a focused component. Under the stated assumptions, this meets
2.4.11 but fails 2.4.12. A separate citation to the conformance-level section
explains why passing one AA criterion does not establish AA conformance and
why the example fails AAA without a conforming alternate version. This is an
authored example, not an audit of a deployed page.

## Initial cases

| Scenario | Main probes |
| --- | --- |
| Retry safety | Six-round scope refinement; delayed reconciliation; replay; contextual No; ambiguous Stop; incident echo; generated handbook feedback |
| CNPG/RDS | Capability versus local evidence; workload/failure-model boundaries; older positive evidence arriving after a newer failure |
| Breaking changes | Strict-consumer exception; paraphrase compaction; incomplete test coverage; migration order; behavior versus schema |
| Code review | Policy versus practice; contested proposal; model assistance versus human approval; repo/risk/effective-date boundaries |
| Visitor access | Nonengineering procedure; date-bounded location exception; correction that preserves the underlying obligation |

There are five scenarios and nineteen checkpoints. This is a seed corpus, not
complete EDD coverage. Crash recovery, transactional outbox, stale concurrent
patches, durable-before-ack, edited projection reingestion, actual merge/split
reference traversal, and event-order convergence need executable engine tests.
One out-of-order schedule is not evidence of convergence across permutations.

## Data contract

- `sources` maps stable fixture-local identities to text, anchors, event time,
  kind, and scope. These are not a proposed database schema or ontology.
- `replyTo` preserves conversational context, not an assertion of corroboration.
  `derivedFrom` records projection lineage; generated material is not independent
  evidence. All anchors use `fixture://` and contain no company data.
- Each ordered step distinguishes `receive` from `reconcile`. Repeating a source
  identity means redelivery, not an independent source. Arrival order need not
  match `saidAt`; ingestion and validity times must not be inferred from it.
- `expect.must` contains scoped meaning-level obligations with supporting source
  IDs. `mustNot` records catastrophic or material conclusions and why they fail.
  A checkpoint's rubric applies to that snapshot, not forever after supersession.
- `pending` is the exact received-but-unprocessed set. Query rubrics can describe
  supported, insufficient, conflicted, pending, or absent answers. These labels
  are test expectations for answers, not canonical epistemic-state columns.
- `equivalentTo` requires material semantic equivalence with an earlier snapshot,
  not byte identity or identical internal graph shape. Provenance may gain a
  dependent retelling without gaining an independent evidentiary origin.

CUE enforces structure, nonempty outcomes, synthetic markers, and reference
membership. Small Python standard-library tests enforce schedule integrity,
lineage acyclicity, unique identities, and evidence availability. Mutation tests
prove malformed fixtures are rejected. **None of these checks prove that a model
preserves meaning.**

```sh
nix develop --command just corpus-check
nix develop --command just corpus-export   # JSON, including the answer rubrics
nix develop --command just validate        # same offline gate as CI
```

Future runners must send only received source inputs and allowed processed
context to the system under test—not `expect`, tags, scenario titles, future
sources, or the full exported corpus. Keep expected outcomes evaluator-side.
Score required and forbidden outcomes individually with evidence citations;
compare against an append-only summary baseline. Do not trust a model's own
claim that it passed. Human-calibrate any semantic judge and preserve failures
rather than tuning the rubric to fit an attractive answer.

The [bounded retrieval experiment](retrieval.md) adds deterministic adjacent-topic
noise and evaluates required-source coverage under fixed context budgets. Its
embedding inputs exclude these answer rubrics; retrieval coverage is not a score
for semantic reconciliation.

## Model roles: execution hypotheses, not a mandatory chain

OpenRouter is the integration boundary. Choose explicit model IDs per role and
run; compare assignments rather than setting one global model. The first
[bounded Jev experiment](jev.md) uses `typesafe/jev-1.14` through OpenRouter's
Decisions API; it is separate from `typesafe/jev-router`.

| Role | Input and responsibility | Boundary |
| --- | --- | --- |
| Triage/router | Source context and processing budget; choose relevant analysis paths or a justified no-op | Cannot discard durable evidence or dismiss a tiny intervention merely because it is short |
| Analysis | Recover assertions, referents, temporal/conditional scope, source spans, and ambiguity | Structured interpretations, not canonical facts or inferred agreement |
| Vectorization/retrieval | Embed text for candidate discovery; combine with lexical and historical-reference retrieval | Similarity proposes neighborhoods; it never proves equivalence or contradiction |
| Knowledge reasoning | Inspect source-backed neighborhood and propose a minimal patch, no-op, or unresolved interpretation | Preserve exceptions, counterevidence, lineage, and history; no invented decisions |
| Patch evaluator | Compare a proposed transformation with its cited evidence, preservation rules, and current revision | Structured accept/reject/retry recommendation with concise evidence-linked reasons; not unchecked write authority |
| Commit gate (code, not a model) | Validate CUE-shaped patch data, reference/scope rules, idempotency, and revision preconditions | Atomic commit or explicit rejection/retry; a stale patch must not overwrite newer meaning |
| Discovery/projection | Explain the processed snapshot with citations, applicability, and lag; emit bounded handbook/directive views | Must not over-answer, hide backlog, or turn derived output into independent support |

These roles may share a model, run in parallel where safe, or be bypassed when
unnecessary. Start with one proposer and deterministic validation; add a separate
model evaluator only if paired corpus runs show a benefit worth its cost. A
stronger judge can share the proposer's blind spots. Compare independent role
assignments and include intentional failures and no-op cases. Decision-making
here means bounded engine actions—not deciding a team's policy or architecture.

Record inspectable **decision records**, not hidden reasoning transcripts:
source identities/spans, role, explicit model ID, prompt/schema revision,
neighborhood revision, proposed operations, concise rationale and evidence,
validation results, disposition, retries, latency, usage, and cost. Never record
credentials. Untrusted source text must remain data, not model instructions.
Live tests must be opt-in, cost-bounded, and limited to authorized inputs;
offline CI uses no API token. Embeddings require an embedding-capable endpoint,
not an assumption that every chat model can vectorize.

## Storage and transport: delay the commitment

The local workbench uses files and deterministic recorded responses by default,
not a broker. The next durable slice can use an embedded transactional store or
PostgreSQL for inbox, revisioned changes, and outbox. PostgreSQL is attractive
when testing transactions and concurrent workers; it is not yet a dependency.

Add NATS/JetStream only when experiments demonstrate a need for durable fan-out,
independent consumers, or replay outside database dispatch. It does not replace
canonical evidence/history or solve semantic reconciliation. Keep the EDD's
at-least-once, idempotency, stale-revision, and eventual-freshness contracts
independent of that choice. No deployment scaffolding is needed for this corpus.
