"""Command-line entry points: `python -m app.cli <command>` (run from backend/).

compat-check     Minimal live Gemini compatibility check (M0). Makes a handful of PAID calls.
export-openapi   Write the OpenAPI schema to frontend/src/api/openapi.json (input of `npm run gen:api`).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import UTC, datetime

from app.agent import describe_model, run_compat_check
from app.config import BACKEND_DIR, load_settings

REPORTS_DIR = BACKEND_DIR / "reports"
OPENAPI_FILE = BACKEND_DIR.parent / "frontend" / "src" / "api" / "openapi.json"


def _compat_check() -> int:
    settings = load_settings()
    if not settings.api_key_configured:
        print("GOOGLE_API_KEY is not set. Copy backend/.env.example to backend/.env and add your key.")
        return 2
    print(f"Model: {settings.model_id}  (thinking level: {settings.thinking_level or 'model default'})")
    model_info = asyncio.run(describe_model(settings))
    print(f"Model metadata: {'found' if model_info.get('found') else 'NOT FOUND'}")
    report = asyncio.run(run_compat_check(settings))
    report["model_info"] = model_info
    REPORTS_DIR.mkdir(exist_ok=True)
    path = REPORTS_DIR / f"compat-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    for r in report["scenarios"]:
        usage = r["usage"]
        cost = f"${usage['cost_usd']:.4f}" if usage["cost_usd"] is not None else "n/a"
        print(
            f"{'PASS' if r['passed'] else 'FAIL'}  {r['scenario']:<30} {r['latency_ms']:>6} ms  "
            f"req={usage['requests']} in={usage['input_tokens']} out={usage['output_tokens']} cost={cost}  "
            f"mode={r['output_mode']} parallel={r['parallel_calls_in_one_response']}"
        )
        if r["error"]:
            print(f"      error: {r['error']}")
        failed = [k for k, v in r["checks"].items() if not v]
        if failed:
            print(f"      failed checks: {', '.join(failed)}")
    summary = report["summary"]
    print(
        f"\n{summary['passed']}/{summary['total']} scenarios passed. Report: {path.relative_to(BACKEND_DIR)}"
    )
    return 0 if summary["passed"] == summary["total"] else 1


def _export_openapi() -> int:
    from app.config import Settings
    from app.main import create_app

    schema = create_app(Settings()).openapi()  # no lifespan: nothing is opened or called
    OPENAPI_FILE.parent.mkdir(parents=True, exist_ok=True)
    OPENAPI_FILE.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote {OPENAPI_FILE}")
    return 0


def main(argv: list[str] | None = None) -> int:
    os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")  # suppress the library's promotional banner
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("compat-check", help="Minimal live Gemini compatibility check (paid calls)")
    sub.add_parser("export-openapi", help="Write the OpenAPI schema for frontend type generation")
    args = parser.parse_args(argv)
    if args.command == "compat-check":
        return _compat_check()
    if args.command == "export-openapi":
        return _export_openapi()
    return 2


if __name__ == "__main__":
    sys.exit(main())
