"""PostToolUse (Edit|Write) hook: format the edited file. Never blocks; always exits 0.

- backend/**/*.py   -> ruff format + ruff check --fix (from backend/.venv if present, else PATH)
- frontend/**/*.{ts,tsx,css,json} -> prettier (only if installed in frontend/node_modules)
Missing tools are skipped silently, so this is safe before M0 creates the skeletons.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return
    tool_input = payload.get("tool_input") or {}
    file_path = tool_input.get("file_path") or (payload.get("tool_response") or {}).get("filePath")
    if not file_path:
        return
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
    path = Path(file_path)
    if not path.is_absolute():
        path = root / path
    if not path.exists():
        return
    try:
        rel = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return  # outside the project

    if rel.startswith("backend/") and path.suffix == ".py":
        venv = root / "backend" / ".venv"
        py = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if py.exists():
            cmds = [[str(py), "-m", "ruff", "format", str(path)],
                    [str(py), "-m", "ruff", "check", "--fix", "--quiet", str(path)]]
        elif shutil.which("ruff"):
            cmds = [["ruff", "format", str(path)], ["ruff", "check", "--fix", "--quiet", str(path)]]
        else:
            return
        for cmd in cmds:
            subprocess.run(cmd, cwd=root / "backend", capture_output=True, timeout=15)
    elif rel.startswith("frontend/") and path.suffix in {".ts", ".tsx", ".css", ".json"}:
        bin_name = "prettier.cmd" if os.name == "nt" else "prettier"
        prettier = root / "frontend" / "node_modules" / ".bin" / bin_name
        if prettier.exists():
            subprocess.run([str(prettier), "--write", str(path)], cwd=root / "frontend",
                           capture_output=True, timeout=15)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
