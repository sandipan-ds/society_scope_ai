# RAG and Ingestion Specification

## Purpose

This document defines how public and society documents are ingested, indexed, retrieved, and used in answers.

## Core principle

Use RAG only for:

- generic housing knowledge
- society-specific documents

Do not store member-private data in vector embeddings.

## Document categories

### Generic housing knowledge
Examples:
- housing bylaws
- visitor policy
- parking rules
- pet policy
- maintenance norms

### Society-specific knowledge
Examples:
- AGM minutes
- circulars
- notices
- maintenance updates
- water outage notices
- lift repair announcements
- vendor information

## Supported file inputs for MVP

- PDF
- TXT
- Markdown

Optional later:
- DOCX
- scanned PDFs with OCR

## Ingestion pipeline

```text
Upload document
-> parse text
-> clean text
-> split into chunks
-> attach metadata
-> generate embeddings
-> store vectors
-> save metadata + ingestion job status
```

## Parsing rules

- Extract readable text from each document
- Preserve page number when possible
- Remove obvious repeated headers/footers if they hurt retrieval
- Keep a copy of original file metadata

## Chunking strategy

Implemented configuration (`app/ingestion/chunker.py`):

- chunk size: ~600 tokens (`2,400` chars at ~4 chars/token)
- overlap: ~80 tokens (`320` chars)
- section-aware splitting: markdown headings are never merged across sections, keeping each chunk topically focused

## Metadata schema for each chunk

Each chunk stored in Chroma (`society_docs_m3`) includes:

- `document_id`
- `title`
- `document_type`
- `source_file`
- `issue_date`
- `chunk_index`
- `society_name`
- `applicable_role`

## Vector storage & embeddings

- **Local MVP:** Persistent Chroma (`data/chroma/`, collection `society_docs_m3`, cosine space).
- **Embeddings:** Local **`BGE-M3 int8`** ONNX (`data/models/bge-m3-int8/`, 1024-dim multilingual, torch-free via `onnxruntime` + `tokenizers`), supporting English, Hindi, and Marathi queries and documents in one vector space (`embedding_num_threads=1` at runtime for determinism).

## Retrieval strategy

- **Semantic retrieval:** Top-`k` (`DEFAULT_TOP_K = 16`) filtered by `MAX_DISTANCE = 0.55`.
- **Domain guard:** `composer.py` verifies distinctive question-keyword overlap against retrieved chunks (for Latin-script queries) and blocks explicit off-topic requests (`guardrails/__init__.py`) before reaching the LLM.
- **Date-aware latest-document retrieval:** For queries asking about latest meetings, document updates, or named `Month Year` meetings (e.g. `"June 2026 AGM"`), `search.get_latest_documents_chunks()` sorts `documents.json` by `issue_date` descending and loads ordered chunks directly by `document_id`.

## Retrieval routes

### Public route
Uses vector retrieval (or date-aware document retrieval for latest-update queries) only. Pure greetings are answered without RAG.

### Private route
Uses the Excel workbook (and `meeting_requests.json` for meeting requests) only — never sent to external LLMs.

### Hybrid route
Uses vector retrieval plus scoped workbook summary.

## Query classification expectations

Classify each query as:

- public
- private
- hybrid
- refused/unsupported

### Examples

Public:
- What are the visitor timings?
- What did the last notice say about parking?

Private:
- What are my dues?
- Show my complaint status.

Hybrid:
- What late fee applies to my unpaid dues?
- Did I miss any notice relevant to my flat?

## Retrieval parameters

Current defaults (`app/retrieval/search.py`):

- `DEFAULT_TOP_K = 16` (wide enough that the Maharashtra Co-operative Societies Act does not crowd out shorter policy/notice chunks)
- `MAX_DISTANCE = 0.55` (calibrated for `BGE-M3 int8` via `scripts/measure_threshold.py`)
- deterministic fallback message (`citations: []`) when no chunk passes the distance/domain check

## Prompt assembly inputs

For public answers, prompt context includes:

- user question
- top retrieved chunks (`chunks[:6]`) formatted with `[Title | Issue Date: YYYY-MM-DD]`
- `PUBLIC_PROMPT_SYSTEM` strict grounding instructions

For hybrid answers, the deterministic composer combines:

- scoped workbook `private_summary` (`"Your account: ..."`)
- extracted policy sentences + citation (`"Society rule: ..."`)

## Citation rules

For document-backed answers:

- cite `{document_id, title, document_type, issue_date}` from retrieval metadata
- never fabricate citations (citations are stripped whenever an answer contains `"could not find"`)

For private workbook answers:

- do not pretend workbook rows are document citations (`citations: []`)
- format as personal account information without fake references

## Failure handling

### Weak retrieval
If retrieval is weak:
- return a cautious answer
- say the relevant document could not be confidently found
- avoid hallucination

### Empty retrieval
If no result is found:
- say no relevant document was found
- suggest rephrasing or checking uploaded documents

### Ingestion failure
- mark ingestion job as failed
- store error message
- surface status to admin endpoint

## Document versioning guidance

If a notice or policy is re-uploaded:

- preserve version metadata
- prefer the latest valid version in retrieval
- optionally archive superseded versions

## Current official corpus (12 PDFs)

Registered via `scripts/register_docs.py` across 4 folders (`400` chunks in `society_docs_m3`):

- `data/soc_rules/` (5 policy PDFs: Vendor Contacts, Managing Committee Contacts, Parking, Pet, Visitor)
- `data/mah_housing_soc_rules/` (1 statutory PDF: Maharashtra Co-operative Societies Act, 1960)
- `data/mins_of_meeting/` (3 PDFs: AGM Sep 2025, GBM Mar 2026, AGM Jun 2026)
- `data/notices/` (3 PDFs: Festival Circular, Lift Maintenance, Water Supply Interruption)

## Coding agent notes

- Keep ingestion scripts separate from API handlers where possible
- Make chunk metadata visible for debugging
- Add local scripts for re-ingestion and reset
- Build retrieval in a way that can later swap vector providers
