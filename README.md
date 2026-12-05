# Home RAG Public

[Try Wiednik PL/EN](https://wiednik-demo.57element.com/) with European Court of Auditors Special Report 28/2023.

Home RAG is a local document question-answering project built around scanned books and publications. It connects OCR and document structure processing to multilingual retrieval, evidence selection with a local model, deterministic table answers, and a browser interface with exact source quotes.

This repository owns the public demo UI and documentation. It is also the intended home for the demo deployment configuration and approved public corpus. Shared runtime updates come one way from a pinned revision of the separate `home-rag` development repository.

For the real local pipeline, the default is **evidence-first**: text answers reproduce selected source passages; supported table answers preserve the original column names and cell values. The model does not write a final free-form synthesis in this mode.

![Wiednik with English selected for the interface, ECA report edition and answer. The response shows a rise from 23.5% to 41.8%, with a verbatim quote from PDF page 18.](docs/images/wiednik-chg01-en.png)

*English edition, PDF page 18. Local replay of the saved CHG01 VPS validation result.* [ECA attribution](docs/ETO_ATTRIBUTION.md)

## Available now — local synthetic interface demo

![Home RAG synthetic interface demo showing a table answer and its expanded source](docs/images/home-rag-demo-table.png)

*Synthetic interface demo: a predefined table answer with its source expanded. No LLM is invoked in this mode; the displayed time is not an inference benchmark.*

From the repository root, with **Python 3.11+ on macOS or Linux**:

```bash
python3 scripts/serve_ui.py --demo
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). Choose an example and click **Zapytaj**. The interface is in Polish.

This demo needs no Python packages, Docker, model downloads, scans or embeddings. It uses a synthetic document and predefined responses selected by keywords. **It demonstrates the interface and result format, not LLM inference or retrieval quality.** The UI explicitly labels synthetic mode.

| Interface demo | Real local pipeline |
| --- | --- |
| `python3 scripts/serve_ui.py --demo` | `pipenv run python scripts/serve_ui.py` |
| Synthetic content and predefined responses | Your prepared local document index |
| No model or Docker required | Offline embedding container and local Ollama |
| UI walkthrough | Retrieval and evidence-based answers |

## What you can inspect

- A question and its current processing stage.
- Answers with clickable source identifiers.
- PDF-page references, section context, and expandable exact quotes.
- Separate PDF-page numbers and unverified printed-page labels from OCR.
- An explicit refusal when no direct evidence is selected.
- The original answer JSON and local execution logs.
- The last execution restored after a page refresh while the same server is running.

The server runs on loopback and handles one question at a time. Each question is independent; this version does not maintain conversational memory.

## Architecture

```mermaid
flowchart TD
  S[Scanned PDFs] --> O[OCR and document extraction]
  O --> C[Reviewed metadata and chunks]
  C --> E[Local E5 embedding index]
  U[Browser or CLI question] --> R[Retrieval from the local index]
  E --> R
  R --> T[Explicit table-row lookup]
  R --> L[Local model selects direct evidence]
  T --> A[Source values or verbatim quotes]
  L --> A
  A --> U
```

The preparation workflow preserves provenance and distinguishes automated extraction from reviewed corrections. Retrieval validates index/report consistency. For explicit table questions, matching row labels are preferred before cosine ranking. For text questions, the model selects evidence IDs and separates direct evidence from context; the program resolves those IDs to original quotes. Unsupported selections are rejected by structural validation, while semantic relevance remains model judged.

**The engineering tradeoff:** the earlier two-stage generator could cite an authentic passage while changing its meaning. Evidence-first removes free-form final synthesis from the default path. It produces longer, less polished answers, but the answer text can be inspected directly against the source. The older two-stage mode remains available for comparison.

## Use your real local index

The implemented development environment uses Python 3.11.11 with Pipenv, Docker, multilingual E5-small embeddings and Ollama with `qwen3.5:4b`.

Real mode requires a prepared index, its `embedding_report.json`, the local embedding model cache and Docker image `home-rag-embedding:0.1.0`. Ollama must be reachable at `http://127.0.0.1:11434` with the requested model installed. The default index directory is `data/pages/sample_book_100_ocr/table_v010`.

A fresh clone can run the interface demo immediately. It does not include the source book, scans, model weights or prepared private index needed for real mode. See the detailed project documents below for the processing stages; the UI does not ingest PDFs itself.

With that environment and index already prepared:

```bash
pipenv run python scripts/serve_ui.py
```

Or ask from the CLI:

```bash
pipenv run python scripts/ask.py "Your question about the indexed document"
```

Use `--index-dir` to select another prepared index inside the project. The UI and CLI default to `evidence-first`; `ask.py --answer-mode two-stage` selects the previous generator. Run each command with `--help` for configuration options.

After local models and images are provisioned, the default query path uses local services. Embedding containers run with network access disabled. Initial dependency/model setup may require downloads.

## Historical validation results

The backend checkpoint on **2026-10-12** had **145 passing code tests**. Its 15-case regression suite completed with **0 execution errors and 0 lexical-check alerts**. The cases cover text, signatures, lists, table values, paraphrases and out-of-scope refusals.

Manual review found a remaining selection issue: L02 included the correct direct quote plus an extra contextual quote that did not establish the requested classification. Zero lexical alerts therefore does **not** mean perfect evidence selection or general accuracy. The suite is small and was reused during development.

On **2026-10-16**, browser acceptance on the developer's Mac confirmed:

| Real-index scenario | Observed end-to-end time | Acceptance result |
| --- | ---: | --- |
| Table-row answer | 13.8 s | Correct values, column labels and cited row |
| Text answer | 80.4 s | Correct original quote and PDF page |
| Out-of-scope question | 53.0 s | Refusal with no stale sources |

JSON download, restoring a completed execution after refresh, and restoring an execution still in progress were also checked. All three synthetic-demo examples were reviewed in the browser. These times are observations from individual local runs, including startup work, not a model benchmark.

The developer recorded **153 passing tests** on 2026-10-16, including eight UI HTTP/process tests. These code tests cover software behavior. To verify your checkout:

```bash
pipenv run python -m unittest discover -s tests -p 'test_*.py' -v
```

Run the real-model regression suite separately, after preparing the local stack:

```bash
pipenv run python scripts/evaluate_rag.py
```

See the [backend checkpoint](docs/evaluation/evidence_first_2026-10-12.md) and [UI acceptance record](docs/UI_ACCEPTANCE.md) for scope and limitations.

The developer also confirmed the three synthetic examples, source expansion and JSON download from a fresh public GitHub clone on 2026-10-16, using only Python without Docker or Ollama.

## Current limits

- Evidence selection can include contextual quotes or miss useful passages; exact-quote checks do not prove semantic relevance.
- Verbatim passages can be lengthy, repetitive, and contain adjacent information beyond the requested fact.
- Table-row matching uses a limited heuristic for Polish inflections, not a full language parser.
- The evaluated table coverage is limited. Charts and the remaining unreviewed tables are not validated by this checkpoint.
- OCR can affect text and printed-page labels. PDF-page references remain separately visible.
- The UI does not upload/index documents, open original PDF scans, provide persistent history across server restarts, or serve multiple concurrent users.

## Wiednik PL/EN — public demo

[Open the Wiednik demo](https://wiednik-demo.57element.com/). It covers
European Court of Auditors Special Report 28/2023 on public procurement
in the EU. Choose the interface language, report edition and answer
language independently. Quotes stay in the language of the selected
edition and cite its PDF pages.

<details>
<summary>Show the Polish CHG01 screenshot</summary>

![Wiednik with Polish selected for the interface, ECA report edition and answer. The response shows an increase of 18.3 percentage points, with a verbatim quote from PDF page 21.](docs/images/wiednik-chg01-pl.png)

*Polish edition, PDF page 21. Local replay of the saved CHG01 VPS validation result.* [ECA attribution](docs/ETO_ATTRIBUTION.md)

</details>

The server retrieves passages locally from the selected edition using
E5. It sends your question and retrieved report excerpts to OpenAI for
evidence selection, including when you run the hybrid demo on loopback.
Sending a question requires access to OpenAI. Keep confidential and
personal information out of questions.

The VPS smoke test passed **12/12** on December 5, 2026. It covered a
percentage-point change, a country list and a missing-data refusal in
all four edition and answer-language combinations. A separate local
offline run passed **123 tests** across the imported runtime, public UI
and synthetic demo. A browser check after the HTTPS cutover exercised
the language controls without submitting a question.

The demo covers one report in two editions. The smoke results apply to
the selected cases. Answer quality depends on the retrieved passages
and evidence selection. The indexes, embedding reports and E5 model
are provisioned separately. The operator approved using the EN edition
in the public demo. Distribution of the full EN index and embedding
report remains pending.

[Polish deployment and rollback guide](docs/WIEDNIK_VPS.md) ·
[Local PL/EN setup and validation](docs/WIEDNIK_LOCAL_PL_EN.md) ·
[ECA attribution](docs/ETO_ATTRIBUTION.md)

## Documentation

| Topic | Document |
| --- | --- |
| UI setup and operation | [README_UI.md](README_UI.md) |
| Repository walkthrough | [GitHub demo guide](docs/GITHUB_DEMO.md) |
| UI acceptance | [UI_ACCEPTANCE.md](docs/UI_ACCEPTANCE.md) |
| Portfolio and CV summary | [PORTFOLIO_SUMMARY.md](docs/PORTFOLIO_SUMMARY.md) |
| Query orchestration | [README_ask.md](README_ask.md) |
| Evidence-first answers | [README_evidence_first.md](README_evidence_first.md) |
| Regression evaluation | [README_evaluation.md](README_evaluation.md) |
| Table review and corrections | [README_table_reviews.md](README_table_reviews.md) |
| Printed-page metadata | [README_page_metadata.md](README_page_metadata.md) |

## Historical experiments and delivery notes

Numbered and fix-specific READMEs record instructions and results for earlier revisions. Use the local interface instructions above to run this checkout.

Generated execution files live under `data/runs/` and evaluation outputs under `data/evaluations/`. Keep private source documents and generated run data out of the public repository. The synthetic interface demo provides a shareable walkthrough without distributing the source book.
