"""Minimal evidence-preserving HTTP helper (stdlib only, research use).

Every request:
  * saves the raw, unmodified response body to evidence/<subdir>/<name>
  * appends one JSON line of request metadata to evidence/request_log.jsonl
    (UTC timestamp, full URL, HTTP status, duration, bytes, error text).
No credentials are used by any source in this study.
"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
LOG = EVIDENCE / "request_log.jsonl"
UA = "weather-risk-feasibility-research/0.1 (python-urllib)"


def fetch(base_url, params, subdir, name, timeout=60, post=False):
    """post=True sends params as a form body (needed for long ArcGIS statistics queries:
    long GET URLs are rejected by the ArcGIS front end with an IIS HTML 404)."""
    data = None
    if post:
        url, data = base_url, urllib.parse.urlencode(params).encode()
    else:
        url = base_url + ("?" + urllib.parse.urlencode(params, safe=",:*'()") if params else "")
    out = EVIDENCE / subdir / name
    out.parent.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    t0 = time.perf_counter()
    status, body, err = None, b"", None
    try:
        req = urllib.request.Request(url, data=data, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, body = r.status, r.read()
    except urllib.error.HTTPError as e:  # non-2xx: keep the body as evidence
        status, body, err = e.code, e.read(), f"HTTPError {e.code}"
    except Exception as e:  # network / timeout
        err = f"{type(e).__name__}: {e}"
    ms = round((time.perf_counter() - t0) * 1000, 1)
    out.write_bytes(body)
    meta = {
        "request_utc": started, "method": "POST" if post else "GET", "url": url,
        "post_body": dict(params) if post else None, "http_status": status,
        "duration_ms": ms, "bytes": len(body), "error": err,
        "raw_response": str(out.relative_to(ROOT)).replace("\\", "/"),
    }
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(meta) + "\n")
    print(f"[{status}] {ms:>8} ms  {len(body):>8} B  {name}" + (f"  ERR {err}" if err else ""))
    return status, body, meta


def load_json(body):
    try:
        return json.loads(body)
    except Exception:
        return None
