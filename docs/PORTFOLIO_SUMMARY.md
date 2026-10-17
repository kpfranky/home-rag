# Home RAG — portfolio summary

Repository: https://github.com/kpfranky/home-rag

## CV: AI Engineer

**Home RAG — Local Document Question Answering | Python, Docker, Ollama, multilingual E5**

- Built a local pipeline from scanned PDFs through OCR, document normalization and embedding retrieval to answers with page references and exact source quotes.
- Implemented evidence-first answering, deterministic table-row extraction, source validation and explicit refusal when direct evidence is unavailable.
- Added a browser interface, JSON audit exports, 153 passing automated tests and a 15-case real-model regression suite with documented semantic limitations.

## CV: AI Consultant / Forward-Deployed AI

**Home RAG — Evidence-Based Search over Scanned Documents**

Developed a working local demonstrator for querying scanned books and publications. Connected document preparation, retrieval, evidence selection and a browser interface; defined acceptance checks and documented tradeoffs in traceability, answer quality and latency. Replaced free-form final synthesis with original source passages after evaluation exposed answers that changed the meaning of authentic evidence.

## Short project description

Home RAG turns scanned documents into a local question-answering workflow with inspectable evidence. It combines OCR, multilingual embeddings, local model-based evidence selection and deterministic table answers. A browser interface exposes citations, original quotes and JSON results. The public repository includes a synthetic interface demo that runs with Python alone; the full RAG pipeline requires prepared local documents, models and Docker.

## Evidence and scope

- 153 automated tests passed; this is a code-test count, not a count of real-model quality cases.
- The 15-case real-model suite completed with zero execution errors and zero lexical-check alerts. Manual review still found extra contextual evidence in L02; no general accuracy percentage is claimed.
- Fresh-clone acceptance covers the synthetic interface demo. It does not establish reproducibility of real-index mode without private source data and provisioned models.
- The current interface is Polish. Bilingual query/answer translation and hosted deployment are future work.
