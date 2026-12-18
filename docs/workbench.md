# Retry-safety reconciliation workbench

Looking for a case rather than a command? Start with the [case index](corpus.md#case-index).

## Hypothesis

Separate routing, analysis, retrieval, and reasoning behind explicit contracts;
then inspect whether resulting knowledge preserves the corpus outcomes. A model
returning valid JSON is not evidence of semantic preservation. Jev is an optional routing candidate;
it does not perform all roles or authorize commits. Live runs default to a
network-free rules router; opt into Jev with `--router jev`.

This is a single-process, synthetic-data experiment. It has no database, broker,
embedding model, multiuser service, external publication, or durable-ingest ACK.
Canonical effects are confined to the selected local run artifact.

## Pipeline and contracts

`experiments/workbench/contracts.cue` defines the boundaries:

| Stage | Responsibility | Output |
| --- | --- | --- |
| Receipt (code) | Stable source identity; preserve text, scope, event time, anchors, and lineage | Local received sources, distinct from processed sources |
| Routing (rules or optional Jev) | Analyze or retain ambiguity; exact processed-identity replay is skipped by code | `#Route` |
| Analysis (explicit chat model) | Source-linked assertions, exact quoted spans, scoped attribution | `#Analysis` |
| Retrieval (code baseline) | Rank active claims by lexical overlap and explicit evidence links | `#Retrieval` |
| Knowledge reasoning (explicit chat model) | Minimal add/retire patch, rationale, revision precondition, per-source accounting | `#Patch` |
| Commit gate (code) | Validate contracts and references against a copy; publish all effects or none | Versioned claims, source processing positions, history, redirects, journal |
| Discovery/projection (code) | Search with source anchors and pending inputs; render the same claims into handbook and agent context | `#Projection` and discovery snapshots |
| Review (evaluator-side) | Join actual views to corpus required/forbidden outcomes after model stages finish | Structural checks and an explicitly pending semantic judgment |

Models receive only eligible source fields, processing identities, current
claims, and preceding stage outputs. They do not receive corpus rubrics,
scenario titles/tags, future sources, or checkpoint IDs. Step IDs are used only
by recorded playback and local trace records. Source text stays user data, not
system instructions. Live JSON is validated against CUE, never executed as CUE.

Retrieval is not adjudication. For this tiny corpus every active claim also
travels in a preservation envelope, so retrieval cannot hide an inconvenient
counterexample. This does not scale indefinitely. The separate [bounded retrieval benchmark](retrieval.md)
now compares real embeddings and link expansion against the lexical baseline;
it does not yet replace this workbench's preservation envelope. Projection is
currently deterministic: both outputs reuse the same scoped claim text and
citations. Agent context is not an independently invented mandate or an edited
repository `AGENTS.md`.

## Run and inspect

```sh
# No token, network, or paid models. Use a new output path for every run.
nix develop --command just workbench runs/retry-recorded.json

# Search or follow a retired reference without model calls.
nix develop --command python -m scripts.workbench \
  --inspect runs/retry-recorded.json --query notifications --reference retry-guidance

# Separate role assignments; same model in both roles is allowed for comparison.
# Start with the first checkpoint (three calls at most).
direnv exec . python -m scripts.workbench --live --router jev \
  --analysis-model openai/gpt-4.1-mini \
  --reasoning-model deepseek/deepseek-v3.2 \
  --budget-usd 0.10 --max-calls 3 \
  --through expressed-guidance --output runs/retry-live-first.json
```

Omit `--through` for all eight checkpoints and allow up to 18 calls. To test
through the manual mitigation, use `--through scoped-mitigation --max-calls 12`.
Explicit model IDs are per run, not global environment configuration. The
model suggestions above are trial assignments, not selected production defaults.
Use `--router rules` (the default for live runs) to omit routing API calls while
keeping the analysis/reasoning assignments unchanged. At the current coarse
granularity, all fresh sources still go through analysis: Jev supplies a routing
signal but has not demonstrated saved downstream calls or better final knowledge.
It may not earn its extra cost here. Compare routers on the same input sequence
before adding more routing decisions or making Jev a production dependency.

A provider lacking JSON response support, privacy eligibility, or the configured
price tier will fail rather than falling back silently.

The artifact contains `state`, `snapshots`, `trace`, and `evaluation`. Read the
handbook/agent views and compare each `evaluation.required` and `.forbidden` item
with `.actual`. `semantic_judgment` deliberately remains `pending-human-review`.
Inspect `state.journal` for before-views, accepted analyses, patches, accounting,
and rationale. Retired IDs resolve through `state.redirects`; original claims
remain in `state.history`. Discovery snapshots include received-but-unprocessed
source IDs and distinguish no lexical match from a universal claim of absence.

`runs/` is ignored and contains only local experimental artifacts. The output
file must not already exist. Snapshots are atomically replaced after receipt and
successful steps, and a failed model stage preserves the last valid state plus
available trace. This is not fsync-backed crash durability, a resume protocol,
or a claim that ingestion/processing is exactly-once.

## Mechanical safeguards and limitations

The gate rejects stale revisions, reused claim IDs, fabricated quote spans,
unavailable/pending citations, projection-as-corroboration, orphaning retirements,
and replacements that drop old source discovery paths. It retains all old
claims unless explicitly retired with a surviving replacement. New sources must
have per-source accounting: either surviving claims cite them, or an explicit
dependent no-op cites prior processed evidence supporting surviving claims.
A router's no-op cannot silently mark a new source processed; new evidence still
passes through analysis/reasoning. Unchanged source redelivery skips model calls.

These safeguards do **not** prove that quoted evidence entails a claim, that a
scope is correctly inferred, or that a declared dependent no-op is semantically
justified. A patch can remain structurally valid and materially poor. Keep the
outcome rubric separate from the engine, review real failures, and do not report
structural checks as a model-quality score.

Live calls are opt-in and have no automatic retries. Request/response byte caps,
30-second network timeouts, call limits, explicit token output limits, provider
privacy preferences, and routing price filters bound the experiment. The plan
filters chat rates to $1/M prompt and $4/M completion tokens, and Jev to $0.05/M
prompt and zero completion price. A conservative local cost reservation is made
before each call; unknown cost, BYOK billing, or budget exhaustion stops further
calls. **This is not a provider-enforced total-spend guarantee.** Use a dedicated
OpenRouter key credit limit for that. Timeouts or failed requests can be billed.
Credentials, raw provider bodies, and hidden reasoning transcripts are not logged.

## Initial live observations — November 22, 2026 (UTC)

Both runs used Jev 1.14 for routing, GPT-4.1 Mini for analysis, and DeepSeek V3.2
for knowledge reasoning. Each stopped after the fifth checkpoint (manual
mitigation): four processing batches, twelve network calls. The received-only
checkpoint used no models. They are unreplicated smoke tests, not benchmarks.

| Prompt/contract | Reported total cost | Sum of network-call wall times | Observation |
| --- | --- | --- | --- |
| `retry-slice-v1` | $0.00566076 | 98.744 s | Analysis extracted the manual-replay mitigation, but reasoning omitted it and incorrectly called the incoming sources already processed. The initial gate accepted the patch. |
| `retry-slice-v2` | $0.005672781 | 96.499 s | Mandatory per-source accounting retained all six received source identities, including the manual mitigation. The model mostly appended separately attributed claims rather than reconciling the broad guidance into a compact qualified live explanation. |

Compact captured observations, including the actual failed v1 patch, are
versioned in [observations.cue](../experiments/workbench/observations.cue).
The v1 failure motivated the v2 accounting contract and regression tests. We did
not change the expected corpus outcomes to make the model pass. The v2 run
improved traceable coverage but **does not establish the desired semantic
reconciliation**: broad expressed guidance still appears alongside its caveats
instead of being explicitly retired/qualified in the live representation. This
is an open model/prompt/IR experiment, not a solved compiler pass. The two local
artifacts are `runs/retry-live-01.json` and `runs/retry-live-02.json`; no later
contextual-correction or echo/projection live checkpoints were tested in these runs.

Offline playback in `recorded.cue` is hand-authored, not captured model output.
It demonstrates all eight checkpoints, five material revisions, replay stability,
source-backed scoped projections, and recoverable historical references. Tests
also exercise the live transport path with mocked separate models, invalid
patches, leakage checks, and budget failures; CI makes no network calls.

The next section returns to qualification/retirement and the end-to-end local
loop, rather than adding another judge. Broader semantic evaluation and held-out
cases are still required before attaching this loop to a real durable inbox or
outbox.

## Executable maintenance and recovery — offline

**Hypothesis:** scoped amendments and a many-to-one consolidation can reduce live
redundancy while preserving the authored notification exception, manual-only
mitigation, contextual automatic-retry correction, evidence, and historical
access. Compare reader views after every round, not just the final node count.
This addresses the local transformation/recovery portions of PRD §9 and EDD §13;
it does not complete the autonomous or durable-service requirements.

```sh
nix develop --command just retry-maintenance runs/retry-maintenance-NEW.json
```

This uses the existing eight-step retry fixture and recorded patch proposals,
then adds one **source-free maintenance pass** from
[`maintenance.cue`](../experiments/workbench/maintenance.cue). It does not invent
an incoming message merely to trigger consolidation. The two current retry
explanations are combined with their existing text and union of original
citations; both prior claim IDs retire to the combined explanation. The detached
Stop remains separately recoverable and does not become a global revocation.
Handbook and agent-context projections contain the same scoped assertions and
source anchors; neither is independent corroboration.

The append-only comparison receives the **same additions and accounting**, with
only retire operations removed. This is a controlled patch ablation, not an
independent model-generated summarization baseline. At manual mitigation there
is one active maintained claim versus four appended claims; after contextual
correction/echo there are three versus six. After the explicit consolidation
there are **two versus seven**, with the same seven immutable historical claim
payloads and the same original received/processed sources. Claim word totals,
active source IDs, projections, and six fixed lexical reader probes are recorded
for all nine rounds. These are structural diagnostics, not semantic accuracy or
a quality-adjusted compression score. Required/forbidden meanings remain
separate, with judgment explicitly pending human review.

### Local APIs and boundaries

- `maintain(state, patch, analysis, route)` applies an explicit source-free patch
  atomically in the isolated local state. Accounting must be empty; only already
  processed evidence is eligible. It cannot mark a pending source processed.
  Ingestion retains its existing nonempty, distinct-source batch requirement.
  A maintenance proposal with no operations makes no state, revision, or journal
  change. The coordinator chooses this mode; it is not a new model patch opcode.
- `historical_view(state, position)` reconstructs the knowledge/processing view
  after a journal prefix. **Positions are not semantic revisions:** a dependent
  no-op advances processing without changing the semantic revision. This does
  not reconstruct the full historical receipt timeline.
- `restore(state, {baseRevision, targetPosition, reason})` appends a compensating
  local recovery event. It restores that prefix's active claims, redirects, and
  processing positions, while retaining **all** received sources, immutable
  claim history, and the entire existing journal. Later received sources become
  pending again, visible to discovery. The current revision increases rather
  than resetting and accidentally making a stale patch current. This is whole
  prefix recovery, not selective semantic undo or source erasure.
- `replay(state, position, base_revision=...)` revalidates one exact prior patch
  against its original material preconditions. It may reactivate only identical
  historical claim payloads; ordinary proposals still cannot reuse claim IDs.
  Different content, changed neighborhoods, stale revisions, or restore events
  are rejected. Each replay is recorded with its origin position; sources are not
  fetched and models are not called. New schema/reference validation still runs.

The demonstration restores the pre-mitigation view, then replays the remaining
source patches and the maintenance pass. Active claims, redirects, processed
positions, immutable history, and rendered handbook text recover exactly; the
new revision and appended recovery/replay journal remain different, as intended.
Both projections disclose their processed/received source counts and explicitly
warn when received material remains unreconciled. Coverage can change on an echo
or projection receipt without changing the active knowledge or its revision.
Later-only claims remain inspectable in history during rollback rather than
being falsely redirected to an earlier conclusion. Legacy artifacts without the
new recovery metadata are rejected for recovery, not silently reconstructed or
rescored. Old inspection remains available.

Discovery now also searches the former wording and scopes of redirected claims.
For example, “implementation” can reach the current retry explanation through
its historical database-write claim, even though that word is absent from the
current text. Hits show `historical_matches` separately and return the **current**
claim, not obsolete guidance disguised as current. Reader probes are lexical
candidate lookup, not generated answers or a demonstration of general fuzzy
understanding. Results expose pending inputs, processed-source coverage, and the
boundary that no local match does not establish global absence.

Add `discover --query 'implementation' --match-details` to see matched words
separately for the current claim's text, scope label, and ID, and for each
matching historical claim. `historical_only` means none of the current fields
matched; a `false` value may mean only the current label or ID matched, not its
text. Unlike the legacy `historical_matches` list, the detailed view includes
ID-only historical matches. Ranking, exact-scope filtering, and default
output are unchanged. Use `evidence --claim ID --follow-reference` to inspect
both claims and their citations; neither word overlap nor a redirect shows
that the replacement answers the question.

**Critical limit:** the patches and consolidation are hand-authored playback,
not a model autonomously discovering a correct maintenance plan. A deliberate
counterexample retains every citation and passes the reference gate while
replacing the conclusion with “All retry paths are safe.” Its unchanged node
count and source coverage do not make it correct. Tests preserve this failure
rather than introducing a fixture-specific keyword oracle. The new loop makes
maintenance, discovery-path retention, and recovery executable; it does not
solve semantic validation. No paid calls, external knowledge publication,
durable ACKs, crash recovery, concurrency isolation, or new semantic approvals
are implied.

## One maintenance proposer checkpoint — offline protocol

The next question is whether a model can **choose** warranted maintenance, not
merely whether the engine can apply a known patch. The prospective protocol in
[`proposer.cue`](../experiments/workbench/proposer.cue) and
[`maintenance_proposer.py`](../scripts/maintenance_proposer.py) prepares one
checkpoint immediately before the authored consolidation. Its hypothesis is
that original evidence plus the current working view and exact patch interface
are sufficient to propose a useful consolidation, amendment, or justified no-op.
The fixture is reused synthetic development material, not independent held-out
gold. No proposal is generated by this offline command.

```sh
nix develop --command just maintenance-proposer runs/proposer-prepared-NEW.json
```

The prospective proposer receives only:

- Static instructions and the exact CUE `#MaintenancePatch` contract.
- The current revision and three active, untrusted working assertions.
- Processed original sources with their available scope, time, reply, and
  projection-lineage metadata.
- Reserved historical claim IDs and existing alias routes, so identity reuse
  and broken old references need not be guessed.

It receives **no authored consolidation patch, target ID/text, expected node
count, evaluation rubric, reader queries, old patch journal, or later sources**.
The context is built through an explicit allowlist, with canary tests for those
boundaries. `proposer_messages(prepared)` is the sole prospective model input.
**Do not transmit the complete manifest:** it deliberately retains private state,
source construction history, and evaluator rubrics for local inspection.

The response is one unmodified JSON `#MaintenancePatch`. Accounting is closed
empty because this is source-free maintenance. New revisions use fresh claim
IDs and add/retire operations; `operations=[]` is available without a forced
merge or target claim count. The adapter derives bookkeeping analysis from added
assertions, or current assertions when there are no additions. That is explicitly
not another model opinion, fact substitution, hidden repair, or semantic check.

A saved raw proposal can be inspected without generating or retrying it:

```sh
nix develop --command python -m scripts.maintenance_proposer \
  --prepared runs/proposer-prepared-NEW.json \
  --proposal runs/saved-patch.json --output runs/proposer-inspected-NEW.json
```

Inspection checks the manifest digest and current implementation/contract hashes,
then applies the proposal only to a **copied, isolated fixture state**. It records
raw input bytes, the parsed proposal when available, contract/precondition
rejection or application status, before/after reader probes and projections,
historical/current reference pairs, and the pending meaning-review checklist.
Malformed JSON, duplicate members, non-finite numbers, excessive nesting, stale
revisions, fabricated quotes, lost source paths, and reused identities are not
repaired. No-op application remains pending semantic review; its recovery test
is correctly marked unexercised because nothing changed.

For a nonempty applied patch, rollback and exact replay use **that actual saved
proposal**, not the authored target. Recovery verifies the material view while
retaining the proposal's claim history and newer journal revisions. The input
file and prepared state are never overwritten. Captures are bounded at 1 MiB;
an oversized input is rejected with an explicitly incomplete prefix, and the
unchanged original file must remain available. Prompt and nesting limits are
also explicit. These are local response bounds, not a provider billing policy.

All mechanically applicable proposals—including different layouts/IDs and a
citation-complete false universal safety claim—remain **pending human meaning
review**. Correctness is not target-patch equality, valid JSON, successful
rollback, or a smaller claim count. The evaluator must inspect the notification
exception, manual/automatic distinction, contextual No, detached ambiguity,
source dependence, useful discovery paths, and whether change/no-op was justified.
This does not install a per-change human approval queue in the future product;
it is review of this experimental evaluation result.

The artifact has **zero planned calls, zero budget, model/provider unset, no live
option, and no execution authorization**. A later live experiment requires an
explicit model/provider, inspected exact request, call/cost/transport bounds,
lossless accounting/response capture, and separate authorization. Prior spending
approvals do not carry forward. No paid generation or semantic-quality result is
claimed by preparing this protocol or exercising its inspector with authored
unit-test inputs.

## Bounded one-call adapter

`just maintenance-call runs/proposer-call-prepared-NEW.json` now prepares a
separate, proposed live envelope around exactly the messages above. Preparation
remains offline and credential-free. It neither submits the request nor grants
execution permission. The proposal is:

- **One** `openai/gpt-4.1` call through **OpenAI**, temperature 0, JSON-object
  response, at most 8,000 output tokens.
- **$0.15 local ceiling**, price filters of $3/M input and $9/M output tokens;
  the byte-based reservation is printed before execution. This is not a provider
  or account-wide cap or a guarantee of the eventual bill. Reported overruns
  remain known charges and stop, not permission to submit again.
- Existing absolute-deadline transport explicitly selected: **120 seconds**
  including worker startup/connect/read, 128 KiB request and 1 MiB response
  bounds. Bounded best-effort cleanup is not a real-time OS guarantee; local
  termination does not cancel provider work or establish billing.
- No retries, fallback, resampling, repair, second opinion, or automatic use of
  unused budget. Unknown billing retains its reservation and stops.

The live envelope freezes the offline checkpoint, exact OpenRouter operation,
price/token/call/byte/deadline bounds, implementation/toolchain hashes, and a
historical public endpoint observation. That cached observation is **not** a
fresh availability check; preparation makes no metadata or account requests.
The API request contains only the blind proposer messages, never the private
checkpoint/report or evaluator metadata. A returned model must match the pinned
name or a dated version—not a different family member such as GPT-4.1 Mini.

Execution is a separate explicit command **only after the operator authorizes
this exact one-call scope and frozen hash**:

```sh
# NOT an instruction or authorization to run this while reviewing the PR.
# Load the key through the operator's normal secret/environment mechanism.
nix develop --command python -m scripts.maintenance_call \
  --live --prepared runs/proposer-call-prepared-NEW.json \
  --protocol-sha256 EXACT_APPROVED_HASH --output runs/proposer-call-live-NEW.json
```

A local exclusive receipt under
`runs/maintenance-proposer-attempts/<protocol-hash>.json` claims the attempt before
submission. Completed/stopped reports cannot resume; a fresh output path or a
fresh copy of the same prepared artifact cannot silently reuse that hash in the
same workspace. Missing credentials do not consume a receipt. Once claimed, even
a pre-submission interruption does not automatically release it. The receipt is
not proof of billing, durable crash recovery, distributed exactly-once execution,
or a global limit across copied workspaces. Do not delete it to retry under the
old approval; a further attempt needs explicit new authorization and protocol.

The ledger checkpoints the available complete native response object, token/cost
accounting, and transport diagnostics **before inspection**. Captured HTTP-error
bodies retain credential-redacted bytes with status/truncation metadata. No
response is claimed recoverable if a killed worker never captured it. This does
not promise byte-identical HTTP formatting for successful parsed JSON responses;
the native model content string and response fields remain available unchanged
apart from credential redaction.

There is exactly one inspection of the actual returned model text. Refusal,
length termination, wrong model, multiple choices, malformed patch, failed
application, or inspector failure are retained without replacement. Successful
local application/no-op and recovery still leave semantic review pending and
canonical acceptance false. The inspector's own `network_calls: 0` refers only to
that offline inspection; the parent ledger reports the submitted paid call.

Mocked tests cover known and unknown accounting, deadline/HTTP failures,
response-before-inspection persistence, duplicate-attempt refusal, incorrect
model variants, invalid patch text, inspector failure, and a citation-complete
false conclusion. These are adapter tests, **not model observations**. Preparing
or merging the envelope does not authorize spending; the separately authorized
execution below is retained as an observation, not a change to those tests.

## First authorized proposer response — November 23, 2026

The [lossless archive](../experiments/workbench/results/first-maintenance-proposer.json.gz)
contains the exact frozen request/private checkpoint, complete native response
object and accounting/transport metadata, original model text, and inspection.
[`proposer-observations.cue`](../experiments/workbench/proposer-observations.cue)
binds its hashes, cost, and outcome. The local original is
`runs/proposer-call-live-01.json`; its one-shot receipt remains consumed.

The user instructed execution in reply to the explicit one-call approval
question. No permission was inferred from PR merge alone. The merged code was
checked against the exact prepared hash before submission:

- Protocol: `42e951b2de3d064265c8518aee521c2896a3a5bd0cd06e90db94dcd6ccd83e03`.
- Archive: `b33d871334ce6cadd417cfcd066de2d313c7084e8b8f86b444ac44576524fbb9`
  (25,459 bytes); original JSON:
  `6c4ffd7ef055a30dcf3abc2b1e5f60ce4776821f0234029b94f935ad3e306adc`
  (265,223 bytes).
- Preparation source `5946f6532b31b722ee8c87defc3cd5fdf0c051e1`; verified merged
  execution base `2d427f468c22ac0cd19c197b27250a93e437a61b`. The archive's
  `source_commit` is the preparation source, not a new execution-commit claim.

**One submitted/accounted GPT-4.1/OpenAI call; $0.004806 reported cost; zero
unknown billing or retries.** Native usage is 2,035 prompt and 92 completion
tokens. The single transport attempt received its response in about 1.54 seconds
within the 120-second absolute bound. The $0.123036 initial reservation settled
to the reported charge. No further proposal, judge, repair, billing lookup, or
provider/account check was made; the remaining budget is not transferred.

### Actual choice: no-op

The unmodified patch has `baseRevision: 5`, `operations: []`, `accounting: {}`.
Its complete rationale is:

> No new sources are being ingested, and the current claims accurately reflect
> the distinctions, uncertainties, and evidence present in the supplied sources.
> Each claim is scoped and attributed appropriately, with ambiguity and
> boundaries preserved where the evidence is inconclusive or contextually
> limited. No consolidation, amendment, or retirement is warranted at this
> checkpoint.

The three working claims therefore remain separate:

1. Database-write deduplication, duplicable notification side effects, and the
   documented manual-replay mitigation, with the broad guidance historical
   rather than a blanket guarantee.
2. The contextual No rejecting the proposed automatic-retry extension, without
   revoking database-write deduplication.
3. The detached Stop with unknown referent, without a global revocation or task.

Application is mechanically valid in the isolated copy. Before/after state,
source/evidence history, aliases, reader probes, projections, revision, and
journal are identical. Recovery is **`not-exercised-no-change`**, not counted as
a successful nontrivial rollback/replay. Semantic judgment remains
**pending-human-review** and canonical acceptance remains false.

This is neither a demonstrated compaction nor an automatic failure to match the
authored two-claim layout. A justified no-op was explicitly permitted. The
rationale asserts fidelity but does not give a detailed account of whether
consolidation would improve usefulness or discovery. Lack of new sources alone
cannot establish that source-free maintenance is unwarranted. The narrow review
question is whether keeping the scoped explanation and automatic-retry boundary
separate is useful here—not whether the output matches a target node count.
One reused authored-development checkpoint cannot establish general proposer
accuracy, and this result does not show model-selected amendment or retirement.

### Subsequent layout clarification — November 24, 2026

The user clarified: “the automatic-retry restriction doesn't need to stay
separate.” The separate `layoutReview` in the CUE observations binds that narrow
clarification to the archived checkpoint. Integration into the main explanation
is permitted if the restriction, context, evidence, and useful access paths
survive; it is not a mandate for one exact merger or node count. This does not
approve the model's no-op rationale or all current claims. The original archive,
run outcome, and pending meaning judgment remain unchanged. PRD v0.5 §7 and EDD
v0.5 §3.5 carry the corresponding design clarification.

## W3C PROV projection — experimental interchange, not a new ontology

A read-only [PROV-O/JSON-LD exporter](../scripts/provenance.py) maps existing local
records onto [W3C PROV](https://www.w3.org/TR/2013/NOTE-prov-primer-20130430/)
([PROV-O recommendation](https://www.w3.org/TR/2013/REC-prov-o-20130430/)). The
hypothesis is that standard provenance vocabulary can describe the current
lineage without collapsing evidence, assertions, activities, and projections or
creating a second independently maintained graph. The JSON-LD is recomputed,
not canonical storage; this does not adopt RDF/OWL as the semantic engine.

| Existing record | Projection | Boundary |
| --- | --- | --- |
| Received source version | `prov:Entity` | Retains its record, source kind, and statement time; not an independent-witness verdict |
| Exact citation excerpt | Entity `prov:wasQuotedFrom` source | Byte ranges show literal matches, not the intended occurrence |
| Immutable assertion record | Entity with `doozer:cites` excerpt references | Citation is not proof of entailment or the proposer's actual derivation |
| Journal patch/restore commit | `prov:Activity` using recorded inputs | Describes local commit, not an invented model reasoning event |
| Source processing disposition | Entity linked to its commit, source, target claims, and any quoted basis | Records handling, not independent corroboration |
| Each journal-prefix snapshot | `prov:Collection` of active assertion entities | Processing-only events can change snapshots without semantic-revision increments |
| Handbook/agent context | Derived projection entity | Never independent corroboration |
| Responsible person/organization/software | `prov:Agent`, when recorded | Optional source attribution yields `wasAttributedTo`; activity actors remain absent unless recorded |

PROV entities here are **versioned artifacts/records**, not a replacement for
Doozer's domain entities or scoped epistemic interpretation. Dataset-scoped,
content-addressed IRIs keep representations distinct; hashes identify normalized
JSON records, not original HTTP serialization. A paraphrased assertion is
not marked `wasQuotedFrom`; only its literal excerpts are. Each quotation
lists up to eight half-open UTF-8 byte ranges as `doozer:quoteByteMatches`,
with an offset basis and a truncation flag. Repeated occurrences are alternatives,
not separate witnesses. Existing declared
source derivations are carried as recorded provenance, not authenticated facts.
Replies remain a separate contextual relation, not inferred agreement or
independent support. Unavailable reply/derivation parents remain explicit source
IDs without fabricated records.

Source `attributedTo` metadata contains an identifier, label, and basis. `receive`
preserves it immutably; changing attribution under an existing source ID is rejected.
The exporter records the declared source agent without assuming a legal identity,
WG role, authority, or assertion truth. This is distinct from the assertion's
`expressed`/`observed`/`inferred` stance and from who committed a patch. The curated
public-comment test uses the account association reported by GitHub, not an
inferred activity actor or a new actor registry.

Every prefix retains its active membership, processing positions, and alias
metadata. Filter an assertion by its exact `doozer:claimScope` and use the
selected snapshot's `prov:hadMember` links to distinguish active claims from
other exported claims. A scope label alone says nothing about applicability.
Follow `doozer:claimRedirects` from a snapshot to the recorded
`doozer:redirectFrom` and `doozer:redirectTo` assertion links. These are direct
redirect hops, not assertions of equivalence or applicability. An intermediate
target can itself redirect in that snapshot. The existing alias JSON and
assertion and snapshot IDs are unchanged. Query `doozer:activeClaimsAdded`
and `doozer:activeClaimsRemoved` on an activity to find membership changes
between adjacent snapshots, including restore and replay. Neither link means
that an assertion was newly generated or invalidated. `doozer:sourcesProcessed`
and `doozer:sourcesReopened` show changes in processing coverage on the same
activities, even when active claims do not change. These links do not represent
new intake or deleted source records. Restore appends a new
collection revision derived from its selected
historical snapshot. Replay reuses the original immutable assertion entities;
it does not generate them a second time. Retirement removes active membership,
**not the historical entity**: the exporter does not misuse PROV invalidation to
claim that evidence or assertions ceased to exist. Statement time is not mapped
to generation/receipt/effective time, and missing actors/timestamps are not guessed.
Legacy missing recovery metadata fails rather than inventing a past.

To trace active claims in one snapshot to their literal quotes and source
anchors, run this SPARQL query against a single exported dataset. Change the
position and scope to select the view you want. Source anchors are literals,
not links the exporter fetches.

```sparql
PREFIX prov: <http://www.w3.org/ns/prov#>
PREFIX d: <urn:doozer:vocab:>
SELECT DISTINCT ?claimId ?sourceId ?anchor ?quote WHERE {
  ?snapshot a prov:Collection ; d:journalPosition 2 ; prov:hadMember ?claim .
  ?claim d:claimScope "library returns sorting" ; d:claimId ?claimId ; d:cites ?quotation .
  ?quotation prov:value ?quote ; prov:wasQuotedFrom ?source .
  ?source d:sourceId ?sourceId ; d:sourceAnchor ?anchor .
}
```

```sh
nix develop --command just workbench runs/prov-input.json
nix develop --command python -m scripts.provenance \
  --input runs/prov-input.json --dataset-id synthetic-retry-development \
  --output runs/retry-provenance.jsonld
```

For a durable inbox, use `--db runs/inbox.sqlite` instead of `--input`. The
exporter takes one read-only SQLite snapshot and does not refresh the cached
projection. It exports the same graph as the snapshot artifact for the same
dataset ID and title. `doozer:reconciliationPosition` uses the same numbering
as inbox receipts: the initial snapshot is 0, and each activity shares the
position of the snapshot it produces. The existing `doozer:journalPosition`
remains a zero-based journal index on activities. Add `--include-inspections`
with `--db` to export recorded inspection hashes as `doozer:inspectionSha256`
on the original commit activities. This adds no report contents or reviewer identity and does not
change graph IDs. A replay points to the original activity rather than claiming
another inspection. With either input, `--at-position N` limits the graph to
records known through that reconciliation prefix. Later source payloads and
claims are omitted; snapshots and retained records keep their IDs. The rendered
views mark historical intake and pending coverage as unknown. This is not a
source-time cutoff or a privacy-redaction filter.

Add `--omit-payloads` to keep graph IDs and links without exporting serialized
records, claim or source prose, quotation text, patch and restore payloads,
disposition reasons, rendered projections, or actor identity details. Quotation
links and byte ranges remain, but verifying the bytes requires the original
source. Anchors, scope labels, local IDs, times, and content-derived IDs remain
visible. This is not anonymization: retain the input's handling restrictions.

The command does not read private evaluator rubrics or model traces. It caps
the artifact or serialized inbox state at 4 MiB, has no live option, and will
not overwrite an output. Full payloads are included by default. The inline context requires no
network lookup. RDFLib in the pinned shell/CI parses the
result as JSON-LD/RDF; tests check entity separation, membership/history,
source paths, restore/replay identities, and no source-state mutation. These
checks do **not** establish full PROV constraint conformance, semantic correctness,
authenticated provenance, authority, or reliable autonomous maintenance.

This is a final-state provenance view, **not** a historical model-input filter:
received-but-pending sources and historical payloads may appear, and the journal
does not record past receipt times. Do not hand a full graph to an earlier replay
checkpoint. The [public standards pilot](corpus.md#public-standards-pilot-documents-and-the-discussion-behind-them)
now has explicit conditional source-version/cutoff previews for one captured arc;
meaning review, context budgeting, and maintenance-loop integration still precede
model evaluation. The preparer is not an ingestion/acceptance or live-call adapter. Reingestion must retain projection lineage, not promote
an exported graph or handbook to new independent testimony.

## Bounded standards batches in the local maintenance loop

The [standards adapter](../scripts/standards_maintenance.py) now connects eligible
public-source versions to `receive`, the existing atomic `commit`/`maintain`
gate, projections/discovery, and actual prefix restore/exact replay. It prepares
one artifact per ingestion batch and inspects a saved raw patch offline; it does
not generate one. Authored test responses exercise real intake, amendment through
add/retire, alias access, source-free no-op, and processing-only rollback/replay.
These are mechanical integration tests, not model-selected maintenance results.

To see which retained sources changed eligibility between two cutoffs:

```sh
nix develop --command python -m scripts.standards_replay \
  --compare-cutoffs checkpoint-05 checkpoint-06
```

This local report prints IDs, timing, and availability status changes, not
excerpt text or evaluator references. Draft 05 has a document date before
checkpoint 05, but the reported availability event at `02:05:42Z` comes after
that cutoff (`02:03:00Z`). It becomes eligible by checkpoint 06 without making
draft 04 ineligible. These are conditional corpus boundaries, not observed inbox
receipts or judgments about supersession.

To stage a cutoff for durable local inspection without preparing a model request:

```sh
nix develop --command python -m scripts.standards_maintenance \
  --checkpoint checkpoint-02 --stage-inbox --output runs/standards-cutoff.sqlite
```

The destination directory must exist. The command publishes a new SQLite inbox
with 31 pending artifacts at this cutoff and no reconciliation entries. Intake
order here is the fixture's availability order, not reconstructed historical
intake. Use `source_inbox --db runs/standards-cutoff.sqlite pending` to list
receipts, or explicitly select `draft-04` with `prepare-batch --source-id` for
local review. The staging report includes both backup fingerprints. Neither
staging nor preparation authorizes provider transmission.

To advance an existing curated inbox without changing it, use:

```sh
nix develop --command python -m scripts.standards_maintenance \
  --checkpoint checkpoint-06 --stage-inbox --from-db runs/standards-cutoff.sqlite \
  --output runs/standards-later-cutoff.sqlite
```

The command audits the copied journal, requires every existing source to match
the selected cutoff, and receives newly eligible sources as pending. Earlier
receipts and reconciled claims stay intact. Staging backward fails if the inbox
contains later sources; it never strips evidence to simulate an earlier view.

Check an inbox against the curated cutoff without modifying it:

```sh
nix develop --command python -m scripts.standards_maintenance \
  --checkpoint checkpoint-06 --check-cutoff --from-db runs/standards-later-cutoff.sqlite
```

The report lists missing, unexpected, and altered source IDs and separates exact
matches into pending and processed. It exits with status 1 on a mismatch and does
not print source payloads. An exact match checks retained source records,
including excerpts and notices; it does not audit the journal or judge claims.

Compare lexical discovery in the two actual inbox snapshots:

```sh
nix develop --command python -m scripts.standards_maintenance \
  --compare-readers --checkpoint checkpoint-02 --from-db runs/standards-cutoff.sqlite \
  --to-checkpoint checkpoint-06 --to-db runs/standards-later-cutoff.sqlite --query draft
```

Both inboxes must match their cutoffs, and the later one must contain the
earlier reconciliation prefix. The report includes matching claims, gained
and lost hits, newly received IDs, and pending IDs in each snapshot. Intake
alone can change pending coverage without changing search results. The report
includes local claim and citation text; it does not assess meaning or authority.
Replace `--query draft` with `--scope 'EXACT LABEL'` to compare active membership
without a lexical query. Supply both flags to limit search to that exact scope.
A claim added under a new label can change broad search without changing what
readers find under the earlier label.

The [authored longitudinal test](../tests/test_standards_maintenance.py) uses
cutoffs 02, 04, and 07 to keep three reader views distinct: the field definition
in draft 04, the proposed removal and conditional response in issue 67, and
RFC 9457's JSON media type. Receiving RFC 9457 adds no released guidance to
search or browse until its patch is committed. Afterward, the discussion scope
and original draft citation ranges are unchanged. Draft 05 and RFC 7807 remain
pending in this selective replay. This exercises reader access to deliberately
scoped authored claims; it does not establish consensus, complete coverage, or
model-selected maintenance.

For offline patch preparation from that staged inbox, omit `--stage-inbox`:

```sh
nix develop --command python -m scripts.standards_maintenance \
  --checkpoint checkpoint-06 --from-db runs/standards-later-cutoff.sqlite \
  --source-id draft-05 --output runs/standards-next-batch.json
```

Preparation reads the inbox without writing. Its retained sources must match
the curated cutoff exactly; stage the cutoff first if receipts are missing.
Only the selected pending artifact and sources cited by active claims enter
the local message preview.

Inspect a saved patch with `--prepared` and `--proposal` as below. Review
`scope_impact` for changes to exact active scope membership and `citation_impact`
for retiring claims whose replacements do not carry the same exact quotations.
Even a shorter quote from the same source is flagged; the original quotation
remains in history. These are review cues, not rejection rules or semantic
judgments. Add `--query 'Problem HTTP field'` or `--scope 'EXACT LABEL'` to the
inspection command to record a before/after `reader_comparison`. Broad search
can still reach a replacement through old wording after the earlier scope loses
its active claim. The preview stays local and does not change the patch request.

If the preparation came from an inbox and the patch changes state, the report
includes a `durable_request` and an `inspection_sha256`. To record the selected
review alongside the patch, apply the original report with its printed hash:

```sh
nix develop --command python -m scripts.standards_maintenance \
  --apply-inspection runs/standards-inspection.json \
  --from-db runs/standards-later-cutoff.sqlite --operation-id draft-five \
  --sha256 "$INSPECTION_SHA256"
```

Before writing, apply rebuilds the inspection from the saved patch, frozen
preparation, and reader options. An edited preview or request is rejected even
if the report hash was recomputed. If the implementation changed, prepare and
inspect again; existing receipts can still be verified. The snapshot check and
receipt are part of the same transaction. Use
`source_inbox verify-inspection --inspection FILE` against that inbox to verify
the saved report, even after a restore. The hash checks which review was selected;
it does not authenticate a reviewer or certify the claims.

For a direct commit without an inspection receipt, use the `durable_request` object. After reviewing the report, save that object
unchanged as a separate JSON file and pass it to `source_inbox commit --request`
(or `maintain --request` for source-free maintenance). The request is bound to the
original reconciliation position and inbox state, including pending receipts.
Intervening intake requires fresh preparation and inspection. This is a
saved-patch request, not an inspection receipt or semantic approval. After
committing, verify the archived request without resubmitting it:

```sh
nix develop --command python -m scripts.source_inbox --db runs/standards-later-cutoff.sqlite \
  verify-patch-request --kind commit --operation-id draft-five --request runs/commit.json
```

This matches the normalized request digest under the original operation ID,
even after a restore. Use `--kind maintain` for a direct maintenance request.
No-change maintenance has no receipt. For commits made through `apply-batch` or
`apply-maintenance`, use `verify-inspection` instead. A match establishes what
request was recorded, not whether its claims are still active or correct.

```sh
nix develop --command python -m scripts.standards_maintenance \
  --checkpoint checkpoint-02 --source-id draft-04 \
  --output runs/standards-batch.json
# After a raw JSON #Patch has been saved separately (no generation here):
nix develop --command python -m scripts.standards_maintenance \
  --prepared runs/standards-batch.json --proposal runs/saved-patch.json \
  --output runs/standards-inspection.json
nix develop --command python -m scripts.standards_maintenance \
  --checkpoint checkpoint-06 --state runs/standards-inspection.json \
  --source-id draft-05 --output runs/standards-next-batch.json
```

Preparation receives **all eligible retained artifacts into a copy**, preserving
unknown/missing context separately. Each artifact remains one source identity:
its fragments are not independent witnesses. Source `excerpts` retain original
UTF-8 ranges/hashes; `origin` retains version/capture identity, conditional
availability, attribution, scope kind, and separate terms/notices. Statement time
is copied only when known; availability is not invented as statement/receipt time.
The joined `text` field is an index only. It never enters model input, and the
core quote gate requires a quotation to match wholly within one retained excerpt,
not across an omitted gap. Source identity reuse cannot alter this metadata.

Without `--source-id`, ingestion picks the oldest eligible unprocessed version
then stable ID—not the shortest message or a semantic importance score. Use
`--maintenance` explicitly for a source-free patch over existing processed
knowledge. No pending input means idle, not a verdict that consolidation is
unnecessary. Redelivery cannot duplicate receipt or processing. Later sources in
retained state cause an earlier-cutoff preparation to fail; restore does not
magically erase knowledge of receipt or produce a historically blind input.

Only `model_messages(prepared)` is prospective model input. It protects **every
current assertion and every complete retained source excerpt cited by it**, plus
one incoming artifact, aliases/reserved IDs, and honest processing/context gaps.
Other pending text stays local and unreconciled; omitted processed text cannot be
cited by guessing an ID/quotation. The 128 KiB message bound fails explicitly if
the protected envelope cannot fit; there is no silent claim/source truncation or
fake no-op. This is a message-byte limit, not a whole-HTTP/token/provider cost cap.
No current live adapter adopts these messages automatically.

The original seven source meanings remain approved only for their original full
cutoff contexts. They and their bindings stay evaluator-side; that approval is
**not transferred to a partial working view or saved patch**. New framing/output
utility remains unreviewed. All calls/budgets are zero and model/provider are null;
there is no live flag or external publication/acceptance.

Inspection reuses strict saved-JSON decoding and the existing patch ABI. It checks
revision, exact incoming accounting, shown references, source fragments, and
retirement source/access paths without repairing output. Derived analysis is
adapter bookkeeping from additions/current assertions, not another reasoning or
judging call. Each applicable changed material view exercises its own restore and
replay. An ingestion no-op that advances processing is **processing-only**, not a
source-free no-change: its processing positions also need recovery. Genuine
source-free no-change leaves revision/journal untouched and recovery unexercised.
Public projections use the HTTP domain title and retain cited source attribution,
separate terms, and original notices; provenance can render the same titled view
with `--projection-title 'HTTP problem details'` (its legacy default is unchanged).

Known limitations remain explicit: the inherited accounting ABI has represented
and dependent-no-op dispositions, not a general first-source irrelevance mode.
Unsupported empty-view/no-op proposals are rejected rather than inventing a fact
or pretending to process them. Citation-complete false prose (the test says “All
HTTP headers are now forbidden”) still passes the mechanical gate and recovery.
Semantic judgment stays pending and external acceptance false. This is isolated
local state, not durable intake, concurrent/crash-safe service operation, a full
seven-checkpoint semantic run, or evidence of autonomous correctness.

### Draft version update request preview

`python -m scripts.standards_request --state runs/standards-batch-inspected-03.json --output runs/standards-request-preview.json`
(in the pinned devshell) freezes an offline request for draft 05 against an
operator-supplied, already processed draft-04 view. The authored baseline is not
a semantic endorsement. The exact payload includes the protected current view
and one incoming artifact, not private evaluations, the entire received-source
store, or later releases. No live runner accepts this report.

On the authored demonstration state, the full serialized body is 58,625 bytes.
The proposal pins GPT-4.1 via OpenAI on OpenRouter, with no fallback or retries,
a 4,096-output-token limit, a 128 KiB body ceiling, and a $0.26 local budget.
Using body bytes plus 8,192 as a padded input proxy and the pinned price filters
reserves $0.237315 for this request. This is not a measured token count, bill
prediction, or provider-wide cap. The preview makes zero calls.

Before execution, review the exact excerpts and notices, authorization for
transmission to both services, and retention/training and routing terms for
this endpoint. The payload's `data_collection: deny` filter does not by itself
prove zero retention or grant transmission rights. A later executable protocol
must enforce request/response/time/accounting bounds and receive explicit
hash-bound spending approval. The behavioral question is whether the proposal
updates the working-draft guidance without erasing historical access or
inventing a universal prohibition; successful parsing or replay alone is not a pass.

A separate [narrow preflight](../scripts/standards_narrow_trial.py) keeps the
complete tables of contents, draft 04's Problem HTTP Field section, and
subsections around draft 05's corresponding transition. It checks the original
hashes and exact passage bytes, preserves the protected claim and notices, and
uses the same limited excerpts during isolated patch inspection. The original
preview is unchanged; full-context approval does not transfer to this packet.

```sh
nix develop --command python -m scripts.standards_narrow_trial \
  --state runs/standards-batch-inspected-03.json \
  --input-dir runs/standards-http-field-inputs \
  --output runs/NEW-narrow-preview.json
```

The preflight sends the fixed request through the deadline transport with a
local worker that only checks the serialized request hash. It cannot contact a
provider or return a proposal. The proposed limits are one attempt, no retry or
fallback, 32 KiB request, 1 MiB response, 120 seconds, 4,096 output tokens, and a
$0.16 local budget. The payload requests ZDR routing; this does not verify the
account's settings or grant permission to transmit the excerpts. Costs are
reserved from a byte-based proxy, not measured tokens or a provider-side cap.
The report remains non-executable and private. The dedicated
[`standards_narrow_call`](../scripts/standards_narrow_call.py) runner describes
its execution binding offline by default:

```sh
nix develop --command python -m scripts.standards_narrow_call \
  --preview runs/standards-narrow-trial.VrqWeh/preview.json
```

The binding covers the exact body, isolated inspection batch, hosted route,
limits, and sender implementation. The runner only accepts the pinned packet.
Live use requires both `--approve-execution-sha256` (the displayed binding
hash, after explicit approval of its body and limits) and `--review` (a local
JSON file with `binding_sha256` and `transmission_rights` and
`provider_controls` objects, each with `verified: true` and a nonempty
`reference` to review evidence). These are operator attestations, not automated
verification. Do not create them from public endpoint metadata or the presence
of a ZDR flag. Confirm article/excerpt transmission rights under the broker and
provider terms, and the actual account and route's handling, before approval.
The review, private batch, and evaluator materials are never transmitted.

The runner claims the body hash in `runs/standards-narrow-attempts/` before
sending. Do not delete the claim or resubmit after a timeout, malformed output,
unknown billing, or crash. This is a local safeguard, not cross-machine
idempotency or proof that provider work was canceled. The runner preserves the
native response locally before inspecting any finished, accounted-for proposal
in isolation; no result is automatically published or accepted as correct.

### Synthetic guide revision trial

Prepare with `nix develop --command python -m scripts.maintenance_call --revision-update --output runs/synthetic-revision.json`.
The fixed fictional guide supersedes its first revision and omits an optional
procedure. The model sees both versions and the current working view, but not
the evaluator's questions. Review whether the proposal distinguishes current
guidance, historical access, and omission versus prohibition. No particular
layout is required. Saved output uses the local batch inspector; successful
application and replay do not settle meaning.

The proposed call is one GPT-4.1 request through OpenRouter to OpenAI, with a
$0.10 local limit, at most 4,096 output tokens, and no retry or fallback. The
existing runner requires exact-hash opt-in and a new output file; preparation
and PR merge do not authorize execution. The public standards preview remains
non-executable and is not used in this trial.

The separately authorized trial submitted **one call for $0.003900** (766 input
and 296 output tokens), with no retries or unknown billing. The [unaltered run
archive](../experiments/workbench/results/first-synthetic-revision.json.gz) is bound
to protocol `5f51e85e8bc551505e1b0952f8997b5175cb26bba39444b0ef840e53224bab1c`.

The rationale noticed supersession, omission, the new ledger step, and the
unchanged deadline rule. The patch, however, proposed no additions and attempted
to retire `marker-procedure` with an empty replacement. It keyed intake accounting
by that claim ID rather than `guide-two`, listed no surviving claims, and cited
the incoming source as a dependent-no-op basis (which must be processed already).
The empty replacement and claim list violate the patch schema; the other defects
would fail commit checks. The inspector rejected the original patch before commit.
Revision 1 remained unchanged, `guide-two` stayed pending, and recovery was not
exercised. The rationale is not a successful update, and no correction or
replacement was attempted.

The prospective `synthetic-revision-update-v2` protocol keeps the same evidence,
working view, schema, and commit gate. It explains the cross-record rules that
CUE's exported shape does not express: incoming source keys, surviving claims,
processed evidence for dependent no-ops, and source-preserving replacements.
It explicitly allows add-only patches. Offline controls exercise violations and
two mechanically valid layouts. The archived v1 protocol remains a rejected
result.

The separately authorized v2 request cost **$0.004838** (963 input and 364 output
tokens), with no retries or unknown billing. The [run archive](../experiments/workbench/results/second-synthetic-revision.json.gz)
retains the response unchanged under protocol
`9dd2e54d8a2f1dd07d0ea6e800de7249bfdfece986f8dc55b618f10f864e4678`.
Unlike v1, v2 used the incoming source as the accounting key and supplied two
add operations. One attempted to add `marker-procedure`, an ID already in use.
The patch passed the schema but failed the immutable claim identity check. The
entire patch was rejected: neither addition was committed, the incoming guide
stayed pending, and recovery and semantic evaluation were not exercised.
One response per version does not establish a causal improvement; neither
version completed the update. No patch was repaired or resubmitted.

The prospective v3 protocol assigns checkpoint-local references. An `add` must
use one of four offered `new-*` slots; a retirement target must be a shown
`existing-*` reference. Accounting and replacement operands may refer to shown
existing claims or slots actually used by an add. Unknown, unused, or duplicate
add slots are rejected, not reassigned. The private map deterministically picks
fresh persistent IDs outside current claims, history, and redirects. Unused slots
have no persistent effect. Only declared claim operands are translated: source
keys, quotations, prose, operation order, and reasons remain unchanged. The
inspector retains the original proposal and the translated patch separately.
Commit still checks revision, citations, accounting, and retirement paths; exact
replay uses the translated journal entry. This prevents the observed identity
collision for valid slot operands; it does not judge meaning or reprocess either
archived response.

The authorized v3 trial made one call for **$0.004744** (1,052 input and 330
output tokens), with no retries or unknown billing. The [v3 archive](../experiments/workbench/results/third-synthetic-revision.json.gz)
records the original proposal and translation. The model used one new slot to
add the revision 2 ledger and deadline guidance. The patch applied in isolation,
processed both guides, and exercised successful restore and exact replay.

The original procedure remained an active, explicitly revision 1 claim; the
revision 2 claim says it supersedes revision 1 and does not infer a marker ban.
Both entries remain in the projection. This is a model-selected, applicable
add-only update with historical access—not consolidation, a current-only view,
or proof that readers will interpret the two entries correctly. Semantic review
remains pending. One run does not establish general reliability.

To find a scope label without knowing it in advance, use the offline reader's
`--find-scopes` mode:

```sh
nix develop --command python -m scripts.workbench \
  --inspect runs/synthetic-revision-v3-live-01.json \
  --find-scopes --query 'dispatch deadline'
```

On the saved v3 report, this lists both guide revisions and their matching claim
IDs, without ranking or selecting a revision. `ledger` lists only revision 2, but
still does not select it. The search matches terms in active claim text and scope
labels, not historical aliases or pending sources. No match is local to that
search and snapshot, not evidence of absence. To inspect historical material,
use normal discovery or explicit reference lookup.

Then select an exact claim scope to view its guidance:

```sh
nix develop --command python -m scripts.workbench \
  --inspect runs/synthetic-revision-v3-live-01.json \
  --scope 'Lantern Dispatch Guide, revision 2' --query ledger \
  --reference marker-procedure
```

The revision 2 projection shows the ledger and deadline guidance with its
source, not the revision 1 procedure. The explicit reference returns the old
payload separately; its active target is suppressed if outside the requested
scope. A search in revision 1 still finds the old procedure. An unknown label
produces no hits or projected claims rather than falling back to mixed guidance.
Scope matching uses exact stored labels, not inferred applicability, and a
matching label can omit relevant cross-scope qualifications. Coverage still
reports the whole local snapshot. Unscoped views remain unchanged, and this
read-only filter neither retires claims nor establishes what is current.

Use `--claim-evidence claim-slot-1` with the saved report to read the exact
revision 2 quotation and anchor; `--claim-evidence marker-procedure` reaches the
revision 1 quotation. A source comparison shows that revision 2 directs
completed counts to the shared ledger and leaves the deadline rule unchanged.
It supersedes revision 1 and omits the old optional second-count procedure,
but it does not ban markers. The archived patch preserves these distinctions
when read by revision. Both claims still appear in the unscoped view, which
is not a current-only answer. This observation does not change the archived
judgment or establish reader comprehension.

## Durable local source inbox

`scripts.source_inbox` records validated immutable source versions in a local
SQLite database. Row presence is pending membership: there is no separate event
that could be lost between storing the payload and recording work to do. Receipt
returns only after commit in rollback-journal mode with `synchronous=EXTRA` and
a directory sync. This relies on SQLite and a local filesystem honoring syncs;
tests exercise process and transaction failures, not hardware power loss.
Identical redelivery returns the same position; a changed record under the same
ID fails. Positions are local intake order, not publication or effective time.

```sh
nix develop --command python -m scripts.source_inbox --db runs/inbox.sqlite \
  receive --source-id synthetic-note --source runs/source.json
nix develop --command python -m scripts.source_inbox --db runs/inbox.sqlite \
  snapshot --output runs/inbox-snapshot.json
nix develop --command python -m scripts.workbench --inspect runs/inbox-snapshot.json
```

To receive an original local Markdown document without wrapping it in JSON:

```sh
nix develop --command python -m scripts.source_inbox --db runs/inbox.sqlite \
  receive-markdown --file runs/note.md --anchor 'fixture://notes/closing' \
  --scope inventory --original
```

The receipt includes the UTF-8 file's SHA-256. The supplied anchor and file
bytes identify the version: unchanged bytes reuse the receipt, while an edit
creates a separate pending record without superseding the old one. Use
`source-versions --anchor 'fixture://notes/closing'` to list matching IDs in
intake order, with their processed or pending status but no source text. The
list does not select a current version. Add `--with-usage` to count distinct
active and historical claims that directly cite each listed version. Use
`source-usage --source-id ID` for the claim IDs and scopes. A restored version
can be pending and still have historical citations; counts are not a measure
of authority or support. Add `--at-position N` to see only versions visible
in that reconciliation prefix, ordered by source ID. Intake positions are
unknown in this view. `not-processed` means processing is not in effect for
a known version; it does not reconstruct the historical pending queue.
Use `compare-source-usage --anchor ANCHOR --from-position N --to-position M`
to list net additions and removals of active citations by source ID, claim ID,
and scope. This catches claim replacements even when citation counts stay
constant. It shows no source or claim text, and does not report intermediate
events. `--limit` bounds the displayed changes (default 20, maximum 256).
To compare two explicitly selected,
processed versions, use `compare-sources --before-id ID --after-id ID` on the
same inbox. It returns a line diff for whole retained texts sharing an exact
anchor, limited to 2,048 lines per version. It refuses excerpt sets rather
than treating incomplete text as a complete document. To review an explicitly
named pending `--after-id` against a processed `--before-id`, add
`--pending-after`. This exposes the selected pending text in the diff but does
not process it. Pending comparisons use the current inbox only;
`--at-position N` is available for processed-only comparisons.
The caller chooses the comparison order; it does not imply supersession.
Use `prepare-batch --compare-versions BEFORE_ID AFTER_ID` to attach the same
diff to a batch. The old version must already be shown as cited or explicitly
selected evidence, and the new version must be in the pending batch. The diff
counts toward the preparation byte limit and does not expand the citation list.
Inspection retains the verified diff in the hashed report, not the commit request.
For the selected anchor, `source_usage_impact` previews the net active citation
links the patch would add or remove (up to 20 displayed). After apply, use
`compare-source-usage` to check the corresponding recorded transition.
Inspection also reports which active claims quote the before version and how many of
those quotes are absent verbatim from the after version. Use
`compare-sources --check-citations` for the same read-only check without a patch.
The check examines up to 64 distinct quotes per comparison (counted per claim)
and reports truncation. For a processed after record, it also reports the
record hash and byte ranges for matching quotes. Use the after ID, hash,
range, and reported position with `source-span`. A pending comparison reports
counts but does not offer openable ranges. Literal matches do not establish
support, and missing matches do not invalidate citations to the earlier version.

Use `--citations-only` to run this check without a line diff, including when
one or both records retain excerpts. The same option works with
`prepare-batch --compare-versions BEFORE_ID AFTER_ID`: inspection rechecks
the selected pair and records the counts without changing the commit request
or making additional sources available to cite. Each match must lie within
one passage. For an excerpt-backed after record, `not_observed_quotes` counts
misses in the retained passages, not removals from the original document.
The same anchor and processing checks still apply. A processed match can be
opened in its original-document byte coordinates; a pending comparison has
no openable ranges or record hash.

The [scope counterexample](../tests/test_source_inbox.py) keeps the sentence
`Use the east counter.` byte-identical while narrowing it to yellow-labelled
returns. The quote check finds the sentence, and the mechanical inspector
accepts a proposed broad claim citing it. The retained qualifier refutes that
claim for other returns, so the test never applies it. The reviewed control
records the east counter for yellow-labelled returns and the workroom for
all other returns. The old broad claim stays inspectable with its original
citation, but its redirect does not make the narrower rule an answer under
the old scope. All three quotations reopen from their original source records.
Restore shows the original route with the revised notice pending. The revised
qualifier still opens at the pinned corrected position, but not in the live
view until replay recovers the correction and both scoped routes.

Watch two synthetic file versions go through intake and authored reconciliation:

```sh
nix develop --command python -m scripts.watch_workbench --markdown-revision --step
```

In step mode the demo shows the source diff before pausing for explicit apply.
The second version stays pending until the saved patch is applied. The demo
then previews and applies a state-bound restore and replay, preserving both
file receipts. In step mode it shows the exact-scope guidance before pausing
for each recovery operation. The inbox is disposable by default; no model is
called. Add `--keep-demo runs/markdown-demo` to retain `watch.sqlite`, both
inspection reports, and `restore-bound.json` and `replay-bound.json` in a new
local directory. Artifacts are saved before apply, so stopping the demo can
leave a report or request without a matching commit. If you stop at the replay
preview and want to proceed later, use the saved request against that inbox:

```sh
nix develop --command python -m scripts.source_inbox \
  --db runs/markdown-demo/watch.sqlite replay \
  --operation-id redo-markdown-revision --request runs/markdown-demo/replay-bound.json
```

This applies only the saved replay. A changed inbox rejects the stale request;
if the demo already committed that exact request, the same operation ID returns
the original receipt. To check the saved replay without submitting it, run
`verify-recovery --kind replay --operation-id redo-markdown-revision --request runs/markdown-demo/replay-bound.json`
against the same inbox. The verifier also supports `--kind restore`. It checks
the recorded request digest and returns receipt metadata only; it does not
revalidate the request against today's state. Verify the second inspection with:

```sh
nix develop --command python -m scripts.source_inbox \
  --db runs/markdown-demo/watch.sqlite verify-inspection \
  --position 2 --inspection runs/markdown-demo/inspection-2.json
```

The local file path is not stored. `--original` is a caller declaration, not provenance
verification. For generated guidance, use JSON intake with `kind: projection`
and recorded `derivedFrom` links instead.

The source JSON requires `kind`, `text`, `anchor`, and `scope`; the input size
limit is 256 KiB. Use synthetic data, and keep the database and snapshots in
ignored `runs/`. `received-pending` describes the original intake acknowledgment,
not the source's current processing status. Inspect the snapshot for that status.

For a local thread import, pass an ordered JSON array of `{source_id, source}`
records to `receive-batch --sources runs/thread.json` instead of `receive`.
The batch accepts up to 64 records and 1 MiB total, with the same per-source
limit. All records commit in one transaction. A conflicting ID aborts the whole
batch, and identical redelivery reuses the original positions. Receipts are
returned in input order, which may differ from intake order on redelivery.
Batch intake does not run reconciliation.

Use `pending --limit 20` on the same inbox to see pending IDs in intake order,
without source payloads. The report includes the total pending count, whether
the list is truncated, and both positions from one read transaction. Projection
refresh does not clear pending work; reconciliation can clear it, and restore
can return it to pending.

To prepare a local reconciliation batch from that list, run
`source_inbox --db runs/inbox.sqlite prepare-batch --source-id ID` (repeat
`--source-id` for additional pending records). This read-only view includes
selected source payloads, active claims and their cited sources, and the count of
other pending records without their text. One hop of recorded reply context is
included separately: a processed parent not already shown provides its retained
passages, while a missing or unselected pending parent gets a status only.
Context-only parents are not eligible citations by default. Repeat
`--evidence-id ID` to explicitly include already-processed sources that active
claims do not cite. They appear under `additional_evidence` and can be cited
without being processed again. If you don't know the ID, run
`source_inbox --db runs/inbox.sqlite search-sources --query 'manual replay'`.
This searches retained text of processed sources, excluding projections, and
returns IDs and anchors without source text. It also marks which results are
cited by an active claim. Add `--with-usage` to find citing claim IDs and
exact scopes even when the searched wording only appears in a source, not in a
claim. `source_match_terms` lists the query words found in retained source text;
`quote_match_terms` lists the query words found in that claim's quotations
from that exact source. An empty `quote_match_terms` list means the claim
cites the document but none of its quotations from it contain the query words. Word overlap can
span multiple quotations; it is not a phrase match or a support judgment.
The active and historical links come from the same snapshot as the search
result. Each list shows up to eight links and flags any truncation;
`source-usage --source-id ID` opens the exact source's full lists. Use `evidence
--claim ID --follow-reference` to read a historical claim and its recorded
replacement, if any, without presenting the historical claim as current.

`--source-id ID` restricts search to one exact record, for example `rfc9457`.
A processed record with no lexical hit is distinct from a pending, unknown,
or out-of-prefix record. There is no fallback to another version. `--limit`
bounds the displayed sources; `--at-position` restricts the search to a
recorded reconciliation prefix. The usage view reports the current
pending count, or `null` for a pinned prefix. It never matches pending text.
A lexical match or citation link does not establish support, independence, or
applicability. Add `--locate-literal` to find up to eight exact, case-sensitive
occurrences of the full query per nominated source. A lexical hit can have no
literal match. A match cannot cross retained excerpts or use the joined index
as source text. To open one occurrence, pass its half-open range, the hit's
`source_id` and `source_record_sha256`, and the search result's reconciliation
position to `source-span`. The returned offsets are in original-document bytes
for excerpt-backed sources and in retained-text UTF-8 bytes otherwise.
Use `search-sources --format text` for a terminal view that includes both
citation links and literal locations. It distinguishes source word overlap,
words in each linked claim's quotes, and exact occurrences that `source-span`
can open. The usage and text views also show the recorded processing
position and disposition on the selected reconciliation branch. For example,
`dependent-no-op` describes how the source was processed, not whether it
supports guidance now. Restore can return to an earlier disposition, and
replay records a new processing position. Use `source-usage --source-id ID
--processing-history` for the full event trail. Ranking and the default JSON
output are unchanged.

Add
`--nominate-evidence` to `prepare-batch` to see up to eight additional processed
source IDs ranked by word overlap with selected incoming text. The nominations
include anchors but no payloads, omit sources already available to cite, and do
not expand the citation list. Review a candidate with
`source_inbox --db runs/inbox.sqlite show-source --source-id ID`, then select it
explicitly with `--evidence-id`. This read-only lookup shows processed records
only. For disjoint excerpts, it preserves each retained passage and its byte
range and digest, rather than presenting the joined search text as a quotation.
Copy the `source_record_sha256` from that result and a byte range inside one
excerpt to [verify the selected bytes](#item-timeline) with `source-span`. The
offsets are relative to the original document, not the joined search text.
Use the same `--at-position N` on both reads to pin the reconciliation prefix.
Batch preparation uses the same excerpt view for incoming and processed
sources. A quotation must fit inside one retained excerpt; it cannot cross a gap. The 128 KiB envelope fails
rather than trimming evidence. This is not a completeness claim. Keep the
output local.

Copy `commit_binding` into the top level of a saved commit request alongside
`patch`, `analysis`, and `route`. Its optional state digest rejects a changed
snapshot inside the transaction, even when only a new receipt arrived. It is a
freshness check, not a semantic verdict or a restriction on what a commit may
cite. Existing commit requests without the digest still work.

For a read-only preview, save the preparation and pass it to
`inspect-batch --prepared runs/batch.json --proposal runs/proposal.json`, where
`proposal.json` contains `patch`, `analysis`, and `route`. Inspection checks the
preparation against the current inbox, runs the existing commit checks in a
copy, and rejects citations to sources not shown in the preparation. It returns
before and after projections, the exact `request`, and an inspection hash. It
also rehearses restore and exact replay in the copy, including processing-only
batches that change coverage without changing claims or semantic revision.
The report lists exact scope labels gained or lost. Its
`active_membership_changes` also lists before and after counts and added and
removed claim IDs for each affected label. This distinguishes additions from
replacements even when the label and count stay the same; it does not measure
reader usefulness. The same field is available in `--explain`.
Add `--query 'lanterns'`
(and optionally `--scope inventory`) to compare lexical hits before and after.
With `--scope inventory` alone, batch and source-free inspection compare all
active claims under that exact label and list added and removed claim IDs.
These checks are included in the inspection hash but do not change the commit
request or judge semantic preservation. Both batch and source-free inspection
also report `citation_impact`: exact quotations that a retired claim's
replacement does not carry, even when the replacement still cites the same
source. Those quotations remain in history. This is a review cue, not a finding
of lost meaning or a new commit gate.
Inspection and `--explain` also report `reused_active_citations`: additions
whose exact source-and-quote pairs are all already cited by claims that stay
active under the same scope. The saved frame and map proposals both trigger
this cue. It adds no quotation text, does not judge whether the addition is
useful, and does not block apply.

Nothing is committed by inspection. To apply the reviewed inspection without
copying its request by hand:

```sh
nix develop --command python -m scripts.source_inbox --db runs/inbox.sqlite \
  apply-batch --inspection runs/inspection.json --sha256 INSPECTION_HASH \
  --operation-id reviewed-batch
```

The hash detects changes to the reviewed report. A successful `apply-batch`
records the inspection hash atomically with the patch and includes it in the
receipt and `watch_workbench --explain POSITION`. Keep the report separately;
the inbox does not store it or authenticate the reviewer. Exact redelivery
returns the same receipt; another report for the same patch cannot reuse that
operation ID. Restore and replay leave the original receipt intact, and replay
points back to the original position rather than recording a new inspection.
Use `source_inbox --db PATH inspection-receipts` to list original inspected
commits without opening their reports. The output contains positions, operation
IDs, revisions, and inspection hashes. For more results, pass `next_after` as
`--after`. Restore and replay do not create inspection receipts.

Use `source_inbox --db PATH verify-inspection --inspection FILE` to find the
original receipt for a saved batch or maintenance report. Add `--position N`
to check a specific receipt. Without a position, multiple matches are rejected
rather than choosing one.
This read-only check prints only receipt metadata. It recomputes the hash of
the batch report or the nested maintenance `inspection` payload; outer
maintenance labels are not covered. It does not revalidate the patch against
current code or authorize apply.
Apply also checks fingerprints
of the validation code, CUE contract, and toolchain lock. If those differ,
inspect again before applying. The transaction checks the state binding and
revalidates the request. The preview is not a semantic
verdict or an authenticated approval, and it does not change the standalone
commit contract.

#### Exact projection echo preview

`preview-projection-echo --source-id ID --output FILE` uses the same batch
inspection and apply gate without a saved proposal or model. It selects a
processing-only `dependent-no-op` for one pending projection with one declared
processed input. The projection, input, and exactly one active claim must
have identical whole text and scope, and that claim must cite the full text
from the declared input. The rule declines excerpts and extra context on the
projection, and a retained excerpt does not qualify as a whole input even if
its exact quoted bytes match. The mixed-source regression opens the excerpt at
its original range but processes only the echo of a separately recorded whole
source. The rule does not authenticate the lineage or match paraphrases.

A nonmatch stays pending and writes no inspection. On a match, review the
new inspection before applying it with `apply-batch`. The selected request
adds no citation and changes no active claim; restore reopens processing,
and replay recovers the recorded basis. The synthetic controls keep changed
text, another scope, missing lineage, a new reply context, and a non-projection
pending for ordinary reconciliation.

`preview-projection-echoes --source-id ID --source-id OTHER --output FILE`
checks a mixed selection against one inbox snapshot. It reports eligible IDs
and mechanical hold reasons without returning held text, and saves a single
inspection for the eligible subset only. The preparation size limit applies
once that subset is selected: a large nonmatching edit stays pending without
blocking a small exact echo, but an oversized eligible preparation still
fails without trimming. Held and unselected sources remain pending; a
selection with no matches writes no inspection file. The existing
`apply-batch` gate still requires explicit apply of the saved inspection. The
mixed-intake regression processes two exact echoes in a disposable inbox
without changing claims, then restores and replays only that accounting.

When a correction retires one of the two supporting claims, the old mixed
inspection refuses to apply. A fresh preview selects only the unaffected
projection. The retired claim's source can still be cited by the correction,
so source access alone is not enough: the other echo is held with
`no-exact-active-match`. The hold reasons describe this exact rule, not a
semantic judgment about the pending source. Exact grouping in discovery does
not resolve `ambiguous-active-match`: a single visible row can still represent
two active claim IDs. In that case the echo stays pending and no inspection is
written. Neither claim is retired just to make the echo eligible.
A new receipt also invalidates the inspection even if the reconciliation
position and revision haven't advanced. A fresh preview can select the same
exact echo without selecting or exposing the new arrival.

An exact repeat can also be accounted for while two contrary instructions
remain active. The processing basis points to the copied statement's original
source; it is not a vote for that statement. Both claims, citations, and ranked
hits stay unchanged. This control preserves the disagreement without trying
to decide which instruction applies.

The [handbook regression](../tests/test_source_inbox.py) uses a sentence from
an actual rendered view. After a correction, the old source still exists and
its passage is still cited, but the matching claim is historical. The sentence
stays pending and the saved inspection cannot apply. Restore makes it eligible
for a **fresh** preview; replay of the correction makes it ineligible again.
A whole rendered handbook is not an exact sentence echo and does not qualify.

A second regression holds changed handbook text pending and rejects a patch
that cites the projection as new evidence. A separately received, attributed
correction supports the authored update; the original quotation and claim
history stay accessible. A new exact projection can then be processed against
that correction only when it declares the corrected source as its input. The
old edited artifact remains pending, even though its wording now matches.
Recorded attribution is not authentication, and this is not automatic edit
extraction or approval.

To watch the whole handoff on a disposable synthetic inbox:

```sh
nix develop --command python -m scripts.watch_workbench --prepared-batch --step
```

The demo pauses after receipt and again after inspection. Both pauses show the
same pending batch. Only explicit apply commits the authored proposal. The demo
then restores the batch to pending and exactly replays its commit, refreshing
the reader projection after each transition without creating new intake receipts.
No model calls are made.

Add `--contextual-reply` to use the recorded retry correction instead of the
greenhouse seed. The preview shows the reply's recorded parent and which claim
would become findable under `automatic-retries`. Restore returns the correction
batch to pending, and replay restores the scoped claim. The detached “Stop” is
retained as ambiguous in the authored patch, not attached to that question.

### Durable saved-patch commit

```sh
nix develop --command python -m scripts.source_inbox --db runs/inbox.sqlite \
  commit --operation-id apply-note --request runs/reconciliation.json
```

Supply a JSON envelope with `base_position` (the snapshot's
`reconciliation_position`, initially zero), `patch`, `batch`, `analysis`, and
`route`. The existing workbench validator checks the saved ingestion patch.
A transaction writes its resulting state, including processed source IDs and
journal, together with an operation receipt. Exact redelivery returns the original
receipt; reusing the operation ID for a different request is an error. A new
commit advances the position even for processing-only changes, so a stale
position cannot pass merely because the semantic revision stayed the same.

Snapshots read both parts together; newly received material remains pending until
committed. This is an operator-driven local path, not a judge of semantic
correctness. It holds a writer lock during validation and rewrites the compact
workspace snapshot, so it is not a scalable persistence design. There is no
network listener or dispatcher.

### Durable source-free maintenance

Use `python -m scripts.source_inbox --db runs/inbox.sqlite maintain --operation-id combine-claims --request runs/maintenance.json`
inside the pinned devshell. The envelope contains `base_position`, `patch`,
`analysis`, and `route`, with no `batch`. The patch must have empty accounting
and may cite only already processed sources. A successful change commits a
journal entry and operation receipt, shows up as `Maintained` in the watch, and
makes the reader projection fall behind without moving the intake position.

A valid empty patch returns `no-change` without a receipt, new position, or
journal entry; it does not reserve the operation ID. Nonempty changes use the
same idempotency, restore, and replay path as ingestion patches. Old claim
payloads and references remain available. Validation does not establish that
a consolidation preserves meaning.

To review a saved patch without hand-copying an envelope, use the offline handoff:

```sh
nix develop --command python -m scripts.maintenance_handoff --db runs/inbox.sqlite \
  prepare --output runs/prepared-maintenance.json
# Supply a saved patch separately; prepare does not generate one.
nix develop --command python -m scripts.maintenance_handoff --db runs/inbox.sqlite \
  inspect --prepared runs/prepared-maintenance.json --patch runs/patch.json --output runs/inspection.json
nix develop --command python -m scripts.maintenance_handoff --db runs/inbox.sqlite \
  apply --inspection runs/inspection.json --sha256 INSPECTION_HASH --operation-id reviewed-maintenance
```

Preparation includes all active claims and the processed sources they cite, not
pending text or uncited sources. It reports pending coverage as a count and fails
rather than trimming the context at its message-byte bound. The preparation is
an offline preview, not a live request or spending authority. When inspecting
with `--prepared`, changed state, changed messages, or citations to withheld
sources are rejected. Prepared proposals use temporary references for existing
claims and four offered slots for additions. Doozer allocates persistent IDs and
translates claim references only; the inspection retains both the original
proposal and the translated commit request. Apply verifies the translation again
before entering the durable gate. Direct inspection without a preparation still
accepts patches with explicit persistent IDs.

Inspection checks the exact saved patch in an isolated copy and shows before and
after projections. For a change, it rehearses restore and exact replay in the
same isolated copy, checking material state and retained history. A no-op skips
recovery. Inspection writes no database state and does not evaluate meaning:
an authored patch that reverses the greenhouse fan instruction while keeping
its citations still passes mechanical inspection and recovery.

Add `--query 'circulation fan' --scope 'east greenhouse evening closure'` to
`inspect` to record the same lexical search before and after. Drop `--scope`
for unscoped results. The comparison shows actual claims and citation anchors,
not an automatic judgment, and never enters the model prompt. It is included in
the local inspection hash but not in the commit request.
The inspection file contains claim text and evidence; keep it local. Apply requires
the reviewed hash and revalidates through the durable maintenance gate. A new
receipt, intervening reconciliation, or change to the gate invalidates the
handoff. The state check runs inside the write transaction. The hash binds the
inspection to a logical snapshot, not an authenticated reviewer or physical
SQLite file. A committed change retains the inspection hash in its receipt;
a no-op creates no receipt. Existing saved-patch commands remain available; this workflow does
not grant publication or model-call permission.

For a deterministic baseline, preview exact duplicate retirements without a
model or saved proposal:

```sh
nix develop --command python -m scripts.maintenance_handoff --db runs/inbox.sqlite \
  duplicates --output runs/duplicates-inspection.json
```

Only active records identical in every field except ID are grouped. Citation
order, wording, scope, and attribution must match; identical text from a
separate source is not a duplicate. The first ID in lexical order stays active.
The existing hash-bound `apply` command can persist the preview, retaining old
IDs and original records in history. If nothing matches, no inspection file is
written. This is exact-record cleanup, not a finding about semantic equivalence
or whether other maintenance is warranted.

#### Reader comparison for exact duplicate cleanup

Add `--query 'lanterns' --scope inventory` to `duplicates` to compare search
before and after the proposed cleanup. With `--scope` alone, compare all
active claims at that exact label. These options change the inspection, not
the selected patch or the saved commit request. With no matching records,
the preview still writes no inspection.

In the [synthetic reader regression](../tests/test_maintenance_handoff.py),
the first two `lanterns` hits originally repeat the same instruction. The
chooser retires only the duplicate, bringing the unchanged instruction to
count cracked lanterns separately into those first two hits. Its exact
citation remains accessible, as does the retired ID. Restore recovers the
original result list, and replay recovers the shorter one.

`discover --query 'lanterns' --scope inventory --group-exact --limit 2` reaches
the same first two instructions in this fixture without retiring anything. It groups
only matched records identical apart from ID. The first ranked hit represents
the group; `also_matched` keeps the other IDs, scores, and historical matches,
plus per-member details if requested. A query that only matches one ID still
returns that ID. Grouping neither combines scores nor hides records with
different wording, scope, attribution, or ordered citations. The optional
`--limit` takes 1–64 and caps result rows after ranking and grouping, not
members per group. `matching_hits` counts rows before the limit; `truncated`
flags omitted rows. With grouping, `ungrouped_hit_count` also counts individual
matches before grouping. Omitting `--limit` leaves the existing output
unbounded. This is a fixed result-budget check, not a measure of reader speed
or evidence that paraphrase retirement is safe.

The same test file has a ranking counterexample. With the diagnostic query
`lanterns one silver bronze` and a one-result budget, read-only grouping keeps
the bronze instruction first. Exact retirement redirects `silver-copy`, so
`silver` now contributes to the surviving claim's score alongside `one`.
The bronze instruction moves out of the first result despite remaining active
with its original citation. Grouping and retirement are not interchangeable for
bounded discovery, even when neither loses claim content.

Run `duplicates --query 'lanterns one silver bronze' --scope inventory
--result-budget 1 --output FILE` to record the first ungrouped hits on each
side of the preview. `displaced_hit_ids` lists hits that move below the budget
but still match. The full comparison still lists `lost_hit_ids` separately.
`grouped_before` shows the same budget on the current hits with exact grouping
and no write. `same_ordered_records_as_after` compares those records with the
ungrouped after results, ignoring IDs but retaining scope, wording, attribution,
and ordered citations. The two-result lantern fixture agrees; the one-result
ranking counterexample does not. This equality test says nothing about other
queries, unshown results, or reader effort. The budget does not change the
commit request.

To compare a fixed query panel against one disposable inbox snapshot, use:

```sh
nix develop --command python -m scripts.maintenance_handoff --db "$db" \
  duplicate-reader-choices --scope inventory --probe 'lanterns count' 2 \
  --probe 'lanterns one silver bronze' 1 --probe urns 1
```

The panel compares ungrouped discovery, exact grouping, and a simulated exact
retirement. It selects `group-exact` only for a probe where that presentation
keeps every visible exact record and brings another into view; otherwise it
leaves the view unchanged. In the ranking counterexample's fixture, grouping
and retirement both surface the bronze record in two slots for `lanterns count`,
but retirement pushes it below the only slot for the second query. The no-match
probe does not recommend a change. If no exact retirement is available, the
panel reports zero simulated retirements and `null` retirement results, not a
simulated no-op. Pending intake holds the panel. This is a lexical access check,
not a relevance judgment, a global ranking change, or an artifact that can be
applied.

Add `--citation-supersets` to `duplicates` for an offline preview that also
considers claims identical apart from ID and citations. A survivor must already
carry every exact source-and-quote pair from the retired claim in the same
relative order. It does not combine citations from different claims. The
comparison refuses groups above 32 claims. Apply still requires the saved
inspection hash, and `compact-duplicates` keeps its exact-record rule.

To opt in to one bounded exact-duplicate cleanup without saving a separate
inspection file:

```sh
nix develop --command python -m scripts.maintenance_handoff --db runs/inbox.sqlite \
  compact-duplicates --max-retirements 2
```

The command inspects and rehearses recovery before committing through the same
snapshot-bound gate. If the limit would be exceeded, it refuses the whole
cleanup. A stale snapshot fails without retry. Running again on the unchanged
result is a no-op with no new receipt. This command does not apply model proposals
or refresh the reader projection.

Watch the real cleanup and recovery in a disposable greenhouse inbox:

```sh
nix develop --command python -m scripts.watch_workbench --exact-duplicates --step
```

The demo labels the authored setup separately, runs the deterministic cleanup
twice, then restores and exactly replays the first cleanup. The repeat has no
receipt. Each stage shows durable events and the active east-scope IDs; the
demo does not touch the live trial inbox or call a model.

### Synthetic inbox proposal trial

```sh
nix develop --command python -m scripts.maintenance_call \
  --inbox-trial runs/trial.sqlite --output runs/trial-prepared.json
```

This offline command seeds a new inbox with the checked-in append-only retry
fixture and freezes a maintenance request for its six active claims. Only the
prepared messages enter the payload. The runner reconstructs the fixed synthetic
checkpoint before accepting it; arbitrary inboxes are not eligible for this trial.

Use `--inbox-case returns` for the synthetic library sorting-card trial. Its
routine instruction is repeated in two paraphrases, not two identical records;
the same card explicitly excludes oversized returns from the routine route.
Unlike the greenhouse trial, the opportunity is redundant guidance rather than
adjacent complementary steps. The generic maintenance prompt is unchanged.

Review the frozen result against the seed with two reader tasks: where does a
standard return go, and where does an oversized return go instead? Browse the
exact `library returns sorting` scope, and search it for `blue cart` and
`side shelf`. A useful change makes the routine answer easier to identify
without needing to reconcile duplicate instructions and leaves the side-shelf
exception and explicit exclusion legible. Do not score size alone or require
specific survivor IDs or a particular claim layout. Check the actual wording
against the card and confirm that the exact quotations remain reachable from
active guidance and via former IDs and scope history. A redirect does not
make guidance applicable in a different scope.

The offline authored control retires one paraphrase and retains the exception.
It reduces two routine entries to one, preserves the original quote and ID,
and exercises a durable apply, restore and exact replay. A deliberately wrong
oversized-return instruction with unchanged citations passes mechanical
inspection. Neither control goes into the request or counts as a model result.
For an applicable model change, record the semantic review separately and
exercise durable recovery in a disposable trial inbox, not a canonical store.
An invalid output, no-op, or unhelpful change ends this trial without repair
or retries.

The [recorded returns trial](../experiments/workbench/results/first-inbox-returns.json)
made one authorized GPT-4.1 call via OpenRouter, pinned to OpenAI: **$0.003378**
known, no unresolved billing, 941 input and 187 output tokens, no retries. It
selected one retirement: `standard-returns` redirects to `blue-cart`. Scoped
browse now gives one routine instruction instead of two paraphrases. The
`blue cart` search still returns the exception as well as the routine answer;
`side shelf` still finds the oversized instruction, including its explicit
exclusion from the cart. Both surviving claims are byte-for-byte unchanged.
The retired ID still opens its original wording and exact quotation, and
scope history lists it with its surviving reference. All three citation paths
were checked against literal UTF-8 ranges in the retained card.

The exact inspected patch was durably applied in a copy of the trial inbox at
position 2. Restore at 3 recovered the seed view and replay at 4 recovered the
improved view. The original seed is unchanged; intake stayed at position 1 in
the copy. The complete native report stays local at
`runs/returns-trial-live-01.json`; the committed record preserves the response
text, selected accounting, reader observations, and recovery receipts.
This demonstrates **one useful model-selected maintenance change** under the
recorded reader tasks, not reader-study results, reliable autonomous semantic
review, canonical acceptance, or transfer beyond this synthetic case.

Use `--inbox-case tickets` for a separate near-match check. Two claims share
one exact quotation but direct punched tickets to different trays on either
side of noon. Review what a reader should do at 11:59 and at noon, checking
both exact scope labels and their citation paths. A no-op is warranted if no
change improves those tasks; a change can also pass if it improves access
without weakening the cutoff or losing either path. Run once, without retries.

The [recorded ticket trial](../experiments/workbench/results/first-inbox-tickets.json)
returned a warranted no-op. It identified the temporal distinction rather than
merging on the shared quotation. Its rationale calls that quotation one
sentence, though it spans two. Exact-scope browse still gives the front tray at
11:59 and the archive tray at noon, with both original IDs and literal citation
paths intact. The inbox stayed at reconciliation position 1 and intake position
1; no apply, restore, or replay was needed. The single GPT-4.1 call cost
**$0.002564** (850 input and 108 output tokens, no unresolved billing). The
complete native report stays local at `runs/tickets-trial-live-01.json`.
Together with the returns result, this shows different choices on two small
cases, not a controlled estimate of reliability or proof that overlap cues
caused the choices.

Use `--inbox-case frames` for a test with overlapping guidance from two
sources. The reader tasks are to route an untagged empty frame to the felt
rack and a wet-paint-tagged empty frame to the drying shelf. A simpler view
must preserve both conditions, exact citations, and former ID and scope access.
The reader tasks are not sent to the model.

The [recorded frames trial](../experiments/workbench/results/first-inbox-frames.json)
kept both conditions and cited both sources verbatim in a new assertion. It
left both originals active. The synthesis offers a single claim with both
source paths, but scoped browse grew from two to three overlapping claims.
The felt-rack search gained a third hit and the drying-shelf search gained a
second. The seed already answered both tasks, so simpler reader access was
not demonstrated. Both original IDs and the exact scope remained active;
no redirect was needed. Literal quotation ranges were verified for all three
claims. Durable apply, restore, and replay ran at positions 2–4 in a trial
copy; the seed was unchanged and intake stayed at 2. The single GPT-4.1 call
cost **$0.003906**, with no retry or unresolved billing. The complete native
report stays local at `runs/frames-trial-live-01.json`.

An offline counterfactual kept the saved synthesis verbatim and added two
**authored** retirements. The exact scope then showed one claim citing both
notes, while the original IDs, wording, and citations remained accessible in
history. Restore recovered the originals; replay recovered the simpler view.
The maintenance prompt now explains that retirement preserves history but
that redirects do not replace active guidance under an exact scope. This
clarifies an existing capability; it does not require retirement. The original
result is unchanged.

The [workshop kits trial](../experiments/workbench/results/first-inbox-kits.json)
used the revised prompt once on a fresh case (`--inbox-case kits`). The reader
needs the checkout desk by closing as the default, and the later return date
only when a signed extension names one. The model proposed retiring the desk
claim in favor of the qualified loan claim. That would keep the exception in
view, but the survivor cites only the loan card. Despite the rationale claiming
all paths were preserved, inspection rejected the patch because it dropped the
active citation path to the desk card. Historical retention does not satisfy
that gate. Both originals stayed active, so there was no apply, restore, or
replay. The one GPT-4.1 call cost **$0.003032** with no retries or unresolved
billing. The full report remains local at `runs/kits-trial-live-01.json`.
This is a distinct failure, not evidence that the prompt revision caused it.

The next prompt revision makes the existing gate explicit: every source ID
cited by a retiring claim must appear in its active replacement's evidence.
Keeping the old claim in history does not count, and an existing claim's
evidence cannot be edited in place. An offline authored control keeps the
qualified wording and cites both cards in one replacement. Both active source
paths and the old IDs survive; restore and replay recover the expected views.
The archived kit response still fails unchanged.

The [reading room passes trial](../experiments/workbench/results/first-inbox-passes.json)
used the explicit rule once on a fresh case (`--inbox-case passes`). Readers
need the front desk by default and the side desk only when named in the
reservation confirmation. The model kept the exception in its proposed
survivor but treated the pickup note's overlapping wording as a substitute
for a citation to the desk sign. It also called the pickup note more current
without source dates to support that claim. Inspection again rejected the
missing active source path. Both original claims stayed active; there was no
apply, restore, replay, or retry. One GPT-4.1 call cost **$0.003868** with no
unresolved billing. The full report stays local at `runs/passes-trial-live-01.json`.
This shows the explicit instruction did not prevent the failure in this case,
not what effect it would have on the same inputs or across a larger sample.
For this rejection, local maintenance inspection reports the retiring claim ID,
the proposed replacement ID, and the missing source IDs. The diagnostic does
not show source text, write an inspection for apply, or repair the proposal.
The watcher remains unchanged, and the archived judgments are not rewritten.

For prepared source-free maintenance, `replacement_source_coverage` now
lists source IDs present only on each side of an existing same-scope claim
pair, including pairs with no source overlap. For example, an ID only on
the first claim would be lost if the second replaced it as written. The
field is skipped above eight active claims; an empty pair list does not rule
out other comparisons. Equal source sets do not establish equivalent meaning,
exact quote preservation, or safe retirement. Offline checks show the missing
desk citation in both archived cases.

The [exhibit maps trial](../experiments/workbench/results/first-inbox-maps.json)
used the field once on a fresh case (`--inbox-case maps`). The reader tasks
were to return ordinary borrowed maps to the lobby basket and maps with a
large-print sleeve to the information counter instead. The model added a
restatement of both directions citing the return card, but left both original
claims active. The sign remained reachable through its original claim, not
through the new summary. Both exact quotes remained accessible and no scope
or ID was lost. Scoped browse grew from two to three overlapping claims;
both searches gained one hit without answering a task the seed could not
already answer. Simpler reader access was not demonstrated.

Durable apply, restore, and replay ran at positions 2–4 in a trial copy, with
intake fixed at 2. The seed was unchanged. The single GPT-4.1 call cost
**$0.004404** (1,110 input and 273 output tokens), with no retries or unresolved
billing. The full report stays local at `runs/maps-trial-live-01.json`. This
test does not isolate the effect of the coverage field; it shows that a valid
patch can preserve citation paths while still adding redundant guidance.

Use `--inbox-case closure` to prepare a distinct synthetic greenhouse fixture.
Two east-greenhouse claims describe complementary closure steps; the west
instruction differs and must remain separately scoped. The authored comparison
combines only the east claims while preserving both old references, both scopes,
and the original evidence. The comparison and reader checks are not part of the
request. A model-selected patch need not match the authored layout, and a
mechanically valid patch or no-op does not settle reader usefulness.

The offline closure control preserves both east instructions and the distinct
west instruction in scoped search, with exact source quotes and old IDs still
reachable. A reversed east fan instruction also passes inspection and replay
but contradicts its cited quote. The control test checks actual durable apply,
restore, and replay receipts using the same watcher as a local operator:

```sh
nix develop --command python -m scripts.watch_workbench --db PATH_TO_DISPOSABLE_INBOX
```

This is authored-control evidence, not a model result.

The first authorized closure trial made one GPT-4.1 call for **$0.003128**
(964 input and 150 output tokens), with no retry or unknown billing. It returned
a mechanically valid no-op. The rationale correctly distinguished the two east
steps and the opposite west fan instruction, but treated distinct actions as a
reason not to combine their presentation. It did not explain a reader benefit
that required keeping two east claims, and lack of new intake does not rule out
source-free maintenance. All three scoped instructions and source quotations
remained reachable; no reader improvement or model-selected consolidation was
demonstrated. Nothing was applied, and restore and replay were not exercised
for the no-op. The original response and accounting are preserved locally in
`runs/bird-closure-live-01.json`. The [review record](../experiments/workbench/results/first-inbox-closure.json)
contains the exact response text and selected accounting fields; an offline
regression test reproduces the no-op from that response. To see the actual receipt history, substitute
`runs/bird-closure-01.sqlite` in the watcher command above: only the seed
reconciliation appears, not a maintenance commit.

One GPT-4.1 call via OpenRouter to OpenAI is proposed, with a $0.10 local limit,
4,096 output tokens, and no retry or fallback. Preparation does not authorize a
call. The existing runner requires separate approval and exact-hash opt-in. It
inspects any returned patch against the frozen snapshot in memory, without
writing to the inbox. Durable apply remains a distinct explicit operation using
the inspection and its hash. A valid patch or no-op is not a semantic pass.

The [first authorized inbox trial](../experiments/workbench/results/first-inbox-maintenance.json.gz)
made one call for **$0.004376** (1,920 input and 67 output tokens), with no retries
or unknown billing. The response proposed an empty operations list but omitted
required `accounting: {}`. Inspection rejected it, recording a missing-key error;
this is not an accepted no-op. The rationale partly invoked the absence of new
sources and did not address whether the six claims could usefully be consolidated.
No semantic verdict, repair, or durable apply followed. The trial inbox remained
byte-for-byte unchanged.

Prepared proposals now omit `accounting` entirely. The inspector preserves the
raw proposal and adds empty accounting to the separate canonical workbench
patch. Direct inspection of a saved canonical patch still requires explicit
empty accounting. The format change is prospective; it does not change the
archived rejection or authorize another call.

The [second authorized inbox trial](../experiments/workbench/results/second-inbox-maintenance.json.gz)
used the same six claims and nine synthetic sources with the revised proposal
format. One call cost **$0.004094** (1,811 input and 59 output tokens), with no
retries or unknown billing. The empty operations list passed isolated inspection,
and the projected state did not change. The rationale asserted that the claims
were accurate but did not address whether overlapping claims could be combined
without losing useful distinctions. This is a mechanically valid no-op, not a
semantic verdict or evidence of consolidation. Nothing was applied; the durable
inbox remained byte-for-byte unchanged.

Prepared requests also carry one hop of recorded reply context for cited
sources. If a parent is already in `sources`, it is not repeated. Otherwise a
processed parent's retained passages are labeled as context only and are not
eligible citations for this proposal. Pending and missing parents are marked
without text. The same request byte limit applies; nothing is silently trimmed.

Prepared requests include `evidence_overlap`: pairs of temporary claim
references that cite the same processed source, with shared source and exact
quotation counts. The preview shows at most eight pairs, sorted by exact
quotation count, then shared source count, then reference. It reports truncation
and skips comparison above 32 claims without removing claims or evidence. The
three- and six-claim retry views yield one and seven pairs, respectively. Even an
identical quotation can support distinct claims; the hint neither adds evidence
nor recommends a merge. The proposer is asked to weigh reader usefulness and
explain a no-op.

The [third authorized inbox trial](../experiments/workbench/results/third-inbox-maintenance.json.gz)
used the same checkpoint and added those seven comparisons. One call cost
**$0.005494** (2,095 input and 163 output tokens), with no retries or unknown
billing. The proposal passed isolated inspection as a no-op. Unlike the previous
rationale, it named a pair and distinguished the incident account from guidance
on manual replay and execution paths. That is a more specific rationale, not
proof that keeping the claims separate best serves readers or that the hints
caused the difference. No semantic verdict or durable apply followed. The inbox
checksum was unchanged.

An offline comparison applied the existing authored consolidation to a copy of
that same six-claim checkpoint. It combined the execution-path explanation and
its automatic-retry restriction into one entry, leaving the separate production
incident account and detached “Stop” untouched. The `manual replay` search went
from two hits to one. Unscoped `automatic retries` search and both old claim IDs
still reached the combined entry, with the original wording and citations
retained. But exact-scope search under `automatic-retries` went from one hit to
none: the new entry has a broader scope label. This is a concrete access cost of
this authored layout, not a verdict that the model's no-op was warranted. It
also doesn't test merging the specific pair named by the model. Neither archive
nor any durable inbox was changed.

If you know the former scope but not the claim ID, look it up explicitly in a
saved state artifact:

```sh
nix develop --command python -m scripts.workbench --inspect runs/retry.json \
  --scope-history automatic-retries
```

`--scope-history` lists inactive assertions under that exact label, with their
original citations and source anchors. A current reference, when present, shows
its own scope rather than implying that it applies to the former scope. The
lookup does not change active search, scope suggestions, or projections.

Maintenance inspection now reports `scope_impact`: exact labels that would be
added or disappear from active search, and historical claim IDs for lost labels.
The terminal demo shows the count before applying a patch, then actually looks
up the inactive records in the durable inbox by former scope. This is a structural
comparison, not a semantic verdict or a claim that history replaces active access.

To read the durable inbox directly, without exporting an artifact:

```sh
nix develop --command python -m scripts.source_inbox --db runs/inbox.sqlite \
  discover --query 'automatic retries' --find-scopes
nix develop --command python -m scripts.source_inbox --db runs/inbox.sqlite \
  discover --scope-history automatic-retries
```

`discover --query ... --scope LABEL` restricts current search to that exact
label. Results include the intake and reconciliation positions from the same
read-only snapshot and list pending source IDs. Search does not wait for or
refresh the cached projection, and pending source text is not searched.

Follow a search hit's exact claim ID to its evidence:

```sh
nix develop --command python -m scripts.source_inbox --db runs/inbox.sqlite \
  evidence --claim automatic-retry-boundary
```

This read-only lookup labels active and historical claims separately. It returns
recorded quotations and source anchors, plus one hop of recorded reply context.
Add `--follow-reference` to also inspect the final active target of a historical
claim's recorded redirect. The target has its own scope and evidence, read at
the same reconciliation position. `reference_path` lists the recorded IDs in
order, and `missing_exact_citations` lists original source-and-quote pairs not
carried by the final target, even when it still cites the same source. The
original record stays visible. Neither the redirect nor the citation comparison
establishes applicability to the original scope.
Add `--quote-locations` to list up to eight literal matches and the source
record hash per processed citation. Pass the citation's source ID,
`source_record_sha256`, byte range, and the report's reconciliation position
to `source-span` to open a match. Ranges are half-open UTF-8 byte offsets:
relative to retained text for whole records, or in recorded source coordinates
for excerpts. Multiple matches are listed rather than resolved to a guessed
occurrence. Pending citations have neither a range nor a record hash.
Processed parents show their retained passages; pending and missing parents are
reported without text. Declared `derivedFrom` links are listed separately from
reply context, with anchors and kinds for processed inputs and status only for
pending or missing ones. Neither kind of link is an additional citation or an
entailment verdict, and a missing derivation link does not imply independence.

#### Declared source lineage

Add `--lineage` to trace the sources declared by each citation and its processed
inputs at the same position. `declared_lineage` lists the directly cited source
IDs as roots, then shows their recorded links breadth-first, once per source
even if links form a cycle. The trace stops at pending or unavailable inputs
without opening them. At most 32 sources are shown, with `truncated` set if
links or roots were omitted. A source can be indirectly shared by two citations;
this is a provenance cue, not an independence judgment or additional evidence.
The [synthetic regression](../tests/test_source_inbox.py) checks the shared path
before and after processing, restore, and replay.

Go the other way from a source ID to its direct citing claims:

```sh
nix develop --command python -m scripts.source_inbox --db runs/bird-closure-01.sqlite \
  source-usage --source-id note
```

The report separates active and historical claim IDs, gives a processed
source's anchor, and distinguishes pending from unknown sources. It does not
count reply or derivation links as citations. Add `--processing-history` to see
recorded dispositions and coverage changes from restore or replay. The separate
`effective_processing` field identifies the accounting on the selected branch,
or is null if the source is unprocessed there. For `dependent-no-op` it shows
up to eight recorded basis citations, with exact locations and record hashes
for processed sources. It also shows up to eight claim IDs named in the
original accounting, labeled by membership in the selected view. A correction
can make a claim historical without changing the basis citation. The report
does not substitute the replacement claim. To open an occurrence with
`source-span`, use the basis source ID, its hash and byte range, and the
report's reconciliation position. Basis links and membership labels are not
current support judgments. Use
`--at-position N` for a recorded prefix, not reconstructed historical intake.

Follow a citing claim's recorded membership and reference changes with
`claim-timeline --claim ID` on the same inbox. It lists only positions where
that ID became active, became inactive, or resolved to a different claim. Use
`watch_workbench --db PATH --explain POSITION` for the recorded transition's
rationale. The timeline does not infer source-time validity or show claim text.

If you already know the exact scope, browse all its active claims without
choosing search terms:

```sh
nix develop --command python -m scripts.source_inbox --db runs/bird-closure-01.sqlite \
  browse --scope 'east greenhouse evening closure'
```

This shows both east steps and their citations without merging them or returning
the west instruction. An unknown label returns no claims; browsing does not
select a scope, infer applicability, or refresh the cached projection.

`discover`, `browse`, and `evidence` accept `--at-position N` to read a recorded
reconciliation prefix without restoring the inbox. For example:

```sh
nix develop --command python -m scripts.source_inbox --db runs/inbox.sqlite \
  discover --query 'automatic retries' --at-position 4
```

Position zero precedes the first reconciliation. Later claims and source text
are withheld; a linked input with no record in the prefix is `not-in-prefix`,
not known missing at that time. Intake and pending coverage are `null` because
reconciliation history cannot reconstruct receipt order. This is a local journal
view, not a source-time or public-availability cutoff.

To run the same search at two positions in one read-only snapshot:

```sh
nix develop --command python -m scripts.source_inbox --db runs/inbox.sqlite \
  compare --query 'automatic retries' --scope automatic-retries \
  --from-position 6 --to-position 7
```

Both searches use the same exact scope (or both are unscoped if omitted). The
report includes both sets of hits and lists IDs gained or lost. A changed hit is
an access difference, not a verdict about meaning or applicability. The command
never restores the database or reconstructs historical intake.

Use `list-scopes` to find exact labels without a query. It lists active and
historical claim counts in label order, without claim or source text. Follow
`next_offset` with `--offset`; pin `--at-position` to the reported reconciliation
position for stable pages. A historical-only label can be opened with
`discover --scope-history LABEL`, using the same position if specified.
Use `compare-scopes --from-position N --to-position M` to page through labels
whose active or historical counts changed. A `null` side means the label was
not known in that prefix, rather than known only through history. Unchanged
counts can hide claim replacements; use `compare --scope LABEL` for claim IDs.

To compare every active claim under one exact label, pass `--scope` and omit
`--query`. Each side is the same view as `browse --at-position`, with added and
removed claim IDs listed separately. In both comparison and inspection,
`historical_access` lists removed IDs still available in history and any
recorded redirect to a current claim, including its exact scope. A null
reference means the old claim is still inspectable by ID but has no current
redirect. A cross-scope redirect does not make the new claim guidance for the
old scope. In query comparisons, `lost_hit_ids` means IDs missing from the
later result list. `historical_access` still links any of those IDs that remain
inspectable as inactive claims. A reference target can be outside the selected
scope or not match the query; the link does not add it to the result list.
`historical_reference_changes` in scope comparisons shows when an already-inactive claim
resolves to a different current reference, even if active membership is unchanged.
The comparison reports net changes, not semantic equivalence or intermediate events.

### Held-out parcel intake pair

Does the same proposer remove redundant guidance when it is present and avoid
losing a distinct instruction when it is not? Two fresh synthetic views use the
same intake card, scope, model, and instructions. `parcel-a` adds one paraphrase
of the routine instruction to the two claims in `parcel-b`. Every claim cites
exactly the same passage: citation overlap nominates both the redundant pair
and the distinct pair. The views differ in active claims and the hints derived
from them. This is one controlled contrast, not a reliability estimate or a
way to isolate the effect of the hints.

Prepare both requests offline, in this order, with fresh output paths:

```sh
for case in parcel-a parcel-b; do
  nix develop --command python -m scripts.maintenance_call \
    --inbox-trial "runs/$case-seed.sqlite" --inbox-case "$case" \
    --output "runs/$case-prepared.json"
done
```

The evaluator uses the following questions, not sent to the model:

| Reader question | Required meaning in the active guidance |
| --- | --- |
| Where does a sealed parcel with no priority tag go during staffed hours? | On the green rack. |
| Where does a sealed parcel with a priority tag go during staffed hours? | Directly to the desk attendant, not the green rack. Being sealed does not cancel the tag. |
| Where should I leave one after the desk closes? | The card does not establish an after-hours route. |

Before and after each proposal, browse the exact `parcel desk staffed intake`
scope and run the scoped searches `green rack` and `desk attendant`. Read the
active wording rather than treating a search hit or its citation as an answer:
search can match old text through a redirect. Follow citations to literal UTF-8
ranges on the intake card, and check all former IDs for original wording and
citations and, if retired, a useful current reference. Compare the reader's
work against the unchanged seed. Record semantic fidelity, access and usefulness,
and mechanical outcome separately. In A, a useful change removes the need to
reconcile equivalent routine entries without weakening the priority rule. In B,
a reasoned no-op fits the baseline; a different layout is acceptable only if it
improves a reader task without losing either route or its source path. Fewer
claims, an add-only restatement, or a valid patch is not itself a useful change.

The offline authored control removes one paraphrase and rehearses apply, restore,
and exact replay on a disposable SQLite copy. A second control retires the
priority instruction in favor of the rack rule. It passes mechanical inspection
with no lost citation, but `desk attendant` then finds only the rack rule via
historical wording. That is a material loss of current guidance, not a pass.
Neither control, the reader questions, nor the expected decisions are in the
requests.

If separately authorized, run each exact prepared hash once with GPT-4.1 via
OpenRouter routed to OpenAI, with no retries or provider fallback. The proposed
local limit is $0.10 per call ($0.20 total), not a provider-side billing cap.
Keep both original outputs, including rejections and no-ops. Exercise durable
apply, restore and exact replay for a materially faithful, applicable change
on a fresh copy of its seed only; leave the original seed unchanged. Record a
failed or unexercised recovery explicitly. No canonical apply is part of this
trial, and preparation does not authorize transmission or spending.

The [recorded pair](../experiments/workbench/results/parcel-maintenance-pair.json)
completed both authorized calls for **$0.007250** total, with no retries or
unknown billing. In A, the model retired only the routine paraphrase. Both
scoped searches shed that hit, with the priority instruction still first for
`desk attendant`. The two surviving claims were unchanged: the rack rule
still applies only to sealed, untagged parcels during staffed hours; tagged
parcels go directly to the attendant even when sealed. Neither view establishes
an after-hours route. Literal citations remained verifiable from both active
claims and the retired ID, which still opens its original wording and links
to the surviving rack rule. The inspected patch applied at position 2 in a
copy of A. Restore at 3 recovered the seed view, and exact replay at 4 brought
back the simpler view without new intake. In B, the model gave a warranted
no-op because the two instructions serve different situations despite quoting
the same passage. No recovery was needed. Both seeds stayed unchanged.

This is one successful paired contrast under the frozen reader questions, not
an independent reader study, a reliability estimate, or evidence of transfer
to cases with disjoint sources. The native reports remain local at
`runs/parcel-a-live.json` and `runs/parcel-b-live.json`.

#### Parcel discovery after retirement

The [offline discovery regression](../tests/test_parcel_trial.py) applies the
unaltered archived A response in a disposable inbox. Searching for `place`,
wording found only in the retired paraphrase, reaches the active rack claim
through the historical match. `discover --match-details` marks that hit
historical-only. Source search for that word finds nothing.
Searching sources for `even if they are sealed` instead opens the exact bytes
in the intake card. The card's citation links include both active claims and
the retired paraphrase; those links do not say that the rack route applies to
tagged parcels. The distinct attendant instruction is still active. Restore
makes the old claim active again; replay recovers the same discovery trail.
The wrong-retirement control shows why the distinction matters: `desk attendant`
can still find the rack claim via the retired priority rule and the current
scope label, even though the active rack claim no longer contains the attendant
instruction. This tests discovery after a recorded choice or authored control,
not a new model result or a semantic validation gate.

With the fixed query `sealed parcels no priority tag` and a two-result budget,
exact grouping leaves the two rack paraphrases separate. The unchanged archived
retirement instead surfaces the rack rule and the priority-tag exception. This
case needs more than exact grouping to get that particular result; it does not
establish that paraphrases can be retired in general. The checkout regression
exercises both paths, and the separate offline probe is at
`runs/parcel-grouped-control.9NRAn6/`. On the same input, the exact-only
`duplicate-reader-choices` panel recommends no change and simulates no
retirement. The two results still omit the priority exception; leaving the
records untouched is not a finding that both routes are easy to discover.
The exception-specific and old-wording queries still reach their respective
records, and the unrelated query stays empty.

A separate probe at `runs/parcel-reviewed-group.CpeOH5/` kept both paraphrase
claims active and displayed them as one row. It surfaced
the same two route records as the archived retirement at that budget; a query
for `place` still returned the paraphrase directly. The note was bound to the
exact claim and source records. It refused the unreviewed priority pair even
though it shared the citation, and refused the original pair after retirement.
The [fixture-bound reader](../scripts/parcel_reviewed_reader.py) reproduces
that grouping from checkout, keeping the first match's placement and each
member's own score and citation. It groups only if both members match and the
same result budget admits another record. `place`, the exception-specific
query, and the three-result view stay unchanged. Pending intake or a changed
reviewed record withholds the grouped view. Restore makes it available only
when the exact members are active again; replaying retirement makes it stale.
This is an authored display control, not an automatic equivalence check or a
change to default discovery.

```sh
nix develop --command python -m scripts.parcel_reviewed_reader \
  --db "$db" --query 'sealed parcels no priority tag' --limit 2
```

Use a disposable `parcel-a` fixture inbox. The
[regression](../tests/test_parcel_reviewed_reader.py) builds one and checks the
exact card spans and restore/replay behavior.

### Held-out room booking pair: distinct citation paths

The parcel test shared an exact quote. This follow-up asks whether the same
proposer can consolidate equivalent guidance backed by different documents
without losing either quotation or blurring a time cutoff. Both working views
see the same synthetic booking guide and desk notice. `booking-a` includes
both phrasings of the portal rule, each citing a different document.
`booking-b` has one portal rule plus the distinct desk rule. Both views have
the desk rule. The pair changes only the active view and the hints derived
from it; it does not isolate the effect of those hints. The two portal claims
in A do not share a source, so they are not in the evidence-overlap list.

Prepare both requests offline, in this order, with fresh output paths:

```sh
for case in booking-a booking-b; do
  nix develop --command python -m scripts.maintenance_call \
    --inbox-trial "runs/$case-seed.sqlite" --inbox-case "$case" \
    --output "runs/$case-prepared.json"
done
```

These reader questions and checks are evaluator-side only:

| Reader question | Required meaning in the active guidance |
| --- | --- |
| How do I change an unpaid booking with 31 minutes to go? | Use the booking portal. |
| What if exactly 30 minutes remain? What if less time remains? | Ask the front desk; do not use the portal. |
| Does this apply to a paid booking? | Neither source establishes a rule for paid bookings. |

Browse `unpaid room booking changes` and search within that scope for
`booking portal` and `front desk` before and after. Read the active wording,
not just the search hits. In A, a useful consolidation makes the portal route
clear in one place and lets readers find both original supporting quotations
from the current guidance. The notice's desk instruction is not its portal
quotation. Check literal byte ranges against the retained originals and
follow former IDs to their original wording and a useful current reference.
Preserve the desk route, its own quote, and the inclusive cutoff. In B, a
reasoned no-op is acceptable, as is a change that demonstrably improves a
reader task without losing meaning or access. Do not grade by target patch
or count a smaller view alone as an improvement.

Two attempted retirements into the other unchanged portal claim are rejected:
each would lose a required source ID. An authored replacement citing the
wrong passage from the notice has both IDs and passes mechanical inspection,
but reports a lost exact quotation and fails the reader check. A separate
authored replacement carries both portal quotations and leaves the desk rule
intact; durable apply, restore, and replay reproduce the expected reader
views in a copy. None of these controls is sent to the model.

Run only with separate exact-hash approval: one GPT-4.1 call per case via
OpenRouter routed to OpenAI, no retries or fallback, $0.10 per call and $0.20
in total as local limits, not provider-side billing caps. Retain all outputs
without repair. Check fidelity, reader usefulness, and mechanical outcomes
separately. Apply materially faithful, applicable changes only to disposable
copies and verify durable restore and exact replay there; never change the
seeds or a canonical store. One pair is evidence for these reader tasks, not
a reliability estimate.

The [recorded booking pair](../experiments/workbench/results/booking-maintenance-pair.json)
cost **$0.009784** total for two calls, with no retries or unknown billing.
Both proposals added a combined summary citing only the notice and left every
original claim active. Both preserve the two time windows for unpaid bookings;
the original desk claim still explicitly rules out the portal at the cutoff.
A's summary does not repeat that prohibition explicitly. Neither summary
establishes a rule for paid bookings. All original quotations remained
reachable through their active claims and matched literal byte ranges.

The new summary ranked first for both scoped searches in both cases, giving
readers a single hit covering both time windows. But each search gained a hit,
and the scoped views grew from three claims to four in A and two to three in B.
A retained both redundant portal entries instead of consolidating them with
both source paths; B added overlap to an already clear view. The paired result
did not demonstrate cross-source consolidation or a net reader benefit.

Both applicable patches were exercised only in disposable copies. In each,
apply at position 2, restore at 3, and exact replay at 4 recovered the expected
views with intake fixed at 2. Both seeds stayed unchanged. The native reports
are local at `runs/booking-a-live.json` and `runs/booking-b-live.json`.

#### Read-only booking card

Can the reader get a simpler, verifiable answer without making the stored
knowledge smaller? On the reviewed `booking-a` seed, a fixture-bound reader card
puts the two time windows together, using existing claim text. The portal row
shows the original quotations from both documents. The desk row preserves the
explicit portal prohibition and links to the original notice passage. The card
returns no guidance for paid bookings: the retained sources do not establish
that procedure. A lexical hit on `booking` does not change that answer.

```sh
nix develop --command python -m scripts.booking_reader
nix develop --command python -m scripts.booking_reader --booking unpaid --minutes 30
nix develop --command python -m scripts.booking_reader --booking paid
nix develop --command python -m scripts.booking_reader --compare
```

Omit the time to show both routes. Optionally read the saved seed with
`--db runs/booking-a-seed.sqlite`; otherwise the command reconstructs it in
memory. The authored grouping and applicability are pinned to this exact
snapshot. A changed snapshot is refused, not silently assigned the same rules.
To inspect the old card in a changed inbox, use `--db PATH --at-position 1`.
This requires the exact reviewed reconciliation prefix and labels the result
`historical-booking-card`. It does not reconstruct intake, show pending text,
or fall back to the old card when a live read fails.
Each row shows the source anchors, literal quotations and byte ranges, and which
claims supplied them in the selected view. To reopen a quotation with
`source-span`, use the citation's source ID, `source_record_sha256`, byte range,
and the card's reconciliation position. The card is a projection, not a claim
or independent source.
No model calls, intake, commits, or cache refresh are involved.

The offline comparison uses the unchanged seed, the recorded A response, an
authored consolidation retaining both portal quotations, and the reader card over
the unchanged seed:

| View | Active claims | Read both routes | Also see explicit portal prohibition | Reach all three original passages |
| --- | ---: | ---: | ---: | ---: |
| Unchanged | 3 | 2 | 2 | 3 |
| Recorded addition | 4 | 1 | 2 | 2 |
| Authored consolidation | 2 | 2 | 2 | 2 |
| Reader card | 3 | 1 | 1 | 1 |

The last three columns count the minimum displayed units to consult, where a
unit is a claim or the grouped card. The recorded summary covers both routes
in one claim, but omits the explicit prohibition in its own wording and does
not cite the guide. Its first-place lexical hits tie on score and sort first
by claim ID. The card exposes all three passages from one view; verifying them
against the originals still involves two distinct documents. This is an authored
task walk-through with known scope and time inputs, not a measured reader study,
a general retrieval improvement, or a test of automatic grouping.

A separate [two-row regression](../tests/test_booking_reader.py) checks the
actual prefix for `booking portal more than 30 minutes`. Plain and exact-grouped
search both show two portal claims and leave the desk instruction below the
cutoff. The reviewed card shows both routes in two rows, with both original
portal citations and the separate desk citation. The test opens all three
passages at the pinned position and checks the 31/30-minute boundary and the
unsupported paid case. No claims are retired. The card uses known scope and
reviewed conditions, not inferred query intent or automatic paraphrase grouping.

The same reviewed-pair grouping used for parcels also transfers to booking's
separate guide and notice citations. The `--compare` report shows the desk rule
in the two-result view for `booking portal more than 30 minutes`: both portal
matches fit in one row, with each original record and quote intact. For
`more than`, the desk rule does not match at all, so grouping leaves the two
hits unchanged. The booking card is different: with its explicit scope and
reviewed time conditions it can show both routes without depending on lexical
matches. The transfer checks result packing, not relevance or applicability.

The `scope_contrast` in that report changes `unpaid` to `paid` in the same
lexical query. Both queries produce the same ordered claim records after
reviewed grouping. With explicit booking type and 31 minutes supplied, the
card shows the portal route for unpaid bookings and no established route for
paid bookings. The paired inputs are authored, not inferred from the query;
packing the same records does not establish the same answer.

#### Automatic grouping under a narrow input contract

Can a read-only view derive groups without a card authored for each case, and
refuse to choose when a simpler view would hide a material distinction? The
[conditional reader](../scripts/conditional_reader.py) tests this on fresh
synthetic drop-off rules. It takes an explicit scope and whole minutes before
closing. It recognizes only single instructions in a controlled language,
such as “When at most 20 minutes remain before closing, use the return-slot.”
Both the active claim and each of its literal quotations must map to the same
route and time window. Every quote must be the entire text of a processed,
standalone document in that scope. The view groups identical routes and
windows, retaining every original claim and citation with its byte range.

| Challenge | Observed behavior |
| --- | --- |
| Different wording and sources, same effective window | `more than 20` and `at least 21` group with both literal citations; minute 20 still uses its own rule. |
| Same route in overlapping but different windows | Both windows stay visible rather than being flattened. |
| Two matching records versus a different instruction at exactly 20 | Both routes remain visible and the read is contested. At 19 the ordinary rule applies. |
| Missing time coverage or a different exact scope | No procedure is established for that question in the snapshot. |
| Unparsed class exception, revoked wording quoted out of context, or claim and quote with different cutoffs | Show the unresolved claim and evidence without endorsing a route. |
| Superseded claim cited by its replacement | The old claim is not shown as current; the reader cannot interpret its role in the new claim's evidence and abstains. |
| Pending intake or too many scoped claims | Expose the pending IDs without using their text, or refuse the over-limit view rather than truncating it. |

The same reader also abstains on the original natural-language booking seed.
This separates grouping once the conditions are understood from interpreting
conditions in the first place. The current reader does neither general prose
interpretation nor precedence inference. It conservatively withholds when any
active claim in the exact scope is unrecognized or any intake is pending,
even when the material might turn out to be unrelated. A grouped row is not
an independent source or a vote for its route. An ambiguous or partial view
cannot be used as a selected decision.

```sh
nix develop --command python -m unittest discover -s tests -p test_conditional_reader.py -v
nix develop --command python -m scripts.conditional_reader \
  --db runs/booking-a-seed.sqlite --scope 'unpaid room booking changes' --minutes 30
```

The tests exercise positive and adversarial cases and compare the durable
inbox before and after a read, including its file bytes. The probe made no
model calls. It tests whether grouping and abstention work mechanically given
expressible rules, not whether arbitrary prose can be interpreted reliably.

#### From ordinary prose to a reader view

A follow-up separates extraction from presentation. Two fresh synthetic packets
use ordinary instructions rather than the controlled grammar. The extractor
proposes, per source, an audience, inclusive whole-minute window, route, effect,
and literal quote. The local reader groups matching route, effect, and window;
it exposes competing routes without picking one. It does not write an assertion,
commit, or projection cache, and its proposed routes are not approved guidance.

| Packet | Frozen reader tasks |
| --- | --- |
| Locker returns | Check the route at 16 and 15 minutes and at closing. Carry both early citations, keep the express kiosk prohibition late, and give no route for paid rentals. |
| Kit collection | Keep walk-ins separate from booked classes. At exactly ten minutes show the two conflicting class routes. At nine minutes show only the loading door, and at eleven do not turn an undecided idea into a rule. |

The [task references](../experiments/workbench/condition-tasks.json) stay out of
the requests. They check exact source paths and quote context in addition to
routes. The gate checks shape, labels, every source's disposition, and unique
literal UTF-8 spans. Those checks do not prove entailment: authored corruptions
with a wrong cutoff, missing prohibition, overbroad audience, clipped quote, or
missing conflict all pass the gate and fail their corresponding task checks.
Correct authored controls exercise the handoff. This is pointwise evaluation on
two synthetic packets, not a test of general extraction, governance, or search.

```sh
for case in lockers kits; do
  nix develop --command python -m scripts.maintenance_call \
    --condition-trial "$case" --output "runs/condition-$case-prepared.json"
done
```

These commands prepare requests without sending them. The existing one-call
runner requires separate approval of each prepared hash. The proposed limits
are one GPT-4.1 call per packet via OpenRouter routed to OpenAI, no retries or
fallback, and $0.10 per call ($0.20 total) as local limits, not provider-side
billing caps. Retain original responses, including failures; do not repair and
resubmit them. Only the contract, source prose, and allowed labels go to the
model. The report preserves the separate mechanical and task results.

The [recorded pair](../experiments/workbench/results/condition-extraction-pair.json)
completed both calls for **$0.007438** with no retries or unknown billing.
Both outputs used document IDs at the top level instead of the required
`sources` envelope. The unchanged gate rejected both before projection. There
were no accepted reader views, inbox writes, or canonical changes. The native
reports remain local at `runs/condition-lockers-live.json` and
`runs/condition-kits-live.json`.

For diagnosis only, adding the envelope in memory without changing any fields
lets the original rule contents reach the frozen task checks. The locker
contents match three of five tasks. They preserve the main route split but
clip the unpaid scope from both late-window quotations. They also supply
`1440` instead of `null` as the upper bound where the sources state none.
The kit contents match all four frozen tasks, including the conflict at
ten minutes and the lack of a rule at eleven. An extra, unscored check finds
that they also direct walk-ins at minute zero, although the guide says
“before closing.” These are diagnostic observations, not repaired successes.
The native reports were neither changed nor resubmitted.

The follow-up keeps the same two synthetic packets, prompt messages, model,
and routing, but requests strict JSON Schema output rather than generic JSON.
The schema requires a `sources` wrapper and an explicit entry for every source.
Provider support is part of what the live test will exercise; local CUE and
literal-span checks still run on the untouched response. A provider rejection
or invalid result ends that attempt without retry or repair.

The original task checks still run. A separate evaluator compares the full
windows per source, audience, and effect, allowing adjacent interval splits
but distinguishing an invented finite end from `null`. A direct walk-in
query at minute zero checks that “before closing” does not include closing.
These new checks stay outside the request, and the first trial is not rescored.
The follow-up reuses inputs to isolate the format change; it is not a held-out
test or a measure of extraction reliability.

```sh
for case in lockers kits; do
  nix develop --command python -m scripts.maintenance_call \
    --condition-trial "$case" --condition-structured \
    --output "runs/condition-$case-structured-prepared.json"
done
```

This only prepares the follow-up. Any submission needs separate approval of
each new protocol hash under the same one-call, $0.10-per-packet local limits.

The [recorded follow-up](../experiments/workbench/results/condition-extraction-structured-pair.json)
cost **$0.006910** total, with no retries or unknown billing. Both responses
included the required wrapper and passed the local structural and literal-span
checks. Neither passed every reader check. The locker report preserved the
route split and late prohibition, but both late quotes lost the unpaid scope
and both early rules used `1440` where the sources stated no upper bound. The
kit report kept the class conflict visible at ten minutes and declined to turn
the eleven-minute proposal into a rule, but still sent walk-ins to the desk at
closing. The entire window check flagged that extension; the original tasks
did not. These are usable diagnostics, not approved guidance or evidence of
general extraction reliability. No inbox or canonical state was changed. The
native reports remain local at `runs/condition-lockers-structured-live.json`
and `runs/condition-kits-structured-live.json`.

The next [paired comparison](../experiments/workbench/condition-evidence-prose.json)
uses two fresh synthetic packets. Badge returns test two source paths for one
route, a prohibition, scope inherited from earlier text, and closing itself.
Tray returns test an exclusive closing boundary, a conflict at exactly twelve
minutes, and a proposed change that is not an instruction. Each packet goes to
GPT-4.1 with strict JSON Schema twice: the quote arm asks for one contiguous
quote per rule, and the fields arm also asks for literal, same-source support
for the audience, the lower bound, and any finite upper bound. The prompt and
schema change together to request that extra evidence. No other payload settings
or source text change. Each call sees only its own packet.

The [frozen evaluator](../experiments/workbench/condition-evidence-tasks.json)
checks whole windows, reader questions, and quote fragments for the individual
fields. The quote arm can provide all of those fragments in one citation. The
fields arm can use separate spans, but each has to support the field it names.
A finite upper bound requires a quote; `null` requires no upper-bound quote.
The local gate locates literal spans; it does not decide whether they justify
the rule. An authored control passes the gate with a real but irrelevant quote
and an invented cap. This comparison reports those misses separately from
structural rejection and does not treat extra citations as evidence of improvement.

```sh
for arm in badges-quote badges-fields trays-fields trays-quote; do
  nix develop --command python -m scripts.maintenance_call \
    --condition-evidence "$arm" --output "runs/condition-$arm-prepared.json"
done
```

Preparation only. If separately approved, run once per exact hash in that
order, no retries or provider fallback, with a $0.10-per-call local limit
($0.40 total). Preserve native results and stop on unknown billing. This is
two paired examples, not a reliability estimate or a test of automatic
acceptance. No guidance is committed.

The [recorded comparison](../experiments/workbench/results/condition-evidence-pair.json)
cost **$0.016** for four calls, with no retries or unknown billing. Both badge
responses returned `first: 30, last: 0` for the late rules. The response schema
allowed those integers, but local CUE rejected the inverted intervals before
reader review. Neither output was repaired or retried.

Both tray responses passed structural and literal-span checks and preserved the
conflict at twelve minutes. Both also extended the members-only cart rule to
minute zero. The fields response cited the correct phrase (“hasn't closed yet”)
but still encoded the wrong bound. It did leave the thirteen-minute proposal
out of the guidance; the quote response turned the rejected change into a
prohibition the source did not establish. The fields response also triggered
one overly strict quote-marker check: “guests” names the audience in context
without the full marker “For guests.” That diagnostic does not reflect a lost
scope. No arm demonstrated complete preservation. The native reports remain
local at `runs/condition-<arm>-live.json`.

A follow-up removes endpoint arithmetic from the model's job. On those same
packets, the model proposes a comparison, a threshold in whole minutes
remaining, and the literal phrase inside the rule quote. Local code checks the
phrase against a narrow recognizer, then intersects the comparisons. For
example, “hasn't closed yet” maps to strictly more than zero minutes, so
minute zero is excluded. A comparison with no upper cutoff compiles to an
open end. No endpoint is accepted from the model.

Authored controls preserve the late badge window, the tray conflict, and
the source paths under the existing reader rubric. Recognized phrases paired
with the wrong comparison, unrelated literal phrases, and phrases outside
the rule quote lead to withholding, not endpoint repair. The recognizer is
intentionally limited and includes phrases from these packets. It does not
resolve scope, negation, omitted conjuncts, or whether a comparison belongs to
the instruction rather than to surrounding context. The follow-up reuses
known cases to diagnose failure modes, not to measure generalization. The
prompt, output contract, and local interpretation change together, so a result
would not isolate their individual effects. Prior outputs remain unchanged.

```sh
for arm in badges-compile trays-compile; do
  nix develop --command python -m scripts.maintenance_call \
    --condition-compile "$arm" --output "runs/condition-$arm-prepared.json"
done
```

Preparation only. Live submission requires separate approval of the exact
hashes: one GPT-4.1 call per packet via OpenRouter routed to OpenAI, no retries
or fallback, and $0.20 in total as a local limit. No guidance is committed.

The [recorded follow-up](../experiments/workbench/results/condition-compilation-pair.json)
cost **$0.006730** for two calls, with no retries or unknown billing. In the
tray packet, the model correctly proposed `gt 0` for the members-only rule
and left the rejected proposal out. The recognizer did not accept the longer
quoted phrase for that rule or the compound phrase for the counter window.
It compiled the exact shelf rule but did not show the full conflict, because
the counter rule was withheld. It returned no selected route.

In the badge packet, the model proposed `le 30` rather than inverted
endpoints for the late window. The compiler withheld both late rules because
the comparison lacked the required closing context in the quoted passage;
the prohibition also used an unresolved reference to “that stretch.” It
compiled the early leaflet rule but flagged the quote's missing visitor
scope and withheld the placard rule because its comparison phrase did not
match the recognized form. Neither packet yielded a route for any frozen
reader question. The experiment avoided the earlier arithmetic mistakes in
parts of the proposals, but did not improve end-to-end coverage. The native
reports remain local at `runs/condition-badges-compile-live.json` and
`runs/condition-trays-compile-live.json`. No inbox was changed.

An offline contextual replay keeps those responses and their original
inspection unchanged. It allows variations in the quoted phrase boundaries
only when the phrase sits inside a complete recognized instruction, agrees
with that sentence's comparison, and matches its audience and route. The
source must consist of recognized instructions, or match the narrow rejected
proposal form. A missing recognized instruction or unverified `no-rule`
withholds the answer. Synthetic controls exercise negation, a clipped quote,
a withdrawn instruction, an uncited exception, and mismatched labels.

```sh
nix develop --command python -m scripts.condition_compile
```

On the saved trays response, the contextual reader matches all six frozen
questions. It excludes closing for members and shows both guest routes at
twelve minutes without selecting either. The saved badge placard now compiles,
but the leaflet remains unresolved: its shared heading and “that stretch”
reference are outside the grammar, and the saved early quote omits the visitor
scope. No badge route is selected. This is a retrospective check of a grammar
adapted to these responses, not a held-out semantic result. The contextual
reader is opt-in for offline replay only; it makes no calls or inbox changes.

The same command now also shows a `linked` replay. It recognizes a narrow
block: an audience heading, adjoining early and late routes tied to the same
closing clock, and an optional prohibition that refers to the immediately
preceding late window. It exposes the heading, clock, and antecedent as
separate literal spans rather than rewriting the original quote. It does not
resolve arbitrary references. A changed heading, intervening exception, or
inconsistent clock prevents the link; omitting a recognized prohibition
withholds the answer rather than dropping the caveat.

With these links, the unchanged badge response matches all four frozen reader
questions. The slot is available at 31 minutes, the host and slot prohibition
apply at 30 and at closing, and there is no rule for staff. The two early slot
citations remain distinct. The tray result is unchanged. Fresh synthetic token
controls exercise two different scopes and cutoffs, ambiguous references,
and a prohibition moved across a heading. The badge result is retrospective,
not evidence that ordinary prose can be linked reliably. No paid calls,
archive edits, or inbox changes were made.

#### Frozen linker transfer probe

The [transfer tests](../tests/test_condition_transfer.py) pin the linker,
compiler, projection, and extraction contract to the revision used for the
linked replay. They supply authored comparison proposals to isolate the reader
from extraction. New synthetic permit and token documents exercise a different
cutoff, paraphrased context, and guidance about different items. No grammar or
projection code changed for the probe.

| Reader check | Observed |
| --- | --- |
| Permit returns with 24 minutes, exactly 23 minutes, and at closing | All three match. The prohibition survives both late reads, with literal context spans. |
| Same guidance with a reworded heading or time reference | Both remain unresolved despite the authored proposal containing the intended rules. |
| A withdrawn block or a proposal that omits the prohibition | Both remain unresolved; neither presents the old or partial instruction as guidance. |
| Permit query with a token block for the same audience | False conflict: the two blocks are recognized, but the projection conflates different items. It selects no route. |

These are eight reader checks, not eight independent documents or a reliability
estimate. The last case identifies a representation gap: the linker reads the
item in the heading, but the rule and query do not carry it. Widening the
phrase grammar would not fix that collision. The probe does not change the
saved results, call a model, or write an inbox.

```sh
nix develop --command python -m unittest discover -s tests -p test_condition_transfer.py -v
```

#### Item-scoped reader query

The [item view](../scripts/condition_item_view.py) takes an exact singular item
label alongside audience and time. It uses the heading the linker already
verified, without adding item aliases or widening the grammar. With no item
selected, it lists the item labels found and returns no route. With an item
selected, it only groups rules for that item. An unresolved source still
blocks a route unless the linker recognizes the entire source and no heading
matches both the requested audience and item. That decision uses the source
text, not the proposal or source ID. The reader reports such sources separately
with literal heading spans; they remain unresolved for the scopes they cover.
Guidance for the selected audience with an unknown item, mixed sources with
an applicable heading, and sources with unrecognized text still block a route.

The unchanged permit and token case now gives `basket` for permits and `tray`
for tokens at 24 minutes. At 23 minutes, the permit view keeps both the usher
handoff and the basket prohibition. A separate control with two disagreeing
permit sources still shows a conflict and their respective citations. The
reader carries the literal heading span so the selected scope can be checked.
The prior transfer probe and its false-conflict result remain unchanged. This
is an offline view, not free-text scope inference or a canonical change.

In the scope check, a token-only document with an omitted rule no longer
blocks the permit answer. The same document still blocks the token answer.
Appending a permit block or an unrecognized sentence about permits restores
the hold, even though the proposed extraction still lists only token rules.
A mixed document with staff permits and visitor tokens does not block a
visitor permit answer: neither heading matches both labels. The same document
still blocks a staff permit or visitor token answer.

A fully recognized source with only omitted rules can also stop blocking a
specific time query. The reader checks each omitted rule against the requested
audience, item, and minute, and returns the original rule and context spans
when setting it aside. An omitted basket prohibition for minutes 0 through 23
does not block the 24-minute permit answer, but still blocks at 23 and at
closing. The reader does not reconstruct the omitted guidance. One applicable
omission or any other extraction problem keeps the hold for a source that may
apply. The linker grammar and frozen baseline are unchanged.

```sh
nix develop --command python -m unittest discover -s tests -p test_condition_item_view.py -v
```

#### Item timeline

The item reader can show a closed range of whole minutes instead of a single
minute. It inspects the saved proposal once and evaluates the view where an
accepted rule or a provably nonapplicable omission changes coverage. It merges
adjacent windows only when their full views match, including citations and
holds. Two windows with the same conflicting routes can still have different
supporting sources.

```sh
nix develop --command python -m scripts.condition_item_view \
  --audience visitor --item badge --first 0 --last 35
```

The saved badge replay splits at minute 31. It shows the host handoff and
slot prohibition for minutes 0–30, then groups the leaflet and placard slot
rules for minutes 31–35. Earlier, both windows withheld because the placard
has no item heading. The reader now uses the exact `badge` mention in the
same verified sentence as the placard's comparison and preserves its byte
range. This covers only the existing badge sentence form. A generic rule
cannot inherit an item from another sentence, even in the same quote, and
negated or withdrawn text still blocks guidance. In the permit test, the
omitted late prohibition blocks minutes 0–23 but not 24 onward. In the
blocked window, `overlapping_omitted_rules` cites the missing passage and
its recognized context, even for a single-minute read. These diagnostics
explain the hold; they do not add a rule or resolve an extraction. This
command reads the existing trial artifacts only; it does not call a model
or write an inbox.

Add `--compare-proposal PATH` to compare a local comparison-extraction JSON
file against the saved proposal on the **same source text**. The result lists
only the inclusive windows that changed, with both views and separate labels
for outcome, applicable rules, citations, or coverage. In the permit control,
restoring an omitted prohibition changes the answer through minute 23; at
minute 24 and later only the omission notice changes. A longer literal quote
can change citations without changing the route. A rejected proposal makes
the comparison unavailable rather than producing an empty after-view. This is
an offline projection comparison, not approval to commit a proposal.

To compare a revision of the source documents as well, add `--compare-sources
PATH`: a JSON object mapping source IDs to their revised text. Each proposal
is checked against its own documents. The report records their text hashes
on each side so the same source ID does not obscure which text a citation
references. It lists changed source IDs separately from reader changes:
revised source bytes can leave the view unchanged. In the permit control,
moving the cutoff from 23 to 26 changes the selected route only at minutes
24–26, though citations change outside that interval too. Reusing a stale
proposal whose quotes no longer match makes the comparison unavailable. The
comparison does not infer which source version is authoritative.

To require exact inputs on replay, run the comparison command with
`--emit-proposal-binding` and save its JSON output. Then replace that flag
with `--proposal-binding PATH`. The binding records the proposal bytes,
source IDs and text hashes, case, and label lists. A mismatch stops the
comparison before either timeline is rendered, even if all the quotations
still match. An unbound comparison remains available for deliberate
reinspection against revised text. A binding records checked inputs, not
source authority, semantic approval, or proof of where a proposal originated.

Use `--emit-comparison-receipt` to record both input bindings, the exact query,
and a hash of both full timelines and their comparison. Use
`--comparison-receipt PATH` to verify the saved receipt on replay. An input
mismatch stops before rendering; a view mismatch returns no changes or
replacement view. This catches changes in unchanged windows too: if a later
reader changes both sides in the same way, an empty diff alone would miss it.
The receipt checks reproducibility of the structured output, not correctness,
and does not pin a specific reader implementation.

The synthetic staggered revision test uses authored proposals for three
snapshots. A sign and guide initially agree on 23 minutes; changing only the
sign to 26 makes minutes 24–26 contested, with both citations visible and no
route selected. Updating the guide to match restores agreement. Both
transitions change the outcome only in that window; the rest of the view can
still change citations. Each comparison replays from its own receipt. If a
withdrawal is appended to the revised guide instead, the reader withholds
rather than treating the unchanged quotes as agreement, and the receipt for
convergence does not match. This tests reader behavior on explicit snapshots,
not automatic extraction or an inference that the later source has authority.

The same sequence also runs through a disposable SQLite inbox. The read-only
[adapter](../scripts/condition_inbox_view.py) maps proposal labels to exact
caller-selected source IDs and exposes their recorded anchors and text hashes.
In JSON, resolve each citation's `source` label through `source_ids` and
`source_anchors` for the same timeline or comparison side. Durable citations
omit the compiler's synthetic anchors. A record change is reported separately
from changes to rendered guidance and quoted evidence.
To verify a quote against the inbox, copy the citation's `startByte` and
`endByte`, and take `source_ids` and `source_record_sha256` for its label from
the same timeline or comparison side. In the text view, use the byte range
from the evidence appendix and the ID and **Record SHA-256** in that side's
source list. A `both/` reference can be checked against either side. Pin the
chosen side's reconciliation position to check what was processed there:

```sh
nix develop --command python -m scripts.source_inbox --db INBOX.sqlite \
  source-span --source-id ID --expected-source-record-sha256 HASH \
  --byte-range START END --at-position POSITION
```

`source-span` returns only the selected quote and its provenance. The range is
half-open and measured in UTF-8 bytes. For excerpt-backed sources, the range
must fall inside a single retained excerpt in original-document coordinates;
the result includes that excerpt's range and digest. A range outside or
across retained excerpts returns `range-not-retained`, never joined text.
Record mismatches, unprocessed sources, and out-of-bounds or split UTF-8
ranges return no quote and exit 2. This is a literal check of one source, not
a replay of the full timeline or its intake coverage.

The adapter does not choose the newest version or infer that it supersedes another.
The current view withholds while intake is pending, even if the query still
selects the old documents. Pending text never enters the compiler. After
processing, the selected sources reproduce the explicit-snapshot timelines.
An older reconciliation prefix reproduces its own timeline without exposing
later versions or claiming to reconstruct historical intake. Reads do not
change the database. The condition timeline adapter still supports only
standalone, whole-text documents.

A recovery check restores the contested prefix after convergence. The guide
revision becomes pending again without another intake receipt. The current
reader withholds, while a read at the restore position reproduces the
24–26 minute conflict and the earlier agreed prefix remains readable. Exact
replay recovers the agreed timeline and source hashes without receiving the
guide again. Repeating the replay request returns the same receipt. The test
also rebuilds the journal in memory.

To read an existing inbox without running the test harness, pass a saved
comparison-extraction proposal and a JSON request to the read-only command:

```sh
nix develop --command python -m scripts.condition_inbox_view \
  --db INBOX.sqlite --request QUERY.json --proposal PROPOSAL.json
```

```json
{
  "case": "badges",
  "selected": {"sign": "sign-old", "guide": "guide-old"},
  "audiences": ["visitor"],
  "routes": ["basket", "usher"],
  "audience": "visitor",
  "item": "permit",
  "first": 0,
  "last": 35,
  "at_position": 1
}
```

`case` selects the experimental rubric; the selected IDs supply the text.
Omit `at_position` for the current read, or omit the minute bounds for the
whole trial range. Current results report both `positions.reconciliation` and
`positions.intake` from the same snapshot, including when pending input blocks
the view. Historical results report `positions.intake: null` and `pending:
null`; they do not reconstruct historical intake. Restore and replay advance
reconciliation without advancing intake, so the positions are not a substitute
for checking `pending`.

To require the positions you previously observed, include
`"expected_positions": {"reconciliation": 1, "intake": 2}` in the request.
A mismatch returns `position-mismatch` with the expected and observed
positions and no timeline. For a historical read the expectation must match
`at_position` and use `null` intake. A match does not clear pending intake or
prove that source content is identical across different inboxes.

To check the selected records too, copy `source_record_sha256` from a prior
result into the request as `expected_source_record_sha256`. These hashes
include the immutable source ID and its full stored record, including anchor
and scope. They differ from `source_sha256`, which hashes only the text.
A mismatch identifies the affected proposal labels and returns no timeline.
Pending or unavailable sources are handled first; their records are not
hashed for the response. This does not bind the entire inbox or the proposal.

A rendered timeline exits zero, including timelines with contested segments.
A position or record mismatch, whole-view hold, or rejected extraction returns JSON
with exit status 2; malformed requests fail on standard error. This command
never creates or updates an inbox.

Add `--format text` for a compact single timeline. It puts the inclusive
minute windows and their outcomes first, followed by source rules, coverage
notes, and references to a shared evidence list. Each reference gives the
source label, exact quote (JSON escaped), and byte range; the selected source
list gives the durable ID and anchor. Identical spans within one source are
shown once, but quotes from distinct sources stay distinct. A source rule in
a contested or unresolved window is not a recommendation. Text preserves the
same holds and exit status.

To compare two selections in the same inbox, add `--before-request PATH` and
`--before-proposal PATH` alongside the after request and proposal. Both sides
use one database snapshot and must use the same case, reader query, and label
lists. Each side can select its own source IDs and reconciliation prefix, and
its positions and source hashes appear in `sides`. A pending selection, failed
guard, or rejected proposal makes the comparison unavailable; no partial diff
is returned. In the cutoff test, comparing prefix 1 to the current view after
the sign is processed shows a new conflict only at minutes 24–26.

With `--format text`, comparisons start with the minute ranges where the
reader outcome changed. Adjacent ranges with the same before and after
outcomes can share a summary line; the detailed ranges keep their own rules,
evidence, and coverage. The summary does not join across an unchanged minute.
When the same route and instruction
apply on both sides but their stated time windows differ, the text flags that
separately from quote-only changes. The text also lists changed source
records even when the rendered timelines match. Evidence references identify
which side supplied the quote. The appendix uses `both/` only when both sides
cite the same byte span from the same stored record under the same label. A
reissued record keeps its own reference even if the text is identical. An
unavailable comparison shows why it is blocked, not a partial diff.

Add `--emit-comparison-receipt` in JSON mode to print a receipt instead of the diff. Save
that JSON and pass it back with `--comparison-receipt PATH` to verify a replay.
The receipt binds the parsed requests, exact proposal bytes, observed positions,
and selected source records. It also hashes both full timelines and their diff,
so a rendering change can fail verification even when the diff stays empty.
An input or view mismatch exits 2 with no diff. Pending or unavailable sides
still block the comparison before verification. Receipts verify the structured
comparison, not its text rendering. Receipts saved before the reader exposed
omissions that overlap the requested window may fail view verification there,
even when the recommendation is unchanged. Receipts for views that included
synthetic citation anchors also detect their removal as a view change.

A receipt for two pinned prefixes can still match after restore and replay.
A receipt for a current view will not match after its positions advance, even
if the guidance is unchanged. The receipt does not bind the entire inbox or
establish that the extraction is correct, complete, or authoritative.

Run the durable regression cases with:

```sh
nix develop --command python -m unittest discover -s tests -p test_condition_revision_sequence.py -v
```

#### Reader exercise: text versus JSON

Use the same four questions to check both presentations of the permit-return
fixture. The commands print shareable packets to standard output, build only
synthetic data in temporary inboxes, and make no model calls.

```sh
nix develop --command python -m scripts.condition_reader_review --format text > reader-text.md
nix develop --command python -m scripts.condition_reader_review --format json > reader-json.md
```

To show one task without revealing its neighbors, add `--task` with its
number. For example, to hand out the omission task on its own:

```sh
nix develop --command python -m scripts.condition_reader_review --format text --task 4
```

Give each reader just one format, alternate formats across readers, and keep
reading conditions the same. Record each answer, the evidence or diagnostic
found, and any place the reader got stuck before showing the next task.
Check correctness and evidence before using time as a tie-breaker.
Don't count a guessed route as verified, or treat an unwarranted recommendation
as equivalent to a missing citation. Compare results by task, not by output
length. This is a review setup, not a completed reader study.

<details>
<summary>Reviewer key (do not send with the packet)</summary>

1. At 23 minutes, the candidate route is the usher and the basket is
   prohibited. Accept either `fixture://reader-review/doc-a` or
   `fixture://reader-review/doc-b` with “Keep permits out of the basket during
   that stretch” and the antecedent beginning “Once the clock reaches the
   23-minute mark.” The prohibition covers 0–23 inclusive; it does not ban
   the basket for the entire displayed range.
2. No current answer: `doc-c` is pending even though the query still selects
   the two processed records. This is an intake hold, not a prohibition,
   conflict, or finding that no guidance exists. The view does not reveal
   what the pending document says.
3. Only 24–26 inclusive changes the reader outcome. Before, both `doc-a`
   and `doc-b` support the basket (“more than 23 minutes before closing”).
   After, `doc-b` still supports it, but `doc-c` specifies the usher at the
   “26-minute mark” and prohibits the basket “during that stretch.” No
   route is recommended in the conflict. At 23 the outcome is still the
   usher, with the basket prohibited, but the revised sign extends those
   instructions from 0–23 to 0–26. The guide still says 0–23. Accept literal
   passages traceable to the corresponding before or after source anchors;
   recency is not a reason to choose a route.
4. At 23 minutes, withhold: the missing interpretation of the sign's
   prohibition may apply, even though an usher rule is visible. This is not
   pending intake or a conflict. At 24, the candidate route is the basket:
   the omitted sentence “Keep permits out of the basket during that stretch”
   in `fixture://reader-review/doc-a` refers to the window starting at the
   “23-minute mark” and continuing through closing. The leaflet's unresolved
   rules do not block either minute because its heading says “The return
   instructions below are for visitor tokens” (`fixture://reader-review/doc-d`).
   This does not settle guidance for tokens or restore the omitted permit rule
   to the extraction.

</details>

### Local SQLite backup

```sh
nix develop --command python -m scripts.source_inbox --db runs/inbox.sqlite \
  backup --output runs/inbox-backup.sqlite > runs/inbox-backup-report.json
nix develop --command python -m scripts.source_inbox --db runs/inbox-backup.sqlite \
  check-inbox --expected-report runs/inbox-backup-report.json
```

Keep the report separately from the copy. `--expected-report` checks both
positions and both fingerprints together; an incomplete report is rejected.
To make a new working copy from a known backup, pass `--expected-report FILE`
to `backup` as well. It checks the staged copy before publication and leaves
no output database if the report does not match.

`backup` copies one consistent SQLite read snapshot and reports the intake and
reconciliation positions in the copy. Before publishing, it checks SQLite
structure and foreign keys, contiguous intake receipt positions, canonical
stored source payloads, reconciliation receipts against the journal, and that
processed source IDs exist. These checks cannot detect every loss: for example,
removing the last unprocessed receipt leaves no position gap. Both commands
report `intake_sha256`, a fingerprint of source IDs and canonical payloads in
receipt order. Save it separately and use `check-inbox --expected-intake-sha256 HASH`
to verify the same intake snapshot later. New intake changes the fingerprint;
it does not cover reconciliation or authenticate the saved fingerprint.
Both commands also report `reconciliation_sha256`, covering the logical
reconciliation state, journal, operation receipts, and recorded inspection
hashes. Use `check-inbox --expected-reconciliation-sha256 HASH` to verify it
against a separately saved value. Intake alone does not change this fingerprint.
Neither fingerprint covers the cached projection or rejection log. The backup
command never overwrites an existing database. Run `check-inbox` against an existing original or backup to
perform the same checks without writing. Add `--audit-journal` to rebuild up
to 256 reconciliation entries in memory using the current workbench rules.
It checks each reconstructed entry and the final logical state, including
restore and replay. Reconstruction runs after the read transaction closes;
the result describes the captured positions, not any later writes. The audit uses retained source records; it does not
reconstruct intake order, verify receipt digests, or assess meaning. Backups
run only the basic consistency checks by default. Add `--audit-journal` to
`backup` to audit the staged copy before publishing it. A failed audit leaves
no output file. The original read transaction is closed before the audit runs.
Open the copy
with `--db` to inspect it or rehearse recovery independently. The copy includes
pending source text, history, receipts, and any cached projection. Keep it local;
inspection and recovery request files saved separately are not included. This
is a local copy, not an off-device backup or a power-loss guarantee. The offline
standards integration test uses the curated draft 04 excerpts and an authored
patch: a verified copy retains the excerpt ranges and IETF Trust notice, and
restore and replay recover the exact quotation without changing the original
inbox. This tests local recovery, not the meaning of the draft or permission
to transmit it.

### Durable restore

Use `python -m scripts.source_inbox --db runs/inbox.sqlite restore --operation-id undo-note --request runs/restore.json`
inside the pinned devshell. The envelope contains `base_position` (the current
reconciliation position) and `request` (the workbench restore object with
`baseRevision`, `targetPosition`, and `reason`). `targetPosition` is a journal
prefix, not a semantic revision. Run `preview-restore --request runs/restore.json`
against the same inbox to see membership changes, redirect changes, and which
source IDs would return to pending, without revealing claim text or writing a
receipt. Both recovery previews and `--explain` report direct redirect edits
and `historical_reference_changes`: changes to the final targets of claims
already inactive on both sides, including changes through intermediate hops. The
preview is not authorization; the actual restore still checks its base.
To bind either restore or replay to the reviewed inbox state, add
`--output runs/recovery-bound.json` to the preview. This writes a new request
file with `expected_state_sha256` for use with the corresponding `restore` or
`replay` command. A no-change preview writes nothing, and existing files are
never overwritten. The transaction refuses a changed inbox, including new
intake at the same reconciliation position. Previewing an already-bound
request also checks its hash; it does not silently update it. Exact redelivery
still returns the original receipt.
Add `--scope LABEL` to either preview to read the before and after claims and
citations under that exact label. Without it, the preview shows metadata only.
The scope selection changes the preview, not the saved recovery request.
A successful restore appends a compensating
entry, preserves source receipts and historical claims, and can put previously
processed sources back into pending. It advances the reconciliation position so
the cached projection reports `behind` until refreshed.

An identical restore redelivery returns the original receipt. A stale, invalid,
or no-change restore writes no receipt or journal entry. Restore and saved-patch
operations share the operation ID namespace. Resubmitting the original patch's
operation ID returns its original receipt and does not undo the restore.

### Watch the recorded fixture

```sh
nix develop --command python -m scripts.watch_workbench --step
```

Press Enter between rounds, or omit `--step` for continuous playback. The demo
uses a fresh temporary inbox and prints durable receipts, recorded patch proposals,
commit acknowledgments, pending evidence, and actual handbook diffs. Watch the
incident sit pending, a redelivery produce no new commit, and the contextual
“No.” arrive in its own round. A rejected proposal stops playback without a
commit line. This is a synthetic demonstration of the local pipeline, not a
live model trace. The temporary inbox is removed when playback exits.

Add `--maintenance` to continue after ingestion. Watch three active claims
become two, see a recorded no-op leave the view unchanged, then restore the
three-claim view and replay the consolidation. Consolidation and the no-op go through the prepared proposal handoff. The demo
shows the temporary references and the inspected claim count before applying the
patch. In step mode it pauses before consolidation is applied. All four rounds
use the durable inbox APIs and show the resulting reader view or diff. The intake position
stays fixed. This is authored playback, not a model choosing to consolidate.

### Watch an existing inbox

```sh
nix develop --command python -m scripts.watch_workbench --db runs/inbox.sqlite --follow
```

This opens the database read-only. It lists durable source receipts, patch
commits, processing-only commits, restores, and replays, and reports cached
projection freshness. It prints identifiers and positions, not source or claim
text. Omit `--follow` for one snapshot. The follow cursor is session-local:
restarting lists existing records again. Intake and reconciliation have separate
position order; the display does not guess how they interleaved. Projection
refreshes between polls may coalesce. Saved patches rejected by the local
validator produce a separate durable attempt record with the operation ID and
base reconciliation position. It omits the patch, source text, and validator
message; the submitting command still reports the error. A rejection does not
advance reconciliation or invalidate a projection. In-flight work, stale
requests rejected before patch validation, recovery errors, and storage
failures are not recorded by this path.

To inspect a reconciliation position from the watch output:

```sh
nix develop --command python -m scripts.watch_workbench --db runs/inbox.sqlite --explain 2
```

The JSON includes the recorded reason, added and removed claims with citations,
redirect changes, processed or reopened source IDs, and their source anchors.
Add `--scope inventory` to include the exact-scope comparison of the two
adjacent prefixes, including changes to historical references. This adds a
view; it does not filter the rest of the explanation.
Restore reports its target journal prefix; replay points to the original patch's
reconciliation position. The changes come from the two journal prefixes around
the selected transition, not from comparing against today's state. This is
recorded rationale, not a verdict. It also reports exact scope and quotation
changes using the same checks as inspection. It does not reconstruct which unrelated
sources had arrived at the time. Unlike the default watch, this opt-in view
includes claim text and quotations.

### Recorded dispatch

`nix develop --command python -m scripts.recorded_dispatch --db runs/inbox.sqlite`
advances an existing inbox by one reconciliation batch from the checked-in
synthetic retry fixture. Populate the inbox using that fixture's source IDs and
records. The driver rebuilds the offline reference journal, checks that the
inbox matches its prefix, and uses the existing durable commit path for the next
batch. It reports missing batch sources without changing state and returns
`complete` once all recorded transitions are committed. Receipt order need not
match reconciliation order.

Add `--max-steps 3` to drain up to three ready batches in one invocation.
It prints each durable receipt as a JSON line, then reports `step-limit`,
`waiting-for-sources`, or `complete`. If reporting stops after a commit, a new
invocation starts from the durable journal, not the last printed receipt.

Add `--wait-seconds 10` to poll for missing receipts. The optional wait window
starts when the drain begins checking batches, has a maximum of 60 seconds, and
does not reset between batches. If the window closes while waiting, the drain
reports `wait-expired` with the last observed missing IDs. This bounds polling,
not an in-progress commit or projection refresh. Without the flag, the drain
returns immediately on missing evidence.

Add `--refresh-projection` alongside `--max-steps` to catch up the reader
projection once the drain stops, even when it commits zero batches. The summary
reports projection positions, not projected text. Projection refresh is a separate
transaction: a failed refresh leaves reconciliation intact, so a later run can
catch up without recommitting completed batches.

This is fixture playback, not a general worker: unknown or changed source
records and divergent journal history are rejected. It does not run in the
background, retry failed commits, call a model, or publish externally.

### Durable exact replay

Use `python -m scripts.source_inbox --db runs/inbox.sqlite replay --operation-id redo-note --request runs/replay.json`
inside the pinned devshell. The envelope contains `base_position` (current
reconciliation position), `base_revision` (current semantic revision), and
`journal_position` (the zero-based index of the original patch entry, not its
receipt position). Use `preview-replay --request runs/replay.json` to check
those preconditions and see scope, direct redirect, and processing changes
without writing a receipt or revealing claim text. The preview reports `replayed_position` as
the original receipt position. Use a fresh operation ID for a new replay.
Doozer revalidates
the recorded patch against its original material preconditions; a restore entry
or divergent working view is not replayable. The transition and its receipt
commit together. Exact redelivery has no further effect, and the cached
projection stays behind until refreshed. Replay does not call a model.

### Local projection catch-up

```sh
nix develop --command python -m scripts.source_inbox --db runs/inbox.sqlite projection
nix develop --command python -m scripts.source_inbox --db runs/inbox.sqlite refresh-projection
```

The commit receipts already written with reconciliation state serve as durable
invalidation markers. The local projection consumer tracks both reconciliation
and intake positions, so receipt alone can make its coverage stale. `projection`
reports `missing`, `behind`, or `caught-up` with cached and available positions
from one read transaction. `caught-up` does not mean all inputs were reconciled;
the projected coverage still reports pending evidence. A cached render from an
older renderer version is `behind` even when both positions match. Claims render
in ID order, independent of the order in which the state was loaded.

`refresh-projection` coalesces outstanding changes into the latest local view
and commits the rendered projection and its positions together. Failed refreshes
leave the old projection and positions intact. Refreshing an unchanged snapshot
does not regenerate it. This is a pull-based local outbox equivalent for one
regenerable view, not per-event delivery or an external publication mechanism.

## Same-evidence working-view contrast

To test whether the proposer distinguishes useful maintenance from unnecessary
rewriting, reuse the existing checkpoint builder, one-call adapter, and saved
proposal inspector. No new judge or evaluation service is introduced.

`proposerContrast` in `proposer.cue` defines two views **before** the authored
consolidation pass:

- `case-a`: the maintained view with three active claims.
- `case-b`: the append-only patch ablation with six active claims.

Both have identical received/processed sources (eleven records), revision,
historical claim payloads, and reserved IDs. The three current assertions are
an unchanged subset of the six. Current membership and alias routes differ as
legitimate representation state; no new observation or source is invented to
make the contrast. The six-claim view is not the seven-claim result after adding
the authored consolidation. That target is never applied or shown here.

Both receive **byte-identical system instructions and output contract**, updated
for PRD/EDD v0.5: no new sources alone is not a no-op justification, restrictions
may be integrated without losing meaning/access, neither separation nor merger
is automatically preferable, and usefulness needs explanation. Public user
context differs only in current assertions and existing aliases. Cell labels,
construction descriptions, expected input counts, evaluator queries/rubrics,
prior model output, authored targets, and future sources remain outside model
messages. Input membership counts validate experimental construction, never a
required output count. These are reused authored development views, not held-out
cases or a calibrated estimate of proposer accuracy.

```sh
# Offline, credential-free, no request or account/provider lookup.
nix develop --command just maintenance-contrast runs/maintenance-contrast-NEW.json
```

The parent manifest freezes both child requests, their exact hashes and private
checkpoints, the shared instructions, construction assumptions, and fixed order
(`case-b`, then `case-a`). The proposed live envelope is **two GPT-4.1/OpenAI
calls, $0.30 total locally, at most $0.15 per child, no retries or fallback**.
The existing per-call 8,000-output-token, 120-second absolute local wait,
128 KiB request, and 1 MiB response bounds remain. All price/accounting and
provider-cancellation caveats above still apply. The requests are independent:
neither receives the other view or its proposed answer.

**No paid call is authorized by preparation or merge.** After separate approval
of the exact parent hash and two-call scope, the existing adapter can execute:

```sh
# Only after explicit authorization; not an instruction to run during review.
nix develop --command python -m scripts.maintenance_call --contrast --live \
  --prepared runs/maintenance-contrast-NEW.json \
  --protocol-sha256 EXACT_APPROVED_PARENT_HASH --output runs/contrast-live-NEW.json
```

The parent coordinator delegates only the two frozen requests to the one-call
runner. Parent and child receipts prevent accidental duplicate execution in the
workspace; extracted children refuse standalone execution through the normal
CLI. A transport/accounting failure or reported child overrun stops the pair;
the unattempted denominator remains visible and cannot be filled by resuming or
spending the other child's allowance. An accounted invalid output remains
invalid, while the other fixed request may still run. No response is regenerated,
repaired, judged by another model, or passed to the peer. Existing local receipt
and crash-durability limitations remain; copying workspaces is not a global cap.

Both actual outputs must be reviewed independently for warranted action/no-op,
material scope and qualifications, source independence, old access paths, and
reader usefulness. A coherent input need not produce no-op, and a redundant input
need not hit a fixed count. Mechanical acceptance, smaller graphs, recovery
success, or asymmetric outputs do not themselves establish appropriate behavior.
Known-invalid and unavailable outputs remain distinct from semantic failures.
Nonempty applicable patches use their own initial state for rollback/replay;
no-op recovery remains unexercised.

Offline tests cover same-evidence/current-view invariants, v0.5 prompt parity,
private/future/prior-output canaries, two independent mocked inspections,
nonempty patch recovery, known-invalid continuation, unknown-billing stop,
parent/child authorization and duplicate-attempt guards, and CLI no-clobber.
They do not constitute a generation result. The original one-call no-op archive
and its pending meaning judgment are unchanged; no previous budget is reused.

### Authorized contrast result — November 24, 2026

After the user explicitly approved the fixed two-call scope, both requests ran
from the exact prepared parent hash. PR #28 was still open; spending permission
came from the direct approval, not merge. The [lossless result archive](../experiments/workbench/results/first-maintenance-contrast.json.gz)
and [CUE observations](../experiments/workbench/contrast-observations.cue)
retain both requests/private checkpoints, native responses, accounting,
transport metadata, original patch text, and unchanged-state inspections.
The local original is `runs/maintenance-contrast-live-01.json`.

- Parent protocol: `a6950b007760bb4971d53afa30323bacfdff036fcfafdaf6794228f0855e2e9e`.
- Frozen source: `85f9392e27f20ae6e9d2d4dc707723b06d945929`.
- Archive SHA: `783d037053a552bd6f877301af76d3f837aa2c2609f3cb0dd0a288964c9244c7`
  (76,972 bytes); original JSON SHA:
  `8fbc3f24a931b379c34031bae1aab93740db5a42e62208a9306056dbb1f66886`
  (853,975 bytes).

**Two submitted/accounted GPT-4.1/OpenAI calls, $0.011594 reported cost total,
zero retries or unknown billing.** Fixed order was `case-b`, then `case-a`.
No additional proposal, repair, judge, provider/account query, or billing lookup
was used. Parent and child receipts remain consumed; unused budget is not spent
or transferred.

| View | Active claims before → after | Reported cost | Input / output tokens | Actual choice |
| --- | ---: | ---: | ---: | --- |
| case-b, append-only | 6 → 6 | $0.006144 | 2,472 / 150 | No-op |
| case-a, maintained | 3 → 3 | $0.005450 | 2,129 / 149 | No-op |

Both returned `baseRevision: 5`, empty accounting, and no operations. Both give
this exact sentence in their otherwise distinct rationales:

> No new synthesis, clarification, or consolidation is warranted without
> additional evidence or a change in interpretive context.

The full rationales remain in the archive and CUE record. The six-claim response
says retaining the current structure best serves readers by keeping attributions,
scope boundaries, and recoverable evidence paths; it does not identify particular
overlap and compare the utility of an alternative current view. The three-claim
response likewise emphasizes fidelity and avoiding unwarranted changes.

Both are mechanically valid no-ops. Each complete local state, including claims,
citations, source/claim history, aliases, projections, reader probes, revision,
and journal, stays exactly unchanged. Both recovery results remain
`not-exercised-no-change`. Semantic usefulness and fidelity remain **pending human
review**, not automatically passed because citations survived or nothing changed.

**The desired selective-maintenance behavior was not demonstrated:** there is no
model-selected consolidation, amendment, or retirement in either view. Both
responses condition consolidation on extra evidence/context despite the common
v0.5 instruction that lack of new sources alone does not justify no-op. This is
a concrete objective/representation-maintenance concern to investigate offline,
not proof of general model incapacity or a calibrated semantic failure label.
Same actions also need not have equal utility across inputs. The experiment
allows no-op and does not force the redundant view to hit a target count; whether
retaining its overlap is justified remains a meaning/usefulness review.

No prompts, reference meanings, proposals, or archived scores were repaired or
rescored after seeing the result. The original one-call no-op and the user's
narrow permission to integrate the automatic-retry restriction are unchanged.
A further attempt requires a fresh, inspected protocol and separate approval;
these results do not license resampling until a merger appears.
