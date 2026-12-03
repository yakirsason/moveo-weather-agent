# Cloud deployment

**Live:** https://weather-risk-analyst-hr6l.onrender.com (Render, Frankfurt; access token required, provided
separately). The owner approved the Render deployment and the D72 security hardening on 2026-12-02 and created
the service from the Blueprint (`render.yaml`, §3). Deploys are manual (auto-deploy off). The last verified
deploy is `dep-dc894i59el5s73fh2f9g` at `85e1d18` (Voice and Alerts; see the progress log).
**Final deploy:** `dep-dc8dm36c6qcc73emb6tg` at commit `87b9042` (2026-12-03), the final application code (later commits change only documentation). Post-deploy checks on 2026-12-03:
`/api/health` shows `google:gemini-3.6-flash`, `api_key_configured: true`, `access: token_required`; `/`, `/api/hubs`
and the webhook return 401 without the token; the served bundle (`index-arnU380J.js`) is identical to the local build
of `87b9042`; one real question completed ("Which distribution hubs are most at risk?", 7.3 s); the 23 earlier
conversations and the relocated Memphis hub survived the restart (the volume works); the authenticated webhook returned
200. Before deploying: `python scripts/check.py` green, E2E 43/43, and the Docker image smoke-tested (health 200, 401
without the token, Bearer and Basic accepted, one scripted question complete).

This page describes the single-container image, its configuration, the Render setup, the security measures and
the post-deploy checks. Fly.io and Cloud Run notes are kept as alternatives (§3).

## 1. What the image is

- **One container, one process, one port.** The `Dockerfile` (repository root) builds the frontend with
  Node (`node:22.23.5-bookworm-slim`), then runs FastAPI with `uvicorn` on `python:3.13.18-slim-trixie` as a
  non-root user (uid 10001). FastAPI serves the built frontend at `/` (SPA fallback: client routes return
  `index.html`) and the API at `/api` on the same origin, so no CORS is configured or needed.
- **Runtime contents:** `backend/app/` (including the hub seed `app/hubs.json`), the pinned runtime
  dependencies from `backend/pyproject.toml`, and `frontend/dist`. `.dockerignore` is an allow-list: no
  `.env`, virtual environment, `node_modules`, database, reports, research evidence, test fixtures or
  `.claude/` reach the build context.
- **Storage:** SQLite at `DB_PATH` (image default `/data/app.db`). Conversations, runs, evidence, hubs and the
  source cache live there. **Without a persistent volume mounted at `/data` all of it is lost on every
  restart or redeploy** (acceptable only for a throwaway demo). SQLite needs a **single instance**: never
  scale out to more than one replica.
- **Health check:** `GET /api/health` (always open, also with the access gate). It reports the model id and
  whether a key is configured, never the key.

## 2. Configuration

Everything is an environment variable (`backend/app/config.py`; template `backend/.env.example`).

| Variable | Container value | Notes |
|---|---|---|
| `PORT` | `8080` (image default) | Most platforms set it; uvicorn listens on it |
| `GOOGLE_API_KEY` | **platform secret** | Required for the real model. Never in the image, the repo or a build argument |
| `MODEL_ID` | `google:gemini-3.6-flash` (D71 default; `render.yaml` sets it) | `function:scripted` runs the deterministic scripted model (no key, no cost) |
| `THINKING_LEVEL` | `LOW` (D71 default; `render.yaml` sets it) | |
| `ACCESS_TOKEN` | **platform secret**, required on Render | Access gate (§4). Off when unset |
| `REQUIRE_ACCESS_TOKEN` | `true` (`render.yaml`); default `false` | Fail closed (D72): without `ACCESS_TOKEN`, every route except `/api/health` returns 503 "Access token not configured", and health reports `access: token_not_configured` |
| `DB_PATH` | `/data/app.db` (image default) | Point at the mounted volume |
| `STATIC_DIR` | `/srv/frontend` (image default) | Built frontend; unset = API only |
| `API_DOCS` | `false` (image default) | `/docs`, `/redoc`, `/openapi.json` |
| `MAX_REQUEST_BYTES` | `65536` (default) | Larger bodies get 413; bodies without Content-Length get 411 |
| `ANTHROPIC_API_KEY` | do not set | Evaluation runs only (D67); not part of the product |
| Limits (`REQUEST_LIMIT`, `RUN_DEADLINE_S`, …) | defaults | As in development (architecture §10) |

`TODAY_OVERRIDE` must stay unset in a deployment (it pins "today" for tests and evaluations).

## 3. Platforms

All three run the same image. Pick one; the owner creates the account.

### Render (Blueprint `render.yaml`: the chosen platform)
`render.yaml` (repository root) declares exactly one Docker web service, `weather-risk-analyst`:
- **Instance:** plan `0.5c-512mb` (0.5 CPU / 512 MB: Render's former "Starter" instance under its current
  plan ID). The plan is paid because the free type has no persistent disk and sleeps when idle.
- **Region:** `frankfurt` (owner, 2026-12-02), chosen for browser latency. The source and model APIs are
  mostly in the US, but most of an answer's time is the model itself.
- **Build and deploy:** `./Dockerfile`, auto-deploy off, health check `/api/health`.
- **Storage:** a 1 GB disk `data` at `/data`. A service with a disk runs as a single instance, which SQLite
  needs.
- **Environment:** `MODEL_ID=google:gemini-3.6-flash`, `THINKING_LEVEL=LOW`, `DB_PATH=/data/app.db`,
  `STATIC_DIR=/srv/frontend`, `API_DOCS=false` and `REQUIRE_ACCESS_TOKEN=true`. Render sets `PORT`.
- **Secrets:** `GOOGLE_API_KEY` and `ACCESS_TOKEN` are declared with `sync: false`, so their values are
  never in the file.

1. The owner merges the branch with `render.yaml` into `main` and pushes it to GitHub.
2. In the Render Dashboard: **New → Blueprint**, connect `yakirsason/moveo-weather-agent`, branch `main`. Render
   reads `render.yaml` and shows the plan (one web service and one disk) with its monthly cost.
3. Render prompts for the two `sync: false` values: the Google API key and a long random access token
   (for example from `python -c "import secrets; print(secrets.token_urlsafe(32))"`). It prompts only when
   the Blueprint is first created; later changes go in the service's **Environment** tab.
4. The owner reviews and **approves** the plan. Render builds the image and deploys once. Auto-deploy is off,
   so later deploys are manual (**Manual Deploy**).
5. Run the post-deploy checks (§5). If a secret was skipped, the app fails closed instead of opening up: every
   route except `/api/health` returns 503, and health shows `access: token_not_configured`.

### Fly.io (CLI)
1. `fly launch --no-deploy` in the repository root (it detects the `Dockerfile`); set `internal_port = 8080`
   in the generated `fly.toml` and add an HTTP check on `/api/health`.
2. `fly volumes create data --size 1` and mount it: `[mounts] source = "data"`, `destination = "/data"`.
3. `fly secrets set GOOGLE_API_KEY=… ACCESS_TOKEN=…` (typed by the owner; never committed).
4. Keep exactly one machine (`fly scale count 1`): a volume belongs to one machine and SQLite is local.
5. `fly deploy`.

### Google Cloud Run
- Simplest for a short demo (`gcloud run deploy --source .` builds the `Dockerfile`), with keys from Secret
  Manager (`--set-secrets GOOGLE_API_KEY=…:latest,ACCESS_TOKEN=…:latest`) and `--max-instances 1`.
- **No persistent local disk:** `/data` is in-memory and lost whenever the instance stops, so history and
  added hubs disappear. Network file systems (Cloud Storage FUSE) are not safe for SQLite. Use it only for a
  throwaway demo.
- With request-based billing, work after the response is not guaranteed CPU; this app answers synchronously,
  so that is fine. Set the request timeout above `RUN_DEADLINE_S` (90 s), e.g. 120 s.

## 4. Security and cost

- **Public LLM cost risk.** There is no per-user authentication (deferred). Anyone with the URL and the
  token can ask questions, and every question makes paid Gemini calls (`gemini-3.6-flash` LOW, D71: $0.7336
  for the 34 questions of evaluation round 3, about $0.02 per question; $0.2115 for the 17 questions of the
  latest full regression, about $0.012 per question; Gemini prices double from 2027-01-01, D66). Before any
  public URL:
  - set `ACCESS_TOKEN` (the gate built in `app/web.py`, off by default). With it, every route except
    `/api/health` needs HTTP Basic auth with the token as the password (any user name): the browser shows
    its own sign-in prompt once and resends the credentials on the frontend's same-origin requests, so the
    frontend needs no change. Scripts can send `Authorization: Bearer <token>`. Use a long random value
    and HTTPS only (all three platforms terminate TLS);
  - set `REQUIRE_ACCESS_TOKEN=true` (`render.yaml` does). A missing token then fails closed with 503 instead
    of leaving the app open (D72);
  - set a **spending cap / budget alert** on the Google project (a cap returns HTTP 429, which the app shows
    as a failed run; this already happened during M8);
  - optionally restrict access further on the platform (IP allow-list, private service, or the platform's
    own auth). There is no built-in per-client rate limit; a shared token plus the Google cap bounds the
    cost. A per-IP limit would need a proxy or a new dependency (owner approval).
- **Cross-site requests (D72, always on).** Browsers resend Basic credentials on cross-site form posts, so the
  token alone does not stop CSRF. `RequestGuard` refuses state-changing requests (`POST`, `PUT`, `PATCH`,
  `DELETE`) in two cases:
  - 403 when a browser marks the request as cross-site: `Sec-Fetch-Site` other than `same-origin`/`none`,
    or, from browsers without that header, an `Origin` whose host differs from `Host`;
  - 415 for form content types (`application/x-www-form-urlencoded`, `multipart/form-data`, `text/plain`).

  The frontend always sends same-origin JSON. Scripts send neither header and are unaffected. No CORS is
  configured.
- **Untrusted hub names (D72).**
  - Names are validated on create and rename: one printable line, at most 80 characters.
  - In the model instructions they are quoted as JSON strings and marked as data.
  - In CSV exports, a text cell starting with `= + - @`, a tab or CR gets a `'` prefix, and comment lines stay
    single-line.
- **Interrupted runs (D72).** At startup, runs left `running` by a crash, restart or redeploy are marked
  `failed` with a readable "interrupted" message. A resumed conversation then shows a retry banner instead of
  a pending answer. This assumes one process per database (a single instance, as above).
- **No debug endpoints.** The API has only the product routes; the interactive docs are off in the image
  (`API_DOCS=false`). CORS is not enabled (same origin).
- **Request size:** bodies over 64 KiB get 413 (the largest real body, a 2,000-character question, is far
  below it).
- **Secrets:** keys are platform secrets only. They are never baked into the image (the `.env` file is
  excluded from the build context and the app reads keys from the environment), never logged or traced,
  and `/api/health` reports only whether a key is configured.
- **Data terms:** Open-Meteo's free API is for non-commercial use and rate-limited (D12); a public or
  commercial deployment needs an Open-Meteo plan. FEMA attribution is shown in the UI. Source calls go from
  the container to FEMA, Open-Meteo and the Census geocoder (outbound HTTPS must be allowed).
- **Latency:** with the D71 default (`gemini-3.6-flash` LOW), the live UI check had a median of about 13 s
  and the evaluations a median of 9.6–12.4 s. The platform's request timeout must exceed `RUN_DEADLINE_S` (90 s).
- **Alerts webhook.** `POST /api/alerts/check` is gated like every other route: `Authorization: Bearer <token>`
  or HTTP Basic with the token as the password; without it, 401. Example (placeholder token, never commit a real
  one): `curl -X POST -H "Authorization: Bearer $ACCESS_TOKEN" https://weather-risk-analyst-hr6l.onrender.com/api/alerts/check`.
  **No schedule is configured on Render** (`render.yaml` declares one web service and no cron job) and the app
  has no internal timer: alerts are checked only on Check now, a webhook call or `python -m app.cli check-alerts`.
  An external scheduler (for example a Render cron job or any CI scheduler calling the webhook) would be a
  separate, owner-approved addition.

## 5. Deploy checklist (run for every manual deploy)

- [ ] Owner approval for the deployment, the platform and its monthly cost (D30). Render was approved on
      2026-12-02; the cost is confirmed in the Blueprint review.
- [ ] `python scripts/check.py` passes on the commit to deploy.
- [ ] Local image test: `docker build -t weather-risk-analyst .` then
      `docker run --rm -p 8095:8095 -e PORT=8095 -e MODEL_ID=function:scripted weather-risk-analyst`;
      `/api/health`, `/` and one scripted question work (M9a did this; see the progress log).
- [ ] Persistent volume mounted at `/data` (or a documented decision that data is throwaway).
- [ ] Exactly one instance; request timeout above 90 s.
- [ ] `GOOGLE_API_KEY` and `ACCESS_TOKEN` set as platform secrets by the owner; nothing secret in the repo,
      image or build arguments.
- [ ] Google project spending cap / budget alert set.
- [ ] Open-Meteo terms acceptable for the intended audience (non-commercial free tier).
- [ ] After deploy:
  - `/api/health` shows `model_id: google:gemini-3.6-flash`, `api_key_configured: true` and
    `access: token_required`;
  - `/` without the token returns 401 (a 503 means the token is missing);
  - one real question completes;
  - after a service restart, the conversation is still listed (the volume works).

## 6. Owner steps (done for the live deployment)

Steps 1–3 and the post-deploy checks were done for the live service (progress log, 2026-12-02 "Cloud deploy with
Voice + Alerts"). They are kept here to reproduce the setup. Step 4 (the spending cap) is the owner's to confirm.

1. Platform: Render (approved 2026-12-02). Create the Render account and billing, and connect the GitHub
   repository.
2. Create the Blueprint from `render.yaml` (§3), then review and approve its plan and cost.
3. Enter the two secrets when Render prompts: `GOOGLE_API_KEY` and a long random `ACCESS_TOKEN`. Claude never
   handles or sees them.
4. Set the Google spending cap or budget alert.
5. Run the post-deploy checks in §5, or ask Claude to walk through them.
