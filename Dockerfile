# Single-container image (docs/deploy.md): stage 1 builds the frontend; stage 2 runs FastAPI, which serves
# the built frontend at / and the API at /api on one port. No secret is baked into the image: API keys and
# ACCESS_TOKEN are platform secrets set at runtime. SQLite lives in /data: mount a persistent volume there,
# otherwise conversations and the source cache are lost on every restart or redeploy.
#
#   docker build -t weather-risk-analyst .
#   docker run --rm -p 8095:8095 -e PORT=8095 -e MODEL_ID=function:scripted weather-risk-analyst

# ---------------------------------------------------------------- stage 1: frontend build
FROM node:22.23.5-bookworm-slim AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------------------------------------------------------------- stage 2: Python runtime
FROM python:3.13.18-slim-trixie AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv/backend

# Runtime dependencies only, with the exact pins from pyproject.toml (no dev tools). The app itself runs
# from source so its data file (app/hubs.json, the hub seed) stays beside the code.
COPY backend/pyproject.toml ./
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']))" \
        > /tmp/requirements.txt \
    && pip install -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt

COPY backend/app ./app
# Alert rules (D70, bonus A1): read at startup from BACKEND_DIR/alerts.json (ALERTS_FILE overrides it).
COPY backend/alerts.json ./alerts.json
COPY --from=frontend /build/frontend/dist /srv/frontend
RUN python -m compileall -q app \
    && useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app \
    && mkdir -p /data \
    && chown app:app /data

# Container defaults; every value can be overridden by the platform. MODEL_ID defaults to the application
# default (D66) in config.py. FORWARDED_ALLOW_IPS lets uvicorn trust the platform's proxy headers (https).
ENV STATIC_DIR=/srv/frontend \
    DB_PATH=/data/app.db \
    API_DOCS=false \
    PORT=8080 \
    FORWARDED_ALLOW_IPS="*"

USER app
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.environ['PORT'], timeout=4)" || exit 1

# One process (SQLite, single instance). `exec` makes uvicorn PID 1 so it receives SIGTERM.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"$PORT\""]
