---
paths:
  - "frontend/**/*.ts"
  - "frontend/**/*.tsx"
  - "frontend/**/*.css"
---

# UI design rules (owner direction, 2026-12-02)

**Before UI work,** load the `frontend-design` and `dashboard-design` project skills (`.claude/skills/`). Apply them while building, not as a final cosmetic pass. The rules below win over both skills.

## Direction
- A professional, enterprise weather-risk analytics product: calm, precise, trustworthy.
- **Conversation:** ChatGPT/Perplexity-style analytical chat. Direct answer first, then the validated components, then supporting explanation, caveats and sources (QA-06).
- **Layout and navigation:** Linear-inspired, clean and quiet. One clear navigation, generous but consistent spacing, no decorative clutter.
- **Data:** clear tables, charts, risk indicators and cards. Colour carries meaning (a warm or red hue only for risk or problems). Never rely on red/green alone.
- **Consistency:** a small set of design tokens (colour, type scale, spacing, radius) defined once and used everywhere; consistent components.
- **Avoid** generic AI aesthetics (purple gradients, glassmorphism, emoji headers, oversized hero text) and needless visual complexity. "Distinctive" means a deliberate, restrained identity, not aesthetic risk.

## Project overrides of the skills
- **Stack and dependencies:** keep React + TypeScript + Vite + Tailwind 4 + Recharts. Add no dependency (fonts, icon sets, UI kits, Playwright) without owner approval. Playwright is approved only for the M8 E2E suite.
- **Numbers** come only from `RunView` components through the one shared formatter (`format.ts`). The design must never compute, round differently or restate numbers (D36, `frontend.md`). Missing data shows as a status, never 0 (D10).
- **"Wordless"** (dashboard-design) applies to dashboard-style surfaces only: welcome network overview, Hubs view, metric cards, chart chrome. The analyst's narrative answer is prose by design.
- **Layout choice:** the skill says to propose two layouts and let the user choose. A sub-agent can't ask, so pick one, state the choice and reason in the final report, and keep it easy to change.
- **Its QA pass:** screenshot widths and states are useful. Skip its account-creation and header-spoofing tips; this app has no login.
- **Architecture and approved behaviour stay as they are.** Don't rebuild completed components only for style. Improve them incrementally when you are working in them.
