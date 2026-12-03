# Submission message (draft)

A draft for the owner to send to the Moveo hiring team. Fill in the bracketed parts; send the access token in a separate message.

---

**Subject:** Home assignment: Weather Risk Intelligence Agent

Hello,

Please find my submission for the Weather Risk Intelligence Agent assignment.

- **Repository:** https://github.com/yakirsason/moveo-weather-agent
- **Live demo:** https://weather-risk-analyst-hr6l.onrender.com. An access token is required; I am sending it separately. The browser asks for a user name and password: any user name works, and the password is the token.
- **Full AI session (plan and conversation):** `docs/ai-session/` in the repository, with an index in `docs/ai-session/INDEX.md`.

**What it is.** A conversational analyst for logistics weather risk. A Gemini agent (Pydantic AI) chooses among five general tools; deterministic Python code computes every number from FEMA's National Risk Index and Open-Meteo ERA5 history. Answers reference stored evidence through a JSON schema, and a validator rejects numbers the evidence does not support. Risk is reported in two separate dimensions, never merged into one score: building loss per $1M of building value (Physical Asset Risk) and how often disruptive weather occurs (Disruption Exposure). Voice dictation and deterministic risk-change alerts are included as bonuses.

**How to review it in about 10 minutes:**
1. **README** (2 min): overview, architecture, methodology, and how to run, test and evaluate.
2. **Live demo** (4 min): ask the four example questions from the brief, then open the Analysis Trace under an answer. `docs/demo-script.md` lists the expected values.
3. **`docs/design.md`** (2 min): components, request lifecycle, repository structure and why SQLite.
4. **`docs/submission/requirements-traceability.md`** (1 min): every requirement mapped to code and tests, with the gaps marked honestly.
5. **`docs/submission/evaluation-summary.md`** (1 min): the 16-case evaluation, its cost and latency, and an explanation of each failing case.

To run it locally without an API key: `MODEL_ID=function:scripted` (see the README).

I look forward to discussing the design choices and trade-offs in the follow-up interview.

Best regards,
[Name]

---

**Separate message:** the access token, sent through a channel Moveo prefers. Rotate it in Render (Environment → `ACCESS_TOKEN`) after the review.
