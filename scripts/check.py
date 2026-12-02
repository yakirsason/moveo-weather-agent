"""Project check runner (stdlib only, cross-platform). Run before every commit.

    python scripts/check.py          # full: secrets, ruff, pytest (not live), frontend typecheck, build,
                                     #       lint and unit tests
    python scripts/check.py --fast   # pre-commit: secrets, ruff, pytest unit (no frontend build)

Steps whose prerequisites do not exist yet (no backend/, no venv, no frontend/) are reported as
SKIP, not as failures, so this works from the very first commit. Exit code 1 if any step FAILS.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND, FRONTEND = ROOT / "backend", ROOT / "frontend"
FAST = "--fast" in sys.argv[1:]
# Credential-shaped strings that must never be committed (Google API keys, generic sk- keys, private keys).
SECRET_PATTERNS = [re.compile(p) for p in (r"AIza[0-9A-Za-z_\-]{35}", r"\bsk-[A-Za-z0-9]{20,}",
                                           r"\bsk-ant-[A-Za-z0-9_\-]{20,}",  # Anthropic keys (D67)
                                           r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----")]
results: list[tuple[str, str, str]] = []  # (step, status, detail)


def run(step: str, cmd: list[str], cwd: Path) -> None:
    try:
        # Explicit UTF-8: the Windows console code page (e.g. cp1255) cannot decode tool output.
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=900)
    except (OSError, subprocess.TimeoutExpired) as exc:
        results.append((step, "FAIL", str(exc)))
        return
    tail = ((proc.stdout or "") + (proc.stderr or "")).strip().splitlines()[-15:]
    if proc.returncode == 0:
        results.append((step, "PASS", tail[-1] if tail else ""))
    else:
        results.append((step, "FAIL", "\n".join(tail)))


def git_files() -> list[str]:
    """Staged files in --fast/pre-commit mode; otherwise tracked + untracked-not-ignored files."""
    args = (["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"] if FAST
            else ["git", "ls-files", "--cached", "--others", "--exclude-standard"])
    proc = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return [f for f in proc.stdout.splitlines() if f]


def check_secrets() -> None:
    hits = []
    for rel in git_files():
        name = Path(rel).name
        if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
            hits.append(f"{rel}: env file must not be committed")
            continue
        path = ROOT / rel
        if rel.startswith("research/") or not path.is_file() or path.stat().st_size > 2_000_000:
            continue  # raw research evidence is immutable and large; it was scanned when added
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for pat in SECRET_PATTERNS:
            if pat.search(text):
                hits.append(f"{rel}: matches {pat.pattern[:20]}...")
    results.append(("secrets", "FAIL" if hits else "PASS", "\n".join(hits) or "no secret patterns"))


def backend_python() -> str | None:
    py = BACKEND / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return str(py) if py.exists() else None


def main() -> int:
    # Tool output can contain symbols (e.g. a check mark) that a Windows code page cannot print.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    check_secrets()
    py = backend_python()
    if not (BACKEND / "pyproject.toml").exists():
        results.append(("backend", "SKIP", "backend/ not created yet (M0)"))
    elif not py:  # the backend exists, so a missing environment means its checks did not run
        results.append(("backend", "FAIL", "backend/.venv missing - see CLAUDE.md setup; checks did not run"))
    else:
        run("ruff format", [py, "-m", "ruff", "format", "--check", "."], BACKEND)
        run("ruff check", [py, "-m", "ruff", "check", "."], BACKEND)
        run("pytest", [py, "-m", "pytest", "-m", "not live", "-q"], BACKEND)
    if FAST:
        results.append(("frontend", "SKIP", "not run by design in --fast mode"))
    elif not (FRONTEND / "package.json").exists():
        results.append(("frontend", "SKIP", "frontend/ not created yet (M0)"))
    elif not (FRONTEND / "node_modules").exists():  # exists but not installed: checks did not run
        results.append(("frontend", "FAIL", "frontend/node_modules missing - run npm ci; checks did not run"))
    else:
        npm = shutil.which("npm") or "npm"
        run("npm typecheck", [npm, "run", "typecheck"], FRONTEND)
        run("npm build", [npm, "run", "build"], FRONTEND)
        run("npm lint", [npm, "run", "lint"], FRONTEND)
        run("npm test", [npm, "test"], FRONTEND)  # incl. the CSV parity test (formatter = display)

    width = max(len(s) for s, _, _ in results)
    for step, status, detail in results:
        first = detail.splitlines()[0] if detail else ""
        print(f"{status:<4}  {step:<{width}}  {first}")
        if status == "FAIL":
            for line in detail.splitlines()[1:]:
                print(f"      {'':<{width}}  {line}")
    failed = [s for s, st, _ in results if st == "FAIL"]
    skipped = [s for s, st, _ in results if st == "SKIP"]
    mode = "fast" if FAST else "full"
    if failed:
        print(f"\nFAILED: {', '.join(failed)} ({mode} mode)")
        return 1
    if skipped:
        # Never report "all passed" when something did not run (merge gate: full mode with 0 skipped).
        print(f"\nPassed, but NOT all checks ran - skipped: {', '.join(skipped)} ({mode} mode)")
        return 0 if FAST else 1
    print(f"\nAll checks passed ({mode} mode)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
