# Cloud deployment (M9a: prepared, not deployed)

Deployment was optional (D30) and stays outside the delivered scope until the owner approves it. This page
describes how to run the existing single-container image on a simple platform. Nothing here has been
deployed; no cloud account, service, secret or registry has been created.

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
| `MODEL_ID` | unset → `google:gemini-3.8-flash` (D66) | `function:scripted` runs the deterministic scripted model (no key, no cost) |
| `THINKING_LEVEL` | unset → `MEDIUM` (D66) | |
| `ACCESS_TOKEN` | **platform secret**, recommended | Optional access gate (§4). Off when unset |
| `DB_PATH` | `/data/app.db` (image default) | Point at the mounted volume |
| `STATIC_DIR` | `/srv/frontend` (image default) | Built frontend; unset = API only |
| `API_DOCS` | `false` (image default) | `/docs`, `/redoc`, `/openapi.json` |
| `MAX_REQUEST_BYTES` | `65536` (default) | Larger bodies get 413; bodies without Content-Length get 411 |
| `ANTHROPIC_API_KEY` | do not set | Evaluation runs only (D67); not part of the product |
| Limits (`REQUEST_LIMIT`, `RUN_DEADLINE_S`, …) | defaults | As in development (architecture §10) |

`TODAY_OVERRIDE` must stay unset in a deployment (it pins "today" for tests and evaluations).

## 3. Platforms

All three run the same image. Pick one; the owner creates the account.

### Render (web service from the GitHub repository)
1. New → Web Service → connect `yakirsason/moveo-weather-agent`, branch `main`, runtime **Docker**
   (Render builds the `Dockerfile`).
2. Instance type: a paid instance; persistent disks are not available on the free type (and free services
   sleep when idle). Add a **Disk** mounted at `/data` (1 GB is ample). A service with a disk runs as a
   single instance, which SQLite needs.
3. Environment: add `GOOGLE_API_KEY` and `ACCESS_TOKEN` as secret values. Render sets `PORT`.
4. Health check path: `/api/health`.
5. Auto-deploy: off until the first manual deploy is verified (§5).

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

- **Public LLM cost risk.** There is no user authentication (deferred). Anyone with the URL can ask
  questions, and every question makes paid Gemini calls (in the M8 evaluation, `gemini-3.8-flash` MEDIUM
  cost about $0.04 per question; the prices double from 2027-01-01, D66). Before any public URL:
  - set `ACCESS_TOKEN` (the gate built in `app/web.py`, off by default). With it, every route except
    `/api/health` needs HTTP Basic auth with the token as the password (any user name): the browser shows
    its own sign-in prompt once and resends the credentials on the frontend's same-origin requests, so the
    frontend needs no change. Scripts can send `Authorization: Bearer <token>`. Use a long random value
    and HTTPS only (all three platforms terminate TLS);
  - set a **spending cap / budget alert** on the Google project (a cap returns HTTP 429, which the app shows
    as a failed run; this already happened during M8);
  - optionally restrict access further on the platform (IP allow-list, private service, or the platform's
    own auth). There is no built-in per-client rate limit; a shared token plus the Google cap bounds the
    cost. A per-IP limit would need a proxy or a new dependency (owner approval).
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
- **Latency:** answers take tens of seconds with the default model (M8 median 65 s for 3.8-flash MEDIUM);
  the platform's request timeout must exceed `RUN_DEADLINE_S`.

## 5. Pre-deploy checklist

- [ ] Owner approval for the deployment, the platform and its monthly cost (D30).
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
- [ ] After deploy: `/api/health` shows the intended `model_id` and `api_key_configured: true`; `/` without
      the token returns 401; one real question completes; restart the service and confirm the conversation
      is still listed (volume works).

## 6. What the owner must do

1. Approve deployment and choose the platform (Render or Fly.io for persistent history; Cloud Run only for a
   throwaway demo).
2. Create the platform account and billing; connect the GitHub repository (Render) or install the CLI
   (Fly.io / gcloud).
3. Paste the secrets in the platform's secret settings: `GOOGLE_API_KEY` and a long random `ACCESS_TOKEN`
   (Claude never handles or sees them).
4. Set the Google spending cap or budget alert.
5. Trigger the first deploy and run the post-deploy checks in §5, or ask Claude to walk through them.
