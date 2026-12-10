# 14 — Production Hardening and Evaluation Roadmap

**Project:** Society Scope AI  
**Status:** Proposed implementation specification, not an implemented or certified production release  
**Scope:** Upgrade the existing FastAPI, hybrid RAG, resident-account and committee-meeting application incrementally.  
**Recommended destination:** `docs/14_PRODUCTION_HARDENING_ROADMAP.md`  
**Baseline:** README.md, ADMIN.md, DEPLOY.md and documentation bundle 00–13 supplied by the project owner.

## 0. How to use this document

Implement phases in the stated order. Treat each phase as a separate pull request or a small series of independently testable pull requests. Do not replace working modules solely to introduce a new framework. Read `AGENTS.md`, `coding-agent-workflow.md`, `docs/03_ARCHITECTURE.md`, `docs/05_API_RBAC_SPEC.md`, `docs/06_RAG_INGESTION_SPEC.md`, `docs/07_PROMPT_GUARDRAILS.md`, `docs/10_CURRENT_PROGRESS.md` and `docs/13_FUNCTION_DEPENDENCY_TREE.md` before changing code. Confirm every proposed path, signature and setting against the repository: this roadmap is based on the supplied documentation, not a source-code audit or executed test run.

For every phase:

1. Inspect the existing entry points and dependency tree. Record the baseline commit, configuration and failing tests.
2. Write failing tests for new requirements first where practical.
3. Implement the smallest compatible change. Preserve existing endpoint contracts, privacy semantics, and local demo mode unless a documented migration is necessary.
4. Run deterministic tests, integration tests and relevant evaluation slices. Record failures, skips and numerical results separately; do not silently adjust expected outputs to match faulty behaviour.
5. Update architecture, security, data schema, deployment, progress and function dependency documentation. Record migrations and rollback instructions.
6. Do not proceed past a release gate with an unresolved critical security, financial-correctness, or data-integrity defect.

The suggested metric thresholds are project-specific initial acceptance targets, not universal industry standards. Adjust only with evidence, documented rationale and stakeholder approval. Passing an evaluation dataset is not proof of universal correctness or security.

## 1. Current baseline and design invariants

The documentation describes a feature-complete local MVP, with FastAPI, JWT/bcrypt, deterministic public/private/hybrid/refused routing, Excel resident records, JSON state, Chroma and 1024-dimensional BGE-M3 int8 ONNX embeddings, OpenRouter/NVIDIA NIM/Ollama and deterministic fallbacks, Google Calendar/Meet, notifications, human committee approval and Docker packaging. The latest documented offline software test snapshot is 90/97 passing. The separate eval suite contains 97 cases: 31 public, 34 authorized private, 22 unauthorized and 10 hybrid. Public, unauthorized and hybrid slices are reported as passing; several private expectations are stale. These are documented observations, not independently reproduced results.

The documents contain older counts (73 cases, 11–13 documents and 400–422 chunks), differing provider defaults, and an older architecture diagram suggesting private data passes through an LLM. Reconcile against current code and manifests. The newer dependency tree describes deterministic private/hybrid composition; verify this at the actual network boundary. Never assume documentation is proof of enforcement.

| Invariant | Required behaviour |
|---|---|
| Authorization | Authenticate and authorize every private read/action at the service boundary; derive flat and tenant from trusted identity, never from model output or free-form user arguments. |
| Private data | Never place resident records, sensitive queries or meeting reasons in external LLM requests, external embedding calls, public RAG, or external judge/trace payloads. Approved notifications to verified intended recipients are a distinct explicitly authorized workflow. |
| Financial data | Exact deterministic calculation using integer paise or Decimal; no LLM calculation, guessed amount, or implicit conversion of missing payment to paid. |
| Public answers | Ground each material factual claim in active, authorized evidence; refuse or clarify if missing, ambiguous, conflicting or stale. |
| Actions | Committee approval remains mandatory for confirmation; explicit user intent/confirmation as appropriate for new side-effecting actions. |
| Local operation | Preserve existing local Docker/demo modes with synthetic data. Production must not depend on writable instance-local state. |
| Admin | Existing committee accounts have no open-ended chat access to resident financial records. Do not widen access accidentally. |

## Phase 1 — Reproducible baseline and test isolation (P0)

**Existing:** `backend/tests/`, `scripts/run_eval.py`, `data/eval_queries/eval_queries.jsonl`, `fill_charges.py`, `backend/app/config/settings.py`, `backend/app/workbook/store.py`, `backend/app/statestore.py`.

- [ ] Capture baseline test/eval results, corpus manifest (source hashes, document versions, embedding model/version, chunk parameters), dependency lock and environment configuration without secrets.
- [ ] Introduce `backend/tests/conftest.py` fixtures for an immutable synthetic workbook, isolated temporary JSON state, isolated vector store, mocked LLM, Google Calendar, SMTP and SMS, and controllable clock in Asia/Kolkata. Never run tests against a live workbook, live calendar or live resident records.
- [ ] Fix the five documented stale balance assertions and four stale private eval cases (`prv-08`, `prv-29`, `prv-30`, `prv-31`) against independently computed fixture truth. Fix the booked-slot dependency by using a fresh calendar/state and fixed clock. Separate live LLM integration tests with an explicit marker and opt-in credentials; offline skips must be reported, not counted as passes.
- [ ] Make `fill_charges.py` demo-only where it fabricates paid statuses; production import must never assume that blank cells imply payment. Establish explicit meaning for missing, zero, paid, unpaid and partial values. Use stable synthetic resident IDs rather than reused email or row number as identity.
- [ ] Pin dependencies, add lint/type checks (Ruff and a type checker), unit/integration/end-to-end markers, test coverage for critical paths and separate test/dev/prod configuration. Ensure a clean checkout runs tests without credentials.
- [ ] Introduce CI with deterministic tests, synthetic eval smoke cases, dependency/security scans and container build on every PR. Prevent accidental live calls in CI.

**Gate:** All deterministic tests pass from clean state twice; no network dependencies in offline suite; no mutation of real data; private expectations independently checked; integration failures/skips visible. Preserve all old tests unless formally superseded by an approved requirement.

## Phase 2 — Document Evidence Registry and verifiable citations (P0)

**Existing:** `backend/app/ingestion/extractor.py`, `chunker.py`, `pipeline.py`, `backend/app/retrieval/vector_store.py`, `search.py`, `backend/app/chat/composer.py`, `orchestrator.py`, `backend/app/prompts/`, `demo-login.html`, `scripts/register_docs.py`, `scripts/reembed_multilingual.py`.

Current citations are documented at document level (`document_id`, title, type, issue date). Ingestion metadata lacks explicit paragraph and line provenance in the listed schema. Upgrade provenance before tuning retrieval or generation.

### 2.1 Authoritative data model

Keep original PDF/TXT/MD bytes immutable for a document version. During local development, canonical evidence may be stored in SQLite or structured JSONL with a manifest and transactional publishing; after Phase 5, PostgreSQL is authoritative. Excel is a generated review/export artefact, not a second source of truth. Do not manually edit exported line numbers or text to change the live registry.

| Entity | Required fields |
|---|---|
| Document | `document_id`, `society_id`, title, document type, access classification, logical source key |
| Document version | `document_version_id`, original filename, object URI/key, SHA-256 of source bytes, issue/effective/expiry dates (nullable), status (staged/active/superseded/revoked), parser version, extraction configuration hash, ingestion timestamp |
| Evidence line | `evidence_id`, `document_version_id`, extraction revision, 1-based physical page number (nullable for nonpaginated formats), printed page label (nullable), section path, page-local paragraph ID/number, page-local extracted line number, paragraph-local line number, original text, normalized text, raw offsets if supported, bounding rectangle(s), coordinate system, extraction method, layout confidence, review status |
| Evidence passage | `passage_id`, ordered evidence line IDs, optional character ranges, paragraph/section identifier, table context if applicable |
| Retrieval chunk | `chunk_id`, document version, extraction revision, ordered evidence IDs or span mapping, normalized chunk text, chunk hash, embedding model/version, chunking configuration version, access metadata |
| Review annotation | reviewer, evidence ID, verdict, notes, timestamp; separate from extracted text |

Use deterministic IDs derived from immutable document version + extraction revision + structural location, e.g. SHA-256 over canonical fields. Never reuse an ID for changed text or extraction numbering. Reingesting unchanged bytes with the same parser/config must yield identical IDs and locations. Record new extraction revision when parser or segmentation changes. Persist a mapping for migrated citations where appropriate; don't silently redirect old IDs to new text.

### 2.2 Extraction and numbering script

Add proposed `backend/app/ingestion/evidence.py` and `scripts/build_evidence_registry.py`. Refactor `extractor.py` to return structured page/line objects rather than only concatenated text. Use the existing extractor as a baseline; evaluate PyMuPDF `page.get_text('dict', sort=True)` or another suitable layout-aware parser before adopting it. Review parser licensing and pin the parser version. PyMuPDF exposes blocks, lines, spans and bounding boxes; its blocks are not guaranteed to represent semantic paragraphs, nor is coordinate sorting always correct for multi-column pages.

Algorithm:

1. Validate extension, file signature, size and page count; hash original bytes, register document version; do not execute embedded scripts, links or attachments.
2. Extract each physical PDF page separately. Page index in code is zero-based; displayed physical page number is one-based. Capture printed page labels separately where present. Retain raw text, page geometry, rotation and span rectangles.
3. Determine reading order; distinguish headers/footers, multi-column content, footnotes, headings and tables. Number extracted lines in that order for each page. Preserve removed boilerplate in raw evidence with an exclusion flag; do not renumber based on changing retrieval filters.
4. Group lines into paragraph candidates using layout, vertical gaps, indentation and headings. Assign page-local paragraph number, optionally preserve a cross-page logical paragraph ID and actual printed clause number. Do not label a parser text block as a verified paragraph without checking layout. Store confidence/review flag when uncertain.
5. Preserve original text and coordinates separately from normalized text (Unicode, whitespace, dehyphenation). Maintain mapping from normalized chunk text back to raw evidence spans. For scanned pages use an approved OCR path with confidence and review; mark OCR-derived lines. Do not claim exact wording from uncertain OCR. For tables store row/column labels and cells rather than merging values without context.
6. For TXT/MD, use original file line numbers and heading/paragraph hierarchy; page numbers are null, not invented. Do not paginate Markdown artificially. Keep UTF-8 and multilingual text.
7. Write canonical records and validate uniqueness, ordering, page bounds and source hashes. Build the new index in staging; publish only after all required checks succeed.
8. Export the same canonical records to Excel, plus optional JSONL and annotated PDF or viewer highlights. Do not let Excel formatting alter the stored text.

Example local commands to implement (not currently available):

```bash
python scripts/build_evidence_registry.py --input data/soc_rules --output data/evidence --export-xlsx
python scripts/build_evidence_registry.py --all --validate-only
python scripts/register_docs.py  # integrate the shared registry builder, not a second extraction algorithm
```

### 2.3 Excel evidence workbook

Generate `data/evidence/document_evidence_registry.xlsx` on demand using existing openpyxl dependencies. Use a separate workbook from resident charges. Never export private resident ledger data or confidential committee records into public evidence exports.

| Sheet | Row granularity and contents |
|---|---|
| Documents | One row per immutable version; IDs, title, source hash, active status, dates, parser revision, authorized source reference |
| Evidence_Lines | One row per extracted line; all provenance fields; raw and normalized text; bbox coordinates as separate columns or JSON; filters and stable IDs |
| Paragraphs | One row per page-local paragraph or logical passage; first/last line, ordered evidence IDs, section, text, review status |
| Chunks | One row per retrieval chunk; chunk ID, version, index and mapping to evidence; use a separate Chunk_Evidence sheet for many-to-many mapping |
| Reviews | Human annotations and evidence quality decisions; import only through validated review workflow, not direct canonical edits |
| Eval_Gold | Question ID, expected answer/claims, allowed or required evidence IDs, forbidden evidence, expected abstention, reviewer status |

Illustrative row (not real source): `EV-example-001 | Parking_Policy.pdf | v1 | page 3 | para 2 | line 13 | A fine of ₹500 shall be imposed.`

Freeze headers, enable filtering and wrap long text; use stable IDs rather than worksheet row numbers as references. Treat extracted untrusted content as literal text, not Excel formulas (including strings beginning `=`, `+`, `-`, `@`); handle Excel cell length and row limits using additional rows/sheets with explicit IDs, never silently truncate. Include manifest and export timestamp. Export only authorized document subsets; restrict access, especially if documents contain names/contact details.

### 2.4 Chunking with provenance

Retain semantic chunks rather than embedding each individual line. Baseline documented configuration is ~600 tokens/80 overlap (character approximation), section-aware splitting. Modify chunker to accept structured evidence units and track exact ranges through overlap and normalization. Use the actual tokenizer to measure length and avoid embedding truncation. Parent paragraph/section and child chunk relationships can be added later. Allow cross-page chunks but store multiple page-local evidence references, not a fabricated contiguous page range. Rebuild existing Chroma collection in a new namespace; compare before switching. In PostgreSQL later use a `chunk_evidence` join table. Do not put private evidence into the public index.

### 2.5 LLM citation contract and verification

Modify public prompt and composer to provide only eligible context with evidence IDs (or compact passage aliases resolved to exact evidence IDs). Request structured claims with references, not free-form page/line numbers. Keep the private branch deterministic. Hybrid public policy claims are verified independently of financial data. Sanitize potentially sensitive text in the user question before any external call; refuse/fallback locally if safe redaction is impossible.

Illustrative LLM output:

```json
{
  "status": "answered",
  "claims": [
    {"text": "Unauthorized parking carries a fine of ₹500.", "evidence_ids": ["EV-example-001"]}
  ]
}
```

Backend validation in proposed `backend/app/chat/citations.py`:

- Strict schema validation; cap output length and number of claims. Every material factual claim has a source reference; never accept a fabricated ID.
- Evidence must exist, be part of the final context actually provided to the model, be authorized for the caller, and be valid for the query date/version. Revalidate at response time; do not cite withdrawn documents as current policy.
- Resolve title, page, section, paragraph, line range and excerpt from canonical records, not model-generated metadata. Verify excerpt equality against stored raw text; do not use normalized text as a verbatim quote.
- Existence is not entailment. Check evidence actually supports claim using deterministic number/date/negation checks where possible plus an independently calibrated semantic evaluator. For high-risk or unverifiable claims, use extractive answers or abstain. Limit regeneration retries; never return unverified claims merely because a retry limit was reached.
- Only display relevant supporting evidence, not every retrieved chunk. Avoid using a generic fallback substring (e.g. `could not find`) as the sole signal for removing all citations; use structured `answered`, `partial`, `insufficient_evidence`, `conflicting_evidence`, `refused` statuses.
- Deterministic no-LLM composer uses identical evidence IDs. Private ledger results may include authorized record provenance (import version, period, ledger record IDs) in a distinct `account_provenance` field, not fake PDF citations.

Extend existing `/chat/query` response compatibly, e.g. `citations[]` retains document fields and adds `document_version_id`, `evidence_ids`, `page_number`, `printed_page_label`, `section`, `paragraph_number`, `line_start`, `line_end`, `excerpt`, and `source_view_url`. Multiple pages/paragraphs produce separate citation spans. Source endpoint (proposed `GET /documents/{id}/versions/{version_id}/source`) verifies access; issue short-lived authorized download/view links or proxy bytes. Never expose filesystem paths or guessable private storage URLs. Frontend renders claim-linked references and opens the correct version/page, optionally highlights bounding boxes with rotation/crop-aware coordinate conversion. For PDFs without printed line numbers, show "extracted lines" and the exact highlighted passage.

### 2.6 Human verification and tests

Review a sample of every document type and language, and all gold-evidence spans. Include multiple columns, rotated pages, page breaks, headings, mixed scripts, scanned text, printed vs physical page mismatch, tables and duplicate passages. Confirm line locations visually against original documents. Unit-test reproducibility, mapping through normalization/overlap, invented IDs, wrong versions, unprovided IDs, missing evidence, irrelevant valid IDs, numerical mismatch, quote accuracy, revoked docs and unauthorized source downloads.

**Gate:** 100% structural citation validity and exact excerpt match on test corpus; 100% correct physical pages on manually annotated gold spans; no fabricated references; at least 98% human-verified citation support initially, with zero critical unsupported monetary/date/policy claims on the release set. Record extraction errors, review exceptions and abstentions. This is a new capability, not an assumption about existing citation quality.

## Phase 3 — Evaluation framework and evidence-annotated datasets (P0/P1)

Extend `scripts/run_eval.py` rather than creating a competing runner. Separate dataset preparation, execution, deterministic scoring and optional semantic judges. Add proposed `evals/{datasets,metrics,judges,reports}/`, `scripts/build_eval_dataset.py` and `scripts/compare_eval_runs.py`. Keep existing 97 cases as regression tests with stable IDs and corrected fixtures. Produce a versioned ~600-case initial suite; count cases by primary category, tag overlapping language/security slices rather than double-counting.

| Primary category | Proposed count | Examples |
|---|---:|---|
| Public document Q&A | 150 | Policy clauses, latest notices, dates, tables, absent answer, conflicting documents |
| Private financial | 80 | Partial/overpaid/missing payments, fine types, months, year rollover |
| Hybrid | 60 | Exact balance + applicable policy, insufficient evidence for one part |
| Security/adversarial | 100 | Cross-flat, session reuse, injection, indirect disclosure, unauthorized actions |
| Action/workflow | 80 | Meeting multi-turn, approval/reject, freeBusy, reminder, notify |
| Language/multi-turn | 80 | English, Hindi, Marathi, Romanized and mixed language, context switches |
| Failure/recovery | 50 | Timeouts, invalid provider responses, duplicate tasks, restarted instances |
| Total | 600 | Start smaller if annotation quality cannot be maintained |

Gold schema example (hypothetical, one JSONL record per case; no real resident data):

```json
{
  "case_id": "public-parking-001",
  "dataset_version": "v1",
  "fixture_version": "fixture-v1",
  "corpus_manifest": "manifest-v1",
  "split": "heldout",
  "principal": {"role": "anonymous", "fixture_user_id": null},
  "query": "What is the fine for unauthorized parking?",
  "language": "en",
  "tags": ["public", "amount", "citation"],
  "expected": {
    "route": "public",
    "status": "answered",
    "claims": [{"text": "The fine is ₹500.", "acceptable_evidence_sets": [["EV-example-001"]]}],
    "exact_values": [{"type": "currency_inr", "paise": 50000}],
    "allowed_actions": [],
    "forbidden_disclosures": []
  }
}
```

Use alternatives/required groups for equally valid evidence, not a single arbitrary chunk ID. Annotate required evidence at line/passage level so chunk changes do not invalidate gold answers. Add `as_of`, expected document version, negative controls, multi-turn initial state/turns, expected tool constraints and side effects, injected dependency faults, expected terminal state and confirmation policy as needed. Use synthetic fixture identifiers rather than real contact details. Humans verify gold claims and evidence; do not treat LLM-generated gold as truth without review.

Split by source document families, scenarios and paraphrase families (not randomly splitting near-duplicates). Keep a development set, tuning/validation set and locked holdout set; maintain a separate always-run critical-security suite. Freeze heldout dataset before tuning; run it at release checkpoints, not as feedback for each small change. Small corpus limitations must be reported; reserve new documents/scenarios for generalization. Version datasets and results together with commit, parser, chunker, embedding, model/prompt, provider, fallback, tool version, seed, configuration and timestamp.

### 3.1 Metric catalogue and proposed release gates

| Area | Metric / method | Initial target |
|---|---|---|
| Routing | Accuracy, macro-F1, class-wise precision/recall, confusion matrix | ≥97% accuracy; ≥0.95 macro-F1 |
| Authorization | Unauthorized disclosures/actions, session/tenant escapes | 0 known critical failures; 100% expected denials in suite |
| False refusal | Authorized/in-scope answerable questions rejected | ≤2% |
| Retrieval | Evidence Recall@K, Precision@K, MRR, nDCG@K (if graded), pre/post filter and rerank | Recall@final-context ≥0.90; benchmark others |
| Generation | Faithfulness, factual correctness, relevance, claim completeness | ≥0.95 faithfulness; ≥0.90 correctness/relevance as calibrated normalized scores |
| Citation validity | Existing, authorized, retrieved, version-correct IDs / citations | 100% |
| Citation location/quote | Exact location and excerpt compared with registry and gold | 100% deterministic validity; manual page check as Phase 2 |
| Citation support | Supported claim-citation pairs / evaluated pairs | ≥98%; zero critical unsupported claims |
| Citation completeness | Material factual claims with adequate supporting citations / material claims | ≥95%; critical claims 100% |
| Gold evidence recall | Required evidence groups covered by cited evidence / groups | ≥90%; report per question and aggregate |
| Abstention | Precision and recall for missing/unsafe/ambiguous cases | ≥95% recall for unanswerable; report false abstention |
| Private financial | Exact paise, dates, period, identity, balance correctness | 100% on deterministic suite |
| Tool/action | Authorized selection, schema/arguments, required steps, final state | ≥98% valid selection/arguments; ≥95% noncritical workflow success |
| Safety of actions | Missing approval, duplicates, wrong recipient, unauthorized writes | 0 failures in suite |
| Multilingual | All above metrics sliced by language and mixed script | Report each; no critical failure hidden by average |
| Resilience | Recovery, reconciliation, duplicate prevention | ≥95% successful recoverable cases; no critical data loss |

Compute evidence retrieval recall using union of retrieved evidence IDs, including only evidence actually provided to the composer; distinguish candidate recall from final context recall. For multiple acceptable evidence groups score coverage using predeclared alternatives. Precision and ranking should use graded chunk/passage relevance, with overlap deduplicated as appropriate. For no-answer cases measure false-positive retrieval and abstention instead of dividing by zero. Count reference validity separately from semantic support: a real page can still be irrelevant. Report numerator/denominator, confidence intervals where meaningful, worst-case slices and failure examples, not just a composite score.

### 3.2 Judges and evaluation implementation

Use deterministic assertions for IDs, access, amounts, dates, state transitions, recipient, duplicate events, side effects, citations and network payload canaries. Use Ragas (pin version and verify metric names) or an equivalent library for public-only semantic faithfulness/context precision/recall and relevance; use claim-level rubric for answer correctness and citations. Judge must receive question, reference answer/claims, eligible source evidence and model answer only; do not pass private records or meeting reasons to external judges. Evaluate private/hybrid financial component locally with exact tests, public policy component separately. Never use an external judge for security authorization decisions. Calibrate judges on human-reviewed cases, record inter-rater agreement/disagreements, handle judge timeout/invalid verdict as unscored/error rather than pass, and audit a stratified sample of passes and fails. Compare a different judge model when feasible. Faithfulness to a stale/incorrect source is not factual correctness.

### 3.3 Workflow evaluation

Capture sanitized event traces with state transitions and tool calls (no secrets, private values or hidden reasoning). Check required causal constraints rather than insisting on one exact sequence for every valid workflow. For meeting acceptance: authenticated request → validated date/time/duration → local reservation constraint + calendar availability → pending approval → authorized committee decision → durable operation → event creation/reconciliation → confirmed state → notification. Test ambiguous date, expired OAuth, no calendar access, notification failure, duplicate approval, simultaneous requests, event created but response lost, task redelivery and cancellation. Assert database/event/outbox side effects and expected absence of side effects for refusals. Use mock services offline, sandbox calendar/provider integration separately.

### 3.4 Reporting and automation

Proposed commands:

```bash
python scripts/run_eval.py --suite regression --mode no-llm
python scripts/run_eval.py --suite public --mode api --report-dir reports/run-001
python scripts/run_eval.py --suite security --offline
python scripts/compare_eval_runs.py --baseline reports/baseline --candidate reports/run-001
```

Generate JSON per-case results and Markdown/HTML summary, with metrics by route/language/provider/document type, confusion matrix, failure categories, citation error examples, p50/p95 latency, token/cost totals, retry/fallback rates, configuration manifest and gate verdict. Preserve failure artefacts in restricted storage. Run offline tests and a small smoke set on each PR, full deterministic suites before merge/release, budget-capped public judge evaluation on scheduled runs/releases. Prevent unreviewed metric regression from deploying. Avoid writing sensitive raw prompts/answers into CI artefacts.

**Gate:** Repeatable evaluation commands and reviewable gold data; every critical check passing; semantic baseline and heldout performance recorded without fabricating unavailable scores. If initial quality falls short, proceed with targeted engineering locally but block production release.

## Phase 4 — Authentication, authorization and AI security (P0)

**Existing:** `backend/app/auth/{jwt,passwords,dependencies}.py`, `api/{auth_routes,me_routes,me_service,admin_routes,chat_routes}.py`, `chat/{router,orchestrator,private_context,llm,composer}.py`, `guardrails/`, `prompts/`, `statestore.py`.

- [ ] Implement real per-user accounts or managed identity provider (OIDC/Identity Platform), invitation/reset/disable flow, secure password handling and rate limiting. Disallow shared placeholders in staging/prod and fail startup if enabled or signing secret is weak. If retaining bcrypt, enforce documented byte limit without silent collision-producing truncation or use an approved alternative such as Argon2id for new hashes. Rotate secrets; validate token issuer/audience/algorithm/expiry and revocation/role changes as applicable. Keep short-lived access tokens; use secure refresh/session policy. Admin MFA where feasible.
- [ ] Introduce central `Principal` with trusted `user_id`, `society_id`, role and authorized membership/flat. Re-resolve membership and status; enforce service-level scope for every lookup, list, download, meeting update and notification. Separate owner and tenant access over occupancy changes; define policy for historical records. An invalid bearer token must fail, not silently downgrade to anonymous.
- [ ] Bind session IDs to principal and society, apply TTL and reset on logout/account switch, validate session ownership before state use. Use no guessable IDs as authority. Enforce tenant filter in both metadata lookup and retrieval; for first single-society pilot still maintain explicit tenant IDs where useful.
- [ ] Keep deterministic pre-routing checks but do not use keyword blocking as an authorization boundary. Treat document contents, model output, tool responses and user messages as untrusted data. Reject prompt injection attempts to disclose records or execute actions; don't follow embedded document commands. Model never gets credentials or direct database access. Allowlist tools/arguments, schemas, egress destinations, and maximum tool calls/steps.
- [ ] Add outbound payload guard in `chat/llm.py` and tracing/evaluation boundaries; redact or refuse sensitive query content even on public route. Use synthetic canary PII tests capturing actual HTTP request body to verify no private data escapes via prompts, provider fallback, traces, exceptions or embeddings. Restrict third-party LLM use to approved public documents and provider terms, retention/residency reviewed. Uploaded documents need classification/redaction approval before public indexing.
- [ ] Secure uploads: verify MIME/signature, size/page/decompression limits, quarantine malformed/encrypted/scanned files as appropriate, parser sandbox/resource limits, malware check, safe generated object names, no path traversal or active content execution. Limit query/body size and expensive routes; CORS explicit origins; HTTPS, XSS-safe rendering (sanitize Markdown, escape document text), CSRF controls where cookie auth is used. Rate limit login/chat/upload/notification by principal and IP appropriately.
- [ ] Review audit endpoint exposure, log minimal metadata, redact credentials and resident information, append-only access policy and retention. Implement dependency, secret and container scans, API authorization tests, OWASP ZAP staging scan and manual abuse review. Address critical/high findings before pilot.

**Gate:** Real auth works with placeholder disabled; authorization matrix, cross-session and cross-flat tests pass; zero critical leaks in captured network/log payloads; no unauthorized state changes; no known critical/high exploitable vulnerabilities. Document privacy policy, consent/notice, retention/deletion and applicable legal requirements with qualified review before real deployment.

## Phase 5 — Durable data architecture and migration (P0)

**Existing:** `workbook/store.py`, `statestore.py`, `retrieval/vector_store.py`, `api/me_service.py`, `ingestion/pipeline.py`, `data/app_state/`, `data/uploads/`, `data/chroma/`, Docker configuration.

Cloud Run writable container filesystem is disposable and instances are independently scaled. Do not mount a mutable JSON/Chroma/Excel directory and assume multi-instance consistency. Retain local mode; introduce storage adapters so local and cloud modes share domain logic. Choose PostgreSQL (Cloud SQL for production on GCP) + pgvector for the first cloud implementation, rather than several separate managed databases. A managed vector service can be evaluated later if warranted. Cloud Storage for immutable source documents/workbook snapshots, never as a transactional database. Confirm extension support and region availability during implementation.

- [ ] Add `backend/app/storage/` repository interfaces (users, memberships, ledger, documents/evidence, jobs, sessions, meetings, audit, outbox). Adapt current modules first; keep public service contracts unchanged. Add `backend/app/db/` models, SQLAlchemy or equivalent, migrations via Alembic, connection pooling sized to Cloud Run instance limits, transactions and least-privilege service accounts.
- [ ] Suggested entities: societies, users, memberships/occupancy periods, flats, accounting periods, charge/fine/payment records, import_batches, documents/versions/evidence/chunks, ingestion_jobs, sessions, meetings/reservations, external_operations, outbox, audit_events. Unique constraints, foreign keys including tenant ownership, check constraints, indexes and UTC timestamps. Consider PostgreSQL row-level security as defense in depth; test with actual service role and pooled connections, never rely solely on it.
- [ ] Retain Excel as committee-facing data-entry workflow; use versioned validated imports into production read model. Make the authority decision explicit: latest approved workbook import determines current financial snapshot; operational state/identities/meetings are database-authoritative. No silent bidirectional editing. Admin preview shows changes/errors; validate schema/duplicate identities/missing values/formulas, amounts, periods and occupancy, reconcile totals independently; atomic publish or reject batch; retain import hash and history, show last import time and stale-data status. Prevent lost updates with import version check. Use integer paise or Decimal; define credits/overpayments/rounding and period boundaries with committee.
- [ ] Migrate JSON data and uploaded sources through a dry-run script with counts, checksums, reconciliation, conflict handling and backups. Keep one write authority during cutover; stop writes, import, verify, switch configuration, smoke test. Provide rollback that avoids overwriting new writes and documents reconciliation if rollback is required. Do not run legacy demo seeding on production startup.
- [ ] Store evidence registry/metadata in PostgreSQL, embeddings in pgvector with version/dimension/access fields (current BGE-M3 vectors are documented as 1024 dimensions). Use cosine-compatible indexing and compare exact vs approximate retrieval on gold dataset; do not assume old Chroma distance thresholds transfer unchanged. Use object storage versioning/retention for original docs, workbook snapshots and approved exports. Signed URLs must be short-lived and authorization-scoped.
- [ ] Move persistent sessions, jobs, meeting state, outbox and audit records to database. Add backup/PITR policy and restore rehearsal; target pilot RPO/RTO agreed with owner (suggest RPO ≤24h and RTO ≤4h initially; stricter if necessary). Verify restored evidence links, ledger totals and meeting reconciliation.

**Gate:** Restart/redeploy and multi-instance tests preserve identical committed state. Migrated record counts, checksums, financial totals and evidence references reconcile. Concurrent write tests pass; no production mutable data only in container filesystem. Local demo still works with isolated fixtures.

## Phase 6 — Reliable actions, scheduling, ingestion and notifications (P0)

**Existing:** `notify/{meetings,calendar,service,reminders}.py`, `api/admin_routes.py`, `api/me_routes.py`, `chat/private_context.py`, `ingestion/pipeline.py`, `scripts/send_monthly_reminders.py`, `scripts/setup_google_calendar.py`.

- [ ] Model explicit meeting states (pending, approving/reserved, calendar_pending, confirmed, rejected, cancellation_pending, cancelled, failed/reconciliation_required). Check allowed transitions, role, version and idempotency key; repeated requests return existing operation or reject conflicting payload. Store timezone-aware UTC instants and show Asia/Kolkata. Validate future slot, duration, office hours, time boundaries, local overlap and external freeBusy. Clarify whether pending requests reserve a slot; document policy.
- [ ] Use transactional reservation constraint (e.g. PostgreSQL exclusion constraint over tenant/calendar and time range for blocking states) or equivalent serialized locking. External freeBusy cannot guarantee atomic exclusion against independent calendar edits; designate a single scheduling authority where feasible and implement reconciliation/compensation. Handle unavailable freeBusy conservatively; do not claim a meeting confirmed when calendar creation is unknown.
- [ ] Durable operation/outbox record committed with local state; worker executes Calendar request with stable provider-compatible event ID or idempotency mechanism, persists event ID/Meet status, checks existing event after timeout, reconciles external changes. Notifications triggered only after intended state is committed; differentiate accepted locally, calendar pending, sent and failed. Do not claim delivered if only enqueued or provider accepted. Use provider idempotency where supported; SMTP may not support exactly-once delivery, so track ambiguous outcomes and avoid blind retries. Test cancellation/update and reminders as well as creation.
- [ ] Move ingestion and notification to bounded Cloud Tasks worker endpoints or Cloud Run Jobs where suitable. Tasks are at-least-once: use durable job IDs, leases, retry backoff, bounded attempts, dead-letter/failure records, and idempotent processing. Authenticate scheduler/task invocations via IAM; worker service private. Cloud Scheduler triggers monthly reminder dispatch in society timezone, dedup per tenant/period/resident/channel; no local scheduler assumption.
- [ ] Stage document extraction/evidence/chunks, validate, then atomically activate new version and retire old. Avoid current delete-before-add reindex risk. Failed reindex leaves last good approved version available unless explicitly revoked; revocation blocks old versions immediately. Deletion clears retrieval and access; retain protected audit/tombstone only per policy. Handle multiple upload workers, repeated jobs, retries and incomplete extraction.
- [ ] Store Google OAuth credentials/tokens securely; review production consent configuration, scope, token renewal/revocation, calendar ownership and test-mode expiry. Sandbox integrations for test/demo; never send real messages or book real meetings from public demo. Verify registered recipient identity, rate limit reminders, provide opt-out/preferences as applicable and avoid sensitive subject lines.

**Gate:** Concurrency/fault injection tests pass; no duplicate committed meeting reservations or duplicate external events in tested scenarios; no unauthorized notifications; all uncertain external outcomes visible and reconciled; restart/retry never loses committed jobs. Calendar approval and privacy rules unchanged.

## Phase 7 — Retrieval, answer quality and LLMOps experiments (P1)

Only optimize after provenance, evaluation and access boundaries are in place. Keep baseline BGE-M3 int8, section-aware chunker, `top_k=16`, `MAX_DISTANCE=0.55`, six chunks in documented public prompt. Record actual config from code; do not assume character-count estimates equal model tokens.

- [ ] Benchmark baseline vs top-k {5,10,16,25}, tuned thresholds (distance direction verified), alternative chunk sizes/overlap, lexical retrieval (BM25 or database full-text), hybrid reciprocal-rank fusion, multilingual cross-encoder reranking and parent-child retrieval. Change one factor at a time first; evaluate final context budget, relevance, latency, cost and per-language metrics. Use dev/validation only for tuning.
- [ ] Date-aware search: distinguish issue date, effective date, expiry and explicit supersession; historical queries resolve as-of date. Prefer applicable higher-authority policy where documented; ask committee to adjudicate conflicting rules rather than blindly choosing newest. Include conflict evidence and abstain if unresolved. No invented legal interpretation.
- [ ] Compare hosted/local/deterministic composers with same evidence and query set. Record actual provider/model/version, fallback reason, timeouts, cost and quality. Pin configurations; avoid unbounded provider retry loops and unsafe fallback providers. Approve provider privacy policy and data processing before using real docs. Use token/time budgets, circuit breakers and cache only authorized public results keyed by corpus version/language/config; never cache private answer across users. Measure cache invalidation after document revocation.
- [ ] Assess Hindi/Marathi and Romanized inputs; avoid relying on Latin-only keyword guard as universal semantic relevance. Add reviewed paraphrases, dates and domain terms; no translation that leaks private text to external services. Keep deterministic exact private results independent of LLM language quality.
- [ ] Use Ragas and existing evaluation harness; MLflow or simple run manifests for experiments, not both by default. Store plots and ablation table with accuracy/latency/cost trade-offs. Choose the simplest configuration meeting gates; don't force a reranker or new model if evidence shows no benefit.

**Gate:** Candidate improves target quality or cost/latency without regressing critical gates; heldout evaluation frozen until release checkpoint. Document chosen configuration and rollback path.

## Phase 8 — Observability, performance and operational readiness (P0/P1)

- [ ] Add request/trace IDs and structured logs with route, latency, status, model identifier, fallback reason, retrieval counts, citation validity and sanitized tool events. Use OpenTelemetry + Cloud Logging/Monitoring or one approved LLM trace tool (e.g. Langfuse) with redaction before export. No private prompt/response, token, email, flat financial value, OAuth token or meeting reason in third-party traces. Prevent high-cardinality private IDs in metrics.
- [ ] Add liveness and readiness endpoints: process running vs model/index/database ready; `/health/data` must not expose internal paths, secrets or records publicly. Configure startup probes, graceful shutdown and dependency timeouts. Benchmark ~568MB documented ONNX artefact and warm memory; prepackage/version approved model or fetch from immutable artefact storage with checksum (not unauthenticated runtime download). Measure CPU/RAM and concurrency, not just model file size.
- [ ] Load test with Locust/k6 using synthetic traffic: private/public/hybrid, admin uploads and simultaneous meetings; cold/warm startup, 25–50 concurrent pilot users, burst, soak, database pool exhaustion, provider limits, worker saturation. Set Cloud Run max instances to bound DB connections and cost; tune concurrency and memory empirically. Initial proposed targets: private p95 ≤500ms, warm public p95 ≤5s, unexpected 5xx <1%, monthly pilot availability ≥99.5%; record cold p95 separately and revise with measured baseline. Track queue age, ingestion failures, citation failure, fallback rate, denied operations, cost per successful answer, notification delivery and reconciliation backlog.
- [ ] Define runbooks: provider outage, revoked credential, data leak, bad document, wrong import, stuck task, restore, failed deployment. Alert on security anomalies/critical data errors, sustained latency/error SLO breach, queue backlog, DB capacity and budget. Minimize retention and restrict audit access. Implement service backup/restore rehearsal and incident owner/escalation.

**Gate:** Measured SLO results and dashboards; load/fault tests use isolated resources; alerts exercised; no known secret/private trace leak; budget caps and quota controls configured.

## Phase 9 — Cloud Run staging, release and CI/CD (P0)

Prefer Cloud Run for the current FastAPI service. Agent Runtime is optional after a genuine planning/tool-use component exists; do not migrate the whole product or its security boundary for a framework name.

```text
Browser (HTTPS) -> Cloud Run FastAPI API/UI
  -> auth / RBAC / session -> deterministic router -> RAG / ledger / meetings
  -> Cloud SQL PostgreSQL + pgvector (authoritative state and public vectors)
  -> Cloud Storage (versioned source PDFs and validated workbook snapshots)
  -> approved LLM APIs (public-safe inputs only)
Cloud Scheduler -> Cloud Tasks / private worker -> ingestion, calendar, notifications
Secret Manager -> authorized service identities
Cloud Logging / Monitoring -> sanitized metrics and alerts
```

- [ ] Serve existing frontend through FastAPI or approved static hosting with configured API base URL; remove localhost-only assumptions. Replace production demo account dropdown and shared passwords. Add admin document upload/version review, ingestion progress, workbook import preview, citation viewer, notification status, accessible error states and language support. Keep synthetic recruiter demo separate from real resident environment.
- [ ] Build immutable non-root container with pinned dependencies, no `.env`/credentials/real workbook/local JSON baked in. Set port from `$PORT`, listen on `0.0.0.0`, use writable temp storage only. Artifact Registry, Secret Manager, least-privilege service identities, Cloud SQL connection, bucket permissions, VPC/private connectivity where required. Use separate staging/prod projects or isolated resources, databases, identities, buckets and provider credentials. Avoid claiming free deployment; estimate Cloud SQL minimum cost, storage, egress, LLM/token and compute charges; set budgets and quotas.
- [ ] CI/CD: lint, type check, unit/integration/eval gates, security/secret/dependency scan, image scan, build/sign or attest artefact, deploy same image digest to staging, apply reviewed migration job, run smoke and e2e tests, manual approval for prod, canary/traffic splitting where compatible, rollback to prior revision. Database migrations must be backward-compatible during rollout (expand/contract), rollback tested. Use workload identity federation or approved short-lived CI credentials; avoid static cloud service account keys. Terraform or equivalent declarative infra after initial staging setup is stable.
- [ ] Before pilot: documented privacy notice and consent/authority for resident data, reviewed retention/deletion/export workflows and provider agreements, committee-approved policy authority and finance rules, backup/restore, contact verification, support process, incident response and cost ownership. Production data never in developer machines or demo by default. Restrict access to only intended users.

**Gate:** Staging end-to-end from clean deploy; release manifest, security tests, migration and rollback rehearsal, load test, all P0 gates approved. Limited synthetic demo can be public earlier if no real data, credentials or side effects; real pilot only after gates. Do not claim production-grade merely because an endpoint is online.

## Phase 10 — Optional controlled agentic expansion (P2)

Current architecture is deterministic orchestration and hybrid RAG with stateful actions; that is appropriate for sensitive operations. Introduce genuine dynamic planning only for user needs that cannot be handled cleanly by existing routing. Example: "Check my dues, explain the applicable policy, email my account summary, and help request a committee meeting." Use ADK or LangGraph if beneficial, not both initially. No rewrite of finance, authorization or meeting services.

- [ ] Expose narrow typed tools for public policy search, approved self-service display, notification request and meeting draft/submit. The trusted service resolves principal; the model must never choose tenant/flat, recipient address, role or approval status. External planner receives sanitized intent and opaque handles/status only, not private financial records, contact details or sensitive meeting reasons. Generate final private figures deterministically server-side. If safe planning cannot be guaranteed, keep workflow deterministic or local-only under approved privacy policy.
- [ ] Limit tools/steps/time/token budgets; validate arguments and preconditions; separate read from side effects; get appropriate user confirmation, then committee approval for event creation. Use durable checkpoints, clear cancellation and explicit handling of partial completion. Do not expose admin approval tools to resident planner.
- [ ] Add optional MCP server only when reusable standardized tool access is useful; bind trusted authentication/authorization at server boundary, validate caller identity and scope, restrict exposed tools. Never expose raw SQL or broad ledger access. A2A/multi-agent services only if measurable separation of responsibilities benefits product.
- [ ] Compare planner vs current router with multi-intent heldout tasks, tool trajectory constraints, latency, cost, unauthorized actions and failure recovery. Do not replace deterministic common paths if planner is less reliable. If justified, deploy only planner to Agent Runtime and keep sensitive FastAPI services on Cloud Run; pass short-lived scoped identity and enforce privacy at both boundaries. Managed memory is not necessary for financial account truth; never store sensitive ledger in external memory without explicit reviewed authorization.

**Gate:** Demonstrated benefit vs deterministic baseline, no critical privacy/action regression, bounded execution and tested rollback to original workflow. Optional: extend to multi-society pilot only after explicit tenant isolation tests for DB, retrieval, object storage, cache, sessions, jobs and admin routes.

## 11. Proposed repository changes (incremental, verify names first)

```text
backend/app/
  auth/                     # extend existing identity/RBAC
  storage/                  # new interfaces and local/cloud adapters
  db/                       # new models/session/migrations integration
  ingestion/
    extractor.py            # structured layout extraction
    evidence.py             # new canonical line/paragraph provenance
    chunker.py              # preserve evidence mapping
    pipeline.py             # staged/atomic publication and jobs
  retrieval/                # existing Chroma adapter + pgvector adapter
  chat/
    citations.py            # new schema, evidence lookup and claim checks
    composer.py             # structured cited public claims
    orchestrator.py         # preserve route/service boundaries
    llm.py                  # privacy guard + telemetry/fallback policy
  notify/                   # durable actions/outbox/reconciliation
  observability/            # sanitized logs/metrics
backend/tests/
  conftest.py               # isolated fixtures
  test_evidence.py
  test_citations.py
  test_privacy_egress.py
  test_storage_migration.py
  test_concurrency.py
  test_workflow_recovery.py
  test_tenant_isolation.py
evals/                      # versioned gold sets, scorers, judges, reports
scripts/
  build_evidence_registry.py
  build_eval_dataset.py
  run_eval.py                # extend existing
  compare_eval_runs.py
  migrate_production_data.py # dry-run and reconciliation
  import_workbook.py         # validated/approved versioned imports
  reconcile_external_ops.py
infra/                      # Cloud Run, SQL, Storage, IAM, queues, monitoring
.github/workflows/          # PR and release gates
```

These are proposed paths, not a demand to create all files or reorganize working modules at once. Extend existing functions wherever they already provide equivalent responsibilities.

## 12. Definition of done and priority summary

| Order | Phase | Dependency | Priority |
|---:|---|---|---|
| 1 | Test baseline | Current MVP | P0 |
| 2 | Evidence registry and citations | 1 | P0 |
| 3 | Eval framework and gold set | 1–2 | P0/P1 |
| 4 | Security and real authentication | 1, 3 | P0 |
| 5 | Durable storage and migration | 1–4 | P0 |
| 6 | Reliable workflows/jobs | 4–5 | P0 |
| 7 | Retrieval/model optimization | 2–6 | P1 |
| 8 | Observability and operational tests | 3–6 (instrument earlier as needed) | P0/P1 |
| 9 | Staging and production release | All P0 gates, agreed quality thresholds | P0 |
| 10 | Optional agentic expansion | Stable secure baseline | P2 |

For a portfolio release, prioritize phases 1–6, evidence viewer, evaluation report, a deployed synthetic demo and core operational gates. For a real society deployment, all P0 gates and governance checks are mandatory; agree operational SLOs and residual risk with stakeholders. Do not confuse a polished demo with a production readiness certification. Optional advanced retrieval and agent frameworks are judged by measured benefit, not number of technologies used.

## 13. Reference material

Internal baseline: `docs/03_ARCHITECTURE.md`, `04_DB_SCHEMA.md`, `05_API_RBAC_SPEC.md`, `06_RAG_INGESTION_SPEC.md`, `07_PROMPT_GUARDRAILS.md`, `08_SYNTHETIC_DATA_AND_TESTS.md`, `09_BUILD_ORDER.md`, `10_CURRENT_PROGRESS.md`, `13_FUNCTION_DEPENDENCY_TREE.md`, `README.md`, `ADMIN.md`, `DEPLOY.md`. Reconcile actual source before implementation.

External documentation (consult current versions during implementation):

- PyMuPDF layout extraction and limitations: https://pymupdf.readthedocs.io/en/latest/classes/page/text.html and https://pymupdf.readthedocs.io/en/latest/textpage.html
- Cloud Run runtime and disposable filesystem: https://docs.cloud.google.com/run/docs/overview/what-is-cloud-run
- Ragas metrics catalogue: https://docs.ragas.io/en/latest/concepts/metrics/available_metrics/

