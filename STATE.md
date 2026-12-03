# STATE (updated 2026-12-02 UTC: M0–M7 done; M8 evaluation next; M9 on hold)

## Milestone board
| Item | Status | Branch | Notes |
|---|---|---|---|
| Planning (Phases 1–3) | done | `main` | Decisions D1–D30, A1–A8, P1–P9 |
| Dev workflow setup (S0) | done | `main` | Hooks verified firing (ruff, prettier); design skills + `ui-design.md` rule added |
| M0 Environment, Gemini config, compat check | **done** | `main` | Gemini 4 Hydrogen verified live; compat 4/4 PASS ($0.02) |
| M1 Vertical slice (FEMA ranking end to end) | **done** | `main` | Owner Product QA PASS 5/5 (QA-01–09) |
| M2 FEMA analytics + filters/top-N (+ M3 integration) | **done** | `main` | compare_hubs, analyze_hub, get_metrics, FEMA + weather filters (E15), D31–D36 incl. D34 comparability and D36 grounding validator; Gemini $0.34 total |
| M3 Historical weather + grouping/trends | **done** | `main` | Weather client + year-chunk cache, periods, weather metrics, time series; Denver 2025 = 9.32 % live |
| M4 Conversations + evidence reuse | **done** | `main` | M4a API + M4b: history replay (repaired on load), evidence index, view options, reuse/invalidation, D40 safe delete, QA-08/10/12/14/15 checks, conversation sidebar (J5) |
| M5 Reliability + Analysis Trace | **done** | `main` | M5a sources + M5b: trace with arguments/tokens/sources/cache, truthful tool status, source issues, degraded answers, readable run errors, D44 hidden cost, D50/D51, QA-05/09/11/13/17/18; M5 acceptance table passes |
| M6 Presentation + UX | **done** (+ M6b design foundation) | `main` | Components, CSV parity, chips, scripted model; M6b: design tokens, restyled data components, Welcome and Hubs, D44 bar labels, QA-16/19 UI parts (breakdown ranks need D50) |
| M7 Hub management | **done** (+ M7b restore, D44/D56) | `main` | DB registry + revisions, resolver (Open-Meteo Geocoding, Census), 7 validation checks, hub API + HubsView |
| M8 Final evaluation + E2E | **done; awaiting owner review** | `main` | flash-lite (D65 default) 12/16, $0.16, median 3.4 s; 4 failures are model quality (no product defect); hydrogen 14/16 (both failures fixed by D64); E2E 10/10; 757 tests |
| M9 Delivery | **deployed for cloud QA; submission needs owner approval** | `main` | Render (Frankfurt, Starter 0.5c-512mb, 1 GB disk, auto-deploy off): https://weather-risk-analyst-hr6l.onrender.com, deploy `dep-dc894i59el5s73fh2f9g` @ 85e1d18 (Voice + Alerts); access token required; gemini-3.6-flash LOW |

## Active work (one row per parallel track)
- M12a analytical correctness (`m12-correctness`, D73): Memphis/Nashville resolver, arithmetic and category-total grounding, P5/P6, chart titles/axes/notes, FEMA vs ERA5 wording; implemented, pending owner review.
- M12b mobile + UI/UX round (D74 U1–U26; U14–U26 owner follow-ups incl. live progress U21 on `m12-mobile-ui`, awaiting review; `lucide-react` 1.86.0) on `m12-mobile-ui`, main (M12a + M12c) merged in: composer, push drawer, RTL bubbles, rounder tokens, tooltip, breakdown category totals; check.py full + E2E 26/26 green; awaiting orchestrator review/merge.
- Cloud deploy of `main` with Voice (M10) and Alerts (M11); owner cloud Product QA.
- M12e Hubs page + US-only autocomplete search (`m12e-hubs-search`, D77): Location/Region/⋯ table with details row, shared Add/Relocate search dialog (popular cities, 3-char/350 ms autocomplete, stale guard, 6 + more, misspelling retry); check.py full + E2E 28/28 green; awaiting orchestrator review/merge.
- M12c answer quality (`m12-answer-quality`): D75 instruction edits (concise decision-oriented shape, displayed precision, limitations only in caveats, FEMA long-run vs ERA5 history labels) + inline-citation assessment (deferred); implemented, pending owner review and the orchestrator's live eval.
- M12f Alerts page UX (`m12f-alerts-ux`, D78): summary strip, state headlines, recent changes (risk vs ranking vs network via additive `rank_cause`), collapsed rankings, plain wording, "Manual checks"; implemented, pending owner review.
- M12g number display (`m12g-number-display`, D79): building loss per $1M of building value ($ per $1M/yr), display rules (3 sig. digits, whole dollars from $100, <0.01; frequencies 1 decimal), plain headers/subtitles/help, short chart notes, shown-precision normalisation, eval goldens ×10,000, alerts unit migration; main merged in; check.py full + E2E 31/31 green; awaiting orchestrator review/merge and live eval.
- M12h Alerts page refinement (`m12h-alerts-refine`, D80, from `m12g-number-display`): sections per check, one expandable network event per hub addition/removal, explanations in words, coverage once with days missing, bar rankings, status strip (Manual checks); implemented, pending owner review.
- M12j Alerts rank causes (`m12j-alerts-cause`, D82, owner finding D5): a rank move names only the hubs that actually moved it (joined above for a drop, left from above for a rise, plus hubs that crossed it, additive `hubs_crossed`); stored events verified against their own check or worded neutrally; the D80 network event keeps only genuinely caused moves; check.py full + E2E green; awaiting orchestrator review/merge.

- M12k answer corrections (`m12k-answers`, D83): Midwest winter starter with an explicit period (last 3 winters, Dec–Feb) + season rule, named-storm/event guard in the output validator, brief answers without unrequested mitigation, repeated premise dropped after validation; implemented, pending orchestrator review and live eval.
- M9 submission docs (`m9-submission-docs`): README, design, deploy, demo script, architecture §13–§15, submission folder (requirements traceability, evaluation results, checklist, AI-session export, submission message), secrets scan of tree + history; docs only; `TODO(final)` markers for the final counts, deploy and regression; awaiting orchestrator review/merge.

- M12i hosted-QA UX fixes (`m12i-ux-fixes`, D81 U1–U6): empty hub names refused inline (Rename, Add/Relocate), sections open at the top with the chat position kept, voice "Listening" only after the microphone starts, scroll-to-end button in the composer row, location confirmation footer reachable in short viewports, relocation proposes the new state's name; implemented, pending owner review.

## Next 3 actions
1. Owner review of the M8 evaluation.
2. The owner decides whether the flash-lite model-quality gaps (E02 metric choice, E04 empty premise check, E05 follow-up, E10 truncated value) need work before delivery.
3. M9 only after the owner's full approval.

## Blockers / waiting on owner
- Owner review of the M8 evaluation; M9 on hold until the owner's full approval.
- Optional practices: GitHub Actions check; PR per milestone.

## Environment
- **Model:** default `google:gemini-3.6-flash`, `THINKING_LEVEL=LOW` (D71; compat 4/4, round 3 32/32, holdout 30/32, live UI 6/6). Anthropic for evaluation only (D67). No routing/fallback.
- **Credentials:** configured by the owner in `backend/.env` (git-ignored, never read or printed by Claude).
- **Backend:** `backend/.venv`, Python 3.13, pinned deps (pydantic-ai-slim[google] 2.77.0, fastapi 0.165.0, uvicorn 0.55.0, httpx 0.29.0).
- **Frontend:** Vite 8, React 19, TS 7, Tailwind 4.3.5, Recharts 3.11.3. Dev URL `http://localhost:5173` (listens on `::1`); `/api` is proxied to `127.0.0.1:8000`.
- **Checks:** `python scripts/check.py`: 8 steps (adds `npm lint`, `npm test`); 582 tests on `main`. Pre-commit hook active.
- **Skills:** `start-task`, `finish-task`, `frontend-design` (Anthropic, Apache-2.0), `dashboard-design` (MIT, reviewed; promo sign-off removed).
- **Tools on this machine:** Python 3.13, Node 22, npm 10, Docker 29.8, Git Bash. Not installed: make, uv.
