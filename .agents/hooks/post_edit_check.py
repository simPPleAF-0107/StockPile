"""PostToolUse check hook for syntax, formatting/lint hints, and secret detection.

Reads Antigravity PostToolUse JSON payload from stdin and writes {} to stdout.
Warnings are emitted to stderr only so stdout strictly obeys the Antigravity contract.
"""
from __future__ import annotations

import json
import py_compile
import re
import shutil
import subprocess
import sys
from pathlib import Path

SECRET_PATTERNS = (
    ("AWS Access Key", r"\bAKIA[0-9A-Z]{16}\b"),
    ("GitHub Token", r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b"),
    ("Private Key Block", r"-----BEGIN\s+(RSA|EC|OPENSSH|DSA)?\s*PRIVATE KEY-----"),
    ("Generic API Key Literal", r"\b(sk-[A-Za-z0-9]{24,}|AIza[0-9A-Za-z\-_]{35})\b"),
)

ALLOWED_ENV_FILENAMES = {".env.example"}


def warn(msg: str) -> None:
    sys.stderr.write(f"[arthnex-hook] {msg}\n")


def check_file(path: Path) -> None:
    if not path.exists() or not path.is_file():
        return

    name = path.name
    if name.startswith(".env") and name not in ALLOWED_ENV_FILENAMES:
        warn(f"Sensitive env file modified ({name}); verify it stays untracked by git.")

    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return

    for label, pattern in SECRET_PATTERNS:
        if re.search(pattern, text):
            warn(f"Potential secret detected ({label}) in {path.name}; never commit credentials.")

    suffix = path.suffix.lower()
    if suffix == ".py":
        try:
            py_compile.compile(str(path), doraise=True)
        except py_compile.PyCompileError as exc:
            warn(f"Python syntax error in {path.name}: {exc}")

        if shutil.which("ruff"):
            proc = subprocess.run(
                ["ruff", "check", "--quiet", str(path)],
                capture_output=True,
                text=True,
                timeout=8,
            )
            if proc.returncode != 0 and proc.stdout:
                warn(f"Ruff lint notice in {path.name}:\n{proc.stdout.strip()}")

    elif suffix == ".json":
        try:
            json.loads(text)
        except json.JSONDecodeError as exc:
            warn(f"Invalid JSON in {path.name}: {exc}")


def main() -> None:
    try:
        data = json.load(sys.stdin)
        args = (data.get("toolCall") or {}).get("args") or {}
        path_str = args.get("Path")
        if path_str:
            check_file(Path(path_str))
    except Exception as exc:
        warn(f"PostToolUse check skipped due to error: {exc}")
    finally:
        sys.stdout.write("{}")
        sys.exit(0)


if __name__ == "__main__":
    main()
