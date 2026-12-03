# Chengyin Enterprise Knowledge v2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. If these skills are unavailable, execute the checkboxes strictly in order and stop at every stated checkpoint.

**Goal:** Create, validate, upload, parse, publish and audit a 14-document synthetic enterprise printer knowledge base using the project's real PDF/MD/TXT ingestion pipeline.

**Architecture:** Author nine final MD/TXT documents and five PDF source documents under a versioned corpus directory, render the PDF sources into polished final PDFs, then build a hash manifest. Use a tested HTTP client to authenticate as an administrator and drive the existing FastAPI → MinIO → MySQL Generation/Task → RabbitMQ Worker → parser → StructuredChunker v2 → Embedding → Elasticsearch → publication flow. Keep public/internal visibility separate and persist reproducible ingestion and smoke-test reports.

**Tech Stack:** Python 3.12, FastAPI HTTP API, httpx, ReportLab, pypdf/pdfplumber, Poppler, tiktoken, MySQL, MinIO, RabbitMQ, Elasticsearch, pytest, Ruff.

---

## Execution rules

1. Read `docs/superpowers/specs/2026-11-04-chengyin-enterprise-knowledge-v2-design.md` before changing files.
2. Do not delete, rename or overwrite an existing knowledge base.
3. Do not modify `.env`, Docker volumes, database schemas, production indexes or Git history.
4. Do not put passwords, session cookies, CSRF tokens or API Keys into files or terminal output.
5. Use `apply_patch` for source/text edits. Generated PDFs and runtime reports may be written by their owning scripts.
6. Do not claim a document uploaded, parsed or published unless the API response proves it.
7. Do not change Ground Truth merely to make retrieval pass.
8. Do not commit unless the user explicitly requests a commit.
9. Preserve all unrelated dirty-worktree changes.
10. When a checkpoint fails, stop and write the actual failure to the audit report.

## Files to create

```text
docs/knowledge/chengyin-enterprise-v2/README.md
docs/knowledge/chengyin-enterprise-v2/corpus-spec.json
docs/knowledge/chengyin-enterprise-v2/manifest.json
docs/knowledge/chengyin-enterprise-v2/public/*.md|*.txt
docs/knowledge/chengyin-enterprise-v2/internal/*.md|*.txt
docs/knowledge/chengyin-enterprise-v2/_pdf_sources/*.md
docs/knowledge/chengyin-enterprise-v2/acceptance/smoke-cases.json
output/pdf/chengyin-enterprise-v2/*.pdf
tools/chengyin_corpus/__init__.py
tools/chengyin_corpus/contracts.py
tools/chengyin_corpus/pdf_builder.py
tools/chengyin_corpus/manifest.py
tools/chengyin_corpus/upload.py
tools/chengyin_corpus/audit.py
tests/test_chengyin_corpus_contract.py
tests/test_chengyin_pdf_builder.py
tests/test_chengyin_upload.py
tests/test_chengyin_audit.py
evaluation/results/<timestamp>-chengyin-v2-ingestion.json
evaluation/results/<timestamp>-chengyin-v2-ingestion.md
```

Existing application files should not need modification. If execution discovers a genuine ingestion bug, stop and document it; do not silently expand this plan into an application refactor.

### Task 1: Freeze preflight evidence

**Files:**
- Read: `docs/superpowers/specs/2026-11-04-chengyin-enterprise-knowledge-v2-design.md`
- Read: `app/api/routes/documents_v2.py`
- Read: `app/rag/structured_chunker.py`
- Create at runtime: `evaluation/results/<timestamp>-chengyin-v2-preflight.json`

- [x] **Step 1: Record the current branch and dirty files**

Run:

```powershell
git branch --show-current
git status --short
```

Expected: record the branch and every existing modified/untracked path. Do not clean or reset them.

- [x] **Step 2: Record infrastructure status without changing it**

Run:

```powershell
docker compose ps --format json
```

Expected: JSON lines for MySQL, Elasticsearch, MinIO, RabbitMQ and checkpoint PostgreSQL. Services may be stopped at this stage.

- [x] **Step 3: Run the existing format parser tests**

Run:

```powershell
python -m pytest tests/test_document_parser.py tests/test_markdown_parser.py tests/test_text_parser.py tests/test_structured_chunker.py -q -p no:cacheprovider
```

If any named file does not exist, use `rg --files tests | rg "parser|chunk"` to find the current equivalent and record the substitution. Expected: all selected existing tests pass. If they fail, stop; do not build the corpus on an unverified parser.

- [x] **Step 4: Save preflight JSON**

Write a JSON report containing `created_at`, `branch`, `dirty_paths`, `service_status`, `parser_test_command`, `parser_test_exit_code` and `spec_path`. Do not include secrets or the contents of `.env`.

### Task 2: Create the machine-readable corpus contract

**Files:**
- Create: `docs/knowledge/chengyin-enterprise-v2/corpus-spec.json`
- Create: `tools/chengyin_corpus/__init__.py`
- Create: `tools/chengyin_corpus/contracts.py`
- Test: `tests/test_chengyin_corpus_contract.py`

- [x] **Step 1: Write a failing exact-document-set test**

The test must load `corpus-spec.json` and assert exactly 14 unique `document_id` values:

```python
EXPECTED_IDS = {
    "CY-PRD-001", "CY-MAN-100", "CY-MAN-200", "CY-MAN-300",
    "CY-SUP-001", "CY-SAL-001", "CY-ORD-001", "CY-LOG-001",
    "CY-WAR-001", "CY-RET-001", "CY-OPS-001", "CY-SLA-001",
    "CY-REL-001", "CY-GOV-001",
}
```

Also assert 10 public and 4 internal entries; final paths end only in `.pdf`, `.md` or `.txt`; all paths are relative and contain neither `..` nor drive prefixes.

- [x] **Step 2: Run the test and verify RED**

Run:

```powershell
python -m pytest tests/test_chengyin_corpus_contract.py -q -p no:cacheprovider
```

Expected: FAIL because `corpus-spec.json` or contract loader does not exist.

- [x] **Step 3: Implement immutable contract models**

In `tools/chengyin_corpus/contracts.py`, define frozen dataclasses or Pydantic models for:

```python
class DocumentSpec:
    document_id: str
    title: str
    version: str
    status: str
    effective_date: date
    owner: str
    audience: tuple[str, ...]
    visibility: Literal["public", "internal"]
    support_open: bool
    final_path: str
    source_path: str | None
    minimum_non_whitespace_chars: int
    required_section_ids: tuple[str, ...]

class CorpusSpec:
    schema_version: int
    corpus_id: str
    synthetic: bool
    knowledge_base_name: str
    knowledge_base_description: str
    documents: tuple[DocumentSpec, ...]
```

`load_corpus_spec(path)` must reject duplicate IDs, unsupported extensions, absolute paths, `..`, `support_open=true` on internal documents, missing required sections and any document count other than 14.

- [x] **Step 4: Create `corpus-spec.json`**

Encode all 14 rows from the approved design. Use the exact versions, visibility and filenames from the spec. Set minimum characters to 1,800 for MD, 1,200 for TXT and 3,000 extracted characters for PDF. List at least five required Section IDs for every document, including the three E17 IDs specified by the design.

- [x] **Step 5: Run GREEN and full contract tests**

Run:

```powershell
python -m pytest tests/test_chengyin_corpus_contract.py -q -p no:cacheprovider
python -m ruff check tools/chengyin_corpus tests/test_chengyin_corpus_contract.py
```

Expected: PASS and no lint errors.

### Task 3: Author the nine final Markdown/TXT documents

**Files:**
- Create: `docs/knowledge/chengyin-enterprise-v2/public/CY-SUP-001_耗材与配件兼容矩阵_v2.2.md`
- Create: `docs/knowledge/chengyin-enterprise-v2/public/CY-LOG-001_配送安装培训与验收规范_v1.6.md`
- Create: `docs/knowledge/chengyin-enterprise-v2/public/CY-RET-001_退换货DOA与运输损坏规则_v1.8.md`
- Create: `docs/knowledge/chengyin-enterprise-v2/public/CY-SLA-001_客服与上门服务等级_v1.5.txt`
- Create: `docs/knowledge/chengyin-enterprise-v2/public/CY-REL-001_固件版本与已知问题公告_v2.5.md`
- Create: `docs/knowledge/chengyin-enterprise-v2/internal/CY-SAL-001_报价促销与渠道规则_v1.4.md`
- Create: `docs/knowledge/chengyin-enterprise-v2/internal/CY-ORD-001_订单支付发票与退款规则_v2.0.md`
- Create: `docs/knowledge/chengyin-enterprise-v2/internal/CY-OPS-001_故障诊断维修升级与备件SOP_v3.1.md`
- Create: `docs/knowledge/chengyin-enterprise-v2/internal/CY-GOV-001_数据安全设备报废与知识治理_v1.3.txt`
- Modify test: `tests/test_chengyin_corpus_contract.py`

- [x] **Step 1: Add failing content-contract tests**

For each final text document, test:

- file exists and is UTF-8;
- non-whitespace length meets `minimum_non_whitespace_chars`;
- all common metadata labels exist;
- the exact synthetic-corpus declaration exists;
- every required Section ID appears in a heading or standalone TXT section line;
- no `TODO`, `TBD`, `待补充` or `示例内容` occurs;
- all Section IDs across the nine files are unique definitions;
- internal files include `保密级别：内部` and public files include `保密级别：公开`.

- [x] **Step 2: Run RED**

Run the contract test. Expected: FAIL listing the nine missing files.

- [x] **Step 3: Author public operational documents**

Write complete rules with these mandatory content boundaries:

- `CY-SUP-001`: model/media width, paper type, ribbon requirement, printhead and cutter compatibility; explicitly forbid NX100/NX300 printhead interchange.
- `CY-LOG-001`: delivery appointment, package inspection, installation prerequisites, training record, acceptance form, exception escalation.
- `CY-RET-001`: separate seven-day return, DOA and freight damage by evidence, time window and responsible party; reference warranty but do not duplicate it.
- `CY-SLA-001`: severity P1-P4, first-response target, remote-support target, onsite eligibility, spare-part dependency and non-guarantee of exact arrival time.
- `CY-REL-001`: NX100 1.4.x versus 1.5+ calibration, NX200 known network issue, NX300 upgrade prerequisites, rollback and escalation conditions.

At least two public Markdown documents must contain a single semantic section longer than 600 `cl100k_base` tokens so the chunk-size experiment receives a real treatment.

- [x] **Step 4: Author internal operational documents**

Write complete rules with these mandatory content boundaries:

- `CY-SAL-001`: quotation validity, approval thresholds, promotions, channel conflict, prohibited promises.
- `CY-ORD-001`: order change/cancel states, payment reconciliation, invoice types, refund triggers and idempotent operation references.
- `CY-OPS-001`: model-specific E17 triage, safety stop conditions, remote evidence checklist, escalation, parts reservation and closure verification.
- `CY-GOV-001`: log redaction, customer data minimization, device secure erase, disposal proof, document owner/review/supersession process.

At least `CY-OPS-001` must contain a section longer than 600 tokens and must never state that an internal procedure is customer-visible.

- [x] **Step 5: Run GREEN**

Run contract tests and Ruff. Expected: all text-document checks pass.

### Task 4: Author PDF sources and build five polished PDFs

**Files:**
- Create: `docs/knowledge/chengyin-enterprise-v2/_pdf_sources/CY-PRD-001.md`
- Create: `docs/knowledge/chengyin-enterprise-v2/_pdf_sources/CY-MAN-100.md`
- Create: `docs/knowledge/chengyin-enterprise-v2/_pdf_sources/CY-MAN-200.md`
- Create: `docs/knowledge/chengyin-enterprise-v2/_pdf_sources/CY-MAN-300.md`
- Create: `docs/knowledge/chengyin-enterprise-v2/_pdf_sources/CY-WAR-001.md`
- Create: `tools/chengyin_corpus/pdf_builder.py`
- Test: `tests/test_chengyin_pdf_builder.py`
- Generate: `output/pdf/chengyin-enterprise-v2/*.pdf`

- [x] **Step 1: Mark the PDF artifact operation exactly once**

Immediately before the first PDF authoring command, run:

```powershell
node container_tools/mark_artifact_operation_started.mjs --operation-kind create --expected-output-count 5 --output-format pdf
```

Expected: exit code 0. If the repository runtime places `container_tools` elsewhere, locate the bundled script; do not silently skip the marker.

- [x] **Step 2: Write failing builder tests**

Tests must verify:

- Chinese font discovery checks known Windows fonts and fails with a clear message if none exists;
- builder rejects missing required metadata and duplicate Section IDs;
- one minimal source renders a valid PDF with at least one page;
- extracted text contains document ID, version and synthetic declaration;
- final builder output paths are restricted to `output/pdf/chengyin-enterprise-v2`.

- [x] **Step 3: Run RED**

Expected: FAIL because `pdf_builder.py` is absent.

- [x] **Step 4: Implement the ReportLab builder**

Implement four functions with these exact call signatures and responsibilities:

| Function signature | Responsibility |
|---|---|
| `discover_chinese_font() -> Path` | Return a verified readable CJK font path or raise `RuntimeError` with the checked paths. |
| `parse_pdf_source(path: Path) -> PdfDocument` | Parse metadata, headings, paragraphs, lists and Markdown tables; reject missing contract fields and duplicate Section IDs. |
| `build_pdf(document: PdfDocument, output: Path, font_path: Path) -> Path` | Restrict output to the approved directory, render the complete PDF and return the resolved output path. |
| `extract_pdf_contract(path: Path) -> ExtractedPdfContract` | Reopen the PDF and return page count, extracted metadata, Section IDs, text length and synthetic declaration presence. |

The layout must use A4, 20-24 mm margins, a cover page, generated contents list, repeated header/footer, page numbers, paragraph wrapping, `Table`/`Paragraph` cells and consistent heading styles. Use ASCII hyphens in generated PDF strings. Fail rather than produce a PDF with missing metadata or Section IDs.

- [x] **Step 5: Author complete PDF sources**

Mandatory content:

- `CY-PRD-001`: selection decision tree, comparison table, workload, connectivity, environment, recommended/non-recommended scenarios.
- `CY-MAN-100`: setup, media path, calibration, cleaning, E17 cover fault, maintenance schedule, user-safe actions.
- `CY-MAN-200`: Ethernet/Wi-Fi setup, address conflict, printhead thermal protection E17, admin boundary, network diagnostics.
- `CY-MAN-300`: enterprise deployment, queue/access control, sensor calibration E17, audit logs, secure decommission prerequisites.
- `CY-WAR-001`: warranty periods, proof requirements, covered/excluded cases, consumables, transfer, extended service, claim workflow and prohibited promises.

Each source must contain at least six stable Section IDs and enough original prose to meet the extracted character minimum without repetition.

- [x] **Step 6: Generate the five final PDFs**

Run the module's build-all command. Expected: exactly five PDFs with stable names and no extra upload candidates.

- [x] **Step 7: Render and inspect every page**

Use `pdfinfo` and `pdftoppm -png` for every PDF, placing temporary PNGs under `tmp/pdfs/chengyin-enterprise-v2/<document-id>/`. Inspect all rendered pages for overflow, overlap, black squares, broken tables and bad page breaks. Fix the builder/source, regenerate and rerender after any defect.

- [x] **Step 8: Verify extracted contracts**

Use pypdf or pdfplumber to assert all required Section IDs and metadata exist in final PDF text. Expected: 5/5 pass.

### Task 5: Build manifest, README and smoke cases

**Files:**
- Create: `tools/chengyin_corpus/manifest.py`
- Create: `docs/knowledge/chengyin-enterprise-v2/manifest.json`
- Create: `docs/knowledge/chengyin-enterprise-v2/README.md`
- Create: `docs/knowledge/chengyin-enterprise-v2/acceptance/smoke-cases.json`
- Test: `tests/test_chengyin_corpus_contract.py`

- [x] **Step 1: Add failing manifest tests**

Assert manifest contains exactly the 14 final files, SHA256 matches current bytes, no `_pdf_sources` path is uploadable, declared visibility equals corpus spec, and every declared Section ID is extractable from the final file.

- [x] **Step 2: Implement deterministic manifest generation**

`python -m tools.chengyin_corpus.manifest build` must sort documents by `document_id`, calculate hashes from final bytes and write UTF-8 JSON with a trailing newline. `validate` must be read-only and fail on drift.

- [x] **Step 3: Write corpus README**

Document synthetic provenance, directory layout, public/internal behavior, build/validate commands, upload command, limitations and the rule that measured results are real but business data is synthetic.

- [x] **Step 4: Create 12 smoke cases**

Each JSON object must have:

```json
{
  "case_id": "KBV2-RET-001",
  "query": "设备签收时外箱破损，应该走七日退货还是运输损坏流程？",
  "mode": "admin_kb_search",
  "top_k": 5,
  "required_evidence_groups": [["CY-RET-001-S3"]],
  "forbidden_document_ids": [],
  "reason": "运输损坏必须按签收证据和承运责任处理。"
}
```

Include the 12 categories in design section 13. At least two cases require two evidence groups and at least two customer-mode cases forbid `CY-OPS-001`, `CY-ORD-001`, `CY-SAL-001` and `CY-GOV-001`.

- [x] **Step 5: Build and validate**

Run manifest build, manifest validate, contract tests and Ruff. Expected: all pass.

### Task 6: Prove chunking parameters create different source chunks

**Files:**
- Create: `tools/chengyin_corpus/audit.py`
- Test: `tests/test_chengyin_audit.py`

- [x] **Step 1: Write a failing controlled-chunking test**

Load final MD/TXT files through the project's real `MarkdownDocumentParser` and `PlainTextDocumentParser`. Run `StructuredChunker(500, 80)` and `StructuredChunker(300, 50)`. Assert both use the same document set and parser output, but their ordered chunk-text fingerprints differ.

- [x] **Step 2: Run RED**

Expected: FAIL because the audit helper is missing. If it passes before implementation by directly using project types, keep the assertion and add a failing test for the planned report schema.

- [x] **Step 3: Implement pure offline chunk audit**

Return per-config document count, chunk count, min/mean/max tokens, corpus SHA256 fingerprint and per-document counts. The audit must not call Embedding, MySQL or Elasticsearch.

- [x] **Step 4: Run GREEN**

Expected: fingerprints differ and both runs contain zero empty chunks.

### Task 7: Implement an idempotent, tested API upload client

**Files:**
- Create: `tools/chengyin_corpus/upload.py`
- Test: `tests/test_chengyin_upload.py`

- [x] **Step 1: Write MockTransport tests before implementation**

Cover:

- login sends JSON with same-origin `Origin`;
- client reads `business_csrf` cookie and mirrors it to `X-CSRF-Token` on writes;
- exact-name existing KB is reused; zero matches creates one; multiple matches fail;
- all 14 files use multipart upload and returned document IDs are recorded;
- duplicate hash responses are treated as idempotent reuse;
- parse is requested once for documents without a published active run;
- polling accepts only published SUCCESS and stops on FAILED/CANCELED/timeout;
- only the ten public document IDs receive `{"open": true}`;
- internal documents never receive an open request;
- no DELETE request exists in the client;
- passwords/cookies are absent from exceptions and reports.

- [x] **Step 2: Run RED**

Expected: FAIL because upload client is absent.

- [x] **Step 3: Implement CLI and client**

Expose:

```powershell
python -X utf8 -m tools.chengyin_corpus.upload dry-run
python -X utf8 -m tools.chengyin_corpus.upload apply --wait --open-public
```

Read:

```text
CHENGYIN_API_BASE_URL=http://127.0.0.1:8001
CHENGYIN_ADMIN_USERNAME
CHENGYIN_ADMIN_PASSWORD
```

`dry-run` validates corpus/manifest and checks `/health/ready` without authenticating or writing. `apply` logs in, creates/reuses the exact KB, uploads, starts parsing, polls at bounded intervals, opens public docs and writes a redacted result object. Set a per-request timeout and an overall ingestion timeout; do not retry non-idempotent writes unless the API response proves safe reuse.

- [x] **Step 4: Run GREEN and security scan**

Run tests and:

```powershell
rg -n "CHENGYIN_ADMIN_PASSWORD|business_session|business_csrf" docs output evaluation/results
```

Expected: no secret values. Variable/cookie names in source code are allowed; actual values in artifacts are not.

### Task 8: Start dependencies and execute real ingestion

**Files:**
- Runtime output only; do not edit application configuration.

- [x] **Step 1: Start existing infrastructure**

Run:

```powershell
docker compose up -d
docker compose ps
```

Expected: MySQL, Elasticsearch, MinIO and RabbitMQ healthy. If not healthy, stop and report the service; do not recreate volumes.

- [x] **Step 2: Verify schema and configuration**

Run:

```powershell
python -X utf8 -m app.cli.business_schema check
```

Expected: schema valid. Do not apply migrations without separate user approval.

- [x] **Step 3: Start API with background ingestion services**

Use the existing local configuration and start Uvicorn. On Windows background launch, use `Start-Process` with `-WindowStyle Hidden` and redirect stdout/stderr to explicit log files under `tmp/`. Do not start a second standalone Worker when `RUN_BACKGROUND_SERVICES=true`.

- [x] **Step 4: Obtain credentials without persisting them**

Pause for the user to set `CHENGYIN_ADMIN_USERNAME` and `CHENGYIN_ADMIN_PASSWORD` in the current process or enter them interactively. Never print their values and never read unrelated secret files.

- [x] **Step 5: Run dry-run**

Expected: corpus valid, 14 upload candidates, API ready, no writes performed.

- [x] **Step 6: Run apply**

Run the upload command with `--wait --open-public`. Expected: exact KB name returned, 14 document IDs, 14 published run IDs, ten public toggles and four closed internal documents.

- [x] **Step 7: Stop on any failed Generation**

If one document fails, preserve all responses and logs, do not delete the KB, do not mark incomplete documents open and do not rerun blindly. Record the task error and wait for diagnosis.

### Task 9: Produce the ingestion audit report

**Files:**
- Modify: `tools/chengyin_corpus/audit.py`
- Test: `tests/test_chengyin_audit.py`
- Generate: `evaluation/results/<timestamp>-chengyin-v2-ingestion.json`
- Generate: `evaluation/results/<timestamp>-chengyin-v2-ingestion.md`

- [x] **Step 1: Add failing API-audit tests**

With MockTransport fixtures, require the report to contain corpus ID, KB ID, document/run IDs, versions, hashes, visibility, publication status, per-document chunk statistics, totals, PDF page counts, offline chunk fingerprints and redacted failures.

- [x] **Step 2: Implement read-only audit collection**

Use GET knowledge base/doc/status/chunks endpoints. Calculate token counts with `cl100k_base`. Assert:

- 14 active documents;
- every manifest hash maps to one document;
- 14 published generations;
- no empty chunks;
- public/internal support flags equal spec;
- totals equal sum of per-document values.

- [x] **Step 3: Generate JSON and Markdown reports**

The Markdown report must summarize results and link each failed invariant to raw JSON fields. Never omit failed rows.

### Task 10: Execute 12 retrieval smoke cases

**Files:**
- Modify: `tools/chengyin_corpus/audit.py`
- Test: `tests/test_chengyin_audit.py`

- [x] **Step 1: Add grader tests**

Reuse the evidence-group semantics of `evaluation/rag/graders.py`: every group must have at least one matching Section ID. Also fail when a forbidden document ID appears.

- [x] **Step 2: Run admin KB-scoped cases**

Call `/api/v1/search` with the new `knowledge_base_id` and `top_k=5`. This verifies only the new corpus and may include internal documents when the case expects them.

- [x] **Step 3: Run customer-mode access cases**

Authenticate as a normal customer and call `/api/v1/support/knowledge/search`. Assert no forbidden internal document ID/title is returned. Because this endpoint can search other open knowledge bases, customer-mode Ground Truth must use unique v2 Section IDs and the report must record every returned source.

- [x] **Step 4: Persist real failures**

Write case query, ranked results, matched/missing groups, forbidden hits, latency and pass/fail into both reports. Do not rewrite expected IDs after seeing results.

### Task 11: Final verification and handoff

**Files:**
- Read all created corpus/tool/test/report files.

- [x] **Step 1: Run focused tests**

```powershell
python -m pytest tests/test_chengyin_corpus_contract.py tests/test_chengyin_pdf_builder.py tests/test_chengyin_upload.py tests/test_chengyin_audit.py -q -p no:cacheprovider
```

Expected: all pass.

- [x] **Step 2: Run relevant existing regression tests**

```powershell
python -m pytest tests/test_markdown_parser.py tests/test_text_parser.py tests/test_structured_chunker.py tests/test_retrieval_api.py tests/test_support_knowledge.py -q -p no:cacheprovider
```

Use current equivalent filenames if the repository has renamed them; record exact command and result.

- [x] **Step 3: Run quality checks**

```powershell
python -m ruff check tools/chengyin_corpus tests/test_chengyin_*.py
python -m compileall -q tools/chengyin_corpus
git diff --check
python -X utf8 -m tools.chengyin_corpus.manifest validate
```

Expected: all exit 0.

- [x] **Step 4: Verify acceptance checklist from evidence**

Read the design section 14 and mark each item passed/failed with a JSON field or command result. A partially completed ingestion is not complete.

- [x] **Step 5: Produce handoff summary without committing**

Report:

- files created/modified;
- KB ID and 14 document/run IDs;
- PDF page counts;
- total and per-document chunks;
- public/internal counts;
- 500/80 versus 300/50 fingerprints;
- 12 Smoke Case results;
- exact test/lint commands;
- unresolved failures;
- confirmation that old KBs were not changed.

Do not commit, push, merge or delete runtime data unless the user separately requests it.

## Review checkpoints for the user or a later reviewer

After DeepSeek execution, review in this order:

1. `git status --short` against the preflight dirty-path list.
2. `corpus-spec.json` versus the approved design document list.
3. `manifest.json` hashes versus final bytes.
4. All final documents for metadata, disclaimer, Section IDs and business consistency.
5. Rendered PDF PNGs for visual defects.
6. Upload report for real API document/run IDs and publication evidence.
7. MySQL/ES through read-only APIs for document and Chunk counts.
8. Public/internal support flags and customer leakage results.
9. Smoke Case ranked evidence without changing Ground Truth.
10. Focused tests, existing regression tests, Ruff, compileall and `git diff --check`.

Only after all ten reviews pass should the corpus be treated as complete and used to expand the formal evaluation Dataset.

