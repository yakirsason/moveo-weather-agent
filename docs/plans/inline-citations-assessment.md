# Inline clickable citations: assessment (M12c, not implemented)

**Status:** assessment only. Nothing here is built. **Recommendation: defer until after submission** (see §6).

**Goal.** A number or claim in the answer prose ("Houston's index is 0.189 %/yr") becomes a link. Clicking it scrolls to the component that shows it and highlights the cell (or the chart bar, or the card) it came from.

## 1. What already exists

| Piece | Where | What it gives a citation feature |
|---|---|---|
| `AgentAnswer.evidence_ids` + `components[].evidence_id` | `contracts.py` | The set of evidence a run cites, and which component shows each one. |
| Component label "Evidence E1" | `ComponentView.tsx` figcaption | A visible anchor per component. Today it is plain text, not a link target. |
| `shown` per cell (D49) | `agent._add_display_text` | The exact text the UI renders for each cell, so a prose number can be matched to a cell as text rather than only as a float. |
| Grounding matcher (D36) | `grounding.unsupported_claims`, `allowed_from`, `_matches` | It decides whether every number and rank in the prose is supported. **It does not keep provenance:** `Allowed.values` is a flat `set[float]` and ranks are keyed only by hub, so it can say *whether* a claim is supported but not *by which cell*. |
| Hub attribution | `grounding._hubs_in`, `hub_values`, `misattributed_comparisons` (D48) | Sentence-level hub detection. It already links a value to a hub inside narrow "a vs b" sentences. |
| Sentence splitter | `grounding.sentences` (abbreviation-safe, QA-14) | Stable sentence spans to attach citations to. |
| Markdown renderer | `frontend/src/markdown.ts`, `Markdown.tsx` | A small inline AST (`text`, `code`, emphasis). It has no link node yet. |
| Answer layout | `AnswerView.tsx` | Lead paragraph, then components, then the rest of the prose, so a link can point up or down the page. |

## 2. Proposed design

1. **Backend: claim → cell mapping (deterministic, after grounding passes).**
   - Add a provenance-keeping variant of `allowed_from`. Each allowed value records `(evidence_id, kind, hub_id, column_key | context field)`. The kinds are cell, coverage, rank, share and category total.
   - Add `grounding.citations(text, matrices) -> list[Citation]`, where `Citation = {start, end, evidence_id, hub_id?, column_key?, kind}`. It reuses the same tokenisation (`NUMBER_RE`, `PAIR_RE`, `RANK_RE`, the calendar-day mask) and the same tolerance as `_matches`, so a citation exists exactly when the claim is grounded.
   - **Disambiguation:** pick the candidate whose hub is named in the sentence (`_hubs_in`). Prefer an evidence id that a component displays. When several candidates remain (the same value in two columns or two hubs), emit **no** citation rather than a guess.
   - Run it once on the accepted answer, never on rejected drafts, and store it with the run.
2. **Contract (additive, `contracts.py` frozen after M1).** Add `RunView.citations: list[TextCitation] = []` with span offsets into `answer_markdown` (and optionally `premise_check`). Update architecture §5, the OpenAPI snapshot and the generated TS types in the same commit.
3. **Frontend.**
   - The Markdown parser keeps source offsets on inline text nodes and wraps cited spans in a `<button>`/`<a href="#ev-E1-houston-col">`.
   - `ComponentView` gets `id="ev-E1"` and per-cell ids (table cells, chart bars through Recharts `Cell` props, metric cards).
   - On click: scroll into view, highlight the target for about 1.5 s and focus it for accessibility. "Copy answer" and the CSV stay unchanged.
4. **Fallback.** A span without a resolvable cell links to its component (the E1 label) or stays plain text. Never show a wrong link.

## 3. Risks

- **Grounding complexity.**
  - The D36 matcher is tuned to say yes or no, and it accepts any display rounding, k/M/B scaling, coverage percentages, counts, years, the user's own numbers and limitation texts.
  - Adding provenance touches the module that every answer depends on, and that M12a owns.
  - Any divergence between "grounded" and "citable" confuses users: a number that passes but cannot be linked, or a link to a different cell than the one the claim meant.
- **Text-number → cell mapping is ambiguous.**
  - The same displayed value often appears more than once: ties, two hubs at 0.0749 vs 0.0749, a rank number that equals a count, a share that equals a value.
  - Values derived from context (rank "3rd of 8", dominant-hazard shares, category totals) live in `context`/`breakdown`, not in a table cell, so they need their own anchors (D50 breakdown rows, the ranking rank column).
  - A comparison sentence ("Chicago 45, Denver 29") needs two links in one sentence, attributed correctly (the D48 problem space).
  - Values the user typed ("at least 30") or limitation numbers ("about 5 days") must stay unlinked.
- **Markdown offsets.**
  - Emphasis markers (`**113**`, D68 S1) and list numbering shift offsets, so the spans must be computed on the same string the UI parses.
  - Model text stays untrusted. Citations must be data-driven spans, never HTML from the model.
- **Charts and views.** Hubs hidden by a view (`top_n`, `hub_ids`) or excluded rows shown only in a table (QA-05: a chart does not repeat exclusions) mean the "right" target may not be displayed at all. Fall back to the component.
- **Evaluation and regressions.** The eval scorer reads text only, so citations add no eval signal. They do add a new failure surface in E2E (scroll and focus timing).

## 4. Estimate (files and tests; no time estimate)

| Area | Files | Tests |
|---|---|---|
| Provenance + `citations()` | `backend/app/grounding.py` (+ a small dataclass) | ~12 unit tests in `test_grounding.py`: cell, rank pair, share, coverage, comparison sentence, tie → no citation, user number → none, emphasis offsets, St. Louis split, k/M/B scale |
| Store with the run | `backend/app/agent.py` (after the output validator), `store.py` (JSON in the run row, or derived on read) | 2 integration tests (scripted model: citations present; a repaired answer is cited on its final text) |
| Contract | `contracts.py` (additive `TextCitation`, `RunView.citations`), `docs/architecture.md` §5, OpenAPI snapshot, generated TS types | `test_openapi_sync.py` (existing) |
| Markdown links | `frontend/src/markdown.ts`, `components/Markdown.tsx` | ~6 unit tests (offset mapping with emphasis, lists, headings) |
| Anchors + highlight | `ComponentView.tsx`, table/chart/card components, `AnswerView.tsx` | ~4 component tests; 1 E2E journey (click a number → the table cell is highlighted and focused) |

That is roughly 10–12 files and about 25 new tests, plus an OpenAPI/TS regeneration. It crosses all three parallel ownership areas (M12a grounding, M12b frontend, contracts).

## 5. Cheaper intermediate step (also deferred)

- Make the existing "Evidence E1" label an anchor (`id="ev-E1"`).
- Let the answer link whole components by what they show ("the table"), with no number-level mapping.
- This needs no grounding change. But the instructions currently forbid evidence ids in prose (D45), so the link text would have to be added by the UI (for example on the words "the table"/"the chart"). That reintroduces the positional and ambiguity issues with multiple tables.

## 6. Recommendation

**Defer until after submission.** The feature is valuable for trust, but it:
- changes the D36 grounding core in the final round;
- needs an additive contract change across backend and frontend;
- crosses the M12a/M12b/M12c ownership split;
- carries a real risk of wrong links, which is worse than no links.

The current answer already links numbers to evidence through the components and the visible "Evidence E1" labels, and D36 guarantees every prose number is in the cited evidence. Revisit it as a post-submission item, starting with backend provenance and the `citations()` unit tests (behind no UI). Ship the UI only once ties and context values resolve without ambiguity.
