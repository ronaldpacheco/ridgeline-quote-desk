# Ridgeline Quote Desk

POC of an adapter-based RFQ processor: incoming requests (email text, PDF, Excel, photo) are normalized by an LLM, validated, matched to Ridgeline parts (part-number lookup first, hybrid RAG as fallback), checked by an LLM quality gate, quoted on a fixed template, and held for quote-desk review.

## Repository

https://github.com/ronaldpacheco/ridgeline-quote-desk

## How to Run

Prerequisites: [uv](https://docs.astral.sh/uv/) and the `claude` CLI logged in to a Claude plan (or `CLAUDE_CODE_OAUTH_TOKEN` from `claude setup-token` in `.env`). LLM calls go through `claude -p`, so they use plan usage, not per-token billing; `ANTHROPIC_API_KEY` is stripped from the CLI's environment so it can't fall back to API billing.

```bash
uv sync                       # install (Python >= 3.11)
uv run pytest                 # 41 offline tests (fake LLM, in-memory vector store)

uv run rfq setup-vsi          # 0  build the product vector index in .vsi/ (first run downloads ~100 MB of ONNX models)
uv run rfq run                # 1-8 full pipeline over data/rfqs -> outputs/, review/
uv run rfq evaluate           # score outputs/ against data/answer_key -> evaluation/results.json
```

The `claude-opus-5-5` model id in `config.yaml` needs `claude` CLI 2.1.280 or newer (`claude update`).

Every stage is its own entrypoint. Stages read and write the pipeline context as JSON, so you can run and inspect them one at a time:

```bash
uv run rfq trigger --only rfq_01_email -o /tmp/1.json   # 1 trigger: incoming request -> raw text
uv run rfq extract     -i /tmp/1.json -o /tmp/2.json    # 2 LLM -> normalized dict
uv run rfq validate    -i /tmp/2.json -o /tmp/3.json    # 3 pydantic + critical values -> review/
uv run rfq search      -i /tmp/3.json -o /tmp/4.json    # 4 part number -> catalog / cross-reference
uv run rfq rag         -i /tmp/4.json -o /tmp/5.json    # 5 hybrid search + rerank + LLM (unmatched lines only)
uv run rfq pre-review  -i /tmp/5.json -o /tmp/6.json    # 6 LLM pass/fail per line vs the raw RFQ
uv run rfq build-quote -i /tmp/6.json -o /tmp/7.json    # 7 quote on templates/quote.md
uv run rfq hold-review -i /tmp/7.json                   # 8 outputs/<rfq>.json + outputs/quotes/<rfq>.md
```

Human review loop: flagged files land in `review/<rfq_id>.<stage>.json`. Edit the `extracted` block, then run `uv run rfq resubmit review/<rfq_id>.validate.json`. A file can be flagged at most `review.max_flags` (2) times. After that the packet goes to `review/manual/` and resubmission is refused.

## Approach

### Architecture

- **Registries + adapters.** Every external dependency is an adapter that registers itself under a key (`registry.py`). `config.yaml` picks the adapter, and the trigger stage picks the document loader from the file's magic bytes. Adding a format (e.g. `.docx`) or a source (SFTP, webhook) means writing one class with no pipeline edits.

  | Family | POC adapter | Swap-in for production |
  |---|---|---|
  | Trigger | `local_dir` (data/rfqs) | webhook / SFTP / mailbox |
  | Loaders | txt, pdf (pdfplumber), xlsx (openpyxl), image (vision LLM) | OCR service, .docx, .eml with attachments |
  | Reference data | `csv` (products, cross_reference, customers) | ERP / Postgres |
  | LLM | `claude_cli` (`claude -p --json-schema`, plan OAuth) | `anthropic_api` (Messages API structured outputs; already implemented) |
  | Vector index | LanceDB on disk + fastembed embedder + cross-encoder reranker | managed vector DB |
  | Review | `filesystem` (review/ packets + flag ledger) | review UI / ticket queue |

- **Models in config.** Each LLM role (`extract`, `vision`, `rag_select`, `pre_review`, `build_quote`), the embedding model and the reranker are set in `config.yaml` under `models`. Changing a version is a one-line config edit.
- **In-memory pipeline.** A single `RFQContext` (pydantic) flows through the stages. Production would checkpoint it after each stage.

### Stages

0. **setup_vsi.** Embeds each product as `"<description> - <category>"` (one sentence, no chunking), keyed by part number, into LanceDB.
1. **trigger.** The trigger adapter lists requests. The content type is detected from the bytes and the registered loader returns raw text. Images are transcribed by the vision model through the CLI's Read tool.
2. **extract.** Opus normalizes the text into `ExtractedRFQ` using a JSON-schema-constrained output. It resolves cross-line references ("same as above but 1/2\"") and email-chain edits ("make the motor 5HP not 3"). It records `ambiguity` instead of guessing.
3. **validate.** Pydantic schema validation plus critical-value checks.
   - Blocking problems halt the RFQ: no content, invalid schema, no items.
   - Line problems flag only that line: missing quantity, nothing to identify the item, an ambiguous reference.
   - Each flagged run increments the review ledger.
4. **search.** Exact Ridgeline part number lookup, then the cross-reference (competitor and Ridgeline columns, punctuation-insensitive), then product data.
   - Discontinued parts follow `replaced_by` (flag `discontinued_replaced`).
   - Duplicate cross-references are flagged as ambiguous, not guessed.
   - Cross-reference notes ("close sub", "pkg qty differs") lower the confidence and are passed on to pre-review.
5. **rag.** Only for unresolved lines. Dense vectors + BM25 are fused with reciprocal rank fusion and reranked by a cross-encoder. One LLM call picks the part from each line's shortlist, or returns `ambiguous` / `not_carried`. The model can only choose retrieved part numbers.
6. **pre_review.** A second LLM pass checks every match against the raw RFQ text (pass/fail + reason). Failures are flagged and written to review/.
7. **build_quote.** Builds the quote from lines that passed and need no review. Prices are computed in code (list price x tier multiplier); the LLM only writes the prose fields of `templates/quote.md`.
8. **hold_review.** Writes `outputs/<rfq_id>.json` in the agreed format, plus the draft quote under `outputs/quotes/`.

### Confidence

| Match | Confidence |
|---|---|
| Exact Ridgeline part number | 1.0 |
| Cross-reference | 0.95 |
| Cross-reference with a caveat note | 0.8–0.85 |
| Description match | The model's own calibrated value |

Anything below `review.confidence_threshold` (0.7) is flagged for review.

## Evaluation

`uv run rfq evaluate` scores `outputs/` against `data/answer_key/` (rfq_01–rfq_03, 19 lines). It writes `evaluation/results.json` and a readable `evaluation/report.md`. Add `--fail-under 0.9` to use it as a CI gate: the command exits 1 if a headline metric drops below 0.9 or any wrong part is auto-accepted. The harness lives in `src/ridgeline_quote_desk/evaluation/`.

- **Line alignment.** Key and output lines are paired by an order-preserving alignment on `as_written` similarity, not by line number alone. An extra line (such as a delivery note read as an item) or a dropped line is then reported as spurious or missing, and the lines after it are still scored against the right key line.
- **Extraction accuracy.** The share of key lines with both quantity and unit correct. A key line missing from the output counts as wrong.
- **Match precision.** The share of part numbers the pipeline emitted, reviewed or not, that are correct. A part guessed for an item that should stay unmatched counts against it.
- **Match recall.** The share of expected part numbers that were produced exactly.
- **Additional metrics:**
  - review routing (`needs_review` vs. lines that must reach a human), with a confusion matrix and the false-alarm rate
  - wrong parts auto-accepted (the safety metric)
  - outcome-flag recall (`discontinued_replaced`, `not_carried`, `needs_human_review`)
  - match-method and customer-ID accuracy
  - Brier score of confidences
  - a sweep of the `needs_review` threshold from 0.5 to 1.0
  - per-RFQ detail and a list of every line-level error

| Metric | Value |
|---|---|
| Extraction accuracy (quantity + unit) | 1.0 |
| Match precision | 1.0 |
| Match recall | 1.0 |
| Review routing recall / false-alarm rate | 1.0 / 0.0 |
| Wrong parts auto-accepted | 0 |
| Auto-accept rate | 0.89 (17 of 19 lines) |
| Customer ID accuracy | 1.0 |

The `needs_review` threshold is `review.confidence_threshold` = 0.7. On this key the sweep gives the same auto-accept rate for any threshold from 0.5 to 0.85, so the key does not constrain the choice. 0.7 keeps cross-references with a caveat (0.8–0.85) out of review, since pre-review checks them, while still holding anything the matcher is unsure of.

The outputs in this repo were produced with the CLI's `opus` alias, because the local CLI predated `claude-opus-5-5`. Re-run `uv run rfq run && uv run rfq evaluate` after `claude update` to regenerate them with the configured model.

The unkeyed RFQs (04–06) were reviewed by hand: the handwritten note is transcribed, the motor follows the email-chain change to 5 HP, and vague lines ("a few boxes", "the usual", forklift tires) are flagged rather than guessed.

## Production

```mermaid
flowchart TD
    IN["Intake adapter<br/>mailbox / webhook / SFTP"] --> LR{"Loader registry<br/>by magic bytes"}
    LR -- unknown format --> TK["Engineering ticket<br/>+ sample file"]
    LR --> EX["extract<br/>LLM structured output"]
    EX -- fails after retries --> TK
    TK --> MAN["Manual RFQ"]
    EX --> VA{"validate"}
    VA -- missing critical values --> RV["Review UI<br/>flag ledger"]
    RV -- corrected --> VA
    RV -- flagged twice --> MAN
    VA --> SE["search<br/>verified matches, catalog, xref"]
    SE -- no match --> RG["rag<br/>hybrid + rerank + LLM"]
    SE --> PR{"pre_review<br/>LLM pass/fail"}
    RG --> PR
    PR -- fail --> RV
    PR --> BQ["build_quote"]
    BQ --> HR["hold_review<br/>draft quote to rep"]
    RV -- reviewer correction --> VM[("Verified matches<br/>table + vector index")]
    VM -.-> SE
    VM -.-> EV["Regression eval set"]
    EX & RG & PR & BQ -.-> TL[("llm_calls table<br/>tokens, cost, latency")]
    TL -.-> AL["Dashboards + alerts"]
```

### When extraction fails or a new RFQ format appears

- **New format.** If no loader is registered for the file's magic bytes, the RFQ is marked manual and an engineering ticket is opened with the sample file attached. The quote desk handles it by hand in the meantime.
- **Extraction failure.** Transient LLM errors (timeout, 5xx, rate limit) are retried from the last checkpoint. If it still fails after retries, the RFQ follows the same path: ticket plus manual.
- **Fix.** A new format means one new loader class plus a fixture test, with no pipeline changes. After that, the ticketed RFQs can be replayed.
- **Bad data, not a bad format.** Missing quantities and vague items go to the review loop. A file flagged twice becomes manual (`review.max_flags`).

### Monitoring and alerts

| Monitor | Alert when |
|---|---|
| Pipeline health: stage success/error rate, queue depth, p95 latency per stage | Error rate above 5% over 15 min, or the queue keeps growing |
| RFQs flagged twice and moved to manual | Any occurrence (notify the quote desk); daily rate above baseline |
| Token usage per RFQ | Above 2x the 7-day average (prompt regression, runaway output, unusually large inputs) |
| LLM refusals, timeouts, schema failures | Any sustained rise |
| Unsupported-format tickets | Any new one |
| Pre-review fail rate and match-method mix (exact / xref / description) | Sudden shift, which points to catalog or prompt drift |

### How reviewer corrections improve the system

- Each correction is saved as a verified match: customer, text as written, the correct part number, the reviewer and the RFQ.
- Verified matches are embedded into the RAG index and checked first in `search`, so a phrase like "the usual" for a known customer resolves without the LLM next time.
- Corrections are also added to the regression eval set. Every prompt or model change is scored against them before it ships.
- Recurring correction types (such as a missing cross-reference) go to the catalog team as data fixes.

### Cost and latency per RFQ

- **Track every LLM call.** The LLM adapter base writes one row per request, so every provider is covered. Cost per RFQ is `SUM(cost_usd) GROUP BY rfq_id`.

```sql
CREATE TABLE llm_calls (
    id                BIGSERIAL PRIMARY KEY,
    rfq_id            TEXT        NOT NULL,
    stage             TEXT        NOT NULL,  -- extract | vision | rag_select | pre_review | build_quote
    provider          TEXT        NOT NULL,
    model             TEXT        NOT NULL,
    request_id        TEXT,
    input_tokens      INT         NOT NULL,
    output_tokens     INT         NOT NULL,
    cache_read_tokens INT         NOT NULL DEFAULT 0,
    cost_usd          NUMERIC(10,5) NOT NULL,
    latency_ms        INT         NOT NULL,
    status            TEXT        NOT NULL,  -- ok | error | refusal | timeout
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX llm_calls_rfq_idx   ON llm_calls (rfq_id);
CREATE INDEX llm_calls_stage_idx ON llm_calls (stage, created_at);
```

- **Rough estimate.** These numbers are estimated from prompt sizes, not measured. The POC runs through `claude -p` and does not record usage yet. Prices are for Opus 5.5 at $4 / $20 per million input/output tokens.

| Call | Runs | Input tokens | Output tokens (incl. thinking) |
|---|---|---|---|
| extract | every RFQ | ~3k | ~2k |
| vision | photos only | ~2k | ~1k |
| rag_select | when a line has no part-number match | ~3k | ~1k |
| pre_review | every RFQ | ~4k | ~1.5k |
| build_quote | every RFQ | ~2k | ~1k |

- A typical RFQ is about 12k input and 5.5k output tokens, which comes to **about $0.15**. The range is roughly $0.10–0.30, depending on line count and whether RAG or vision runs. Embedding, BM25 and reranking run locally at no token cost.
- **Latency.** 3–4 sequential Opus calls at medium effort take about 10–30 s each, so **about 1–2 min end to end**. Search and retrieval take under a second.
- **Levers if needed.** Cache the static system prompts (cache reads cost $0.20/M), run `pre_review` per line in parallel, and try Sonnet 5.5 for `build_quote` if the eval holds.

### With two more weeks

- **Inputs.** Harden image processing (scans, photos, handwriting) and add a voice-note loader (speech-to-text adapter).
- **Review UI** for the whole flow: review queue, side-by-side raw RFQ and extraction, one-click corrections that feed verified matches.
- **Production wiring.** Switch to the `anthropic_api` provider (already implemented), checkpoint `RFQContext` after each stage, add the webhook/SFTP trigger, move to ERP/DB and managed vector-store adapters, and add the `llm_calls` table.
- **Quality.** Add CI/CD, integration tests per stage against real adapters, and end-to-end tests over all six RFQs with recorded LLM responses.
- **Agent tooling.** Set up a proper CLAUDE.md, rules and skills for working on the repo (add a loader, add an eval case, run the pipeline).
