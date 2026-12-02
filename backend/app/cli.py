"""Command-line entry points: `python -m app.cli <command>` (run from backend/).

compat-check     Minimal live Gemini compatibility check (M0). Makes a handful of PAID calls.
export-openapi   Write the OpenAPI schema to frontend/src/api/openapi.json (input of `npm run gen:api`).
run-evals        Product evaluation (M8): cases E01-E16 through the API with the configured model. PAID calls.
                 `--dry-run` lists the conversations and estimated calls without any model call.
warm-cache       Pre-fetch FEMA records and Open-Meteo year chunks into the source cache (no model calls).
check-alerts     Run every alert rule (backend/alerts.json) once and print new alerts (no model calls; D70).
                 For Windows Task Scheduler or cron. Exit code 1 when a rule is incomplete or failed.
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
        print(
            f"The API key for {settings.provider} is not set "
            "(GOOGLE_API_KEY or ANTHROPIC_API_KEY in backend/.env)."
        )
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


def _parse_years(text: str | None) -> set[int]:
    if not text:
        return set()
    first, _, last = text.partition("-")
    return set(range(int(first), int(last or first) + 1))


def _warm_cache(args: argparse.Namespace) -> int:
    from app.hubs import load_registry
    from app.warm_cache import eval_years, format_report, warm_cache

    settings = load_settings()
    years = _parse_years(args.years) | (set() if args.no_eval_years else eval_years())
    if not years:
        print("No years to fetch (pass --years START-END).")
        return 2
    hubs = load_registry().list_active()
    print(f"Warming {settings.db_path} for {len(hubs)} hubs, years {min(years)}-{max(years)}")
    report = asyncio.run(warm_cache(settings, hubs, years))
    print("\n".join(format_report(report)))
    return 1 if report.failed else 0


def _check_alerts(args: argparse.Namespace) -> int:
    from app import alerts
    from app.contracts import AlertCheckStatus

    settings = load_settings()
    result = asyncio.run(alerts.check_once(settings))
    if args.json:
        print(result.model_dump_json(indent=2))
    else:
        print(f"Checked {len(result.rules)} alert rules at {result.checked_at:%Y-%m-%d %H:%M:%S} UTC")
        for line in alerts.format_result(result):
            print(line)
    bad = (AlertCheckStatus.INCOMPLETE, AlertCheckStatus.ERROR)
    return 1 if any(r.last_status in bad for r in result.rules) else 0


def _evals_module():  # evals/ sits next to app/ (backend/); importable when run from backend/
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    from evals import runner

    return runner


def _run_evals(args: argparse.Namespace) -> int:
    runner = _evals_module()
    options = runner.EvalOptions(
        case_ids=[c.strip().upper() for c in args.cases.split(",")] if args.cases else None,
        repeats=args.repeats,
        max_cost=args.max_cost,
        force=args.force,
        cost_per_call=args.cost_per_call,
        cases_file=args.cases_file,
    )
    if args.dry_run:
        plan = runner.dry_run_plan(options)
        print(f"Cases file: {plan['cases_file']}")
        for chain in plan["chains"]:
            turns = " -> ".join(
                t["case_id"] + ("" if t["counted"] else "(setup)") + ("" if t["runs"] else "(skip)")
                for t in chain["turns"]
            )
            state = "ready" if chain["ready"] else "NOT READY"
            print(f"{turns:<22} {state:<10} est. calls {chain['estimated_calls']}")
            for cid, reasons in chain["reasons"].items():
                print(f"    {cid}: {'; '.join(reasons)}")
        print(
            f"\nEstimated model calls: {plan['estimated_calls']} (repeats {plan['repeats']}), "
            f"about ${plan['estimated_cost_usd']:.2f} at ${plan['cost_per_call_usd']:.3f}/call. "
            "No model was called."
        )
        return 0
    settings = load_settings()
    if not settings.api_key_configured:
        print(
            f"The API key for {settings.provider} is not set "
            "(GOOGLE_API_KEY or ANTHROPIC_API_KEY in backend/.env)."
        )
        return 2
    print(f"Model: {settings.model_id}  repeats={options.repeats}  max_cost={options.max_cost}")
    if options.cases_file:
        print(f"Cases file: {options.cases_file}")
    report = runner.run_evals(options, settings=settings)
    json_path, md_path = runner.write_report(report, REPORTS_DIR)
    s = report["summary"]
    cost = f"${s['cost_usd']:.4f}" if s["cost_usd"] is not None else "n/a"
    print(
        f"\n{s['pass']} pass, {s['fail']} fail, {s['not_ready']} not ready, {s['skipped']} skipped; "
        f"{s['model_requests']} model requests, cost {cost}."
    )
    print(f"Reports: {json_path.relative_to(BACKEND_DIR)}, {md_path.relative_to(BACKEND_DIR)}")
    return 0 if s["fail"] == 0 else 1


def main(argv: list[str] | None = None) -> int:
    os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")  # suppress the library's promotional banner
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("compat-check", help="Minimal live Gemini compatibility check (paid calls)")
    sub.add_parser("export-openapi", help="Write the OpenAPI schema for frontend type generation")
    ev = sub.add_parser("run-evals", help="Product evaluation through the API (paid calls unless --dry-run)")
    ev.add_argument("--cases", help="Comma-separated case ids, e.g. E01,E04 (default: all)")
    ev.add_argument("--repeats", type=int, default=2, help="Runs per case (default 2)")
    ev.add_argument("--max-cost", type=float, default=None, help="USD; stop before exceeding it")
    ev.add_argument("--dry-run", action="store_true", help="List conversations and estimated calls only")
    ev.add_argument("--force", action="store_true", help="Also run cases that are not ready yet")
    ev.add_argument("--cost-per-call", type=float, default=0.02, help="USD estimate before costs are known")
    ev.add_argument(
        "--cases-file", default=None, help="Cases JSON to run (default: evals/product_cases.json)"
    )
    wc = sub.add_parser("warm-cache", help="Pre-fetch source data into the source cache")
    wc.add_argument("--years", help="Extra Open-Meteo year range, e.g. 2015-2025")
    wc.add_argument("--no-eval-years", action="store_true", help="Skip the years the evaluation cases need")
    ca = sub.add_parser("check-alerts", help="Run the alert rules once (no model calls)")
    ca.add_argument("--json", action="store_true", help="Print the full result as JSON")
    args = parser.parse_args(argv)
    if args.command == "compat-check":
        return _compat_check()
    if args.command == "export-openapi":
        return _export_openapi()
    if args.command == "run-evals":
        return _run_evals(args)
    if args.command == "warm-cache":
        return _warm_cache(args)
    if args.command == "check-alerts":
        return _check_alerts(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
